"""Agent-facing headless typesetting session for Ballon projects.

The project on disk is treated as read-only: the agent works inside a private
work directory holding a baseline package, sparse draft overrides, rendered
previews and QA reports.  Measurement and rendering reuse the QML canvas
renderer (``ui_qml.block_text_renderer``) so previews and diagnostics match
what the application shows.

Workflow primitives:

* ``build_package``  - snapshot pages, blocks, diagnostics, preview images;
* ``show_blocks``    - current summary of blocks after draft edits;
* ``edit_draft``     - apply validated semantic field changes to the draft;
* ``fit_draft``      - deterministic auto-layout fit for eligible blocks;
* ``render_draft``   - render draft pages and contact sheets;
* ``crop_blocks``    - original | base | draft triple crops for close review;
* ``run_qa``         - deterministic issues (overflow, bounds, overlap, ...);
* ``inspect_work``   - page overviews, attention crops and review.json scaffold;
* ``validate_review``- gate the agent's visual review record before propose;
* ``build_proposal`` - reviewable diff against the baseline plus QA status;
* ``apply_proposal`` - apply a proposal to a project copy for human review,
  writing ``AI_REVIEW.md`` next to the project JSON.

Nothing in this module imports the QML window controller; a lightweight
``AgentBlock`` view mirrors the attributes consumed by the shared renderer.
"""

from __future__ import annotations

import copy
import hashlib
import html
import json
import math
import os
import re
import shutil
import time
import unicodedata
from dataclasses import dataclass, fields as dataclass_fields
from pathlib import Path
from typing import Any, Mapping, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QImageReader, QPainter, QPen

from ui_qml.block_auto_layout import (
    AutoLayoutFit,
    authored_line_count,
    layout_constraint,
    limit_dialogue_sizes,
)
from ui_qml.block_format_bubble import load_bubble_shape
from ui_qml.ai_draft import write_ai_draft_marker
from ui_qml.block_text_renderer import (
    block_effect_padding,
    flow_profile_for_block,
    measure_block_layout,
    measure_block_render_metrics,
    paint_block_text_image,
)
from utils.fontformat import FontFormat
from utils.symbol_convert import find_conversions

SCHEMA = 1
_IMG_EXTS = frozenset({".bmp", ".jpg", ".jpeg", ".png", ".webp", ".jxl"})
_FF_FIELDS = frozenset(field.name for field in dataclass_fields(FontFormat))
_DEFAULT_FAMILY = "Microsoft YaHei UI"
_CJK_PATTERN = re.compile(r"[\uac00-\ud7a3\u3040-\u30ff\u4e00-\u9FFF]")


# ── editable field contract ─────────────────────────────────────────────────


@dataclass(frozen=True)
class FieldSpec:
    scope: str  # "block" | "fontformat"
    kind: str  # str | number | int | bool | weight | xyxy | rgb
    minimum: float | None = None
    maximum: float | None = None
    description: str = ""


FIELD_SPECS: dict[str, FieldSpec] = {
    "source": FieldSpec(
        "block", "str",
        description="Source/OCR text; newlines become separate source lines. "
                    "Editing it clears the ocr_low_conf program tag.",
    ),
    "translation": FieldSpec(
        "block", "str",
        description="Rendered text (newlines start a new paragraph). "
                    "Edit combines punctuation pairs and normalizes ellipses to one …. "
                    "The renderer prefers parseable rich_text over translation.",
    ),
    "rich_text": FieldSpec(
        "block", "str",
        description="Qt rich HTML carrying per-span styles; takes precedence when parseable.",
    ),
    "xyxy": FieldSpec(
        "block", "xyxy", description="Block rectangle [x1, y1, x2, y2] in page pixels."
    ),
    "angle": FieldSpec(
        "block", "number", -180.0, 180.0,
        description="Clockwise rotation in degrees around the block center.",
    ),
    "bubble_layout": FieldSpec(
        "block", "bool",
        description="Flow text along the block's bubble_shape contour when available.",
    ),
    "font_family": FieldSpec("fontformat", "str", description="Font family name."),
    "font_size": FieldSpec(
        "fontformat", "number", 4.0, 1000.0,
        description="Declared font size in page pixels; wrapping does not shrink it automatically (use fit or lower it for explicit lines).",
    ),
    "font_weight": FieldSpec(
        "fontformat", "weight", 100.0, 900.0,
        description="CSS-like weight 100-900 (400 regular, 700 bold); null resets to default.",
    ),
    "vertical": FieldSpec("fontformat", "bool", description="Vertical text layout."),
    "alignment": FieldSpec(
        "fontformat", "int", 0.0, 2.0,
        description="Cross-axis alignment: 0=left/top, 1=center, 2=right/bottom.",
    ),
    "vertical_alignment": FieldSpec(
        "fontformat", "int", 0.0, 2.0,
        description="Along-column alignment for vertical text: 0=top, 1=center, 2=bottom; bubble flow fit centers it.",
    ),
    "line_spacing": FieldSpec(
        "fontformat", "number", 0.5, 4.0, description="Line spacing multiplier."
    ),
    "letter_spacing": FieldSpec(
        "fontformat", "number", 0.5, 4.0, description="Letter spacing multiplier."
    ),
    "frgb": FieldSpec("fontformat", "rgb", description="Text color [r, g, b]."),
    "srgb": FieldSpec(
        "fontformat", "rgb",
        description="Stroke color [r, g, b]; set it together with stroke_width > 0.",
    ),
    "stroke_width": FieldSpec(
        "fontformat", "number", 0.0, 2.0,
        description="Outline width as a multiple of font size (e.g. 0.10 ≈ 5px pen at 50px; 0 disables).",
    ),
    "italic": FieldSpec("fontformat", "bool"),
    "underline": FieldSpec("fontformat", "bool"),
    "strikeout": FieldSpec("fontformat", "bool"),
}

_FIELD_GROUPS = {
    "text": ("source", "translation", "rich_text"),
    "geometry": ("xyxy", "angle"),
    "layout": ("bubble_layout", "vertical", "alignment", "vertical_alignment",
               "font_size", "line_spacing", "letter_spacing"),
    "style": ("font_family", "font_weight", "italic", "underline", "strikeout",
              "frgb", "srgb", "stroke_width"),
}

# Progressive disclosure: default outputs only mention capability groups; the
# full field contract is queried on demand via the ``fields`` command.
_CAPABILITY_SUMMARY = {
    "observe": "show / crop / render",
    "edit": "edit draft fields (source OCR text, translation, layout, style); query `fields` for details",
    "auto_layout": "fit measured layout into the block's bubble contour or box (never edits text or line breaks)",
    "check": "qa deterministic layout checks; inspect builds overviews, attention crops "
             "and the review.json scaffold",
    "review": "review validates the agent's visual check record; propose requires it",
    "propose": "propose emits a diff proposal for human review; apply writes a review copy "
               "with an AI draft marker, AI_REVIEW.md handoff notes and the GUI can open it",
    "manual_only": "bubble contour, effect stacks and per-span rich-text styling "
                   "stay manual in Ballon",
    "guide": "run `guide` for the full operating protocol and review contract",
}

_REVIEW_CATEGORIES = ("ocr", "translation", "line_break", "style", "layout", "cleanup", "other")
_REVIEW_SEVERITIES = ("obvious", "minor")
_REVIEW_ACTIONS = ("fixed", "accepted", "needs_human")
_HEAVY_STROKE_THRESHOLD = 0.3
_PREVIEW_MAX_EDGE = 1080
_CONTACT_SHEET_CAPACITY = 6
_SMALL_EFFECT_MAX_EDGE = 64
_EFFECT_SHEET_COLS = 4
_EFFECT_SHEET_CAPACITY = 16
_EFFECT_TILE_EDGE = 240
_REGION_MAX_BLOCKS = 8
_REGION_SPAN_RATIO = 0.60
_REGION_GAP_RATIO = 0.09
_REGION_MIN_GAP = 40
_REGION_PAD_RATIO = 0.055


def field_catalog(names: Sequence[str] | None = None) -> dict[str, Any]:
    wanted = list(names) if names else list(FIELD_SPECS)
    unknown = [name for name in wanted if name not in FIELD_SPECS]
    if unknown:
        raise ValueError("unknown field(s): " + ", ".join(unknown))
    result: dict[str, Any] = {
        "groups": {
            group: [name for name in members if name in wanted]
            for group, members in _FIELD_GROUPS.items()
        },
        "fields": {
            name: {
                "type": FIELD_SPECS[name].kind,
                **(
                    {"min": FIELD_SPECS[name].minimum, "max": FIELD_SPECS[name].maximum}
                    if FIELD_SPECS[name].minimum is not None else {}
                ),
                "description": FIELD_SPECS[name].description,
            }
            for name in wanted
        },
    }
    return result


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )


def _write_json(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _natural_key(value: str):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value)]


def parse_page_spec(spec: str | None, total: int) -> list[int]:
    if not spec:
        return list(range(total))
    indices: set[int] = set()
    for part in str(spec).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_s, end_s = part.split("-", 1)
            start, end = int(start_s.strip()), int(end_s.strip())
            if start < 0 or end >= total or start > end:
                raise ValueError(
                    f"invalid page range {part!r} (project has {total} pages, 0-{total - 1})"
                )
            indices.update(range(start, end + 1))
        else:
            index = int(part)
            if index < 0 or index >= total:
                raise ValueError(
                    f"invalid page index {index} (project has {total} pages, 0-{total - 1})"
                )
            indices.add(index)
    return sorted(indices)


def parse_ref(ref: str) -> tuple[int, int]:
    try:
        page_s, id_s = str(ref).split(":", 1)
        return int(page_s), int(id_s)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid block ref {ref!r}; expected 'page_index:block_id'") from exc


# ── block view compatible with the QML renderer ─────────────────────────────


def _rgb3(value: Any, default: tuple[int, int, int] = (0, 0, 0)) -> list[int]:
    try:
        parts = list(value)[:3]
        if len(parts) == 3:
            return [max(0, min(255, int(round(float(p))))) for p in parts]
    except Exception:
        pass
    return list(default)


def _parse_fontformat(raw: Mapping[str, Any]) -> FontFormat:
    flat = {k: raw[k] for k in _FF_FIELDS if k in raw}
    if "alignment" not in flat and "_alignment" in raw:
        flat["alignment"] = raw["_alignment"]
    if "frgb" not in flat and any(k in raw for k in ("fg_r", "fg_g", "fg_b")):
        flat["frgb"] = [raw.get("fg_r", 0), raw.get("fg_g", 0), raw.get("fg_b", 0)]
    if "srgb" not in flat and any(k in raw for k in ("bg_r", "bg_g", "bg_b")):
        flat["srgb"] = [raw.get("bg_r", 0), raw.get("bg_g", 0), raw.get("bg_b", 0)]
    ff_raw = raw.get("fontformat")
    merged = {**flat, **(ff_raw if isinstance(ff_raw, Mapping) else {})}
    allowed = {k: v for k, v in merged.items() if k in _FF_FIELDS}
    try:
        parsed = FontFormat(**allowed)
    except Exception:
        fallback_keys = (
            "font_family", "font_size", "vertical", "frgb", "srgb",
            "stroke_width", "alignment", "opacity", "line_spacing",
            "letter_spacing", "font_weight", "italic", "underline",
            "strikeout", "shadow_radius", "shadow_strength", "shadow_color",
            "shadow_offset", "shadow_include_stroke", "gradient_enabled",
            "gradient_start_color", "gradient_end_color", "gradient_angle",
            "gradient_size", "line_spacing_type",
            "standard_vertical_roman_alignment", "glyph_slant_angle",
        )
        try:
            parsed = FontFormat(**{k: allowed[k] for k in fallback_keys if k in allowed})
        except Exception:
            parsed = FontFormat()
    if not str(parsed.font_family or "").strip():
        parsed.font_family = _DEFAULT_FAMILY
    # Real project blocks carry a text_effects payload, so FontFormat.__init__
    # ignores the legacy stroke_width/srgb keys we may have just patched in.
    # Re-apply them through the stack proxy when no stroke card exists yet.
    legacy_stroke = merged.get("stroke_width")
    if (
        isinstance(legacy_stroke, (int, float))
        and not isinstance(legacy_stroke, bool)
        and legacy_stroke > 0
        and float(parsed.stroke_width or 0.0) <= 0.0
    ):
        try:
            parsed.stroke_width = float(legacy_stroke)
            legacy_srgb = merged.get("srgb")
            if (
                isinstance(legacy_srgb, (list, tuple))
                and len(legacy_srgb) == 3
            ):
                parsed.srgb = list(legacy_srgb)
        except (TypeError, ValueError):
            pass
    return parsed


class AgentBlock:
    """Lightweight stand-in for the QML ``BlockRecord`` renderer surface."""

    def __init__(self, raw: Mapping[str, Any] | None, bid: int) -> None:
        raw = raw if isinstance(raw, Mapping) else {}
        self.bid = int(bid)
        self.raw = raw
        self._fontformat = _parse_fontformat(raw)
        xyxy = raw.get("xyxy")
        if not isinstance(xyxy, (list, tuple)) or len(xyxy) < 4:
            xyxy = [0, 0, 0, 0]
        x1, y1, x2, y2 = (float(v) for v in list(xyxy)[:4])
        if x2 < x1:
            x1, x2 = x2, x1
        if y2 < y1:
            y1, y2 = y2, y1
        self.xyxy = [x1, y1, x2, y2]
        self.angle = float(raw.get("angle", 0.0) or 0.0)
        self.translation = str(raw.get("translation") or "")
        self.rich_text = str(raw.get("rich_text") or "")
        self.lines = copy.deepcopy(raw.get("lines")) if isinstance(raw.get("lines"), list) else []
        self.label = raw.get("label")
        det_model = raw.get("det_model")
        self.det_model = str(det_model) if det_model else None
        self.tags = copy.deepcopy(raw.get("tags")) if isinstance(raw.get("tags"), dict) else {}
        self.merged = bool(raw.get("merged", False))
        self.bubble = copy.deepcopy(raw.get("bubble")) if isinstance(raw.get("bubble"), dict) else None
        shape_raw = raw.get("bubble_shape")
        self.bubble_shape = load_bubble_shape(shape_raw) if shape_raw is not None else None
        self.bubble_layout = bool(raw.get("bubble_layout", False))
        self.bubble_group = raw.get("bubble_group") if isinstance(raw.get("bubble_group"), str) else None
        try:
            self._detected_font_size = float(raw.get("_detected_font_size", -1.0))
        except (TypeError, ValueError):
            self._detected_font_size = -1.0
        source = raw.get("_source_font_size")
        try:
            source_f = float(source) if source is not None else None
        except (TypeError, ValueError):
            source_f = None
        self._source_font_size = source_f if source_f is not None and 0 < source_f <= 1e7 else None
        self.src_is_vertical = (
            bool(raw.get("src_is_vertical"))
            if raw.get("src_is_vertical") is not None
            else bool(self.vertical)
        )

    @property
    def font_format(self) -> FontFormat:
        return self._fontformat

    @property
    def fontformat(self) -> FontFormat:
        return self._fontformat

    @property
    def text_effects(self):
        return self._fontformat.text_effects

    @property
    def text_transform(self):
        return self._fontformat.text_transform

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        ff = self.__dict__.get("_fontformat")
        if ff is not None and hasattr(ff, name):
            return getattr(ff, name)
        raise AttributeError(name)


# ── effective field access / validation ─────────────────────────────────────


def _plain_text(blk: AgentBlock) -> str:
    if blk.translation:
        return blk.translation
    return html.unescape(re.sub(r"<[^>]+>", "", blk.rich_text or ""))


def _source_text(raw: Mapping[str, Any]) -> str:
    text = raw.get("text")
    if isinstance(text, str):
        return text
    out = ""
    if isinstance(text, (list, tuple)):
        for item in text:
            piece = str(item or "")
            if not piece:
                continue
            if (
                out
                and out[-1].isalpha()
                and piece[0].isalpha()
                and _CJK_PATTERN.search(out[-1]) is None
                and _CJK_PATTERN.search(piece[0]) is None
            ):
                out += " "
            out += piece
    return out.strip()


def _source_lines_value(raw: Mapping[str, Any]) -> str:
    text = raw.get("text")
    if isinstance(text, str):
        return text
    if isinstance(text, (list, tuple)):
        return "\n".join(str(item or "") for item in text)
    return ""


def _fit_font_size_cap(blk: AgentBlock, constraint: str) -> float:
    """Choose the measured source size prior for auto-fit.

    Bubble-contour blocks need the line-box em estimate: Koharu's mask ink
    breadth is only ~0.8 em, while the line detector's ``_detected_font_size``
    matches human lettering on the reference bubbles (median manual/new = 1.0).
    Rectangular legacy blocks keep the glyph-mask estimate first and do not
    grow past their existing style size when no trusted measurement exists.
    """
    current = max(float(blk.font_size or 4.0), 4.0)
    measured: dict[str, float] = {}
    for name, value in (
        ("detected", blk._detected_font_size),
        ("source", blk._source_font_size),
    ):
        try:
            number = float(value) if value is not None else 0.0
        except (TypeError, ValueError):
            number = 0.0
        if math.isfinite(number) and number > 0.0:
            measured[name] = number
    order = (
        ("detected", "source")
        if constraint == "bubble"
        else ("source", "detected")
    )
    for name in order:
        if name in measured:
            return measured[name]
    # Legacy line-polygon thickness is only a rough detector estimate. Manual
    # projects already carry deliberate per-block style sizes, so fitting may
    # shrink an overflowing block but must not invent a larger one.
    return current


def _source_font_size_hint(blk: AgentBlock) -> float | None:
    """Cap source size for auto layout (mirrors the QML controller helper)."""
    source = blk._source_font_size
    if source is not None and source > 0:
        return float(source)
    detected = blk._detected_font_size
    if detected is not None and detected > 0:
        return float(detected)
    lines = blk.lines
    if not isinstance(lines, list) or len(lines) < 2:
        return None
    vertical = bool(blk.vertical)
    thickness: list[float] = []
    for line in lines:
        if not isinstance(line, (list, tuple)):
            continue
        points = [
            (float(pt[0]), float(pt[1]))
            for pt in line
            if isinstance(pt, (list, tuple)) and len(pt) >= 2
        ]
        if not points:
            continue
        if vertical:
            across = max(p[0] for p in points) - min(p[0] for p in points)
        else:
            across = max(p[1] for p in points) - min(p[1] for p in points)
        if across > 0:
            thickness.append(across)
    if not thickness:
        return None
    thickness.sort()
    middle = len(thickness) // 2
    if len(thickness) % 2:
        return float(thickness[middle])
    return (thickness[middle - 1] + thickness[middle]) / 2.0


def _normalize_field_value(key: str, value: Any) -> Any:
    spec = FIELD_SPECS[key]
    if spec.kind == "str":
        if not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
        return value
    if spec.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true/false")
        return value
    if spec.kind == "weight":
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{key} must be an integer 100-900 or null")
        number = int(round(float(value)))
        if abs(float(value) - number) > 1e-6 or not 100 <= number <= 900:
            raise ValueError(f"{key} must be an integer 100-900 or null")
        return number
    if spec.kind in ("number", "int"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{key} must be a number")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"{key} must be finite")
        if spec.minimum is not None and number < spec.minimum:
            raise ValueError(f"{key} must be >= {spec.minimum:g}")
        if spec.maximum is not None and number > spec.maximum:
            raise ValueError(f"{key} must be <= {spec.maximum:g}")
        if spec.kind == "int":
            if abs(number - round(number)) > 1e-6:
                raise ValueError(f"{key} must be an integer")
            return int(round(number))
        return number
    if spec.kind == "rgb":
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            raise ValueError(f"{key} must be [r, g, b]")
        out: list[int] = []
        for part in value:
            if isinstance(part, bool) or not isinstance(part, (int, float)):
                raise ValueError(f"{key} channels must be integers 0-255")
            if abs(float(part) - round(float(part))) > 1e-6:
                raise ValueError(f"{key} channels must be integers 0-255")
            channel = int(round(float(part)))
            if not 0 <= channel <= 255:
                raise ValueError(f"{key} channels must be integers 0-255")
            out.append(channel)
        return out
    if spec.kind == "xyxy":
        if not isinstance(value, (list, tuple)) or len(value) != 4:
            raise ValueError(f"{key} must be [x1, y1, x2, y2]")
        coords: list[float] = []
        for part in value:
            if isinstance(part, bool) or not isinstance(part, (int, float)):
                raise ValueError(f"{key} coordinates must be numbers")
            number = float(part)
            if not math.isfinite(number) or abs(number) > 1e7:
                raise ValueError(f"{key} coordinates must be finite numbers")
            coords.append(number)
        if coords[2] <= coords[0] or coords[3] <= coords[1]:
            raise ValueError(f"{key} must satisfy x2 > x1 and y2 > y1")
        return coords
    raise ValueError(f"unsupported field kind for {key}")


def _block_field_value(blk: AgentBlock, key: str) -> Any:
    if key == "source":
        return _source_lines_value(blk.raw)
    if key == "translation":
        return str(blk.translation or "")
    if key == "rich_text":
        return str(blk.rich_text or "")
    if key == "xyxy":
        return [float(v) for v in blk.xyxy[:4]]
    if key == "angle":
        return float(blk.angle or 0.0)
    if key == "bubble_layout":
        return bool(blk.bubble_layout)
    if key == "font_family":
        return str(blk.font_family or "")
    if key == "font_size":
        return float(blk.font_size or 0.0)
    if key == "font_weight":
        weight = blk.font_weight
        return int(weight) if weight not in (None, 0) else None
    if key == "vertical":
        return bool(blk.vertical)
    if key in ("alignment", "vertical_alignment"):
        return int(getattr(blk, key, 0) or 0)
    if key == "line_spacing":
        return float(blk.line_spacing)
    if key == "letter_spacing":
        return float(blk.letter_spacing)
    if key == "frgb":
        return _rgb3(blk.frgb)
    if key == "srgb":
        return _rgb3(blk.srgb)
    if key == "stroke_width":
        return float(blk.stroke_width or 0.0)
    if key in ("italic", "underline", "strikeout"):
        return bool(getattr(blk, key))
    raise KeyError(key)


def _normalize_for_compare(key: str, value: Any) -> Any:
    if value is None:
        return None
    if key == "xyxy":
        return [round(float(v), 4) for v in value]
    if key in ("frgb", "srgb"):
        return [int(v) for v in value]
    if key in ("source", "translation", "rich_text", "font_family"):
        return str(value)
    if key in ("font_weight",):
        return int(value) if value not in (None, 0) else None
    if key in ("vertical", "bubble_layout", "italic", "underline", "strikeout"):
        return bool(value)
    if key in ("alignment", "vertical_alignment"):
        return int(round(float(value)))
    return round(float(value), 4)


def _field_equal(key: str, first: Any, second: Any) -> bool:
    return _normalize_for_compare(key, first) == _normalize_for_compare(key, second)


def _apply_fields_to_raw(
    raw: Mapping[str, Any] | None, fields: Mapping[str, Any]
) -> dict[str, Any]:
    out = copy.deepcopy(raw) if isinstance(raw, Mapping) else {}
    ff = out.get("fontformat")
    if not isinstance(ff, dict):
        ff = {k: copy.deepcopy(out[k]) for k in _FF_FIELDS if k in out}
        out["fontformat"] = ff
    for key, value in fields.items():
        spec = FIELD_SPECS.get(key)
        if spec is None:
            raise KeyError(key)
        if spec.scope == "block":
            if key == "source":
                text = str(value).replace("\r\n", "\n").replace("\r", "\n")
                out["text"] = text.split("\n") if text else []
                tags = out.get("tags")
                if isinstance(tags, dict) and "ocr_low_conf" in tags:
                    tags = dict(tags)
                    tags.pop("ocr_low_conf", None)
                    if tags:
                        out["tags"] = tags
                    else:
                        out.pop("tags", None)
            elif key == "bubble_layout":
                if bool(value):
                    out["bubble_layout"] = True
                else:
                    out.pop("bubble_layout", None)
            else:
                out[key] = copy.deepcopy(value)
            continue
        ff[key] = copy.deepcopy(value)
        if key in out:
            out[key] = copy.deepcopy(value)
        if key == "alignment" and "_alignment" in out:
            out["_alignment"] = int(value)
        if key == "font_weight" and "bold" in out:
            out["bold"] = bool(int(value or 0) >= 600)
        if key == "frgb" and any(k in out for k in ("fg_r", "fg_g", "fg_b")):
            out["fg_r"], out["fg_g"], out["fg_b"] = [int(v) for v in value]
        if key == "srgb" and any(k in out for k in ("bg_r", "bg_g", "bg_b")):
            out["bg_r"], out["bg_g"], out["bg_b"] = [int(v) for v in value]
    if "translation" in fields and "rich_text" not in fields:
        # A new plain translation must not be shadowed by stale rich HTML.
        out["rich_text"] = ""
    return out


# ── project loading / page hashing ──────────────────────────────────────────


def _find_project_json(directory: Path) -> Path | None:
    preferred = directory / f"imgtrans_{directory.name}.json"
    if preferred.is_file():
        return preferred
    candidates = sorted(directory.glob("imgtrans_*.json"))
    if candidates:
        return candidates[0]
    candidates = sorted(p for p in directory.glob("*.json") if p.is_file())
    return candidates[0] if candidates else None


def _find_source_project_json(directory: Path) -> Path | None:
    preferred = directory / f"imgtrans_{directory.name}.json"
    if preferred.is_file():
        return preferred
    candidates = sorted(directory.glob("imgtrans_*.json"))
    if candidates:
        return candidates[0]
    for candidate in sorted(directory.glob("*.json")):
        if not candidate.is_file():
            continue
        try:
            payload = _read_json(candidate)
        except Exception:
            continue
        if isinstance(payload, dict) and isinstance(payload.get("pages"), dict):
            return candidate
    return None


def _link_or_copy_file(src: Path, dst: Path, *, force_copy: bool = False) -> bool:
    """Hardlink when possible (same volume), fall back to copying."""
    if not force_copy:
        try:
            os.link(src, dst)
            return True
        except OSError:
            pass
    shutil.copy2(src, dst)
    return False


def _copy_project_tree(
    source: Path, dest: Path, *, link_originals: bool = True
) -> dict[str, int]:
    """Copy a project directory, hardlinking top-level original images."""
    stats = {"originals_linked": 0, "originals_copied": 0}

    def copy_file(src_path: str, dst_path: str) -> str:
        src = Path(src_path)
        if link_originals and src.parent == source and src.suffix.lower() in _IMG_EXTS:
            if _link_or_copy_file(src, Path(dst_path)):
                stats["originals_linked"] += 1
            else:
                stats["originals_copied"] += 1
            return dst_path
        return shutil.copy2(src_path, dst_path)

    shutil.copytree(source, dest, copy_function=copy_file)
    return stats


def _inpainted_base_path(directory: Path, page_name: str) -> Path | None:
    candidates = [
        directory / "inpainted" / page_name,
        directory / "inpainted" / f"{Path(page_name).stem}.png",
    ]
    existing: list[Path] = []
    for candidate in dict.fromkeys(candidates):
        if candidate.is_file():
            existing.append(candidate)
    if not existing:
        return None
    if len(existing) == 1:
        return existing[0]
    return max(existing, key=lambda p: p.stat().st_mtime_ns)


def _page_base_hash(raw_blocks: Sequence[Any]) -> str:
    return hashlib.sha256(_canonical_json(list(raw_blocks)).encode("utf-8")).hexdigest()[:16]


def _project_base_hash(page_hashes: Mapping[str, str]) -> str:
    body = "\n".join(f"{name}:{page_hashes[name]}" for name in sorted(page_hashes))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


@dataclass
class ProjectRef:
    directory: Path
    json_path: Path | None
    name: str
    payload: dict[str, Any]
    page_names: list[str]

    def raw_blocks(self, page_name: str) -> list[Any]:
        pages = self.payload.get("pages")
        raw = pages.get(page_name) if isinstance(pages, dict) else None
        return copy.deepcopy(raw) if isinstance(raw, list) else []


def load_project(project_dir: str | Path) -> ProjectRef:
    directory = Path(project_dir).expanduser().resolve()
    if not directory.is_dir():
        raise ValueError(f"Project directory not found: {directory}")
    json_path = _find_project_json(directory)
    payload: dict[str, Any] = {}
    if json_path is not None:
        payload = _read_json(json_path)
        if not isinstance(payload, dict):
            raise ValueError(f"Project JSON is not an object: {json_path}")
    pages_json = payload.get("pages") if isinstance(payload.get("pages"), dict) else {}
    page_names = sorted(
        (
            item.name
            for item in directory.iterdir()
            if item.is_file() and item.suffix.lower() in _IMG_EXTS
        ),
        key=_natural_key,
    )
    if not page_names:
        page_names = sorted(
            (str(k) for k in pages_json if (directory / str(k)).exists()),
            key=_natural_key,
        )
    if not page_names:
        raise ValueError("No page images found in project directory")
    if json_path is None:
        raise ValueError(
            f"No project JSON found in {directory}; expected imgtrans_*.json"
        )
    return ProjectRef(directory, json_path, directory.name, payload, page_names)


def _load_qimage(path: Path) -> QImage:
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise RuntimeError(f"Cannot read image: {path}")
    return image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def _image_size(path: Path) -> tuple[int, int]:
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and size.width() > 0 and size.height() > 0:
        return size.width(), size.height()
    image = _load_qimage(path)
    return image.width(), image.height()


# ── measurement / diagnostics ───────────────────────────────────────────────


def _clip_text_overflow() -> bool:
    try:
        from utils.config import pcfg
        return bool(getattr(pcfg, "clip_text_overflow", True))
    except Exception:
        return True


def _block_checks(blk: AgentBlock, page_w: int, page_h: int) -> dict[str, Any]:
    x1, y1, x2, y2 = blk.xyxy
    w = max(1.0, float(x2 - x1))
    h = max(1.0, float(y2 - y1))
    checks: dict[str, Any] = {
        "has_text": False,
        "fits": True,
        "overflow": False,
        "flow_overflow": False,
        "needed_width": round(float(w), 2),
        "needed_height": round(float(h), 2),
    }
    text = _plain_text(blk)
    if not text.strip():
        return checks
    checks["has_text"] = True
    try:
        overflow, need_w, need_h = measure_block_render_metrics(blk, w, h)
        checks["overflow"] = bool(overflow)
        checks["needed_width"] = round(float(need_w), 2)
        checks["needed_height"] = round(float(need_h), 2)
    except Exception as exc:  # pragma: no cover - renderer failure surface
        checks["measure_error"] = str(exc)
    try:
        layout = measure_block_layout(blk, QRectF(0.0, 0.0, w, h), float(blk.font_size))
        checks["flow_overflow"] = bool(layout.flow_overflow)
        checks["fits"] = bool(layout.fits and not checks["overflow"])
        if not layout.ink.isEmpty():
            ink = layout.ink
            checks["ink_bbox"] = [
                round(x1 + ink.x(), 2),
                round(y1 + ink.y(), 2),
                round(x1 + ink.right(), 2),
                round(y1 + ink.bottom(), 2),
            ]
            checks["ink_fill"] = round(
                max(ink.width() / w, ink.height() / h), 3
            )
    except Exception as exc:  # pragma: no cover - renderer failure surface
        checks["fits"] = not checks["overflow"]
        checks.setdefault("measure_error", str(exc))
    source = _source_font_size_hint(blk)
    if source and source > 0:
        checks["font_ratio"] = round(float(blk.font_size) / source, 3)

    # Geometry bounds are reported per block as part of the diagnostic bundle.
    tolerance = 1.0
    in_bounds = (
        x1 >= -tolerance and y1 >= -tolerance
        and x2 <= page_w + tolerance and y2 <= page_h + tolerance
    )
    checks["in_bounds"] = bool(in_bounds)
    return checks


def _display_plain_text(blk: AgentBlock) -> str:
    """Plain text the renderer actually shows (rich_text wins when present)."""
    if blk.rich_text.strip():
        stripped = html.unescape(re.sub(r"<[^>]+>", "", blk.rich_text)).strip()
        if stripped:
            return stripped
    return blk.translation


def _line_extent(blk: AgentBlock, line: str) -> tuple[float, float]:
    probe = copy.copy(blk)
    probe.translation = line
    probe.rich_text = ""
    measure = measure_block_layout(
        probe,
        QRectF(0.0, 0.0, 1.0e6, 1.0e6),
        float(blk.font_size),
        flow_profile=None,
        include_ink=False,
    )
    return float(measure.width), float(measure.height)


def _block_attention(
    blk: AgentBlock, checks: Mapping[str, Any], page_w: int, page_h: int
) -> list[dict[str, Any]]:
    """High-signal checks an agent must inspect/triage before proposing."""
    flags: list[dict[str, Any]] = []
    source_raw = _source_lines_value(blk.raw)
    source = source_raw.strip()
    tags = blk.raw.get("tags") if isinstance(blk.raw, Mapping) else None
    if isinstance(tags, dict) and "ocr_low_conf" in tags:
        tag = tags.get("ocr_low_conf")
        score = tag.get("score") if isinstance(tag, dict) else tag
        flags.append(
            {
                "code": "ocr_low_conf",
                "message": "OCR result is low-confidence; verify source text against the image",
                "detail": {"score": score, "source": source_raw[:80]},
            }
        )
    if not source:
        flags.append(
            {
                "code": "missing_source",
                "message": "block has no source text; verify the crop or record a finding",
                "detail": {},
            }
        )
    if source and not checks.get("has_text"):
        flags.append(
            {
                "code": "missing_translation",
                "message": "source text has no translation or rich_text",
                "detail": {"source": source[:80]},
            }
        )
    text = _display_plain_text(blk).strip()
    if source and text:
        normalized_source = re.sub(r"\s+", "", source)
        normalized_text = re.sub(r"\s+", "", text)
        if len(normalized_source) > 1 and normalized_source == normalized_text:
            flags.append(
                {
                    "code": "source_untranslated",
                    "message": "translation is identical to source text",
                    "detail": {"text": text[:80]},
                }
            )
    if blk.translation.strip() and not blk.rich_text.strip():
        translation = blk.translation.replace("\r\n", "\n").replace("\r", "\n")
        if "\n" in translation:
            lines = [line for line in translation.split("\n") if line.strip()]
            if len(lines) > 1:
                orphans = []
                for line in lines:
                    compact = re.sub(r"\s+", "", line)
                    punctuation_only = bool(compact) and all(
                        unicodedata.category(ch).startswith(("P", "S"))
                        for ch in compact
                    )
                    if len(compact) == 1 or (
                        punctuation_only and len(compact) <= 2
                    ):
                        orphans.append(line.strip()[:40])
                if orphans:
                    flags.append(
                        {
                            "code": "orphan_line",
                            "message": "a line is a single character or punctuation only",
                            "detail": {"lines": orphans},
                        }
                    )
                width = max(1.0, float(blk.xyxy[2] - blk.xyxy[0]))
                height = max(1.0, float(blk.xyxy[3] - blk.xyxy[1]))
                overlong: list[str] = []
                for line in lines:
                    try:
                        natural_w, natural_h = _line_extent(blk, line)
                    except Exception:
                        continue
                    need = natural_h if blk.vertical else natural_w
                    limit = height if blk.vertical else width
                    if need > limit + 0.5:
                        overlong.append(line.strip()[:40])
                if overlong:
                    flags.append(
                        {
                            "code": "line_rewrap",
                            "message": "explicit line exceeds the block box and will be rewrapped",
                            "detail": {
                                "axis": "height" if blk.vertical else "width",
                                "lines": overlong,
                            },
                        }
                    )
    stroke = float(blk.stroke_width or 0.0)
    if stroke > _HEAVY_STROKE_THRESHOLD:
        flags.append(
            {
                "code": "heavy_stroke",
                "message": "stroke_width is unusually large (it is a multiple of font size)",
                "detail": {"stroke_width": round(stroke, 3)},
            }
        )
    return flags


def _block_summary(
    raw: Mapping[str, Any],
    bid: int,
    page_name: str,
    page_index: int,
    page_w: int,
    page_h: int,
) -> dict[str, Any]:
    blk = AgentBlock(raw, bid)
    source = _source_font_size_hint(blk)
    checks = _block_checks(blk, page_w, page_h)
    return {
        "id": bid,
        "ref": f"{page_index}:{bid}",
        "source": _source_lines_value(raw),
        "translation": blk.translation,
        "rich_text": blk.rich_text,
        "xyxy": [round(v, 2) for v in blk.xyxy],
        "angle": round(float(blk.angle or 0.0), 2),
        "vertical": bool(blk.vertical),
        "alignment": int(blk.alignment or 0),
        "vertical_alignment": int(getattr(blk, "vertical_alignment", 0) or 0),
        "font_family": str(blk.font_family or ""),
        "font_size": round(float(blk.font_size), 2),
        "font_weight": int(blk.font_weight) if blk.font_weight else 400,
        "line_spacing": round(float(blk.line_spacing), 3),
        "letter_spacing": round(float(blk.letter_spacing), 3),
        "italic": bool(blk.italic),
        "underline": bool(blk.underline),
        "strikeout": bool(blk.strikeout),
        "frgb": _rgb3(blk.frgb),
        "srgb": _rgb3(blk.srgb),
        "stroke_width": round(float(blk.stroke_width or 0.0), 2),
        "bubble_layout": bool(blk.bubble_layout),
        "bubble_shape": blk.bubble_shape is not None,
        "layout_constraint": (
            "bubble"
            if blk.bubble_layout and blk.bubble_shape is not None
            else "box"
        ),
        "det_model": blk.det_model,
        "label": blk.label,
        "source_font_size": round(source, 2) if source else None,
        "checks": checks,
        "attention": _block_attention(blk, checks, page_w, page_h),
    }


def _block_summaries(
    raw_blocks: Sequence[Any],
    page_name: str,
    page_index: int,
    page_w: int,
    page_h: int,
) -> list[dict[str, Any]]:
    return [
        _block_summary(raw, bid, page_name, page_index, page_w, page_h)
        for bid, raw in enumerate(raw_blocks)
    ]


# ── rendering ───────────────────────────────────────────────────────────────


def _block_texture(
    blk: AgentBlock, asset_dir: Path
) -> tuple[QImage, int, int, int]:
    """Render one block texture exactly like the QML controller does."""
    x1, y1, x2, y2 = blk.xyxy
    base_w = max(1, int(round(x2 - x1)))
    base_h = max(1, int(round(y2 - y1)))
    width, height = base_w, base_h
    if not _clip_text_overflow():
        try:
            overflow, render_w, render_h = measure_block_render_metrics(
                blk, base_w, base_h
            )
            if overflow:
                width = max(width, int(render_w + 0.999))
                height = max(height, int(render_h + 0.999))
        except Exception:
            pass
    pad = 0
    try:
        raw_pad = float(block_effect_padding(blk))
        if raw_pad > 0.0:
            pad = int(math.ceil(raw_pad))
    except Exception:
        pad = 0
    image = QImage(
        width + 2 * pad, height + 2 * pad, QImage.Format.Format_ARGB32_Premultiplied
    )
    image.fill(Qt.GlobalColor.transparent)
    paint_block_text_image(image, blk, asset_dir=str(asset_dir), padding=float(pad))
    return image, base_w, base_h, pad


def render_page_image(
    base_image: QImage, raw_blocks: Sequence[Any], asset_dir: Path
) -> QImage:
    page = base_image.copy()
    painter = QPainter(page)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    try:
        for bid, raw in enumerate(raw_blocks):
            blk = AgentBlock(raw, bid)
            if not _plain_text(blk).strip():
                continue
            texture, base_w, base_h, pad = _block_texture(blk, asset_dir)
            if texture.isNull():
                continue
            x1, y1 = blk.xyxy[0], blk.xyxy[1]
            painter.save()
            painter.translate(x1 + base_w / 2.0, y1 + base_h / 2.0)
            if abs(float(blk.angle or 0.0)) > 1e-6:
                painter.rotate(float(blk.angle))
            painter.drawImage(
                QRectF(
                    -base_w / 2.0 - pad,
                    -base_h / 2.0 - pad,
                    float(texture.width()),
                    float(texture.height()),
                ),
                texture,
            )
            painter.restore()
    finally:
        painter.end()
    return page


def _bounded_preview(image: QImage, max_width: int, max_height: int) -> QImage:
    scale = min(1.0, max_width / image.width(), max_height / image.height())
    if scale == 1.0:
        return image
    return image.scaled(
        max(1, round(image.width() * scale)), max(1, round(image.height() * scale)),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def _draw_preview_blocks(
    painter: QPainter, blocks: Sequence[dict[str, Any]], rect: QRectF,
    page_size: tuple[int, int],
) -> None:
    sx, sy = rect.width() / page_size[0], rect.height() / page_size[1]
    label_font = QFont()
    label_font.setPixelSize(11)
    painter.setFont(label_font)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for block in blocks:
        x1, y1, x2, y2 = block["xyxy"]
        box = QRectF(
            rect.x() + x1 * sx, rect.y() + y1 * sy,
            (x2 - x1) * sx, (y2 - y1) * sy,
        )
        checks = block["checks"]
        if not checks.get("has_text"):
            color = QColor(230, 140, 0)
        elif not checks.get("fits", True):
            color = QColor(220, 30, 30)
        else:
            color = QColor(20, 150, 60)
        painter.setPen(QPen(color, 1))
        painter.drawRect(box)
        painter.drawText(QPointF(box.x(), max(rect.y() + 11, box.y() - 2)), block["ref"])


def _make_contact_sheets(
    rendered: Sequence[dict[str, Any]], out_dir: Path, sheet_size: int,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    sheets: list[Path] = []
    cell_w, cell_h = 340, 490
    margin, caption_h = 12, 22
    caption_font = QFont()
    caption_font.setPixelSize(12)
    for sheet_index, start in enumerate(range(0, len(rendered), sheet_size), start=1):
        group = rendered[start : start + sheet_size]
        cols = min(3, len(group))
        rows = math.ceil(len(group) / cols)
        sheet = QImage(
            cols * (cell_w + margin) + margin,
            rows * (cell_h + caption_h + margin) + margin,
            QImage.Format.Format_RGB32,
        )
        sheet.fill(QColor(245, 245, 245))
        painter = QPainter(sheet)
        try:
            for pos, entry in enumerate(group):
                row, col = divmod(pos, cols)
                cell_x = margin + col * (cell_w + margin)
                cell_y = margin + row * (cell_h + caption_h + margin)
                tile = _bounded_preview(entry["image"], cell_w, cell_h)
                dx = cell_x + (cell_w - tile.width()) // 2
                dy = cell_y + (cell_h - tile.height()) // 2
                painter.drawImage(dx, dy, tile)
                _draw_preview_blocks(
                    painter, entry["blocks"], QRectF(dx, dy, tile.width(), tile.height()),
                    entry["size"],
                )
                painter.setFont(caption_font)
                painter.setPen(QPen(QColor(40, 40, 40), 1))
                painter.drawText(
                    QPointF(cell_x + 2, cell_y + cell_h + 16),
                    f"{entry['page_index']}  {entry['name']}",
                )
        finally:
            painter.end()
        sheet_path = out_dir / f"sheet_{sheet_index:02d}.jpg"
        sheet.save(str(sheet_path), "JPG", 88)
        sheets.append(sheet_path)
    return sheets


def _small_effect_tiles(
    original: QImage, blocks: Sequence[dict[str, Any]],
):
    width, height = original.width(), original.height()
    limit = _SMALL_EFFECT_MAX_EDGE * max(width, height) / _PREVIEW_MAX_EDGE
    body_boxes = [b["xyxy"] for b in blocks if b["label"] != "onomatopoeia"]
    for block in blocks:
        if (block["label"] != "onomatopoeia" or block["bubble_shape"]
                or block["checks"]["has_text"]):
            continue
        x1, y1, x2, y2 = block["xyxy"]
        box_w, box_h = x2 - x1, y2 - y1
        long = max(box_w, box_h)
        if min(box_w, box_h) <= 0 or long > limit:
            continue
        if x2 <= 0 or y2 <= 0 or x1 >= width or y1 >= height:
            continue
        if any(
            max(0, min(x2, r) - max(x1, l)) * max(0, min(y2, b) - max(y1, t))
            >= 0.2 * box_w * box_h
            for l, t, r, b in body_boxes
        ):
            continue
        left, top, right, bottom = _crop_region(
            block["xyxy"], width, height, max(2, math.ceil(long * 0.15)),
        )
        tile = original.copy(left, top, right - left, bottom - top)
        yield block["ref"], _bounded_preview(tile, _EFFECT_TILE_EDGE, _EFFECT_TILE_EDGE)


def _save_labeled_crops(
    tiles: Sequence[tuple[str, QImage]], path: Path, columns: int,
) -> None:
    cols = min(columns, len(tiles))
    rows = math.ceil(len(tiles) / cols)
    margin, caption = 8, 18
    cell_w = max(56, *(tile.width() for _, tile in tiles)) + margin
    cell_h = max(tile.height() for _, tile in tiles) + margin + caption
    image = QImage(cols * cell_w + margin, rows * cell_h + margin, QImage.Format.Format_RGB32)
    image.fill(QColor(237, 237, 237))
    painter = QPainter(image)
    try:
        font = QFont()
        font.setPixelSize(13)
        painter.setFont(font)
        for pos, (ref, tile) in enumerate(tiles):
            row, col = divmod(pos, cols)
            x, y = margin + col * cell_w, margin + row * cell_h
            painter.drawText(x, y + 13, ref)
            painter.drawImage(x, y + caption, tile)
    finally:
        painter.end()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not image.save(str(path), "PNG"):
        raise RuntimeError(f"Cannot write preview: {path}")


def _save_effect_sheet(
    tiles: Sequence[tuple[str, QImage]], work: Path, sheet_index: int,
) -> dict[str, Any]:
    rel = f"preview/small_effects/sheet_{sheet_index:02d}.png"
    _save_labeled_crops(tiles, work / rel, _EFFECT_SHEET_COLS)
    return {"path": rel, "refs": [ref for ref, _ in tiles]}


def _clipped_box(
    xyxy: Sequence[float], width: int, height: int,
) -> tuple[float, float, float, float] | None:
    if not isinstance(xyxy, (list, tuple)) or len(xyxy) < 4:
        return None
    x1, x2 = sorted((float(xyxy[0]), float(xyxy[2])))
    y1, y2 = sorted((float(xyxy[1]), float(xyxy[3])))
    x1, y1 = max(0.0, x1), max(0.0, y1)
    x2, y2 = min(float(width), x2), min(float(height), y2)
    return (x1, y1, x2, y2) if x2 > x1 and y2 > y1 else None


def _box_gap(a: Sequence[float], b: Sequence[float]) -> float:
    dx = max(0.0, b[0] - a[2], a[0] - b[2])
    dy = max(0.0, b[1] - a[3], a[1] - b[3])
    return math.hypot(dx, dy)


def _auto_region_groups(
    blocks: Sequence[dict[str, Any]], width: int, height: int,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Group nearby text blocks into local evidence windows, without OCR edits."""
    remaining: list[tuple[dict[str, Any], tuple[float, float, float, float]]] = []
    skipped: list[str] = []
    for block in blocks:
        if block.get("label") == "onomatopoeia":
            continue
        box = _clipped_box(block["xyxy"], width, height)
        if box is None:
            skipped.append(str(block["ref"]))
        else:
            remaining.append((block, box))
    if not remaining:
        return [], skipped
    short_edge = min(width, height)
    gap = max(_REGION_MIN_GAP, _REGION_GAP_RATIO * short_edge)
    span = max(_PREVIEW_MAX_EDGE, _REGION_SPAN_RATIO * short_edge)
    groups: list[dict[str, Any]] = []
    while remaining:
        seed = min(
            remaining,
            key=lambda item: (item[1][1], item[1][0], item[0]["id"]),
        )
        remaining.remove(seed)
        seed_box = seed[1]
        members = [seed]
        bbox = list(seed_box)
        while len(members) < _REGION_MAX_BLOCKS:
            options = []
            for item in remaining:
                distance = _box_gap(bbox, item[1])
                if distance > gap:
                    continue
                candidate = [
                    min(bbox[0], item[1][0]), min(bbox[1], item[1][1]),
                    max(bbox[2], item[1][2]), max(bbox[3], item[1][3]),
                ]
                if max(candidate[2] - candidate[0], candidate[3] - candidate[1]) > span:
                    continue
                options.append((
                    distance, item[1][1], item[1][0], item[0]["id"], item, candidate,
                ))
            if not options:
                break
            *_, chosen, candidate = min(options)
            members.append(chosen)
            remaining.remove(chosen)
            bbox = candidate
        members.sort(key=lambda item: (item[1][1], item[1][0], item[0]["id"]))
        groups.append({
            "blocks": [item[0] for item in members],
            "bbox": [bbox[0], bbox[1], bbox[2], bbox[3]],
        })
    return groups, skipped


def _frame_region(image: QImage, blocks: Sequence[dict[str, Any]], region: Sequence[float], page_size: tuple[int, int]) -> None:
    rx1, ry1, rx2, ry2 = region
    sx, sy = image.width() / max(1.0, rx2 - rx1), image.height() / max(1.0, ry2 - ry1)
    painter = QPainter(image)
    try:
        font = QFont()
        font.setPixelSize(13)
        font.setBold(True)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        for block in blocks:
            box = _clipped_box(block["xyxy"], *page_size)
            if box is None:
                continue
            x1, y1 = max(box[0], rx1), max(box[1], ry1)
            x2, y2 = min(box[2], rx2), min(box[3], ry2)
            if x2 <= x1 or y2 <= y1:
                continue
            rect = QRectF((x1 - rx1) * sx, (y1 - ry1) * sy,
                          (x2 - x1) * sx, (y2 - y1) * sy)
            color = QColor(20, 150, 60) if block["checks"].get("has_text") else QColor(230, 140, 0)
            painter.setPen(QPen(color, 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            ref = str(block["ref"])
            label_w = metrics.horizontalAdvance(ref) + 6
            label_h = metrics.height() + 2
            lx = min(max(rect.left(), 2.0), max(2.0, image.width() - label_w - 2.0))
            ly = rect.top() - label_h - 1.0
            if ly < 1.0:
                ly = min(max(1.0, rect.top() + 1.0), max(1.0, image.height() - label_h - 1.0))
            painter.fillRect(QRectF(lx, ly, label_w, label_h), QColor(255, 255, 255, 220))
            painter.setPen(QPen(QColor(25, 25, 25), 1))
            painter.drawText(QPointF(lx + 3, ly + metrics.ascent() + 1), ref)
    finally:
        painter.end()


def _save_source_regions(
    original: QImage, blocks: Sequence[dict[str, Any]], page_index: int,
    page_name: str, width: int, height: int, folder: Path, *, pad: int,
    relative_to: Path | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    groups, skipped = _auto_region_groups(blocks, width, height)
    if not groups:
        return [], skipped
    folder.mkdir(parents=True, exist_ok=True)
    text_blocks = [b for b in blocks if b.get("label") != "onomatopoeia"]
    context = max(int(pad), int(round(_REGION_PAD_RATIO * min(width, height))))
    entries: list[dict[str, Any]] = []
    for seq, group in enumerate(groups, start=1):
        region = _crop_region(group["bbox"], width, height, context)
        x1, y1, x2, y2 = region
        crop = original.copy(x1, y1, x2 - x1, y2 - y1)
        preview = _bounded_preview(crop, _PREVIEW_MAX_EDGE, _PREVIEW_MAX_EDGE)
        visible = [
            b for b in text_blocks
            if (box := _clipped_box(b["xyxy"], width, height)) is not None
            and box[0] < x2 and box[2] > x1 and box[1] < y2 and box[3] > y1
        ]
        _frame_region(preview, visible, region, (width, height))
        target = folder / f"{page_index:02d}_{seq:02d}.png"
        if not preview.save(str(target), "PNG"):
            raise RuntimeError(f"Cannot write region preview: {target}")
        path = target.relative_to(relative_to).as_posix() if relative_to else str(target)
        entries.append({
            "path": path,
            "page": page_name,
            "page_index": page_index,
            "refs": [str(b["ref"]) for b in group["blocks"]],
            "visible_refs": [str(b["ref"]) for b in visible],
            "region": [x1, y1, x2, y2],
            "size": [preview.width(), preview.height()],
        })
    return entries, skipped


# ── work context (package + draft + project verification) ───────────────────


@dataclass
class WorkContext:
    work: Path
    package: dict[str, Any]
    project: ProjectRef
    page_order: list[str]
    pages_by_name: dict[str, dict[str, Any]]
    base_blocks: dict[str, list[Any]]
    overrides: dict[str, dict[str, dict[str, Any]]]
    effective_blocks: dict[str, list[Any]]


def _draft_path(work: Path) -> Path:
    return work / "draft.json"


def _load_overrides(work: Path, package: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    path = _draft_path(work)
    if not path.is_file():
        return {}
    draft = _read_json(path)
    if not isinstance(draft, dict):
        raise ValueError(f"Draft is not an object: {path}")
    expected = package.get("project", {}).get("base_hash")
    if draft.get("base_hash") != expected:
        raise ValueError(
            "draft.json belongs to a different package base; re-run package or reset draft"
        )
    overrides: dict[str, dict[str, dict[str, Any]]] = {}
    pages = draft.get("pages")
    if not isinstance(pages, dict):
        return overrides
    packaged = {page["name"] for page in package.get("pages", [])}
    for page_name, entries in pages.items():
        if page_name not in packaged or not isinstance(entries, list):
            continue
        bucket: dict[str, dict[str, Any]] = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            bid = entry.get("id")
            if not isinstance(bid, int) or isinstance(bid, bool) or bid < 0:
                continue
            fields: dict[str, Any] = {}
            for key, value in entry.items():
                if key == "id":
                    continue
                if key not in FIELD_SPECS:
                    raise ValueError(
                        f"draft.json {page_name}:{bid}: unknown field {key!r}"
                    )
                fields[key] = _normalize_field_value(key, value)
            if fields:
                bucket[str(bid)] = fields
        if bucket:
            overrides[page_name] = bucket
    return overrides


def _write_overrides(
    work: Path,
    package: dict[str, Any],
    page_order: Sequence[str],
    overrides: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> Path:
    pages: dict[str, list[dict[str, Any]]] = {}
    for page_name in page_order:
        entries = overrides.get(page_name) or {}
        rows: list[dict[str, Any]] = []
        for bid_key in sorted(entries, key=lambda key: int(key)):
            fields = entries[bid_key]
            if fields:
                rows.append({"id": int(bid_key), **copy.deepcopy(dict(fields))})
        if rows:
            pages[page_name] = rows
    draft = {
        "schema": SCHEMA,
        "type": "typeset_draft",
        "project": package.get("project", {}),
        "base_hash": package.get("project", {}).get("base_hash"),
        "pages": pages,
    }
    return _write_json(_draft_path(work), draft)


def _package_pages(package: dict[str, Any]) -> tuple[list[str], dict[str, dict[str, Any]]]:
    pages = package.get("pages")
    if not isinstance(pages, list) or not pages:
        raise ValueError("package.json has no pages")
    order = [page["name"] for page in pages]
    by_name = {page["name"]: page for page in pages}
    return order, by_name


def load_work_context(work_dir: str | Path) -> WorkContext:
    work = Path(work_dir).expanduser().resolve()
    package_path = work / "package.json"
    if not package_path.is_file():
        raise ValueError(f"package.json not found in {work}; run package first")
    package = _read_json(package_path)
    project_info = package.get("project") or {}
    project_dir = project_info.get("directory")
    if not project_dir:
        raise ValueError("package.json is missing project.directory")
    project = load_project(project_dir)
    order, by_name = _package_pages(package)
    base_blocks: dict[str, list[Any]] = {}
    for page_name in order:
        if page_name not in project.page_names:
            raise ValueError(f"Packaged page missing from project: {page_name}")
        raw = project.raw_blocks(page_name)
        expected_hash = (package.get("page_hashes") or {}).get(page_name)
        if expected_hash and _page_base_hash(raw) != expected_hash:
            raise ValueError(
                f"Project page {page_name} changed since package was created; "
                "re-run package on the current project"
            )
        base_blocks[page_name] = raw
    overrides = _load_overrides(work, package)
    base_hash = project_info.get("base_hash")
    if base_hash and _project_base_hash(
        {name: _page_base_hash(base_blocks[name]) for name in order}
    ) != base_hash:
        raise ValueError("Project base hash does not match package; re-run package")
    effective_blocks: dict[str, list[Any]] = {}
    for page_name in order:
        raw_list = copy.deepcopy(base_blocks[page_name])
        bucket = overrides.get(page_name) or {}
        for bid_key, fields in bucket.items():
            bid = int(bid_key)
            if 0 <= bid < len(raw_list):
                raw_list[bid] = _apply_fields_to_raw(raw_list[bid], fields)
        effective_blocks[page_name] = raw_list
    return WorkContext(
        work=work,
        package=package,
        project=project,
        page_order=order,
        pages_by_name=by_name,
        base_blocks=base_blocks,
        overrides=overrides,
        effective_blocks=effective_blocks,
    )


def _select_pages(ctx: WorkContext, pages_spec: str | None) -> list[str]:
    if not pages_spec:
        return list(ctx.page_order)
    total = int(ctx.package.get("project", {}).get("total_pages") or 0)
    if total <= 0:
        total = max(
            [page["page_index"] for page in ctx.pages_by_name.values()] + [0]
        ) + 1
    wanted = set(parse_page_spec(pages_spec, total))
    selected = [
        name for name in ctx.page_order
        if int(ctx.pages_by_name[name]["page_index"]) in wanted
    ]
    missing = sorted(wanted - {int(ctx.pages_by_name[n]["page_index"]) for n in selected})
    if missing:
        raise ValueError(
            "Requested pages are not in this package: "
            + ", ".join(str(i) for i in missing)
        )
    return selected


def _base_image_path(
    project: ProjectRef, page_name: str
) -> tuple[Path, Path, Path]:
    original = project.directory / page_name
    inpainted = _inpainted_base_path(project.directory, page_name)
    base = inpainted if inpainted is not None else original
    return original, base, inpainted or original


def _block_image_sizes(project: ProjectRef, page_name: str) -> tuple[int, int]:
    original, base, _ = _base_image_path(project, page_name)
    try:
        return _image_size(original)
    except Exception:
        return _image_size(base)


# ── workspace preparation ───────────────────────────────────────────────────


def prepare_workspace(
    source_dir: str | Path,
    workspace_dir: str | Path,
    *,
    name: str | None = None,
    copy_originals: bool = False,
) -> dict[str, Any]:
    """Create the standard job layout from an image or project directory.

    Layout::

        <workspace>/
          <name>/              # Ballon project (images + imgtrans_<name>.json)
          <name>_ai_work/      # CLI work directory
          <name>_ai_review/    # reserved apply destination (created by apply)

    Originals are hardlinked when possible (copy fallback) so the CLI-side and
    review copies share storage with the canonical project.
    """
    source = Path(source_dir).expanduser().resolve()
    if not source.is_dir():
        raise ValueError(f"Source directory not found: {source}")
    workspace = Path(workspace_dir).expanduser().resolve()
    if workspace == source or source in workspace.parents:
        raise ValueError("Workspace must be outside the source directory")
    clean_name = (name if name is not None else source.name).strip()
    if not clean_name or Path(clean_name).name != clean_name or clean_name in (".", ".."):
        raise ValueError("name must be a single directory name")
    project_dir = workspace / clean_name
    work_dir = workspace / f"{clean_name}_ai_work"
    review_dir = workspace / f"{clean_name}_ai_review"
    for existing in (project_dir, work_dir, review_dir):
        if existing.exists():
            raise ValueError(f"Target already exists: {existing}")

    images = sorted(
        (
            item
            for item in source.iterdir()
            if item.is_file() and item.suffix.lower() in _IMG_EXTS
        ),
        key=lambda item: _natural_key(item.name),
    )
    if not images:
        raise ValueError(f"No images found in source directory: {source}")
    source_json = _find_source_project_json(source)
    source_payload: dict[str, Any] = {}
    if source_json is not None:
        loaded = _read_json(source_json)
        if isinstance(loaded, dict):
            source_payload = loaded

    workspace.mkdir(parents=True, exist_ok=True)
    project_dir.mkdir(parents=False, exist_ok=False)
    linked = 0
    copied = 0
    for image in images:
        if _link_or_copy_file(
            image, project_dir / image.name, force_copy=copy_originals
        ):
            linked += 1
        else:
            copied += 1
    if source_json is not None:
        excluded_names = {
            source_json.name,
            ".ballon_ai_draft.json",
            "AI_REVIEW.md",
        }
        for item in source.iterdir():
            if item.name in excluded_names:
                continue
            if item.is_file():
                if item.suffix.lower() in _IMG_EXTS:
                    continue
                if item.suffix.lower() == ".json" and item.name.startswith("imgtrans_"):
                    continue
                shutil.copy2(item, project_dir / item.name)
            elif item.is_dir():
                shutil.copytree(item, project_dir / item.name)
        payload = source_payload
        pages = payload.get("pages")
        if not isinstance(pages, dict):
            pages = {}
            payload["pages"] = pages
    else:
        payload = {"pages": {}}
        pages = payload["pages"]
    page_names = [image.name for image in images]
    for page_name in page_names:
        if page_name not in pages:
            pages[page_name] = []
    payload["directory"] = str(project_dir)
    current = payload.get("current_img")
    if not isinstance(current, str) or current not in page_names:
        payload["current_img"] = page_names[0]
    target_json = project_dir / f"imgtrans_{clean_name}.json"
    _write_json(target_json, payload)
    work_dir.mkdir(parents=False, exist_ok=False)
    block_count = sum(
        len(pages[name]) for name in page_names if isinstance(pages.get(name), list)
    )
    result: dict[str, Any] = {
        "ok": True,
        "workspace": str(workspace),
        "source": str(source),
        "source_kind": "project" if source_json is not None else "images",
        "project_dir": str(project_dir),
        "project_json": str(target_json),
        "work_dir": str(work_dir),
        "review_dir": str(review_dir),
        "images": len(images),
        "blocks": block_count,
        "originals_linked": linked,
        "originals_copied": copied,
        "next": [
            f"package {project_dir} -w {work_dir}  # numbered previews, source_regions and small-effect sheets",
            "edit / fit ... -> qa -> inspect -> review -> propose",
            f"apply {project_dir} <work_dir>/proposal.json --dest {review_dir}",
        ],
    }
    if block_count == 0:
        result["note"] = (
            "No text blocks in the prepared project yet; run detection/OCR on "
            "the project before typesetting."
        )
    return result


# ── package / show / edit / fit ─────────────────────────────────────────────


def build_package(
    project_dir: str | Path,
    work_dir: str | Path,
    *,
    pages: str | None = None,
    sheet_size: int = _CONTACT_SHEET_CAPACITY,
) -> dict[str, Any]:
    sheet_size = min(_CONTACT_SHEET_CAPACITY, max(1, int(sheet_size)))
    project = load_project(project_dir)
    total = len(project.page_names)
    page_indices = parse_page_spec(pages, total)
    work = Path(work_dir).expanduser().resolve()
    if work == project.directory or project.directory in work.parents:
        raise ValueError("work directory must be outside the source project directory")
    work.mkdir(parents=True, exist_ok=True)
    preview_dir = work / "preview"
    if preview_dir.exists():
        shutil.rmtree(preview_dir)
    preview_pages_dir = preview_dir / "pages"
    preview_pages_dir.mkdir(parents=True, exist_ok=True)
    (preview_dir / "source").mkdir()

    page_hashes: dict[str, str] = {}
    packed_pages: list[dict[str, Any]] = []
    rendered_entries: list[dict[str, Any]] = []
    effect_sheets: list[dict[str, Any]] = []
    effect_tiles: list[tuple[str, QImage]] = []
    source_regions: list[dict[str, Any]] = []
    skipped_regions: list[str] = []
    for page_index in page_indices:
        page_name = project.page_names[page_index]
        raw_blocks = project.raw_blocks(page_name)
        page_hashes[page_name] = _page_base_hash(raw_blocks)
        width, height = _block_image_sizes(project, page_name)
        summaries = _block_summaries(raw_blocks, page_name, page_index, width, height)
        original, base_path, _ = _base_image_path(project, page_name)
        original_image = _load_qimage(original)
        regions, skipped = _save_source_regions(
            original_image, summaries, page_index, page_name, width, height,
            preview_dir / "regions", pad=28, relative_to=work,
        )
        source_regions.extend(regions)
        skipped_regions.extend(skipped)
        for tile in _small_effect_tiles(original_image, summaries):
            effect_tiles.append(tile)
            if len(effect_tiles) == _EFFECT_SHEET_CAPACITY:
                effect_sheets.append(_save_effect_sheet(effect_tiles, work, len(effect_sheets) + 1))
                effect_tiles.clear()
        source_preview_rel = f"preview/source/{page_index:02d}.jpg"
        source_preview = _bounded_preview(original_image, _PREVIEW_MAX_EDGE, _PREVIEW_MAX_EDGE).copy()
        painter = QPainter(source_preview)
        try:
            _draw_preview_blocks(
                painter, summaries,
                QRectF(0, 0, source_preview.width(), source_preview.height()), (width, height),
            )
        finally:
            painter.end()
        if not source_preview.save(str(work / source_preview_rel), "JPG", 90):
            raise RuntimeError(f"Cannot write preview: {source_preview_rel}")
        base_image = original_image if base_path == original else _load_qimage(base_path)
        rendered_image = render_page_image(base_image, raw_blocks, project.directory)
        preview = _bounded_preview(rendered_image, _PREVIEW_MAX_EDGE, _PREVIEW_MAX_EDGE)
        preview_rel = f"preview/pages/{Path(page_name).stem}.png"
        if not preview.save(str(work / preview_rel), "PNG"):
            raise RuntimeError(f"Cannot write preview: {preview_rel}")
        entry = {
            "page_index": page_index,
            "name": page_name,
            "width": width,
            "height": height,
            "original_image": page_name,
            "base_image": str(base_path.relative_to(project.directory)).replace("\\", "/"),
            "source_preview": source_preview_rel,
            "preview": preview_rel,
            "block_count": len(raw_blocks),
            "text_block_count": sum(1 for b in summaries if b["checks"]["has_text"]),
            "blocks": summaries,
        }
        packed_pages.append(entry)
        rendered_entries.append(
            {
                "page_index": page_index,
                "name": page_name,
                "image": preview,
                "size": (width, height),
                "blocks": summaries,
            }
        )

    if effect_tiles:
        effect_sheets.append(_save_effect_sheet(effect_tiles, work, len(effect_sheets) + 1))
    sheets = _make_contact_sheets(
        rendered_entries, preview_dir / "sheets", sheet_size=sheet_size
    )
    sheet_rel = [str(p.relative_to(work)).replace("\\", "/") for p in sheets]
    sheet_by_page = {
        entry["name"]: sheet_rel[pos // sheet_size]
        for pos, entry in enumerate(rendered_entries)
    }
    for entry in packed_pages:
        entry["sheet"] = sheet_by_page.get(entry["name"])

    base_hash = _project_base_hash(page_hashes)
    package = {
        "schema": SCHEMA,
        "type": "typeset_package",
        "created": int(time.time()),
        "project": {
            "directory": str(project.directory),
            "json_path": str(project.json_path),
            "name": project.name,
            "total_pages": total,
            "base_hash": base_hash,
        },
        "page_hashes": page_hashes,
        "pages": packed_pages,
        "source_regions": source_regions,
        "skipped_region_blocks": skipped_regions,
        "small_effect_sheets": effect_sheets,
        "capabilities": _CAPABILITY_SUMMARY,
    }
    _write_json(work / "package.json", package)
    _write_overrides(work, package, [p["name"] for p in packed_pages], {})
    (work / "qa.json").unlink(missing_ok=True)
    (work / "proposal.json").unlink(missing_ok=True)
    (work / "review.json").unlink(missing_ok=True)
    shutil.rmtree(work / "inspect", ignore_errors=True)
    return {
        "ok": True,
        "work": str(work),
        "package": str(work / "package.json"),
        "draft": str(_draft_path(work)),
        "pages": len(packed_pages),
        "blocks": sum(p["block_count"] for p in packed_pages),
        "text_blocks": sum(p["text_block_count"] for p in packed_pages),
        "sheets": sheet_rel,
        "source_regions": [entry["path"] for entry in source_regions],
        "source_region_count": len(source_regions),
        "small_effect_sheets": [sheet["path"] for sheet in effect_sheets],
        "small_effect_blocks": sum(len(sheet["refs"]) for sheet in effect_sheets),
        "base_hash": base_hash,
    }


def _select_refs(
    ctx: WorkContext, ids_spec: str | None
) -> set[tuple[str, int]]:
    if not ids_spec:
        return set()
    result: set[tuple[str, int]] = set()
    by_page_index = {
        int(page["page_index"]): name for name, page in ctx.pages_by_name.items()
    }
    for raw_ref in ids_spec.split(","):
        raw_ref = raw_ref.strip()
        if not raw_ref:
            continue
        page_index, bid = parse_ref(raw_ref)
        page_name = by_page_index.get(page_index)
        if page_name is None:
            raise ValueError(f"block ref {raw_ref!r}: page not in package")
        count = len(ctx.effective_blocks[page_name])
        if bid < 0 or bid >= count:
            raise ValueError(f"block ref {raw_ref!r}: block id out of range 0-{count - 1}")
        result.add((page_name, bid))
    return result


def show_blocks(
    work_dir: str | Path,
    *,
    pages: str | None = None,
    ids: str | None = None,
) -> dict[str, Any]:
    ctx = load_work_context(work_dir)
    selected_pages = _select_pages(ctx, pages)
    selected_refs = _select_refs(ctx, ids)
    blocks_out: list[dict[str, Any]] = []
    for page_name in selected_pages:
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        width, height = int(page["width"]), int(page["height"])
        for bid, raw in enumerate(ctx.effective_blocks[page_name]):
            if selected_refs and (page_name, bid) not in selected_refs:
                continue
            blocks_out.append(
                _block_summary(raw, bid, page_name, page_index, width, height)
            )
    return {
        "ok": True,
        "work": str(ctx.work),
        "base_hash": ctx.package["project"]["base_hash"],
        "draft_overrides": sum(
            len(entries) for entries in ctx.overrides.values()
        ),
        "blocks": blocks_out,
    }


def _normalize_translation(text: str) -> str:
    text = re.sub(r"(?:[…⋯︙]|[.．]{3,})+", "…", text)
    for start, end, symbol in reversed(find_conversions(text)):
        text = text[:start] + symbol + text[end:]
    return text


def edit_draft(
    work_dir: str | Path,
    patch: Mapping[str, Any],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    ctx = load_work_context(work_dir)
    if not isinstance(patch, Mapping):
        raise ValueError("patch must be a JSON object")
    pages_patch = patch.get("pages")
    if not isinstance(pages_patch, Mapping) or not pages_patch:
        raise ValueError("patch requires a non-empty 'pages' object")
    errors: list[str] = []
    accepted: list[tuple[str, int, dict[str, Any]]] = []
    for page_name, entries in pages_patch.items():
        if page_name not in ctx.pages_by_name:
            errors.append(f"unknown page {page_name!r}")
            continue
        if not isinstance(entries, list):
            errors.append(f"page {page_name!r}: entries must be a list")
            continue
        count = len(ctx.base_blocks[page_name])
        for pos, entry in enumerate(entries):
            where = f"{page_name}[{pos}]"
            if not isinstance(entry, Mapping):
                errors.append(f"{where}: entry must be an object")
                continue
            bid = entry.get("id")
            if isinstance(bid, bool) or not isinstance(bid, int):
                errors.append(f"{where}: 'id' must be an integer block index")
                continue
            if bid < 0 or bid >= count:
                errors.append(f"{where}: id {bid} out of range 0-{count - 1}")
                continue
            fields: dict[str, Any] = {}
            for key, value in entry.items():
                if key == "id":
                    continue
                if key not in FIELD_SPECS:
                    errors.append(f"{where}: unknown field {key!r}")
                    continue
                try:
                    value = _normalize_field_value(key, value)
                    fields[key] = _normalize_translation(value) if key == "translation" else value
                except ValueError as exc:
                    errors.append(f"{where}: {exc}")
            accepted.append((page_name, bid, fields))
    if errors:
        raise ValueError("Invalid edit patch:\n" + "\n".join(errors))

    overrides = copy.deepcopy(ctx.overrides)
    changed: list[dict[str, Any]] = []
    for page_name, bid, fields in accepted:
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        width, height = int(page["width"]), int(page["height"])
        base_raw = ctx.base_blocks[page_name][bid]
        base_blk = AgentBlock(base_raw, bid)
        current_fields = dict(overrides.get(page_name, {}).get(str(bid), {}))
        merged_fields = {**current_fields, **fields}
        effective_raw = _apply_fields_to_raw(base_raw, merged_fields)
        effective_blk = AgentBlock(effective_raw, bid)
        kept: dict[str, Any] = {}
        for key in merged_fields:
            after_value = _block_field_value(effective_blk, key)
            before_value = _block_field_value(base_blk, key)
            if _field_equal(key, before_value, after_value):
                continue
            kept[key] = after_value
        bucket = overrides.setdefault(page_name, {})
        if kept:
            bucket[str(bid)] = kept
        else:
            bucket.pop(str(bid), None)
        if not bucket:
            overrides.pop(page_name, None)
        changed.append(
            {
                "page": page_name,
                "id": bid,
                "ref": f"{page_index}:{bid}",
                "applied": {
                    key: _block_field_value(effective_blk, key) for key in fields
                },
                "block": _block_summary(
                    effective_raw, bid, page_name, page_index, width, height
                ),
            }
        )
    if not dry_run:
        _write_overrides(ctx.work, ctx.package, ctx.page_order, overrides)
    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "changed_blocks": changed,
        "override_blocks": sum(len(v) for v in overrides.values()),
    }


def _eligible_auto_layout(blk: AgentBlock) -> bool:
    """Any block with rendered text can be fitted.

    Constraint selection is independent of the detector: Koharu blocks
    use their bubble contour when present, while legacy projects fall back to
    their own ``xyxy`` box.  Empty or decorative blocks are left untouched.
    """
    return bool(_plain_text(blk).strip())


def fit_draft(
    work_dir: str | Path,
    *,
    pages: str | None = None,
    ids: str | None = None,
    consistent: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    ctx = load_work_context(work_dir)
    selected_pages = _select_pages(ctx, pages)
    selected_refs = _select_refs(ctx, ids)
    try:
        from utils.config import pcfg
        auto_size = int(getattr(pcfg, "let_fntsize_flag", 0) or 0) == 0
        consistent = consistent or bool(
            getattr(pcfg, "consistent_dialogue_size", False)
        )
    except Exception:
        auto_size = True
    overrides = copy.deepcopy(ctx.overrides)
    results: list[dict[str, Any]] = []
    ineligible_skipped = 0
    changed_count = 0
    for page_name in selected_pages:
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        effective = ctx.effective_blocks[page_name]
        fits: list[AutoLayoutFit] = []
        fit_rows: list[tuple[AgentBlock, AutoLayoutFit, dict[str, Any]]] = []
        for bid, raw in enumerate(effective):
            if selected_refs and (page_name, bid) not in selected_refs:
                continue
            blk = AgentBlock(raw, bid)
            base_blk = AgentBlock(ctx.base_blocks[page_name][bid], bid)
            if not _eligible_auto_layout(blk):
                if selected_refs:
                    results.append(
                        {
                            "page": page_name,
                            "id": bid,
                            "ref": f"{page_index}:{bid}",
                            "eligible": False,
                            "skipped_reason": "block has no rendered text",
                        }
                    )
                else:
                    ineligible_skipped += 1
                continue
            target, constraint = layout_constraint(blk)
            # Fit must measure with the alignment it will write: vertical
            # columns share a top start edge, and the flow anchor keeps the
            # column group centered along the contour axis.
            layout_fields: dict[str, Any] = {}
            if bool(blk.vertical):
                layout_fields["alignment"] = 1
                layout_fields["vertical_alignment"] = 0
            measure_blk = blk
            if layout_fields:
                measure_blk = AgentBlock(
                    _apply_fields_to_raw(raw, layout_fields), bid
                )
            cap = _fit_font_size_cap(measure_blk, constraint)
            fit = AutoLayoutFit(
                measure_blk,
                target,
                flow_profile_for_block(measure_blk),
                cap,
                preferred_lines=authored_line_count(measure_blk),
            )
            fits.append(fit)
            fit_rows.append(
                (
                    blk,
                    fit,
                    {
                        "target": target,
                        "base_blk": base_blk,
                        "constraint": constraint,
                        "layout_fields": layout_fields,
                    },
                )
            )
        if consistent and len(fits) > 1:
            limit_dialogue_sizes(fits)
        for blk, fit, meta in fit_rows:
            target: QRectF = meta["target"]
            new_fields: dict[str, Any] = {
                "xyxy": [
                    float(target.x()),
                    float(target.y()),
                    float(target.x() + target.width()),
                    float(target.y() + target.height()),
                ],
                **meta["layout_fields"],
            }
            if auto_size:
                new_fields["font_size"] = float(fit.target)
            merged_fields = {
                **dict(overrides.get(page_name, {}).get(str(blk.bid), {})),
                **new_fields,
            }
            effective_raw = _apply_fields_to_raw(
                ctx.base_blocks[page_name][blk.bid], merged_fields
            )
            effective_blk = AgentBlock(effective_raw, blk.bid)
            kept: dict[str, Any] = {}
            for key in merged_fields:
                after_value = _block_field_value(effective_blk, key)
                before_value = _block_field_value(meta["base_blk"], key)
                if _field_equal(key, before_value, after_value):
                    continue
                kept[key] = after_value
            bucket = overrides.setdefault(page_name, {})
            if kept:
                bucket[str(blk.bid)] = kept
            else:
                bucket.pop(str(blk.bid), None)
            if not bucket:
                overrides.pop(page_name, None)
            changed = any(
                not _field_equal(
                    key,
                    _block_field_value(meta["base_blk"], key),
                    _block_field_value(effective_blk, key),
                )
                for key in new_fields
            )
            if changed:
                changed_count += 1
            results.append(
                {
                    "page": page_name,
                    "id": blk.bid,
                    "ref": f"{page_index}:{blk.bid}",
                    "eligible": True,
                    "constraint": meta["constraint"],
                    "before": {
                        "font_size": round(float(meta["base_blk"].font_size), 2),
                        "xyxy": [round(v, 2) for v in meta["base_blk"].xyxy],
                        "alignment": int(meta["base_blk"].alignment or 0),
                        "vertical_alignment": int(
                            getattr(meta["base_blk"], "vertical_alignment", 0) or 0
                        ),
                    },
                    "after": {
                        "font_size": round(float(effective_blk.font_size), 2),
                        "xyxy": [round(v, 2) for v in effective_blk.xyxy],
                        "alignment": int(effective_blk.alignment or 0),
                        "vertical_alignment": int(
                            getattr(effective_blk, "vertical_alignment", 0) or 0
                        ),
                    },
                    "fitted_px": int(fit.fitted),
                    "changed": changed,
                }
            )
    if not dry_run:
        _write_overrides(ctx.work, ctx.package, ctx.page_order, overrides)
    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "auto_size": bool(auto_size),
        "consistent": bool(consistent),
        "changed_blocks": changed_count,
        "ineligible_skipped": ineligible_skipped,
        "results": results,
    }


# ── render / crop / qa ──────────────────────────────────────────────────────


def render_draft(
    work_dir: str | Path, *, pages: str | None = None
) -> dict[str, Any]:
    ctx = load_work_context(work_dir)
    selected_pages = _select_pages(ctx, pages)
    render_dir = ctx.work / "render"
    pages_dir = render_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    rendered_entries: list[dict[str, Any]] = []
    rendered_pages: list[str] = []
    for page_name in selected_pages:
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        width, height = int(page["width"]), int(page["height"])
        _, base_path, _ = _base_image_path(ctx.project, page_name)
        base_image = _load_qimage(base_path)
        raw_blocks = ctx.effective_blocks[page_name]
        image = render_page_image(base_image, raw_blocks, ctx.project.directory)
        out_rel = f"render/pages/{Path(page_name).stem}.png"
        image.save(str(ctx.work / out_rel), "PNG")
        rendered_pages.append(out_rel)
        rendered_entries.append(
            {
                "page_index": page_index,
                "name": page_name,
                "image": _bounded_preview(image, _PREVIEW_MAX_EDGE, _PREVIEW_MAX_EDGE),
                "size": (width, height),
                "blocks": _block_summaries(
                    raw_blocks, page_name, page_index, width, height
                ),
            }
        )
    sheets = _make_contact_sheets(
        rendered_entries, render_dir / "sheets", _CONTACT_SHEET_CAPACITY,
    )
    sheet_rel = [str(p.relative_to(ctx.work)).replace("\\", "/") for p in sheets]
    state = {
        "schema": SCHEMA,
        "type": "typeset_render_state",
        "engine": "ui_qml.block_text_renderer",
        "base_hash": ctx.package["project"]["base_hash"],
        "draft_overrides": sum(len(v) for v in ctx.overrides.values()),
        "rendered_pages": rendered_pages,
        "sheets": sheet_rel,
        "rendered_at": int(time.time()),
    }
    _write_json(render_dir / "render_state.json", state)
    return {
        "ok": True,
        "work": str(ctx.work),
        "pages": rendered_pages,
        "sheets": sheet_rel,
        "render_state": "render/render_state.json",
    }


def _crop_region(
    xyxy: Sequence[float], width: int, height: int, pad: int
) -> tuple[int, int, int, int]:
    x1 = max(0, int(math.floor(float(xyxy[0]) - pad)))
    y1 = max(0, int(math.floor(float(xyxy[1]) - pad)))
    x2 = min(width, int(math.ceil(float(xyxy[2]) + pad)))
    y2 = min(height, int(math.ceil(float(xyxy[3]) + pad)))
    if x2 <= x1 or y2 <= y1:
        raise ValueError("crop region is empty")
    return x1, y1, x2, y2


def _make_crop_sheet(
    original: QImage, base: QImage, rendered: QImage, region: tuple[int, int, int, int]
) -> QImage:
    x1, y1, x2, y2 = region
    crop_w, crop_h = x2 - x1, y2 - y1
    gap = 6
    sheet = QImage(
        crop_w * 3 + gap * 2, crop_h, QImage.Format.Format_ARGB32_Premultiplied
    )
    sheet.fill(QColor(220, 220, 220))
    painter = QPainter(sheet)
    for pos, image in enumerate((original, base, rendered)):
        painter.drawImage(pos * (crop_w + gap), 0, image.copy(x1, y1, crop_w, crop_h))
    painter.end()
    return sheet


def crop_source_sheets(
    work_dir: str | Path, items: str, *, out: str | None, pad: int,
) -> dict[str, Any]:
    ctx = load_work_context(work_dir)
    refs = _select_refs(ctx, items)
    if not refs:
        raise ValueError("--items must list at least one page_index:block_id")
    folder = Path(out).expanduser().resolve() if out else ctx.work / "source-crops"
    columns, capacity, tile_edge = 2, 4, 480
    tiles: list[tuple[str, QImage]] = []
    sheets: list[dict[str, Any]] = []
    skipped: list[str] = []

    def save_sheet() -> None:
        first = tiles[0][0].replace(":", "_")
        target = folder / f"source_{first}.png"
        _save_labeled_crops(tiles, target, columns)
        sheets.append({"path": str(target), "refs": [ref for ref, _ in tiles]})
        tiles.clear()

    for page_name in ctx.page_order:
        bids = sorted(bid for name, bid in refs if name == page_name)
        if not bids:
            continue
        original = _load_qimage(ctx.project.directory / page_name)
        index = ctx.pages_by_name[page_name]["page_index"]
        for bid in bids:
            blk = AgentBlock(ctx.effective_blocks[page_name][bid], bid)
            ref = f"{index}:{bid}"
            try:
                x1, y1, x2, y2 = _crop_region(blk.xyxy, original.width(), original.height(), pad)
            except ValueError:
                skipped.append(ref)
                continue
            tile = original.copy(x1, y1, x2 - x1, y2 - y1)
            tiles.append((ref, _bounded_preview(tile, tile_edge, tile_edge)))
            if len(tiles) == capacity:
                save_sheet()
    if tiles:
        save_sheet()
    return {"ok": True, "work": str(ctx.work), "sheets": sheets, "empty_regions": skipped}


def crop_regions(
    work_dir: str | Path,
    *,
    pages: str | None = None,
    out: str | None = None,
    pad: int = 28,
) -> dict[str, Any]:
    """Generate numbered original-image crops grouped by text-box distribution."""
    ctx = load_work_context(work_dir)
    selected = _select_pages(ctx, pages)
    folder = Path(out).expanduser().resolve() if out else ctx.work / "regions"
    if out is None and folder.exists():
        shutil.rmtree(folder)
    entries: list[dict[str, Any]] = []
    skipped: list[str] = []
    for page_name in selected:
        page = ctx.pages_by_name[page_name]
        width, height = int(page["width"]), int(page["height"])
        page_index = int(page["page_index"])
        original = _load_qimage(ctx.project.directory / page_name)
        summaries = _block_summaries(
            ctx.effective_blocks[page_name], page_name, page_index, width, height
        )
        regions, page_skipped = _save_source_regions(
            original, summaries, page_index, page_name, width, height,
            folder, pad=int(pad),
        )
        entries.extend(regions)
        skipped.extend(page_skipped)
    return {
        "ok": True,
        "work": str(ctx.work),
        "pages": selected,
        "regions": entries,
        "skipped": skipped,
    }


def crop_blocks(
    work_dir: str | Path,
    items: str,
    *,
    out: str | None = None,
    pad: int = 24,
) -> dict[str, Any]:
    ctx = load_work_context(work_dir)
    refs = _select_refs(ctx, items)
    if not refs:
        raise ValueError("--items must list at least one page_index:block_id")
    crops_dir = ctx.work / "crops"
    crops_dir.mkdir(parents=True, exist_ok=True)
    out_path = Path(out).expanduser().resolve() if out else None
    single_item = len(refs) == 1 and out_path is not None and out_path.suffix.lower() in {
        ".png", ".jpg", ".jpeg", ".webp", ".bmp"
    }
    if out_path is not None and not single_item:
        out_path.mkdir(parents=True, exist_ok=True)
    page_cache: dict[str, tuple[QImage, QImage, QImage]] = {}
    results: list[dict[str, Any]] = []
    for page_name, bid in sorted(
        refs,
        key=lambda item: (
            int(ctx.pages_by_name[item[0]]["page_index"]), item[1]
        ),
    ):
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        width, height = int(page["width"]), int(page["height"])
        if page_name not in page_cache:
            original_path, base_path, _ = _base_image_path(ctx.project, page_name)
            original_image = _load_qimage(original_path)
            base_image = _load_qimage(base_path)
            rendered_image = render_page_image(
                base_image, ctx.effective_blocks[page_name], ctx.project.directory
            )
            page_cache[page_name] = (original_image, base_image, rendered_image)
        original_image, base_image, rendered_image = page_cache[page_name]
        raw = ctx.effective_blocks[page_name][bid]
        blk = AgentBlock(raw, bid)
        region = _crop_region(blk.xyxy, width, height, int(pad))
        sheet = _make_crop_sheet(original_image, base_image, rendered_image, region)
        if single_item and out_path is not None:
            target = out_path
        elif out_path is not None:
            target = out_path / f"{page_index}_{bid}.png"
        else:
            target = crops_dir / f"{page_index}_{bid}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(str(target), "PNG")
        summary = _block_summary(raw, bid, page_name, page_index, width, height)
        results.append(
            {
                "ref": f"{page_index}:{bid}",
                "page": page_name,
                "id": bid,
                "crop": str(target),
                "panels": ["original", "base", "draft"],
                "region": list(region),
                "checks": summary["checks"],
            }
        )
    return {"ok": True, "work": str(ctx.work), "crops": results}


# ── inspect / review / handoff ──────────────────────────────────────────────


def _make_overview_sheet(original: QImage, rendered: QImage) -> QImage:
    gap = 12
    panel_width = (_PREVIEW_MAX_EDGE - gap) // 2
    left = _bounded_preview(original, panel_width, _PREVIEW_MAX_EDGE)
    right = _bounded_preview(rendered, panel_width, _PREVIEW_MAX_EDGE)
    width = left.width() + right.width() + gap
    height = max(left.height(), right.height())
    sheet = QImage(width, height, QImage.Format.Format_RGB32)
    sheet.fill(QColor(230, 230, 230))
    painter = QPainter(sheet)
    try:
        painter.drawImage(0, 0, left)
        painter.drawImage(left.width() + gap, 0, right)
    finally:
        painter.end()
    return sheet


def _write_review_scaffold(ctx: WorkContext) -> tuple[Path, bool]:
    path = ctx.work / "review.json"
    expected = ctx.package["project"]["base_hash"]
    if path.is_file():
        try:
            existing = _read_json(path)
            if (
                isinstance(existing, dict)
                and existing.get("type") == "typeset_review"
                and str(existing.get("base_hash") or "") == expected
            ):
                return path, False
        except Exception:
            pass
    payload = {
        "schema": SCHEMA,
        "type": "typeset_review",
        "base_hash": expected,
        "pages": [
            {"page": page["name"], "reviewed": False, "notes": ""}
            for page in ctx.package["pages"]
        ],
        "findings": [],
        "notes": "",
    }
    _write_json(path, payload)
    return path, True


def inspect_work(
    work_dir: str | Path,
    *,
    crops: str = "none",
    pad: int = 28,
) -> dict[str, Any]:
    """Build the visual inspection pack and review.json scaffold.

    Writes ``inspect/overviews/*.jpg`` (original | current render per page),
    ``inspect/crops/*.png`` for flagged/all blocks, ``inspect/manifest.json``
    and a ``review.json`` template (existing same-base review is preserved).
    """
    if crops not in ("flagged", "all", "none"):
        raise ValueError("crops must be one of: flagged, all, none")
    ctx = load_work_context(work_dir)
    inspect_dir = ctx.work / "inspect"
    shutil.rmtree(inspect_dir, ignore_errors=True)
    overview_dir = inspect_dir / "overviews"
    crops_dir = inspect_dir / "crops"
    overview_dir.mkdir(parents=True, exist_ok=True)
    crops_dir.mkdir(parents=True, exist_ok=True)

    page_entries: list[dict[str, Any]] = []
    attention_index: list[dict[str, Any]] = []
    overview_count = 0
    crop_count = 0
    for page_name in ctx.page_order:
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        width, height = int(page["width"]), int(page["height"])
        raw_blocks = ctx.effective_blocks[page_name]
        summaries = _block_summaries(raw_blocks, page_name, page_index, width, height)
        original_path, base_path, _ = _base_image_path(ctx.project, page_name)
        original_image = _load_qimage(original_path)
        base_image = _load_qimage(base_path)
        rendered_image = render_page_image(base_image, raw_blocks, ctx.project.directory)
        overview_rel = f"inspect/overviews/{page_index:02d}.jpg"
        overview = _make_overview_sheet(original_image, rendered_image)
        overview.save(str(ctx.work / overview_rel), "JPG", 90)
        overview_count += 1

        block_entries: list[dict[str, Any]] = []
        page_attention = 0
        for summary in summaries:
            bid = int(summary["id"])
            flags = list(summary.get("attention") or [])
            page_attention += len(flags)
            want_crop = (crops == "all") or (
                crops == "flagged" and bool(flags)
            )
            crop_rel: str | None = None
            if want_crop:
                blk = AgentBlock(raw_blocks[bid], bid)
                try:
                    region = _crop_region(blk.xyxy, width, height, int(pad))
                    sheet = _make_crop_sheet(
                        original_image, base_image, rendered_image, region
                    )
                    crop_rel = f"inspect/crops/{page_index}_{bid}.png"
                    sheet.save(str(ctx.work / crop_rel), "PNG")
                    crop_count += 1
                except Exception:
                    crop_rel = None
            entry = {
                "ref": summary["ref"],
                "id": bid,
                "source": summary["source"],
                "translation": summary["translation"],
                "has_text": bool(summary["checks"].get("has_text")),
                "fits": bool(summary["checks"].get("fits")),
                "vertical": summary["vertical"],
                "alignment": summary["alignment"],
                "font_size": summary["font_size"],
                "stroke_width": summary["stroke_width"],
                "attention": flags,
                "crop": crop_rel,
            }
            block_entries.append(entry)
            for flag in flags:
                attention_index.append(
                    {
                        "ref": summary["ref"],
                        "page": page_name,
                        "page_index": page_index,
                        "id": bid,
                        "code": flag["code"],
                        "message": flag.get("message", ""),
                        "detail": flag.get("detail", {}),
                        "crop": crop_rel,
                    }
                )
        page_entries.append(
            {
                "page": page_name,
                "page_index": page_index,
                "overview": overview_rel,
                "block_count": len(block_entries),
                "attention_count": page_attention,
                "blocks": block_entries,
            }
        )
    review_path, scaffold_created = _write_review_scaffold(ctx)
    manifest = {
        "schema": SCHEMA,
        "type": "typeset_inspect",
        "created": int(time.time()),
        "base_hash": ctx.package["project"]["base_hash"],
        "project": ctx.package.get("project", {}),
        "crops_requested": crops,
        "pages": page_entries,
        "attention": attention_index,
        "review_path": str(review_path),
        "instructions": [
            "View every page overview (left=original, right=current render).",
            "View every attention crop (original | base | draft) and fix or triage each flag.",
            "Use `crop --items page:block` for any other block that looks suspicious.",
            "Fill review.json: mark each page reviewed=true and record findings "
            "(translation, line_break, style, layout, cleanup, other).",
            "Actions: fixed (change applied in draft), accepted (deliberate, keep as is), "
            "needs_human (leave for the human reviewer).",
            "Run `review` to validate, then `propose` and `apply`.",
        ],
    }
    manifest_path = _write_json(inspect_dir / "manifest.json", manifest)
    return {
        "ok": True,
        "work": str(ctx.work),
        "inspect_dir": str(inspect_dir),
        "manifest": str(manifest_path),
        "review_path": str(review_path),
        "review_scaffold_created": scaffold_created,
        "pages": len(page_entries),
        "overviews": overview_count,
        "crops": crop_count,
        "attention_count": len(attention_index),
        "attention": attention_index,
    }


def _current_attention(ctx: WorkContext) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for page_name in ctx.page_order:
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        width, height = int(page["width"]), int(page["height"])
        summaries = _block_summaries(
            ctx.effective_blocks[page_name], page_name, page_index, width, height
        )
        for summary in summaries:
            for flag in summary.get("attention") or []:
                items.append(
                    {
                        "ref": summary["ref"],
                        "page": page_name,
                        "page_index": page_index,
                        "id": summary["id"],
                        "code": flag["code"],
                        "message": flag.get("message", ""),
                        "detail": flag.get("detail", {}),
                    }
                )
    return items


def validate_review(
    work_dir: str | Path, review_file: str | Path | None = None
) -> dict[str, Any]:
    """Validate the agent's review.json against the current draft state."""
    ctx = load_work_context(work_dir)
    path = (
        Path(review_file).expanduser().resolve()
        if review_file
        else ctx.work / "review.json"
    )
    if not path.is_file():
        raise ValueError(
            f"review file not found: {path}; run inspect and complete review.json"
        )
    data = _read_json(path)
    if not isinstance(data, dict) or data.get("type") != "typeset_review":
        raise ValueError("review.json must be an object with type 'typeset_review'")
    expected_hash = str(ctx.package["project"]["base_hash"])
    if str(data.get("base_hash") or "") != expected_hash:
        raise ValueError(
            "review.json base_hash does not match package; re-run package/inspect"
        )
    errors: list[str] = []
    packaged_names = [page["name"] for page in ctx.package["pages"]]
    review_pages = data.get("pages")
    seen_pages: dict[str, dict[str, Any]] = {}
    if not isinstance(review_pages, list):
        errors.append("'pages' must be a list")
    else:
        for pos, entry in enumerate(review_pages):
            if not isinstance(entry, dict):
                errors.append(f"pages[{pos}] must be an object")
                continue
            name = entry.get("page")
            if name not in ctx.pages_by_name:
                errors.append(f"pages[{pos}]: unknown page {name!r}")
                continue
            seen_pages[str(name)] = entry
    missing_pages = [name for name in packaged_names if name not in seen_pages]
    if missing_pages:
        errors.append("pages missing from review: " + ", ".join(missing_pages))
    unreviewed = [
        name
        for name in packaged_names
        if name in seen_pages and not bool(seen_pages[name].get("reviewed"))
    ]
    if unreviewed:
        errors.append("pages not marked reviewed=true: " + ", ".join(unreviewed))

    by_page_index = {
        int(page["page_index"]): name for name, page in ctx.pages_by_name.items()
    }
    findings_raw = data.get("findings")
    findings: list[dict[str, Any]] = []
    if findings_raw is None:
        findings_raw = []
    if not isinstance(findings_raw, list):
        errors.append("'findings' must be a list")
        findings_raw = []
    for pos, raw in enumerate(findings_raw):
        where = f"findings[{pos}]"
        if not isinstance(raw, dict):
            errors.append(f"{where} must be an object")
            continue
        ref = raw.get("ref")
        if not isinstance(ref, str) or not ref.strip():
            errors.append(f"{where}: 'ref' must be a 'page_index:block_id' string")
            continue
        try:
            page_index, bid = parse_ref(ref)
        except ValueError as exc:
            errors.append(f"{where}: {exc}")
            continue
        page_name = by_page_index.get(page_index)
        if page_name is None:
            errors.append(f"{where}: page index {page_index} is not in the package")
            continue
        count = len(ctx.effective_blocks[page_name])
        if bid < 0 or bid >= count:
            errors.append(f"{where}: block id {bid} out of range 0-{count - 1}")
            continue
        category = raw.get("category")
        if category not in _REVIEW_CATEGORIES:
            errors.append(
                f"{where}: category must be one of {', '.join(_REVIEW_CATEGORIES)}"
            )
            continue
        severity = raw.get("severity")
        if severity not in _REVIEW_SEVERITIES:
            errors.append(
                f"{where}: severity must be one of {', '.join(_REVIEW_SEVERITIES)}"
            )
            continue
        action = raw.get("action")
        if action not in _REVIEW_ACTIONS:
            errors.append(
                f"{where}: action must be one of {', '.join(_REVIEW_ACTIONS)}"
            )
            continue
        issue = raw.get("issue")
        if not isinstance(issue, str) or not issue.strip():
            errors.append(f"{where}: 'issue' must be a non-empty string")
            continue
        code = raw.get("code")
        if code is not None and not isinstance(code, str):
            errors.append(f"{where}: 'code' must be a string when provided")
            continue
        findings.append(
            {
                "ref": f"{page_index}:{bid}",
                "page": page_name,
                "id": bid,
                "category": category,
                "severity": severity,
                "action": action,
                "issue": issue.strip(),
                **({"code": code} if code else {}),
            }
        )
    if errors:
        raise ValueError("Invalid review.json:\n" + "\n".join(errors))

    unresolved: list[str] = []
    current_attention = _current_attention(ctx)
    for item in current_attention:
        matches = [
            finding
            for finding in findings
            if finding["ref"] == item["ref"]
            and (not finding.get("code") or finding["code"] == item["code"])
        ]
        if not matches:
            unresolved.append(
                f"{item['ref']} {item['code']}: {item['message']} (no finding recorded)"
            )
            continue
        if not any(f["action"] in ("accepted", "needs_human") for f in matches):
            unresolved.append(
                f"{item['ref']} {item['code']}: marked fixed but still present"
            )
    if unresolved:
        raise ValueError(
            "Attention flags are not triaged:\n"
            + "\n".join(unresolved)
            + "\nFix the issue or record a finding with action accepted/needs_human, "
            "then re-run inspect/review."
        )
    needs_human = [f for f in findings if f["action"] == "needs_human"]
    accepted = [f for f in findings if f["action"] == "accepted"]
    fixed = [f for f in findings if f["action"] == "fixed"]
    return {
        "ok": True,
        "review_path": str(path),
        "base_hash": expected_hash,
        "pages_reviewed": len(packaged_names),
        "page_notes": [
            {
                "page": name,
                "notes": str(seen_pages[name].get("notes") or "").strip(),
            }
            for name in packaged_names
            if str(seen_pages[name].get("notes") or "").strip()
        ],
        "finding_count": len(findings),
        "findings": findings,
        "needs_human": needs_human,
        "accepted": accepted,
        "fixed": fixed,
        "open_attention": len(current_attention),
    }


def agent_guide() -> dict[str, Any]:
    return {
        "ok": True,
        "type": "agent_typeset_guide",
        "runtime": "Use a Python interpreter that has PySide6 (the QML environment); "
                   "tools/agent_typeset.py bootstraps the repo root itself.",
        "principle": "The source project is read-only. Work in a private work directory, "
                     "inspect every page visually, and apply only to a new review copy.",
        "directory_layout": {
            "prepare": "prepare <source_dir> -w <workspace> creates <workspace>/<name>/ "
                       "(Ballon project: originals + imgtrans_<name>.json), "
                       "<name>_ai_work/ (agent work) and reserves <name>_ai_review/. "
                       "Originals are hardlinked when possible (copy fallback).",
            "source_project": "Untouched original image or project directory.",
            "project_dir": "Canonical Ballon project snapshot inside the workspace.",
            "work_dir": "Sibling directory owned by the agent: package.json, draft.json, "
                        "inspect/, render/, crops/, qa.json, review.json, proposal.json.",
            "review_dir": "New directory created by apply; a normal Ballon project copy "
                          "(originals hardlinked when possible), .ballon_ai_draft.json "
                          "metadata and AI_REVIEW.md handoff notes.",
        },
        "loop": [
            "prepare <source_dir> -w <workspace> [--name NAME]",
            f"package {project_dir} -w {work_dir}  # numbered previews, source_regions and small_effect_sheets",
            "read each page source_preview once for layout; read source_regions for text/OCR review",
            "edit -w <work_dir> patch.json / fit -w <work_dir>",
            "qa -w <work_dir>; inspect -w <work_dir> --crops none",
            "regions follow the initial geometry; after moving boxes run crop -w <work_dir> --regions --pages ...",
            "use crop -w <work_dir> --items p:b,p:b --source-sheet or a full-res triple crop only for unresolved doubts",
            "review -w <work_dir>",
            "propose -w <work_dir> --note \"...\"",
            "apply <project_dir> <work_dir>/proposal.json --dest <review_dir>",
        ],
        "inspection": {
            "must_review": [
                "read each page source_preview once for page layout and block numbering; do not re-open full-page originals for text review",
                "read source_regions to verify OCR text and detect merged/split sentences against the original art; read small_effect_sheets for effect text",
                "every page overview in inspect/manifest.json (left original, right current)",
                "resolve every attention flag; use a full-resolution crop only when the region image and text cannot resolve it",
                "translation completeness and line breaking (no orphan lines, no unintended rewrap)",
                "typesetting style (font size consistency, stroke width, contrast, alignment)",
                "layout and cleanup (overflow, overlap, base image residue)",
            ],
            "attention_codes": {
                "ocr_low_conf": "OCR tagged the block low-confidence; verify source from a crop",
                "missing_source": "block has no source text; verify crop or accept",
                "missing_translation": "source exists but no translation/rich text",
                "source_untranslated": "translation equals source text",
                "orphan_line": "an explicit line is one character or punctuation only",
                "line_rewrap": "an explicit line exceeds the box and will rewrap",
                "heavy_stroke": "stroke_width is unusually large (multiple of font size)",
            },
            "review_contract": {
                "file": "review.json in the work directory (scaffold written by inspect)",
                "pages": "every packaged page must have reviewed=true",
                "findings": "list of {ref, category, severity, issue, action, code?}",
                "category": list(_REVIEW_CATEGORIES),
                "severity": list(_REVIEW_SEVERITIES),
                "action": list(_REVIEW_ACTIONS),
                "gate": "propose fails until review.json is complete and every current "
                        "attention flag is fixed or acknowledged (accepted/needs_human).",
            },
        },
        "typesetting_norms": {
            "constraints": "prefer the detected bubble contour when present (bubble_layout=true with bubble_shape): fit uses the contour bands and its frame; blocks without a contour use their xyxy box; never treat the source bounding box as a bubble outline. Vertical blocks center across columns (alignment=1) and start every column at the top (vertical_alignment=0); the flow anchor keeps the whole column group centered along the contour axis. Box fit preserves horizontal alignment.",
            "alignment": "vertical blocks center across columns (alignment=1); horizontal blocks follow the project style (center, or left for paragraph-like blocks)",
            "vertical_alignment": "Top (0): every vertical column starts on the same top edge while the group is centered along the contour axis; do not center individual columns with vertical_alignment=1",
            "spacing": "keep one consistent pair per project: letter_spacing about 1.1 (1.0-1.15); line_spacing about 1.1 for compact horizontal narration/profile blocks and 1.1-1.2 for bubbles (up to 1.3 only for airy styles)",
            "font_size": "preserve the project's style size and use measured fit (fit -w ...) inside the contour/box; manual projects use a small set of style sizes (e.g. body 45/50 or 25/30), so do not recompute every block from an area formula or vary sizes per block without reason. Bubble contour fits cap at the line-box source size (`_detected_font_size`); box/legacy fits use the glyph-mask estimate; existing style sizes remain the fallback ceiling. Fit preserves the authored explicit line/column count by shrinking first and only adds natural wraps when even the minimum readable size cannot keep those breaks.",
            "box": "keep the source center; without a bubble contour, widen vertical blocks only by the measured column needs and grow horizontal blocks in height; stay inside the page. Prefer bubble contour frames when present instead of rescaling the source box.",
            "line_breaks": "preserve explicit \\n and rich_text paragraph breaks; they encode semantic columns/lines. Re-break only deliberately: vertical columns usually 2-6 CJK chars, keep punctuation with its phrase, avoid 1-char orphan lines; half-width spaces are pauses/gaps, not line breaks. When the translation is much longer than the source bubble, first tighten the wording or adjust semantic breaks without losing meaning; then let fit choose the font size. Do not fix overflow by shrinking text to an unreadable size when a shorter phrasing is available.",
            "horizontal_text": "for horizontal narration, synopsis, captions and profile descriptions, follow the source's line/paragraph structure and use the full available width; break only at real paragraph or sentence boundaries (not every short phrase), keep body size near the source style (for example about 20px for small profile blocks), and keep line_spacing near 1.1 so multi-line descriptions stay compact. The 2-6 char short-line rule applies to vertical columns/bubbles, not horizontal wide blocks.",
            "quotes": "type full-width Japanese corner brackets 「」 and nested 『』 in both horizontal and vertical text; do not type half-width ｢｣, Chinese curly quotes (“”) or ASCII double quotes. In vertical layout the renderer rotates/aligns them and the project's halfwidth_jp_corner_brackets setting compacts them like manually typed brackets; enable that setting when the project expects the compact vertical look",
            "punctuation": "keep the project's dash convention; do not use runs of half-width spaces to fake line breaks",
            "background_stroke": "for non-bubble text over busy, patterned or mixed-contrast artwork, inspect the rendered crop and add a stroke only where the background interferes with readability; tune only stroke_width (about 0.08-0.18 of the font size for subtle separation, up to 0.30 for heavy/dark backgrounds) and keep the project's default inverse-of-font-color auto-follow instead of setting stroke color manually. Leave clean solid bubbles/plain backgrounds at stroke_width=0; record which non-bubble blocks were checked and the chosen widths in the report.",
        },
        "handoff": {
            "open_gui": "In Ballon use Open Folder ... (or Open Project ...) and pick "
                        "review_dir; it is a normal project, no special AI menu exists.",
            "report": "AI_REVIEW.md in review_dir lists changes, findings and QA warnings.",
            "retention": "Keep work_dir while reviewing for crops/evidence; it is safe to "
                         "delete after the human accepts the draft.",
        },
        "limits": [
            "Deterministic QA is geometry/contrast/line-risk only; semantic tone, aesthetics "
            "and bubble contour fit still require the visual review.",
            "Explicit-line checks cover translation with '\\n'; naturally wrapped widows and "
            "style taste are judged from overviews/crops.",
            "Bubble contour, effect stacks, onomatopoeia fonts and base-image repair residue "
            "stay manual in Ballon.",
            "source_regions are geometric proximity groups for evidence only; they do not "
            "split/merge OCR blocks or prove that a sentence boundary is correct.",
        ],
    }


def _mean_luminance(image: QImage) -> float:
    sample = image.scaled(
        64,
        64,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    ).convertToFormat(QImage.Format.Format_RGBA8888)
    width, height = sample.width(), sample.height()
    if width <= 0 or height <= 0:
        return 255.0
    import numpy as np

    raw = np.frombuffer(sample.constBits(), dtype=np.uint8, count=sample.sizeInBytes())
    arr = raw.reshape(height, sample.bytesPerLine())[:, : width * 4].reshape(
        height, width, 4
    )
    rgb = arr[:, :, :3].astype(np.float64) / 255.0
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    luminance = linear[:, :, 0] * 0.2126 + linear[:, :, 1] * 0.7152 + linear[:, :, 2] * 0.0722
    return float(luminance.mean() * 255.0)


def _relative_luminance(rgb: Sequence[int]) -> float:
    channels = []
    for value in list(rgb)[:3]:
        c = max(0.0, min(1.0, float(value) / 255.0))
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def run_qa(work_dir: str | Path, *, write: bool = True) -> dict[str, Any]:
    ctx = load_work_context(work_dir)
    issues: list[dict[str, Any]] = []
    pages_report: list[dict[str, Any]] = []
    total_text_blocks = 0
    total_blocks = 0
    hard_total = 0
    warn_total = 0

    def add_issue(
        severity: str,
        code: str,
        page: dict[str, Any],
        bid: int | None,
        detail: dict[str, Any],
        *,
        ack_required: bool = False,
    ) -> None:
        issue = {
            "code": code,
            "severity": severity,
            "page": page["name"],
            "page_index": int(page["page_index"]),
            "id": None if bid is None else int(bid),
            "ref": f"{int(page['page_index'])}:"
                   + ("*" if bid is None else str(int(bid))),
            "detail": detail,
        }
        if ack_required:
            issue["ack_required"] = True
        issues.append(issue)

    for page_name in ctx.page_order:
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        width, height = int(page["width"]), int(page["height"])
        raw_blocks = ctx.effective_blocks[page_name]
        summaries = _block_summaries(
            raw_blocks, page_name, page_index, width, height
        )
        total_blocks += len(summaries)
        text_summaries = [b for b in summaries if b["checks"]["has_text"]]
        total_text_blocks += len(text_summaries)
        page_hard = 0
        page_warn = 0
        for block in summaries:
            for flag in block.get("attention") or []:
                add_issue(
                    "warning",
                    flag["code"],
                    page,
                    block["id"],
                    {
                        "message": flag.get("message", ""),
                        **(flag.get("detail") or {}),
                    },
                    ack_required=True,
                )
                page_warn += 1
        for block in text_summaries:
            checks = block["checks"]
            bid = block["id"]
            if checks.get("measure_error"):
                add_issue("hard", "measure_error", page, bid, {"error": checks["measure_error"]})
                page_hard += 1
            if checks["overflow"] or not checks["fits"]:
                add_issue(
                    "hard",
                    "overflow",
                    page,
                    bid,
                    {
                        "flow_overflow": bool(checks["flow_overflow"]),
                        "needed_width": checks["needed_width"],
                        "needed_height": checks["needed_height"],
                        "rect_width": round(block["xyxy"][2] - block["xyxy"][0], 2),
                        "rect_height": round(block["xyxy"][3] - block["xyxy"][1], 2),
                    },
                )
                page_hard += 1
            if not checks.get("in_bounds", True):
                add_issue(
                    "hard", "out_of_bounds", page, bid,
                    {"xyxy": block["xyxy"], "page_size": [width, height]},
                )
                page_hard += 1
            ratio = checks.get("font_ratio")
            if ratio is not None and ratio < 0.45:
                add_issue(
                    "warning", "font_small_vs_source", page, bid,
                    {"font_ratio": ratio, "font_size": block["font_size"],
                     "source_font_size": block["source_font_size"]},
                )
                page_warn += 1
            if block["font_size"] < 8.0:
                add_issue(
                    "warning", "tiny_font", page, bid,
                    {"font_size": block["font_size"]},
                )
                page_warn += 1
        # Overlap between rendered block rectangles.
        for pos, first in enumerate(text_summaries):
            a = first["xyxy"]
            area_a = max(1.0, (a[2] - a[0]) * (a[3] - a[1]))
            for second in text_summaries[pos + 1 :]:
                b = second["xyxy"]
                area_b = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
                inter_w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
                inter_h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
                ratio = inter_w * inter_h / min(area_a, area_b)
                if ratio > 0.12:
                    add_issue(
                        "warning", "overlap", page, first["id"],
                        {"other_id": second["id"], "other_ref": second["ref"],
                         "overlap_ratio": round(ratio, 3)},
                    )
                    page_warn += 1
        # Dialogue font size consistency.
        dialogue_sizes = [
            float(block["font_size"])
            for block in text_summaries
            if isinstance(block.get("label"), (str, type(None)))
            and block.get("label") in (None, "", "text", "balloon", "qipao")
        ]
        cv = None
        if len(dialogue_sizes) >= 2:
            mean = sum(dialogue_sizes) / len(dialogue_sizes)
            if mean > 0:
                variance = sum((s - mean) ** 2 for s in dialogue_sizes) / len(dialogue_sizes)
                cv = round(math.sqrt(variance) / mean, 3)
                if cv > 0.25:
                    add_issue(
                        "warning", "font_size_cv", page, None,
                        {"cv": cv, "threshold": 0.25},
                    )
                    page_warn += 1
        # Contrast between text fill and base image under the block.
        if text_summaries:
            _, base_path, _ = _base_image_path(ctx.project, page_name)
            base_image = _load_qimage(base_path)
            for block in text_summaries:
                try:
                    region = _crop_region(block["xyxy"], width, height, 0)
                except ValueError:
                    # Out-of-page blocks are already flagged as out_of_bounds
                    # above; there is no base-image region to sample.
                    continue
                rx1, ry1, rx2, ry2 = region
                if rx2 - rx1 < 2 or ry2 - ry1 < 2:
                    continue
                bg_lum = _mean_luminance(base_image.copy(rx1, ry1, rx2 - rx1, ry2 - ry1))
                fg_lum = _relative_luminance(block["frgb"]) * 255.0
                hi, lo = max(bg_lum, fg_lum), min(bg_lum, fg_lum)
                contrast = (hi + 12.75) / max(1.0, lo + 12.75)
                if contrast < 2.0:
                    add_issue(
                        "warning", "low_contrast", page, block["id"],
                        {"contrast": round(contrast, 2), "threshold": 2.0},
                    )
                    page_warn += 1
        hard_total += page_hard
        warn_total += page_warn
        pages_report.append(
            {
                "page_index": page_index,
                "name": page_name,
                "block_count": len(summaries),
                "text_blocks": len(text_summaries),
                "hard_fails": page_hard,
                "warnings": page_warn,
                "dialogue_font_cv": cv,
            }
        )
    verdict = "pass" if hard_total == 0 else "needs_fix"
    hard_refs = {
        (i["page"], i["id"]) for i in issues
        if i["severity"] == "hard" and i["id"] is not None
    }
    passing_blocks = max(0, total_text_blocks - len(hard_refs))
    result = {
        "schema": SCHEMA,
        "type": "typeset_qa",
        "engine": "ui_qml.block_text_renderer",
        "base_hash": ctx.package["project"]["base_hash"],
        "verdict": verdict,
        "summary": {
            "pages": len(pages_report),
            "blocks": total_blocks,
            "text_blocks": total_text_blocks,
            "hard_fail_count": hard_total,
            "warning_count": warn_total,
            "pass_rate_pct": round(passing_blocks * 100.0 / total_text_blocks, 1)
            if total_text_blocks else 100.0,
        },
        "issues": issues,
        "pages": pages_report,
        "note": "Deterministic checks only; issues with ack_required=true are "
                "triage items for the agent's inspect/review step. Semantic line "
                "breaking, style fit and aesthetic judgement still need visual "
                "inspection.",
    }
    if write:
        qa_path = _write_json(ctx.work / "qa.json", result)
        defect_paths = _write_defect_sheet(ctx, issues) if issues else []
        result["qa_path"] = str(qa_path)
        result["defect_sheet"] = (
            str(defect_paths[0]) if defect_paths else None
        )
        _write_json(ctx.work / "qa.json", result)
    return result


def _write_defect_sheet(ctx: WorkContext, issues: Sequence[dict[str, Any]]) -> list[Path]:
    unique: list[tuple[str, int]] = []
    by_ref: dict[str, tuple[str, int]] = {}
    for issue in issues:
        bid = issue.get("id")
        if not isinstance(bid, int):
            continue
        ref = issue["ref"]
        if ref in by_ref:
            continue
        page_name = issue["page"]
        by_ref[ref] = (page_name, bid)
        unique.append((page_name, bid))
    if not unique:
        return []
    crops_dir = ctx.work / "qa_defects"
    crops_dir.mkdir(parents=True, exist_ok=True)
    rows: list[QImage] = []
    cached_page = None
    for page_name, bid in unique[:12]:
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        width, height = int(page["width"]), int(page["height"])
        raw = ctx.effective_blocks[page_name][bid]
        blk = AgentBlock(raw, bid)
        try:
            region = _crop_region(blk.xyxy, width, height, 24)
        except ValueError:
            continue
        if page_name != cached_page:
            original_path, base_path, _ = _base_image_path(ctx.project, page_name)
            original_image = _load_qimage(original_path)
            base_image = original_image if base_path == original_path else _load_qimage(base_path)
            rendered_image = render_page_image(
                base_image, ctx.effective_blocks[page_name], ctx.project.directory
            )
            cached_page = page_name
        sheet = _make_crop_sheet(original_image, base_image, rendered_image, region)
        rows.append(sheet)
        sheet.save(str(crops_dir / f"{page_index}_{bid}.png"), "PNG")
    if not rows:
        return []
    target_w = 960
    scaled: list[QImage] = []
    for image in rows:
        scale = min(1.0, target_w / max(1, image.width()))
        scaled.append(
            image.scaled(
                max(1, int(round(image.width() * scale))),
                max(1, int(round(image.height() * scale))),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
    gap = 8
    total_h = sum(img.height() for img in scaled) + gap * (len(scaled) - 1)
    sheet = QImage(
        max(img.width() for img in scaled), total_h,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    sheet.fill(QColor(225, 225, 225))
    painter = QPainter(sheet)
    y = 0
    for image in scaled:
        painter.drawImage(0, y, image)
        y += image.height() + gap
    painter.end()
    out = ctx.work / "qa_defects_sheet.png"
    sheet.save(str(out), "PNG")
    return [out]


# ── proposal / apply ────────────────────────────────────────────────────────


def build_proposal(
    work_dir: str | Path,
    *,
    out: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    ctx = load_work_context(work_dir)
    review_result = validate_review(work_dir)
    qa_result = run_qa(work_dir, write=True)
    changes: list[dict[str, Any]] = []
    for page_name in ctx.page_order:
        bucket = ctx.overrides.get(page_name) or {}
        if not bucket:
            continue
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        for bid_key in sorted(bucket, key=lambda key: int(key)):
            bid = int(bid_key)
            base_raw = ctx.base_blocks[page_name][bid]
            effective_raw = ctx.effective_blocks[page_name][bid]
            base_blk = AgentBlock(base_raw, bid)
            effective_blk = AgentBlock(effective_raw, bid)
            before: dict[str, Any] = {}
            after: dict[str, Any] = {}
            for key in bucket[bid_key]:
                before_value = _block_field_value(base_blk, key)
                after_value = _block_field_value(effective_blk, key)
                if _field_equal(key, before_value, after_value):
                    continue
                before[key] = before_value
                after[key] = after_value
            if not before:
                continue
            changes.append(
                {
                    "page": page_name,
                    "page_index": page_index,
                    "id": bid,
                    "ref": f"{page_index}:{bid}",
                    "before": before,
                    "after": after,
                }
            )
    if not changes:
        status = "no_changes"
    elif qa_result["summary"]["hard_fail_count"] > 0:
        status = "needs_fix"
    else:
        status = "ready_for_review"
    unresolved = [
        issue for issue in qa_result["issues"] if issue["severity"] == "hard"
    ]
    proposal = {
        "schema": SCHEMA,
        "type": "typeset_proposal",
        "created": int(time.time()),
        "requires_human_review": True,
        "project": {
            "directory": str(ctx.project.directory),
            "json_path": str(ctx.project.json_path),
            "name": ctx.project.name,
            "base_hash": ctx.package["project"]["base_hash"],
        },
        "base": {
            "base_hash": ctx.package["project"]["base_hash"],
            "page_hashes": {
                page_name: ctx.package["page_hashes"][page_name]
                for page_name in sorted(
                    {
                        change["page"]
                        for change in changes
                    }
                    or set(ctx.page_order)
                )
                if page_name in ctx.package.get("page_hashes", {})
            },
        },
        "status": status,
        "summary": {
            "changed_blocks": len(changes),
            "changed_fields": sum(len(c["after"]) for c in changes),
            "hard_fail_count": qa_result["summary"]["hard_fail_count"],
            "warning_count": qa_result["summary"]["warning_count"],
        },
        "changes": changes,
        "qa": {
            "verdict": qa_result["verdict"],
            "summary": qa_result["summary"],
            "unresolved": unresolved,
            "issues": qa_result["issues"],
            "qa_path": str(ctx.work / "qa.json"),
            "defect_sheet": qa_result.get("defect_sheet"),
        },
        "review": {
            "review_path": review_result["review_path"],
            "pages_reviewed": review_result["pages_reviewed"],
            "page_notes": review_result["page_notes"],
            "finding_count": review_result["finding_count"],
            "findings": review_result["findings"],
            "needs_human": review_result["needs_human"],
            "accepted": review_result["accepted"],
            "fixed": review_result["fixed"],
        },
        "work_dir": str(ctx.work),
        "note": note or "",
    }
    target = Path(out).expanduser().resolve() if out else ctx.work / "proposal.json"
    _write_json(target, proposal)
    return {
        "ok": True,
        "proposal": str(target),
        "status": status,
        "requires_human_review": True,
        "changed_blocks": len(changes),
        "hard_fail_count": qa_result["summary"]["hard_fail_count"],
        "warning_count": qa_result["summary"]["warning_count"],
        "review_findings": review_result["finding_count"],
        "needs_human": len(review_result["needs_human"]),
    }


def _md_cell(text: Any, limit: int = 42) -> str:
    value = str(text or "").replace("\r", " ").replace("\n", " / ").replace("|", "\\|")
    value = value.strip()
    if len(value) > limit:
        value = value[: limit - 1] + "…"
    return value or "—"


def _render_handoff_report(
    proposal: Mapping[str, Any], dest: Path
) -> str:
    from datetime import datetime

    project = proposal.get("project") or {}
    summary = proposal.get("summary") or {}
    qa = proposal.get("qa") or {}
    review = proposal.get("review") or {}
    changes = proposal.get("changes") or []
    lines: list[str] = [
        "# AI 初稿审校说明",
        "",
        f"- 来源工程：`{project.get('directory', '')}`",
        f"- 初稿副本：`{dest}`",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"- 变更规模：{summary.get('changed_blocks', len(changes))} 块 / "
        f"{summary.get('changed_fields', 0)} 字段",
        f"- 确定性 QA：{qa.get('verdict', '?')}（硬失败 "
        f"{summary.get('hard_fail_count', 0)}，警告 {summary.get('warning_count', 0)}）",
        "- 人工审校：必需；本目录是独立副本，来源工程未被改动。",
    ]
    note = str(proposal.get("note") or "").strip()
    if note:
        lines.append(f"- Agent 备注：{note}")
    lines += [
        "",
        "## 人工接手",
        "",
        "1. 在 Ballon 左侧打开菜单选择 **Open Folder ...**（或 **Open Project ...**），选中本目录。",
        "2. 按普通工程审校、编辑并保存；`.ballon_ai_draft.json` 仅为元数据，不影响打开。",
    ]
    work_dir = str(proposal.get("work_dir") or "").strip()
    if work_dir:
        lines.append(
            f"3. 中间产物与对比裁剪保留在 `{work_dir}`，便于复查；验收后可删除。"
        )
    lines += ["", "## 变更摘要", ""]
    if changes:
        lines += ["| 页 | 块 | 变更字段 | 译文摘要 |", "|---|---|---|---|"]
        for change in changes:
            after = change.get("after") or {}
            fields_text = ", ".join(sorted(after))
            text = after.get("translation")
            if text is None:
                text = "（未改译文）"
            lines.append(
                f"| {_md_cell(change.get('page'), 24)} | "
                f"`{change.get('ref', '')}` | {_md_cell(fields_text, 48)} | "
                f"{_md_cell(text)} |"
            )
    else:
        lines.append("无字段变更。")

    findings = review.get("findings") or []
    lines += ["", "## Agent 检查记录", ""]
    lines.append(
        f"- 已审页面：{review.get('pages_reviewed', 0)}；记录问题：{len(findings)}"
    )
    if findings:
        for action, title in (
            ("needs_human", "待人工处理"),
            ("accepted", "已接受（保留现状）"),
            ("fixed", "已修复"),
        ):
            group = [f for f in findings if f.get("action") == action]
            if not group:
                continue
            lines += ["", f"### {title}（{len(group)}）", ""]
            for finding in group:
                code = f" `{finding['code']}`" if finding.get("code") else ""
                lines.append(
                    f"- `{finding.get('ref', '')}` "
                    f"[{finding.get('category', 'other')}/{finding.get('severity', 'minor')}]"
                    f"{code}：{finding.get('issue', '')}"
                )
    else:
        lines.append("Agent 未记录额外问题。")
    page_notes = review.get("page_notes") or []
    if page_notes:
        lines += ["", "### 逐页备注", ""]
        for entry in page_notes:
            lines.append(f"- {entry.get('page', '')}：{entry.get('notes', '')}")

    issues = qa.get("issues") or []
    warning_counts: dict[str, int] = {}
    for issue in issues:
        if issue.get("severity") == "warning":
            code = str(issue.get("code") or "warning")
            warning_counts[code] = warning_counts.get(code, 0) + 1
    if warning_counts:
        lines += ["", "## 确定性检查提醒", ""]
        for code, count in sorted(warning_counts.items()):
            lines.append(f"- `{code}` × {count}")
    lines += [
        "",
        "## 说明",
        "",
        "- 机器检查覆盖溢出、越界、重叠、低对比、字号异常与显式断行风险；"
        "语气、审美、气泡形状与效果栈仍需人工判断。",
        "- 拟声词字体、底图修复残留等已知边界按 Agent 记录留待人工处理。",
        "",
    ]
    return "\n".join(lines)


def apply_proposal(
    project_dir: str | Path,
    proposal_path: str | Path,
    dest_dir: str | Path,
) -> dict[str, Any]:
    proposal = _read_json(Path(proposal_path).expanduser().resolve())
    if not isinstance(proposal, dict) or proposal.get("type") != "typeset_proposal":
        raise ValueError("not a typeset_proposal JSON")
    if proposal.get("status") == "needs_fix":
        raise ValueError("proposal needs fixes before human review (QA hard failures remain)")
    if proposal.get("status") == "no_changes":
        raise ValueError("proposal has no changes")
    if proposal.get("status") != "ready_for_review":
        raise ValueError(f"unsupported proposal status: {proposal.get('status')!r}")
    project = load_project(project_dir)
    changes = proposal.get("changes")
    if not isinstance(changes, list) or not changes:
        raise ValueError("proposal has no changes")
    page_hashes = proposal.get("base", {}).get("page_hashes") or {}
    errors: list[str] = []
    current_pages: dict[str, list[Any]] = {}
    for page_name, expected_hash in page_hashes.items():
        if page_name not in project.page_names:
            errors.append(f"project is missing page {page_name}")
            continue
        raw_blocks = project.raw_blocks(page_name)
        current_pages[page_name] = raw_blocks
        if _page_base_hash(raw_blocks) != expected_hash:
            errors.append(f"page {page_name} changed since proposal was created")
    for change in changes:
        page_name = change.get("page")
        bid = change.get("id")
        if page_name not in current_pages:
            continue
        raw_blocks = current_pages[page_name]
        if not isinstance(bid, int) or bid < 0 or bid >= len(raw_blocks):
            errors.append(f"{page_name}: block id {bid!r} out of range")
            continue
        blk = AgentBlock(raw_blocks[bid], bid)
        for key, expected in (change.get("before") or {}).items():
            if key not in FIELD_SPECS:
                errors.append(f"{page_name}:{bid}: unknown field {key!r}")
                continue
            actual = _block_field_value(blk, key)
            if not _field_equal(key, actual, expected):
                errors.append(
                    f"{page_name}:{bid}: field {key} conflict "
                    f"(expected {expected!r}, found {actual!r})"
                )
    if errors:
        raise ValueError("Proposal is stale or conflicting:\n" + "\n".join(errors))

    dest = Path(dest_dir).expanduser().resolve()
    if dest == project.directory or project.directory in dest.parents:
        raise ValueError("Destination must be outside the source project directory")
    if dest.exists():
        raise ValueError(f"Destination already exists: {dest}")
    copy_stats = _copy_project_tree(project.directory, dest)
    payload = copy.deepcopy(project.payload)
    pages_json = payload.get("pages")
    if not isinstance(pages_json, dict):
        pages_json = {}
        payload["pages"] = pages_json
    for change in changes:
        page_name = change["page"]
        bid = int(change["id"])
        raw_blocks = pages_json.get(page_name)
        if not isinstance(raw_blocks, list):
            raw_blocks = []
            pages_json[page_name] = raw_blocks
        while len(raw_blocks) <= bid:
            raw_blocks.append({})
        raw_blocks[bid] = _apply_fields_to_raw(
            raw_blocks[bid] if isinstance(raw_blocks[bid], Mapping) else {},
            change["after"],
        )
    payload["directory"] = str(dest)
    source_json_name = project.json_path.name if project.json_path else ""
    if source_json_name and (dest / source_json_name).is_file():
        (dest / source_json_name).unlink()
    target_json = dest / f"imgtrans_{dest.name}.json"
    target_json.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report_path = dest / "AI_REVIEW.md"
    report_path.write_text(_render_handoff_report(proposal, dest), encoding="utf-8")
    marker = write_ai_draft_marker(
        dest,
        target_json.name,
        source_project=str(project.directory),
        base_hash=str(proposal.get("base", {}).get("base_hash") or ""),
        applied_changes=len(changes),
        note=str(proposal.get("note") or ""),
        work_dir=str(proposal.get("work_dir") or ""),
        review_report=report_path.name,
    )
    return {
        "ok": True,
        "dest": str(dest),
        "project_json": str(target_json),
        "marker": str(marker),
        "review_report": str(report_path),
        "applied_changes": len(changes),
        "applied_fields": sum(len(change.get("after") or {}) for change in changes),
        "originals_linked": copy_stats["originals_linked"],
        "originals_copied": copy_stats["originals_copied"],
        "requires_human_review": True,
    }
