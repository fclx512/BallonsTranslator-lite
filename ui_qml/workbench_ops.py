"""Pure workbench algorithms for the PySide6/QML shell.

Legacy implementations live in ``ui/batch_merge.py`` and
``ui/batch_inpaint.py``.  Those modules cannot be imported here: they pull in
``ui/batch_ops.py`` -> ``utils/block_actions.py`` / ``utils/block_tags.py``
which import ``PyQt6.QtCore`` at module import time, and the QML process must
stay PySide6-only.

This module keeps only the pure geometry / numpy logic needed by the QML
workbench dialogs, operating on the QML controller's ``BlockRecord`` duck type
(``xyxy``, ``source_lines``, ``translation``, ``rich_text``, ``fontformat``
fields, ``tags`` and ``src_is_vertical``).  The grouping thresholds, direction
vote order, merge writeback contract and simple-background classifier follow
the legacy implementations line by line; only the Qt rich-text document
rebuild is simplified to HTML fragment joining (the QML canvas renderer reads
``rich_text`` fragments, not a full Qt document).
"""

from __future__ import annotations

import copy
import html
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

Rect = List[int]
GroupKey = Tuple[str, int]

# Plan skip reason codes (same values as ui/batch_merge.py / ui/batch_inpaint.py)
SKIP_NO_BLOCKS = "no-blocks"
SKIP_NO_GROUPS = "no-groups"
SKIP_NO_MASK = "no-mask"
SKIP_NO_IMAGE = "no-image"
SKIP_MASK_MISMATCH = "mask-size-mismatch"
SKIP_NO_SIMPLE = "no-simple-blocks"

LOW_CONF_ID = "ocr_low_conf"


# ── Geometry helpers (mirrors utils/block_geometry.py without shapely) ──────


def rect_of(blk) -> Optional[Rect]:
    xyxy = getattr(blk, "xyxy", None)
    if not xyxy or len(xyxy) < 4:
        return None
    try:
        x1, y1, x2, y2 = (int(round(float(v))) for v in list(xyxy)[:4])
    except (TypeError, ValueError):
        return None
    if x2 - x1 <= 0 or y2 - y1 <= 0:
        return None
    return [x1, y1, x2, y2]


def overlap_ratio(a_lo: int, a_hi: int, b_lo: int, b_hi: int) -> float:
    shorter = min(a_hi - a_lo, b_hi - b_lo)
    if shorter <= 0:
        return 0.0
    return max(0, min(a_hi, b_hi) - max(a_lo, b_lo)) / shorter


def gap_length(a_lo: int, a_hi: int, b_lo: int, b_hi: int) -> int:
    return max(0, max(a_lo, b_lo) - min(a_hi, b_hi))


def expand_limited(
    rect: Rect,
    amount: int,
    page_size: Tuple[int, int],
    neighbors: Sequence[Rect],
) -> Rect:
    x1, y1, x2, y2 = rect
    width, height = page_size
    left, top, right, bottom = x1 - amount, y1 - amount, x2 + amount, y2 + amount
    for nx1, ny1, nx2, ny2 in neighbors:
        if ny2 <= y1 or ny1 >= y2:
            if nx2 <= x1:
                left = max(left, nx2)
            elif nx1 >= x2:
                right = min(right, nx1)
        if nx2 <= x1 or nx1 >= x2:
            if ny2 <= y1:
                top = max(top, ny2)
            elif ny1 >= y2:
                bottom = min(bottom, ny1)
    left = max(0, min(left, x1))
    top = max(0, min(top, y1))
    right = min(width, max(right, x2))
    bottom = min(height, max(bottom, y2))
    return [left, top, right, bottom]


# ── Merge (port of ui/batch_merge.py pure algorithm) ────────────────────────


@dataclass
class MergeConfig:
    overlap_min: float = 0.6
    size_ratio_min: float = 0.6
    max_gap_ratio: float = 1.0
    oversize_ratio: float = 0.85
    expand_ratio: float = 0.5


@dataclass
class MergeGroup:
    pagename: str
    indices: List[int]
    rects: List[Rect]
    bbox: Rect
    vertical: bool
    basis: str
    order_suspect: bool
    oversize: bool

    @property
    def key(self) -> GroupKey:
        return (self.pagename, min(self.indices))

    @property
    def size(self) -> int:
        return len(self.indices)


def _pair_axis(ra: Rect, rb: Rect, cfg: MergeConfig) -> Optional[str]:
    ox = overlap_ratio(ra[0], ra[2], rb[0], rb[2])
    oy = overlap_ratio(ra[1], ra[3], rb[1], rb[3])
    axis = "x" if ox >= oy else "y"
    if (ox if axis == "x" else oy) < cfg.overlap_min:
        return None
    if axis == "x":
        a_size, b_size = ra[3] - ra[1], rb[3] - rb[1]
        gap = gap_length(ra[1], ra[3], rb[1], rb[3])
    else:
        a_size, b_size = ra[2] - ra[0], rb[2] - rb[0]
        gap = gap_length(ra[0], ra[2], rb[0], rb[2])
    if min(a_size, b_size) / max(a_size, b_size) < cfg.size_ratio_min:
        return None
    if gap > cfg.max_gap_ratio * min(a_size, b_size):
        return None
    return axis


def _cluster(rects: Sequence[Rect], cfg: MergeConfig) -> Tuple[List[List[int]], int]:
    n = len(rects)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[max(ri, rj)] = min(ri, rj)

    pairs = 0
    for i in range(n):
        for j in range(i + 1, n):
            if _pair_axis(rects[i], rects[j], cfg) is not None:
                pairs += 1
                union(i, j)

    comps: Dict[int, List[int]] = {}
    for i in range(n):
        comps.setdefault(find(i), []).append(i)
    return [sorted(members) for members in comps.values()], pairs


def _majority(values: Iterable[Optional[bool]]) -> Optional[bool]:
    votes = [bool(v) for v in values if v is not None]
    if not votes:
        return None
    return sum(1 for v in votes if v) * 2 >= len(votes)


def _direction_from_order(rects: Sequence[Rect]) -> Optional[bool]:
    if len(rects) < 2:
        return None
    dx = sum(
        rects[i + 1][0] + rects[i + 1][2] - rects[i][0] - rects[i][2]
        for i in range(len(rects) - 1)
    )
    dy = sum(
        rects[i + 1][1] + rects[i + 1][3] - rects[i][1] - rects[i][3]
        for i in range(len(rects) - 1)
    )
    if dx == 0 and dy == 0:
        return None
    if abs(dx) > abs(dy):
        return dx < 0
    return False


def _order_key(rect: Rect, vertical: bool, idx: int):
    cx = (rect[0] + rect[2]) / 2
    cy = (rect[1] + rect[3]) / 2
    if vertical:
        return (-cx, cy, idx)
    return (cy, cx, idx)


def _src_vertical(blk) -> Optional[bool]:
    value = getattr(blk, "src_is_vertical", None)
    if value is None:
        value = getattr(blk, "vertical", None)
    return None if value is None else bool(value)


def _judge_direction(members, page_blocks, all_pages) -> Tuple[bool, str]:
    votes = [_src_vertical(blk) for _, blk, _ in members]
    voted = _majority(votes)
    if voted is not None:
        return voted, "group"
    inferred = _direction_from_order([rect for _, _, rect in members])
    if inferred is not None:
        return inferred, "order"
    page_vote = _majority(_src_vertical(b) for b in page_blocks)
    if page_vote is not None:
        return page_vote, "page"
    book_vote = _majority(
        _src_vertical(b)
        for blocks in all_pages.values()
        for b in (blocks or [])
    )
    if book_vote is not None:
        return book_vote, "book"
    return False, "default"


def _is_oversize(bbox: Rect, size: Optional[Tuple[int, int]], ratio: float) -> bool:
    if not size:
        return False
    width, height = size
    return (bbox[2] - bbox[0]) > width * ratio or (bbox[3] - bbox[1]) > height * ratio


def plan_merge(
    pages: Dict[str, List],
    page_size_fn: Callable[[str], Optional[Tuple[int, int]]],
    cfg: Optional[MergeConfig] = None,
) -> dict:
    """Read-only merge plan; mirrors ``ui/batch_merge.py::BatchMerge.plan``."""
    cfg = cfg or MergeConfig()
    groups: List[MergeGroup] = []
    counts: Dict[str, int] = {}
    skipped: Dict[str, str] = {}
    rotated = pairs = 0

    for pagename, blk_list in pages.items():
        blk_list = blk_list or []
        if not blk_list:
            skipped[pagename] = SKIP_NO_BLOCKS
            continue
        candidates = []
        n_rotated = 0
        for idx, blk in enumerate(blk_list):
            if getattr(blk, "angle", 0):
                n_rotated += 1
                continue
            rect = rect_of(blk)
            if rect is not None:
                candidates.append((idx, blk, rect))
        rotated += n_rotated
        comps, pair_count = _cluster([rect for _, _, rect in candidates], cfg)
        pairs += pair_count
        page_groups: List[MergeGroup] = []
        size = page_size_fn(pagename)
        for comp in comps:
            if len(comp) < 2:
                continue
            members = [candidates[i] for i in comp]
            rects = [rect for _, _, rect in members]
            bbox = [
                min(r[0] for r in rects),
                min(r[1] for r in rects),
                max(r[2] for r in rects),
                max(r[3] for r in rects),
            ]
            vertical, basis = _judge_direction(members, blk_list, pages)
            ordered = sorted(
                range(len(members)),
                key=lambda k: _order_key(rects[k], vertical, members[k][0]),
            )
            order_suspect = [members[k][0] for k in ordered] != [
                idx for idx, _, _ in members
            ]
            page_groups.append(
                MergeGroup(
                    pagename=pagename,
                    indices=[idx for idx, _, _ in members],
                    rects=rects,
                    bbox=bbox,
                    vertical=vertical,
                    basis=basis,
                    order_suspect=order_suspect,
                    oversize=_is_oversize(bbox, size, cfg.oversize_ratio),
                )
            )
        page_groups.sort(key=lambda g: min(g.indices))
        if not page_groups:
            skipped[pagename] = SKIP_NO_GROUPS
        else:
            groups.extend(page_groups)
            counts[pagename] = len(page_groups)

    oversize = sum(1 for g in groups if g.oversize)
    return {
        "groups": groups,
        "group_count": len(groups),
        "member_count": sum(g.size for g in groups),
        "pair_count": pairs,
        "oversize": oversize,
        "suspect": sum(1 for g in groups if g.order_suspect),
        "rotated": rotated,
        "apply_default": len(groups) - oversize,
        "pages": counts,
        "skipped": skipped,
        "cancelled": False,
    }


def _join_source_lines(lines: Sequence[str]) -> str:
    import re

    cjk = re.compile(r"[\uac00-\ud7a3\u3040-\u30ff\u4e00-\u9FFF]")
    text = ""
    for raw in lines or []:
        part = str(raw)
        if (
            text
            and part
            and text[-1].isalpha()
            and part[0].isalpha()
            and cjk.search(text[-1]) is None
            and cjk.search(part[0]) is None
        ):
            text += " "
        text += part
    return text.strip()


def _merged_text(members, flatten_lines: bool) -> List[str]:
    out: List[str] = []
    for _, blk in members:
        lines = list(getattr(blk, "source_lines", None) or [])
        if flatten_lines:
            out.extend(str(line) for line in lines)
        else:
            out.append(_join_source_lines(lines))
    return out


def _merged_translation(members) -> str:
    parts = []
    for _, blk in members:
        text = str(getattr(blk, "translation", "") or "").strip()
        if text:
            parts.append(text)
    return "\n".join(parts)


def _merged_rich_text(members) -> str:
    """Join member rich-text fragments in reading order.

    The legacy QTextDocument rebuild is QtWidgets/qtpy-bound; the QML canvas
    renderer understands fragment HTML directly, so paragraph-level joining
    with ``<br>`` preserves inline annotations well enough for the QML shell.
    """
    if not any(str(getattr(blk, "rich_text", "") or "") for _, blk in members):
        return ""
    chunks: List[str] = []
    for _, blk in members:
        rich = str(getattr(blk, "rich_text", "") or "")
        if rich:
            chunks.append(rich)
        else:
            text = html.escape(str(getattr(blk, "translation", "") or ""))
            chunks.append(text.replace("\n", "<br>"))
    return "<br>".join(chunks)


def _merged_tags(members) -> dict:
    scores = []
    reasons = []
    seen = set()
    for _, blk in members:
        tags = getattr(blk, "tags", None) or {}
        entry = tags.get(LOW_CONF_ID) if isinstance(tags, dict) else None
        if not isinstance(entry, dict) or entry.get("source") != "program":
            continue
        score = entry.get("score")
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            scores.append(float(score))
        for reason in entry.get("reasons") or ():
            text = str(reason or "").strip()
            if text and text not in seen:
                seen.add(text)
                reasons.append(text)
    if not scores and not reasons:
        return {}
    payload = {"source": "program"}
    if scores:
        payload["score"] = round(min(scores), 4)
    if reasons:
        payload["reasons"] = reasons
    return {LOW_CONF_ID: payload}


def merge_blocks(
    blocks: List,
    groups: Sequence[MergeGroup],
    *,
    flatten_lines: bool = True,
    reversed_keys: Sequence[GroupKey] | None = None,
) -> Tuple[List, List[GroupKey]]:
    """Rebuild one page's block list; returns ``(new_blocks, applied_keys)``."""
    reversed_set = set(reversed_keys or ())
    replacements: Dict[int, object] = {}
    consumed = set()
    applied: List[GroupKey] = []
    for group in groups:
        if any(idx >= len(blocks) or idx < 0 for idx in group.indices):
            continue
        members = [(idx, blocks[idx]) for idx in group.indices]
        ordered = sorted(
            members,
            key=lambda pair: _order_key(
                rect_of(pair[1]) or [0, 0, 0, 0], group.vertical, pair[0]
            ),
        )
        if group.key in reversed_set:
            ordered.reverse()
        merged = copy.deepcopy(members[0][1])
        merged.source_lines = _merged_text(ordered, flatten_lines)
        merged.lines = [
            copy.deepcopy(line)
            for _, blk in ordered
            for line in (getattr(blk, "lines", None) or [])
        ]
        merged.translation = _merged_translation(ordered)
        merged.rich_text = _merged_rich_text(ordered)
        merged.xyxy = [float(v) for v in group.bbox]
        merged.tags = _merged_tags(ordered)
        if hasattr(merged, "merged"):
            merged.merged = True
        if hasattr(merged, "selected"):
            merged.selected = False
        if hasattr(merged, "dirty"):
            merged.dirty = True
        replacements[min(group.indices)] = merged
        consumed.update(group.indices)
        applied.append(group.key)
    if not replacements:
        return list(blocks), []
    new_list: List = []
    for idx, blk in enumerate(blocks):
        if idx in replacements:
            new_list.append(replacements[idx])
        elif idx in consumed:
            continue
        else:
            new_list.append(blk)
    return new_list, applied


# ── Simple background fill (port of ui/batch_inpaint.py + classify_simple) ──


def block_local_mask(msk: np.ndarray, rect) -> np.ndarray:
    """Keep only mask components intersecting this block's rectangle."""
    import cv2

    height, width = msk.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in rect)
    x1, x2 = max(0, min(x1, width)), max(0, min(x2, width))
    y1, y2 = max(0, min(y1, height)), max(0, min(y2, height))
    if x2 <= x1 or y2 <= y1:
        return msk
    count, labels = cv2.connectedComponents(
        (msk > 0).astype(np.uint8), connectivity=8
    )
    if count <= 1:
        return msk
    inside = np.unique(labels[y1:y2, x1:x2])
    inside = inside[inside > 0]
    if inside.size == 0:
        return msk
    return np.where(np.isin(labels, inside), msk, 0).astype(msk.dtype)


def classify_simple(im: np.ndarray, msk: np.ndarray, blk_rect=None):
    """Port of ``modules/inpaint/base.py::classify_simple`` (pure numpy/cv2)."""
    from utils.textblock_mask import extract_ballon_mask

    if msk is None or not np.any(msk):
        return True, None, None
    if blk_rect is not None:
        msk = block_local_mask(msk, blk_rect)
        if not np.any(msk):
            return True, None, None
    ballon_msk, non_text_msk = extract_ballon_mask(im, msk)
    if ballon_msk is None or non_text_msk is None:
        return True, None, None
    non_text_px = im[np.where(non_text_msk > 0)]
    if non_text_px.shape[0] == 0:
        return True, None, None
    average_bg_color = np.median(non_text_px, axis=0)
    std_rgb = np.std(non_text_px - average_bg_color, axis=0)
    std_max = np.max(std_rgb)
    inpaint_thresh = 7 if np.std(std_rgb) > 1 else 10
    if std_max < inpaint_thresh:
        return False, ballon_msk, average_bg_color
    return True, ballon_msk, average_bg_color


def _enlarge_window(xyxy, im_w: int, im_h: int, ratio: float = 1.7) -> List[int]:
    from utils.imgproc_utils import enlarge_window

    return [int(v) for v in enlarge_window(list(xyxy), im_w, im_h, ratio=ratio)]


def _scan_block(blk, img: np.ndarray, mask: np.ndarray):
    """Classify one block; returns ``(kind, rect, local_msk, bg, crop)``."""
    im_h, im_w = img.shape[:2]
    x1, y1, x2, y2 = _enlarge_window(blk.xyxy, im_w, im_h, ratio=1.7)
    im = img[y1:y2, x1:x2]
    msk = mask[y1:y2, x1:x2]
    if im.size == 0 or msk.size == 0:
        return "unknown", None, None, None, None
    local_rect = (
        blk.xyxy[0] - x1,
        blk.xyxy[1] - y1,
        blk.xyxy[2] - x1,
        blk.xyxy[3] - y1,
    )
    local_msk = block_local_mask(msk, local_rect)
    need_inpaint, ballon_msk, bg = classify_simple(im, local_msk)
    if ballon_msk is None:
        return "unknown", None, None, None, None
    if need_inpaint:
        return "complex", None, None, None, None
    return "simple", [x1, y1, x2, y2], local_msk, bg, (x1, y1, x2, y2)


def scan_simple_page(blocks: Sequence, img: np.ndarray, mask: np.ndarray) -> dict:
    entry = {"simple": 0, "complex": 0, "unknown": 0, "rects": []}
    for blk in blocks:
        kind, rect, _local, _bg, _crop = _scan_block(blk, img, mask)
        if rect is not None:
            entry["rects"].append(rect)
        entry[kind] += 1
    return entry


def fill_simple_page(
    blocks: Sequence, img: np.ndarray, mask: np.ndarray
) -> Tuple[np.ndarray, dict]:
    filled = img.copy()
    entry = {"simple": 0, "complex": 0, "unknown": 0, "rects": []}
    for blk in blocks:
        kind, rect, local_msk, bg, crop = _scan_block(blk, img, mask)
        if rect is not None:
            entry["rects"].append(rect)
        entry[kind] += 1
        if kind != "simple" or rect is None or local_msk is None or bg is None:
            continue
        x1, y1, x2, y2 = crop
        sub = filled[y1:y2, x1:x2]
        sub[np.where(local_msk > 127)] = bg
    return filled, entry


def transfer_covered(
    base: np.ndarray, ref: np.ndarray, filled: np.ndarray, rects: Sequence
) -> np.ndarray:
    """Paste only pixels changed by the fill onto an existing inpainted layer."""
    h, w = base.shape[:2]
    for x1, y1, x2, y2 in rects:
        x1, y1 = max(0, int(x1)), max(0, int(y1))
        x2, y2 = min(w, int(x2)), min(h, int(y2))
        if x2 <= x1 or y2 <= y1:
            continue
        new = filled[y1:y2, x1:x2]
        old = ref[y1:y2, x1:x2]
        target = base[y1:y2, x1:x2]
        if new.shape != old.shape or target.shape != new.shape:
            continue
        changed = (
            np.any(new != old, axis=-1) if new.ndim == 3 else new != old
        )
        if changed.any():
            target[changed] = new[changed]
    return base
