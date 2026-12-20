"""Standalone PySide6/QML demo and verification entry for RunPipelineDialog.qml.

Examples::

    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe -u -m ui_qml.run_pipeline_demo --lang zh_CN
    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe -u -m ui_qml.run_pipeline_demo --lang zh_CN --screenshot tmp/runpipeline_agent
    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe -u -m ui_qml.run_pipeline_demo --lang zh_CN --smoke

The demo never runs the real pipeline.  ``--screenshot`` renders representative
states, ``--smoke`` drives the QML window/controller interactions with QTest
(with ``persist=False`` and pcfg restoration).
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QPoint, QPointF, Qt, QTimer, QTranslator, QUrl
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterSingletonInstance
from PySide6.QtQuick import QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle

from utils.config import RunStatus, pcfg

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
    controller = RunPipelineController(
        persist=persist,
        page_names=page_names,
        current_page=page_names[0] if page_names else "",
        progress_codes=progress_codes,
        project_directory="demo_project",
        supported_src_list=DEFAULT_SOURCE_LANGUAGES,
        supported_tgt_list=DEFAULT_TARGET_LANGUAGES,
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
    signals = {"start": 0, "cancel": 0, "stage": [], "module": [], "source": [], "target": [], "materials": 0}
    controller.startRequested.connect(lambda: signals.__setitem__("start", signals["start"] + 1))
    controller.cancelRequested.connect(lambda: signals.__setitem__("cancel", signals["cancel"] + 1))
    controller.stageToggled.connect(lambda stage, checked: signals["stage"].append((stage, checked)))
    controller.moduleSelected.connect(lambda module_type, name: signals["module"].append((module_type, name)))
    controller.translateSourceChanged.connect(lambda value: signals["source"].append(value))
    controller.translateTargetChanged.connect(lambda value: signals["target"].append(value))
    controller.materialsRequested.connect(lambda: signals.__setitem__("materials", signals["materials"] + 1))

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
        assert str(_find(window, "statusText").property("text")).startswith(_tr("RunPipelineDialog", "Run"))
        assert bool(pcfg.module.render_after_pipeline) is False
        assert bool(pcfg.module.enable_translate) is True
        assert bool(pcfg.module.enable_detect) is False
        assert bool(pcfg.module.enable_ocr) is False
        assert bool(pcfg.module.enable_inpaint) is False

        stages_after_translate = {
            key: bool(getattr(pcfg.module, key))
            for key in ("enable_detect", "enable_ocr", "enable_translate", "enable_inpaint")
        }
        controller.setTaskIndex(3)
        _wait(100)
        controller.setRenderAfterPipeline(True)
        _click(window, "startButton")
        assert signals["start"] == 2
        for key, value in stages_after_translate.items():
            assert bool(getattr(pcfg.module, key)) is value  # render-only leaves pcfg untouched
        assert bool(pcfg.module.render_after_pipeline) is False

        _click(window, "closeButton")
        assert signals["cancel"] == 1
        assert controller.property("lastAction") == "cancel"
        assert str(_find(window, "statusText").property("text")) == _tr("PipelineRunDialog", "Close")
        passed.append("start/cancel controller boundary + pcfg commit semantics")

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


def main(argv: list[str] | None = None) -> int:
    if os.name == "nt" and os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    args = _parse_args(argv)
    if args.smoke:
        return run_smoke(args)
    if args.screenshot is not None:
        return run_screenshots(args)
    ctx = create_demo_context(argv)
    window = ctx.window
    if window is not None:
        window.show()
    if ctx.warnings:
        print("\n".join(ctx.warnings), file=sys.stderr)
    return ctx.app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
