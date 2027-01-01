"""Measured QML auto layout fitting and dialogue size balancing.

Mirrors the decisions in legacy ``ui/text_engine/bubble_layout.py`` without
importing its Qt bindings; all measurements go through the same flow layout
that ``ui_qml/block_text_renderer.py`` paints.
"""

from __future__ import annotations

import html
import math
import re
import sys
from statistics import median_high

from PySide6.QtCore import QRectF

from .block_text_renderer import (
    MIN_PIXEL_SIZE,
    block_flow_extent,
    flow_inset,
    measure_block_layout,
)

_ALIKE = 0.85
_MIN_FONT_SIZE = 9.0


def _valid_source_size(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0.0:
        return None
    return number if number <= sys.float_info.max else None


def _source_ink_size(blk) -> float | None:
    return _valid_source_size(getattr(blk, "_source_font_size", None))


def _plain_text(blk) -> str:
    rich = str(getattr(blk, "rich_text", "") or "")
    if rich:
        text = html.unescape(re.sub(r"<[^>]+>", "", rich))
        if text.strip():
            return text
    return str(getattr(blk, "translation", "") or "")


def authored_line_count(blk) -> int | None:
    """Count explicit semantic lines when the text carries authored breaks.

    A translation without newlines is intentionally left to natural wrapping.
    Rich-text paragraph tags count only when the plain translation does not
    already carry line breaks.
    """
    text = str(getattr(blk, "rich_text", "") or "")
    if text:
        text = re.sub(r"<br\s*/?>|</p\s*>", "\n", text, flags=re.IGNORECASE)
        text = html.unescape(re.sub(r"<[^>]+>", "", text))
    translation = str(getattr(blk, "translation", "") or "")
    if "\n" in translation or not text:
        text = translation
    if "\n" not in text:
        return None
    lines = [line for line in text.splitlines() if line.strip()]
    return len(lines) if len(lines) >= 2 else None


def layout_constraint(blk) -> tuple[QRectF, str]:
    """Resolve the region an auto-layout fit must stay inside.

    A Koharu bubble contour is the authoritative constraint: its frame is the
    coordinate region and ``flow_profile_for_block`` supplies the per-band
    usable spans.  Manually-created and legacy blocks without a contour keep
    their own ``xyxy`` rectangle, preserving the existing rectangular layout
    contract instead of inventing a synthetic bubble.
    """
    shape = getattr(blk, "bubble_shape", None)
    if bool(getattr(blk, "bubble_layout", False)) and shape is not None:
        frame = getattr(shape, "frame", None)
        if frame is None and isinstance(shape, dict):
            frame = shape.get("frame")
        if isinstance(frame, (list, tuple)) and len(frame) >= 4:
            try:
                fx, fy, fw, fh = (float(value) for value in frame[:4])
                if all(math.isfinite(value) for value in (fx, fy, fw, fh)):
                    return (
                        QRectF(fx, fy, max(1.0, fw), max(1.0, fh)),
                        "bubble",
                    )
            except (TypeError, ValueError):
                pass
    xyxy = getattr(blk, "xyxy", (0.0, 0.0, 1.0, 1.0)) or (0.0, 0.0, 1.0, 1.0)
    try:
        x1, y1, x2, y2 = (float(value) for value in xyxy[:4])
    except (TypeError, ValueError):
        x1, y1, x2, y2 = 0.0, 0.0, 1.0, 1.0
    return QRectF(x1, y1, max(1.0, x2 - x1), max(1.0, y2 - y1)), "box"


class AutoLayoutFit:
    """One block's measured fit inside a rectangle or contour."""

    def __init__(
        self,
        blk,
        rect: QRectF,
        profile,
        max_font_size=None,
        preferred_lines: int | None = None,
    ) -> None:
        self.blk = blk
        self.rect = QRectF(rect)
        self.preferred_lines = (
            int(preferred_lines)
            if preferred_lines is not None and int(preferred_lines) > 0
            else None
        )
        # Measure against both the exact frame (used by overflow checks) and
        # the integer texture size (used by painting); taking the smaller
        # dimension keeps a fit valid in both when rounding goes either way.
        raw_w = max(1.0, float(self.rect.width()))
        raw_h = max(1.0, float(self.rect.height()))
        self.local_rect = QRectF(
            0.0,
            0.0,
            max(1.0, min(raw_w, float(round(raw_w)))),
            max(1.0, min(raw_h, float(round(raw_h)))),
        )
        self.profile = profile
        cap = _valid_source_size(max_font_size)
        self.max_font_size = cap
        self.original = max(1.0, float(getattr(blk, "font_size", 24.0) or 24.0))
        self.target = self.original
        self.fitted = 0.0
        self.vertical = bool(getattr(blk, "vertical", False))
        self._cache: dict[tuple[float, bool], object] = {}
        initial_cap = cap if cap is not None else max(self.original, 4.0)
        self.target, self.fitted = self._maximum_size(
            initial_cap, grow_to=None
        )

    def _rendered_px(self, size: float) -> int:
        return max(MIN_PIXEL_SIZE, int(round(float(size))))

    def _measure(self, size: float, include_ink: bool):
        key = (round(float(size), 4), bool(include_ink))
        result = self._cache.get(key)
        if result is None:
            result = measure_block_layout(
                self.blk,
                self.local_rect,
                float(size),
                flow_profile=self.profile,
                include_ink=include_ink,
            )
            self._cache[key] = result
        return result

    def line_count(self, size: float | None = None) -> int:
        """Lines (vertical: columns) the renderer uses at ``size``."""
        result = self._measure(self.target if size is None else size, False)
        return int(getattr(result, "line_count", 0) or 0)

    def _fits_at(self, size: float, cap: float) -> bool:
        if self._rendered_px(size) > float(cap) + 1e-6:
            return False
        return bool(self._measure(size, False).fits)

    def _fits_preferred_at(self, size: float, cap: float) -> bool:
        if not self._fits_at(size, cap):
            return False
        if self.preferred_lines is None:
            return True
        return self._measure(size, False).line_count <= self.preferred_lines

    def _grow_dialogue(self, start: float, maximum: float, cap_result):
        baseline = (start, self._rendered_px(start))
        if self.profile is None or cap_result.ink.isEmpty():
            return baseline
        ink = cap_result.ink
        room = self.profile.room_around(ink, self.local_rect)
        if room.isEmpty() or not room.contains(ink):
            return baseline
        fill = max(ink.width() / room.width(), ink.height() / room.height())
        if fill <= 1e-9:
            return baseline
        target = min(maximum, start * 0.5 / fill)
        if target < start + 1.0 or not any(
            char.isalnum() for char in _plain_text(self.blk)
        ):
            return baseline
        if self.max_font_size is not None and (
            self._rendered_px(target) > self.max_font_size + 1e-6
        ):
            return baseline
        larger = self._measure(target, True)
        if not larger.fits:
            return baseline
        grown_px = self._rendered_px(target)
        if self.max_font_size is not None and grown_px > self.max_font_size + 1e-6:
            return baseline
        ramp = min(1.0, max(0.0, (target / start - 1.0) / 0.15))
        gap = flow_inset(
            block_flow_extent(self.blk, start), extra=0.25 * ramp
        )
        drift = larger.ink.center() - ink.center()
        room = self.profile.room_around(larger.ink, self.local_rect)
        if (
            math.hypot(drift.x(), drift.y()) > 0.25 * max(1, self._rendered_px(start))
            or room.isEmpty()
            or not room.contains(larger.ink.adjusted(-gap, -gap, gap, gap))
        ):
            return baseline
        target_ref = self.original if abs(grown_px - self.original) < 1e-6 else target
        return target_ref, grown_px

    def _maximum_size(self, cap: float, grow_to=None):
        cap = float(cap)
        if self.max_font_size is not None:
            cap = min(cap, self.max_font_size)
            if grow_to is not None:
                grow_to = min(float(grow_to), self.max_font_size)
        minimum = min(_MIN_FONT_SIZE, cap)
        fits = self._fits_at
        if self.preferred_lines is not None and self._fits_preferred_at(minimum, cap):
            # Preserve the authored line/column count by shrinking first; fall
            # back to natural extra wrapping only when even the minimum size
            # cannot keep those breaks inside the band slots.
            fits = self._fits_preferred_at
        if fits(cap, cap):
            if grow_to is not None:
                ink_result = self._measure(cap, True)
                if ink_result.fits and self._rendered_px(cap) <= cap + 1e-6:
                    return self._grow_dialogue(cap, float(grow_to), ink_result)
            return cap, self._rendered_px(cap)
        if not fits(minimum, cap):
            return minimum, 0.0
        low, high = minimum, cap
        for _ in range(20):
            if high - low <= 0.05:
                break
            mid = (low + high) * 0.5
            if fits(mid, cap):
                low = mid
            else:
                high = mid
        target = math.floor(low * 10.0 + 1e-9) / 10.0
        if target < minimum:
            target = minimum
        if not fits(target, cap):
            target = minimum
        for _ in range(10):
            nxt = round(target + 0.1, 1)
            if nxt <= cap + 1e-9 and fits(nxt, cap):
                target = nxt
            else:
                break
        if not fits(target, cap):
            return minimum, 0.0
        return target, self._rendered_px(target)

    def limit(self, cap: float, *, grow_to=None) -> None:
        if self.max_font_size is not None:
            cap = min(float(cap), self.max_font_size)
            if grow_to is not None:
                grow_to = min(float(grow_to), self.max_font_size)
        if self.fitted > cap:
            target, fitted = self._maximum_size(cap, grow_to=grow_to)
            if fitted:
                self.target, self.fitted = target, fitted


def limit_dialogue_sizes(fits) -> None:
    """Balance successful dialogue fits on one page or selection."""

    def dialogue_label(blk) -> bool:
        label = getattr(blk, "label", None)
        return label in (None, "", "text", "balloon", "qipao")

    dialogue = [
        fit for fit in fits if fit.fitted and dialogue_label(fit.blk)
    ]
    bubbles = [fit for fit in dialogue if fit.blk.bubble_layout]
    dialogue = bubbles or dialogue
    if len(dialogue) < 2:
        return
    page_size = median_high(fit.fitted for fit in dialogue)
    measured = [
        size
        for fit in bubbles
        if (size := _source_ink_size(fit.blk)) is not None
    ]
    typical = median_high(measured) if measured else None
    groups: dict[str, list[tuple[float, AutoLayoutFit]]] = {}
    for fit in dialogue:
        blk = fit.blk
        if not blk.bubble_layout or blk.bubble_group is None:
            grow_to = None
            if blk.bubble_layout and fit.fitted >= page_size + 1.0:
                source = _source_ink_size(blk)
                ratio = source / typical if source and typical else 1.0
                if ratio >= _ALIKE:
                    reference = min(
                        fit.fitted,
                        page_size * min(1.0 / _ALIKE, max(1.0, ratio)),
                    )
                    grow_to = math.sqrt(reference * fit.fitted)
            fit.limit(page_size, grow_to=grow_to)
            continue
        source = _source_ink_size(blk)
        if source is None:
            source = _valid_source_size(
                getattr(blk, "_detected_font_size", None)
            )
        groups.setdefault(blk.bubble_group, []).append(
            (source or 0.0, fit)
        )

    for members in groups.values():
        members.sort(key=lambda pair: pair[0], reverse=True)
        measured_cap = page_size
        first = 0
        while first < len(members):
            last = first + 1
            while (
                last < len(members)
                and members[last][0] >= _ALIKE * members[first][0]
            ):
                last += 1
            alike = [fit for _, fit in members[first:last]]
            has_ink_size = any(
                _source_ink_size(fit.blk) is not None for fit in alike
            )
            cap = min(
                measured_cap if has_ink_size else page_size,
                min(fit.fitted for fit in alike),
            )
            while True:
                previous = cap
                for fit in alike:
                    fit.limit(cap)
                    cap = min(cap, fit.fitted)
                if cap == previous:
                    break
            if has_ink_size:
                measured_cap = cap
            first = last
