"""Standalone PySide6/QML entry point for the main-window shell POC.

Usage::

    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe \
        -m ui_qml.main_window_demo --lang zh_CN

    # screenshots (light/dark + selected block/right panel)
    ... -m ui_qml.main_window_demo --lang zh_CN \
        --screenshot-dir tmp/mainshell_agent

    # automated QTest interaction smoke
    ... -m ui_qml.main_window_demo --lang zh_CN --smoke

No legacy ``ui/`` widget module is imported; only ``utils.config.pcfg`` and
``utils.design_tokens`` (via ThemeBridge/SettingsController) are shared.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QEventLoop,
    QObject,
    QPoint,
    QPointF,
    QProcess,
    QTimer,
    QTranslator,
    QUrl,
    Qt,
    Signal,
)
from PySide6.QtGui import QCursor, QFont, QGuiApplication, QMouseEvent, QWheelEvent
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterSingletonInstance, qmlRegisterType
from PySide6.QtQuick import QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle

from utils.config import pcfg

from .main_window_controller import (
    BlockTextProvider,
    MainWindowController,
    MaskImageProvider,
    PageListModel,
    ProjectImageProvider,
    TextBlockModel,
    ThumbnailProvider,
)
from .nav_model import NavItemModel
from .run_pipeline_controller import (
    DEFAULT_SOURCE_LANGUAGES,
    DEFAULT_TARGET_LANGUAGES,
    RunPipelineController,
)
from .settings_app import AppController
from .settings_controller import SettingsController
from .settings_llm import LlmProfileController
from .settings_models import ModelsController
from .settings_pipeline import PipelineController
from .settings_project import ProjectController
from .settings_quickmenus import QuickMenusController
from .settings_shortcuts import ShortcutsController
from .settings_typesetting import FontExclusionController, TypesettingController
from .settings_workbench import WorkbenchController
from .theme_bridge import ThemeBridge
from .typing_prototype_controller import TypingPrototypeBridge
from .window_chrome import enable_window_shadow

ROOT = Path(__file__).resolve().parent.parent
QML_DIR = ROOT / "qml"
QML_ENTRY = QML_DIR / "MainWindow.qml"
SETTINGS_QML = QML_DIR / "SettingsWindow.qml"
PIPELINE_QML = QML_DIR / "pipeline" / "RunPipelineDialog.qml"
ABOUT_QML = QML_DIR / "dialogs" / "AboutDialog.qml"
NORMALIZE_QML = QML_DIR / "dialogs" / "NormalizeBreaksDialog.qml"
ALIGN_QML = QML_DIR / "dialogs" / "WholeBookAlignDialog.qml"
PATH_REORDER_QML = QML_DIR / "dialogs" / "PathReorderDialog.qml"
PAIR_NO_TEXT_QML = QML_DIR / "dialogs" / "PairNoTextDialog.qml"
WORKBENCH_MERGE_QML = QML_DIR / "dialogs" / "WorkbenchMergeDialog.qml"
WORKBENCH_SIMPLE_QML = QML_DIR / "dialogs" / "WorkbenchSimpleInpaintDialog.qml"
COLOR_PALETTE_QML = QML_DIR / "dialogs" / "ColorPaletteDialog.qml"
TRANSLATION_PREP_QML = QML_DIR / "dialogs" / "TranslationPrepDialog.qml"
FONT_STYLE_QML = QML_DIR / "dialogs" / "FontStyleManagerDialog.qml"
TRANSLATE_DIR = ROOT / "translate"
DEMO_DIR = ROOT / "tmp" / "mainshell_agent" / "demo_project"


@dataclass
class MainWindowContext:
    app: QGuiApplication
    engine: QQmlApplicationEngine
    theme: ThemeBridge
    settings: SettingsController
    controller: MainWindowController
    image_provider: ProjectImageProvider
    thumbnail_provider: ThumbnailProvider
    block_text_provider: BlockTextProvider
    mask_provider: MaskImageProvider | None = None
    translator: QTranslator | None = None
    warnings: list[str] = field(default_factory=list)
    window_ref: QQuickWindow | None = None
    extra_controllers: list[object] = field(default_factory=list)
    run_pipeline: RunPipelineController | None = None
    shortcuts: ShortcutsController | None = None
    quick_menus: QuickMenusController | None = None
    typesetting: TypesettingController | None = None
    fonts: FontExclusionController | None = None

    def find_child_window(self, object_name: str) -> QQuickWindow | None:
        for root in self.engine.rootObjects():
            if isinstance(root, QQuickWindow) and root.objectName() == object_name:
                return root
        return None

    @property
    def window(self) -> QQuickWindow | None:
        if self.window_ref is not None:
            return self.window_ref
        roots = self.engine.rootObjects()
        return roots[0] if roots and isinstance(roots[0], QQuickWindow) else None


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PySide6/QML main-window shell POC")
    parser.add_argument("--lang", default=None, choices=("zh_CN", "English"), help="UI language")
    parser.add_argument("--dark", action="store_true")
    parser.add_argument("--no-persist", action="store_true", help="Never save config (default)")
    parser.add_argument(
        "--demo-data",
        default=None,
        help="Project directory or JSON path; omitted = generate synthetic demo under tmp/",
    )
    parser.add_argument("--screenshot-dir", default=None, help="Render light/dark screenshots and exit")
    parser.add_argument("--smoke", action="store_true", help="Run QTest interaction checks and exit")
    return parser.parse_args(argv)


def _install_translator(app: QGuiApplication, lang: str) -> QTranslator | None:
    if lang not in ("zh_CN",):
        return None
    translator = QTranslator(app)
    if translator.load(lang, str(TRANSLATE_DIR)):
        app.installTranslator(translator)
        return translator
    return None


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def create_main_window_context(
    argv: list[str] | None = None,
    *,
    persist: bool = False,
    lang: str | None = None,
    data_dir: str | None = None,
    dark: bool | None = None,
    show: bool = True,
) -> MainWindowContext:
    """Build the QGuiApplication, singletons, providers and load MainWindow.qml."""
    args = _parse_args(list(argv or []))
    if not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        QQuickStyle.setStyle("Basic")
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    chosen_lang = lang or args.lang or str(getattr(pcfg, "display_lang", "English"))
    translator = _install_translator(app, chosen_lang)

    theme = ThemeBridge()
    app.setFont(QFont(theme.fontFamily))
    settings = SettingsController(theme, persist=persist)
    chosen_dark = dark if dark is not None else bool(args.dark)
    if chosen_dark:
        settings.setDarkMode(True)

    controller = MainWindowController(theme, persist=persist)
    target = data_dir if data_dir is not None else args.demo_data
    project_path: Path
    if target:
        candidate = Path(target)
        if not candidate.exists() and target == "demo":
            candidate = DEMO_DIR
        if not candidate.exists():
            MainWindowController.generate_demo_project(candidate)
        project_path = candidate
    else:
        MainWindowController.generate_demo_project(DEMO_DIR)
        project_path = DEMO_DIR
    if not controller.load_project(str(project_path)):
        raise RuntimeError(f"Could not load project: {project_path} ({controller.statusMessage})")

    # Page controllers back the QML SettingsWindow when it is opened from the main shell.
    nav_model = NavItemModel()
    project = ProjectController(persist=persist)
    typesetting = TypesettingController(persist=persist)
    fonts = FontExclusionController(persist=persist)
    controller.attach_font_controller(fonts)
    app_settings = AppController(persist=persist)
    workbench = WorkbenchController(persist=persist)
    models = ModelsController(persist=persist)
    settings_pipeline = PipelineController(persist=persist)
    llm = LlmProfileController(persist=persist)
    shortcuts = ShortcutsController(persist=persist)
    quick_menus = QuickMenusController(persist=persist)
    llm.profilesChanged.connect(settings_pipeline.refreshProfiles)

    page_names = [page.name for page in controller._pages]
    run_pipeline = RunPipelineController(
        persist=persist,
        page_names=page_names,
        current_page=controller.currentPageName,
        progress_codes=[0] * len(page_names),
        project_directory=controller.projectPath,
        supported_src_list=DEFAULT_SOURCE_LANGUAGES,
        supported_tgt_list=DEFAULT_TARGET_LANGUAGES,
        has_existing_blocks=any(page.blocks for page in controller._pages),
    )
    run_pipeline.set_translator_metadata(
        str(pcfg.module.translate_source),
        str(pcfg.module.translate_target),
        DEFAULT_SOURCE_LANGUAGES,
        DEFAULT_TARGET_LANGUAGES,
    )

    qmlRegisterSingletonInstance(ThemeBridge, "Ballons.Backend", 1, 0, "ThemeBridge", theme)
    qmlRegisterSingletonInstance(SettingsController, "Ballons.Backend", 1, 0, "Settings", settings)
    qmlRegisterSingletonInstance(NavItemModel, "Ballons.Backend", 1, 0, "NavModel", nav_model)
    for cls, name, obj in (
        (ProjectController, "SettingsProject", project),
        (TypesettingController, "SettingsTypesetting", typesetting),
        (FontExclusionController, "SettingsFonts", fonts),
        (AppController, "SettingsApp", app_settings),
        (WorkbenchController, "SettingsWorkbench", workbench),
        (ModelsController, "SettingsModels", models),
        (PipelineController, "SettingsPipeline", settings_pipeline),
        (LlmProfileController, "SettingsLlm", llm),
        (ShortcutsController, "SettingsShortcuts", shortcuts),
        (QuickMenusController, "SettingsQuickMenus", quick_menus),
    ):
        qmlRegisterSingletonInstance(cls, "Ballons.Backend", 1, 0, name, obj)
    qmlRegisterSingletonInstance(
        RunPipelineController, "Ballons.Pipeline", 1, 0, "Pipeline", run_pipeline
    )
    qmlRegisterSingletonInstance(
        MainWindowController, "Ballons.Shell", 1, 0, "MainWindow", controller
    )
    qmlRegisterSingletonInstance(PageListModel, "Ballons.Shell", 1, 0, "Pages", controller.pages_model)
    qmlRegisterSingletonInstance(TextBlockModel, "Ballons.Shell", 1, 0, "Blocks", controller.blocks_model)
    prototype_bridge = TypingPrototypeBridge(controller)
    qmlRegisterSingletonInstance(
        TypingPrototypeBridge, "Ballons.Prototype", 1, 0, "Prototype", prototype_bridge
    )
    # QQmlEngine takes ownership of image providers; keep Python wrappers alive
    # only through the context/dataclass until the engine is destroyed.
    image_provider = ProjectImageProvider(controller)
    thumbnail_provider = ThumbnailProvider(controller)
    block_text_provider = BlockTextProvider(controller)
    mask_provider = MaskImageProvider(controller)

    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda items: warnings.extend(item.toString() for item in items))
    engine.addImportPath(str(QML_DIR))
    engine.addImageProvider("project", image_provider)
    engine.addImageProvider("thumb", thumbnail_provider)
    engine.addImageProvider("blocktext", block_text_provider)
    engine.addImageProvider("mask", mask_provider)
    engine.load(QUrl.fromLocalFile(str(QML_ENTRY)))
    if not engine.rootObjects():
        raise RuntimeError("Could not load MainWindow.qml:\n" + "\n".join(warnings))

    context = MainWindowContext(
        app=app,
        engine=engine,
        theme=theme,
        settings=settings,
        controller=controller,
        image_provider=image_provider,
        thumbnail_provider=thumbnail_provider,
        block_text_provider=block_text_provider,
        mask_provider=mask_provider,
        translator=translator,
        warnings=warnings,
        extra_controllers=[
            nav_model, project, typesetting, fonts, app_settings, workbench,
            models, settings_pipeline, llm, shortcuts, quick_menus,
            prototype_bridge,
        ],
        run_pipeline=run_pipeline,
        shortcuts=shortcuts,
        quick_menus=quick_menus,
        typesetting=typesetting,
        fonts=fonts,
    )
    window = context.window
    context.window_ref = window
    controller.attach_window(window)
    controller.attach_settings(settings)

    def _show_child_window(path: Path, object_name: str) -> QQuickWindow | None:
        existing = context.find_child_window(object_name)
        if existing is not None:
            existing.show()
            existing.raise_()
            existing.requestActivate()
            return existing
        before = len(engine.rootObjects())
        engine.load(QUrl.fromLocalFile(str(path)))
        roots = engine.rootObjects()
        found = context.find_child_window(object_name)
        if found is None and len(roots) > before and isinstance(roots[-1], QQuickWindow):
            found = roots[-1]
        if found is not None:
            found.show()
            found.raise_()
            found.requestActivate()
        return found

    def _sync_pipeline_project() -> None:
        names = [page.name for page in controller._pages]
        project_json = controller._project_json if isinstance(controller._project_json, dict) else {}
        info = project_json.get("image_info") if isinstance(project_json.get("image_info"), dict) else {}
        codes = []
        for name in names:
            entry = info.get(name) if isinstance(info.get(name), dict) else {}
            try:
                codes.append(int(entry.get("finish_code", 0) or 0))
            except (TypeError, ValueError):
                codes.append(0)
        run_pipeline.set_project_state(
            controller.projectPath,
            names,
            controller.currentPageName,
            progress_codes=codes,
            has_existing_blocks=any(page.blocks for page in controller._pages),
        )

    settings_visibility_hooked: set[int] = set()

    def _on_settings_visibility(win: QQuickWindow) -> None:
        if not win.isVisible() and controller.configPanelOpen:
            controller.setConfigPanelOpen(False)

    def _on_action(action_id: str) -> None:
        if action_id == "config_panel":
            if controller.configPanelOpen:
                win = _show_child_window(SETTINGS_QML, "settingsWindow")
                if win is not None and id(win) not in settings_visibility_hooked:
                    settings_visibility_hooked.add(id(win))
                    win.visibleChanged.connect(lambda _visible, w=win: _on_settings_visibility(w))
            else:
                existing = context.find_child_window("settingsWindow")
                if existing is not None:
                    existing.hide()
        elif action_id == "run":
            _sync_pipeline_project()
            run_pipeline.sync_runtime_options()
            _show_child_window(PIPELINE_QML, "runPipelineWindow")
        elif action_id == "about":
            _show_child_window(ABOUT_QML, "aboutWindow")
        elif action_id == "normalize_breaks":
            _show_child_window(NORMALIZE_QML, "normalizeBreaksWindow")
        elif action_id == "whole_book_align":
            _show_child_window(ALIGN_QML, "wholeBookAlignWindow")
        elif action_id == "path_reorder":
            _show_child_window(PATH_REORDER_QML, "pathReorderWindow")
        elif action_id == "pair_no_text":
            _show_child_window(PAIR_NO_TEXT_QML, "pairNoTextWindow")
        elif action_id == "workbench_merge":
            controller.planWorkbenchMerge()
            _show_child_window(WORKBENCH_MERGE_QML, "workbenchMergeWindow")
        elif action_id == "workbench_simple_inpaint":
            controller.planWorkbenchSimpleInpaint()
            _show_child_window(WORKBENCH_SIMPLE_QML, "workbenchSimpleInpaintWindow")
        elif action_id == "workbench_fg_palette":
            _show_child_window(COLOR_PALETTE_QML, "colorPaletteWindow")
        elif action_id == "workbench_translation_prep":
            controller.loadTranslationPrep()
            _show_child_window(TRANSLATION_PREP_QML, "translationPrepWindow")
        elif action_id == "font_style_manager":
            _show_child_window(FONT_STYLE_QML, "fontStyleManagerWindow")

    def _on_pipeline_cancel() -> None:
        if run_pipeline.isRunning:
            return
        existing = context.find_child_window("runPipelineWindow")
        if existing is not None:
            existing.hide()

    def _on_pipeline_start_requested() -> None:
        # The worker reads the project from disk, so commit local edits first.
        if controller.projectPath:
            controller.saveProject()

    def _on_pipeline_finished(summary) -> None:
        data = summary if isinstance(summary, dict) else {}
        target = str(data.get("projectDir") or controller.projectPath or "")
        if not run_pipeline.copyProject and target and Path(target).exists():
            controller.loadProject(target)
        _sync_pipeline_project()
        names = [page.name for page in controller._pages]
        done = {
            str(name)
            for key in ("completed", "skipped")
            for name in (data.get(key) or [])
        }
        if names and done:
            run_pipeline.set_project_state(
                controller.projectPath,
                names,
                controller.currentPageName,
                finished_pages=[name in done for name in names],
                has_existing_blocks=any(page.blocks for page in controller._pages),
            )

    def _on_pipeline_failed(message: str) -> None:
        controller.setStatus(str(message or ""))

    def _on_pipeline_cancelled() -> None:
        controller.setStatus(QCoreApplication.translate("PipelineTasks", "Cancelled"))

    controller.projectPathChanged.connect(
        lambda: run_pipeline.set_project_dir(controller.projectPath)
    )
    controller.actionRequested.connect(_on_action)
    settings.clipTextOverflowChanged.connect(controller.onClipTextOverflowChanged)
    # Live shortcut / quick-menu edits from the settings window.
    shortcuts.shortcutsEdited.connect(controller.refreshShortcuts)
    for signal in (
        quick_menus.menusChanged,
        quick_menus.previewChanged,
        quick_menus.currentChanged,
        quick_menus.conflictChanged,
    ):
        signal.connect(controller.refreshPieMenus)
    # Typesetting switches that affect existing block rendering invalidate
    # the cached block textures immediately.
    for signal in (
        typesetting.punctuationPositionChanged,
        typesetting.compactPunctuationChanged,
        typesetting.halfwidthCornerBracketsChanged,
        typesetting.halfwidthHorizontalChanged,
        typesetting.bubbleMarginChanged,
        # Legacy projects resolve their auto-follow stroke paint while
        # painting, so toggling this switch must rebuild cached textures.
        typesetting.strokeAutoFollowChanged,
    ):
        signal.connect(controller.onTextRenderConfigChanged)
    run_pipeline.cancelRequested.connect(_on_pipeline_cancel)
    run_pipeline.startRequested.connect(_on_pipeline_start_requested)
    run_pipeline.finished.connect(_on_pipeline_finished)
    run_pipeline.failed.connect(_on_pipeline_failed)
    run_pipeline.cancelled.connect(_on_pipeline_cancelled)
    def _on_pipeline_state_changed() -> None:
        if run_pipeline.isRunning:
            controller._reset_bubble_edit()

    run_pipeline.stateChanged.connect(_on_pipeline_state_changed)

    # ── settings host boundaries ──────────────────────────────
    # Pipeline module actions (flush/pushbtn) run in SettingsPipeline's own
    # isolated worker bridge when no host handles them, so leave those signals
    # unconnected here instead of reporting a blanket failure.
    def _on_unload_models() -> None:
        models.reportUnloadResult(True)

    def _on_apply_tcy() -> None:
        changed = controller.applyAutoTateChuYoko()
        typesetting.reportApplyResult(True)
        controller.setStatus(
            QCoreApplication.translate("MainWindow", "Applied to %1 block(s).")
            .replace("%1", str(changed))
            if changed
            else QCoreApplication.translate("MainWindow", "No blocks changed.")
        )

    def _on_restart_requested() -> None:
        args = ["-m", "ui_qml", *sys.argv[1:]]
        if QProcess.startDetached(sys.executable, args, os.getcwd()):
            app.quit()

    models.unloadModelsRequested.connect(_on_unload_models)
    models.setUnloadCallback(lambda: True)
    typesetting.autoTateChuYokoRequested.connect(_on_apply_tcy)
    app_settings.restartRequested.connect(_on_restart_requested)

    if window is not None and show:
        window.show()
        enable_window_shadow(window)
    return context


# ── interaction helpers (QML item lookup + synthetic mouse input) ──


def find_item(window: QQuickWindow, object_name: str):
    from PySide6.QtCore import QObject as _QObject

    found = window.findChild(_QObject, object_name)
    if found is not None:
        return found
    return find_visual_item(window, object_name)


def find_visual_item(window: QQuickWindow, object_name: str):
    """Find a QML item by objectName through the QQuickItem visual tree.

    ListView/Repeater delegates are visual children rather than QObject
    children of the window, so ``findChild(QObject, ...)`` cannot see them.
    BFS keeps document order (first list row first) for repeated delegate
    objectNames such as per-row text editors.
    """
    try:
        root = window.contentItem()
    except Exception:
        root = None
    if root is None:
        return None
    queue = [root]
    index = 0
    while index < len(queue):
        item = queue[index]
        index += 1
        if item.objectName() == object_name:
            return item
        try:
            queue.extend(item.childItems())
        except Exception:
            pass
    return None


def find_block_editor(window: QQuickWindow, object_name: str, block_id: int):
    """Find the per-row editor delegate for a specific block id."""
    try:
        root = window.contentItem()
    except Exception:
        root = None
    if root is None:
        return None
    queue = [root]
    index = 0
    while index < len(queue):
        item = queue[index]
        index += 1
        try:
            raw_block_id = item.property("blockId")
            if (
                item.objectName() == object_name
                and raw_block_id is not None
                and int(raw_block_id) == int(block_id)
            ):
                return item
        except Exception:
            pass
        try:
            queue.extend(item.childItems())
        except Exception:
            pass
    return None


def force_frame(window) -> None:
    # Headless CI/desktop sessions may not tick a visible frameless window's
    # render loop without an explicit frame request; grabbing forces polish.
    window.grabWindow()
    _wait(80)


def item_scene_center(item) -> QPointF:
    from PySide6.QtCore import QPointF as _QPointF

    return item.mapToScene(_QPointF(item.property("width") / 2.0, item.property("height") / 2.0))


def _mouse_event(kind, local: QPointF, button, buttons, modifiers=Qt.KeyboardModifier.NoModifier):
    global_pos = local + QPointF(0, 0)
    return QMouseEvent(kind, local, global_pos, button, buttons, modifiers)


def wait_for_image(ctx: MainWindowContext, timeout_ms: int = 4000) -> bool:
    deadline = timeout_ms
    while deadline > 0:
        index = ctx.controller.currentPageIndex
        if ctx.controller.cached_page_image("base", index) is not None:
            _wait(80)
            return True
        _wait(50)
        deadline -= 50
    return False


def take_screenshots(ctx: MainWindowContext, out_dir: Path) -> list[str]:
    window = ctx.window
    if window is None:
        raise RuntimeError("no window")
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx.controller.setTextEditMode(True)
    if ctx.controller.pageCount > 0:
        ctx.controller.selectBlockOnly(0)
    ctx.controller.setPageListVisible(True)
    ctx.controller.setOriginalCompare(0)
    wait_for_image(ctx)
    ctx.controller.requestFitToWindow()
    _wait(350)
    results: list[str] = []
    old_animation = ctx.theme.animationEnabled
    ctx.theme.set_animation_enabled(False)
    for label, dark in (("light", False), ("dark", True)):
        ctx.settings.setDarkMode(dark)
        _wait(250)
        image = window.grabWindow()
        if image.isNull():
            raise RuntimeError(f"{label}: grabWindow returned null")
        target = out_dir / f"{label}.png"
        if not image.save(str(target)):
            raise RuntimeError(f"failed to save {target}")
        results.append(f"{target} ({image.width()}x{image.height()})")
    ctx.theme.set_animation_enabled(old_animation)
    print("screenshots:", ", ".join(results))
    if ctx.warnings:
        raise RuntimeError("QML warnings:\n" + "\n".join(ctx.warnings))
    return results


def _click_item(window, item, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
    from PySide6.QtTest import QTest

    center = item_scene_center(item)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, modifiers, QPoint(round(center.x()), round(center.y())))
    _wait(120)


def _click_qml(window, item, local_point: QPointF, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
    from PySide6.QtTest import QTest

    scene = item.mapToScene(local_point)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, modifiers, QPoint(round(scene.x()), round(scene.y())))
    _wait(120)


class _InpaintHoldBridge(QObject):
    """Deterministic interactive-inpaint bridge for smoke tests."""

    started = Signal(str)
    stageChanged = Signal(str)
    finished = Signal(object)
    runningChanged = Signal(bool)
    logMessage = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.jobs: list[dict] = []

    def run(self, job) -> bool:
        self.jobs.append(dict(job or {}))
        page = str((job or {}).get("page_name") or "")
        self.runningChanged.emit(True)
        self.started.emit(page)
        return True

    def finish(self, ok: bool, result=None, error: str = "", cancelled: bool = False) -> None:
        self.runningChanged.emit(False)
        self.finished.emit(
            {
                "ok": bool(ok),
                "result": dict(result or {}),
                "error": str(error or ""),
                "cancelled": bool(cancelled),
            }
        )


def run_smoke(ctx: MainWindowContext) -> int:
    from PySide6.QtTest import QTest

    window = ctx.window
    controller = ctx.controller
    if window is None:
        print("no root window", file=sys.stderr)
        return 1
    QTest.qWaitForWindowExposed(window)
    wait_for_image(ctx)
    _wait(150)
    # Keep panel width transitions instant for coordinate-based clicks; the
    # runtime theme check below enables animations explicitly.
    ctx.theme.set_animation_enabled(False)

    results: list[str] = []
    checks: list[tuple[str, bool]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, ok))
        results.append(f"{'PASS' if ok else 'FAIL'} {name}{(': ' + detail) if detail else ''}")

    def section_open(key: str) -> bool:
        overlay = find_item(window, "typingSectionOverlay")
        if overlay is None:
            return False
        opened = overlay.property("openSections")
        try:
            opened = opened.toVariant()
        except Exception:
            pass
        if not isinstance(opened, (list, tuple)):
            return False
        return any(str(item) == key for item in opened)

    # 1. project / title / page list model
    check("project loaded", controller.pageCount == 3, f"pages={controller.pageCount}")
    check("title text", controller.projectName in controller.titleText and controller.currentPageName in controller.titleText, controller.titleText)
    check("page model rows", controller.pages_model.rowCount() == 3, f"rows={controller.pages_model.rowCount()}")
    check("block model rows page 1", controller.blocks_model.rowCount() == 3, f"rows={controller.blocks_model.rowCount()}")
    initial_trans_editor = find_item(window, "translationTextEditor")
    check(
        "startup keeps clear canvas selection and text editors ready",
        controller.selectedBlockCount == 0
        and initial_trans_editor is not None
        and bool(initial_trans_editor.property("enabled")),
        f"selected={controller.selectedBlockCount} "
        f"enabled={bool(initial_trans_editor.property('enabled')) if initial_trans_editor is not None else None}",
    )

    # 2. left bar button opens page list panel (real QTest click)
    page_list_button = find_item(window, "leftPageListButton")
    check("left page-list button found", page_list_button is not None)
    if page_list_button is not None:
        _click_item(window, page_list_button)
        force_frame(window)
        check("page list opened", controller.pageListVisible)
        left_panel = find_item(window, "leftPanel")
        animation_was_enabled = ctx.theme.animationEnabled
        initial_dark = bool(ctx.settings.darkMode)
        ctx.theme.set_animation_enabled(True)

        def wait_left_panel_color(expected: str, timeout_ms: int = 1000) -> bool:
            if left_panel is None:
                return False
            deadline = time.monotonic() + timeout_ms / 1000.0
            while True:
                color = left_panel.property("color")
                actual = str(color.name()) if hasattr(color, "name") else str(color)
                if actual.lower() == expected.lower():
                    return True
                if time.monotonic() >= deadline:
                    return False
                _wait(20)

        if initial_dark:
            ctx.settings.setDarkMode(False)
        light_expected = ctx.theme.bgCard.name()
        wait_left_panel_color(light_expected, 1000)
        ctx.settings.setDarkMode(True)
        dark_expected = ctx.theme.bgCard.name()
        dark_settled = wait_left_panel_color(dark_expected, 1000)
        check(
            "runtime theme switch animates left panel to dark card surface within 1s",
            ctx.theme.animationEnabled is True
            and ctx.settings.darkMode is True
            and left_panel is not None
            and dark_settled,
            f"enabled={ctx.theme.animationEnabled} expected={dark_expected} "
            f"actual={left_panel.property('color').name() if left_panel is not None else None}",
        )
        ctx.settings.setDarkMode(False)
        light_expected = ctx.theme.bgCard.name()
        light_settled = wait_left_panel_color(light_expected, 1000)
        check(
            "runtime theme switch animates left panel back to light card surface within 1s",
            ctx.theme.animationEnabled is True
            and ctx.settings.darkMode is False
            and left_panel is not None
            and light_settled,
            f"enabled={ctx.theme.animationEnabled} expected={light_expected} "
            f"actual={left_panel.property('color').name() if left_panel is not None else None}",
        )
        ctx.theme.set_animation_enabled(animation_was_enabled)
        if initial_dark:
            ctx.settings.setDarkMode(True)
        page_list = find_item(window, "pageListView")
        check("page list view exists", page_list is not None)
        if page_list is not None:
            # click second row (item height = 56 + 2 spacing, top margin 4)
            _click_qml(window, page_list, QPointF(page_list.property("width") / 2.0, 4 + 56 + 2 + 28))
            check("click page 2", controller.currentPageIndex == 1, f"index={controller.currentPageIndex}")
            check("blocks refreshed on page 2", controller.blocks_model.rowCount() == 2, f"rows={controller.blocks_model.rowCount()}")
            wait_for_image(ctx)
            # click back to first row
            _click_qml(window, page_list, QPointF(page_list.property("width") / 2.0, 4 + 28))
            check("click page 1 back", controller.currentPageIndex == 0, f"index={controller.currentPageIndex}")
            wait_for_image(ctx)

    # 2b. global search button toggles panel and is mutually exclusive with pages
    search_button = find_item(window, "leftSearchButton")
    check("left search button found", search_button is not None)
    if search_button is not None:
        _click_item(window, search_button)
        force_frame(window)
        check(
            "search panel opens and closes page list",
            controller.searchPanelVisible and not controller.pageListVisible,
            f"search={controller.searchPanelVisible} pages={controller.pageListVisible}",
        )
        _click_item(window, search_button)
        check("search panel toggles off", not controller.searchPanelVisible and not controller.pageListVisible)

    # 3. canvas zoom with Ctrl+wheel + fit
    canvas = find_item(window, "canvasView")
    check("canvas view exists", canvas is not None)
    if canvas is not None:
        controller.requestFitToWindow()
        _wait(120)
        fit_zoom = float(canvas.property("zoom"))
        check("fit-to-window applied", 0.01 <= fit_zoom <= 10.0, f"zoom={fit_zoom:.3f}")
        center = item_scene_center(canvas)
        wheel = QWheelEvent(
            center,
            center,
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ControlModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QCoreApplication.sendEvent(window, wheel)
        _wait(120)
        zoomed = float(canvas.property("zoom"))
        check("ctrl+wheel zoom in", zoomed > fit_zoom, f"{fit_zoom:.3f} -> {zoomed:.3f}")
        wheel_out = QWheelEvent(
            center,
            center,
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ControlModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QCoreApplication.sendEvent(window, wheel_out)
        _wait(120)
        zoomed_back = float(canvas.property("zoom"))
        check("ctrl+wheel zoom out", zoomed_back < zoomed, f"{zoomed:.3f} -> {zoomed_back:.3f}")

    # 4. select / ctrl-multi-select / drag move (commit only on release)
    controller.setTextEditMode(True)
    controller.clearBlockSelection()
    controller.requestFitToWindow()
    _wait(160)
    force_frame(window)
    _wait(60)
    if canvas is not None:
        zoom = float(canvas.property("zoom"))
        pan_x = float(canvas.property("panX"))
        pan_y = float(canvas.property("panY"))

        def page_to_scene(px: float, py: float) -> QPointF:
            local = QPointF(px * zoom + pan_x, py * zoom + pan_y)
            return canvas.mapToScene(local)

        rect0 = controller.blockRect(0)
        rect1 = controller.blockRect(1)
        c0 = page_to_scene((rect0[0] + rect0[2] / 2.0), (rect0[1] + rect0[3] / 2.0))
        QTest.mouseClick(
            window,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(round(c0.x()), round(c0.y())),
        )
        _wait(120)
        check("single click selects block", controller.selectedBlockCount == 1, f"count={controller.selectedBlockCount}")

        c1 = page_to_scene((rect1[0] + rect1[2] / 2.0), (rect1[1] + rect1[3] / 2.0))
        QTest.mouseClick(
            window,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ControlModifier,
            QPoint(round(c1.x()), round(c1.y())),
        )
        _wait(120)
        check("ctrl+click additive selection", controller.selectedBlockCount == 2, f"count={controller.selectedBlockCount}")

        # Select only block 0 and drag it by +40, +30 screen px.
        controller.clearBlockSelection()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(c0.x()), round(c0.y())))
        _wait(100)
        before = controller.blockRect(0)
        commits: list[str] = []
        controller.geometryCommitted.connect(lambda kind: commits.append(kind))
        start = c0
        mid = QPointF(start.x() + 20, start.y() + 15)
        end = QPointF(start.x() + 40, start.y() + 30)
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(start.x()), round(start.y())))
        _wait(60)
        move_evt = _mouse_event(QEvent.Type.MouseMove, mid, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        QCoreApplication.sendEvent(window, move_evt)
        _wait(60)
        mid_drag = controller.blockRect(0)
        check("drag keeps geometry local until release", mid_drag == before, f"rect={mid_drag}")
        move_evt2 = _mouse_event(QEvent.Type.MouseMove, end, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        QCoreApplication.sendEvent(window, move_evt2)
        _wait(60)
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(end.x()), round(end.y())))
        _wait(160)
        after = controller.blockRect(0)
        expected_dx = 40.0 / zoom
        expected_dy = 30.0 / zoom
        moved_ok = (
            abs((after[0] - before[0]) - expected_dx) < 2.0
            and abs((after[1] - before[1]) - expected_dy) < 2.0
        )
        check("drag release commits one move", moved_ok and len(commits) == 1, f"dx={after[0]-before[0]:.2f} dy={after[1]-before[1]:.2f} commits={commits}")
        undo_available = controller.canUndo
        controller.undo()
        undo_rect = controller.blockRect(0)
        redo_available = controller.canRedo
        controller.redo()
        redo_rect = controller.blockRect(0)
        controller.undo()  # restore position for clean screenshots
        _wait(80)
        check(
            "move undo/redo restores geometry",
            undo_available
            and redo_available
            and undo_rect == before
            and all(abs(redo_rect[i] - after[i]) < 1e-6 for i in range(4)),
            f"undo={undo_rect} redo={redo_rect}",
        )

        # 4b. 8-direction resize handle: preview local, commit once on release
        controller.clearBlockSelection()
        force_frame(window)
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(c0.x()), round(c0.y())))
        _wait(160)
        rect_before = controller.blockRect(0)
        zoom_now = float(canvas.property("zoom"))
        pan_x_now = float(canvas.property("panX"))
        pan_y_now = float(canvas.property("panY"))
        br_page_x = rect_before[0] + rect_before[2]
        br_page_y = rect_before[1] + rect_before[3]
        br_scene = canvas.mapToScene(QPointF(br_page_x * zoom_now + pan_x_now, br_page_y * zoom_now + pan_y_now))
        resize_commits: list[str] = []
        controller.geometryCommitted.connect(lambda kind: resize_commits.append(kind))
        r_start = QPointF(br_scene.x(), br_scene.y())
        r_end = QPointF(br_scene.x() + 30, br_scene.y() + 20)
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(r_start.x()), round(r_start.y())))
        _wait(60)
        QCoreApplication.sendEvent(
            window,
            _mouse_event(QEvent.Type.MouseMove, QPointF(r_scene_mid := (r_start + r_end) / 2), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
        )
        _wait(60)
        QCoreApplication.sendEvent(
            window,
            _mouse_event(QEvent.Type.MouseMove, r_end, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
        )
        _wait(60)
        mid_resize = controller.blockRect(0)
        mid_preview_active = bool(canvas.property("resizePreviewActive"))
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(r_end.x()), round(r_end.y())))
        _wait(160)
        rect_after = controller.blockRect(0)
        exp_w = rect_before[2] + 30.0 / zoom_now
        exp_h = rect_before[3] + 20.0 / zoom_now
        resize_ok = (
            mid_resize == rect_before
            and mid_preview_active
            and abs(rect_after[0] - rect_before[0]) < 1.0
            and abs(rect_after[1] - rect_before[1]) < 1.0
            and abs(rect_after[2] - exp_w) < 2.0
            and abs(rect_after[3] - exp_h) < 2.0
            and len(resize_commits) == 1
            and resize_commits[0] == "resize"
        )
        check(
            "resize handle previews locally and commits once",
            resize_ok,
            f"rect={rect_after} commits={resize_commits} preview={mid_preview_active}",
        )
        controller.undo()
        resize_undo = controller.blockRect(0)
        controller.redo()
        resize_redo = controller.blockRect(0)
        controller.undo()  # restore position for clean screenshots
        _wait(80)
        check(
            "resize undo/redo restores geometry",
            all(abs(resize_undo[i] - rect_before[i]) < 1e-6 for i in range(4))
            and all(abs(resize_redo[i] - rect_after[i]) < 1e-6 for i in range(4)),
            f"undo={resize_undo} redo={resize_redo}",
        )

    # 5. middle-button pan when the zoomed page exceeds the viewport
    if canvas is not None:
        canvas.setProperty("zoom", 2.0)
        canvas.setProperty("panX", -100.0)
        canvas.setProperty("panY", -100.0)
        _wait(30)
        before_pan = (float(canvas.property("panX")), float(canvas.property("panY")))
        center = item_scene_center(canvas)
        QTest.mousePress(window, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, QPoint(round(center.x()), round(center.y())))
        _wait(40)
        move_evt = _mouse_event(
            QEvent.Type.MouseMove,
            QPointF(center.x() + 30, center.y() + 20),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.MiddleButton,
        )
        QCoreApplication.sendEvent(window, move_evt)
        _wait(60)
        QTest.mouseRelease(window, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, QPoint(round(center.x() + 30), round(center.y() + 20)))
        _wait(80)
        after_pan = (float(canvas.property("panX")), float(canvas.property("panY")))
        check(
            "middle drag pans zoomed canvas",
            abs((after_pan[0] - before_pan[0]) - 30.0) < 2.0 and abs((after_pan[1] - before_pan[1]) - 20.0) < 2.0,
            f"pan=({after_pan[0]-before_pan[0]:.1f},{after_pan[1]-before_pan[1]:.1f})",
        )
        controller.requestFitToWindow()
        _wait(80)

    # 5b. text-mode canvas pointer gestures: blank left-drag pans without
    #     touching selection/geometry; right-drag box-selects and replaces the
    #     selection ignoring modifiers; right click keeps the menu; a short
    #     zero-selection right drag in text-block mode still creates a block.
    if canvas is not None:
        old_text_block_mode = bool(controller.textBlockMode)
        try:
            controller.setTextEditMode(True)
            controller.setTextBlockMode(False)
            if controller.colorSampleMode:
                controller.setColorSampleMode(False)
            controller.clearBlockSelection()
            controller.selectBlockOnly(0)
            controller.requestFitToWindow()
            _wait(120)
            force_frame(window)
            _wait(60)
            ctx_menu = find_item(window, "canvasContextMenu")
            geometry_before = [controller.blockRect(i) for i in range(3)]

            canvas.setProperty("zoom", 2.0)
            canvas.setProperty(
                "panX", float(canvas.property("width")) / 2.0 - 380.0 * 2.0
            )
            canvas.setProperty(
                "panY", float(canvas.property("height")) / 2.0 - 360.0 * 2.0
            )
            _wait(60)
            before_pan = (
                float(canvas.property("panX")),
                float(canvas.property("panY")),
            )
            blank_scene = canvas.mapToScene(
                QPointF(
                    float(canvas.property("width")) / 2.0,
                    float(canvas.property("height")) / 2.0,
                )
            )
            QTest.mousePress(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(blank_scene.x()), round(blank_scene.y())),
            )
            _wait(60)
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove,
                    QPointF(blank_scene.x() + 30, blank_scene.y() + 20),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                ),
            )
            _wait(60)
            QTest.mouseRelease(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(blank_scene.x() + 30), round(blank_scene.y() + 20)),
            )
            _wait(80)
            after_pan = (
                float(canvas.property("panX")),
                float(canvas.property("panY")),
            )
            geometry_after = [controller.blockRect(i) for i in range(3)]
            check(
                "left blank drag pans without changing selection or geometry",
                abs((after_pan[0] - before_pan[0]) - 30.0) < 2.0
                and abs((after_pan[1] - before_pan[1]) - 20.0) < 2.0
                and controller.selectedBlockCount == 1
                and controller.selectedBlockId == 0
                and geometry_after == geometry_before
                and not bool(canvas.property("panning"))
                and not bool(canvas.property("rubberBandActive")),
                f"pan=({after_pan[0]-before_pan[0]:.1f},{after_pan[1]-before_pan[1]:.1f}) "
                f"selected={controller.selectedBlockCount}/{controller.selectedBlockId} "
                f"geometry_changed={geometry_after != geometry_before}",
            )

            controller.requestFitToWindow()
            _wait(160)
            force_frame(window)
            _wait(60)
            zoom_now = float(canvas.property("zoom"))
            pan_x_now = float(canvas.property("panX"))
            pan_y_now = float(canvas.property("panY"))

            def gesture_scene(page_x: float, page_y: float) -> QPointF:
                return canvas.mapToScene(
                    QPointF(
                        page_x * zoom_now + pan_x_now,
                        page_y * zoom_now + pan_y_now,
                    )
                )

            mods = (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.ShiftModifier
            )
            start = gesture_scene(70.0, 360.0)
            end = gesture_scene(480.0, 680.0)
            mid = QPointF(
                (start.x() + end.x()) / 2.0,
                (start.y() + end.y()) / 2.0,
            )

            def right_box_drag(
                button_mods, with_selection: bool
            ) -> tuple[bool, bool, bool]:
                controller.clearBlockSelection()
                if with_selection:
                    controller.selectBlockOnly(0)
                _wait(40)
                selected_before = (
                    controller.selectedBlockCount,
                    controller.selectedBlockId,
                )
                QTest.mousePress(
                    window,
                    Qt.MouseButton.RightButton,
                    button_mods,
                    QPoint(round(start.x()), round(start.y())),
                )
                _wait(50)
                kept_on_press = (
                    controller.selectedBlockCount,
                    controller.selectedBlockId,
                ) == selected_before
                QCoreApplication.sendEvent(
                    window,
                    _mouse_event(
                        QEvent.Type.MouseMove,
                        mid,
                        Qt.MouseButton.NoButton,
                        Qt.MouseButton.RightButton,
                        button_mods,
                    ),
                )
                _wait(50)
                feedback = bool(canvas.property("rubberBandActive")) and bool(
                    canvas.property("rubberMoved")
                )
                QCoreApplication.sendEvent(
                    window,
                    _mouse_event(
                        QEvent.Type.MouseMove,
                        end,
                        Qt.MouseButton.NoButton,
                        Qt.MouseButton.RightButton,
                        button_mods,
                    ),
                )
                _wait(50)
                QTest.mouseRelease(
                    window,
                    Qt.MouseButton.RightButton,
                    button_mods,
                    QPoint(round(end.x()), round(end.y())),
                )
                _wait(120)
                menu_open = (
                    bool(ctx_menu.property("opened"))
                    or bool(ctx_menu.property("visible"))
                ) if ctx_menu is not None else False
                replaced = (
                    controller.selectedBlockCount == 1
                    and controller.selectedBlockId == 1
                )
                return kept_on_press, feedback, replaced and not menu_open

            plain_kept, plain_feedback, plain_replaced = right_box_drag(
                Qt.KeyboardModifier.NoModifier, False
            )
            check(
                "right drag box-selects in non-text-block mode",
                plain_kept and plain_feedback and plain_replaced,
                f"press_kept={plain_kept} feedback={plain_feedback} "
                f"replaced={plain_replaced} "
                f"selected={controller.selectedBlockCount}/{controller.selectedBlockId}",
            )
            controller.setTextBlockMode(True)
            _wait(60)
            mod_kept, mod_feedback, mod_replaced = right_box_drag(mods, True)
            check(
                "right drag replaces selection and ignores Ctrl/Shift",
                mod_kept and mod_feedback and mod_replaced,
                f"press_kept={mod_kept} feedback={mod_feedback} "
                f"replaced={mod_replaced} "
                f"selected={controller.selectedBlockCount}/{controller.selectedBlockId}",
            )

            controller.clearBlockSelection()
            controller.selectBlockOnly(0)
            controller.setTextBlockMode(True)
            _wait(60)
            click_point = gesture_scene(70.0, 360.0)
            QTest.mousePress(
                window,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(click_point.x()), round(click_point.y())),
            )
            _wait(60)
            press_kept = (
                controller.selectedBlockCount == 1
                and controller.selectedBlockId == 0
            )
            QTest.mouseRelease(
                window,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(click_point.x()), round(click_point.y())),
            )
            _wait(140)
            menu_open = (
                (
                    bool(ctx_menu.property("opened"))
                    or bool(ctx_menu.property("visible"))
                )
                if ctx_menu is not None
                else False
            )
            check(
                "right click keeps selection and opens context menu",
                press_kept
                and menu_open
                and controller.selectedBlockCount == 1
                and controller.selectedBlockId == 0
                and not bool(canvas.property("rubberBandActive")),
                f"press_kept={press_kept} menu={menu_open} "
                f"selected={controller.selectedBlockCount}/{controller.selectedBlockId} "
                f"rubber={bool(canvas.property('rubberBandActive'))}",
            )
            if menu_open:
                QTest.keyClick(window, Qt.Key.Key_Escape)
                _wait(100)

            controller.clearBlockSelection()
            controller.setTextBlockMode(True)
            _wait(60)
            before_count = len(controller.current_blocks())
            create_start = gesture_scene(40.0, 40.0)
            create_end = gesture_scene(120.0, 110.0)
            QTest.mousePress(
                window,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(create_start.x()), round(create_start.y())),
            )
            _wait(50)
            creating_active = bool(canvas.property("creatingBlock"))
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove,
                    QPointF(
                        (create_start.x() + create_end.x()) / 2.0,
                        (create_start.y() + create_end.y()) / 2.0,
                    ),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.RightButton,
                ),
            )
            _wait(50)
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove,
                    create_end,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.RightButton,
                ),
            )
            _wait(50)
            QTest.mouseRelease(
                window,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(create_end.x()), round(create_end.y())),
            )
            _wait(160)
            after_blocks = controller.current_blocks()
            new_block = after_blocks[-1] if len(after_blocks) > before_count else None
            create_menu_open = (
                (
                    bool(ctx_menu.property("opened"))
                    or bool(ctx_menu.property("visible"))
                )
                if ctx_menu is not None
                else False
            )
            create_ok = (
                creating_active
                and new_block is not None
                and len(after_blocks) == before_count + 1
                and controller.selectedBlockId == new_block.bid
                and not create_menu_open
                and all(
                    abs(new_block.xyxy[i] - [40.0, 40.0, 120.0, 110.0][i]) <= 1.5
                    for i in range(4)
                )
            )
            check(
                "zero-selection text-block right short drag creates a block",
                create_ok,
                f"active={creating_active} count={len(after_blocks)}/{before_count} "
                f"rect={new_block.xyxy if new_block is not None else None} "
                f"selected={controller.selectedBlockId} menu={create_menu_open}",
            )
            if len(after_blocks) > before_count:
                controller.undo()
                _wait(80)
        finally:
            controller.setTextBlockMode(old_text_block_mode)
            controller.clearBlockSelection()
            controller.selectBlockOnly(0)
            controller.requestFitToWindow()
            _wait(80)

    # 6. bottom bar mode toggles → right panel switch / visibility
    paint_button = find_item(window, "paintModeButton")
    text_button = find_item(window, "textEditModeButton")
    check("bottom mode buttons exist", paint_button is not None and text_button is not None)
    if paint_button is not None and text_button is not None:
        _click_item(window, paint_button)
        check(
            "paint mode shows drawing panel",
            controller.paintMode and controller.rightPanelVisible and controller.rightPanelIndex == 0 and not controller.textEditMode,
            f"paint={controller.paintMode} rightIdx={controller.rightPanelIndex}",
        )
        _click_item(window, text_button)
        check(
            "text edit mode shows text panel",
            controller.textEditMode and controller.rightPanelVisible and controller.rightPanelIndex == 1 and not controller.paintMode,
            f"textEdit={controller.textEditMode} rightIdx={controller.rightPanelIndex}",
        )
        right_panel = find_item(window, "rightPanel")
        check("right panel item visible", right_panel is not None and bool(right_panel.property("visible")))
        _click_item(window, text_button)
        check(
            "leaving text edit hides right panel",
            not controller.textEditMode and not controller.rightPanelVisible,
            f"rightVisible={controller.rightPanelVisible}",
        )
        _click_item(window, text_button)
        _wait(100)

    # 7. sliders (binding direction controller -> QML)
    controller.setOriginalCompare(35)
    controller.setTextLayerOpacity(80)
    _wait(100)
    orig_slider = find_item(window, "originalSlider")
    text_slider = find_item(window, "textLayerSlider")
    check(
        "sliders bind controller values",
        orig_slider is not None
        and text_slider is not None
        and int(round(float(orig_slider.property("value")))) == 35
        and int(round(float(text_slider.property("value")))) == 80,
        f"orig={orig_slider.property('value') if orig_slider else None} text={text_slider.property('value') if text_slider else None}",
    )
    controller.setOriginalCompare(0)
    controller.setTextLayerOpacity(100)
    _wait(80)
    force_frame(window)
    if orig_slider is not None and canvas is not None:
        click_pt = orig_slider.mapToScene(
            QPointF(orig_slider.property("width") * 0.7, orig_slider.property("height") / 2.0)
        )
        QTest.mouseClick(
            window,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(round(click_pt.x()), round(click_pt.y())),
        )
        _wait(150)
        check(
            "original compare slider click updates controller",
            controller.originalCompare > 20,
            f"value={controller.originalCompare}",
        )
        controller.setOriginalCompare(0)
        _wait(80)

    # 8. titlebar menu action placeholder (real click opens menu + trigger item is
    # flaky in offscreen; use controller slot for the action contract)
    controller.triggerAction("font_style_manager")
    check("title menu action hook", controller.lastAction == "font_style_manager", controller.lastAction)
    early_style_win = ctx.find_child_window("fontStyleManagerWindow")
    if early_style_win is not None:
        early_style_win.close()
    _wait(60)

    # 8b. Display language writes pcfg + restart prompt; persist=False stays unsaved.
    import utils.shared as shared_mod

    old_display_lang = str(getattr(pcfg, "display_lang", "English"))
    old_controller_lang = controller.displayLang
    old_lang_status = controller.statusMessage
    old_persist = controller._persist
    old_config_path = shared_mod.CONFIG_PATH
    config_before = (
        Path(old_config_path).read_bytes() if Path(old_config_path).is_file() else None
    )
    new_lang = "zh_CN" if old_display_lang != "zh_CN" else "English"
    tmp_lang = tempfile.TemporaryDirectory(prefix="btl_qml_main_lang_")
    try:
        controller.setDisplayLang(new_lang)
        expected_prompt = (
            QCoreApplication.translate("MainWindow", "Restart to apply changes? \n")
            .replace("\n", "")
            .replace("\\n", "")
            .strip()
        )
        config_after = (
            Path(old_config_path).read_bytes()
            if Path(old_config_path).is_file()
            else None
        )
        check(
            "display language writes pcfg + prompt without persisting",
            str(pcfg.display_lang) == new_lang
            and controller.displayLang == new_lang
            and controller.statusMessage == expected_prompt
            and config_after == config_before,
            f"lang={pcfg.display_lang} status={controller.statusMessage!r}",
        )
        shared_mod.CONFIG_PATH = str(Path(tmp_lang.name) / "config.json")
        controller._persist = True
        controller.setDisplayLang(old_display_lang)
        saved_path = Path(shared_mod.CONFIG_PATH)
        saved = (
            json.loads(saved_path.read_text(encoding="utf-8"))
            if saved_path.is_file()
            else {}
        )
        check(
            "display language persists when persist=True",
            str(saved.get("display_lang")) == old_display_lang,
            f"saved={saved.get('display_lang')!r}",
        )
    finally:
        shared_mod.CONFIG_PATH = old_config_path
        controller._persist = old_persist
        pcfg.display_lang = old_display_lang
        controller._display_lang = old_controller_lang
        controller.displayLangChanged.emit()
        controller.setStatus(old_lang_status)
        tmp_lang.cleanup()

    # 9. right panel card click selects block (real QTest click inside list)
    controller.setTextEditMode(True)
    controller.clearBlockSelection()
    force_frame(window)
    block_list = find_item(window, "blockListView")
    if block_list is not None and controller.blocks_model.rowCount() > 0:
        _click_qml(window, block_list, QPointF(block_list.property("width") / 2.0, 30))
        check("block list card selects block", controller.selectedBlockCount == 1, f"count={controller.selectedBlockCount}")

    # 10. right-panel text/format editor writes the selected BlockRecord
    controller.setTextEditMode(True)
    controller.selectPage(0)
    controller.selectBlockOnly(0)
    _wait(120)
    source_editor = find_item(window, "sourceTextEditor")
    trans_editor = find_item(window, "translationTextEditor")
    check(
        "text panel editors exist and show selection",
        source_editor is not None
        and trans_editor is not None
        and trans_editor.property("text") == controller.selectedTranslationText,
        f"text={trans_editor.property('text') if trans_editor is not None else None}",
    )
    rev_before = controller.textRevision
    if trans_editor is not None:
        trans_editor.setProperty("text", "Smoke 译文")
        _wait(80)
        check(
            "translation editor writes selected block",
            controller.selectedTranslationText == "Smoke 译文"
            and controller._find_block(0).dirty
            and controller.textRevision != rev_before,
            controller.selectedTranslationText,
        )
    if source_editor is not None:
        source_editor.setProperty("text", "Smoke source")
        _wait(80)
        check(
            "source editor writes selected block",
            controller.selectedSourceText == "Smoke source"
            and controller._find_block(0).source_lines == ["Smoke source"],
            controller.selectedSourceText,
        )
    rev_style = controller.textRevision
    controller.setSelectedFontFamily("SimSun")
    controller.setSelectedFontSize(41)
    controller.setSelectedBold(True)
    controller.setSelectedItalic(True)
    controller.setSelectedUnderline(True)
    controller.setSelectedStrikeout(True)
    controller.setSelectedVertical(True)
    controller.setSelectedAlignment(2)
    controller.setSelectedLineSpacing(1.5)
    controller.setSelectedLetterSpacing(1.15)
    controller.setSelectedLineSpacingType(1)
    controller.setSelectedTextColor("#112233")
    _wait(100)
    blk0 = controller._find_block(0)
    check(
        "format slots update selected block",
        blk0.font_family == "SimSun"
        and abs(blk0.font_size - 41.0) < 1e-6
        and blk0.font_weight >= 600
        and blk0.italic
        and blk0.underline
        and blk0.strikeout
        and blk0.vertical
        and blk0.alignment == 2
        and abs(blk0.line_spacing - 1.5) < 1e-6
        and abs(blk0.letter_spacing - 1.15) < 1e-6
        and blk0.line_spacing_type == 1
        and blk0.frgb == (17, 34, 51)
        and controller.textRevision > rev_style
        and controller.canUndo,
        f"family={blk0.font_family} size={blk0.font_size} weight={blk0.font_weight} align={blk0.alignment} rgb={blk0.frgb}",
    )
    from utils import shared as shared_mod

    current_family = controller.selectedFontFamily
    font_options = controller.fontFamilyOptions()
    font_db_ready = bool(shared_mod.ALL_FONT_FAMILIES)
    check(
        "font family dropdown lists real fonts with current family",
        (
            len(font_options) > 7 and current_family in font_options
            if font_db_ready
            else len(font_options) >= 2 and current_family in font_options
        ),
        f"count={len(font_options)} db={font_db_ready} current={current_family}",
    )
    old_excluded = list(pcfg.excluded_fonts or [])
    old_simplified = dict(pcfg.simplified_font_map or {})
    font_controller = ctx.fonts
    try:
        target = next((f for f in font_options if f != current_family), "")
        rev_before = controller.fontFamilyOptionsRevision
        pcfg.excluded_fonts = old_excluded + ([target] if target else [])
        font_controller.fontExclusionChanged.emit()
        filtered_options = controller.fontFamilyOptions()
        check(
            "font exclusion refresh removes hidden font and keeps current",
            bool(target)
            and target not in filtered_options
            and current_family in filtered_options
            and controller.fontFamilyOptionsRevision > rev_before,
            f"target={target!r} rev={rev_before}->{controller.fontFamilyOptionsRevision} "
            f"has_target={target in filtered_options} has_current={current_family in filtered_options}",
        )
        pcfg.excluded_fonts = old_excluded + [current_family]
        font_controller.fontExclusionChanged.emit()
        echo_options = controller.fontFamilyOptions()
        check(
            "excluded current font stays in options for echo",
            current_family in echo_options,
            f"current={current_family!r} count={len(echo_options)}",
        )
    finally:
        pcfg.excluded_fonts = old_excluded
        pcfg.simplified_font_map = old_simplified
        font_controller.fontExclusionChanged.emit()

    align_right = find_item(window, "alignRightButton")
    if align_right is not None:
        controller.selectBlockOnly(0)
        controller.setSelectedVertical(False)
        controller.setSelectedAlignment(0)
        _wait(80)
        _click_item(window, align_right)
        check("alignment button writes selected block", controller.selectedAlignment == 2, f"align={controller.selectedAlignment}")
        controller.setSelectedVertical(True)
        _wait(60)
    controller.selectBlockOnly(0)
    controller.clickBlock(1, True)
    controller.setSelectedAlignment(0)
    _wait(80)
    check(
        "multi-select format applies to all selected",
        controller._find_block(0).alignment == 0 and controller._find_block(1).alignment == 0,
        f"a0={controller._find_block(0).alignment} a1={controller._find_block(1).alignment}",
    )
    controller.selectBlockOnly(1)
    _wait(100)
    switched_editor = find_block_editor(window, "translationTextEditor", 1)
    check(
        "selection switch refreshes panel",
        switched_editor is not None
        and switched_editor.property("text") == controller.selectedTranslationText
        and controller.selectedTranslationText == "这是测试文本",
        f"text={switched_editor.property('text') if switched_editor is not None else None}",
    )
    controller.selectBlockOnly(0)
    _wait(80)

    # 11. module dropdowns enumerate the real lazy registry
    from .settings_common import module_registry

    registry_ok = True
    registry_details = []
    for kind in ("textdetector", "ocr", "inpainter", "translator"):
        options = controller.moduleOptions(kind)
        registry = module_registry(kind)
        keys = set(registry.module_dict.keys()) if registry is not None else set()
        if kind == "inpainter":
            keys.discard("LLMInpaint")
        if not keys or not keys.issubset(set(options)):
            registry_ok = False
        registry_details.append(f"{kind}={len(options)}")
    check(
        "module options come from registry",
        registry_ok,
        ", ".join(registry_details),
    )
    module_rows = controller.moduleOptionRows("textdetector")
    module_tips = controller.moduleOptionTooltips("textdetector")
    module_seps = controller.moduleOptionSeparatorIndexes("textdetector")
    check(
        "module option rows carry separator + dependency tooltips",
        bool(module_rows)
        and len(module_tips) == len(module_rows)
        and any(bool(row.get("tooltip")) for row in module_rows)
        and any(bool(row.get("separatorBefore")) for row in module_rows)
        and module_seps == [1],
        f"rows={len(module_rows)} seps={module_seps}",
    )
    old_translator = controller.translatorName
    new_choice = next(
        (k for k in controller.moduleOptions("translator") if k != old_translator),
        "",
    )
    module_signals: list[str] = []
    controller.modulesChanged.connect(lambda: module_signals.append("changed"))
    controller.setModuleChoice("translator", new_choice)
    check(
        "module choice syncs pcfg without persisting",
        bool(new_choice)
        and controller.translatorName == new_choice
        and str(pcfg.module.translator) == new_choice
        and bool(module_signals)
        and not controller._persist,
        f"choice={new_choice} pcfg={pcfg.module.translator} signals={len(module_signals)}",
    )
    controller.setModuleChoice("translator", old_translator)

    # 12. drawing panel slider/tool state is wired to the controller
    controller.setPaintMode(True)
    _wait(100)
    controller.setDrawingTool("rect")
    controller.setMaskOpacity(75)
    _wait(100)
    mask_slider = find_item(window, "maskOpacitySlider")
    check(
        "drawing panel state syncs controller",
        controller.drawingTool == "rect"
        and controller.maskOpacity == 75
        and int(pcfg.drawpanel.current_tool) == 3
        and abs(float(pcfg.mask_transparency) - 0.75) < 1e-6
        and mask_slider is not None
        and int(round(float(mask_slider.property("value")))) == 75,
        f"tool={controller.drawingTool} mask={controller.maskOpacity}",
    )
    controller.setDrawingTool("hand")
    controller.setMaskOpacity(0)
    controller.setTextEditMode(True)
    _wait(80)

    # 13. global search across pages (source / translation) + result jump
    controller.setSearchPanelVisible(True)
    _wait(120)
    search_input = find_item(window, "searchInput")
    check("search panel input exists", search_input is not None)
    if search_input is not None:
        search_input.setProperty("text", "第二页")
        _wait(120)
        check(
            "search input drives cross-page query",
            controller.searchQuery == "第二页"
            and controller.searchResultCount >= 1
            and controller.searchResults()[0]["pageIndex"] == 1,
            f"count={controller.searchResultCount}",
        )
    controller.searchText("Smoke 译文")
    search_hits = controller.searchResults()
    check(
        "search matches edited translation across pages",
        len(search_hits) == 1
        and search_hits[0]["pageIndex"] == 0
        and search_hits[0]["blockId"] == 0
        and search_hits[0]["matchField"] == "translation"
        and search_hits[0].get("is_src") is False
        and search_hits[0]["start"] == 0
        and search_hits[0]["end"] == len("Smoke 译文"),
        str(search_hits[:1]),
    )
    _wait(120)
    force_frame(window)
    search_row = find_item(window, "searchResultItem")
    if search_row is not None:
        _click_item(window, search_row)
    else:
        controller.openSearchResultRange(
            search_hits[0]["pageIndex"],
            search_hits[0]["blockId"],
            "translation",
            search_hits[0]["start"],
            search_hits[0]["end"],
        )
        _wait(160)
    hit_editor = find_block_editor(window, "translationTextEditor", 0)
    expected_hit = (
        search_hits[0]["text"][search_hits[0]["start"]:search_hits[0]["end"]]
        if search_hits
        else ""
    )
    check(
        "search result jumps to page, selects block and selects hit in editor",
        search_row is not None
        and controller.currentPageIndex == 0
        and controller.selectedBlockCount == 1
        and controller.selectedBlockId == 0
        and hit_editor is not None
        and bool(hit_editor.property("activeFocus"))
        and str(hit_editor.property("selectedText")) == expected_hit
        and int(hit_editor.property("selectionStart")) == search_hits[0]["start"]
        and int(hit_editor.property("selectionEnd")) == search_hits[0]["end"]
        and controller.rightPanelIndex == 1,
        f"page={controller.currentPageIndex} selected={controller.selectedBlockCount} "
        f"editor={hit_editor.property('selectedText') if hit_editor is not None else None} "
        f"row={search_row is not None} panel={controller.rightPanelIndex}",
    )
    controller.setSearchQuery("")
    controller.setSearchPanelVisible(False)
    _wait(80)

    # 14. save-as / reload / unknown-field preservation / txt export roundtrip
    tmp_root = Path(tempfile.mkdtemp(prefix="smoke_", dir=str(ROOT / "tmp" / "mainshell_agent")))
    try:
        save_dir = tmp_root / "saved_proj"
        saved_ok = controller.saveProjectAs(str(save_dir))
        saved_json = save_dir / "imgtrans_saved_proj.json"
        check(
            "save project as copies project and clears unsaved",
            saved_ok
            and saved_json.is_file()
            and (save_dir / "page_001.png").is_file()
            and controller.projectPath == str(save_dir)
            and "unsaved" not in controller.titleText,
            f"ok={saved_ok} json={saved_json.is_file()} title={controller.titleText}",
        )
        payload = json.loads(saved_json.read_text(encoding="utf-8")) if saved_json.is_file() else {}
        saved_blk0 = payload.get("pages", {}).get("page_001.png", [{}])[0]
        saved_ff = saved_blk0.get("fontformat", {}) if isinstance(saved_blk0, dict) else {}
        check(
            "saved project contains text/style/geometry changes",
            saved_blk0.get("translation") == "Smoke 译文"
            and saved_blk0.get("text") == ["Smoke source"]
            and saved_ff.get("font_family") == "SimSun"
            and saved_ff.get("font_size") == 41
            and int(saved_ff.get("font_weight", 0)) >= 600
            and saved_ff.get("italic") is True
            and saved_ff.get("vertical") is True
            and saved_ff.get("frgb") == [17, 34, 51]
            and saved_blk0.get("xyxy") == [120, 120, 610, 320]
            and payload.get("current_img") == "page_001.png",
            f"trans={saved_blk0.get('translation')!r} ff={saved_ff}",
        )

        # Inject unknown fields into the saved project JSON, reload, edit, save
        # back to the same path to verify preservation and atomic replacement.
        if saved_json.is_file():
            payload["unknown_top"] = {"keep": True}
            payload["not_found_pages"] = {"ghost.png": [{"xyxy": [1, 2, 3, 4], "text": ["ghost"]}]}
            payload["pages"]["ghost.png"] = [{"xyxy": [1, 2, 3, 4], "text": ["ghost"], "translation": "ghost"}]
            payload["pages"]["page_001.png"][0]["unknown_block"] = "stay"
            payload["pages"]["page_001.png"][0]["fontformat"]["unknown_ff"] = [1, 2]
            saved_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        reloaded = controller.loadProject(str(save_dir))
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        reloaded_fields_ok = (
            reloaded
            and controller.selectedTranslationText == "Smoke 译文"
            and controller.selectedFontFamily == "SimSun"
            and abs(controller.selectedFontSize - 41.0) < 1e-6
            and controller.selectedBold
            and controller.selectedTextColor == "#112233"
        )
        check("reload project restores text and style", reloaded_fields_ok)
        controller.setSelectedTranslationText("Smoke 保存回写")
        saved_again = controller.saveProject()
        after_payload = json.loads(saved_json.read_text(encoding="utf-8")) if saved_json.is_file() else {}
        after_blk0 = after_payload.get("pages", {}).get("page_001.png", [{}])[0]
        after_ff = after_blk0.get("fontformat", {}) if isinstance(after_blk0, dict) else {}
        leftovers = list(save_dir.glob("*.tmp")) + list(save_dir.glob(".*.tmp"))
        check(
            "save project preserves unknown fields and writes atomically",
            saved_again
            and "unsaved" not in controller.titleText
            and after_payload.get("unknown_top") == {"keep": True}
            and after_payload.get("not_found_pages") == payload.get("not_found_pages")
            and after_payload.get("pages", {}).get("ghost.png") == payload.get("pages", {}).get("ghost.png")
            and after_blk0.get("unknown_block") == "stay"
            and after_ff.get("unknown_ff") == [1, 2]
            and after_blk0.get("translation") == "Smoke 保存回写"
            and not leftovers,
            f"saved={saved_again} leftovers={leftovers} trans={after_blk0.get('translation')!r}",
        )

        src_txt = tmp_root / "export_source.txt"
        trans_txt = tmp_root / "export_translation.txt"
        src_ok = controller.exportSourceTxtTo(str(src_txt))
        trans_ok = controller.exportTranslationTxtTo(str(trans_txt))
        src_content = src_txt.read_text(encoding="utf-8") if src_txt.is_file() else ""
        trans_content = trans_txt.read_text(encoding="utf-8") if trans_txt.is_file() else ""
        check(
            "export source/translation txt",
            src_ok
            and trans_ok
            and "### page_001.png" in src_content
            and "1. Smoke source" in src_content
            and "### page_003.png" in src_content
            and "1. Smoke 保存回写" in trans_content
            and "### page_002.png" in trans_content,
            f"src={src_ok} trans={trans_ok} len={len(src_content)}/{len(trans_content)}",
        )

        # 15. real mask drawing: brush/eraser/rect, overlay, persist + reload,
        #     unified mask/geometry/text undo-redo, TXT import roundtrip, open image
        from PySide6.QtGui import QImage as _QImage

        mask_project = tmp_root / "mask_proj"
        mask_saved = controller.saveProjectAs(str(mask_project))
        controller.selectPage(0)
        controller.setPaintMode(True)
        controller.setDrawingTool("inpaint")
        # The legacy mask-persistence block below exercises raw painting; the
        # interactive auto-inpaint path is covered separately in 19h.
        controller.setAutoInpaintEnabled(False)
        controller.setBrushSize(30)
        controller.setBrushShape("circle")
        controller.setMaskColor("#ff00aa")
        controller.setMaskOpacity(60)
        _wait(120)
        mask_file = Path(controller.maskPathForPage(0))
        original_path = mask_project / "page_001.png"
        original_bytes = original_path.read_bytes() if original_path.is_file() else b""
        check(
            "mask path follows legacy project mask/ layout",
            mask_saved and mask_file == mask_project / "mask" / "page_001.png",
            str(mask_file),
        )

        rev_before = controller.maskRevision
        brush_ok = controller.paintMaskStroke([[100, 100], [220, 180]], 30.0, False, "circle")
        brush_px = controller.maskPixelValue(160, 140)
        brush_file_px = (
            _QImage(str(mask_file)).pixelColor(160, 140).red()
            if mask_file.is_file()
            else -1
        )
        preview_img = controller.mask_preview_image()
        mask_item = find_item(window, "maskImage")
        check(
            "brush stroke paints mask, saves PNG and updates overlay",
            brush_ok
            and brush_px == 255
            and brush_file_px == 255
            and controller.maskRevision > rev_before
            and controller.maskImageUrl.startswith("image://mask/")
            and not preview_img.isNull()
            and preview_img.pixelColor(160, 140).alpha() == 255
            and mask_item is not None
            and "image://mask/" in str(mask_item.property("source")),
            f"px={brush_px} file={brush_file_px} url={controller.maskImageUrl}",
        )
        controller.undo()
        undo_px = controller.maskPixelValue(160, 140)
        undo_file_px = (
            _QImage(str(mask_file)).pixelColor(160, 140).red()
            if mask_file.is_file()
            else -1
        )
        controller.redo()
        redo_px = controller.maskPixelValue(160, 140)
        check(
            "brush stroke undo/redo restores in-memory and persisted mask",
            undo_px == 0 and undo_file_px == 0 and redo_px == 255,
            f"undo={undo_px} file={undo_file_px} redo={redo_px}",
        )
        erased_ok = controller.paintMaskStroke([[160, 140]], 50.0, True, "circle")
        erased_px = controller.maskPixelValue(160, 140)
        controller.undo()
        erase_undo_px = controller.maskPixelValue(160, 140)
        check(
            "eraser clears mask pixels and is undoable",
            erased_ok and erased_px == 0 and erase_undo_px == 255,
            f"px={erased_px} undo={erase_undo_px}",
        )

        controller.setDrawingTool("rect")
        controller.requestFitToWindow()
        _wait(140)
        if canvas is not None:
            zoom = float(canvas.property("zoom"))
            pan_x = float(canvas.property("panX"))
            pan_y = float(canvas.property("panY"))

            def page_to_scene(px: float, py: float) -> QPointF:
                return canvas.mapToScene(QPointF(px * zoom + pan_x, py * zoom + pan_y))

            start = page_to_scene(300, 300)
            mid = page_to_scene(360, 355)
            end = page_to_scene(420, 410)
            before_rect_px = controller.maskPixelValue(360, 355)
            QTest.mousePress(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(start.x()), round(start.y())),
            )
            _wait(50)
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove,
                    mid,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                ),
            )
            _wait(50)
            live_preview = bool(canvas.property("maskPreviewActive"))
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove,
                    end,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                ),
            )
            _wait(50)
            QTest.mouseRelease(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(end.x()), round(end.y())),
            )
            _wait(140)
            rect_px = controller.maskPixelValue(360, 355)
            preview_cleared = not bool(canvas.property("maskPreviewActive"))
            staged_url = controller.stagedRectPreviewUrl
            staged_w = controller.stagedRectWidth
            staged_h = controller.stagedRectHeight
            cancelled = controller.cancelStagedRect()
            after_cancel_url = controller.stagedRectPreviewUrl
            check(
                "canvas rectangle drag stages segmented preview without painting mask",
                live_preview
                and preview_cleared
                and before_rect_px == 0
                and rect_px == 0
                and staged_url.startswith("image://mask/preview/")
                and staged_w > 0
                and staged_h > 0
                and cancelled
                and after_cancel_url == "",
                f"preview={live_preview}/{preview_cleared} before={before_rect_px} "
                f"after={rect_px} staged={staged_url!r} {staged_w}x{staged_h} "
                f"cancel={cancelled}",
            )
            # Keep a committed mask for the persistence checks below.
            controller.paintMaskRect(300.0, 300.0, 420.0, 410.0, False)

            controller.setDrawingTool("inpaint")
            _wait(80)
            b_start = page_to_scene(520, 500)
            b_mid = page_to_scene(550, 520)
            b_end = page_to_scene(580, 540)
            QTest.mousePress(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(b_start.x()), round(b_start.y())),
            )
            _wait(50)
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove,
                    b_mid,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                ),
            )
            _wait(50)
            brush_preview = bool(canvas.property("maskPreviewActive"))
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove,
                    b_end,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                ),
            )
            _wait(50)
            QTest.mouseRelease(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(b_end.x()), round(b_end.y())),
            )
            _wait(140)
            brush_drag_px = controller.maskPixelValue(550, 520)
            check(
                "canvas brush drag paints mask with live preview",
                brush_preview and brush_drag_px == 255,
                f"preview={brush_preview} px={brush_drag_px}",
            )

        pre_clear_px = controller.maskPixelValue(360, 355)
        clear_ok = controller.clearMask()
        cleared_px = controller.maskPixelValue(360, 355)
        controller.undo()  # restore painted mask for persistence check
        restored_clear_px = controller.maskPixelValue(360, 355)
        check(
            "clear mask empties page mask and undo restores",
            clear_ok and pre_clear_px == 255 and cleared_px == 0 and restored_clear_px == 255,
            f"pre={pre_clear_px} cleared={cleared_px} undo={restored_clear_px}",
        )

        controller.saveMask()
        reload_mask = controller.loadProject(str(mask_project))
        _wait(120)
        controller.selectPage(0)
        reload_px = controller.maskPixelValue(360, 355)
        reload_brush_px = controller.maskPixelValue(160, 140)
        reload_file = _QImage(str(mask_file))
        check(
            "mask persists under mask/ and reloads without touching original image",
            reload_mask
            and mask_file.is_file()
            and reload_px == 255
            and reload_brush_px == 255
            and not reload_file.isNull()
            and reload_file.pixelColor(360, 355).red() == 255
            and original_path.is_file()
            and original_path.read_bytes() == original_bytes,
            f"reload={reload_mask} px={reload_px}/{reload_brush_px}",
        )

        # Text/style edits ride the same unified undo stack as geometry/mask.
        controller.setAutoInpaintEnabled(True)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        _wait(100)
        blk0 = controller._find_block(0)
        trans_before = blk0.translation
        size_before = blk0.font_size
        color_before = blk0.frgb
        stack_empty_after_load = not controller.canUndo
        controller.setSelectedTranslationText("Undo Translation")
        controller.setSelectedFontSize(52)
        controller.setSelectedTextColor("#224466")
        edit_applied = (
            blk0.translation == "Undo Translation"
            and abs(blk0.font_size - 52.0) < 1e-6
            and blk0.frgb == (34, 68, 102)
        )
        controller.undo()
        undo_color_ok = (
            blk0.frgb == color_before
            and abs(blk0.font_size - 52.0) < 1e-6
            and blk0.translation == "Undo Translation"
        )
        controller.undo()
        undo_size_ok = (
            abs(blk0.font_size - size_before) < 1e-6
            and blk0.translation == "Undo Translation"
        )
        controller.undo()
        undo_text_ok = blk0.translation == trans_before
        controller.redo()
        redo_text_ok = blk0.translation == "Undo Translation"
        controller.redo()
        redo_size_ok = abs(blk0.font_size - 52.0) < 1e-6
        controller.redo()
        redo_color_ok = blk0.frgb == (34, 68, 102)
        check(
            "text and style edits undo/redo on unified stack",
            stack_empty_after_load
            and edit_applied
            and undo_color_ok
            and undo_size_ok
            and undo_text_ok
            and redo_text_ok
            and redo_size_ok
            and redo_color_ok,
            f"trans={blk0.translation!r} size={blk0.font_size} rgb={blk0.frgb}",
        )

        xy_before = list(blk0.xyxy)
        controller.commitBlockMove(7.5, 0.0)
        moved_xy = list(blk0.xyxy)
        controller.setSelectedTranslationText("After Move Text")
        controller.undo()
        text_after_undo = blk0.translation
        controller.undo()
        xy_after_undo = list(blk0.xyxy)
        check(
            "text and geometry share one undo stack",
            abs(moved_xy[0] - xy_before[0]) > 1e-6
            and abs(moved_xy[1] - xy_before[1]) < 1e-6
            and text_after_undo == "Undo Translation"
            and all(abs(xy_after_undo[i] - xy_before[i]) < 1e-6 for i in range(4)),
            f"moved={moved_xy} text={text_after_undo!r} xy={xy_after_undo}",
        )

        # TXT export -> mutate in memory -> import restores all pages and saves.
        # Legacy dump_txt flattens newlines to spaces, so roundtrip expectation
        # is the flattened translation text.
        def _flatten_translation(text: str) -> str:
            return (
                str(text)
                .strip()
                .replace("\r\n", " ")
                .replace("\n", " ")
                .replace("\r", " ")
            )

        expected_page0 = _flatten_translation(controller._pages[0].blocks[0].translation)
        expected_page1 = _flatten_translation(controller._pages[1].blocks[0].translation)
        roundtrip_txt = tmp_root / "roundtrip_translation.txt"
        roundtrip_export = controller.exportTranslationTxtTo(str(roundtrip_txt))
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        controller.setSelectedTranslationText("MUTATED A")
        controller.selectPage(1)
        controller.selectBlockOnly(0)
        controller.setSelectedTranslationText("MUTATED B")
        roundtrip_import = controller.importTranslationTxt(str(roundtrip_txt))
        _wait(100)
        restored_page0 = controller._pages[0].blocks[0].translation
        restored_page1 = controller._pages[1].blocks[0].translation
        saved_json_path = (
            Path(controller._project_json_path)
            if controller._project_json_path
            else mask_project / "imgtrans_mask_proj.json"
        )
        saved_txt_payload = (
            json.loads(saved_json_path.read_text(encoding="utf-8"))
            if saved_json_path.is_file()
            else {}
        )
        saved_txt_page1 = saved_txt_payload.get("pages", {}).get("page_002.png", [{}])[0]
        check(
            "translation TXT export/import roundtrip restores and persists",
            roundtrip_export
            and roundtrip_import
            and restored_page0 == expected_page0
            and restored_page1 == expected_page1
            and "matched successfully" in controller.importMessage
            and not controller.canUndo
            and saved_txt_page1.get("translation") == expected_page1,
            f"import={roundtrip_import} p0={restored_page0!r} p1={restored_page1!r} msg={controller.importMessage[:40]!r}",
        )

        # Open Image creates a temporary project and loads the selected image.
        single_image = tmp_root / "open_single.png"
        probe = _QImage(120, 90, _QImage.Format.Format_RGB32)
        probe.fill(Qt.GlobalColor.white)
        probe_ok = probe.save(str(single_image))
        open_ok = bool(probe_ok) and controller.openImageFile(str(single_image))
        _wait(100)
        opened_project_path = controller.projectPath
        opened_ok = (
            open_ok
            and controller.projectOpen
            and controller.pageCount == 1
            and controller.currentPageName == "open_single.png"
            and (Path(opened_project_path) / "open_single.png").is_file()
        )
        check(
            "open image creates temp project and loads it",
            opened_ok,
            f"ok={open_ok} pages={controller.pageCount} page={controller.currentPageName}",
        )
        if open_ok and opened_project_path:
            shutil.rmtree(opened_project_path, ignore_errors=True)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    # 16. Tools/Help menu dialogs: about, normalize breaks, whole-book align,
    #     path reorder, pair no-text, workbench merge / simple background fill.
    feature_root = Path(tempfile.mkdtemp(prefix="smoke_tools_", dir=str(ROOT / "tmp" / "mainshell_agent")))
    try:
        import numpy as np
        from PIL import Image

        tools_project = feature_root / "tools_project"
        MainWindowController.generate_demo_project(tools_project)
        controller.loadProject(str(tools_project))
        _wait(100)

        # 16a. every Tools/Help action opens a real QML dialog window
        dialog_specs = [
            ("about", "aboutWindow", "aboutVersionText"),
            ("normalize_breaks", "normalizeBreaksWindow", "normalizeAllPages"),
            ("whole_book_align", "wholeBookAlignWindow", "alignTargetField"),
            ("path_reorder", "pathReorderWindow", "pathReorderStrokeArea"),
            ("pair_no_text", "pairNoTextWindow", "pairOpenFolderButton"),
            ("workbench_merge", "workbenchMergeWindow", "workbenchMergeList"),
            ("workbench_simple_inpaint", "workbenchSimpleInpaintWindow", "workbenchSimpleInpaintList"),
        ]
        dialog_windows: dict[str, QQuickWindow | None] = {}
        dialog_ok = True
        dialog_detail = []
        for action_id, object_name, inner_name in dialog_specs:
            controller.triggerAction(action_id)
            _wait(140)
            win = ctx.find_child_window(object_name)
            item = find_item(win, inner_name) if win is not None else None
            dialog_windows[object_name] = win
            ok = win is not None and win.isVisible() and item is not None
            if not ok:
                dialog_ok = False
                dialog_detail.append(f"{action_id}: win={win is not None} item={item is not None}")
        check("Tools/Help dialogs open with real QML content", dialog_ok, "; ".join(dialog_detail))
        about_win = dialog_windows.get("aboutWindow")
        if about_win is not None:
            version_item = find_item(about_win, "aboutVersionText")
            commit_item = find_item(about_win, "aboutCommitText")
            branch_item = find_item(about_win, "aboutBranchText")
            check(
                "about dialog shows version/branch/commit",
                bool(controller.appVersion)
                and bool(controller.appCommit)
                and bool(controller.appBranch)
                and version_item is not None
                and version_item.property("text") == controller.appVersion
                and commit_item is not None
                and commit_item.property("text") == controller.appCommit
                and branch_item is not None
                and branch_item.property("text") == controller.appBranch,
                f"v={controller.appVersion} c={controller.appCommit} b={controller.appBranch}",
            )
        for object_name in list(dialog_windows):
            win = dialog_windows.get(object_name)
            if win is not None:
                win.close()
        _wait(80)

        # 16b. Normalize Breaks: non-vertical blocks across pages + squeeze undo
        p0b0 = controller._pages[0].blocks[0]
        p0v = controller._pages[0].blocks[1]
        p1b0 = controller._pages[1].blocks[0]
        orig_trans = p0b0.translation
        orig_xy = list(p0b0.xyxy)
        vert_before = p0v.translation
        norm_msg = controller.applyNormalizeBreaks(True, [], "space", True)
        after_norm_trans = p0b0.translation
        after_norm_xy = list(p0b0.xyxy)
        norm_ok = (
            after_norm_trans == "你好， 最近好吗？"
            and p1b0.translation == "第二页 翻译演示"
            and p0v.translation == vert_before
            and after_norm_xy != orig_xy
            and (after_norm_xy[2] - after_norm_xy[0]) < (orig_xy[2] - orig_xy[0])
            and "2" in norm_msg
            and controller.canUndo
        )
        controller.undo()
        undo_norm_ok = (
            p0b0.translation == orig_trans
            and all(abs(p0b0.xyxy[i] - orig_xy[i]) < 1e-6 for i in range(4))
        )
        controller.redo()
        redo_norm_ok = (
            p0b0.translation == after_norm_trans
            and all(abs(p0b0.xyxy[i] - after_norm_xy[i]) < 1e-6 for i in range(4))
        )
        check(
            "normalize breaks edits non-vertical blocks, squeezes and undoes",
            norm_ok and undo_norm_ok and redo_norm_ok,
            f"msg={norm_msg!r} text={after_norm_trans!r} xy={after_norm_xy}",
        )

        # 16c. Whole-book alignment: page range, axis/edge, multi-page undo/redo
        controller.loadProject(str(tools_project))
        _wait(80)
        before_pages = [
            [list(blk.xyxy) for blk in page.blocks] for page in controller._pages
        ]
        default_target = controller.alignDefaultTarget("y", "top")
        aligned_count = controller.applyWholeBookAlign(True, 0, 2, "y", "top", 100.0)
        aligned_ok = (
            default_target == 420
            and aligned_count == 6
            and all(
                abs(blk.xyxy[1] - 100.0) < 1e-6
                for page in controller._pages
                for blk in page.blocks
            )
        )
        controller.undo()
        undo_align_ok = all(
            all(
                abs(controller._pages[pi].blocks[bi].xyxy[k] - before_pages[pi][bi][k]) < 1e-6
                for k in range(4)
            )
            for pi in range(len(before_pages))
            for bi in range(len(before_pages[pi]))
        )
        controller.redo()
        redo_align_ok = all(
            abs(blk.xyxy[1] - 100.0) < 1e-6
            for page in controller._pages
            for blk in page.blocks
        )
        controller.loadProject(str(tools_project))
        _wait(80)
        page0_before = [list(blk.xyxy) for blk in controller._pages[0].blocks]
        page2_before = [list(blk.xyxy) for blk in controller._pages[2].blocks]
        range_count = controller.applyWholeBookAlign(False, 1, 1, "x", "left", 120.0)
        page1 = controller._pages[1].blocks
        range_ok = (
            range_count == 2
            and all(abs(blk.xyxy[0] - 120.0) < 1e-6 for blk in page1)
            and [list(blk.xyxy) for blk in controller._pages[0].blocks] == page0_before
            and [list(blk.xyxy) for blk in controller._pages[2].blocks] == page2_before
        )
        controller.undo()
        range_undo_ok = [list(blk.xyxy) for blk in controller._pages[1].blocks] == before_pages[1]
        check(
            "whole-book align applies axis/edge/range and multi-page undo/redo",
            aligned_ok and undo_align_ok and redo_align_ok and range_ok and range_undo_ok,
            f"target={default_target} count={aligned_count}/{range_count}",
        )

        # 16c2. Whole-book align canvas mode: guide/ghost, blank click, block
        #       pick, guide drag, page refresh reset and Esc cancel.
        controller.loadProject(str(tools_project))
        _wait(80)
        controller.selectPage(0)
        controller.requestFitToWindow()
        _wait(350)
        controller.triggerAction("whole_book_align")
        _wait(350)
        align_dialog_win = ctx.find_child_window("wholeBookAlignWindow")
        align_canvas = find_item(window, "canvasView")
        align_guide = find_item(window, "alignGuide")
        align_zoom = float(align_canvas.property("zoom")) if align_canvas is not None else 0.0
        align_pan_x = float(align_canvas.property("panX")) if align_canvas is not None else 0.0
        align_pan_y = float(align_canvas.property("panY")) if align_canvas is not None else 0.0

        def _align_window_point(local_x, local_y):
            point = align_canvas.mapToScene(QPointF(local_x, local_y))
            return QPoint(round(point.x()), round(point.y()))

        def _align_click_page(page_x, page_y):
            point = _align_window_point(
                align_pan_x + page_x * align_zoom,
                align_pan_y + page_y * align_zoom)
            QTest.mouseClick(
                window, Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier, point)
            _wait(200)

        align_open_ok = (
            align_dialog_win is not None
            and align_dialog_win.isVisible()
            and align_canvas is not None
            and controller.alignModeActive
            and align_guide is not None
            and bool(align_guide.property("visible"))
            and int(round(float(align_dialog_win.property("targetValue"))))
                == int(round(float(controller.alignTarget)))
            and len(controller.alignGhosts) > 0
        )
        _align_click_page(700, 60)
        blank_ok = (
            abs(float(controller.alignTarget) - 60.0) < 1e-6
            and int(round(float(align_dialog_win.property("targetValue")))) == 60
            and len(controller.alignGhosts) > 0
        )
        _align_click_page(365, 220)
        pick_ok = (
            int(align_dialog_win.property("pickedBlockId")) == 0
            and abs(float(controller.alignTarget) - 120.0) < 1e-6
            and int(round(float(align_dialog_win.property("targetValue")))) == 120
            and len(controller.alignGhosts) > 0
        )
        align_drag_x = align_pan_x + 400 * align_zoom
        align_drag_y0 = align_pan_y + 120 * align_zoom
        align_drag_y1 = align_pan_y + 200 * align_zoom
        QTest.mousePress(
            window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            _align_window_point(align_drag_x, align_drag_y0))
        QTest.mouseMove(
            window, _align_window_point(align_drag_x, (align_drag_y0 + align_drag_y1) / 2))
        QTest.mouseMove(window, _align_window_point(align_drag_x, align_drag_y1))
        QTest.mouseRelease(
            window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            _align_window_point(align_drag_x, align_drag_y1))
        _wait(220)
        drag_ok = (
            abs(float(controller.alignTarget) - 200.0) < 1e-6
            and int(round(float(align_dialog_win.property("targetValue")))) == 200
        )
        check(
            "whole-book align canvas guide/ghost reacts to click, block pick and drag",
            align_open_ok and blank_ok and pick_ok and drag_ok,
            f"open={align_open_ok} blank={blank_ok} pick={pick_ok} drag={drag_ok} "
            f"target={controller.alignTarget} ghosts={len(controller.alignGhosts)}",
        )
        controller.selectPage(1)
        _wait(250)
        page_reset_ok = (
            int(align_dialog_win.property("pickedBlockId")) == -1
            and abs(float(controller.alignTarget) - 150.0) < 1e-6
            and int(round(float(align_dialog_win.property("targetValue")))) == 150
            and not bool(align_dialog_win.property("userSetTarget"))
            and len(controller.alignGhosts) == 1
        )
        align_dialog_win.requestActivate()
        _wait(120)
        QTest.keyClick(align_dialog_win, Qt.Key.Key_Escape)
        _wait(250)
        cancel_ok = (
            not align_dialog_win.isVisible()
            and not controller.alignModeActive
            and len(controller.alignGhosts) == 0
            and not bool(align_guide.property("visible"))
        )
        check(
            "whole-book align resets on page change and exits on Esc",
            page_reset_ok and cancel_ok,
            f"reset={page_reset_ok} cancel={cancel_ok} target={controller.alignTarget}",
        )
        _align_cfg_before = (
            getattr(pcfg, "point_align_axis", "y"),
            getattr(pcfg, "point_align_edge_y", "top"),
            getattr(pcfg, "point_align_edge_x", "left"),
            bool(getattr(pcfg, "point_align_all_pages", True)),
        )
        try:
            controller.setAlignDialogAxis("x")
            controller.setAlignDialogEdge("x", "center")
            controller.setAlignDialogAllPages(False)
            align_cfg = controller.alignDialogSettings()
            align_cfg_ok = (
                align_cfg.get("axis") == "x"
                and align_cfg.get("edge") == "center"
                and align_cfg.get("edgeY") == "top"
                and align_cfg.get("edgeX") == "center"
                and align_cfg.get("allPages") is False
            )
        finally:
            (
                pcfg.point_align_axis,
                pcfg.point_align_edge_y,
                pcfg.point_align_edge_x,
                pcfg.point_align_all_pages,
            ) = _align_cfg_before
        check(
            "whole-book align settings persist axis/edge/all-pages",
            align_cfg_ok,
            f"settings={controller.alignDialogSettings()}",
        )
        controller.loadProject(str(tools_project))
        _wait(80)

        # 16d. Path reorder: stroke/order apply, undo/redo and save/reload
        controller.loadProject(str(tools_project))
        _wait(80)
        original_ids = [blk.bid for blk in controller.current_blocks()]
        controller.beginPathReorderStroke()
        for bid in (2, 0, 1):
            rect = controller.blockRect(bid)
            controller.extendPathReorderStroke(
                rect[0] + rect[2] / 2.0, rect[1] + rect[3] / 2.0
            )
        stroke_count = controller.finishPathReorderStroke()
        stroke_order = list(controller.pathReorderOrder)
        reorder_applied = controller.applyPathReorder()
        after_order = [blk.bid for blk in controller.current_blocks()]
        controller.undo()
        undo_order = [blk.bid for blk in controller.current_blocks()]
        controller.redo()
        redo_order = [blk.bid for blk in controller.current_blocks()]
        controller.saveProject()
        controller.loadProject(str(tools_project))
        _wait(80)
        reloaded_translations = [blk.translation for blk in controller.current_blocks()]
        check(
            "path reorder computes stroke order, writes back and persists",
            stroke_count == 3
            and stroke_order == [2, 0, 1]
            and reorder_applied
            and after_order == [2, 0, 1]
            and undo_order == original_ids
            and redo_order == [2, 0, 1]
            and reloaded_translations == ["明天见！", "你好，\n最近好吗？", "这是测试文本"],
            f"stroke={stroke_count}/{stroke_order} after={after_order} reload={reloaded_translations}",
        )

        # 16e. Pair no-text images: similarity pairing + import into notext/
        notext_src = feature_root / "notext_src"
        notext_src.mkdir()
        candidate_by_page = {
            "page_001.png": "b.png",
            "page_002.png": "a.png",
            "page_003.png": "c.png",
        }
        for page_name, candidate_name in candidate_by_page.items():
            Image.open(tools_project / page_name).save(notext_src / candidate_name)
        pair_count = controller.scanNoTextFolder(str(notext_src))
        pair_map = {row["pageName"]: row["candidateName"] for row in controller.noTextPairs}
        controller.triggerAction("pair_no_text")
        _wait(120)
        pair_win = ctx.find_child_window("pairNoTextWindow")
        pair_list = find_item(pair_win, "pairNoTextList") if pair_win is not None else None
        pair_list_count = int(pair_list.property("count")) if pair_list is not None else -1
        if pair_win is not None:
            pair_win.close()
        pair_msg = controller.applyNoTextPairs([0, 1, 2])
        notext_dir = tools_project / "notext"
        copied_ok = all(
            (notext_dir / page_name).is_file()
            and (notext_dir / page_name).read_bytes()
            == (notext_src / candidate_name).read_bytes()
            for page_name, candidate_name in candidate_by_page.items()
        )
        check(
            "pair no-text pairs by similarity and imports matched images",
            pair_count == 3
            and pair_map == candidate_by_page
            and pair_list_count == 3
            and copied_ok
            and "3" in pair_msg,
            f"count={pair_count} map={pair_map} list={pair_list_count} msg={pair_msg!r}",
        )

        # 16f. Workbench merge: plan rows, apply, undo/redo and persisted merge
        merge_proj = feature_root / "merge_proj"
        merge_proj.mkdir()
        (merge_proj / "inpainted").mkdir()
        (merge_proj / "mask").mkdir()
        Image.new("RGB", (400, 400), (240, 240, 240)).save(merge_proj / "p1.png")
        merge_blocks = [
            {
                "xyxy": [50, 50, 200, 80],
                "text": ["line one"],
                "translation": "T1",
                "src_is_vertical": False,
                "fontformat": {"vertical": False},
            },
            {
                "xyxy": [50, 85, 200, 115],
                "text": ["line two"],
                "translation": "T2",
                "src_is_vertical": False,
                "fontformat": {"vertical": False},
            },
            {
                "xyxy": [250, 250, 360, 300],
                "text": ["other"],
                "translation": "T3",
                "src_is_vertical": False,
                "fontformat": {"vertical": False},
            },
        ]
        merge_json = {
            "directory": str(merge_proj),
            "current_img": "p1.png",
            "pages": {"p1.png": merge_blocks},
        }
        (merge_proj / "imgtrans_merge_proj.json").write_text(
            json.dumps(merge_json, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        controller.loadProject(str(merge_proj))
        _wait(80)
        controller.planWorkbenchMerge()
        merge_rows = controller.workbenchMergeRows
        merge_win = None
        controller.triggerAction("workbench_merge")
        _wait(120)
        merge_win = ctx.find_child_window("workbenchMergeWindow")
        merge_list = find_item(merge_win, "workbenchMergeList") if merge_win is not None else None
        merge_list_count = int(merge_list.property("count")) if merge_list is not None else -1
        if merge_win is not None:
            merge_win.close()
        merge_msg = controller.applyWorkbenchMerge([merge_rows[0]["key"]], True, [])
        merged_blocks = controller.current_blocks()
        merged_ok = (
            len(merge_rows) == 1
            and merge_list_count == 1
            and len(merged_blocks) == 2
            and merged_blocks[0].source_lines == ["line one", "line two"]
            and merged_blocks[0].translation == "T1\nT2"
            and all(abs(merged_blocks[0].xyxy[i] - [50, 50, 200, 115][i]) < 1e-6 for i in range(4))
        )
        controller.undo()
        merge_undo_ok = (
            len(controller.current_blocks()) == 3
            and [blk.translation for blk in controller.current_blocks()] == ["T1", "T2", "T3"]
        )
        controller.redo()
        merge_redo_ok = (
            len(controller.current_blocks()) == 2
            and controller.current_blocks()[0].translation == "T1\nT2"
        )
        controller.saveProject()
        saved_merge = json.loads(
            (merge_proj / "imgtrans_merge_proj.json").read_text(encoding="utf-8")
        )
        saved_merge_blocks = saved_merge.get("pages", {}).get("p1.png", [])
        controller.loadProject(str(merge_proj))
        _wait(80)
        reloaded_merge_ok = (
            len(saved_merge_blocks) == 2
            and saved_merge_blocks[0].get("translation") == "T1\nT2"
            and saved_merge_blocks[0].get("text") == ["line one", "line two"]
            and saved_merge_blocks[0].get("merged") is True
            and len(controller.current_blocks()) == 2
            and controller.current_blocks()[0].source_lines == ["line one", "line two"]
        )
        check(
            "workbench merge plans, merges, undoes and persists",
            merged_ok and merge_undo_ok and merge_redo_ok and reloaded_merge_ok and "1" in merge_msg,
            f"rows={len(merge_rows)} list={merge_list_count} msg={merge_msg!r} saved={saved_merge_blocks[:1]}",
        )

        # 16g. Workbench simple background fill: plan, fill inpainted layer, undo/redo
        inpaint_proj = feature_root / "inpaint_proj"
        inpaint_proj.mkdir()
        (inpaint_proj / "inpainted").mkdir()
        (inpaint_proj / "mask").mkdir()
        source_arr = np.full((300, 300, 3), 255, dtype=np.uint8)
        source_arr[100:140, 80:220] = 0
        Image.fromarray(source_arr).save(inpaint_proj / "p1.png")
        mask_arr = np.zeros((300, 300), dtype=np.uint8)
        mask_arr[95:145, 75:225] = 255
        Image.fromarray(mask_arr, "L").save(inpaint_proj / "mask" / "p1.png")
        inpaint_json = {
            "directory": str(inpaint_proj),
            "current_img": "p1.png",
            "pages": {
                "p1.png": [
                    {
                        "xyxy": [70, 90, 230, 150],
                        "text": ["txt"],
                        "translation": "t",
                        "fontformat": {"vertical": False},
                    }
                ]
            },
        }
        (inpaint_proj / "imgtrans_inpaint_proj.json").write_text(
            json.dumps(inpaint_json, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        controller.loadProject(str(inpaint_proj))
        _wait(80)
        controller.planWorkbenchSimpleInpaint()
        simple_rows = controller.workbenchSimpleRows
        controller.triggerAction("workbench_simple_inpaint")
        _wait(120)
        simple_win = ctx.find_child_window("workbenchSimpleInpaintWindow")
        simple_list = (
            find_item(simple_win, "workbenchSimpleInpaintList")
            if simple_win is not None
            else None
        )
        simple_list_count = int(simple_list.property("count")) if simple_list is not None else -1
        if simple_win is not None:
            simple_win.close()
        simple_msg = controller.applyWorkbenchSimpleInpaint([simple_rows[0]["key"]])
        out_path = inpaint_proj / "inpainted" / "p1.png"
        filled_arr = np.array(Image.open(out_path)) if out_path.is_file() else None
        simple_ok = (
            len(simple_rows) == 1
            and simple_rows[0]["simple"] == 1
            and simple_list_count == 1
            and filled_arr is not None
            and np.all(filled_arr[100:140, 80:220] > 200)
            and controller._pages[0].base_path == str(out_path)
        )
        controller.undo()
        simple_undo_ok = (
            not out_path.exists()
            and controller._pages[0].base_path == str(inpaint_proj / "p1.png")
        )
        controller.redo()
        simple_redo_ok = out_path.is_file() and controller._pages[0].base_path == str(out_path)
        check(
            "workbench simple fill plans, fills layer, undoes and redoes",
            simple_ok and simple_undo_ok and simple_redo_ok and "1" in simple_msg,
            f"rows={len(simple_rows)} list={simple_list_count} msg={simple_msg!r} exists={out_path.is_file()}",
        )
    finally:
        shutil.rmtree(feature_root, ignore_errors=True)

    # 17. Full FontFormat data model: effects/transforms/bubble roundtrip,
    #     non-empty rendering, history jump, and per-block multi-select rich text.
    fmt_root = Path(tempfile.mkdtemp(prefix="smoke_format_", dir=str(ROOT / "tmp" / "mainshell_agent")))
    try:
        import numpy as _np

        fmt_proj = fmt_root / "fmt_proj"
        MainWindowController.generate_demo_project(fmt_proj)
        fmt_json = fmt_proj / "imgtrans_fmt_proj.json"
        fmt_payload = json.loads(fmt_json.read_text(encoding="utf-8"))
        fmt_blocks = fmt_payload["pages"]["page_001.png"]
        fmt_blocks[0]["translation"] = "Alpha 文本"
        fmt_blocks[1]["translation"] = "Beta 文本"
        fmt_blocks[2]["translation"] = "Gamma 文本"
        fmt_blocks[0]["bubble"] = {
            "shape": "ellipse",
            "fill": "#ffe066",
            "border": True,
            "border_width": 3,
            "border_color": "#112233",
            "tail": {"angle": 180.0, "length": 0.4, "width": 0.3},
            "region": [6, 4, 320, 180],
        }
        fmt_blocks[0]["bubble_shape"] = {
            "frame": [120, 120, 490, 200],
            "nodes": [
                [0, 0, 0, 0, 0, 0],
                [1, 0, 1, 0, 0.3, 0],
                [1, 1, 1, 1, 1, 1],
                [0, 1, 0, 1, 0, 1],
            ],
        }
        fmt_blocks[0]["bubble_layout"] = True
        fmt_blocks[0]["bubble_group"] = "0123456789abcdef0123456789abcdef"
        fmt_blocks[0]["_source_font_size"] = 21.5
        fmt_blocks[0]["fontformat"].update(
            {
                "font_size": 32,
                "gradient_enabled": True,
                "gradient_start_color": [255, 0, 0],
                "gradient_end_color": [0, 0, 255],
                "gradient_angle": 35.0,
                "gradient_size": 1.2,
                "shadow_include_stroke": True,
                "glyph_slant_angle": 14.0,
                "text_effects": {
                    "overall_opacity": 0.9,
                    "effects": [
                        {
                            "effect_type": "shadow",
                            "shadow_type": "drop",
                            "angle": 45,
                            "distance": 0.12,
                            "blur": 0.2,
                            "spread": 0.02,
                            "paint": {"paint_type": "solid", "color": [10, 20, 30]},
                        },
                        {
                            "effect_type": "stroke",
                            "width": 0.08,
                            "position": "outside",
                            "paint": {"paint_type": "solid", "color": [255, 255, 255]},
                        },
                        {
                            "effect_type": "glow",
                            "glow_type": "outer",
                            "size": 0.2,
                            "spread": 0.02,
                            "paint": {"paint_type": "solid", "color": [0, 200, 120]},
                        },
                        {
                            "effect_type": "text_fill",
                            "paint": {
                                "paint_type": "linear_gradient",
                                "stops": [
                                    {"position": 0.0, "color": [255, 0, 0], "opacity": 1.0},
                                    {"position": 1.0, "color": [0, 0, 255], "opacity": 1.0},
                                ],
                                "angle": 35.0,
                                "scale": 2.4,
                            },
                        },
                    ],
                },
                "text_transform": [
                    {
                        "transform_type": "projective",
                        "horizontal_scale": 1.08,
                        "vertical_scale": 1.0,
                        "horizontal_slant": 8.0,
                        "rotation_z": 12.0,
                        "perspective": 0.1,
                    },
                    {"transform_type": "bend", "bend": 0.25},
                    {
                        "transform_type": "sine",
                        "frequency_x": 2,
                        "amplitude_x": 0.12,
                        "phase_x": 0.25,
                    },
                    {
                        "transform_type": "grid",
                        "horizontal_divisions": 2,
                        "vertical_divisions": 2,
                        "interpolation": "bilinear",
                        "control_points": [
                            [0, 0], [0.5, 0.05], [1, 0],
                            [0, 0.4], [0.5, 0.5], [1, 0.45],
                            [0, 1], [0.5, 0.95], [1, 1],
                        ],
                    },
                ],
                "unknown_ff_keep": {"stays": True},
            }
        )
        fmt_json.write_text(json.dumps(fmt_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        loaded_fmt = controller.loadProject(str(fmt_proj))
        _wait(80)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        fmt_blk0 = controller._find_block(0)
        effect_types_loaded = [e.effect_type for e in fmt_blk0.text_effects.effects]
        transform_types_loaded = [t.transform_type for t in fmt_blk0.text_transform]
        fields_loaded = (
            loaded_fmt
            and effect_types_loaded == ["shadow", "stroke", "glow", "text_fill"]
            and transform_types_loaded == ["projective", "bend", "sine", "grid"]
            and abs(fmt_blk0.glyph_slant_angle - 14.0) < 1e-6
            and fmt_blk0.shadow_include_stroke
            and fmt_blk0.gradient_enabled
            and fmt_blk0.gradient_start_color == (255, 0, 0)
            and fmt_blk0.gradient_end_color == (0, 0, 255)
            and abs(fmt_blk0.gradient_angle - 35.0) < 1e-6
            and abs(fmt_blk0.gradient_size - 1.2) < 1e-6
            and isinstance(fmt_blk0.bubble, dict)
            and fmt_blk0.bubble.get("shape") == "ellipse"
            and fmt_blk0.bubble.get("region") == [6.0, 4.0, 320.0, 180.0]
            and fmt_blk0.bubble_shape is not None
            and fmt_blk0.bubble_layout
            and fmt_blk0.bubble_group == "0123456789abcdef0123456789abcdef"
            and fmt_blk0._source_font_size == 21.5
            and controller._block_source_font_size(fmt_blk0) == 21.5
        )
        check(
            "full FontFormat effects/transforms/bubble parse",
            fields_loaded,
            f"effects={effect_types_loaded} transforms={transform_types_loaded} "
            f"slant={fmt_blk0.glyph_slant_angle} bubble={fmt_blk0.bubble}",
        )

        def _image_stats(image):
            if image is None or image.isNull():
                return 0, 0
            width, height = image.width(), image.height()
            arr = _np.frombuffer(
                image.constBits(), dtype=_np.uint8, count=image.sizeInBytes()
            ).reshape(height, image.bytesPerLine())[:, : width * 4].reshape(
                height, width, 4
            )
            alpha = int((arr[..., 3] > 0).sum())
            checksum = int(arr.astype(_np.uint64).sum())
            return alpha, checksum

        fmt_img = controller.block_text_image(0, 0)
        fmt_alpha, _ = _image_stats(fmt_img)
        bubble_fill_hits = 0
        if fmt_img is not None and not fmt_img.isNull():
            for yy in range(0, fmt_img.height(), 4):
                for xx in range(0, fmt_img.width(), 4):
                    color = fmt_img.pixelColor(xx, yy)
                    if (color.red(), color.green(), color.blue()) == (255, 224, 102):
                        bubble_fill_hits += 1
        check(
            "effects, transform and bubble render non-empty",
            fmt_alpha > 500 and bubble_fill_hits > 20,
            f"alpha={fmt_alpha} bubbleFillHits={bubble_fill_hits}",
        )

        # Each nonlinear/native transform type must render independently.
        transform_render_ok = True
        transform_render_detail = []
        for kind, params in (
            ("projective", [("rotation_z", 18.0)]),
            ("bend", [("bend", 0.35)]),
            ("sine", [("amplitude_x", 0.2), ("frequency_x", 2)]),
            (
                "grid",
                [
                    (
                        "control_points",
                        [
                            [0, 0], [0.5, 0.1], [1, 0],
                            [0, 0.4], [0.5, 0.5], [1, 0.5],
                            [0, 1], [0.5, 0.9], [1, 1],
                        ],
                    )
                ],
            ),
        ):
            controller.selectBlockOnly(2)
            while len(controller.selectedTransforms) > 0:
                controller.removeSelectedTransform(0)
            controller.addSelectedTransform(kind)
            for param_name, param_value in params:
                controller.setSelectedTransformParam(0, param_name, param_value)
            probe_img = controller.block_text_image(0, 2)
            probe_alpha, _ = _image_stats(probe_img)
            transform_render_detail.append(f"{kind}={probe_alpha}")
            if probe_alpha <= 0:
                transform_render_ok = False
        check(
            "projective/bend/sine/grid transforms render",
            transform_render_ok,
            ", ".join(transform_render_detail),
        )

        # Edit through the same controller APIs used by the right-panel popups.
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        controller.addSelectedEffect("stroke")
        controller.setSelectedEffectParam(0, "width", 0.05)
        controller.setSelectedEffectParam(0, "color", "#00ffff")
        controller.setSelectedGlyphSlant(18)
        controller.setSelectedTransformParam(0, "rotation_z", 20)
        controller.setSelectedBubbleParam("fill", "#00aa00")
        controller.setSelectedBubbleParam("tail_angle", 270)
        controller.setSelectedBubbleRegion(True, 8, 6, 300, 160)
        fmt_blk0 = controller._find_block(0)
        edited_state_ok = (
            len(fmt_blk0.text_effects.effects) == 5
            and sum(
                1 for e in fmt_blk0.text_effects.effects
                if e.effect_type == "stroke"
            ) == 2
            and abs(fmt_blk0.glyph_slant_angle - 18.0) < 1e-6
            and fmt_blk0.text_transform[0].rotation_z == 20.0
            and fmt_blk0.bubble.get("fill") == "#00aa00"
            and fmt_blk0.bubble.get("tail", {}).get("angle") == 270.0
            and fmt_blk0.bubble.get("region") == [8.0, 6.0, 300.0, 160.0]
        )
        saved_fmt = controller.saveProject()
        saved_fmt_payload = json.loads(fmt_json.read_text(encoding="utf-8"))
        saved_fmt_blk = saved_fmt_payload["pages"]["page_001.png"][0]
        saved_fmt_ff = saved_fmt_blk.get("fontformat", {})
        saved_effects = saved_fmt_ff.get("text_effects", {}).get("effects", [])
        saved_types = [e.get("effect_type") for e in saved_effects]
        saved_transforms = saved_fmt_ff.get("text_transform", [])
        saved_roundtrip_ok = (
            saved_fmt
            and saved_types.count("stroke") == 2
            and saved_types.count("shadow") == 1
            and saved_types.count("glow") == 1
            and saved_types.count("text_fill") == 1
            and saved_fmt_ff.get("glyph_slant_angle") == 18.0
            and abs(float(saved_transforms[0].get("rotation_z", 0)) - 20.0) < 1e-6
            and saved_fmt_ff.get("gradient_enabled") is True
            and saved_fmt_ff.get("shadow_include_stroke") is True
            and saved_fmt_ff.get("unknown_ff_keep") == {"stays": True}
            and saved_fmt_blk.get("bubble", {}).get("fill") == "#00aa00"
            and saved_fmt_blk.get("bubble", {}).get("tail", {}).get("angle") == 270.0
            and saved_fmt_blk.get("bubble", {}).get("region") == [8.0, 6.0, 300.0, 160.0]
            and isinstance(saved_fmt_blk.get("bubble_shape"), dict)
            and saved_fmt_blk.get("bubble_layout") is True
            and saved_fmt_blk.get("bubble_group") == "0123456789abcdef0123456789abcdef"
            and saved_fmt_blk.get("_source_font_size") == 21.5
        )
        check(
            "effects/transform/bubble/unknown JSON writeback",
            edited_state_ok and saved_roundtrip_ok,
            f"types={saved_types} transforms={len(saved_transforms)} "
            f"bubble={saved_fmt_blk.get('bubble')}",
        )

        controller.loadProject(str(fmt_proj))
        _wait(80)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        fmt_blk0 = controller._find_block(0)
        reloaded_fmt_ok = (
            len(fmt_blk0.text_effects.effects) == 5
            and abs(fmt_blk0.glyph_slant_angle - 18.0) < 1e-6
            and fmt_blk0.text_transform[0].rotation_z == 20.0
            and fmt_blk0.bubble is not None
            and fmt_blk0.bubble.get("fill") == "#00aa00"
            and fmt_blk0.bubble.get("region") == [8.0, 6.0, 300.0, 160.0]
            and fmt_blk0.bubble_shape is not None
            and fmt_blk0.bubble_layout
            and fmt_blk0.bubble_group == "0123456789abcdef0123456789abcdef"
            and fmt_blk0._source_font_size == 21.5
        )
        check(
            "reload restores effects/transform/bubble data",
            reloaded_fmt_ok,
            f"slant={fmt_blk0.glyph_slant_angle} effects={len(fmt_blk0.text_effects.effects)}",
        )

        # Undo/redo + real command history list/jump.
        fmt_blk0 = controller._find_block(0)
        before_transforms = len(fmt_blk0.text_transform)
        before_bubble_fill = fmt_blk0.bubble.get("fill")
        before_slant = fmt_blk0.glyph_slant_angle
        controller.setSelectedGlyphSlant(7)
        controller.addSelectedTransform("bend")
        controller.setSelectedBubbleParam("fill", "#123456")
        changed_ok = (
            abs(fmt_blk0.glyph_slant_angle - 7.0) < 1e-6
            and len(fmt_blk0.text_transform) == before_transforms + 1
            and fmt_blk0.bubble.get("fill") == "#123456"
        )
        history_entries = controller.historyEntries
        history_pos = controller.currentHistoryIndex
        history_states = [e for e in history_entries if not e.get("header")]
        history_shape_ok = (
            len(history_states) == history_pos
            and history_pos >= 3
            and all(isinstance(e.get("label"), str) and e["label"] for e in history_states)
            and history_entries[-1]["index"] == history_pos
            and all(e.get("applied") for e in history_states)
            and any(e.get("header") for e in history_entries)
        )
        jump_back_ok = controller.jumpHistory(history_pos - 3)
        undo_restored_ok = (
            abs(fmt_blk0.glyph_slant_angle - before_slant) < 1e-6
            and len(fmt_blk0.text_transform) == before_transforms
            and fmt_blk0.bubble.get("fill") == before_bubble_fill
        )
        jump_forward_ok = controller.jumpHistory(history_pos)
        redo_restored_ok = (
            abs(fmt_blk0.glyph_slant_angle - 7.0) < 1e-6
            and len(fmt_blk0.text_transform) == before_transforms + 1
            and fmt_blk0.bubble.get("fill") == "#123456"
        )
        check(
            "effects/transform/bubble undo-redo and history jump",
            changed_ok
            and history_shape_ok
            and jump_back_ok
            and undo_restored_ok
            and jump_forward_ok
            and redo_restored_ok,
            f"entries={len(history_entries)} pos={history_pos}",
        )

        # Multi-selection rich_text writes each block from its own content.
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        controller.clickBlock(1, True)
        before_rich0 = controller._find_block(0).rich_text
        before_rich1 = controller._find_block(1).rich_text
        rich_targets = controller.selectedBlockRichTexts()
        list_html = [
            f'<span style="color:#ff0000">{item["translation"]}</span>'
            for item in rich_targets
        ]
        multi_rich_ok = (
            len(rich_targets) == 2
            and rich_targets[0]["id"] == 0
            and rich_targets[1]["id"] == 1
            and rich_targets[0]["translation"] != rich_targets[1]["translation"]
            and controller.setSelectedRichTextList(list_html)
            and controller._find_block(0).rich_text == list_html[0]
            and controller._find_block(1).rich_text == list_html[1]
            and "Alpha" in controller._find_block(0).rich_text
            and "Beta" in controller._find_block(1).rich_text
            and controller._find_block(0).rich_text != controller._find_block(1).rich_text
        )
        controller.selectBlockOnly(0)
        controller.setSelectedRichText("<b>single</b>")
        single_ok = (
            controller.selectedRichText == "<b>single</b>"
            and controller._find_block(0).rich_text == "<b>single</b>"
            and controller._find_block(1).rich_text == list_html[1]
        )
        controller.undo()
        controller.undo()
        multi_undo_ok = (
            controller._find_block(0).rich_text == before_rich0
            and controller._find_block(1).rich_text == before_rich1
        )
        check(
            "multi-select rich text keeps per-block HTML and undoes",
            multi_rich_ok and single_ok and multi_undo_ok,
            f"r0={controller._find_block(0).rich_text!r} r1={controller._find_block(1).rich_text!r}",
        )

        # Right-panel popups expose real Bubble / Effects / Transform / History UI.
        controller.setTextEditMode(True)
        controller.selectBlockOnly(0)
        _wait(80)
        rail_bubble = find_item(window, "sectionBubbleButton")
        if rail_bubble is not None:
            _click_item(window, rail_bubble)
            force_frame(window)
            _wait(100)
            bubble_panel = find_item(window, "sectionPopup_bubble")
            bubble_fields_ok = (
                bubble_panel is not None
                and find_item(window, "bubbleEnabledToggle") is not None
                and find_item(window, "bubbleFillSwatch") is not None
                and find_item(window, "bubbleShapeSegment") is not None
                and find_item(window, "bubbleTailToggle") is not None
            )
            close_button = find_item(window, "sectionPopupClose_bubble")
            if close_button is not None:
                _click_item(window, close_button)
            else:
                _click_item(window, rail_bubble)
            _wait(80)
            rail_history = find_item(window, "sectionHistoryButton")
            if rail_history is not None:
                _click_item(window, rail_history)
                force_frame(window)
                _wait(100)
                history_panel = find_item(window, "sectionPopup_history")
                history_list = find_item(window, "historyList")
                history_ui_ok = history_panel is not None and history_list is not None
                close_button = find_item(window, "sectionPopupClose_history")
                if close_button is not None:
                    _click_item(window, close_button)
                else:
                    _click_item(window, rail_history)
                _wait(60)
            else:
                history_ui_ok = False
            check(
                "bubble and history popups expose real controls",
                bubble_fields_ok and history_ui_ok,
                f"bubble={bubble_fields_ok} history={history_ui_ok}",
            )
    finally:
        shutil.rmtree(fmt_root, ignore_errors=True)

    # 18. Remaining Tools workbench tools (palette / translation materials /
    #     global style library), search actions, soft keyboard and overflow.
    extra_root = Path(
        tempfile.mkdtemp(prefix="smoke_extra_", dir=str(ROOT / "tmp" / "mainshell_agent"))
    )
    old_glossary_path = getattr(pcfg.module, "llm_glossary_path", "")
    old_source_only = bool(getattr(pcfg, "symbol_keyboard_source_only", True))
    old_clip = bool(getattr(pcfg, "clip_text_overflow", True))
    old_overflow = bool(getattr(pcfg, "overflow_mode", False))
    try:
        extra_proj = extra_root / "extra_proj"
        MainWindowController.generate_demo_project(extra_proj)
        extra_json = extra_proj / "imgtrans_extra_proj.json"
        payload = json.loads(extra_json.read_text(encoding="utf-8"))
        payload["unknown_extra_keep"] = {"stays": True}
        payload["fg_palette"] = [{"rgb": [10, 20, 30], "role": "B", "keep_entry": "yes"}]
        payload["fg_palette_seq"] = 3
        extra_json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        controller.loadProject(str(extra_proj))
        _wait(120)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        wait_for_image(ctx)
        _wait(80)

        # 18a. page_search / global_search open and focus the search panel with
        #      the right scope (page scope filters to the current page).
        controller.toggleSearchPanel()
        if controller.searchPanelVisible:
            controller.toggleSearchPanel()
        _wait(60)
        focus_before = controller.searchFocusRevision
        controller.triggerAction("global_search")
        _wait(150)
        search_input = find_item(window, "searchInput")
        global_search_ok = (
            controller.searchPanelVisible
            and controller.searchScope == "global"
            and controller.searchFocusRevision == focus_before + 1
            and search_input is not None
        )
        controller.setSearchQuery("你好")
        _wait(60)
        global_count = controller.searchResultCount
        focus_before_page = controller.searchFocusRevision
        controller.triggerAction("page_search")
        _wait(120)
        page_search_ok = (
            controller.searchPanelVisible
            and controller.searchScope == "page"
            and controller.searchFocusRevision == focus_before_page + 1
            and controller.searchResultCount == global_count
            and global_count == 1
            and search_input is not None
        )
        controller.selectPage(1)
        _wait(100)
        page2_count = controller.searchResultCount
        controller.setSearchQuery("")
        controller.toggleSearchPanel()
        _wait(60)
        check(
            "page_search/global_search open panel with page scope filtering",
            global_search_ok
            and page_search_ok
            and page2_count == 0
            and not controller.searchPanelVisible,
            f"global={global_search_ok} page={page_search_ok} counts={global_count}/{page2_count}",
        )

        # 18b. Colors and speakers: dialog + project JSON palette roundtrip and
        #      canvas sampling.
        controller.selectPage(0)
        controller.triggerAction("workbench_fg_palette")
        _wait(150)
        palette_win = ctx.find_child_window("colorPaletteWindow")
        palette_items_ok = (
            palette_win is not None
            and palette_win.isVisible()
            and find_item(palette_win, "paletteSampleButton") is not None
            and find_item(palette_win, "paletteAddColorButton") is not None
            and find_item(palette_win, "paletteClearButton") is not None
        )
        initial_palette = controller.fgPalette
        palette_list = find_item(palette_win, "paletteList") if palette_win else None
        force_frame(palette_win) if palette_win else None
        role_field = (
            find_visual_item(palette_win, "paletteRoleField0") if palette_win else None
        )
        initial_role_ok = (
            len(initial_palette) == 1
            and initial_palette[0]["role"] == "B"
            and initial_palette[0]["hex"] == "#0a141e"
            and palette_list is not None
            and int(palette_list.property("count")) == 1
            and role_field is not None
            and role_field.property("fieldValue") == "Speaker B"
        )
        controller.setPaletteRole(0, "Alice")
        _wait(60)
        add_msg = controller.addPaletteColorHex("#ff0000")
        _wait(60)
        controller.setColorSampleMode(True)
        _wait(60)
        controller.requestFitToWindow()
        _wait(200)
        # Real canvas click in sampling mode (page point 100,100).
        zoom_now = float(canvas.property("zoom"))
        pan_x_now = float(canvas.property("panX"))
        pan_y_now = float(canvas.property("panY"))
        sample_scene = canvas.mapToScene(
            QPointF(100 * zoom_now + pan_x_now, 100 * zoom_now + pan_y_now)
        )
        QTest.mouseClick(
            window,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(round(sample_scene.x()), round(sample_scene.y())),
        )
        _wait(140)
        sampled_palette = controller.fgPalette
        dup_msg = controller.samplePaletteAt(100, 100)
        after_dup_palette = controller.fgPalette
        remove_msg = controller.removePaletteColor(1)
        _wait(80)
        saved_palette_payload = json.loads(extra_json.read_text(encoding="utf-8"))
        saved_palette = saved_palette_payload.get("fg_palette", [])
        palette_saved_ok = (
            len(sampled_palette) == 3
            and sampled_palette[0]["role"] == "Alice"
            and len(after_dup_palette) == 3
            and ("已" in dup_msg or "palette" in dup_msg)
            and len(saved_palette) == 2
            and saved_palette[0].get("keep_entry") == "yes"
            and saved_palette[0].get("role") == "Alice"
            and saved_palette_payload.get("unknown_extra_keep") == {"stays": True}
            and int(saved_palette_payload.get("fg_palette_seq", 0)) >= 4
        )
        if palette_win is not None:
            palette_win.close()
        _wait(100)
        controller.loadProject(str(extra_proj))
        _wait(80)
        reloaded_palette = controller.fgPalette
        palette_reload_ok = (
            len(reloaded_palette) == 2
            and reloaded_palette[0]["role"] == "Alice"
            and reloaded_palette[1]["displayRole"].startswith("Speaker ")
        )
        controller.clearPalette()
        _wait(60)
        cleared_payload = json.loads(extra_json.read_text(encoding="utf-8"))
        palette_clear_ok = (
            len(controller.fgPalette) == 0
            and "fg_palette" not in cleared_payload
            and int(cleared_payload.get("fg_palette_seq", 0)) >= 4
            and not controller.colorSampleMode
        )
        check(
            "colors and speakers edits, samples, saves and reloads palette",
            palette_items_ok
            and initial_role_ok
            and palette_saved_ok
            and palette_reload_ok
            and palette_clear_ok
            and bool(add_msg)
            and bool(remove_msg),
            f"items={palette_items_ok} init={initial_role_ok} save={palette_saved_ok} "
            f"reload={palette_reload_ok} clear={palette_clear_ok} sample={len(sampled_palette)}",
        )

        # 18c. Translation materials: glossary + story drafts, frequency
        #      prefill, apply and reload persistence.
        glossary_file = extra_root / "glossary_extra.json"
        glossary_file.write_text(
            json.dumps(
                [
                    {"src": "你好", "dst": "Hello", "info": "greeting"},
                    {"src": "再见", "dst": "Bye", "info": ""},
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        pcfg.module.llm_glossary_path = str(glossary_file)
        # Seed a repeated source→translation pair for the local prefill tool.
        controller._pages[0].blocks[0].source_lines = ["Hero"]
        controller._pages[0].blocks[0].translation = "英雄"
        controller._pages[1].blocks[0].source_lines = ["Hero"]
        controller._pages[1].blocks[0].translation = "英雄"
        controller.triggerAction("workbench_translation_prep")
        _wait(150)
        prep_win = ctx.find_child_window("translationPrepWindow")
        prep_items_ok = (
            prep_win is not None
            and prep_win.isVisible()
            and find_item(prep_win, "prepGlossaryList") is not None
            and find_item(prep_win, "prepSynopsisArea") is not None
            and find_item(prep_win, "prepApplyButton") is not None
        )
        ai_button = find_item(prep_win, "prepAiButton") if prep_win else None
        ai_disabled_ok = ai_button is not None and not bool(ai_button.property("enabled"))
        prep_prefill_btn = find_item(prep_win, "prepPrefillButton") if prep_win else None
        if prep_prefill_btn is not None:
            _click_item(prep_win, prep_prefill_btn)
        else:
            controller.prefillGlossaryFromFrequency()
        _wait(120)
        prefill_rows = controller.glossaryRows
        prefill_ok = len(prefill_rows) == 3 and any(
            row.get("src") == "Hero" and row.get("dst") == "英雄" for row in prefill_rows
        )
        controller.addGlossaryRow()
        _wait(60)
        new_row_index = len(controller.glossaryRows) - 1
        controller.setGlossaryRow(new_row_index, "测试", "Test", "note")
        controller.setStorySynopsis("A test synopsis")
        controller.setStoryPageSummary("page_001.png", "Page one summary")
        prep_apply_btn = find_item(prep_win, "prepApplyButton") if prep_win else None
        if prep_apply_btn is not None:
            _click_item(prep_win, prep_apply_btn)
        else:
            controller.applyTranslationPrep()
        _wait(150)
        applied_glossary = json.loads(glossary_file.read_text(encoding="utf-8"))
        applied_project = json.loads(extra_json.read_text(encoding="utf-8"))
        apply_ok = (
            len(applied_glossary) == 4
            and any(row.get("src") == "测试" and row.get("dst") == "Test" for row in applied_glossary)
            and isinstance(applied_project.get("llm_compact_memory"), dict)
            and applied_project["llm_compact_memory"].get("text") == "A test synopsis"
            and applied_project.get("image_info", {})
            .get("page_001.png", {})
            .get("llm_visual_summary")
            == "Page one summary"
            and applied_project.get("unknown_extra_keep") == {"stays": True}
            and not applied_project.get("image_info", {})
            .get("page_002.png", {})
            .get("llm_visual_summary")
        )
        if prep_win is not None:
            prep_win.close()
        _wait(80)
        controller.loadProject(str(extra_proj))
        _wait(80)
        controller.loadTranslationPrep()
        prep_reload_ok = (
            controller.storySynopsis == "A test synopsis"
            and any(
                row["pageName"] == "page_001.png" and row["summary"] == "Page one summary"
                for row in controller.storyPageSummaries
            )
            and len(controller.glossaryRows) == 4
        )
        pcfg.module.llm_glossary_path = old_glossary_path
        check(
            "translation materials edit prefill apply and reload glossary/story",
            prep_items_ok
            and ai_disabled_ok
            and prefill_ok
            and apply_ok
            and prep_reload_ok,
            f"items={prep_items_ok} ai={ai_disabled_ok} prefill={prefill_ok} "
            f"apply={apply_ok} reload={prep_reload_ok} rows={len(prefill_rows)}",
        )

        # 18d. Font Style Manager: global style library CRUD + persistence,
        #      never applying the template to any block.
        styles_file = extra_root / "global_styles_extra.json"
        controller.set_global_styles_path(str(styles_file))
        block_fonts_before = [
            (blk.font_family, blk.font_size, blk.frgb)
            for page in controller._pages
            for blk in page.blocks
        ]
        controller.triggerAction("font_style_manager")
        _wait(150)
        style_win = ctx.find_child_window("fontStyleManagerWindow")
        style_items_ok = (
            style_win is not None
            and style_win.isVisible()
            and find_item(style_win, "fontStyleList") is not None
            and find_item(style_win, "fontStyleNameField") is not None
            and find_item(style_win, "fontStyleFamilyField") is not None
            and find_item(style_win, "fontStyleTextColorField") is not None
            and find_item(style_win, "fontStyleVerticalCheck") is not None
        )
        style_new_btn = find_item(style_win, "fontStyleNewButton") if style_win else None
        if style_new_btn is not None:
            _click_item(style_win, style_new_btn)
        else:
            controller.newGlobalStyle()
        _wait(120)
        style_created = len(controller.globalStyles) == 1
        renamed = controller.renameGlobalStyle(0, "Hero Style")
        updated = controller.updateGlobalStyle(
            0,
            {
                "fontFamily": "SimHei",
                "fontSize": 30,
                "vertical": True,
                "textColor": "#ff0000",
                "strokeWidth": 2,
                "strokeColor": "#00ff00",
                "italic": True,
                "alignment": 1,
                "fontWeight": 700,
                "opacity": 0.5,
                "lineSpacing": 1.5,
                "letterSpacing": 1.2,
            },
        )
        _wait(100)
        style_updated = controller.globalStyles[0] if controller.globalStyles else {}
        style_dup_btn = find_item(style_win, "fontStyleDuplicateButton") if style_win else None
        if style_dup_btn is not None:
            _click_item(style_win, style_dup_btn)
        else:
            controller.duplicateGlobalStyle(0)
        _wait(100)
        duplicate_ok = (
            len(controller.globalStyles) == 2
            and controller.globalStyles[1]["name"] != controller.globalStyles[0]["name"]
            and controller.globalStyles[1]["fontFamily"] == "SimHei"
        )
        deleted = controller.deleteGlobalStyle(1)
        _wait(80)
        saved_styles = json.loads(styles_file.read_text(encoding="utf-8"))
        block_fonts_after = [
            (blk.font_family, blk.font_size, blk.frgb)
            for page in controller._pages
            for blk in page.blocks
        ]
        style_ok = (
            style_items_ok
            and style_created
            and renamed == "Hero Style"
            and updated
            and style_updated.get("name") == "Hero Style"
            and style_updated.get("vertical") is True
            and style_updated.get("textColor") == "#ff0000"
            and style_updated.get("strokeWidth") == 2.0
            and style_updated.get("strokeColor") == "#00ff00"
            and style_updated.get("italic") is True
            and style_updated.get("alignment") == 1
            and style_updated.get("fontWeight") == 700
            and duplicate_ok
            and deleted
            and len(controller.globalStyles) == 1
            and len(saved_styles) == 1
            and saved_styles[0].get("name") == "Hero Style"
            and saved_styles[0].get("fontformat", {}).get("font_family") == "SimHei"
            and block_fonts_before == block_fonts_after
        )
        check(
            "font style manager manages global style templates without touching blocks",
            style_ok,
            f"items={style_items_ok} created={style_created} updated={updated} "
            f"dup={duplicate_ok} deleted={deleted} saved={len(saved_styles)}",
        )

        # 18d2. Project-level base styles: flatten apply, variant apply/reset,
        #       ungrouped apply+promote, copy to/from library, persistence/undo.
        proj_tree = controller.projectStyleTree
        proj_node = next(
            (node for node in (proj_tree.get("nodes") or []) if node.get("identity", [None, None])[1] is False),
            (proj_tree.get("nodes") or [None])[0],
        )
        proj_base_index = int(proj_node.get("baseIndex", -1)) if proj_node else -1
        proj_horiz = lambda: [
            blk.font_size for page in controller._pages for blk in page.blocks if not blk.vertical
        ]
        proj_vert = lambda: [
            blk.font_size for page in controller._pages for blk in page.blocks if blk.vertical
        ]
        proj_initial_ok = (
            proj_base_index >= 0
            and proj_node.get("count") == 4
            and len(proj_node.get("variants") or []) == 4
            and len(proj_tree.get("ungrouped") or []) == 2
            and proj_horiz() == [34.0, 28.0, 36.0, 42.0]
            and proj_vert() == [30.0, 32.0]
        )
        proj_base_applied = controller.applyBaseStyle(proj_base_index, {"fontSize": 31})
        proj_tree_after_base = controller.projectStyleTree
        proj_node_after_base = next(
            (n for n in (proj_tree_after_base.get("nodes") or []) if int(n.get("baseIndex", -1)) == proj_base_index),
            {},
        )
        proj_base_ok = (
            proj_base_applied
            and proj_horiz() == [31.0, 31.0, 31.0, 31.0]
            and proj_vert() == [30.0, 32.0]
            and proj_node_after_base.get("count") == 4
            and len(proj_node_after_base.get("variants") or []) == 1
            and int((proj_node_after_base.get("variants") or [{}])[0].get("count", 0)) == 4
            and abs(float((proj_node_after_base.get("fields") or {}).get("fontSize", 0)) - 31.0) < 1e-6
        )
        controller.undo()
        proj_undo_ok = (
            proj_horiz() == [34.0, 28.0, 36.0, 42.0]
            and proj_vert() == [30.0, 32.0]
        )
        proj_tree_undo = controller.projectStyleTree
        node_undo = next(
            (n for n in (proj_tree_undo.get("nodes") or []) if int(n.get("baseIndex", -1)) == proj_base_index),
            {},
        )
        variant_34 = next(
            (v for v in (node_undo.get("variants") or []) if abs(float(v.get("fontSize", 0)) - 34.0) < 1e-6),
            None,
        )
        variant_applied = bool(variant_34) and controller.applyVariantStyle(
            proj_base_index, str(variant_34.get("variantKey") or ""), {"fontSize": 35}
        )
        proj_variant_ok = variant_applied and proj_horiz() == [35.0, 28.0, 36.0, 42.0]
        controller.undo()
        proj_variant_undo_ok = proj_horiz() == [34.0, 28.0, 36.0, 42.0]
        controller.resetVariantToBase(proj_base_index, str((variant_34 or {}).get("variantKey") or ""))
        proj_reset_ok = proj_horiz() == [24.0, 28.0, 36.0, 42.0]
        controller.undo()
        proj_reset_undo_ok = proj_horiz() == [34.0, 28.0, 36.0, 42.0]
        entry_30 = next(
            (e for e in (proj_tree_undo.get("ungrouped") or []) if abs(float(e.get("fontSize", 0)) - 30.0) < 1e-6),
            None,
        )
        sig_applied = bool(entry_30) and controller.applyUngroupedStyle(
            str(entry_30.get("signature") or ""), {"fontSize": 33}
        )
        proj_sig_ok = sig_applied and proj_vert() == [33.0, 32.0]
        proj_tree_sig = controller.projectStyleTree
        entry_33 = next(
            (e for e in (proj_tree_sig.get("ungrouped") or []) if abs(float(e.get("fontSize", 0)) - 33.0) < 1e-6),
            None,
        )
        proj_promote_ok = bool(entry_33) and controller.promoteUngroupedStyle(
            str(entry_33.get("signature") or "")
        )
        proj_tree_promoted = controller.projectStyleTree
        promoted_node = next(
            (n for n in (proj_tree_promoted.get("nodes") or [])
             if (n.get("identity") or [None, None])[1] is True),
            {},
        )
        proj_promote_tree_ok = (
            proj_promote_ok
            and len(proj_tree_promoted.get("nodes") or []) == 2
            and promoted_node.get("count") == 2
            and len(promoted_node.get("variants") or []) == 1
        )
        renamed_base = controller.renameBaseStyle(proj_base_index, "Body")
        proj_rename_ok = (
            renamed_base == "Body"
            and any(
                n.get("name") == "Body"
                for n in (controller.projectStyleTree.get("nodes") or [])
            )
        )
        copy_ok = controller.copyLibraryStyleToProject(0, False) == "ok"
        proj_tree_copied = controller.projectStyleTree
        proj_copy_ok = copy_ok and len(proj_tree_copied.get("nodes") or []) == 3
        cleaned = controller.cleanUnusedBaseStyles()
        proj_tree_cleaned = controller.projectStyleTree
        proj_clean_ok = cleaned == 1 and len(proj_tree_cleaned.get("nodes") or []) == 2
        controller.saveProject()
        json_path = Path(controller._project_json_path or "")
        saved_proj = json.loads(json_path.read_text(encoding="utf-8")) if json_path.is_file() else {}
        saved_base_styles = saved_proj.get("base_styles") or []
        proj_persist_ok = (
            len(saved_base_styles) == 2
            and any(entry.get("name") == "Body" for entry in saved_base_styles)
            and any(
                abs(float((entry.get("fontformat") or {}).get("font_size", 0)) - 33.0) < 1e-6
                for entry in saved_base_styles
            )
        )
        check(
            "project styles flatten/variant/ungrouped/promote/library/persist",
            proj_initial_ok
            and proj_base_ok
            and proj_undo_ok
            and proj_variant_ok
            and proj_variant_undo_ok
            and proj_reset_ok
            and proj_reset_undo_ok
            and proj_sig_ok
            and proj_promote_tree_ok
            and proj_rename_ok
            and proj_copy_ok
            and proj_clean_ok
            and proj_persist_ok,
            f"init={proj_initial_ok} base={proj_base_ok} undo={proj_undo_ok} "
            f"variant={proj_variant_ok}/{proj_variant_undo_ok} reset={proj_reset_ok}/{proj_reset_undo_ok} "
            f"sig={proj_sig_ok} promote={proj_promote_tree_ok} rename={proj_rename_ok} "
            f"copy={proj_copy_ok} clean={proj_clean_ok} persist={proj_persist_ok}",
        )
        if style_win is not None:
            style_win.close()
        controller.set_global_styles_path("")
        _wait(60)

        # 18e. Soft Keyboard toggle opens/closes the symbol panel on editor focus
        #      (legacy source-only scope).
        pcfg.symbol_keyboard_source_only = True
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        _wait(100)
        controller.setSoftKeyboardEnabled(False)
        _wait(60)
        controller.setSoftKeyboardEnabled(True)
        _wait(80)
        symbol_closed_initially = not section_open("symbol")
        source_editor = find_item(window, "sourceTextEditor")
        translation_editor = find_item(window, "translationTextEditor")
        if translation_editor is not None:
            _click_item(window, translation_editor)
            _wait(100)
        translation_no_popup = not section_open("symbol")
        if source_editor is not None:
            _click_item(window, source_editor)
            _wait(120)
        symbol_panel = find_item(window, "symbolPanel")
        soft_open_ok = (
            section_open("symbol")
            and symbol_panel is not None
            and symbol_panel.property("customChars") == controller.quickSymbolCustomChars
        )
        controller.setSoftKeyboardEnabled(False)
        _wait(120)
        soft_close_ok = not section_open("symbol")
        pcfg.symbol_keyboard_source_only = old_source_only
        check(
            "soft keyboard toggle drives symbol panel from source editor focus",
            symbol_closed_initially
            and translation_no_popup
            and soft_open_ok
            and soft_close_ok,
            f"init={symbol_closed_initially} trans={translation_no_popup} "
            f"open={soft_open_ok} close={soft_close_ok}",
        )

        # 18f. Overflow mode overlay + Overflow Clip rendering toggle.
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        _wait(60)
        base_rect = controller.blockRect(0)
        base_w = max(1, int(round(base_rect[2])))
        base_h = max(1, int(round(base_rect[3])))
        long_text = "\n".join(f"Line {i}" for i in range(30))
        controller.setSelectedTranslationText(long_text)
        _wait(120)
        metrics_overflow, render_w, render_h = controller.block_render_metrics(0, 0)
        controller.setOverflowMode(True)
        _wait(100)
        overlay = find_item(window, "overflowOverlay")
        overwrite_visible = overlay is not None and bool(overlay.property("visible"))
        controller.setOverflowMode(False)
        _wait(80)
        overlay_hidden = overlay is not None and not bool(overlay.property("visible"))
        ctx.settings.setClipTextOverflow(True)
        _wait(120)
        clipped_img = controller.block_text_image(0, 0)
        clipped_dims = (
            clipped_img.width() if clipped_img is not None else 0,
            clipped_img.height() if clipped_img is not None else 0,
        )
        model_overflow = bool(
            controller.blocks_model.data(
                controller.blocks_model.index(0, 0),
                TextBlockModel.TextOverflowRole,
            )
        )
        rev_before_toggle = controller.textRevision
        ctx.settings.setClipTextOverflow(False)
        _wait(150)
        expanded_img = controller.block_text_image(0, 0)
        expanded_dims = (
            expanded_img.width() if expanded_img is not None else 0,
            expanded_img.height() if expanded_img is not None else 0,
        )
        expanded_role = bool(
            controller.blocks_model.data(
                controller.blocks_model.index(0, 0),
                TextBlockModel.TextOverflowRole,
            )
        )
        rev_after_toggle = controller.textRevision
        ctx.settings.setClipTextOverflow(True)
        _wait(150)
        restored_img = controller.block_text_image(0, 0)
        restored_dims = (
            restored_img.width() if restored_img is not None else 0,
            restored_img.height() if restored_img is not None else 0,
        )
        overflow_ok = (
            metrics_overflow
            and (render_w > base_w + 0.5 or render_h > base_h + 0.5)
            and overwrite_visible
            and overlay_hidden
            and clipped_dims == (base_w, base_h)
            and model_overflow
            and rev_after_toggle > rev_before_toggle
            and (expanded_dims[0] > base_w or expanded_dims[1] > base_h)
            and expanded_role
            and restored_dims == (base_w, base_h)
        )
        pcfg.clip_text_overflow = old_clip
        pcfg.overflow_mode = old_overflow
        controller.onClipTextOverflowChanged()
        _wait(80)
        check(
            "overflow mode overlay and overflow clip rendering toggle",
            overflow_ok,
            f"metrics={metrics_overflow} size={base_w}x{base_h}->{expanded_dims} "
            f"clip={clipped_dims} overlay={overwrite_visible}/{overlay_hidden}",
        )
    finally:
        pcfg.module.llm_glossary_path = old_glossary_path
        pcfg.symbol_keyboard_source_only = old_source_only
        pcfg.clip_text_overflow = old_clip
        pcfg.overflow_mode = old_overflow
        try:
            controller.set_global_styles_path("")
            controller.setSoftKeyboardEnabled(False)
            controller.setOverflowMode(old_overflow)
            controller.onClipTextOverflowChanged()
        except Exception:
            pass
        shutil.rmtree(extra_root, ignore_errors=True)

    # 19. Region re-detect, Photoshop external editing, inpaint history,
    #     TCY rich-text toggle, soft-keyboard backspace/focus and multi-select
    #     conversion.
    late_root = Path(
        tempfile.mkdtemp(prefix="smoke_late_", dir=str(ROOT / "tmp" / "mainshell_agent"))
    )
    old_photoshop_path = pcfg.drawpanel.photoshop_path
    old_late_keyboard_source_only = bool(getattr(pcfg, "symbol_keyboard_source_only", True))
    try:
        import numpy as _np_late
        from PIL import Image as _PILImage
        from PySide6.QtGui import QColor as _QColorLate
        from PySide6.QtGui import QImage as _QImageLate

        late_proj = late_root / "late_proj"
        MainWindowController.generate_demo_project(late_proj)
        controller.loadProject(str(late_proj))
        wait_for_image(ctx)
        _wait(120)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        controller.requestFitToWindow()
        _wait(120)
        force_frame(window)

        # 19a. Region re-detect: too-small guard, canvas drag gesture,
        #      real worker plan with a deterministic fake detector, writeback,
        #      mask merge, undo/redo and explicit detector failure.
        tiny_rejected = not controller.requestRegionRedetect(10, 10, 12, 12)
        tiny_status = controller.statusMessage == QCoreApplication.translate(
            "RegionRedetectTool", "The box is too small"
        )
        old_block_translations = [blk.translation for blk in controller.current_blocks()]
        old_trans0 = controller.current_blocks()[0].translation
        mask_before = controller.maskPixelValue(200, 160)

        original_build_job = controller._build_redetect_job

        def _fake_redetect_job(page, rect):
            job = original_build_job(page, rect)
            job["fake_detector"] = {
                "blocks": [
                    {
                        "lines": [[[140, 140], [430, 140], [430, 200], [140, 200]]],
                        "text": ["FAKE-OCR"],
                        "src_is_vertical": False,
                    }
                ],
                "mask_rect": [120, 120, 440, 220],
            }
            job["ocr_module"] = ""
            return job

        controller._build_redetect_job = _fake_redetect_job
        redetect_button = find_item(window, "redetectModeButton")
        redetect_click_ok = False
        if redetect_button is not None:
            _click_item(window, redetect_button)
            redetect_click_ok = bool(controller.redetectMode)
        drag_started = False
        if canvas is not None and controller.redetectMode:
            zoom = float(canvas.property("zoom"))
            pan_x = float(canvas.property("panX"))
            pan_y = float(canvas.property("panY"))

            def _late_page_to_scene(px: float, py: float) -> QPointF:
                return canvas.mapToScene(QPointF(px * zoom + pan_x, py * zoom + pan_y))

            d_start = _late_page_to_scene(130, 130)
            d_mid = _late_page_to_scene(280, 180)
            d_end = _late_page_to_scene(450, 240)
            QTest.mousePress(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(d_start.x()), round(d_start.y())),
            )
            _wait(50)
            drag_started = bool(canvas.property("redetectDragActive"))
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove,
                    d_mid,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                ),
            )
            _wait(50)
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove,
                    d_end,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                ),
            )
            _wait(50)
            QTest.mouseRelease(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(d_end.x()), round(d_end.y())),
            )
        deadline = time.time() + 90
        while controller.redetectRunning and time.time() < deadline:
            _wait(100)
        _wait(160)
        redetect_blocks = controller.current_blocks()
        redetect_added = any(blk.source_lines == ["FAKE-OCR"] for blk in redetect_blocks)
        redetect_replaced = len(redetect_blocks) == len(old_block_translations) and not any(
            blk.translation == old_trans0 for blk in redetect_blocks
        )
        redetect_mask_ok = controller.maskPixelValue(200, 160) == 255
        expected_added_status = (
            QCoreApplication.translate(
                "RegionRedetectTool", "Region re-detect: added %1, replaced %2"
            )
            .replace("%1", "1")
            .replace("%2", "1")
        )
        redetect_status_ok = controller.statusMessage == expected_added_status
        redetect_history = controller.historyEntries
        redetect_history_ok = bool(redetect_history) and (
            redetect_history[-1].get("kind") == "redetect"
            and redetect_history[-1].get("label")
            == QCoreApplication.translate("UndoCommand", "Region Re-detect")
        )
        controller.undo()
        undo_blocks = controller.current_blocks()
        redetect_undo_ok = [blk.translation for blk in undo_blocks] == old_block_translations
        redetect_mask_stays = controller.maskPixelValue(200, 160) == 255
        controller.redo()
        redo_blocks = controller.current_blocks()
        redetect_redo_ok = any(blk.source_lines == ["FAKE-OCR"] for blk in redo_blocks)
        before_fail_blocks = len(controller.current_blocks())
        before_fail_history = len(controller.historyEntries)

        def _broken_redetect_job(page, rect):
            job = original_build_job(page, rect)
            job["detector_name"] = "definitely_missing_detector"
            job["ocr_module"] = ""
            return job

        controller._build_redetect_job = _broken_redetect_job
        controller.requestRegionRedetect(130, 130, 450, 240)
        deadline = time.time() + 90
        while controller.redetectRunning and time.time() < deadline:
            _wait(100)
        _wait(120)
        fail_status_prefix = QCoreApplication.translate(
            "RegionRedetectTool", "Region re-detect failed, see the log for details"
        )
        redetect_failure_ok = (
            controller.statusMessage.startswith(fail_status_prefix)
            and len(controller.current_blocks()) == before_fail_blocks
            and len(controller.historyEntries) == before_fail_history
        )
        controller._build_redetect_job = original_build_job
        controller.setRedetectMode(False)
        controller.undo()  # restore original blocks before later feature checks
        _wait(60)
        check(
            "region re-detect drag runs worker, writes blocks/mask and undoes",
            tiny_rejected
            and tiny_status
            and redetect_click_ok
            and drag_started
            and redetect_added
            and redetect_replaced
            and redetect_mask_ok
            and redetect_status_ok
            and redetect_history_ok
            and redetect_undo_ok
            and redetect_mask_stays
            and redetect_redo_ok
            and redetect_failure_ok,
            f"tiny={tiny_rejected}/{tiny_status} click={redetect_click_ok} drag={drag_started} "
            f"added={redetect_added} replaced={redetect_replaced} mask={mask_before}->{controller.maskPixelValue(200,160)} "
            f"status={controller.statusMessage!r}",
        )

        # 19b. Photoshop edit/refresh: not-found prompt, detached launch seam,
        #      dimension validation, inpainted layer writeback and undo/redo.
        pcfg.drawpanel.photoshop_path = ""
        original_find_ps = controller._find_photoshop_path_registry
        controller._find_photoshop_path_registry = staticmethod(lambda: None)
        original_launch = controller._launch_detached_program
        launch_calls: list[tuple[str, list[str]]] = []
        controller._launch_detached_program = (
            lambda program, args: launch_calls.append((program, list(args))) or True
        )
        controller.triggerAction("edit_in_photoshop")
        ps_missing_status = QCoreApplication.translate(
            "DrawingPanel",
            "Photoshop was not found.\n\nPlease set the path in:\nSettings → App → Photoshop Path",
        )
        ps_missing_ok = controller.statusMessage == ps_missing_status and not launch_calls
        fake_ps = late_root / "FakePhotoshop.exe"
        fake_ps.write_bytes(b"")
        pcfg.drawpanel.photoshop_path = str(fake_ps)
        edit_launched = controller.editInPhotoshop()
        ps_page = controller._pages[controller.currentPageIndex]
        ps_png = late_proj / "inpainted" / f"{Path(ps_page.name).stem}.png"

        def _ps_png_ok(path: Path, width: int, height: int) -> bool:
            image = _QImageLate(str(path))
            return not image.isNull() and image.width() == width and image.height() == height

        edit_layer_ok = (
            edit_launched
            and ps_png.is_file()
            and len(launch_calls) == 1
            and launch_calls[0][0] == str(fake_ps)
            and launch_calls[0][1] == [str(ps_png)]
            and _ps_png_ok(ps_png, ps_page.width, ps_page.height)
        )

        # wrong dimensions → explicit message, base layer untouched
        _PILImage.new("RGB", (40, 40), (1, 2, 3)).save(ps_png)
        base_before_refresh = ps_page.base_path
        bad_refresh = controller.refreshFromPhotoshop()
        dims_status = QCoreApplication.translate(
            "DrawingPanel",
            "Image dimensions changed. Please undo in Photoshop and save again with the original dimensions.",
        )
        bad_refresh_ok = (
            not bad_refresh
            and controller.statusMessage == dims_status
            and ps_page.base_path == base_before_refresh
        )
        edited_img = _QImageLate(
            int(ps_page.width), int(ps_page.height), _QImageLate.Format.Format_RGB32
        )
        edited_img.fill(_QColorLate(12, 34, 56))
        edited_saved = edited_img.save(str(ps_png), "PNG")
        refresh_ok = controller.refreshFromPhotoshop()
        wait_for_image(ctx)
        _wait(160)
        base_after = controller.cached_page_image("base", controller.currentPageIndex)
        edited_pixel = base_after.pixelColor(20, 20) if base_after is not None else None
        photoshop_history = controller.historyEntries
        photoshop_history_ok = bool(photoshop_history) and (
            photoshop_history[-1].get("kind") == "photoshop"
            and photoshop_history[-1].get("label")
            == QCoreApplication.translate("DrawingPanel", "Refresh from Photoshop")
        )
        ps_refresh_ok = (
            edited_saved
            and refresh_ok
            and ps_page.base_path == str(ps_png)
            and edited_pixel is not None
            and (edited_pixel.red(), edited_pixel.green(), edited_pixel.blue()) == (12, 34, 56)
            and photoshop_history_ok
        )
        controller.undo()
        wait_for_image(ctx)
        _wait(160)
        undo_base = controller.cached_page_image("base", controller.currentPageIndex)
        undo_pixel = undo_base.pixelColor(20, 20) if undo_base is not None else None
        undo_not_edited = undo_pixel is not None and (
            undo_pixel.red(), undo_pixel.green(), undo_pixel.blue()
        ) != (12, 34, 56)
        controller.redo()
        wait_for_image(ctx)
        _wait(160)
        redo_base = controller.cached_page_image("base", controller.currentPageIndex)
        redo_pixel = redo_base.pixelColor(20, 20) if redo_base is not None else None
        redo_edited = redo_pixel is not None and (
            redo_pixel.red(), redo_pixel.green(), redo_pixel.blue()
        ) == (12, 34, 56)
        check(
            "Photoshop edit/refresh writes inpainted PNG, validates size and undoes",
            ps_missing_ok
            and edit_layer_ok
            and bad_refresh_ok
            and ps_refresh_ok
            and undo_not_edited
            and redo_edited,
            f"missing={ps_missing_ok} edit={edit_layer_ok} bad={bad_refresh_ok} "
            f"refresh={ps_refresh_ok} undo={undo_not_edited} redo={redo_edited}",
        )
        if original_launch is not None:
            controller._launch_detached_program = original_launch
        controller._find_photoshop_path_registry = original_find_ps
        pcfg.drawpanel.photoshop_path = old_photoshop_path

        # 19c. DrawingPanel rail history opens the real unified HistoryPanel
        #      with jump/undo controls.
        controller.setPaintMode(True)
        _wait(100)
        controller.setInpaintHistoryVisible(False)
        _wait(40)
        history_rail = find_item(window, "drawingHistoryRailButton")
        if history_rail is not None:
            _click_item(window, history_rail)
            force_frame(window)
            _wait(140)
        history_popup = find_item(window, "inpaintHistoryPopup")
        history_panel = find_item(window, "historyPanel")
        history_list = find_item(window, "historyList")
        history_undo_btn = find_item(window, "historyUndoButton")
        history_redo_btn = find_item(window, "historyRedoButton")
        history_open_ok = (
            controller.inpaintHistoryVisible
            and history_popup is not None
            and bool(history_popup.property("opened"))
            and history_panel is not None
            and history_list is not None
        )
        history_pos_before = controller.currentHistoryIndex
        if history_undo_btn is not None:
            _click_item(window, history_undo_btn)
            _wait(100)
        history_undo_clicked = controller.currentHistoryIndex < history_pos_before
        if history_redo_btn is not None:
            _click_item(window, history_redo_btn)
            _wait(100)
        history_redo_clicked = controller.currentHistoryIndex == history_pos_before
        close_history = find_item(window, "inpaintHistoryCloseButton")
        if close_history is not None:
            _click_item(window, close_history)
            _wait(80)
        history_closed = not controller.inpaintHistoryVisible
        check(
            "drawing panel rail history opens unified HistoryPanel",
            history_open_ok
            and history_undo_clicked
            and history_redo_clicked
            and history_closed,
            f"open={history_open_ok} undo={history_undo_clicked} redo={history_redo_clicked} closed={history_closed}",
        )
        controller.setPaintMode(False)
        controller.setTextEditMode(True)
        _wait(80)

        # 19d. TCY button writes text-combine-upright rich_text and reflects state.
        controller.selectPage(0)
        tcy_block = controller.current_blocks()[0]
        controller.selectBlockOnly(tcy_block.bid)
        controller.setSelectedTranslationText("12AB")
        controller.setSelectedVertical(True)
        _wait(100)
        tcy_img_before = controller.block_text_image(0, 0)
        tcy_button = find_item(window, "tcyButton")
        if tcy_button is not None:
            _click_item(window, tcy_button)
            force_frame(window)
            _wait(120)
        tcy_on = controller.selectedTcyEnabled
        tcy_markup = tcy_block.rich_text
        tcy_checked = bool(tcy_button.property("selected")) if tcy_button is not None else False
        tcy_img_after = controller.block_text_image(0, 0)

        def _late_img_sum(image) -> int:
            if image is None or image.isNull():
                return 0
            arr = _np_late.frombuffer(
                image.constBits(), dtype=_np_late.uint8, count=image.sizeInBytes()
            )
            return int(arr.astype(_np_late.uint64).sum())

        tcy_render_changed = _late_img_sum(tcy_img_before) != _late_img_sum(tcy_img_after)
        controller.undo()
        tcy_undo_ok = tcy_block.rich_text == "" and not controller.selectedTcyEnabled
        controller.redo()
        tcy_redo_ok = "text-combine-upright" in tcy_block.rich_text and controller.selectedTcyEnabled
        controller.undo()
        _wait(60)
        check(
            "TCY toggle applies rich_text span, echoes state and undoes",
            tcy_button is not None
            and tcy_on
            and "text-combine-upright" in tcy_markup
            and "all" in tcy_markup
            and tcy_checked
            and tcy_render_changed
            and tcy_undo_ok
            and tcy_redo_ok,
            f"on={tcy_on} checked={tcy_checked} html={tcy_markup!r} "
            f"render={tcy_render_changed} undo={tcy_undo_ok} redo={tcy_redo_ok}",
        )

        # 19d2. Auto TCY rewrites existing rich text without dropping styles.
        old_tcy_enabled = bool(pcfg.auto_tate_chu_yoko.enabled)
        old_tcy_max = int(pcfg.auto_tate_chu_yoko.max_length)
        old_tcy_translation = tcy_block.translation
        old_tcy_vertical = bool(tcy_block.vertical)
        old_tcy_rich = tcy_block.rich_text
        try:
            pcfg.auto_tate_chu_yoko.enabled = True
            pcfg.auto_tate_chu_yoko.max_length = 2
            controller.selectBlockOnly(tcy_block.bid)
            controller.setSelectedVertical(True)
            controller.setSelectedTranslationText("A12B")
            styled_html = '<p style="font-weight:700;">A12B</p>'
            controller.setSelectedRichText(styled_html)
            auto_tcy_count = controller.applyAutoTateChuYoko()
            auto_tcy_html = controller.selectedRichText
            auto_tcy_ok = (
                auto_tcy_count >= 1
                and "font-weight:700" in auto_tcy_html
                and "text-combine-upright" in auto_tcy_html
                and auto_tcy_html != styled_html
            )
            controller.undo()
            auto_tcy_undo = controller.selectedRichText == styled_html
        finally:
            pcfg.auto_tate_chu_yoko.enabled = old_tcy_enabled
            pcfg.auto_tate_chu_yoko.max_length = old_tcy_max
            controller.selectBlockOnly(tcy_block.bid)
            controller.setSelectedVertical(old_tcy_vertical)
            controller.setSelectedTranslationText(old_tcy_translation)
            if old_tcy_rich:
                controller.setSelectedRichText(old_tcy_rich)
        check(
            "auto TCY rewrites rich text while preserving other styles",
            auto_tcy_ok and auto_tcy_undo,
            f"count={auto_tcy_count} html={auto_tcy_html!r} undo={auto_tcy_undo}",
        )

        # 19e. Soft keyboard: translation focus opens when source-only is off,
        #      Backspace deletes at cursor, focus leaving the editor closes it.
        pcfg.symbol_keyboard_source_only = False
        controller.setSoftKeyboardEnabled(True)
        _wait(80)
        controller.selectPage(0)
        kb_block = controller.current_blocks()[0]
        controller.selectBlockOnly(kb_block.bid)
        controller.setSelectedTranslationText("ABCD")
        _wait(80)
        translation_editor = find_item(window, "translationTextEditor")
        if translation_editor is not None:
            _click_item(window, translation_editor)
            _wait(140)
            translation_editor.setProperty("cursorPosition", 4)
            _wait(40)
        translation_open_ok = section_open("symbol")
        backspace_key = find_item(window, "symbolBackspaceKey")
        if backspace_key is not None:
            _click_item(window, backspace_key)
            force_frame(window)
            _wait(120)
        after_backspace = controller.selectedTranslationText
        controller.undo()
        after_backspace_undo = controller.selectedTranslationText
        # Clicking a non-focusable MouseArea also dismisses the soft keyboard.
        # The first click outside only dismisses the symbol card (it consumes
        # the press), so click the editor twice to reopen it.
        if translation_editor is not None:
            _click_item(window, translation_editor)
            _wait(120)
            if not section_open("symbol"):
                _click_item(window, translation_editor)
                _wait(140)
        reopened_for_click_away = section_open("symbol")
        block_list = find_item(window, "blockListView")
        if block_list is not None:
            _click_qml(
                window,
                block_list,
                QPointF(
                    block_list.property("width") / 2.0,
                    max(1.0, block_list.property("height") - 10.0),
                ),
            )
            _wait(160)
        click_away_closed = not section_open("symbol")
        # Focus leaving the editor to another focusable control closes popup.
        if translation_editor is not None:
            _click_item(window, translation_editor)
            _wait(140)
        leave_target = find_item(window, "fontSizeCombo")
        if leave_target is not None:
            _click_item(window, leave_target)
            _wait(160)
        elif translation_editor is not None:
            translation_editor.setProperty("focus", False)
            _wait(160)
        focus_close_ok = not section_open("symbol")
        active_focus = window.activeFocusItem()
        focus_name = active_focus.objectName() if active_focus is not None else ""
        panel_root = find_item(window, "typingPanel")
        panel_panel_key = "symbol-open" if section_open("symbol") else ""
        controller.setSoftKeyboardEnabled(False)
        _wait(100)
        pcfg.symbol_keyboard_source_only = old_late_keyboard_source_only
        check(
            "soft keyboard opens on translation focus, backspaces and closes on blur",
            translation_open_ok
            and backspace_key is not None
            and after_backspace == "ABC"
            and after_backspace_undo == "ABCD"
            and reopened_for_click_away
            and click_away_closed
            and focus_close_ok,
            f"open={translation_open_ok} backspace={after_backspace!r} undo={after_backspace_undo!r} "
            f"clickaway={reopened_for_click_away}/{click_away_closed} "
            f"close={focus_close_ok} target={leave_target is not None} focus={focus_name!r} "
            f"panel={panel_panel_key!r}",
        )

        # 19f. ConvertPanel multi-selection converts each block independently.
        controller.setTextEditMode(True)
        controller.selectPage(0)
        late_blocks = controller.current_blocks()
        first_blk = late_blocks[0]
        second_blk = late_blocks[1]
        controller.selectBlockOnly(first_blk.bid)
        controller.setSelectedTranslationText("ＡＢ")
        controller.selectBlockOnly(second_blk.bid)
        controller.setSelectedTranslationText("ＣＤ")
        controller.selectBlockOnly(first_blk.bid)
        controller.clickBlock(second_blk.bid, True)
        _wait(80)
        convert_rail = find_item(window, "symbolConvertButton")
        if convert_rail is not None:
            _click_item(window, convert_rail)
            force_frame(window)
            _wait(140)
        convert_btn = find_visual_item(window, "convertOp_full_to_half")
        convert_panel = find_item(window, "convertPanel")
        if convert_btn is not None:
            _click_item(window, convert_btn)
            _wait(150)
        convert_ok = (
            convert_panel is not None
            and convert_btn is not None
            and first_blk.translation == "AB"
            and second_blk.translation == "CD"
        )
        controller.undo()
        convert_undo_ok = first_blk.translation == "ＡＢ" and second_blk.translation == "ＣＤ"
        if section_open("convert"):
            close_btn = find_item(window, "sectionPopupClose_convert")
            if close_btn is not None:
                _click_item(window, close_btn)
                _wait(60)
        check(
            "convert panel multi-select converts each block and undoes",
            convert_ok and convert_undo_ok,
            f"ok={convert_ok} undo={convert_undo_ok} panel={convert_panel is not None} "
            f"btn={convert_btn is not None} "
            f"t0={first_blk.translation!r} t1={second_blk.translation!r}",
        )

        # 19f2. Actual mouse/keyboard editing: menus must expose visible rows,
        #       right-panel editors accept keyboard input, and double-clicking a
        #       canvas block opens the inline text editor (legacy TextBlkItem).
        from PySide6.QtTest import QTest as _QTest

        def _open_shell_menu(item):
            _click_item(window, item)
            force_frame(window)
            _wait(160)
            found = []

            def _walk(obj):
                try:
                    if obj.metaObject().className().startswith("ShellMenu_") and obj.property("opened"):
                        found.append(obj)
                except Exception:
                    pass
                for child in obj.children():
                    _walk(child)

            _walk(window)
            return found

        menu_rows_ok = True
        menu_detail = []
        for menu_button_name in ("titleEditButton", "leftOpenButton"):
            menu_button = find_item(window, menu_button_name)
            opened_menus = _open_shell_menu(menu_button) if menu_button is not None else []
            if not opened_menus:
                menu_rows_ok = False
                menu_detail.append(f"{menu_button_name}:no-menu")
                continue
            menu = opened_menus[0]
            rows = [
                child
                for child in menu.children()
                if "MenuItem" in child.metaObject().className()
                and child.property("visible")
            ]
            rows_ok = (
                menu.property("width") >= 180
                and len(rows) > 0
                and all(row.property("width") > 0 for row in rows)
                and all(str(row.property("text") or "").strip() for row in rows)
            )
            menu_rows_ok = menu_rows_ok and rows_ok
            menu_detail.append(
                f"{menu_button_name}:w={menu.property('width')},rows={len(rows)}"
            )
            _QTest.keyClick(window, Qt.Key.Key_Escape)
            force_frame(window)
            _wait(100)
        check(
            "top and folder menus expose visible item rows",
            menu_rows_ok,
            " ".join(menu_detail),
        )

        # Select a clean block for keyboard and inline editing checks.
        controller.setSoftKeyboardEnabled(False)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        edit_block = controller.current_blocks()[0]
        controller.selectBlockOnly(edit_block.bid)
        controller.setSelectedTranslationText("你好，\n最近好吗？")
        controller.setSelectedSourceText("こんにちは、\n元気ですか？")
        controller.setSelectedVertical(False)
        force_frame(window)
        _wait(120)
        trans_editor = find_item(window, "translationTextEditor")
        source_editor = find_item(window, "sourceTextEditor")
        if trans_editor is not None:
            _click_item(window, trans_editor)
            force_frame(window)
            _wait(100)
        trans_before = controller.selectedTranslationText
        if trans_editor is not None:
            _QTest.keyClick(window, Qt.Key.Key_Z)
            force_frame(window)
            _wait(100)
        trans_typed_ok = (
            trans_editor is not None
            and source_editor is not None
            and bool(trans_editor.property("enabled"))
            and bool(source_editor.property("enabled"))
            and trans_editor.property("text") == controller.selectedTranslationText
            and controller.selectedTranslationText != trans_before
            and "z" in str(controller.selectedTranslationText)
        )
        controller.undo()
        _wait(80)
        controller.selectBlockOnly(edit_block.bid)
        force_frame(window)
        _wait(80)
        if source_editor is not None:
            _click_item(window, source_editor)
            force_frame(window)
            _wait(100)
        source_before = controller.selectedSourceText
        if source_editor is not None:
            _QTest.keyClick(window, Qt.Key.Key_Q)
            force_frame(window)
            _wait(100)
        source_typed_ok = (
            source_editor is not None
            and source_editor.property("text") == controller.selectedSourceText
            and controller.selectedSourceText != source_before
            and "q" in str(controller.selectedSourceText)
        )
        controller.undo()
        _wait(80)
        check(
            "right-panel source and translation editors accept real input",
            trans_typed_ok and source_typed_ok,
            f"trans={trans_typed_ok} source={source_typed_ok} "
            f"text={controller.selectedTranslationText!r}",
        )

        # Double-click block on canvas -> inline editor, type, Esc closes.
        canvas_view = find_item(window, "canvasView")
        controller.selectBlockOnly(edit_block.bid)
        force_frame(window)
        _wait(100)
        inline_ok = False
        inline_detail = "no-canvas"
        if canvas_view is not None:
            edit_rect = controller.blockRect(edit_block.bid)
            zoom = float(canvas_view.property("zoom"))
            pan_x = float(canvas_view.property("panX"))
            pan_y = float(canvas_view.property("panY"))
            mid_x = pan_x + (edit_rect[0] + edit_rect[2] / 2.0) * zoom
            mid_y = pan_y + (edit_rect[1] + edit_rect[3] / 2.0) * zoom
            inline_point = canvas_view.mapToItem(
                window.contentItem(), QPointF(mid_x, mid_y)
            )
            _QTest.mouseDClick(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                inline_point.toPoint(),
            )
            force_frame(window)
            _wait(180)
            inline_frame = find_item(window, "inlineTextEditFrame")
            inline_editor = find_item(window, "inlineTextEditor")
            inline_open = (
                inline_frame is not None
                and bool(inline_frame.property("visible"))
                and inline_editor is not None
                and bool(inline_editor.property("activeFocus"))
                and inline_editor.property("text") == controller.selectedTranslationText
            )
            inline_typed = False
            inline_page_kept = False
            if inline_open:
                page_before_inline_keys = controller.currentPageIndex
                blocks_before_inline_keys = len(controller.current_blocks())
                _QTest.keyClick(window, Qt.Key.Key_PageDown)
                _QTest.keyClick(window, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
                force_frame(window)
                _wait(100)
                inline_page_kept = (
                    controller.currentPageIndex == page_before_inline_keys
                    and len(controller.current_blocks()) == blocks_before_inline_keys
                )
                _QTest.keyClick(window, Qt.Key.Key_W)
                force_frame(window)
                _wait(100)
                inline_typed = (
                    "w" in str(controller.selectedTranslationText)
                    and inline_editor.property("text") == controller.selectedTranslationText
                    and trans_editor is not None
                    and trans_editor.property("text") == controller.selectedTranslationText
                )
                _QTest.keyClick(window, Qt.Key.Key_Escape)
                force_frame(window)
                _wait(100)
            inline_closed = inline_frame is not None and not bool(
                inline_frame.property("visible")
            )
            focus_after_inline = (
                window.activeFocusItem().objectName()
                if window.activeFocusItem() is not None
                else ""
            )
            inline_ok = (
                inline_open
                and inline_typed
                and inline_page_kept
                and inline_closed
                and focus_after_inline == "canvasMouse"
            )
            inline_detail = (
                f"open={inline_open} typed={inline_typed} "
                f"keys_kept={inline_page_kept} closed={inline_closed} "
                f"focus={focus_after_inline}"
            )
            controller.undo()
            _wait(60)
        check(
            "double-click canvas block opens inline editor and updates text",
            inline_ok,
            inline_detail,
        )

        # Horizontal inline caret follows the double-click point and typing
        # lands at that insertion point instead of always appending.
        inline_caret_ok = False
        inline_caret_detail = "no-canvas"
        if canvas_view is not None:
            caret_text = "你好，吗"
            caret_len = len(caret_text)
            controller.selectBlockOnly(edit_block.bid)
            controller.setSelectedAlignment(1)
            controller.setSelectedVertical(False)
            controller.setSelectedTranslationText(caret_text)
            force_frame(window)
            _wait(100)
            caret_rect = controller.blockRect(edit_block.bid)

            def _dclick_block_point(page_x: float, page_y: float) -> None:
                zoom_now = float(canvas_view.property("zoom"))
                local = QPointF(
                    float(canvas_view.property("panX")) + page_x * zoom_now,
                    float(canvas_view.property("panY")) + page_y * zoom_now,
                )
                scene_point = canvas_view.mapToItem(
                    window.contentItem(), local
                )
                _QTest.mouseDClick(
                    window,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                    scene_point.toPoint(),
                )
                force_frame(window)
                _wait(180)

            line_y = caret_rect[1] + caret_rect[3] * 0.15
            left_x = caret_rect[0] + caret_rect[2] * 0.08
            right_x = caret_rect[0] + caret_rect[2] * 0.92

            _dclick_block_point(left_x, line_y)
            left_editor = find_item(window, "inlineTextEditor")
            left_cursor = (
                int(left_editor.property("cursorPosition"))
                if left_editor is not None else -1
            )
            left_focus = (
                left_editor is not None
                and bool(left_editor.property("activeFocus"))
            )
            _QTest.keyClick(window, Qt.Key.Key_X)
            force_frame(window)
            _wait(100)
            left_text = str(controller.selectedTranslationText)
            left_inserted = left_text == "x" + caret_text
            _QTest.keyClick(window, Qt.Key.Key_Escape)
            force_frame(window)
            _wait(100)
            controller.undo()
            _wait(80)

            controller.selectBlockOnly(edit_block.bid)
            force_frame(window)
            _wait(80)
            _dclick_block_point(right_x, line_y)
            right_editor = find_item(window, "inlineTextEditor")
            right_cursor = (
                int(right_editor.property("cursorPosition"))
                if right_editor is not None else -1
            )
            right_focus = (
                right_editor is not None
                and bool(right_editor.property("activeFocus"))
            )
            _QTest.keyClick(window, Qt.Key.Key_X)
            force_frame(window)
            _wait(100)
            right_text = str(controller.selectedTranslationText)
            right_inserted = right_text == caret_text + "x"
            _QTest.keyClick(window, Qt.Key.Key_Escape)
            force_frame(window)
            _wait(100)
            controller.undo()
            _wait(80)

            if str(controller.selectedTranslationText) == caret_text:
                controller.undo()
                _wait(60)
            inline_caret_ok = (
                left_focus
                and right_focus
                and left_cursor == 0
                and right_cursor == caret_len
                and left_cursor < right_cursor
                and left_inserted
                and right_inserted
            )
            inline_caret_detail = (
                f"left={left_cursor} right={right_cursor} "
                f"focus={left_focus}/{right_focus} "
                f"left_ins={left_inserted} right_ins={right_inserted} "
                f"left_text={left_text!r} right_text={right_text!r}"
            )
        check(
            "double-click sets horizontal inline caret at click position",
            inline_caret_ok,
            inline_caret_detail,
        )

        # Vertical inline editing renders the live vertical texture and maps
        # caret/selection/navigation onto layout cells instead of a horizontal
        # text card.
        vertical_inline_ok = False
        vertical_inline_detail = "no-canvas"
        if canvas_view is not None:
            original_font_size = float(controller.selectedFontSize)
            original_alignment = int(controller.selectedAlignment)
            controller.selectBlockOnly(edit_block.bid)
            controller.setSelectedVertical(True)
            controller.setSelectedAlignment(1)
            controller.setSelectedFontSize(36.0)
            controller.setSelectedTranslationText("竖排文本编辑测试内容比较长")
            force_frame(window)
            _wait(120)
            vrect = controller.blockRect(edit_block.bid)
            v_layout = json.loads(controller.inlineEditLayoutJson(edit_block.bid))
            v_bands = v_layout.get("bands", [])
            v_open = False
            v_nav = False
            v_typed = False
            v_closed = False
            v_cursor_start = v_cursor_down = v_cursor_left = -1
            if v_bands and v_bands[0].get("cells"):
                v_cell = v_bands[0]["cells"][0]
                target_x = vrect[0] + v_cell["x"] + v_cell["w"] * 0.5
                target_y = vrect[1] + v_cell["y"] + v_cell["h"] * 0.5
                _dclick_block_point(target_x, target_y)
                v_frame = find_item(window, "inlineTextEditFrame")
                v_editor = find_item(window, "inlineTextEditor")
                v_canvas = find_item(window, "inlineTextEditCanvas")
                v_layout_now = canvas_view.property("inlineLayout")
                v_cursor_start = int(canvas_view.property("inlineCursorPos"))
                v_open = (
                    v_frame is not None
                    and bool(v_frame.property("visible"))
                    and v_editor is not None
                    and bool(v_editor.property("activeFocus"))
                    and v_canvas is not None
                    and v_layout_now is not None
                    and bool(v_layout.get("vertical"))
                    and bool(v_editor.property("text"))
                    and v_editor.property("text")
                        == controller.selectedTranslationText
                )
                _QTest.keyClick(window, Qt.Key.Key_Down)
                force_frame(window)
                _wait(60)
                v_cursor_down = int(canvas_view.property("inlineCursorPos"))
                _QTest.keyClick(window, Qt.Key.Key_Left)
                force_frame(window)
                _wait(60)
                v_cursor_left = int(canvas_view.property("inlineCursorPos"))
                v_nav = (
                    v_cursor_down != v_cursor_start
                    and (len(v_bands) < 2 or v_cursor_left != v_cursor_down)
                )
                v_before = str(controller.selectedTranslationText)
                _QTest.keyClick(window, Qt.Key.Key_X)
                force_frame(window)
                _wait(120)
                v_after = str(controller.selectedTranslationText)
                v_typed = (
                    len(v_after) == len(v_before) + 1
                    and v_editor is not None
                    and v_editor.property("text") == v_after
                )
                _QTest.keyClick(window, Qt.Key.Key_Escape)
                force_frame(window)
                _wait(100)
                v_closed = (
                    v_frame is not None
                    and not bool(v_frame.property("visible"))
                    and bool(controller.selectedVertical)
                )
                controller.undo()
                _wait(60)
            vertical_inline_ok = v_open and v_nav and v_typed and v_closed
            vertical_inline_detail = (
                f"open={v_open} nav={v_nav} "
                f"cursor={v_cursor_start}->{v_cursor_down}->{v_cursor_left} "
                f"typed={v_typed} closed={v_closed} bands={len(v_bands)} "
                f"frame={v_frame is not None} "
                f"focus={bool(v_editor.property('activeFocus')) if v_editor is not None else None} "
                f"canvas={v_canvas is not None} "
                f"layoutType={type(v_layout_now).__name__}"
            )
            controller.selectBlockOnly(edit_block.bid)
            controller.setSelectedVertical(False)
            controller.setSelectedAlignment(original_alignment)
            controller.setSelectedFontSize(original_font_size)
            controller.setSelectedTranslationText("你好，\n最近好吗？")
            force_frame(window)
            _wait(80)
        check(
            "vertical inline editor keeps vertical layout, caret and navigation",
            vertical_inline_ok,
            vertical_inline_detail,
        )

        # Rotated blocks keep their angle while editing; the overlay frame and
        # hit-tested caret follow the same rotation.
        rotated_inline_ok = False
        rotated_inline_detail = "no-canvas"
        if canvas_view is not None:
            controller.selectBlockOnly(edit_block.bid)
            controller.setSelectedVertical(False)
            controller.setSelectedAlignment(1)
            controller.setSelectedFontSize(24.0)
            controller.setSelectedTranslationText("旋转文本")
            controller.setBlockAngle(edit_block.bid, 25.0)
            force_frame(window)
            _wait(100)
            rrect = controller.blockRect(edit_block.bid)
            r_layout = json.loads(controller.inlineEditLayoutJson(edit_block.bid))
            r_bands = r_layout.get("bands", [])
            r_open = False
            r_angle = -1.0
            r_cursor = -1
            if r_bands and r_bands[0].get("cells"):
                r_cell = r_bands[0]["cells"][0]
                local_x = rrect[0] + r_cell["x"] + r_cell["w"] * 0.5
                local_y = rrect[1] + r_cell["y"] + r_cell["h"] * 0.5
                cx = rrect[0] + rrect[2] / 2.0
                cy = rrect[1] + rrect[3] / 2.0
                import math as _math_v
                rad = _math_v.radians(25.0)
                dx = local_x - cx
                dy = local_y - cy
                page_x = cx + dx * _math_v.cos(rad) - dy * _math_v.sin(rad)
                page_y = cy + dx * _math_v.sin(rad) + dy * _math_v.cos(rad)
                _dclick_block_point(page_x, page_y)
                r_frame = find_item(window, "inlineTextEditFrame")
                r_editor = find_item(window, "inlineTextEditor")
                r_angle = float(r_frame.property("rotation")) if r_frame is not None else -1.0
                r_cursor = int(canvas_view.property("inlineCursorPos"))
                r_open = (
                    r_frame is not None
                    and bool(r_frame.property("visible"))
                    and abs(r_angle - 25.0) < 0.01
                    and r_editor is not None
                    and bool(r_editor.property("activeFocus"))
                    and r_cursor == int(r_cell["s"])
                )
                _QTest.keyClick(window, Qt.Key.Key_Escape)
                force_frame(window)
                _wait(80)
                controller.undo()
                _wait(60)
            rotated_inline_ok = r_open
            rotated_inline_detail = (
                f"open={r_open} angle={r_angle} cursor={r_cursor} "
                f"bands={len(r_bands)}"
            )
            controller.selectBlockOnly(edit_block.bid)
            force_frame(window)
            _wait(60)
        check(
            "rotated inline editor follows block angle and cell hit-test",
            rotated_inline_ok,
            rotated_inline_detail,
        )

        # Rich-text blocks edit through a plain input but splice the diff back
        # into the HTML so spans/ruby survive single-node edits.
        rich_inline_ok = False
        rich_inline_detail = "no-canvas"
        if canvas_view is not None:
            controller.selectBlockOnly(edit_block.bid)
            controller.setSelectedVertical(False)
            controller.setSelectedAlignment(1)
            controller.setSelectedFontSize(24.0)
            rich_html = '<p>你<span style="color:#ff0000">好</span></p>'
            edit_block.translation = "你好"
            edit_block.rich_text = rich_html
            controller._after_blocks_edited([edit_block])
            force_frame(window)
            _wait(100)
            rich_rect = controller.blockRect(edit_block.bid)
            _dclick_block_point(
                rich_rect[0] + rich_rect[2] * 0.15,
                rich_rect[1] + rich_rect[3] * 0.5,
            )
            rich_editor = find_item(window, "inlineTextEditor")
            rich_open = (
                rich_editor is not None
                and bool(rich_editor.property("activeFocus"))
                and rich_editor.property("text") == "你好"
            )
            _QTest.keyClick(window, Qt.Key.Key_X)
            force_frame(window)
            _wait(120)
            rich_text_now = str(edit_block.rich_text)
            rich_plain = str(edit_block.translation)
            rich_typed = (
                "x" in rich_plain
                and "color:#ff0000" in rich_text_now
                and "<span" in rich_text_now
                and len(rich_plain) == 3
            )
            _QTest.keyClick(window, Qt.Key.Key_Escape)
            force_frame(window)
            _wait(80)
            rich_inline_ok = rich_open and rich_typed
            rich_inline_detail = (
                f"open={rich_open} typed={rich_typed} "
                f"text={rich_plain!r} html={rich_text_now!r}"
            )
            controller.undo()
            _wait(60)
            controller.selectBlockOnly(edit_block.bid)
            controller.setSelectedTranslationText("你好，\n最近好吗？")
            force_frame(window)
            _wait(80)
        check(
            "rich text inline edit preserves span structure on plain typing",
            rich_inline_ok,
            rich_inline_detail,
        )

        # Inline and right-panel editing must not leak page/block shortcuts.
        editor_focus_ok = False
        editor_focus_detail = "missing"
        if canvas_view is not None and trans_editor is not None:
            controller.selectBlockOnly(edit_block.bid)
            force_frame(window)
            _wait(80)
            _click_item(window, trans_editor)
            force_frame(window)
            _wait(100)
            focus_trans = (
                window.activeFocusItem().objectName()
                if window.activeFocusItem() is not None
                else ""
            )
            page_before_editor = controller.currentPageIndex
            blocks_before_editor = len(controller.current_blocks())
            block_before_editor = controller.selectedBlockId
            trans_before_editor = controller.selectedTranslationText
            mode_before_editor = controller.textEditMode
            _QTest.keyClick(window, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
            _QTest.keyClick(
                window,
                Qt.Key.Key_D,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            )
            force_frame(window)
            _wait(120)
            shortcuts_guarded = (
                controller.currentPageIndex == page_before_editor
                and len(controller.current_blocks()) == blocks_before_editor
                and controller.selectedBlockId == block_before_editor
                and controller.textEditMode == mode_before_editor
                and controller.selectedTranslationText == trans_before_editor
            )
            _QTest.keyClick(window, Qt.Key.Key_PageDown)
            force_frame(window)
            _wait(120)
            page_kept = controller.currentPageIndex == page_before_editor
            controller.selectBlockOnly(edit_block.bid)
            _click_item(window, trans_editor)
            force_frame(window)
            _wait(80)
            trans_before_click = controller.selectedTranslationText
            q = QPointF(
                float(canvas_view.property("panX")) + 20.0 * float(canvas_view.property("zoom")),
                float(canvas_view.property("panY")) + 20.0 * float(canvas_view.property("zoom")),
            )
            if controller.hitTestBlock(20.0, 20.0) >= 0:
                q = QPointF(8.0, 8.0)
            canvas_blank = canvas_view.mapToScene(q)
            _QTest.mouseClick(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(canvas_blank.x()), round(canvas_blank.y())),
            )
            force_frame(window)
            _wait(120)
            focus_canvas = (
                window.activeFocusItem().objectName()
                if window.activeFocusItem() is not None
                else ""
            )
            trans_after_click = controller.selectedTranslationText
            _QTest.keyClick(window, Qt.Key.Key_T)
            force_frame(window)
            _wait(120)
            canvas_shortcut_ok = (
                not controller.textEditMode
                and controller.selectedTranslationText == trans_after_click
            )
            controller.setTextEditMode(True)
            controller.selectBlockOnly(edit_block.bid)
            force_frame(window)
            _wait(80)
            editor_focus_ok = (
                focus_trans == "translationTextEditor"
                and shortcuts_guarded
                and page_kept
                and focus_canvas == "canvasMouse"
                and trans_after_click == trans_before_click
                and canvas_shortcut_ok
            )
            editor_focus_detail = (
                f"trans_focus={focus_trans} guarded={shortcuts_guarded} "
                f"page_kept={page_kept} canvas_focus={focus_canvas} "
                f"shortcut={canvas_shortcut_ok}"
            )
        check(
            "editing guards shortcuts and canvas click restores canvas focus",
            editor_focus_ok,
            editor_focus_detail,
        )

        # 19f'. Right panel selection/list contracts: ctrl toggle, shift range,
        #       group drag-reorder (controller) and context menu request.
        panel_bids = [blk.bid for blk in controller.current_blocks()]
        panel_multi_ok = False
        panel_range_ok = False
        panel_reorder_ok = False
        panel_ctx_ok = False
        if len(panel_bids) >= 3:
            b0, b1, b2 = panel_bids[:3]
            controller.selectBlockOnly(b0)
            controller.clickBlock(b1, True)
            controller.clickBlock(b2, True)
            panel_multi_ok = (
                controller.selectedBlockCount == 3
                and {b0, b1, b2}.issubset(controller._selected)
            )
            controller.selectBlockOnly(b0)
            controller.selectBlockRange(b2, False)
            panel_range_ok = controller.selectedBlockCount == 3
            controller.clearBlockSelection()
            before_order = [blk.bid for blk in controller.current_blocks()]
            controller.selectBlockOnly(b0)
            controller.clickBlock(b1, True)
            moved = controller.reorderSelectedBlocksBefore(len(panel_bids))
            after_order = [blk.bid for blk in controller.current_blocks()]
            controller.undo()
            restored_order = [blk.bid for blk in controller.current_blocks()]
            panel_reorder_ok = (
                moved
                and after_order[-2:] == [b0, b1]
                and restored_order == before_order
            )
            controller.selectBlockOnly(b0)
            controller.requestContextMenuAt(
                float(window.width()) * 0.75, float(window.height()) * 0.5
            )
            _wait(120)
            panel_ctx_menu = find_item(window, "canvasContextMenu")
            panel_ctx_ok = panel_ctx_menu is not None and (
                bool(panel_ctx_menu.property("opened"))
                or bool(panel_ctx_menu.property("visible"))
            )
            _QTest.keyClick(window, Qt.Key.Key_Escape)
            _wait(60)
            controller.clearBlockSelection()
        check(
            "right panel click modifiers, group reorder and context menu request",
            panel_multi_ok and panel_range_ok and panel_reorder_ok and panel_ctx_ok,
            f"multi={panel_multi_ok} range={panel_range_ok} "
            f"reorder={panel_reorder_ok} ctx={panel_ctx_ok}",
        )

        # 19g. Canonical inpainted/<stem>.png layer loads/displays for non-png pages.
        canon_proj = late_root / "canon_proj"
        (canon_proj / "inpainted").mkdir(parents=True)
        _PILImage.new("RGB", (90, 70), (240, 10, 10)).save(canon_proj / "page_one.jpg")
        _PILImage.new("RGB", (90, 70), (10, 20, 240)).save(
            canon_proj / "inpainted" / "page_one.png"
        )
        (canon_proj / "imgtrans_canon_proj.json").write_text(
            json.dumps(
                {
                    "directory": str(canon_proj),
                    "current_img": "page_one.jpg",
                    "pages": {"page_one.jpg": []},
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        controller.loadProject(str(canon_proj))
        wait_for_image(ctx)
        _wait(140)
        canon_page = controller._pages[0]
        canon_img = controller.cached_page_image("base", 0)
        canon_px = canon_img.pixelColor(10, 10) if canon_img is not None else None
        canon_ok = (
            canon_page.base_path == str(canon_proj / "inpainted" / "page_one.png")
            and canon_px is not None
            and (canon_px.red(), canon_px.green(), canon_px.blue()) == (10, 20, 240)
        )
        check(
            "inpainted/<stem>.png layer loads and displays without touching original",
            canon_ok,
            f"base={canon_page.base_path} px={canon_px.getRgb() if canon_px is not None else None}",
        )

        # 19h. Interactive canvas inpaint: brush stroke dispatches the worker
        #      bridge, combines mask+image into one undo, and failures keep the
        #      painted mask undoable while clearing the busy state.
        import base64 as _b64
        import io as _io

        from PySide6.QtGui import QImage as _QImageInpaint

        ip_proj = late_root / "inpaint_canvas_proj"
        MainWindowController.generate_demo_project(ip_proj)
        controller.loadProject(str(ip_proj))
        wait_for_image(ctx)
        _wait(120)
        controller.setTextEditMode(False)
        controller.setPaintMode(True)
        controller.setDrawingTool("inpaint")
        controller.setBrushSize(24)
        controller.setBrushShape("circle")
        controller.setRepairModel("lama_large_512px")
        controller.setAutoInpaintEnabled(True)
        # Unified repair panel wiring: selection buttons switch tools in place,
        # auto option is shown only for low-cost models, start/clear disabled
        # without a selection.
        force_frame(window)
        _wait(30)
        repair_panel = find_item(window, "repairPanel")
        rect_section_btn = find_item(window, "drawingRectButton")
        wand_section_btn = find_item(window, "drawingWandButton")
        brush_section_btn = find_item(window, "drawingInpaintButton")
        hand_section_btn = find_item(window, "drawingHandButton")
        ui_sections = all(
            item is not None
            for item in (
                repair_panel, rect_section_btn, wand_section_btn,
                brush_section_btn, hand_section_btn,
            )
        )
        ui_rect = False
        ui_wand = False
        ui_brush = False
        ui_hand = False
        rect_controls = False
        wand_controls = False
        brush_controls = False
        if ui_sections:
            _click_item(window, rect_section_btn)
            force_frame(window)
            _wait(20)
            ui_rect = controller.drawingTool == "rect"
            rect_controls = (
                bool(find_item(window, "rectDilateSlider").property("visible"))
                and not bool(find_item(window, "wandToleranceSlider").property("visible"))
                and not bool(find_item(window, "brushSizeSlider").property("visible"))
            )
            _click_item(window, wand_section_btn)
            force_frame(window)
            _wait(20)
            ui_wand = (
                controller.drawingTool == "inpaint"
                and controller.repairSelectionMode == "wand"
                and controller.brushShape == "magicwand"
            )
            wand_controls = (
                bool(find_item(window, "wandToleranceSlider").property("visible"))
                and not bool(find_item(window, "rectDilateSlider").property("visible"))
                and not bool(find_item(window, "brushSizeSlider").property("visible"))
            )
            _click_item(window, brush_section_btn)
            force_frame(window)
            _wait(20)
            ui_brush = (
                controller.drawingTool == "inpaint"
                and controller.repairSelectionMode == "brush"
                and controller.brushShape == "circle"
            )
            brush_controls = (
                bool(find_item(window, "brushSizeSlider").property("visible"))
                and bool(find_item(window, "brushShapeCombo").property("visible"))
                and not bool(find_item(window, "wandToleranceSlider").property("visible"))
            )
            _click_item(window, hand_section_btn)
            ui_hand = controller.drawingTool == "hand"
        controller.setDrawingTool("inpaint")
        controller.setBrushShape("circle")
        force_frame(window)
        _wait(20)
        auto_check = find_item(window, "repairAutoCheck")
        start_btn = find_item(window, "startRepairButton")
        clear_btn = find_item(window, "clearRepairButton")
        qwen_available = "qwen-image-2-1-turbo" in list(
            controller.repairModelOptions()
        )
        qwen_controls = True
        if qwen_available:
            controller.setRepairModel("qwen-image-2-1-turbo")
            force_frame(window)
            _wait(20)
            qwen_controls = bool(
                find_item(window, "qwenAreaRatioSlider").property("visible")
            ) and not bool(
                find_item(window, "aiProfileCombo").property("visible")
            )
            controller.setRepairModel("lama_large_512px")
            force_frame(window)
            _wait(20)
        ui_wired = (
            ui_sections
            and ui_rect
            and ui_wand
            and ui_brush
            and ui_hand
            and rect_controls
            and wand_controls
            and brush_controls
            and qwen_controls
            and auto_check is not None
            and bool(auto_check.property("visible"))
            and not bool(auto_check.property("checked"))
            and start_btn is not None
            and not bool(start_btn.property("enabled"))
            and clear_btn is not None
            and not bool(clear_btn.property("enabled"))
            and find_item(window, "editInPhotoshopButton") is not None
            and find_item(window, "refreshFromPhotoshopButton") is not None
            and find_item(window, "repairModelCombo") is not None
        )
        check(
            "repair panel switches selection tools, params and gates auto/start controls",
            ui_wired,
            f"panel={repair_panel is not None} sections={ui_sections} "
            f"rect={ui_rect} wand={ui_wand} brush={ui_brush} hand={ui_hand} "
            f"params={rect_controls}/{wand_controls}/{brush_controls} "
            f"qwen={qwen_controls}({qwen_available}) "
            f"auto={auto_check is not None} "
            f"auto_visible={auto_check.property('visible') if auto_check is not None else None} "
            f"auto_checked={auto_check.property('checked') if auto_check is not None else None} "
            f"start_enabled={start_btn.property('enabled') if start_btn is not None else None} "
            f"clear_enabled={clear_btn.property('enabled') if clear_btn is not None else None}",
        )
        # Low-cost models remember auto-repair per model; default is manual.
        controller.setRepairAutoEnabled(True)
        lama_mem = controller.repairAutoEnabled and (
            "lama_large_512px" in list(pcfg.drawpanel.auto_inpaint_models)
        )
        controller.setRepairModel("patchmatch")
        patch_off = not controller.repairAutoEnabled
        controller.setRepairAutoEnabled(True)
        patch_on = controller.repairAutoEnabled
        controller.setRepairModel("lama_large_512px")
        lama_still_on = controller.repairAutoEnabled
        controller.setRepairAutoEnabled(False)
        check(
            "low-cost repair auto choice is remembered per model",
            lama_mem and patch_off and patch_on and lama_still_on
            and not controller.repairAutoEnabled,
            f"lama_mem={lama_mem} patch_off={patch_off} patch_on={patch_on} "
            f"lama_still_on={lama_still_on} off={controller.repairAutoEnabled}",
        )
        auto_default_off = (
            controller.repairAutoAvailable and not controller.repairAutoEnabled
        )
        ip_initial_base = controller._pages[0].base_path
        hold_bridge = _InpaintHoldBridge()
        controller.setInpaintBridge(hold_bridge)
        painted = controller.paintMaskStroke([[60, 60], [100, 100]], 24, False, "circle")
        history_after_paint = controller.historyCount
        auto_dispatched = controller.finishMaskPaint(False, False)
        no_auto_jobs = len(hold_bridge.jobs) == 0
        dispatched = controller.inpaintCurrentMask()
        _wait(40)
        hold_bridge.stageChanged.emit("inferring")
        _wait(40)
        force_frame(window)
        _wait(20)
        busy_during = controller.inpaintBusy
        stage_during = controller.inpaintStage
        elapsed_during = controller.inpaintElapsedSeconds
        banner = find_item(window, "inpaintBusyBanner")
        canvas_cancel = find_item(window, "canvasCancelInpaintButton")
        busy_label = find_item(window, "inpaintBusyLabel")
        job = hold_bridge.jobs[-1] if hold_bridge.jobs else {}
        mask_png = _b64.b64decode(str(job.get("mask_png_b64") or ""))
        mask_preview = _QImageInpaint()
        mask_loaded = bool(mask_preview.loadFromData(mask_png, "PNG"))
        rect = [int(v) for v in (job.get("rect") or [])]
        check(
            "manual Start dispatches repair; default has no auto repair and shows busy stage",
            auto_default_off
            and not auto_dispatched
            and no_auto_jobs
            and painted
            and dispatched
            and busy_during
            and stage_during == "inferring"
            and elapsed_during >= 0
            and len(hold_bridge.jobs) == 1
            and job.get("base_image_path") == ip_initial_base
            and len(rect) == 4
            and rect[2] > rect[0]
            and rect[3] > rect[1]
            and mask_loaded
            and not mask_preview.isNull()
            and job.get("mode") == "brush"
            and banner is not None
            and bool(banner.property("visible"))
            and canvas_cancel is not None
            and busy_label is not None
            and bool(busy_label.property("visible")),
            f"auto_off={auto_default_off} auto_dispatched={auto_dispatched} "
            f"painted={painted} dispatched={dispatched} busy={busy_during} "
            f"stage={stage_during} elapsed={elapsed_during} "
            f"jobs={len(hold_bridge.jobs)} rect={rect} mask={mask_loaded} "
            f"banner={banner is not None} cancel={canvas_cancel is not None} "
            f"status={controller.statusMessage!r}",
        )
        rect_w = rect[2] - rect[0] if len(rect) == 4 else 1
        rect_h = rect[3] - rect[1] if len(rect) == 4 else 1
        crop_buf = _io.BytesIO()
        _PILImage.new("RGB", (max(1, rect_w), max(1, rect_h)), (210, 20, 20)).save(
            crop_buf, format="PNG"
        )
        hold_bridge.finish(
            True,
            {
                "rect": rect,
                "crop_png_b64": _b64.b64encode(crop_buf.getvalue()).decode("ascii"),
            },
        )
        _wait(80)
        ip_page = controller._pages[0]
        ip_base = Path(ip_page.base_path)
        ip_base_img = _QImageInpaint(str(ip_base))
        cx = (rect[0] + rect[2]) // 2 if len(rect) == 4 else 0
        cy = (rect[1] + rect[3]) // 2 if len(rect) == 4 else 0
        ip_px = ip_base_img.pixelColor(cx, cy) if not ip_base_img.isNull() else None
        ip_mask_px = controller.maskPixelValue(cx, cy)
        finish_status_ok = controller.statusMessage == QCoreApplication.translate(
            "DrawingPanel", "Inpainting finished"
        )
        top_history = controller.historyEntries[-1] if controller.historyEntries else {}
        check(
            "inpaint result writes inpainted layer and appends one inpaint undo",
            not controller.inpaintBusy
            and finish_status_ok
            and ip_base == ip_proj / "inpainted" / "page_001.png"
            and ip_px is not None
            and (ip_px.red(), ip_px.green(), ip_px.blue()) == (210, 20, 20)
            and ip_mask_px == 255
            and controller.historyCount == history_after_paint + 1
            and top_history.get("label") == QCoreApplication.translate("UndoCommand", "Inpaint"),
            f"busy={controller.inpaintBusy} status={controller.statusMessage!r} "
            f"base={ip_base} px={ip_px.getRgb() if ip_px is not None else None} "
            f"mask={ip_mask_px} hist={controller.historyCount}/{history_after_paint + 1} "
            f"label={top_history.get('label')!r}",
        )
        controller.undo()
        _wait(40)
        undo_ok = (
            controller._pages[0].base_path == ip_initial_base
            and controller.maskPixelValue(cx, cy) == 255
        )
        controller.redo()
        _wait(40)
        redo_px = _QImageInpaint(controller._pages[0].base_path).pixelColor(cx, cy)
        redo_ok = (
            controller._pages[0].base_path == str(ip_proj / "inpainted" / "page_001.png")
            and controller.maskPixelValue(cx, cy) == 255
            and (redo_px.red(), redo_px.green(), redo_px.blue()) == (210, 20, 20)
        )
        check(
            "manual inpaint undo keeps mask selection and redo restores result",
            undo_ok and redo_ok,
            f"undo={undo_ok} redo={redo_ok} "
            f"mask={controller.maskPixelValue(cx, cy)}",
        )
        saved_ok = controller.saveProject()
        saved_entries = controller.historyEntries
        saved_header_ok = any(
            e.get("header") and e.get("label") == "page_001.png"
            for e in saved_entries
        )
        saved_dot_ok = bool(saved_entries) and bool(saved_entries[-1].get("saved"))
        check(
            "history groups by page and marks the saved undo position",
            saved_ok and saved_header_ok and saved_dot_ok,
            f"saved={saved_ok} header={saved_header_ok} dot={saved_dot_ok} "
            f"entries={[(e.get('label'), e.get('header'), e.get('saved')) for e in saved_entries]}",
        )
        controller.setDrawingTool("inpaint")
        controller.paintMaskStroke([[180, 60], [205, 85]], 20, False, "circle")
        fail_history = controller.historyCount
        fail_auto = controller.finishMaskPaint(False, False)
        fail_dispatched = controller.inpaintCurrentMask()
        hold_bridge.finish(False, {}, "boom")
        _wait(60)
        fail_status = controller.statusMessage
        check(
            "failed interactive inpaint clears busy, keeps mask and reports error",
            not fail_auto
            and fail_dispatched
            and not controller.inpaintBusy
            and fail_status.startswith(
                QCoreApplication.translate("InpaintThread", "Inpainting Failed.")
            )
            and controller.maskPixelValue(192, 72) == 255
            and controller.historyCount == fail_history,
            f"auto={fail_auto} dispatched={fail_dispatched} busy={controller.inpaintBusy} "
            f"status={fail_status!r} mask={controller.maskPixelValue(192, 72)} "
            f"hist={controller.historyCount}/{fail_history}",
        )
        # Expensive/cloud models never offer auto repair and stage confirmation.
        controller.clearRepairSelection()
        controller.setDrawingTool("inpaint")
        controller.setRepairModel("LLMInpaint")
        force_frame(window)
        _wait(20)
        auto_check_llm = find_item(window, "repairAutoCheck")
        auto_hidden_llm = (
            auto_check_llm is not None
            and not bool(auto_check_llm.property("visible"))
        )
        llm_controls = all(
            find_item(window, name) is not None
            and bool(find_item(window, name).property("visible"))
            for name in (
                "aiProfileCombo",
                "aiImageModelCombo",
                "aiCropRatioCombo",
                "aiCropModeCheck",
            )
        )
        llm_no_auto = not controller.repairAutoAvailable
        controller.setRepairAutoEnabled(True)
        llm_auto_stays_off = not controller.repairAutoEnabled
        controller.setBrushSize(20)
        controller.paintMaskStroke([[120, 300], [150, 330]], 20, False, "circle")
        llm_finish = controller.finishMaskPaint(False, False)
        llm_jobs_before = len(hold_bridge.jobs)
        llm_start = controller.inpaintCurrentMask()
        force_frame(window)
        _wait(30)
        confirm_box = find_item(window, "inpaintConfirmBox")
        confirm_ui = confirm_box is not None and bool(confirm_box.property("visible"))
        confirm_pending = controller.inpaintConfirmPending
        confirm_model = controller.inpaintConfirmModel
        confirm_reason = controller.inpaintConfirmReason
        no_dispatch_before_confirm = len(hold_bridge.jobs) == llm_jobs_before
        confirm_button = find_item(window, "confirmRepairButton")
        if confirm_button is not None:
            _click_item(window, confirm_button)
        else:
            controller.confirmInpaint()
        _wait(40)
        confirm_ok = len(hold_bridge.jobs) == llm_jobs_before + 1
        llm_job = hold_bridge.jobs[-1] if hold_bridge.jobs else {}
        llm_busy = controller.inpaintBusy and controller.repairModel == "LLMInpaint"
        llm_cancelled = controller.cancelInpaint()
        _wait(40)
        check(
            "expensive repair requires confirmation and dispatches the chosen model",
            llm_no_auto
            and llm_auto_stays_off
            and auto_hidden_llm
            and llm_controls
            and not llm_finish
            and llm_start
            and confirm_pending
            and confirm_ui
            and confirm_model == "LLMInpaint"
            and confirm_reason == "model"
            and no_dispatch_before_confirm
            and confirm_ok
            and llm_job.get("inpainter") == "LLMInpaint"
            and llm_busy
            and llm_cancelled
            and not controller.inpaintConfirmPending
            and not controller.inpaintBusy
            and controller.statusMessage
            == QCoreApplication.translate("DrawingPanel", "Repair cancelled"),
            f"no_auto={llm_no_auto}/{llm_auto_stays_off} auto_hidden={auto_hidden_llm} "
            f"llm_controls={llm_controls} finish={llm_finish} "
            f"start={llm_start} pending={confirm_pending} ui={confirm_ui} "
            f"model={confirm_model!r} reason={confirm_reason!r} "
            f"before={no_dispatch_before_confirm} ok={confirm_ok} "
            f"job={llm_job.get('inpainter')!r} busy={llm_busy} cancel={llm_cancelled} "
            f"status={controller.statusMessage!r}",
        )
        controller.setRepairModel("lama_large_512px")
        # 19h-2. Rectangle local repair keeps worker context out of the writeback
        #       and undo regions; the selection is consumed once and manual
        #       retry/selection are locked while the worker runs.
        rect_bridge = _InpaintHoldBridge()
        controller.setInpaintBridge(rect_bridge)
        controller.setDrawingTool("rect")
        controller.setRectAutoInpaint(True)
        controller.setAutoInpaintEnabled(True)
        rect_before_img = _QImageInpaint(str(Path(controller._pages[0].base_path)))
        outside_before = rect_before_img.pixelColor(10, 10).getRgb()[:3]
        context_outside_before = rect_before_img.pixelColor(15, 15).getRgb()[:3]
        inside_before = rect_before_img.pixelColor(40, 35).getRgb()[:3]
        rect_history_base = controller.historyCount
        rect_painted = controller.paintMaskRect(20.0, 20.0, 80.0, 60.0, False)
        rect_dispatched = controller.finishMaskPaint(False, True)
        repeat_auto = controller.finishMaskPaint(False, True)
        repeat_manual = controller.inpaintCurrentMask()
        rect_job = rect_bridge.jobs[-1] if rect_bridge.jobs else {}
        rect_sel = [int(v) for v in (rect_job.get("rect") or [])]
        check(
            "rect inpaint submits selection once and rejects repeat submission",
            rect_painted
            and rect_dispatched
            and not repeat_auto
            and not repeat_manual
            and len(rect_bridge.jobs) == 1
            and rect_job.get("mode") == "rect"
            and rect_sel == [20, 20, 80, 60],
            f"painted={rect_painted} dispatched={rect_dispatched} "
            f"repeat_auto={repeat_auto} repeat_manual={repeat_manual} "
            f"jobs={len(rect_bridge.jobs)} rect={rect_sel} mode={rect_job.get('mode')}",
        )
        ex_left, ex_top, ex_right, ex_bottom = (
            rect_sel[0] - 10,
            rect_sel[1] - 10,
            rect_sel[2] + 10,
            rect_sel[3] + 10,
        )
        expanded_buf = _io.BytesIO()
        _PILImage.new(
            "RGB",
            (max(1, ex_right - ex_left), max(1, ex_bottom - ex_top)),
            (30, 200, 60),
        ).save(expanded_buf, format="PNG")
        rect_bridge.finish(
            True,
            {
                "rect": [ex_left, ex_top, ex_right, ex_bottom],
                "crop_png_b64": _b64.b64encode(expanded_buf.getvalue()).decode("ascii"),
            },
        )
        _wait(80)
        rect_after_img = _QImageInpaint(str(Path(controller._pages[0].base_path)))
        rect_after_inside = rect_after_img.pixelColor(40, 35).getRgb()[:3]
        rect_after_outside = rect_after_img.pixelColor(10, 10).getRgb()[:3]
        rect_after_context = rect_after_img.pixelColor(15, 15).getRgb()[:3]
        rect_status_ok = controller.statusMessage == QCoreApplication.translate(
            "DrawingPanel", "Inpainting finished"
        )
        check(
            "rect inpaint crops expanded result to selection and commits one undo step",
            not controller.inpaintBusy
            and rect_status_ok
            and controller._pages[0].base_path == str(ip_proj / "inpainted" / "page_001.png")
            and rect_after_inside == (30, 200, 60)
            and rect_after_outside == outside_before
            and rect_after_context == context_outside_before
            and controller.maskPixelValue(40, 35) == 255
            and controller.maskPixelValue(15, 15) == 0
            and controller.historyCount == rect_history_base + 1,
            f"busy={controller.inpaintBusy} status={controller.statusMessage!r} "
            f"inside={rect_after_inside} outside={rect_after_outside} "
            f"context={rect_after_context} hist={controller.historyCount}/{rect_history_base + 1}",
        )
        controller.undo()
        _wait(40)
        rect_undo_img = _QImageInpaint(str(Path(controller._pages[0].base_path)))
        rect_undo_inside = rect_undo_img.pixelColor(40, 35).getRgb()[:3]
        rect_undo_outside = rect_undo_img.pixelColor(10, 10).getRgb()[:3]
        rect_undo_mask = controller.maskPixelValue(40, 35)
        controller.redo()
        _wait(40)
        rect_redo_img = _QImageInpaint(str(Path(controller._pages[0].base_path)))
        rect_redo_inside = rect_redo_img.pixelColor(40, 35).getRgb()[:3]
        rect_redo_mask = controller.maskPixelValue(40, 35)
        check(
            "rect inpaint undo/redo restores only the selection pixels and mask",
            rect_undo_inside == inside_before
            and rect_undo_outside == outside_before
            and rect_undo_mask == 0
            and rect_redo_inside == (30, 200, 60)
            and rect_redo_mask == 255,
            f"undo_inside={rect_undo_inside} undo_outside={rect_undo_outside} "
            f"undo_mask={rect_undo_mask} redo_inside={rect_redo_inside} "
            f"redo_mask={rect_redo_mask}",
        )
        controller.setRectAutoInpaint(False)
        controller.clearRepairSelection()
        controller.paintMaskRect(500.0, 800.0, 560.0, 860.0, False)
        stale_jobs_before = len(rect_bridge.jobs)
        stale_auto = controller.finishMaskPaint(False, True)
        stale_dispatched = controller.inpaintCurrentMask()
        stale_repeat = controller.inpaintCurrentMask()
        stale_job = rect_bridge.jobs[-1] if rect_bridge.jobs else {}
        stale_sel = [int(v) for v in (stale_job.get("rect") or [])]
        stale_history = controller.historyCount
        stale_base_path = Path(controller._pages[0].base_path)
        stale_before_bytes = stale_base_path.read_bytes()
        stale_page_before = controller.currentPageIndex
        controller.selectPage(1)
        _wait(40)
        page_blocked = controller.currentPageIndex == stale_page_before
        blocked_status = controller.statusMessage == QCoreApplication.translate(
            "DrawingPanel",
            "A repair is still in progress. Please cancel it first.",
        )
        locked_model = controller.repairModel
        controller.setDrawingTool("pen")
        controller.setRepairModel("LLMInpaint")
        controller.setPaintMode(False)
        controls_locked = (
            controller.drawingTool == "rect"
            and controller.repairModel == locked_model
            and controller.paintMode
        )
        force_frame(window)
        _wait(20)
        cancel_button = find_item(window, "canvasCancelInpaintButton")
        if cancel_button is not None:
            _click_item(window, cancel_button)
        else:
            controller.cancelInpaint()
        _wait(40)
        cancelled = not controller.inpaintBusy
        cancel_status = controller.statusMessage == QCoreApplication.translate(
            "DrawingPanel", "Repair cancelled"
        )
        controller.selectPage(1)
        _wait(40)
        page_switch_after_cancel = controller.currentPageIndex == 1
        controller.selectPage(0)
        _wait(30)
        check(
            "manual rect selection locks page/tools while running and cancel keeps mask",
            not stale_auto
            and stale_dispatched
            and not stale_repeat
            and len(rect_bridge.jobs) == stale_jobs_before + 1
            and stale_sel == [500, 800, 560, 860]
            and page_blocked
            and blocked_status
            and controls_locked
            and cancelled
            and cancel_status
            and not controller.inpaintBusy
            and controller.maskPixelValue(530, 830) == 255
            and controller.historyCount == stale_history
            and stale_base_path.read_bytes() == stale_before_bytes
            and page_switch_after_cancel,
            f"auto={stale_auto} dispatched={stale_dispatched} repeat={stale_repeat} "
            f"jobs={len(rect_bridge.jobs)}/{stale_jobs_before + 1} rect={stale_sel} "
            f"page_blocked={page_blocked} block_status={blocked_status} "
            f"controls_locked={controls_locked} cancelled={cancelled} "
            f"cancel_status={cancel_status} busy={controller.inpaintBusy} "
            f"mask={controller.maskPixelValue(530, 830)} "
            f"hist={controller.historyCount}/{stale_history} "
            f"bytes_same={stale_base_path.read_bytes() == stale_before_bytes} "
            f"page_after_cancel={page_switch_after_cancel}",
        )
        # 19i. Restored drawing tools: pen / shape-fill drawing layer and
        #      magic wand (legacy-trimmed upstream features).
        draw_proj = late_root / "draw_proj"
        MainWindowController.generate_demo_project(draw_proj)
        controller.loadProject(str(draw_proj))
        wait_for_image(ctx)
        _wait(100)
        controller.setTextEditMode(False)
        controller.setPaintMode(True)
        controller.setDrawingTool("pen")
        controller.setPenColor("#ff0000")
        controller.setPenAlpha(255)
        controller.setPenSize(20)
        controller.setPenShape("circle")
        pen_drawn = controller.paintDrawingStroke(
            [[50, 50], [150, 50]], 20, "#ff0000", 255, False, "circle"
        )
        _wait(40)
        force_frame(window)
        _wait(20)
        draw_page = controller._pages[0]
        draw_layer = draw_page.drawing_image
        draw_px = draw_layer.pixelColor(100, 50) if draw_layer is not None else None
        drawing_item = find_item(window, "drawingImage")
        check(
            "pen stroke writes undoable drawing-layer overlay",
            pen_drawn
            and draw_px is not None
            and draw_px.alpha() == 255
            and (draw_px.red(), draw_px.green(), draw_px.blue()) == (255, 0, 0)
            and controller.drawingLayerUrl != ""
            and drawing_item is not None
            and bool(drawing_item.property("visible")),
            f"drawn={pen_drawn} px={draw_px.getRgb() if draw_px is not None else None} "
            f"url={controller.drawingLayerUrl!r} item={drawing_item is not None}",
        )
        controller.undo()
        _wait(30)
        draw_undo_alpha = (
            draw_page.drawing_image.pixelColor(100, 50).alpha()
            if draw_page.drawing_image is not None
            else -1
        )
        controller.redo()
        _wait(30)
        draw_redo_alpha = (
            draw_page.drawing_image.pixelColor(100, 50).alpha()
            if draw_page.drawing_image is not None
            else -1
        )
        check(
            "pen stroke undo/redo patches the drawing layer",
            draw_undo_alpha == 0 and draw_redo_alpha == 255,
            f"undo_alpha={draw_undo_alpha} redo_alpha={draw_redo_alpha}",
        )
        erased = controller.paintDrawingStroke(
            [[100, 20], [100, 80]], 10, "#000000", 255, True, "circle"
        )
        erase_center = draw_page.drawing_image.pixelColor(100, 50).alpha()
        erase_keep = draw_page.drawing_image.pixelColor(60, 50).alpha()
        check(
            "pen eraser clears only the drawing layer pixels it crosses",
            erased and erase_center == 0 and erase_keep == 255,
            f"erased={erased} center={erase_center} keep={erase_keep}",
        )
        controller.undo()
        _wait(20)
        controller.setShapeFillShape("rectangle")
        controller.setShapeFillColor("#00ff00")
        controller.setShapeFillAlpha(255)
        controller.setShapeBorderEnabled(True)
        controller.setShapeBorderWidth(4)
        controller.setShapeBorderColor("#0000ff")
        shape_ok = controller.fillDrawingShape(200, 200, 260, 260, False)
        shape_center = draw_page.drawing_image.pixelColor(230, 230)
        shape_border = draw_page.drawing_image.pixelColor(202, 230)
        check(
            "shape fill draws an undoable rectangle with border",
            shape_ok
            and (shape_center.red(), shape_center.green(), shape_center.blue())
            == (0, 255, 0)
            and (shape_border.red(), shape_border.green(), shape_border.blue())
            == (0, 0, 255),
            f"ok={shape_ok} center={shape_center.getRgb()} border={shape_border.getRgb()}",
        )
        baked_ok = controller.saveProject()
        baked_page = controller._pages[0]
        baked_img = _QImageInpaint(str(baked_page.base_path))
        baked_px = baked_img.pixelColor(230, 230) if not baked_img.isNull() else None
        check(
            "saving bakes the drawing layer into inpainted/<stem>.png",
            baked_ok
            and baked_page.drawing_image is None
            and baked_px is not None
            and (baked_px.red(), baked_px.green(), baked_px.blue()) == (0, 255, 0)
            and not any(
                type(entry).__name__ == "_DrawingCommand"
                for entry in controller._undo_stack
            ),
            f"saved={baked_ok} layer={baked_page.drawing_image is not None} "
            f"px={baked_px.getRgb() if baked_px is not None else None}",
        )
        mw_proj = late_root / "mw_proj"
        MainWindowController.generate_demo_project(mw_proj)
        mw_img = _PILImage.new("RGB", (760, 1040), (100, 100, 100))
        for yy in range(400, 600):
            for xx in range(300, 500):
                mw_img.putpixel((xx, yy), (20, 20, 220))
        mw_img.save(mw_proj / "page_001.png")
        (mw_proj / "inpainted").mkdir(exist_ok=True)
        mw_img.save(mw_proj / "inpainted" / "page_001.png")
        controller.loadProject(str(mw_proj))
        wait_for_image(ctx)
        _wait(100)
        controller.setTextEditMode(False)
        controller.setPaintMode(True)
        controller.setDrawingTool("inpaint")
        controller.setRepairModel("lama_large_512px")
        controller.setRepairAutoEnabled(True)
        controller.setAutoInpaintEnabled(True)
        controller.setBrushShape("magicwand")
        controller.setWandTolerance(0)
        controller.setWandRange(0)
        controller.setWandFillMode(0)
        wand_bridge = _InpaintHoldBridge()
        controller.setInpaintBridge(wand_bridge)
        wand_clicked = controller.magicWandClick(20, 20, False)
        _wait(40)
        wand_confirm_pending = controller.inpaintConfirmPending
        wand_confirm_area = controller.inpaintConfirmReason
        wand_no_job_before_confirm = len(wand_bridge.jobs) == 0
        wand_confirm_ok = controller.confirmInpaint()
        _wait(40)
        wand_job = wand_bridge.jobs[-1] if wand_bridge.jobs else {}
        wand_rect = [int(v) for v in (wand_job.get("rect") or [])]
        wand_mask_img = _QImageInpaint()
        wand_mask_img.loadFromData(
            _b64.b64decode(str(wand_job.get("mask_png_b64") or "")), "PNG"
        )
        wand_corner = wand_mask_img.pixelColor(10, 10).red()
        wand_center = wand_mask_img.pixelColor(400, 500).red()
        check(
            "magic wand click flood-fills, asks confirmation for large area and dispatches on confirm",
            wand_clicked
            and wand_confirm_pending
            and wand_confirm_area == "area"
            and wand_no_job_before_confirm
            and wand_confirm_ok
            and len(wand_bridge.jobs) == 1
            and wand_job.get("mode") == "brush"
            and wand_rect == [0, 0, 760, 1040]
            and wand_corner == 255
            and wand_center == 0,
            f"clicked={wand_clicked} pending={wand_confirm_pending} "
            f"reason={wand_confirm_area!r} before={wand_no_job_before_confirm} "
            f"confirmed={wand_confirm_ok} jobs={len(wand_bridge.jobs)} "
            f"rect={wand_rect} corner={wand_corner} center={wand_center}",
        )
        wand_bridge.finish(False, {}, "stop")
        _wait(60)
        wand_preview_ok = controller.updateMagicWandPreview(20, 20)
        wand_preview_img = controller.magic_wand_preview_image()
        wand_preview_px = (
            wand_preview_img.pixelColor(10, 10)
            if wand_preview_img is not None and not wand_preview_img.isNull()
            else None
        )
        wand_preview_rect = controller.magicWandPreviewRect
        check(
            "magic wand hover preview crops a translucent overlay",
            wand_preview_ok
            and wand_preview_px is not None
            and wand_preview_px.alpha() == 96
            and (wand_preview_px.red(), wand_preview_px.green(), wand_preview_px.blue())
            == (150, 210, 255)
            and wand_preview_rect == [0.0, 0.0, 760.0, 1040.0]
            and controller.magicWandPreviewUrl != "",
            f"ok={wand_preview_ok} px={wand_preview_px.getRgb() if wand_preview_px is not None else None} "
            f"rect={wand_preview_rect} url={controller.magicWandPreviewUrl!r}",
        )
        controller.clearMagicWandPreview()
        controller.paintMaskRect(10.0, 10.0, 50.0, 50.0, False)
        wand_erased = controller.magicWandClick(20, 20, True)
        _wait(30)
        check(
            "magic wand right-click restores original pixels inside the existing mask",
            wand_erased and controller.maskPixelValue(30, 30) == 0,
            f"erased={wand_erased} mask={controller.maskPixelValue(30, 30)}",
        )
        controller.setInpaintBridge(None)
        controller.setBrushShape("circle")
        controller.setRepairAutoEnabled(False)
        controller.setAutoInpaintEnabled(True)
        controller.setDrawingTool("hand")
        controller.setTextEditMode(True)
    finally:
        pcfg.drawpanel.photoshop_path = old_photoshop_path
        pcfg.symbol_keyboard_source_only = old_late_keyboard_source_only
        try:
            controller.setSoftKeyboardEnabled(False)
            controller.setRedetectMode(False)
            controller.setInpaintHistoryVisible(False)
        except Exception:
            pass
        shutil.rmtree(late_root, ignore_errors=True)

    # 20. Real filter execution, blend modes, texture/image/unknown effects,
    #     bubble flow layout, grid control-point drag/undo, OpenType features
    #     and vertical typography details.
    adv_root = Path(
        tempfile.mkdtemp(prefix="smoke_adv_", dir=str(ROOT / "tmp" / "mainshell_agent"))
    )
    try:
        import numpy as _adv_np
        from PIL import Image as _AdvImage
        from PySide6.QtGui import QFontDatabase as _AdvFontDb
        from PySide6.QtGui import QImage as _AdvQImage
        from utils.raster_assets import RasterAssetRef as _AdvAsset
        from utils.text_effects import (
            ImageEffect as _AdvImageEffect,
            TextEffectStack as _AdvStack,
            TextFillEffect as _AdvFill,
            TexturePaint as _AdvTexturePaint,
        )

        adv_proj = adv_root / "adv_proj"
        MainWindowController.generate_demo_project(adv_proj)
        adv_assets = adv_proj / "assets"
        adv_assets.mkdir(parents=True, exist_ok=True)
        red_asset_path = "assets/" + ("a" * 64) + ".png"
        checker_asset_path = "assets/" + ("b" * 64) + ".png"
        missing_asset_path = "assets/" + ("c" * 64) + ".png"
        _AdvImage.new("RGBA", (16, 16), (220, 20, 30, 255)).save(
            adv_proj / red_asset_path
        )
        checker = _AdvImage.new("RGBA", (16, 16), (20, 40, 220, 255))
        for cy in range(16):
            for cx in range(16):
                if ((cx // 4) + (cy // 4)) % 2 == 0:
                    checker.putpixel((cx, cy), (225, 225, 225, 255))
        checker.save(adv_proj / checker_asset_path)
        red_asset = _AdvAsset(red_asset_path, "red")
        checker_asset = _AdvAsset(checker_asset_path, "checker")
        missing_asset = _AdvAsset(missing_asset_path, "missing")

        controller.loadProject(str(adv_proj))
        wait_for_image(ctx)
        _wait(120)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        adv_b0 = controller._find_block(0)
        adv_b1 = controller._find_block(1)
        adv_json = next(adv_proj.glob("imgtrans_*.json"))

        def adv_row(block_id: int) -> int:
            for row_index, item in enumerate(controller._pages[0].blocks):
                if item.bid == block_id:
                    return row_index
            return 0

        def adv_arr(image):
            if image is None or image.isNull():
                return None
            converted = image.convertToFormat(_AdvQImage.Format.Format_RGBA8888)
            raw = _adv_np.frombuffer(
                converted.constBits(),
                dtype=_adv_np.uint8,
                count=converted.sizeInBytes(),
            )
            return raw.reshape(
                converted.height(), converted.bytesPerLine()
            )[:, : converted.width() * 4].reshape(
                converted.height(), converted.width(), 4
            ).copy()

        def adv_stats(block_id: int = 0) -> dict:
            image = controller.block_text_image(0, adv_row(block_id))
            arr = adv_arr(image)
            if arr is None or arr.size == 0:
                return {
                    "empty": True,
                    "alpha": 0,
                    "checksum": 0,
                    "max_alpha": 0,
                    "lines": 0,
                    "x0": -1,
                    "x1": -1,
                    "y0": -1,
                    "y1": -1,
                }
            alpha = arr[..., 3]
            rows = _adv_np.where(alpha.sum(axis=1) > 0)[0]
            cols = _adv_np.where(alpha.sum(axis=0) > 0)[0]
            active = (alpha.sum(axis=1) > 0).astype(_adv_np.int8)
            line_count = int(
                ((active[1:] - active[:-1]) == 1).sum() + active[0]
            )
            return {
                "empty": False,
                "alpha": int((alpha > 0).sum()),
                "checksum": int(arr.astype(_adv_np.uint64).sum()),
                "max_alpha": int(alpha.max()) if alpha.size else 0,
                "lines": line_count,
                "x0": int(cols.min()) if len(cols) else -1,
                "x1": int(cols.max()) if len(cols) else -1,
                "y0": int(rows.min()) if len(rows) else -1,
                "y1": int(rows.max()) if len(rows) else -1,
            }

        def adv_clear_effects() -> None:
            for _ in range(16):
                if not controller.selectedEffects:
                    break
                if not controller.removeSelectedEffect(0):
                    break

        def adv_clear_transforms() -> None:
            for _ in range(16):
                if not controller.selectedTransforms:
                    break
                if not controller.removeSelectedTransform(0):
                    break

        def adv_set_translation(text: str) -> None:
            controller.setSelectedTranslationText(text)

        controller.selectBlockOnly(0)
        adv_clear_effects()
        adv_clear_transforms()
        adv_set_translation("Filter 滤镜 Test")
        controller.setSelectedFontFamily("Microsoft YaHei UI")
        controller.setSelectedFontSize(28)
        controller.setSelectedAlignment(1)
        controller.setSelectedVertical(False)
        _wait(60)
        adv_plain = adv_stats(0)
        controller.setSelectedOverallOpacity(0.5)
        opacity_half = adv_stats(0)
        opacity_echo = controller.selectedOverallOpacity
        controller.setSelectedOverallOpacity(1.0)
        opacity_restored = adv_stats(0)
        check(
            "effect overall opacity scales rendered pixels and restores",
            abs(opacity_echo - 0.5) < 1e-6
            and opacity_half["max_alpha"] > 0
            and opacity_half["max_alpha"] < adv_plain["max_alpha"]
            and opacity_half["checksum"] != adv_plain["checksum"]
            and opacity_restored["checksum"] == adv_plain["checksum"],
            f"echo={opacity_echo} max={opacity_half['max_alpha']}/{adv_plain['max_alpha']} "
            f"restored={opacity_restored['checksum'] == adv_plain['checksum']}",
        )

        # 20a. FilterEffect execution, parameter updates, toggle and card order.
        added_noise = controller.addSelectedEffect("builtin:noise")
        noise_card = controller.selectedEffects[0] if controller.selectedEffects else {}
        controller.setSelectedEffectParam(0, "amount", 0.5)
        noise_on = adv_stats(0)
        controller.setSelectedEffectEnabled(0, False)
        noise_off = adv_stats(0)
        controller.setSelectedEffectEnabled(0, True)
        noise_on_again = adv_stats(0)
        filter_toggle_ok = (
            added_noise
            and noise_card.get("filterId") == "builtin:noise"
            and len(noise_card.get("paramSpecs", [])) >= 1
            and noise_on["checksum"] != adv_plain["checksum"]
            and noise_off["checksum"] == adv_plain["checksum"]
            and noise_on_again["checksum"] == noise_on["checksum"]
        )
        filter_loop_ok = True
        filter_detail = []
        for filter_id, param_key, param_value in (
            ("builtin:grain", "amount", 0.5),
            ("builtin:gaussian_blur", "radius", 3.0),
            ("builtin:bloom", "intensity", 1.0),
            ("builtin:glitch", "shift", 8.0),
        ):
            adv_clear_effects()
            added = controller.addSelectedEffect(filter_id)
            controller.setSelectedEffectParam(0, param_key, param_value)
            if filter_id == "builtin:bloom":
                controller.setSelectedEffectParam(0, "threshold", 0.0)
            active_stats = adv_stats(0)
            controller.setSelectedEffectEnabled(0, False)
            disabled_stats = adv_stats(0)
            item_ok = (
                added
                and active_stats["alpha"] > 0
                and active_stats["checksum"] != adv_plain["checksum"]
                and disabled_stats["checksum"] == adv_plain["checksum"]
            )
            filter_loop_ok = filter_loop_ok and item_ok
            filter_detail.append(f"{filter_id.split(':')[-1]}={item_ok}")

        # Ink Brush: active erosion, 0%/0% no-op, parameter persistence and
        # project reload roundtrip (schema v2, all seven params editable).
        adv_clear_effects()
        ink_plain = adv_stats(0)
        ink_expected = {
            "start_density": 0.35,
            "end_density": 0.45,
            "angle": 90.0,
            "size": 2.5,
            "streak": 0.5,
            "streak_angle": 20.0,
            "seed": 7,
        }
        ink_definition_ok = any(
            item.get("filterId") == "builtin:ink_brush"
            and item.get("schemaVersion") == 2
            and len(item.get("params", [])) == 7
            for item in controller.filterDefinitions
        )
        ink_added = controller.addSelectedEffect("builtin:ink_brush")
        for key, value in ink_expected.items():
            controller.setSelectedEffectParam(0, key, value)
        ink_card = controller.selectedEffects[0] if controller.selectedEffects else {}
        ink_active = adv_stats(0)
        controller.undo()
        ink_undone = adv_stats(0)
        controller.redo()
        ink_redone_card = controller.selectedEffects[0] if controller.selectedEffects else {}
        ink_redone = adv_stats(0)
        controller.setSelectedEffectParam(0, "start_density", 0.0)
        controller.setSelectedEffectParam(0, "end_density", 0.0)
        ink_neutral = adv_stats(0)
        controller.setSelectedEffectParam(0, "start_density", 0.35)
        controller.setSelectedEffectParam(0, "end_density", 0.45)
        ink_restored = adv_stats(0)
        ink_saved = controller.save_project()
        saved_ink_payload = json.loads(adv_json.read_text(encoding="utf-8"))
        saved_ink_effects = saved_ink_payload["pages"]["page_001.png"][0]["fontformat"]["text_effects"]["effects"]
        saved_ink = next(
            (item for item in saved_ink_effects if item.get("filter_id") == "builtin:ink_brush"),
            {},
        )
        saved_ink_params = saved_ink.get("params", {}) if isinstance(saved_ink, dict) else {}

        def ink_params_ok(params) -> bool:
            if not isinstance(params, dict):
                return False
            for key, expected in ink_expected.items():
                try:
                    if abs(float(params.get(key)) - float(expected)) > 1e-6:
                        return False
                except (TypeError, ValueError):
                    return False
            return True

        ink_reloaded = controller.loadProject(str(adv_proj))
        _wait(80)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        adv_b0 = controller._find_block(0)
        adv_b1 = controller._find_block(1)
        ink_reloaded_card = controller.selectedEffects[0] if controller.selectedEffects else {}
        ink_reloaded_stats = adv_stats(0)
        ink_ok = (
            ink_definition_ok
            and ink_added
            and ink_card.get("filterId") == "builtin:ink_brush"
            and ink_card.get("schemaVersion") == 2
            and len(ink_card.get("paramSpecs", [])) == 7
            and ink_params_ok(ink_card.get("params", {}))
            and ink_active["alpha"] > 0
            and ink_active["alpha"] < ink_plain["alpha"]
            and ink_active["checksum"] != ink_plain["checksum"]
            and ink_undone["checksum"] != ink_active["checksum"]
            and ink_redone["checksum"] == ink_active["checksum"]
            and ink_params_ok(ink_redone_card.get("params", {}))
            and ink_neutral["checksum"] == ink_plain["checksum"]
            and ink_restored["checksum"] == ink_active["checksum"]
            and ink_saved
            and saved_ink.get("schema_version") == 2
            and ink_params_ok(saved_ink_params)
            and ink_reloaded
            and ink_reloaded_card.get("filterId") == "builtin:ink_brush"
            and ink_params_ok(ink_reloaded_card.get("params", {}))
            and ink_reloaded_stats["checksum"] == ink_active["checksum"]
        )
        filter_detail.append(f"ink={ink_ok}")

        adv_clear_effects()
        controller.addSelectedEffect("stroke")
        controller.setSelectedEffectParam(0, "width", 0.15)
        controller.setSelectedEffectParam(0, "position", "inside")
        controller.setSelectedEffectParam(0, "color", "#00ff00")
        controller.addSelectedEffect("builtin:noise")
        controller.setSelectedEffectParam(0, "amount", 0.4)
        order_a = adv_stats(0)
        order_a_ids = [item.get("filterId") or item.get("effectType") for item in controller.selectedEffects]
        moved_filter = controller.moveSelectedEffect(0, 1)
        order_b = adv_stats(0)
        order_b_ids = [item.get("filterId") or item.get("effectType") for item in controller.selectedEffects]
        filter_order_ok = (
            moved_filter
            and order_a_ids != order_b_ids
            and order_a["checksum"] != order_b["checksum"]
        )
        check(
            "text filter effects execute, toggle and honor stack order",
            filter_toggle_ok and filter_loop_ok and filter_order_ok and ink_ok,
            f"toggle={filter_toggle_ok} loop={filter_detail} order={filter_order_ok}",
        )

        # 20b. Blend modes on generated effect layers (standard + custom).
        adv_clear_effects()
        controller.addSelectedEffect("stroke")
        controller.setSelectedEffectParam(0, "width", 0.2)
        controller.setSelectedEffectParam(0, "position", "inside")
        controller.setSelectedEffectParam(0, "color", "#3366ff")
        blend_normal = adv_stats(0)
        blend_echo = []
        blend_render_ok = False
        for mode in ("multiply", "linear_burn", "darker_color"):
            accepted = controller.setSelectedEffectParam(0, "blend_mode", mode)
            echo = controller.selectedEffects[0].get("blendMode") if controller.selectedEffects else ""
            blend_echo.append(f"{mode}:{echo}")
            rendered = adv_stats(0)
            if accepted and echo == mode and rendered["checksum"] != blend_normal["checksum"]:
                blend_render_ok = True
        invalid_blend = controller.setSelectedEffectParam(0, "blend_mode", "bogus_mode")
        current_blend = controller.selectedEffects[0].get("blendMode") if controller.selectedEffects else ""
        check(
            "effect blend modes apply and reject invalid values",
            blend_render_ok and not invalid_blend and current_blend == "darker_color",
            f"echo={blend_echo} invalid={invalid_blend} current={current_blend}",
        )

        # 20c. TexturePaint / ImageEffect / UnknownEffect rendering + persistence.
        adv_clear_effects()
        plain_after_clear = adv_stats(0)
        adv_b0.text_effects = _AdvStack(
            1.0, (_AdvFill(paint=_AdvTexturePaint(red_asset, "fill", 1.0)),)
        )
        controller._after_blocks_edited([adv_b0])
        texture_fill = adv_stats(0)
        texture_arr = adv_arr(controller.block_text_image(0, 0))
        opaque = texture_arr[..., 3] > 128 if texture_arr is not None else None
        red_mean = float(texture_arr[..., 0][opaque].mean()) if opaque is not None and opaque.any() else 0.0
        blue_mean = float(texture_arr[..., 2][opaque].mean()) if opaque is not None and opaque.any() else 0.0
        mapping_ok = True
        for mapping in ("fit", "crop", "tile"):
            adv_b0.text_effects = _AdvStack(
                1.0,
                (_AdvFill(paint=_AdvTexturePaint(checker_asset, mapping, 1.0)),),
            )
            controller._after_blocks_edited([adv_b0])
            mapping_stats = adv_stats(0)
            mapping_ok = mapping_ok and mapping_stats["alpha"] > 0
        adv_b0.text_effects = _AdvStack(
            1.0, (_AdvFill(paint=_AdvTexturePaint(checker_asset, "tile", 1.0)),)
        )
        controller._after_blocks_edited([adv_b0])
        controller.saveProject()
        saved_payload = json.loads(adv_json.read_text(encoding="utf-8"))
        saved_effects = saved_payload["pages"]["page_001.png"][0]["fontformat"]["text_effects"]["effects"]
        texture_saved = (
            len(saved_effects) == 1
            and saved_effects[0].get("effect_type") == "text_fill"
            and saved_effects[0].get("paint", {}).get("paint_type") == "texture"
            and saved_effects[0].get("paint", {}).get("mapping") == "tile"
            and saved_effects[0].get("paint", {}).get("asset", {}).get("path")
            == checker_asset_path
        )
        adv_b0.text_effects = _AdvStack(
            1.0, (_AdvFill(paint=_AdvTexturePaint(missing_asset, "fill", 1.0)),)
        )
        controller._after_blocks_edited([adv_b0])
        texture_missing = adv_stats(0)

        adv_b0.text_effects = _AdvStack(1.0, (_AdvImageEffect(red_asset, mode="foreground"),))
        controller._after_blocks_edited([adv_b0])
        image_fg = adv_stats(0)
        adv_b0.text_effects = _AdvStack(1.0, (_AdvImageEffect(red_asset, mode="background"),))
        controller._after_blocks_edited([adv_b0])
        image_bg = adv_stats(0)
        adv_b0.text_effects = _AdvStack(1.0, (_AdvImageEffect(None),))
        controller._after_blocks_edited([adv_b0])
        image_none = adv_stats(0)
        adv_b0.text_effects = _AdvStack(1.0, (_AdvImageEffect(missing_asset),))
        controller._after_blocks_edited([adv_b0])
        image_missing = adv_stats(0)
        image_ok = (
            image_fg["alpha"] > plain_after_clear["alpha"]
            and image_bg["alpha"] > plain_after_clear["alpha"]
            and image_fg["checksum"] != image_bg["checksum"]
            and image_none["checksum"] == plain_after_clear["checksum"]
            and image_missing["checksum"] == plain_after_clear["checksum"]
        )

        adv_b0.text_effects = {
            "overall_opacity": 1.0,
            "effects": [{"effect_type": "synthetic_bold", "x": 0.1}],
        }
        controller._after_blocks_edited([adv_b0])
        unknown_render = adv_stats(0)
        unknown_card = controller.selectedEffects[0] if controller.selectedEffects else {}
        controller.saveProject()
        saved_payload = json.loads(adv_json.read_text(encoding="utf-8"))
        unknown_saved = saved_payload["pages"]["page_001.png"][0]["fontformat"]["text_effects"]["effects"]
        unknown_ok = (
            unknown_card.get("effectType") == "synthetic_bold"
            and unknown_render["checksum"] == plain_after_clear["checksum"]
            and len(unknown_saved) == 1
            and unknown_saved[0].get("effect_type") == "synthetic_bold"
            and abs(float(unknown_saved[0].get("x", 0.0)) - 0.1) < 1e-6
        )
        check(
            "texture/image effects render with graceful fallback and persist",
            texture_fill["checksum"] != plain_after_clear["checksum"]
            and red_mean > blue_mean + 40.0
            and mapping_ok
            and texture_missing["alpha"] > 0
            and texture_saved
            and image_ok
            and unknown_ok,
            f"tex={texture_fill['checksum'] != plain_after_clear['checksum']} red={red_mean:.0f}/{blue_mean:.0f} "
            f"mapping={mapping_ok} missing={texture_missing['alpha']} saved={texture_saved} "
            f"image={image_ok} fg={image_fg['alpha']}/{plain_after_clear['alpha']} "
            f"bg={image_bg['alpha']} fg_bg={image_fg['checksum'] != image_bg['checksum']} "
            f"none={image_none['checksum'] == plain_after_clear['checksum']} "
            f"missing={image_missing['checksum'] == plain_after_clear['checksum']} "
            f"unknown={unknown_ok}",
        )

        # 20d. Bubble shape flow layout constrains line width/height.
        adv_clear_effects()
        adv_clear_transforms()
        adv_set_translation("Bubble flow layout test words for ellipse shape wrapping")
        controller.setSelectedFontFamily("Microsoft YaHei UI")
        controller.setSelectedFontSize(27)
        controller.setSelectedAlignment(1)
        controller.setSelectedVertical(False)
        adv_shape = {
            "frame": [120, 120, 490, 200],
            "nodes": [
                [0.5, 0.0, 0.5, 0.0, 0.5, 0.0],
                [1.0, 0.5, 1.0, 0.5, 1.0, 0.5],
                [0.5, 1.0, 0.5, 1.0, 0.5, 1.0],
                [0.0, 0.5, 0.0, 0.5, 0.0, 0.5],
            ],
        }
        adv_b0.bubble = {"fill": "#000000", "alpha": 0, "border": False}
        adv_b0.bubble_shape = adv_shape
        adv_b0.bubble_layout = False
        controller._after_blocks_edited([adv_b0])
        bubble_off = adv_stats(0)
        layout_toggled = controller.setSelectedBubbleLayout(True)
        bubble_on = adv_stats(0)
        bubble_horizontal_ok = (
            layout_toggled
            and controller.selectedBubbleLayout
            and not bubble_off["empty"]
            and not bubble_on["empty"]
            and bubble_on["checksum"] != bubble_off["checksum"]
            and bubble_on["lines"] != bubble_off["lines"]
            and (bubble_on["x1"] - bubble_on["x0"]) < (bubble_off["x1"] - bubble_off["x0"])
        )
        check(
            "bubble shape flow layout changes horizontal line wrapping",
            bubble_horizontal_ok,
            f"off={bubble_off['lines']}L/{bubble_off['x0']}..{bubble_off['x1']} "
            f"on={bubble_on['lines']}L/{bubble_on['x0']}..{bubble_on['x1']}",
        )

        controller.selectBlockOnly(1)
        adv_clear_effects()
        adv_clear_transforms()
        adv_set_translation("縦書きテストです縦書きテストです")
        controller.setSelectedFontFamily("Microsoft YaHei UI")
        controller.setSelectedFontSize(26)
        controller.setSelectedVertical(True)
        adv_b1.bubble = {"fill": "#000000", "alpha": 0, "border": False}
        adv_b1.bubble_shape = adv_shape
        adv_b1.bubble_layout = False
        controller._after_blocks_edited([adv_b1])
        vbubble_off = adv_stats(1)
        vbubble_toggled = controller.setSelectedBubbleLayout(True)
        vbubble_on = adv_stats(1)
        check(
            "bubble shape flow layout changes vertical column wrapping",
            vbubble_toggled
            and not vbubble_off["empty"]
            and not vbubble_on["empty"]
            and vbubble_on["checksum"] != vbubble_off["checksum"]
            and (
                vbubble_on["alpha"] != vbubble_off["alpha"]
                or (vbubble_on["x1"] - vbubble_on["x0"]) != (vbubble_off["x1"] - vbubble_off["x0"])
            ),
            f"off={vbubble_off['alpha']} on={vbubble_on['alpha']}",
        )

        # 20e. Grid control-point read/write, undo/redo and canvas drag handles.
        controller.selectBlockOnly(0)
        controller.setSelectedVertical(False)
        adv_clear_effects()
        adv_clear_transforms()
        adv_b0.bubble = None
        adv_b0.bubble_shape = None
        adv_b0.bubble_layout = False
        adv_set_translation("Grid 控制点")
        controller.setSelectedFontFamily("Microsoft YaHei UI")
        controller.setSelectedFontSize(30)
        controller.setSelectedAlignment(1)
        grid_added = controller.addSelectedTransform("grid")
        grid_default = [list(point) for point in controller.selectedGridControlPoints]
        grid_before = adv_stats(0)
        grid_custom = [[0.12, 0.02], [0.86, 0.12], [0.14, 0.9], [0.9, 0.98]]
        grid_written = controller.setSelectedGridControlPoints(grid_custom)
        grid_points_after = controller.selectedGridControlPoints
        grid_after = adv_stats(0)
        controller.undo()
        grid_undo_points = controller.selectedGridControlPoints
        grid_undo_stats = adv_stats(0)
        controller.redo()
        grid_redo_points = controller.selectedGridControlPoints
        grid_redo_stats = adv_stats(0)
        point_written = controller.setSelectedGridControlPoint(1, 0.8, 0.08)
        point_after = controller.selectedGridControlPoints
        controller.undo()
        check(
            "grid control points write, render and undo/redo",
            grid_added
            and controller.selectedGridTransformIndex == 0
            and len(grid_default) == 4
            and grid_written
            and grid_points_after == grid_custom
            and grid_after["checksum"] != grid_before["checksum"]
            and grid_undo_points == grid_default
            and grid_undo_stats["checksum"] == grid_before["checksum"]
            and grid_redo_points == grid_custom
            and grid_redo_stats["checksum"] == grid_after["checksum"]
            and point_written
            and len(point_after) == 4
            and abs(point_after[1][0] - 0.8) < 1e-6,
            f"written={grid_written} undo={grid_undo_points == grid_default} "
            f"redo={grid_redo_points == grid_custom} point={point_after}",
        )

        controller.setSelectedGridControlPoints(grid_default)
        controller.setSelectedTransformParam(0, "horizontal_divisions", 2)
        panel_params_ok = (
            len(controller.selectedGridControlPoints) == 6
            and controller.setSelectedGridControlPoints(grid_default) is False
        )
        controller.undo()
        controller.selectBlockOnly(0)
        controller.requestFitToWindow()
        controller.setTextEditMode(True)
        _wait(180)
        force_frame(window)
        _wait(120)
        handles = [
            find_visual_item(window, f"gridControlHandle_{index}")
            for index in range(min(4, len(controller.selectedGridControlPoints)))
        ]
        handles_present = bool(handles) and all(item is not None for item in handles)
        drag_ok = False
        drag_detail = "no-handle"
        if handles_present:
            before_drag = [list(point) for point in controller.selectedGridControlPoints]
            handle = handles[0]
            start = item_scene_center(handle)
            mid = QPointF(start.x() + 12.0, start.y() + 8.0)
            end = QPointF(start.x() + 24.0, start.y() + 16.0)
            QTest.mousePress(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(start.x()), round(start.y())),
            )
            _wait(60)
            QCoreApplication.sendEvent(
                window,
                _mouse_event(QEvent.Type.MouseMove, mid, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
            )
            _wait(60)
            QCoreApplication.sendEvent(
                window,
                _mouse_event(QEvent.Type.MouseMove, end, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton),
            )
            _wait(60)
            QTest.mouseRelease(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(end.x()), round(end.y())),
            )
            _wait(140)
            after_drag = [list(point) for point in controller.selectedGridControlPoints]
            moved = len(after_drag) == len(before_drag) and any(
                abs(after_drag[i][0] - before_drag[i][0]) > 0.01
                or abs(after_drag[i][1] - before_drag[i][1]) > 0.01
                for i in range(len(before_drag))
            )
            drag_ok = moved
            if moved:
                controller.undo()
                undo_points = controller.selectedGridControlPoints
                drag_ok = undo_points == before_drag
            drag_detail = f"before={before_drag} after={after_drag}"
        check(
            "grid control points expose canvas handles and drag with undo",
            handles_present and drag_ok and panel_params_ok,
            f"handles={handles_present} drag={drag_ok} panel={panel_params_ok} {drag_detail}",
        )
        mesh_lines = controller.selectedGridMeshLines
        mesh_canvas = find_visual_item(window, "gridMeshCanvas")
        mesh_ok = (
            isinstance(mesh_lines, list)
            and len(mesh_lines) == 4
            and all(len(line) >= 2 for line in mesh_lines)
            and mesh_canvas is not None
        )
        controller.addSelectedTransform("grid")
        controller.selectTransform(1)
        second_selected_ok = (
            controller.selectedTransformIndex == 1
            and controller.selectedGridTransformIndex == 1
        )
        controller.removeSelectedTransform(1)
        controller.selectTransform(0)
        first_selected_ok = (
            controller.selectedTransformIndex == 0
            and controller.selectedGridTransformIndex == 0
        )
        from utils.fontformat import (
            GridTextTransform,
            SineTextTransform,
            TextTransformStack,
        )

        composed_grid = GridTextTransform(
            1, 1, "bilinear",
            tuple(copy.deepcopy(grid_custom)),
        ).normalized()
        composed_sine = SineTextTransform(
            frequency_x=2, frequency_y=0,
            phase_x=0.125, amplitude_x=0.08,
        ).normalized()
        adv_b0.text_transform = TextTransformStack((composed_grid, composed_sine))
        controller.selectBlockOnly(0)
        controller.selectTransform(0)
        controller._after_blocks_edited([adv_b0])
        composed_raw = controller.selectedGridControlPoints
        composed_display = controller.selectedGridDisplayPoints
        composed_mesh = controller.selectedGridMeshLines
        composed_begin = controller.beginGridControlDrag(
            0, composed_display[0][0], composed_display[0][1]
        )
        composed_moved = controller.updateGridControlDrag(
            composed_display[0][0] + 0.05,
            composed_display[0][1] + 0.03,
        )
        controller.cancelGridControlDrag()
        composed_moved_ok = (
            bool(composed_moved)
            and len(composed_moved) == len(composed_raw)
            and (
                abs(composed_moved[0][0] - composed_raw[0][0]) > 0.001
                or abs(composed_moved[0][1] - composed_raw[0][1]) > 0.001
            )
        )
        composed_ok = (
            composed_display != composed_raw
            and isinstance(composed_mesh, list)
            and len(composed_mesh) == 4
            and composed_begin
            and composed_moved_ok
        )
        check(
            "grid mesh lines and active transform selection",
            mesh_ok and second_selected_ok and first_selected_ok and composed_ok,
            f"lines={len(mesh_lines) if isinstance(mesh_lines, list) else -1} "
            f"canvas={mesh_canvas is not None} second={second_selected_ok} first={first_selected_ok} "
            f"composed={composed_ok}/{composed_begin}/{composed_moved_ok}",
        )

        # 20d'. Grid G/R/S modal translate/cancel and projective R/S modal with undo.
        controller.selectBlockOnly(0)
        adv_clear_transforms()
        controller.addSelectedTransform("grid")
        controller.selectBlockOnly(0)
        grid_modal_before = controller.selectedGridControlPoints
        grid_modal_begin = controller.beginGridModal("translate", 0.5, 0.5)
        grid_modal_moved = controller.updateGridModal(0.58, 0.53)
        grid_modal_x_constrained = controller.constrainGridModal("x")
        grid_translate_ok = (
            grid_modal_begin
            and grid_modal_moved
            and abs(grid_modal_moved[0][0] - grid_modal_before[0][0] - 0.08) < 1e-6
            and abs(grid_modal_moved[0][1] - grid_modal_before[0][1] - 0.03) < 1e-6
            and grid_modal_x_constrained
            and abs(grid_modal_x_constrained[0][1] - grid_modal_before[0][1]) < 1e-6
        )
        grid_modal_cancelled = controller.finishGridModal(False)
        grid_cancel_ok = (
            not grid_modal_cancelled
            and controller.selectedGridControlPoints == grid_modal_before
        )
        controller.beginGridModal("rotate", 0.5, 0.0)
        grid_rotated_preview = controller.updateGridModal(0.0, 0.5)
        grid_rot_commit = controller.finishGridModal(True)
        grid_rotated = controller.selectedGridControlPoints
        grid_rotate_ok = (
            bool(grid_rotated_preview)
            and grid_rot_commit
            and grid_rotated != grid_modal_before
            and any(
                abs(a[0] - b[0]) > 0.01 or abs(a[1] - b[1]) > 0.01
                for a, b in zip(grid_rotated, grid_modal_before)
            )
        )
        controller.undo()
        grid_undo_ok = controller.selectedGridControlPoints == grid_modal_before
        check(
            "grid modal translate/axis constraint/cancel/rotate commit with undo",
            grid_translate_ok and grid_cancel_ok and grid_rotate_ok and grid_undo_ok,
            f"translate={grid_translate_ok} cancel={grid_cancel_ok} "
            f"rotate={grid_rotate_ok} undo={grid_undo_ok}",
        )
        adv_clear_transforms()
        controller.addSelectedTransform("projective")
        controller.selectBlockOnly(0)
        controller.selectTransform(0)
        proj_index = controller.selectedProjectiveTransformIndex
        proj_initial = controller.selectedTransforms[0]
        adv_box = adv_b0.xyxy
        proj_center = [
            (float(adv_box[0]) + float(adv_box[2])) / 2.0,
            (float(adv_box[1]) + float(adv_box[3])) / 2.0,
        ]
        proj_radius = max(
            10.0,
            (float(adv_box[2]) - float(adv_box[0])) / 2.0,
        )
        proj_start = proj_index == 0 and controller.beginProjectiveModal(
            "rotate", proj_center[0] + proj_radius, proj_center[1]
        )
        proj_rot_delta = controller.updateProjectiveModal(
            proj_center[0], proj_center[1] + proj_radius
        )
        proj_preview = controller.selectedTransforms[0]
        proj_axis_ok = controller.constrainProjectiveModal("x")
        proj_after_axis = controller.selectedTransforms[0]
        proj_x_delta = controller.updateProjectiveModal(
            proj_center[0] + proj_radius, proj_center[1] + proj_radius
        )
        proj_commit = controller.finishProjectiveModal(True)
        proj_final = controller.selectedTransforms[0]
        proj_rotate_ok = (
            proj_start
            and proj_rot_delta
            and abs(float(proj_preview.get("rotation_z", 0.0)) - 90.0) < 1.0
            and proj_axis_ok
            and abs(float(proj_after_axis.get("rotation_z", 0.0))) < 1e-6
            and proj_x_delta
            and proj_commit
            and abs(float(proj_final.get("rotation_x", 0.0))) > 1.0
            and abs(float(proj_final.get("rotation_z", 0.0))) < 1e-6
        )
        controller.undo()
        proj_undo_ok = (
            abs(
                float(controller.selectedTransforms[0].get("rotation_z", 0.0))
                - float(proj_initial.get("rotation_z", 0.0))
            )
            < 1e-6
        )
        controller.selectBlockOnly(0)
        controller.selectTransform(0)
        proj_scale_start = controller.beginProjectiveModal(
            "scale",
            proj_center[0] + proj_radius,
            proj_center[1],
            "x",
        )
        controller.updateProjectiveModal(
            proj_center[0] + proj_radius * 2.0, proj_center[1]
        )
        proj_scale_commit = controller.finishProjectiveModal(True)
        proj_scaled = controller.selectedTransforms[0]
        proj_scale_ok = (
            proj_scale_start
            and proj_scale_commit
            and abs(float(proj_scaled.get("horizontal_scale", 1.0)) - 2.0)
            < 0.05
            and abs(float(proj_scaled.get("vertical_scale", 1.0)) - 1.0)
            < 1e-6
        )
        controller.undo()
        check(
            "projective modal rotate/axis/scale commits with one undo",
            proj_rotate_ok and proj_undo_ok and proj_scale_ok,
            f"rotate={proj_rotate_ok} undo={proj_undo_ok} scale={proj_scale_ok} "
            f"preview={proj_preview.get('rotation_z')} final={proj_final.get('rotation_z')} "
            f"scaled={proj_scaled.get('horizontal_scale')}/{proj_scaled.get('vertical_scale')}",
        )
        adv_clear_transforms()

        # 20e'. Direct bubble anchor / tangent editing and rotation handle.
        from ui_qml import bubble_edit_geometry as _bubble_geom

        controller.selectBlockOnly(0)
        adv_clear_effects()
        adv_clear_transforms()
        adv_set_translation(
            "Bubble anchor direct edit flow layout wrapping preview words"
        )
        controller.setSelectedFontFamily("Microsoft YaHei UI")
        controller.setSelectedFontSize(24)
        controller.setSelectedAlignment(1)
        controller.setSelectedVertical(False)
        bubble_ellipse_nodes = [
            [0.5, 0.0, 0.5 - 0.276, 0.0, 0.5 + 0.276, 0.0],
            [1.0, 0.5, 1.0, 0.5 - 0.276, 1.0, 0.5 + 0.276],
            [0.5, 1.0, 0.5 + 0.276, 1.0, 0.5 - 0.276, 1.0],
            [0.0, 0.5, 0.0, 0.5 + 0.276, 0.0, 0.5 - 0.276],
        ]
        bubble_rect = adv_b0.rect()
        adv_b0.bubble = {"fill": "#000000", "alpha": 0, "border": False}
        adv_b0.bubble_shape = {
            "frame": [
                bubble_rect.x(), bubble_rect.y(),
                bubble_rect.width(), bubble_rect.height(),
            ],
            "nodes": bubble_ellipse_nodes,
        }
        adv_b0.bubble_layout = True
        adv_b0.angle = 0.0
        controller._after_blocks_edited([adv_b0])
        controller.setTextEditMode(True)
        controller.selectBlockOnly(0)
        controller.requestFitToWindow()
        _wait(220)
        force_frame(window)
        _wait(140)
        window.requestActivate()
        _wait(60)

        def adv_bubble_scene_point(page_x: float, page_y: float) -> QPointF:
            canvas_view = canvas if canvas is not None else find_item(window, "canvasView")
            zoom_now = float(canvas_view.property("zoom"))
            pan_x_now = float(canvas_view.property("panX"))
            pan_y_now = float(canvas_view.property("panY"))
            return canvas_view.mapToScene(QPointF(
                pan_x_now + page_x * zoom_now,
                pan_y_now + page_y * zoom_now,
            ))

        def adv_bubble_curve_scene() -> QPointF:
            rect_now = adv_b0.rect()
            rect_tuple = (
                rect_now.x(), rect_now.y(), rect_now.width(), rect_now.height()
            )
            local_nodes = _bubble_geom.expand_nodes(
                adv_b0.bubble_shape.nodes, rect_tuple[2], rect_tuple[3]
            )
            mx, my = _bubble_geom.cubic_point(
                local_nodes[0], local_nodes[1], 0.5
            )
            px, py = _bubble_geom.local_to_page(
                rect_tuple, float(adv_b0.angle or 0.0), mx, my
            )
            return adv_bubble_scene_point(px, py)

        def adv_bubble_center_scene() -> QPointF:
            rect_now = adv_b0.rect()
            return adv_bubble_scene_point(
                rect_now.x() + rect_now.width() / 2.0,
                rect_now.y() + rect_now.height() / 2.0,
            )

        def adv_bubble_click(item) -> None:
            center = item_scene_center(item)
            QTest.mouseClick(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(center.x()), round(center.y())),
            )
            _wait(110)
            force_frame(window)
            _wait(70)

        anchor0 = find_visual_item(window, "bubbleAnchorHandle_0")
        rotation_handle = find_visual_item(window, "bubbleRotationHandle")
        bubble_handles_present = (
            anchor0 is not None
            and bool(anchor0.isVisible())
            and rotation_handle is not None
            and bool(rotation_handle.isVisible())
        )
        rotation_above = False
        if bubble_handles_present:
            anchor0_center = item_scene_center(anchor0)
            rotation_center = item_scene_center(rotation_handle)
            rotation_above = (
                abs(rotation_center.x() - anchor0_center.x()) < 2.0
                and rotation_center.y() < anchor0_center.y() - 10.0
            )
        tangent_handles_ok = False
        if bubble_handles_present:
            adv_bubble_click(anchor0)
            in_handle = find_visual_item(window, "bubbleInHandle_0")
            out_handle = find_visual_item(window, "bubbleOutHandle_0")
            tangent_handles_ok = (
                controller.selectedBubbleAnchors == [0]
                and in_handle is not None
                and bool(in_handle.isVisible())
                and out_handle is not None
                and bool(out_handle.isVisible())
            )
        check(
            "bubble edit exposes anchor, tangent and rotation handles",
            bubble_handles_present and rotation_above and tangent_handles_ok,
            f"handles={bubble_handles_present} above={rotation_above} "
            f"tangents={tangent_handles_ok}",
        )

        shape_before_drag = copy.deepcopy(controller.selectedBubbleShapeData)
        xy_before_drag = list(adv_b0.xyxy)
        outline_index = controller.blocks_model.index(adv_row(0), 0)
        outline_before_drag = copy.deepcopy(
            controller.blocks_model.data(outline_index, TextBlockModel.OutlineNodesRole)
        )
        undo_before_drag = len(controller._undo_stack)
        bubble_drag_preview_ok = False
        bubble_drag_commit_ok = False
        bubble_drag_undo_ok = False
        bubble_drag_redo_ok = False
        if bubble_handles_present:
            anchor0 = find_visual_item(window, "bubbleAnchorHandle_0")
            start = item_scene_center(anchor0)
            mid = QPointF(start.x() + 14.0, start.y() + 9.0)
            end = QPointF(start.x() + 28.0, start.y() + 18.0)
            QTest.mousePress(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(start.x()), round(start.y())),
            )
            _wait(60)
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove, mid,
                    Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                ),
            )
            _wait(80)
            shape_preview = controller.selectedBubbleShapeData
            bubble_drag_preview_ok = (
                shape_preview is not None
                and shape_preview != shape_before_drag
                and len(controller._undo_stack) == undo_before_drag
            )
            QCoreApplication.sendEvent(
                window,
                _mouse_event(
                    QEvent.Type.MouseMove, end,
                    Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                ),
            )
            _wait(80)
            QTest.mouseRelease(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(end.x()), round(end.y())),
            )
            _wait(170)
            force_frame(window)
            _wait(80)
            shape_after_drag = copy.deepcopy(controller.selectedBubbleShapeData)
            outline_after_drag = copy.deepcopy(
                controller.blocks_model.data(outline_index, TextBlockModel.OutlineNodesRole)
            )
            bubble_drag_commit_ok = (
                shape_after_drag != shape_before_drag
                and len(controller._undo_stack) == undo_before_drag + 1
                and outline_after_drag != outline_before_drag
            )
            controller.undo()
            _wait(130)
            contract_undo_shape = controller.selectedBubbleShapeData
            contract_undo_xy = list(adv_b0.xyxy)
            bubble_drag_undo_ok = (
                contract_undo_shape == shape_before_drag
                and contract_undo_xy == xy_before_drag
            )
            controller.redo()
            _wait(130)
            force_frame(window)
            _wait(60)
            bubble_drag_redo_ok = (
                controller.selectedBubbleShapeData == shape_after_drag
            )
        check(
            "bubble anchor drag previews, commits one undo and restores",
            bubble_drag_preview_ok
            and bubble_drag_commit_ok
            and bubble_drag_undo_ok
            and bubble_drag_redo_ok,
            f"preview={bubble_drag_preview_ok} commit={bubble_drag_commit_ok} "
            f"undo={bubble_drag_undo_ok} redo={bubble_drag_redo_ok}",
        )

        bubble_insert_ok = False
        bubble_insert_undo_ok = False
        bubble_refuse_delete_ok = False
        bubble_delete_ok = False
        if bubble_handles_present:
            curve_scene = adv_bubble_curve_scene()
            nodes_before_insert = len(adv_b0.bubble_shape.nodes)
            undo_before_insert = len(controller._undo_stack)
            QTest.mouseDClick(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(curve_scene.x()), round(curve_scene.y())),
            )
            _wait(190)
            force_frame(window)
            _wait(80)
            bubble_insert_ok = (
                len(adv_b0.bubble_shape.nodes) == nodes_before_insert + 1
                and len(controller._undo_stack) == undo_before_insert + 1
                and controller.selectedBubbleAnchors == [1]
            )
            controller.undo()
            _wait(120)
            bubble_insert_undo_ok = (
                len(adv_b0.bubble_shape.nodes) == nodes_before_insert
            )
            controller.redo()
            _wait(120)
            force_frame(window)
            _wait(70)
            QTest.keyClick(
                window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier
            )
            _wait(100)
            all_selected = controller.selectedBubbleAnchors
            nodes_before_refuse = len(adv_b0.bubble_shape.nodes)
            undo_before_refuse = len(controller._undo_stack)
            QTest.keyClick(
                window, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier
            )
            _wait(130)
            bubble_refuse_delete_ok = (
                len(all_selected) == nodes_before_refuse
                and len(adv_b0.bubble_shape.nodes) == nodes_before_refuse
                and len(controller._undo_stack) == undo_before_refuse
            )
            QTest.keyClick(
                window, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
            )
            _wait(110)
            force_frame(window)
            _wait(60)
            anchor0 = find_visual_item(window, "bubbleAnchorHandle_0")
            cleared_selection = controller.selectedBubbleAnchors == []
            if anchor0 is not None:
                adv_bubble_click(anchor0)
                nodes_before_delete = len(adv_b0.bubble_shape.nodes)
                undo_before_delete = len(controller._undo_stack)
                QTest.keyClick(
                    window, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier
                )
                _wait(140)
                bubble_delete_ok = (
                    cleared_selection
                    and controller.selectedBubbleAnchors == []
                    and len(adv_b0.bubble_shape.nodes) == nodes_before_delete - 1
                    and len(controller._undo_stack) == undo_before_delete + 1
                )
                controller.undo()
                _wait(120)
                force_frame(window)
                _wait(60)
        check(
            "bubble curve double-click inserts anchor and delete keeps three",
            bubble_insert_ok
            and bubble_insert_undo_ok
            and bubble_refuse_delete_ok
            and bubble_delete_ok,
            f"insert={bubble_insert_ok} undo={bubble_insert_undo_ok} "
            f"refuse={bubble_refuse_delete_ok} delete={bubble_delete_ok}",
        )

        bubble_toggle_ok = False
        bubble_toggle_undo_ok = False
        bubble_nudge_ok = False
        bubble_escape_ok = False
        if bubble_handles_present:
            anchor0 = find_visual_item(window, "bubbleAnchorHandle_0")
            if anchor0 is not None:
                anchor0_center = item_scene_center(anchor0)
                was_smooth = _bubble_geom.is_smooth(adv_b0.bubble_shape.nodes[0])
                undo_before_toggle = len(controller._undo_stack)
                QTest.mouseDClick(
                    window,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                    QPoint(round(anchor0_center.x()), round(anchor0_center.y())),
                )
                _wait(190)
                force_frame(window)
                _wait(80)
                node0 = adv_b0.bubble_shape.nodes[0]
                bubble_toggle_ok = (
                    bool(was_smooth)
                    and not _bubble_geom.is_smooth(node0)
                    and list(node0[2:4]) == list(node0[:2])
                    and len(controller._undo_stack) == undo_before_toggle + 1
                )
                controller.undo()
                _wait(130)
                force_frame(window)
                _wait(60)
                bubble_toggle_undo_ok = (
                    controller.selectedBubbleShapeData is not None
                    and _bubble_geom.is_smooth(adv_b0.bubble_shape.nodes[0])
                )
                anchor0 = find_visual_item(window, "bubbleAnchorHandle_0")
                if anchor0 is not None:
                    adv_bubble_click(anchor0)
                    shape_before_nudge = copy.deepcopy(
                        controller.selectedBubbleShapeData
                    )
                    undo_before_nudge = len(controller._undo_stack)
                    QTest.keyClick(
                        window, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier
                    )
                    _wait(150)
                    bubble_nudge_ok = (
                        controller.selectedBubbleShapeData != shape_before_nudge
                        and len(controller._undo_stack) == undo_before_nudge + 1
                    )
                    controller.undo()
                    _wait(130)
                    force_frame(window)
                    _wait(70)
                anchor0 = find_visual_item(window, "bubbleAnchorHandle_0")
                if anchor0 is not None:
                    shape_before_esc = copy.deepcopy(
                        controller.selectedBubbleShapeData
                    )
                    xy_before_esc = list(adv_b0.xyxy)
                    undo_before_esc = len(controller._undo_stack)
                    start = item_scene_center(anchor0)
                    QTest.mousePress(
                        window,
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier,
                        QPoint(round(start.x()), round(start.y())),
                    )
                    _wait(60)
                    move = QPointF(start.x() + 22.0, start.y() + 12.0)
                    QCoreApplication.sendEvent(
                        window,
                        _mouse_event(
                            QEvent.Type.MouseMove, move,
                            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                        ),
                    )
                    _wait(90)
                    preview_changed = (
                        controller.selectedBubbleShapeData != shape_before_esc
                    )
                    QTest.keyClick(
                        window, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
                    )
                    _wait(90)
                    QTest.mouseRelease(
                        window,
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier,
                        QPoint(round(move.x()), round(move.y())),
                    )
                    _wait(140)
                    bubble_escape_ok = (
                        preview_changed
                        and controller.selectedBubbleShapeData == shape_before_esc
                        and list(adv_b0.xyxy) == xy_before_esc
                        and len(controller._undo_stack) == undo_before_esc
                    )
        check(
            "bubble anchor double-click toggles corner, arrows nudge and Esc cancels",
            bubble_toggle_ok
            and bubble_toggle_undo_ok
            and bubble_nudge_ok
            and bubble_escape_ok,
            f"toggle={bubble_toggle_ok} undo={bubble_toggle_undo_ok} "
            f"nudge={bubble_nudge_ok} esc={bubble_escape_ok}",
        )

        bubble_rotation_ok = False
        bubble_rotation_undo_ok = False
        bubble_rotation_redo_ok = False
        bubble_ctrl_toggle_ok = False
        bubble_edge_fallback_ok = False
        bubble_persist_ok = False
        if bubble_handles_present:
            controller.selectBlockOnly(0)
            _wait(90)
            force_frame(window)
            _wait(80)
            rotation_handle = find_visual_item(window, "bubbleRotationHandle")
            if rotation_handle is not None:
                rotation_center = item_scene_center(rotation_handle)
                block_center = adv_bubble_center_scene()
                radial_x = rotation_center.x() - block_center.x()
                radial_y = rotation_center.y() - block_center.y()
                quarter = QPointF(
                    block_center.x() - radial_y,
                    block_center.y() + radial_x,
                )
                shape_before_rotation = copy.deepcopy(
                    controller.selectedBubbleShapeData
                )
                angle_before_rotation = float(adv_b0.angle or 0.0)
                undo_before_rotation = len(controller._undo_stack)
                QTest.mousePress(
                    window,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                    QPoint(round(rotation_center.x()), round(rotation_center.y())),
                )
                _wait(60)
                QCoreApplication.sendEvent(
                    window,
                    _mouse_event(
                        QEvent.Type.MouseMove, quarter,
                        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                    ),
                )
                _wait(100)
                rotation_data = controller.selectedBubbleEditData
                label = find_visual_item(window, "bubbleAngleLabel")
                rotation_mid_ok = (
                    rotation_data is not None
                    and bool(rotation_data.get("rotating"))
                    and abs(float(adv_b0.angle or 0.0) - angle_before_rotation) > 10.0
                    and label is not None
                    and bool(label.isVisible())
                )
                QTest.mouseRelease(
                    window,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                    QPoint(round(quarter.x()), round(quarter.y())),
                )
                _wait(170)
                force_frame(window)
                _wait(70)
                angle_after_rotation = float(adv_b0.angle or 0.0)
                bubble_rotation_ok = (
                    rotation_mid_ok
                    and abs(angle_after_rotation - 90.0) < 3.0
                    and len(controller._undo_stack) == undo_before_rotation + 1
                    and controller.selectedBubbleShapeData == shape_before_rotation
                )
                controller.undo()
                _wait(130)
                bubble_rotation_undo_ok = (
                    abs(float(adv_b0.angle or 0.0) - angle_before_rotation) < 1e-6
                    and controller.selectedBubbleShapeData == shape_before_rotation
                )
                controller.redo()
                _wait(130)
                bubble_rotation_redo_ok = (
                    abs(float(adv_b0.angle or 0.0) - angle_after_rotation) < 1e-6
                )
                ctrl_handle = find_visual_item(window, "bubbleRotationHandle")
                if ctrl_handle is not None:
                    ctrl_center = item_scene_center(ctrl_handle)
                    QTest.mousePress(
                        window,
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.ControlModifier,
                        QPoint(round(ctrl_center.x()), round(ctrl_center.y())),
                    )
                    _wait(110)
                    bubble_ctrl_toggle_ok = controller.selectedBlockCount == 0
                    QTest.mouseRelease(
                        window,
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.ControlModifier,
                        QPoint(round(ctrl_center.x()), round(ctrl_center.y())),
                    )
                    _wait(90)
                    controller.selectBlockOnly(0)
                    _wait(80)
                    force_frame(window)
                    _wait(60)
            final_shape = copy.deepcopy(controller.selectedBubbleShapeData)
            final_angle = float(adv_b0.angle or 0.0)
            saved_project = controller.saveProject()
            reload_controller = MainWindowController(ctx.theme)
            reload_loaded = reload_controller.loadProject(str(adv_proj))
            reload_block = reload_controller._find_block(0)
            if (
                reload_block is not None
                and reload_block.bubble_shape is not None
                and final_shape is not None
            ):
                reload_shape = reload_block.bubble_shape.to_serializable_dict()
                frame_match = len(reload_shape["frame"]) == 4 and all(
                    abs(float(a) - float(b)) < 1e-6
                    for a, b in zip(reload_shape["frame"], final_shape["frame"])
                )
                nodes_match = len(reload_shape["nodes"]) == len(final_shape["nodes"])
                if nodes_match:
                    for reload_node, final_node in zip(
                        reload_shape["nodes"], final_shape["nodes"]
                    ):
                        if len(reload_node) != 6 or any(
                            abs(float(a) - float(b)) >= 1e-6
                            for a, b in zip(reload_node, final_node)
                        ):
                            nodes_match = False
                            break
                bubble_persist_ok = (
                    bool(saved_project)
                    and bool(reload_loaded)
                    and frame_match
                    and nodes_match
                    and abs(float(reload_block.angle or 0.0) - final_angle) < 1e-6
                    and bool(reload_block.bubble_layout)
                )
            # Edge proxy: when the top grip leaves the viewport, a side
            # candidate keeps the rotation handle reachable.
            adv_b0.angle = 0.0
            controller._after_blocks_edited([adv_b0])
            controller.selectBlockOnly(0)
            controller.setTextEditMode(True)
            edge_canvas = (
                canvas if canvas is not None
                else find_item(window, "canvasView")
            )
            edge_rect = controller.blockRect(adv_b0.bid)
            edge_zoom = (
                float(edge_canvas.property("zoom"))
                if edge_canvas is not None else 0.0
            )
            if (
                edge_canvas is not None
                and edge_rect and len(edge_rect) >= 4 and edge_zoom > 0
            ):
                edge_canvas.setProperty(
                    "panX",
                    float(edge_canvas.width()) / 2.0
                    - (edge_rect[0] + edge_rect[2] / 2.0) * edge_zoom,
                )
                edge_canvas.setProperty(
                    "panY", 8.0 - edge_rect[1] * edge_zoom
                )
                edge_canvas.setProperty("gridRefreshToken",
                    int(edge_canvas.property("gridRefreshToken")) + 1)
                _wait(160)
                force_frame(window)
                _wait(90)
                edge_handle = find_visual_item(window, "bubbleRotationHandle")
                if edge_handle is not None and bool(edge_handle.isVisible()):
                    edge_center = item_scene_center(edge_handle)
                    bubble_edge_fallback_ok = (
                        edge_center.x() >= 0.0
                        and edge_center.x() <= float(edge_canvas.width())
                        and edge_center.y() >= 0.0
                        and edge_center.y() <= float(edge_canvas.height())
                    )
            controller.requestFitToWindow()
            _wait(140)
            force_frame(window)
            _wait(80)
            adv_b0.bubble = None
            adv_b0.bubble_shape = None
            adv_b0.bubble_layout = False
            adv_b0.angle = 0.0
            controller._after_blocks_edited([adv_b0])
        check(
            "bubble rotation handle rotates with undo and persists shape/angle",
            bubble_rotation_ok
            and bubble_rotation_undo_ok
            and bubble_rotation_redo_ok
            and bubble_ctrl_toggle_ok
            and bubble_edge_fallback_ok
            and bubble_persist_ok,
            f"rotate={bubble_rotation_ok} undo={bubble_rotation_undo_ok} "
            f"redo={bubble_rotation_redo_ok} ctrl={bubble_ctrl_toggle_ok} "
            f"edge={bubble_edge_fallback_ok} persist={bubble_persist_ok}",
        )

        # 20f. OpenType ligatures / oldstyle numerals and vertical typography.
        controller.selectBlockOnly(0)
        adv_clear_effects()
        adv_clear_transforms()
        adv_set_translation("fi fl ffi 0123456789")
        families = list(_AdvFontDb.families())
        feature_font = "Calibri" if "Calibri" in families else (
            "Times New Roman" if "Times New Roman" in families else "Microsoft YaHei UI"
        )
        controller.setSelectedFontFamily(feature_font)
        controller.setSelectedFontSize(42)
        controller.setSelectedAlignment(0)
        controller.setSelectedVertical(False)
        controller.setSelectedOldstyleNums("default")
        controller.setSelectedLigatureCommon("default")
        controller.setSelectedLigatureDiscretionary("enabled")
        controller.setSelectedLigatureContextual("default")
        feature_default = adv_stats(0)
        oldstyle_set = controller.setSelectedOldstyleNums("enabled")
        oldstyle_on = adv_stats(0)
        oldstyle_disabled_set = controller.setSelectedOldstyleNums("disabled")
        oldstyle_off = adv_stats(0)
        oldstyle_echo = controller.selectedOldstyleNums
        controller.setSelectedOldstyleNums("default")
        ligature_disabled_set = controller.setSelectedLigatureCommon("disabled")
        ligature_off = adv_stats(0)
        ligature_echo = controller.selectedLigatureCommon
        controller.setSelectedLigatureCommon("default")
        disc_set = controller.setSelectedLigatureDiscretionary("disabled")
        disc_echo = controller.selectedLigatureDiscretionary
        controller.setSelectedLigatureDiscretionary("enabled")
        ctx_set = controller.setSelectedLigatureContextual("enabled")
        ctx_echo = controller.selectedLigatureContextual
        controller.setSelectedLigatureContextual("default")
        from ui_qml.block_text_renderer import FONT_FEATURE_SUPPORTED
        features_ok = (
            FONT_FEATURE_SUPPORTED
            and oldstyle_set
            and oldstyle_disabled_set
            and oldstyle_echo == "disabled"
            and oldstyle_on["checksum"] != feature_default["checksum"]
            and oldstyle_on["checksum"] != oldstyle_off["checksum"]
            and ligature_disabled_set
            and ligature_echo == "disabled"
            and ligature_off["checksum"] != feature_default["checksum"]
            and disc_set
            and disc_echo == "disabled"
            and ctx_set
            and ctx_echo == "enabled"
        )
        check(
            "OpenType ligatures and oldstyle numerals shape rendered text",
            features_ok,
            f"supported={FONT_FEATURE_SUPPORTED} font={feature_font} oldstyle={oldstyle_on['checksum'] != feature_default['checksum']} "
            f"liga={ligature_off['checksum'] != feature_default['checksum']} disc={disc_set}/{disc_echo} ctx={ctx_set}/{ctx_echo}",
        )

        controller.selectBlockOnly(1)
        adv_clear_effects()
        adv_clear_transforms()
        adv_set_translation("縦書きテスト")
        controller.setSelectedFontFamily("Microsoft YaHei UI")
        controller.setSelectedFontSize(30)
        controller.setSelectedVertical(True)
        controller.setSelectedVerticalAlignment(0)
        vtop_aligned = controller.selectedVerticalAlignment == 0
        vtop_stats = adv_stats(1)
        controller.setSelectedVerticalAlignment(2)
        vbottom_stats = adv_stats(1)
        vbottom_echo = controller.selectedVerticalAlignment
        aligned_top = vtop_aligned
        aligned_bottom = vbottom_echo == 2
        controller.setSelectedVerticalAlignment(1)
        controller.setSelectedTranslationText("A1「」『』—…（）")
        controller.setSelectedVertical(True)
        controller.setSelectedRomanAlignment(True)
        roman_on = adv_stats(1)
        controller.setSelectedRomanAlignment(False)
        roman_off = adv_stats(1)
        controller.setSelectedRomanAlignment(True)
        punct_stats = adv_stats(1)
        vertical_ok = (
            aligned_top
            and aligned_bottom
            and vbottom_echo == 2
            and vtop_stats["checksum"] != vbottom_stats["checksum"]
            and vtop_stats["y0"] < vbottom_stats["y0"]
            and roman_on["checksum"] != roman_off["checksum"]
            and punct_stats["alpha"] > 0
            and (punct_stats["y1"] - punct_stats["y0"]) > (punct_stats["x1"] - punct_stats["x0"])
        )
        check(
            "vertical alignment, roman alignment and rotated punctuation render",
            vertical_ok,
            f"top_y0={vtop_stats['y0']} bottom_y0={vbottom_stats['y0']} echo={vbottom_echo} "
            f"roman={roman_on['checksum'] != roman_off['checksum']} punct={punct_stats['x0']}..{punct_stats['x1']}/{punct_stats['y0']}..{punct_stats['y1']}",
        )

        # 20g. Panel controls for typography/filter options are present.
        controller.selectBlockOnly(0)
        controller.setTextEditMode(True)
        _wait(80)
        typography_panel_ok = False
        rail_annotation = find_item(window, "sectionAdvancedButton")
        if rail_annotation is not None:
            _click_item(window, rail_annotation)
            force_frame(window)
            _wait(120)
            typography_panel_ok = all(
                find_item(window, name) is not None
                for name in (
                    "oldstyleNumsSegment",
                    "ligatureCommonSegment",
                    "ligatureContextualSegment",
                    "ligatureDiscretionarySegment",
                )
            )
            close_button = find_item(window, "sectionPopupClose_advanced")
            if close_button is not None:
                _click_item(window, close_button)
                force_frame(window)
                _wait(80)
        rail_effects = find_item(window, "sectionEffectsButton")
        filter_panel_ok = False
        filter_detail_panel = "no-rail"
        if rail_effects is not None:
            _click_item(window, rail_effects)
            force_frame(window)
            _wait(120)
            add_filter_button = find_item(window, "effectAddButton")
            filter_item = None
            if add_filter_button is not None:
                _click_item(window, add_filter_button)
                force_frame(window)
                _wait(140)
                for idx in range(len(controller.filterDefinitions)):
                    candidate = find_visual_item(window, f"effectAddFilter_{idx}")
                    if candidate is not None:
                        filter_item = candidate
                        break
                if filter_item is not None:
                    _click_item(window, filter_item)
                    force_frame(window)
                    _wait(140)
            filter_card_ok = any(
                item.get("effectType") == "filter"
                for item in controller.selectedEffects
            )
            filter_panel_ok = (
                filter_item is not None
                and filter_card_ok
                and find_visual_item(window, "effectEnabled_0") is not None
            )
            filter_detail_panel = (
                f"button={add_filter_button is not None} item={filter_item is not None} "
                f"card={filter_card_ok}"
            )
            close_button = find_item(window, "sectionPopupClose_effects")
            if close_button is not None:
                _click_item(window, close_button)
            else:
                _click_item(window, rail_effects)
            _wait(80)
        adv_clear_effects()
        check(
            "typography and filter panel controls are wired",
            typography_panel_ok and filter_panel_ok,
            f"typography={typography_panel_ok} filter={filter_panel_ok} {filter_detail_panel}",
        )
    finally:
        try:
            controller.setTextEditMode(True)
            controller.setSoftKeyboardEnabled(False)
        except Exception:
            pass
        shutil.rmtree(adv_root, ignore_errors=True)

    # 20h. Typing section cards slide in from the column side and retract back.
    controller.setTextEditMode(True)
    controller.selectPage(0)
    controller.selectBlockOnly(0)
    _wait(80)
    animation_was_enabled = ctx.theme.animationEnabled
    ctx.theme.set_animation_enabled(True)
    section_morph_ok = False
    section_detail = "missing-button"
    effects_button = find_item(window, "sectionEffectsButton")
    if effects_button is not None:
        if section_open("effects"):
            existing_close = find_item(window, "sectionPopupClose_effects")
            if existing_close is not None:
                _click_item(window, existing_close)
                _wait(160)
        anchor_scene = item_scene_center(effects_button)
        QTest.mouseClick(
            window,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(round(anchor_scene.x()), round(anchor_scene.y())),
        )
        _wait(35)
        popup_item = find_item(window, "sectionPopup_effects")
        early_appear = float(popup_item.property("appear")) if popup_item is not None else -1.0
        early_center = item_scene_center(popup_item) if popup_item is not None else None
        _wait(320)
        popped_item = find_item(window, "sectionPopup_effects")
        settled_appear = float(popped_item.property("appear")) if popped_item is not None else -1.0
        settled_center = item_scene_center(popped_item) if popped_item is not None else None
        anchor_x = float(anchor_scene.x())
        anchor_y = float(anchor_scene.y())
        early_dist = (
            abs(early_center.x() - anchor_x) + abs(early_center.y() - anchor_y)
            if early_center is not None else -1.0
        )
        settled_dist = (
            abs(settled_center.x() - anchor_x) + abs(settled_center.y() - anchor_y)
            if settled_center is not None else -1.0
        )
        early_scale = float(popup_item.property("scale")) if popup_item is not None else -1.0
        settled_scale = float(popped_item.property("scale")) if popped_item is not None else -1.0
        open_slide_ok = (
            popup_item is not None
            and popped_item is not None
            and 0.0 <= early_appear < 0.98
            and abs(settled_appear - 1.0) < 0.02
            and early_center.x() > settled_center.x() + 4.0
            and abs(early_center.x() - settled_center.x()) < 1400.0
            and abs(early_center.y() - settled_center.y()) < 1.5
            and abs(early_scale - 1.0) < 0.01
            and abs(settled_scale - 1.0) < 0.01
        )
        close_item = find_item(window, "sectionPopupClose_effects")
        closing_appear = -1.0
        closing_dist = -1.0
        closing_x = -1.0
        closing_scale = -1.0
        if close_item is not None:
            close_scene = item_scene_center(close_item)
            QTest.mouseClick(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(close_scene.x()), round(close_scene.y())),
            )
            _wait(60)
            closing_item = find_item(window, "sectionPopup_effects")
            if closing_item is not None:
                closing_appear = float(closing_item.property("appear"))
                closing_center = item_scene_center(closing_item)
                closing_x = float(closing_center.x())
                closing_scale = float(closing_item.property("scale"))
                closing_dist = (
                    abs(closing_center.x() - anchor_x)
                    + abs(closing_center.y() - anchor_y)
                )
            _wait(160)
        gone_after_close = find_item(window, "sectionPopup_effects") is None
        close_slide_ok = (
            close_item is not None
            and closing_appear >= 0.0
            and closing_appear < 0.98
            and closing_x > settled_center.x() + 4.0
            and abs(closing_scale - 1.0) < 0.01
            and gone_after_close
        )
        section_morph_ok = open_slide_ok and close_slide_ok
        section_detail = (
            f"earlyAppear={early_appear:.2f} settled={settled_appear:.2f} "
            f"dx={early_center.x() - settled_center.x():.1f} "
            f"scale={early_scale:.2f}/{settled_scale:.2f} "
            f"closingDx={closing_x - settled_center.x():.1f} "
            f"closingScale={closing_scale:.2f} gone={gone_after_close}"
        )
    ctx.theme.set_animation_enabled(animation_was_enabled)
    check("section cards slide in from the side and retract without scaling", section_morph_ok, section_detail)

    # 20i. Section overlay exit layout, pointer pass-through, animation kill
    # switch and mode-change reset.
    animation_before_overlay = ctx.theme.animationEnabled
    ctx.theme.set_animation_enabled(True)
    overlay_item = find_item(window, "typingSectionOverlay")
    canvas_item = find_item(window, "canvasView")
    section_reflow_ok = False
    section_reflow_detail = "missing-overlay"
    section_last_exit_ok = False
    section_last_exit_detail = "missing-overlay"
    section_pointer_ok = False
    section_pointer_detail = "missing-overlay"
    section_anim_toggle_ok = False
    section_anim_toggle_detail = "missing-overlay"
    section_mode_clear_ok = False
    section_mode_clear_detail = "missing-overlay"

    def _overlay_value(item, name):
        value = item.property(name)
        try:
            return value.toVariant()
        except Exception:
            return value

    def _scene_rect(item):
        width = float(item.property("width"))
        height = float(item.property("height"))
        top_left = item.mapToScene(QPointF(0, 0))
        bottom_right = item.mapToScene(QPointF(width, height))
        return (
            top_left.x(),
            top_left.y(),
            bottom_right.x() - top_left.x(),
            bottom_right.y() - top_left.y(),
        )

    def _raw_click_point(point):
        QTest.mouseClick(
            window,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(round(point.x()), round(point.y())),
        )

    def _overlay_open_keys():
        return list(_overlay_value(overlay_item, "openSections") or [])

    def _overlay_items():
        layout = _overlay_value(overlay_item, "sectionLayout")
        if not isinstance(layout, dict):
            return {}, {}
        return layout, layout.get("items", {})

    def _close_overlay_popup(key):
        button = find_item(window, f"sectionPopupClose_{key}")
        if button is not None:
            _raw_click_point(item_scene_center(button))
            return True
        return False

    try:
        if overlay_item is not None and canvas_item is not None:
            if DEMO_DIR.exists():
                controller.loadProject(str(DEMO_DIR))
                wait_for_image(ctx)
                _wait(80)
            controller.setTextEditMode(True)
            controller.selectPage(0)
            controller.selectBlockOnly(1)
            controller.requestFitToWindow()
            _wait(150)
            force_frame(window)

            effects_trigger = find_item(window, "sectionEffectsButton")
            advanced_trigger = find_item(window, "sectionAdvancedButton")
            if effects_trigger is not None and advanced_trigger is not None:
                _raw_click_point(item_scene_center(effects_trigger))
                _wait(260)
                _raw_click_point(item_scene_center(advanced_trigger))
                _wait(300)
                force_frame(window)
                effects_card = find_item(window, "sectionPopup_effects")
                advanced_card = find_item(window, "sectionPopup_advanced")
                if effects_card is not None and advanced_card is not None:
                    old_effects_rect = _scene_rect(effects_card)
                    old_advanced_rect = _scene_rect(advanced_card)
                    old_layout_y = float(advanced_card.property("layoutY"))
                    old_layout, old_items = _overlay_items()
                    old_advanced_target = old_items.get("advanced") or {}
                    old_width = float(old_layout.get("width", 0.0))

                    # A canvas block under the upper card must be clickable
                    # through the exiting card after the close click. Pan the
                    # page so block 0 sits under the card's left portion.
                    zoom = float(canvas_item.property("zoom"))
                    block0_rect = controller.blockRect(0)
                    if zoom > 0.0 and block0_rect and len(block0_rect) >= 4:
                        canvas_origin = canvas_item.mapToScene(QPointF(0, 0))
                        desired_x = old_effects_rect[0] + min(
                            60.0, old_effects_rect[2] * 0.2
                        )
                        desired_y = old_effects_rect[1] + old_effects_rect[3] * 0.5
                        page_cx = float(block0_rect[0] + block0_rect[2] / 2.0)
                        page_cy = float(block0_rect[1] + block0_rect[3] / 2.0)
                        canvas_item.setProperty(
                            "panX",
                            desired_x - canvas_origin.x() - page_cx * zoom,
                        )
                        canvas_item.setProperty(
                            "panY",
                            desired_y - canvas_origin.y() - page_cy * zoom,
                        )
                        _wait(80)
                        force_frame(window)
                    pan_x = float(canvas_item.property("panX"))
                    pan_y = float(canvas_item.property("panY"))
                    pointer_target = None
                    pointer_target_block = -1
                    selected_before_pointer = controller.selectedBlockId
                    scan_left = int(old_effects_rect[0]) + 12
                    scan_right = int(old_effects_rect[0] + old_effects_rect[2]) - 12
                    remaining_left = int(old_advanced_rect[0]) - 4
                    if remaining_left > scan_left + 8:
                        scan_right = min(scan_right, remaining_left)
                    for sx in range(scan_left, scan_right, 12):
                        for sy in range(
                            int(old_effects_rect[1]) + 10,
                            int(old_effects_rect[1] + old_effects_rect[3]) - 10,
                            6,
                        ):
                            local = canvas_item.mapFromScene(QPointF(sx, sy))
                            page_x = (local.x() - pan_x) / zoom
                            page_y = (local.y() - pan_y) / zoom
                            hit = controller.hitTestBlock(page_x, page_y)
                            if hit >= 0 and hit != selected_before_pointer:
                                pointer_target = QPoint(sx, sy)
                                pointer_target_block = int(hit)
                                break
                        if pointer_target is not None:
                            break

                    close_effects = find_item(window, "sectionPopupClose_effects")
                    if close_effects is not None:
                        _raw_click_point(item_scene_center(close_effects))
                    exit_card = find_item(window, "sectionPopup_effects")
                    exit_rect = (
                        _scene_rect(exit_card) if exit_card is not None else None
                    )
                    new_layout, new_items = _overlay_items()
                    new_advanced_target = new_items.get("advanced") or {}
                    new_width = float(new_layout.get("width", 0.0))
                    exit_stable = (
                        exit_card is not None
                        and not bool(exit_card.property("enabled"))
                        and exit_rect is not None
                        and abs(exit_rect[0] - old_effects_rect[0]) <= 3.0
                        and abs(exit_rect[1] - old_effects_rect[1]) <= 3.0
                        and abs(exit_rect[2] - old_effects_rect[2]) <= 3.0
                        and abs(exit_rect[3] - old_effects_rect[3]) <= 3.0
                    )
                    immediate_layout = (
                        _overlay_open_keys() == ["advanced"]
                        and set(new_items.keys()) == {"advanced"}
                        and abs(
                            float(new_advanced_target.get("y", -1.0))
                            - float(old_advanced_target.get("y", -2.0))
                        ) >= 20.0
                        and new_width < old_width - 50.0
                    )
                    exit_present_for_pointer = exit_card is not None
                    if pointer_target is not None and exit_present_for_pointer:
                        _raw_click_point(pointer_target)
                    _wait(70)
                    advanced_mid = find_item(window, "sectionPopup_advanced")
                    mid_layout_y = (
                        float(advanced_mid.property("layoutY"))
                        if advanced_mid is not None
                        else -1.0
                    )
                    exit_still_present = find_item(window, "sectionPopup_effects") is not None
                    selected_after_pointer = controller.selectedBlockId
                    _wait(240)
                    final_card = find_item(window, "sectionPopup_advanced")
                    final_rect = _scene_rect(final_card) if final_card is not None else None
                    final_layout_y = (
                        float(final_card.property("layoutY"))
                        if final_card is not None
                        else -1.0
                    )
                    _wait(220)
                    stable_card = find_item(window, "sectionPopup_advanced")
                    stable_rect = (
                        _scene_rect(stable_card) if stable_card is not None else None
                    )
                    final_stable = (
                        final_rect is not None
                        and stable_rect is not None
                        and abs(final_rect[0] - stable_rect[0]) <= 0.6
                        and abs(final_rect[1] - stable_rect[1]) <= 0.6
                        and abs(final_rect[2] - stable_rect[2]) <= 0.6
                        and abs(final_rect[3] - stable_rect[3]) <= 0.6
                        and abs(
                            stable_rect[1]
                            - float(new_advanced_target.get("y", -100.0))
                        )
                        <= 1.5
                    )
                    section_reflow_ok = (
                        exit_stable
                        and immediate_layout
                        and exit_still_present
                        and 0.0 <= mid_layout_y < old_layout_y - 10.0
                        and final_stable
                        and find_item(window, "sectionPopup_effects") is None
                    )
                    section_reflow_detail = (
                        f"oldY={old_layout_y:.1f} midY={mid_layout_y:.1f} "
                        f"finalY={final_layout_y:.1f} width={old_width:.0f}->{new_width:.0f} "
                        f"exit={exit_rect} old={old_effects_rect} "
                        f"stable={exit_stable}/{immediate_layout}/{final_stable}"
                    )
                    section_pointer_ok = (
                        pointer_target is not None
                        and exit_present_for_pointer
                        and pointer_target_block >= 0
                        and selected_before_pointer != pointer_target_block
                        and selected_after_pointer == pointer_target_block
                        and controller.selectedBlockCount == 1
                    )
                    section_pointer_detail = (
                        f"target={pointer_target} hit={pointer_target_block} "
                        f"exit={exit_present_for_pointer} rect={old_effects_rect} "
                        f"selected={selected_before_pointer}->{selected_after_pointer} "
                        f"count={controller.selectedBlockCount}"
                    )

                    # Closing the final card must keep its exit card at the
                    # frozen rect while the column collapses.
                    last_card = find_item(window, "sectionPopup_advanced")
                    if last_card is not None:
                        last_rect = _scene_rect(last_card)
                        close_advanced = find_item(
                            window, "sectionPopupClose_advanced"
                        )
                        if close_advanced is not None:
                            _raw_click_point(item_scene_center(close_advanced))
                        last_exit = find_item(window, "sectionPopup_advanced")
                        last_exit_rect = (
                            _scene_rect(last_exit) if last_exit is not None else None
                        )
                        last_layout, last_items = _overlay_items()
                        last_exit_stable = (
                            last_exit is not None
                            and bool(last_exit.property("visible"))
                            and not bool(last_exit.property("enabled"))
                            and last_exit_rect is not None
                            and abs(last_exit_rect[0] - last_rect[0]) <= 3.0
                            and abs(last_exit_rect[1] - last_rect[1]) <= 3.0
                            and abs(last_exit_rect[2] - last_rect[2]) <= 3.0
                            and abs(last_exit_rect[3] - last_rect[3]) <= 3.0
                            and _overlay_open_keys() == []
                            and not last_items
                        )
                        _wait(60)
                        last_mid_visible = (
                            find_item(window, "sectionPopup_advanced") is not None
                        )
                        _wait(180)
                        last_gone = (
                            find_item(window, "sectionPopup_advanced") is None
                        )
                        section_last_exit_ok = (
                            last_exit_stable and last_mid_visible and last_gone
                        )
                        section_last_exit_detail = (
                            f"rect={last_exit_rect} old={last_rect} "
                            f"stable={last_exit_stable} mid={last_mid_visible} "
                            f"gone={last_gone} items={list(last_items.keys())}"
                        )

            # animationEnabled toggle mid open / mid close and direct use.
            ctx.theme.set_animation_enabled(True)
            controller.selectBlockOnly(1)
            _wait(60)
            effects_trigger = find_item(window, "sectionEffectsButton")
            advanced_trigger = find_item(window, "sectionAdvancedButton")
            if effects_trigger is not None and advanced_trigger is not None:
                _raw_click_point(item_scene_center(effects_trigger))
                _raw_click_point(item_scene_center(advanced_trigger))
                _wait(25)
                early_effects = find_item(window, "sectionPopup_effects")
                early_advanced = find_item(window, "sectionPopup_advanced")
                early_appear = (
                    float(early_effects.property("appear"))
                    if early_effects is not None
                    else -1.0,
                    float(early_advanced.property("appear"))
                    if early_advanced is not None
                    else -1.0,
                )
                ctx.theme.set_animation_enabled(False)
                _wait(20)
                settled_effects = find_item(window, "sectionPopup_effects")
                settled_advanced = find_item(window, "sectionPopup_advanced")
                open_settled = (
                    0.0 <= early_appear[0] < 0.98
                    and 0.0 <= early_appear[1] < 0.98
                    and settled_effects is not None
                    and settled_advanced is not None
                    and abs(float(settled_effects.property("appear")) - 1.0) <= 0.02
                    and abs(float(settled_advanced.property("appear")) - 1.0) <= 0.02
                    and _overlay_open_keys() == ["effects", "advanced"]
                )
                _close_overlay_popup("effects")
                _wait(20)
                close_without_animation = (
                    find_item(window, "sectionPopup_effects") is None
                    and _overlay_open_keys() == ["advanced"]
                )
                _close_overlay_popup("advanced")
                _wait(20)
                close_without_animation = (
                    close_without_animation
                    and find_item(window, "sectionPopup_advanced") is None
                    and _overlay_open_keys() == []
                )
                ctx.theme.set_animation_enabled(True)
                _wait(20)
                _raw_click_point(item_scene_center(effects_trigger))
                _wait(240)
                _close_overlay_popup("effects")
                _wait(35)
                closing_mid = find_item(window, "sectionPopup_effects")
                closing_mid_live = (
                    closing_mid is not None
                    and float(closing_mid.property("appear")) < 0.999
                )
                ctx.theme.set_animation_enabled(False)
                _wait(20)
                closing_cleared = (
                    find_item(window, "sectionPopup_effects") is None
                    and _overlay_open_keys() == []
                )
                section_anim_toggle_ok = (
                    open_settled
                    and close_without_animation
                    and closing_mid_live
                    and closing_cleared
                )
                section_anim_toggle_detail = (
                    f"early={early_appear} openSettled={open_settled} "
                    f"directClose={close_without_animation} "
                    f"closingMid={closing_mid_live} cleared={closing_cleared}"
                )

            # Leaving text mode clears active and exiting cards immediately.
            ctx.theme.set_animation_enabled(True)
            _wait(20)
            controller.selectBlockOnly(1)
            _wait(60)
            effects_trigger = find_item(window, "sectionEffectsButton")
            advanced_trigger = find_item(window, "sectionAdvancedButton")
            if effects_trigger is not None and advanced_trigger is not None:
                _raw_click_point(item_scene_center(effects_trigger))
                _wait(240)
                _raw_click_point(item_scene_center(advanced_trigger))
                _wait(240)
                exit_started = _close_overlay_popup("effects")
                controller.setTextEditMode(False)
                _wait(20)
                _, mode_items = _overlay_items()
                mode_immediate = (
                    exit_started
                    and _overlay_open_keys() == []
                    and not mode_items
                    and find_item(window, "sectionPopup_effects") is None
                    and find_item(window, "sectionPopup_advanced") is None
                )
                _wait(220)
                _, after_items = _overlay_items()
                mode_after = (
                    _overlay_open_keys() == []
                    and not after_items
                    and find_item(window, "sectionPopup_effects") is None
                    and find_item(window, "sectionPopup_advanced") is None
                )
                controller.setTextEditMode(True)
                _wait(100)
                _, return_items = _overlay_items()
                mode_returned_empty = (
                    _overlay_open_keys() == []
                    and not return_items
                    and find_item(window, "sectionPopup_effects") is None
                    and find_item(window, "sectionPopup_advanced") is None
                )
                effects_trigger = find_item(window, "sectionEffectsButton")
                reopened = False
                if effects_trigger is not None:
                    _raw_click_point(item_scene_center(effects_trigger))
                    _wait(260)
                    popup_reopened = find_item(window, "sectionPopup_effects")
                    reopened = (
                        popup_reopened is not None
                        and abs(float(popup_reopened.property("appear")) - 1.0)
                        <= 0.02
                        and _overlay_open_keys() == ["effects"]
                    )
                section_mode_clear_ok = (
                    mode_immediate
                    and mode_after
                    and mode_returned_empty
                    and reopened
                )
                section_mode_clear_detail = (
                    f"immediate={mode_immediate} after={mode_after} "
                    f"empty={mode_returned_empty} reopened={reopened} "
                    f"open={_overlay_open_keys()} items={list(return_items.keys())}"
                )
    finally:
        try:
            ctx.theme.set_animation_enabled(False)
            if overlay_item is not None:
                for key in _overlay_open_keys():
                    _close_overlay_popup(key)
                _wait(50)
        except Exception:
            pass
        try:
            ctx.theme.set_animation_enabled(animation_before_overlay)
            controller.setTextEditMode(True)
            controller.selectBlockOnly(0)
            _wait(80)
        except Exception:
            pass

    check(
        "closing section reflows remaining card once with frozen exit rect",
        section_reflow_ok,
        section_reflow_detail,
    )
    check(
        "closing last section keeps exit card visible until animation ends",
        section_last_exit_ok,
        section_last_exit_detail,
    )
    check(
        "exiting section card passes pointer events to underlying canvas",
        section_pointer_ok,
        section_pointer_detail,
    )
    check(
        "animation toggle settles open and closing section cards",
        section_anim_toggle_ok,
        section_anim_toggle_detail,
    )
    check(
        "leaving text mode clears section cards immediately and reopens empty",
        section_mode_clear_ok,
        section_mode_clear_detail,
    )

    # 20j. Narrow-window section cards make the visible left panel yield to
    # zero without changing controller visibility; 1280 keeps both panels.
    animation_before_left_yield = ctx.theme.animationEnabled
    left_yield_window = (
        float(window.property("width")),
        float(window.property("height")),
    )
    left_yield_page_visible = controller.pageListVisible
    left_yield_search_visible = controller.searchPanelVisible
    left_narrow_ok = True
    left_wide_ok = True
    left_resize_ok = True
    left_restore_ok = True
    left_yield_details: list[str] = []
    overlay_item = find_item(window, "typingSectionOverlay")

    def _qml_value(item, name):
        value = item.property(name)
        try:
            return value.toVariant()
        except Exception:
            return value

    def _wait_smoke(predicate, timeout_ms: int = 1600) -> bool:
        deadline = time.monotonic() + timeout_ms / 1000.0
        while time.monotonic() < deadline:
            if predicate():
                return True
            _wait(20)
        return bool(predicate())

    def _rect_of(item):
        if item is None:
            return None
        width = float(item.property("width"))
        height = float(item.property("height"))
        top_left = item.mapToScene(QPointF(0, 0))
        bottom_right = item.mapToScene(QPointF(width, height))
        return (
            top_left.x(),
            top_left.y(),
            bottom_right.x() - top_left.x(),
            bottom_right.y() - top_left.y(),
        )

    def _click_scene_point(point) -> None:
        QTest.mouseClick(
            window,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(round(point.x()), round(point.y())),
        )

    def _card_inside_canvas(card_rect, canvas_rect, right_rect, left_bar_rect) -> bool:
        if not all((card_rect, canvas_rect, right_rect, left_bar_rect)):
            return False
        card_left, card_top, card_w, card_h = card_rect
        canvas_left, canvas_top, canvas_w, canvas_h = canvas_rect
        return (
            canvas_w + 0.5 >= card_w
            and card_left >= canvas_left - 0.5
            and card_top >= canvas_top - 0.5
            and card_left + card_w <= canvas_left + canvas_w + 0.5
            and card_top + card_h <= canvas_top + canvas_h + 0.5
            and card_left + card_w <= right_rect[0] + 0.5
            and card_left >= left_bar_rect[0] + left_bar_rect[2] - 0.5
        )

    def _effect_settled() -> bool:
        card = find_item(window, "sectionPopup_effects")
        if card is None:
            return False
        try:
            return abs(float(card.property("appear")) - 1.0) <= 0.02
        except Exception:
            return False

    try:
        if overlay_item is not None:
            ctx.theme.set_animation_enabled(False)
            controller.setTextEditMode(True)
            controller.selectPage(0)
            controller.selectBlockOnly(1)
            window.setWidth(900)
            window.setHeight(700)
            _wait(120)
            force_frame(window)
            for mode in ("page", "search"):
                panel_name = "leftPanel" if mode == "page" else "searchPanel"
                visible_attr = (
                    "pageListVisible" if mode == "page" else "searchPanelVisible"
                )
                width_prop = (
                    "pageListAnimatedWidth"
                    if mode == "page"
                    else "searchPanelAnimatedWidth"
                )
                full_width = 248.0 if mode == "page" else 300.0

                ctx.theme.set_animation_enabled(False)
                controller.setPageListVisible(False)
                controller.setSearchPanelVisible(False)
                _wait(30)
                if mode == "page":
                    controller.setPageListVisible(True)
                else:
                    controller.setSearchPanelVisible(True)
                force_frame(window)
                _wait(40)
                setup_width = float(window.property(width_prop))
                setup_ok = (
                    abs(setup_width - full_width) <= 0.6
                    and bool(getattr(controller, visible_attr))
                )
                ctx.theme.set_animation_enabled(True)
                _wait(30)

                effects_trigger = find_item(window, "sectionEffectsButton")
                if effects_trigger is None or not setup_ok:
                    left_narrow_ok = False
                    left_wide_ok = False
                    left_resize_ok = False
                    left_restore_ok = False
                    left_yield_details.append(
                        f"{mode}: setup={setup_ok} width={setup_width:.1f} "
                        f"trigger={effects_trigger is not None}"
                    )
                    continue

                _click_scene_point(item_scene_center(effects_trigger))
                _wait(30)
                immediate_width = float(window.property(width_prop))
                immediate_open = bool(_qml_value(overlay_item, "anyPopupOpen"))
                immediate_visible = bool(getattr(controller, visible_attr))
                opened = _wait_smoke(_effect_settled, 1500)
                force_frame(window)
                _wait(50)

                card_rect = _rect_of(find_item(window, "sectionPopup_effects"))
                canvas_rect = _rect_of(find_item(window, "canvasView"))
                right_rect = _rect_of(find_item(window, "rightPanel"))
                left_bar_rect = _rect_of(find_item(window, "leftBar"))
                panel_item = find_item(window, panel_name)
                panel_item_width = (
                    float(panel_item.property("width"))
                    if panel_item is not None
                    else -1.0
                )
                narrow_geom_ok = _card_inside_canvas(
                    card_rect, canvas_rect, right_rect, left_bar_rect
                )
                narrow_ok = (
                    immediate_open
                    and immediate_visible
                    and immediate_width <= 0.5
                    and opened
                    and panel_item_width <= 0.5
                    and abs(float(window.property(width_prop))) <= 0.5
                    and bool(getattr(controller, visible_attr))
                    and narrow_geom_ok
                )

                window.setWidth(1280)
                force_frame(window)
                _wait(60)
                wide_restored = _wait_smoke(
                    lambda wp=width_prop, fw=full_width: (
                        abs(float(window.property(wp)) - fw) <= 0.6
                    ),
                    1800,
                )
                force_frame(window)
                wide_card_rect = _rect_of(
                    find_item(window, "sectionPopup_effects")
                )
                wide_canvas_rect = _rect_of(find_item(window, "canvasView"))
                wide_right_rect = _rect_of(find_item(window, "rightPanel"))
                wide_left_bar_rect = _rect_of(find_item(window, "leftBar"))
                wide_geom_ok = _card_inside_canvas(
                    wide_card_rect,
                    wide_canvas_rect,
                    wide_right_rect,
                    wide_left_bar_rect,
                )
                wide_ok = (
                    wide_restored
                    and wide_geom_ok
                    and bool(getattr(controller, visible_attr))
                    and abs(float(window.property(width_prop)) - full_width) <= 0.6
                )

                window.setWidth(900)
                force_frame(window)
                shrink_width = float(window.property(width_prop))
                _wait(40)
                shrink_width_after = float(window.property(width_prop))
                _wait(80)
                force_frame(window)
                shrunk_card_rect = _rect_of(
                    find_item(window, "sectionPopup_effects")
                )
                shrunk_canvas_rect = _rect_of(find_item(window, "canvasView"))
                shrunk_right_rect = _rect_of(find_item(window, "rightPanel"))
                shrunk_left_bar_rect = _rect_of(find_item(window, "leftBar"))
                shrink_yield_ok = (
                    shrink_width <= 0.5
                    and shrink_width_after <= 0.5
                    and bool(getattr(controller, visible_attr))
                    and _card_inside_canvas(
                        shrunk_card_rect,
                        shrunk_canvas_rect,
                        shrunk_right_rect,
                        shrunk_left_bar_rect,
                    )
                )
                resize_ok = wide_ok and shrink_yield_ok

                close_button = find_item(window, "sectionPopupClose_effects")
                close_clicked = close_button is not None
                exit_hold_ok = False
                exited = False
                restore_animated = False
                restore_full = False
                if close_button is not None:
                    _click_scene_point(item_scene_center(close_button))
                    _wait(30)
                    exit_hold_ok = (
                        bool(_qml_value(overlay_item, "anyPopupOpen"))
                        and float(window.property(width_prop)) <= 0.5
                        and bool(getattr(controller, visible_attr))
                    )
                    exited = _wait_smoke(
                        lambda: not bool(
                            _qml_value(overlay_item, "anyPopupOpen")
                        ),
                        1600,
                    )
                    restore_animated = _wait_smoke(
                        lambda wp=width_prop, fw=full_width: (
                            0.5 < float(window.property(wp)) < fw - 0.5
                        ),
                        900,
                    )
                    restore_full = _wait_smoke(
                        lambda wp=width_prop, fw=full_width: (
                            abs(float(window.property(wp)) - fw) <= 0.6
                        ),
                        1800,
                    )
                restore_ok = (
                    close_clicked
                    and exit_hold_ok
                    and exited
                    and restore_animated
                    and restore_full
                    and bool(getattr(controller, visible_attr))
                )

                left_narrow_ok = left_narrow_ok and narrow_ok
                left_wide_ok = left_wide_ok and wide_ok
                left_resize_ok = left_resize_ok and resize_ok
                left_restore_ok = left_restore_ok and restore_ok
                left_yield_details.append(
                    f"{mode}: setup={setup_ok} immediate={immediate_width:.1f} "
                    f"panelItem={panel_item_width:.1f} y={narrow_geom_ok} "
                    f"card={card_rect} canvas={canvas_rect} "
                    f"wide={wide_restored}/{wide_geom_ok} "
                    f"shrink={shrink_width:.1f}/{shrink_width_after:.1f} "
                    f"exitHold={exit_hold_ok} mid={restore_animated} "
                    f"full={restore_full}"
                )
    finally:
        try:
            ctx.theme.set_animation_enabled(False)
            if overlay_item is not None:
                for key in list(_qml_value(overlay_item, "openSections") or []):
                    button = find_item(window, f"sectionPopupClose_{key}")
                    if button is not None:
                        _click_scene_point(item_scene_center(button))
                _wait(80)
        except Exception:
            pass
        try:
            window.setWidth(left_yield_window[0])
            window.setHeight(left_yield_window[1])
            force_frame(window)
        except Exception:
            pass
        try:
            controller.setPageListVisible(False)
            controller.setSearchPanelVisible(False)
            if left_yield_search_visible:
                controller.setSearchPanelVisible(True)
            if left_yield_page_visible:
                controller.setPageListVisible(True)
        except Exception:
            pass
        try:
            ctx.theme.set_animation_enabled(animation_before_left_yield)
            controller.setTextEditMode(True)
            controller.selectBlockOnly(0)
            _wait(80)
            force_frame(window)
        except Exception:
            pass

    check(
        "narrow section cards yield left page/search panels while controller state stays true",
        left_narrow_ok,
        " | ".join(left_yield_details),
    )
    check(
        "1280 wide section cards keep left panels at full width",
        left_wide_ok,
        " | ".join(left_yield_details),
    )
    check(
        "resizing narrow/wide restores and re-yields left panels around open section cards",
        left_resize_ok,
        " | ".join(left_yield_details),
    )
    check(
        "left panels restore only after section card exit completes with animation",
        left_restore_ok,
        " | ".join(left_yield_details),
    )

    # 21. Dynamic shortcuts + quick-menu runtime + typesetting invalidation.
    from PySide6.QtTest import QTest as _QTest2

    shortcuts = ctx.shortcuts
    quick_menus = ctx.quick_menus
    typesetting = ctx.typesetting
    canvas = find_item(window, "canvasView")
    orig_shortcuts = copy.deepcopy(getattr(pcfg, "shortcuts", {}))
    orig_pie_menus = copy.deepcopy(getattr(pcfg, "pie_menus", []))
    orig_typesetting = {
        attr: getattr(pcfg, attr)
        for attr in (
            "punctuation_position",
            "compact_vertical_punctuation_spacing",
            "halfwidth_jp_corner_brackets",
            "halfwidth_jp_corner_brackets_horizontal",
            "bubble_margin_ratio",
        )
    }
    try:
        controller.cancelPieMenu()
        # Earlier smoke sections may leave a temp project whose directory was
        # removed in cleanup; reload the demo project so page switches during
        # the shortcut checks still resolve valid images.
        if DEMO_DIR.exists():
            controller.loadProject(str(DEMO_DIR))
            wait_for_image(ctx)
            _wait(100)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        window.requestActivate()
        _wait(100)
        if canvas is not None:
            canvas.forceActiveFocus()
        _wait(60)

        # 21a. Settings-controller shortcut edits update the live QML window.
        shortcut_ok = False
        shortcut_detail = "missing-controller"
        if shortcuts is not None:
            page_before = controller.currentPageIndex
            _QTest2.keyClick(window, Qt.Key.Key_D)
            _wait(120)
            page_after_default = controller.currentPageIndex

            shortcuts.clearAction("next_page")
            _wait(80)
            cleared_map = dict(controller.property("shortcutMap") or {})
            _QTest2.keyClick(window, Qt.Key.Key_D)
            _wait(120)
            page_after_clear = controller.currentPageIndex

            shortcuts.startRecording("next_page")
            shortcuts.commitRecording(int(Qt.Key.Key_F6.value), 0)
            _wait(80)
            rebind_map = dict(controller.property("shortcutMap") or {})
            _QTest2.keyClick(window, Qt.Key.Key_F6)
            _wait(120)
            page_after_rebind = controller.currentPageIndex

            shortcuts.resetAction("next_page")
            _wait(80)
            reset_map = dict(controller.property("shortcutMap") or {})
            _QTest2.keyClick(window, Qt.Key.Key_D)
            _wait(120)
            page_after_reset = controller.currentPageIndex

            # Undo: cleared key does nothing; rebinding to Ctrl+Shift+U works.
            if canvas is not None:
                canvas.forceActiveFocus()
            _wait(50)
            controller.selectBlockOnly(0)
            original_text = controller.selectedTranslationText
            controller.setSelectedTranslationText(original_text + " [dyn]")
            _wait(80)
            shortcuts.clearAction("undo")
            _wait(80)
            _QTest2.keyClick(
                window,
                Qt.Key.Key_Z,
                Qt.KeyboardModifier.ControlModifier,
            )
            _wait(120)
            undo_cleared = controller.selectedTranslationText != original_text
            shortcuts.startRecording("undo")
            shortcuts.commitRecording(
                int(Qt.Key.Key_U.value),
                int(
                    (
                        Qt.KeyboardModifier.ControlModifier
                        | Qt.KeyboardModifier.ShiftModifier
                    ).value
                ),
            )
            _wait(80)
            _QTest2.keyClick(
                window,
                Qt.Key.Key_U,
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.ShiftModifier,
            )
            _wait(120)
            undo_rebound = controller.selectedTranslationText == original_text
            shortcuts.resetAction("undo")
            _wait(80)

            shortcut_ok = (
                page_after_default == (page_before + 1) % controller.pageCount
                and list(cleared_map.get("next_page") or []) == []
                and page_after_clear == page_after_default
                and "F6" in list(rebind_map.get("next_page") or [])
                and page_after_rebind == (page_after_default + 1) % controller.pageCount
                and list(reset_map.get("next_page") or []) == ["D"]
                and page_after_reset == (page_after_rebind + 1) % controller.pageCount
                and undo_cleared
                and undo_rebound
            )
            shortcut_detail = (
                f"pages={page_before}/{page_after_default}/{page_after_clear}/"
                f"{page_after_rebind}/{page_after_reset} "
                f"clear={cleared_map.get('next_page')} reset={reset_map.get('next_page')} "
                f"undo={undo_cleared}/{undo_rebound}"
            )
            controller.selectPage(0)
            controller.selectBlockOnly(0)
        check("dynamic shortcuts rebuild and clear/reset from settings", shortcut_ok, shortcut_detail)

        # 21b. Quick-menu runtime: ring/list popup, conflict, click, cancel.
        pie_ok = False
        pie_detail = "missing-controller"
        overlay_anim_ok = False
        overlay_anim_detail = "missing-overlay"
        if canvas is not None and quick_menus is not None:
            overlay = find_item(window, "pieMenuOverlay")
            controller.cancelPieMenu()
            if canvas is not None:
                canvas.forceActiveFocus()
            _wait(40)
            canvas_global = canvas.mapToGlobal(
                QPointF(canvas.width() / 2.0, canvas.height() / 2.0)
            )
            QCursor.setPos(int(round(canvas_global.x())), int(round(canvas_global.y())))
            _wait(120)
            anchor_local = window.mapFromGlobal(QCursor.pos())
            ring_zoom_events: list[int] = []
            controller.zoomInRequested.connect(lambda: ring_zoom_events.append(1))

            def _menu_payload(trigger: str, layout: str, name: str) -> dict:
                slots = [[] for _ in range(8)]
                panels = [[] for _ in range(5)]
                if layout == "list":
                    panels[2] = ["zoom_in"]
                else:
                    slots[0] = ["zoom_in"]
                return {
                    "id": "runtime_test",
                    "name": name,
                    "trigger": trigger,
                    "sectors": 8,
                    "layout": layout,
                    "slots": slots,
                    "direction": "right",
                    "panels": panels,
                }

            # Settings-page edit path: QuickMenusController writes trigger.
            quick_menus.resetDefaults()
            quick_menus.setCurrentIndex(0)
            quick_menus.startTriggerRecording()
            quick_menus.commitTriggerRecording(int(Qt.Key.Key_F10.value), 0)
            _wait(80)
            _QTest2.keyPress(window, Qt.Key.Key_F10)
            _wait(80)
            settings_trigger_holding = controller.pieMenuState == "holding"
            _QTest2.keyRelease(window, Qt.Key.Key_F10)
            _wait(80)
            settings_trigger_pin = controller.pieMenuState == "pin"
            settings_pie_data = dict(controller.property("pieMenuData") or {})
            _QTest2.keyClick(window, Qt.Key.Key_Escape)
            _wait(80)
            settings_trigger_closed = controller.pieMenuState == "hidden"

            # Conflict with main shortcut (T = textEditMode): trigger key opens
            # the menu instead of toggling the mode.
            pcfg.pie_menus = [_menu_payload("T", "ring", "Ring Test")]
            controller.refreshPieMenus()
            mode_before = controller.textEditMode
            _QTest2.keyPress(window, Qt.Key.Key_T)
            _wait(80)
            ring_holding = controller.pieMenuState == "holding"
            ring_mode_kept = controller.textEditMode == mode_before
            _QTest2.keyRelease(window, Qt.Key.Key_T)
            _wait(80)
            ring_pin = controller.pieMenuState == "pin"
            if overlay is not None and ring_pin:
                open_progress = float(overlay.property("openProgress") or 0.0)
                open_scale = float(overlay.property("openScale") or 0.0)
                anim_enabled = overlay.property("animationsEnabled")
                overlay_anim_ok = (
                    bool(overlay.property("visible"))
                    and abs(open_progress - 1.0) < 1e-6
                    and abs(open_scale - 1.0) < 1e-6
                    and anim_enabled is False
                )
                overlay_anim_detail = (
                    f"progress={open_progress:.2f} scale={open_scale:.2f} "
                    f"enabled={anim_enabled}"
                )
            ring_data = dict(controller.property("pieMenuData") or {})
            ring_top_card = (
                (ring_data.get("groups") or [[]])[0][0]
                if (ring_data.get("groups") or [[]])[0]
                else {}
            )
            ring_card_point = QPoint(anchor_local.x(), anchor_local.y() - 142)
            _QTest2.mouseMove(window, ring_card_point)
            _wait(80)
            ring_hover_ok = controller._pie_hover_cmd == "zoom_in"
            zoom_count_before = len(ring_zoom_events)
            _QTest2.mouseClick(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                ring_card_point,
            )
            _wait(140)
            ring_click_ran = (
                len(ring_zoom_events) > zoom_count_before
                and controller.pieMenuState == "hidden"
            )

            # Esc / trigger-again / center click cancel a pinned menu.
            _QTest2.keyPress(window, Qt.Key.Key_T)
            _QTest2.keyRelease(window, Qt.Key.Key_T)
            _wait(80)
            _QTest2.keyClick(window, Qt.Key.Key_Escape)
            _wait(80)
            ring_esc_cancel = controller.pieMenuState == "hidden"
            _QTest2.keyPress(window, Qt.Key.Key_T)
            _QTest2.keyRelease(window, Qt.Key.Key_T)
            _wait(80)
            _QTest2.keyPress(window, Qt.Key.Key_T)
            _wait(60)
            ring_retrigger_cancel = controller.pieMenuState == "hidden"
            _QTest2.keyRelease(window, Qt.Key.Key_T)
            _wait(60)
            _QTest2.keyPress(window, Qt.Key.Key_T)
            _QTest2.keyRelease(window, Qt.Key.Key_T)
            _wait(80)
            _QTest2.mouseClick(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(anchor_local.x() + 4, anchor_local.y() + 4),
            )
            _wait(100)
            ring_center_cancel = controller.pieMenuState == "hidden"

            # Long hold + hovered release commit.
            zoom_count_hold = len(ring_zoom_events)
            _QTest2.keyPress(window, Qt.Key.Key_T)
            _wait(320)
            controller.setPieMenuHover("zoom_in")
            _wait(60)
            _QTest2.keyRelease(window, Qt.Key.Key_T)
            _wait(140)
            ring_hold_commit = (
                len(ring_zoom_events) > zoom_count_hold
                and controller.pieMenuState == "hidden"
            )

            # List layout popup + row click execution.
            QCursor.setPos(int(round(canvas_global.x())), int(round(canvas_global.y())))
            _wait(100)
            anchor_local = window.mapFromGlobal(QCursor.pos())
            pcfg.pie_menus = [_menu_payload("F9", "list", "List Test")]
            controller.refreshPieMenus()
            _QTest2.keyPress(window, Qt.Key.Key_F9)
            _QTest2.keyRelease(window, Qt.Key.Key_F9)
            _wait(80)
            list_pin = (
                controller.pieMenuState == "pin"
                and str((dict(controller.property("pieMenuData") or {})).get("layout")) == "list"
            )
            zoom_count_list = len(ring_zoom_events)
            _QTest2.mouseClick(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(anchor_local.x() + 30, anchor_local.y()),
            )
            _wait(140)
            list_click_ran = (
                len(ring_zoom_events) > zoom_count_list
                and controller.pieMenuState == "hidden"
            )

            # Unsupported command is exposed disabled and click cancels.
            QCursor.setPos(int(round(canvas_global.x())), int(round(canvas_global.y())))
            _wait(100)
            anchor_local = window.mapFromGlobal(QCursor.pos())
            disabled_menu = _menu_payload("F9", "list", "Disabled Test")
            disabled_menu["panels"] = [[], [], ["behavior"], [], []]
            pcfg.pie_menus = [disabled_menu]
            controller.refreshPieMenus()
            _QTest2.keyPress(window, Qt.Key.Key_F9)
            _QTest2.keyRelease(window, Qt.Key.Key_F9)
            _wait(80)
            disabled_data = dict(controller.property("pieMenuData") or {})
            disabled_cmd = ((disabled_data.get("groups") or [[], [], []])[2] or [{}])[0]
            _QTest2.mouseClick(
                window,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(anchor_local.x() + 30, anchor_local.y()),
            )
            _wait(100)
            disabled_click_cancel = (
                disabled_cmd.get("enabled") is False
                and controller.pieMenuState == "hidden"
            )

            # Text input: trigger key still types normally, Tab stays inert.
            trans_editor = find_item(window, "translationTextEditor")
            text_input_ok = True
            if trans_editor is not None:
                _click_item(window, trans_editor)
                _wait(80)
                before_text = controller.selectedTranslationText
                _QTest2.keyClick(window, Qt.Key.Key_T)
                _wait(100)
                text_input_ok = (
                    controller.pieMenuState == "hidden"
                    and controller.selectedTranslationText != before_text
                    and "t" in str(controller.selectedTranslationText)
                )
                controller.undo()
                _wait(60)
                if canvas is not None:
                    canvas.forceActiveFocus()

            pie_ok = (
                settings_trigger_holding
                and settings_trigger_pin
                and settings_trigger_closed
                and not (settings_pie_data.get("layout") == "list")
                and ring_holding
                and ring_mode_kept
                and ring_pin
                and ring_top_card.get("cmdId") == "zoom_in"
                and ring_top_card.get("enabled") is True
                and ring_hover_ok
                and ring_click_ran
                and ring_esc_cancel
                and ring_retrigger_cancel
                and ring_center_cancel
                and ring_hold_commit
                and list_pin
                and list_click_ran
                and disabled_click_cancel
                and text_input_ok
            )
            pie_detail = (
                f"settings={settings_trigger_holding}/{settings_trigger_pin}/"
                f"{settings_trigger_closed} ring={ring_holding}/{ring_pin}/"
                f"mode={ring_mode_kept}/hover={ring_hover_ok}/click={ring_click_ran}/"
                f"hold={ring_hold_commit} "
                f"cancel={ring_esc_cancel}/{ring_retrigger_cancel}/{ring_center_cancel} "
                f"list={list_pin}/{list_click_ran} disabled={disabled_click_cancel} "
                f"text={text_input_ok}"
            )
        check("quick menu runtime opens, executes and cancels", pie_ok, pie_detail)
        check("quick menu pop-in animation gated and settled", overlay_anim_ok, overlay_anim_detail)

        # 21c. Typesetting config signals invalidate block text textures.
        ts_ok = False
        ts_detail = "missing-controller"
        if typesetting is not None:
            rev_before = controller.textRevision
            blocks_events: list[int] = []
            controller.blocksChanged.connect(lambda: blocks_events.append(1))
            typesetting.setPunctuationPosition(1 - int(orig_typesetting["punctuation_position"]))
            typesetting.setCompactPunctuation(
                not bool(orig_typesetting["compact_vertical_punctuation_spacing"])
            )
            typesetting.setHalfwidthCornerBrackets(
                not bool(orig_typesetting["halfwidth_jp_corner_brackets"])
            )
            typesetting.setHalfwidthHorizontal(
                not bool(orig_typesetting["halfwidth_jp_corner_brackets_horizontal"])
            )
            typesetting.setBubbleMargin(
                0.25 if abs(float(orig_typesetting["bubble_margin_ratio"]) - 0.25) > 0.01
                else 0.5
            )
            rev_after = controller.textRevision
            ts_ok = rev_after >= rev_before + 5 and len(blocks_events) >= 5
            ts_detail = f"rev={rev_before}->{rev_after} blocks={len(blocks_events)}"
        check("typesetting render settings invalidate text cache", ts_ok, ts_detail)
    finally:
        try:
            controller.cancelPieMenu()
        except Exception:
            pass
        try:
            pcfg.shortcuts = orig_shortcuts
            pcfg.pie_menus = orig_pie_menus
            for attr, value in orig_typesetting.items():
                setattr(pcfg, attr, value)
            controller.refreshShortcuts()
            controller.refreshPieMenus()
            controller.onTextRenderConfigChanged()
            controller.setTextEditMode(True)
            controller.selectPage(0)
        except Exception:
            pass

    # 22. Block-level actions + remaining quick-menu commands.
    from PySide6.QtGui import QGuiApplication as _QGuiApp2
    from PySide6.QtGui import QImage as _QImagePie

    block_root = Path(
        tempfile.mkdtemp(
            prefix="smoke_block_", dir=str(ROOT / "tmp" / "mainshell_agent")
        )
    )
    orig_block_shortcuts = copy.deepcopy(getattr(pcfg, "shortcuts", {}))

    def _reload_demo_project() -> None:
        controller.loadProject(str(DEMO_DIR))
        wait_for_image(ctx)
        _wait(60)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        _wait(40)

    try:
        controller.cancelPieMenu()

        # 22a. merge_blks / move_* shortcuts (real QML Shortcut bindings).
        block_action_ok = True
        block_action_detail: list[str] = []
        if shortcuts is not None and canvas is not None:
            shortcut_cases = [
                (
                    "merge_blks",
                    "F7",
                    (0, 1),
                    lambda: len(controller.current_blocks()) == 2,
                ),
                (
                    "move_up",
                    "F8",
                    (1,),
                    lambda: [b.bid for b in controller.current_blocks()]
                    == [1, 0, 2],
                ),
                (
                    "move_down",
                    "F9",
                    (0,),
                    lambda: [b.bid for b in controller.current_blocks()]
                    == [1, 0, 2],
                ),
                (
                    "move_top",
                    "F11",
                    (2,),
                    lambda: [b.bid for b in controller.current_blocks()]
                    == [2, 0, 1],
                ),
                (
                    "move_bottom",
                    "F12",
                    (0,),
                    lambda: [b.bid for b in controller.current_blocks()]
                    == [1, 2, 0],
                ),
            ]
            for action_id, key_name, select_ids, expected in shortcut_cases:
                _reload_demo_project()
                for index, bid in enumerate(select_ids):
                    if index == 0:
                        controller.selectBlockOnly(bid)
                    else:
                        controller.clickBlock(bid, True)
                shortcuts.startRecording(action_id)
                shortcuts.commitRecording(
                    int(getattr(Qt.Key, f"Key_{key_name}").value), 0
                )
                _wait(60)
                window.requestActivate()
                _wait(60)
                canvas.forceActiveFocus()
                _wait(50)
                selection_before = set(controller._selected)
                QTest.keyClick(window, getattr(Qt.Key, f"Key_{key_name}"))
                _wait(120)
                acted = bool(expected())
                if action_id != "merge_blks":
                    acted = acted and set(controller._selected) == selection_before
                controller.undo()
                _wait(40)
                undone = (
                    len(controller.current_blocks()) == 3
                    and [b.bid for b in controller.current_blocks()] == [0, 1, 2]
                )
                shortcuts.resetAction(action_id)
                _wait(40)
                block_action_ok = block_action_ok and acted and undone
                block_action_detail.append(f"{action_id}={acted}/{undone}")
        else:
            block_action_ok = False
            block_action_detail.append("missing-shortcuts")
        check(
            "merge/move shortcuts reorder blocks, keep selection and undo",
            block_action_ok,
            " ".join(block_action_detail),
        )

        # 22b. Pie commands: copy / paste / copy_src / paste_src / reset /
        #      squeeze / align / merge plus the enabled matrix.
        _reload_demo_project()
        controller.clearBlockSelection()
        enabled_matrix_ok = (
            not controller._pie_command_enabled("copy")
            and not controller._pie_command_enabled("delete_mask")
            and not controller._pie_command_enabled("reset_angle")
            and not controller._pie_command_enabled("squeeze")
            and not controller._pie_command_enabled("auto_layout")
            and not controller._pie_command_enabled("align_left")
            and not controller._pie_command_enabled("merge")
            and controller._pie_command_enabled("paste")
            and controller._pie_command_enabled("copy_src")
            and controller._pie_command_enabled("paste_src")
            and not controller._pie_command_enabled("align")
            and not controller._pie_command_enabled("behavior")
            and all(
                not controller._pie_command_enabled(cid)
                for cid in (
                    "translate",
                    "ocr",
                    "ocr_translate",
                    "ocr_translate_inpaint",
                    "inpaint",
                    "act_ocr_fix",
                    "act_retranslate",
                )
            )
        )
        controller.selectBlockOnly(0)
        enabled_single_ok = (
            controller._pie_command_enabled("copy")
            and controller._pie_command_enabled("delete_mask")
            and controller._pie_command_enabled("reset_angle")
            and controller._pie_command_enabled("squeeze")
            and controller._pie_command_enabled("auto_layout")
            and not controller._pie_command_enabled("align_left")
            and not controller._pie_command_enabled("merge")
        )
        controller.clickBlock(1, True)
        enabled_multi_ok = (
            controller._pie_command_enabled("align_left")
            and controller._pie_command_enabled("merge")
        )
        controller.selectBlockOnly(0)
        copy_ok = controller._execute_pie_command("copy")
        copied_xy = (
            list(controller._clipboard_blocks[0].xyxy)
            if controller._clipboard_blocks
            else []
        )
        controller.clearBlockSelection()
        controller.setCanvasCursorPos(400, 500)
        paste_blocks_ok = controller._execute_pie_command("paste")
        pasted_block = controller.current_blocks()[-1] if controller.current_blocks() else None
        paste_blocks_check = (
            copy_ok
            and paste_blocks_ok
            and copied_xy == [-245.0, -100.0, 245.0, 100.0]
            and len(controller.current_blocks()) == 4
            and pasted_block is not None
            and pasted_block.bid == 3
            and all(
                abs(pasted_block.xyxy[i] - [155.0, 400.0, 645.0, 600.0][i]) < 1e-6
                for i in range(4)
            )
            and controller.selectedBlockCount == 1
        )
        controller.undo()
        paste_blocks_undo_ok = len(controller.current_blocks()) == 3

        _reload_demo_project()
        controller.selectBlockOnly(0)
        controller.clickBlock(1, True)
        _QGuiApp2.clipboard().setText("P1\nP2")
        paste_text_ok = bool(controller._execute_pie_command("paste"))
        paste_text_values = [
            blk.translation for blk in controller.current_blocks()[:2]
        ]
        controller.undo()
        paste_text_undo_ok = [
            blk.translation for blk in controller.current_blocks()[:2]
        ] == ["你好，\n最近好吗？", "这是测试文本"]

        controller.selectBlockOnly(0)
        controller.clickBlock(1, True)
        copy_src_ok = bool(controller._execute_pie_command("copy_src"))
        copied_src = str(_QGuiApp2.clipboard().text())
        _QGuiApp2.clipboard().setText("SRC A\nSRC B")
        paste_src_ok = bool(controller._execute_pie_command("paste_src"))
        pasted_src = [list(blk.source_lines) for blk in controller.current_blocks()[:2]]
        controller.undo()
        pasted_src_undo_ok = [
            list(blk.source_lines) for blk in controller.current_blocks()[:2]
        ] == [["こんにちは、", "元気ですか？"], ["これはテストです"]]

        _reload_demo_project()
        controller.selectBlockOnly(0)
        controller.current_blocks()[0].angle = 12.5
        reset_angle_ok = (
            bool(controller._execute_pie_command("reset_angle"))
            and controller.current_blocks()[0].angle == 0.0
        )
        controller.undo()
        reset_angle_undo_ok = controller.current_blocks()[0].angle == 12.5

        _reload_demo_project()
        controller.selectBlockOnly(0)
        controller.current_blocks()[0].xyxy = [0.0, 0.0, 900.0, 900.0]
        squeeze_ok = bool(controller._execute_pie_command("squeeze"))
        squeezed = list(controller.current_blocks()[0].xyxy)
        controller.undo()
        squeezed_undo_ok = list(controller.current_blocks()[0].xyxy) == [
            0.0,
            0.0,
            900.0,
            900.0,
        ]

        _reload_demo_project()
        align_ok = True
        align_detail: list[str] = []
        align_checks = {
            "align_left": lambda r: abs(r[0][0] - r[1][0]) < 0.01 and abs(r[1][0] - r[2][0]) < 0.01,
            "align_right": lambda r: abs(r[0][2] - r[1][2]) < 0.01 and abs(r[1][2] - r[2][2]) < 0.01,
            "align_top": lambda r: abs(r[0][1] - r[1][1]) < 0.01 and abs(r[1][1] - r[2][1]) < 0.01,
            "align_bottom": lambda r: abs(r[0][3] - r[1][3]) < 0.01 and abs(r[1][3] - r[2][3]) < 0.01,
            "align_hcenter": lambda r: abs((r[0][0] + r[0][2]) / 2 - (r[1][0] + r[1][2]) / 2) < 0.01
            and abs((r[1][0] + r[1][2]) / 2 - (r[2][0] + r[2][2]) / 2) < 0.01,
            "align_vcenter": lambda r: abs((r[0][1] + r[0][3]) / 2 - (r[1][1] + r[1][3]) / 2) < 0.01
            and abs((r[1][1] + r[1][3]) / 2 - (r[2][1] + r[2][3]) / 2) < 0.01,
        }
        for cmd_id, validator in align_checks.items():
            _reload_demo_project()
            controller.selectAllBlocks()
            before_rects = [list(blk.xyxy) for blk in controller.current_blocks()]
            ran = bool(controller._execute_pie_command(cmd_id))
            after_rects = [list(blk.xyxy) for blk in controller.current_blocks()]
            controller.undo()
            undone = [
                list(blk.xyxy) for blk in controller.current_blocks()
            ] == before_rects
            ok = ran and validator(after_rects) and undone
            align_ok = align_ok and ok
            align_detail.append(f"{cmd_id}={ok}")

        _reload_demo_project()
        controller.selectBlockOnly(0)
        controller.clickBlock(1, True)
        merge_pie_ok = bool(controller._execute_pie_command("merge"))
        merged_blocks = controller.current_blocks()
        merged_pie_check = (
            merge_pie_ok
            and len(merged_blocks) == 2
            and merged_blocks[0].source_lines
            == ["こんにちは、元気ですか？", "これはテストです"]
            and merged_blocks[0].translation == "你好，\n最近好吗？\n这是测试文本"
            and merged_blocks[0].merged
            and controller.selectedBlockCount == 1
        )
        controller.undo()
        merge_pie_undo_ok = len(controller.current_blocks()) == 3

        pie_block_ok = (
            enabled_matrix_ok
            and enabled_single_ok
            and enabled_multi_ok
            and paste_blocks_check
            and paste_blocks_undo_ok
            and paste_text_ok
            and paste_text_values == ["P1", "P2"]
            and paste_text_undo_ok
            and copy_src_ok
            and copied_src == "こんにちは、元気ですか？\nこれはテストです"
            and paste_src_ok
            and pasted_src == [["SRC A"], ["SRC B"]]
            and pasted_src_undo_ok
            and reset_angle_ok
            and reset_angle_undo_ok
            and squeeze_ok
            and squeezed != [0.0, 0.0, 900.0, 900.0]
            and squeezed_undo_ok
            and align_ok
            and merged_pie_check
            and merge_pie_undo_ok
        )
        check(
            "pie block commands copy/paste/src/squeeze/align/merge work and undo",
            pie_block_ok,
            f"enabled={enabled_matrix_ok}/{enabled_single_ok}/{enabled_multi_ok} "
            f"paste={paste_blocks_check}/{paste_blocks_undo_ok} "
            f"text={paste_text_ok}/{paste_text_values}/{paste_text_undo_ok} "
            f"src={copy_src_ok}/{copied_src!r}/{paste_src_ok}/{pasted_src}/{pasted_src_undo_ok} "
            f"angle={reset_angle_ok}/{reset_angle_undo_ok} squeeze={squeeze_ok}/{squeezed}/{squeezed_undo_ok} "
            f"align={'yes' if align_ok else ','.join(align_detail)} "
            f"merge={merged_pie_check}/{merge_pie_undo_ok}",
        )

        # 22b2. Canvas right-click context menu: pcfg order normalization,
        #      behavior toggle and QML menu popup wiring.
        _ctx_order_before = getattr(pcfg, "context_menu_order", None)
        if isinstance(_ctx_order_before, list):
            _ctx_order_before = list(_ctx_order_before)
        _ctx_snap_before = bool(getattr(pcfg, "snap_alignment", True))
        try:
            pcfg.context_menu_order = [
                "merge", "---", "---", "translate", "copy", "act_ocr_fix",
            ]
            order = controller.contextMenuOrder()
            order_ok = (
                bool(order)
                and order[0] == "merge"
                and "copy" in order
                and "translate" in order
                and "auto_layout" in order
                and "act_ocr_fix" not in order
                and order[-1] != "---"
                and not any(
                    order[index] == "---" and order[index - 1] == "---"
                    for index in range(1, len(order))
                )
            )
        finally:
            pcfg.context_menu_order = _ctx_order_before
        controller.selectBlockOnly(0)
        behavior_ran = bool(controller.runContextMenuCommand("behavior"))
        behavior_ok = (
            behavior_ran
            and bool(getattr(pcfg, "snap_alignment", True)) == (not _ctx_snap_before)
        )
        pcfg.snap_alignment = _ctx_snap_before
        canvas_for_menu = find_visual_item(window, "canvasView")
        ctx_menu = find_item(window, "canvasContextMenu")
        menu_open_ok = False
        if canvas_for_menu is not None and ctx_menu is not None:
            menu_point = canvas_for_menu.mapToScene(
                QPointF(canvas_for_menu.width() * 0.5, canvas_for_menu.height() * 0.5)
            )
            QTest.mouseClick(
                window,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(menu_point.x()), round(menu_point.y())),
            )
            _wait(150)
            menu_open_ok = bool(ctx_menu.property("opened")) or bool(
                ctx_menu.property("visible")
            )
            QTest.keyClick(window, Qt.Key.Key_Escape)
            _wait(80)
        check(
            "canvas context menu order, behavior toggle and popup",
            order_ok and behavior_ok and menu_open_ok,
            f"order={order_ok} behavior={behavior_ok} popup={menu_open_ok} "
            f"menu={ctx_menu is not None}",
        )

        # 22c. delete_mask: restore original pixels only inside the selected
        #      block's mask and clear that mask, undoable together.
        import numpy as _dm_np
        from PIL import Image as _DmImage

        dm_proj = block_root / "delete_mask_proj"
        (dm_proj / "inpainted").mkdir(parents=True)
        (dm_proj / "mask").mkdir()
        original_arr = _dm_np.full((60, 80, 3), 240, dtype=_dm_np.uint8)
        _DmImage.fromarray(original_arr).save(dm_proj / "p1.png")
        inpainted_arr = _dm_np.full((60, 80, 3), 200, dtype=_dm_np.uint8)
        inpainted_arr[..., 1] = 10
        inpainted_arr[..., 2] = 10
        _DmImage.fromarray(inpainted_arr).save(dm_proj / "inpainted" / "p1.png")
        mask_arr_dm = _dm_np.zeros((60, 80), dtype=_dm_np.uint8)
        mask_arr_dm[15:25, 15:35] = 255
        mask_arr_dm[45:55, 50:70] = 255
        _DmImage.fromarray(mask_arr_dm, "L").save(dm_proj / "mask" / "p1.png")
        dm_payload = {
            "directory": str(dm_proj),
            "current_img": "p1.png",
            "pages": {
                "p1.png": [
                    {
                        "xyxy": [10, 10, 40, 40],
                        "text": ["x"],
                        "translation": "y",
                        "fontformat": {"vertical": False},
                    }
                ]
            },
        }
        (dm_proj / "imgtrans_delete_mask_proj.json").write_text(
            json.dumps(dm_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        controller.loadProject(str(dm_proj))
        wait_for_image(ctx)
        _wait(80)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        dm_before_mask = (
            controller.maskPixelValue(20, 20),
            controller.maskPixelValue(60, 50),
        )
        dm_ran = bool(controller._execute_pie_command("delete_mask"))
        dm_after_img = _QImagePie(controller._pages[0].base_path)
        dm_inside_px = dm_after_img.pixelColor(20, 20).getRgb()[:3]
        dm_outside_px = dm_after_img.pixelColor(60, 50).getRgb()[:3]
        dm_after_mask = (
            controller.maskPixelValue(20, 20),
            controller.maskPixelValue(60, 50),
        )
        dm_label = (
            controller.historyEntries[-1].get("label")
            if controller.historyEntries
            else ""
        )
        controller.undo()
        dm_undo_img = _QImagePie(controller._pages[0].base_path)
        dm_undo_ok = (
            dm_undo_img.pixelColor(20, 20).getRgb()[:3] == (200, 10, 10)
            and controller.maskPixelValue(20, 20) == 255
            and controller.maskPixelValue(60, 50) == 255
        )
        controller.redo()
        dm_redo_img = _QImagePie(controller._pages[0].base_path)
        dm_redo_ok = (
            dm_redo_img.pixelColor(20, 20).getRgb()[:3] == (240, 240, 240)
            and controller.maskPixelValue(20, 20) == 0
            and controller.maskPixelValue(60, 50) == 255
        )
        check(
            "pie delete_mask restores original pixels and clears mask with undo",
            dm_ran
            and dm_before_mask == (255, 255)
            and dm_inside_px == (240, 240, 240)
            and dm_outside_px == (200, 10, 10)
            and dm_after_mask == (0, 255)
            and dm_label == QCoreApplication.translate("UndoCommand", "Delete mask")
            and dm_undo_ok
            and dm_redo_ok,
            f"ran={dm_ran} before={dm_before_mask} px={dm_inside_px}/{dm_outside_px} "
            f"mask={dm_after_mask} label={dm_label!r} undo={dm_undo_ok} redo={dm_redo_ok}",
        )

        # 22d. auto_layout: centers and fits a bubble block, undo restores.
        _reload_demo_project()
        controller.selectBlockOnly(0)
        auto_blk = controller.current_blocks()[0]
        auto_blk.bubble_shape = {
            "frame": [120, 120, 200, 160],
            "nodes": [
                [0, 0, 0, 0, 0, 0],
                [1, 0, 1, 0, 1, 0],
                [1, 1, 1, 1, 1, 1],
                [0, 1, 0, 1, 0, 1],
            ],
        }
        auto_blk.bubble_layout = True
        auto_blk.alignment = 0
        auto_blk.font_size = 40.0
        auto_blk.translation = (
            "This is a much longer translation that definitely cannot fit "
            "in the small bubble frame at forty pixels."
        )
        auto_ran = bool(controller._execute_pie_command("auto_layout"))
        auto_after = (
            int(auto_blk.alignment),
            float(auto_blk.font_size),
            list(auto_blk.xyxy),
        )
        controller.undo()
        auto_undo = (
            int(auto_blk.alignment),
            float(auto_blk.font_size),
            list(auto_blk.xyxy),
        )
        check(
            "pie auto_layout centers and fits bubble block with undo",
            auto_ran
            and auto_after[0] == 1
            and 9.0 <= auto_after[1] < 40.0
            and all(abs(auto_after[2][i] - [120.0, 120.0, 320.0, 280.0][i]) < 1e-6 for i in range(4))
            and auto_undo[0] == 0
            and abs(auto_undo[1] - 40.0) < 1e-6
            and auto_undo[2] == [120.0, 120.0, 610.0, 320.0],
            f"ran={auto_ran} after={auto_after} undo={auto_undo}",
        )
        # 22e. measured QML auto layout: contour fit, dialogue balancing,
        #      shared bubble groups, one undo command, and skipped blocks.
        from PySide6.QtCore import QRectF as _AutoQRectF
        from ui_qml.block_text_renderer import (
            flow_profile_for_block,
            measure_block_layout,
        )

        auto_proj = block_root / "auto_layout_proj"
        auto_proj.mkdir(parents=True, exist_ok=True)
        from PIL import Image as _AutoImage

        _AutoImage.new("RGB", (900, 900), (250, 250, 250)).save(
            auto_proj / "p1.png"
        )
        auto_nodes = [
            [0, 0, 0, 0, 0, 0],
            [1, 0, 1, 0, 1, 0],
            [1, 1, 1, 1, 1, 1],
            [0, 1, 0, 1, 0, 1],
        ]

        def _raw_auto_block(
            frame,
            text,
            *,
            font_size=18,
            alignment=0,
            det_model="koharu",
            source=None,
            group=None,
            shape=True,
        ):
            x, y, w, h = [float(v) for v in frame]
            raw = {
                "xyxy": [x, y, x + w, y + h],
                "text": ["src"],
                "translation": text,
                "fontformat": {
                    "font_family": "Microsoft YaHei UI",
                    "font_size": font_size,
                    "alignment": alignment,
                    "vertical": False,
                    "line_spacing": 1.2,
                    "letter_spacing": 1.15,
                },
                "det_model": det_model,
                "_detected_font_size": source if source is not None else -1.0,
                "lines": [],
            }
            if shape:
                raw["bubble_shape"] = {
                    "frame": [x, y, w, h],
                    "nodes": auto_nodes,
                }
                raw["bubble_layout"] = True
            if source is not None:
                raw["_source_font_size"] = source
            if group is not None:
                raw["bubble_group"] = group
            return raw

        shared_group = "a" * 32
        auto_blocks_payload = [
            _raw_auto_block(
                (20, 420, 140, 90),
                "这是一段很长的译文，用来验证轮廓流式排版会自动缩小字号以适配气泡边界。",
                font_size=28,
                source=24,
            ),
            _raw_auto_block((20, 20, 120, 80), "AB", source=20),
            _raw_auto_block((160, 20, 120, 80), "AB", source=20),
            _raw_auto_block((300, 20, 120, 80), "AB", source=20),
            _raw_auto_block((20, 120, 460, 280), "Hi", source=40),
            _raw_auto_block((520, 140, 150, 100), "WWWWWW", source=40),
            _raw_auto_block(
                (520, 280, 200, 120), "Alpha", source=20, group=shared_group
            ),
            _raw_auto_block(
                (520, 420, 320, 220), "Beta", source=17, group=shared_group
            ),
            _raw_auto_block(
                (520, 660, 150, 120), "Gamma", source=10, group=shared_group
            ),
            _raw_auto_block((20, 540, 140, 90), "", font_size=22, source=20),
            _raw_auto_block(
                (20, 660, 140, 90),
                "Plain text",
                font_size=22,
                det_model="yolo",
                shape=False,
            ),
            _raw_auto_block(
                (180, 540, 160, 100),
                "Koharu rectangular block with plenty of words",
                font_size=30,
                source=26,
                shape=False,
            ),
        ]
        auto_payload = {
            "directory": str(auto_proj),
            "current_img": "p1.png",
            "pages": {"p1.png": auto_blocks_payload},
        }
        (auto_proj / "imgtrans_auto_layout_proj.json").write_text(
            json.dumps(auto_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        def _reload_auto_project() -> None:
            controller.loadProject(str(auto_proj))
            wait_for_image(ctx)
            _wait(60)
            controller.setTextEditMode(True)
            controller.selectPage(0)
            _wait(30)

        def _select_auto(ids) -> None:
            controller.selectBlockOnly(int(ids[0]))
            for bid in ids[1:]:
                controller.clickBlock(int(bid), True)

        def _auto_state(blks):
            return [
                (
                    int(blk.alignment),
                    round(float(blk.font_size), 3),
                    [round(float(v), 3) for v in blk.xyxy[:4]],
                )
                for blk in blks
            ]

        def _state_close(first, second) -> bool:
            return (
                first[0] == second[0]
                and abs(first[1] - second[1]) <= 0.05
                and all(
                    abs(a - b) <= 0.05 for a, b in zip(first[2], second[2])
                )
            )

        orig_consistent = bool(getattr(pcfg, "consistent_dialogue_size", False))
        orig_let_fntsize = int(getattr(pcfg, "let_fntsize_flag", 0) or 0)
        try:
            # 1) Contour fit stays inside bubble_shape and never exceeds the
            #    fork's source-size prior.
            _reload_auto_project()
            pcfg.consistent_dialogue_size = False
            pcfg.let_fntsize_flag = 0
            controller.selectBlockOnly(0)
            outline_blk = controller._find_block(0)
            outline_before_undo = len(controller._undo_stack)
            outline_ran = bool(controller._execute_pie_command("auto_layout"))
            outline_frame = [20.0, 420.0, 160.0, 510.0]
            outline_measure = measure_block_layout(
                outline_blk,
                _AutoQRectF(0.0, 0.0, 140.0, 90.0),
                outline_blk.font_size,
                flow_profile=flow_profile_for_block(outline_blk),
            )
            outline_ok = (
                outline_ran
                and int(outline_blk.alignment) == 1
                and 9.0 <= float(outline_blk.font_size) <= 24.0 + 1e-6
                and float(outline_blk.font_size) < 24.0
                and all(
                    abs(float(outline_blk.xyxy[i]) - outline_frame[i]) < 1e-6
                    for i in range(4)
                )
                and outline_measure.fits
                and not outline_measure.flow_overflow
                and len(controller._undo_stack) == outline_before_undo + 1
            )
            check(
                "auto_layout fits bubble_shape contour within source cap",
                outline_ok,
                f"ran={outline_ran} size={outline_blk.font_size} "
                f"align={outline_blk.alignment} xyxy={outline_blk.xyxy} "
                f"fits={outline_measure.fits}/{outline_measure.flow_overflow}",
            )

            # 2) Consistent dialogue sizes: roomy independent bubble may exceed
            #    the median, tight bubble stays at the median, Koharu rectangle
            #    still fits in its rect, skipped blocks stay untouched, and one
            #    undo/redo command restores every selected block.
            _reload_auto_project()
            pcfg.consistent_dialogue_size = True
            pcfg.let_fntsize_flag = 0
            balance_ids = [1, 2, 3, 4, 5, 9, 10, 11]
            _select_auto(balance_ids)
            balance_blocks = [controller._find_block(bid) for bid in balance_ids]
            balance_before = _auto_state(balance_blocks)
            balance_undo_before = len(controller._undo_stack)
            balance_ran = bool(controller._execute_pie_command("auto_layout"))
            ordinary_sizes = [
                float(controller._find_block(bid).font_size)
                for bid in (1, 2, 3)
            ]
            roomy_blk = controller._find_block(4)
            tight_blk = controller._find_block(5)
            rect_blk = controller._find_block(11)
            skipped_untouched = (
                _auto_state([controller._find_block(9)])
                == balance_before[5:6]
                and _auto_state([controller._find_block(10)])
                == balance_before[6:7]
            )
            rect_measure = measure_block_layout(
                rect_blk,
                _AutoQRectF(0.0, 0.0, 160.0, 100.0),
                rect_blk.font_size,
                flow_profile=None,
            )
            balance_after = _auto_state(balance_blocks)
            balance_ok = (
                balance_ran
                and len(controller._undo_stack) == balance_undo_before + 1
                and abs(ordinary_sizes[0] - 20.0) <= 0.2
                and all(abs(size - ordinary_sizes[0]) <= 0.2 for size in ordinary_sizes)
                and float(roomy_blk.font_size) > ordinary_sizes[0] + 1.0
                and float(roomy_blk.font_size) <= 40.0 + 1e-6
                and abs(float(tight_blk.font_size) - ordinary_sizes[0]) <= 0.6
                and skipped_untouched
                and int(rect_blk.alignment) == 1
                and 9.0 <= float(rect_blk.font_size) <= 26.0 + 1e-6
                and rect_measure.fits
                and all(
                    abs(float(rect_blk.xyxy[i]) - balance_before[7][2][i]) < 1e-6
                    for i in range(4)
                )
            )
            check(
                "auto_layout balances independent dialogue sizes and keeps tight median",
                balance_ok,
                f"ordinary={ordinary_sizes} roomy={roomy_blk.font_size} "
                f"tight={tight_blk.font_size} skipped={skipped_untouched} "
                f"rect={rect_blk.font_size}/{rect_measure.fits}",
            )
            controller.undo()
            undo_state = _auto_state(balance_blocks)
            controller.redo()
            redo_state = _auto_state(balance_blocks)
            undo_ok = (
                all(
                    _state_close(row_a, row_b)
                    for row_a, row_b in zip(undo_state, balance_before)
                )
                and all(
                    _state_close(row_a, row_b)
                    for row_a, row_b in zip(redo_state, balance_after)
                )
                and _auto_state([controller._find_block(bid) for bid in (9, 10)])
                == balance_before[5:7]
            )
            check(
                "auto_layout multi-block undo/redo restores sizes alignment and geometry",
                undo_ok,
                f"undo={undo_state[:5]} redo={redo_state[:5]}",
            )

            # 3) Shared bubble_group: alike members share one size; a much
            #    smaller source member keeps its smaller relative size.
            _reload_auto_project()
            pcfg.consistent_dialogue_size = True
            pcfg.let_fntsize_flag = 0
            _select_auto([6, 7, 8])
            shared_ran = bool(controller._execute_pie_command("auto_layout"))
            shared_a = controller._find_block(6)
            shared_b = controller._find_block(7)
            shared_c = controller._find_block(8)
            shared_ok = (
                shared_ran
                and abs(float(shared_a.font_size) - float(shared_b.font_size)) <= 0.2
                and float(shared_a.font_size) <= 17.0 + 0.2
                and float(shared_c.font_size) <= 10.0 + 0.2
                and float(shared_c.font_size) < float(shared_a.font_size) - 0.5
            )
            check(
                "auto_layout shared bubble_group keeps relative sizes",
                shared_ok,
                f"a={shared_a.font_size} b={shared_b.font_size} "
                f"c={shared_c.font_size}",
            )

            # 4) With consistency off each block fits independently; with the
            #    global-size flag on auto layout centers and frames without
            #    rewriting the font size.
            _reload_auto_project()
            pcfg.consistent_dialogue_size = False
            pcfg.let_fntsize_flag = 0
            _select_auto([1, 2, 3, 4])
            independent_ran = bool(controller._execute_pie_command("auto_layout"))
            ind_roomy = float(controller._find_block(4).font_size)
            ind_ordinary = float(controller._find_block(1).font_size)
            independent_ok = (
                independent_ran
                and abs(ind_ordinary - 20.0) <= 0.2
                and abs(ind_roomy - 40.0) <= 0.6
            )
            _reload_auto_project()
            pcfg.let_fntsize_flag = 1
            controller.selectBlockOnly(0)
            global_blk = controller._find_block(0)
            global_blk.font_size = 28.0
            global_blk.alignment = 0
            global_ran = bool(controller._execute_pie_command("auto_layout"))
            global_ok = (
                global_ran
                and int(global_blk.alignment) == 1
                and abs(float(global_blk.font_size) - 28.0) < 1e-6
                and all(
                    abs(float(global_blk.xyxy[i]) - [20.0, 420.0, 160.0, 510.0][i])
                    < 1e-6
                    for i in range(4)
                )
            )
            check(
                "auto_layout respects consistency off and global font size flag",
                independent_ok and global_ok,
                f"independent={ind_ordinary}/{ind_roomy} "
                f"global={global_ran}/{global_blk.alignment}/{global_blk.font_size}",
            )
        finally:
            pcfg.consistent_dialogue_size = orig_consistent
            pcfg.let_fntsize_flag = orig_let_fntsize
            _reload_auto_project()
    finally:
        try:
            controller.cancelPieMenu()
        except Exception:
            pass
        try:
            pcfg.shortcuts = orig_block_shortcuts
            controller.refreshShortcuts()
            controller.setTextEditMode(True)
            controller.selectPage(0)
        except Exception:
            pass
        shutil.rmtree(block_root, ignore_errors=True)

    if ctx.warnings:
        check("no QML warnings", False, "; ".join(ctx.warnings))
    else:
        check("no QML warnings", True)

    print("\n".join(results))
    failed = [name for name, ok in checks if not ok]
    if failed:
        print(f"FAILED: {len(failed)} checks: {failed}", file=sys.stderr)
        return 1
    print(f"smoke: {len(checks)} checks passed")
    return 0


def main(argv: list[str] | None = None) -> int:
    if os.name == "nt" and os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    argv_list = list(sys.argv[1:] if argv is None else argv)
    args = _parse_args(argv_list)
    interactive = not args.smoke and not args.screenshot_dir
    if not interactive:
        # Sessions without a presenting display never emit frameSwapped, and the
        # vsync-driven animation driver then leaves every Behavior mid-flight.
        os.environ.setdefault("QSG_NO_VSYNC", "1")
    persist = interactive and not args.no_persist
    if persist:
        from utils.config import load_config

        load_config()
    ctx = create_main_window_context(argv_list, persist=persist)
    if args.screenshot_dir:
        try:
            take_screenshots(ctx, Path(args.screenshot_dir))
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 1
        ctx.window.close()
        _wait(50)
        return 0
    if args.smoke:
        try:
            code = run_smoke(ctx)
        except Exception as exc:
            import traceback

            traceback.print_exc()
            code = 1
        ctx.window.close()
        _wait(50)
        return code
    if ctx.warnings:
        print("\n".join(ctx.warnings), file=sys.stderr)
    return ctx.app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
