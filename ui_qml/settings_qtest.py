"""QTest-driven interaction checks for the QML settings window.

Exercises real UI clicks / typing through QQuickWindow -> controller -> pcfg
and back into QML, to catch broken bindings that a Python-only smoke misses.

    QT_QPA_PLATFORM=windows python -m ui_qml.settings_qtest
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import os.path as osp
import sys
import tempfile
import time
import types
from pathlib import Path

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QEventLoop,
    QObject,
    QPoint,
    QPointF,
    QTimer,
    Qt,
)
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest

from .app import create_qml_app
from .smoke import _local_http


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _wait_until(predicate, timeout_ms: int = 5000) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        _wait(20)
    QCoreApplication.processEvents()
    return bool(predicate())


def _point(item) -> QPoint:
    center = QPointF(item.width() / 2.0, item.height() / 2.0)
    scene = item.mapToScene(center)
    return QPoint(int(round(scene.x())), int(round(scene.y())))


def _click(window, item, button=Qt.MouseButton.LeftButton, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
    QTest.mouseClick(window, button, modifiers, _point(item))
    _wait(120)


def _drag_item(window, source, target, steps: int = 12) -> None:
    start = _point(source)
    end = _point(target)

    def send_move(pos: QPoint) -> None:
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(pos),
            QPointF(pos),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QCoreApplication.sendEvent(window, event)

    QTest.mousePress(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start
    )
    _wait(50)
    for step in range(1, steps + 1):
        point = start + (end - start) * step / steps
        send_move(point)
        _wait(30)
    QTest.mouseRelease(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end
    )
    _wait(180)


def _type_text(window, text: str) -> None:
    key_map = {
        "0": Qt.Key.Key_0, "1": Qt.Key.Key_1, "2": Qt.Key.Key_2,
        "3": Qt.Key.Key_3, "4": Qt.Key.Key_4, "5": Qt.Key.Key_5,
        "6": Qt.Key.Key_6, "7": Qt.Key.Key_7, "8": Qt.Key.Key_8,
        "9": Qt.Key.Key_9, ".": Qt.Key.Key_Period,
    }
    for ch in text:
        QTest.keyClick(window, key_map.get(ch, Qt.Key.Key_unknown))


def _settle_layout(window) -> None:
    # Qt Quick Layouts polish deferred items on the next frame; force a render
    # pass so scene coordinates used by QTest are up to date.
    window.grabWindow()
    _wait(80)


def _ensure_visible(window, item) -> None:
    """Scroll every Flickable ancestor so item's center is on screen."""
    ancestors = []
    parent = item.parentItem()
    while parent is not None:
        if (
            parent.property("contentY") is not None
            and parent.property("contentHeight") is not None
            and parent.height() > 0
        ):
            ancestors.append(parent)
        parent = parent.parentItem()
    # Inner lists first, then outer page ScrollView: scrolling the inner one
    # changes the item's position relative to the outer flickable.
    for flickable in ancestors:
        center = item.mapToItem(
            flickable, QPointF(item.width() / 2.0, item.height() / 2.0)
        )
        if center.y() < 0 or center.y() > flickable.height():
            content_h = float(flickable.property("contentHeight"))
            max_y = max(0.0, content_h - float(flickable.height()))
            target = (
                float(flickable.property("contentY"))
                + center.y()
                - float(flickable.height()) / 2.0
            )
            flickable.setProperty("contentY", max(0.0, min(max_y, target)))
            _wait(160)
            _settle_layout(window)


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

    # ── 3. Interface combo: open popup, pick 60 FPS -> pcfg -> UI ──
    window.setProperty("currentPage", "interface")
    _wait(150)
    _settle_layout(window)
    anim_combo = _find_item(window, "animationCombo")
    if anim_combo is None:
        print("animationCombo not found", file=sys.stderr)
        return 1
    old_mode = ctx.controller.animationMode
    target_mode = 2 if old_mode == 1 else 1
    target_label = "60 FPS" if target_mode == 1 else "30 FPS"
    target_fps = 60 if target_mode == 1 else 30
    _click(window, anim_combo)
    item = _find_visible_text(window, target_label)
    if item is None:
        print(f"popup item containing {target_label!r} not found", file=sys.stderr)
        return 1
    _click(window, item)
    _wait(150)
    if int(pcfg.animation_fps) != target_fps:
        print(f"animation combo selection did not update pcfg: {pcfg.animation_fps}", file=sys.stderr)
        return 1
    ctx.controller.setAnimationMode(old_mode)
    _wait(150)
    if int(anim_combo.property("currentIndex")) != old_mode:
        print(f"animation combo did not follow controller: {anim_combo.property('currentIndex')} != {old_mode}", file=sys.stderr)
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

    # ── 6b. Quick Menus drag a palette card onto a ring/list slot ──
    import ui_qml.settings_quickmenus as sq

    quick_menus = ctx.quick_menus
    old_pie_menus = copy.deepcopy(pcfg.pie_menus)
    try:
        quick_menus.setCurrentIndex(0)
        quick_menus.setStyleIndex(0)
        quick_menus.setDirectionIndex(1)
        _wait(120)
        _settle_layout(window)
        ring_palette = _find_item(window, "quickPaletteCard_delete_mask")
        if ring_palette is None:
            print("quick drag palette card not found", file=sys.stderr)
            return 1
        _ensure_visible(window, ring_palette)
        ring_palette = _find_item(window, "quickPaletteCard_delete_mask")
        ring_target = _find_item(window, "quickRingSlot_4")
        if ring_palette is None or ring_target is None:
            print("quick drag ring source/target not visible", file=sys.stderr)
            return 1
        old_trigger = pcfg.pie_menus[0].get("trigger")
        _drag_item(window, ring_palette, ring_target)
        menu = pcfg.pie_menus[0]
        page_item = _find_item(window, "quickMenusPage")
        ring_drag_ok = (
            "delete_mask" in menu.get("slots", [[]])[4]
            and menu.get("direction") == "left"
            and menu.get("layout") == "ring"
            and menu.get("trigger") == old_trigger
            and page_item is not None
            and int(page_item.property("selectedSlot")) == 4
            and any(
                row["cmdId"] == "delete_mask"
                for row in quick_menus._slot_model._rows[4]["commands"]
            )
        )
        if not ring_drag_ok:
            print(
                f"quick ring drag failed: {menu.get('slots')} "
                f"selected={page_item.property('selectedSlot') if page_item else None}",
                file=sys.stderr,
            )
            return 1
        reloaded_menus = sq.QuickMenusController(persist=False)
        if "delete_mask" not in reloaded_menus._menus[0]["slots"][4]:
            print("quick ring drag did not persist to pcfg", file=sys.stderr)
            return 1

        quick_menus.setStyleIndex(1)
        quick_menus.setDirectionIndex(1)
        _wait(120)
        _settle_layout(window)
        list_palette = _find_item(window, "quickPaletteCard_translate")
        if list_palette is None:
            print("quick list drag palette card not found", file=sys.stderr)
            return 1
        _ensure_visible(window, list_palette)
        list_palette = _find_item(window, "quickPaletteCard_translate")
        list_target = _find_item(window, "quickListSlot_3")
        if list_palette is None or list_target is None:
            print("quick drag list source/target not visible", file=sys.stderr)
            return 1
        _drag_item(window, list_palette, list_target)
        menu = pcfg.pie_menus[0]
        list_drag_ok = (
            "translate" in menu.get("panels", [[]])[3]
            and menu.get("direction") == "left"
            and menu.get("layout") == "list"
            and menu.get("trigger") == old_trigger
            and any(
                row["cmdId"] == "translate"
                for row in quick_menus._slot_model._rows[3]["commands"]
            )
        )
        if not list_drag_ok:
            print(
                f"quick list drag failed: {menu.get('panels')}",
                file=sys.stderr,
            )
            return 1

        quick_menus.setStyleIndex(0)
        quick_menus.setDirectionIndex(1)
        _wait(120)
        _settle_layout(window)
        toggle_palette = _find_item(window, "quickToggleCard_tag_badge")
        if toggle_palette is None:
            print("quick toggle drag palette card not found", file=sys.stderr)
            return 1
        _ensure_visible(window, toggle_palette)
        toggle_palette = _find_item(window, "quickToggleCard_tag_badge")
        toggle_target = _find_item(window, "quickRingSlot_4")
        if toggle_palette is None or toggle_target is None:
            print("quick drag toggle source/target not visible", file=sys.stderr)
            return 1
        _drag_item(window, toggle_palette, toggle_target)
        menu = pcfg.pie_menus[0]
        if (
            "tag_badge" not in menu.get("slots", [[]])[4]
            or menu.get("trigger") != old_trigger
            or menu.get("direction") != "left"
        ):
            print(
                f"quick toggle drag failed: {menu.get('slots')}",
                file=sys.stderr,
            )
            return 1

        # 6c. Preview cards: drag between ring slots, drag back to palette,
        # and reorder inside a list panel.
        ring_card = _find_item(window, "quickRingCard_4_0")
        if ring_card is None:
            print("quick ring preview card not found", file=sys.stderr)
            return 1
        _ensure_visible(window, ring_card)
        ring_card = _find_item(window, "quickRingCard_4_0")
        ring_target = _find_item(window, "quickRingSlot_6")
        if ring_card is None or ring_target is None:
            print("quick ring preview drag source/target not visible", file=sys.stderr)
            return 1
        _drag_item(window, ring_card, ring_target)
        menu = pcfg.pie_menus[0]
        if menu.get("slots", [[]])[4] != ["tag_badge"] or menu.get("slots", [[]])[6] != ["delete_mask"]:
            print(f"quick ring card move failed: {menu.get('slots')}", file=sys.stderr)
            return 1

        ring_card = _find_item(window, "quickRingCard_6_0")
        palette_flow = _find_item(window, "quickCommandPalette")
        if ring_card is None or palette_flow is None:
            print("quick ring drag-back source/palette not visible", file=sys.stderr)
            return 1
        _ensure_visible(window, ring_card)
        ring_card = _find_item(window, "quickRingCard_6_0")
        palette_flow = _find_item(window, "quickCommandPalette")
        if ring_card is None or palette_flow is None:
            print("quick ring drag-back source/palette not visible after scroll", file=sys.stderr)
            return 1
        _drag_item(window, ring_card, palette_flow)
        menu = pcfg.pie_menus[0]
        if menu.get("slots", [[]])[6] != []:
            print(f"quick ring drag-back remove failed: {menu.get('slots')}", file=sys.stderr)
            return 1

        quick_menus.setStyleIndex(1)
        quick_menus.setDirectionIndex(1)
        _wait(120)
        _settle_layout(window)
        list_card = _find_item(window, "quickListCard_0_1")
        if list_card is None:
            print("quick list preview card not found", file=sys.stderr)
            return 1
        _ensure_visible(window, list_card)
        list_card = _find_item(window, "quickListCard_0_1")
        list_target = _find_item(window, "quickListCard_0_0")
        if list_card is None or list_target is None:
            print("quick list reorder source/target not visible", file=sys.stderr)
            return 1
        _drag_item(window, list_card, list_target)
        panels = pcfg.pie_menus[0].get("panels", [[]])
        if panels[0] != ["copy_src", "copy"]:
            print(f"quick list card reorder failed: {panels}", file=sys.stderr)
            return 1
        results.append("quick menus drag/drop: ring + list + toggle + card move/reorder/remove OK")
    finally:
        pcfg.pie_menus = old_pie_menus
        quick_menus._menus = [sq._normalize_menu(m) for m in old_pie_menus]
        quick_menus._current = 0
        quick_menus._reload()
        _wait(100)

    # ── 7. Typesetting Tate-chu-yoko: checkbox -> pcfg, Apply -> host signal ──
    window.setProperty("currentPage", "typesetting")
    _wait(150)
    _settle_layout(window)
    old_tcy = bool(pcfg.auto_tate_chu_yoko.enabled)
    if old_tcy:
        ctx.typesetting.setAutoTateChuYoko(False)
        _wait(120)
    tcy_check = _find_item(window, "tcyCheck")
    if tcy_check is None:
        print("tcyCheck not found", file=sys.stderr)
        return 1
    _ensure_visible(window, tcy_check)
    tcy_check = _find_item(window, "tcyCheck")
    _click(window, tcy_check)
    if not bool(pcfg.auto_tate_chu_yoko.enabled):
        print("tcy checkbox click did not update pcfg", file=sys.stderr)
        return 1
    _wait(120)
    _settle_layout(window)
    tcy_apply = _find_item(window, "tcyApplyButton")
    if tcy_apply is None:
        print("tcyApplyButton not visible after enabling", file=sys.stderr)
        return 1
    tcy_events = []

    def on_tcy_requested() -> None:
        tcy_events.append(True)

    ctx.typesetting.autoTateChuYokoRequested.connect(on_tcy_requested)
    try:
        _ensure_visible(window, tcy_apply)
        tcy_apply = _find_item(window, "tcyApplyButton")
        _click(window, tcy_apply)
        if tcy_events != [True]:
            print("tcy Apply click did not emit host request", file=sys.stderr)
            return 1
        status_item = _find_item(window, "tcyApplyStatusText")
        if status_item is None or not str(status_item.property("text")).strip():
            print("tcy Apply status was not shown", file=sys.stderr)
            return 1
    finally:
        ctx.typesetting.autoTateChuYokoRequested.disconnect(on_tcy_requested)
        ctx.typesetting.reportApplyResult(True, "")
        ctx.typesetting._set_apply_status("")
        ctx.typesetting.setAutoTateChuYoko(old_tcy)
        _wait(120)
    results.append("typesetting tcy: check/apply -> pcfg + host signal OK")

    # ── 8. Pipeline params: bool checkbox and line edit -> pcfg -> UI ──
    window.setProperty("currentPage", "pipeline")
    _wait(150)
    _settle_layout(window)
    td_state = ctx.pipeline._stages["textdetector"]
    bool_item = _find_item(window, "paramBool_textdetector_merge text lines")
    if bool_item is None:
        print("pipeline bool param not found", file=sys.stderr)
        return 1
    _ensure_visible(window, bool_item)
    bool_item = _find_item(window, "paramBool_textdetector_merge text lines")
    old_bool = bool(td_state.params["merge text lines"]["value"])
    _click(window, bool_item)
    if bool(td_state.params["merge text lines"]["value"]) == old_bool:
        print("pipeline bool click did not update param", file=sys.stderr)
        return 1
    ctx.pipeline.setParamBool("textdetector", "merge text lines", old_bool)
    _wait(120)
    bool_item = _find_item(window, "paramBool_textdetector_merge text lines")
    if bool_item is None or bool(bool_item.property("checked")) != old_bool:
        print("pipeline bool checkbox did not follow controller", file=sys.stderr)
        return 1

    line_item = _find_item(
        window, "paramLine_textdetector_confidence threshold"
    )
    if line_item is None:
        print("pipeline line param not found", file=sys.stderr)
        return 1
    _ensure_visible(window, line_item)
    line_item = _find_item(
        window, "paramLine_textdetector_confidence threshold"
    )
    old_conf = td_state.params["confidence threshold"]["value"]
    line_item.forceActiveFocus()
    _wait(60)
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    _type_text(window, "0.45")
    QTest.keyClick(window, Qt.Key.Key_Return)
    _wait(150)
    if abs(float(td_state.params["confidence threshold"]["value"]) - 0.45) > 1e-6:
        print(
            f"pipeline line edit did not update param: {td_state.params['confidence threshold']}",
            file=sys.stderr,
        )
        return 1
    ctx.pipeline.setParamText("textdetector", "confidence threshold", str(old_conf))
    _wait(120)
    combo_item = _find_item(window, "textdetectorModuleCombo")
    td_state = ctx.pipeline._stages["textdetector"]
    if combo_item is None:
        print("pipeline module combo not found", file=sys.stderr)
        return 1
    expected_tips = list(td_state.module_tooltips)
    raw_tips = combo_item.property("itemTooltips")
    raw_seps = combo_item.property("separatorIndexes")
    combo_tips = list(raw_tips.toVariant() if hasattr(raw_tips, "toVariant") else (raw_tips or []))
    combo_seps = list(raw_seps.toVariant() if hasattr(raw_seps, "toVariant") else (raw_seps or []))
    if (
        combo_tips != expected_tips
        or (td_state.module_separator_index >= 0
            and combo_seps != [td_state.module_separator_index])
        or not any(combo_tips)
    ):
        print(
            f"pipeline module combo metadata mismatch: tips={combo_tips} "
            f"seps={combo_seps}",
            file=sys.stderr,
        )
        return 1
    results.append("pipeline params: bool/line UI -> pcfg -> UI OK")

    # ── 8b. Pipeline flush: click -> rescan data/models -> UI dropdown ──
    from utils import shared as shared_mod

    original_td_index = ctx.pipeline._stages["textdetector"].module_index
    td_state = ctx.pipeline._stages["textdetector"]
    if td_state.module != "ysgyolo" and "ysgyolo" in td_state.keys:
        ctx.pipeline.setModule("textdetector", td_state.keys.index("ysgyolo"))
        _wait(150)
        _settle_layout(window)
        td_state = ctx.pipeline._stages["textdetector"]
    if td_state.module != "ysgyolo":
        print("ysgyolo detector not available", file=sys.stderr)
        return 1
    tmp_flush = tempfile.TemporaryDirectory(prefix="btl_qml_qtest_flush_")
    old_program = shared_mod.PROGRAM_PATH
    old_options = copy.deepcopy(td_state.params["model path"].get("options"))
    old_value = td_state.params["model path"].get("value")
    try:
        md = Path(tmp_flush.name) / "data" / "models"
        md.mkdir(parents=True)
        (md / "ysgyolo_qtest_dyn.pt").write_bytes(b"w")
        shared_mod.PROGRAM_PATH = tmp_flush.name
        _wait(80)
        flush_btn = _find_item(
            window, "paramFlushPath_textdetector_model path"
        )
        if flush_btn is None:
            print("pipeline flush button not found", file=sys.stderr)
            return 1
        _ensure_visible(window, flush_btn)
        flush_btn = _find_item(
            window, "paramFlushPath_textdetector_model path"
        )
        _click(window, flush_btn)
        if not _wait_until(lambda: not ctx.pipeline.actionRunning, 3000):
            print("pipeline flush action did not finish", file=sys.stderr)
            return 1
        expected_refresh = QCoreApplication.translate(
            "ModuleConfigParseWidget", "Options refreshed."
        )
        if ctx.pipeline.paramStatus != expected_refresh:
            print(
                f"pipeline flush status mismatch: {ctx.pipeline.paramStatus!r}",
                file=sys.stderr,
            )
            return 1
        if "ysgyolo_qtest_dyn.pt" not in td_state.params["model path"]["options"]:
            print("pipeline flush did not rescan data/models", file=sys.stderr)
            return 1
        combo = _find_item(window, "paramPathCombo_textdetector_model path")
        if combo is None:
            print("pipeline path combo not found", file=sys.stderr)
            return 1
        _ensure_visible(window, combo)
        combo = _find_item(window, "paramPathCombo_textdetector_model path")
        if int(combo.property("count")) < 3:
            print(
                f"pipeline path combo count stale: {combo.property('count')}",
                file=sys.stderr,
            )
            return 1
        _click(window, combo)
        item = _find_visible_text(window, "ysgyolo_qtest_dyn.pt")
        if item is None:
            print("flushed model option not shown in combo popup", file=sys.stderr)
            return 1
        _click(window, item)
        if td_state.params["model path"].get("value") != "ysgyolo_qtest_dyn.pt":
            print(
                f"combo selection did not update path param: {td_state.params['model path']}",
                file=sys.stderr,
            )
            return 1
    finally:
        shared_mod.PROGRAM_PATH = old_program
        if old_value is not None:
            ctx.pipeline.setParamText("textdetector", "model path", str(old_value))
        if old_options:
            ctx.pipeline.applyFlushedOptions(
                "textdetector", "model path", old_options
            )
        ctx.pipeline._set_param_status("")
        if original_td_index != td_state.module_index:
            ctx.pipeline.setModule("textdetector", original_td_index)
        _wait(120)
        tmp_flush.cleanup()
    results.append("pipeline flush: click -> rescan -> QML combo OK")

    # ── 8c. Pipeline pushbtn: click -> worker -> busy/success states ──
    td_state = ctx.pipeline._stages["textdetector"]
    entry = td_state.params["confidence threshold"]
    old_entry_type = entry.get("type")
    entry["type"] = "pushbtn"
    ctx.pipeline._rebuild_stage(td_state)
    _wait(150)
    _settle_layout(window)
    try:
        push_btn = _find_item(
            window, "paramPush_textdetector_confidence threshold"
        )
        if push_btn is None:
            print("pipeline push button not found", file=sys.stderr)
            return 1
        _ensure_visible(window, push_btn)
        push_btn = _find_item(
            window, "paramPush_textdetector_confidence threshold"
        )
        _click(window, push_btn)
        if not ctx.pipeline.actionRunning:
            print("pipeline push action did not start", file=sys.stderr)
            return 1
        if bool(push_btn.property("enabled")):
            print("push button stayed enabled while action is running", file=sys.stderr)
            return 1
        ctx.pipeline.triggerParamButton("textdetector", "confidence threshold")
        expected_busy = QCoreApplication.translate(
            "ModuleConfigParseWidget",
            "Another module action is still running. Please wait.",
        )
        if ctx.pipeline.paramStatus != expected_busy:
            print(
                f"duplicate push action was not rejected: {ctx.pipeline.paramStatus!r}",
                file=sys.stderr,
            )
            return 1
        if not _wait_until(lambda: not ctx.pipeline.actionRunning, 15000):
            print("pipeline push action did not finish", file=sys.stderr)
            return 1
        _wait(100)
        expected_done = QCoreApplication.translate(
            "ModuleConfigParseWidget", "Action completed."
        )
        if ctx.pipeline.paramStatus != expected_done or ctx.pipeline.actionError:
            print(
                f"pipeline push status mismatch: {ctx.pipeline.paramStatus!r} / {ctx.pipeline.actionError!r}",
                file=sys.stderr,
            )
            return 1
        push_btn = _find_item(
            window, "paramPush_textdetector_confidence threshold"
        )
        if push_btn is None or not bool(push_btn.property("enabled")):
            print("push button did not re-enable after action", file=sys.stderr)
            return 1
    finally:
        entry["type"] = old_entry_type if old_entry_type is not None else "line_editor"
        ctx.pipeline._rebuild_stage(td_state)
        ctx.pipeline._set_param_status("")
        _wait(100)
    results.append("pipeline pushbtn: click -> worker -> busy/success UI OK")

    # ── 8d. LLM connection test / fetch via local HTTP + UI buttons ──
    from utils.config import pcfg as pcfg_mod

    llm = ctx.llm
    old_llm_raw = pcfg_mod.module.model_profiles
    old_llm_default = pcfg_mod.module.default_profile
    old_llm_profiles = copy.deepcopy(llm._profiles)
    old_llm_loaded = llm._loaded_raw
    old_llm_expanded = copy.deepcopy(llm._expanded)
    llm_name = "OpenAI"
    llm_payload = json.dumps(
        {"data": [{"id": "zeta"}, {"id": "alpha"}]}
    ).encode("utf-8")
    try:
        with _local_http({"/v1/models": llm_payload}, bearer="good-key") as (
            llm_base,
            _llm_seen,
        ):
            llm.setFieldText(llm_name, "api_host", llm_base + "/v1")
            llm.setFieldText(llm_name, "api_key", "good-key")
            window.setProperty("currentPage", "llm_profile")
            _wait(150)
            _settle_layout(window)
            edit_btn = _find_item(window, "llmEditButton_" + llm_name)
            if edit_btn is None:
                print("llm edit button not found", file=sys.stderr)
                return 1
            _ensure_visible(window, edit_btn)
            edit_btn = _find_item(window, "llmEditButton_" + llm_name)
            _click(window, edit_btn)
            _wait(150)
            _settle_layout(window)

            test_btn = _find_item(
                window, "llmTestConnectionButton_" + llm_name
            )
            if test_btn is None:
                print("llm test connection button not found", file=sys.stderr)
                return 1
            _ensure_visible(window, test_btn)
            test_btn = _find_item(
                window, "llmTestConnectionButton_" + llm_name
            )
            _click(window, test_btn)
            expected_ok_title = QCoreApplication.translate(
                "LLMProfileCardWidget", "Connection Successful"
            )
            if not _wait_until(
                lambda: llm.messageTitle == expected_ok_title and bool(llm.messageText),
                6000,
            ):
                print(
                    f"llm connection test UI did not report success: {llm.messageTitle!r}",
                    file=sys.stderr,
                )
                return 1
            if _find_visible_text(window, expected_ok_title) is None:
                print("llm success dialog not visible", file=sys.stderr)
                return 1
            confirm = _find_item(window, "dialogConfirm")
            if confirm is None:
                print("llm message dialog confirm not found", file=sys.stderr)
                return 1
            _click(window, confirm)
            if not _wait_until(lambda: not llm.messageText, 2000):
                print("llm message dialog did not close", file=sys.stderr)
                return 1

            fetch_btn = _find_item(window, "llmFetchModelsButton_" + llm_name)
            if fetch_btn is None:
                print("llm fetch models button not found", file=sys.stderr)
                return 1
            _ensure_visible(window, fetch_btn)
            fetch_btn = _find_item(window, "llmFetchModelsButton_" + llm_name)
            _click(window, fetch_btn)
            if not _wait_until(lambda: llm.pickerVisible, 6000):
                print("llm fetch picker did not open", file=sys.stderr)
                return 1
            if sorted(llm.pickerModel.values()) != ["alpha", "zeta"]:
                print(
                    f"llm fetch picker rows wrong: {llm.pickerModel.values()}",
                    file=sys.stderr,
                )
                return 1
            picker_confirm = _find_item(window, "llmPickerConfirmButton")
            if picker_confirm is None:
                print("llm picker confirm not found", file=sys.stderr)
                return 1
            _click(window, picker_confirm)
            if not _wait_until(lambda: not llm.pickerVisible, 2000):
                print("llm picker did not close", file=sys.stderr)
                return 1
            profile = llm._find(llm_name)
            if (
                not profile
                or profile.get("model") != "alpha"
                or "alpha" not in (profile.get("model_options") or [])
            ):
                print(
                    f"llm fetch did not update profile options: {profile}",
                    file=sys.stderr,
                )
                return 1
    finally:
        llm._profiles = old_llm_profiles
        llm._loaded_raw = old_llm_loaded
        llm._expanded = old_llm_expanded
        pcfg_mod.module.model_profiles = old_llm_raw
        pcfg_mod.module.default_profile = old_llm_default
        llm._rebuild()
        _wait(100)
    results.append("llm profile: test/fetch click -> local HTTP -> dialog/options OK")

    # ── 9. Models host unload request + file tick state ──
    window.setProperty("currentPage", "models")
    _wait(150)
    _settle_layout(window)
    if not ctx.models._packages:
        print("models page has no packages", file=sys.stderr)
        return 1
    first = ctx.models._packages[0]
    check_name = f"modelFileCheck_{first['module_type']}_{first['key']}"
    file_check = _find_item(window, check_name)
    if file_check is None:
        print(f"{check_name} not found", file=sys.stderr)
        return 1
    _ensure_visible(window, file_check)
    file_check = _find_item(window, check_name)
    ident = (first["module_type"], first["key"])
    ctx.models.setFileChecked(*ident, False)
    _wait(120)
    file_check = _find_item(window, check_name)
    _click(window, file_check)
    if ident not in ctx.models._checked:
        print("model file checkbox click did not tick the model", file=sys.stderr)
        return 1
    ctx.models.setFileChecked(*ident, False)
    _wait(120)

    unload_btn = _find_item(window, "unloadModelsButton")
    if unload_btn is None:
        print("unloadModelsButton not found", file=sys.stderr)
        return 1
    _ensure_visible(window, unload_btn)
    unload_btn = _find_item(window, "unloadModelsButton")
    unload_events = []

    def on_unload_requested() -> None:
        unload_events.append(True)

    ctx.models.unloadModelsRequested.connect(on_unload_requested)
    try:
        _click(window, unload_btn)
        if unload_events != [True]:
            print("unload button did not emit host request", file=sys.stderr)
            return 1
        status_item = _find_item(window, "operationStatusText")
        if status_item is None or not str(status_item.property("text")).strip():
            print("unload request status not shown", file=sys.stderr)
            return 1
    finally:
        ctx.models.unloadModelsRequested.disconnect(on_unload_requested)
    unload_btn = _find_item(window, "unloadModelsButton")
    if unload_btn is None:
        print("unloadModelsButton disappeared", file=sys.stderr)
        return 1
    _click(window, unload_btn)
    status_item = _find_item(window, "operationStatusText")
    expected_standalone = QCoreApplication.translate(
        "ConfigPanel",
        "No pipeline modules are loaded in the standalone settings window.",
    )
    if status_item is None or str(status_item.property("text")).strip() != expected_standalone:
        print(
            "unload without host did not report standalone status",
            file=sys.stderr,
        )
        return 1
    results.append("models page: file tick + unload host boundary OK")

    # ── 9b. Models local HTTP download -> row state -> delete via UI ──
    import ui_qml.settings_models as sm

    models = ctx.models
    tmp_models = tempfile.TemporaryDirectory(prefix="btl_qml_qtest_models_")
    old_models_program = sm.model_files.shared.PROGRAM_PATH
    orig_collect = sm._collect_packages
    orig_trash_avail = sm.model_files.trash_available
    orig_trash_win = sm.model_files._trash_windows
    try:
        root = Path(tmp_models.name)
        models_dir = root / "data" / "models"
        (models_dir / "ppocrv6_onnx").mkdir(parents=True)
        tracked = root / "data/models/ppocrv6_onnx/ppocrv6_dict_proper.txt"
        tracked.write_text("dict", encoding="utf-8")
        pkg_dir = models_dir / "qtest_pkg"
        pkg_dir.mkdir()
        neighbor = pkg_dir / "keep.bin"
        neighbor.write_bytes(b"keep")
        payload = b"QT-MODEL-PAYLOAD"
        payload_sha = hashlib.sha256(payload).hexdigest()
        with _local_http({"/model.bin": payload}) as (models_base, _seen):
            sm.model_files.shared.PROGRAM_PATH = str(root)
            info = {
                "module_type": "ocr",
                "key": "qtest_model",
                "display_name": "QTest Model",
                "package_dir": "data/models/qtest_pkg",
                "size_hint": None,
                "size_bytes": 0,
                "missing": ["data/models/qtest_pkg/model.bin"],
                "files": ["data/models/qtest_pkg/model.bin"],
                "missing_packages": [],
                "requires_gpu": False,
                "download_file_list": [
                    {
                        "url": models_base + "/model.bin",
                        "files": ["data/models/qtest_pkg/model.bin"],
                        "save_files": ["data/models/qtest_pkg/model.bin"],
                        "sha256_pre_calculated": [payload_sha],
                    }
                ],
            }

            def fake_collect():
                missing = (
                    []
                    if (root / "data/models/qtest_pkg/model.bin").exists()
                    else list(info["files"])
                )
                return [dict(info, missing=missing)]

            sm._collect_packages = fake_collect
            trash_calls = []

            def fake_trash(paths):
                for path in paths:
                    trash_calls.append(path)
                    os.remove(path)
                return True, "fake recycle"

            sm.model_files.trash_available = lambda: True
            sm.model_files._trash_windows = fake_trash
            window.setProperty("currentPage", "models")
            _wait(150)
            _settle_layout(window)
            models.refreshFiles()
            _wait(120)
            _settle_layout(window)
            check = _find_item(window, "modelFileCheck_ocr_qtest_model")
            if check is None:
                print("qtest model checkbox not found", file=sys.stderr)
                return 1
            _ensure_visible(window, check)
            models.setFileChecked("ocr", "qtest_model", False)
            _wait(100)
            check = _find_item(window, "modelFileCheck_ocr_qtest_model")
            _click(window, check)
            if ("ocr", "qtest_model") not in models._checked:
                print("qtest model checkbox click did not tick", file=sys.stderr)
                return 1
            download_btn = _find_item(window, "modelFilesDownloadButton")
            if download_btn is None:
                print("qtest model download button not found", file=sys.stderr)
                return 1
            _ensure_visible(window, download_btn)
            download_btn = _find_item(window, "modelFilesDownloadButton")
            _click(window, download_btn)
            if not _wait_until(lambda: not models._tasks, 6000):
                print("qtest model HTTP download did not finish", file=sys.stderr)
                return 1
            _wait(150)
            _settle_layout(window)
            if (
                not (root / "data/models/qtest_pkg/model.bin").exists()
                or (root / "data/models/qtest_pkg/model.bin").read_bytes() != payload
            ):
                print("qtest model download did not write payload", file=sys.stderr)
                return 1
            row = models.filesModel.row_values(0)
            expected_ready = QCoreApplication.translate(
                "ModelFilesSection", "Ready"
            )
            if row.get("badge") != expected_ready or not models.canDelete:
                print(f"qtest model row did not become ready: {row}", file=sys.stderr)
                return 1
            delete_btn = _find_item(window, "modelFilesDeleteButton")
            if delete_btn is None or not bool(delete_btn.property("enabled")):
                print("qtest model delete button not enabled", file=sys.stderr)
                return 1
            _ensure_visible(window, delete_btn)
            delete_btn = _find_item(window, "modelFilesDeleteButton")
            _click(window, delete_btn)
            if not _wait_until(
                lambda: _find_item(window, "dialogConfirm") is not None, 2000
            ):
                print("qtest model delete dialog did not open", file=sys.stderr)
                return 1
            if "model.bin" not in models.deleteConfirmText:
                print(
                    f"qtest model delete confirm missing file: {models.deleteConfirmText!r}",
                    file=sys.stderr,
                )
                return 1
            confirm = _find_item(window, "dialogConfirm")
            _click(window, confirm)
            if not _wait_until(
                lambda: not (root / "data/models/qtest_pkg/model.bin").exists(),
                3000,
            ):
                print("qtest model delete did not remove file", file=sys.stderr)
                return 1
            _wait(120)
            expected_removed = QCoreApplication.translate(
                "ModelFilesSection", "Removed %1 file(s)."
            ).replace("%1", "1")
            if len(trash_calls) != 1 or models.operationStatus != expected_removed:
                print(
                    f"qtest model delete state mismatch: {trash_calls} / {models.operationStatus!r}",
                    file=sys.stderr,
                )
                return 1
            if not neighbor.exists() or not tracked.exists() or not models_dir.is_dir():
                print("qtest model delete touched protected files", file=sys.stderr)
                return 1
            if models.canDelete:
                print("qtest model canDelete stayed true after delete", file=sys.stderr)
                return 1
    finally:
        sm._collect_packages = orig_collect
        sm.model_files.shared.PROGRAM_PATH = old_models_program
        sm.model_files.trash_available = orig_trash_avail
        sm.model_files._trash_windows = orig_trash_win
        models._checked.clear()
        models.refreshFiles()
        _wait(100)
        tmp_models.cleanup()
    results.append("models files: HTTP download click -> ready -> delete UI OK")

    # ── 9c. Models dependency-only repair: exact installer + badge/status ──
    tmp_dep = tempfile.TemporaryDirectory(prefix="btl_qml_qtest_model_deps_")
    orig_collect_dep = sm._collect_packages
    orig_install_dep = sm._install_package
    old_program_dep = sm.model_files.shared.PROGRAM_PATH
    try:
        dep_root = Path(tmp_dep.name)
        dep_file = dep_root / "model.bin"
        dep_file.write_bytes(b"KEEP")
        dep_state = {"installed": False, "fail": False}
        dep_calls: list[str] = []
        expected_pkg_badge = QCoreApplication.translate(
            "ModelFilesSection", "Missing package"
        )
        expected_ready_badge = QCoreApplication.translate(
            "ModelFilesSection", "Ready"
        )

        def dep_collect():
            return [
                {
                    "module_type": "ocr",
                    "key": "dep_ui_model",
                    "display_name": "Dep UI Model",
                    "package_dir": str(dep_root),
                    "size_hint": None,
                    "size_bytes": 4,
                    "missing": [],
                    "files": [str(dep_file)],
                    "missing_packages": []
                    if dep_state["installed"]
                    else ["dep-one>=1", "dep-two>=2"],
                    "requires_gpu": False,
                    "download_file_list": [],
                }
            ]

        def dep_install(requirement):
            dep_calls.append(requirement)
            if dep_state["fail"]:
                return types.SimpleNamespace(ok=False, error="pip boom dependency")
            dep_state["installed"] = True
            return types.SimpleNamespace(ok=True, error="")

        sm.model_files.shared.PROGRAM_PATH = str(dep_root)
        sm._collect_packages = dep_collect
        sm._install_package = dep_install
        models._checked.clear()
        models.refreshFiles()
        _wait(100)
        window.setProperty("currentPage", "models")
        _wait(150)
        _settle_layout(window)
        badge = _find_item(window, "modelFileBadge_ocr_dep_ui_model")
        if badge is None or str(badge.property("text")) != expected_pkg_badge:
            print(
                f"qtest dependency badge not missing-package: "
                f"{badge.property('text') if badge else None!r}",
                file=sys.stderr,
            )
            return 1
        check = _find_item(window, "modelFileCheck_ocr_dep_ui_model")
        if check is None:
            print("qtest dependency checkbox not found", file=sys.stderr)
            return 1
        _ensure_visible(window, check)
        check = _find_item(window, "modelFileCheck_ocr_dep_ui_model")
        _click(window, check)
        if ("ocr", "dep_ui_model") not in models._checked:
            print("qtest dependency checkbox did not tick", file=sys.stderr)
            return 1
        download_btn = _find_item(window, "modelFilesDownloadButton")
        if download_btn is None or not bool(download_btn.property("enabled")):
            print("qtest dependency download button not enabled", file=sys.stderr)
            return 1
        _ensure_visible(window, download_btn)
        download_btn = _find_item(window, "modelFilesDownloadButton")
        _click(window, download_btn)
        if not _wait_until(lambda: not models._tasks, 5000):
            print("qtest dependency install did not finish", file=sys.stderr)
            return 1
        _wait(150)
        _settle_layout(window)
        if dep_calls != ["dep-one>=1", "dep-two>=2"]:
            print(f"qtest dependency installer calls wrong: {dep_calls}", file=sys.stderr)
            return 1
        badge = _find_item(window, "modelFileBadge_ocr_dep_ui_model")
        if badge is None or str(badge.property("text")) != expected_ready_badge:
            print(
                f"qtest dependency badge did not refresh: "
                f"{badge.property('text') if badge else None!r}",
                file=sys.stderr,
            )
            return 1
        if models.operationStatus:
            print(
                f"qtest dependency success left status: {models.operationStatus!r}",
                file=sys.stderr,
            )
            return 1
        if dep_file.read_bytes() != b"KEEP":
            print("qtest dependency install touched model file", file=sys.stderr)
            return 1

        dep_state["installed"] = False
        dep_state["fail"] = True
        dep_calls.clear()
        models.refreshFiles()
        models._set_status("")
        _wait(120)
        _settle_layout(window)
        models.setFileChecked("ocr", "dep_ui_model", True)
        _wait(80)
        download_btn = _find_item(window, "modelFilesDownloadButton")
        if download_btn is None or not bool(download_btn.property("enabled")):
            print("qtest dependency retry button not enabled", file=sys.stderr)
            return 1
        _ensure_visible(window, download_btn)
        download_btn = _find_item(window, "modelFilesDownloadButton")
        _click(window, download_btn)
        if not _wait_until(lambda: not models._tasks, 5000):
            print("qtest dependency failure did not finish", file=sys.stderr)
            return 1
        _wait(150)
        _settle_layout(window)
        if dep_calls != ["dep-one>=1"]:
            print(f"qtest dependency failure calls wrong: {dep_calls}", file=sys.stderr)
            return 1
        status_item = _find_item(window, "operationStatusText")
        status_text = str(status_item.property("text")) if status_item else ""
        if (
            "dep_ui_model" not in status_text
            or "pip boom dependency" not in status_text
        ):
            print(
                f"qtest dependency failure status not readable: {status_text!r}",
                file=sys.stderr,
            )
            return 1
        badge = _find_item(window, "modelFileBadge_ocr_dep_ui_model")
        if badge is None or str(badge.property("text")) != expected_pkg_badge:
            print(
                f"qtest dependency failure badge wrong: "
                f"{badge.property('text') if badge else None!r}",
                file=sys.stderr,
            )
            return 1
        dep_row = models.filesModel.row_values(0)
        if (
            dep_row.get("tone") != "warning"
            or "dep-one>=1" not in dep_row.get("tooltip", "")
        ):
            print(f"qtest dependency failure row wrong: {dep_row}", file=sys.stderr)
            return 1
    finally:
        sm._collect_packages = orig_collect_dep
        sm._install_package = orig_install_dep
        sm.model_files.shared.PROGRAM_PATH = old_program_dep
        models._checked.clear()
        models.refreshFiles()
        _wait(100)
        tmp_dep.cleanup()
    results.append("models dependencies: badge/status refresh + exact installer OK")

    # ── 10. App page: update check + commit check status bindings ──
    window.setProperty("currentPage", "config_mgmt")
    _wait(150)
    _settle_layout(window)
    old_update_runner = ctx.app_settings._update_runner
    ctx.app_settings._update_runner = lambda: types.SimpleNamespace(
        status="available",
        latest_version="9.9.9",
        current_version=ctx.app_settings.currentVersion,
        release_info=None,
    )
    try:
        check_btn = _find_item(window, "checkUpdateButton")
        if check_btn is None:
            print("checkUpdateButton not found", file=sys.stderr)
            return 1
        _ensure_visible(window, check_btn)
        check_btn = _find_item(window, "checkUpdateButton")
        _click(window, check_btn)
        if not _wait_until(lambda: not ctx.app_settings.updateChecking, 5000):
            print("update check did not finish", file=sys.stderr)
            return 1
        _wait(80)
        label = _find_item(window, "latestVersionLabel")
        if label is None or "9.9.9" not in str(label.property("text")):
            print("latest version label did not update", file=sys.stderr)
            return 1
    finally:
        ctx.app_settings._update_runner = old_update_runner

    old_git_runner = ctx.app_settings._git_runner

    def fake_git(git_path, repo_path, args, timeout):
        args = list(args)
        if args == ["--version"]:
            return 0, "git version 2.30", ""
        if args[:2] == ["fetch", "origin"]:
            return 0, "", ""
        if args in (["rev-parse", "HEAD"], ["rev-parse", "origin/main"]):
            return 0, "abcdef1234567890", ""
        return 0, "", ""

    ctx.app_settings._git_runner = fake_git
    try:
        check_commit = _find_item(window, "checkCommitButton")
        if check_commit is None:
            print("checkCommitButton not found", file=sys.stderr)
            return 1
        _ensure_visible(window, check_commit)
        check_commit = _find_item(window, "checkCommitButton")
        _click(window, check_commit)
        if not _wait_until(lambda: not ctx.app_settings.commitChecking, 5000):
            print("commit check did not finish", file=sys.stderr)
            return 1
        _wait(80)
        status_item = _find_item(window, "commitStatusText")
        if status_item is None or not str(status_item.property("text")).strip():
            print("commit status text not shown", file=sys.stderr)
            return 1
    finally:
        ctx.app_settings._git_runner = old_git_runner

    temp_dir = tempfile.TemporaryDirectory(prefix="btl_qml_qtest_cfg_")
    try:
        export_path = os.path.join(temp_dir.name, "qtest-export.json")
        ctx.app_settings.exportConfig(export_path)
        status_item = _find_item(window, "appStatusText")
        if status_item is None or not str(status_item.property("text")).strip():
            print("export status text not shown", file=sys.stderr)
            return 1
    finally:
        temp_dir.cleanup()
    results.append("app page: update/commit/export UI status bindings OK")

    ctx.controller.setAnimationMode(old_anim)
    if ctx.warnings:
        print("QML warnings:\n" + "\n".join(ctx.warnings), file=sys.stderr)
        return 1
    print("\n".join(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
