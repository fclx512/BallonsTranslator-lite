"""PySide6-only block bubble style and cubic flow-shape helpers.

This is a port of the pure data/geometry parts of legacy ``ui/bubble.py`` and
``utils/bubble_shape.py`` for the QML process.  It deliberately avoids
``qtpy`` / ``cv2`` / ``shapely`` so the QML process keeps a single Qt binding.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from numbers import Real
from typing import Mapping, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QTransform,
)

SHAPE_RECT = "rect"
SHAPE_ELLIPSE = "ellipse"
SHAPES = (SHAPE_RECT, SHAPE_ELLIPSE)
REGION_KEY = "region"

_HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}$")
_BISECT_STEPS = 26
_MOUTH_BISECT_STEPS = 22
_RAY_SAMPLES = 64


def _as_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value, default: int) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _as_color(value, default: str) -> str:
    if isinstance(value, str) and _HEX_COLOR.match(value):
        return value
    return default


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


@dataclass
class BubbleTail:
    angle: float = 90.0
    length: float = 0.35
    width: float = 0.32

    def normalized(self) -> "BubbleTail":
        angle = _as_float(self.angle, 90.0) % 360.0
        return BubbleTail(
            angle=angle,
            length=_clamp(_as_float(self.length, 0.35), 0.0, 2.0),
            width=_clamp(_as_float(self.width, 0.32), 0.02, 1.0),
        )

    def to_payload(self) -> dict:
        tail = self.normalized()
        payload: dict = {}
        if tail.angle != 90.0:
            payload["angle"] = tail.angle
        if tail.length != 0.35:
            payload["length"] = tail.length
        if tail.width != 0.32:
            payload["width"] = tail.width
        return payload

    @classmethod
    def from_payload(cls, payload) -> "BubbleTail | None":
        if isinstance(payload, BubbleTail):
            return payload.normalized()
        if not isinstance(payload, dict):
            return None
        return cls(
            angle=_as_float(payload.get("angle"), 90.0),
            length=_as_float(payload.get("length"), 0.35),
            width=_as_float(payload.get("width"), 0.32),
        ).normalized()


@dataclass
class BubbleStyle:
    shape: str = SHAPE_RECT
    corner: float = 0.0
    fill: str = "#ffffff"
    alpha: int = 255
    border: bool = False
    border_width: float = 4.0
    border_color: str = "#000000"
    tail: BubbleTail | None = None

    def normalized(self) -> "BubbleStyle":
        shape = self.shape if self.shape in SHAPES else SHAPE_RECT
        return BubbleStyle(
            shape=shape,
            corner=max(0.0, _as_float(self.corner, 0.0)),
            fill=_as_color(self.fill, "#ffffff"),
            alpha=int(_clamp(_as_int(self.alpha, 255), 0, 255)),
            border=bool(self.border),
            border_width=max(0.0, _as_float(self.border_width, 4.0)),
            border_color=_as_color(self.border_color, "#000000"),
            tail=BubbleTail.from_payload(self.tail),
        )

    def to_payload(self) -> dict:
        style = self.normalized()
        payload: dict = {}
        if style.shape != SHAPE_RECT:
            payload["shape"] = style.shape
        if style.corner:
            payload["corner"] = style.corner
        if style.fill != "#ffffff":
            payload["fill"] = style.fill
        if style.alpha != 255:
            payload["alpha"] = style.alpha
        if style.border:
            payload["border"] = True
        if style.border_width != 4.0:
            payload["border_width"] = style.border_width
        if style.border_color != "#000000":
            payload["border_color"] = style.border_color
        if style.tail is not None:
            payload["tail"] = style.tail.to_payload()
        return payload

    @classmethod
    def from_payload(cls, payload) -> "BubbleStyle":
        if isinstance(payload, BubbleStyle):
            return payload.normalized()
        if not isinstance(payload, dict):
            return cls()
        default = cls()
        shape = payload.get("shape", default.shape)
        return cls(
            shape=shape if shape in SHAPES else default.shape,
            corner=_as_float(payload.get("corner"), default.corner),
            fill=_as_color(payload.get("fill"), default.fill),
            alpha=_as_int(payload.get("alpha"), default.alpha),
            border=bool(payload.get("border", default.border)),
            border_width=_as_float(
                payload.get("border_width"), default.border_width
            ),
            border_color=_as_color(
                payload.get("border_color"), default.border_color
            ),
            tail=BubbleTail.from_payload(payload.get("tail")),
        ).normalized()

    def fill_color(self) -> QColor:
        color = QColor(self.fill)
        color.setAlpha(int(_clamp(self.alpha, 0, 255)))
        return color

    def border_qcolor(self) -> QColor:
        return QColor(self.border_color)

    def is_default(self) -> bool:
        return not self.to_payload()


def _as_region(value) -> list | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        dx, dy, w, h = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    if any(v != v or v in (float("inf"), float("-inf")) for v in (dx, dy, w, h)):
        return None
    if w < 1.0 or h < 1.0:
        return None
    return [round(dx, 2), round(dy, 2), round(w, 2), round(h, 2)]


def bubble_region(payload) -> QRectF | None:
    if not isinstance(payload, dict):
        return None
    region = _as_region(payload.get(REGION_KEY))
    if region is None:
        return None
    return QRectF(region[0], region[1], region[2], region[3])


def normalize_bubble_payload(payload) -> dict | None:
    """Return the legacy pruned style payload + optional region.

    ``None`` means no bubble; ``{}`` means a bubble with default style.
    """
    if isinstance(payload, BubbleStyle):
        return payload.normalized().to_payload()
    if not isinstance(payload, dict):
        return None
    payload_out = BubbleStyle.from_payload(payload).to_payload()
    region = _as_region(payload.get(REGION_KEY))
    if region is not None:
        payload_out[REGION_KEY] = region
    return payload_out


def bubble_payload_from(
    style: BubbleStyle | None, region: QRectF | None = None
) -> dict | None:
    if style is None:
        return None
    payload = BubbleStyle.from_payload(style).to_payload()
    if region is not None:
        rect = QRectF(region).normalized()
        if rect.width() >= 1.0 and rect.height() >= 1.0:
            payload[REGION_KEY] = [
                round(rect.x(), 2),
                round(rect.y(), 2),
                round(rect.width(), 2),
                round(rect.height(), 2),
            ]
    return payload


# ── cubic flow shape (upstream v1.5.22) ───────────────────────────────────

@dataclass(frozen=True)
class BubbleShape:
    """Normalized anchors with independent incoming/outgoing Bezier handles."""

    frame: Tuple[float, float, float, float]
    nodes: Tuple[Tuple[float, ...], ...]

    def __post_init__(self) -> None:
        def numbers(values: object, length: int) -> tuple:
            if not isinstance(values, (list, tuple)) or len(values) != length:
                raise ValueError("invalid bubble path coordinates")
            if any(
                isinstance(v, bool)
                or not isinstance(v, Real)
                or not math.isfinite(v)
                for v in values
            ):
                raise ValueError("bubble path coordinates must be finite numbers")
            return tuple(float(v) for v in values)

        frame = numbers(self.frame, 4)
        if min(frame[2:]) <= 0 or max(abs(v) for v in frame) > 1e7:
            raise ValueError("invalid bubble frame")
        if not isinstance(self.nodes, (list, tuple)) or not 3 <= len(self.nodes) <= 64:
            raise ValueError("a bubble path needs 3 to 64 nodes")
        nodes = tuple(numbers(node, 6) for node in self.nodes)
        if any(abs(v) > 4 for node in nodes for v in node):
            raise ValueError("bubble handles exceed the normalized frame")
        object.__setattr__(self, "frame", frame)
        object.__setattr__(self, "nodes", nodes)

    def translated(self, dx: float, dy: float) -> "BubbleShape":
        x, y, w, h = self.frame
        return replace(self, frame=(x + dx, y + dy, w, h))

    def to_serializable_dict(self) -> dict:
        return {"frame": list(self.frame), "nodes": [list(node) for node in self.nodes]}

    @classmethod
    def rectangle(cls, frame: Tuple[float, float, float, float]) -> "BubbleShape":
        return cls(frame, tuple((x, y) * 3 for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))))


def load_bubble_shape(value: object) -> Optional[BubbleShape]:
    if value is None or isinstance(value, BubbleShape):
        return value
    try:
        if not isinstance(value, Mapping):
            raise ValueError("expected a bubble path object")
        return BubbleShape(value["frame"], value["nodes"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def bubble_shape_path(shape: BubbleShape, rect: QRectF | None = None) -> QPainterPath:
    """Build the cubic path; nodes scale to *rect* (default: the block rect)."""
    nodes = shape.nodes
    path = QPainterPath()
    if not nodes:
        return path
    path.moveTo(*nodes[0][:2])
    for previous, node in zip(nodes, (*nodes[1:], nodes[0])):
        path.cubicTo(*previous[4:], *node[2:4], *node[:2])
    path.closeSubpath()
    if rect is not None:
        transform = QTransform()
        transform.translate(rect.left(), rect.top())
        transform.scale(rect.width(), rect.height())
        path = transform.map(path)
    return path


# ── bubble geometry (ported from ui/bubble.py) ───────────────────────────

def body_path(
    rect: QRectF, shape: str = SHAPE_RECT, corner: float = 0.0
) -> QPainterPath:
    path = QPainterPath()
    rect = QRectF(rect).normalized()
    if rect.isEmpty():
        return path
    if shape == SHAPE_ELLIPSE:
        path.addEllipse(rect)
        return path
    radius = max(0.0, _as_float(corner, 0.0))
    radius = min(radius, min(rect.width(), rect.height()) / 2.0)
    if radius > 0.0:
        path.addRoundedRect(rect, radius, radius)
    else:
        path.addRect(rect)
    return path


def _ray_distance(
    path: QPainterPath, center: QPointF, dx: float, dy: float, max_r: float
) -> float:
    if not path.contains(QPointF(center.x() + dx * max_r, center.y() + dy * max_r)):
        lo, hi = 0.0, max_r
        for _ in range(_BISECT_STEPS):
            mid = (lo + hi) / 2.0
            if path.contains(QPointF(center.x() + dx * mid, center.y() + dy * mid)):
                lo = mid
            else:
                hi = mid
        return lo
    return max_r


def _pull_toward(point: QPointF, target: QPointF, distance: float) -> QPointF:
    dx, dy = target.x() - point.x(), target.y() - point.y()
    norm = math.hypot(dx, dy)
    if norm <= 1e-9:
        return point
    return QPointF(point.x() + dx / norm * distance, point.y() + dy / norm * distance)


def _curve_mouth(
    body: QPainterPath,
    center: QPointF,
    anchor_percent: float,
    width: float,
    inset: float,
) -> tuple[QPointF, QPointF] | None:
    total = body.length()
    if total <= 0.0:
        return None
    lo, hi = 0.0, total / 4.0

    def chord(offset: float) -> tuple[QPointF, QPointF, float]:
        a = body.pointAtPercent(((anchor_percent * total - offset) % total) / total)
        b = body.pointAtPercent(((anchor_percent * total + offset) % total) / total)
        return a, b, math.hypot(b.x() - a.x(), b.y() - a.y())

    edge_a, edge_b, edge_w = chord(hi)
    if edge_w <= width:
        left, right = edge_a, edge_b
    else:
        for _ in range(_MOUTH_BISECT_STEPS):
            mid = (lo + hi) / 2.0
            if chord(mid)[2] < width:
                lo = mid
            else:
                hi = mid
        a, b, _ = chord(lo)
        left, right = a, b
    if math.hypot(right.x() - left.x(), right.y() - left.y()) < 3.0:
        return None
    return (
        _pull_toward(left, center, inset),
        _pull_toward(right, center, inset),
    )


def _ray_hit_percent(
    body: QPainterPath, center: QPointF, dx: float, dy: float, max_r: float
) -> float | None:
    t = _ray_distance(body, center, dx, dy, max_r)
    hit = QPointF(center.x() + dx * t, center.y() + dy * t)
    total = body.length()
    if total <= 0.0:
        return None
    best_p, best_d = None, math.inf
    samples = _RAY_SAMPLES
    for i in range(samples):
        p = i / samples
        q = body.pointAtPercent(p)
        d = (q.x() - hit.x()) ** 2 + (q.y() - hit.y()) ** 2
        if d < best_d:
            best_d, best_p = d, p
    if best_p is None:
        return None
    step = 1.0 / samples
    lo, hi = best_p - step, best_p + step
    for _ in range(18):
        m1 = lo + (hi - lo) / 3.0
        m2 = hi - (hi - lo) / 3.0
        q1, q2 = body.pointAtPercent(m1 % 1.0), body.pointAtPercent(m2 % 1.0)
        d1 = (q1.x() - hit.x()) ** 2 + (q1.y() - hit.y()) ** 2
        d2 = (q2.x() - hit.x()) ** 2 + (q2.y() - hit.y()) ** 2
        if d1 < d2:
            hi = m2
        else:
            lo = m1
    return (((lo + hi) / 2.0) % 1.0)


def _clamp_tip(base: QPointF, tip: QPointF, limit: QRectF) -> QPointF:
    if limit.contains(tip):
        return tip
    lo, hi = 0.0, 1.0
    for _ in range(_BISECT_STEPS):
        mid = (lo + hi) / 2.0
        probe = QPointF(
            base.x() + (tip.x() - base.x()) * mid,
            base.y() + (tip.y() - base.y()) * mid,
        )
        if limit.contains(probe):
            lo = mid
        else:
            hi = mid
    probe = QPointF(
        base.x() + (tip.x() - base.x()) * lo,
        base.y() + (tip.y() - base.y()) * lo,
    )
    if probe == base:
        return base
    return probe


def tail_path(
    body: QPainterPath,
    rect: QRectF,
    style: BubbleStyle,
    limit_rect: QRectF | None = None,
) -> QPainterPath:
    path = QPainterPath()
    rect = QRectF(rect).normalized()
    tail = style.tail
    if body.isEmpty() or rect.isEmpty() or tail is None:
        return path
    tail = tail.normalized()
    unit = min(rect.width(), rect.height())
    length = tail.length * unit
    if length <= 0.0:
        return path
    angle = math.radians(tail.angle)
    dx, dy = math.cos(angle), math.sin(angle)
    center = rect.center()
    max_r = math.hypot(rect.width(), rect.height()) / 2.0 + 1.0
    anchor_percent = _ray_hit_percent(body, center, dx, dy, max_r)
    if anchor_percent is None:
        return path
    anchor = body.pointAtPercent(anchor_percent)
    tip = QPointF(anchor.x() + dx * length, anchor.y() + dy * length)
    if body.contains(tip):
        return path
    if limit_rect is not None:
        tip = _clamp_tip(anchor, tip, QRectF(limit_rect).normalized())
    inset = min(2.0, 0.06 * unit)
    half = max(1.0, tail.width * unit / 2.0)
    mouth = _curve_mouth(body, center, anchor_percent, half * 2.0, inset)
    if mouth is None:
        return path
    left, right = mouth
    if math.hypot(left.x() - right.x(), left.y() - right.y()) < 3.0:
        return path
    path.moveTo(left)
    path.lineTo(tip)
    path.lineTo(right)
    path.closeSubpath()
    return path


def _border_ring(
    outline: QPainterPath, rect: QRectF, style: BubbleStyle
) -> QPainterPath:
    if not style.border or style.border_width <= 0:
        return QPainterPath()
    rect = QRectF(rect).normalized()
    if outline.isEmpty() or rect.isEmpty():
        return QPainterPath()
    if style.border_width * 2.0 >= min(rect.width(), rect.height()):
        return outline
    stroker = QPainterPathStroker()
    stroker.setWidth(style.border_width * 2.0)
    stroker.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    return stroker.createStroke(outline).intersected(outline)


def bubble_paths(
    rect: QRectF,
    style: BubbleStyle,
    limit_rect: QRectF | None = None,
    body: QPainterPath | None = None,
) -> tuple[QPainterPath, QPainterPath]:
    style = style.normalized()
    body_path_value = body if body is not None else body_path(rect, style.shape, style.corner)
    if body_path_value.isEmpty():
        return QPainterPath(), QPainterPath()
    outline = body_path_value
    if style.tail is not None:
        tail = tail_path(body_path_value, rect, style, limit_rect)
        if not tail.isEmpty():
            outline = body_path_value.united(tail)
    return outline, _border_ring(outline, rect, style)


def paint_bubble(
    painter: QPainter,
    rect: QRectF,
    style: BubbleStyle,
    limit_rect: QRectF | None = None,
    body: QPainterPath | None = None,
) -> None:
    style = style.normalized()
    outline, border = bubble_paths(rect, style, limit_rect, body=body)
    if outline.isEmpty():
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    fill = style.fill_color()
    if fill.alpha() > 0:
        painter.fillPath(outline, fill)
    if not border.isEmpty():
        painter.fillPath(border, style.border_qcolor())
    painter.restore()


class BubbleBandProfile:
    """Rasterized band spans of one normalized bubble shape.

    Mirrors legacy ``ui/text_engine/bubble_layout.py::BubbleProfile`` without
    QtWidgets: the shape is rasterized once at 512² and scanned into
    conservative horizontal (and transposed vertical) intervals.
    """

    SIDE = 512

    def __init__(self, shape: "BubbleShape") -> None:
        import numpy as np

        self.shape = shape
        side = self.SIDE
        path = bubble_shape_path(shape)
        bounds = path.boundingRect().intersected(QRectF(0.0, 0.0, 1.0, 1.0))
        if bounds.isEmpty():
            bounds = QRectF(0.0, 0.0, 1.0, 1.0)
        self.bounds = bounds
        image = QImage(side, side, QImage.Format.Format_Grayscale8)
        image.fill(0)
        painter = QPainter(image)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(Qt.GlobalColor.white)
        painter.scale(side, side)
        painter.drawPath(path)
        painter.end()
        raw = np.frombuffer(
            image.constBits(), dtype=np.uint8, count=image.sizeInBytes()
        ).reshape(side, image.bytesPerLine())[:, :side]
        mask = raw != 0
        self.intervals: list[tuple] = []
        for raster in (mask, mask.T):
            counts = np.count_nonzero(raster, axis=1)
            left = raster.argmax(axis=1)
            right = side - raster[:, ::-1].argmax(axis=1)
            split = np.flatnonzero((counts > 0) & (right - left > counts))
            left = left + 1
            right = right - 1
            left[counts == 0], right[counts == 0] = side, 0
            if len(split):
                rows, edges = np.nonzero(
                    np.diff(raster[split], axis=1, prepend=False, append=False)
                )
                rows, starts, ends = rows[::2], edges[::2], edges[1::2]
                widths = ends - starts
                widest = np.zeros(len(split), np.intp)
                np.maximum.at(widest, rows, widths)
                selected = widths == widest[rows]
                left[split[rows[selected]]] = starts[selected] + 1
                right[split[rows[selected]]] = ends[selected] - 1
            self.intervals.append(
                (left.astype(np.float64) / side, right.astype(np.float64) / side)
            )

    def band(
        self, start: float, end: float, vertical: bool = False
    ) -> tuple[float, float]:
        if start < 0.0 or end > 1.0 or start >= end:
            return 0.5, 0.5
        left, right = self.intervals[int(bool(vertical))]
        count = len(left)
        first = max(0, int(math.floor(start * count)))
        last = min(count, max(first + 1, int(math.ceil(end * count))))
        if first >= last:
            return 0.5, 0.5
        return (
            float(left[first:last].max()),
            float(right[first:last].min()),
        )

    def room_around(self, ink: QRectF, rect: QRectF) -> QRectF:
        """Contour spans crossed by *ink*, excluding tails and cut corners."""
        width = max(1.0, float(rect.width()))
        height = max(1.0, float(rect.height()))
        left, right = self.band(ink.top() / height, ink.bottom() / height)
        top, bottom = self.band(
            ink.left() / width, ink.right() / width, vertical=True
        )
        return QRectF(
            left * width,
            top * height,
            (right - left) * width,
            (bottom - top) * height,
        )


__all__ = [
    "SHAPE_ELLIPSE",
    "SHAPE_RECT",
    "SHAPES",
    "REGION_KEY",
    "BubbleBandProfile",
    "BubbleTail",
    "BubbleStyle",
    "BubbleShape",
    "bubble_region",
    "normalize_bubble_payload",
    "bubble_payload_from",
    "load_bubble_shape",
    "bubble_shape_path",
    "body_path",
    "tail_path",
    "bubble_paths",
    "paint_bubble",
]
