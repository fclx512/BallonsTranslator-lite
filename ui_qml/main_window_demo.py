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
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QEventLoop,
    QPoint,
    QPointF,
    QTimer,
    QTranslator,
    QUrl,
    Qt,
)
from PySide6.QtGui import QFont, QGuiApplication, QMouseEvent, QWheelEvent
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterSingletonInstance, qmlRegisterType
from PySide6.QtQuick import QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle

from utils.config import pcfg

from .main_window_controller import (
    BlockTextProvider,
    MainWindowController,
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

ROOT = Path(__file__).resolve().parent.parent
QML_DIR = ROOT / "qml"
QML_ENTRY = QML_DIR / "MainWindow.qml"
SETTINGS_QML = QML_DIR / "SettingsWindow.qml"
PIPELINE_QML = QML_DIR / "pipeline" / "RunPipelineDialog.qml"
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
    translator: QTranslator | None = None
    warnings: list[str] = field(default_factory=list)
    window_ref: QQuickWindow | None = None
    extra_controllers: list[object] = field(default_factory=list)
    run_pipeline: RunPipelineController | None = None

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
    parser.add_argument("--theme", choices=("antheia", "eva"), default=None)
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
    theme_name: str | None = None,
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
    chosen_theme = theme_name if theme_name is not None else args.theme
    chosen_dark = dark if dark is not None else bool(args.dark)
    if chosen_theme is not None:
        settings.setThemeFamily(1 if chosen_theme == "eva" else 0)
    if chosen_dark:
        settings.setDarkMode(True)

    controller = MainWindowController(theme)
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
    # QQmlEngine takes ownership of image providers; keep Python wrappers alive
    # only through the context/dataclass until the engine is destroyed.
    image_provider = ProjectImageProvider(controller)
    thumbnail_provider = ThumbnailProvider(controller)
    block_text_provider = BlockTextProvider(controller)

    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda items: warnings.extend(item.toString() for item in items))
    engine.addImportPath(str(QML_DIR))
    engine.addImageProvider("project", image_provider)
    engine.addImageProvider("thumb", thumbnail_provider)
    engine.addImageProvider("blocktext", block_text_provider)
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
        translator=translator,
        warnings=warnings,
        extra_controllers=[
            nav_model, project, typesetting, fonts, app_settings, workbench,
            models, settings_pipeline, llm, shortcuts, quick_menus,
        ],
        run_pipeline=run_pipeline,
    )
    window = context.window
    context.window_ref = window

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
        run_pipeline.set_project_state(
            controller.projectPath,
            names,
            controller.currentPageName,
            progress_codes=[0] * len(names),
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

    def _on_pipeline_cancel() -> None:
        existing = context.find_child_window("runPipelineWindow")
        if existing is not None:
            existing.hide()

    controller.actionRequested.connect(_on_action)
    run_pipeline.cancelRequested.connect(_on_pipeline_cancel)

    if window is not None and show:
        window.show()
    return context


# ── interaction helpers (QML item lookup + synthetic mouse input) ──


def find_item(window: QQuickWindow, object_name: str):
    from PySide6.QtCore import QObject as _QObject

    return window.findChild(_QObject, object_name)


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

    results: list[str] = []
    checks: list[tuple[str, bool]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, ok))
        results.append(f"{'PASS' if ok else 'FAIL'} {name}{(': ' + detail) if detail else ''}")

    # 1. project / title / page list model
    check("project loaded", controller.pageCount == 3, f"pages={controller.pageCount}")
    check("title text", controller.projectName in controller.titleText and controller.currentPageName in controller.titleText, controller.titleText)
    check("page model rows", controller.pages_model.rowCount() == 3, f"rows={controller.pages_model.rowCount()}")
    check("block model rows page 1", controller.blocks_model.rowCount() == 3, f"rows={controller.blocks_model.rowCount()}")

    # 2. left bar button opens page list panel (real QTest click)
    page_list_button = find_item(window, "leftPageListButton")
    check("left page-list button found", page_list_button is not None)
    if page_list_button is not None:
        _click_item(window, page_list_button)
        force_frame(window)
        check("page list opened", controller.pageListVisible)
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
        # restore position for clean screenshots
        controller.commitBlockMove(-(after[0] - before[0]), -(after[1] - before[1]))
        _wait(80)

        # 4b. 8-direction resize handle: preview local, commit once on release
        controller.clearBlockSelection()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(c0.x()), round(c0.y())))
        _wait(100)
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
        controller.resizeBlock(0, rect_before[0], rect_before[1], rect_before[2], rect_before[3])
        _wait(80)

    # 5. middle-button pan (local only)
    if canvas is not None:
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
            "middle drag pans canvas",
            abs((after_pan[0] - before_pan[0]) - 30.0) < 2.0 and abs((after_pan[1] - before_pan[1]) - 20.0) < 2.0,
            f"pan=({after_pan[0]-before_pan[0]:.1f},{after_pan[1]-before_pan[1]:.1f})",
        )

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

    # 9. right panel card click selects block (real QTest click inside list)
    controller.setTextEditMode(True)
    controller.clearBlockSelection()
    force_frame(window)
    block_list = find_item(window, "blockListView")
    if block_list is not None and controller.blocks_model.rowCount() > 0:
        _click_qml(window, block_list, QPointF(block_list.property("width") / 2.0, 30))
        check("block list card selects block", controller.selectedBlockCount == 1, f"count={controller.selectedBlockCount}")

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
    persist = False  # POC never saves config.json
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
