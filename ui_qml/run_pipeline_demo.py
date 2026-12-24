"""Standalone PySide6/QML demo and verification entry for RunPipelineDialog.qml.

Examples::

    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe -u -m ui_qml.run_pipeline_demo --lang zh_CN
    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe -u -m ui_qml.run_pipeline_demo --lang zh_CN --screenshot tmp/runpipeline_agent
    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe -u -m ui_qml.run_pipeline_demo --lang zh_CN --smoke

The demo uses ``DryRunPipelineBridge`` (in-process fake worker) so it never
launches a real pipeline subprocess.  ``--screenshot`` renders representative
states, ``--smoke`` drives the QML window/controller interactions and the
bridge state machine with QTest (with ``persist=False`` and pcfg restoration).
``--real-smoke`` runs the real bundled-Python worker once on an isolated copy
of the demo project with no-model stages (``none`` detector / ``none_ocr``).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QPoint, QPointF, Qt, QTimer, QTranslator, QUrl
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterSingletonInstance
from PySide6.QtQuick import QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle

from utils.config import RunStatus, json_dump_program_config, pcfg

from .pipeline_bridge import (
    DryRunPipelineBridge,
    PipelineBridge,
    PipelineJob,
    PipelineStartError,
)
from .run_pipeline_controller import (
    DEFAULT_SOURCE_LANGUAGES,
    DEFAULT_TARGET_LANGUAGES,
    STAGE_DETECT,
    STAGE_INPAINT,
    STAGE_OCR,
    STAGE_TRANSLATE,
    RunPipelineController,
)
from .theme_bridge import ThemeBridge

ROOT = Path(__file__).resolve().parent.parent
QML_DIR = ROOT / "qml"
QML_ENTRY = QML_DIR / "pipeline" / "RunPipelineDialog.qml"
TRANSLATE_DIR = ROOT / "translate"

DEMO_PAGE_NAMES = [f"{index:03d}.jpg" for index in range(1, 11)]
DEMO_PROGRESS_CODES = (
    [RunStatus.FIN_ALL] * 3
    + [RunStatus.FIN_DET | RunStatus.FIN_OCR] * 2
    + [0] * 5
)


@dataclass
class PipelineDemoContext:
    app: QGuiApplication
    engine: QQmlApplicationEngine
    theme: ThemeBridge
    controller: RunPipelineController
    translator: QTranslator | None = None
    warnings: list[str] = field(default_factory=list)
    pipeline_bridge: PipelineBridge | DryRunPipelineBridge | None = None

    @property
    def window(self) -> QQuickWindow | None:
        roots = self.engine.rootObjects()
        return roots[0] if roots and isinstance(roots[0], QQuickWindow) else None


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PySide6/QML run pipeline dialog demo")
    parser.add_argument(
        "--lang",
        default=None,
        choices=("zh_CN", "English"),
        help="UI language (default: pcfg.display_lang)",
    )
    parser.add_argument("--theme", choices=("antheia", "eva"), default=None)
    parser.add_argument("--dark", action="store_true", help="Start in dark mode")
    parser.add_argument(
        "--persist",
        action="store_true",
        help="Write changes through utils.config.save_config (default: false)",
    )
    parser.add_argument(
        "--screenshot",
        nargs="?",
        const=str(Path("tmp") / "runpipeline_agent"),
        default=None,
        help="Render representative states to a directory and exit",
    )
    parser.add_argument("--smoke", action="store_true", help="Run QTest interaction checks and exit")
    parser.add_argument(
        "--real-smoke",
        action="store_true",
        help="Run the real bundled-Python worker on an isolated demo project copy and exit",
    )
    parser.add_argument("--empty-project", action="store_true", help="Use a project with no pages")
    return parser.parse_args(argv)


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _install_translator(app: QGuiApplication, lang: str) -> QTranslator | None:
    if lang not in ("zh_CN",):
        return None
    translator = QTranslator(app)
    if translator.load(lang, str(TRANSLATE_DIR)):
        app.installTranslator(translator)
        return translator
    return None


def create_demo_context(
    argv: list[str] | None = None,
    *,
    persist: bool | None = None,
    lang: str | None = None,
    theme_override: tuple[int, bool, bool] | None = None,
    pipeline_bridge: PipelineBridge | DryRunPipelineBridge | None = None,
) -> PipelineDemoContext:
    """Build QGuiApplication + engine + Theme/Pipeline singletons + demo project."""
    args = _parse_args(list(argv or []))
    if persist is None:
        persist = bool(args.persist)
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        QQuickStyle.setStyle("Basic")

    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    chosen_lang = lang or args.lang or str(getattr(pcfg, "display_lang", "English"))
    translator = _install_translator(app, chosen_lang)

    theme = ThemeBridge()
    theme_name = pcfg.dark_theme if pcfg.darkmode else pcfg.light_theme
    family = 1 if str(theme_name).startswith("eva") else 0
    dark = bool(pcfg.darkmode)
    if args.theme == "eva":
        family = 1
    elif args.theme == "antheia":
        family = 0
    if args.dark:
        dark = True
    if theme_override is not None:
        family, dark, animation = theme_override
        theme.set_animation_enabled(animation)
    theme.apply_theme(family, dark)
    app.setFont(QFont(theme.fontFamily))

    page_names = [] if args.empty_project else list(DEMO_PAGE_NAMES)
    progress_codes = [] if args.empty_project else list(DEMO_PROGRESS_CODES)
    if pipeline_bridge is None:
        pipeline_bridge = DryRunPipelineBridge(step_ms=50)
    controller = RunPipelineController(
        persist=persist,
        page_names=page_names,
        current_page=page_names[0] if page_names else "",
        progress_codes=progress_codes,
        project_directory="demo_project",
        supported_src_list=DEFAULT_SOURCE_LANGUAGES,
        supported_tgt_list=DEFAULT_TARGET_LANGUAGES,
        bridge=pipeline_bridge,
    )

    # Explicit singleton registration with strong references held by this context.
    qmlRegisterSingletonInstance(
        ThemeBridge, "Ballons.Backend", 1, 0, "ThemeBridge", theme
    )
    qmlRegisterSingletonInstance(
        RunPipelineController, "Ballons.Pipeline", 1, 0, "Pipeline", controller
    )

    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(
        lambda items: warnings.extend(item.toString() for item in items)
    )
    engine.addImportPath(str(QML_DIR))
    engine.load(QUrl.fromLocalFile(str(QML_ENTRY)))
    if not engine.rootObjects():
        raise RuntimeError(
            "Could not load QML run pipeline dialog:\n" + "\n".join(warnings)
        )
    return PipelineDemoContext(
        app=app,
        engine=engine,
        theme=theme,
        controller=controller,
        translator=translator,
        warnings=warnings,
        pipeline_bridge=pipeline_bridge,
    )


def _capture(ctx: PipelineDemoContext, out_dir: Path, name: str) -> Path:
    window = ctx.window
    if window is None:
        raise RuntimeError("no QML window root object")
    # Flush pending QML layout, then grab the settled frame.
    window.grabWindow()
    _wait(120)
    window.grabWindow()
    _wait(60)
    image = window.grabWindow()
    if image.isNull():
        raise RuntimeError(f"{name}: grabWindow returned null")
    target = out_dir / f"{name}.png"
    out_dir.mkdir(parents=True, exist_ok=True)
    if not image.save(str(target)):
        raise RuntimeError(f"{name}: failed to save {target}")
    return target


def _scroll_form(ctx: PipelineDemoContext, y: float) -> None:
    window = ctx.window
    if window is None:
        return
    scroll = _find(window, "formScroll")
    flickable = scroll.property("contentItem")
    if flickable is not None and hasattr(flickable, "setProperty"):
        max_y = max(0.0, float(scroll.property("contentHeight")) - float(scroll.property("height")))
        flickable.setProperty("contentY", max(0.0, min(float(y), max_y)))
        _wait(60)
        window.grabWindow()
        _wait(60)


def run_screenshots(args: argparse.Namespace) -> int:
    out_dir = Path(args.screenshot)
    ctx = create_demo_context(
        ["--lang", args.lang] if args.lang else [],
        persist=False,
    )
    window = ctx.window
    if window is None:
        print("no QML window root object", file=sys.stderr)
        return 1
    window.show()
    window.requestActivate()
    ctx.theme.set_animation_enabled(False)
    _wait(300)
    window.grabWindow()
    _wait(120)

    lang = args.lang or str(getattr(pcfg, "display_lang", "English"))
    saved: list[Path] = []
    try:
        # 1. Default recognize task, all pages, light theme.
        ctx.theme.apply_theme(0, False)
        ctx.controller.setTaskIndex(0)
        ctx.controller.setScope("all")
        ctx.controller.setAdvancedExpanded(False)
        ctx.controller.setGlossaryEnabled(bool(pcfg.module.llm_glossary_path))
        _scroll_form(ctx, 0)
        saved.append(_capture(ctx, out_dir, f"{lang}-light"))

        # 2. Same state in dark theme.
        ctx.theme.apply_theme(0, True)
        _scroll_form(ctx, 0)
        saved.append(_capture(ctx, out_dir, f"{lang}-dark"))

        # 3. Render-only task mode.
        ctx.theme.apply_theme(0, False)
        ctx.controller.setTaskIndex(3)
        _scroll_form(ctx, 0)
        saved.append(_capture(ctx, out_dir, f"{lang}-render-only"))

        # 4. Range scope in the recognize task.
        ctx.controller.setTaskIndex(0)
        ctx.controller.setScope("range")
        ctx.controller.setRange(2, 5)
        ctx.controller.setAdvancedExpanded(False)
        _scroll_form(ctx, 0)
        saved.append(_capture(ctx, out_dir, f"{lang}-range"))

        # 5. Translate task with range scope and expanded advanced options.
        ctx.controller.setTaskIndex(1)
        ctx.controller.setAdvancedExpanded(True)
        ctx.controller.setGlossaryEnabled(True)
        window.grabWindow()
        _wait(120)
        _scroll_form(ctx, 285)
        saved.append(_capture(ctx, out_dir, f"{lang}-translate-advanced"))
        _scroll_form(ctx, 9999)
        saved.append(_capture(ctx, out_dir, f"{lang}-translate-options"))

        # 6. Recognize task with expanded detect options.
        ctx.controller.setTaskIndex(0)
        ctx.controller.setScope("all")
        ctx.controller.setAdvancedExpanded(True)
        ctx.controller.setGlossaryEnabled(False)
        window.grabWindow()
        _wait(120)
        _scroll_form(ctx, 9999)
        saved.append(_capture(ctx, out_dir, f"{lang}-recognize-more"))

        # 7. Repair task with expanded inpaint options.
        ctx.controller.setTaskIndex(2)
        ctx.controller.setAdvancedExpanded(True)
        window.grabWindow()
        _wait(120)
        _scroll_form(ctx, 9999)
        saved.append(_capture(ctx, out_dir, f"{lang}-inpaint-more"))
    except Exception as exc:
        print(f"screenshot failed: {exc}", file=sys.stderr)
        return 1

    if ctx.warnings:
        print("QML warnings:\n" + "\n".join(ctx.warnings), file=sys.stderr)
        return 1
    for path in saved:
        print(f"saved {path}")
    return 0


# ── smoke / interaction checks ───────────────────────────────────────


def _find(window: QQuickWindow, name: str) -> QObject:
    obj = window.findChild(QObject, name)
    if obj is not None:
        return obj

    def walk(item):
        if item is None:
            return None
        try:
            if item.property("objectName") == name:
                return item
        except Exception:
            pass
        child_items = getattr(item, "childItems", None)
        if callable(child_items):
            for child in child_items():
                found = walk(child)
                if found is not None:
                    return found
        return None

    root = window.contentItem()
    found = walk(root)
    if found is None:
        raise AssertionError(f"QML objectName not found: {name}")
    return found


def _is_descendant(item, ancestor) -> bool:
    node = item
    while node is not None:
        if node == ancestor:
            return True
        parent_item = getattr(node, "parentItem", None)
        node = parent_item() if callable(parent_item) else None
    return False


def _click(window: QQuickWindow, name: str) -> None:
    from PySide6.QtTest import QTest

    # Force a polish/layout pass in headless-ish runs where frames are not
    # otherwise driven; then read the settled geometry of the target item.
    window.grabWindow()
    _wait(40)
    obj = _find(window, name)

    # Scroll the form so targets below the fold are clickable, like a user.
    try:
        scroll = _find(window, "formScroll")
        flickable = scroll.property("contentItem")
        if (
            flickable is not None
            and bool(obj.property("visible"))
            and _is_descendant(obj, flickable)
        ):
            center = obj.mapToItem(
                flickable,
                QPointF(
                    float(obj.property("width")) / 2.0,
                    float(obj.property("height")) / 2.0,
                ),
            )
            viewport_height = float(flickable.property("height"))
            if center.y() < 0 or center.y() > viewport_height:
                max_y = max(
                    0.0,
                    float(flickable.property("contentHeight")) - viewport_height,
                )
                new_y = float(flickable.property("contentY")) + center.y() - viewport_height / 2.0
                flickable.setProperty("contentY", max(0.0, min(new_y, max_y)))
                _wait(40)
                window.grabWindow()
                _wait(60)
                obj = _find(window, name)
    except AssertionError:
        pass

    width = float(obj.property("width"))
    height = float(obj.property("height"))
    point = None
    map_to_scene = getattr(obj, "mapToScene", None)
    if callable(map_to_scene):
        point = map_to_scene(QPointF(width / 2.0, height / 2.0))
    else:
        point = QPointF(
            float(obj.property("x")) + width / 2.0,
            float(obj.property("y")) + height / 2.0,
        )
    QTest.mouseClick(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(int(round(point.x())), int(round(point.y()))),
    )
    _wait(90)


def _stage_row(controller: RunPipelineController, stage: int) -> dict:
    model = controller.property("stages")
    roles = model.roleNames()
    role_by_name = {value.decode(): key for key, value in roles.items()}
    row = {}
    for index in range(model.rowCount()):
        model_index = model.index(index, 0)
        if model.data(model_index, role_by_name["stage"]) == stage:
            for name, role in role_by_name.items():
                if name == "moduleModel":
                    continue
                row[name] = model.data(model_index, role)
            return row
    raise AssertionError(f"stage {stage} not found")


def _tr(context: str, source: str) -> str:
    return QCoreApplication.translate(context, source)


def _pump_until(predicate, timeout_ms: int = 5000) -> bool:
    import time

    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        _wait(10)
    QCoreApplication.processEvents()
    return bool(predicate())


def _run_controller_state_machine_checks(passed: list[str]) -> None:
    """Bridge/controller state machine with the in-process dry-run bridge."""
    from .run_pipeline_controller import RunPipelineController

    def make(pages, bridge, **kwargs):
        return RunPipelineController(
            persist=False,
            page_names=pages,
            current_page=pages[0] if pages else "",
            project_directory="demo_project",
            bridge=bridge,
            **kwargs,
        )

    # Success path + duplicate-start guard + progress/finished feedback.
    bridge = DryRunPipelineBridge(step_ms=5, pages_override=["a.png", "b.png"])
    ctrl = make(["a.png", "b.png"], bridge)
    events = {"start": 0, "progress": [], "finished": [], "failed": [], "cancelled": 0}
    ctrl.startRequested.connect(lambda: events.__setitem__("start", events["start"] + 1))
    ctrl.progress.connect(lambda payload: events["progress"].append(payload))
    ctrl.finished.connect(lambda summary: events["finished"].append(summary))
    ctrl.failed.connect(lambda message: events["failed"].append(message))
    ctrl.cancelled.connect(lambda: events.__setitem__("cancelled", events["cancelled"] + 1))
    ctrl.start()
    assert ctrl.property("isRunning") is True
    assert ctrl.property("runState") == "running"
    assert ctrl.property("canStart") is False
    assert ctrl.property("canCancel") is True
    ctrl.start()  # duplicate start must be ignored
    assert events["start"] == 1
    assert _pump_until(lambda: not ctrl.property("isRunning"))
    assert ctrl.property("runState") == "succeeded"
    assert events["failed"] == [] and events["cancelled"] == 0
    assert len(events["finished"]) == 1
    assert events["finished"][0].get("completed") == ["a.png", "b.png"]
    assert ctrl.property("progressFraction") == 1.0
    assert ctrl.property("completedPages") == 2
    assert ctrl.property("canStart") is True
    assert ctrl.property("canCancel") is False
    assert any(payload.get("type") == "page" for payload in events["progress"])

    # Failure path: never report success.
    bridge_fail = DryRunPipelineBridge(fail_message="simulated failure", hold_ms=1)
    fail_ctrl = make(["a.png"], bridge_fail)
    fail_events = {"finished": [], "failed": [], "cancelled": 0}
    fail_ctrl.finished.connect(lambda summary: fail_events["finished"].append(summary))
    fail_ctrl.failed.connect(lambda message: fail_events["failed"].append(message))
    fail_ctrl.cancelled.connect(lambda: fail_events.__setitem__("cancelled", fail_events["cancelled"] + 1))
    fail_ctrl.start()
    assert _pump_until(lambda: not fail_ctrl.property("isRunning"))
    assert fail_ctrl.property("runState") == "failed"
    assert fail_events["failed"] == ["simulated failure"]
    assert fail_events["finished"] == []
    assert fail_events["cancelled"] == 0
    assert fail_ctrl.property("errorMessage") == "simulated failure"
    assert fail_ctrl.property("progressFraction") == 0.0
    assert fail_ctrl.property("canStart") is True

    # Cancel path: cooperation then cleanup.
    bridge_cancel = DryRunPipelineBridge(step_ms=250, pages_override=["a.png", "b.png", "c.png"])
    cancel_ctrl = make(["a.png", "b.png", "c.png"], bridge_cancel)
    cancel_events = {"cancel_requested": 0, "finished": [], "failed": [], "cancelled": 0}
    cancel_ctrl.cancelRequested.connect(
        lambda: cancel_events.__setitem__("cancel_requested", cancel_events["cancel_requested"] + 1)
    )
    cancel_ctrl.finished.connect(lambda summary: cancel_events["finished"].append(summary))
    cancel_ctrl.failed.connect(lambda message: cancel_events["failed"].append(message))
    cancel_ctrl.cancelled.connect(lambda: cancel_events.__setitem__("cancelled", cancel_events["cancelled"] + 1))
    cancel_ctrl.start()
    assert cancel_ctrl.property("isRunning") is True
    cancel_ctrl.cancel()
    assert cancel_events["cancel_requested"] == 1
    assert cancel_ctrl.property("runState") == "cancelling"
    assert cancel_ctrl.property("lastAction") == "cancel"
    assert _pump_until(lambda: not cancel_ctrl.property("isRunning"))
    assert cancel_ctrl.property("runState") == "cancelled"
    assert cancel_events["cancelled"] == 1
    assert cancel_events["finished"] == []
    assert cancel_events["failed"] == []
    assert cancel_ctrl.property("canStart") is True

    # Immediate bridge validation error must surface as failed, not success.
    bad_ctrl = RunPipelineController(
        persist=False,
        page_names=["a.png"],
        current_page="a.png",
        project_directory="",
        bridge=DryRunPipelineBridge(step_ms=1),
    )
    bad_failed = []
    bad_finished = []
    bad_ctrl.failed.connect(lambda message: bad_failed.append(message))
    bad_ctrl.finished.connect(lambda summary: bad_finished.append(summary))
    bad_ctrl.start()
    assert _pump_until(lambda: not bad_ctrl.property("isRunning"))
    assert bad_ctrl.property("runState") == "failed"
    assert bad_failed and bad_finished == []
    assert bad_ctrl.property("canStart") is True

    # Static preflight: missing model/package warnings and clear-results confirm.
    import ui_qml.run_pipeline_controller as _rpc

    preflight_ctrl = make(
        ["a.png", "b.png"],
        DryRunPipelineBridge(step_ms=5, pages_override=["a.png", "b.png"]),
        has_existing_blocks=True,
    )
    preflight_events = {"start": 0, "finished": [], "failed": []}
    preflight_ctrl.startRequested.connect(
        lambda: preflight_events.__setitem__("start", preflight_events["start"] + 1)
    )
    preflight_ctrl.finished.connect(lambda summary: preflight_events["finished"].append(summary))
    preflight_ctrl.failed.connect(lambda message: preflight_events["failed"].append(message))
    preflight_ctrl.setTaskIndex(0)
    preflight_ctrl.setKeepExistingLines(False)
    preflight_ctrl.start()
    assert preflight_ctrl.property("preflightVisible") is True
    assert preflight_events["start"] == 0
    assert _tr("MainWindow", "Run will clear previous results. Continue?") in str(
        preflight_ctrl.property("preflightMessage")
    )
    preflight_ctrl.cancelPreflight()
    assert preflight_ctrl.property("preflightVisible") is False
    assert preflight_events["start"] == 0

    orig_missing_files = _rpc._missing_model_files
    orig_missing_pkgs = _rpc._missing_module_packages
    _rpc._missing_model_files = (
        lambda module_type, module_name: ["data/models/missing.ckpt"]
        if module_type == "textdetector"
        else orig_missing_files(module_type, module_name)
    )
    _rpc._missing_module_packages = (
        lambda module_type, module_name: ["fake-pkg>=1"]
        if module_type == "ocr"
        else orig_missing_pkgs(module_type, module_name)
    )
    try:
        preflight_ctrl.start()
        assert preflight_ctrl.property("preflightVisible") is True
        assert preflight_ctrl.property("preflightTitle")
        assert preflight_ctrl.property("preflightConfirmText") != ""
        warning_message = str(preflight_ctrl.property("preflightMessage"))
        assert "data/models/missing.ckpt" in warning_message
        assert "fake-pkg>=1" in warning_message
        preflight_ctrl.confirmPreflight()
        assert preflight_events["start"] == 1
        assert _pump_until(lambda: not preflight_ctrl.property("isRunning"))
        assert preflight_ctrl.property("runState") == "succeeded"
        assert preflight_events["finished"]
    finally:
        _rpc._missing_model_files = orig_missing_files
        _rpc._missing_module_packages = orig_missing_pkgs

    # Host hooks: project dir / copy flag properties.
    bad_ctrl.set_project_dir("other_project")
    assert bad_ctrl.property("projectDirectory") == "other_project"
    bad_ctrl.set_copy_project(True)
    assert bad_ctrl.property("copyProject") is True
    passed.append("controller bridge state machine: success/failure/cancel/guard")


def _run_fake_worker_checks(passed: list[str]) -> None:
    """Real QProcess bridge protocol checks using a tiny stdlib fake worker."""
    import shutil
    import tempfile
    import time

    fake_source = r'''
import argparse, json, os, sys, time
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("--job", required=True)
args = parser.parse_args()
job = json.loads(Path(args.job).read_text(encoding="utf-8"))
mode = os.environ.get("FAKE_WORKER_MODE", "success")
def emit(event):
    sys.stdout.write("BT_PIPE_EVENT " + json.dumps(event) + "\n")
    sys.stdout.flush()
pages = job.get("pages") or []
emit({"type": "started", "taskMode": job.get("task_mode"), "pages": pages,
      "pageCount": len(pages), "projectDir": job.get("project_dir")})
print("fake worker plain stdout log", flush=True)
sys.stderr.write("fake worker stderr note\n")
sys.stderr.flush()
config = json.loads(Path(job["config_path"]).read_text(encoding="utf-8"))
if mode == "fail":
    emit({"type": "log", "level": "error", "message": "fake failure"})
    emit({"type": "done", "status": "failed", "message": "fake failure",
          "summary": {"errors": ["fake failure"]}})
    raise SystemExit(1)
if mode == "crash":
    print("about to crash", flush=True)
    raise SystemExit(3)
if mode == "hang":
    time.sleep(30)
    raise SystemExit(0)
for index, page in enumerate(pages, 1):
    frac = (index - 1) / max(1, len(pages))
    emit({"type": "phase", "phase": "detect", "state": "running", "page": page,
          "pageIndex": index, "pageCount": len(pages), "fraction": frac})
    emit({"type": "page", "page": page, "pageIndex": index, "pageCount": len(pages),
          "state": "done", "completed": index, "fraction": index / max(1, len(pages))})
emit({"type": "done", "status": "succeeded", "message": "ok",
      "summary": {"completed": pages, "pageCount": len(pages),
                  "configPath": job["config_path"], "projectDir": job["project_dir"],
                  "workDir": job["work_dir"], "configMark": config.get("mark")}})
'''

    def make_bridge():
        return PipelineBridge(
            repo_root=ROOT,
            python_executable=sys.executable,
            worker_script=fake_script,
            cancel_grace_ms=150,
        )

    def wait_events(bridge, events, timeout_ms=5000):
        return _pump_until(
            lambda: not bridge.is_running()
            and bool(events["finished"] or events["failed"] or events["cancelled"]),
            timeout_ms,
        )

    def attach(bridge):
        events = {
            "started": 0,
            "progress": [],
            "log": [],
            "finished": [],
            "failed": [],
            "cancelled": 0,
        }
        bridge.started.connect(lambda: events.__setitem__("started", events["started"] + 1))
        bridge.progress.connect(lambda payload: events["progress"].append(payload))
        bridge.logMessage.connect(lambda message: events["log"].append(message))
        bridge.finished.connect(lambda summary: events["finished"].append(summary))
        bridge.failed.connect(lambda message: events["failed"].append(message))
        bridge.cancelled.connect(lambda: events.__setitem__("cancelled", events["cancelled"] + 1))
        return events

    with tempfile.TemporaryDirectory(prefix="btl_qml_bridge_test_") as temp:
        temp_path = Path(temp)
        project_dir = temp_path / "project"
        project_dir.mkdir()
        fake_script = temp_path / "fake_worker.py"
        fake_script.write_text(fake_source, encoding="utf-8")
        real_config = ROOT / "config" / "config.json"
        real_config_before = (
            (real_config.read_bytes(), real_config.stat().st_mtime_ns)
            if real_config.is_file()
            else None
        )

        bridge = make_bridge()
        # Success job: verifies command construction, config/job isolation,
        # JSONL parsing and restartability.
        events = attach(bridge)
        job = PipelineJob(
            project_dir=str(project_dir),
            config_data={"mark": "isolated", "module": {}},
            pages=["p1.png", "p2.png"],
            task_mode="recognize",
            keep_work_dir=True,
            extra_env={"FAKE_WORKER_MODE": "success"},
        )
        assert bridge.start(job) is True
        assert wait_events(bridge, events)
        assert events["started"] == 1
        assert events["failed"] == [] and events["cancelled"] == 0
        assert len(events["finished"]) == 1
        summary = events["finished"][0]
        assert summary["completed"] == ["p1.png", "p2.png"]
        assert summary["configMark"] == "isolated"
        assert any(item.get("type") == "page" for item in events["progress"])
        assert any("fake worker plain stdout log" in line for line in events["log"])
        assert any("fake worker stderr note" in line for line in events["log"])
        work_dir = Path(bridge.work_dir)
        assert work_dir.is_dir() and work_dir != (ROOT / "config")
        assert Path(summary["configPath"]) == work_dir / "config.json"
        assert Path(summary["configPath"]) != real_config.resolve()
        job_spec = json.loads((work_dir / "job.json").read_text(encoding="utf-8"))
        assert job_spec["task_mode"] == "recognize"
        assert job_spec["cancel_flag"] == str(work_dir / "cancel.flag")
        assert json.loads(Path(summary["configPath"]).read_text(encoding="utf-8"))["mark"] == "isolated"
        assert bridge.is_running() is False
        shutil.rmtree(work_dir, ignore_errors=True)

        # Failure job: done failed -> failed signal, no success.
        bridge = make_bridge()
        events = attach(bridge)
        assert bridge.start(
            PipelineJob(
                project_dir=str(project_dir),
                config_data={"mark": "fail"},
                pages=["p1.png"],
                task_mode="recognize",
                extra_env={"FAKE_WORKER_MODE": "fail"},
            )
        )
        assert wait_events(bridge, events)
        assert events["finished"] == []
        assert events["failed"] == ["fake failure"]
        assert bridge.is_running() is False

        # Crash without done: process exit must be a failure with log tail.
        bridge = make_bridge()
        events = attach(bridge)
        assert bridge.start(
            PipelineJob(
                project_dir=str(project_dir),
                config_data={"mark": "crash"},
                pages=["p1.png"],
                task_mode="recognize",
                extra_env={"FAKE_WORKER_MODE": "crash"},
            )
        )
        assert wait_events(bridge, events)
        assert events["finished"] == []
        assert events["failed"] and "exited with code 3" in events["failed"][0]
        assert "about to crash" in events["failed"][0]
        assert bridge.is_running() is False

        # Cancellation: bridge writes cancel flag then kills after grace.
        bridge = make_bridge()
        events = attach(bridge)
        assert bridge.start(
            PipelineJob(
                project_dir=str(project_dir),
                config_data={"mark": "hang"},
                pages=["p1.png"],
                task_mode="recognize",
                extra_env={"FAKE_WORKER_MODE": "hang"},
            )
        )
        assert _pump_until(lambda: any(item.get("type") == "started" for item in events["progress"]))
        bridge.cancel()
        assert wait_events(bridge, events)
        assert events["cancelled"] == 1
        assert events["finished"] == [] and events["failed"] == []
        assert bridge.is_running() is False

        # Validation errors surface synchronously.
        try:
            bridge.start(PipelineJob(project_dir=str(temp_path / "missing"), config_data={}))
        except PipelineStartError:
            pass
        else:
            raise AssertionError("missing project should raise PipelineStartError")
        assert bridge.is_running() is False

        if real_config_before is not None:
            assert real_config.read_bytes() == real_config_before[0]
            assert real_config.stat().st_mtime_ns == real_config_before[1]

    passed.append("PipelineBridge QProcess protocol: success/fail/crash/cancel/isolation")


def _run_smoke_bridge_checks(passed: list[str]) -> None:
    _run_controller_state_machine_checks(passed)
    _run_fake_worker_checks(passed)


def run_smoke(args: argparse.Namespace) -> int:
    from PySide6.QtTest import QTest  # noqa: F401

    ctx = create_demo_context(
        ["--lang", args.lang] if args.lang else [],
        persist=False,
    )
    window = ctx.window
    if window is None:
        print("no QML window root object", file=sys.stderr)
        return 1
    window.show()
    window.requestActivate()
    ctx.theme.set_animation_enabled(False)
    _wait(300)
    window.grabWindow()
    _wait(120)

    snapshot_fields = (
        "keep_exist_textlines",
        "check_need_inpaint",
        "single_blk_translate_mode",
        "translate_source",
        "translate_target",
        "enable_detect",
        "enable_ocr",
        "enable_translate",
        "enable_inpaint",
        "llm_translate_context",
        "llm_story_context",
        "llm_prior_context_token_budget",
        "llm_glossary_path",
        "llm_glossary_mode",
        "render_after_pipeline",
        "textdetector",
        "ocr",
        "translator",
        "inpainter",
    )
    snapshot = {key: getattr(pcfg.module, key) for key in snapshot_fields}

    def restore_pcfg() -> None:
        for key, value in snapshot.items():
            setattr(pcfg.module, key, value)
        pcfg.module.update_finish_code()

    passed: list[str] = []
    controller = ctx.controller
    signals = {
        "start": 0,
        "cancel": 0,
        "stage": [],
        "module": [],
        "source": [],
        "target": [],
        "materials": 0,
        "finished": [],
        "failed": [],
        "cancelled": 0,
        "progress": [],
        "log": [],
    }
    controller.startRequested.connect(lambda: signals.__setitem__("start", signals["start"] + 1))
    controller.cancelRequested.connect(lambda: signals.__setitem__("cancel", signals["cancel"] + 1))
    controller.stageToggled.connect(lambda stage, checked: signals["stage"].append((stage, checked)))
    controller.moduleSelected.connect(lambda module_type, name: signals["module"].append((module_type, name)))
    controller.translateSourceChanged.connect(lambda value: signals["source"].append(value))
    controller.translateTargetChanged.connect(lambda value: signals["target"].append(value))
    controller.materialsRequested.connect(lambda: signals.__setitem__("materials", signals["materials"] + 1))
    controller.finished.connect(lambda summary: signals["finished"].append(summary))
    controller.failed.connect(lambda message: signals["failed"].append(message))
    controller.cancelled.connect(lambda: signals.__setitem__("cancelled", signals["cancelled"] + 1))
    controller.progress.connect(lambda payload: signals["progress"].append(payload))
    controller.logMessage.connect(lambda message: signals["log"].append(message))

    try:
        # 1. Initial state (recognize task, all pages).
        assert controller.property("taskMode") == "recognize"
        assert controller.property("canStart") is True
        assert bool(_find(window, "startButton").property("enabled")) is True
        assert "10" in str(_find(window, "summaryText").property("text"))
        assert _tr("PipelineRunDialog", "All pages") in str(_find(window, "summaryText").property("text"))
        assert controller.property("finishedCount") == 5
        assert _stage_row(controller, STAGE_DETECT)["rowVisible"] is True
        assert _stage_row(controller, STAGE_OCR)["rowVisible"] is True
        assert _stage_row(controller, STAGE_TRANSLATE)["rowVisible"] is False
        assert _stage_row(controller, STAGE_INPAINT)["rowVisible"] is False
        passed.append("initial recognize/all-pages state")

        # 2. Task modes limit visible stages and update summary/start label.
        for index, mode, button_source, visible_stages in (
            (1, "translate", "Start translation", {STAGE_TRANSLATE}),
            (2, "inpaint", "Start repair", {STAGE_INPAINT}),
            (3, "render", "Generate images", set()),
            (0, "recognize", "Start recognition", {STAGE_DETECT, STAGE_OCR}),
        ):
            controller.setTaskIndex(index)
            _wait(120)
            assert controller.property("taskMode") == mode
            for stage in (STAGE_DETECT, STAGE_OCR, STAGE_TRANSLATE, STAGE_INPAINT):
                assert _stage_row(controller, stage)["rowVisible"] is (stage in visible_stages)
            assert str(_find(window, "startButton").property("text")) == _tr(
                "PipelineRunDialog", button_source
            )
            if mode == "render":
                assert bool(_find(window, "renderOnlyHint").property("visible")) is True
                assert bool(_find(window, "moreOptionsButton").property("visible")) is False
                assert bool(_find(window, "renderAfterCheck").property("visible")) is False
                assert bool(_find(window, "overwriteCheck").property("visible")) is False
                assert controller.property("isRenderOnly") is True
            else:
                assert bool(_find(window, "renderOnlyHint").property("visible")) is False
                assert bool(_find(window, "renderAfterCheck").property("visible")) is True
            if mode == "translate":
                assert bool(_find(window, "overwriteCheck").property("visible")) is True
                assert bool(_find(window, "languageRow").property("visible")) is True
                assert controller.property("hasAdvancedOptions") is True
            else:
                assert bool(_find(window, "overwriteCheck").property("visible")) is False
        passed.append("task modes stage visibility/summary/start labels")

        # 3. Stage toggles via QTest (detect/OCR independent, start button gating).
        controller.setTaskIndex(0)
        _wait(100)
        _click(window, "stageToggle_textdetector")
        assert _stage_row(controller, STAGE_DETECT)["isChecked"] is False
        assert controller.property("hasAdvancedOptions") is False
        assert bool(_find(window, "moreOptionsButton").property("visible")) is False
        assert controller.property("canStart") is True  # OCR still on
        _click(window, "stageToggle_ocr")
        assert _stage_row(controller, STAGE_OCR)["isChecked"] is False
        assert controller.property("canStart") is False
        assert bool(_find(window, "startButton").property("enabled")) is False
        _click(window, "stageToggle_textdetector")
        assert controller.property("canStart") is True
        assert bool(_find(window, "moreOptionsButton").property("visible")) is True
        _click(window, "stageToggle_ocr")
        assert _stage_row(controller, STAGE_OCR)["isChecked"] is True
        assert any(stage == STAGE_OCR for stage, _ in signals["stage"])
        passed.append("stage QTest toggles + start button enable gating")

        # 4. Module selection updates pcfg + model + combo binding.
        model = controller.property("detectModules")
        module_rows = model.rows()
        sep_indices = [
            idx for idx, row in enumerate(module_rows) if row["separatorBefore"]
        ]
        assert sep_indices == [1], module_rows
        assert all(
            row["name"].lower().startswith("none")
            for row in module_rows[: sep_indices[0]]
        ), module_rows
        assert module_rows[sep_indices[0]]["tooltip"], module_rows
        assert not module_rows[0]["tooltip"], module_rows
        none_index = model.index_of_value("none")
        old_detector = pcfg.module.textdetector
        controller.selectModuleByIndex("textdetector", none_index)
        _wait(100)
        assert pcfg.module.textdetector == "none"
        assert ("textdetector", "none") in signals["module"]
        assert _stage_row(controller, STAGE_DETECT)["moduleName"] == "none"
        assert int(_find(window, "stageCombo_textdetector").property("currentIndex")) == none_index
        controller.setModuleSelection("textdetector", old_detector)
        _wait(80)
        assert int(_find(window, "stageCombo_textdetector").property("currentIndex")) == model.index_of_value(old_detector)
        passed.append("module selection writes pcfg and mirrors into QML selector")

        # 5. Advanced expand/collapse + keep-lines option via QTest.
        _click(window, "moreOptionsButton")
        assert controller.property("advancedExpanded") is True
        assert bool(_find(window, "advancedOptions").property("visible")) is True
        assert bool(_find(window, "keepLinesCheck").property("visible")) is True
        old_keep = pcfg.module.keep_exist_textlines
        _click(window, "keepLinesCheck")
        assert bool(pcfg.module.keep_exist_textlines) is (not old_keep)
        _click(window, "keepLinesCheck")
        assert bool(pcfg.module.keep_exist_textlines) is old_keep
        _click(window, "moreOptionsButton")
        assert controller.property("advancedExpanded") is False
        assert bool(_find(window, "advancedOptions").property("visible")) is False
        passed.append("More options expand/collapse + keep-existing-lines QTest")

        # 6. Translate advanced options (language, context, token, glossary) + inpaint option.
        controller.setTaskIndex(1)
        _wait(100)
        _click(window, "moreOptionsButton")  # expand (was collapsed in step 5)
        assert controller.property("advancedExpanded") is True
        assert bool(_find(window, "translateOptions").property("visible")) is True
        assert bool(_find(window, "materialsButton").property("visible")) is True

        old_history = bool(pcfg.module.llm_translate_context)
        _click(window, "historyCheck")
        assert bool(pcfg.module.llm_translate_context) is (not old_history)
        assert bool(_find(window, "tokenBudgetLabel").property("visible")) is (not old_history)
        _click(window, "historyCheck")
        assert bool(pcfg.module.llm_translate_context) is old_history

        _click(window, "glossaryCheck")
        assert controller.property("glossaryEnabled") is True
        assert bool(_find(window, "glossaryOptions").property("visible")) is True
        controller.setGlossaryPath("demo/glossary.json")
        _wait(80)
        assert pcfg.module.llm_glossary_path == "demo/glossary.json"
        assert controller.property("glossaryEnabled") is True
        assert controller.property("glossaryFileName") == "glossary.json"
        assert str(_find(window, "glossaryStatus").property("text")).endswith("glossary.json")
        _click(window, "glossaryCheck")
        assert controller.property("glossaryEnabled") is False
        assert bool(_find(window, "glossaryOptions").property("visible")) is False
        _click(window, "materialsButton")
        assert signals["materials"] == 1

        src_model = controller.property("sourceLanguages")
        english_index = src_model.index_of_value("English")
        assert english_index >= 0
        controller.setSourceLanguageIndex(english_index)
        _wait(80)
        assert pcfg.module.translate_source == "English"
        assert signals["source"][-1] == "English"
        assert int(_find(window, "sourceLanguageCombo").property("currentIndex")) == english_index
        tgt_model = controller.property("targetLanguages")
        controller.setTargetLanguageIndex(tgt_model.index_of_value("English"))
        assert pcfg.module.translate_target == "English"
        assert signals["target"][-1] == "English"

        controller.setSingleBlockModeIndex(1)
        assert pcfg.module.single_blk_translate_mode == "context"
        controller.setTokenBudget(8192)
        assert int(pcfg.module.llm_prior_context_token_budget) == 8192
        controller.setGlossaryModeIndex(1)
        assert pcfg.module.llm_glossary_mode == "all"

        controller.setTaskIndex(2)
        _wait(100)
        assert bool(_find(window, "inpaintOptions").property("visible")) is True
        old_skip = bool(pcfg.module.check_need_inpaint)
        _click(window, "skipSimpleCheck")
        assert bool(pcfg.module.check_need_inpaint) is (not old_skip)
        _click(window, "skipSimpleCheck")
        assert bool(pcfg.module.check_need_inpaint) is old_skip
        passed.append("translate context/glossary/language/mode/token + inpaint option")

        # 7. Page range / scope behavior via QTest + controller slots.
        controller.setTaskIndex(0)
        controller.setScope("all")
        _wait(100)
        _click(window, "scopeRangeButton")
        assert controller.property("scope") == "range"
        assert bool(_find(window, "pageRangeFrame").property("visible")) is True
        controller.setStartPage(3)
        controller.setEndPage(5)
        _wait(80)
        assert controller.page_filter() == DEMO_PAGE_NAMES[2:5]
        assert controller.property("selectedPageCount") == 3
        assert int(_find(window, "pageStartField").property("value")) == 3
        assert int(_find(window, "pageEndField").property("value")) == 5
        expected_range = _tr("PipelineRunDialog", "Page range: %1–%2").replace(
            "%1", "3"
        ).replace("%2", "5")
        assert expected_range in str(_find(window, "summaryText").property("text"))
        controller.setRange(2, 4)
        assert controller.page_filter() == DEMO_PAGE_NAMES[1:4]
        controller.setStartPage(9)
        assert controller.property("endPage") == 9

        _click(window, "scopeCurrentButton")
        controller.set_current_page("001.jpg")
        _wait(80)
        assert controller.page_filter() == ["001.jpg"]
        assert controller.property("selectedPageCount") == 1
        controller.set_current_page("missing.jpg")
        _wait(80)
        assert controller.page_filter() == []
        assert controller.property("canStart") is False
        assert bool(_find(window, "startButton").property("enabled")) is False
        controller.set_current_page("001.jpg")
        _wait(80)
        assert controller.property("canStart") is True
        _click(window, "scopeAllButton")
        assert controller.property("scope") == "all"
        assert controller.property("selectedPageCount") == len(DEMO_PAGE_NAMES)
        assert bool(_find(window, "pageRangeFrame").property("visible")) is False
        passed.append("page scope/range/pagination + current-page gating")

        # 8. Start / cancel boundary signals + local vs committed pcfg semantics.
        controller.setTaskIndex(1)
        controller.setScope("all")
        _wait(100)
        controller.setOverwriteExisting(True)
        controller.setRenderAfterPipeline(False)
        assert bool(_find(window, "renderAfterCheck").property("checked")) is False
        if bool(snapshot["render_after_pipeline"]):
            assert bool(pcfg.module.render_after_pipeline) is True  # not written until start
        _click(window, "startButton")
        assert signals["start"] == 1
        assert controller.property("lastAction") == "start"
        assert bool(_find(window, "statusText").property("visible")) is True
        assert str(_find(window, "statusText").property("text")).startswith(
            _tr("RunPipelineDialog", "Run")
        )
        assert bool(pcfg.module.render_after_pipeline) is False
        assert bool(pcfg.module.enable_translate) is True
        assert bool(pcfg.module.enable_detect) is False
        assert bool(pcfg.module.enable_ocr) is False
        assert bool(pcfg.module.enable_inpaint) is False
        assert bool(_find(window, "startButton").property("enabled")) is False
        assert _pump_until(lambda: not controller.property("isRunning"))
        assert controller.property("runState") == "succeeded"
        assert len(signals["finished"]) == 1
        assert signals["finished"][0].get("taskMode") == "translate"
        assert signals["failed"] == []
        assert controller.property("progressFraction") == 1.0
        assert bool(_find(window, "runProgressPanel").property("visible")) is True
        assert bool(_find(window, "startButton").property("enabled")) is True
        passed.append("dry-run start executes worker bridge and succeeds")

        stages_after_translate = {
            key: bool(getattr(pcfg.module, key))
            for key in ("enable_detect", "enable_ocr", "enable_translate", "enable_inpaint")
        }
        controller.setTaskIndex(3)
        _wait(100)
        controller.setRenderAfterPipeline(True)
        _click(window, "startButton")
        assert signals["start"] == 2
        assert _pump_until(lambda: not controller.property("isRunning"))
        assert controller.property("runState") == "succeeded"
        assert len(signals["finished"]) == 2
        assert signals["finished"][-1].get("taskMode") == "render"
        for key, value in stages_after_translate.items():
            assert bool(getattr(pcfg.module, key)) is value  # render-only leaves pcfg untouched
        assert bool(pcfg.module.render_after_pipeline) is False

        _click(window, "closeButton")
        assert signals["cancel"] == 1
        assert controller.property("lastAction") == "cancel"
        assert str(_find(window, "statusText").property("text")) == _tr("RunPipelineDialog", "Close")
        passed.append("start/cancel controller boundary + pcfg commit semantics")

        # 9. Failure feedback in the dialog (never disguised as success).
        controller.set_bridge(DryRunPipelineBridge(fail_message="simulated failure", hold_ms=1))
        controller.setTaskIndex(0)
        controller.setScope("all")
        _wait(100)
        _click(window, "startButton")
        assert _pump_until(lambda: not controller.property("isRunning"))
        assert controller.property("runState") == "failed"
        assert controller.property("errorMessage") == "simulated failure"
        assert controller.property("progressFraction") == 0.0
        error_item = _find(window, "runErrorText")
        assert bool(error_item.property("visible")) is True
        assert "simulated failure" in str(error_item.property("text"))
        assert str(_find(window, "statusText").property("text")).startswith(
            _tr("RunPipelineDialog", "Run")
        )
        passed.append("dialog failure feedback rejects fake success")

        # 9b. Preflight confirmation dialog: clear-results prompt via Start,
        #     Cancel keeps idle, Confirm proceeds to the dry-run worker.
        controller.set_bridge(DryRunPipelineBridge(step_ms=5))
        controller.setTaskIndex(0)
        controller.setScope("all")
        controller.setKeepExistingLines(False)
        controller.set_project_state(
            "demo_project",
            DEMO_PAGE_NAMES,
            "001.jpg",
            progress_codes=DEMO_PROGRESS_CODES,
            has_existing_blocks=True,
        )
        _wait(80)
        starts_before_preflight = signals["start"]
        _click(window, "startButton")
        _wait(100)
        assert controller.property("preflightVisible") is True
        assert signals["start"] == starts_before_preflight
        assert str(controller.property("preflightConfirmText")) == _tr("MainWindow", "Run")
        assert _tr("MainWindow", "Run will clear previous results. Continue?") in str(
            controller.property("preflightMessage")
        )
        preflight_dialog = _find(window, "runPreflightDialog")
        assert bool(preflight_dialog.property("opened")) is True
        _click(window, "runPreflightCancel")
        _wait(120)
        assert controller.property("preflightVisible") is False
        assert signals["start"] == starts_before_preflight
        _click(window, "startButton")
        _wait(100)
        assert controller.property("preflightVisible") is True
        _click(window, "runPreflightConfirm")
        _wait(120)
        assert signals["start"] == starts_before_preflight + 1
        assert _pump_until(lambda: not controller.property("isRunning"))
        assert controller.property("runState") == "succeeded"
        passed.append("preflight clear-results dialog cancel/confirm")

        # 10. Bridge/controller state machine + QProcess protocol checks.
        _run_smoke_bridge_checks(passed)

        if ctx.warnings:
            print("QML warnings:\n" + "\n".join(ctx.warnings), file=sys.stderr)
            return 1
        for line in passed:
            print(f"PASS {line}")
        print(f"SMOKE OK ({len(passed)} groups, 0 QML warnings)")
        return 0
    except Exception as exc:
        import traceback

        traceback.print_exc()
        print(f"SMOKE FAILED: {exc}", file=sys.stderr)
        if ctx.warnings:
            print("QML warnings:\n" + "\n".join(ctx.warnings), file=sys.stderr)
        return 1
    finally:
        restore_pcfg()


def run_real_smoke(args: argparse.Namespace) -> int:
    """One lightweight real worker call on an isolated demo project copy."""
    import hashlib

    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    demo_src = ROOT / "tmp" / "mainshell_agent" / "demo_project"
    candidates = sorted(demo_src.glob("imgtrans_*.json")) if demo_src.is_dir() else []
    project_json = candidates[0] if candidates else demo_src / "imgtrans_proj.json"
    if not project_json.is_file():
        print(f"real smoke: demo project not found: {project_json}", file=sys.stderr)
        return 1

    original_project = project_json.read_bytes()
    real_config = ROOT / "config" / "config.json"
    config_before = (
        (real_config.read_bytes(), real_config.stat().st_mtime_ns)
        if real_config.is_file()
        else None
    )
    project_data = json.loads(original_project.decode("utf-8"))
    page_names = list(project_data.get("pages", {}).keys())
    if not page_names:
        print("real smoke: demo project has no pages", file=sys.stderr)
        return 1
    first_page = page_names[0]

    config = json.loads(json_dump_program_config(pcfg))
    module = config.setdefault("module", {})
    module.update(
        {
            "textdetector": "none",
            "ocr": "none_ocr",
            "translator": "None",
            "inpainter": "none",
            "enable_detect": True,
            "enable_ocr": True,
            "enable_translate": False,
            "enable_inpaint": False,
            "keep_exist_textlines": False,
            "render_after_pipeline": True,
            "check_need_inpaint": False,
        }
    )

    bridge = PipelineBridge(repo_root=ROOT)
    events = {"progress": [], "log": [], "finished": [], "failed": [], "cancelled": 0}
    bridge.progress.connect(lambda payload: events["progress"].append(payload))
    bridge.logMessage.connect(lambda message: events["log"].append(message))
    bridge.finished.connect(lambda summary: events["finished"].append(summary))
    bridge.failed.connect(lambda message: events["failed"].append(message))
    bridge.cancelled.connect(lambda: events.__setitem__("cancelled", events["cancelled"] + 1))

    job = PipelineJob(
        project_dir=str(demo_src),
        config_data=config,
        pages=[first_page],
        task_mode="recognize",
        render_after_pipeline=True,
        copy_project=True,
        keep_work_dir=True,
        cpu=True,
    )
    try:
        bridge.start(job)
    except Exception as exc:
        print(f"real smoke: start failed: {exc}", file=sys.stderr)
        return 1
    finished = _pump_until(
        lambda: not bridge.is_running()
        and bool(events["finished"] or events["failed"] or events["cancelled"]),
        timeout_ms=120000,
    )
    work_dir = Path(bridge.work_dir)
    if not finished or not events["finished"]:
        if bridge.is_running():
            bridge.cancel()
            bridge.wait_for_finished(2000)
        detail = "\n".join(events["log"][-15:]) or "\n".join(bridge.log_tail(15))
        print(f"real smoke: worker did not succeed: {events['failed'] or detail}", file=sys.stderr)
        return 1
    summary = events["finished"][0]
    try:
        if summary.get("completed") != [first_page]:
            print(f"real smoke: unexpected completed pages: {summary.get('completed')}", file=sys.stderr)
            return 1
        result_dir = Path(summary.get("resultDir", ""))
        result_files = list(result_dir.glob(first_page.rsplit(".", 1)[0] + ".*")) if result_dir.is_dir() else []
        if not result_files:
            print(f"real smoke: no result image produced in {result_dir}", file=sys.stderr)
            return 1
        if project_json.read_bytes() != original_project:
            print("real smoke: source project was modified despite copy_project", file=sys.stderr)
            return 1
        if config_before is not None and (
            real_config.read_bytes() != config_before[0]
            or real_config.stat().st_mtime_ns != config_before[1]
        ):
            print("real smoke: real config/config.json changed", file=sys.stderr)
            return 1
        phases = [
            item.get("phase")
            for item in events["progress"]
            if item.get("type") == "phase" and item.get("state") == "done"
        ]
        print(
            "REAL WORKER SMOKE OK:",
            first_page,
            "phases=", sorted(set(phases)),
            "result=", result_files[0].name,
            "elapsed=", summary.get("elapsed"),
            "sha256(project)=", hashlib.sha256(original_project).hexdigest()[:12],
        )
        return 0
    finally:
        if work_dir.is_dir():
            import shutil

            shutil.rmtree(work_dir, ignore_errors=True)
        del app


def main(argv: list[str] | None = None) -> int:
    if os.name == "nt" and os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    args = _parse_args(argv)
    if args.real_smoke:
        return run_real_smoke(args)
    if args.smoke:
        return run_smoke(args)
    if args.screenshot is not None:
        return run_screenshots(args)
    from utils.config import load_config

    load_config()
    ctx = create_demo_context(argv)
    window = ctx.window
    if window is not None:
        window.show()
    if ctx.warnings:
        print("\n".join(ctx.warnings), file=sys.stderr)
    return ctx.app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
