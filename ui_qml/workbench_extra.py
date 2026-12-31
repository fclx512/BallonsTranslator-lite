"""Shared color helpers for QML-side workbench modules.

The QML process is PySide6-only: legacy workbench modules import ``qtpy``
(``utils.global_styles`` -> ``utils.base_styles`` -> ``utils.face_resolver``)
and ``modules.*`` triggers PyQt imports through ``modules/__init__``.  This
module mirrors the legacy color parsing rules without importing any Qt binding.
"""

from __future__ import annotations

from typing import Any


def normalize_rgb(value: Any) -> list[int] | None:
    """len-3, 0..255 RGB list, otherwise None (mirrors proj_imgtrans)."""
    try:
        rgb = [int(v) for v in list(value)[:3]]
    except (TypeError, ValueError):
        return None
    if len(rgb) == 3 and all(0 <= v <= 255 for v in rgb):
        return rgb
    return None


def parse_hex_color(text: Any) -> list[int] | None:
    if isinstance(text, (list, tuple)):
        return normalize_rgb(text)
    raw = str(text or "").strip()
    if raw.startswith("#"):
        raw = raw[1:]
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) == 8:
        # Qt/QML colors stringify as #AARRGGBB; use the RGB channels.
        raw = raw[2:]
    if len(raw) != 6:
        return None
    try:
        return [int(raw[i : i + 2], 16) for i in (0, 2, 4)]
    except ValueError:
        return None


def rgb_hex(rgb: Any) -> str:
    values = normalize_rgb(rgb) or [0, 0, 0]
    return "#{:02x}{:02x}{:02x}".format(*values)
