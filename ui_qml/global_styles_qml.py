"""Pure-Python global style library store + editable field patch helpers.

Mirrors ``utils/global_styles.py`` JSON shape (``config/global_styles.json``:
a list of ``{"name": str, "fontformat": <FontFormat serialized dict>}``) and
``utils/base_styles.py::BaseStyle`` serialization without importing
``utils.base_styles`` — that module imports ``utils.face_resolver`` which pulls
in ``qtpy`` and would violate the PySide6-only QML process rule.

The library is a pure template store: nothing in this module applies a style
to any project block.
"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import fields as dataclass_fields
from pathlib import Path
from typing import Any, Iterable, Mapping

from utils.fontformat import FontFormat

from .workbench_extra import normalize_rgb, parse_hex_color, rgb_hex

_VALID_FF_FIELDS = {field.name for field in dataclass_fields(FontFormat)}


def _parse_fontformat(raw: Any) -> FontFormat:
    if isinstance(raw, FontFormat):
        return raw.deepcopy()
    if not isinstance(raw, dict):
        return FontFormat()
    try:
        return FontFormat(**copy.deepcopy(raw))
    except Exception:
        filtered = {k: copy.deepcopy(v) for k, v in raw.items() if k in _VALID_FF_FIELDS}
        try:
            return FontFormat(**filtered)
        except Exception:
            return FontFormat()


def load_styles(path: str | os.PathLike) -> list[dict]:
    """Load library entries tolerantly (invalid entries skipped)."""
    file_path = Path(str(path or ""))
    if not file_path.is_file():
        return []
    try:
        entries = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(entries, list):
        return []
    styles: list[dict] = []
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or "name" not in entry
            or "fontformat" not in entry
        ):
            continue
        try:
            ffmt = _parse_fontformat(entry.get("fontformat"))
        except Exception:
            continue
        styles.append({"name": str(entry.get("name") or ""), "fontformat": ffmt})
    return styles


def save_styles(path: str | os.PathLike, styles: Iterable[Mapping[str, Any]]) -> bool:
    """Atomic tmp + replace write in the legacy library format."""
    try:
        file_path = Path(str(path or ""))
        file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [
            {
                "name": str(entry.get("name") or ""),
                "fontformat": entry["fontformat"].to_serializable_dict(),
            }
            for entry in styles or []
        ]
        tmp = str(file_path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False))
        os.replace(tmp, file_path)
        return True
    except Exception:
        return False


def unique_name(existing: Iterable[str], name: str) -> str:
    cleaned = str(name or "").strip() or "Style"
    names = {str(item) for item in existing}
    if cleaned not in names:
        return cleaned
    n = 2
    while f"{cleaned} {n}" in names:
        n += 1
    return f"{cleaned} {n}"


def field_values(name: str, ffmt: FontFormat) -> dict:
    """JSON-friendly snapshot of the editable style fields."""
    font_weight = ffmt.font_weight
    return {
        "name": str(name or ""),
        "fontFamily": str(ffmt.font_family or ""),
        "fontSize": float(ffmt.font_size),
        "vertical": bool(ffmt.vertical),
        "alignment": int(ffmt.alignment or 0),
        "fontWeight": int(font_weight) if isinstance(font_weight, int) else 0,
        "italic": bool(ffmt.italic),
        "underline": bool(ffmt.underline),
        "strikeout": bool(ffmt.strikeout),
        "textColor": rgb_hex(getattr(ffmt, "frgb", [0, 0, 0])),
        "strokeWidth": float(getattr(ffmt, "stroke_width", 0.0) or 0.0),
        "strokeColor": rgb_hex(getattr(ffmt, "srgb", [0, 0, 0])),
        "opacity": float(getattr(ffmt, "opacity", 1.0)),
        "lineSpacing": float(ffmt.line_spacing),
        "letterSpacing": float(ffmt.letter_spacing),
    }


def _to_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def apply_patch(ffmt: FontFormat, patch: Mapping[str, Any]) -> bool:
    """Apply edited fields to ``ffmt``; returns True when anything changed."""
    if not isinstance(patch, Mapping):
        return False
    changed = False

    if "fontFamily" in patch:
        value = str(patch["fontFamily"] or "").strip()
        if value and value != ffmt.font_family:
            ffmt.font_family = value
            changed = True

    if "fontSize" in patch:
        value = max(1.0, _to_float(patch["fontSize"], ffmt.font_size))
        if abs(value - float(ffmt.font_size)) > 1e-6:
            ffmt.font_size = value
            changed = True

    if "vertical" in patch:
        value = bool(patch["vertical"])
        if value != bool(ffmt.vertical):
            ffmt.vertical = value
            changed = True

    if "alignment" in patch:
        value = max(0, min(2, int(_to_float(patch["alignment"], ffmt.alignment))))
        if value != int(ffmt.alignment or 0):
            ffmt.alignment = value
            changed = True

    if "fontWeight" in patch:
        raw = patch["fontWeight"]
        if raw in (None, "", 0, "0"):
            value = None
        else:
            weight = int(_to_float(raw, 400))
            value = max(1, min(1000, weight))
        if value != ffmt.font_weight:
            ffmt.font_weight = value
            changed = True

    for key, attr in (
        ("italic", "italic"),
        ("underline", "underline"),
        ("strikeout", "strikeout"),
    ):
        if key in patch:
            value = bool(patch[key])
            if value != bool(getattr(ffmt, attr)):
                setattr(ffmt, attr, value)
                changed = True

    if "lineSpacing" in patch:
        value = max(0.1, _to_float(patch["lineSpacing"], ffmt.line_spacing))
        if abs(value - float(ffmt.line_spacing)) > 1e-6:
            ffmt.line_spacing = value
            changed = True

    if "letterSpacing" in patch:
        value = max(0.0, _to_float(patch["letterSpacing"], ffmt.letter_spacing))
        if abs(value - float(ffmt.letter_spacing)) > 1e-6:
            ffmt.letter_spacing = value
            changed = True

    if "opacity" in patch:
        value = max(0.0, min(1.0, _to_float(patch["opacity"], 1.0)))
        if abs(value - float(getattr(ffmt, "opacity", 1.0))) > 1e-6:
            ffmt.opacity = value
            changed = True

    # Stroke width must land before stroke color so the stroke effect exists
    # when the legacy ``srgb`` view is assigned.
    if "strokeWidth" in patch:
        value = max(0.0, _to_float(patch["strokeWidth"], 0.0))
        if abs(value - float(getattr(ffmt, "stroke_width", 0.0) or 0.0)) > 1e-6:
            ffmt.stroke_width = value
            changed = True

    if "strokeColor" in patch:
        rgb = parse_hex_color(patch["strokeColor"])
        if rgb is not None and list(getattr(ffmt, "srgb", [0, 0, 0])) != rgb:
            ffmt.srgb = rgb
            changed = True

    if "textColor" in patch:
        rgb = parse_hex_color(patch["textColor"])
        if rgb is not None and list(getattr(ffmt, "frgb", [0, 0, 0])) != rgb:
            ffmt.frgb = rgb
            changed = True

    return changed
