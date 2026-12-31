"""Canvas text texture renderer for the PySide6/QML window.

This module paints a transparent ``QImage`` consumed by ``BlockTextProvider``.
It is intentionally free of QtWidgets and of legacy ``ui`` imports so it can
run inside the QML process.  Text comes from ``BlockRecord.rich_text`` when
present (semantic Qt HTML emitted by the legacy annotations module) and falls
back to ``BlockRecord.translation`` when the HTML is missing or unusable.

Supported rich-text features:

* Qt/upstream HTML fragments: ``<p>``/``<div>``/``<br>``, ``<span>`` with
  ``font-family``/``font-size``/``font-weight``/``font-style``/``color``/
  ``background-color``/``text-decoration`` (line, color, style, thickness)/
  ``vertical-align``/``white-space``/``letter-spacing``/``line-height``,
  ``<b>``/``<strong>``/``<i>``/``<em>``/``<u>``/``<s>``/``<del>``/``<sub>``/
  ``<sup>``/``<font>``.
* Ruby: semantic ``<ruby style="ruby-position: ...; ruby-merge: merge|separate">``
  with ``<span>`` bases and ``<rt>`` readings, plus the transient
  ``data-btrans-runtime-ruby-*`` span attributes.
* Emphasis marks (``text-emphasis-style`` / ``text-emphasis-position``),
  letter spacing (``data-btrans-letter-spacing`` / CSS), tate-chu-yoko
  (``text-combine-upright: all``) in vertical text.
* Per-run CSS ``-webkit-text-stroke`` and ``text-shadow`` (multiple shadows,
  color/offset/blur).  Shadows are composited as alpha masks blurred with a
  real Gaussian kernel before colorization, so transparent backgrounds stay
  clean and overlapping glyphs share one shadow layer.
* Block effects from ``FontFormat`` mirrored on ``BlockRecord``: stroke,
  Gaussian shadow (radius/strength/color/offset, optional ``shadow_include_stroke``
  when the host exposes it), optional linear-gradient fill (``gradient_*``
  attributes when the host exposes them), opacity, alignment, line spacing.
* Canvas edit geometry: layout plans emit UTF-16 offsets and cell/band
  rectangles (``ui_qml.block_text_renderer::block_edit_layout``) so the QML
  hidden input overlay maps clicks, carets and selections onto the same
  layout used for painting.
* Global typography switches read once per paint through
  ``ui_qml/typography_rules.py``: vertical punctuation position, compact
  vertical punctuation spacing, and half-width corner brackets (vertical and
  horizontal).
"""

from __future__ import annotations

import math
import re
import unicodedata
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from functools import lru_cache
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from statistics import median
from typing import Iterable, Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QTransform,
)

from utils.text_effects import (
    FilterEffect,
    GlowEffect,
    GradientStop,
    HollowEffect,
    ImageEffect,
    LinearGradientPaint,
    ShadowEffect,
    SolidPaint,
    StrokeEffect,
    TextEffectStack,
    TextFillEffect,
    TexturePaint,
    UnknownEffect,
    coerce_text_effect_stack,
    effect_paint_fallback_color,
    primary_stroke,
    with_primary_stroke,
)

from .block_format_bubble import (
    BubbleBandProfile,
    BubbleStyle,
    bubble_region,
    bubble_shape_path,
    load_bubble_shape,
    paint_bubble,
)
from .block_format_effects import (
    FilterContext,
    apply_filter_rgba,
    filter_expands_alpha,
    filter_tile_halo,
    resolve_filter_id,
)
from .block_format_transform import compile_block_transform
from .typography_rules import (
    PUNSET_BRACKETL,
    PUNSET_COMPACT,
    PUNSET_CORNER_BRACKET,
    PUNSET_EDGE_ALIGN,
    PUNSET_HALF,
    PUNSET_PAUSEORSTOP,
    PUNSET_ROTATE_ALIGNL,
    PUNSET_ROTATE_ALIGNR,
    PUNSET_STANDARD_VERTICAL_ROMAN,
    PUNSET_VERNEEDROTATE,
    TypographyRules,
    map_horizontal_halfwidth_corner_brackets,
    read_typography_rules,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .main_window_controller import BlockRecord


# ── Constants mirrored from legacy ui/text_engine/annotations.py ───────────

EMPHASIS_STYLES = (
    "none",
    "filled dot",
    "open dot",
    "filled circle",
    "open circle",
    "filled double-circle",
    "open double-circle",
    "filled triangle",
    "open triangle",
    "filled sesame",
    "open sesame",
)
EMPHASIS_GLYPHS = {
    "filled dot": "\u2022",
    "open dot": "\u25e6",
    "filled circle": "\u25cf",
    "open circle": "\u25cb",
    "filled double-circle": "\u25c9",
    "open double-circle": "\u25ce",
    "filled triangle": "\u25b2",
    "open triangle": "\u25b3",
    "filled sesame": "\ufe45",
    "open sesame": "\ufe46",
}
EMPHASIS_POSITIONS = ("over right", "under right", "over left", "under left")
DEFAULT_EMPHASIS_POSITION = "over right"
RUBY_TYPES = ("group", "mono")
RUBY_POSITIONS = ("over", "under")
DEFAULT_RUBY_POSITION = "over"
RUBY_FONT_SCALE = 0.5
RUBY_GAP_SCALE = 0.06
EMPHASIS_FONT_SCALE = 0.5
EMPHASIS_GAP_SCALE = 0.08
DEFAULT_FONT_FAMILY = "Microsoft YaHei UI"
MIN_PIXEL_SIZE = 4
EFFECT_RASTER_GUARD = 2.0


def flow_inset(
    extent: float,
    extra: float = 0.0,
    rules: TypographyRules | None = None,
) -> float:
    """Space kept between bubble contour bands and text ink in flow layout."""
    if rules is None:
        rules = read_typography_rules()
    ratio = min(1.0, max(0.0, float(rules.bubble_margin_ratio)) + float(extra))
    return max(4.0, float(extent) * ratio)


def _flow_extent_for_styles(
    styles: Sequence[_RunStyle],
    vertical: bool,
    scale: float,
    base_extent: float | None = None,
) -> float:
    """Mirror legacy flow line/column extent (glyph ink plus annotations)."""
    if base_extent is None:
        if styles:
            base_extent = max(
                _font_info(style, scale).glyph_width
                if vertical
                else _font_info(style, scale).tight_height
                for style in styles
            )
        else:
            info = _font_info(_RunStyle(), scale)
            base_extent = info.glyph_width if vertical else info.tight_height
    extent = max(1.0, float(base_extent)) + 0.5
    if styles:
        max_px = max(max(2.0, float(style.size) * scale) for style in styles)
        if any(str(getattr(style, "ruby_text", "") or "") for style in styles):
            extent += max_px * 0.75 + 2.0
        if any(
            str(getattr(style, "emphasis_style", "none") or "none")
            in EMPHASIS_GLYPHS
            for style in styles
        ):
            extent += max_px * 0.5
    return extent


def block_flow_extent(blk, font_size: float) -> float:
    """Return the legacy flow extent for ``blk`` at ``font_size`` pixels."""
    size = max(1.0, float(font_size))
    base_style = replace(_base_style_from_block(blk), size=size)
    paragraphs = _paragraphs_for_block(blk, base_style)
    styles = [
        run.style for paragraph in paragraphs for run in paragraph.runs
    ]
    return _flow_extent_for_styles(
        styles, bool(getattr(blk, "vertical", False)), 1.0
    )


def _flow_bounds(flow_profile) -> QRectF:
    """Normalized contour bounds, falling back to the full block rect."""
    full = QRectF(0.0, 0.0, 1.0, 1.0)
    bounds = getattr(flow_profile, "bounds", None)
    if not isinstance(bounds, QRectF):
        return full
    values = (
        bounds.x(),
        bounds.y(),
        bounds.width(),
        bounds.height(),
    )
    if not all(math.isfinite(float(value)) for value in values):
        return full
    if bounds.width() <= 1e-6 or bounds.height() <= 1e-6:
        return full
    clipped = bounds.intersected(full)
    if clipped.width() <= 1e-6 or clipped.height() <= 1e-6:
        return full
    return clipped

_VOID_TAGS = frozenset({"br", "img", "hr", "input", "meta", "link", "area", "base", "col", "embed", "param", "source", "track", "wbr"})
_SKIP_TAGS = frozenset({"head", "style", "title", "script"})
_BLOCK_TAGS = frozenset({"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre"})
_INLINE_STYLE_TAGS = frozenset({"b", "strong", "i", "em", "u", "s", "strike", "del", "span", "font", "a", "small", "big", "sub", "sup", "code", "mark"})

_FONT_SIZE_KEYWORDS = {
    "xx-small": 0.6,
    "x-small": 0.75,
    "small": 0.89,
    "medium": 1.0,
    "large": 1.2,
    "x-large": 1.5,
    "xx-large": 2.0,
    "xxx-large": 3.0,
}
_FONT_SIZE_TAGS = {1: 0.63, 2: 0.82, 3: 1.0, 4: 1.2, 5: 1.5, 6: 2.0, 7: 2.5}

_COLOR_RE = re.compile(r"rgba?\(([^)]*)\)")
_LEN_RE = re.compile(r"^\s*([+-]?\d*\.?\d+)\s*([a-z%]*)\s*$", re.IGNORECASE)
_CALC_LINE_RE = re.compile(
    r"calc\(\s*1(?:\.0+)?em\s*\+\s*([+-]?\d*\.?\d+)\s*px\s*\)",
    re.IGNORECASE,
)


# ── Immutable style / document model ───────────────────────────────────────


@dataclass(frozen=True)
class _ShadowSpec:
    dx: float = 0.0
    dy: float = 0.0
    blur: float = 0.0
    color: tuple[int, int, int, int] | None = None


@dataclass(frozen=True)
class _RunStyle:
    family: str = DEFAULT_FONT_FAMILY
    size: float = 24.0
    weight: int = 400
    italic: bool = False
    underline: bool = False
    strikeout: bool = False
    overline: bool = False
    letter_spacing: float = 1.0
    color: tuple[int, int, int, int] = (0, 0, 0, 255)
    bg_color: tuple[int, int, int, int] | None = None
    stroke_width: float | None = None
    stroke_color: tuple[int, int, int, int] | None = None
    decoration_color: tuple[int, int, int, int] | None = None
    decoration_style: str = "solid"
    decoration_thickness: float | None = None
    white_space: str = "pre-wrap"
    baseline_shift: float = 0.0
    shadows: tuple[_ShadowSpec, ...] = ()
    emphasis_style: str = "none"
    emphasis_position: str = DEFAULT_EMPHASIS_POSITION
    combine_upright: bool = False
    combine_group: str = ""
    ruby_id: str = ""
    ruby_unit_id: str = ""
    ruby_type: str = ""
    ruby_text: str = ""
    ruby_position: str = DEFAULT_RUBY_POSITION
    ligature_common: str = "default"
    ligature_discretionary: str = "enabled"
    ligature_historical: str = "default"
    ligature_contextual: str = "default"
    oldstyle_nums: str = "default"


@dataclass(frozen=True)
class _Run:
    text: str
    style: _RunStyle
    offset: int = -1


@dataclass(frozen=True)
class _Paragraph:
    runs: tuple[_Run, ...]
    line_spacing: float | None = None
    line_distance: float | None = None
    line_height_px: float | None = None


def _clamp_channel(value: object) -> int:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(number):
        return 0
    return max(0, min(255, int(round(number))))


def _rgb_tuple(value: object) -> tuple[int, int, int, int]:
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        red, green, blue = (_clamp_channel(v) for v in list(value)[:3])
        alpha = _clamp_channel(value[3]) if len(value) >= 4 else 255
        return red, green, blue, alpha
    return 0, 0, 0, 255


def _typography_value(blk, name: str, default):
    value = getattr(blk, name, None)
    if value is None:
        for holder_name in ("font_format", "fontformat"):
            holder = getattr(blk, holder_name, None)
            if holder is not None:
                candidate = getattr(holder, name, None)
                if candidate is not None:
                    value = candidate
                    break
    return default if value is None else value


def _normalize_typography_state(value, default: str = "default") -> str:
    text = str(value or default).strip().lower()
    return text if text in ("default", "enabled", "disabled") else default


def _base_style_from_block(blk) -> _RunStyle:
    weight = int(getattr(blk, "font_weight", 0) or 0)
    if weight <= 0:
        weight = 400
    return _RunStyle(
        family=str(getattr(blk, "font_family", "") or DEFAULT_FONT_FAMILY),
        size=max(1.0, float(getattr(blk, "font_size", 24.0) or 24.0)),
        weight=weight,
        italic=bool(getattr(blk, "italic", False)),
        underline=bool(getattr(blk, "underline", False)),
        strikeout=bool(getattr(blk, "strikeout", False)),
        letter_spacing=max(0.05, float(getattr(blk, "letter_spacing", 1.0) or 1.0)),
        color=_rgb_tuple(getattr(blk, "frgb", (0, 0, 0))),
        ligature_common=_normalize_typography_state(
            _typography_value(blk, "ligature_common", "default")
        ),
        ligature_discretionary=_normalize_typography_state(
            _typography_value(blk, "ligature_discretionary", "enabled"),
            "enabled",
        ),
        ligature_historical=_normalize_typography_state(
            _typography_value(blk, "ligature_historical", "default")
        ),
        ligature_contextual=_normalize_typography_state(
            _typography_value(blk, "ligature_contextual", "default")
        ),
        oldstyle_nums=_normalize_typography_state(
            _typography_value(blk, "oldstyle_nums", "default")
        ),
    )


def _block_alignment(blk) -> int:
    return 0 if blk.alignment == 0 else 2 if blk.alignment == 2 else 1


def _block_vertical_alignment(blk) -> int:
    value = _typography_value(blk, "vertical_alignment", 0)
    try:
        return max(0, min(2, int(value)))
    except (TypeError, ValueError):
        return 0


def _block_standard_roman(blk) -> bool:
    return bool(
        _typography_value(blk, "standard_vertical_roman_alignment", True)
    )


# ── CSS / HTML parsing helpers ─────────────────────────────────────────────


def _css_declarations(value: object) -> dict[str, str]:
    result: dict[str, str] = {}
    if not isinstance(value, str):
        return result
    for declaration in value.split(";"):
        name, separator, raw = declaration.partition(":")
        if separator:
            key = name.strip().lower()
            if key:
                result[key] = raw.strip()
    return result


def _parse_color(value: object) -> tuple[int, int, int, int] | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    lowered = text.lower()
    if not lowered or lowered in ("transparent", "none", "currentcolor", "inherit"):
        return None
    if lowered.startswith("#"):
        hex_value = lowered[1:]
        try:
            if len(hex_value) == 3:
                return (
                    int(hex_value[0] * 2, 16),
                    int(hex_value[1] * 2, 16),
                    int(hex_value[2] * 2, 16),
                    255,
                )
            if len(hex_value) == 4:
                return (
                    int(hex_value[0] * 2, 16),
                    int(hex_value[1] * 2, 16),
                    int(hex_value[2] * 2, 16),
                    int(hex_value[3] * 2, 16),
                )
            if len(hex_value) == 6:
                return (
                    int(hex_value[0:2], 16),
                    int(hex_value[2:4], 16),
                    int(hex_value[4:6], 16),
                    255,
                )
            if len(hex_value) == 8:
                # CSS order #rrggbbaa; Qt exports alpha colors as rgba().
                return (
                    int(hex_value[0:2], 16),
                    int(hex_value[2:4], 16),
                    int(hex_value[4:6], 16),
                    int(hex_value[6:8], 16),
                )
        except ValueError:
            return None
    match = _COLOR_RE.match(lowered)
    if match:
        parts = [part.strip() for part in re.split(r"[,/\s]+", match.group(1)) if part.strip()]
        if len(parts) < 3:
            return None
        channels: list[int] = []
        for part in parts[:3]:
            if part.endswith("%"):
                try:
                    channels.append(_clamp_channel(float(part[:-1]) * 2.55))
                except ValueError:
                    return None
            else:
                try:
                    channels.append(_clamp_channel(float(part)))
                except ValueError:
                    return None
        alpha = 255
        if len(parts) >= 4:
            part = parts[3]
            try:
                if part.endswith("%"):
                    alpha = _clamp_channel(float(part[:-1]) * 2.55)
                else:
                    numeric = float(part)
                    alpha = _clamp_channel(numeric * 255.0 if numeric <= 1.0 else numeric)
            except ValueError:
                alpha = 255
        return channels[0], channels[1], channels[2], alpha
    try:
        color = QColor(text)
    except Exception:
        return None
    if color.isValid():
        return color.red(), color.green(), color.blue(), color.alpha()
    return None


def _parse_length_px(value: object, em_px: float) -> float | None:
    if not isinstance(value, str):
        return None
    match = _LEN_RE.match(value)
    if not match:
        return None
    try:
        number = float(match.group(1))
    except ValueError:
        return None
    unit = (match.group(2) or "").lower()
    if unit in ("", "px"):
        return number
    if unit == "pt":
        return number * 96.0 / 72.0
    if unit in ("em", "rem"):
        return number * max(1.0, em_px)
    if unit == "%":
        return number / 100.0 * max(1.0, em_px)
    if unit == "ex":
        return number * max(1.0, em_px) * 0.5
    if unit == "ch":
        return number * max(1.0, em_px) * 0.5
    return None


def _split_css_top_level(value: str, separator: str | None) -> list[str]:
    """Split on top-level commas (or whitespace when ``separator`` is None)."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    escape = False
    for char in value:
        if escape:
            buf.append(char)
            escape = False
            continue
        if quote is not None:
            buf.append(char)
            if char == "\\":
                escape = True
            elif char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            buf.append(char)
            continue
        if char == "(":
            depth += 1
            buf.append(char)
            continue
        if char == ")":
            depth = max(0, depth - 1)
            buf.append(char)
            continue
        is_separator = (
            char.isspace()
            if separator is None
            else (depth == 0 and char == separator)
        )
        if is_separator:
            if separator is None:
                if buf:
                    parts.append("".join(buf))
                    buf = []
            else:
                parts.append("".join(buf))
                buf = []
            continue
        buf.append(char)
    if buf:
        parts.append("".join(buf))
    if separator is None:
        return [part for part in parts if part]
    return [part.strip() for part in parts if part.strip()]


def _token_color(value: str) -> tuple[bool, tuple[int, int, int, int] | None]:
    """Return ``(recognized, color)`` for one CSS token."""
    lowered = value.strip().lower()
    if lowered == "transparent":
        return True, (0, 0, 0, 0)
    if lowered in ("currentcolor", "inherit"):
        return True, None
    parsed = _parse_color(value)
    if parsed is not None:
        return True, parsed
    return False, None


def _parse_text_shadow(value: object, em_px: float) -> tuple[_ShadowSpec, ...] | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.lower() == "none":
        return ()
    result: list[_ShadowSpec] = []
    for chunk in _split_css_top_level(text, ","):
        lengths: list[float] = []
        color: tuple[int, int, int, int] | None = None
        for token in _split_css_top_level(chunk, None):
            lowered = token.lower()
            if lowered == "inset":
                continue
            recognized, token_color = _token_color(token)
            if recognized:
                color = token_color
                continue
            parsed = _parse_length_px(token, em_px)
            if parsed is not None and math.isfinite(parsed):
                lengths.append(parsed)
        if len(lengths) < 2:
            continue
        dx = lengths[0]
        dy = lengths[1]
        blur = max(0.0, lengths[2]) if len(lengths) >= 3 else 0.0
        result.append(_ShadowSpec(dx=dx, dy=dy, blur=blur, color=color))
    return tuple(result)


def _parse_vertical_align(value: object, em_px: float) -> float | None:
    """Return a baseline shift in em (positive moves the glyph down)."""
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text:
        return None
    if text == "baseline":
        return 0.0
    if text == "super":
        return -0.35
    if text == "sub":
        return 0.2
    if text in ("middle", "text-top", "text-bottom", "top", "bottom"):
        return 0.0
    if text.endswith("%"):
        try:
            # Positive CSS percentage raises the baseline.
            return -float(text[:-1]) / 100.0
        except ValueError:
            return None
    parsed = _parse_length_px(text, em_px)
    if parsed is None or not math.isfinite(parsed):
        return None
    return -parsed / max(1.0, em_px)


def _normalize_whitespace(text: str, white_space: str) -> str:
    if not text:
        return text
    if white_space in ("normal", "nowrap"):
        return re.sub(r"[ \t\n\r\f]+", " ", text)
    if white_space == "pre-line":
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return re.sub(r"[ \t\f]+", " ", text)
    return text


def _parse_font_size(value: object, base_px: float) -> float | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text:
        return None
    if text in _FONT_SIZE_KEYWORDS:
        return max(1.0, base_px * _FONT_SIZE_KEYWORDS[text])
    if text.endswith("%"):
        try:
            return max(1.0, base_px * float(text[:-1]) / 100.0)
        except ValueError:
            return None
    if text.endswith("em"):
        try:
            return max(1.0, base_px * float(text[:-2].strip() or "1"))
        except ValueError:
            return None
    parsed = _parse_length_px(text, base_px)
    if parsed is None:
        return None
    return max(1.0, min(2048.0, parsed))


def _parse_font_weight(value: object, base_weight: int) -> int | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text:
        return None
    if text == "normal":
        return 400
    if text == "bold":
        return 700
    if text == "bolder":
        return min(900, max(base_weight + 100, 700))
    if text == "lighter":
        return max(100, min(base_weight - 100, 400))
    try:
        number = float(text)
    except ValueError:
        return None
    if not math.isfinite(number):
        return None
    if 0 < number <= 10:
        # CSS allows 1..10 in legacy font-weight; map to 100..1000.
        number *= 100.0
    return max(1, min(1000, int(round(number))))


def _parse_line_height(value: object, base_px: float) -> tuple[str, float] | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text or text == "normal" or text == "inherit":
        return None
    calc = _CALC_LINE_RE.search(text)
    if calc:
        try:
            return "distance", max(0.0, float(calc.group(1)))
        except ValueError:
            return None
    if text.endswith("%"):
        try:
            return "spacing", max(0.1, float(text[:-1]) / 100.0)
        except ValueError:
            return None
    if text.endswith("px"):
        try:
            return "px", max(1.0, float(text[:-2].strip()))
        except ValueError:
            return None
    if text.endswith("em"):
        try:
            return "spacing", max(0.1, float(text[:-2].strip() or "1"))
        except ValueError:
            return None
    try:
        return "spacing", max(0.1, float(text))
    except ValueError:
        return None


def _parse_ruby_style(value: object) -> tuple[str, str]:
    declarations = _css_declarations(value)
    position = declarations.get("ruby-position", DEFAULT_RUBY_POSITION).strip().lower()
    if position not in RUBY_POSITIONS:
        position = DEFAULT_RUBY_POSITION
    merge = declarations.get("ruby-merge", "").strip().lower()
    return position, merge


def _apply_declarations(style: _RunStyle, declarations: dict[str, str]) -> _RunStyle:
    result = style
    if "font-family" in declarations:
        raw = declarations["font-family"].strip()
        family = raw.split(",")[0].strip().strip("'\"").strip()
        if family:
            result = replace(result, family=family)
    if "font-size" in declarations:
        parsed = _parse_font_size(declarations["font-size"], result.size)
        if parsed is not None:
            result = replace(result, size=parsed)
    if "font-weight" in declarations:
        parsed = _parse_font_weight(declarations["font-weight"], result.weight)
        if parsed is not None:
            result = replace(result, weight=parsed)
    if "font-style" in declarations:
        keyword = declarations["font-style"].strip().lower()
        if keyword in ("italic", "oblique"):
            result = replace(result, italic=True)
        elif keyword == "normal":
            result = replace(result, italic=False)
    if "color" in declarations:
        color = _parse_color(declarations["color"])
        if color is not None:
            result = replace(result, color=color)
    bg_raw = declarations.get("background-color") or declarations.get("background")
    if bg_raw:
        bg_color = None
        for token in _split_css_top_level(bg_raw, None):
            recognized, candidate = _token_color(token)
            if recognized:
                bg_color = candidate
                break
        if bg_color is None:
            raw = bg_raw.strip()
            bg_color = _parse_color(raw)
        if bg_color is not None:
            result = replace(result, bg_color=bg_color)
    decoration_lines = None
    decoration_style: str | None = None
    decoration_color: tuple[int, int, int, int] | None = None
    for key in ("text-decoration", "text-decoration-line"):
        if key not in declarations:
            continue
        tokens = _split_css_top_level(declarations[key], None)
        lowered = [token.lower() for token in tokens]
        if "none" in lowered:
            underline = strikeout = overline = False
            decoration_lines = (underline, strikeout, overline)
        else:
            underline = result.underline or "underline" in lowered
            strikeout = (
                result.strikeout
                or "line-through" in lowered
                or "strikethrough" in lowered
            )
            overline = result.overline or "overline" in lowered
            if any(word in lowered for word in ("underline", "line-through", "strikethrough", "overline")):
                decoration_lines = (underline, strikeout, overline)
        if key == "text-decoration":
            for token in tokens:
                low = token.lower()
                if low in ("solid", "double", "dotted", "dashed", "wavy"):
                    decoration_style = low
                    continue
                recognized, candidate = _token_color(token)
                if recognized and candidate is not None:
                    decoration_color = candidate
    if decoration_lines is not None:
        result = replace(
            result,
            underline=decoration_lines[0],
            strikeout=decoration_lines[1],
            overline=decoration_lines[2],
        )
    if decoration_style is not None:
        result = replace(result, decoration_style=decoration_style)
    if decoration_color is not None:
        result = replace(result, decoration_color=decoration_color)
    if "text-decoration-style" in declarations:
        keyword = declarations["text-decoration-style"].strip().lower()
        if keyword in ("solid", "double", "dotted", "dashed", "wavy"):
            result = replace(result, decoration_style=keyword)
    if "text-decoration-color" in declarations:
        color = _parse_color(declarations["text-decoration-color"])
        if color is not None:
            result = replace(result, decoration_color=color)
    if "text-decoration-thickness" in declarations:
        raw = declarations["text-decoration-thickness"].strip().lower()
        if raw not in ("auto", "from-font"):
            thickness = _parse_length_px(raw, result.size)
            if thickness is not None and math.isfinite(thickness):
                result = replace(result, decoration_thickness=max(0.0, thickness))
    if "white-space" in declarations:
        keyword = declarations["white-space"].strip().lower()
        if keyword in ("normal", "nowrap", "pre", "pre-wrap", "pre-line", "break-spaces"):
            result = replace(result, white_space=keyword)
    if "vertical-align" in declarations:
        shift = _parse_vertical_align(declarations["vertical-align"], result.size)
        if shift is not None:
            result = replace(result, baseline_shift=shift)
    if "text-shadow" in declarations:
        shadows = _parse_text_shadow(declarations["text-shadow"], result.size)
        if shadows is not None:
            result = replace(result, shadows=shadows)
    if "letter-spacing" in declarations:
        raw = declarations["letter-spacing"].strip().lower()
        if raw == "normal":
            result = replace(result, letter_spacing=1.0)
        else:
            match = _LEN_RE.match(raw)
            if match:
                try:
                    number = float(match.group(1))
                except ValueError:
                    number = None
                if number is not None:
                    unit = (match.group(2) or "").lower()
                    if unit == "em":
                        multiplier = 1.0 + number
                    elif unit == "px":
                        multiplier = 1.0 + number / max(1.0, result.size)
                    elif unit == "%":
                        multiplier = 1.0 + number / 100.0
                    else:
                        multiplier = 1.0 + number / max(1.0, result.size)
                    result = replace(result, letter_spacing=max(0.05, multiplier))
    if "font-variant-ligatures" in declarations:
        raw = declarations["font-variant-ligatures"].strip().lower()
        tokens = [token for token in raw.split() if token]
        if tokens == ["none"]:
            result = replace(
                result,
                ligature_common="disabled",
                ligature_discretionary="disabled",
                ligature_historical="disabled",
                ligature_contextual="disabled",
            )
        elif tokens == ["normal"]:
            result = replace(
                result,
                ligature_common="default",
                ligature_discretionary="default",
                ligature_historical="default",
                ligature_contextual="default",
            )
        else:
            updates: dict[str, str] = {}
            for token in tokens:
                if token == "common-ligatures":
                    updates["ligature_common"] = "enabled"
                elif token == "no-common-ligatures":
                    updates["ligature_common"] = "disabled"
                elif token == "discretionary-ligatures":
                    updates["ligature_discretionary"] = "enabled"
                elif token == "no-discretionary-ligatures":
                    updates["ligature_discretionary"] = "disabled"
                elif token == "historical-ligatures":
                    updates["ligature_historical"] = "enabled"
                elif token == "no-historical-ligatures":
                    updates["ligature_historical"] = "disabled"
                elif token == "contextual":
                    updates["ligature_contextual"] = "enabled"
                elif token == "no-contextual":
                    updates["ligature_contextual"] = "disabled"
            if updates:
                result = replace(result, **updates)
    if "font-variant-numeric" in declarations:
        raw = declarations["font-variant-numeric"].strip().lower()
        if raw == "oldstyle-nums":
            result = replace(result, oldstyle_nums="enabled")
        elif raw == "lining-nums":
            result = replace(result, oldstyle_nums="disabled")
        elif raw == "normal":
            result = replace(result, oldstyle_nums="default")
    if "text-emphasis-style" in declarations:
        emphasis = declarations["text-emphasis-style"].strip().lower()
        if emphasis in EMPHASIS_STYLES:
            result = replace(result, emphasis_style=emphasis)
        else:
            result = replace(result, emphasis_style="none")
    if "text-emphasis-position" in declarations:
        position = " ".join(declarations["text-emphasis-position"].strip().lower().split())
        if position in EMPHASIS_POSITIONS:
            result = replace(result, emphasis_position=position)
        else:
            result = replace(result, emphasis_position=DEFAULT_EMPHASIS_POSITION)
    if "text-emphasis" in declarations:
        tokens = declarations["text-emphasis"].strip().lower().split()
        for candidate in EMPHASIS_STYLES:
            if candidate != "none" and candidate in " ".join(tokens):
                result = replace(result, emphasis_style=candidate)
                break
        for candidate in EMPHASIS_POSITIONS:
            if candidate in " ".join(tokens):
                result = replace(result, emphasis_position=candidate)
                break
    if "text-combine-upright" in declarations:
        keyword = declarations["text-combine-upright"].strip().lower()
        result = replace(result, combine_upright=keyword == "all")
    for key in ("-webkit-text-stroke", "text-stroke"):
        if key in declarations:
            tokens = declarations[key].strip().split()
            width = None
            color = None
            for token in tokens:
                maybe_width = _parse_length_px(token, result.size)
                if maybe_width is not None and width is None:
                    width = max(0.0, maybe_width)
                    continue
                maybe_color = _parse_color(token)
                if maybe_color is not None:
                    color = maybe_color
            if width is not None:
                result = replace(result, stroke_width=width)
            if color is not None:
                result = replace(result, stroke_color=color)
    if "-webkit-text-stroke-width" in declarations:
        width = _parse_length_px(declarations["-webkit-text-stroke-width"], result.size)
        if width is not None:
            result = replace(result, stroke_width=max(0.0, width))
    if "-webkit-text-stroke-color" in declarations:
        color = _parse_color(declarations["-webkit-text-stroke-color"])
        if color is not None:
            result = replace(result, stroke_color=color)
    return result


def _style_for_element(
    base: _RunStyle,
    tag: str,
    attrs: dict[str, str],
) -> _RunStyle:
    style = base
    if tag in ("b", "strong"):
        style = replace(style, weight=max(style.weight, 700))
    elif tag in ("i", "em"):
        style = replace(style, italic=True)
    elif tag == "u":
        style = replace(style, underline=True)
    elif tag in ("s", "strike", "del"):
        style = replace(style, strikeout=True)
    elif tag == "small":
        style = replace(style, size=max(1.0, style.size * 0.8))
    elif tag == "big":
        style = replace(style, size=style.size * 1.2)
    elif tag in ("sub", "sup"):
        style = replace(
            style,
            size=max(1.0, style.size * 0.75),
            baseline_shift=0.2 if tag == "sub" else -0.35,
        )
    elif tag == "font":
        color = _parse_color(attrs.get("color", ""))
        if color is not None:
            style = replace(style, color=color)
        family = attrs.get("face", "").strip().strip("'\"")
        if family:
            style = replace(style, family=family.split(",")[0].strip())
        size_attr = attrs.get("size", "").strip()
        if size_attr:
            try:
                numeric = int(float(size_attr))
            except ValueError:
                numeric = 3
            scale = _FONT_SIZE_TAGS.get(max(1, min(7, numeric)), 1.0)
            style = replace(style, size=max(1.0, style.size * scale))
    color_attr = attrs.get("color", "")
    if color_attr:
        color = _parse_color(color_attr)
        if color is not None:
            style = replace(style, color=color)
    declarations = _css_declarations(attrs.get("style", ""))
    style = _apply_declarations(style, declarations)
    if "data-btrans-letter-spacing" in attrs:
        try:
            multiplier = float(attrs["data-btrans-letter-spacing"])
        except (TypeError, ValueError):
            multiplier = None
        if multiplier is not None and math.isfinite(multiplier) and multiplier > 0:
            style = replace(style, letter_spacing=multiplier)
    if "data-btrans-text-combine-id" in attrs:
        group_id = attrs.get("data-btrans-text-combine-id", "").strip()
        if group_id:
            style = replace(style, combine_group=group_id)
    ruby_id = attrs.get("data-btrans-runtime-ruby-id", "")
    if ruby_id:
        unit_id = attrs.get("data-btrans-runtime-ruby-unit-id", "")
        ruby_type = attrs.get("data-btrans-runtime-ruby-type", "")
        ruby_text = attrs.get("data-btrans-runtime-ruby-text", "")
        position = attrs.get("data-btrans-runtime-ruby-position", "")
        if (
            unit_id
            and ruby_type in RUBY_TYPES
            and ruby_text
            and position in RUBY_POSITIONS
        ):
            style = replace(
                style,
                ruby_id=ruby_id,
                ruby_unit_id=unit_id,
                ruby_type=ruby_type,
                ruby_text=ruby_text,
                ruby_position=position,
            )
    return style


# ── HTML parser (rich_text -> paragraphs of runs) ──────────────────────────


def _attrs_dict(attrs: Sequence[tuple[str, str | None]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for name, value in attrs:
        key = str(name).lower()
        result[key] = "" if value is None else str(value)
    return result


class _RubyInnerParser(HTMLParser):
    """Split one <ruby> body into (base runs, reading) pairs."""

    def __init__(self, base_style: _RunStyle) -> None:
        super().__init__(convert_charrefs=False)
        self.base_style = base_style
        self.style_stack: list[tuple[str, _RunStyle]] = [("", base_style)]
        self.pairs: list[tuple[list[_Run], str]] = []
        self.base_runs: list[_Run] = []
        self.reading: list[str] = []
        self.mode = "base"

    @property
    def current_style(self) -> _RunStyle:
        return self.style_stack[-1][1]

    def _append_base(self, text: str, style: _RunStyle) -> None:
        text = _normalize_whitespace(text, style.white_space)
        if not text:
            return
        if self.base_runs and self.base_runs[-1].style == style:
            last = self.base_runs[-1]
            self.base_runs[-1] = _Run(last.text + text, style)
        else:
            self.base_runs.append(_Run(text, style))

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in ("rt", "rp"):
            if tag == "rt":
                self.reading = []
            self.mode = tag
            return
        if self.mode != "base":
            return
        if tag in _VOID_TAGS or tag in _SKIP_TAGS or tag in ("ruby", "rtc"):
            return
        attr_map = _attrs_dict(attrs)
        style = _style_for_element(self.current_style, tag, attr_map)
        self.style_stack.append((tag, style))

    def handle_startendtag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in ("rt", "rp"):
            return
        if self.mode != "base":
            return
        if tag in _VOID_TAGS or tag in _SKIP_TAGS:
            return

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("rt", "rp"):
            if self.mode == tag:
                if tag == "rt":
                    reading = "".join(self.reading).strip()
                    self.pairs.append((list(self.base_runs), reading))
                    self.base_runs = []
                    self.reading = []
                self.mode = "base"
            return
        if self.mode != "base":
            return
        if tag in ("ruby", "rtc"):
            return
        for index in range(len(self.style_stack) - 1, 0, -1):
            if self.style_stack[index][0] == tag:
                del self.style_stack[index:]
                break

    def handle_data(self, data: str) -> None:
        if self.mode == "rt":
            self.reading.append(data)
        elif self.mode == "base":
            self._append_base(data, self.current_style)

    def handle_entityref(self, name: str) -> None:
        self._handle_decoded(unescape(f"&{name};"))

    def handle_charref(self, name: str) -> None:
        self._handle_decoded(unescape(f"&#{name};"))

    def _handle_decoded(self, data: str) -> None:
        if self.mode == "rt":
            self.reading.append(data)
        elif self.mode == "base":
            self._append_base(data, self.current_style)


class _RichTextParser(HTMLParser):
    def __init__(self, base_style: _RunStyle) -> None:
        super().__init__(convert_charrefs=False)
        self.base_style = base_style
        self.style_stack: list[tuple[str, _RunStyle]] = [("", base_style)]
        self.paragraphs: list[_Paragraph] = []
        self._cur_runs: list[_Run] | None = None
        self._cur_line_spacing: float | None = None
        self._cur_line_distance: float | None = None
        self._cur_line_height_px: float | None = None
        self._block_stack: list[str] = []
        self._skip_stack: list[str] = []
        self._ruby_stack: list[dict] = []
        self._ruby_counter = 0

    @property
    def current_style(self) -> _RunStyle:
        return self.style_stack[-1][1]

    def _reset_line_spacing(self) -> None:
        self._cur_line_spacing = None
        self._cur_line_distance = None
        self._cur_line_height_px = None

    def _ensure_paragraph(self) -> None:
        if self._cur_runs is None:
            self._cur_runs = []
            self._reset_line_spacing()

    def _finish_paragraph(self) -> None:
        if self._cur_runs is None:
            return
        runs = tuple(self._cur_runs)
        if runs:
            self.paragraphs.append(
                _Paragraph(
                    runs=runs,
                    line_spacing=self._cur_line_spacing,
                    line_distance=self._cur_line_distance,
                    line_height_px=self._cur_line_height_px,
                )
            )
        self._cur_runs = None
        self._reset_line_spacing()

    def _append_run(self, text: str, style: _RunStyle) -> None:
        if not text:
            return
        self._ensure_paragraph()
        assert self._cur_runs is not None
        if self._cur_runs and self._cur_runs[-1].style == style:
            last = self._cur_runs[-1]
            self._cur_runs[-1] = _Run(last.text + text, style)
        else:
            self._cur_runs.append(_Run(text, style))

    def _start_block(self, tag: str, attr_map: dict[str, str], style: _RunStyle) -> None:
        self._finish_paragraph()
        self._cur_runs = []
        self._reset_line_spacing()
        declarations = _css_declarations(attr_map.get("style", ""))
        base_px = self.base_style.size
        if "data-btrans-line-distance" in attr_map:
            try:
                distance = float(attr_map["data-btrans-line-distance"])
            except (TypeError, ValueError):
                distance = None
            if distance is not None and math.isfinite(distance) and distance > 0:
                self._cur_line_distance = distance * 10.0
        if "line-height" in declarations:
            parsed = _parse_line_height(declarations["line-height"], base_px)
            if parsed is not None:
                kind, value = parsed
                if kind == "distance":
                    self._cur_line_distance = value
                elif kind == "px":
                    self._cur_line_height_px = value
                    self._cur_line_spacing = None
                    self._cur_line_distance = None
                elif kind == "spacing":
                    self._cur_line_spacing = value
        self._block_stack.append(tag)
        self.style_stack.append((tag, style))

    def _finish_ruby_capture(self, capture: dict) -> None:
        inner_html = "".join(capture["parts"])
        attrs = capture["attrs"]
        base_style = capture["style"]
        position, merge = _parse_ruby_style(attrs.get("style", ""))
        inner = _RubyInnerParser(base_style)
        try:
            inner.feed(inner_html)
            inner.close()
        except Exception:
            inner.pairs = []
            inner.base_runs = []
        pairs = [pair for pair in inner.pairs if pair[0]]
        trailing = inner.base_runs
        if not pairs:
            # Malformed ruby: keep whatever base text could be recovered.
            fallback_runs = trailing or inner.base_runs
            if not fallback_runs:
                plain = unescape(re.sub(r"<[^>]+>", "", inner_html)).strip()
                if plain:
                    fallback_runs = [_Run(plain, base_style)]
            for run in fallback_runs:
                self._append_run(run.text, run.style)
            return
        if merge == "merge":
            ruby_type = "group"
        elif merge == "separate":
            ruby_type = "mono"
        else:
            ruby_type = "mono" if len(pairs) > 1 else "group"
        self._ruby_counter += 1
        ruby_id = f"r{self._ruby_counter}"
        if ruby_type == "group":
            base_runs: list[_Run] = []
            readings: list[str] = []
            for runs, reading in pairs:
                base_runs.extend(runs)
                readings.append(reading)
            reading_text = "".join(readings).strip()
            unit_id = f"{ruby_id}u0"
            for run in base_runs:
                if reading_text:
                    style = replace(
                        run.style,
                        ruby_id=ruby_id,
                        ruby_unit_id=unit_id,
                        ruby_type="group",
                        ruby_text=reading_text,
                        ruby_position=position,
                    )
                else:
                    style = run.style
                self._append_run(run.text, style)
        else:
            for index, (runs, reading) in enumerate(pairs):
                reading_text = reading.strip()
                unit_id = f"{ruby_id}u{index}"
                for run in runs:
                    if reading_text:
                        style = replace(
                            run.style,
                            ruby_id=ruby_id,
                            ruby_unit_id=unit_id,
                            ruby_type="mono",
                            ruby_text=reading_text,
                            ruby_position=position,
                        )
                    else:
                        style = run.style
                    self._append_run(run.text, style)
        for run in trailing:
            if run.text.strip():
                self._append_run(run.text, run.style)

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if self._skip_stack:
            if tag in _SKIP_TAGS:
                self._skip_stack.append(tag)
            return
        if tag in _SKIP_TAGS:
            self._skip_stack.append(tag)
            return
        if self._ruby_stack:
            capture = self._ruby_stack[-1]
            if tag == "ruby":
                capture["depth"] += 1
            capture["parts"].append(self.get_starttag_text() or f"<{tag}>")
            return
        if tag == "ruby":
            attr_map = _attrs_dict(attrs)
            self._ruby_stack.append(
                {
                    "attrs": attr_map,
                    "style": self.current_style,
                    "parts": [],
                    "depth": 1,
                }
            )
            return
        if tag in ("rt", "rp"):
            # Stray annotation tags outside ruby: ignore their text.
            return
        if tag == "br":
            self._ensure_paragraph()
            self._append_run("\n", self.current_style)
            return
        if tag in _BLOCK_TAGS:
            attr_map = _attrs_dict(attrs)
            style = _style_for_element(self.current_style, tag, attr_map)
            self._start_block(tag, attr_map, style)
            return
        if tag in _INLINE_STYLE_TAGS:
            attr_map = _attrs_dict(attrs)
            style = _style_for_element(self.current_style, tag, attr_map)
            self.style_stack.append((tag, style))
            return
        # Unknown tags are ignored, as are html/body/meta/link.

    def handle_startendtag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if self._skip_stack:
            return
        if tag == "br":
            self._ensure_paragraph()
            self._append_run("\n", self.current_style)
            return
        if self._ruby_stack:
            capture = self._ruby_stack[-1]
            capture["parts"].append(self.get_starttag_text() or f"<{tag} />")
            return
        if tag in _VOID_TAGS or tag in ("html", "body"):
            return
        # Self-closing inline element carries no text; ignore.

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._skip_stack:
            if tag in self._skip_stack:
                while self._skip_stack:
                    popped = self._skip_stack.pop()
                    if popped == tag:
                        break
            return
        if self._ruby_stack:
            capture = self._ruby_stack[-1]
            if tag == "ruby":
                capture["depth"] -= 1
                if capture["depth"] <= 0:
                    self._ruby_stack.pop()
                    self._finish_ruby_capture(capture)
                    return
            capture["parts"].append(f"</{tag}>")
            return
        if tag in ("rt", "rp"):
            return
        if tag in _BLOCK_TAGS:
            for index in range(len(self._block_stack) - 1, -1, -1):
                if self._block_stack[index] == tag:
                    del self._block_stack[index:]
                    break
            for index in range(len(self.style_stack) - 1, 0, -1):
                if self.style_stack[index][0] == tag:
                    del self.style_stack[index:]
                    break
            self._finish_paragraph()
            return
        for index in range(len(self.style_stack) - 1, 0, -1):
            if self.style_stack[index][0] == tag:
                del self.style_stack[index:]
                break

    def handle_data(self, data: str) -> None:
        if self._skip_stack or not data:
            return
        if self._ruby_stack:
            self._ruby_stack[-1]["parts"].append(data)
            return
        style = self.current_style
        text = _normalize_whitespace(data, style.white_space)
        if self._block_stack:
            if text:
                self._ensure_paragraph()
                self._append_run(text, style)
        elif text.strip():
            self._ensure_paragraph()
            self._append_run(text, style)

    def handle_entityref(self, name: str) -> None:
        raw = f"&{name};"
        if self._skip_stack:
            return
        if self._ruby_stack:
            self._ruby_stack[-1]["parts"].append(raw)
            return
        self._handle_text(unescape(raw))

    def handle_charref(self, name: str) -> None:
        raw = f"&#{name};"
        if self._skip_stack:
            return
        if self._ruby_stack:
            self._ruby_stack[-1]["parts"].append(raw)
            return
        self._handle_text(unescape(raw))

    def _handle_text(self, text: str) -> None:
        if not text:
            return
        style = self.current_style
        text = _normalize_whitespace(text, style.white_space)
        if not text:
            return
        if self._block_stack:
            self._ensure_paragraph()
            self._append_run(text, style)
        elif text.strip():
            self._ensure_paragraph()
            self._append_run(text, style)

    def handle_comment(self, data: str) -> None:
        return

    def handle_decl(self, decl: str) -> None:
        return

    def result(self) -> tuple[_Paragraph, ...]:
        self._finish_paragraph()
        return tuple(self.paragraphs)


@lru_cache(maxsize=256)
def _parse_rich_text_cached(
    rich_text: str, base_style: _RunStyle
) -> tuple[_Paragraph, ...]:
    parser = _RichTextParser(base_style)
    parser.feed(rich_text)
    parser.close()
    return parser.result()


def _parse_rich_text(rich_text: str, base_style: _RunStyle) -> tuple[_Paragraph, ...] | None:
    try:
        return _parse_rich_text_cached(rich_text, base_style)
    except Exception:
        return None


def _paragraphs_have_text(paragraphs: Sequence[_Paragraph]) -> bool:
    for paragraph in paragraphs:
        for run in paragraph.runs:
            if run.text.strip():
                return True
    return False


def _plain_paragraphs(text: str, base_style: _RunStyle) -> tuple[_Paragraph, ...]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs: list[_Paragraph] = []
    for line in normalized.split("\n"):
        runs = (_Run(line, base_style),) if line else ()
        paragraphs.append(_Paragraph(runs=runs))
    return tuple(paragraphs)


def _normalize_quote_text(
    text: str, vertical: bool, ascii_quote_open: list[bool]
) -> str:
    """Normalize quotation marks to full-width Japanese corner brackets.

    Keep ``「」``/``『』`` as full-width characters in both orientations so
    vertical layout can rotate and align them and the project's
    ``halfwidth_jp_corner_brackets`` option can compact them the same way as
    manually typed brackets. Curly quotes, ASCII double quotes and raw
    half-width ``｢｣`` are folded to the full-width forms before measure/paint.
    """
    del vertical
    opening, closing = "「", "」"
    result: list[str] = []
    for char in text:
        if char in "“‘｢":
            result.append(opening)
        elif char in "”’｣":
            result.append(closing)
        elif char in "「『":
            result.append(char)
        elif char in "」』":
            result.append(char)
        elif char in '"＂':
            result.append(opening if ascii_quote_open[0] else closing)
            ascii_quote_open[0] = not ascii_quote_open[0]
        else:
            result.append(char)
    return "".join(result)


def _normalize_paragraph_quotes(
    paragraphs: Sequence[_Paragraph], vertical: bool
) -> tuple[_Paragraph, ...]:
    normalized: list[_Paragraph] = []
    for para in paragraphs:
        ascii_quote_open = [True]
        runs = tuple(
            _Run(
                _normalize_quote_text(run.text, vertical, ascii_quote_open),
                run.style,
                run.offset,
            )
            for run in para.runs
        )
        normalized.append(replace(para, runs=runs))
    return tuple(normalized)


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _offset_paragraphs(
    paragraphs: Sequence[_Paragraph],
) -> tuple[_Paragraph, ...]:
    """Attach UTF-16 offsets to every run; paragraphs join with one newline."""
    offset = 0
    result: list[_Paragraph] = []
    for index, para in enumerate(paragraphs):
        runs: list[_Run] = []
        for run in para.runs:
            runs.append(_Run(run.text, run.style, offset))
            offset += _utf16_len(run.text)
        result.append(
            _Paragraph(
                runs=tuple(runs),
                line_spacing=para.line_spacing,
                line_distance=para.line_distance,
                line_height_px=para.line_height_px,
            )
        )
        if index < len(paragraphs) - 1:
            offset += 1
    return tuple(result)


def _paragraphs_plain_text(paragraphs: Sequence[_Paragraph]) -> str:
    return "\n".join(
        "".join(run.text for run in para.runs) for para in paragraphs
    )


def block_edit_plain_text(blk) -> str:
    base_style = _base_style_from_block(blk)
    paragraphs = _paragraphs_for_block(blk, base_style)
    if not paragraphs:
        return ""
    return _paragraphs_plain_text(paragraphs)


def _paragraphs_for_block(blk, base_style: _RunStyle) -> tuple[_Paragraph, ...]:
    vertical = bool(getattr(blk, "vertical", False))
    rich_text = str(getattr(blk, "rich_text", "") or "")
    if rich_text:
        parsed = _parse_rich_text(rich_text, base_style)
        if parsed is not None and _paragraphs_have_text(parsed):
            return _normalize_paragraph_quotes(parsed, vertical)
    translation = str(getattr(blk, "translation", "") or "")
    if not translation:
        return ()
    return _normalize_paragraph_quotes(
        _plain_paragraphs(translation, base_style), vertical
    )


# ── Cached font metrics / glyph paths ──────────────────────────────────────


@dataclass(frozen=True)
class _FontInfo:
    height: float
    ascent: float
    descent: float
    tight_top: float
    tight_height: float
    ref_height: float
    glyph_width: float
    underline_pos: float
    strikeout_pos: float
    line_width: float


def _sane_rect(rect: QRectF, px: float) -> bool:
    values = (rect.x(), rect.y(), rect.width(), rect.height())
    if not all(math.isfinite(value) for value in values):
        return False
    limit = max(px, 1.0) * 50.0
    return all(abs(value) <= limit for value in values)


_LIGATURE_FEATURE_TAGS = {
    "common": ("liga", "clig"),
    "discretionary": ("dlig",),
    "historical": ("hlig",),
    "contextual": ("calt",),
}
FONT_FEATURE_SUPPORTED = bool(
    hasattr(QFont, "setFeature")
    and hasattr(QFont, "Tag")
    and hasattr(QFont.Tag, "fromString")
)


def _style_feature_values(style: _RunStyle) -> tuple[tuple[str, int], ...]:
    values: list[tuple[str, int]] = []
    identity_spacing = abs(float(style.letter_spacing) - 1.0) <= 1e-9
    for axis, tags in _LIGATURE_FEATURE_TAGS.items():
        state = getattr(style, f"ligature_{axis}", "default")
        if state not in ("enabled", "disabled"):
            continue
        if axis == "historical" and state == "enabled" and not identity_spacing:
            # Legacy leaves hlig unset while tracking suppresses it.
            continue
        value = 1 if state == "enabled" else 0
        for tag in tags:
            values.append((tag, value))
    oldstyle = getattr(style, "oldstyle_nums", "default")
    if oldstyle == "enabled":
        values.extend((("onum", 1), ("lnum", 0)))
    elif oldstyle == "disabled":
        values.extend((("onum", 0), ("lnum", 1)))
    return tuple(sorted(values))


def _apply_font_features(font: QFont, features: tuple[tuple[str, int], ...]) -> None:
    if not features or not FONT_FEATURE_SUPPORTED:
        return
    try:
        tag_type = QFont.Tag
        for tag, value in features:
            font.setFeature(tag_type.fromString(tag), int(value))
    except Exception:
        pass


@lru_cache(maxsize=2048)
def _font_bundle(
    family: str,
    px: int,
    weight: int,
    italic: bool,
    features: tuple[tuple[str, int], ...] = (),
) -> tuple[QFont, QFontMetricsF, _FontInfo]:
    font = QFont(family or DEFAULT_FONT_FAMILY)
    font.setPixelSize(max(1, int(px)))
    try:
        font.setWeight(QFont.Weight(max(1, min(1000, int(weight)))))
    except Exception:
        if weight >= 600:
            font.setBold(True)
    font.setItalic(bool(italic))
    font.setUnderline(False)
    font.setStrikeOut(False)
    _apply_font_features(font, tuple(features or ()))
    metrics = QFontMetricsF(font)
    height = metrics.height()
    if not math.isfinite(height) or height <= 0:
        height = float(px) * 1.25
    ascent = metrics.ascent()
    if not math.isfinite(ascent) or ascent <= 0:
        ascent = height * 0.8
    descent = metrics.descent()
    if not math.isfinite(descent) or descent <= 0:
        descent = max(0.0, height - ascent)
    tight = metrics.tightBoundingRect("木fg")
    if not _sane_rect(tight, px) or tight.height() <= 0:
        tight = QRectF(0.0, -ascent, max(1.0, height * 0.6), height)
    reference = metrics.tightBoundingRect("木")
    if not _sane_rect(reference, px) or reference.height() <= 0:
        reference = QRectF(0.0, -ascent, height * 0.7, height * 0.85)
    underline_pos = metrics.underlinePos()
    if not math.isfinite(underline_pos):
        underline_pos = px * 0.1
    strikeout_pos = metrics.strikeOutPos()
    if not math.isfinite(strikeout_pos) or strikeout_pos <= 0:
        strikeout_pos = px * 0.3
    line_width = metrics.lineWidth()
    if not math.isfinite(line_width) or line_width <= 0:
        line_width = 1.0
    info = _FontInfo(
        height=float(height),
        ascent=float(ascent),
        descent=float(descent),
        tight_top=float(tight.top()),
        tight_height=max(1.0, float(tight.height())),
        ref_height=max(1.0, float(reference.height())),
        glyph_width=max(1.0, float(reference.width())),
        underline_pos=float(underline_pos),
        strikeout_pos=float(strikeout_pos),
        line_width=float(max(1.0, line_width)),
    )
    return font, metrics, info


@lru_cache(maxsize=8192)
def _advance_cached(
    text: str,
    family: str,
    px: int,
    weight: int,
    italic: bool,
    features: tuple[tuple[str, int], ...] = (),
) -> float:
    if not text:
        return 0.0
    _font, metrics, _info = _font_bundle(
        family, px, weight, italic, tuple(features or ())
    )
    advance = metrics.horizontalAdvance(text)
    if not math.isfinite(advance) or advance < 0:
        return 0.0
    return float(advance)


@lru_cache(maxsize=4096)
def _glyph_path_cached(
    text: str,
    family: str,
    px: int,
    weight: int,
    italic: bool,
    features: tuple[tuple[str, int], ...] = (),
) -> tuple[QPainterPath, QRectF]:
    path = QPainterPath()
    if not text:
        return path, QRectF()
    font, _metrics, _info = _font_bundle(
        family, px, weight, italic, tuple(features or ())
    )
    path.addText(0.0, 0.0, font, text)
    return path, path.boundingRect()


def _px_for(style: _RunStyle, scale: float) -> int:
    return max(MIN_PIXEL_SIZE, int(round(style.size * scale)))


def _font_key(
    style: _RunStyle, scale: float
) -> tuple[str, int, int, bool, tuple[tuple[str, int], ...]]:
    return (
        style.family,
        _px_for(style, scale),
        style.weight,
        style.italic,
        _style_feature_values(style),
    )


def _font_info(style: _RunStyle, scale: float) -> _FontInfo:
    return _font_bundle(*_font_key(style, scale))[2]


def _ruby_font_key(
    style: _RunStyle, scale: float
) -> tuple[str, int, int, bool, tuple[tuple[str, int], ...]]:
    px = max(2, int(round(style.size * scale * RUBY_FONT_SCALE)))
    return style.family, px, style.weight, style.italic, _style_feature_values(style)


def _mark_font_key(
    style: _RunStyle, scale: float
) -> tuple[str, int, int, bool, tuple[tuple[str, int], ...]]:
    px = max(2, int(round(style.size * scale * EMPHASIS_FONT_SCALE)))
    features = _style_feature_values(style)
    if FONT_FEATURE_SUPPORTED:
        features = tuple(sorted(features + (("ruby", 1),)))
    return style.family, px, style.weight, style.italic, features


def _style_advance(grapheme: str, style: _RunStyle, scale: float) -> float:
    key = _font_key(style, scale)
    return _advance_cached(grapheme, *key) * style.letter_spacing


def _key_advance(text: str, key) -> float:
    return _advance_cached(text, *key)


def _key_path(key, text: str) -> tuple[QPainterPath, QRectF]:
    return _glyph_path_cached(text, *key)


_COMMON_LIGATURE_SEQUENCES = frozenset(("ffi", "ffl", "fi", "fl", "ff"))
_DISCRETIONARY_LIGATURE_SEQUENCES = frozenset(("ft", "st", "ct", "sp"))
_HISTORICAL_LIGATURE_SEQUENCES = frozenset(
    ("ct", "st", "fs", "sf", "\u017ft", "\u017fl", "\u017f\u017f", "\u017fs", "\u017fh", "\u017fk", "\u017fb")
)


@lru_cache(maxsize=4096)
def _ligature_substitutes(
    text: str,
    family: str,
    px: int,
    weight: int,
    italic: bool,
    features: tuple[tuple[str, int], ...],
) -> bool:
    if len(text) < 2:
        return False
    try:
        _font, metrics, _info = _font_bundle(
            family, px, weight, italic, tuple(features or ())
        )
        combined = metrics.horizontalAdvance(text)
        singles = sum(metrics.horizontalAdvance(char) for char in text)
        if not math.isfinite(combined) or not math.isfinite(singles):
            return False
        threshold = max(0.05, float(px) * 0.002)
        return abs(combined - singles) > threshold
    except Exception:
        return False


def _merge_ligature_atoms(atoms: Sequence[object], scale: float) -> list[object]:
    result: list[object] = []
    index = 0
    total = len(atoms)
    while index < total:
        atom = atoms[index]
        if (
            not isinstance(atom, _GlyphAtom)
            or len(atom.text) != 1
            or not atom.text.isalpha()
        ):
            result.append(atom)
            index += 1
            continue
        style = atom.style
        identity_spacing = abs(float(style.letter_spacing) - 1.0) <= 1e-9
        # Legacy `sync_native_ligature_shaping`: optional features are
        # suppressed by non-identity tracking unless explicitly enabled
        # (common/discretionary override tracking; historical does not).
        allow_common = style.ligature_common == "enabled" or (
            style.ligature_common == "default" and identity_spacing
        )
        allow_discretionary = style.ligature_discretionary == "enabled"
        allow_historical = (
            style.ligature_historical == "enabled" and identity_spacing
        )
        merged = False
        for length in (3, 2):
            if index + length > total:
                continue
            sequence = atoms[index:index + length]
            if not all(
                isinstance(item, _GlyphAtom)
                and item.style == style
                and len(item.text) == 1
                and item.text.isalpha()
                for item in sequence
            ):
                continue
            text = "".join(item.text for item in sequence)
            allowed = (
                allow_common and text in _COMMON_LIGATURE_SEQUENCES
            ) or (
                allow_discretionary
                and text in _DISCRETIONARY_LIGATURE_SEQUENCES
            ) or (
                allow_historical and text in _HISTORICAL_LIGATURE_SEQUENCES
            )
            if not allowed:
                continue
            if _ligature_substitutes(text, *_font_key(style, scale)):
                result.append(
                    _GlyphAtom(text, style, sequence[0].offset)
                )
                index += length
                merged = True
                break
        if not merged:
            result.append(atom)
            index += 1
    return result


def _graphemes(text: str) -> list[str]:
    if not text:
        return []
    result: list[str] = []
    buffer = ""
    previous_zwj = False
    for char in text:
        if not buffer:
            buffer = char
        elif (
            unicodedata.combining(char)
            or char in ("\ufe0e", "\ufe0f", "\u20e3")
            or previous_zwj
            or char == "\u200d"
            or buffer.endswith("\u200d")
        ):
            buffer += char
        else:
            result.append(buffer)
            buffer = char
        previous_zwj = char == "\u200d"
    if buffer:
        result.append(buffer)
    return result


@lru_cache(maxsize=2048)
def _resolved_shadows(style: _RunStyle) -> tuple[_ShadowSpec, ...]:
    if not style.shadows:
        return ()
    result: list[_ShadowSpec] = []
    for spec in style.shadows:
        color = spec.color if spec.color is not None else style.color
        result.append(_ShadowSpec(spec.dx, spec.dy, spec.blur, color))
    return tuple(result)


def _scaled_shadows(style: _RunStyle, scale: float) -> tuple[_ShadowSpec, ...]:
    resolved = _resolved_shadows(style)
    if not resolved:
        return ()
    if abs(scale - 1.0) < 1e-6:
        return resolved
    return tuple(
        _ShadowSpec(spec.dx * scale, spec.dy * scale, spec.blur * scale, spec.color)
        for spec in resolved
    )


def _atom_no_wrap(atom: object) -> bool:
    return any(
        style.white_space in ("nowrap", "pre") for style in _atom_styles(atom)
    )


def _prevent_break(previous: object, current: object) -> bool:
    return _atom_no_wrap(previous) and _atom_no_wrap(current)


# ── Atoms and layout primitives ────────────────────────────────────────────


@dataclass(frozen=True)
class _GlyphAtom:
    text: str
    style: _RunStyle
    offset: int = -1


@dataclass(frozen=True)
class _RubyAtom:
    base: tuple[_GlyphAtom, ...]
    ruby_text: str
    position: str
    ruby_type: str
    base_style: _RunStyle


@dataclass(frozen=True)
class _CombineAtom:
    atoms: tuple[_GlyphAtom, ...]
    text: str
    style: _RunStyle


@dataclass(frozen=True)
class _GlyphDraw:
    text: str
    font_key: tuple
    x: float
    y: float
    color: tuple[int, int, int, int]
    anchor: str = "baseline"  # "baseline" or "center"
    rotate90: bool = False
    scale_x: float = 1.0
    stroke_width: float | None = None
    stroke_color: tuple[int, int, int, int] | None = None
    shadows: tuple[_ShadowSpec, ...] = ()


@dataclass(frozen=True)
class _RectDraw:
    x: float
    y: float
    width: float
    height: float
    color: tuple[int, int, int, int]
    style: str = "solid"


@dataclass
class _EditCell:
    start: int
    end: int
    x: float
    y: float
    width: float
    height: float
    rotated: bool = False


@dataclass
class _EditBand:
    vertical: bool
    x: float
    y: float
    width: float
    height: float
    cells: list[_EditCell] = field(default_factory=list)
    start: int = 0
    end: int = 0


def _resolve_edit_band_offsets(
    bands: list[_EditBand], total_len: int
) -> None:
    for band in bands:
        if band.cells:
            band.start = band.cells[0].start
            band.end = band.cells[-1].end
    index = 0
    count = len(bands)
    while index < count:
        if bands[index].cells:
            index += 1
            continue
        end = index
        while end < count and not bands[end].cells:
            end += 1
        count_empty = end - index
        prev_end = bands[index - 1].end if index > 0 else 0
        if end < count:
            next_start = bands[end].start
            gap = max(0, next_start - prev_end)
            if gap <= 0:
                offsets = [prev_end] * count_empty
            else:
                base = max(prev_end, next_start - count_empty)
                offsets = [base + step for step in range(count_empty)]
        else:
            offsets = [prev_end + 1 + step for step in range(count_empty)]
        for band, offset in zip(bands[index:end], offsets):
            value = max(0, min(total_len, offset))
            band.start = value
            band.end = value
        index = end


@dataclass
class _LayoutPlan:
    width: float
    height: float
    backgrounds: list[_RectDraw]
    glyphs: list[_GlyphDraw]
    decorations: list[_RectDraw]
    flow_overflow: bool = False
    edit_bands: list[_EditBand] = field(default_factory=list)


def _line_specs(
    paragraphs: Sequence[_Paragraph],
) -> Iterable[tuple[_Paragraph, tuple[_Run, ...]]]:
    for paragraph in paragraphs:
        if not paragraph.runs:
            yield paragraph, ()
            continue
        current: list[_Run] = []
        emitted = False
        for run in paragraph.runs:
            pieces = run.text.split("\n")
            pos = run.offset
            for index, piece in enumerate(pieces):
                if index > 0:
                    yield paragraph, tuple(current)
                    emitted = True
                    current = []
                    if pos >= 0:
                        pos += 1
                if piece:
                    contiguous = (
                        pos < 0
                        or current[-1].offset < 0
                        or current[-1].offset
                        + _utf16_len(current[-1].text) == pos
                    ) if current else False
                    if current and current[-1].style == run.style and contiguous:
                        last = current[-1]
                        current[-1] = _Run(
                            last.text + piece, run.style, last.offset
                        )
                    else:
                        current.append(_Run(piece, run.style, pos))
                    if pos >= 0:
                        pos += _utf16_len(piece)
        if current or not emitted:
            yield paragraph, tuple(current)


def _atoms_from_runs(runs: Sequence[_Run]) -> list[object]:
    atoms: list[object] = []
    pending_key: tuple | None = None
    pending_base: list[_GlyphAtom] = []
    pending_style: _RunStyle | None = None

    def flush() -> None:
        nonlocal pending_key, pending_base, pending_style
        if pending_key is not None and pending_base:
            ruby_id, unit_id, reading, position, ruby_type = pending_key
            atoms.append(
                _RubyAtom(
                    base=tuple(pending_base),
                    ruby_text=reading,
                    position=position,
                    ruby_type=ruby_type,
                    base_style=pending_style or pending_base[0].style,
                )
            )
        pending_key = None
        pending_base = []
        pending_style = None

    for run in runs:
        style = run.style
        cursor = run.offset
        for grapheme in _graphemes(run.text):
            atom = _GlyphAtom(grapheme, style, cursor)
            if cursor >= 0:
                cursor += _utf16_len(grapheme)
            if style.ruby_text and style.ruby_id and style.ruby_unit_id:
                key = (
                    style.ruby_id,
                    style.ruby_unit_id,
                    style.ruby_text,
                    style.ruby_position,
                    style.ruby_type,
                )
                if pending_key is None:
                    pending_key = key
                    pending_base = [atom]
                    pending_style = style
                elif pending_key == key:
                    pending_base.append(atom)
                else:
                    flush()
                    pending_key = key
                    pending_base = [atom]
                    pending_style = style
            else:
                flush()
                atoms.append(atom)
    flush()
    return atoms


def _group_combine_atoms(atoms: Sequence[object]) -> list[object]:
    result: list[object] = []
    buffer: list[_GlyphAtom] = []
    group_key: str | None = None

    def flush() -> None:
        nonlocal buffer, group_key
        if buffer:
            result.append(
                _CombineAtom(
                    atoms=tuple(buffer),
                    text="".join(atom.text for atom in buffer),
                    style=buffer[0].style,
                )
            )
        buffer = []
        group_key = None

    for atom in atoms:
        if isinstance(atom, _GlyphAtom) and atom.style.combine_upright:
            key = atom.style.combine_group
            if buffer and (not key and not group_key or key == group_key):
                buffer.append(atom)
            else:
                flush()
                buffer = [atom]
                group_key = key
        else:
            flush()
            result.append(atom)
    flush()
    return result


def _glyph_atoms_in(atom: object) -> Iterable[_GlyphAtom]:
    if isinstance(atom, _GlyphAtom):
        yield atom
    elif isinstance(atom, _RubyAtom):
        yield from atom.base
    elif isinstance(atom, _CombineAtom):
        yield from atom.atoms


def _emphasis_info(style: _RunStyle, scale: float) -> tuple[tuple[str, int, int, bool], str, float, float] | None:
    if style.emphasis_style not in EMPHASIS_GLYPHS:
        return None
    glyph = EMPHASIS_GLYPHS[style.emphasis_style]
    if not glyph:
        return None
    key = _mark_font_key(style, scale)
    _path, bbox = _key_path(key, glyph)
    width = bbox.width() if bbox.width() > 0 else _font_bundle(*key)[2].tight_height * 0.5
    height = bbox.height() if bbox.height() > 0 else _font_bundle(*key)[2].tight_height
    return key, glyph, max(1.0, float(width)), max(1.0, float(height))


def _ruby_vertical_cross(ruby_text: str, key: tuple[str, int, int, bool]) -> float:
    width = 0.0
    for grapheme in _graphemes(ruby_text):
        _path, bbox = _key_path(key, grapheme)
        if bbox.width() > 0:
            width = max(width, float(bbox.width()))
    if width <= 0:
        width = _font_bundle(*key)[2].tight_height * 0.5
    return max(1.0, width)


def _atom_horizontal_width(atom: object, scale: float) -> float:
    if isinstance(atom, _GlyphAtom):
        return _style_advance(atom.text, atom.style, scale)
    if isinstance(atom, _RubyAtom):
        base_width = sum(_style_advance(base.text, base.style, scale) for base in atom.base)
        reading = atom.ruby_text.strip()
        if reading:
            key = _ruby_font_key(atom.base_style, scale)
            ruby_width = _key_advance(reading, key)
            return max(base_width, ruby_width)
        return base_width
    if isinstance(atom, _CombineAtom):
        return sum(_style_advance(base.text, base.style, scale) for base in atom.atoms)
    return 0.0


def _is_non_fullwidth_roman(char: str) -> bool:
    if char in PUNSET_HALF:
        return True
    if unicodedata.east_asian_width(char) in {"F", "W"}:
        return False
    name = unicodedata.name(char, "")
    return name.startswith("LATIN ") or name.startswith("ROMAN NUMERAL ")


def _needs_vertical_rotation(
    text: str, style: _RunStyle | None = None, standard_roman: bool = True
) -> bool:
    if not text or len(text) != 1:
        return False
    char = text[0]
    rotation_chars = (
        PUNSET_STANDARD_VERTICAL_ROMAN
        if standard_roman
        else PUNSET_VERNEEDROTATE
    )
    if char in rotation_chars:
        return True
    if not standard_roman and _is_non_fullwidth_roman(char):
        return True
    return False


@dataclass(frozen=True)
class _VerticalGlyphMetrics:
    """Vertical cell metrics shared by wrapping, measurement and drawing."""

    cell_height: float
    base_advance: float
    natural_advance: float
    rotated: bool
    ink_left: float
    ink_width: float
    ink_height: float
    compact_leading_trim: float
    halfwidth_reduction: float


@lru_cache(maxsize=8192)
def _vertical_glyph_metrics_cached(
    text: str,
    style: _RunStyle,
    scale: float,
    compact_punctuation: bool,
    halfwidth_corner: bool,
    standard_roman: bool,
    compact_allowed: bool,
) -> _VerticalGlyphMetrics:
    """Mirror legacy ``VerticalTextDocumentLayout`` cell rules for one glyph.

    Legacy ``layoutBlock`` computes the cell advance first and then
    ``updateDrawOffsets`` places the ink inside it:

    * normal glyphs use ``CharFontFormat.tbr.height()``;
    * vertically rotated glyphs use the shaped natural advance, except
      half-width corner brackets keep their tight ink width;
    * ``compact_vertical_punctuation_spacing`` clamps a single punctuation
      cell to ``min(full, max(tbr.height() / 2, visible_ink))``;
    * letter spacing scales ``tbr.height()`` regardless of the compact
      advance, matching legacy ``spacing_advance``.

    Ruby bases and tate-chu-yoko runs skip the compact branch.
    """
    info = _font_info(style, scale)
    key = _font_key(style, scale)
    spacing_scale = max(0.1, style.letter_spacing)
    spacing_advance = info.ref_height * (spacing_scale - 1.0)
    _path, bbox = _key_path(key, text)
    ink_left = float(bbox.x()) if bbox.width() > 0 else 0.0
    ink_width = max(0.0, float(bbox.width()))
    ink_height = max(0.0, float(bbox.height()))
    rotated = _needs_vertical_rotation(text, style, standard_roman)
    natural_advance = max(0.0, _key_advance(text, key))
    base_advance = info.ref_height
    halfwidth_reduction = 0.0
    if rotated:
        if text in PUNSET_CORNER_BRACKET and halfwidth_corner:
            # Fork: corner brackets keep their tight glyph-width advance
            # instead of Qt's natural (wider) shaped run advance.
            base_advance = ink_width if ink_width > 0.0 else natural_advance
            halfwidth_reduction = max(natural_advance - base_advance, 0.0)
        else:
            base_advance = natural_advance
    base_advance = max(0.0, base_advance)
    compact_leading_trim = 0.0
    char = text.strip()
    if (
        compact_allowed
        and compact_punctuation
        and char in PUNSET_COMPACT
        and len(_graphemes(char)) == 1
    ):
        visible_ink = ink_width if rotated else ink_height
        compact_advance = min(
            base_advance,
            max(info.ref_height / 2.0, visible_ink),
        )
        if char in PUNSET_BRACKETL:
            compact_leading_trim = max(base_advance - compact_advance, 0.0)
        base_advance = compact_advance
    cell_height = max(1.0, base_advance + spacing_advance)
    return _VerticalGlyphMetrics(
        cell_height=cell_height,
        base_advance=base_advance,
        natural_advance=natural_advance,
        rotated=rotated,
        ink_left=ink_left,
        ink_width=ink_width,
        ink_height=ink_height,
        compact_leading_trim=compact_leading_trim,
        halfwidth_reduction=halfwidth_reduction,
    )


def _vertical_glyph_metrics(
    text: str,
    style: _RunStyle,
    scale: float,
    rules: TypographyRules,
    *,
    standard_roman: bool,
    compact_allowed: bool = True,
) -> _VerticalGlyphMetrics:
    return _vertical_glyph_metrics_cached(
        text,
        style,
        scale,
        bool(rules.compact_vertical_punctuation and compact_allowed),
        bool(rules.halfwidth_jp_corner_brackets),
        bool(standard_roman),
        bool(compact_allowed),
    )


def _atom_vertical_height(
    atom: object,
    scale: float,
    rules: TypographyRules | None = None,
    *,
    standard_roman: bool = True,
    compact_allowed: bool = True,
) -> float:
    rules = rules if rules is not None else TypographyRules()
    if isinstance(atom, _GlyphAtom):
        return _vertical_glyph_metrics(
            atom.text,
            atom.style,
            scale,
            rules,
            standard_roman=standard_roman,
            compact_allowed=compact_allowed,
        ).cell_height
    if isinstance(atom, _RubyAtom):
        # Legacy skips compact punctuation for any ruby-owned unit.
        base_height = sum(
            _atom_vertical_height(
                base,
                scale,
                rules,
                standard_roman=standard_roman,
                compact_allowed=False,
            )
            for base in atom.base
        )
        reading = atom.ruby_text.strip()
        if reading:
            key = _ruby_font_key(atom.base_style, scale)
            ruby_height = len(_graphemes(reading)) * _font_bundle(*key)[2].height
            return max(base_height, ruby_height)
        return base_height
    if isinstance(atom, _CombineAtom):
        return max(
            (
                _atom_vertical_height(
                    base,
                    scale,
                    rules,
                    standard_roman=standard_roman,
                    compact_allowed=False,
                )
                for base in atom.atoms
            ),
            default=1.0,
        )
    return 0.0


def _decoration_thickness(info: _FontInfo) -> float:
    return max(1.0, min(4.0, info.line_width))


def _decoration_parts(
    style: _RunStyle, info: _FontInfo, scale: float
) -> tuple[float, tuple[int, int, int, int], str]:
    thickness = _decoration_thickness(info)
    if style.decoration_thickness is not None:
        thickness = max(0.0, style.decoration_thickness * scale)
    color = (
        style.decoration_color
        if style.decoration_color is not None
        else style.color
    )
    decoration_style = (
        style.decoration_style
        if style.decoration_style in ("solid", "double", "dotted", "dashed", "wavy")
        else "solid"
    )
    return thickness, color, decoration_style


def _append_horizontal_decorations(
    plan: _LayoutPlan,
    style: _RunStyle,
    info: _FontInfo,
    scale: float,
    x: float,
    width: float,
    baseline: float,
    shift: float,
) -> None:
    thickness, color, decoration_style = _decoration_parts(style, info, scale)
    if thickness <= 0.0 or not (style.underline or style.strikeout or style.overline):
        return
    line_width = max(width, 1.0)
    if style.underline:
        y = baseline + info.underline_pos + shift
        plan.decorations.append(
            _RectDraw(
                x, y - thickness / 2.0, line_width, thickness, color, decoration_style
            )
        )
    if style.strikeout:
        y = baseline - info.strikeout_pos + shift
        plan.decorations.append(
            _RectDraw(
                x, y - thickness / 2.0, line_width, thickness, color, decoration_style
            )
        )
    if style.overline:
        y = baseline - info.ascent + shift
        plan.decorations.append(
            _RectDraw(
                x, y - thickness / 2.0, line_width, thickness, color, decoration_style
            )
        )


# ── Horizontal layout ──────────────────────────────────────────────────────


@dataclass
class _HLine:
    atoms: tuple[object, ...]
    para: _Paragraph
    widths: list[float]
    line_w: float
    ink_h: float
    baseline_rel: float
    ruby_over: float
    ruby_under: float
    em_over: float
    em_under: float
    over: float
    under: float
    line_step: float
    flow_left: float | None = None
    flow_right: float | None = None


# ── Balanced flow breaking ─────────────────────────────────────────────────

_SENTENCE_END = (
    ".", "!", "?", "…", "‥", "‼", "⁇", "⁈", "⁉",
    "。", "！", "？", "．",
)
_PAUSE = (
    ",", ";", ":", "—", "–", "・",
    "，", "、", "；", "：",
)
_CONJUNCTIONS = frozenset(
    {
        "and", "but", "or", "so", "because", "although", "while", "then",
    }
)
_FUNCTION_WORDS = frozenset(
    {
        "a", "an", "the", "to", "of", "for", "in", "on", "at", "with", "from",
    }
)
_LINE_START_FORBIDDEN = frozenset(
    ")]}»›〉》」』】〕）］｝〙〛,.;:!?、。，．；：！？…‥‼⁇⁈⁉・"
)
_LINE_END_FORBIDDEN = frozenset("([{«‹〈《「『【〔（［｛〘〚")


@dataclass(frozen=True)
class _FlowUnit:
    end: int
    advance: float
    trailing: float
    breakable: bool
    mandatory: bool
    penalty: float


@dataclass(frozen=True)
class _FlowEntry:
    para: _Paragraph
    atom: object | None


@dataclass(frozen=True)
class _FlowBreaks:
    ends: list[int]
    used: list[float]
    cost: float


@dataclass(frozen=True)
class _FlowPlan:
    slots: list[tuple[float, float]]
    axis: float
    ends: list[int]
    used: list[float]
    anchor: float
    anchor_overflow: bool
    cost: float


def _is_cjk_char(char: str) -> bool:
    if not char:
        return False
    code = ord(char)
    return (
        0x3040 <= code <= 0x30FF
        or 0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0xF900 <= code <= 0xFAFF
    )


def _flow_break_penalty(before: str, after: str) -> float:
    """Prefer sentence pauses and keep short English function words attached."""
    raw_before, raw_after = before, after
    before, after = before.rstrip(), after.lstrip()
    if after and after[0] in _LINE_START_FORBIDDEN:
        return 1000.0
    if before and before[-1] in _LINE_END_FORBIDDEN:
        return 1000.0
    if before.endswith(_SENTENCE_END):
        return 0.0
    if before.endswith(_PAUSE):
        return 20.0
    first_word = re.match(r"[A-Za-z]*", after)[0].lower()
    if first_word in _CONJUNCTIONS:
        return 40.0
    last_word = re.search(r"[A-Za-z]*$", before[-5:])
    if last_word is not None and last_word[0].lower() in _FUNCTION_WORDS:
        return 300.0
    # A boundary without whitespace inside an English word is a last resort.
    if (
        raw_before
        and raw_after
        and not raw_before[-1].isspace()
        and not raw_after[0].isspace()
        and raw_before[-1].isascii()
        and raw_before[-1].isalnum()
        and raw_after[0].isascii()
        and raw_after[0].isalnum()
    ):
        return 800.0
    if before and after:
        if before[-1].isdigit() and _is_cjk_char(after[0]):
            return 260.0
        if _is_cjk_char(before[-1]) and after[0].isdigit():
            return 260.0
        # Sentence punctuation inside a closing quote still ends a sentence.
        if (
            len(before) >= 2
            and before[-1] in _LINE_START_FORBIDDEN
            and before[-2] in _SENTENCE_END
        ):
            return 0.0
    return 100.0


def _atom_flow_text(atom: object) -> str:
    return "".join(glyph.text for glyph in _glyph_atoms_in(atom))


def _atom_is_blank(atom: object) -> bool:
    return (
        isinstance(atom, _GlyphAtom)
        and atom.text.isspace()
        and len(atom.text) == 1
    )


def _flow_boundary_breakable(
    prev_atom: object,
    prev_text: str,
    next_atom: object,
    next_text: str,
    *,
    horizontal: bool,
) -> bool:
    if _prevent_break(prev_atom, next_atom):
        return False
    # Trailing whitespace is excluded from line width; break after it.
    if horizontal and _atom_is_blank(next_atom):
        return False
    stripped_next = next_text.lstrip()
    if stripped_next and stripped_next[0] in _LINE_START_FORBIDDEN:
        return False
    stripped_prev = prev_text.rstrip()
    if stripped_prev and stripped_prev[-1] in _LINE_END_FORBIDDEN:
        return False
    return True


def _build_flow_units(
    logical: Sequence[tuple[_Paragraph, tuple[object, ...]]],
    advances: Sequence[Sequence[float]],
    *,
    horizontal: bool,
) -> tuple[list[_FlowUnit], list[_FlowEntry]]:
    units: list[_FlowUnit] = []
    entries: list[_FlowEntry] = []
    for (para, atoms), widths in zip(logical, advances):
        if not atoms:
            units.append(
                _FlowUnit(len(units) + 1, 0.0, 0.0, True, True, 0.0)
            )
            entries.append(_FlowEntry(para, None))
            continue
        texts = [_atom_flow_text(atom) for atom in atoms]
        full = "".join(texts)
        position = 0
        last_index = len(atoms) - 1
        for index, atom in enumerate(atoms):
            text = texts[index]
            position_end = position + len(text)
            advance = float(widths[index])
            trailing = (
                advance if horizontal and _atom_is_blank(atom) else 0.0
            )
            if index == last_index:
                breakable = True
                mandatory = True
                penalty = 0.0
            else:
                breakable = _flow_boundary_breakable(
                    atom,
                    text,
                    atoms[index + 1],
                    texts[index + 1],
                    horizontal=horizontal,
                )
                mandatory = False
                penalty = (
                    _flow_break_penalty(
                        full[max(0, position_end - 64):position_end],
                        full[position_end:position_end + 64],
                    )
                    if breakable
                    else 0.0
                )
            units.append(
                _FlowUnit(
                    len(units) + 1,
                    advance,
                    trailing,
                    breakable,
                    mandatory,
                    penalty,
                )
            )
            entries.append(_FlowEntry(para, atom))
            position = position_end
    return units, entries


def _balanced_flow_breaks(
    units: Sequence[_FlowUnit], widths: Sequence[float]
) -> _FlowBreaks | None:
    """Choose legal breaks that fill every planned line, preserving paragraphs."""
    size, count = len(units), len(widths)
    if not count <= size <= 1024 or min(widths, default=0.0) < 1.0:
        return None
    required = sum(unit.advance - unit.trailing for unit in units)
    if required > sum(widths) + 0.1 * count:
        return None
    infinity = float("inf")
    costs = [infinity] * (size + 1)
    costs[0] = 0.0
    previous = [[-1] * (size + 1) for _ in range(count)]
    prefix = [0.0]
    for unit in units:
        prefix.append(prefix[-1] + unit.advance)
    mandatory = [
        index for index, unit in enumerate(units, 1) if unit.mandatory
    ]
    widest_gap = max((unit.trailing for unit in units), default=0.0)
    remaining = sum(widths)
    for row, width in enumerate(widths):
        width = float(width)
        following = [infinity] * (size + 1)
        remaining -= width
        rows_left = count - row - 1
        threshold = (
            prefix[-1]
            - remaining
            - rows_left * (widest_gap + 0.1)
            - 1e-7
        )
        earliest = bisect_left(prefix, threshold)
        for start in range(size):
            base_cost = costs[start]
            if base_cost == infinity:
                continue
            next_break = bisect_right(mandatory, start)
            last = size - rows_left
            if next_break < len(mandatory):
                last = min(last, mandatory[next_break])
            if last < start + 1:
                continue
            begin = max(start + 1, earliest)
            for end in range(begin, last + 1):
                unit = units[end - 1]
                visible = prefix[end] - prefix[start] - unit.trailing
                if visible > width + 0.1:
                    break
                if not unit.breakable:
                    continue
                slack = (width - visible) / width
                cost = (
                    base_cost
                    + slack * slack * 1000.0
                    + unit.penalty
                )
                if end - start == 1 and size > 1 and count > 1:
                    cost += 250.0
                if cost < following[end]:
                    following[end] = cost
                    previous[row][end] = start
        costs = following
    if not math.isfinite(costs[size]):
        return None
    ends: list[int] = []
    used: list[float] = []
    end = size
    for row in range(count - 1, -1, -1):
        ends.append(units[end - 1].end)
        start = int(previous[row][end])
        if start < 0:
            return None
        used.append(prefix[end] - prefix[start] - units[end - 1].trailing)
        end = start
    if end != 0:
        return None
    return _FlowBreaks(
        ends[::-1], used[::-1], float(costs[size]) / 1000.0
    )


def _flow_anchor(
    slots: Sequence[tuple[float, float]],
    axis: float,
    used: Sequence[float],
    vertical: bool,
    alignment: int,
) -> tuple[float, bool]:
    """Return the common inline anchor and whether the block exceeds its slots."""
    del vertical
    if alignment == 1 or not used or not slots:
        return axis, False
    half = max(used, default=0.0) / 2.0
    if alignment == 0:
        low = slots[0][0]
        high = min(
            high_value - length
            for (_low_value, high_value), length in zip(slots, used)
        )
        # Top/Left aligns every row/column to a common start edge while the
        # longest one stays centered on the contour axis; shorter ones must
        # still end inside their own band.
        target = axis - half
    else:
        low = max(
            low_value + length
            for (low_value, _high_value), length in zip(slots, used)
        )
        high = slots[0][1]
        target = axis + half
    if low > high + 0.1:
        return target, True
    return max(low, min(target, high)), False


def _rows_from_breaks(
    entries: Sequence[_FlowEntry], ends: Sequence[int]
) -> list[tuple[_Paragraph, tuple[object, ...]]]:
    rows: list[tuple[_Paragraph, tuple[object, ...]]] = []
    start = 0
    for end in ends:
        stop = max(start, min(len(entries), int(end)))
        if start >= stop:
            return []
        para = entries[start].para
        atoms = tuple(
            entry.atom
            for entry in entries[start:stop]
            if entry.atom is not None
        )
        rows.append((para, atoms))
        start = stop
    return rows


def _balanced_rows(
    logical: Sequence[tuple[_Paragraph, tuple[object, ...]]],
    advances: Sequence[Sequence[float]],
    capacity: float,
    *,
    horizontal: bool,
) -> list[tuple[_Paragraph, tuple[object, ...]]] | None:
    """Balance one logical-line sequence with equal inline capacity."""
    capacity = max(1.0, float(capacity))
    units, entries = _build_flow_units(
        logical, advances, horizontal=horizontal
    )
    if not units or len(units) > 1024:
        return None
    required = sum(unit.advance - unit.trailing for unit in units)
    mandatory_count = sum(1 for unit in units if unit.mandatory)
    count = max(
        1,
        mandatory_count,
        int(math.ceil(max(0.0, required) / capacity)),
    )
    limit = len(units)
    if count > limit:
        count = limit
    attempts = 0
    while count <= limit and attempts < 128:
        breaks = _balanced_flow_breaks(units, [capacity] * count)
        if breaks is not None:
            rows = _rows_from_breaks(entries, breaks.ends)
            if rows:
                return rows
        count += 1
        attempts += 1
    return None


def _greedy_rows(
    logical: Sequence[tuple[_Paragraph, tuple[object, ...]]],
    advances: Sequence[Sequence[float]],
    capacity: float,
    *,
    horizontal: bool,
) -> list[tuple[_Paragraph, tuple[object, ...]]]:
    """Overflow fallback only: keeps every glyph when no balanced plan fits."""
    capacity = max(1.0, float(capacity))
    rows: list[tuple[_Paragraph, tuple[object, ...]]] = []
    for (para, atoms), widths in zip(logical, advances):
        if not atoms:
            rows.append((para, ()))
            continue
        current: list[object] = []
        current_width = 0.0
        for atom, advance in zip(atoms, widths):
            advance = float(advance)
            is_space = horizontal and _atom_is_blank(atom)
            if (
                current
                and current_width + advance > capacity + 1e-4
                and not _prevent_break(current[-1], atom)
            ):
                rows.append((para, tuple(current)))
                current = []
                current_width = 0.0
                if is_space:
                    continue
            current.append(atom)
            current_width += advance
        if current:
            rows.append((para, tuple(current)))
    return rows


def _rank_flow_plans(
    units: Sequence[_FlowUnit],
    *,
    bands_fn,
    maximum: int,
    inline_extent: float,
    extent: float,
    inset: float,
    center_inline: float,
    alignment: int,
    vertical: bool,
    step: float,
    remaining: float,
    required: float,
    total: float,
    use_offsets: bool = False,
) -> list[_FlowPlan]:
    plans: list[_FlowPlan] = []
    mandatory = [unit.penalty for unit in units if unit.mandatory]
    mandatory_count = len(mandatory)
    optional = min(
        (unit.penalty for unit in units if not unit.mandatory),
        default=0.0,
    )
    best = float("inf")
    first = max(1, mandatory_count)
    last = min(maximum, len(units))
    if last < first:
        return plans
    for count in range(first, last + 1):
        break_cost = (
            sum(mandatory) + (count - mandatory_count) * optional
        ) / 1000.0
        if break_cost >= best:
            break
        if (inline_extent - 2.0 * inset + 0.1) * count < required:
            continue
        slots, axis = bands_fn(count, 0.0)
        offsets = [0.0]
        if use_offsets and alignment != 1 and remaining > 0.5:
            lengths = [high - low for low, high in slots]
            tight = (
                sum(lengths) < required
                and max(lengths, default=0.0) - min(lengths, default=0.0)
                > 0.5
            )
            drift = abs(axis - center_inline)
            room = (remaining - (count - 1) * step) / 2.0
            if room > 0.5 and (tight or drift > extent / 4.0):
                offsets.extend(
                    sign * room * part / 4.0
                    for part in range(1, 5)
                    for sign in (-1.0, 1.0)
                )
        for offset in offsets:
            if offset:
                slots, axis = bands_fn(count, offset)
            widths = [
                max(0.0, high - low) for low, high in slots
            ]
            if len(widths) != count:
                continue
            capacity = sum(widths)
            if (
                capacity + 0.1 * count < required
                or min(widths, default=0.0) < 1.0
            ):
                continue
            shift_cost = (
                0.25 * (offset / max(1.0, extent)) ** 2 if offset else 0.0
            )
            squared = sum(width * width for width in widths)
            slack_cost = (
                max(0.0, capacity - total) ** 2 / squared
                if squared > 0.0
                else 0.0
            )
            if break_cost + slack_cost + shift_cost >= best:
                continue
            breaks = _balanced_flow_breaks(units, widths)
            if breaks is None:
                continue
            longest = max(breaks.used, default=0.0)
            shortest = min(breaks.used, default=0.0)
            spread = (
                (longest - shortest) / max(longest, 1.0)
                if breaks.used
                else 0.0
            )
            anchor, anchor_overflow = _flow_anchor(
                slots, axis, breaks.used, vertical, alignment
            )
            midpoint = anchor + (1 - int(alignment)) * longest / 2.0
            cost = (
                breaks.cost
                + spread * spread
                + shift_cost
                + 0.5
                * ((midpoint - center_inline) / max(1.0, extent)) ** 2
            )
            plans.append(
                _FlowPlan(
                    list(slots),
                    axis,
                    breaks.ends,
                    breaks.used,
                    anchor,
                    anchor_overflow,
                    cost,
                )
            )
            if not anchor_overflow and cost < best:
                best = cost
    return sorted(
        plans, key=lambda plan: (plan.anchor_overflow, plan.cost)
    )


def _layout_horizontal(
    paragraphs: Sequence[_Paragraph],
    blk,
    rect: QRectF,
    base_style: _RunStyle,
    scale: float,
    flow_profile=None,
    rules: TypographyRules | None = None,
) -> _LayoutPlan:
    rules = rules if rules is not None else read_typography_rules()
    paragraphs = _offset_paragraphs(paragraphs)
    max_width = max(1.0, float(rect.width()))
    logical: list[tuple[_Paragraph, tuple[object, ...]]] = []
    empty_para: _Paragraph | None = None
    substitute_corner_brackets = rules.horizontal_halfwidth_corner_brackets
    for para, runs in _line_specs(paragraphs):
        empty_para = para
        if substitute_corner_brackets:
            # Legacy substitutes 「」→｢｣ into the horizontal document text;
            # map at atom-build time so measurement and drawing share glyphs.
            runs = tuple(
                _Run(
                    map_horizontal_halfwidth_corner_brackets(run.text),
                    run.style,
                    run.offset,
                )
                for run in runs
            )
        logical.append(
            (para, tuple(_merge_ligature_atoms(_atoms_from_runs(runs), scale)))
        )
    if not logical:
        logical = [(_Paragraph(runs=()), tuple())]

    advances = [
        [_atom_horizontal_width(atom, scale) for atom in atoms]
        for _para, atoms in logical
    ]
    flow_overflow = False
    flow_shape_top: float | None = None
    flow_shape_bottom: float | None = None
    wrapped: list[
        tuple[_Paragraph, tuple[object, ...], tuple[float, float] | None]
    ] = []
    if flow_profile is not None:
        bounds = _flow_bounds(flow_profile)
        max_style = base_style
        for _para, atoms in logical:
            for atom in atoms:
                for style in _atom_styles(atom):
                    if style.size > max_style.size:
                        max_style = style
        estimate_h = _font_info(max_style, scale).tight_height
        flow_styles = [
            style
            for _para, atoms in logical
            for atom in atoms
            for style in _atom_styles(atom)
        ]
        extent = _flow_extent_for_styles(
            flow_styles, False, scale, estimate_h
        )
        inset = flow_inset(extent, rules=rules)
        flow_shape_top = rect.top() + bounds.top() * rect.height() + inset
        flow_shape_bottom = (
            rect.top() + bounds.bottom() * rect.height() - inset
        )
        shape_center = rect.top() + bounds.center().y() * rect.height()
        step_est = max(
            1.0,
            extent
            * max(1.0, float(getattr(blk, "line_spacing", 1.2) or 1.2)),
        )
        alignment = _block_alignment(blk)
        center_inline = rect.left() + bounds.center().x() * rect.width()
        remaining = (
            bounds.height() * rect.height() - 2.0 * inset - extent
        )
        maximum = min(
            64,
            max(1, int(max(0.0, remaining) / step_est) + 1),
        )

        def bands(count: int, offset: float):
            origin = (
                shape_center
                - ((count - 1) * step_est + extent) / 2.0
                + offset
            )
            raw: list[tuple[float, float]] = []
            for index in range(count):
                start = origin + index * step_est
                low, high = flow_profile.band(
                    (start - rect.top()) / max(1.0, rect.height()),
                    (start + extent - rect.top()) / max(1.0, rect.height()),
                    vertical=False,
                )
                left = rect.left() + low * rect.width() + inset
                right = rect.left() + high * rect.width() - inset
                raw.append((left, right))
            if not raw:
                return [], center_inline
            common_left = max(left for left, _right in raw)
            common_right = min(right for _left, right in raw)
            axis = median((left + right) / 2.0 for left, right in raw)
            if common_left <= common_right:
                axis = min(max(axis, common_left), common_right)
            slots: list[tuple[float, float]] = []
            for left, right in raw:
                if alignment == 0:
                    begin = common_left
                    length = max(0.0, right - common_left)
                elif alignment == 2:
                    length = max(0.0, common_right - left)
                    begin = common_right - length
                else:
                    half = max(0.0, min(axis - left, right - axis))
                    begin = axis - half
                    length = half * 2.0
                slots.append((begin, begin + length))
            return slots, axis

        units, entries = _build_flow_units(
            logical, advances, horizontal=True
        )
        total = sum(unit.advance for unit in units)
        required = sum(unit.advance - unit.trailing for unit in units)
        plans = _rank_flow_plans(
            units,
            bands_fn=bands,
            maximum=maximum,
            inline_extent=rect.width(),
            extent=extent,
            inset=inset,
            center_inline=center_inline,
            alignment=alignment,
            vertical=False,
            step=step_est,
            remaining=remaining,
            required=required,
            total=total,
        )
        if plans:
            plan = plans[0]
            rows = _rows_from_breaks(entries, plan.ends)
            if rows:
                hint = (
                    (plan.axis, plan.axis)
                    if alignment == 1
                    else (plan.anchor, plan.anchor)
                )
                wrapped = [
                    (para, atoms, hint) for para, atoms in rows
                ]
                flow_overflow = plan.anchor_overflow
            else:
                plans = []
        if not plans:
            slot_left = (
                rect.left() + bounds.left() * rect.width() + inset
            )
            slot_right = (
                rect.left() + bounds.right() * rect.width() - inset
            )
            capacity = max(1.0, slot_right - slot_left)
            rows = _balanced_rows(
                logical, advances, capacity, horizontal=True
            )
            if rows is None:
                rows = _greedy_rows(
                    logical, advances, capacity, horizontal=True
                )
            if alignment == 1:
                anchor = (slot_left + slot_right) / 2.0
            elif alignment == 0:
                anchor = slot_left
            else:
                anchor = slot_right
            hint = (anchor, anchor)
            wrapped = [
                (para, atoms, hint) for para, atoms in rows
            ]
            flow_overflow = True
    else:
        rows = _balanced_rows(
            logical, advances, max_width, horizontal=True
        )
        if rows is None:
            rows = _greedy_rows(
                logical, advances, max_width, horizontal=True
            )
        wrapped = [(para, atoms, None) for para, atoms in rows]

    lines: list[_HLine] = []
    for para, atoms, hint in wrapped:
        widths = [_atom_horizontal_width(atom, scale) for atom in atoms]
        if atoms:
            ref_style = max(
                (atom_style for atom in atoms for atom_style in _atom_styles(atom)),
                key=lambda style: style.size,
            )
        else:
            ref_style = base_style
        ref_info = _font_info(ref_style, scale)
        if atoms:
            ink_h = max(
                (_font_info(style, scale).tight_height for atom in atoms for style in _atom_styles(atom)),
                default=ref_info.tight_height,
            )
        else:
            ink_h = ref_info.tight_height
        baseline_rel = max(1.0, -ref_info.tight_top)

        ruby_over = ruby_under = 0.0
        for atom in atoms:
            if isinstance(atom, _RubyAtom) and atom.ruby_text.strip():
                key = _ruby_font_key(atom.base_style, scale)
                rinfo = _font_bundle(*key)[2]
                gap = _font_info(atom.base_style, scale).height * RUBY_GAP_SCALE
                extent = rinfo.height + gap
                if atom.position == "over":
                    ruby_over = max(ruby_over, extent)
                else:
                    ruby_under = max(ruby_under, extent)
        em_over = em_under = 0.0
        for atom in atoms:
            for glyph in _glyph_atoms_in(atom):
                if glyph.text.isspace():
                    continue
                emph = _emphasis_info(glyph.style, scale)
                if emph is None:
                    continue
                _key, _glyph, _w, height = emph
                base_info = _font_info(glyph.style, scale)
                extent = height + base_info.height * EMPHASIS_GAP_SCALE
                if glyph.style.emphasis_position.split()[0] == "over":
                    em_over = max(em_over, extent)
                else:
                    em_under = max(em_under, extent)
        over = ruby_over + em_over
        under = ruby_under + em_under
        if para.line_height_px is not None:
            line_step = para.line_height_px * scale
        elif para.line_distance is not None:
            line_step = ink_h + para.line_distance * scale
        elif para.line_spacing is not None:
            line_step = ink_h * para.line_spacing
        else:
            line_step = ink_h * max(0.1, float(getattr(blk, "line_spacing", 1.2) or 1.2))
        line_w = sum(widths)
        for atom, width in zip(reversed(atoms), reversed(widths)):
            if not _atom_is_blank(atom):
                break
            line_w -= width
        lines.append(
            _HLine(
                atoms=atoms,
                para=para,
                widths=widths,
                line_w=max(0.0, line_w),
                ink_h=ink_h,
                baseline_rel=baseline_rel,
                ruby_over=ruby_over,
                ruby_under=ruby_under,
                em_over=em_over,
                em_under=em_under,
                over=over,
                under=under,
                line_step=max(1.0, line_step),
                flow_left=hint[0] if hint is not None else None,
                flow_right=hint[1] if hint is not None else None,
            )
        )

    base_tops: list[float] = []
    for index, line in enumerate(lines):
        if index == 0:
            top = line.over
        else:
            prev = lines[index - 1]
            top = base_tops[-1] + max(
                prev.line_step,
                prev.ink_h + prev.under + line.over,
            )
        base_tops.append(top)
    total_h = 0.0
    if lines:
        total_h = base_tops[-1] + lines[-1].ink_h + lines[-1].under
    content_w = max((line.line_w for line in lines), default=0.0)
    if flow_profile is not None:
        shape_center_y = (
            rect.top() + _flow_bounds(flow_profile).center().y() * rect.height()
        )
        y_shift = shape_center_y - total_h / 2.0
        if flow_shape_top is not None and flow_shape_bottom is not None:
            available_h = max(1.0, flow_shape_bottom - flow_shape_top)
            if (
                total_h > available_h + 0.75
                or y_shift < flow_shape_top - 0.5
                or y_shift + total_h > flow_shape_bottom + 0.5
            ):
                flow_overflow = True
    else:
        y_shift = rect.top() + (rect.height() - total_h) / 2.0
    alignment = _block_alignment(blk)

    plan = _LayoutPlan(
        width=content_w,
        height=total_h,
        backgrounds=[],
        glyphs=[],
        decorations=[],
        flow_overflow=flow_overflow,
    )
    for index, line in enumerate(lines):
        base_top = base_tops[index] + y_shift
        baseline = base_top + line.baseline_rel
        if line.flow_left is not None and line.flow_right is not None:
            if alignment == 0:
                line_x = line.flow_left
            elif alignment == 1:
                line_x = (
                    line.flow_left + line.flow_right - line.line_w
                ) / 2.0
            else:
                line_x = line.flow_right - line.line_w
        elif alignment == 0:
            line_x = rect.left()
        elif alignment == 1:
            line_x = rect.center().x() - line.line_w / 2.0
        else:
            line_x = rect.right() - line.line_w
        band = _EditBand(
            vertical=False,
            x=line_x,
            y=base_top,
            width=max(float(line.line_w), 0.0),
            height=max(float(line.ink_h), 1.0),
        )
        cursor_x = line_x
        for atom, atom_w in zip(line.atoms, line.widths):
            if isinstance(atom, _GlyphAtom):
                _emit_horizontal_glyph(
                    plan,
                    atom,
                    scale,
                    cursor_x,
                    atom_w,
                    base_top,
                    baseline,
                    line,
                    band,
                )
                cursor_x += atom_w
            elif isinstance(atom, _RubyAtom):
                _emit_horizontal_ruby(
                    plan,
                    atom,
                    scale,
                    cursor_x,
                    atom_w,
                    base_top,
                    baseline,
                    line,
                    band,
                )
                cursor_x += atom_w
            elif isinstance(atom, _CombineAtom):
                for base_atom in atom.atoms:
                    width = _style_advance(base_atom.text, base_atom.style, scale)
                    _emit_horizontal_glyph(
                        plan,
                        base_atom,
                        scale,
                        cursor_x,
                        width,
                        base_top,
                        baseline,
                        line,
                        band,
                    )
                    cursor_x += width
        plan.edit_bands.append(band)
    _resolve_edit_band_offsets(
        plan.edit_bands, _utf16_len(_paragraphs_plain_text(paragraphs))
    )
    return plan


def _atom_styles(atom: object) -> Iterable[_RunStyle]:
    if isinstance(atom, _GlyphAtom):
        yield atom.style
    elif isinstance(atom, _RubyAtom):
        for base in atom.base:
            yield base.style
    elif isinstance(atom, _CombineAtom):
        for base in atom.atoms:
            yield base.style


def _emit_horizontal_glyph(
    plan: _LayoutPlan,
    atom: _GlyphAtom,
    scale: float,
    x: float,
    width: float,
    base_top: float,
    baseline: float,
    line: _HLine,
    band: _EditBand | None = None,
) -> None:
    style = atom.style
    if band is not None and atom.offset >= 0:
        band.cells.append(
            _EditCell(
                atom.offset,
                atom.offset + _utf16_len(atom.text),
                x,
                base_top,
                max(float(width), 0.0),
                max(float(line.ink_h), 1.0),
            )
        )
    key = _font_key(style, scale)
    info = _font_info(style, scale)
    shift = style.baseline_shift * style.size * scale
    if style.bg_color is not None:
        plan.backgrounds.append(
            _RectDraw(x, base_top, max(width, 1.0), line.ink_h, style.bg_color)
        )
    if atom.text and not atom.text.isspace():
        plan.glyphs.append(
            _GlyphDraw(
                text=atom.text,
                font_key=key,
                x=x,
                y=baseline + shift,
                color=style.color,
                anchor="baseline",
                stroke_width=style.stroke_width,
                stroke_color=style.stroke_color,
                shadows=_scaled_shadows(style, scale),
            )
        )
    _append_horizontal_decorations(
        plan, style, info, scale, x, width, baseline, shift
    )
    emph = _emphasis_info(style, scale)
    if emph is not None and atom.text and not atom.text.isspace():
        mark_key, glyph, _mark_w, mark_h = emph
        gap = info.height * EMPHASIS_GAP_SCALE
        center_x = x + width / 2.0
        if style.emphasis_position.split()[0] == "over":
            center_y = base_top - line.ruby_over - gap - mark_h / 2.0
        else:
            center_y = base_top + line.ink_h + line.ruby_under + gap + mark_h / 2.0
        plan.glyphs.append(
            _GlyphDraw(
                text=glyph,
                font_key=mark_key,
                x=center_x,
                y=center_y,
                color=style.color,
                anchor="center",
                stroke_width=style.stroke_width,
                stroke_color=style.stroke_color,
            )
        )


def _emit_horizontal_ruby(
    plan: _LayoutPlan,
    atom: _RubyAtom,
    scale: float,
    x: float,
    width: float,
    base_top: float,
    baseline: float,
    line: _HLine,
    band: _EditBand | None = None,
) -> None:
    base_width = sum(_style_advance(base.text, base.style, scale) for base in atom.base)
    base_start = x + (width - base_width) / 2.0
    cursor = base_start
    for base_atom in atom.base:
        base_w = _style_advance(base_atom.text, base_atom.style, scale)
        _emit_horizontal_glyph(
            plan,
            base_atom,
            scale,
            cursor,
            base_w,
            base_top,
            baseline,
            line,
            band,
        )
        cursor += base_w
    reading = atom.ruby_text.strip()
    if not reading:
        return
    base_style = atom.base_style
    ruby_key = _ruby_font_key(base_style, scale)
    rinfo = _font_bundle(*ruby_key)[2]
    ruby_w = _key_advance(reading, ruby_key)
    gap = _font_info(base_style, scale).height * RUBY_GAP_SCALE
    if atom.position == "over":
        ruby_top = base_top - gap - rinfo.height
    else:
        ruby_top = base_top + line.ink_h + gap
    ruby_baseline = ruby_top + rinfo.ascent
    ruby_x = x + (width - ruby_w) / 2.0
    plan.glyphs.append(
        _GlyphDraw(
            text=reading,
            font_key=ruby_key,
            x=ruby_x,
            y=ruby_baseline,
            color=base_style.color,
            anchor="baseline",
            stroke_width=base_style.stroke_width,
            stroke_color=base_style.stroke_color,
        )
    )


# ── Vertical layout ────────────────────────────────────────────────────────


@dataclass
class _VColumn:
    atoms: tuple[object, ...]
    para: _Paragraph
    heights: list[float]
    content_w: float
    content_h: float
    slot_w: float
    base_w: float
    right_margin: float
    left_margin: float
    ruby_right: float
    ruby_left: float
    flow_top: float | None = None
    flow_bottom: float | None = None
    standard_roman: bool = True
    first_col_for_para: bool = False


def _layout_vertical(
    paragraphs: Sequence[_Paragraph],
    blk,
    rect: QRectF,
    base_style: _RunStyle,
    scale: float,
    flow_profile=None,
    rules: TypographyRules | None = None,
) -> _LayoutPlan:
    rules = rules if rules is not None else read_typography_rules()
    paragraphs = _offset_paragraphs(paragraphs)
    max_height = max(1.0, float(rect.height()))
    standard_roman = _block_standard_roman(blk)
    logical: list[tuple[_Paragraph, tuple[object, ...]]] = []
    for para, runs in _line_specs(paragraphs):
        atoms = tuple(_group_combine_atoms(_atoms_from_runs(runs)))
        logical.append((para, atoms))
    if not logical:
        logical = [(_Paragraph(runs=()), tuple())]

    base_w = 1.0
    for _para, atoms in logical:
        for atom in atoms:
            for style in _atom_styles(atom):
                base_w = max(base_w, _font_info(style, scale).glyph_width)
    if base_w <= 1.0:
        base_w = max(1.0, _font_info(base_style, scale).glyph_width)
    default_spacing = max(
        0.1, float(getattr(blk, "line_spacing", 1.2) or 1.2)
    )
    advances = [
        [
            _atom_vertical_height(
                atom,
                scale,
                rules,
                standard_roman=standard_roman,
            )
            for atom in atoms
        ]
        for _para, atoms in logical
    ]
    flow_overflow = False
    wrapped: list[
        tuple[_Paragraph, tuple[object, ...], tuple[float, float] | None]
    ] = []
    if flow_profile is not None:
        flow_styles = [
            style
            for _para, atoms in logical
            for atom in atoms
            for style in _atom_styles(atom)
        ]
        extent = _flow_extent_for_styles(
            flow_styles, True, scale, base_w
        )
        inset = flow_inset(extent, rules=rules)
        bounds = _flow_bounds(flow_profile)
        shape_center_x = rect.left() + bounds.center().x() * rect.width()
        step_est = max(
            1.0, extent * max(1.0, default_spacing)
        )
        vertical_alignment = _block_vertical_alignment(blk)
        center_inline = rect.top() + bounds.center().y() * rect.height()
        remaining = (
            bounds.width() * rect.width() - 2.0 * inset - extent
        )
        maximum = min(
            64,
            max(1, int(max(0.0, remaining) / step_est) + 1),
        )

        def bands(count: int, offset: float):
            origin = (
                shape_center_x
                - ((count - 1) * step_est + extent) / 2.0
                + offset
            )
            raw: list[tuple[float, float]] = []
            for index in range(count):
                start = origin + index * step_est
                low, high = flow_profile.band(
                    (start - rect.left()) / max(1.0, rect.width()),
                    (start + extent - rect.left()) / max(1.0, rect.width()),
                    vertical=True,
                )
                top = rect.top() + low * rect.height() + inset
                bottom = rect.top() + high * rect.height() - inset
                raw.append((top, bottom))
            if not raw:
                return [], center_inline
            common_top = max(top for top, _bottom in raw)
            common_bottom = min(bottom for _top, bottom in raw)
            axis = median((top + bottom) / 2.0 for top, bottom in raw)
            if common_top <= common_bottom:
                axis = min(max(axis, common_top), common_bottom)
            slots: list[tuple[float, float]] = []
            for top, bottom in raw:
                if vertical_alignment == 0:
                    begin = common_top
                    length = max(0.0, bottom - common_top)
                elif vertical_alignment == 2:
                    length = max(0.0, common_bottom - top)
                    begin = common_bottom - length
                else:
                    half = max(0.0, min(axis - top, bottom - axis))
                    begin = axis - half
                    length = half * 2.0
                slots.append((begin, begin + length))
            slots.reverse()
            return slots, axis

        units, entries = _build_flow_units(
            logical, advances, horizontal=False
        )
        total = sum(unit.advance for unit in units)
        required = sum(unit.advance - unit.trailing for unit in units)
        plans = _rank_flow_plans(
            units,
            bands_fn=bands,
            maximum=maximum,
            inline_extent=rect.height(),
            extent=extent,
            inset=inset,
            center_inline=center_inline,
            alignment=vertical_alignment,
            vertical=True,
            step=step_est,
            remaining=remaining,
            required=required,
            total=total,
            use_offsets=True,
        )
        if plans:
            plan = plans[0]
            rows = _rows_from_breaks(entries, plan.ends)
            if rows:
                hint = (plan.anchor, plan.anchor)
                wrapped = [
                    (para, atoms, hint) for para, atoms in rows
                ]
                flow_overflow = plan.anchor_overflow
            else:
                plans = []
        if not plans:
            slot_top = rect.top() + bounds.top() * rect.height() + inset
            slot_bottom = (
                rect.top() + bounds.bottom() * rect.height() - inset
            )
            capacity = max(1.0, slot_bottom - slot_top)
            rows = _balanced_rows(
                logical, advances, capacity, horizontal=False
            )
            if rows is None:
                rows = _greedy_rows(
                    logical, advances, capacity, horizontal=False
                )
            if vertical_alignment == 0:
                anchor = slot_top
            elif vertical_alignment == 2:
                anchor = slot_bottom
            else:
                anchor = (slot_top + slot_bottom) / 2.0
            hint = (anchor, anchor)
            wrapped = [
                (para, atoms, hint) for para, atoms in rows
            ]
            flow_overflow = True
    else:
        rows = _balanced_rows(
            logical, advances, max_height, horizontal=False
        )
        if rows is None:
            rows = _greedy_rows(
                logical, advances, max_height, horizontal=False
            )
        wrapped = [(para, atoms, None) for para, atoms in rows]

    columns: list[_VColumn] = []
    seen_paragraphs: set[int] = set()
    for para, atoms, hint in wrapped:
        para_id = id(para)
        first_col_for_para = para_id not in seen_paragraphs
        seen_paragraphs.add(para_id)
        heights = [
            _atom_vertical_height(
                atom,
                scale,
                rules,
                standard_roman=standard_roman,
            )
            for atom in atoms
        ]
        content_h = sum(heights)
        ruby_right = ruby_left = 0.0
        em_right = em_left = 0.0
        for atom in atoms:
            if isinstance(atom, _RubyAtom) and atom.ruby_text.strip():
                key = _ruby_font_key(atom.base_style, scale)
                cross = _ruby_vertical_cross(atom.ruby_text.strip(), key)
                gap = _font_info(atom.base_style, scale).height * RUBY_GAP_SCALE
                extent = cross + gap
                if atom.position == "over":
                    ruby_right = max(ruby_right, extent)
                else:
                    ruby_left = max(ruby_left, extent)
            for glyph in _glyph_atoms_in(atom):
                if glyph.text.isspace():
                    continue
                emph = _emphasis_info(glyph.style, scale)
                if emph is None:
                    continue
                _key, _glyph, mark_w, _mark_h = emph
                gap = _font_info(glyph.style, scale).height * EMPHASIS_GAP_SCALE
                extent = mark_w + gap
                if glyph.style.emphasis_position.split()[1] == "right":
                    em_right = max(em_right, extent)
                else:
                    em_left = max(em_left, extent)
        right_margin = ruby_right + em_right
        left_margin = ruby_left + em_left
        content_w = base_w + right_margin + left_margin
        if para.line_height_px is not None:
            slot_w = max(content_w, para.line_height_px * scale)
        elif para.line_distance is not None:
            slot_w = content_w + para.line_distance * scale
        else:
            spacing = (
                para.line_spacing
                if para.line_spacing is not None
                else default_spacing
            )
            slot_w = max(content_w, content_w * max(0.1, spacing))
        columns.append(
            _VColumn(
                atoms=atoms,
                para=para,
                heights=heights,
                content_w=content_w,
                content_h=content_h,
                slot_w=slot_w,
                base_w=base_w,
                right_margin=right_margin,
                left_margin=left_margin,
                ruby_right=ruby_right,
                ruby_left=ruby_left,
                flow_top=hint[0] if hint is not None else None,
                flow_bottom=hint[1] if hint is not None else None,
                standard_roman=standard_roman,
                first_col_for_para=first_col_for_para,
            )
        )

    total_w = sum(column.slot_w for column in columns)
    content_h_max = max((column.content_h for column in columns), default=0.0)
    alignment = _block_alignment(blk)
    if flow_profile is not None:
        bounds = _flow_bounds(flow_profile)
        profile_left = rect.left() + bounds.left() * rect.width()
        profile_right = rect.left() + bounds.right() * rect.width()
        total_left = (profile_left + profile_right - total_w) / 2.0
        if total_left < profile_left - 0.5 or total_left + total_w > profile_right + 0.5:
            flow_overflow = True
    elif alignment == 0:
        total_left = rect.left()
    elif alignment == 1:
        total_left = rect.center().x() - total_w / 2.0
    else:
        total_left = rect.right() - total_w
    cursor_right = total_left + total_w
    plan = _LayoutPlan(
        width=total_w,
        height=content_h_max,
        backgrounds=[],
        glyphs=[],
        decorations=[],
        flow_overflow=flow_overflow,
    )
    vertical_alignment = _block_vertical_alignment(blk)
    for column in columns:
        slot_left = cursor_right - column.slot_w
        content_left = cursor_right - column.content_w
        base_left = content_left + column.left_margin
        base_right = base_left + column.base_w
        base_center_x = (base_left + base_right) / 2.0
        if column.flow_top is not None and column.flow_bottom is not None:
            # Flow hints carry the common inline anchor chosen with the slots.
            anchor = column.flow_top
            if vertical_alignment == 0:
                cursor_y = anchor
            elif vertical_alignment == 2:
                cursor_y = anchor - column.content_h
            else:
                cursor_y = anchor - column.content_h / 2.0
        elif vertical_alignment == 0:
            cursor_y = rect.top()
        elif vertical_alignment == 2:
            cursor_y = rect.bottom() - column.content_h
        else:
            cursor_y = rect.center().y() - column.content_h / 2.0
        band = _EditBand(
            vertical=True,
            x=slot_left,
            y=cursor_y,
            width=max(float(column.slot_w), 0.0),
            height=max(float(column.content_h), 0.0),
        )
        for atom_index, (atom, atom_h) in enumerate(
            zip(column.atoms, column.heights)
        ):
            first_in_paragraph = column.first_col_for_para and atom_index == 0
            if isinstance(atom, _GlyphAtom):
                cell_top = cursor_y
                cell_center_y = cell_top + atom_h / 2.0
                _emit_vertical_glyph(
                    plan,
                    atom,
                    scale,
                    base_center_x,
                    cell_center_y,
                    base_left,
                    base_right,
                    atom_h,
                    column,
                    rules,
                    first_in_paragraph=first_in_paragraph,
                    band=band,
                )
                cursor_y += atom_h
            elif isinstance(atom, _CombineAtom):
                cell_top = cursor_y
                cell_center_y = cell_top + atom_h / 2.0
                _emit_vertical_combine(
                    plan,
                    atom,
                    scale,
                    base_center_x,
                    cell_center_y,
                    base_left,
                    base_right,
                    atom_h,
                    column,
                    band=band,
                )
                cursor_y += atom_h
            elif isinstance(atom, _RubyAtom):
                unit_top = cursor_y
                unit_h = atom_h
                base_h = sum(
                    _atom_vertical_height(
                        base,
                        scale,
                        rules,
                        standard_roman=column.standard_roman,
                        compact_allowed=False,
                    )
                    for base in atom.base
                )
                base_y = unit_top + (unit_h - base_h) / 2.0
                for base_index, base_atom in enumerate(atom.base):
                    base_cell_h = _atom_vertical_height(
                        base_atom,
                        scale,
                        rules,
                        standard_roman=column.standard_roman,
                        compact_allowed=False,
                    )
                    _emit_vertical_glyph(
                        plan,
                        base_atom,
                        scale,
                        base_center_x,
                        base_y + base_cell_h / 2.0,
                        base_left,
                        base_right,
                        base_cell_h,
                        column,
                        rules,
                        first_in_paragraph=(
                            first_in_paragraph and base_index == 0
                        ),
                        compact_allowed=False,
                        band=band,
                    )
                    base_y += base_cell_h
                _emit_vertical_ruby(
                    plan,
                    atom,
                    scale,
                    unit_top,
                    unit_h,
                    base_left,
                    base_right,
                )
                cursor_y += unit_h
        plan.edit_bands.append(band)
        cursor_right = slot_left
    _resolve_edit_band_offsets(
        plan.edit_bands, _utf16_len(_paragraphs_plain_text(paragraphs))
    )
    return plan


def _emit_vertical_decoration(
    plan: _LayoutPlan,
    style: _RunStyle,
    info: _FontInfo,
    scale: float,
    base_left: float,
    base_right: float,
    cell_top: float,
    cell_h: float,
) -> None:
    thickness, color, decoration_style = _decoration_parts(style, info, scale)
    if thickness <= 0.0 or not (style.underline or style.strikeout or style.overline):
        return
    line_height = max(cell_h, 1.0)
    if style.underline:
        x = base_right - thickness
        plan.decorations.append(
            _RectDraw(
                x, cell_top, thickness, line_height, color, decoration_style
            )
        )
    if style.strikeout:
        x = (base_left + base_right) / 2.0 - thickness / 2.0
        plan.decorations.append(
            _RectDraw(
                x, cell_top, thickness, line_height, color, decoration_style
            )
        )
    if style.overline:
        x = base_left
        plan.decorations.append(
            _RectDraw(
                x, cell_top, thickness, line_height, color, decoration_style
            )
        )


def _emit_vertical_emphasis(
    plan: _LayoutPlan,
    style: _RunStyle,
    scale: float,
    center_y: float,
    base_left: float,
    base_right: float,
    column: _VColumn,
) -> None:
    emph = _emphasis_info(style, scale)
    if emph is None:
        return
    mark_key, glyph, mark_w, _mark_h = emph
    gap = _font_info(style, scale).height * EMPHASIS_GAP_SCALE
    side = style.emphasis_position.split()[1]
    if side == "right":
        center_x = base_right + column.ruby_right + gap + mark_w / 2.0
    else:
        center_x = base_left - column.ruby_left - gap - mark_w / 2.0
    plan.glyphs.append(
        _GlyphDraw(
            text=glyph,
            font_key=mark_key,
            x=center_x,
            y=center_y,
            color=style.color,
            anchor="center",
            stroke_width=style.stroke_width,
            stroke_color=style.stroke_color,
        )
    )


def _emit_vertical_glyph(
    plan: _LayoutPlan,
    atom: _GlyphAtom,
    scale: float,
    base_center_x: float,
    cell_center_y: float,
    base_left: float,
    base_right: float,
    cell_h: float,
    column: _VColumn,
    rules: TypographyRules,
    *,
    first_in_paragraph: bool = False,
    compact_allowed: bool = True,
    band: _EditBand | None = None,
) -> None:
    style = atom.style
    key = _font_key(style, scale)
    info = _font_info(style, scale)
    cell_top = cell_center_y - cell_h / 2.0
    metrics = _vertical_glyph_metrics(
        atom.text,
        style,
        scale,
        rules,
        standard_roman=column.standard_roman,
        compact_allowed=compact_allowed,
    )
    rotate = metrics.rotated
    if band is not None and atom.offset >= 0:
        band.cells.append(
            _EditCell(
                atom.offset,
                atom.offset + _utf16_len(atom.text),
                base_left,
                cell_top,
                max(float(base_right - base_left), 0.0),
                max(float(cell_h), 1.0),
                rotated=rotate,
            )
        )
    draw_x = base_center_x
    draw_y = cell_center_y
    if rotate:
        # Legacy updateDrawOffsets rotated branch:
        # * closing marks hug the column's left edge, opening marks the right;
        # * other rotated glyphs center across the column;
        # * along the column, closing/neutral ink sits at the cell top, while
        #   opening marks hug the following glyph (cell bottom) unless they
        #   start the block/column.
        if atom.text in PUNSET_ROTATE_ALIGNL:
            draw_x = base_left + metrics.ink_height / 2.0
        elif atom.text in PUNSET_ROTATE_ALIGNR:
            draw_x = base_right - metrics.ink_height / 2.0
        if metrics.compact_leading_trim > 0.0:
            top_offset = metrics.ink_left - metrics.compact_leading_trim
        elif atom.text in PUNSET_BRACKETL:
            top_offset = 0.0 if first_in_paragraph else metrics.ink_left
        else:
            top_offset = 0.0
        if (
            metrics.halfwidth_reduction > 0.0
            and atom.text in PUNSET_ROTATE_ALIGNR
        ):
            # Fork compatibility: a narrower half-width bracket cell pulls
            # the opening mark back up by the removed advance.
            top_offset -= metrics.halfwidth_reduction
        max_offset = max(cell_h - metrics.ink_width, 0.0)
        top_offset = max(0.0, min(top_offset, max_offset))
        draw_y = cell_top + top_offset + metrics.ink_width / 2.0
    elif (
        len(atom.text) == 1
        and atom.text in PUNSET_PAUSEORSTOP
        and atom.text in PUNSET_EDGE_ALIGN
        and rules.simplified_punctuation_position
    ):
        # Simplified edge alignment: ink right/top aligned with the cell,
        # matching legacy xoff = -act_rect.left() + base_width - width and
        # yoff = -act_rect.top() (no inset).
        draw_x = base_right - metrics.ink_width / 2.0
        draw_y = cell_top + metrics.ink_height / 2.0
    if style.bg_color is not None:
        plan.backgrounds.append(
            _RectDraw(base_left, cell_top, max(base_right - base_left, 1.0), cell_h, style.bg_color)
        )
    if atom.text and not atom.text.isspace():
        plan.glyphs.append(
            _GlyphDraw(
                text=atom.text,
                font_key=key,
                x=draw_x,
                y=draw_y,
                color=style.color,
                anchor="center",
                rotate90=rotate,
                stroke_width=style.stroke_width,
                stroke_color=style.stroke_color,
                shadows=_scaled_shadows(style, scale),
            )
        )
    _emit_vertical_decoration(
        plan, style, info, scale, base_left, base_right, cell_top, cell_h
    )
    if atom.text and not atom.text.isspace():
        _emit_vertical_emphasis(
            plan, style, scale, cell_center_y, base_left, base_right, column
        )


def _emit_vertical_combine(
    plan: _LayoutPlan,
    atom: _CombineAtom,
    scale: float,
    base_center_x: float,
    cell_center_y: float,
    base_left: float,
    base_right: float,
    cell_h: float,
    column: _VColumn,
    *,
    band: _EditBand | None = None,
) -> None:
    style = atom.style
    key = _font_key(style, scale)
    text_width = _key_advance(atom.text, key)
    base_width = max(1.0, base_right - base_left)
    scale_x = min(1.0, base_width / text_width) if text_width > base_width + 1e-4 else 1.0
    cell_top = cell_center_y - cell_h / 2.0
    if band is not None and atom.atoms and atom.atoms[0].offset >= 0:
        offsets = [base.offset for base in atom.atoms]
        start = min(offsets)
        end = start + sum(_utf16_len(base.text) for base in atom.atoms)
        band.cells.append(
            _EditCell(
                start,
                end,
                base_left,
                cell_top,
                base_width,
                max(float(cell_h), 1.0),
            )
        )
    if style.bg_color is not None:
        plan.backgrounds.append(
            _RectDraw(base_left, cell_top, base_width, cell_h, style.bg_color)
        )
    if atom.text:
        plan.glyphs.append(
            _GlyphDraw(
                text=atom.text,
                font_key=key,
                x=base_center_x,
                y=cell_center_y,
                color=style.color,
                anchor="center",
                scale_x=scale_x,
                stroke_width=style.stroke_width,
                stroke_color=style.stroke_color,
                shadows=_scaled_shadows(style, scale),
            )
        )
    info = _font_info(style, scale)
    _emit_vertical_decoration(
        plan, style, info, scale, base_left, base_right, cell_top, cell_h
    )
    _emit_vertical_emphasis(
        plan, style, scale, cell_center_y, base_left, base_right, column
    )


def _emit_vertical_ruby(
    plan: _LayoutPlan,
    atom: _RubyAtom,
    scale: float,
    unit_top: float,
    unit_h: float,
    base_left: float,
    base_right: float,
) -> None:
    reading = atom.ruby_text.strip()
    if not reading:
        return
    base_style = atom.base_style
    ruby_key = _ruby_font_key(base_style, scale)
    rinfo = _font_bundle(*ruby_key)[2]
    graphemes = _graphemes(reading)
    ruby_h = len(graphemes) * rinfo.height
    gap = _font_info(base_style, scale).height * RUBY_GAP_SCALE
    cross = _ruby_vertical_cross(reading, ruby_key)
    if atom.position == "over":
        center_x = base_right + gap + cross / 2.0
    else:
        center_x = base_left - gap - cross / 2.0
    start_y = unit_top + (unit_h - ruby_h) / 2.0
    for index, grapheme in enumerate(graphemes):
        center_y = start_y + (index + 0.5) * rinfo.height
        plan.glyphs.append(
            _GlyphDraw(
                text=grapheme,
                font_key=ruby_key,
                x=center_x,
                y=center_y,
                color=base_style.color,
                anchor="center",
                stroke_width=base_style.stroke_width,
                stroke_color=base_style.stroke_color,
            )
        )


# ── Fitting / painting ─────────────────────────────────────────────────────


def _plan_fits(plan: _LayoutPlan, rect: QRectF) -> bool:
    if bool(getattr(plan, "flow_overflow", False)):
        return False
    return (
        plan.width <= max(rect.width(), 1.0) + 0.5
        and plan.height <= max(rect.height(), 1.0) + 0.5
    )


@dataclass(frozen=True)
class BlockLayoutMeasure:
    """Result of measuring a block's own flow layout at one font size."""

    font_size: float
    width: float
    height: float
    ink: QRectF
    flow_overflow: bool
    fits: bool
    vertical: bool
    rendered_px: int
    line_count: int = 0


@lru_cache(maxsize=64)
def _band_profile_cached(shape) -> BubbleBandProfile:
    return BubbleBandProfile(shape)


def flow_profile_for_block(blk):
    """Return the cached contour profile the renderer uses for ``blk``."""
    if not bool(getattr(blk, "bubble_layout", False)):
        return None
    raw_shape = getattr(blk, "bubble_shape", None)
    shape = (
        raw_shape
        if hasattr(raw_shape, "nodes")
        else load_bubble_shape(raw_shape)
    )
    if shape is None:
        return None
    try:
        return _band_profile_cached(shape)
    except Exception:
        return None


def _plan_ink_bounds(plan: _LayoutPlan, blk) -> QRectF:
    slant = _as_float(getattr(blk, "glyph_slant_angle", 0.0), 0.0)
    bounds = QRectF()
    for draw in plan.glyphs:
        path, bbox = _key_path(draw.font_key, draw.text)
        if path.isEmpty():
            continue
        rect = _mapped_path(draw, path, bbox, slant).boundingRect()
        if rect.isEmpty():
            continue
        bounds = rect if bounds.isNull() else bounds.united(rect)
    return bounds


_NO_PROFILE = object()


def measure_block_layout(
    blk,
    rect: QRectF,
    font_size: float,
    *,
    flow_profile=_NO_PROFILE,
    rules: TypographyRules | None = None,
    include_ink: bool = True,
) -> BlockLayoutMeasure:
    """Measure the renderer's flow layout without painting a texture.

    ``flow_profile`` defaults to the same contour activation and cache the
    painting path uses; pass ``None`` explicitly to measure a plain rectangle.
    """
    rect = QRectF(rect)
    size = max(1.0, float(font_size))
    if flow_profile is _NO_PROFILE:
        flow_profile = flow_profile_for_block(blk)
    base_style = _base_style_from_block(blk)
    style = replace(base_style, size=size)
    paragraphs = _paragraphs_for_block(blk, style)
    vertical = bool(getattr(blk, "vertical", False))
    rendered_px = max(MIN_PIXEL_SIZE, int(round(size)))
    if not paragraphs or not _paragraphs_have_text(paragraphs):
        return BlockLayoutMeasure(
            size, 0.0, 0.0, QRectF(), False, True, vertical, rendered_px
        )
    rules = rules if rules is not None else read_typography_rules()
    if vertical:
        plan = _layout_vertical(
            paragraphs,
            blk,
            rect,
            style,
            1.0,
            flow_profile=flow_profile,
            rules=rules,
        )
    else:
        plan = _layout_horizontal(
            paragraphs,
            blk,
            rect,
            style,
            1.0,
            flow_profile=flow_profile,
            rules=rules,
        )
    ink = _plan_ink_bounds(plan, blk) if include_ink else QRectF()
    return BlockLayoutMeasure(
        font_size=size,
        width=float(plan.width),
        height=float(plan.height),
        ink=ink,
        flow_overflow=bool(plan.flow_overflow),
        fits=_plan_fits(plan, rect),
        vertical=vertical,
        rendered_px=rendered_px,
        line_count=len(plan.edit_bands),
    )


def measure_block_render_metrics(
    blk,
    base_width: float | None = None,
    base_height: float | None = None,
) -> tuple[bool, float, float]:
    """Return ``(overflows, needed_width, needed_height)`` from layout.

    Same shape as ``MainWindowController.block_render_metrics`` but derived
    from the renderer's own layout plan at the block's current font size,
    matching the legacy overflow criterion (layout size vs display rect).
    """
    if base_width is None or base_height is None:
        xyxy = [float(v) for v in (getattr(blk, "xyxy", (0, 0, 1, 1)) or (0, 0, 1, 1))[:4]]
        if base_width is None:
            base_width = max(1.0, xyxy[2] - xyxy[0])
        if base_height is None:
            base_height = max(1.0, xyxy[3] - xyxy[1])
    base_w = max(1.0, float(base_width))
    base_h = max(1.0, float(base_height))
    base_style = _base_style_from_block(blk)
    paragraphs = _paragraphs_for_block(blk, base_style)
    if not paragraphs or not _paragraphs_have_text(paragraphs):
        return False, base_w, base_h
    measure = measure_block_layout(
        blk,
        QRectF(0.0, 0.0, base_w, base_h),
        base_style.size,
    )
    needed_w = max(base_w, float(measure.width))
    needed_h = max(base_h, float(measure.height))
    max_w = max(base_w * 8.0, base_w + 2048.0)
    max_h = max(base_h * 8.0, base_h + 2048.0)
    needed_w = min(needed_w, max_w)
    needed_h = min(needed_h, max_h)
    overflows = (
        bool(measure.flow_overflow)
        or needed_w > base_w + 0.5
        or needed_h > base_h + 0.5
    )
    return overflows, needed_w, needed_h


def _max_style_size(paragraphs: Sequence[_Paragraph], base_style: _RunStyle) -> float:
    sizes = [base_style.size]
    for paragraph in paragraphs:
        for run in paragraph.runs:
            sizes.append(run.style.size)
    return max(sizes) if sizes else base_style.size


def _paint_glyph(
    painter: QPainter,
    draw: _GlyphDraw,
    path: QPainterPath,
    bbox: QRectF,
    *,
    fill: QColor | None = None,
    stroke_pen: QPen | None = None,
    dx: float = 0.0,
    dy: float = 0.0,
    slant: float = 0.0,
) -> None:
    painter.save()
    if draw.anchor == "center":
        painter.translate(draw.x + dx, draw.y + dy)
        if abs(draw.scale_x - 1.0) > 1e-6:
            painter.scale(draw.scale_x, 1.0)
        if draw.rotate90:
            painter.rotate(90.0)
        if abs(slant) > 1e-6:
            painter.shear(-math.tan(math.radians(slant)), 0.0)
        painter.translate(-bbox.center().x(), -bbox.center().y())
    else:
        painter.translate(draw.x + dx, draw.y + dy)
        if draw.rotate90:
            painter.rotate(90.0)
        if abs(slant) > 1e-6:
            painter.shear(-math.tan(math.radians(slant)), 0.0)
    if fill is not None:
        painter.fillPath(path, fill)
    if stroke_pen is not None:
        painter.setPen(stroke_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
    painter.restore()


def _glyph_transform(
    draw: _GlyphDraw, bbox: QRectF, slant: float = 0.0
) -> QTransform:
    transform = QTransform()
    transform.translate(draw.x, draw.y)
    if draw.anchor == "center":
        if abs(draw.scale_x - 1.0) > 1e-6:
            transform.scale(draw.scale_x, 1.0)
        if draw.rotate90:
            transform.rotate(90.0)
        if abs(slant) > 1e-6:
            transform.shear(-math.tan(math.radians(slant)), 0.0)
        transform.translate(-bbox.center().x(), -bbox.center().y())
    else:
        if draw.rotate90:
            transform.rotate(90.0)
        if abs(slant) > 1e-6:
            transform.shear(-math.tan(math.radians(slant)), 0.0)
    return transform


def _mapped_path(
    draw: _GlyphDraw, path: QPainterPath, bbox: QRectF, slant: float = 0.0
) -> QPainterPath:
    if path.isEmpty():
        return path
    return _glyph_transform(draw, bbox, slant).map(path)


def _draw_stroke_width(draw: _GlyphDraw, blk) -> float:
    if draw.stroke_width is not None:
        return max(0.0, float(draw.stroke_width))
    try:
        return max(0.0, float(getattr(blk, "stroke_width", 0.0) or 0.0))
    except (TypeError, ValueError):
        return 0.0


def _as_float(value: object, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _block_shadow_spec(blk, font_px: float) -> _ShadowSpec | None:
    try:
        strength = max(0.0, min(1.0, float(getattr(blk, "shadow_strength", 0.0) or 0.0)))
    except (TypeError, ValueError):
        return None
    if strength <= 0.0:
        return None
    try:
        radius = max(0.0, float(getattr(blk, "shadow_radius", 0.0) or 0.0))
    except (TypeError, ValueError):
        radius = 0.0
    raw_offset = getattr(blk, "shadow_offset", (0.0, 0.0))
    if isinstance(raw_offset, (list, tuple)) and len(raw_offset) >= 2:
        offset_x = _as_float(raw_offset[0])
        offset_y = _as_float(raw_offset[1])
    else:
        offset_x = offset_y = 0.0
    if radius <= 0.0 and abs(offset_x) <= 1e-6 and abs(offset_y) <= 1e-6:
        return None
    # FontFormat stores shadow radius/offset as multiples of the font size
    # (UI ranges: radius 0..2, offset -2..2).  Older/hand-authored fixtures
    # occasionally pass pixel values; accept those as pixels when any value
    # is clearly outside the legacy ratio range.
    ratio_style = (
        radius <= 2.5
        and abs(offset_x) <= 2.5
        and abs(offset_y) <= 2.5
    )
    if ratio_style:
        scale = max(1.0, font_px)
        dx = offset_x * scale
        dy = offset_y * scale
        blur = radius * scale
    else:
        dx = offset_x
        dy = offset_y
        blur = radius
    red, green, blue, alpha = _rgb_tuple(getattr(blk, "shadow_rgb", (0, 0, 0)))
    final_alpha = _clamp_channel(alpha * strength)
    return _ShadowSpec(dx, dy, blur, (red, green, blue, final_alpha))


def _block_gradient_brush(blk, width: int, height: int) -> QBrush | None:
    try:
        enabled = bool(getattr(blk, "gradient_enabled", False))
    except Exception:
        return None
    if not enabled:
        return None
    start_raw = getattr(blk, "gradient_start_color", None)
    end_raw = getattr(blk, "gradient_end_color", None)
    if start_raw is None and end_raw is None:
        return None
    start_color = _rgb_tuple(start_raw if start_raw is not None else (0, 0, 0))
    end_color = _rgb_tuple(end_raw if end_raw is not None else (255, 255, 255))
    angle = _as_float(getattr(blk, "gradient_angle", 0.0), 0.0)
    size = _as_float(getattr(blk, "gradient_size", 1.0), 1.0)
    if size <= 0.0:
        size = 1.0
    length = max(1.0, max(width, height) * 2.0 * size)
    radians = math.radians(angle)
    half_x = math.cos(radians) * length / 2.0
    half_y = math.sin(radians) * length / 2.0
    center_x = width / 2.0
    center_y = height / 2.0
    gradient = QLinearGradient(
        center_x - half_x,
        center_y - half_y,
        center_x + half_x,
        center_y + half_y,
    )
    gradient.setColorAt(0.0, QColor(*start_color))
    gradient.setColorAt(1.0, QColor(*end_color))
    return QBrush(gradient)


def _qimage_alpha_mask(image: QImage):
    import numpy as np

    width = image.width()
    height = image.height()
    bytes_per_line = image.bytesPerLine()
    raw = np.frombuffer(image.bits(), dtype=np.uint8, count=image.sizeInBytes())
    pixels = raw.reshape(height, bytes_per_line)[:, : width * 4].reshape(
        height, width, 4
    )
    return pixels[..., 3].copy()


def _blur_alpha_mask(alpha, blur_px: float):
    if blur_px <= 0.0:
        return alpha
    try:
        import cv2

        radius = max(1, min(256, int(round(blur_px))))
        kernel_size = radius * 2 + 1
        return cv2.GaussianBlur(
            alpha,
            (kernel_size, kernel_size),
            kernel_size / 6.0,
            borderType=cv2.BORDER_CONSTANT,
        )
    except Exception:
        try:
            import numpy as np
            from PIL import Image, ImageFilter

            blurred = Image.fromarray(alpha).filter(
                ImageFilter.GaussianBlur(max(0.1, blur_px / 2.0))
            )
            return np.asarray(blurred, dtype=np.uint8)
        except Exception:
            return alpha


def _shadow_layer_image(alpha, color: tuple[int, int, int, int]) -> QImage | None:
    import numpy as np

    red, green, blue, color_alpha = color
    if color_alpha <= 0:
        return None
    height, width = alpha.shape
    alpha_scaled = np.clip(
        np.rint(alpha.astype(np.float32) * (color_alpha / 255.0)), 0, 255
    ).astype(np.uint8)
    if not bool(alpha_scaled.any()):
        return None
    layer = np.empty((height, width, 4), dtype=np.uint8)
    # QImage ARGB32_Premultiplied is BGRA in memory on little-endian hosts.
    layer[..., 0] = ((alpha_scaled.astype(np.uint16) * blue + 127) // 255).astype(np.uint8)
    layer[..., 1] = ((alpha_scaled.astype(np.uint16) * green + 127) // 255).astype(np.uint8)
    layer[..., 2] = ((alpha_scaled.astype(np.uint16) * red + 127) // 255).astype(np.uint8)
    layer[..., 3] = alpha_scaled
    image = QImage(
        layer.data,
        width,
        height,
        width * 4,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    return image.copy()


def _paint_shadow_layer(
    painter: QPainter,
    resolved: Sequence[tuple[_GlyphDraw, QPainterPath, QRectF]],
    spec: _ShadowSpec,
    width: int,
    height: int,
    *,
    include_stroke: bool = False,
    blk=None,
    slant: float = 0.0,
) -> None:
    if not resolved or spec.color is None:
        return
    color = _rgb_tuple(spec.color)
    if color[3] <= 0:
        return
    if spec.blur <= 0.0 and not include_stroke:
        fill = QColor(*color)
        for draw, path, bbox in resolved:
            _paint_glyph(
                painter,
                draw,
                path,
                bbox,
                fill=fill,
                dx=spec.dx,
                dy=spec.dy,
                slant=slant,
            )
        return
    mask_image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    mask_image.fill(Qt.GlobalColor.transparent)
    mask_painter = QPainter(mask_image)
    mask_painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    white = QColor(255, 255, 255, 255)
    for draw, path, bbox in resolved:
        _paint_glyph(
            mask_painter,
            draw,
            path,
            bbox,
            fill=white,
            dx=spec.dx,
            dy=spec.dy,
            slant=slant,
        )
        if include_stroke and blk is not None:
            stroke_width = _draw_stroke_width(draw, blk)
            if stroke_width > 0.0:
                pen = QPen(white)
                pen.setWidthF(max(1.0, stroke_width * 2.0))
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                _paint_glyph(
                    mask_painter,
                    draw,
                    path,
                    bbox,
                    stroke_pen=pen,
                    dx=spec.dx,
                    dy=spec.dy,
                    slant=slant,
                )
    mask_painter.end()
    try:
        alpha = _qimage_alpha_mask(mask_image)
        alpha = _blur_alpha_mask(alpha, spec.blur)
        layer = _shadow_layer_image(alpha, color)
    except Exception:
        layer = None
    if layer is not None:
        painter.drawImage(0, 0, layer)


def _paint_decoration(painter: QPainter, draw: _RectDraw) -> None:
    if draw.width <= 0.0 or draw.height <= 0.0:
        return
    color = QColor(*_rgb_tuple(draw.color))
    if color.alpha() <= 0:
        return
    style = (draw.style or "solid").lower()
    x = draw.x
    y = draw.y
    width = draw.width
    height = draw.height
    if style == "solid":
        painter.fillRect(QRectF(x, y, width, height), color)
        return
    horizontal = width >= height
    if style == "double":
        if horizontal:
            line = max(1.0, height * 0.35)
            painter.fillRect(QRectF(x, y, width, line), color)
            painter.fillRect(QRectF(x, y + height - line, width, line), color)
        else:
            line = max(1.0, width * 0.35)
            painter.fillRect(QRectF(x, y, line, height), color)
            painter.fillRect(QRectF(x + width - line, y, line, height), color)
        return
    if style in ("dotted", "dashed"):
        pen = QPen(color)
        pen.setWidthF(max(1.0, height if horizontal else width))
        pen.setStyle(
            Qt.PenStyle.DotLine if style == "dotted" else Qt.PenStyle.DashLine
        )
        pen.setCapStyle(
            Qt.PenCapStyle.RoundCap if style == "dotted" else Qt.PenCapStyle.FlatCap
        )
        painter.save()
        painter.setPen(pen)
        if horizontal:
            center = y + height / 2.0
            painter.drawLine(x, center, x + width, center)
        else:
            center = x + width / 2.0
            painter.drawLine(center, y, center, y + height)
        painter.restore()
        return
    if style == "wavy":
        thickness = max(1.0, min(width, height))
        amplitude = max(1.0, thickness * 0.8)
        wavelength = max(4.0, thickness * 4.0)
        length = width if horizontal else height
        steps = max(2, int(math.ceil(length / max(1.0, wavelength / 8.0))))
        path = QPainterPath()
        for index in range(steps + 1):
            t = length * index / steps
            offset = math.sin(2.0 * math.pi * t / wavelength) * amplitude
            if horizontal:
                px = x + t
                py = y + height / 2.0 + offset
            else:
                px = x + width / 2.0 + offset
                py = y + t
            if index == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
        pen = QPen(color)
        pen.setWidthF(max(1.0, thickness * 0.7))
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.save()
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.restore()
        return
    painter.fillRect(QRectF(x, y, width, height), color)


# ── effect stack rendering ───────────────────────────────────────────────


def _stroke_auto_follow_enabled() -> bool:
    """Read the legacy ``stroke_auto_follow`` switch (defaults on)."""
    try:
        from utils.config import pcfg
    except Exception:
        return True
    return bool(getattr(pcfg, "stroke_auto_follow", True))


def _resolve_legacy_stroke_color(blk, stack: TextEffectStack) -> TextEffectStack:
    """Apply legacy auto-follow stroke color before painting.

    Why this lives in the renderer: older fork projects (``stroke_color_custom``
    false or absent) store a placeholder ``srgb``/stroke paint (usually black)
    and relied on legacy ``TextBlkItem.set_fontformat`` resolving
    ``FontFormat.effective_stroke_color`` at load/paint time (black text gets a
    white outline, white text gets a black outline; ``stroke_auto_follow``
    controls the fallback).  The QML renderer paints the serialized effect
    stack directly, so resolving only at data-load would mutate or miss copies
    created by the lightweight headless/CLI block wrappers.  Resolve a copy
    here instead: keep the stored paint for ``stroke_color_custom=True``, and
    for the historical auto mode replace only the primary Stroke's paint with
    the inverse of the block foreground color, matching the legacy renderer.
    """
    raw_custom = getattr(blk, "stroke_color_custom", None)
    if raw_custom is None:
        font_format = getattr(blk, "font_format", None) or getattr(
            blk, "fontformat", None
        )
        if font_format is not None:
            raw_custom = getattr(font_format, "stroke_color_custom", None)
    # Synthetic/fake blocks in tests and non-project callers do not declare the
    # legacy flag; leave their explicit stroke paint untouched.
    if raw_custom is not False:
        return stack
    stroke = primary_stroke(stack)
    if (
        stroke is None
        or not stroke.enabled
        or stroke.opacity <= 0.0
        or stroke.width <= 0.0
    ):
        return stack
    auto_follow = _stroke_auto_follow_enabled()
    if not auto_follow:
        return stack
    color = None
    try:
        resolver = getattr(blk, "effective_stroke_color", None)
        if callable(resolver):
            color = resolver(auto_follow=True)
        else:
            font_format = getattr(blk, "font_format", None) or getattr(
                blk, "fontformat", None
            )
            resolver = getattr(font_format, "effective_stroke_color", None)
            if callable(resolver):
                color = resolver(auto_follow=True)
            else:
                frgb = getattr(blk, "frgb", None)
                if frgb is None and font_format is not None:
                    frgb = getattr(font_format, "frgb", None)
                if frgb is not None:
                    color = [
                        max(0, min(255, 255 - int(round(float(v)))))
                        for v in list(frgb)[:3]
                    ]
    except Exception:
        color = None
    if not isinstance(color, (list, tuple)) or len(color) < 3:
        return stack
    try:
        rgb = tuple(max(0, min(255, int(round(float(v))))) for v in color[:3])
    except (TypeError, ValueError):
        return stack
    paint = SolidPaint(rgb)
    if stroke.paint == paint:
        return stack
    return with_primary_stroke(stack, paint=paint)


def _effect_stack_for_block(blk, font_px: float) -> TextEffectStack:
    raw = getattr(blk, "text_effects", None)
    if isinstance(raw, TextEffectStack):
        return _resolve_legacy_stroke_color(blk, raw)
    if raw is not None:
        try:
            return _resolve_legacy_stroke_color(
                blk, coerce_text_effect_stack(raw)
            )
        except Exception:
            pass
    font_format = getattr(blk, "font_format", None)
    if font_format is not None:
        try:
            return _resolve_legacy_stroke_color(
                blk, font_format.text_effects
            )
        except Exception:
            pass
    # Fallback synthesis for lightweight fake block objects without FontFormat.
    opacity = max(
        0.0, min(1.0, _as_float(getattr(blk, "opacity", 1.0), 1.0))
    )
    effects: list[object] = []
    if bool(getattr(blk, "gradient_enabled", False)):
        start = _rgb_tuple(getattr(blk, "gradient_start_color", (0, 0, 0)))[:3]
        end = _rgb_tuple(getattr(blk, "gradient_end_color", (255, 255, 255)))[:3]
        angle = _as_float(getattr(blk, "gradient_angle", 0.0), 0.0)
        size = _as_float(getattr(blk, "gradient_size", 1.0), 1.0)
        if size <= 0.0:
            size = 1.0
        scale = max(0.1, min(4.0, 2.0 * size))
        effects.append(
            TextFillEffect(
                paint=LinearGradientPaint(
                    stops=(
                        GradientStop(0.0, tuple(start), 1.0),
                        GradientStop(1.0, tuple(end), 1.0),
                    ),
                    angle=angle,
                    scale=scale,
                )
            )
        )
    stroke_width = max(0.0, _as_float(getattr(blk, "stroke_width", 0.0), 0.0))
    stroke_effect = None
    if stroke_width > 0.0:
        stroke_rgb = _rgb_tuple(getattr(blk, "stroke_rgb", (255, 255, 255)))[:3]
        stroke_effect = StrokeEffect(
            width=stroke_width,
            paint=SolidPaint(tuple(stroke_rgb)),
            position="outside",
        )
        effects.append(stroke_effect)
    strength = max(
        0.0, min(1.0, _as_float(getattr(blk, "shadow_strength", 0.0), 0.0))
    )
    radius = max(0.0, _as_float(getattr(blk, "shadow_radius", 0.0), 0.0))
    raw_offset = getattr(blk, "shadow_offset", (0.0, 0.0))
    if isinstance(raw_offset, (list, tuple)) and len(raw_offset) >= 2:
        offset_x = _as_float(raw_offset[0])
        offset_y = _as_float(raw_offset[1])
    else:
        offset_x = offset_y = 0.0
    if strength > 0.0 and (
        radius > 0.0 or abs(offset_x) > 1e-6 or abs(offset_y) > 1e-6
    ):
        ratio_style = (
            radius <= 2.5
            and abs(offset_x) <= 2.5
            and abs(offset_y) <= 2.5
        )
        scale = max(1.0, font_px) if ratio_style else 1.0
        dx = offset_x * scale
        dy = offset_y * scale
        blur_px = radius * scale
        shadow_rgb = _rgb_tuple(getattr(blk, "shadow_rgb", (0, 0, 0)))[:3]
        distance = math.hypot(dx, dy) / max(1.0, font_px)
        angle = math.degrees(math.atan2(dy, dx))
        shadow = ShadowEffect(
            enabled=True,
            opacity=strength,
            paint=SolidPaint(tuple(shadow_rgb)),
            angle=angle,
            distance=min(10.0, distance),
            blur=min(10.0, blur_px / max(1.0, font_px)),
            spread=0.0,
        )
        if stroke_effect is not None and bool(
            getattr(blk, "shadow_include_stroke", False)
        ):
            effects.insert(len(effects) - 1, shadow)
        else:
            effects.append(shadow)
    return TextEffectStack(opacity, tuple(effects))


def _effect_padding_for_stack(
    stack, font_px: float, render_scale: float = 1.0
) -> float:
    """Mirror legacy conservative effect padding for one stable stack."""
    font_px = max(1.0, float(font_px))
    effects = list(getattr(stack, "effects", ()) or ())
    active_strokes = [
        effect
        for effect in effects
        if isinstance(effect, StrokeEffect)
        and not effect.is_neutral()
    ]
    stroke_outset = 0.0
    if active_strokes:
        stroke_outset = max(
            font_px
            * (float(stroke.width) + 0.05)
            * (0.0 if stroke.position == "inside" else 0.5)
            for stroke in active_strokes
        )
    padding = stroke_outset
    exterior_padding = None
    for effect in effects:
        if getattr(effect, "enabled", True) is False:
            continue
        if effect.is_neutral():
            continue
        if isinstance(effect, ShadowEffect) and effect.shadow_type != "inner":
            blur = max(0.0, float(effect.blur)) * font_px
            spread = max(0.0, float(effect.spread)) * font_px
            distance = max(0.0, float(effect.distance)) * font_px
            radians = math.radians(float(effect.angle))
            dx = math.cos(radians) * distance
            dy = math.sin(radians) * distance
            reach = 0.0 if effect.shadow_type == "long" else blur + spread
            effect_padding = (
                stroke_outset + reach + max(abs(dx), abs(dy))
            )
            exterior_padding = (
                effect_padding
                if exterior_padding is None
                else max(exterior_padding, effect_padding)
            )
        elif isinstance(effect, GlowEffect) and effect.glow_type != "inner":
            size = max(0.0, float(effect.size)) * font_px
            spread = max(0.0, float(effect.spread)) * font_px
            effect_padding = stroke_outset + size + spread
            exterior_padding = (
                effect_padding
                if exterior_padding is None
                else max(exterior_padding, effect_padding)
            )
    if exterior_padding is not None:
        padding = max(padding, exterior_padding + EFFECT_RASTER_GUARD)
    filter_padding = 0.0
    for effect in effects:
        if (
            not isinstance(effect, FilterEffect)
            or not bool(getattr(effect, "enabled", True))
        ):
            continue
        if not filter_expands_alpha(effect.filter_id):
            continue
        worst = 0.0
        for scale in (0.5, float(render_scale)):
            if scale <= 0.0:
                continue
            halo = filter_tile_halo(
                effect.filter_id,
                effect.params_dict(),
                scale,
                schema_version=effect.schema_version,
            )
            if halo > 0:
                worst = max(worst, halo / scale)
        filter_padding += worst
    padding += filter_padding
    if padding > 0.0:
        # Match legacy QTextLayout 26.6 fixed-point outward rounding.
        padding = math.ceil(math.nextafter(padding * 64.0, -math.inf)) / 64.0
    return max(0.0, float(padding))


def block_effect_padding(
    blk, font_px: float | None = None, render_scale: float = 1.0
) -> float:
    """Return the transparent padding legacy reserves around a block surface."""
    if font_px is None:
        base_style = _base_style_from_block(blk)
        paragraphs = _paragraphs_for_block(blk, base_style)
        font_px = (
            _max_style_size(paragraphs, base_style)
            if paragraphs
            else base_style.size
        )
    font_px = max(1.0, float(font_px))
    stack = _effect_stack_for_block(blk, font_px)
    return _effect_padding_for_stack(stack, font_px, render_scale)


def _effect_paint_brush(paint, width: int, height: int) -> QBrush | None:
    if isinstance(paint, SolidPaint):
        return QBrush(QColor(int(paint.color[0]), int(paint.color[1]), int(paint.color[2])))
    if isinstance(paint, LinearGradientPaint):
        try:
            scale = max(0.1, min(4.0, float(paint.scale or 1.0)))
            angle = math.radians(float(paint.angle or 0.0))
            length = max(1.0, max(width, height) * scale)
            half_x = math.cos(angle) * length / 2.0
            half_y = math.sin(angle) * length / 2.0
            cx, cy = width / 2.0, height / 2.0
            gradient = QLinearGradient(
                cx - half_x, cy - half_y, cx + half_x, cy + half_y
            )
            for stop in paint.stops:
                alpha = int(round(max(0.0, min(1.0, float(stop.opacity))) * 255))
                gradient.setColorAt(
                    max(0.0, min(1.0, float(stop.position))),
                    QColor(
                        int(stop.color[0]),
                        int(stop.color[1]),
                        int(stop.color[2]),
                        alpha,
                    ),
                )
            return QBrush(gradient)
        except Exception:
            return None
    if isinstance(paint, TexturePaint):
        return None
    try:
        rgb = effect_paint_fallback_color(paint)
        return QBrush(QColor(int(rgb[0]), int(rgb[1]), int(rgb[2])))
    except Exception:
        return None


def _render_glyph_mask(
    resolved: Sequence[tuple[_GlyphDraw, QPainterPath, QRectF]],
    width: int,
    height: int,
    slant: float,
    stroke_widths: Sequence[float] = (),
):
    mask_image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    mask_image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(mask_image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    white = QColor(255, 255, 255, 255)
    for draw, path, bbox in resolved:
        _paint_glyph(
            painter, draw, path, bbox, fill=white, slant=slant
        )
        for stroke_width in stroke_widths:
            if stroke_width <= 0.0:
                continue
            pen = QPen(white)
            pen.setWidthF(max(0.5, float(stroke_width)))
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            _paint_glyph(
                painter, draw, path, bbox, stroke_pen=pen, slant=slant
            )
    painter.end()
    try:
        return _qimage_alpha_mask(mask_image)
    except Exception:
        return None


def _dilate_alpha_mask(alpha, radius: float):
    if alpha is None:
        return None
    import numpy as np

    r = int(round(float(radius)))
    if r <= 0:
        return alpha
    r = min(r, 64)
    try:
        import cv2

        size = 2 * r + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        return cv2.dilate(alpha, kernel)
    except Exception:
        try:
            from PIL import Image, ImageFilter

            size = min(99, 2 * r + 1)
            if size % 2 == 0:
                size += 1
            if size > 99:
                return alpha
            return np.asarray(
                Image.fromarray(alpha).filter(ImageFilter.MaxFilter(size)),
                dtype=np.uint8,
            )
        except Exception:
            return alpha


def _shift_alpha_mask(alpha, dx: float, dy: float):
    if alpha is None:
        return None
    import numpy as np

    ix = int(round(float(dx)))
    iy = int(round(float(dy)))
    if ix == 0 and iy == 0:
        return alpha
    height, width = alpha.shape
    out = np.zeros_like(alpha)
    src_x0 = max(0, -ix)
    src_y0 = max(0, -iy)
    dst_x0 = max(0, ix)
    dst_y0 = max(0, iy)
    copy_w = width - abs(ix)
    copy_h = height - abs(iy)
    if copy_w > 0 and copy_h > 0:
        out[dst_y0 : dst_y0 + copy_h, dst_x0 : dst_x0 + copy_w] = alpha[
            src_y0 : src_y0 + copy_h, src_x0 : src_x0 + copy_w
        ]
    return out


def _intersect_alpha(first, second):
    if first is None or second is None:
        return None
    import numpy as np

    product = first.astype(np.uint16) * second.astype(np.uint16)
    return ((product + 127) // 255).astype(np.uint8)


def _complement_alpha(alpha):
    if alpha is None:
        return None
    return (255 - alpha.astype(alpha.dtype)).astype(alpha.dtype)


def _long_shadow_alpha(source, dx: float, dy: float):
    if source is None:
        return None
    import numpy as np

    out = source.copy()
    steps = min(128, max(1, int(round(max(abs(dx), abs(dy))))))
    if steps <= 1:
        return out
    for index in range(1, steps + 1):
        ratio = index / steps
        shifted = _shift_alpha_mask(source, dx * ratio, dy * ratio)
        if shifted is not None:
            np.maximum(out, shifted, out=out)
    return out


def _colorize_alpha_mask(
    alpha,
    paint,
    width: int,
    height: int,
    opacity: float = 1.0,
    asset_dir=None,
) -> QImage | None:
    if alpha is None:
        return None
    import numpy as np

    if opacity < 1.0:
        alpha = np.clip(
            alpha.astype(np.float32) * max(0.0, min(1.0, opacity)), 0, 255
        ).astype(np.uint8)
    if not bool(alpha.any()):
        return None
    mask_layer = _shadow_layer_image(alpha, (255, 255, 255, 255))
    if mask_layer is None:
        return None
    result = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    try:
        painter.drawImage(0, 0, mask_layer)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        if isinstance(paint, TexturePaint):
            texture = _texture_paint_image(paint, width, height, asset_dir)
            if texture is None:
                return None
            painter.drawImage(0, 0, texture)
        else:
            brush = _effect_paint_brush(paint, width, height)
            if brush is None:
                return None
            painter.fillRect(0, 0, width, height, brush)
    finally:
        painter.end()
    return result


def _paint_mask_layer(
    painter: QPainter,
    alpha,
    paint,
    width: int,
    height: int,
    opacity: float = 1.0,
    asset_dir=None,
) -> None:
    layer = _colorize_alpha_mask(
        alpha, paint, width, height, opacity, asset_dir=asset_dir
    )
    if layer is not None:
        painter.drawImage(0, 0, layer)


def _paint_shadow_effect(
    painter: QPainter,
    shadow: ShadowEffect,
    width: int,
    height: int,
    font_px: float,
    canonical_alpha,
    source_alpha,
) -> None:
    if shadow.is_neutral() or canonical_alpha is None or source_alpha is None:
        return
    if shadow.opacity <= 0.0:
        return
    blur_px = max(0.0, float(shadow.blur)) * font_px
    spread_px = max(0.0, float(shadow.spread)) * font_px
    distance = max(0.0, float(shadow.distance)) * font_px
    radians = math.radians(float(shadow.angle))
    dx = math.cos(radians) * distance
    dy = math.sin(radians) * distance
    try:
        if shadow.shadow_type == "inner":
            blurred = _blur_alpha_mask(canonical_alpha, blur_px)
            shifted = _shift_alpha_mask(blurred, dx, dy)
            mask = _complement_alpha(shifted)
            mask = _dilate_alpha_mask(mask, spread_px)
            mask = _intersect_alpha(mask, canonical_alpha)
        elif shadow.shadow_type == "long":
            mask = _long_shadow_alpha(source_alpha, dx, dy)
            mask = _intersect_alpha(mask, _complement_alpha(canonical_alpha))
        else:
            mask = _dilate_alpha_mask(source_alpha, spread_px)
            mask = _blur_alpha_mask(mask, blur_px)
            mask = _shift_alpha_mask(mask, dx, dy)
            mask = _intersect_alpha(mask, _complement_alpha(canonical_alpha))
    except Exception:
        return
    _paint_mask_layer(
        painter, mask, shadow.paint, width, height, float(shadow.opacity)
    )


def _paint_glow_effect(
    painter: QPainter,
    glow: GlowEffect,
    width: int,
    height: int,
    font_px: float,
    canonical_alpha,
    source_alpha,
    *,
    inner: bool,
) -> None:
    if glow.is_neutral() or canonical_alpha is None or source_alpha is None:
        return
    size_px = max(0.0, float(glow.size)) * font_px
    spread_px = max(0.0, float(glow.spread)) * font_px
    try:
        if inner:
            edge = _complement_alpha(
                _blur_alpha_mask(canonical_alpha, size_px)
            )
            mask = _dilate_alpha_mask(edge, spread_px)
            mask = _intersect_alpha(mask, canonical_alpha)
        else:
            expanded = _blur_alpha_mask(
                _dilate_alpha_mask(source_alpha, spread_px), size_px
            )
            mask = _intersect_alpha(expanded, _complement_alpha(canonical_alpha))
    except Exception:
        return
    _paint_mask_layer(
        painter, mask, glow.paint, width, height, float(glow.opacity)
    )


def _paint_stroke_effect(
    painter: QPainter,
    resolved: Sequence[tuple[_GlyphDraw, QPainterPath, QRectF]],
    stroke: StrokeEffect,
    font_px: float,
    width: int,
    height: int,
    slant: float,
    *,
    clipped_inside: bool,
) -> None:
    if stroke.is_neutral() or stroke.opacity <= 0.0:
        return
    width_px = max(0.0, float(stroke.width)) * font_px
    if width_px <= 0.0:
        return
    brush = _effect_paint_brush(stroke.paint, width, height)
    if brush is None:
        return
    pen = QPen(brush, 1.0)
    pen.setWidthF(max(0.5, width_px))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.save()
    painter.setOpacity(painter.opacity() * max(0.0, min(1.0, float(stroke.opacity))))
    for draw, path, bbox in resolved:
        mapped = _mapped_path(draw, path, bbox, slant)
        if mapped.isEmpty():
            continue
        if clipped_inside:
            painter.save()
            painter.setClipPath(mapped, Qt.ClipOperation.IntersectClip)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(mapped)
            painter.restore()
        else:
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(mapped)
    painter.restore()


def _load_asset_qimage(asset, asset_dir) -> QImage | None:
    if asset is None or asset_dir is None:
        return None
    try:
        path = Path(str(asset_dir)) / str(getattr(asset, "path", ""))
        if not path.is_file():
            return None
        image = QImage(str(path))
        if image.isNull():
            return None
        return image
    except Exception:
        return None


def _texture_paint_image(
    paint: TexturePaint,
    width: int,
    height: int,
    asset_dir=None,
) -> QImage | None:
    source = _load_asset_qimage(paint.asset, asset_dir)
    if source is None or source.isNull() or width <= 0 or height <= 0:
        return None
    try:
        scale = max(0.1, min(4.0, float(paint.scale or 1.0)))
    except (TypeError, ValueError):
        scale = 1.0
    mapping = paint.mapping if paint.mapping in ("fill", "fit", "crop", "tile") else "fill"
    target = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    try:
        source_w = max(1, source.width())
        source_h = max(1, source.height())
        if mapping == "fill":
            painter.drawImage(QRectF(0.0, 0.0, float(width), float(height)), source)
        elif mapping in ("fit", "crop"):
            if mapping == "fit":
                factor = min(width / (source_w * scale), height / (source_h * scale))
            else:
                factor = max(width / (source_w * scale), height / (source_h * scale))
            draw_w = source_w * scale * factor
            draw_h = source_h * scale * factor
            painter.drawImage(
                QRectF(
                    (width - draw_w) / 2.0,
                    (height - draw_h) / 2.0,
                    draw_w,
                    draw_h,
                ),
                source,
            )
        else:
            tile_w = max(1, int(round(source_w * scale)))
            tile_h = max(1, int(round(source_h * scale)))
            tile = source.scaled(
                tile_w,
                tile_h,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            for y in range(0, height, tile_h):
                for x in range(0, width, tile_w):
                    painter.drawImage(x, y, tile)
    finally:
        painter.end()
    return target


def _rgba_array_from_image(image: QImage):
    import numpy as np

    if image is None or image.isNull():
        return np.zeros((0, 0, 4), dtype=np.uint8)
    converted = image.convertToFormat(QImage.Format.Format_RGBA8888)
    width, height = converted.width(), converted.height()
    raw = np.frombuffer(
        converted.constBits(), dtype=np.uint8, count=converted.sizeInBytes()
    )
    return raw.reshape(height, converted.bytesPerLine())[:, : width * 4].reshape(
        height, width, 4
    ).copy()


def _image_from_rgba_array(rgba) -> QImage:
    import numpy as np

    array = np.ascontiguousarray(rgba.astype(np.uint8, copy=False))
    height, width = array.shape[:2]
    image = QImage(
        array.data,
        width,
        height,
        width * 4,
        QImage.Format.Format_RGBA8888,
    )
    return image.copy().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


_BLEND_COMPOSITION_MODES = {
    "normal": QPainter.CompositionMode.CompositionMode_SourceOver,
    "darken": QPainter.CompositionMode.CompositionMode_Darken,
    "multiply": QPainter.CompositionMode.CompositionMode_Multiply,
    "color_burn": QPainter.CompositionMode.CompositionMode_ColorBurn,
    "lighten": QPainter.CompositionMode.CompositionMode_Lighten,
    "screen": QPainter.CompositionMode.CompositionMode_Screen,
    "color_dodge": QPainter.CompositionMode.CompositionMode_ColorDodge,
}
_CUSTOM_BLEND_MODES = frozenset(
    ("linear_burn", "darker_color", "linear_dodge", "lighter_color")
)


def _composite_custom_blend_rgba(destination, source, blend_mode: str):
    """Port of legacy effect blend.py for QPainter-missing modes."""
    import numpy as np

    height = destination.shape[0]
    width = destination.shape[1]
    output = np.empty(destination.shape, dtype=np.uint8)
    rows_per_chunk = max(1, 262_144 // max(1, width))
    for start in range(0, height, rows_per_chunk):
        stop = min(start + rows_per_chunk, height)
        backdrop = destination[start:stop].reshape(-1, 4)
        front = source[start:stop].reshape(-1, 4)
        backdrop_rgb = backdrop[:, :3].astype(np.uint32)
        source_rgb = front[:, :3].astype(np.uint32)
        backdrop_alpha = backdrop[:, 3:4].astype(np.uint32)
        source_alpha = front[:, 3:4].astype(np.uint32)
        if blend_mode == "linear_burn":
            channel_sum = backdrop_rgb + source_rgb
            blended_rgb = np.where(
                channel_sum > 255, channel_sum - 255, 0
            ).astype(np.uint32)
        elif blend_mode == "linear_dodge":
            blended_rgb = np.minimum(
                backdrop_rgb + source_rgb, 255
            ).astype(np.uint32)
        else:
            source_total = np.sum(
                front[:, :3], axis=1, dtype=np.uint16
            )
            backdrop_total = np.sum(
                backdrop[:, :3], axis=1, dtype=np.uint16
            )
            source_wins = source_total < backdrop_total
            if blend_mode == "lighter_color":
                source_wins = source_total > backdrop_total
            blended_rgb = np.where(
                source_wins[:, np.newaxis], source_rgb, backdrop_rgb
            ).astype(np.uint32)
        inverse_source_alpha = 255 - source_alpha
        inverse_backdrop_alpha = 255 - backdrop_alpha
        output_alpha = (
            source_alpha * 255 + backdrop_alpha * inverse_source_alpha
        )
        numerator = (
            source_alpha * inverse_backdrop_alpha * source_rgb
            + source_alpha * backdrop_alpha * blended_rgb
            + inverse_source_alpha * backdrop_alpha * backdrop_rgb
        )
        output_rgb = np.zeros_like(numerator, dtype=np.uint32)
        np.floor_divide(
            numerator * 2 + output_alpha,
            output_alpha * 2,
            out=output_rgb,
            where=output_alpha > 0,
        )
        result = np.empty(front.shape, dtype=np.uint8)
        result[:, :3] = output_rgb.astype(np.uint8)
        result[:, 3:4] = ((output_alpha + 127) // 255).astype(np.uint8)
        output[start:stop] = result.reshape(stop - start, width, 4)
    return np.ascontiguousarray(output)


def _new_render_layer(width: int, height: int) -> QImage:
    layer = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    layer.fill(Qt.GlobalColor.transparent)
    return layer


def _layer_painter(layer: QImage) -> QPainter:
    painter = QPainter(layer)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    return painter


def _composite_layer(surface: QImage, layer: QImage | None, blend_mode: str) -> QImage:
    if layer is None or layer.isNull():
        return surface
    mode = str(blend_mode or "normal").strip().lower()
    if mode in _CUSTOM_BLEND_MODES:
        destination = _rgba_array_from_image(surface)
        source = _rgba_array_from_image(layer)
        if destination.shape != source.shape:
            return surface
        blended = _composite_custom_blend_rgba(destination, source, mode)
        return _image_from_rgba_array(blended)
    composition = _BLEND_COMPOSITION_MODES.get(mode)
    if composition is None:
        composition = QPainter.CompositionMode.CompositionMode_SourceOver
    painter = QPainter(surface)
    painter.setCompositionMode(composition)
    painter.drawImage(0, 0, layer)
    painter.end()
    return surface


def _composite_layer_under(surface: QImage, layer: QImage | None) -> QImage:
    if layer is None or layer.isNull():
        return surface
    width, height = surface.width(), surface.height()
    base = _new_render_layer(width, height)
    painter = QPainter(base)
    painter.drawImage(0, 0, layer)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    painter.drawImage(0, 0, surface)
    painter.end()
    return base


def _scale_layer_alpha(layer: QImage, coverage, invert: bool = False) -> QImage:
    if layer is None or layer.isNull() or coverage is None:
        return layer
    import numpy as np

    rgba = _rgba_array_from_image(layer)
    if rgba.size == 0:
        return layer
    mask = coverage if coverage.shape == rgba.shape[:2] else None
    if mask is None:
        return layer
    coverage_values = (255 - mask) if invert else mask
    alpha = rgba[..., 3].astype(np.uint16)
    alpha *= coverage_values.astype(np.uint16)
    alpha += 127
    alpha //= 255
    rgba[..., 3] = alpha.astype(np.uint8)
    return _image_from_rgba_array(rgba)


def _paint_plan(
    painter: QPainter,
    plan: _LayoutPlan,
    blk,
    width: int,
    height: int,
    font_px: float,
    asset_dir=None,
    *,
    padding: float = 0.0,
    logical_width: float | None = None,
    logical_height: float | None = None,
    render_scale: float = 1.0,
) -> None:
    stack = _effect_stack_for_block(blk, font_px)
    slant = _as_float(getattr(blk, "glyph_slant_angle", 0.0), 0.0)
    padding = max(0.0, float(padding))
    if logical_width is None:
        logical_width = max(1.0, float(width) - 2.0 * padding)
    if logical_height is None:
        logical_height = max(1.0, float(height) - 2.0 * padding)
    overall_opacity = max(
        0.0, min(1.0, float(getattr(stack, "overall_opacity", 1.0)))
    )
    if overall_opacity <= 0.0 or width <= 0 or height <= 0:
        return
    effects = list(getattr(stack, "effects", ()) or ())
    bottom_to_top = list(reversed(effects))
    hollow = any(
        isinstance(effect, HollowEffect) and effect.enabled for effect in effects
    )
    active_strokes = [
        effect
        for effect in bottom_to_top
        if isinstance(effect, StrokeEffect) and not effect.is_neutral()
    ]
    include_stroke = bool(getattr(blk, "shadow_include_stroke", False))
    stroke_widths = [
        max(0.0, float(stroke.width)) * font_px for stroke in active_strokes
    ]

    resolved: list[tuple[_GlyphDraw, QPainterPath, QRectF]] = []
    for draw in plan.glyphs:
        path, bbox = _key_path(draw.font_key, draw.text)
        if not path.isEmpty():
            resolved.append((draw, path, bbox))

    mask_cache: dict[str, object] = {}

    def canonical_alpha():
        if "canonical" not in mask_cache:
            mask_cache["canonical"] = (
                _render_glyph_mask(resolved, width, height, slant)
                if resolved
                else None
            )
        return mask_cache["canonical"]

    def silhouette_alpha():
        if "silhouette" not in mask_cache:
            mask_cache["silhouette"] = (
                _render_glyph_mask(
                    resolved, width, height, slant, stroke_widths=stroke_widths
                )
                if resolved
                else None
            )
        return mask_cache["silhouette"]

    surface = _new_render_layer(width, height)
    base_painter = _layer_painter(surface)
    try:
        for rect_draw in plan.backgrounds:
            color = QColor(*_rgb_tuple(rect_draw.color))
            base_painter.fillRect(
                QRectF(
                    rect_draw.x,
                    rect_draw.y,
                    rect_draw.width,
                    rect_draw.height,
                ),
                color,
            )

        # Per-run rich-text shadows.
        per_run_shadows: dict[
            _ShadowSpec, list[tuple[_GlyphDraw, QPainterPath, QRectF]]
        ] = {}
        for draw, path, bbox in resolved:
            for shadow in draw.shadows:
                if shadow.color is None:
                    continue
                per_run_shadows.setdefault(shadow, []).append((draw, path, bbox))
        for shadow in reversed(list(per_run_shadows)):
            _paint_shadow_layer(
                base_painter,
                per_run_shadows[shadow],
                shadow,
                width,
                height,
                include_stroke=False,
                blk=blk,
                slant=slant,
            )

        # Per-run rich-text stroke (`-webkit-text-stroke`).
        block_stroke_color = _rgb_tuple(getattr(blk, "stroke_rgb", (255, 255, 255)))
        for draw, path, bbox in resolved:
            if draw.stroke_width is None:
                continue
            width_px = max(0.0, float(draw.stroke_width))
            if width_px <= 0.0:
                continue
            color = (
                draw.stroke_color
                if draw.stroke_color is not None
                else block_stroke_color
            )
            pen = QPen(QColor(*color))
            pen.setWidthF(max(1.0, width_px * 2.0))
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            mapped = _mapped_path(draw, path, bbox, slant)
            if mapped.isEmpty():
                continue
            base_painter.setPen(pen)
            base_painter.setBrush(Qt.BrushStyle.NoBrush)
            base_painter.drawPath(mapped)

        # Canonical foreground face: TextFillEffect layers or per-run colors.
        text_fills = [
            effect
            for effect in bottom_to_top
            if isinstance(effect, TextFillEffect) and not effect.is_neutral()
        ]
        if not hollow:
            fill_drawn = False
            if text_fills:
                fill_surface = _new_render_layer(width, height)
                for fill in text_fills:
                    if fill.opacity <= 0.0:
                        continue
                    layer = _colorize_alpha_mask(
                        canonical_alpha(),
                        fill.paint,
                        width,
                        height,
                        float(fill.opacity),
                        asset_dir=asset_dir,
                    )
                    if layer is None:
                        continue
                    fill_surface = _composite_layer(
                        fill_surface, layer, fill.blend_mode
                    )
                    fill_drawn = True
                if fill_drawn and not fill_surface.isNull():
                    base_painter.drawImage(0, 0, fill_surface)
            if not fill_drawn:
                for draw, path, bbox in resolved:
                    color = QColor(*_rgb_tuple(draw.color))
                    if color.alpha() <= 0:
                        continue
                    _paint_glyph(
                        base_painter,
                        draw,
                        path,
                        bbox,
                        fill=color,
                        slant=slant,
                    )

        for rect_draw in plan.decorations:
            _paint_decoration(base_painter, rect_draw)
    finally:
        base_painter.end()

    # Ordered layer/filter pass: bottom-most effect first, matching legacy
    # TextEffectRenderer (effects tuple is stored topmost-first).
    for effect in bottom_to_top:
        enabled = getattr(effect, "enabled", True)
        if isinstance(effect, UnknownEffect):
            continue
        if not enabled:
            continue
        if isinstance(effect, HollowEffect):
            continue
        if isinstance(effect, TextFillEffect):
            # Text fills were composited into the canonical face above.
            continue
        if isinstance(effect, FilterEffect):
            try:
                rgba = _rgba_array_from_image(surface)
                scale = max(0.25, float(render_scale))
                context = FilterContext(
                    scale,
                    -int(round(padding)),
                    -int(round(padding)),
                    False,
                    float(logical_width) / scale,
                    float(logical_height) / scale,
                )
                filtered = apply_filter_rgba(
                    rgba,
                    effect.filter_id,
                    effect.params_dict(),
                    context,
                    schema_version=effect.schema_version,
                )
                if (
                    filtered is not None
                    and getattr(filtered, "shape", None) == rgba.shape
                    and filtered.dtype == rgba.dtype
                ):
                    surface = _image_from_rgba_array(filtered)
            except Exception:
                continue
            continue
        if isinstance(effect, ImageEffect):
            if effect.asset is None:
                continue
            try:
                layer = _texture_paint_image(
                    TexturePaint(effect.asset, "fill", 1.0),
                    width,
                    height,
                    asset_dir,
                )
            except Exception:
                layer = None
            if layer is None:
                continue
            if effect.mode == "background":
                surface = _composite_layer_under(surface, layer)
            else:
                surface = _composite_layer(surface, layer, "normal")
            continue
        if isinstance(effect, StrokeEffect):
            if effect.is_neutral() or effect.opacity <= 0.0:
                continue
            layer = _new_render_layer(width, height)
            layer_painter = _layer_painter(layer)
            try:
                _paint_stroke_effect(
                    layer_painter,
                    resolved,
                    effect,
                    font_px,
                    width,
                    height,
                    slant,
                    clipped_inside=effect.position == "inside",
                )
            finally:
                layer_painter.end()
            coverage = canonical_alpha()
            if coverage is not None:
                if effect.position == "outside":
                    layer = _scale_layer_alpha(layer, coverage, invert=True)
                elif effect.position == "inside":
                    layer = _scale_layer_alpha(layer, coverage, invert=False)
                elif effect.position == "center" and not hollow:
                    layer = _scale_layer_alpha(layer, coverage, invert=True)
            surface = _composite_layer(surface, layer, effect.blend_mode)
            continue
        if isinstance(effect, ShadowEffect):
            if effect.is_neutral() or effect.opacity <= 0.0:
                continue
            inner = effect.shadow_type == "inner"
            if hollow and inner:
                continue
            source = (
                silhouette_alpha()
                if include_stroke and stroke_widths and not inner
                else canonical_alpha()
            )
            layer = _new_render_layer(width, height)
            layer_painter = _layer_painter(layer)
            try:
                _paint_shadow_effect(
                    layer_painter,
                    effect,
                    width,
                    height,
                    font_px,
                    canonical_alpha(),
                    source,
                )
            finally:
                layer_painter.end()
            surface = _composite_layer(surface, layer, effect.blend_mode)
            continue
        if isinstance(effect, GlowEffect):
            if effect.is_neutral() or effect.opacity <= 0.0:
                continue
            inner = effect.glow_type == "inner"
            if hollow and inner:
                continue
            source = (
                silhouette_alpha()
                if stroke_widths and not inner
                else canonical_alpha()
            )
            layer = _new_render_layer(width, height)
            layer_painter = _layer_painter(layer)
            try:
                _paint_glow_effect(
                    layer_painter,
                    effect,
                    width,
                    height,
                    font_px,
                    canonical_alpha(),
                    source,
                    inner=inner,
                )
            finally:
                layer_painter.end()
            surface = _composite_layer(surface, layer, effect.blend_mode)
            continue

    painter.save()
    painter.setOpacity(painter.opacity() * overall_opacity)
    painter.drawImage(0, 0, surface)
    painter.restore()


def _paint_block_bubble_background(
    image: QImage,
    blk,
    width: int,
    height: int,
    padding: float = 0.0,
    render_scale: float = 1.0,
) -> None:
    raw_bubble = getattr(blk, "bubble", None)
    raw_shape = getattr(blk, "bubble_shape", None)
    has_bubble = raw_bubble is not None
    shape = None
    if raw_shape is not None:
        shape = (
            raw_shape
            if hasattr(raw_shape, "nodes")
            else load_bubble_shape(raw_shape)
        )
    if not has_bubble and shape is None:
        return
    if isinstance(raw_bubble, BubbleStyle):
        style = raw_bubble.normalized()
        region = None
    elif isinstance(raw_bubble, dict):
        style = BubbleStyle.from_payload(raw_bubble)
        region = bubble_region(raw_bubble)
    else:
        style = BubbleStyle()
        region = None
    render_scale = max(0.25, float(render_scale))
    if abs(render_scale - 1.0) > 1e-6:
        style = replace(
            style, border_width=style.border_width * render_scale
        )
    padding = max(0.0, float(padding))
    base_rect = QRectF(
        padding,
        padding,
        max(1.0, float(width) - 2.0 * padding),
        max(1.0, float(height) - 2.0 * padding),
    )
    if region is not None:
        scaled_region = QRectF(
            region.x() * render_scale,
            region.y() * render_scale,
            region.width() * render_scale,
            region.height() * render_scale,
        )
        rect = scaled_region.translated(padding, padding)
    else:
        rect = base_rect
    body = None
    # Legacy bubble style owns the visible body when present; otherwise paint
    # the upstream cubic flow shape as a default-style bubble body so a
    # project carrying only bubble_shape still renders real pixels.
    if not has_bubble and shape is not None:
        body = bubble_shape_path(shape, rect)
        if body.isEmpty():
            body = None
    if body is None and not has_bubble:
        return
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        paint_bubble(painter, rect, style, None, body=body)
    finally:
        painter.end()


def _warp_image(
    source: QImage, mapper, width: int, height: int
) -> QImage | None:
    try:
        import numpy as np
    except Exception:
        return None
    src = source.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    raw = np.frombuffer(
        src.constBits(), dtype=np.uint8, count=src.sizeInBytes()
    ).reshape(height, src.bytesPerLine())[:, : width * 4].reshape(
        height, width, 4
    )
    pixels = raw.astype(np.float32)
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float64)
    try:
        sx, sy, valid = mapper.inverse_arrays(xs, ys)
    except Exception:
        return None
    valid &= (
        np.isfinite(sx)
        & np.isfinite(sy)
        & (sx > -1.0)
        & (sx < width)
        & (sy > -1.0)
        & (sy < height)
    )
    if not bool(valid.any()):
        return None
    ix0 = np.floor(sx).astype(np.int32)
    iy0 = np.floor(sy).astype(np.int32)
    fx = (sx - ix0).astype(np.float32)[..., None]
    fy = (sy - iy0).astype(np.float32)[..., None]
    padded = np.zeros((height + 2, width + 2, 4), dtype=np.float32)
    padded[1:-1, 1:-1] = pixels
    x0 = np.clip(ix0 + 1, 0, width + 1)
    x1 = np.clip(ix0 + 2, 0, width + 1)
    y0 = np.clip(iy0 + 1, 0, height + 1)
    y1 = np.clip(iy0 + 2, 0, height + 1)
    p00 = padded[y0, x0]
    p10 = padded[y0, x1]
    p01 = padded[y1, x0]
    p11 = padded[y1, x1]
    sampled = (
        p00 * (1.0 - fx) * (1.0 - fy)
        + p10 * fx * (1.0 - fy)
        + p01 * (1.0 - fx) * fy
        + p11 * fx * fy
    )
    out = np.clip(np.rint(sampled), 0, 255).astype(np.uint8)
    out[~valid] = 0
    out = np.ascontiguousarray(out)
    result = QImage(
        out.data,
        width,
        height,
        width * 4,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    return result.copy()


def _layout_text_plan(
    blk,
    paragraphs,
    base_style,
    rect: QRectF,
    scale: float,
    rules,
    flow_profile,
) -> _LayoutPlan:
    if bool(getattr(blk, "vertical", False)):
        return _layout_vertical(
            paragraphs,
            blk,
            rect,
            base_style,
            scale,
            flow_profile=flow_profile,
            rules=rules,
        )
    return _layout_horizontal(
        paragraphs,
        blk,
        rect,
        base_style,
        scale,
        flow_profile=flow_profile,
        rules=rules,
    )


def _paragraphs_for_render(blk, base_style, preview_text=None):
    vertical = bool(getattr(blk, "vertical", False))
    if preview_text is not None:
        normalized = str(preview_text).replace("\r\n", "\n").replace("\r", "\n")
        return _normalize_paragraph_quotes(
            _plain_paragraphs(normalized, base_style), vertical
        )
    return _paragraphs_for_block(blk, base_style)


def block_edit_layout(
    blk,
    width: float,
    height: float,
    *,
    preview_text: str | None = None,
) -> dict:
    """Return JSON-friendly layout data for canvas inline editing.

    Coordinates are block-local logical pixels; ``bands`` follow reading
    order (horizontal lines top-to-bottom, vertical columns right-to-left)
    and carry UTF-16 offsets so the QML input overlay can map clicks,
    carets and selections onto the rendered texture.
    """
    width = max(1.0, float(width))
    height = max(1.0, float(height))
    base_style = _base_style_from_block(blk)
    paragraphs = _paragraphs_for_render(blk, base_style, preview_text)
    if not paragraphs:
        paragraphs = _plain_paragraphs("", base_style)
    text = _paragraphs_plain_text(paragraphs)
    rules = read_typography_rules()
    plan = _layout_text_plan(
        blk,
        paragraphs,
        base_style,
        QRectF(0.0, 0.0, width, height),
        1.0,
        rules,
        flow_profile_for_block(blk),
    )
    bands = []
    for band in plan.edit_bands:
        bands.append(
            {
                "v": bool(band.vertical),
                "s": int(band.start),
                "e": int(band.end),
                "x": float(band.x),
                "y": float(band.y),
                "w": float(band.width),
                "h": float(band.height),
                "cells": [
                    {
                        "s": int(cell.start),
                        "e": int(cell.end),
                        "x": float(cell.x),
                        "y": float(cell.y),
                        "w": float(cell.width),
                        "h": float(cell.height),
                        "rot": bool(cell.rotated),
                    }
                    for cell in band.cells
                ],
            }
        )
    return {
        "text": text,
        "vertical": bool(getattr(blk, "vertical", False)),
        "width": width,
        "height": height,
        "bands": bands,
    }


def paint_block_text_image(
    image: QImage,
    blk,
    asset_dir=None,
    *,
    padding: float = 0.0,
    render_scale: float = 1.0,
    preview_text: str | None = None,
) -> None:
    """Paint the translated text of ``blk`` into the transparent ``image``.

    ``padding`` is expressed in logical block pixels; ``render_scale`` lets
    the caller allocate a supersampled image so textures stay sharp on a
    zoomed canvas. Layout and effects run in image pixels, keeping the 1x
    and supersampled paths identical.
    """
    if image is None or image.isNull():
        return
    width = image.width()
    height = image.height()
    if width <= 0 or height <= 0:
        return
    scale = max(0.25, float(render_scale))
    padding = max(0.0, float(padding))
    padding_px = padding * scale
    if width <= 2.0 * padding_px or height <= 2.0 * padding_px:
        padding = 0.0
        padding_px = 0.0
    logical_width = max(1.0, float(width) - 2.0 * padding_px)
    logical_height = max(1.0, float(height) - 2.0 * padding_px)
    try:
        _paint_block_bubble_background(
            image,
            blk,
            width,
            height,
            padding=padding_px,
            render_scale=scale,
        )
    except Exception:
        pass
    base_style = _base_style_from_block(blk)
    paragraphs = _paragraphs_for_render(blk, base_style, preview_text)
    if not paragraphs or not _paragraphs_have_text(paragraphs):
        return
    rect = QRectF(padding_px, padding_px, logical_width, logical_height)
    max_size = _max_style_size(paragraphs, base_style)
    rules = read_typography_rules()
    plan = _layout_text_plan(
        blk,
        paragraphs,
        base_style,
        rect,
        scale,
        rules,
        flow_profile_for_block(blk),
    )
    if not plan.glyphs and not plan.decorations and not plan.backgrounds:
        return
    font_px = max_size * scale
    mapper = None
    try:
        mapper = compile_block_transform(blk, rect)
    except Exception:
        mapper = None
    if mapper is not None and not mapper.is_identity:
        layer = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        layer.fill(Qt.GlobalColor.transparent)
        layer_painter = QPainter(layer)
        layer_painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        layer_painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        _paint_plan(
            layer_painter,
            plan,
            blk,
            width,
            height,
            font_px,
            asset_dir=asset_dir,
            padding=padding_px,
            logical_width=logical_width,
            logical_height=logical_height,
            render_scale=scale,
        )
        layer_painter.end()
        warped = _warp_image(layer, mapper, width, height)
        if warped is not None:
            painter = QPainter(image)
            painter.drawImage(0, 0, warped)
            painter.end()
        return
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    _paint_plan(
        painter,
        plan,
        blk,
        width,
        height,
        font_px,
        asset_dir=asset_dir,
        padding=padding_px,
        logical_width=logical_width,
        logical_height=logical_height,
        render_scale=scale,
    )
    painter.end()
