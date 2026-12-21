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

from .main_window_demo import create_main_window_context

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
}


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
            sequences: list[str] = []
            try:
                sequence = obj.property("sequence")
                text = sequence.toString() if hasattr(sequence, "toString") else str(sequence or "")
                if text:
                    sequences.append(text)
            except Exception:
                pass
            try:
                many = obj.property("sequences") or []
                for item in many:
                    text = item.toString() if hasattr(item, "toString") else str(item or "")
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
        print("\n".join(SCENES))
        return 0

    requested = [s.strip() for s in args.scenes.split(",") if s.strip()]
    unknown = [s for s in requested if s not in SCENES]
    if unknown:
        raise SystemExit(f"unknown scenes: {', '.join(unknown)}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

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
        SCENES[scene](ctx)
        window.requestUpdate()
        _wait(180)
        image = window.grabWindow()
        if image.isNull():
            raise RuntimeError(f"{scene}: grabWindow returned null")
        shot_name = f"{scene}.png"
        image.save(str(out / shot_name))
        canvas = window.findChild(QObject, "canvasView")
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
            "size": [args.width, args.height],
            "pixelSize": [image.width(), image.height()],
            "dpr": round(float(window.devicePixelRatio()), 4),
            "warnings": list(ctx.warnings),
            "canvas": canvas_state,
            "inventory": (
                _collect_menu_union(window)
                if scene == "menus.all"
                else _collect_inventory(window)
            ),
        }
        (out / f"{scene}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"captured qml {scene} -> {out / shot_name}")
    window.close()
    _wait(120)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
