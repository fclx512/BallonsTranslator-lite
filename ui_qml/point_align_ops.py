"""Pure geometry helpers for whole-book alignment (QML port).

Mirrors legacy ``ui/point_align_dialog.py::block_edge_value`` /
``smart_default_target`` / ``_blk_br`` and the ghost-rect formula from
``PointAlignDialog._update_ghosts``.  No Qt imports so it stays testable and
can be used by the PySide6 QML controller without pulling legacy widgets in.
"""

from __future__ import annotations

from collections import Counter


def _blk_br(blk) -> tuple[float, float, float, float]:
    """Block ``(x, y, w, h)``; prefer ``_bounding_rect`` then fall back to xyxy."""
    if isinstance(blk, dict):
        br = blk.get("_bounding_rect")
        if br is None:
            xyxy = blk.get("xyxy") or [0.0, 0.0, 0.0, 0.0]
            x1, y1, x2, y2 = (float(v) for v in list(xyxy)[:4])
            br = (x1, y1, x2 - x1, y2 - y1)
        return tuple(float(v) for v in list(br)[:4])
    br = getattr(blk, "_bounding_rect", None)
    if br is None:
        x1, y1, x2, y2 = (float(v) for v in list(blk.xyxy)[:4])
        br = (x1, y1, x2 - x1, y2 - y1)
    return tuple(float(v) for v in list(br)[:4])


def _blk_angle(blk) -> float:
    raw = blk.get("angle", 0.0) if isinstance(blk, dict) else getattr(blk, "angle", 0.0)
    return float(raw or 0.0)


def block_edge_value(br, axis: str, mode: str) -> float:
    """Edge/center coordinate of rect ``(x, y, w, h)`` on axis/mode."""
    x, y, w, h = br
    if axis == "y":
        return {"top": y, "center": y + h / 2.0, "bottom": y + h}[mode]
    return {"left": x, "center": x + w / 2.0, "right": x + w}[mode]


def block_edge_value_for_block(blk, axis: str, mode: str) -> float:
    return block_edge_value(_blk_br(blk), axis, mode)


def smart_default_target(blocks, axis: str, mode: str) -> int:
    """Default target: mode of unrotated block edges; ties pick nearest median."""
    values = []
    for blk in blocks:
        if _blk_angle(blk) != 0:
            continue
        values.append(block_edge_value(_blk_br(blk), axis, mode))
    if not values:
        return 0
    counts = Counter(values)
    best = max(counts.values())
    modes = sorted(v for v, c in counts.items() if c == best)
    mid = modes[len(modes) // 2] if len(modes) % 2 else modes[len(modes) // 2 - 1]
    return int(round(min(modes, key=lambda v: (abs(v - mid), v))))


def ghost_rects(blocks, axis: str, mode: str, target: float) -> list[list[float]]:
    """Preview rectangles for every unrotated block whose edge differs from target."""
    rects: list[list[float]] = []
    target = float(target)
    for blk in blocks:
        if _blk_angle(blk) != 0:
            continue
        br = _blk_br(blk)
        delta = target - block_edge_value(br, axis, mode)
        if abs(delta) < 0.5:
            continue
        if axis == "y":
            rects.append([br[0], br[1] + delta, br[2], br[3]])
        else:
            rects.append([br[0] + delta, br[1], br[2], br[3]])
    return rects
