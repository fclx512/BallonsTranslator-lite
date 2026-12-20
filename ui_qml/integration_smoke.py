"""Cross-window smoke: main shell -> QML settings window / run pipeline dialog."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from PySide6.QtCore import QEventLoop, QPoint, QPointF, QTimer, Qt
from PySide6.QtTest import QTest

from .main_window_demo import create_main_window_context, find_item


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
    if run_button is not None:
        _click(window, run_button)
        _wait(400)
        pipeline_window = ctx.find_child_window("runPipelineWindow")
        check("run pipeline window opened", pipeline_window is not None and pipeline_window.isVisible())
        if pipeline_window is not None:
            pipeline_window.grabWindow().save(str(out_dir / "pipeline-open.png"))

    check("no QML warnings", not ctx.warnings, "; ".join(ctx.warnings))
    failed = [name for name, ok in checks if not ok]
    if failed:
        print(f"FAILED: {len(failed)} checks: {failed}", file=sys.stderr)
        return 1
    print(f"integration smoke: {len(checks)} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
