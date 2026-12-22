"""QML (PySide6) side of the legacy-vs-QML screen parity capture.

Run through ``scripts/ui_parity.py`` (or directly with the QML venv):

    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe \
        -m ui_qml.parity_capture --out tmp/ui_parity/qml \
        --project tmp/ui_parity/fixture --scenes main.text_edit

Each scene writes ``<out>/<scene>.json`` holding the window screenshot name,
logical size, device pixel ratio and a flattened inventory of QML object
texts/tooltips/shortcuts/geometry for diffing against the legacy side.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import QEventLoop, QObject, QPointF, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Never read or write the developer's real config/config.json.
from scripts.test_config_sandbox import install_config_sandbox  # noqa: E402

_SANDBOX = install_config_sandbox()

from .main_window_demo import create_main_window_context  # noqa: E402

TEXT_PROPS = (
    "text",
    "label",
    "displayText",
    "caption",
    "title",
    "placeholderText",
    "tip",
    "tooltip",
    "accessibleName",
    "fieldValue",
)
FLAG_PROPS = ("visible", "enabled", "checked", "checkable")


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _reset_modes(ctx) -> None:
    c = ctx.controller
    c.setSoftKeyboardEnabled(False)
    c.setSearchPanelVisible(False)
    c.setPaintMode(False)
    c.setTextEditMode(False)
    try:
        c.setStatus("")
    except Exception:
        pass
    _wait(80)


def _setup_text_edit(ctx) -> None:
    _reset_modes(ctx)
    c = ctx.controller
    c.setPageListVisible(True)
    c.setPaintMode(False)
    c.setTextEditMode(True)
    c.selectPage(0)
    blocks = c.current_blocks()
    if blocks:
        c.selectBlockOnly(blocks[0].bid)
    c.setOriginalCompare(0)
    c.requestFitToWindow()
    _wait(500)


def _setup_no_selection(ctx) -> None:
    _setup_text_edit(ctx)
    ctx.controller.clearBlockSelection()
    _wait(250)


def _setup_multi_select(ctx) -> None:
    _setup_text_edit(ctx)
    c = ctx.controller
    blocks = c.current_blocks()
    if len(blocks) >= 2:
        c.clearBlockSelection()
        c.clickBlock(blocks[0].bid, False)
        c.clickBlock(blocks[1].bid, True)
    _wait(250)


def _setup_paint(ctx) -> None:
    _reset_modes(ctx)
    c = ctx.controller
    c.setPageListVisible(True)
    c.setTextEditMode(False)
    c.setPaintMode(True)
    c.selectPage(0)
    c.requestFitToWindow()
    _wait(500)


def _setup_search(ctx) -> None:
    _reset_modes(ctx)
    c = ctx.controller
    c.setPageListVisible(False)
    c.setSearchPanelVisible(True)
    c.selectPage(0)
    c.requestFitToWindow()
    _wait(500)


def _setup_paint_tool(ctx, tool: str) -> None:
    _setup_paint(ctx)
    ctx.controller.setDrawingTool(tool)
    _wait(350)


SETTINGS_SIZE = (1000, 700)
RUN_PIPELINE_SIZE = (480, 580)
ABOUT_SIZE = (520, 320)
NORMALIZE_BREAKS_SIZE = (460, 540)
WHOLE_BOOK_ALIGN_SIZE = (500, 540)
PATH_REORDER_SIZE = (720, 640)
PAIR_NO_TEXT_SIZE = (640, 520)
WORKBENCH_SIZE = (680, 580)
COLOR_PALETTE_SIZE = (680, 580)
TRANSLATION_PREP_SIZE = (680, 580)
FONT_STYLE_SIZE = (900, 640)

SETTINGS_PAGE_KEYS = {
    "settings.interface": "interface",
    "settings.project": "project",
    "settings.typesetting": "typesetting",
    "settings.models": "models",
    "settings.pipeline": "pipeline",
    "settings.llm_profile": "llm_profile",
    "settings.app": "config_mgmt",
    "settings.workbench": "workbench_temp",
    "settings.shortcuts": "shortcuts",
    "settings.quick_menus": "quick_menus",
}

SKIP_SCENES: dict[str, str] = {}


def _wait_child_window(ctx, object_name: str, *, timeout_ms: int = 3000):
    """Wait for a lazily loaded child window and return it."""
    deadline = timeout_ms
    while deadline > 0:
        child = ctx.find_child_window(object_name)
        if child is not None:
            return child
        _wait(50)
        deadline -= 50
    raise RuntimeError(
        f"child window {object_name!r} did not load; warnings: {ctx.warnings}"
    )


def _size_child_window(window, size: tuple[int, int]):
    window.setWidth(size[0])
    window.setHeight(size[1])
    window.show()
    window.requestUpdate()
    _wait(450)
    return window


def _reset_scroll_top(window) -> None:
    try:
        scroll = window.findChild(QObject, "pageScroll")
    except Exception:
        scroll = None
    if scroll is None:
        return
    targets = [scroll]
    try:
        content = scroll.property("contentItem")
        if content is not None:
            targets.insert(0, content)
    except Exception:
        pass
    for target in targets:
        try:
            target.setProperty("contentY", 0)
        except Exception:
            pass


def _setup_settings_page(ctx, page_key: str):
    ctx.controller.setConfigPanelOpen(True)
    child = _wait_child_window(ctx, "settingsWindow")
    try:
        child.setProperty("currentPage", page_key)
    except Exception:
        pass
    _reset_scroll_top(child)
    child = _size_child_window(child, SETTINGS_SIZE)
    _reset_scroll_top(child)
    _wait(180)
    return child


def _setup_run_pipeline_main(ctx):
    ctx.controller.triggerAction("run")
    child = _wait_child_window(ctx, "runPipelineWindow")
    controller = ctx.run_pipeline
    if controller is not None:
        try:
            controller.setTaskMode("recognize")
            controller.setScope("all")
        except Exception:
            pass
    return _size_child_window(child, RUN_PIPELINE_SIZE)


def _setup_about(ctx):
    ctx.controller.triggerAction("about")
    child = _wait_child_window(ctx, "aboutWindow")
    return _size_child_window(child, ABOUT_SIZE)


def _setup_dialog(ctx, action_id: str, object_name: str, size: tuple[int, int]):
    ctx.controller.triggerAction(action_id)
    child = _wait_child_window(ctx, object_name)
    return _size_child_window(child, size)


SCENES = {
    "main.text_edit": _setup_text_edit,
    "main.no_selection": _setup_no_selection,
    "main.multi_select": _setup_multi_select,
    "main.paint": _setup_paint,
    "main.paint.inpaint": lambda ctx: _setup_paint_tool(ctx, "inpaint"),
    "main.paint.rect": lambda ctx: _setup_paint_tool(ctx, "rect"),
    "main.paint.ai": lambda ctx: _setup_paint_tool(ctx, "ai"),
    "main.search": _setup_search,
    "menus.all": _setup_text_edit,
    "run_pipeline.main": _setup_run_pipeline_main,
    "dialogs.about": _setup_about,
    "dialogs.normalize_breaks": lambda ctx: _setup_dialog(
        ctx, "normalize_breaks", "normalizeBreaksWindow", NORMALIZE_BREAKS_SIZE
    ),
    "dialogs.whole_book_align": lambda ctx: _setup_dialog(
        ctx, "whole_book_align", "wholeBookAlignWindow", WHOLE_BOOK_ALIGN_SIZE
    ),
    "dialogs.path_reorder": lambda ctx: _setup_dialog(
        ctx, "path_reorder", "pathReorderWindow", PATH_REORDER_SIZE
    ),
    "dialogs.pair_no_text": lambda ctx: _setup_dialog(
        ctx, "pair_no_text", "pairNoTextWindow", PAIR_NO_TEXT_SIZE
    ),
    "dialogs.workbench_merge": lambda ctx: _setup_dialog(
        ctx, "workbench_merge", "workbenchMergeWindow", WORKBENCH_SIZE
    ),
    "dialogs.workbench_simple_inpaint": lambda ctx: _setup_dialog(
        ctx, "workbench_simple_inpaint", "workbenchSimpleInpaintWindow", WORKBENCH_SIZE
    ),
    "dialogs.color_palette": lambda ctx: _setup_dialog(
        ctx, "workbench_fg_palette", "colorPaletteWindow", COLOR_PALETTE_SIZE
    ),
    "dialogs.translation_prep": lambda ctx: _setup_dialog(
        ctx, "workbench_translation_prep", "translationPrepWindow", TRANSLATION_PREP_SIZE
    ),
    "dialogs.font_style_manager": lambda ctx: _setup_dialog(
        ctx, "font_style_manager", "fontStyleManagerWindow", FONT_STYLE_SIZE
    ),
}
for _scene, _page_key in SETTINGS_PAGE_KEYS.items():
    SCENES[_scene] = lambda ctx, key=_page_key: _setup_settings_page(ctx, key)


def _string_value(obj: QObject, name: str) -> str:
    try:
        value = obj.property(name)
    except Exception:
        return ""
    if value is None or isinstance(value, (bool, int, float)):
        return ""
    if isinstance(value, str):
        return value.strip()
    return ""


def _is_effectively_visible(obj: QObject, include_closed_menus: bool = False) -> bool:
    """Walk visual and QObject parent chains for hidden/closed ancestors."""
    try:
        cls = obj.metaObject().className()
    except Exception:
        cls = type(obj).__name__
    if any(token in cls for token in ("ToolTip", "Options", "Attached")):
        return False
    if include_closed_menus and ("Menu" in cls or "Popup" in cls):
        return True
    seen: set[int] = set()
    stack: list[QObject] = [obj]
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        try:
            current_cls = current.metaObject().className()
        except Exception:
            current_cls = type(current).__name__
        if include_closed_menus and ("Menu" in current_cls or "Popup" in current_cls):
            continue
        if "Shortcut" not in current_cls:
            try:
                if current.property("visible") is False:
                    return False
            except Exception:
                pass
            try:
                if ("Menu" in current_cls or "Popup" in current_cls) and current.property("opened") is False:
                    return False
            except Exception:
                pass
        if isinstance(current, QQuickItem):
            try:
                parent_item = current.parentItem()
            except Exception:
                parent_item = None
            if parent_item is not None:
                stack.append(parent_item)
        try:
            parent_obj = current.parent()
        except Exception:
            parent_obj = None
        if parent_obj is not None:
            stack.append(parent_obj)
    return True


def _collect_inventory(window, include_closed_menus: bool = False) -> list[dict]:
    from shiboken6 import getCppPointer

    entries: list[dict] = []
    seen: set[tuple[int, ...]] = set()
    kept: list[QObject] = []
    candidates: list[QObject] = [window]
    try:
        candidates.extend(window.findChildren(QObject))
    except Exception:
        pass
    try:
        content = window.contentItem()
    except Exception:
        content = None
    if content is not None:
        # ListView delegates are visual children only; findChildren(QObject)
        # cannot see them, so splice the visual tree in as well.
        queue: list[QObject] = [content]
        while queue:
            item = queue.pop(0)
            candidates.append(item)
            if isinstance(item, QQuickItem):
                try:
                    queue.extend(item.childItems())
                except Exception:
                    pass
    for obj in candidates:
        try:
            key = getCppPointer(obj)
        except Exception:
            key = (id(obj),)
        if key in seen:
            continue
        seen.add(key)
        if not _is_effectively_visible(obj, include_closed_menus=include_closed_menus):
            continue
        try:
            cls = obj.metaObject().className()
        except Exception:
            cls = type(obj).__name__
        if isinstance(obj, QQuickItem) and not (
            include_closed_menus and ("Menu" in cls or "Popup" in cls)
        ):
            try:
                if not obj.isVisible():
                    continue
            except Exception:
                pass
        kept.append(obj)
        record: dict = {"class": cls}
        if "Shortcut" in cls:
            record["kind"] = "shortcut"
        elif "Menu" in cls:
            record["kind"] = "menu"
        else:
            record["kind"] = "item"
        try:
            name = obj.objectName()
        except Exception:
            name = ""
        if name:
            record["objectName"] = name
        content_editor = any(
            token in cls
            for token in ("TextArea", "TextEdit", "TextField", "TextInput")
        )
        for prop in TEXT_PROPS:
            if content_editor and prop in ("text", "displayText"):
                continue
            value = _string_value(obj, prop)
            if value:
                record[prop] = value
        for prop in FLAG_PROPS:
            try:
                value = obj.property(prop)
            except Exception:
                continue
            if isinstance(value, (bool, int)):
                record[prop] = bool(value)
        if isinstance(obj, QQuickItem):
            try:
                width = float(obj.width())
                height = float(obj.height())
                if width > 0 and height > 0:
                    origin = obj.mapToScene(QPointF(0.0, 0.0))
                    record["geometry"] = [
                        round(origin.x(), 2),
                        round(origin.y(), 2),
                        round(width, 2),
                        round(height, 2),
                    ]
            except Exception:
                pass
        if "Shortcut" in cls:
            def _sequence_text(value) -> str:
                text = value.toString() if hasattr(value, "toString") else str(value or "")
                text = text.strip()
                if text.lower() in ("none", "null", "undefined"):
                    return ""
                return text

            sequences: list[str] = []
            try:
                sequence = obj.property("sequence")
                text = _sequence_text(sequence)
                if text:
                    sequences.append(text)
            except Exception:
                pass
            try:
                many = obj.property("sequences") or []
                for item in many:
                    text = _sequence_text(item)
                    if text and text not in sequences:
                        sequences.append(text)
            except Exception:
                pass
            if sequences:
                record["sequences"] = sequences
                record["sequence"] = sequences[0]
            enabled = obj.property("enabled")
            if isinstance(enabled, bool):
                record["enabled"] = enabled
        has_meaning = any(
            key in record
            for key in (
                "objectName", "text", "label", "caption", "title", "tip",
                "tooltip", "placeholderText", "accessibleName", "displayText",
                "sequence",
            )
        )
        if has_meaning:
            entries.append(record)
    return entries


def _click_center(window, item) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    point = item.mapToScene(QPointF(item.width() / 2.0, item.height() / 2.0))
    QTest.mouseClick(
        window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(int(point.x()), int(point.y())),
    )


def _collect_menu_union(window) -> list[dict]:
    """Open every top-level and nested ShellMenu by clicking the real menu
    buttons (and programmatic submenu open) and merge the visible inventory so
    lazily-created MenuItem delegates are captured."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    merged: dict[str, dict] = {}

    def add(records: list[dict]) -> None:
        for rec in records:
            key = json.dumps(rec, ensure_ascii=False, sort_keys=True)
            merged[key] = rec

    add(_collect_inventory(window))
    buttons = ["leftOpenButton", "titleEditButton", "titleViewButton",
               "titleToolsButton", "titleHelpButton"]
    for button_name in buttons:
        button = window.findChild(QObject, button_name)
        if button is None:
            continue
        try:
            _click_center(window, button)
            _wait(90)
            add(_collect_inventory(window))
            add(_collect_inventory(window, include_closed_menus=True))
            # Nested submenu delegates are created on first submenu open.
            menus: list[QObject] = []
            for obj in window.findChildren(QObject):
                try:
                    cls = obj.metaObject().className()
                except Exception:
                    cls = type(obj).__name__
                if "ShellMenu" in cls and obj not in menus:
                    menus.append(obj)
            for menu in menus:
                try:
                    if menu.property("opened"):
                        continue
                    menu.open()
                    _wait(40)
                    add(_collect_inventory(window))
                    menu.close()
                    _wait(10)
                except Exception:
                    pass
            QTest.keyClick(window, Qt.Key.Key_Escape)
            _wait(60)
        except Exception:
            try:
                QTest.keyClick(window, Qt.Key.Key_Escape)
                _wait(30)
            except Exception:
                pass
    return list(merged.values())


def _write_skip(out: Path, scene: str, reason: str) -> None:
    (out / f"{scene}.skip.json").write_text(
        json.dumps(
            {"scene": scene, "skipped": True, "reason": str(reason)},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--scenes", default=",".join(SCENES))
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=820)
    parser.add_argument("--dark", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    if args.list:
        print(
            "\n".join(
                list(SCENES) + [s for s in SKIP_SCENES if s not in SCENES]
            )
        )
        return 0

    requested = [s.strip() for s in args.scenes.split(",") if s.strip()]
    unknown = [
        s for s in requested if s not in SCENES and s not in SKIP_SCENES
    ]
    if unknown:
        raise SystemExit(f"unknown scenes: {', '.join(unknown)}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # Mirror the legacy capture's deterministic config state so settings pages
    # and dialogs do not diverge because of harness defaults.  Never saved.
    from utils.config import pcfg

    pcfg.open_recent_on_startup = False
    pcfg.check_update_on_startup = False
    pcfg.display_lang = "zh_CN"
    pcfg.darkmode = bool(args.dark)
    pcfg.light_theme = "antheia-light"
    pcfg.dark_theme = "antheia-dark"
    pcfg.animation_fps = -1
    try:
        # Keep the Models settings page independent of this host's model cache.
        from . import settings_models as settings_models_mod
        from .parity_fixture import fake_model_packages

        settings_models_mod._collect_packages = fake_model_packages
    except Exception as exc:  # pragma: no cover - diagnostic only
        print(f"qml fake model list skipped: {exc}", flush=True)

    ctx = create_main_window_context(
        ["--lang", "zh_CN"],
        persist=False,
        data_dir=args.project,
        theme_name="antheia",
        dark=args.dark,
        show=True,
    )
    window = ctx.window
    if window is None:
        raise RuntimeError("no QML main window")
    window.setWidth(args.width)
    window.setHeight(args.height)
    ctx.theme.set_animation_enabled(False)
    _wait(300)

    for scene in requested:
        if scene in SKIP_SCENES:
            _write_skip(out, scene, SKIP_SCENES[scene])
            print(f"skipped qml {scene}: {SKIP_SCENES[scene]}", flush=True)
            continue
        target = window
        try:
            target = SCENES[scene](ctx) or window
            target.requestUpdate()
            _wait(180)
            image = target.grabWindow()
            if image.isNull():
                raise RuntimeError("grabWindow returned null")
            shot_name = f"{scene}.png"
            image.save(str(out / shot_name))
            canvas = target.findChild(QObject, "canvasView")
            canvas_state = {}
            if canvas is not None:
                for prop in ("zoom", "panX", "panY", "width", "height"):
                    try:
                        canvas_state[prop] = float(canvas.property(prop))
                    except Exception:
                        pass
            payload = {
                "scene": scene,
                "shot": shot_name,
                "target": target.objectName(),
                "size": [int(round(target.width())), int(round(target.height()))],
                "pixelSize": [image.width(), image.height()],
                "dpr": round(float(target.devicePixelRatio()), 4),
                "warnings": list(ctx.warnings),
                "canvas": canvas_state,
                "inventory": (
                    _collect_menu_union(target)
                    if scene == "menus.all"
                    else _collect_inventory(target)
                ),
            }
            (out / f"{scene}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(f"captured qml {scene} -> {out / shot_name}")
        except Exception as exc:
            reason = f"capture failed: {type(exc).__name__}: {exc}"
            _write_skip(out, scene, reason)
            print(f"skipped qml {scene}: {reason}", flush=True)
        finally:
            if target is not window:
                try:
                    target.hide()
                    if scene.startswith("settings."):
                        ctx.controller.setConfigPanelOpen(False)
                    _wait(120)
                except Exception:
                    pass
    window.close()
    _wait(120)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
