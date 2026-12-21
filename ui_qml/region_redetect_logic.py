"""Pure geometry / reading-order logic for region re-detection in the QML shell.

This mirrors the pure parts of ``ui/region_redetect.py`` (insertion point,
page direction, block-list rebuild) without importing any legacy Qt module,
so the PySide6/QML process can apply a worker-produced ``RedetectPlan`` to
its own ``BlockRecord`` objects.  Detection itself still runs through
``ui/region_redetect.py::RegionRedetect`` in the bundled-Python worker (see
``ui_qml/qml_region_redetect_worker.py``) and keeps the regression harness
``scripts/region_redetect_order.py`` valid.

Only the pure sequence functions are ported; shape/overlap decisions
(``poly_overlap_ratio`` via shapely) stay in the worker.  Blocks without
``lines`` (QML demo/synthetic projects) fall back to their ``xyxy`` rectangle
for bands/centers so insertion still orders them sensibly; projects with real
quad polygons behave exactly like the legacy implementation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple

# Plan skip reason codes (same values as ui/region_redetect.py).
SKIP_TOO_SMALL = "too-small"
SKIP_NO_IMAGE = "no-image"
SKIP_NO_DETECTION = "no-detection"

INSERT_BEFORE = "before"
INSERT_FEW_BLOCKS = "few-blocks"
INSERT_APPEND = "append"
INSERT_ERROR = "error"


@dataclass
class RedetectConfig:
    expand: int = 24
    min_side: int = 8
    replace_overlap: float = 0.5
    min_neighbors: int = 1


def _get(blk: Any, name: str, default: Any = None) -> Any:
    if isinstance(blk, dict):
        return blk.get(name, default)
    return getattr(blk, name, default)


def _quad_points(blk: Any) -> List[List[float]]:
    points: List[List[float]] = []
    lines = _get(blk, "lines", None)
    if isinstance(lines, (list, tuple)):
        for line in lines:
            if not isinstance(line, (list, tuple)):
                continue
            for pnt in line:
                try:
                    points.append([float(pnt[0]), float(pnt[1])])
                except (TypeError, ValueError, IndexError):
                    continue
    return points


def _rect(blk: Any) -> Optional[List[int]]:
    xyxy = _get(blk, "xyxy", None)
    if not isinstance(xyxy, (list, tuple)) or len(xyxy) < 4:
        return None
    try:
        x1, y1, x2, y2 = (int(round(float(v))) for v in list(xyxy)[:4])
    except (TypeError, ValueError):
        return None
    if x2 <= x1 or y2 <= y1:
        return None
    return [x1, y1, x2, y2]


def poly_bands(blk: Any) -> Optional[List[float]]:
    """Axis-aligned extent from ``lines`` (falls back to ``xyxy``)."""
    pts = _quad_points(blk)
    if pts:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return [float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys))]
    rect = _rect(blk)
    if rect is None:
        return None
    return [float(v) for v in rect]


def poly_center(blk: Any) -> Optional[List[float]]:
    """Quad vertex mean (falls back to ``xyxy`` center, as legacy does)."""
    pts = _quad_points(blk)
    if pts:
        return [
            sum(p[0] for p in pts) / len(pts),
            sum(p[1] for p in pts) / len(pts),
        ]
    rect = _rect(blk)
    if rect is None:
        return None
    return [(rect[0] + rect[2]) / 2.0, (rect[1] + rect[3]) / 2.0]


def page_direction(blocks: Sequence[Any]) -> Tuple[bool, str]:
    """Infer reading direction from same-row neighbor pairs (legacy vote)."""
    votes: List[bool] = []
    for prev_blk, blk in zip(blocks, blocks[1:]):
        prev_band, band = poly_bands(prev_blk), poly_bands(blk)
        prev_center, center = poly_center(prev_blk), poly_center(blk)
        if None in (prev_band, band, prev_center, center):
            continue
        same_row = (
            band[1] <= prev_center[1] <= band[3]
            or prev_band[1] <= center[1] <= prev_band[3]
        )
        if not same_row or abs(center[0] - prev_center[0]) <= 1e-6:
            continue
        votes.append(center[0] < prev_center[0])
    if not votes:
        return True, "default"
    return sum(1 for v in votes if v) * 2 >= len(votes), "vote"


def group_center(blocks: Sequence[Any]) -> Optional[List[float]]:
    centers = [c for c in (poly_center(b) for b in blocks) if c is not None]
    if not centers:
        return None
    return [
        sum(c[0] for c in centers) / len(centers),
        sum(c[1] for c in centers) / len(centers),
    ]


def new_precedes(center: Sequence[float], other: Any, rtl: bool) -> Optional[bool]:
    other_band, other_center = poly_bands(other), poly_center(other)
    if other_band is None or other_center is None:
        return None
    if center[1] > other_band[3]:
        return False
    if center[1] < other_band[1]:
        return True
    return center[0] > other_center[0] if rtl else center[0] < other_center[0]


def insert_index(
    new_blocks: Sequence[Any],
    blocks: Sequence[Any],
    rtl: bool,
    *,
    config: Optional[RedetectConfig] = None,
) -> Tuple[int, str]:
    cfg = config or RedetectConfig()
    if len(blocks) < cfg.min_neighbors:
        return len(blocks), INSERT_FEW_BLOCKS
    try:
        center = group_center(new_blocks)
        if center is None:
            return len(blocks), INSERT_APPEND
        for idx, other in enumerate(blocks):
            if new_precedes(center, other, rtl) is True:
                return idx, INSERT_BEFORE
    except Exception:
        return len(blocks), INSERT_ERROR
    return len(blocks), INSERT_APPEND


def build_page(
    page_blocks: Sequence[Any],
    new_blocks: Sequence[Any],
    replaced_indices: Sequence[int],
    *,
    config: Optional[RedetectConfig] = None,
) -> dict:
    """Replace + insert new blocks as one group (mirrors legacy ``build_page``)."""
    replaced = sorted(
        {
            int(i)
            for i in replaced_indices
            if 0 <= int(i) < len(page_blocks)
        }
    )
    replaced_set = set(replaced)
    kept = [b for i, b in enumerate(page_blocks) if i not in replaced_set]
    rtl, basis = page_direction(kept)
    idx, why = insert_index(new_blocks, kept, rtl, config=config)
    blocks = list(kept[:idx]) + list(new_blocks) + list(kept[idx:])
    return {
        "blocks": blocks,
        "kept": len(kept),
        "replaced": replaced,
        "added": len(new_blocks),
        "inserted": [(idx + k, why) for k in range(len(new_blocks))],
        "direction": (rtl, basis),
        "insert_index": idx,
        "insert_reason": why,
        "kept_blocks": kept,
        "new_blocks": list(new_blocks),
    }


__all__ = [
    "INSERT_APPEND",
    "INSERT_BEFORE",
    "INSERT_ERROR",
    "INSERT_FEW_BLOCKS",
    "RedetectConfig",
    "SKIP_NO_DETECTION",
    "SKIP_NO_IMAGE",
    "SKIP_TOO_SMALL",
    "build_page",
    "group_center",
    "insert_index",
    "new_precedes",
    "page_direction",
    "poly_bands",
    "poly_center",
]
