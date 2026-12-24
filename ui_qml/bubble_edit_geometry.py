"""Pure-Python geometry for direct bubble anchor / tangent editing.

Mirrors the coordinate and gesture math of legacy
``ui/text_engine/bubble_control.py`` and
``ui/text_engine/shape_control.py`` without importing Qt.  ``ui_qml``'s
controller wraps the returned frame/nodes into
``ui_qml.block_format_bubble.BubbleShape``.

All ``nodes`` passed to these helpers are either normalized (relative to the
bubble frame) or local pixel coordinates inside the block rect, matching the
legacy controller's ``shape.nodes`` and expanded ``_nodes`` respectively.
"""

from __future__ import annotations

import math
from typing import Iterable, Optional, Sequence

Rect = tuple[float, float, float, float]
Node = Sequence[float]
Point = tuple[float, float]


def rotate_point(x: float, y: float, cx: float, cy: float, angle: float) -> Point:
    """Rotate ``(x, y)`` about ``(cx, cy)`` by ``angle`` degrees."""
    radians = math.radians(angle)
    cosine = math.cos(radians)
    sine = math.sin(radians)
    dx = x - cx
    dy = y - cy
    return (
        cx + dx * cosine - dy * sine,
        cy + dx * sine + dy * cosine,
    )


def rotate_vector(dx: float, dy: float, angle: float) -> Point:
    radians = math.radians(angle)
    cosine = math.cos(radians)
    sine = math.sin(radians)
    return dx * cosine - dy * sine, dx * sine + dy * cosine


def local_to_page(rect: Rect, angle: float, x: float, y: float) -> Point:
    """Map a block-local pixel point to page coordinates (rotated block)."""
    rx, ry, rw, rh = rect
    cx = rx + rw / 2.0
    cy = ry + rh / 2.0
    return rotate_point(rx + x, ry + y, cx, cy, angle)


def page_to_local(rect: Rect, angle: float, x: float, y: float) -> Point:
    """Map a page point into block-local pixel coordinates."""
    rx, ry, rw, rh = rect
    cx = rx + rw / 2.0
    cy = ry + rh / 2.0
    ux, uy = rotate_point(x, y, cx, cy, -angle)
    return ux - rx, uy - ry


def expand_nodes(nodes: Sequence[Node], width: float, height: float) -> list[list[float]]:
    """Expand normalized nodes into local pixel nodes (legacy ``_capture``)."""
    return [
        [
            float(value) * (width if offset % 2 == 0 else height)
            for offset, value in enumerate(node)
        ]
        for node in nodes
    ]


def _cubic_1d(p0: float, p1: float, p2: float, p3: float, t: float) -> float:
    mt = 1.0 - t
    return (
        mt * mt * mt * p0
        + 3.0 * mt * mt * t * p1
        + 3.0 * mt * t * t * p2
        + t * t * t * p3
    )


def _cubic_extrema_values(p0: float, p1: float, p2: float, p3: float) -> list[float]:
    values = [p0, p3]
    a = -p0 + 3.0 * p1 - 3.0 * p2 + p3
    b = 2.0 * p0 - 4.0 * p1 + 2.0 * p2
    c = p1 - p0
    roots: list[float] = []
    if abs(a) < 1e-12:
        if abs(b) > 1e-12:
            roots.append(-c / b)
    else:
        discriminant = b * b - 4.0 * a * c
        if discriminant >= -1e-12:
            root = math.sqrt(max(0.0, discriminant))
            roots.append((-b + root) / (2.0 * a))
            roots.append((-b - root) / (2.0 * a))
    for t in roots:
        if 0.0 < t < 1.0:
            values.append(_cubic_1d(p0, p1, p2, p3, t))
    return values


def cubic_bounds(nodes: Sequence[Node]) -> tuple[float, float, float, float]:
    """Exact cubic path bounding rect, matching ``QPainterPath.boundingRect``."""
    if not nodes:
        return (0.0, 0.0, 0.0, 0.0)
    xs: list[float] = []
    ys: list[float] = []
    count = len(nodes)
    for index in range(count):
        current = nodes[index]
        following = nodes[(index + 1) % count]
        p0x, p0y = current[0], current[1]
        p1x, p1y = current[4], current[5]
        p2x, p2y = following[2], following[3]
        p3x, p3y = following[0], following[1]
        xs.extend(_cubic_extrema_values(p0x, p1x, p2x, p3x))
        ys.extend(_cubic_extrema_values(p0y, p1y, p2y, p3y))
    left, right = min(xs), max(xs)
    top, bottom = min(ys), max(ys)
    return (left, top, right - left, bottom - top)


def cubic_point(node: Node, following: Node, t: float) -> Point:
    """Evaluate the cubic segment from ``node`` to ``following`` at ``t``."""
    return (
        _cubic_1d(node[0], node[4], following[2], following[0], t),
        _cubic_1d(node[1], node[5], following[3], following[1], t),
    )


def state_from_nodes(
    nodes: Sequence[Node], rect: Rect, angle: float
) -> Optional[tuple[Rect, tuple[tuple[float, ...], ...]]]:
    """Re-fit edited local-pixel nodes into a frame + normalized shape.

    Mirrors ``BubbleShapeControl._state_from_nodes``: the new frame covers
    the cubic bounds, its center follows the rotation-compensated delta from
    the original block center, and nodes are re-normalized to that frame.
    """
    if not 3 <= len(nodes) <= 64:
        return None
    bounds = cubic_bounds(nodes)
    left, top, width, height = bounds
    if min(width, height) < 1.0:
        return None
    rx, ry, rw, rh = rect
    dx = (left + width / 2.0) - rw / 2.0
    dy = (top + height / 2.0) - rh / 2.0
    rotated_x, rotated_y = rotate_vector(dx, dy, angle)
    center_x = rx + rw / 2.0 + rotated_x
    center_y = ry + rh / 2.0 + rotated_y
    frame = (
        center_x - width / 2.0,
        center_y - height / 2.0,
        width,
        height,
    )
    if not all(math.isfinite(value) for value in frame):
        return None
    if min(frame[2:]) <= 0.0 or max(abs(value) for value in frame) > 1e7:
        return None
    normalized: list[tuple[float, ...]] = []
    for node in nodes:
        values: list[float] = []
        for offset, value in enumerate(node):
            divisor = width if offset % 2 == 0 else height
            origin = left if offset % 2 == 0 else top
            coordinate = (float(value) - origin) / divisor
            if not math.isfinite(coordinate) or abs(coordinate) > 4.0:
                return None
            values.append(coordinate)
        normalized.append(tuple(values))
    return frame, tuple(normalized)


def is_smooth(node: Node) -> bool:
    """Collinear opposing handles; mirrors legacy ``is_smooth``."""
    ax, ay = node[2] - node[0], node[3] - node[1]
    bx, by = node[4] - node[0], node[5] - node[1]
    scale = math.hypot(ax, ay) * math.hypot(bx, by)
    return (
        scale > 1e-10
        and ax * bx + ay * by < 0.0
        and abs(ax * by - ay * bx) < scale * 1e-5
    )


def split_segment(nodes: Sequence[Node], index: int, t: float) -> list[list[float]]:
    """Insert an anchor without changing the curve (de Casteljau)."""
    if len(nodes) >= 64 or not 0 <= index < len(nodes) or not 0.0 < t < 1.0:
        raise ValueError("invalid bubble segment split")
    following = (index + 1) % len(nodes)
    a = list(nodes[index])
    b = list(nodes[following])
    points = ((a[0], a[1]), (a[4], a[5]), (b[2], b[3]), (b[0], b[1]))
    first = [
        (
            points[i][0] * (1 - t) + points[i + 1][0] * t,
            points[i][1] * (1 - t) + points[i + 1][1] * t,
        )
        for i in range(3)
    ]
    second = [
        (
            first[i][0] * (1 - t) + first[i + 1][0] * t,
            first[i][1] * (1 - t) + first[i + 1][1] * t,
        )
        for i in range(2)
    ]
    anchor_x = second[0][0] * (1 - t) + second[1][0] * t
    anchor_y = second[0][1] * (1 - t) + second[1][1] * t
    result = [list(node) for node in nodes]
    result[index][4], result[index][5] = first[0]
    result[following][2], result[following][3] = first[2]
    result.insert(
        index + 1,
        [
            anchor_x,
            anchor_y,
            second[0][0],
            second[0][1],
            second[1][0],
            second[1][1],
        ],
    )
    return result


def insert_anchor_params(
    nodes: Sequence[Node], point: Point
) -> tuple[int, float, float]:
    """Return ``(segment_index, t, distance_squared)`` nearest ``point``."""
    px, py = point
    best = (math.inf, 0, 0.5)
    count = len(nodes)
    for index in range(count):
        node = nodes[index]
        following = nodes[(index + 1) % count]
        ax, ay = node[0], node[1]
        bx, by = node[4], node[5]
        cx, cy = following[2], following[3]
        dx, dy = following[0], following[1]

        def distance(t: float) -> float:
            mt = 1.0 - t
            qx = (
                ax * mt * mt * mt
                + bx * (3.0 * t * mt * mt)
                + cx * (3.0 * t * t * mt)
                + dx * t * t * t
            )
            qy = (
                ay * mt * mt * mt
                + by * (3.0 * t * mt * mt)
                + cy * (3.0 * t * t * mt)
                + dy * t * t * t
            )
            return (qx - px) ** 2 + (qy - py) ** 2

        sample = min(range(33), key=lambda n: distance(n / 32.0))
        low = max(0.0, (sample - 1) / 32.0)
        high = min(1.0, (sample + 1) / 32.0)
        for _ in range(16):
            first = (2.0 * low + high) / 3.0
            second = (low + 2.0 * high) / 3.0
            if distance(first) < distance(second):
                high = second
            else:
                low = first
        t = (low + high) / 2.0
        candidate = (distance(t), index, t)
        if candidate < best:
            best = candidate
    distance_sq, index, t = best
    return index, t, distance_sq


def drag_anchors(
    nodes: Sequence[Node],
    indices: Iterable[int],
    delta: Point,
    constrain_axis: bool,
) -> list[list[float]]:
    """Move anchors (and both handles) for ``indices`` by ``delta``."""
    dx, dy = float(delta[0]), float(delta[1])
    if constrain_axis:
        if abs(dx) >= abs(dy):
            dy = 0.0
        else:
            dx = 0.0
    result = [list(node) for node in nodes]
    for index in indices:
        for offset in (0, 2, 4):
            result[index][offset] += dx
            result[index][offset + 1] += dy
    return result


def drag_handle(
    nodes: Sequence[Node],
    index: int,
    part: int,
    delta: Point,
    *,
    shift: bool,
    pull_handles: bool,
    smooth: bool,
    alt: bool,
) -> list[list[float]]:
    """Move one tangent handle, mirroring legacy ``move_drag`` semantics."""
    result = [list(node) for node in nodes]
    effective_part = 2 if pull_handles else part
    node = result[index]
    anchor_x, anchor_y = node[0], node[1]
    if pull_handles:
        old_x, old_y = anchor_x, anchor_y
    else:
        offset = effective_part * 2
        old_x, old_y = node[offset], node[offset + 1]
    vx = old_x + delta[0] - anchor_x
    vy = old_y + delta[1] - anchor_y
    length = math.hypot(vx, vy)
    if shift:
        angle = round(math.atan2(vy, vx) / (math.pi / 4.0)) * (math.pi / 4.0)
        vx = math.cos(angle) * length
        vy = math.sin(angle) * length
    offset = effective_part * 2
    node[offset] = anchor_x + vx
    node[offset + 1] = anchor_y + vy
    if pull_handles or (smooth and not alt):
        opposite = 6 - effective_part * 2
        if pull_handles:
            other_length = length
        else:
            other_length = math.hypot(
                node[opposite] - anchor_x, node[opposite + 1] - anchor_y
            )
        ratio = other_length / length if length > 1e-9 else 0.0
        node[opposite] = anchor_x - vx * ratio
        node[opposite + 1] = anchor_y - vy * ratio
    return result


def delete_nodes(nodes: Sequence[Node], indices: Iterable[int]) -> list[list[float]]:
    selected = set(indices)
    return [list(node) for index, node in enumerate(nodes) if index not in selected]


def convert_nodes(
    nodes: Sequence[Node], indices: Iterable[int], smooth: bool
) -> list[list[float]]:
    """Convert selected nodes to smooth or corner (legacy ``convert_selected``)."""
    result = [list(node) for node in nodes]
    count = len(result)
    for index in indices:
        node = result[index]
        anchor_x, anchor_y = node[0], node[1]
        if not smooth:
            node[2:6] = [anchor_x, anchor_y, anchor_x, anchor_y]
            continue
        previous = result[(index - 1) % count]
        following = result[(index + 1) % count]
        tan_x = following[0] - previous[0]
        tan_y = following[1] - previous[1]
        length = math.hypot(tan_x, tan_y)
        if length <= 1e-9:
            continue
        for part, neighbor, sign in ((1, previous, -1.0), (2, following, 1.0)):
            offset = part * 2
            handle_length = math.hypot(
                node[offset] - anchor_x, node[offset + 1] - anchor_y
            )
            if handle_length < 1e-6:
                handle_length = (
                    math.hypot(neighbor[0] - anchor_x, neighbor[1] - anchor_y) / 3.0
                )
            node[offset] = anchor_x + tan_x * (sign * handle_length / length)
            node[offset + 1] = anchor_y + tan_y * (sign * handle_length / length)
    return result


def top_center_base(nodes: Sequence[Node]) -> Point:
    """Return the local top-center outline point used by the rotation stem."""
    left, top, width, _ = cubic_bounds(nodes)
    center_x = left + width / 2.0
    samples = 96
    min_y = math.inf
    count = len(nodes)
    for index in range(count):
        current = nodes[index]
        following = nodes[(index + 1) % count]
        previous = cubic_point(current, following, 0.0)
        for step in range(1, samples + 1):
            point = cubic_point(current, following, step / samples)
            x0, y0 = previous
            x1, y1 = point
            if abs(x1 - center_x) < 1e-9:
                min_y = min(min_y, y1)
            elif (x0 - center_x) * (x1 - center_x) <= 0.0 and abs(x1 - x0) > 1e-12:
                fraction = (center_x - x0) / (x1 - x0)
                if 0.0 <= fraction <= 1.0:
                    min_y = min(min_y, y0 + (y1 - y0) * fraction)
            previous = point
    if not math.isfinite(min_y):
        return center_x, top
    return center_x, min_y


def pointer_angle_degrees(center: Point, point: Point) -> float:
    dx = float(point[0]) - float(center[0])
    dy = float(point[1]) - float(center[1])
    return math.degrees(math.atan2(dy, dx))


def rotation_preview_angle(
    original_angle: float,
    start_pointer_angle: float,
    pointer_angle: float,
    current_angle: float,
) -> float:
    """Legacy ``rotateFromScene`` target with shortest-path unwrapping."""
    target = original_angle + (pointer_angle - start_pointer_angle)
    return current_angle + math.remainder(target - current_angle, 360.0)


__all__ = [
    "cubic_bounds",
    "cubic_point",
    "convert_nodes",
    "delete_nodes",
    "drag_anchors",
    "drag_handle",
    "expand_nodes",
    "insert_anchor_params",
    "is_smooth",
    "local_to_page",
    "page_to_local",
    "pointer_angle_degrees",
    "rotate_point",
    "rotate_vector",
    "rotation_preview_angle",
    "split_segment",
    "state_from_nodes",
    "top_center_base",
]
