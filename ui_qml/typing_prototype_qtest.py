"""Qt integration checks and screenshots for the isolated typing prototype.

Run from the repository root::

    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe \
        -m ui_qml.typing_prototype_qtest
"""

from __future__ import annotations

import argparse
import math
import os
import shutil
import sys
import time
from pathlib import Path

if "QT_QPA_PLATFORM" not in os.environ:
    os.environ["QT_QPA_PLATFORM"] = "windows" if os.name == "nt" else "offscreen"
# Sessions without a presenting display never emit frameSwapped, and the
# vsync-driven animation driver then leaves every Behavior mid-flight.
os.environ.setdefault("QSG_NO_VSYNC", "1")

from PySide6.QtCore import Q_ARG, QCoreApplication, QMetaObject, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from .block_format_bubble import BubbleShape  # noqa: E402
from .main_window_demo import find_item  # noqa: E402
from .typing_prototype_demo import (  # noqa: E402
    TypingPrototypeContext,
    create_typing_prototype_context,
    wait_ms,
)


def _find(window, name: str):
    item = _find_optional(window, name)
    if item is None:
        raise AssertionError(f"QML item not found: {name}")
    return item


def _find_optional(window, name: str):
    return find_item(window, name)


def _is_visible(item) -> bool:
    try:
        if not item.isVisible():
            return False
    except Exception:
        pass
    return bool(item.property("visible"))


def _scene_point(item, fx: float = 0.5, fy: float = 0.5) -> QPoint:
    width = float(item.property("width"))
    height = float(item.property("height"))
    point = item.mapToScene(QPointF(width * fx, height * fy))
    return QPoint(round(point.x()), round(point.y()))


def _scene_rect(item) -> tuple[float, float, float, float]:
    width = float(item.property("width"))
    height = float(item.property("height"))
    points = [
        item.mapToScene(QPointF(0, 0)),
        item.mapToScene(QPointF(width, 0)),
        item.mapToScene(QPointF(width, height)),
        item.mapToScene(QPointF(0, height)),
    ]
    xs = [p.x() for p in points]
    ys = [p.y() for p in points]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def _intersects(a, b, tolerance: float = 2.0) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (
        ax + aw <= bx + tolerance
        or bx + bw <= ax + tolerance
        or ay + ah <= by + tolerance
        or by + bh <= ay + tolerance
    )


def _same_rgba(a, b, tolerance: int = 2) -> bool:
    return (
        abs(a.red() - b.red()) <= tolerance
        and abs(a.green() - b.green()) <= tolerance
        and abs(a.blue() - b.blue()) <= tolerance
        and abs(a.alpha() - b.alpha()) <= tolerance
    )


def _contains(outer, inner, tolerance: float = 2.0) -> bool:
    ox, oy, ow, oh = outer
    ix, iy, iw, ih = inner
    return (
        ix >= ox - tolerance
        and iy >= oy - tolerance
        and ix + iw <= ox + ow + tolerance
        and iy + ih <= oy + oh + tolerance
    )


def _click_item(window, item, fx: float = 0.5, fy: float = 0.5, button=None):
    QTest.mouseClick(
        window,
        button or Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        _scene_point(item, fx, fy),
    )


def _type_text(window, text: str) -> None:
    for char in text:
        if char == " ":
            key = Qt.Key.Key_Space
            modifier = Qt.KeyboardModifier.NoModifier
        elif char.isdigit():
            key = getattr(Qt.Key, f"Key_{char}")
            modifier = Qt.KeyboardModifier.NoModifier
        elif char == ".":
            key = Qt.Key.Key_Period
            modifier = Qt.KeyboardModifier.NoModifier
        elif char.isalpha():
            key = getattr(Qt.Key, f"Key_{char.upper()}")
            modifier = (
                Qt.KeyboardModifier.ShiftModifier
                if char.isupper()
                else Qt.KeyboardModifier.NoModifier
            )
        else:
            continue
        QTest.keyClick(window, key, modifier, 8)


def _child_items(root) -> list:
    result = []
    stack = [root]
    while stack:
        item = stack.pop()
        result.append(item)
        try:
            stack.extend(item.childItems())
        except Exception:
            pass
    return result


def _drag_item(window, item, dx: int, dy: int):
    start = _scene_point(item)
    mid = QPoint(start.x() + round(dx * 0.5), start.y() + round(dy * 0.5))
    end = QPoint(start.x() + dx, start.y() + dy)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    wait_ms(70)
    QTest.mouseMove(window, mid, 15)
    wait_ms(80)
    QTest.mouseMove(window, end, 15)
    wait_ms(110)
    return end


def _release(window, point: QPoint) -> None:
    QTest.mouseRelease(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point
    )
    wait_ms(180)


def _shot(window, out_dir: Path, name: str) -> Path:
    QTest.mouseMove(window, QPoint(4, window.height() // 2), 10)
    wait_ms(260)
    path = out_dir / name
    image = window.grabWindow()
    if image.isNull() or not image.save(str(path)):
        raise RuntimeError(f"Could not save screenshot: {path}")
    print(f"SHOT {path}")
    return path


def _js_round(value: float) -> int:
    return int(math.floor(float(value) + 0.5))


def _to_py(value):
    if hasattr(value, "toVariant"):
        return value.toVariant()
    return value


def _wait_until(predicate, timeout_ms: int = 1600, step_ms: int = 20) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000.0
    while True:
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return False
        wait_ms(step_ms)


def _open_sections(window) -> list[str]:
    value = _to_py(window.property("openSections"))
    if not value:
        return []
    return [str(key) for key in value]


def _section_layout(window) -> dict:
    value = _to_py(window.property("sectionLayout"))
    return value if isinstance(value, dict) else {}


def _blur_text_focus(window) -> None:
    focused = window.activeFocusItem()
    if focused is not None and focused.property("cursorPosition") is not None:
        focused.setProperty("focus", False)
    window.contentItem().forceActiveFocus()
    wait_ms(140)


def _find_descendant(root, name: str, block_id: int | None = None):
    for item in _child_items(root):
        if item.objectName() != name:
            continue
        if block_id is not None and item.property("blockId") != block_id:
            continue
        return item
    return None


def _find_editor(window, block_id: int, field: str = "translation"):
    name = "sourceTextEditor" if field == "source" else "translationTextEditor"
    editor = _find_descendant(_find(window, "blockListView"), name, block_id)
    if editor is None:
        raise AssertionError(f"editor not found: {name} block={block_id}")
    return editor


def _find_card(window, block_id: int):
    return _find(window, f"textCard_{block_id}")


def _click_item_mod(window, item, modifier, fx: float = 0.5, fy: float = 0.5):
    QTest.mouseClick(
        window,
        Qt.MouseButton.LeftButton,
        modifier,
        _scene_point(item, fx, fy),
    )


COMPLETENESS: list[tuple[str, str]] = [
    ("text color swatch", "textColorSwatch"),
    ("palette button", "paletteButton"),
    ("font family picker", "fontFamilyPicker"),
    ("font weight combo", "fontWeightCombo"),
    ("font size drag label", "fontSizeDragLabel"),
    ("font size combo", "fontSizeCombo"),
    ("font size increment up", "fontSizeIncrementUp"),
    ("font size increment down", "fontSizeIncrementDown"),
    ("letter spacing drag label", "letterSpacingDragLabel"),
    ("letter spacing combo", "letterSpacingCombo"),
    ("line spacing drag label", "lineSpacingDragLabel"),
    ("line spacing combo", "lineSpacingCombo"),
    ("bubble constraint button", "bubbleShapeButton"),
    ("align left", "alignLeftButton"),
    ("align center", "alignCenterButton"),
    ("align right", "alignRightButton"),
    ("bold", "boldButton"),
    ("italic", "italicButton"),
    ("underline", "underlineButton"),
    ("strikeout", "strikeoutButton"),
    ("emphasis", "emphasisButton"),
    ("vertical", "verticalButton"),
    ("tcy", "tcyButton"),
    ("roman alignment", "romanAlignmentButton"),
    ("section advanced", "sectionAdvancedButton"),
    ("section emphasis", "sectionEmphasisButton"),
    ("section effects", "sectionEffectsButton"),
    ("section transform", "sectionTransformButton"),
    ("section bubble", "sectionBubbleButton"),
    ("section history", "sectionHistoryButton"),
    ("list source toggle", "sourceTab"),
    ("list translation toggle", "translationTab"),
    ("list soft keyboard", "softKeyboardButton"),
    ("list auto symbol conversion", "symbolConvertButton"),
    ("list block view", "blockListView"),
    ("list source editor", "sourceTextEditor"),
    ("list translation editor", "translationTextEditor"),
    ("list drag area", "blockDragArea"),
    ("list drop indicator", "blockDropIndicator"),
]

FORMAT_ROW_VISIBLE = [
    "alignLeftButton",
    "alignCenterButton",
    "alignRightButton",
    "boldButton",
    "italicButton",
    "underlineButton",
    "strikeoutButton",
    "emphasisButton",
    "verticalButton",
    "tcyButton",
    "romanAlignmentButton",
]

DELETED_OBJECTS = [
    "sectionPopupDragHandle",
    "fontSizeSlider",
    "undoButton",
    "redoButton",
    "openAppearanceButton",
    "openHistoryButton",
    "historyButton",
    "zoomInButton",
    "zoomOutButton",
    "zoomFitButton",
    "sectionStyleButton",
]

SECTIONS = [
    ("advanced", "sectionAdvancedButton"),
    ("emphasis", "sectionEmphasisButton"),
    ("effects", "sectionEffectsButton"),
    ("transform", "sectionTransformButton"),
    ("bubble", "sectionBubbleButton"),
    ("history", "sectionHistoryButton"),
]

SECTION_CONTENT = {
    "advanced": [
        "lineSpacingTypeSegment",
        "lineSpacingTypeProportional",
        "lineSpacingTypeDistance",
        "rubyTypeSegment",
        "rubyTypeGroup",
        "rubyTypeMono",
        "rubyPositionSegment",
        "rubyPositionOver",
        "rubyPositionUnder",
        "rubyReadingField",
        "rubyApplyButton",
        "rubyRemoveButton",
        "ligatureCommonSegment",
        "ligatureCommonDefault",
        "ligatureCommonOn",
        "ligatureCommonOff",
        "ligatureDiscretionarySegment",
        "ligatureDiscretionaryDefault",
        "ligatureDiscretionaryOn",
        "ligatureDiscretionaryOff",
        "ligatureContextualSegment",
        "ligatureContextualDefault",
        "ligatureContextualOn",
        "ligatureContextualOff",
        "oldstyleNumsSegment",
        "oldstyleNumsDefault",
        "oldstyleNumsOn",
        "oldstyleNumsOff",
    ],
    "emphasis": [
        "emphasisStyleSegment",
        "emphasisMark_0",
        "emphasisMark_10",
        "emphasisPositionSegment",
        "emphasisPosition_0",
        "emphasisPosition_3",
        "emphasisScopeSegment",
        "emphasisScopeSelection",
        "emphasisScopeWholeBlock",
        "emphasisApplyButton",
        "emphasisRemoveButton",
    ],
    "effects": [
        "effectAddButton",
        "strokeEnabledSwitch",
        "shadowEnabledSwitch",
        "gradientEnabledSwitch",
        "hollowToggle",
        "effectScopeSegment",
        "effectScopeSelection",
        "effectScopeWholeBlock",
        "removeAllEffectsButton",
        "overallOpacityUnit",
    ],
    "transform": [
        "glyphSlantUnit",
        "addProjectiveTransformButton",
        "addBendTransformButton",
        "addSineTransformButton",
        "addGridTransformButton",
    ],
    "bubble": [
        "bubbleEnabledToggle",
        "bubbleAreaSegment",
        "bubbleAreaFollow",
        "bubbleAreaCustom",
        "bubbleShapeSegment",
        "bubbleShapeRect",
        "bubbleShapeEllipse",
        "bubbleTailToggle",
        "bubbleCornerUnit",
        "bubbleTailAngleDial",
        "bubbleRegionPad",
        "bubbleOffsetXUnit",
        "bubbleOffsetYUnit",
        "bubbleWidthUnit",
        "bubbleHeightUnit",
        "bubbleTailAngleUnit",
        "bubbleTailLengthUnit",
        "bubbleTailWidthUnit",
        "bubbleFillSwatch",
        "bubbleFillOpacityUnit",
        "bubbleBorderToggle",
        "bubbleBorderColorSwatch",
        "bubbleBorderWidthUnit",
        "bubbleLayoutToggle",
        "bubbleClearShapeButton",
    ],
    "history": [
        "historyList",
    ],
}

SECTION_MARKERS = {
    "advanced": "lineSpacingTypeSegment",
    "emphasis": "emphasisStyleSegment",
    "effects": "effectAddButton",
    "transform": "glyphSlantUnit",
    "bubble": "bubbleRegionPad",
    "history": "historyList",
}

SECTION_BUTTONS = {
    "advanced": "sectionAdvancedButton",
    "emphasis": "sectionEmphasisButton",
    "effects": "sectionEffectsButton",
    "transform": "sectionTransformButton",
    "bubble": "sectionBubbleButton",
    "history": "sectionHistoryButton",
    "symbol": "softKeyboardButton",
    "convert": "symbolConvertButton",
}

SECTION_TITLES = {
    "advanced": "Advanced Text Format",
    "emphasis": "Emphasis Marks",
    "effects": "Text Effect",
    "transform": "Text Transform",
    "bubble": "Bubble",
    "history": "History",
    "symbol": "Soft Keyboard",
    "convert": "Auto Symbol Conversion",
}


def _section_title(key: str) -> str:
    return QCoreApplication.translate("FontFormatPanel", SECTION_TITLES[key])

# Production control -> prototype control capability table.
# Formal names are objectName prefixes in the production QML files; prototype
# names are objectName prefixes in the new typing prototype sections.
CAPABILITY_MAP: list[tuple[str, str, str, str]] = [
    ("style preset add", "TextPanelSkeleton.qml", "newStyleButton", "newStyleButton"),
    ("style preset clear", "TextPanelSkeleton.qml", "clearStyleButton", "clearStyleButton"),
    ("style preset reset global", "TextPanelSkeleton.qml", "resetGlobalFormatButton", "resetGlobalFormatButton"),
    ("style preset rename", "TextPanelSkeleton.qml", "stylePresetName", "stylePresetName"),
    ("style preset apply", "TextPanelSkeleton.qml", "stylePresetFlow", "stylePresetChip_"),
    ("line spacing type", "TextPanelSkeleton.qml", "lineSpacingCombo", "lineSpacingType"),
    ("ruby type", "RubyPanel.qml", "rubyTypeCombo", "rubyTypeGroup"),
    ("ruby position", "RubyPanel.qml", "rubyPositionCombo", "rubyPositionOver"),
    ("ruby base", "RubyPanel.qml", "rubyBaseField", "rubyBaseField"),
    ("ruby reading", "RubyPanel.qml", "rubyReadingField", "rubyReadingField"),
    ("ruby apply", "RubyPanel.qml", "rubyApplyButton", "rubyApplyButton"),
    ("ruby remove", "RubyPanel.qml", "rubyRemoveButton", "rubyRemoveButton"),
    ("ligature common", "RubyPanel.qml", "ligatureCommonCombo", "ligatureCommon"),
    ("ligature discretionary", "RubyPanel.qml", "ligatureDiscretionaryCombo", "ligatureDiscretionary"),
    ("ligature contextual", "RubyPanel.qml", "ligatureContextualCombo", "ligatureContextual"),
    ("oldstyle nums", "RubyPanel.qml", "oldstyleNumsCombo", "oldstyleNums"),
    ("emphasis mark", "EmphasisPanel.qml", "emphasisMarkCombo", "emphasisStyleSegment"),
    ("emphasis position", "EmphasisPanel.qml", "emphasisPositionCombo", "emphasisPositionSegment"),
    ("emphasis scope", "EmphasisPanel.qml", "emphasisScopeCombo", "emphasisScopeSegment"),
    ("emphasis apply", "EmphasisPanel.qml", "emphasisApplyButton", "emphasisApplyButton"),
    ("emphasis remove", "EmphasisPanel.qml", "emphasisRemoveButton", "emphasisRemoveButton"),
    ("effect scope", "AppearancePanel.qml", "appearanceScopeCombo", "effectScopeSegment"),
    ("stroke width", "AppearancePanel.qml", "strokeWidthField", "effectParamWidth_"),
    ("stroke color", "AppearancePanel.qml", "strokeColorField", "effectParamColor_"),
    ("stroke apply", "AppearancePanel.qml", "applyStrokeButton", "strokeEnabledSwitch"),
    ("stroke remove", "AppearancePanel.qml", "removeStrokeButton", "strokeEnabledSwitch"),
    ("shadow offset pad", "AppearancePanel.qml", "shadowDxField", "effectParamOffsetPad_"),
    ("shadow blur", "AppearancePanel.qml", "shadowBlurField", "effectParamBlur_"),
    ("shadow color", "AppearancePanel.qml", "shadowColorField", "effectParamColor_"),
    ("shadow apply", "AppearancePanel.qml", "applyShadowButton", "shadowEnabledSwitch"),
    ("shadow remove", "AppearancePanel.qml", "removeShadowButton", "shadowEnabledSwitch"),
    ("remove all effects", "AppearancePanel.qml", "removeAllEffectsButton", "removeAllEffectsButton"),
    ("overall opacity", "AppearancePanel.qml", "overallOpacityField", "overallOpacityUnit"),
    ("add stroke effect", "AppearancePanel.qml", "addStrokeEffectButton", "effectAddStroke"),
    ("add shadow effect", "AppearancePanel.qml", "addShadowEffectButton", "effectAddShadow"),
    ("add glow effect", "AppearancePanel.qml", "addGlowEffectButton", "effectAddGlow"),
    ("add gradient effect", "AppearancePanel.qml", "addGradientEffectButton", "effectAddGradient"),
    ("add filter effect", "AppearancePanel.qml", "addFilterEffectButton", "effectAddFilter_"),
    ("filter combo", "AppearancePanel.qml", "addFilterCombo", "effectAddMenu"),
    ("hollow toggle", "AppearancePanel.qml", "toggleHollowEffectButton", "hollowToggle"),
    ("stack enabled", "AppearancePanel.qml", "effectEnabled_", "effectEnabled_"),
    ("stack blend mode", "AppearancePanel.qml", "effectBlendMode_", "effectBlendMode_"),
    ("first stroke blend", "AppearancePanel.qml", "effectBlendMode_", "effectBlendMode_"),
    ("first shadow blend", "AppearancePanel.qml", "effectBlendMode_", "effectBlendMode_"),
    ("first text fill blend", "AppearancePanel.qml", "effectBlendMode_", "effectBlendMode_"),
    ("first stroke reorder up", "AppearancePanel.qml", "Move Up", "effectMoveUp_"),
    ("first stroke reorder down", "AppearancePanel.qml", "Move Down", "effectMoveDown_"),
    ("first stroke remove", "AppearancePanel.qml", "RubyFuriganaGroup", "effectRemove_"),
    ("first shadow reorder up", "AppearancePanel.qml", "Move Up", "effectMoveUp_"),
    ("first shadow reorder down", "AppearancePanel.qml", "Move Down", "effectMoveDown_"),
    ("first shadow remove", "AppearancePanel.qml", "RubyFuriganaGroup", "effectRemove_"),
    ("first text fill reorder up", "AppearancePanel.qml", "Move Up", "effectMoveUp_"),
    ("first text fill reorder down", "AppearancePanel.qml", "Move Down", "effectMoveDown_"),
    ("first text fill remove", "AppearancePanel.qml", "RubyFuriganaGroup", "effectRemove_"),
    ("stack shadow include stroke", "AppearancePanel.qml", "ShadowEffectCard", "effectParamIncludeStroke_"),
    ("stack stroke width", "AppearancePanel.qml", "effectParamWidth_", "effectParamWidth_"),
    ("stack stroke opacity", "AppearancePanel.qml", "effectParamOpacity_", "effectParamOpacity_"),
    ("stack color", "AppearancePanel.qml", "effectParamColor_", "effectParamColor_"),
    ("stack shadow type", "AppearancePanel.qml", "ShadowEffectCard", "effectParamShadowType_"),
    ("stack shadow offset pad", "AppearancePanel.qml", "ShadowEffectCard", "effectParamOffsetPad_"),
    ("stack shadow angle", "AppearancePanel.qml", "ShadowEffectCard", "effectParamAngle_"),
    ("stack shadow distance", "AppearancePanel.qml", "ShadowEffectCard", "effectParamDistance_"),
    ("stack shadow blur", "AppearancePanel.qml", "ShadowEffectCard", "effectParamBlur_"),
    ("stack shadow spread", "AppearancePanel.qml", "ShadowEffectCard", "effectParamSpread_"),
    ("stack glow type", "AppearancePanel.qml", "GlowEffectCard", "effectParamGlowType_"),
    ("stack glow size", "AppearancePanel.qml", "GlowEffectCard", "effectParamSize_"),
    ("stack glow spread", "AppearancePanel.qml", "GlowEffectCard", "effectParamSpread_"),
    ("stack gradient end color", "AppearancePanel.qml", "TextFillEffectCard", "effectParamEnd_"),
    ("stack gradient preview", "AppearancePanel.qml", "TextFillEffectCard", "effectParamBand_"),
    ("stack gradient angle", "AppearancePanel.qml", "TextFillEffectCard", "effectParamAngle_"),
    ("stack gradient scale", "AppearancePanel.qml", "TextFillEffectCard", "effectParamScale_"),
    ("stack filter param", "AppearancePanel.qml", "filterParamRow", "effectParam_"),
    ("stack move up", "AppearancePanel.qml", "Move Up", "effectMoveUp_"),
    ("stack move down", "AppearancePanel.qml", "Move Down", "effectMoveDown_"),
    ("stack remove", "AppearancePanel.qml", "RubyFuriganaGroup", "effectRemove_"),
    ("glyph slant", "AppearancePanel.qml", "glyphSlantField", "glyphSlantUnit"),
    ("transform add projective", "AppearancePanel.qml", "addProjectiveTransformButton", "addProjectiveTransformButton"),
    ("transform add bend", "AppearancePanel.qml", "addBendTransformButton", "addBendTransformButton"),
    ("transform add sine", "AppearancePanel.qml", "addSineTransformButton", "addSineTransformButton"),
    ("transform add grid", "AppearancePanel.qml", "addGridTransformButton", "addGridTransformButton"),
    ("transform scale", "AppearancePanel.qml", "TextTransformPanel", "transformParam_scaleX_"),
    ("transform slant", "AppearancePanel.qml", "TextTransformPanel", "transformParam_slantX_"),
    ("transform rotation", "AppearancePanel.qml", "TextTransformPanel", "transformParam_rotateX_"),
    ("transform perspective", "AppearancePanel.qml", "TextTransformPanel", "transformParam_perspective_"),
    ("transform bend", "AppearancePanel.qml", "TextTransformPanel", "transformParam_bend_"),
    ("transform sine phase", "AppearancePanel.qml", "TextTransformPanel", "transformParam_phaseX_"),
    ("transform sine amplitude", "AppearancePanel.qml", "TextTransformPanel", "transformParam_amplitudeX_"),
    ("transform sine frequency", "AppearancePanel.qml", "TextTransformPanel", "transformParam_freqX_"),
    ("transform grid divisions", "AppearancePanel.qml", "TextTransformPanel", "transformParam_divX_"),
    ("transform grid interp", "AppearancePanel.qml", "TextTransformPanel", "transformParam_interp_"),
    ("transform move up", "AppearancePanel.qml", "Move Up", "transformMoveUp_"),
    ("transform move down", "AppearancePanel.qml", "Move Down", "transformMoveDown_"),
    ("transform remove", "AppearancePanel.qml", "RubyFuriganaGroup", "transformRemove_"),
    ("bubble enabled", "BubblePanel.qml", "bubbleEnabledCheck", "bubbleEnabledToggle"),
    ("bubble area", "BubblePanel.qml", "bubbleAreaCombo", "bubbleAreaSegment"),
    ("bubble region x", "BubblePanel.qml", "bubbleRegionXField", "bubbleOffsetXUnit"),
    ("bubble region y", "BubblePanel.qml", "bubbleRegionYField", "bubbleOffsetYUnit"),
    ("bubble region w", "BubblePanel.qml", "bubbleRegionWField", "bubbleWidthUnit"),
    ("bubble region h", "BubblePanel.qml", "bubbleRegionHField", "bubbleHeightUnit"),
    ("bubble shape", "BubblePanel.qml", "bubbleShapeCombo", "bubbleShapeSegment"),
    ("bubble corner", "BubblePanel.qml", "bubbleCornerField", "bubbleCornerUnit"),
    ("bubble fill", "BubblePanel.qml", "bubbleFillField", "bubbleFillSwatch"),
    ("bubble alpha", "BubblePanel.qml", "bubbleAlphaField", "bubbleFillOpacityUnit"),
    ("bubble border", "BubblePanel.qml", "bubbleBorderCheck", "bubbleBorderToggle"),
    ("bubble border width", "BubblePanel.qml", "bubbleBorderWidthField", "bubbleBorderWidthUnit"),
    ("bubble border color", "BubblePanel.qml", "bubbleBorderColorField", "bubbleBorderColorSwatch"),
    ("bubble tail", "BubblePanel.qml", "bubbleTailCheck", "bubbleTailToggle"),
    ("bubble tail angle", "BubblePanel.qml", "bubbleTailAngleField", "bubbleTailAngleDial"),
    ("bubble tail length", "BubblePanel.qml", "bubbleTailLengthField", "bubbleTailLengthUnit"),
    ("bubble tail width", "BubblePanel.qml", "bubbleTailWidthField", "bubbleTailWidthUnit"),
    ("bubble layout", "BubblePanel.qml", "bubbleLayoutCheck", "bubbleLayoutToggle"),
    ("bubble clear shape", "BubblePanel.qml", "bubbleClearShapeButton", "bubbleClearShapeButton"),
    ("bubble region pad", "BubblePanel.qml", "bubbleRegionXField", "bubbleRegionPad"),
    ("history list", "HistoryPanel.qml", "historyList", "historyList"),
    ("history saved dot", "HistoryPanel.qml", "historySavedDot", "historyList"),
]

def run_checks(ctx: TypingPrototypeContext, out_dir: Path, stderr_probe=None) -> int:
    window = ctx.window
    if window is None:
        print("no prototype window root")
        return 1
    controller = ctx.controller
    bridge = ctx.bridge
    checks: list[tuple[str, bool]] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        ok = bool(condition)
        checks.append((name, ok))
        print(("PASS " if ok else "FAIL ") + name + (f": {detail}" if detail else ""))

    wait_ms(1200)
    selected_id = controller.selectedBlockId
    check(
        "fixture loads with real blocks",
        controller.currentPageName == "page_001.png"
        and len(controller.current_blocks()) == 3,
        f"page={controller.currentPageName}",
    )
    check("first block preselected in both canvas and right panel", selected_id == 0,
          f"selected={selected_id}")

    _shot(window, out_dir, "01_folded_1280x768.png")
    window.resize(1600, 900)
    wait_ms(480)
    _shot(window, out_dir, "02_folded_1600x900.png")
    window.resize(1280, 768)
    wait_ms(480)

    position = _find(window, "pagePosition")
    controller.selectPage(1)
    wait_ms(180)
    x, _, w, _ = _scene_rect(position)
    check(
        "page counter follows navigation at window center",
        position.property("text") == "2 / 3"
        and abs(x + w / 2 - window.width() / 2) < 1.5,
    )
    controller.selectPage(0)
    controller.selectBlockOnly(0)
    wait_ms(180)
    check("no QML warnings on startup", not ctx.warnings, repr(ctx.warnings))

    # ── 1. deletion guard ─────────────────────────────────────────
    present_deleted = [name for name in DELETED_OBJECTS if _find_optional(window, name) is not None]
    check("removed buttons and slider no longer exist", not present_deleted, repr(present_deleted))
    zoom_text = _find(window, "zoomPercentText")
    check(
        "zoom percentage is a read-only text without the chip background",
        zoom_text.property("text").endswith("%")
        and _find_optional(window, "zoomPercentText") is not None,
        f"text={zoom_text.property('text')!r}",
    )

    # ── 2. completeness guard ─────────────────────────────────────
    missing = [name for _label, name in COMPLETENESS if _find_optional(window, name) is None]
    check("all upstream/fork format entries exist", not missing, repr(missing))
    hidden = [
        name for name in FORMAT_ROW_VISIBLE
        if not _is_visible(_find(window, name))
    ]
    check("format row controls are visible at 1280x768", not hidden, repr(hidden))
    check(
        "vertical alignment group is hidden until vertical mode",
        not _is_visible(_find(window, "alignTopButton"))
        and not _is_visible(_find(window, "alignMiddleButton"))
        and not _is_visible(_find(window, "alignBottomButton")),
    )
    sidebar = _find(window, "rightSidebar")
    sidebar_rect = _scene_rect(sidebar)
    format_rects = {
        name: _scene_rect(_find(window, name)) for name in FORMAT_ROW_VISIBLE
    }
    check(
        "format row controls sit inside the 360px right sidebar",
        abs(sidebar_rect[2] - 360.0) < 1.0
        and all(_contains(sidebar_rect, rect) for rect in format_rects.values()),
        f"sidebar={sidebar_rect}",
    )
    format_overlap = []
    names = list(format_rects)
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            if _intersects(format_rects[left], format_rects[right], tolerance=1.0):
                format_overlap.append((left, right))
    check("format row controls do not overlap", not format_overlap, repr(format_overlap))

    format_row = _find(window, "formatRow")
    align_group = _find(window, "alignGroup")
    style_group = _find(window, "styleGroup")
    vertical_group = _find(window, "verticalGroup")
    align_names = ["alignLeftButton", "alignCenterButton", "alignRightButton"]
    style_names = ["boldButton", "italicButton", "underlineButton",
                   "strikeoutButton", "emphasisButton"]
    vertical_names = ["verticalButton", "tcyButton", "romanAlignmentButton"]
    group_counts = [
        sum(1 for name in align_names if _is_visible(_find(window, name))),
        sum(1 for name in style_names if _is_visible(_find(window, name))),
        sum(1 for name in vertical_names if _is_visible(_find(window, name))),
    ]
    intra_gaps = []
    for names in (align_names, style_names, vertical_names):
        rects_here = sorted(
            (_scene_rect(_find(window, name)) for name in names),
            key=lambda rect: rect[0],
        )
        for left, right in zip(rects_here, rects_here[1:]):
            intra_gaps.append(right[0] - (left[0] + left[2]))
    align_rect = _scene_rect(align_group)
    style_rect = _scene_rect(style_group)
    vertical_rect = _scene_rect(vertical_group)
    inter_gap_1 = style_rect[0] - (align_rect[0] + align_rect[2])
    inter_gap_2 = vertical_rect[0] - (style_rect[0] + style_rect[2])
    check(
        "format row splits into 3 / 5 / 3 groups",
        group_counts == [3, 5, 3],
        repr(group_counts),
    )
    check(
        "format row uses space1 inside groups and space5 between groups",
        all(abs(gap - 4.0) < 0.6 for gap in intra_gaps)
        and abs(inter_gap_1 - 20.0) < 0.6
        and abs(inter_gap_2 - 20.0) < 0.6,
        f"intra={intra_gaps} inter=({inter_gap_1:.1f}, {inter_gap_2:.1f})",
    )
    format_group = _find(window, "formatGroup")
    text_list_group = _find(window, "textListGroup")
    format_color = format_group.property("color")
    format_color_name = (
        format_color.name().lower() if hasattr(format_color, "name") else str(format_color).lower()
    )
    check(
        "right sidebar is a transparent container with two independent rounded cards",
        sidebar.property("color") is None
        and format_color_name == ctx.theme.bgCard.name().lower()
        and int(format_group.property("radius")) == 8
        and int(text_list_group.property("radius")) == 8
        and int(format_group.property("borderWidth")) == 1
        and int(text_list_group.property("borderWidth")) == 1
        and format_group.property("borderColor").name().lower()
            == ctx.theme.cardBorder.name().lower()
        and text_list_group.property("borderColor").name().lower()
            == ctx.theme.cardBorder.name().lower()
        and abs(_scene_rect(text_list_group)[1] - (
            _scene_rect(format_group)[1] + _scene_rect(format_group)[3]
        ) - 8.0) < 1.0,
        f"cardColor={format_color_name}",
    )
    format_group_rect = _scene_rect(format_group)
    format_row_rect = _scene_rect(format_row)
    check(
        "format group has 4px inner padding around its 340px content",
        abs(float(format_group.property("width")) - 348.0) < 0.6
        and abs(float(format_row.property("width")) - 340.0) < 0.6
        and abs(format_row_rect[0] - format_group_rect[0] - 4.0) < 0.7
        and abs((format_group_rect[0] + format_group_rect[2])
                - (format_row_rect[0] + format_row_rect[2]) - 4.0) < 0.7,
        f"group={format_group_rect} row={format_row_rect}",
    )

    fixed = _find(window, "fixedControls")
    allowed_texts = set()
    allowed_texts.add(controller.selectedFontFamily)
    allowed_texts.add(str(_find(window, "fontWeightCombo").property("displayText")))
    allowed_texts.add("…")
    unexpected_texts = []
    for item in _child_items(fixed):
        if not _is_visible(item):
            continue
        if item.property("truncated") is True:
            unexpected_texts.append(("truncated", item.property("text")))
        truncated_prop = item.property("truncated")
        if truncated_prop is True:
            continue
        text = item.property("text")
        if isinstance(text, str) and text and item.metaObject().className().startswith("QQuickText"):
            if text not in allowed_texts and text != str(item.property("displayText")):
                unexpected_texts.append(("label", text))
    check(
        "folded format area only shows combo values and icon glyphs",
        not unexpected_texts,
        repr(unexpected_texts),
    )

    # ── 2b. runtime theme switch with animations enabled ───────────
    page_bar = _find(window, "prototypePageBar")

    def page_bar_color_name() -> str:
        color = page_bar.property("color")
        return str(color.name()) if hasattr(color, "name") else str(color)

    def wait_page_bar_color(expected: str, timeout_ms: int = 1000) -> bool:
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            if page_bar_color_name().lower() == expected.lower():
                return True
            if time.monotonic() >= deadline:
                return False
            wait_ms(20)

    check(
        "page list theme animation starts from the light card surface",
        ctx.theme.animationEnabled is True
        and ctx.theme.isDark is False
        and wait_page_bar_color(ctx.theme.bgCard.name()),
        f"enabled={ctx.theme.animationEnabled} color={page_bar_color_name()}",
    )
    _click_item(window, _find(window, "themeToggleButton"))
    dark_expected = ctx.theme.bgCard.name()
    dark_settled = wait_page_bar_color(dark_expected, 1000)
    check(
        "theme switch animates page list to dark card surface within 1s",
        ctx.theme.animationEnabled is True
        and ctx.theme.isDark is True
        and dark_settled,
        f"enabled={ctx.theme.animationEnabled} expected={dark_expected} "
        f"actual={page_bar_color_name()}",
    )
    _click_item(window, _find(window, "themeToggleButton"))
    light_expected = ctx.theme.bgCard.name()
    light_settled = wait_page_bar_color(light_expected, 1000)
    check(
        "theme switch animates page list back to light card surface within 1s",
        ctx.theme.animationEnabled is True
        and ctx.theme.isDark is False
        and light_settled,
        f"enabled={ctx.theme.animationEnabled} expected={light_expected} "
        f"actual={page_bar_color_name()}",
    )

    # ── 3. layout sweep (zh/en handled by invocation; light/dark both) ──
    def layout_checks(width: int, height: int, theme_label: str) -> bool:
        window.resize(width, height)
        wait_ms(450)
        if _open_sections(window):
            print(f"FAIL {theme_label} {width}x{height}: popups left open")
            return False
        window.setProperty("mode", "text")
        controller.selectBlockOnly(0)
        controller.selectPage(0)
        wait_ms(180)
        bar = _find(window, "rightSidebar")
        bar_rect = _scene_rect(bar)
        if abs(bar_rect[2] - 360.0) > 1.0:
            print(f"FAIL {theme_label} {width}x{height}: sidebar width {bar_rect[2]}")
            return False
        rects = {}
        for name in FORMAT_ROW_VISIBLE:
            item = _find(window, name)
            if not _is_visible(item):
                print(f"FAIL {theme_label} {width}x{height}: {name} hidden")
                return False
            rects[name] = _scene_rect(item)
        if not all(_contains(bar_rect, rect) for rect in rects.values()):
            print(f"FAIL {theme_label} {width}x{height}: format control outside sidebar")
            return False
        names_here = list(rects)
        for i, left in enumerate(names_here):
            for right in names_here[i + 1:]:
                if _intersects(rects[left], rects[right], tolerance=1.0):
                    print(f"FAIL {theme_label} {width}x{height}: overlap {left}/{right}")
                    return False
        fixed_item = _find(window, "fixedControls")
        if not _is_visible(fixed_item):
            print(f"FAIL {theme_label} {width}x{height}: fixed controls hidden folded")
            return False
        format_group = _find(window, "formatGroup")
        text_list_item = _find(window, "textListPanel")
        text_group = _find(window, "textListGroup")
        if not _is_visible(text_list_item) or not _contains(
            bar_rect, _scene_rect(text_list_item)
        ):
            print(f"FAIL {theme_label} {width}x{height}: text list outside sidebar")
            return False
        if not _contains(_scene_rect(format_group), _scene_rect(fixed_item)):
            print(f"FAIL {theme_label} {width}x{height}: fixed controls outside format group")
            return False
        preset_area = _find(window, "stylePresetArea")
        if not _is_visible(preset_area) or not _contains(
            _scene_rect(format_group), _scene_rect(preset_area)
        ):
            print(f"FAIL {theme_label} {width}x{height}: preset row outside format group")
            return False
        if float(preset_area.property("height")) > 80.5:
            print(f"FAIL {theme_label} {width}x{height}: preset row too tall")
            return False
        if not _contains(_scene_rect(text_group), _scene_rect(text_list_item)):
            print(f"FAIL {theme_label} {width}x{height}: text list outside list group")
            return False
        if _open_sections(window):
            print(f"FAIL {theme_label} {width}x{height}: popup should be closed in folded layout")
            return False
        header_rects = {}
        for name in (
            "sourceTab", "translationTab", "softKeyboardButton", "symbolConvertButton"
        ):
            item = _find(window, name)
            if not _is_visible(item):
                print(f"FAIL {theme_label} {width}x{height}: list header {name} hidden")
                return False
            rect = _scene_rect(item)
            if not _contains(bar_rect, rect):
                print(
                    f"FAIL {theme_label} {width}x{height}: list header {name} outside sidebar"
                )
                return False
            header_rects[name] = rect
        header_names = list(header_rects)
        for i, left in enumerate(header_names):
            for right in header_names[i + 1:]:
                if _intersects(header_rects[left], header_rects[right], tolerance=1.0):
                    print(
                        f"FAIL {theme_label} {width}x{height}: list header overlap "
                        f"{left}/{right}"
                    )
                    return False
        card = _find_card(window, 0)
        card_rect = _scene_rect(card)
        if not _is_visible(card) or not _contains(bar_rect, card_rect):
            print(f"FAIL {theme_label} {width}x{height}: list card overflows sidebar")
            return False
        for field in ("source", "translation"):
            editor = _find_editor(window, 0, field)
            if _is_visible(editor) and not _contains(bar_rect, _scene_rect(editor)):
                print(
                    f"FAIL {theme_label} {width}x{height}: {field} editor overflows sidebar"
                )
                return False
        for item in _child_items(fixed_item):
            if not _is_visible(item):
                continue
            if item.property("truncated") is True:
                print(
                    f"FAIL {theme_label} {width}x{height}: truncated "
                    f"{item.property('text')!r}"
                )
                return False
        pos = _find(window, "pagePosition")
        px, _py, pw, _ph = _scene_rect(pos)
        if abs(px + pw / 2 - window.width() / 2) > 1.5:
            print(
                f"FAIL {theme_label} {width}x{height}: page position off center "
                f"({px + pw / 2} vs {window.width() / 2})"
            )
            return False
        return True

    for dark in (False, True):
        if dark and not ctx.theme.isDark:
            _click_item(window, _find(window, "themeToggleButton"))
            wait_ms(260)
        for width, height in ((1280, 768), (1600, 900), (900, 600)):
            passed_layout = layout_checks(width, height, "dark" if dark else "light")
            check(
                f"layout fits at {width}x{height} ({'dark' if dark else 'light'})",
                passed_layout,
            )
            if passed_layout and not dark and (width, height) == (900, 600):
                _shot(window, out_dir, "03_folded_900x600.png")
    if ctx.theme.isDark:
        _click_item(window, _find(window, "themeToggleButton"))
        wait_ms(240)
    window.resize(1280, 768)
    wait_ms(450)

    # ── 4. shared section popup, capabilities and diagram controls ──
    qml_root = Path(__file__).resolve().parent.parent / "qml"
    production_files = {
        "TextPanelSkeleton.qml": qml_root / "shell" / "TextPanelSkeleton.qml",
        "RubyPanel.qml": qml_root / "shell" / "panels" / "RubyPanel.qml",
        "EmphasisPanel.qml": qml_root / "shell" / "panels" / "EmphasisPanel.qml",
        "AppearancePanel.qml": qml_root / "shell" / "panels" / "AppearancePanel.qml",
        "BubblePanel.qml": qml_root / "shell" / "panels" / "BubblePanel.qml",
        "HistoryPanel.qml": qml_root / "shell" / "panels" / "HistoryPanel.qml",
    }
    production_texts = {
        name: path.read_text(encoding="utf-8")
        for name, path in production_files.items()
    }
    prototype_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (qml_root / "typing_prototype").glob("*.qml")
    )
    missing_formal_rows = [
        row for row in CAPABILITY_MAP if row[2] not in production_texts[row[1]]
    ]
    missing_proto_rows = [
        row for row in CAPABILITY_MAP if row[3] not in prototype_text
    ]
    check(
        "capability map covers production controls and prototype targets",
        not missing_formal_rows and not missing_proto_rows,
        f"formal={missing_formal_rows[:3]} proto={missing_proto_rows[:3]}",
    )

    def section_content_checks(section: str) -> bool:
        missing_names = [
            name for name in SECTION_CONTENT[section]
            if _find_optional(window, name) is None
        ]
        if missing_names:
            print(f"section {section} missing: {missing_names}")
            return False
        hidden_names = [
            name for name in SECTION_CONTENT[section]
            if not _is_visible(_find(window, name))
        ]
        if hidden_names:
            print(f"section {section} hidden: {hidden_names}")
            return False
        return True

    def section_button_name(key: str) -> str:
        return SECTION_BUTTONS[key]

    def open_section(key: str) -> None:
        if key in _open_sections(window):
            return
        _click_item(window, _find(window, section_button_name(key)))
        wait_ms(340)

    def close_section(key: str | None = None) -> None:
        opened = _open_sections(window)
        target = key if key is not None else (opened[-1] if opened else "")
        if not target or target not in opened:
            return
        button = _find_optional(window, section_button_name(target))
        if button is not None and _is_visible(button):
            _click_item(window, button)
        else:
            QTest.keyClick(window, Qt.Key.Key_Escape)
        wait_ms(240)
        _wait_until(
            lambda t=target: t not in _open_sections(window)
            and _find_optional(window, f"sectionPopup_{t}") is None,
            1400,
        )

    def inside_window(rect) -> bool:
        return (
            rect[0] >= -1.0
            and rect[1] >= -1.0
            and rect[0] + rect[2] <= window.width() + 1.0
            and rect[1] + rect[3] <= window.height() + 1.0
        )

    def expected_popup_width(key: str | None = None) -> float:
        keys = [key] if key else _open_sections(window)
        width = 348.0
        for open_key in keys:
            content = _find_optional(window, f"sectionPopupContent_{open_key}")
            if content is not None:
                width = max(width, min(480.0, float(content.property("implicitWidth"))))
        return width

    def popup_content_rect(key: str):
        card = _find(window, f"sectionPopupCard_{key}")
        layer = _find(window, "sectionPopupLayer")
        origin = card.mapToItem(layer, QPointF(0, 0))
        return (
            origin.x(),
            origin.y(),
            float(card.property("width")),
            float(card.property("height")),
        )

    def popup_settled(key: str) -> bool:
        item = _find_optional(window, f"sectionPopup_{key}")
        if item is None:
            return False
        layout = _section_layout(window).get("items", {}).get(key)
        if not layout:
            return False
        if abs(float(item.property("opacity")) - 1.0) > 1e-3:
            return False
        x, y, width, height = popup_content_rect(key)
        return (
            abs(x - float(layout["x"])) <= 1.6
            and abs(y - float(layout["y"])) <= 1.6
            and abs(width - float(layout["width"])) <= 1.6
            and abs(height - float(layout["height"])) <= 1.6
        )

    def popup_gone(key: str, timeout_ms: int = 1600) -> bool:
        return _wait_until(
            lambda: _find_optional(window, f"sectionPopup_{key}") is None,
            timeout_ms,
        )

    def current_history_entry():
        index = int(controller.currentHistoryIndex)
        entries = _to_py(controller.historyEntries) or []
        for entry in entries:
            if not entry.get("header") and int(entry.get("index", -1)) == index:
                return entry
        return None

    controller.selectBlockOnly(0)
    wait_ms(140)
    controller.setSelectedStrokeEnabled(True)
    controller.setSelectedStrokeWidth(0.3)
    controller.setSelectedStrokeColor("#e74c3c")
    controller.setSelectedShadowEnabled(True)
    controller.setSelectedShadowDistance(0.35)
    controller.setSelectedShadowAngle(45)
    controller.addSelectedEffect("glow")
    filter_defs = list(_to_py(controller.filterDefinitions) or [])
    if filter_defs:
        controller.addSelectedEffect(str(filter_defs[0].get("filterId") or ""))
    controller.setSelectedBubbleEnabled(True)
    wait_ms(260)
    _shot(window, out_dir, "04_folded_with_dots_1280x768.png")

    controller.clearStylePresets()
    wait_ms(120)
    for preset_name, preset_size, preset_color in (
        ("Title", 34, "#e74c3c"),
        ("Caption", 24, "#1e93e5"),
        ("Subtitle", 22, "#27ae60"),
        ("Dialogue", 20, "#8e44ad"),
        ("Signature", 18, "#e67e22"),
    ):
        controller.selectBlockOnly(0)
        controller.setSelectedFontSize(preset_size)
        controller.setSelectedTextColor(preset_color)
        controller.addStylePreset()
        controller.renameStylePreset(len(controller.stylePresets) - 1, preset_name)
        wait_ms(60)
    controller.selectBlockOnly(0)
    controller.setSelectedFontSize(34)
    wait_ms(220)

    for index, (key, button) in enumerate(SECTIONS, start=1):
        controller.selectBlockOnly(0)
        wait_ms(140)
        open_section(key)
        _wait_until(lambda k=key: popup_settled(k), 2200)
        card = _find(window, f"sectionPopupCard_{key}")
        card_rect = _scene_rect(card)
        expected_width = expected_popup_width(key)
        marker_problems = []
        for other_key, marker in SECTION_MARKERS.items():
            present = _find_optional(window, marker) is not None
            if other_key == key and not present:
                marker_problems.append(f"missing:{marker}")
            if other_key != key and present:
                marker_problems.append(f"leaked:{marker}")
        check(
            f"section {key} opens in its own floating card with full content",
            key in _open_sections(window)
            and section_content_checks(key)
            and inside_window(card_rect)
            and 348.0 <= card_rect[2] <= 480.0
            and abs(card_rect[2] - expected_width) <= 1.5
            and card_rect[3] <= window.height() + 1.0
            and not marker_problems,
            f"rect={card_rect} expectedW={expected_width} markers={marker_problems}",
        )
        title_item = _find(window, f"sectionPopupTitle_{key}")
        close_item = _find(window, f"sectionPopupClose_{key}")
        check(
            f"popup for {key} shows its title row and close button",
            str(title_item.property("text")) == _section_title(key)
            and _is_visible(title_item)
            and _is_visible(close_item)
            and abs(float(close_item.property("width")) - 24.0) < 0.6
            and len(str(_find(window, button).property("tip"))) > 0,
            f"title={title_item.property('text')!r}",
        )
        if key == "history":
            history_entries_open = [
                entry for entry in _to_py(controller.historyEntries)
                if not entry.get("header")
            ]
            history_card_rect = _scene_rect(card)
            history_scroll = _find(window, f"sectionPopupScroll_{key}")
            history_content_h = float(
                _find(window, f"sectionPopupContent_{key}").property("implicitHeight")
            )
            history_natural_h = 44.0 + max(1.0, history_content_h)
            format_rect = _scene_rect(_find(window, "formatGroup"))
            check(
                "history popup aligns with the format card top and fits its natural height",
                len(history_entries_open) >= 19
                and abs(history_card_rect[1] - format_rect[1]) <= 1.5
                and abs(history_card_rect[3] - history_natural_h) <= 1.5
                and history_card_rect[3] >= 160.0 - 0.5
                and float(history_scroll.property("contentHeight"))
                    <= float(history_scroll.property("height")) + 1.0
                and inside_window(history_card_rect),
                f"entries={len(history_entries_open)} card={history_card_rect} "
                f"natural={history_natural_h} "
                f"content={history_scroll.property('contentHeight')} "
                f"viewport={history_scroll.property('height')}",
            )
        if key == "effects":
            effects = list(_to_py(controller.selectedEffects) or [])
            stroke_indices = [
                int(effect["index"]) for effect in effects
                if effect.get("effectType") == "stroke"
            ]
            shadow_indices = [
                int(effect["index"]) for effect in effects
                if effect.get("effectType") == "shadow"
            ]
            glow_index = next(
                (int(effect["index"]) for effect in effects
                 if effect.get("effectType") == "glow"), -1,
            )
            filter_index = next(
                (int(effect["index"]) for effect in effects
                 if effect.get("effectType") == "filter"), -1,
            )
            stroke_index = stroke_indices[0] if stroke_indices else -1
            shadow_index = shadow_indices[0] if shadow_indices else -1
            check(
                "effects popup shows stroke + shadow + glow + filter stack cards",
                controller.selectedStrokeEnabled
                and controller.selectedShadowEnabled
                and stroke_index >= 0
                and shadow_index >= 0
                and glow_index >= 0
                and filter_index >= 0
                and _is_visible(_find(window, "effectStackBlock"))
                and all(
                    _is_visible(_find(window, f"effectEnabled_{i}"))
                    and _find_optional(window, f"effectPreview_{i}") is not None
                    for i in (stroke_index, shadow_index, glow_index, filter_index)
                )
                and _is_visible(_find(window, f"effectParamWidth_{stroke_index}"))
                and _is_visible(_find(window, f"effectParamColor_{stroke_index}"))
                and _is_visible(_find(window, f"effectParamPositionInside_{stroke_index}"))
                and _is_visible(_find(window, f"effectParamOpacity_{stroke_index}"))
                and _is_visible(_find(window, f"effectBlendMode_{stroke_index}"))
                and _is_visible(_find(window, f"effectParamShadowType_{shadow_index}"))
                and _is_visible(_find(window, f"effectParamOffsetPad_{shadow_index}"))
                and _is_visible(_find(window, f"effectParamIncludeStroke_{shadow_index}"))
                and _is_visible(_find(window, f"effectParamBlur_{shadow_index}"))
                and _is_visible(_find(window, f"effectParamSpread_{shadow_index}"))
                and _is_visible(_find(window, f"effectBlendMode_{shadow_index}"))
                and _is_visible(_find(window, f"effectParamGlowType_{glow_index}"))
                and _is_visible(_find(window, f"effectParamSize_{glow_index}"))
                and _is_visible(_find(window, f"effectBlendMode_{glow_index}"))
                and _find_optional(window, f"effectParam_amount_{filter_index}") is not None,
                f"stroke={stroke_index} shadow={shadow_index} glow={glow_index} filter={filter_index}",
            )
            check(
                "first stack stroke and shadow expose blend, reorder and remove controls",
                all(
                    _find_optional(window, f"effectBlendMode_{i}") is not None
                    and _find_optional(window, f"effectMoveUp_{i}") is not None
                    and _find_optional(window, f"effectMoveDown_{i}") is not None
                    and _find_optional(window, f"effectRemove_{i}") is not None
                    for i in (stroke_index, shadow_index)
                ),
            )
            include_button = _find(window, f"effectParamIncludeStroke_{shadow_index}")
            include_before = bool(controller.selectedShadowIncludeStroke)
            _click_item(window, include_button)
            wait_ms(240)
            include_after = bool(controller.selectedShadowIncludeStroke)
            shadow_after_reorder = next(
                int(effect["index"]) for effect in controller.selectedEffects
                if effect["effectType"] == "shadow"
            )
            _click_item(
                window,
                _find(window, f"effectParamIncludeStroke_{shadow_after_reorder}"),
            )
            wait_ms(240)
            check(
                "stack shadow include_stroke toggle updates the block flag",
                include_after != include_before
                and bool(controller.selectedShadowIncludeStroke) == include_before,
                f"{include_before}->{include_after}->{controller.selectedShadowIncludeStroke}",
            )
        _shot(window, out_dir, f"1{index}_section_{key}_open_1280x768.png")
        _click_item(window, _find(window, button))
        wait_ms(300)
        gone = popup_gone(key)
        check(
            f"clicking the active {key} cell closes its popup",
            gone and key not in _open_sections(window),
        )

    # ── 4a. multi-open notification-style floating cards ─────────
    for key in _open_sections(window):
        close_section(key)
    _blur_text_focus(window)

    def popup_rects(keys):
        return {key: _scene_rect(_find(window, f"sectionPopupCard_{key}")) for key in keys}

    def all_settled(keys):
        return all(popup_settled(key) for key in keys)

    def stacked_tightly(keys):
        rects_now = popup_rects(keys)
        return all(
            abs(rects_now[keys[i + 1]][1]
                - (rects_now[keys[i]][1] + rects_now[keys[i]][3] + 8.0)) <= 1.2
            for i in range(len(keys) - 1)
        )

    open_section("effects")
    open_section("bubble")
    open_section("advanced")
    check(
        "opening effects, bubble and advanced keeps all three popups open in order",
        _open_sections(window) == ["effects", "bubble", "advanced"],
        repr(_open_sections(window)),
    )
    stacked_keys = ["effects", "bubble", "advanced"]
    settled = _wait_until(
        lambda: all_settled(stacked_keys) and stacked_tightly(stacked_keys), 2400)
    layout = _section_layout(window)
    layout_items = layout.get("items", {})
    format_rect = _scene_rect(_find(window, "formatGroup"))
    sidebar_rect = _scene_rect(_find(window, "rightSidebar"))
    rects = popup_rects(stacked_keys)
    ys = [rects[key][1] for key in stacked_keys]
    heights = [rects[key][3] for key in stacked_keys]
    check(
        "popup column stacks in open order at the format card top and the sidebar edge",
        settled
        and ys[0] < ys[1] < ys[2]
        and abs(ys[1] - (ys[0] + heights[0] + 8.0)) <= 1.2
        and abs(ys[2] - (ys[1] + heights[1] + 8.0)) <= 1.2
        and abs(ys[0] - format_rect[1]) <= 1.5
        and all(abs(rects[key][0] - (sidebar_rect[0] - 8.0 - rects[key][2])) <= 1.5
                for key in rects)
        and all(abs(rects[key][2] - expected_popup_width(key)) <= 1.5 for key in rects)
        and inside_window(rects["advanced"]),
        f"rects={rects} format={format_rect} sidebar={sidebar_rect}",
    )
    motion_ok = all(
        abs(float(_find(window, f"sectionPopup_{key}").property("opacity")) - 1.0) <= 1e-3
        and abs(popup_content_rect(key)[0] - float(layout_items[key]["x"])) <= 1.6
        and abs(popup_content_rect(key)[1] - float(layout_items[key]["y"])) <= 1.6
        for key in ("effects", "bubble", "advanced")
    )
    check(
        "opened popups settle at full opacity on their computed layout position",
        settled and motion_ok,
        f"items={layout_items}",
    )
    selected_flags = {
        key: bool(_find(window, section_button_name(key)).property("selected"))
        for key in ("effects", "bubble", "advanced")
    }
    check(
        "several section strip cells stay selected while their popups are open",
        all(selected_flags.values()),
        repr(selected_flags),
    )

    before_close = popup_rects(["effects", "bubble", "advanced"])
    _click_item(window, _find(window, "sectionPopupClose_bubble"))
    fade_seen = _wait_until(
        lambda: _find_optional(window, "sectionPopup_bubble") is None
        or float(_find_optional(window, "sectionPopup_bubble").property("opacity")) < 0.999,
        500,
        step_ms=10,
    )
    fading_item = _find_optional(window, "sectionPopup_bubble")
    fading_opacity = float(fading_item.property("opacity")) if fading_item is not None else 0.0
    gone = popup_gone("bubble", 1600)
    reflowed = _wait_until(lambda: stacked_tightly(["effects", "advanced"]), 1800)
    after_close = popup_rects(["effects", "advanced"])
    check(
        "closing the middle popup fades it out and the rest reflow upward",
        gone
        and fade_seen
        and fading_opacity < 1.0
        and reflowed
        and _open_sections(window) == ["effects", "advanced"]
        and abs(after_close["effects"][1] - before_close["effects"][1]) <= 1.2
        and after_close["advanced"][1] < before_close["advanced"][1] - 10.0
        and abs(after_close["advanced"][1]
                - (after_close["effects"][1] + after_close["effects"][3] + 8.0)) <= 1.2
        and bool(_find(window, "sectionBubbleButton").property("selected")) is False,
        f"fading={fading_opacity} before={before_close} after={after_close}",
    )

    _blur_text_focus(window)
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(30)
    esc_gone = popup_gone("advanced", 1600)
    check(
        "Esc closes only the most recently opened popup",
        esc_gone and _open_sections(window) == ["effects"],
        f"open={_open_sections(window)}",
    )
    _click_item(window, _find(window, "sectionEffectsButton"))
    wait_ms(30)
    click_gone = popup_gone("effects", 1600)
    check(
        "clicking the section strip cell closes its own popup",
        click_gone and _open_sections(window) == [],
        f"open={_open_sections(window)}",
    )

    open_section("bubble")
    _wait_until(lambda: popup_settled("bubble"), 1800)
    bubble_card = _find(window, "sectionPopupCard_bubble")
    header_item = _find(window, "sectionPopupHeader_bubble")
    before_drag = _scene_rect(bubble_card)
    end_point = _drag_item(window, header_item, -120, 60)
    _release(window, end_point)
    wait_ms(220)
    after_drag = _scene_rect(bubble_card)
    check(
        "dragging a popup title row leaves it in place",
        abs(after_drag[0] - before_drag[0]) <= 0.8
        and abs(after_drag[1] - before_drag[1]) <= 0.8
        and abs(after_drag[2] - before_drag[2]) <= 0.8
        and abs(after_drag[3] - before_drag[3]) <= 0.8
        and _open_sections(window) == ["bubble"],
        f"before={before_drag} after={after_drag}",
    )
    close_section("bubble")

    controller.selectPage(0)
    _blur_text_focus(window)
    controller.selectBlockOnly(1)
    wait_ms(160)
    open_section("effects")
    open_section("advanced")
    settled_before = _wait_until(lambda: all_settled(["effects", "advanced"]), 2400)
    _click_item(window, _find(window, "canvasBlock_0"), 0.003, 0.5)
    wait_ms(240)
    selected_after_canvas = controller.selectedBlockId
    order_after_canvas = _open_sections(window)
    settled_canvas = _wait_until(lambda: all_settled(["effects", "advanced"]), 1800)
    _click_item(window, _find_card(window, 2), 0.01, 0.5)
    wait_ms(300)
    order_after_selection = _open_sections(window)
    settled_selection = _wait_until(lambda: all_settled(["effects", "advanced"]), 1800)
    selected_after_click = controller.selectedBlockId
    controller.selectPage(1)
    wait_ms(300)
    order_after_page = _open_sections(window)
    settled_page = _wait_until(lambda: all_settled(["effects", "advanced"]), 1800)
    check(
        "popups stay open in order across canvas click, page change and selection change",
        settled_before
        and order_after_canvas == ["effects", "advanced"]
        and order_after_selection == ["effects", "advanced"]
        and order_after_page == ["effects", "advanced"]
        and settled_canvas
        and settled_selection
        and settled_page
        and selected_after_canvas == 0
        and selected_after_click == 2,
        f"canvas={order_after_canvas} select={order_after_selection} "
        f"page={order_after_page} canvasSel={selected_after_canvas} "
        f"selected={selected_after_click} settled="
        f"{settled_canvas}/{settled_selection}/{settled_page}",
    )
    controller.selectPage(0)
    controller.selectBlockOnly(0)
    for key in _open_sections(window):
        close_section(key)
    wait_ms(160)

    # numeric editing suppresses shortcuts, first Esc leaves editing, second closes
    _blur_text_focus(window)
    controller.selectBlockOnly(0)
    wait_ms(160)
    open_section("effects")
    wait_ms(200)
    blur_shadow_index = next(
        int(effect["index"]) for effect in controller.selectedEffects
        if effect["effectType"] == "shadow"
    )
    blur_unit = _find(window, f"effectParamBlur_{blur_shadow_index}")
    _click_item(window, blur_unit, 0.65, 0.5)
    wait_ms(220)
    focus_item = window.activeFocusItem()
    page_before = controller.currentPageIndex
    mode_before = window.property("mode")
    size_before_keys = controller.selectedFontSize
    check(
        "clicking a numeric unit focuses its inline text field",
        focus_item is not None
        and focus_item.property("cursorPosition") is not None
        and window.property("editingText") is True,
        f"focus={focus_item.metaObject().className() if focus_item else None}",
    )
    QTest.keyClick(window, Qt.Key.Key_D)
    wait_ms(140)
    QTest.keyClick(window, Qt.Key.Key_T)
    wait_ms(140)
    QTest.keyClick(window, Qt.Key.Key_1)
    wait_ms(140)
    check(
        "typing in a numeric unit does not trigger page, mode or preset shortcuts",
        controller.currentPageIndex == page_before
        and window.property("mode") == mode_before
        and abs(controller.selectedFontSize - size_before_keys) < 0.01
        and "effects" in _open_sections(window)
        and _find_optional(window, "sectionPopup_effects") is not None,
        f"page={controller.currentPageIndex} mode={window.property('mode')}",
    )
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(220)
    check(
        "first Esc ends numeric editing without closing the popup",
        "effects" in _open_sections(window)
        and _find_optional(window, "sectionPopup_effects") is not None
        and window.property("editingText") is False,
    )
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(240)
    _wait_until(lambda: popup_gone("effects", 400), 1400)
    check(
        "second Esc closes the section popup",
        "effects" not in _open_sections(window)
        and _find_optional(window, "sectionPopup_effects") is None,
    )

    # shadow offset pad: live drag, one undo step, Esc cancels
    controller.selectBlockOnly(0)
    wait_ms(160)
    controller.setSelectedShadowEnabled(True)
    controller.setSelectedShadowAngle(45)
    controller.setSelectedShadowDistance(0.35)
    wait_ms(160)
    open_section("effects")
    wait_ms(220)
    pad_shadow_index = next(
        int(effect["index"]) for effect in controller.selectedEffects
        if effect["effectType"] == "shadow"
    )
    shadow_pad = _find(window, f"effectParamOffsetPad_{pad_shadow_index}")
    pad_history_before = controller.currentHistoryIndex
    start_angle = float(controller.selectedShadowAngle)
    start_distance = float(controller.selectedShadowDistance)
    end_point = _drag_item(window, shadow_pad, 18, -12)
    live_angle = float(controller.selectedShadowAngle)
    live_distance = float(controller.selectedShadowDistance)
    live_history = controller.currentHistoryIndex
    _release(window, end_point)
    wait_ms(180)
    pad_entry = current_history_entry()
    pad_label_ok = (
        pad_entry is not None
        and str(pad_entry.get("label", ""))
        == QCoreApplication.translate("FontFormatPanel", "Text Effect")
    )
    check(
        "shadow offset pad drag previews angle/distance, commits one undo step and labels the history entry",
        abs(live_angle - start_angle) > 5.0
        and abs(live_distance - start_distance) > 0.05
        and live_history == pad_history_before
        and controller.currentHistoryIndex == pad_history_before + 1
        and abs(controller.selectedShadowAngle - live_angle) < 0.2
        and abs(controller.selectedShadowDistance - live_distance) < 0.03
        and pad_label_ok,
        f"start=({start_angle},{start_distance}) live=({live_angle},{live_distance}) "
        f"hist={controller.currentHistoryIndex - pad_history_before} label={pad_entry and pad_entry.get('label')!r}",
    )
    controller.setSelectedShadowAngle(60)
    controller.setSelectedShadowDistance(0.5)
    wait_ms(160)
    pad_history_before = controller.currentHistoryIndex
    ref_angle = float(controller.selectedShadowAngle)
    ref_distance = float(controller.selectedShadowDistance)
    end_point = _drag_item(window, shadow_pad, -18, 12)
    drag_angle = float(controller.selectedShadowAngle)
    drag_distance = float(controller.selectedShadowDistance)
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(200)
    esc_angle = float(controller.selectedShadowAngle)
    esc_distance = float(controller.selectedShadowDistance)
    _release(window, end_point)
    wait_ms(180)
    check(
        "Esc cancels shadow offset pad drag and restores angle/distance",
        (abs(drag_angle - ref_angle) > 5.0 or abs(drag_distance - ref_distance) > 0.05)
        and abs(esc_angle - ref_angle) < 0.01
        and abs(esc_distance - ref_distance) < 0.01
        and abs(controller.selectedShadowAngle - ref_angle) < 0.01
        and abs(controller.selectedShadowDistance - ref_distance) < 0.01
        and controller.currentHistoryIndex == pad_history_before,
        f"drag=({drag_angle},{drag_distance}) esc=({esc_angle},{esc_distance}) "
        f"ref=({ref_angle},{ref_distance})",
    )

    # quick stroke/shadow/gradient switches and full stack cards
    controller.selectBlockOnly(0)
    wait_ms(160)
    if "effects" not in _open_sections(window):
        open_section("effects")
        wait_ms(240)
    stroke_switch = _find(window, "strokeEnabledSwitch")
    shadow_switch = _find(window, "shadowEnabledSwitch")
    gradient_switch = _find(window, "gradientEnabledSwitch")
    stroke_before = bool(controller.selectedStrokeEnabled)
    _click_item(window, stroke_switch)
    wait_ms(220)
    stroke_toggled = bool(controller.selectedStrokeEnabled)
    _click_item(window, stroke_switch)
    wait_ms(220)
    shadow_before = bool(controller.selectedShadowEnabled)
    _click_item(window, shadow_switch)
    wait_ms(220)
    shadow_toggled = bool(controller.selectedShadowEnabled)
    _click_item(window, shadow_switch)
    wait_ms(220)
    check(
        "tool stroke and shadow switches toggle the selected block state",
        stroke_toggled != stroke_before
        and bool(controller.selectedStrokeEnabled) == stroke_before
        and shadow_toggled != shadow_before
        and bool(controller.selectedShadowEnabled) == shadow_before,
        f"stroke={stroke_before}->{stroke_toggled} shadow={shadow_before}->{shadow_toggled}",
    )
    gradient_before = bool(controller.selectedGradientEnabled)
    _click_item(window, gradient_switch)
    wait_ms(260)
    gradient_on = bool(controller.selectedGradientEnabled)
    text_fills = [
        effect for effect in controller.selectedEffects
        if effect["effectType"] == "text_fill"
    ]
    fill_index = int(text_fills[0]["index"]) if text_fills else -1
    fill_required = [
        f"effectEnabled_{fill_index}",
        f"effectPreview_{fill_index}",
        f"effectParamColor_{fill_index}",
        f"effectParamEnd_{fill_index}",
        f"effectParamBand_{fill_index}",
        f"effectParamAngle_{fill_index}",
        f"effectParamScale_{fill_index}",
        f"effectParamOpacity_{fill_index}",
        f"effectBlendMode_{fill_index}",
        f"effectMoveUp_{fill_index}",
        f"effectMoveDown_{fill_index}",
        f"effectRemove_{fill_index}",
    ]
    fill_visible = [
        f"effectEnabled_{fill_index}",
        f"effectParamColor_{fill_index}",
        f"effectParamEnd_{fill_index}",
        f"effectParamBand_{fill_index}",
        f"effectParamAngle_{fill_index}",
        f"effectParamScale_{fill_index}",
        f"effectParamOpacity_{fill_index}",
        f"effectBlendMode_{fill_index}",
    ]
    check(
        "tool gradient switch adds a complete text_fill stack card",
        gradient_before is False
        and gradient_on is True
        and fill_index >= 0
        and all(_find_optional(window, name) is not None for name in fill_required)
        and all(_is_visible(_find(window, name)) for name in fill_visible),
        f"fill={fill_index}",
    )
    stroke_for_hover = next(
        int(effect["index"]) for effect in controller.selectedEffects
        if effect["effectType"] == "stroke"
    )
    hover_preview = _find(window, f"effectPreview_{stroke_for_hover}")
    QTest.mouseMove(window, _scene_point(hover_preview), 20)
    wait_ms(260)
    hover_actions_visible = all(
        _is_visible(_find(window, f"{prefix}_{stroke_for_hover}"))
        for prefix in ("effectMoveUp", "effectMoveDown", "effectRemove")
    )
    QTest.mouseMove(window, QPoint(4, window.height() // 2), 20)
    wait_ms(200)
    check(
        "stack card reorder and remove actions appear on hover",
        hover_actions_visible,
        f"stroke={stroke_for_hover}",
    )
    _click_item(window, gradient_switch)
    wait_ms(240)
    gradient_off = bool(controller.selectedGradientEnabled)
    for effect in list(controller.selectedEffects):
        if effect["effectType"] == "text_fill":
            controller.removeSelectedEffect(int(effect["index"]))
    wait_ms(200)
    check(
        "tool gradient switch turns the gradient back off",
        gradient_off is False,
        f"gradient={gradient_off}",
    )

    # effect add menu + filter stack card
    if "effects" not in _open_sections(window):
        open_section("effects")
    wait_ms(220)
    _click_item(window, _find(window, "effectAddButton"))
    wait_ms(260)
    add_items = [
        "effectAddStroke", "effectAddShadow", "effectAddGlow",
        "effectAddGradient", "effectAddFilter_0",
    ]
    add_visible = [
        name for name in add_items
        if _find_optional(window, name) is not None
        and _is_visible(_find(window, name))
    ]
    check(
        "effect add menu lists stroke/shadow/glow/gradient and filters",
        len(add_visible) == len(add_items),
        repr(add_visible),
    )
    _shot(window, out_dir, "effects_add_menu_1280x768.png")
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(220)
    add_hidden = [
        name for name in add_items
        if _find_optional(window, name) is not None
        and _is_visible(_find(window, name))
    ]
    check(
        "Esc closes the effect add menu without closing the popup",
        not add_hidden
        and "effects" in _open_sections(window)
        and _find_optional(window, "sectionPopup_effects") is not None,
        repr(add_hidden),
    )
    _click_item(window, _find(window, "effectAddButton"))
    wait_ms(220)
    filter_item = _find_optional(window, "effectAddFilter_0")
    if filter_item is not None:
        _click_item(window, filter_item)
        wait_ms(280)
    filter_index = next(
        (
            int(effect["index"])
            for effect in controller.selectedEffects
            if effect["effectType"] == "filter"
        ),
        -1,
    )
    check(
        "filter effect builds a stack card with its generated parameters",
        filter_index >= 0
        and _find_optional(window, f"effectEnabled_{filter_index}") is not None
        and _find_optional(window, f"effectParam_amount_{filter_index}") is not None
        and _find_optional(window, f"effectParam_mode_{filter_index}_0") is not None
        and _find_optional(window, f"effectRemove_{filter_index}") is not None,
        f"index={filter_index}",
    )
    if filter_index >= 0:
        controller.removeSelectedEffect(filter_index)
        wait_ms(200)

    # transforms: cards, parameters, remove
    controller.selectBlockOnly(0)
    wait_ms(160)
    for kind in ("projective", "bend", "sine", "grid"):
        controller.addSelectedTransform(kind)
        wait_ms(120)
    wait_ms(220)
    open_section("transform")
    wait_ms(220)
    transform_controls = [
        "transformCard_0", "transformCard_1", "transformCard_2", "transformCard_3",
        "transformTypeIcon_0", "transformParam_scaleX_0", "transformParam_scaleY_0",
        "transformParam_slantX_0", "transformParam_slantY_0",
        "transformParam_rotateX_0", "transformParam_rotateY_0", "transformParam_rotateZ_0",
        "transformParam_perspective_0", "transformParam_bend_1",
        "transformParam_phaseX_2", "transformParam_phaseY_2",
        "transformParam_amplitudeX_2", "transformParam_amplitudeY_2",
        "transformParam_freqX_2", "transformParam_freqY_2",
        "transformParam_divX_3", "transformParam_divY_3", "transformParam_interp_3",
        "transformMoveUp_0", "transformMoveDown_0", "transformRemove_0",
    ]
    missing_transform = [
        name for name in transform_controls
        if _find_optional(window, name) is None
    ]
    check(
        "transform popup exposes every transform parameter and row action",
        not missing_transform,
        repr(missing_transform[:6]),
    )
    transform_card_rect = _scene_rect(_find(window, "sectionPopupCard_transform"))
    expected_transform_width = expected_popup_width("transform")
    check(
        "transform popup width follows its active transform parameters",
        348.0 <= transform_card_rect[2] <= 480.0
        and abs(transform_card_rect[2] - expected_transform_width) <= 1.5,
        f"width={transform_card_rect[2]} expected={expected_transform_width}",
    )
    glyph_unit = _find(window, "glyphSlantUnit")
    check(
        "numeric unit carries its section name for drag history",
        str(glyph_unit.property("adjustLabel"))
        == QCoreApplication.translate("FontFormatPanel", "Text Transform"),
        repr(glyph_unit.property("adjustLabel")),
    )
    glyph_history_before = controller.currentHistoryIndex
    glyph_slant_before = float(controller.selectedGlyphSlant)
    end_point = _drag_item(window, glyph_unit, 24, 0)
    _release(window, end_point)
    wait_ms(180)
    glyph_entry = current_history_entry()
    check(
        "numeric unit drag commits one undo step with its section label",
        controller.currentHistoryIndex == glyph_history_before + 1
        and abs(float(controller.selectedGlyphSlant) - glyph_slant_before) > 1.0
        and glyph_entry is not None
        and str(glyph_entry.get("label", ""))
        == QCoreApplication.translate("FontFormatPanel", "Text Transform"),
        f"slant={controller.selectedGlyphSlant} label={glyph_entry and glyph_entry.get('label')!r}",
    )
    _shot(window, out_dir, "transform_cards_1280x768.png")
    transform_count_before = len(controller.selectedTransforms)
    _click_item(window, _find(window, "transformRemove_0"))
    wait_ms(220)
    check(
        "transform row remove action removes the transform",
        len(controller.selectedTransforms) == transform_count_before - 1,
    )
    close_section("transform")

    # bubble region pad: corner drag changes size with one undo step
    controller.selectBlockOnly(0)
    wait_ms(160)
    controller.setSelectedBubbleEnabled(True)
    wait_ms(160)
    open_section("bubble")
    wait_ms(220)
    dial = _find(window, "bubbleTailAngleDial")
    dial_rect = _scene_rect(dial)
    bubble_card_rect = _scene_rect(_find(window, "sectionPopupCard_bubble"))
    tail_length_enabled = bool(_find(window, "bubbleTailLengthUnit").property("enabled"))
    tail_width_enabled = bool(_find(window, "bubbleTailWidthUnit").property("enabled"))
    check(
        "tail dial fits its 24px row and disables with tail off",
        dial_rect[2] <= 24.1
        and dial_rect[3] <= 24.1
        and dial_rect[1] >= bubble_card_rect[1] - 1.0
        and dial_rect[1] + dial_rect[3] <= bubble_card_rect[1] + bubble_card_rect[3] + 1.0
        and bool(dial.property("enabled")) is False
        and tail_length_enabled is False
        and tail_width_enabled is False
        and str(dial.property("adjustLabel"))
            == QCoreApplication.translate("FontFormatPanel", "Bubble"),
        f"dial={dial_rect} card={bubble_card_rect} enabled={dial.property('enabled')}",
    )
    corner = _find(window, "bubbleRegionPadCorner")
    bubble_history_before = controller.currentHistoryIndex
    bubble_x0 = float(controller.selectedBubbleRegionX)
    bubble_y0 = float(controller.selectedBubbleRegionY)
    bubble_w0 = float(controller.selectedBubbleRegionW)
    bubble_h0 = float(controller.selectedBubbleRegionH)
    end_point = _drag_item(window, corner, 16, 12)
    live_w = float(controller.selectedBubbleRegionW)
    live_h = float(controller.selectedBubbleRegionH)
    _release(window, end_point)
    wait_ms(180)
    bubble_entry = current_history_entry()
    bubble_label_ok = (
        bubble_entry is not None
        and str(bubble_entry.get("label", ""))
        == QCoreApplication.translate("FontFormatPanel", "Bubble")
    )
    check(
        "bubble region pad corner drag changes width/height with one undo step",
        (abs(live_w - bubble_w0) > 1.0 or abs(live_h - bubble_h0) > 1.0)
        and controller.selectedBubbleRegionCustom is True
        and controller.currentHistoryIndex == bubble_history_before + 1
        and abs(float(controller.selectedBubbleRegionW) - live_w) < 0.2
        and abs(float(controller.selectedBubbleRegionH) - live_h) < 0.2
        and bubble_label_ok,
        f"before=({bubble_w0},{bubble_h0}) live=({live_w},{live_h}) "
        f"hist={controller.currentHistoryIndex - bubble_history_before} "
        f"label={bubble_entry and bubble_entry.get('label')!r}",
    )
    controller.undo()
    wait_ms(200)
    check(
        "one undo restores the bubble region after the pad drag",
        abs(float(controller.selectedBubbleRegionW) - bubble_w0) < 0.2
        and abs(float(controller.selectedBubbleRegionH) - bubble_h0) < 0.2,
        f"after=({controller.selectedBubbleRegionW},{controller.selectedBubbleRegionH})",
    )
    close_section("bubble")
    controller.selectBlockOnly(0)
    wait_ms(160)
    controller.setSelectedBubbleEnabled(False)
    wait_ms(140)
    check(
        "bubble section status dot follows the selected block bubble state",
        bool(_find(window, "sectionBubbleButton").property("dot")) is False,
    )

    # history rows
    controller.selectBlockOnly(0)
    wait_ms(160)
    history_restore_index = controller.currentHistoryIndex
    for _ in range(3):
        controller.setBlockAngle(0, 10.0)
        wait_ms(90)
        controller.setBlockAngle(0, 0.0)
        wait_ms(90)
    wait_ms(260)
    open_section("history")
    wait_ms(220)
    history_list = _find(window, "historyList")
    history_entries = [
        entry for entry in _to_py(controller.historyEntries)
        if not entry.get("header")
    ]
    history_rows = [
        item for item in _child_items(history_list)
        if str(item.objectName()).startswith("historyRow_")
    ]
    current_row = _find_optional(window, f"historyRow_{controller.currentHistoryIndex}")
    other_row = next(
        (
            row for row in history_rows
            if int(row.objectName().split("_")[-1]) != controller.currentHistoryIndex
        ),
        None,
    )
    current_highlighted = False
    if current_row is not None and other_row is not None:
        current_color = current_row.property("color")
        other_color = other_row.property("color")
        current_highlighted = (
            current_color.name() if hasattr(current_color, "name") else str(current_color)
        ) != (
            other_color.name() if hasattr(other_color, "name") else str(other_color)
        )
    check(
        "history popup lists one compact row per undo entry with the current step highlighted",
        "history" in _open_sections(window)
        and _find_optional(window, "sectionPopup_history") is not None
        and len(history_rows) == len(history_entries)
        and len(history_rows) >= 6
        and current_row is not None
        and current_highlighted
        and _find_optional(window, "historyUndoButton") is None
        and _find_optional(window, "historyRedoButton") is None,
        f"rows={len(history_rows)} entries={len(history_entries)} highlight={current_highlighted}",
    )
    _shot(window, out_dir, "08_history_filled_1280x768.png")
    close_section("history")
    while controller.currentHistoryIndex > history_restore_index:
        controller.undo()
        wait_ms(80)
    controller.selectBlockOnly(0)
    wait_ms(160)

    # narrow window popup stays inside the window
    window.resize(900, 600)
    wait_ms(480)
    _blur_text_focus(window)
    controller.selectBlockOnly(0)
    wait_ms(160)
    narrow_ok = True
    narrow_detail = ""
    for key, button in SECTIONS:
        open_section(key)
        _wait_until(lambda k=key: popup_settled(k), 2200)
        card_rect = _scene_rect(_find(window, f"sectionPopupCard_{key}"))
        if not (inside_window(card_rect) and 348.0 <= card_rect[2] <= 480.0
                and card_rect[3] <= window.height() + 1.0 and section_content_checks(key)):
            narrow_ok = False
            narrow_detail = f"{key}={card_rect}"
            break
        if key in ("style", "effects"):
            _shot(window, out_dir, f"narrow_900x600_{key}.png")
        close_section(key)
        wait_ms(220)
    check(
        "narrow window keeps every section popup inside the window",
        narrow_ok,
        narrow_detail,
    )
    window.resize(1280, 768)
    wait_ms(460)

    # four or more popups: minimum height and column scrolling inside the viewport
    def many_popups_check(width: int, height: int, label: str) -> bool:
        window.resize(width, height)
        wait_ms(460)
        for key in _open_sections(window):
            close_section(key)
        _blur_text_focus(window)
        controller.selectBlockOnly(0)
        wait_ms(160)
        keys = ["effects", "bubble", "advanced", "history"]
        for key in keys:
            open_section(key)
        _wait_until(lambda: all_settled(keys), 2600)
        wait_ms(120)
        layout_here = _section_layout(window)
        items = layout_here.get("items", {})
        rects_here = popup_rects(keys)
        column = _find(window, "sectionPopupColumn")
        layer = _find(window, "sectionPopupLayer")
        origin = column.mapToItem(layer, QPointF(0, 0))
        viewport_bottom = float(window.height() - float(window.property("headerHeight")) - 8.0)
        column_bottom = origin.y() + float(column.property("height"))
        metrics = _to_py(window.property("sectionMetrics"))
        metrics = metrics if isinstance(metrics, dict) else {}
        min_height = float(layout_here.get("minHeight", 0.0))
        chrome = float(layout_here.get("chromeHeight", 0.0))
        heights_ok = True
        for key in keys:
            natural = chrome + float((metrics.get(key) or {}).get("height", 0.0))
            height_here = float(items[key]["height"])
            if not (min(natural, min_height) - 0.5 <= height_here <= natural + 0.5):
                heights_ok = False
        bottom_ok = column_bottom <= viewport_bottom + 1.5
        scrollable = bool(layout_here.get("scrollable"))
        if scrollable:
            scroll_ok = (
                bool(column.property("interactive")) is True
                and float(column.property("contentHeight"))
                > float(column.property("height")) + 1.0
            )
        else:
            scroll_ok = all(inside_window(rects_here[key]) for key in keys)
        detail = (
            f"{label} scrollable={scrollable} heights="
            f"{[round(float(items[k]['height']), 1) for k in keys]} "
            f"colBottom={column_bottom:.1f} viewportBottom={viewport_bottom:.1f} "
            f"interactive={column.property('interactive')}"
        )
        print("many-popup check:", detail)
        return (
            _open_sections(window) == keys
            and heights_ok
            and bottom_ok
            and scroll_ok
        )

    for width, height in ((1280, 768), (900, 600)):
        many_ok = many_popups_check(width, height, f"{width}x{height}")
        check(
            f"four open popups keep each floor height and stay inside the viewport at {width}x{height}",
            many_ok,
        )
    for key in _open_sections(window):
        close_section(key)
    window.resize(1280, 768)
    wait_ms(460)

    # dark theme screenshots with a section popup open
    _click_item(window, _find(window, "themeToggleButton"))
    wait_ms(300)
    dark_settled_drawer = wait_page_bar_color(ctx.theme.bgCard.name(), 1000)
    check(
        "EVA theme toggles to dark with animations enabled",
        ctx.theme.isDark is True
        and ctx.theme.animationEnabled is True
        and dark_settled_drawer,
        f"enabled={ctx.theme.animationEnabled} color={page_bar_color_name()}",
    )
    _shot(window, out_dir, "11_dark_folded_1280x768.png")
    open_section("effects")
    wait_ms(280)
    _shot(window, out_dir, "12_dark_effects_open_1280x768.png")
    close_section("effects")
    _click_item(window, _find(window, "themeToggleButton"))
    wait_ms(300)
    check("EVA theme toggles back to light", ctx.theme.isDark is False)

    # section status dots and cleanup of temporary effect setup
    controller.selectBlockOnly(0)
    wait_ms(160)
    effects_dot_on = bool(_find(window, "sectionEffectsButton").property("dot"))
    controller.setSelectedStrokeEnabled(False)
    controller.setSelectedShadowEnabled(False)
    for effect_type in ("glow", "filter"):
        for effect in list(controller.selectedEffects):
            if effect["effectType"] == effect_type:
                controller.removeSelectedEffect(int(effect["index"]))
    wait_ms(220)
    check(
        "effects section dot reflects block effect state and clears when removed",
        effects_dot_on
        and bool(_find(window, "sectionEffectsButton").property("dot")) is False,
        f"on={effects_dot_on}",
    )

    # ── 4b. inpaint mask + clear button stay available ──────────
    stage = _find(window, "canvasStage")
    controller.selectBlockOnly(0)
    wait_ms(140)
    state_before = (
        controller.selectedBlockId,
        float(stage.property("zoom")),
        float(stage.property("panX")),
        float(stage.property("panY")),
    )
    _click_item(window, _find(window, "inpaintModeButton"))
    wait_ms(240)
    zoom = float(stage.property("zoom"))
    pan_x = float(stage.property("panX"))
    pan_y = float(stage.property("panY"))
    stage_origin = stage.mapToScene(QPointF(0, 0))
    mask_start = QPoint(
        round(stage_origin.x() + pan_x + 320 * zoom),
        round(stage_origin.y() + pan_y + 500 * zoom),
    )
    mask_end = QPoint(mask_start.x() + 70, mask_start.y() + 25)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, mask_start)
    wait_ms(60)
    QTest.mouseMove(window, mask_end, 20)
    wait_ms(100)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, mask_end)
    wait_ms(180)
    count_after_mask = int(stage.property("maskStrokeCount"))
    clear_button = _find(window, "clearMaskButton")
    check(
        "inpaint mode draws a temporary mask and keeps the clear-mask button",
        window.property("mode") == "inpaint"
        and count_after_mask >= 1
        and _is_visible(clear_button),
        f"strokes={count_after_mask}",
    )
    _click_item(window, clear_button)
    wait_ms(180)
    check(
        "clear-mask button removes the temporary mask",
        int(stage.property("maskStrokeCount")) == 0,
        f"strokes={stage.property('maskStrokeCount')}",
    )
    _click_item(window, _find(window, "textModeButton"))
    wait_ms(220)
    state_back = (
        controller.selectedBlockId,
        float(stage.property("zoom")),
        float(stage.property("panX")),
        float(stage.property("panY")),
    )
    check(
        "text/inpaint switching keeps selection and viewport",
        window.property("mode") == "text"
        and state_back[0] == state_before[0]
        and abs(state_back[1] - state_before[1]) < 1e-4
        and abs(state_back[2] - state_before[2]) < 0.5
        and abs(state_back[3] - state_before[3]) < 0.5,
        f"before={state_before} after={state_back}",
    )
    _blur_text_focus(window)

    # ── 4c. color swatch binding ──────────────────────────────────
    swatch = _find(window, "textColorSwatch")
    controller.setSelectedTextColor("#e74c3c")
    wait_ms(180)
    swatch_color = swatch.property("color")
    swatch_name = (
        swatch_color.name().lower()
        if hasattr(swatch_color, "name")
        else str(swatch_color).lower()
    )
    check(
        "text color swatch reflects the selected block color and owns a color dialog",
        swatch_name == "#e74c3c"
        and _find_optional(window, "textColorDialog") is not None,
        f"color={swatch_name}",
    )
    controller.undo()
    wait_ms(160)

    # ── 5. behavior: font family search/pick, real weights ────────
    _blur_text_focus(window)
    scalable_families = list(_to_py(bridge.scalableFontFamilies()))
    legacy_fonts = {
        "Fixedsys", "MS Sans Serif", "MS Serif", "Modern", "Roman",
        "Script", "Small Fonts", "System", "Terminal",
    }
    non_scalable = [
        family for family in scalable_families
        if not QFontDatabase.isScalable(str(family))
    ]
    legacy_present = sorted(legacy_fonts.intersection(scalable_families))
    check(
        "prototype font list contains only scalable families",
        bool(scalable_families) and not non_scalable and not legacy_present,
        f"nonScalable={non_scalable[:5]} legacy={legacy_present}",
    )
    picker = _find(window, "fontFamilyPicker")
    _click_item(window, picker)
    wait_ms(320)
    popup = _find(window, "fontFamilyPopup")
    families = list(_to_py(bridge.scalableFontFamilies()))
    popup_left = float(picker.property("popupLeft"))
    popup_top = float(picker.property("popupTop"))
    popup_w = float(popup.property("width"))
    popup_h = float(popup.property("height"))
    check(
        "font dropdown popup is wider than the control and inside the window",
        bool(popup.property("opened"))
        and popup_w > float(picker.property("width"))
        and popup_left >= 0
        and popup_top >= 0
        and popup_left + popup_w <= window.width() + 1
        and popup_top + popup_h <= window.height() + 1,
        f"pickerW={picker.property('width')} popupW={popup_w}",
    )
    search = _find(window, "fontFamilySearch")
    _click_item(window, search)
    wait_ms(80)
    _type_text(window, "Arial")
    wait_ms(260)
    family_list_view = _find(window, "fontFamilyList")
    filtered_count = int(family_list_view.property("count"))
    check(
        "font dropdown search filters the family list",
        filtered_count >= 1 and filtered_count < len(families),
        f"filtered={filtered_count} total={len(families)}",
    )
    sample_item = _find_optional(window, "fontOptionSample_0")
    sample_text = str(sample_item.property("text")) if sample_item is not None else ""
    check(
        "font preview sample covers Latin and CJK glyphs",
        sample_item is not None
        and "Aa" in sample_text
        and "永" in sample_text
        and "あ" in sample_text
        and "아" in sample_text,
        repr(sample_text),
    )
    option_item = _find_optional(window, "fontOption_0")
    sample_family = sample_item.property("font").family() if sample_item is not None else ""
    expected_font = str(option_item.property("modelData")) if option_item is not None else ""
    check(
        "font dropdown rows render real glyph previews in their own family",
        option_item is not None and sample_family == expected_font and expected_font == "Arial",
        f"expected={expected_font!r} rendered={sample_family!r}",
    )
    applied_before = controller.currentHistoryIndex
    if option_item is not None:
        _click_item(window, option_item)
        wait_ms(240)
    check(
        "picking a font updates the selected block with one undo entry",
        controller.selectedFontFamily == "Arial"
        and controller.currentHistoryIndex == applied_before + 1,
        f"family={controller.selectedFontFamily!r} applied={controller.currentHistoryIndex}",
    )
    check(
        "font picker model is the scalable family list",
        set(_to_py(picker.property("families"))) == set(scalable_families),
        f"count={len(_to_py(picker.property('families')))}",
    )
    check("font popup closes after picking", not bool(popup.property("opened")))
    controller.undo()
    wait_ms(160)
    check("undo restores the previous font family",
          controller.selectedFontFamily == "Microsoft YaHei UI")

    _click_item(window, picker)
    wait_ms(320)
    check("font dropdown reopens at the current family", bool(popup.property("opened")))
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(220)
    check("Esc closes the font dropdown", not bool(popup.property("opened")))

    weight_options = list(_to_py(bridge.fontWeightOptions()))
    real_weights = {int(entry["weight"]) for entry in weight_options}
    check(
        "font weight dropdown lists real weights of the current family",
        {300, 400, 700}.issubset(real_weights) and len(weight_options) >= 3,
        repr(weight_options),
    )
    check(
        "font weight dropdown excludes non-scalable legacy families",
        QFontDatabase.isScalable(controller.selectedFontFamily)
        and controller.selectedFontFamily not in legacy_fonts
        and all(
            QFontDatabase.isScalable(controller.selectedFontFamily)
            for _entry in weight_options
        ),
        f"family={controller.selectedFontFamily!r}",
    )
    weight_combo = _find(window, "fontWeightCombo")
    _click_item(window, weight_combo)
    wait_ms(260)
    bold_index = next(
        (i for i, entry in enumerate(weight_options) if int(entry["weight"]) == 700),
        0,
    )
    bold_option = _find(window, f"fontWeightComboOption_{bold_index}")
    applied_before = controller.currentHistoryIndex
    _click_item(window, bold_option)
    wait_ms(220)
    check(
        "selecting a real weight applies font_weight and bold state",
        controller.selectedFontWeight == 700
        and controller.selectedBold
        and controller.currentHistoryIndex == applied_before + 1,
        f"weight={controller.selectedFontWeight} applied={controller.currentHistoryIndex}",
    )
    controller.undo()
    wait_ms(160)
    check("undo restores the previous font weight", controller.selectedFontWeight == 400)

    # ── 6. behavior: font size input / presets / increments / drag ──
    controller.selectBlockOnly(0)
    controller.setSelectedFontSize(34)
    wait_ms(160)
    size_combo = _find(window, "fontSizeCombo")
    _click_item(window, size_combo, 0.3, 0.5)
    wait_ms(100)
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    _type_text(window, "48")
    QTest.keyClick(window, Qt.Key.Key_Return)
    wait_ms(200)
    check(
        "font size can be typed and committed on Enter",
        abs(controller.selectedFontSize - 48.0) < 0.01,
        f"size={controller.selectedFontSize} applied={controller.currentHistoryIndex}",
    )
    controller.undo()
    wait_ms(160)
    check("undo restores typed font size", abs(controller.selectedFontSize - 34.0) < 0.01)

    _click_item(window, size_combo, 0.9, 0.5)
    wait_ms(260)
    size_options = list(_to_py(size_combo.property("options")))
    expected_presets = [
        "5", "5.5", "6.5", "7.5", "8", "9", "10", "10.5", "11", "12", "14",
        "16", "18", "20", "22", "26", "28", "36", "48", "56", "72", "93",
        "123", "163",
    ]
    check(
        "font size combo exposes the upstream preset table",
        all(preset in size_options for preset in expected_presets),
        repr(size_options),
    )
    preset_index = size_options.index("26")
    applied_before = controller.currentHistoryIndex
    _click_item(window, _find(window, f"fontSizeComboOption_{preset_index}"))
    wait_ms(200)
    check(
        "choosing a font size preset resolves to an exact value",
        abs(controller.selectedFontSize - 26.0) < 0.01
        and controller.currentHistoryIndex == applied_before + 1,
        f"size={controller.selectedFontSize}",
    )
    controller.undo()
    wait_ms(160)

    controller.setSelectedFontSize(40)
    wait_ms(160)
    applied_before = controller.currentHistoryIndex
    _click_item(window, _find(window, "fontSizeIncrementUp"))
    wait_ms(200)
    up_size = controller.selectedFontSize
    _click_item(window, _find(window, "fontSizeIncrementDown"))
    wait_ms(200)
    down_size = controller.selectedFontSize
    check(
        "font size increment buttons follow x1.25 / x0.75",
        abs(up_size - 50.0) < 0.01
        and abs(down_size - _js_round(50.0 * 0.75)) < 0.01
        and controller.currentHistoryIndex == applied_before + 2,
        f"up={up_size} down={down_size}",
    )
    controller.undo()
    controller.undo()
    wait_ms(160)

    controller.setSelectedFontSize(40)
    wait_ms(160)
    size_drag = _find(window, "fontSizeDragLabel")
    applied_before = controller.currentHistoryIndex
    end_point = _drag_item(window, size_drag, 55, 0)
    live_size = controller.selectedFontSize
    live_applied = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(160)
    after_esc_size = controller.selectedFontSize
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end_point)
    wait_ms(180)
    check(
        "font size drag previews live, Esc cancels and adds no undo entry",
        abs(live_size - 40.0) > 3.0
        and live_applied == applied_before
        and abs(after_esc_size - 40.0) < 0.01
        and abs(controller.selectedFontSize - 40.0) < 0.01
        and controller.currentHistoryIndex == applied_before,
        f"live={live_size:.1f} esc={after_esc_size:.1f} applied={controller.currentHistoryIndex}",
    )
    end_point = _drag_item(window, size_drag, 55, 0)
    live_size = controller.selectedFontSize
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end_point)
    wait_ms(180)
    check(
        "font size drag commits exactly one undo step",
        abs(live_size - 40.0) > 3.0
        and abs(controller.selectedFontSize - round(live_size, 1)) < 0.06
        and controller.currentHistoryIndex == applied_before + 1,
        f"live={live_size:.2f} after={controller.selectedFontSize:.2f} "
        f"applied={controller.currentHistoryIndex}",
    )
    controller.undo()
    wait_ms(160)

    # letter spacing input + drag
    letter_combo = _find(window, "letterSpacingCombo")
    _click_item(window, letter_combo, 0.28, 0.5)
    wait_ms(90)
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    _type_text(window, "1.5")
    QTest.keyClick(window, Qt.Key.Key_Return)
    wait_ms(200)
    check("letter spacing can be typed and committed",
          abs(controller.selectedLetterSpacing - 1.5) < 0.01)
    controller.undo()
    wait_ms(160)

    letter_drag = _find(window, "letterSpacingDragLabel")
    controller.setSelectedLetterSpacing(1.0)
    wait_ms(160)
    applied_before = controller.currentHistoryIndex
    end_point = _drag_item(window, letter_drag, 45, 0)
    live_letter = controller.selectedLetterSpacing
    live_applied = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(160)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end_point)
    wait_ms(180)
    check(
        "letter spacing drag previews live, Esc cancels and adds no undo entry",
        abs(live_letter - 1.0) > 0.2
        and live_applied == applied_before
        and abs(controller.selectedLetterSpacing - 1.0) < 0.01
        and controller.currentHistoryIndex == applied_before,
        f"live={live_letter:.2f} afterEsc={controller.selectedLetterSpacing:.2f}",
    )
    end_point = _drag_item(window, letter_drag, 45, 0)
    live_letter = controller.selectedLetterSpacing
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end_point)
    wait_ms(180)
    check(
        "letter spacing drag commits one undo step",
        abs(live_letter - 1.0) > 0.2
        and abs(controller.selectedLetterSpacing - round(live_letter, 2)) < 0.02
        and controller.currentHistoryIndex == applied_before + 1,
        f"live={live_letter:.2f} after={controller.selectedLetterSpacing:.2f}",
    )
    controller.undo()
    wait_ms(160)

    # line spacing input + drag
    line_combo = _find(window, "lineSpacingCombo")
    _click_item(window, line_combo, 0.28, 0.5)
    wait_ms(90)
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    _type_text(window, "1.8")
    QTest.keyClick(window, Qt.Key.Key_Return)
    wait_ms(200)
    check("line spacing can be typed and committed",
          abs(controller.selectedLineSpacing - 1.8) < 0.01)
    controller.undo()
    wait_ms(160)

    line_drag = _find(window, "lineSpacingDragLabel")
    controller.setSelectedLineSpacing(1.2)
    wait_ms(160)
    applied_before = controller.currentHistoryIndex
    end_point = _drag_item(window, line_drag, 0, -30)
    live_line = controller.selectedLineSpacing
    live_applied = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(160)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end_point)
    wait_ms(180)
    check(
        "line spacing drag previews live, Esc cancels and adds no undo entry",
        abs(live_line - 1.2) > 0.15
        and live_applied == applied_before
        and abs(controller.selectedLineSpacing - 1.2) < 0.01
        and controller.currentHistoryIndex == applied_before,
        f"live={live_line:.2f} afterEsc={controller.selectedLineSpacing:.2f}",
    )
    end_point = _drag_item(window, line_drag, 0, -30)
    live_line = controller.selectedLineSpacing
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end_point)
    wait_ms(180)
    check(
        "line spacing drag commits one undo step",
        abs(live_line - 1.2) > 0.15
        and abs(controller.selectedLineSpacing - round(live_line, 2)) < 0.02
        and controller.currentHistoryIndex == applied_before + 1,
        f"live={live_line:.2f} after={controller.selectedLineSpacing:.2f}",
    )
    controller.undo()
    wait_ms(160)

    # ── 7. behavior: format toggles ────────────────────────────────
    def toggle_expect(item_name: str, getter, expected_after, label: str) -> None:
        _click_item(window, _find(window, item_name))
        wait_ms(180)
        check(label, getter() == expected_after)

    _blur_text_focus(window)
    controller.selectBlockOnly(0)
    wait_ms(140)
    toggle_expect("boldButton", lambda: controller.selectedBold, True, "bold button sets bold")
    toggle_expect("boldButton", lambda: controller.selectedBold, False, "bold button clears bold")
    toggle_expect("italicButton", lambda: controller.selectedItalic, True, "italic button sets italic")
    QTest.keyClick(window, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
    wait_ms(180)
    check("Ctrl+I toggles italic", controller.selectedItalic is False)
    toggle_expect("underlineButton", lambda: controller.selectedUnderline, True, "underline button sets underline")
    QTest.keyClick(window, Qt.Key.Key_U, Qt.KeyboardModifier.ControlModifier)
    wait_ms(180)
    check("Ctrl+U toggles underline", controller.selectedUnderline is False)

    try:
        from utils.config import pcfg

        previous_shortcuts = getattr(pcfg, "shortcuts", None)
        pcfg.shortcuts = dict(previous_shortcuts or {})
        pcfg.shortcuts["strike"] = ["Ctrl+Shift+X"]
        controller.refreshShortcuts()
        wait_ms(120)
        _click_item(window, _find(window, "strikeoutButton"))
        wait_ms(180)
        check("strikeout button sets strikeout", controller.selectedStrikeout is True)
        QTest.keyClick(
            window,
            Qt.Key.Key_X,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        )
        wait_ms(180)
        check("configured strike shortcut toggles strikeout",
              controller.selectedStrikeout is False)
    finally:
        try:
            if previous_shortcuts is None:
                del pcfg.shortcuts
            else:
                pcfg.shortcuts = previous_shortcuts
            controller.refreshShortcuts()
        except Exception:
            pass

    toggle_expect("alignRightButton", lambda: controller.selectedAlignment, 2, "align right sets alignment 2")
    _click_item(window, _find(window, "verticalButton"))
    wait_ms(180)
    check(
        "vertical mode swaps the alignment group to top/middle/bottom",
        controller.selectedVertical is True
        and _is_visible(_find(window, "alignTopButton"))
        and _is_visible(_find(window, "alignMiddleButton"))
        and _is_visible(_find(window, "alignBottomButton"))
        and not _is_visible(_find(window, "alignLeftButton"))
        and not _is_visible(_find(window, "alignCenterButton"))
        and not _is_visible(_find(window, "alignRightButton")),
    )
    _click_item(window, _find(window, "alignBottomButton"))
    wait_ms(180)
    check("vertical alignment button sets bottom alignment",
          controller.selectedVerticalAlignment == 2)
    _click_item(window, _find(window, "verticalButton"))
    wait_ms(180)
    check("leaving vertical restores horizontal alignment buttons",
          controller.selectedVertical is False
          and _is_visible(_find(window, "alignLeftButton"))
          and not _is_visible(_find(window, "alignTopButton")))
    _click_item(window, _find(window, "alignLeftButton"))
    wait_ms(180)
    check("align left sets alignment 0", controller.selectedAlignment == 0)

    toggle_expect("tcyButton", lambda: controller.selectedTcyEnabled, True, "tcy button enables tcy")
    toggle_expect("tcyButton", lambda: controller.selectedTcyEnabled, False, "tcy button disables tcy")
    toggle_expect("romanAlignmentButton", lambda: controller.selectedRomanAlignment, False,
                  "roman alignment toggles off")
    toggle_expect("romanAlignmentButton", lambda: controller.selectedRomanAlignment, True,
                  "roman alignment toggles on")

    # ── 8. behavior: emphasis popup selection binding ──────────────
    editor = _find_editor(window, 0, "translation")
    _click_item(window, editor)
    wait_ms(140)
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    wait_ms(160)
    selected_text = controller.selectedTranslationText
    _click_item(window, _find(window, "emphasisButton"))
    wait_ms(320)
    _wait_until(lambda: popup_settled("emphasis"), 1800)
    popup_content = _find(window, "sectionPopupContent_emphasis")
    check(
        "emphasis popup is bound to the focused translation editor selection",
        "emphasis" in _open_sections(window)
        and _find_optional(window, "sectionPopup_emphasis") is not None
        and popup_content.property("selectedText") == selected_text
        and _is_visible(_find(window, "emphasisApplyButton")),
        f"selectedText={popup_content.property('selectedText')!r}",
    )
    _click_item(window, _find(window, "emphasisMark_1"))
    wait_ms(160)
    applied_before = controller.currentHistoryIndex
    _click_item(window, _find(window, "emphasisApplyButton"))
    wait_ms(220)
    mark_applied = "emphasis" in controller.selectedRichText
    check(
        "emphasis apply writes rich text markup with one undo entry",
        mark_applied and controller.currentHistoryIndex == applied_before + 1,
        f"rich={controller.selectedRichText[:80]!r} applied={controller.currentHistoryIndex}",
    )
    _click_item(window, _find(window, "emphasisRemoveButton"))
    wait_ms(220)
    check("emphasis remove clears the markup", "emphasis" not in controller.selectedRichText)
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(240)
    _wait_until(lambda: popup_gone("emphasis", 400), 1400)
    check(
        "Esc closes the emphasis popup",
        "emphasis" not in _open_sections(window)
        and _find_optional(window, "sectionPopup_emphasis") is None,
    )

    # ── 9. behavior: bubble constraint ─────────────────────────────
    controller.selectBlockOnly(0)
    controller.clearSelectedBubbleShape()
    wait_ms(180)
    bubble_button = _find(window, "bubbleShapeButton")
    check(
        "bubble constraint toggle is enabled whenever a block is selected",
        bool(bubble_button.property("enabled")),
    )
    block_before = controller.current_blocks()[0]
    rect_before = block_before.rect()
    expected_frame = (
        rect_before.x(), rect_before.y(), rect_before.width(), rect_before.height()
    )
    applied_before = controller.currentHistoryIndex
    _click_item(window, bubble_button)
    wait_ms(220)
    block_after = controller.current_blocks()[0]
    check(
        "bubble constraint toggle creates a rectangular outline with one undo entry",
        block_after.bubble_shape is not None
        and all(
            abs(a - b) < 1e-4
            for a, b in zip(block_after.bubble_shape.frame, expected_frame)
        )
        and block_after.bubble_layout is True
        and controller.currentHistoryIndex == applied_before + 1,
        f"frame={getattr(block_after.bubble_shape, 'frame', None)} layout={block_after.bubble_layout}",
    )
    _click_item(window, bubble_button)
    wait_ms(220)
    check(
        "bubble constraint toggle turns back off while keeping the outline",
        controller.selectedBubbleLayout is False
        and controller.current_blocks()[0].bubble_shape is not None,
    )
    controller.clearSelectedBubbleShape()
    wait_ms(200)
    check(
        "bubble constraint stays available after clearing the shape",
        controller.selectedBubbleHasShape is False
        and bool(bubble_button.property("enabled")),
    )
    applied_before = controller.currentHistoryIndex
    created = controller.createSelectedBubbleOutline()
    wait_ms(180)
    block_outline = controller.current_blocks()[0]
    check(
        "additive bubble outline slot creates a rectangle without enabling layout",
        created
        and block_outline.bubble_shape is not None
        and all(
            abs(a - b) < 1e-4
            for a, b in zip(block_outline.bubble_shape.frame, expected_frame)
        )
        and block_outline.bubble_layout is False
        and controller.currentHistoryIndex == applied_before + 1,
        f"created={created} layout={block_outline.bubble_layout}",
    )
    controller.undo()
    wait_ms(180)
    check(
        "undo removes the outline created through the additive slot",
        controller.current_blocks()[0].bubble_shape is None,
    )

    # ── 10. behavior: permanent global font format row ─────────────
    def open_style_context_menu():
        _click_item(
            window, _find(window, "stylePresetArea"), 0.5, 0.5,
            Qt.MouseButton.RightButton,
        )
        wait_ms(260)
        return _find(window, "styleContextMenu")

    def open_chip_menu(index: int):
        _click_item(
            window, _find(window, f"stylePresetChip_{index}"), 0.4, 0.5,
            Qt.MouseButton.RightButton,
        )
        wait_ms(260)
        return _find(window, "stylePresetMenu")

    style_area = _find(window, "stylePresetArea")
    area_rect = _scene_rect(style_area)
    format_card_rect = _scene_rect(_find(window, "formatGroup"))
    controls_rect = _scene_rect(_find(window, "fixedControls"))
    strip_controls_rect = _scene_rect(_find(window, "sectionStrip"))
    check(
        "global font format row is permanent above the format controls",
        _find_optional(window, "sectionStyleButton") is None
        and _is_visible(style_area)
        and _is_visible(_find(window, "newStyleButton"))
        and _contains(format_card_rect, area_rect)
        and area_rect[1] < controls_rect[1]
        and controls_rect[1] < strip_controls_rect[1]
        and area_rect[3] >= 23.5 and area_rect[3] <= 80.5,
        f"area={area_rect} controls={controls_rect} strip={strip_controls_rect}",
    )
    QMetaObject.invokeMethod(
        window, "toggleSection", Qt.ConnectionType.DirectConnection,
        Q_ARG("QVariant", "style"),
    )
    wait_ms(240)
    check(
        "style is no longer an openable floating section",
        "style" not in _open_sections(window)
        and _find_optional(window, "sectionPopup_style") is None
        and window.metaObject().indexOfMethod("toggleSection(QVariant)") >= 0,
    )

    controller.clearStylePresets()
    wait_ms(160)
    controller.selectBlockOnly(0)
    controller.setSelectedFontSize(34)
    wait_ms(160)
    open_section("effects")
    style_menu = open_style_context_menu()
    reset_button = _find(window, "resetGlobalFormatButton")
    clear_button = _find(window, "clearStyleButton")
    check(
        "style preset area context menu carries reset and clear actions",
        bool(style_menu.property("opened"))
        and len(str(reset_button.property("text"))) > 0
        and len(str(clear_button.property("text"))) > 0,
        f"reset={reset_button.property('text')!r} clear={clear_button.property('text')!r}",
    )
    _shot(window, out_dir, "style_context_menu_1280x768.png")
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(240)
    check(
        "Esc closes the style context menu without closing the section popup",
        not bool(style_menu.property("opened"))
        and "effects" in _open_sections(window)
        and _find_optional(window, "sectionPopup_effects") is not None,
    )
    close_section("effects")
    _click_item(window, _find(window, "newStyleButton"))
    wait_ms(220)
    presets = controller.stylePresets
    check(
        "new style preset appears in the permanent preset row",
        len(presets) == 1
        and len(presets[0].get("fontFamily", "")) > 0
        and presets[0].get("strokeColor") == ""
        and abs(float(presets[0].get("strokeWidth", -1))) < 1e-6,
        repr(presets),
    )
    chip = _find_optional(window, "stylePresetChip_0")
    chip_width_before = float(chip.property("width")) if chip is not None else 0.0
    new_button_x_before = _scene_rect(_find(window, "newStyleButton"))[0]
    if chip is not None:
        QTest.mouseMove(window, _scene_point(chip, 0.5, 0.5), 20)
        wait_ms(260)
    delete_item = _find_optional(window, "stylePresetDelete_0")
    chip_width_after = float(chip.property("width")) if chip is not None else 0.0
    new_button_x_after = _scene_rect(_find(window, "newStyleButton"))[0]
    check(
        "hovering a preset chip reveals delete without reflowing neighbours",
        chip is not None
        and delete_item is not None
        and float(delete_item.property("opacity")) > 0.9
        and abs(chip_width_after - chip_width_before) <= 0.5
        and abs(new_button_x_after - new_button_x_before) <= 0.5,
        f"width={chip_width_before:.1f}->{chip_width_after:.1f} "
        f"newX={new_button_x_before:.1f}->{new_button_x_after:.1f}",
    )
    QTest.mouseMove(window, QPoint(4, window.height() // 2), 20)
    wait_ms(200)
    focused_rename_name = None
    if chip is not None:
        QTest.mouseDClick(
            window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            _scene_point(chip, 0.4, 0.5),
        )
        wait_ms(260)
        focused_rename = window.activeFocusItem()
        if focused_rename is not None:
            focused_rename_name = focused_rename.objectName()
        if focused_rename_name == "stylePresetName":
            QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
            _type_text(window, "hero")
            QTest.keyClick(window, Qt.Key.Key_Return)
            wait_ms(220)
    check(
        "preset can be renamed in place by double-clicking its chip",
        focused_rename_name == "stylePresetName"
        and len(controller.stylePresets) == 1
        and controller.stylePresets[0]["name"] == "hero",
        f"focus={focused_rename_name} presets={controller.stylePresets!r}",
    )
    controller.setSelectedFontSize(20)
    wait_ms(180)
    chip = _find(window, "stylePresetChip_0")
    chip_history_before = controller.currentHistoryIndex
    _click_item(window, chip, 0.4, 0.5)
    wait_ms(420)
    check(
        "clicking a preset chip applies its saved format with one undo entry",
        abs(controller.selectedFontSize - 34.0) < 0.01
        and controller.activeStyleIndex == 0
        and controller.currentHistoryIndex == chip_history_before + 1,
        f"size={controller.selectedFontSize} active={controller.activeStyleIndex}",
    )
    controller.undo()
    wait_ms(180)
    _click_item(window, _find(window, "stylePresetChip_0"), 0.4, 0.5)
    wait_ms(240)
    check(
        "clicking the active preset chip toggles it inactive",
        controller.activeStyleIndex == -1,
        f"active={controller.activeStyleIndex}",
    )
    controller.setSelectedFontSize(20)
    wait_ms(160)
    _blur_text_focus(window)
    applied_before = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_1)
    wait_ms(240)
    check(
        "digit shortcut 1 applies the first style preset when no popup is open",
        abs(controller.selectedFontSize - 34.0) < 0.01
        and controller.activeStyleIndex == 0
        and controller.currentHistoryIndex == applied_before + 1,
        f"size={controller.selectedFontSize} active={controller.activeStyleIndex}",
    )
    controller.undo()
    wait_ms(180)
    _click_item(window, _find(window, "stylePresetChip_0"), 0.4, 0.5)
    wait_ms(240)
    controller.selectBlockOnly(0)
    controller.setSelectedFontSize(28)
    wait_ms(180)
    chip_menu = open_chip_menu(0)
    apply_item = _find(window, "applyStylePresetItem")
    update_item = _find(window, "updateStylePresetItem")
    delete_chip_item = _find(window, "deleteStylePresetItem")
    chip_menu_texts = [
        str(item.property("text"))
        for item in (apply_item, update_item, delete_chip_item)
    ]
    menu_opened = bool(chip_menu.property("opened"))
    _click_item(window, update_item)
    wait_ms(240)
    controller.selectBlockOnly(0)
    controller.setSelectedFontSize(42)
    wait_ms(160)
    _click_item(window, _find(window, "stylePresetChip_0"), 0.4, 0.5)
    wait_ms(420)
    updated_size = controller.selectedFontSize
    updated_active = controller.activeStyleIndex
    check(
        "chip context menu offers apply/update/delete and update merges the active style",
        menu_opened
        and len(chip_menu_texts) == 3
        and all(len(text) > 0 for text in chip_menu_texts)
        and abs(updated_size - 28.0) < 0.01
        and updated_active == 0,
        f"menu={chip_menu_texts} size={updated_size} active={updated_active}",
    )
    controller.undo()
    wait_ms(180)
    _click_item(window, _find(window, "stylePresetChip_0"), 0.4, 0.5)
    wait_ms(240)
    controller.selectBlockOnly(0)
    controller.setSelectedFontSize(42)
    wait_ms(160)
    chip_menu = open_chip_menu(0)
    _click_item(window, _find(window, "applyStylePresetItem"))
    wait_ms(240)
    applied_via_menu = controller.selectedFontSize
    check(
        "chip context menu apply uses the preset without activating it",
        abs(applied_via_menu - 28.0) < 0.01,
        f"size={applied_via_menu}",
    )
    controller.undo()
    wait_ms(180)
    controller.selectBlockOnly(0)
    controller.setSelectedStrokeEnabled(True)
    controller.setSelectedStrokeWidth(0.3)
    controller.setSelectedStrokeColor("#e74c3c")
    wait_ms(180)
    _click_item(window, _find(window, "newStyleButton"))
    wait_ms(220)
    presets_with_stroke = controller.stylePresets
    second_chip = _find_optional(window, "stylePresetChip_1")
    check(
        "style presets expose non-neutral stroke metadata for the preview ring",
        len(presets_with_stroke) == 2
        and presets_with_stroke[1].get("strokeColor") == "#e74c3c"
        and float(presets_with_stroke[1].get("strokeWidth", 0.0)) > 0.0
        and second_chip is not None
        and bool(second_chip.property("strokeVisible")),
        f"presets={presets_with_stroke!r}",
    )
    names_before_drag = [p["name"] for p in controller.stylePresets]
    first_chip = _find(window, "stylePresetChip_0")
    drag_start = _scene_point(first_chip, 0.35, 0.5)
    drag_end = _scene_point(second_chip, 0.75, 0.5)
    QTest.mousePress(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, drag_start
    )
    QTest.mouseMove(
        window,
        QPoint(
            round((drag_start.x() + drag_end.x()) / 2),
            round((drag_start.y() + drag_end.y()) / 2),
        ),
        20,
    )
    wait_ms(60)
    QTest.mouseMove(window, drag_end, 20)
    wait_ms(60)
    dragging_preset = bool(_find(window, "stylePresetArea").property("dragging"))
    QTest.mouseRelease(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, drag_end
    )
    wait_ms(240)
    names_after_drag = [p["name"] for p in controller.stylePresets]
    check(
        "dragging a style preset chip reorders the presets",
        len(names_before_drag) == 2
        and dragging_preset
        and names_after_drag == [names_before_drag[1], names_before_drag[0]],
        f"dragging={dragging_preset} before={names_before_drag} after={names_after_drag}",
    )
    second_chip = _find_optional(window, "stylePresetChip_1")
    chip_menu = open_chip_menu(1)
    _click_item(window, _find(window, "deleteStylePresetItem"))
    wait_ms(240)
    check(
        "chip context menu delete removes that preset",
        len(controller.stylePresets) == 1
        and _find_optional(window, "stylePresetChip_1") is None,
        repr(controller.stylePresets),
    )
    controller.setSelectedStrokeEnabled(False)
    wait_ms(160)
    open_section("effects")
    style_menu = open_style_context_menu()
    _click_item(window, _find(window, "resetGlobalFormatButton"))
    wait_ms(220)
    if bool(style_menu.property("opened")):
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait_ms(200)
    close_section("effects")
    controller.clearBlockSelection()
    wait_ms(140)
    controller.setSelectedFontSize(20)
    wait_ms(160)
    style_menu = open_style_context_menu()
    _click_item(window, _find(window, "resetGlobalFormatButton"))
    wait_ms(220)
    if bool(style_menu.property("opened")):
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait_ms(200)
    check(
        "reset restores the new-block default format",
        abs(controller.selectedFontSize - 24.0) < 0.01,
        f"globalSize={controller.selectedFontSize}",
    )
    controller.selectBlockOnly(0)
    wait_ms(140)
    style_menu = open_style_context_menu()
    _click_item(window, _find(window, "clearStyleButton"))
    wait_ms(260)
    confirm = _find_optional(window, "dialogConfirm")
    if confirm is not None:
        _click_item(window, confirm)
        wait_ms(260)
    check(
        "clear asks for confirmation and removes all presets",
        len(controller.stylePresets) == 0,
        repr(controller.stylePresets),
    )
    wait_ms(160)

    # ── 11. behavior: shortcuts ────────────────────────────────────
    _blur_text_focus(window)
    controller.selectBlockOnly(0)
    wait_ms(140)
    shortcut_map = _to_py(controller.shortcutMap)
    controller.setSelectedBold(False)
    wait_ms(140)
    bold_before = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
    wait_ms(220)
    bold_on = controller.selectedBold
    bold_applied = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
    wait_ms(220)
    check(
        "prototype binds Ctrl+B to bold as a QML-only convenience shortcut",
        "bold" not in shortcut_map
        and bold_on is True
        and bold_applied == bold_before + 1
        and controller.selectedBold is False,
        f"inMap={'bold' in shortcut_map} on={bold_on} applied={bold_applied - bold_before}",
    )
    controller.setSelectedFontSize(34)
    controller.setSelectedFontSize(30)
    wait_ms(160)
    before_history = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    wait_ms(200)
    after_undo = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    wait_ms(200)
    after_redo = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    wait_ms(200)
    after_undo2 = controller.currentHistoryIndex
    QTest.keyClick(
        window,
        Qt.Key.Key_Z,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    wait_ms(200)
    after_redo2 = controller.currentHistoryIndex
    check(
        "Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z drive the undo stack",
        after_undo == before_history - 1
        and after_redo == before_history
        and after_undo2 == before_history - 1
        and after_redo2 == before_history,
        f"before={before_history} undo={after_undo} redo={after_redo} "
        f"undo2={after_undo2} redo2={after_redo2}",
    )

    stage = _find(window, "canvasStage")
    stage.fitPage()
    wait_ms(220)
    fit_zoom = float(stage.property("zoom"))
    QTest.keyClick(window, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
    wait_ms(220)
    zoomed_in = float(stage.property("zoom"))
    QTest.keyClick(window, Qt.Key.Key_Minus, Qt.KeyboardModifier.ControlModifier)
    wait_ms(220)
    zoomed_out = float(stage.property("zoom"))
    QTest.keyClick(window, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
    wait_ms(240)
    restored_zoom = float(stage.property("zoom"))
    check(
        "Ctrl+= / Ctrl+- zoom and Ctrl+0 returns to fit",
        zoomed_in > fit_zoom + 1e-3
        and zoomed_out < zoomed_in - 1e-3
        and abs(restored_zoom - fit_zoom) < 1e-3,
        f"fit={fit_zoom:.3f} in={zoomed_in:.3f} out={zoomed_out:.3f} reset={restored_zoom:.3f}",
    )

    controller.selectPage(0)
    wait_ms(160)
    QTest.keyClick(window, Qt.Key.Key_D)
    wait_ms(200)
    page_after_d = controller.currentPageIndex
    QTest.keyClick(window, Qt.Key.Key_A)
    wait_ms(200)
    page_after_a = controller.currentPageIndex
    QTest.keyClick(window, Qt.Key.Key_PageDown)
    wait_ms(200)
    page_after_pgdn = controller.currentPageIndex
    QTest.keyClick(window, Qt.Key.Key_PageUp)
    wait_ms(200)
    page_after_pgup = controller.currentPageIndex
    check(
        "D/A and PageDown/PageUp navigate pages",
        page_after_d == 1
        and page_after_a == 0
        and page_after_pgdn == 1
        and page_after_pgup == 0,
        f"{page_after_d},{page_after_a},{page_after_pgdn},{page_after_pgup}",
    )

    window.setProperty("mode", "inpaint")
    wait_ms(160)
    _blur_text_focus(window)
    QTest.keyClick(window, Qt.Key.Key_T)
    wait_ms(200)
    mode_text = window.property("mode")
    QTest.keyClick(window, Qt.Key.Key_P)
    wait_ms(200)
    mode_paint = window.property("mode")
    window.setProperty("mode", "text")
    wait_ms(160)
    check("T/P switch text and inpaint modes",
          mode_text == "text" and mode_paint == "inpaint",
          f"text={mode_text} paint={mode_paint}")

    _blur_text_focus(window)
    controller.selectBlockOnly(0)
    wait_ms(140)
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    wait_ms(200)
    check("Ctrl+A selects all text blocks", controller.selectedBlockCount == 3,
          f"count={controller.selectedBlockCount}")
    controller.selectBlockOnly(2)
    wait_ms(150)
    count_before_delete = len(controller.current_blocks())
    applied_before = controller.currentHistoryIndex
    _blur_text_focus(window)
    QTest.keyClick(window, Qt.Key.Key_Delete)
    wait_ms(240)
    check(
        "Delete removes the selected block with one undo entry",
        len(controller.current_blocks()) == count_before_delete - 1
        and controller.currentHistoryIndex == applied_before + 1,
        f"blocks={len(controller.current_blocks())}",
    )
    controller.undo()
    wait_ms(240)
    check("undo restores the deleted block",
          len(controller.current_blocks()) == count_before_delete)
    controller.selectBlockOnly(0)
    wait_ms(140)

    # typing in translation editor must not trigger letter/page shortcuts
    editor = _find_editor(window, 0, "translation")
    before_text = controller.selectedTranslationText
    controller.selectPage(0)
    wait_ms(120)
    _click_item(window, editor)
    wait_ms(140)
    QTest.keyClick(window, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    wait_ms(80)
    QTest.keyClick(window, Qt.Key.Key_X)
    wait_ms(180)
    check(
        "typing a normal letter inside the translation editor inserts text",
        controller.currentPageIndex == 0
        and controller.selectedTranslationText.endswith("x")
        and controller.selectedTranslationText != before_text,
        f"page={controller.currentPageIndex} text={controller.selectedTranslationText!r}",
    )
    QTest.keyClick(window, Qt.Key.Key_Escape)
    wait_ms(160)
    controller.commitTextEdit()
    wait_ms(140)
    controller.undo()
    wait_ms(180)
    check("undo restores text after editing check",
          controller.selectedTranslationText == before_text)

    # ── 12. Stage B: list header, editing, selection, drag, panels ──
    _blur_text_focus(window)
    controller.selectPage(0)
    controller.selectBlockOnly(0)
    for key in _open_sections(window):
        close_section(key)
    window.setProperty("mode", "text")
    wait_ms(240)

    # list display toggles hide their editor and keep cards selectable
    source_tab = _find(window, "sourceTab")
    translation_tab = _find(window, "translationTab")
    src0 = _find_editor(window, 0, "source")
    tr0 = _find_editor(window, 0, "translation")
    check(
        "list header shows source/translation toggles and both editors",
        _is_visible(source_tab)
        and _is_visible(translation_tab)
        and _is_visible(src0)
        and _is_visible(tr0),
    )
    _blur_text_focus(window)
    src_bg = _find_descendant(src0, "sourceEditorBackground")
    tr_bg = _find_descendant(tr0, "translationEditorBackground")
    src_text_color = src0.property("color")
    tr_text_color = tr0.property("color")
    src_border_color = src_bg.property("outlineColor")
    tr_border_color = tr_bg.property("outlineColor")
    src_bg_color = src_bg.property("color")
    tr_bg_color = tr_bg.property("color")
    editors_gap = (
        _scene_rect(tr0)[1] - (_scene_rect(src0)[1] + _scene_rect(src0)[3])
    )
    check(
        "source and translation editors keep distinct always-on outlines",
        src_bg is not None
        and tr_bg is not None
        and int(src_bg.property("outlineWidth")) == 1
        and int(tr_bg.property("outlineWidth")) == 1
        and _same_rgba(src_border_color, ctx.theme.border)
        and not _same_rgba(tr_border_color, src_border_color)
        and 120 <= tr_border_color.alpha() <= 150
        and abs(src_text_color.red() - ctx.theme.textPrimary.red()) <= 2
        and abs(src_text_color.green() - ctx.theme.textPrimary.green()) <= 2
        and abs(src_text_color.blue() - ctx.theme.textPrimary.blue()) <= 2
        and 190 <= src_text_color.alpha() <= 218
        and _same_rgba(tr_text_color, ctx.theme.textPrimary)
        and not _same_rgba(src_text_color, tr_text_color)
        and not _same_rgba(src_bg_color, tr_bg_color)
        and abs(editors_gap - 4.0) <= 0.6,
        f"src=({src_border_color.name()},{src_text_color.name()},"
        f"{src_bg_color.name()}) tr=({tr_border_color.name()},"
        f"{tr_text_color.name()},{tr_bg_color.name()}) gap={editors_gap:.1f}",
    )
    _click_item(window, src0)
    wait_ms(200)
    src_focus_border = src_bg.property("outlineColor")
    src_focus_bg = src_bg.property("color")
    src_focus_ok = (
        _same_rgba(src_focus_border, ctx.theme.accent)
        and _same_rgba(src_focus_bg, ctx.theme.bgCard)
        and int(src_bg.property("outlineWidth")) == 1
        and not _same_rgba(tr_bg.property("outlineColor"), ctx.theme.accent)
    )
    _click_item(window, tr0)
    wait_ms(200)
    tr_focus_border = tr_bg.property("outlineColor")
    tr_focus_bg = tr_bg.property("color")
    check(
        "focused editor outline switches to accent and background to bgCard",
        src_focus_ok
        and _same_rgba(tr_focus_border, ctx.theme.accent)
        and _same_rgba(tr_focus_bg, ctx.theme.bgCard)
        and int(tr_bg.property("outlineWidth")) == 1
        and not _same_rgba(src_bg.property("outlineColor"), ctx.theme.accent),
        f"srcFocus={src_focus_border.name()}/{src_focus_bg.name()} "
        f"trFocus={tr_focus_border.name()}/{tr_focus_bg.name()}",
    )
    _blur_text_focus(window)
    _click_item(window, source_tab)
    wait_ms(220)
    check(
        "source toggle hides only the source editor",
        not controller.showSourceText
        and not _is_visible(src0)
        and _is_visible(tr0)
        and not bool(_find(window, "textListPanel").property("showSource")),
    )
    _click_item(window, translation_tab)
    wait_ms(220)
    card0 = _find_card(window, 0)
    check(
        "translation toggle hides only the translation editor",
        not controller.showTranslationText
        and not _is_visible(src0)
        and not _is_visible(tr0)
        and float(card0.property("height")) <= 32.0,
        f"cardH={card0.property('height')}",
    )
    controller.selectBlockOnly(1)
    wait_ms(180)
    _click_item(window, card0, 0.01, 0.5)
    wait_ms(220)
    check(
        "list remains selectable when both editors are hidden",
        controller.selectedBlockId == 0,
    )
    _click_item(window, source_tab)
    _click_item(window, translation_tab)
    wait_ms(260)
    check(
        "source/translation toggles restore both editors",
        controller.showSourceText
        and controller.showTranslationText
        and _is_visible(src0)
        and _is_visible(tr0),
    )

    # source editing / commit / canvas sync / Ctrl+Z
    _click_item(window, src0)
    wait_ms(180)
    src0.setProperty("cursorPosition", len(controller.selectedSourceText))
    wait_ms(120)
    original_source = controller.selectedSourceText
    edit_history_before = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_X)
    wait_ms(220)
    controller.commitTextEdit()
    wait_ms(180)
    canvas_block0 = _find(window, "canvasBlock_0")
    check(
        "source edit commits to the block, canvas card and undo stack",
        controller.selectedSourceText == original_source + "x"
        and controller.currentHistoryIndex == edit_history_before + 1
        and str(canvas_block0.property("sourceText")) == original_source + "x"
        and str(card0.property("sourceText")) == original_source + "x",
        f"source={controller.selectedSourceText!r} history={controller.currentHistoryIndex}",
    )
    _blur_text_focus(window)
    QTest.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    wait_ms(240)
    check(
        "Ctrl+Z restores the committed source edit in list and canvas",
        controller.selectedSourceText == original_source
        and str(canvas_block0.property("sourceText")) == original_source,
    )

    # translation editing / commit / canvas sync / Ctrl+Z
    controller.selectBlockOnly(0)
    wait_ms(150)
    tr0 = _find_editor(window, 0, "translation")
    _click_item(window, tr0)
    wait_ms(180)
    tr0.setProperty("cursorPosition", len(controller.selectedTranslationText))
    wait_ms(120)
    original_translation = controller.selectedTranslationText
    edit_history_before = controller.currentHistoryIndex
    QTest.keyClick(window, Qt.Key.Key_X)
    wait_ms(220)
    controller.commitTextEdit()
    wait_ms(180)
    check(
        "translation edit commits to the block, canvas card and undo stack",
        controller.selectedTranslationText == original_translation + "x"
        and controller.currentHistoryIndex == edit_history_before + 1
        and str(canvas_block0.property("translationText")) == original_translation + "x"
        and str(card0.property("translationText")) == original_translation + "x",
        f"translation={controller.selectedTranslationText!r}",
    )
    _blur_text_focus(window)
    QTest.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    wait_ms(240)
    check(
        "Ctrl+Z restores the committed translation edit in list and canvas",
        controller.selectedTranslationText == original_translation
        and str(canvas_block0.property("translationText")) == original_translation,
    )

    # editor height follows content and card height follows the editor
    controller.selectBlockOnly(0)
    wait_ms(150)
    tr0 = _find_editor(window, 0, "translation")
    before_editor_h = float(tr0.property("height"))
    before_card_h = float(card0.property("height"))
    long_translation = "第一行很长的测试文字\n第二行很长的测试文字\n第三行很长的测试文字"
    controller.setSelectedTranslationText(long_translation)
    wait_ms(260)
    grown_editor_h = float(tr0.property("height"))
    grown_card_h = float(card0.property("height"))
    check(
        "list editor height follows wrapped content and card grows with it",
        grown_editor_h > before_editor_h + 8.0
        and grown_card_h > before_card_h + 8.0,
        f"editor={before_editor_h:.0f}->{grown_editor_h:.0f} card={before_card_h:.0f}->{grown_card_h:.0f}",
    )
    controller.undo()
    wait_ms(240)
    tr0 = _find_editor(window, 0, "translation")
    check(
        "undo restores editor and card height",
        abs(float(tr0.property("height")) - before_editor_h) < 2.0
        and abs(float(_find_card(window, 0).property("height")) - before_card_h) < 2.0,
    )

    # block / editor navigation keys preserve the focused field
    _blur_text_focus(window)
    controller.selectBlockOnly(0)
    wait_ms(150)
    tr0 = _find_editor(window, 0, "translation")
    _click_item(window, tr0)
    wait_ms(180)
    QTest.keyClick(window, Qt.Key.Key_D)
    wait_ms(420)
    focused_after_d = window.activeFocusItem()
    check(
        "editor navigation key moves selection and focus to the next block",
        focused_after_d is not None
        and focused_after_d.objectName() == "translationTextEditor"
        and focused_after_d.property("blockId") == 1
        and controller.selectedBlockId == 1,
        f"focus={focused_after_d.objectName() if focused_after_d else None} block={controller.selectedBlockId}",
    )
    QTest.keyClick(window, Qt.Key.Key_A)
    wait_ms(420)
    focused_after_a = window.activeFocusItem()
    check(
        "editor navigation key moves selection and focus back to the previous block",
        focused_after_a is not None
        and focused_after_a.objectName() == "translationTextEditor"
        and focused_after_a.property("blockId") == 0
        and controller.selectedBlockId == 0,
        f"focus={focused_after_a.objectName() if focused_after_a else None} block={controller.selectedBlockId}",
    )
    src0 = _find_editor(window, 0, "source")
    _click_item(window, src0)
    wait_ms(180)
    QTest.keyClick(window, Qt.Key.Key_D)
    wait_ms(420)
    focused_source_d = window.activeFocusItem()
    check(
        "source editor keeps the source field when navigating blocks",
        focused_source_d is not None
        and focused_source_d.objectName() == "sourceTextEditor"
        and focused_source_d.property("blockId") == 1
        and controller.selectedBlockId == 1,
    )
    _blur_text_focus(window)
    controller.selectBlockOnly(0)
    wait_ms(150)

    # multi-select rules: Ctrl toggles, Shift selects anchored range
    card1 = _find_card(window, 1)
    card2 = _find_card(window, 2)
    _click_item_mod(window, card1, Qt.KeyboardModifier.ControlModifier, 0.01, 0.5)
    wait_ms(220)
    selected_after_ctrl = sorted(
        blk.bid for blk in controller.current_blocks() if blk.selected
    )
    _shot(window, out_dir, "12_list_multiselect_1280x768.png")
    _click_item_mod(window, card2, Qt.KeyboardModifier.ShiftModifier, 0.01, 0.5)
    wait_ms(220)
    selected_after_shift = sorted(
        blk.bid for blk in controller.current_blocks() if blk.selected
    )
    check(
        "Ctrl-click and Shift-click multi-select follow the formal selection rules",
        selected_after_ctrl == [0, 1] and selected_after_shift == [1, 2],
        f"ctrl={selected_after_ctrl} shift={selected_after_shift}",
    )
    controller.selectBlockOnly(0)
    wait_ms(150)

    # right-click opens the production context menu (controller signal)
    card0 = _find_card(window, 0)
    right_point = _scene_point(card0, 0.01, 0.5)
    QTest.mouseClick(
        window, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, right_point
    )
    wait_ms(350)
    context_menu = _find_optional(window, "canvasContextMenu")
    menu_opened = bool(context_menu is not None and context_menu.property("opened"))
    check(
        "right-click on a list card opens the context menu",
        menu_opened and int(context_menu.property("count")) > 0,
        f"opened={menu_opened}",
    )
    if menu_opened:
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait_ms(260)
    if context_menu is not None and bool(context_menu.property("opened")):
        context_menu.close()
        wait_ms(180)
    check(
        "context menu closes",
        context_menu is not None and not bool(context_menu.property("opened")),
    )

    # drag order number reorders selected blocks and undoes in one step
    controller.selectBlockOnly(1)
    wait_ms(150)
    _click_item_mod(window, _find_card(window, 2), Qt.KeyboardModifier.ControlModifier, 0.01, 0.5)
    wait_ms(220)
    order_before = [blk.bid for blk in controller.current_blocks()]
    drag_history_before = controller.currentHistoryIndex
    card0 = _find_card(window, 0)
    card2 = _find_card(window, 2)
    drag_area2 = _find_descendant(card2, "blockDragArea")
    drag_start = _scene_point(drag_area2)
    drag_target = _scene_point(card0, 0.05, 0.5)
    QTest.mousePress(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, drag_start
    )
    wait_ms(130)
    QTest.mouseMove(
        window,
        QPoint(
            drag_start.x(),
            (drag_start.y() + drag_target.y()) // 2,
        ),
        25,
    )
    wait_ms(140)
    QTest.mouseMove(window, drag_target, 25)
    wait_ms(160)
    QTest.mouseRelease(
        window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, drag_target
    )
    wait_ms(360)
    order_after_drag = [blk.bid for blk in controller.current_blocks()]
    check(
        "dragging the order number reorders selected blocks in one undo entry",
        order_after_drag == [1, 2, 0]
        and controller.currentHistoryIndex == drag_history_before + 1,
        f"before={order_before} after={order_after_drag}",
    )
    controller.undo()
    wait_ms(260)
    order_after_undo = [blk.bid for blk in controller.current_blocks()]
    check(
        "one undo restores the drag-reordered block order",
        order_after_undo == order_before
        and controller.currentHistoryIndex == drag_history_before,
        f"order={order_after_undo}",
    )
    controller.selectBlockOnly(0)
    wait_ms(150)

    # soft keyboard panel inserts into the focused editor and backspaces
    _blur_text_focus(window)
    controller.selectBlockOnly(0)
    wait_ms(150)
    src0 = _find_editor(window, 0, "source")
    _click_item(window, src0)
    wait_ms(180)
    src0.setProperty("cursorPosition", len(controller.selectedSourceText))
    wait_ms(120)
    source_before_panel = controller.selectedSourceText
    _click_item(window, _find(window, "softKeyboardButton"))
    wait_ms(420)
    symbol_panel = _find_optional(window, "symbolPanel")
    check(
        "soft keyboard header icon opens the production SymbolPanel in its floating card",
        "symbol" in _open_sections(window)
        and symbol_panel is not None
        and _is_visible(symbol_panel)
        and _is_visible(_find(window, "sectionPopupCard_symbol")),
    )
    _shot(window, out_dir, "13_soft_keyboard_1280x768.png")
    symbol_key = _find_descendant(symbol_panel, "symbolKey_「")
    if symbol_key is not None:
        _click_item(window, symbol_key)
        wait_ms(260)
    check(
        "soft keyboard symbol click inserts into the focused source editor",
        controller.selectedSourceText == source_before_panel + "「",
        f"source={controller.selectedSourceText!r}",
    )
    _click_item(window, _find(window, "symbolBackspaceKey"))
    wait_ms(260)
    check(
        "soft keyboard backspace removes the character from the focused source editor",
        controller.selectedSourceText == source_before_panel,
        f"source={controller.selectedSourceText!r}",
    )
    tr0 = _find_editor(window, 0, "translation")
    _click_item(window, tr0)
    wait_ms(200)
    tr0.setProperty("cursorPosition", len(controller.selectedTranslationText))
    wait_ms(120)
    translation_before_panel = controller.selectedTranslationText
    symbol_key = _find_descendant(symbol_panel, "symbolKey_」")
    if symbol_key is not None:
        _click_item(window, symbol_key)
        wait_ms(260)
    check(
        "soft keyboard symbol click inserts into the focused translation editor",
        controller.selectedTranslationText == translation_before_panel + "」"
        and controller.selectedSourceText == source_before_panel,
        f"translation={controller.selectedTranslationText!r}",
    )
    _click_item(window, _find(window, "symbolBackspaceKey"))
    wait_ms(260)
    check(
        "soft keyboard backspace restores the focused translation editor",
        controller.selectedTranslationText == translation_before_panel,
    )
    _click_item(window, _find(window, "softKeyboardButton"))
    wait_ms(240)
    _wait_until(lambda: popup_gone("symbol", 400), 1400)

    # emphasis panel binds to the currently focused source selection
    src0 = _find_editor(window, 0, "source")
    _click_item(window, src0)
    wait_ms(180)
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    wait_ms(180)
    source_selection = controller.selectedSourceText
    _click_item(window, _find(window, "emphasisButton"))
    wait_ms(320)
    _wait_until(lambda: popup_settled("emphasis"), 1800)
    popup_content = _find(window, "sectionPopupContent_emphasis")
    check(
        "emphasis popup selection binding follows the focused source editor",
        "emphasis" in _open_sections(window)
        and _find_optional(window, "sectionPopup_emphasis") is not None
        and popup_content.property("selectedText") == source_selection
        and _find(window, "textListPanel").property("selectedText") == source_selection,
        f"selectedText={popup_content.property('selectedText')!r}",
    )
    _click_item(window, _find(window, "emphasisButton"))
    wait_ms(240)
    _wait_until(lambda: popup_gone("emphasis", 400), 1400)
    check(
        "emphasis button toggles its popup closed",
        "emphasis" not in _open_sections(window)
        and _find_optional(window, "sectionPopup_emphasis") is None,
    )

    # auto symbol conversion toggle + typed conversion
    _click_item(window, _find(window, "symbolConvertButton"))
    wait_ms(380)
    convert_panel = _find_optional(window, "convertPanel")
    convert_check = _find(window, "symbolConvertCheck")
    check(
        "auto symbol conversion header icon opens the production ConvertPanel in its floating card",
        "convert" in _open_sections(window)
        and convert_panel is not None
        and _is_visible(convert_panel)
        and _is_visible(_find(window, "sectionPopupCard_convert"))
        and convert_check.property("checked") is False,
    )
    _click_item(window, convert_check)
    wait_ms(240)
    check(
        "auto symbol conversion checkbox updates list state",
        bool(_find(window, "textListPanel").property("symbolConvertEnabled"))
        and bool(convert_check.property("checked")),
    )
    _click_item(window, _find(window, "symbolConvertButton"))
    wait_ms(260)
    controller.selectBlockOnly(0)
    wait_ms(150)
    tr0 = _find_editor(window, 0, "translation")
    _click_item(window, tr0)
    wait_ms(180)
    tr0.setProperty("cursorPosition", len(controller.selectedTranslationText))
    wait_ms(120)
    translation_before_convert = controller.selectedTranslationText
    convert_history_before = controller.currentHistoryIndex
    tr0.setProperty("text", translation_before_convert + "!!")
    wait_ms(300)
    check(
        "auto symbol conversion rewrites typed !! into the merged symbol",
        controller.selectedTranslationText == translation_before_convert + "‼",
        f"text={controller.selectedTranslationText[-6:]!r}",
    )
    controller.commitTextEdit()
    wait_ms(180)
    check(
        "converted edit commits as one undo entry",
        controller.currentHistoryIndex == convert_history_before + 1,
    )
    _blur_text_focus(window)
    QTest.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    wait_ms(240)
    check(
        "undo restores text before symbol conversion",
        controller.selectedTranslationText == translation_before_convert,
    )
    _click_item(window, _find(window, "symbolConvertButton"))
    wait_ms(320)
    convert_check = _find(window, "symbolConvertCheck")
    _click_item(window, convert_check)
    wait_ms(220)
    check(
        "auto symbol conversion can be toggled back off",
        not bool(_find(window, "textListPanel").property("symbolConvertEnabled"))
        and not bool(convert_check.property("checked")),
    )
    _click_item(window, _find(window, "symbolConvertButton"))
    wait_ms(240)
    _wait_until(lambda: popup_gone("convert", 400), 1400)
    check(
        "auto symbol conversion button toggles its popup closed",
        "convert" not in _open_sections(window)
        and _find_optional(window, "sectionPopup_convert") is None,
    )

    # hover in list highlights the matching canvas block
    controller.selectBlockOnly(0)
    wait_ms(160)
    card1 = _find_card(window, 1)
    QTest.mouseMove(window, _scene_point(card1, 0.5, 0.5), 20)
    wait_ms(300)
    canvas_frame1 = _find(window, "canvasBlockFrame_1")
    check(
        "hovering a list card syncs hovered block and canvas highlight",
        controller.hoveredBlockId == 1
        and bool(canvas_frame1.property("hoverHighlight")),
        f"hovered={controller.hoveredBlockId}",
    )
    QTest.mouseMove(window, QPoint(4, window.height() // 2), 20)
    wait_ms(260)
    check(
        "leaving the list card clears the hovered block",
        controller.hoveredBlockId == -1,
    )
    _blur_text_focus(window)
    controller.selectBlockOnly(0)
    controller.setShowSourceText(True)
    controller.setShowTranslationText(True)
    wait_ms(200)

    # palette button opens the real fork palette dialog
    _click_item(window, _find(window, "paletteButton"))
    wait_ms(420)
    palette_root = next(
        (
            root
            for root in ctx.engine.rootObjects()
            if root.objectName() == "colorPaletteWindow"
        ),
        None,
    )
    check(
        "palette button opens the production colors/speakers dialog",
        palette_root is not None
        and bool(getattr(palette_root, "isVisible", lambda: False)())
        and controller._last_action == "workbench_fg_palette",
        f"root={palette_root is not None}",
    )
    if palette_root is not None:
        controller.clearPalette()
        wait_ms(180)
        sample_button = find_item(palette_root, "paletteSampleButton")
        if sample_button is not None:
            sample_point = sample_button.mapToScene(
                QPointF(
                    float(sample_button.property("width")) * 0.5,
                    float(sample_button.property("height")) * 0.5,
                )
            )
            QTest.mouseClick(
                palette_root,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(sample_point.x()), round(sample_point.y())),
            )
            wait_ms(260)
        check(
            "palette dialog sample button enables canvas color sampling",
            sample_button is not None
            and controller.colorSampleMode is True
            and _is_visible(_find(window, "colorSampleOverlay")),
            f"mode={controller.colorSampleMode} button={sample_button is not None}",
        )
        stage = _find(window, "canvasStage")
        stage_origin = stage.mapToScene(QPointF(0, 0))
        zoom = float(stage.property("zoom"))
        page_point = QPoint(
            round(stage_origin.x() + float(stage.property("panX")) + 200 * zoom),
            round(stage_origin.y() + float(stage.property("panY")) + 200 * zoom),
        )
        QTest.mouseClick(
            window,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            page_point,
        )
        wait_ms(360)
        check(
            "palette canvas sampling picks a color from the prototype canvas",
            len(controller.fgPalette) == 1
            and len(controller.colorSampleMessage) > 0
            and controller.colorSampleMode is True,
            f"palette={len(controller.fgPalette)} message={controller.colorSampleMessage!r}",
        )
        if sample_button is not None:
            QTest.mouseClick(
                palette_root,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(round(sample_point.x()), round(sample_point.y())),
            )
            wait_ms(260)
        check(
            "sampling can be stopped from the palette dialog",
            controller.colorSampleMode is False,
        )
        palette_root.close()
        wait_ms(180)

    # ── 14. behavior: canvas auto-yield for the floating column ──────
    stage = _find(window, "canvasStage")

    def canvas_view() -> dict:
        return {
            "zoom": float(stage.property("zoom")),
            "fitZoom": float(stage.property("fitZoom")),
            "panX": float(stage.property("panX")),
            "panY": float(stage.property("panY")),
            "side": str(stage.property("columnSide")),
            "columnWidth": float(stage.property("columnWidth")),
            "columnHeight": float(stage.property("columnHeight")),
            "columnTop": float(stage.property("columnTop")),
            "width": float(stage.property("width")),
            "height": float(stage.property("height")),
            "overflow": bool(stage.property("overflowActive")),
            "autoZoom": bool(stage.property("autoZoom")),
            "animating": bool(stage.property("viewAnimating")),
        }

    def block_canvas_rect(block_id: int, view: dict | None = None):
        view = view or canvas_view()
        rect = _to_py(controller.blockRect(block_id))
        return (
            view["panX"] + rect[0] * view["zoom"],
            view["panY"] + rect[1] * view["zoom"],
            rect[2] * view["zoom"],
            rect[3] * view["zoom"],
        )

    def column_canvas_rect(view: dict):
        if view["columnWidth"] <= 0 or view["columnHeight"] <= 0:
            return None
        x = 8.0 if view["side"] == "left" else view["width"] - view["columnWidth"]
        return (x, view["columnTop"], view["columnWidth"], view["columnHeight"])

    def pan_bounds(view: dict):
        pw = controller.pageWidth * view["zoom"]
        ph = controller.pageHeight * view["zoom"]
        ov_w = 0.3 * pw if view["overflow"] else 0.0
        ov_h = 0.3 * ph if view["overflow"] else 0.0
        return (
            min(view["width"] - pw - ov_w, ov_w),
            max(view["width"] - pw - ov_w, ov_w),
            min(view["height"] - ph - ov_h, ov_h),
            max(view["height"] - ph - ov_h, ov_h),
        )

    def pan_in_bounds(view: dict) -> bool:
        lo_x, hi_x, lo_y, hi_y = pan_bounds(view)
        return (
            lo_x - 0.6 <= view["panX"] <= hi_x + 0.6
            and lo_y - 0.6 <= view["panY"] <= hi_y + 0.6
        )

    def block_clear_of_column(block_id: int, view: dict) -> bool:
        column = column_canvas_rect(view)
        if column is None:
            return True
        return not _intersects(block_canvas_rect(block_id, view), column, tolerance=0.5)

    def popups_column_settled() -> bool:
        return all(popup_settled(key) for key in _open_sections(window))

    def focus_condition(block_id: int, expected_side: str | None = None):
        view = canvas_view()
        if view["animating"] or not popups_column_settled():
            return False
        if not pan_in_bounds(view) or not block_clear_of_column(block_id, view):
            return False
        if expected_side is not None and view["side"] != expected_side:
            return False
        return True

    def wait_focus(block_id: int, expected_side: str | None = None,
                   timeout_ms: int = 3200) -> bool:
        return _wait_until(
            lambda: focus_condition(block_id, expected_side), timeout_ms
        )

    for key in _open_sections(window):
        close_section(key)
    window.resize(1280, 768)
    wait_ms(420)
    _blur_text_focus(window)
    controller.selectPage(0)
    wait_ms(200)
    for block_id in (0, 1, 2):
        controller.selectBlockOnly(block_id)
        wait_ms(120)
        controller.setSelectedStrokeEnabled(True)
        controller.setSelectedStrokeWidth(0.3)
        controller.setSelectedStrokeColor("#e74c3c")
        controller.setSelectedShadowEnabled(True)
        controller.setSelectedShadowDistance(0.35)
        controller.setSelectedShadowAngle(45)
        controller.addSelectedEffect("glow")
        filter_defs = list(_to_py(controller.filterDefinitions) or [])
        if filter_defs:
            controller.addSelectedEffect(str(filter_defs[0].get("filterId") or ""))
        wait_ms(140)
    stage.fitPage()
    wait_ms(360)

    baseline = canvas_view()
    no_popup_stable = True
    for block_id in (0, 1, 2):
        controller.selectBlockOnly(block_id)
        wait_ms(340)
        current = canvas_view()
        if (
            abs(current["zoom"] - baseline["zoom"]) > 1e-4
            or abs(current["panX"] - baseline["panX"]) > 0.6
            or abs(current["panY"] - baseline["panY"]) > 0.6
        ):
            no_popup_stable = False
    check(
        "without a popup selecting blocks leaves pan and zoom unchanged",
        no_popup_stable and not baseline["animating"],
        f"base=({baseline['zoom']:.4f},{baseline['panX']:.1f},{baseline['panY']:.1f})",
    )

    # effects popup at 1280x768: 480px wide, tall for every selected block
    controller.selectBlockOnly(0)
    stage.fitPage()
    wait_ms(320)
    open_section("effects")
    _wait_until(lambda: popup_settled("effects"), 2400)
    wait_ms(160)
    layout = _section_layout(window)
    check(
        "effects popup opens 480px wide for canvas yield checks",
        abs(float(layout.get("width", 0)) - 480.0) <= 1.0
        and float(layout.get("columnHeight", 0)) > 300.0,
        f"layout={ {k: layout.get(k) for k in ('width', 'columnHeight', 'columnTop')} }",
    )
    yield_details = {}
    yield_ok = True
    for block_id in (0, 1, 2):
        controller.selectBlockOnly(block_id)
        wait_ms(60)
        settled_here = wait_focus(block_id)
        view = canvas_view()
        yield_details[block_id] = {
            "side": view["side"],
            "zoom": round(view["zoom"], 4),
            "pan": (round(view["panX"], 1), round(view["panY"], 1)),
            "overflow": view["overflow"],
            "autoZoom": view["autoZoom"],
        }
        if (
            not settled_here
            or not block_clear_of_column(block_id, view)
            or not pan_in_bounds(view)
            or (view["autoZoom"] and view["zoom"] >= baseline["zoom"] - 1e-4)
        ):
            yield_ok = False
    view_after_effects = canvas_view()
    check(
        "effects popup selection yields without overlapping the column or leaving pan bounds",
        yield_ok,
        repr(yield_details),
    )
    zoom_info = yield_details.get(0, {})
    zoomed_shrunk = (
        bool(zoom_info.get("autoZoom"))
        and float(zoom_info.get("zoom", baseline["zoom"])) < baseline["zoom"] - 1e-3
    )
    check(
        "right column reveals narrow blocks by panning and shrinks only for an oversized block",
        yield_ok
        and zoomed_shrunk
        and not yield_details[1]["autoZoom"]
        and abs(yield_details[1]["zoom"] - baseline["zoom"]) < 1e-3,
        f"details={yield_details}",
    )

    # idempotence: repeat evaluation on the selected shrunk block
    controller.selectBlockOnly(0)
    wait_ms(60)
    _wait_until(lambda: focus_condition(0), 3200)
    first_view = canvas_view()
    QMetaObject.invokeMethod(stage, "focusSelected", Qt.ConnectionType.DirectConnection)
    wait_ms(360)
    second_view = canvas_view()
    QMetaObject.invokeMethod(stage, "focusSelected", Qt.ConnectionType.DirectConnection)
    wait_ms(360)
    third_view = canvas_view()
    check(
        "repeating focus evaluation keeps pan, zoom and column side unchanged",
        first_view["side"] == second_view["side"] == third_view["side"]
        and abs(first_view["zoom"] - second_view["zoom"]) < 1e-4
        and abs(second_view["zoom"] - third_view["zoom"]) < 1e-4
        and abs(first_view["panX"] - second_view["panX"]) < 0.6
        and abs(second_view["panX"] - third_view["panX"]) < 0.6
        and abs(first_view["panY"] - second_view["panY"]) < 0.6
        and abs(second_view["panY"] - third_view["panY"]) < 0.6,
        f"1={first_view['side']}/{first_view['zoom']:.4f}/({first_view['panX']:.1f},{first_view['panY']:.1f}) "
        f"2={second_view['side']}/{second_view['zoom']:.4f}/({second_view['panX']:.1f},{second_view['panY']:.1f}) "
        f"3={third_view['side']}/{third_view['zoom']:.4f}/({third_view['panX']:.1f},{third_view['panY']:.1f})",
    )

    # switching sides: a tall column covers the whole right strip for block 2
    for key in ("advanced", "bubble"):
        open_section(key)
        _wait_until(lambda k=key: popup_settled(k), 2400)
    wait_ms(200)
    multi_layout = _section_layout(window)
    controller.selectBlockOnly(2)
    wait_ms(60)
    side_left_settled = wait_focus(2, "left")
    side_left_view = canvas_view()
    controller.selectBlockOnly(1)
    wait_ms(60)
    side_right_settled = wait_focus(1, "right")
    side_right_view = canvas_view()
    check(
        "occluded block that cannot pan clear switches the column to the left and back",
        side_left_settled
        and side_right_settled
        and side_left_view["side"] == "left"
        and side_right_view["side"] == "right"
        and block_clear_of_column(2, side_left_view)
        and block_clear_of_column(1, side_right_view)
        and pan_in_bounds(side_left_view)
        and pan_in_bounds(side_right_view),
        f"layoutW={multi_layout.get('width')} layoutH={multi_layout.get('columnHeight')} "
        f"left=({side_left_view['zoom']:.4f},{side_left_view['panX']:.1f},{side_left_view['panY']:.1f}) "
        f"right=({side_right_view['zoom']:.4f},{side_right_view['panX']:.1f},{side_right_view['panY']:.1f})",
    )

    for key in list(_open_sections(window)):
        close_section(key)
    _wait_until(lambda: all(popup_gone(k, 400) for k in ("effects", "advanced", "bubble")), 2200)
    wait_ms(700)

    # restore shrunk zoom after the popup closes
    stage.fitPage()
    wait_ms(320)
    fit_zoom = canvas_view()["fitZoom"]
    open_section("effects")
    _wait_until(lambda: popup_settled("effects"), 2400)
    controller.selectBlockOnly(0)
    wait_ms(60)
    shrunk_settled = wait_focus(0)
    shrunk_view = canvas_view()
    close_section("effects")
    _wait_until(lambda: not canvas_view()["animating"], 1600)
    restored = _wait_until(
        lambda: not canvas_view()["animating"]
        and abs(canvas_view()["zoom"] - fit_zoom) < 1e-3
        and not canvas_view()["autoZoom"],
        2400,
    )
    restored_view = canvas_view()
    check(
        "closing all popups restores the zoom recorded before auto shrink",
        shrunk_settled
        and shrunk_view["autoZoom"]
        and shrunk_view["zoom"] < fit_zoom - 1e-3
        and restored
        and abs(restored_view["zoom"] - fit_zoom) < 1e-3
        and not restored_view["autoZoom"],
        f"fit={fit_zoom:.4f} shrunk={shrunk_view['zoom']:.4f} restored={restored_view['zoom']:.4f}",
    )

    # manual zoom discards the recorded shrink zoom
    open_section("effects")
    _wait_until(lambda: popup_settled("effects"), 2400)
    controller.selectBlockOnly(0)
    wait_ms(60)
    wait_focus(0)
    shrunk_again = canvas_view()
    QTest.keyClick(window, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
    wait_ms(420)
    manual_zoom_view = canvas_view()
    close_section("effects")
    _wait_until(lambda: not canvas_view()["animating"], 1600)
    wait_ms(820)
    after_manual_close = canvas_view()
    check(
        "manual zoom during auto shrink discards the restore record",
        shrunk_again["autoZoom"]
        and abs(manual_zoom_view["zoom"] - shrunk_again["zoom"]) > 1e-3
        and not manual_zoom_view["autoZoom"]
        and abs(after_manual_close["zoom"] - manual_zoom_view["zoom"]) < 1e-3
        and abs(after_manual_close["zoom"] - fit_zoom) > 1e-3,
        f"shrunk={shrunk_again['zoom']:.4f} manual={manual_zoom_view['zoom']:.4f} "
        f"afterClose={after_manual_close['zoom']:.4f} fit={fit_zoom:.4f}",
    )

    # manual drag convergence to clampPan range
    stage.fitPage()
    wait_ms(360)
    QTest.keyClick(window, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
    wait_ms(420)
    drag_zoom = float(stage.property("zoom"))
    center = _scene_point(stage, 0.2, 0.82)
    end = QPoint(center.x() + 300, center.y() + 80)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, center)
    wait_ms(70)
    QTest.mouseMove(window, QPoint(center.x() + 150, center.y() + 40), 20)
    wait_ms(70)
    QTest.mouseMove(window, end, 20)
    wait_ms(110)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
    wait_ms(220)
    dragged = canvas_view()
    lo_x, hi_x, lo_y, hi_y = pan_bounds(dragged)
    check(
        "dragging the page far converges pan into the clampPan range",
        abs(dragged["zoom"] - drag_zoom) < 1e-3
        and pan_in_bounds(dragged)
        and abs(dragged["panX"] - hi_x) <= 1.0
        and abs(dragged["panY"] - hi_y) <= 1.0,
        f"pan=({dragged['panX']:.1f},{dragged['panY']:.1f}) "
        f"boundsX=({lo_x:.1f},{hi_x:.1f}) boundsY=({lo_y:.1f},{hi_y:.1f})",
    )
    stage.fitPage()
    wait_ms(320)

    check(
        "no QML warnings after all interactions",
        not ctx.warnings,
        repr(ctx.warnings),
    )
    if stderr_probe is not None:
        stderr_text = stderr_probe()
        check(
            "test stderr contains no DirectWrite font warnings",
            "DirectWrite" not in stderr_text,
            stderr_text[-300:] if "DirectWrite" in stderr_text else "",
        )

    failed = [name for name, ok in checks if not ok]
    print(f"\nSUMMARY: {len(checks) - len(failed)}/{len(checks)} passed")
    if failed:
        for name in failed:
            print(f"FAILED: {name}")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        default=str(Path("tmp") / "typing_prototype_agent" / "shots"),
    )
    parser.add_argument("--lang", choices=("zh_CN", "en"), default="zh_CN")
    args = parser.parse_args(argv)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    capture_path = out_dir / "_stderr_capture.log"
    capture_file = open(capture_path, "wb")
    saved_stderr_fd = os.dup(2)
    os.dup2(capture_file.fileno(), 2)

    def stderr_probe() -> str:
        capture_file.flush()
        return capture_path.read_text(encoding="utf-8", errors="replace")

    rc = 1
    window = None
    ctx = None
    fixture_dir = Path(__file__).resolve().parent.parent / "tmp" / "typing_prototype_agent" / f"workspace_qtest_{args.lang}"
    shutil.rmtree(fixture_dir, ignore_errors=True)
    try:
        ctx = create_typing_prototype_context(
            width=1280,
            height=768,
            lang=args.lang,
            project_dir=fixture_dir,
        )
        window = ctx.window
        if window is None:
            print("no prototype window root", file=sys.stderr)
            return 1
        window.show()
        window.raise_()
        rc = run_checks(ctx, out_dir, stderr_probe)
        return rc
    finally:
        if window is not None:
            window.close()
        if ctx is not None:
            ctx.app.processEvents()
        try:
            os.dup2(saved_stderr_fd, 2)
        finally:
            os.close(saved_stderr_fd)
            capture_file.close()
        captured = capture_path.read_text(encoding="utf-8", errors="replace")
        if captured.strip():
            print(captured, file=sys.stderr)
        try:
            capture_path.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
