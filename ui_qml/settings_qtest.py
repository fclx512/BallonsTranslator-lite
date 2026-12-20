"""QTest-driven interaction checks for the QML settings window.

Exercises real UI clicks / typing through QQuickWindow -> controller -> pcfg
and back into QML, to catch broken bindings that a Python-only smoke misses.

    QT_QPA_PLATFORM=windows python -m ui_qml.settings_qtest
"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QEventLoop, QObject, QPoint, QPointF, QTimer, Qt
from PySide6.QtTest import QTest

from .app import create_qml_app


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _point(item) -> QPoint:
    center = QPointF(item.width() / 2.0, item.height() / 2.0)
    scene = item.mapToScene(center)
    return QPoint(int(round(scene.x())), int(round(scene.y())))


def _click(window, item, button=Qt.MouseButton.LeftButton, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
    QTest.mouseClick(window, button, modifiers, _point(item))
    _wait(120)


def _type_text(window, text: str) -> None:
    key_map = {
        "0": Qt.Key.Key_0, "1": Qt.Key.Key_1, "2": Qt.Key.Key_2,
        "3": Qt.Key.Key_3, "4": Qt.Key.Key_4, "5": Qt.Key.Key_5,
        "6": Qt.Key.Key_6, "7": Qt.Key.Key_7, "8": Qt.Key.Key_8,
        "9": Qt.Key.Key_9,
    }
    for ch in text:
        QTest.keyClick(window, key_map.get(ch, Qt.Key.Key_unknown))


def _settle_layout(window) -> None:
    # Qt Quick Layouts polish deferred items on the next frame; force a render
    # pass so scene coordinates used by QTest are up to date.
    window.grabWindow()
    _wait(80)


def _ensure_visible(window, item) -> None:
    """Scroll the nearest Flickable ancestor so item's center is on screen."""
    parent = item.parentItem()
    while parent is not None:
        if (
            parent.property("contentY") is not None
            and parent.property("contentHeight") is not None
            and parent.height() > 0
        ):
            center = item.mapToItem(
                parent, QPointF(item.width() / 2.0, item.height() / 2.0)
            )
            if center.y() < 0 or center.y() > parent.height():
                content_h = float(parent.property("contentHeight"))
                max_y = max(0.0, content_h - float(parent.height()))
                target = float(parent.property("contentY")) + center.y() - float(parent.height()) / 2.0
                parent.setProperty("contentY", max(0.0, min(max_y, target)))
                _wait(160)
                _settle_layout(window)
            return
        parent = parent.parentItem()


def _find_item(window, object_name: str):
    stack = [window.contentItem()]
    while stack:
        item = stack.pop()
        try:
            if item.objectName() == object_name and item.isVisible():
                return item
            stack.extend(item.childItems())
        except Exception:
            continue
    return None


def _find_visible_text(window, needle: str):
    stack = list(window.contentItem().childItems())
    while stack:
        item = stack.pop()
        try:
            if item.isVisible() and item.width() > 0 and item.height() > 0:
                if item.property("text") is not None and needle in str(item.property("text")):
                    return item
                stack.extend(item.childItems())
        except Exception:
            continue
    return None


def main() -> int:
    if "QT_QPA_PLATFORM" not in os.environ:
        os.environ["QT_QPA_PLATFORM"] = "windows"
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

    from utils.config import pcfg

    ctx = create_qml_app(["--lang", "zh_CN"], persist=False)
    window = ctx.window
    if window is None:
        print("no QML window root object", file=sys.stderr)
        return 1
    window.show()
    _wait(300)

    # Render deterministically without animations.
    old_anim = ctx.controller.animationMode
    ctx.controller.setAnimationMode(3)
    _wait(100)
    results: list[str] = []

    # ── 1. Project checkbox: click -> pcfg -> controller write -> QML ──
    window.setProperty("currentPage", "project")
    _wait(150)
    _settle_layout(window)
    startup_check = _find_item(window, "openStartupCheck")
    if startup_check is None:
        print("openStartupCheck not found", file=sys.stderr)
        return 1
    old_startup = bool(pcfg.open_recent_on_startup)
    _click(window, startup_check)
    if bool(pcfg.open_recent_on_startup) == old_startup:
        print("checkbox click did not update pcfg", file=sys.stderr)
        return 1
    if bool(startup_check.property("checked")) == old_startup:
        print("checkbox visual state did not toggle", file=sys.stderr)
        return 1
    ctx.project.setOpenRecentOnStartup(old_startup)
    _wait(120)
    if bool(startup_check.property("checked")) != old_startup:
        print("checkbox did not follow controller after user click (binding broken)", file=sys.stderr)
        return 1
    results.append("project checkbox: UI -> pcfg -> UI OK")

    # ── 2. Typesetting numeric text input: type -> pcfg -> UI ──
    window.setProperty("currentPage", "typesetting")
    _wait(150)
    _settle_layout(window)
    max_font = _find_item(window, "maxFontSizeField")
    if max_font is None:
        print("maxFontSizeField not found", file=sys.stderr)
        return 1
    old_max = int(pcfg.max_font_size)
    max_font.forceActiveFocus()
    _wait(60)
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    _type_text(window, "300")
    QTest.keyClick(window, Qt.Key.Key_Return)
    _wait(150)
    if int(pcfg.max_font_size) != 300:
        print(f"max font size edit did not update pcfg: {pcfg.max_font_size}", file=sys.stderr)
        return 1
    ctx.typesetting.setMaxFontSize(old_max)
    _wait(120)
    if str(max_font.property("text")) != str(old_max):
        print(f"max font field did not follow controller: {max_font.property('text')} != {old_max}", file=sys.stderr)
        return 1
    results.append("typesetting text field: type -> pcfg -> UI OK")

    # ── 3. Interface combo: open popup, pick EVA -> pcfg -> UI ──
    window.setProperty("currentPage", "interface")
    _wait(150)
    _settle_layout(window)
    theme_combo = _find_item(window, "themeCombo")
    if theme_combo is None:
        print("themeCombo not found", file=sys.stderr)
        return 1
    old_family = ctx.controller.themeFamily
    target_family = 1 if old_family == 0 else 0
    target_label = "EVA" if target_family == 1 else "Antheia"
    _click(window, theme_combo)
    item = _find_visible_text(window, target_label)
    if item is None:
        print(f"popup item containing {target_label!r} not found", file=sys.stderr)
        return 1
    _click(window, item)
    _wait(150)
    if ctx.controller.themeFamily != target_family:
        print(f"theme combo selection did not update pcfg: {ctx.controller.themeFamily}", file=sys.stderr)
        return 1
    ctx.controller.setThemeFamily(old_family)
    _wait(150)
    if int(theme_combo.property("currentIndex")) != old_family:
        print(f"theme combo did not follow controller: {theme_combo.property('currentIndex')} != {old_family}", file=sys.stderr)
        return 1
    results.append("interface combo: popup click -> pcfg -> UI OK")

    # ── 4. Workbench number field with suffix ──
    window.setProperty("currentPage", "workbench_temp")
    _wait(150)
    _settle_layout(window)
    threshold = _find_item(window, "mergeOversizeField")
    if threshold is None:
        print("mergeOversizeField not found", file=sys.stderr)
        return 1
    old_ratio = float(pcfg.workbench_merge_oversize_ratio)
    threshold.forceActiveFocus()
    _wait(60)
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    _type_text(window, "70")
    QTest.keyClick(window, Qt.Key.Key_Return)
    _wait(150)
    if abs(float(pcfg.workbench_merge_oversize_ratio) - 0.70) > 1e-6:
        print(f"threshold edit did not update pcfg: {pcfg.workbench_merge_oversize_ratio}", file=sys.stderr)
        return 1
    ctx.workbench.setMergeOversizePercent(int(round(old_ratio * 100)))
    _wait(120)
    if str(threshold.property("text")) != f"{int(round(old_ratio * 100))}%":
        print(f"threshold field did not follow controller: {threshold.property('text')}", file=sys.stderr)
        return 1
    results.append("workbench number field: type -> pcfg -> UI OK")

    # ── 5. Shortcuts row buttons: Del -> pcfg -> Rst -> pcfg ──
    window.setProperty("currentPage", "shortcuts")
    _wait(150)
    _settle_layout(window)
    clear_btn = _find_item(window, "shortcutClearButton_prev_page")
    if clear_btn is None or _find_item(window, "shortcutResetButton_prev_page") is None:
        print("shortcut row buttons not found", file=sys.stderr)
        return 1
    _click(window, clear_btn)
    if pcfg.shortcuts.get("prev_page") != []:
        print(f"shortcut clear did not write pcfg: {pcfg.shortcuts.get('prev_page')}", file=sys.stderr)
        return 1
    _settle_layout(window)
    reset_btn = _find_item(window, "shortcutResetButton_prev_page")
    if reset_btn is None:
        print("shortcut reset button not found after clear", file=sys.stderr)
        return 1
    _click(window, reset_btn)
    if "A" not in ctx.shortcuts._get_keys("prev_page"):
        print("shortcut reset did not restore default", file=sys.stderr)
        return 1
    results.append("shortcuts row: Del/Rst click -> pcfg -> UI OK")

    # ── 6. Quick Menus palette click adds command to selected slot ──
    window.setProperty("currentPage", "quick_menus")
    _wait(150)
    _settle_layout(window)
    palette = _find_item(window, "quickPaletteCard_ocr_translate")
    if palette is None:
        print("quick palette card not found", file=sys.stderr)
        return 1
    before = list(pcfg.pie_menus[0]["slots"][0]) if pcfg.pie_menus else []
    if "ocr_translate" in before:
        print("test precondition failed: ocr_translate already in slot 0", file=sys.stderr)
        return 1
    _ensure_visible(window, palette)
    palette = _find_item(window, "quickPaletteCard_ocr_translate")
    if palette is None:
        print("quick palette card not found after scrolling", file=sys.stderr)
        return 1
    _click(window, palette)
    after = list(pcfg.pie_menus[0]["slots"][0])
    if "ocr_translate" not in after:
        print(f"palette click did not add command: {after}", file=sys.stderr)
        return 1
    results.append("quick menus palette: click -> pcfg OK")

    ctx.controller.setAnimationMode(old_anim)
    if ctx.warnings:
        print("QML warnings:\n" + "\n".join(ctx.warnings), file=sys.stderr)
        return 1
    print("\n".join(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
