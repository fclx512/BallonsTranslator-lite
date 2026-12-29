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
* ``build_proposal`` - reviewable diff against the baseline plus QA status;
* ``apply_proposal`` - apply a proposal to a project copy for human review.

Nothing in this module imports the QML window controller; a lightweight
``AgentBlock`` view mirrors the attributes consumed by the shared renderer.
"""

from __future__ import annotations

import copy
import hashlib
import html
import json
import math
import re
import shutil
import time
from dataclasses import dataclass, fields as dataclass_fields
from pathlib import Path
from typing import Any, Mapping, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QImageReader, QPainter, QPen

from ui_qml.block_auto_layout import AutoLayoutFit, limit_dialogue_sizes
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
    "translation": FieldSpec(
        "block", "str",
        description="Rendered text (newlines start a new paragraph). "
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
        description="0=left, 1=center, 2=right.",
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
    "text": ("translation", "rich_text"),
    "geometry": ("xyxy", "angle"),
    "layout": ("bubble_layout", "vertical", "alignment", "font_size",
               "line_spacing", "letter_spacing"),
    "style": ("font_family", "font_weight", "italic", "underline", "strikeout",
              "frgb", "srgb", "stroke_width"),
}

# Progressive disclosure: default outputs only mention capability groups; the
# full field contract is queried on demand via the ``fields`` command.
_CAPABILITY_SUMMARY = {
    "observe": "show / crop / render",
    "edit": "edit draft fields (layout, style, text); query `fields` for details",
    "auto_layout": "fit deterministic auto layout on eligible blocks",
    "check": "qa deterministic layout checks",
    "propose": "propose emits a diff proposal for human review; apply writes a review copy "
               "with an AI draft marker for the GUI",
    "manual_only": "bubble contour, effect stacks and per-span rich-text styling "
                   "stay manual in Ballon",
}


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
    if key == "alignment":
        return int(blk.alignment or 0)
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
    if key in ("translation", "rich_text", "font_family"):
        return str(value)
    if key in ("font_weight",):
        return int(value) if value not in (None, 0) else None
    if key in ("vertical", "bubble_layout", "italic", "underline", "strikeout"):
        return bool(value)
    if key == "alignment":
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
            if key == "bubble_layout":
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
    return {
        "id": bid,
        "ref": f"{page_index}:{bid}",
        "source": _source_text(raw),
        "translation": blk.translation,
        "rich_text": blk.rich_text,
        "xyxy": [round(v, 2) for v in blk.xyxy],
        "angle": round(float(blk.angle or 0.0), 2),
        "vertical": bool(blk.vertical),
        "alignment": int(blk.alignment or 0),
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
        "det_model": blk.det_model,
        "label": blk.label,
        "source_font_size": round(source, 2) if source else None,
        "checks": _block_checks(blk, page_w, page_h),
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


def _make_contact_sheets(
    rendered: Sequence[dict[str, Any]],
    out_dir: Path,
    sheet_size: int = 6,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    sheets: list[Path] = []
    cols = 3
    cell_w, cell_h = 380, 540
    margin, caption_h = 14, 24
    label_font = QFont()
    label_font.setPixelSize(11)
    caption_font = QFont()
    caption_font.setPixelSize(12)
    for sheet_index, start in enumerate(range(0, len(rendered), sheet_size), start=1):
        group = rendered[start : start + sheet_size]
        rows = max(1, math.ceil(len(group) / cols))
        sheet = QImage(
            cols * (cell_w + margin) + margin,
            rows * (cell_h + caption_h + margin) + margin,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        sheet.fill(QColor(245, 245, 245))
        painter = QPainter(sheet)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            for pos, entry in enumerate(group):
                row, col = divmod(pos, cols)
                cell_x = margin + col * (cell_w + margin)
                cell_y = margin + row * (cell_h + caption_h + margin)
                image: QImage = entry["image"]
                scale = min(cell_w / max(1, image.width()), cell_h / max(1, image.height()))
                draw_w = max(1, int(round(image.width() * scale)))
                draw_h = max(1, int(round(image.height() * scale)))
                dx = cell_x + (cell_w - draw_w) // 2
                dy = cell_y + (cell_h - draw_h) // 2
                painter.drawImage(QRectF(dx, dy, draw_w, draw_h), image)
                painter.setPen(QPen(QColor(180, 180, 180), 1))
                painter.drawRect(QRectF(dx, dy, draw_w, draw_h))
                for block in entry["blocks"]:
                    x1, y1, x2, y2 = block["xyxy"]
                    rect = QRectF(
                        dx + x1 * scale, dy + y1 * scale,
                        (x2 - x1) * scale, (y2 - y1) * scale,
                    )
                    checks = block["checks"]
                    if not checks.get("has_text"):
                        color = QColor(230, 140, 0)
                    elif not checks.get("fits", True):
                        color = QColor(220, 30, 30)
                    else:
                        color = QColor(20, 150, 60)
                    painter.setPen(QPen(color, 2))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(rect)
                    painter.setFont(label_font)
                    painter.setPen(QPen(color, 1))
                    label = f"{block['ref']}"
                    painter.drawText(
                        QPointF(rect.x(), max(cell_y, rect.y() - 2)), label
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


# ── package / show / edit / fit ─────────────────────────────────────────────


def build_package(
    project_dir: str | Path,
    work_dir: str | Path,
    *,
    pages: str | None = None,
    sheet_size: int = 6,
) -> dict[str, Any]:
    project = load_project(project_dir)
    total = len(project.page_names)
    page_indices = parse_page_spec(pages, total)
    work = Path(work_dir).expanduser().resolve()
    work.mkdir(parents=True, exist_ok=True)
    preview_dir = work / "preview"
    if preview_dir.exists():
        shutil.rmtree(preview_dir)
    preview_pages_dir = preview_dir / "pages"
    preview_pages_dir.mkdir(parents=True, exist_ok=True)

    page_hashes: dict[str, str] = {}
    packed_pages: list[dict[str, Any]] = []
    rendered_entries: list[dict[str, Any]] = []
    for page_index in page_indices:
        page_name = project.page_names[page_index]
        raw_blocks = project.raw_blocks(page_name)
        page_hashes[page_name] = _page_base_hash(raw_blocks)
        width, height = _block_image_sizes(project, page_name)
        summaries = _block_summaries(raw_blocks, page_name, page_index, width, height)
        original, base_path, _ = _base_image_path(project, page_name)
        base_image = _load_qimage(base_path)
        rendered_image = render_page_image(base_image, raw_blocks, project.directory)
        preview_rel = f"preview/pages/{Path(page_name).stem}.png"
        rendered_image.save(str(work / preview_rel), "PNG")
        entry = {
            "page_index": page_index,
            "name": page_name,
            "width": width,
            "height": height,
            "original_image": page_name,
            "base_image": str(base_path.relative_to(project.directory)).replace("\\", "/"),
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
                "image": rendered_image,
                "blocks": summaries,
            }
        )

    sheets = _make_contact_sheets(
        rendered_entries, preview_dir / "sheets", sheet_size=sheet_size
    )
    sheet_rel = [str(p.relative_to(work)).replace("\\", "/") for p in sheets]
    sheet_by_page = {
        entry["name"]: sheet_rel[pos // max(1, int(sheet_size))]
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
        "capabilities": _CAPABILITY_SUMMARY,
    }
    _write_json(work / "package.json", package)
    _write_overrides(work, package, [p["name"] for p in packed_pages], {})
    (work / "qa.json").unlink(missing_ok=True)
    (work / "proposal.json").unlink(missing_ok=True)
    return {
        "ok": True,
        "work": str(work),
        "package": str(work / "package.json"),
        "draft": str(_draft_path(work)),
        "pages": len(packed_pages),
        "blocks": sum(p["block_count"] for p in packed_pages),
        "text_blocks": sum(p["text_block_count"] for p in packed_pages),
        "sheets": sheet_rel,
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
                    fields[key] = _normalize_field_value(key, value)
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
    if not _plain_text(blk).strip():
        return False
    return bool(blk.bubble_layout or blk.det_model == "koharu")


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
                            "skipped_reason": "requires bubble_layout or det_model=koharu and plain text",
                        }
                    )
                else:
                    ineligible_skipped += 1
                continue
            if blk.bubble_layout and blk.bubble_shape is not None:
                fx, fy, fw, fh = blk.bubble_shape.frame
                target = QRectF(float(fx), float(fy), float(fw), float(fh))
            else:
                x1, y1, x2, y2 = [float(v) for v in blk.xyxy[:4]]
                target = QRectF(x1, y1, max(1.0, x2 - x1), max(1.0, y2 - y1))
            cap = _source_font_size_hint(blk)
            if cap is None or cap <= 0:
                cap = max(float(blk.font_size), 4.0)
            fit = AutoLayoutFit(blk, target, flow_profile_for_block(blk), cap)
            fits.append(fit)
            fit_rows.append((blk, fit, {"target": target, "base_blk": base_blk}))
        if consistent and len(fits) > 1:
            limit_dialogue_sizes(fits)
        for blk, fit, meta in fit_rows:
            target: QRectF = meta["target"]
            new_fields: dict[str, Any] = {
                "alignment": 1,
                "xyxy": [
                    float(target.x()),
                    float(target.y()),
                    float(target.x() + target.width()),
                    float(target.y() + target.height()),
                ],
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
                    "before": {
                        "font_size": round(float(meta["base_blk"].font_size), 2),
                        "xyxy": [round(v, 2) for v in meta["base_blk"].xyxy],
                        "alignment": int(meta["base_blk"].alignment or 0),
                    },
                    "after": {
                        "font_size": round(float(effective_blk.font_size), 2),
                        "xyxy": [round(v, 2) for v in effective_blk.xyxy],
                        "alignment": int(effective_blk.alignment or 0),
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
                "image": image,
                "blocks": _block_summaries(
                    raw_blocks, page_name, page_index, width, height
                ),
            }
        )
    sheets = _make_contact_sheets(
        rendered_entries, render_dir / "sheets"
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
    ) -> None:
        issues.append(
            {
                "code": code,
                "severity": severity,
                "page": page["name"],
                "page_index": int(page["page_index"]),
                "id": None if bid is None else int(bid),
                "ref": f"{int(page['page_index'])}:"
                       + ("*" if bid is None else str(int(bid))),
                "detail": detail,
            }
        )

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
                region = _crop_region(block["xyxy"], width, height, 0)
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
        "note": "Deterministic layout checks only; semantic line breaking, "
                "style fit and aesthetic judgement still need visual inspection.",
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
    rows: list[tuple[dict[str, Any], QImage]] = []
    for page_name, bid in unique[:12]:
        page = ctx.pages_by_name[page_name]
        page_index = int(page["page_index"])
        width, height = int(page["width"]), int(page["height"])
        original_path, base_path, _ = _base_image_path(ctx.project, page_name)
        original_image = _load_qimage(original_path)
        base_image = _load_qimage(base_path)
        rendered_image = render_page_image(
            base_image, ctx.effective_blocks[page_name], ctx.project.directory
        )
        raw = ctx.effective_blocks[page_name][bid]
        blk = AgentBlock(raw, bid)
        region = _crop_region(blk.xyxy, width, height, 24)
        sheet = _make_crop_sheet(original_image, base_image, rendered_image, region)
        row_issues = [i for i in issues if i["page"] == page_name and i["id"] == bid]
        detail = {
            "ref": f"{page_index}:{bid}",
            "codes": [i["code"] for i in row_issues],
        }
        rows.append((detail, sheet))
        sheet.save(str(crops_dir / f"{page_index}_{bid}.png"), "PNG")
    if not rows:
        return []
    target_w = 960
    scaled: list[QImage] = []
    for _, image in rows:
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
    }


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
    if dest.exists():
        raise ValueError(f"Destination already exists: {dest}")
    shutil.copytree(project.directory, dest)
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
    marker = write_ai_draft_marker(
        dest,
        target_json.name,
        source_project=str(project.directory),
        base_hash=str(proposal.get("base", {}).get("base_hash") or ""),
        applied_changes=len(changes),
        note=str(proposal.get("note") or ""),
    )
    return {
        "ok": True,
        "dest": str(dest),
        "project_json": str(target_json),
        "marker": str(marker),
        "applied_changes": len(changes),
        "applied_fields": sum(len(change.get("after") or {}) for change in changes),
        "requires_human_review": True,
    }
