"""Cross-window smoke: main shell -> QML settings window / run pipeline dialog."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from PySide6.QtCore import (
    QCoreApplication,
    QEventLoop,
    QObject,
    QPoint,
    QPointF,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtTest import QTest

from .main_window_demo import create_main_window_context, find_item
from .window_chrome import enable_window_shadow


class _HoldBridge(QObject):
    """Deterministic bridge whose terminal events are emitted by the test."""

    started = Signal()
    progress = Signal(object)
    logMessage = Signal(str)
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def start(self, job) -> bool:
        self.started.emit()
        return True


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _click(window, item) -> None:
    point = item.mapToScene(
        QPointF(item.property("width") / 2.0, item.property("height") / 2.0)
    )
    QTest.mouseClick(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(round(point.x()), round(point.y())),
    )


def main(argv: list[str] | None = None) -> int:
    if "QT_QPA_PLATFORM" not in os.environ:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=str(Path("tmp") / "qml_integration"))
    args = parser.parse_args(argv)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ctx = create_main_window_context(["--lang", "zh_CN"], persist=False)
    window = ctx.window
    if window is None:
        print("no main window root object", file=sys.stderr)
        return 1
    _wait(250)
    window.grabWindow()
    _wait(80)

    checks: list[tuple[str, bool]] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        checks.append((name, bool(condition)))
        print(("PASS " if condition else "FAIL ") + name + (f": {detail}" if detail else ""))

    config_button = find_item(window, "leftConfigButton")
    check("left config button exists", config_button is not None)
    if config_button is not None:
        _click(window, config_button)
        _wait(350)
        settings_window = ctx.find_child_window("settingsWindow")
        check("settings window opened", settings_window is not None and settings_window.isVisible())
        if settings_window is not None:
            settings_window.grabWindow().save(str(out_dir / "settings-open.png"))
            _click(window, config_button)
            _wait(250)
            check("settings window hides on toggle", not settings_window.isVisible())

    run_button = find_item(window, "leftRunButton")
    check("left run button exists", run_button is not None)
    pipeline_window = None
    if run_button is not None:
        _click(window, run_button)
        _wait(400)
        pipeline_window = ctx.find_child_window("runPipelineWindow")
        check("run pipeline window opened", pipeline_window is not None and pipeline_window.isVisible())
        if pipeline_window is not None:
            pipeline_window.grabWindow().save(str(out_dir / "pipeline-open.png"))

    # ── pipeline run overlay: pins, cancel, success, failure ───────────
    pipeline = ctx.run_pipeline
    overlay = find_item(window, "runProgressOverlay")
    content_row = find_item(window, "mainContentRow")
    bottom_bar = find_item(window, "bottomBar")
    title_bar = find_item(window, "titleBar")
    check(
        "run overlay exists and starts hidden",
        overlay is not None and not bool(overlay.property("visible")),
    )
    if pipeline is not None and overlay is not None:
        pipeline.set_copy_project(True)
        pipeline.setTaskIndex(3)
        pipeline.setScope("all")
        bridge = _HoldBridge()
        pipeline.set_bridge(bridge)
        pipeline.start()
        _wait(100)
        check(
            "overlay covers content and disables shell controls while running",
            bool(overlay.property("visible"))
            and pipeline.isRunning
            and content_row is not None
            and not bool(content_row.property("enabled"))
            and bottom_bar is not None
            and not bool(bottom_bar.property("enabled"))
            and title_bar is not None
            and bool(title_bar.property("enabled")),
            f"visible={overlay.property('visible')} running={pipeline.isRunning}",
        )

        bridge.progress.emit(
            {
                "type": "phase",
                "phase": "translate",
                "state": "running",
                "page": "page_001.png",
                "pageIndex": 1,
                "pageCount": 3,
                "completed": 0,
                "fraction": 0.37,
            }
        )
        _wait(100)
        stage_item = find_item(window, "runProgressStage")
        percent_item = find_item(window, "runProgressPercent")
        progress_text_item = find_item(window, "runProgressText")
        expected_stage = QCoreApplication.translate("PipelineRunDialog", "Translate text")
        check(
            "overlay binds stage, progress text and percent",
            abs(pipeline.progressFraction - 0.37) < 1e-6
            and stage_item is not None
            and str(stage_item.property("text")) == expected_stage
            and percent_item is not None
            and str(percent_item.property("text")) == "37%"
            and progress_text_item is not None
            and bool(progress_text_item.property("visible"))
            and str(progress_text_item.property("text")) == pipeline.progressText,
            f"stage={stage_item.property('text') if stage_item else None} "
            f"pct={percent_item.property('text') if percent_item else None} "
            f"text={progress_text_item.property('text') if progress_text_item else None}",
        )

        cancel_button = find_item(window, "runProgressCancelButton")
        check(
            "overlay cancel button is available while running",
            cancel_button is not None and bool(cancel_button.property("enabled")),
        )
        if cancel_button is not None:
            _click(window, cancel_button)
            _wait(80)
            stopping_text = QCoreApplication.translate("PipelineProgressPanel", "Stopping...")
            check(
                "cancel button enters cancelling state and shows stopping",
                pipeline.runState == "cancelling"
                and bool(overlay.property("visible"))
                and not bool(cancel_button.property("enabled"))
                and str(cancel_button.property("text")) == stopping_text,
                f"state={pipeline.runState} text={cancel_button.property('text')}",
            )
        bridge.cancelled.emit()
        _wait(100)
        check(
            "overlay hides after cancel and restores shell",
            not bool(overlay.property("visible"))
            and not pipeline.isRunning
            and content_row is not None
            and bool(content_row.property("enabled")),
        )

        pipeline.start()
        _wait(60)
        bridge.finished.emit(
            {
                "pageCount": 3,
                "completed": ["page_001.png"],
                "skipped": [],
            }
        )
        _wait(100)
        check(
            "overlay hides after success and restores shell",
            pipeline.runState == "succeeded"
            and not bool(overlay.property("visible"))
            and content_row is not None
            and bool(content_row.property("enabled")),
            f"state={pipeline.runState}",
        )

        pipeline.start()
        _wait(60)
        bridge.failed.emit("simulated failure")
        _wait(100)
        check(
            "overlay hides after failure and controller reports error",
            pipeline.runState == "failed"
            and not bool(overlay.property("visible"))
            and content_row is not None
            and bool(content_row.property("enabled"))
            and ctx.controller.statusMessage == "simulated failure",
            f"state={pipeline.runState} status={ctx.controller.statusMessage!r}",
        )
        pipeline.set_bridge(None)

    # ── title-bar menus: keyboard open, Esc close, outside click close ──
    if pipeline_window is not None:
        pipeline_window.hide()
        _wait(120)
    window.show()
    window.requestActivate()
    _wait(150)
    edit_button = find_item(window, "titleEditButton")
    canvas = find_item(window, "canvasView")
    if edit_button is not None and canvas is not None:
        QTest.keyClick(window, Qt.Key.Key_E, Qt.KeyboardModifier.AltModifier)
        _wait(150)
        opened = bool(edit_button.property("menuOpen"))
        QTest.keyClick(window, Qt.Key.Key_Escape)
        _wait(150)
        closed_esc = not bool(edit_button.property("menuOpen"))
        QTest.keyClick(window, Qt.Key.Key_E, Qt.KeyboardModifier.AltModifier)
        _wait(150)
        _click(window, canvas)
        _wait(200)
        closed_outside = not bool(edit_button.property("menuOpen"))
        check(
            "title menu opens from keyboard and closes on Esc/outside click",
            opened and closed_esc and closed_outside,
            f"open={opened} esc={closed_esc} outside={closed_outside}",
        )

    # ── Windows chrome helper is a safe no-op offscreen ────────────────
    chrome_result = enable_window_shadow(window)
    check(
        "window_chrome shadow call does not raise",
        isinstance(chrome_result, bool),
        f"result={chrome_result}",
    )
    check(
        "window_chrome returns False without a window",
        enable_window_shadow(None) is False,
    )

    check("no QML warnings", not ctx.warnings, "; ".join(ctx.warnings))
    failed = [name for name, ok in checks if not ok]
    if failed:
        print(f"FAILED: {len(failed)} checks: {failed}", file=sys.stderr)
        return 1
    print(f"integration smoke: {len(checks)} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
