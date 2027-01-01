"""QML-facing design tokens and palette bridge (PySide6 / Qt Quick).

The QML side never hard-codes palette values or spacing: ``Theme.qml`` forwards
every property of this object.  Colors come from ``config/themes.json`` (single
source shared with the existing QSS theme system) and spacing/radius/typography
tokens come from ``utils/design_tokens.py``.

Only QtCore/QtGui are imported here — no QtWidgets, so a QML process never
loads the widget stack or mixes PySide6 with the legacy PyQt6 process.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from PySide6.QtCore import QObject, Property, Signal, Slot
from PySide6.QtGui import QColor

from utils import design_tokens as tokens
from utils import shared

_ROOT = Path(__file__).resolve().parent.parent
_THEMES_PATH = _ROOT / "config" / "themes.json"

_RGBA_RE = re.compile(
    r"^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)"
    r"(?:\s*,\s*([\d.]+)(%?))?\s*\)$",
    re.IGNORECASE,
)


def _clamp_channel(value: float) -> int:
    return max(0, min(255, int(round(value))))


def parse_css_color(value: object, fallback: str = "#000000") -> QColor:
    """Parse the subset of CSS colors used by ``config/themes.json``.

    Supports ``#rrggbb``, ``#aarrggbb``, ``rgb(...)`` and ``rgba(..., N%)``.
    """
    if not isinstance(value, str):
        return QColor(fallback)
    text = value.strip()
    if text.startswith("#"):
        color = QColor(text)
        return color if color.isValid() else QColor(fallback)
    match = _RGBA_RE.match(text)
    if not match:
        color = QColor(text)
        return color if color.isValid() else QColor(fallback)
    r, g, b = (float(match.group(i)) for i in range(1, 4))
    alpha = 255.0
    if match.group(4) is not None:
        raw_alpha = float(match.group(4))
        if match.group(5) == "%":
            alpha = raw_alpha / 100.0 * 255.0
        elif raw_alpha <= 1.0:
            alpha = raw_alpha * 255.0
        else:
            alpha = raw_alpha
    return QColor(
        _clamp_channel(r), _clamp_channel(g), _clamp_channel(b),
        _clamp_channel(alpha),
    )


def _rgb_parts(value: object) -> tuple[int, int, int, float] | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.startswith("#"):
        color = QColor(text)
        if not color.isValid():
            return None
        return color.red(), color.green(), color.blue(), color.alphaF()
    match = _RGBA_RE.match(text)
    if not match:
        return None
    r, g, b = (float(match.group(i)) for i in range(1, 4))
    alpha = 1.0
    if match.group(4) is not None:
        raw_alpha = float(match.group(4))
        if match.group(5) == "%":
            alpha = raw_alpha / 100.0
        elif raw_alpha > 1.0:
            alpha = raw_alpha / 255.0
        else:
            alpha = raw_alpha
    return _clamp_channel(r), _clamp_channel(g), _clamp_channel(b), max(0.0, min(1.0, alpha))


def _mix_over(tint: object, base: object, override_alpha: float | None = None) -> QColor:
    """Pre-blend a translucent tint over an opaque card base (matches QSS solid tint)."""
    tint_parts = _rgb_parts(tint)
    base_color = parse_css_color(base, "#ffffff")
    if tint_parts is None:
        return base_color
    r, g, b, alpha = tint_parts
    if override_alpha is not None:
        alpha = override_alpha
    return QColor(
        _clamp_channel(r * alpha + base_color.red() * (1 - alpha)),
        _clamp_channel(g * alpha + base_color.green() * (1 - alpha)),
        _clamp_channel(b * alpha + base_color.blue() * (1 - alpha)),
    )


def _load_themes(path: Path = _THEMES_PATH) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


class ThemeBridge(QObject):
    """Theme singleton backend consumed through ``qml/Ballons/Theme/Theme.qml``."""

    changed = Signal()
    animationChanged = Signal()

    def __init__(self, is_dark: bool = False, parent: QObject | None = None):
        super().__init__(parent)
        self._themes = _load_themes()
        self._is_dark = bool(is_dark)
        self._animation_enabled = True
        self._palette: dict = {}
        self._refresh()

    # ── internal state ────────────────────────────────────────

    @property
    def theme_name(self) -> str:
        return "eva-dark" if self._is_dark else "eva-light"

    def _refresh(self) -> None:
        raw = self._themes.get(self.theme_name)
        if not isinstance(raw, dict):
            raw = self._themes.get("eva-dark" if self._is_dark else "eva-light", {})
        self._palette = dict(raw)

    def _raw(self, key: str) -> object:
        return self._palette.get(key)

    def _color(self, key: str, fallback: str = "#000000") -> QColor:
        return parse_css_color(self._raw(key), fallback)

    @Slot(bool)
    def apply_theme(self, is_dark: bool) -> None:
        is_dark = bool(is_dark)
        if is_dark == self._is_dark:
            return
        self._is_dark = is_dark
        self._refresh()
        self.changed.emit()

    @Slot(bool)
    def set_animation_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled != self._animation_enabled:
            self._animation_enabled = enabled
            self.animationChanged.emit()

    # ── theme identity ────────────────────────────────────────

    @Property(bool, notify=changed)
    def isDark(self) -> bool:
        return self._is_dark

    @Property(str, notify=changed)
    def themeName(self) -> str:
        return self.theme_name

    @Property(bool, notify=animationChanged)
    def animationEnabled(self) -> bool:
        return self._animation_enabled

    # ── surfaces ──────────────────────────────────────────────

    @Property(QColor, notify=changed)
    def bgWindow(self) -> QColor:
        return self._color("@qwidgetBackgroundColor", "#ebeef5")

    @Property(QColor, notify=changed)
    def bgSidebar(self) -> QColor:
        return self._color("@cardBackgroundColor", "#ebeef5")

    @Property(QColor, notify=changed)
    def bgCard(self) -> QColor:
        return self._color("@cardBackgroundColor", "#ffffff")

    @Property(QColor, notify=changed)
    def bgInput(self) -> QColor:
        return self._color("@inputBackgroundColor", "#d8dbe2")

    @Property(QColor, notify=changed)
    def bgButton(self) -> QColor:
        return self._color("@pushBtnBackgroundColor", "rgba(198, 201, 207, 50%)")

    @Property(QColor, notify=changed)
    def bgHover(self) -> QColor:
        return self._color("@hoverBackgroundColor", "#cad7ed")

    @Property(QColor, notify=changed)
    def bgPressed(self) -> QColor:
        return self._color("@dragActiveBgColor", "#cfdcf0")

    @Property(QColor, notify=changed)
    def bgRecessed(self) -> QColor:
        return self._color("@emptyContentBackgroundColor", "#e1e4eb")

    @Property(QColor, notify=changed)
    def border(self) -> QColor:
        return self._color("@borderColor", "#b3b6bf")

    @Property(QColor, notify=changed)
    def cardBorder(self) -> QColor:
        # Quiet hairline for card/panel outlines, pre-blended toward the card
        # surface so large containers do not compete with controls.
        return _mix_over(
            self._raw("@borderColor") or "#b3b6bf",
            self._raw("@cardBackgroundColor") or "#ebeef5",
            0.60,
        )

    # ── text & accents ────────────────────────────────────────

    @Property(QColor, notify=changed)
    def textPrimary(self) -> QColor:
        return self._color("@textColor", "#5d5d5f")

    @Property(QColor, notify=changed)
    def textSecondary(self) -> QColor:
        # Derived from textColor instead of the icon fill so 12px secondary
        # labels keep readable contrast in both themes.
        return _mix_over(
            self._raw("@textColor") or "#5d5d5f",
            self._raw("@widgetBackgroundColor") or "#ebeef5",
            0.85,
        )

    @Property(QColor, notify=changed)
    def textMuted(self) -> QColor:
        return self._color("@disabledForegroundColor", "#9d9d9f")

    @Property(QColor, notify=changed)
    def textDisabled(self) -> QColor:
        return self._color("@disabledForegroundColor", "#a3a3a3")

    @Property(QColor, notify=changed)
    def accent(self) -> QColor:
        return self._color("@accentPrimary", "#1e93e5")

    @Property(QColor, notify=changed)
    def inverseText(self) -> QColor:
        return self._color("@inverseTextColor", "#ffffff")

    @Property(QColor, notify=changed)
    def accentDetect(self) -> QColor:
        return self._color("@accentDetect", "#1e93e5")

    @Property(QColor, notify=changed)
    def accentOCR(self) -> QColor:
        return self._color("@accentOCR", "#27ae60")

    @Property(QColor, notify=changed)
    def accentInpaint(self) -> QColor:
        return self._color("@accentInpaint", "#8e44ad")

    @Property(QColor, notify=changed)
    def accentTranslate(self) -> QColor:
        return self._color("@accentTranslate", "#e67e22")

    @Property(QColor, notify=changed)
    def accentSoft(self) -> QColor:
        return parse_css_color(self._raw("@accentPrimary20"), "rgba(30, 147, 229, 20%)")

    @Property(QColor, notify=changed)
    def accentSelected(self) -> QColor:
        return _mix_over(
            self._raw("@accentPrimary20"),
            self._raw("@widgetBackgroundColor"),
        )

    @Property(QColor, notify=changed)
    def danger(self) -> QColor:
        return self._color("@dangerColor", "#e74c3c")

    @Property(QColor, notify=changed)
    def success(self) -> QColor:
        return self._color("@successColor", "#27ae60")

    @Property(QColor, notify=changed)
    def warning(self) -> QColor:
        return self._color("@warningColor", "#f39c12")

    # ── semantic soft surfaces (status pills / toasts / badges) ──

    def _soft_tint(self, key: str, fallback: str) -> QColor:
        alpha = 0.26 if self._is_dark else 0.16
        return _mix_over(
            self._raw(key) or fallback,
            self._raw("@cardBackgroundColor") or "#ffffff",
            alpha,
        )

    def _soft_ink(self, key: str, fallback: str) -> QColor:
        if self._is_dark:
            return _mix_over(self._raw(key) or fallback, "#ffffff", 0.56)
        return _mix_over(self._raw(key) or fallback, "#2b2d31", 0.72)

    @Property(QColor, notify=changed)
    def successSoft(self) -> QColor:
        return self._soft_tint("@successColor", "#27ae60")

    @Property(QColor, notify=changed)
    def successInk(self) -> QColor:
        return self._soft_ink("@successColor", "#27ae60")

    @Property(QColor, notify=changed)
    def warningSoft(self) -> QColor:
        return self._soft_tint("@warningColor", "#f39c12")

    @Property(QColor, notify=changed)
    def warningInk(self) -> QColor:
        return self._soft_ink("@warningColor", "#f39c12")

    @Property(QColor, notify=changed)
    def dangerSoft(self) -> QColor:
        return self._soft_tint("@dangerColor", "#e74c3c")

    @Property(QColor, notify=changed)
    def dangerInk(self) -> QColor:
        return self._soft_ink("@dangerColor", "#e74c3c")

    @Property(QColor, notify=changed)
    def infoSoft(self) -> QColor:
        return self._soft_tint("@accentPrimary", "#1e93e5")

    @Property(QColor, notify=changed)
    def infoInk(self) -> QColor:
        return self._soft_ink("@accentPrimary", "#1e93e5")

    # ── overlays & elevation ─────────────────────────────────

    @Property(QColor, notify=changed)
    def bgRaised(self) -> QColor:
        # Selected/raised pill inside input-gray tracks (segmented controls,
        # active tabs): near-white in light, slightly lifted card in dark.
        alpha = 0.10 if self._is_dark else 0.82
        return _mix_over("#ffffff", self._raw("@cardBackgroundColor") or "#282c34", alpha)

    @Property(QColor, notify=changed)
    def overlayScrim(self) -> QColor:
        return QColor(0, 0, 0, 140 if self._is_dark else 82)

    @Property(QColor, notify=changed)
    def shadowSoft(self) -> QColor:
        return QColor(0, 0, 0, 36 if self._is_dark else 12)

    @Property(QColor, notify=changed)
    def shadowStrong(self) -> QColor:
        return QColor(0, 0, 0, 62 if self._is_dark else 20)

    @Property(QColor, notify=changed)
    def iconHover(self) -> QColor:
        if self._is_dark:
            return _mix_over(self._raw("_iconFillActive") or "#96a4cd", "#ffffff", 0.78)
        return _mix_over(self._raw("_iconFillActive") or "#96a4cd", "#2b2d31", 0.72)

    @Property(QColor, notify=changed)
    def iconActive(self) -> QColor:
        return QColor(self._raw("_iconFillActive") if isinstance(self._raw("_iconFillActive"), str) else "#96a4cd")

    @Property(QColor, notify=changed)
    def iconNormal(self) -> QColor:
        return QColor(self._raw("_iconFill") if isinstance(self._raw("_iconFill"), str) else "#697186")

    @Property(QColor, notify=changed)
    def sliderHandle(self) -> QColor:
        return self._color("@sliderHandleColor", "#555560")

    # ── spacing scale ─────────────────────────────────────────

    @Property(int, constant=True)
    def spaceHalf(self) -> int:
        return tokens.SPACE_HALF

    @Property(int, constant=True)
    def space1(self) -> int:
        return tokens.SPACE_1

    @Property(int, constant=True)
    def space2(self) -> int:
        return tokens.SPACE_2

    @Property(int, constant=True)
    def space3(self) -> int:
        return tokens.SPACE_3

    @Property(int, constant=True)
    def space4(self) -> int:
        return tokens.SPACE_4

    @Property(int, constant=True)
    def space5(self) -> int:
        return tokens.SPACE_5

    @Property(int, constant=True)
    def space6(self) -> int:
        return tokens.SPACE_6

    @Property(int, constant=True)
    def space8(self) -> int:
        return tokens.SPACE_8

    @Property(int, constant=True)
    def space10(self) -> int:
        return tokens.SPACE_10

    @Property(int, constant=True)
    def spaceIconText(self) -> int:
        return tokens.SPACE_ICON_TEXT

    @Property(int, constant=True)
    def spaceInline(self) -> int:
        return tokens.SPACE_INLINE

    @Property(int, constant=True)
    def spaceRow(self) -> int:
        return tokens.SPACE_ROW

    @Property(int, constant=True)
    def spaceCardPad(self) -> int:
        return tokens.SPACE_CARD_PAD

    @Property(int, constant=True)
    def spacePage(self) -> int:
        return tokens.SPACE_PAGE

    # ── radii, sizes, typography ──────────────────────────────

    @Property(int, constant=True)
    def radiusSm(self) -> int:
        return tokens.RADIUS_SM

    @Property(int, constant=True)
    def radiusMd(self) -> int:
        return tokens.RADIUS_MD

    @Property(int, constant=True)
    def radiusLg(self) -> int:
        return tokens.RADIUS_LG

    @Property(int, constant=True)
    def radiusXl(self) -> int:
        return tokens.RADIUS_XL

    @Property(int, constant=True)
    def focusRingWidth(self) -> int:
        return tokens.FOCUS_RING_WIDTH

    @Property(int, constant=True)
    def controlHeight(self) -> int:
        return tokens.CONTROL_HEIGHT

    @Property(int, constant=True)
    def controlHeightSm(self) -> int:
        return tokens.CONTROL_HEIGHT_SM

    @Property(int, constant=True)
    def navItemHeight(self) -> int:
        return tokens.NAV_ITEM_HEIGHT

    @Property(int, constant=True)
    def configLabelWidth(self) -> int:
        return tokens.CONFIG_LABEL_WIDTH

    @Property(int, constant=True)
    def iconSizeSm(self) -> int:
        return tokens.ICON_SIZE_SM

    @Property(int, constant=True)
    def iconSize(self) -> int:
        return tokens.ICON_SIZE

    @Property(int, constant=True)
    def iconSizeLg(self) -> int:
        return tokens.ICON_SIZE_LG

    @Property(int, constant=True)
    def checkboxSize(self) -> int:
        return tokens.CHECKBOX_SIZE

    @Property(int, constant=True)
    def sidebarWidth(self) -> int:
        return tokens.SIDEBAR_WIDTH

    @Property(int, constant=True)
    def fontSizePageTitle(self) -> int:
        return tokens.FONT_SIZE_PAGE_TITLE

    @Property(int, constant=True)
    def fontSizeCardTitle(self) -> int:
        return tokens.FONT_SIZE_CARD_TITLE

    @Property(int, constant=True)
    def fontSizeBody(self) -> int:
        return tokens.FONT_SIZE_BODY

    @Property(int, constant=True)
    def fontSizeSmall(self) -> int:
        return tokens.FONT_SIZE_SMALL

    @Property(int, constant=True)
    def fontSizeMicro(self) -> int:
        return tokens.FONT_SIZE_MICRO

    @Property(int, constant=True)
    def fontSizeSubheading(self) -> int:
        return tokens.FONT_SIZE_SUBHEADING

    @Property(int, constant=True)
    def fontSizeLeading(self) -> int:
        return tokens.FONT_SIZE_LEADING

    @Property(int, constant=True)
    def panelWidthPageList(self) -> int:
        return tokens.PANEL_WIDTH_PAGE_LIST

    @Property(int, constant=True)
    def panelWidthSearch(self) -> int:
        return tokens.PANEL_WIDTH_SEARCH

    @Property(int, constant=True)
    def panelWidthRight(self) -> int:
        return tokens.PANEL_WIDTH_RIGHT

    @Property(str, constant=True)
    def fontFamily(self) -> str:
        return shared.APP_DEFAULT_FONT

    @Property(int, constant=True)
    def comboWidthShort(self) -> int:
        return shared.CONFIG_COMBOBOX_SHORT

    @Property(int, constant=True)
    def comboWidthMedium(self) -> int:
        return shared.CONFIG_COMBOBOX_MIDEAN

    @Property(int, constant=True)
    def comboWidthLong(self) -> int:
        return shared.CONFIG_COMBOBOX_LONG

    @Property(int, constant=True)
    def motionFast(self) -> int:
        return 120

    @Property(int, constant=True)
    def motionNormal(self) -> int:
        return 180
