"""Pure PySide6/NumPy text-transform mapping for the QML text renderer.

The ordering and formulas mirror legacy ``ui/text_engine/transforms`` but are
re-implemented without ``qtpy`` so the QML process stays on PySide6 only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPolygonF, QTransform

from utils.fontformat import (
    BendTextTransform,
    GridTextTransform,
    ProjectiveTextTransform,
    SineTextTransform,
    TextTransformStack,
    coerce_text_transform_stack,
)

MAX_BEND_SWEEP = math.radians(350.0)
BEND_RADIAL_GUARD_RATIO = 0.02


def _rect_polygon(rect: QRectF) -> QPolygonF:
    return QPolygonF(
        [rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft()]
    )


def _map_rect(rect: QRectF, matrix: QTransform) -> QRectF:
    mapped = matrix.map(_rect_polygon(rect)).boundingRect()
    return mapped


def projective_transform_matrix(
    transform: ProjectiveTextTransform, rect: QRectF
) -> QTransform:
    """Compile affine controls and planar 3D projection into one matrix."""
    transform = transform.normalized()
    if transform.is_neutral():
        return QTransform()
    if rect.width() <= 0.0 or rect.height() <= 0.0:
        raise ValueError("projective rectangle must have positive dimensions")

    shear_x = -math.tan(math.radians(transform.horizontal_slant))
    shear_y = -math.tan(math.radians(transform.vertical_slant))
    affine = np.asarray(
        (
            (transform.horizontal_scale, shear_x * transform.vertical_scale),
            (
                shear_y * transform.horizontal_scale,
                transform.vertical_scale * (1.0 + shear_x * shear_y),
            ),
        ),
        dtype=np.float64,
    )

    angle_x = math.radians(transform.rotation_x)
    angle_y = math.radians(transform.rotation_y)
    angle_z = math.radians(transform.rotation_z)
    cosine_x, sine_x = math.cos(angle_x), math.sin(angle_x)
    cosine_y, sine_y = math.cos(angle_y), math.sin(angle_y)
    cosine_z, sine_z = math.cos(angle_z), math.sin(angle_z)
    rotate_x = np.asarray(
        ((1.0, 0.0, 0.0), (0.0, cosine_x, -sine_x), (0.0, sine_x, cosine_x))
    )
    rotate_y = np.asarray(
        ((cosine_y, 0.0, sine_y), (0.0, 1.0, 0.0), (-sine_y, 0.0, cosine_y))
    )
    rotate_z = np.asarray(
        ((cosine_z, -sine_z, 0.0), (sine_z, cosine_z, 0.0), (0.0, 0.0, 1.0))
    )
    rotated_plane = (rotate_z @ rotate_y @ rotate_x)[:, :2] @ affine

    center = rect.center()
    depth_coefficients = rotated_plane[2]
    half_width, half_height = rect.width() / 2.0, rect.height() / 2.0
    maximum_depth = (
        abs(depth_coefficients[0]) * half_width
        + abs(depth_coefficients[1]) * half_height
    )
    depth_scale = (
        transform.perspective / maximum_depth if maximum_depth > 1e-12 else 0.0
    )
    denominator_x = depth_scale * depth_coefficients[0]
    denominator_y = depth_scale * depth_coefficients[1]

    output_x = rotated_plane[0] + center.x() * np.asarray(
        (denominator_x, denominator_y)
    )
    output_y = rotated_plane[1] + center.y() * np.asarray(
        (denominator_x, denominator_y)
    )
    offset_x = center.x() - output_x[0] * center.x() - output_x[1] * center.y()
    offset_y = center.y() - output_y[0] * center.x() - output_y[1] * center.y()
    denominator_offset = (
        1.0 - denominator_x * center.x() - denominator_y * center.y()
    )
    return QTransform(
        float(output_x[0]),
        float(output_y[0]),
        float(denominator_x),
        float(output_x[1]),
        float(output_y[1]),
        float(denominator_y),
        float(offset_x),
        float(offset_y),
        float(denominator_offset),
    )


class _Stage:
    def inverse_arrays(self, x: np.ndarray, y: np.ndarray):
        raise NotImplementedError

    def forward_arrays(self, x: np.ndarray, y: np.ndarray):
        raise NotImplementedError

    def visual_bounds(self, rect: QRectF) -> QRectF:
        raise NotImplementedError


class _MatrixStage(_Stage):
    def __init__(self, matrix: QTransform) -> None:
        self.matrix = QTransform(matrix)
        self.inverse, ok = self.matrix.inverted()
        if not ok:
            raise ValueError("transform matrix must be invertible")

    def inverse_arrays(self, x: np.ndarray, y: np.ndarray):
        m = self.inverse
        denominator = m.m13() * x + m.m23() * y + m.m33()
        valid = np.isfinite(denominator) & (np.abs(denominator) > 1e-12)
        safe = np.where(valid, denominator, 1.0)
        sx = (m.m11() * x + m.m21() * y + m.m31()) / safe
        sy = (m.m12() * x + m.m22() * y + m.m32()) / safe
        valid &= np.isfinite(sx) & np.isfinite(sy)
        return sx, sy, valid

    def forward_arrays(self, x: np.ndarray, y: np.ndarray):
        sx = np.asarray(x, dtype=np.float64)
        sy = np.asarray(y, dtype=np.float64)
        m = self.matrix
        denominator = m.m13() * sx + m.m23() * sy + m.m33()
        valid = np.isfinite(denominator) & (np.abs(denominator) > 1e-12)
        safe = np.where(valid, denominator, 1.0)
        vx = (m.m11() * sx + m.m21() * sy + m.m31()) / safe
        vy = (m.m12() * sx + m.m22() * sy + m.m32()) / safe
        valid &= np.isfinite(vx) & np.isfinite(vy)
        vx = np.where(valid, vx, np.nan)
        vy = np.where(valid, vy, np.nan)
        return vx, vy

    def visual_bounds(self, rect: QRectF) -> QRectF:
        return _map_rect(rect, self.matrix)


def _edge_samples(rect: QRectF, segments: int = 64):
    left, right, top, bottom = rect.left(), rect.right(), rect.top(), rect.bottom()
    xs, ys = [], []
    for i in range(segments):
        t = i / segments
        xs.extend((left + rect.width() * t, right, right - rect.width() * t, left))
        ys.extend((top, top + rect.height() * t, bottom, bottom - rect.height() * t))
    return np.asarray(xs, dtype=np.float64), np.asarray(ys, dtype=np.float64)


class _BendStage(_Stage):
    def __init__(
        self, logical_rect: QRectF, source_rect: QRectF, vertical: bool, bend: float
    ) -> None:
        self.logical_rect = QRectF(logical_rect)
        self.source_rect = QRectF(source_rect)
        self.vertical = bool(vertical)
        self.bend = float(bend)
        self.direction = 1.0 if bend >= 0.0 else -1.0
        self.center = self.logical_rect.center()
        self.translation = QPointF()
        self.cross_scale = 1.0
        self.radius = math.inf
        self.sweep = 0.0
        self.source_angle_limit = 0.0
        if self.bend == 0.0:
            return
        flow_length = (
            self.logical_rect.height() if self.vertical else self.logical_rect.width()
        )
        source_flow_length = (
            self.source_rect.height() if self.vertical else self.source_rect.width()
        )
        if flow_length <= 0.0 or source_flow_length <= 0.0:
            raise ValueError("bend rectangles must have positive dimensions")
        requested_sweep = abs(self.bend) * MAX_BEND_SWEEP
        padded_sweep_limit = MAX_BEND_SWEEP * flow_length / source_flow_length
        self.sweep = min(requested_sweep, padded_sweep_limit)
        self.radius = flow_length / self.sweep
        self.source_angle_limit = (
            self.sweep * source_flow_length / flow_length / 2.0
        )
        cross_min, cross_max = self._cross_range(self.source_rect)
        radial_extent = max(
            self.direction * cross_min, self.direction * cross_max, 0.0
        )
        if radial_extent > 0.0:
            available_radius = self.radius * (1.0 - BEND_RADIAL_GUARD_RATIO)
            self.cross_scale = min(1.0, available_radius / radial_extent)
        xs, ys = _edge_samples(self.logical_rect, 48)
        raw_x, raw_y = self._raw_forward_arrays(xs, ys)
        raw_bounds = QRectF(
            float(raw_x.min()), float(raw_y.min()),
            float(raw_x.max() - raw_x.min()), float(raw_y.max() - raw_y.min())
        )
        self.translation = self.logical_rect.center() - raw_bounds.center()

    def _cross_range(self, rect: QRectF):
        if self.vertical:
            return rect.left() - self.center.x(), rect.right() - self.center.x()
        return rect.top() - self.center.y(), rect.bottom() - self.center.y()

    def _raw_forward_arrays(self, source_x, source_y):
        source_x = np.asarray(source_x, dtype=np.float64)
        source_y = np.asarray(source_y, dtype=np.float64)
        if self.bend == 0.0:
            return source_x, source_y
        if self.vertical:
            flow = source_y - self.center.y()
            cross = source_x - self.center.x()
            flow_length = self.logical_rect.height()
        else:
            flow = source_x - self.center.x()
            cross = source_y - self.center.y()
            flow_length = self.logical_rect.width()
        angle = self.sweep * flow / flow_length
        radial = self.radius - self.direction * self.cross_scale * cross
        mapped_flow = radial * np.sin(angle)
        mapped_cross = self.direction * (self.radius - radial * np.cos(angle))
        if self.vertical:
            vx = self.center.x() + mapped_cross
            vy = self.center.y() + mapped_flow
        else:
            vx = self.center.x() + mapped_flow
            vy = self.center.y() + mapped_cross
        return vx, vy

    def forward_arrays(self, x: np.ndarray, y: np.ndarray):
        fx, fy = self._raw_forward_arrays(x, y)
        return fx + self.translation.x(), fy + self.translation.y()

    def inverse_arrays(self, x: np.ndarray, y: np.ndarray):
        visual_x = np.asarray(x, dtype=np.float64)
        visual_y = np.asarray(y, dtype=np.float64)
        if self.bend == 0.0:
            return visual_x, visual_y, np.ones_like(visual_x, dtype=bool)
        raw_x = visual_x - self.translation.x()
        raw_y = visual_y - self.translation.y()
        if self.vertical:
            mapped_flow = raw_y - self.center.y()
            mapped_cross = raw_x - self.center.x()
            flow_length = self.logical_rect.height()
        else:
            mapped_flow = raw_x - self.center.x()
            mapped_cross = raw_y - self.center.y()
            flow_length = self.logical_rect.width()
        circle_cross = mapped_cross - self.direction * self.radius
        radial = np.hypot(mapped_flow, circle_cross)
        angle = np.arctan2(mapped_flow, -self.direction * circle_cross)
        valid = (angle >= -self.source_angle_limit) & (
            angle <= self.source_angle_limit
        )
        angle = np.clip(angle, -self.source_angle_limit, self.source_angle_limit)
        flow = flow_length * angle / self.sweep
        cross = self.direction * (self.radius - radial) / self.cross_scale
        if self.vertical:
            sx = self.center.x() + cross
            sy = self.center.y() + flow
        else:
            sx = self.center.x() + flow
            sy = self.center.y() + cross
        return sx, sy, valid & np.isfinite(sx) & np.isfinite(sy)

    def visual_bounds(self, rect: QRectF) -> QRectF:
        xs, ys = _edge_samples(rect, 32)
        fx, fy = self._raw_forward_arrays(xs, ys)
        return QRectF(
            float(fx.min() + self.translation.x()),
            float(fy.min() + self.translation.y()),
            float(fx.max() - fx.min()),
            float(fy.max() - fy.min()),
        )


class _SineStage(_Stage):
    def __init__(
        self, logical_rect: QRectF, source_rect: QRectF, transform: SineTextTransform
    ) -> None:
        self.logical_rect = QRectF(logical_rect)
        self.source_rect = QRectF(source_rect)
        self.transform = transform.normalized()
        self.horizontal_amplitude = (
            self.transform.amplitude_y * self.logical_rect.width()
            if self.transform.frequency_y
            else 0.0
        )
        self.vertical_amplitude = (
            self.transform.amplitude_x * self.logical_rect.height()
            if self.transform.frequency_x
            else 0.0
        )

    def _vertical_offset(self, source_x):
        if self.transform.frequency_x == 0 or self.vertical_amplitude == 0.0:
            return np.zeros_like(source_x, dtype=np.float64)
        position = (
            source_x - self.logical_rect.left()
        ) / max(1e-9, self.logical_rect.width())
        return self.vertical_amplitude * np.sin(
            math.pi * self.transform.frequency_x * position
            + math.tau * self.transform.phase_x
        )

    def _horizontal_offset(self, source_y):
        if self.transform.frequency_y == 0 or self.horizontal_amplitude == 0.0:
            return np.zeros_like(source_y, dtype=np.float64)
        position = (
            source_y - self.logical_rect.top()
        ) / max(1e-9, self.logical_rect.height())
        return self.horizontal_amplitude * np.sin(
            math.pi * self.transform.frequency_y * position
            + math.tau * self.transform.phase_y
        )

    def inverse_arrays(self, x: np.ndarray, y: np.ndarray):
        visual_x = np.asarray(x, dtype=np.float64)
        visual_y = np.asarray(y, dtype=np.float64)
        sx = visual_x - self._horizontal_offset(visual_y)
        sy = visual_y - self._vertical_offset(sx)
        return sx, sy, np.isfinite(sx) & np.isfinite(sy)

    def forward_arrays(self, x: np.ndarray, y: np.ndarray):
        source_x = np.asarray(x, dtype=np.float64)
        source_y = np.asarray(y, dtype=np.float64)
        mapped_y = source_y + self._vertical_offset(source_x)
        mapped_x = source_x + self._horizontal_offset(mapped_y)
        return mapped_x, mapped_y

    def visual_bounds(self, rect: QRectF) -> QRectF:
        return QRectF(rect).adjusted(
            -self.horizontal_amplitude,
            -self.vertical_amplitude,
            self.horizontal_amplitude,
            self.vertical_amplitude,
        )


class _GridStage(_Stage):
    INVERSE_ITERATIONS = 12
    INVERSE_TOLERANCE = 1e-4
    INVERSE_CONVERGENCE_TOLERANCE = 1e-6

    def __init__(
        self, logical_rect: QRectF, source_rect: QRectF, transform: GridTextTransform
    ) -> None:
        self.logical_rect = QRectF(logical_rect)
        self.source_rect = QRectF(source_rect)
        self.transform = transform.normalized()
        self.horizontal = self.transform.horizontal_divisions
        self.vertical = self.transform.vertical_divisions
        self.points = np.asarray(
            self.transform.control_points, dtype=np.float64
        ).reshape(self.vertical + 1, self.horizontal + 1, 2)
        self.catmull = self.transform.interpolation == "catmull_rom"
        if self.catmull:
            rows, cols, _ = self.points.shape
            padded = np.empty((rows + 2, cols + 2, 2), dtype=np.float64)
            padded[1:-1, 1:-1] = self.points
            padded[1:-1, 0] = 2.0 * self.points[:, 0] - self.points[:, 1]
            padded[1:-1, -1] = 2.0 * self.points[:, -1] - self.points[:, -2]
            padded[0] = 2.0 * padded[1] - padded[2]
            padded[-1] = 2.0 * padded[-2] - padded[-3]
            self._padded = padded

    def _source_to_normalized(self, x, y):
        return (
            (x - self.logical_rect.left()) / max(1e-9, self.logical_rect.width()),
            (y - self.logical_rect.top()) / max(1e-9, self.logical_rect.height()),
        )

    def _normalized_to_source(self, x, y):
        return (
            self.logical_rect.left() + x * self.logical_rect.width(),
            self.logical_rect.top() + y * self.logical_rect.height(),
        )

    def _cell_coordinates(self, x, y):
        scaled_x = x * self.horizontal
        scaled_y = y * self.vertical
        column = np.clip(np.floor(scaled_x).astype(np.int64), 0, self.horizontal - 1)
        row = np.clip(np.floor(scaled_y).astype(np.int64), 0, self.vertical - 1)
        return column, row, scaled_x - column, scaled_y - row

    @staticmethod
    def _catmull_poly(p0, p1, p2, p3, value, derivative=False):
        value = np.asarray(value)[..., None]
        linear = p2 - p0
        quadratic = 2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3
        cubic = -p0 + 3.0 * p1 - 3.0 * p2 + p3
        output = 0.5 * (
            2.0 * p1 + value * (linear + value * (quadratic + value * cubic))
        )
        if not derivative:
            return output
        slope = 0.5 * (linear + value * (2.0 * quadratic + value * 3.0 * cubic))
        return output, slope

    def _evaluate(self, x, y):
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        column, row, lx, ly = self._cell_coordinates(x, y)
        if not self.catmull:
            p00 = self.points[row, column]
            p10 = self.points[row, column + 1]
            p01 = self.points[row + 1, column]
            p11 = self.points[row + 1, column + 1]
            wx = lx[..., None]
            wy = ly[..., None]
            linear_x = p10 - p00
            linear_y = p01 - p00
            cross = p11 - p10 - p01 + p00
            out = p00 + linear_x * wx + linear_y * wy + cross * wx * wy
            dx = (linear_x + cross * wy) * self.horizontal
            dy = (linear_y + cross * wx) * self.vertical
            return out, dx, dy
        rows = []
        row_derivs = []
        points = self._padded
        for yi in range(4):
            ps = tuple(points[row + yi, column + xi] for xi in range(4))
            out, deriv = self._catmull_poly(*ps, lx, derivative=True)
            rows.append(out)
            row_derivs.append(deriv)
        out, d_y = self._catmull_poly(*rows, ly, derivative=True)
        d_x = self._catmull_poly(*row_derivs, ly)
        return out, d_x * self.horizontal, d_y * self.vertical

    def inverse_arrays(self, x: np.ndarray, y: np.ndarray):
        nx, ny = self._source_to_normalized(
            np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
        )
        sx = nx.copy()
        sy = ny.copy()
        finite = np.isfinite(sx) & np.isfinite(sy)
        tol2 = self.INVERSE_TOLERANCE ** 2
        conv2 = self.INVERSE_CONVERGENCE_TOLERANCE ** 2
        residual2 = None
        for _ in range(self.INVERSE_ITERATIONS):
            out, dx, dy = self._evaluate(sx, sy)
            rx = out[..., 0] - nx
            ry = out[..., 1] - ny
            residual2 = rx * rx + ry * ry
            det = dx[..., 0] * dy[..., 1] - dx[..., 1] * dy[..., 0]
            stable = np.isfinite(det) & (np.abs(det) > 1e-10)
            finite &= stable
            if np.all((~finite) | (residual2 <= conv2)):
                break
            safe = np.where(stable, det, 1.0)
            ddx = (rx * dy[..., 1] - ry * dy[..., 0]) / safe
            ddy = (dx[..., 0] * ry - dx[..., 1] * rx) / safe
            sx = sx - np.clip(ddx, -0.5, 0.5)
            sy = sy - np.clip(ddy, -0.5, 0.5)
        if residual2 is None:
            out, _, _ = self._evaluate(sx, sy)
            rx = out[..., 0] - nx
            ry = out[..., 1] - ny
            residual2 = rx * rx + ry * ry
        finite &= np.isfinite(residual2) & (residual2 <= tol2)
        finite &= (sx >= -0.05) & (sx <= 1.05) & (sy >= -0.05) & (sy <= 1.05)
        out_x, out_y = self._normalized_to_source(sx, sy)
        return out_x, out_y, finite

    def forward_arrays(self, x: np.ndarray, y: np.ndarray):
        nx, ny = self._source_to_normalized(
            np.asarray(x, dtype=np.float64),
            np.asarray(y, dtype=np.float64),
        )
        out, _, _ = self._evaluate(nx, ny)
        return self._normalized_to_source(out[..., 0], out[..., 1])

    def visual_bounds(self, rect: QRectF) -> QRectF:
        rect = QRectF(rect).normalized()
        if self.transform.interpolation == "bilinear":
            x_coordinates = [rect.left()]
            x_coordinates.extend(
                self.logical_rect.left()
                + self.logical_rect.width() * column / self.horizontal
                for column in range(1, self.horizontal)
                if rect.left()
                < self.logical_rect.left()
                + self.logical_rect.width() * column / self.horizontal
                < rect.right()
            )
            x_coordinates.append(rect.right())
            y_coordinates = [rect.top()]
            y_coordinates.extend(
                self.logical_rect.top()
                + self.logical_rect.height() * row / self.vertical
                for row in range(1, self.vertical)
                if rect.top()
                < self.logical_rect.top()
                + self.logical_rect.height() * row / self.vertical
                < rect.bottom()
            )
            y_coordinates.append(rect.bottom())
            points = (
                [(x, rect.top()) for x in x_coordinates[:-1]]
                + [(rect.right(), y) for y in y_coordinates[:-1]]
                + [(x, rect.bottom()) for x in reversed(x_coordinates[1:])]
                + [(rect.left(), y) for y in reversed(y_coordinates[1:])]
            )
        else:
            segments_x = max(1, self.horizontal * 8)
            segments_y = max(1, self.vertical * 8)
            points = []
            for index in range(segments_x):
                points.append((
                    rect.left() + rect.width() * index / segments_x,
                    rect.top(),
                ))
            for index in range(segments_y):
                points.append((
                    rect.right(),
                    rect.top() + rect.height() * index / segments_y,
                ))
            for index in range(segments_x):
                points.append((
                    rect.right() - rect.width() * index / segments_x,
                    rect.bottom(),
                ))
            for index in range(segments_y):
                points.append((
                    rect.left(),
                    rect.bottom() - rect.height() * index / segments_y,
                ))
        coordinates = np.asarray(points, dtype=np.float64)
        if coordinates.size:
            mx, my = self.forward_arrays(
                coordinates[:, 0], coordinates[:, 1]
            )
            bounds = QRectF(
                float(mx.min()), float(my.min()),
                float(mx.max() - mx.min()), float(my.max() - my.min())
            )
        else:
            bounds = QRectF(rect)
        minimum = self.points.min(axis=(0, 1))
        maximum = self.points.max(axis=(0, 1))
        if self.transform.interpolation == "catmull_rom":
            displacement = self.points.copy()
            displacement[:, :, 0] -= np.linspace(
                0.0, 1.0, self.horizontal + 1
            )
            displacement[:, :, 1] -= np.linspace(
                0.0, 1.0, self.vertical + 1
            )[:, None]
            minimum = displacement.min(axis=(0, 1))
            maximum = displacement.max(axis=(0, 1))
            expansion = (maximum - minimum) * 0.28125
            minimum -= expansion
            maximum += expansion
            maximum += (1.0, 1.0)
        left, top = self._normalized_to_source(*minimum)
        right, bottom = self._normalized_to_source(*maximum)
        return bounds.united(
            QRectF(QPointF(left, top), QPointF(right, bottom)).normalized()
        )


@dataclass
class BlockTransformMapper:
    stages: tuple[_Stage, ...]

    @property
    def is_identity(self) -> bool:
        return not self.stages

    def inverse_arrays(self, x: np.ndarray, y: np.ndarray):
        sx = np.asarray(x, dtype=np.float64)
        sy = np.asarray(y, dtype=np.float64)
        valid = np.ones(sx.shape, dtype=bool)
        for stage in reversed(self.stages):
            sx, sy, stage_valid = stage.inverse_arrays(sx, sy)
            valid &= stage_valid
        return sx, sy, valid

    def forward_arrays(self, x: np.ndarray, y: np.ndarray):
        vx = np.asarray(x, dtype=np.float64)
        vy = np.asarray(y, dtype=np.float64)
        for stage in self.stages:
            vx, vy = stage.forward_arrays(vx, vy)
        return vx, vy


def _raw_transform_stack(blk):
    raw_stack = getattr(blk, "text_transform", None)
    if raw_stack is None:
        font_format = getattr(blk, "font_format", None)
        if font_format is not None:
            raw_stack = getattr(font_format, "text_transform", None)
    if raw_stack is None:
        return None
    try:
        return (
            raw_stack
            if isinstance(raw_stack, TextTransformStack)
            else coerce_text_transform_stack(raw_stack)
        )
    except Exception:
        return None


def _build_stage(
    transform, logical: QRectF, source: QRectF, vertical: bool
) -> _Stage:
    if isinstance(transform, ProjectiveTextTransform):
        return _MatrixStage(projective_transform_matrix(transform, source))
    if isinstance(transform, BendTextTransform):
        return _BendStage(logical, source, vertical, transform.bend)
    if isinstance(transform, SineTextTransform):
        return _SineStage(logical, source, transform)
    if isinstance(transform, GridTextTransform):
        return _GridStage(logical, source, transform)
    raise ValueError(f"unsupported transform stage {type(transform).__name__}")


@dataclass(frozen=True)
class _StageRecord:
    index: int
    transform: object
    logical: QRectF
    source: QRectF
    stage: _Stage | None


def _compile_records(
    blk,
    rect: QRectF,
    *,
    preview_index: int = -1,
    preview_transform=None,
) -> list[_StageRecord] | None:
    stack = _raw_transform_stack(blk)
    if stack is None:
        return None
    vertical = bool(getattr(blk, "vertical", False))
    logical = QRectF(rect)
    source = QRectF(rect)
    records: list[_StageRecord] = []
    for index, original in enumerate(stack):
        transform = (
            preview_transform
            if index == preview_index and preview_transform is not None
            else original
        )
        record = _StageRecord(
            int(index), transform, QRectF(logical), QRectF(source), None
        )
        try:
            if transform.is_neutral():
                records.append(record)
                continue
            stage = _build_stage(transform, logical, source, vertical)
            next_logical = stage.visual_bounds(logical)
            next_source = stage.visual_bounds(source)
            if next_logical.isEmpty() or next_source.isEmpty():
                records.append(record)
                continue
            records.append(
                _StageRecord(
                    int(index),
                    transform,
                    record.logical,
                    record.source,
                    stage,
                )
            )
            logical = next_logical
            source = next_source
        except Exception:
            records.append(record)
            continue
    return records


def compile_block_transform(blk, rect: QRectF) -> BlockTransformMapper | None:
    """Compile ``blk.text_transform`` into a bidirectional sampler for *rect*."""
    records = _compile_records(blk, rect)
    if records is None:
        return None
    stages = tuple(record.stage for record in records if record.stage is not None)
    if not stages:
        return None
    return BlockTransformMapper(stages)


@dataclass(frozen=True)
class GridOverlay:
    """Compiled Grid editor view aligned with legacy GridControl geometry."""

    rect: QRectF
    stack_index: int
    transform: GridTextTransform
    target_logical: QRectF
    target_source: QRectF
    target_stage: _GridStage
    output_stages: tuple[_Stage, ...]
    prefix_stages: tuple[_Stage, ...]
    suffix_stages: tuple[_Stage, ...]
    compiled: BlockTransformMapper
    target_compiled: bool


def compile_grid_overlay(
    blk,
    rect: QRectF,
    stack_index: int,
    preview_points=None,
) -> GridOverlay | None:
    """Compile the selected Grid stage plus its stack outputs.

    Mirrors legacy ``geometry.grid_control_geometry`` and
    ``capture_scene_to_grid_output_mapper``: the output mapper applies the
    selected Grid stage and all following stages, while drag normalization
    uses the selected stage's logical bounds.
    """
    stack_index = int(stack_index)
    records = _compile_records(blk, rect)
    if records is None or not (0 <= stack_index < len(records)):
        return None
    record = records[stack_index]
    transform = record.transform
    if not isinstance(transform, GridTextTransform):
        return None
    if preview_points is not None:
        try:
            normalized = transform.normalized()
            expected = (
                (normalized.horizontal_divisions + 1)
                * (normalized.vertical_divisions + 1)
            )
            pairs = []
            for point in list(preview_points):
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    return None
                pairs.append((float(point[0]), float(point[1])))
            if len(pairs) != expected:
                return None
            preview_transform = GridTextTransform(
                normalized.horizontal_divisions,
                normalized.vertical_divisions,
                normalized.interpolation,
                tuple(pairs),
            ).normalized()
        except Exception:
            return None
        preview_records = _compile_records(
            blk,
            rect,
            preview_index=stack_index,
            preview_transform=preview_transform,
        )
        if preview_records is None:
            return None
        records = preview_records
        record = records[stack_index]
        transform = preview_transform
    try:
        normalized = transform.normalized()
    except Exception:
        return None
    if isinstance(record.stage, _GridStage):
        target_stage = record.stage
        target_compiled = True
    else:
        try:
            target_stage = _GridStage(
                record.logical, record.source, normalized
            )
        except Exception:
            return None
        target_compiled = False
    prefix_stages = tuple(
        item.stage
        for item in records[:stack_index]
        if item.stage is not None
    )
    suffix_stages = tuple(
        item.stage
        for item in records[stack_index + 1 :]
        if item.stage is not None
    )
    compiled_stages = tuple(
        item.stage for item in records if item.stage is not None
    )
    return GridOverlay(
        rect=QRectF(rect),
        stack_index=stack_index,
        transform=normalized,
        target_logical=QRectF(record.logical),
        target_source=QRectF(record.source),
        target_stage=target_stage,
        output_stages=(target_stage,) + suffix_stages,
        prefix_stages=prefix_stages,
        suffix_stages=suffix_stages,
        compiled=BlockTransformMapper(compiled_stages),
        target_compiled=target_compiled,
    )


def _forward_stages(stages, x: np.ndarray, y: np.ndarray):
    vx = np.asarray(x, dtype=np.float64)
    vy = np.asarray(y, dtype=np.float64)
    for stage in stages:
        vx, vy = stage.forward_arrays(vx, vy)
    return vx, vy


def _normalize_overlay_points(
    overlay: GridOverlay, vx: np.ndarray, vy: np.ndarray
):
    width = max(1e-9, float(overlay.rect.width()))
    height = max(1e-9, float(overlay.rect.height()))
    return (
        (np.asarray(vx, dtype=np.float64) - overlay.rect.left()) / width,
        (np.asarray(vy, dtype=np.float64) - overlay.rect.top()) / height,
    )


def grid_overlay_mesh(
    overlay: GridOverlay, segments: int = 16
) -> list[list[list[float]]]:
    """Mesh polylines in normalized block coordinates for *overlay*."""
    transform = overlay.transform.normalized()
    horizontal = max(1, int(transform.horizontal_divisions))
    vertical = max(1, int(transform.vertical_divisions))
    samples = max(2, int(segments))
    logical = overlay.target_logical
    lines: list[list[list[float]]] = []
    fractions = np.linspace(0.0, 1.0, samples + 1)
    for row in range(vertical + 1):
        xs = logical.left() + fractions * logical.width()
        ys = np.full_like(
            xs, logical.top() + logical.height() * row / vertical
        )
        try:
            vx, vy = _forward_stages(overlay.output_stages, xs, ys)
        except Exception:
            return []
        nx, ny = _normalize_overlay_points(overlay, vx, vy)
        lines.append(
            [[float(x), float(y)] for x, y in zip(nx, ny)]
        )
    fractions_y = np.linspace(0.0, 1.0, samples + 1)
    for column in range(horizontal + 1):
        ys = logical.top() + fractions_y * logical.height()
        xs = np.full_like(
            ys, logical.left() + logical.width() * column / horizontal
        )
        try:
            vx, vy = _forward_stages(overlay.output_stages, xs, ys)
        except Exception:
            return []
        nx, ny = _normalize_overlay_points(overlay, vx, vy)
        lines.append(
            [[float(x), float(y)] for x, y in zip(nx, ny)]
        )
    return lines


def grid_overlay_display_points(
    overlay: GridOverlay,
) -> list[list[float]]:
    """Control handles in normalized block coordinates for *overlay*."""
    transform = overlay.transform.normalized()
    horizontal = max(1, int(transform.horizontal_divisions))
    vertical = max(1, int(transform.vertical_divisions))
    logical = overlay.target_logical
    xs: list[float] = []
    ys: list[float] = []
    for row in range(vertical + 1):
        for column in range(horizontal + 1):
            xs.append(
                logical.left() + logical.width() * column / horizontal
            )
            ys.append(
                logical.top() + logical.height() * row / vertical
            )
    try:
        vx, vy = _forward_stages(overlay.output_stages, xs, ys)
    except Exception:
        return []
    nx, ny = _normalize_overlay_points(overlay, vx, vy)
    return [[float(x), float(y)] for x, y in zip(nx, ny)]


def grid_overlay_point_to_output(
    overlay: GridOverlay, x: float, y: float
) -> tuple[float, float] | None:
    """Map a block-local visual point into selected Grid output coordinates.

    Port of legacy ``capture_scene_to_grid_output_mapper``: active compiled
    Grid stages invert only the following stages; a neutral selected Grid
    inverts the full stack and replays preceding stages plus the Grid itself.
    """
    if overlay.target_compiled:
        vx = np.asarray([float(x)], dtype=np.float64)
        vy = np.asarray([float(y)], dtype=np.float64)
        for stage in reversed(overlay.suffix_stages):
            vx, vy, _valid = stage.inverse_arrays(vx, vy)
        if not (np.isfinite(vx[0]) and np.isfinite(vy[0])):
            return None
        return float(vx[0]), float(vy[0])
    sx, sy, valid = overlay.compiled.inverse_arrays(
        np.asarray([float(x)], dtype=np.float64),
        np.asarray([float(y)], dtype=np.float64),
    )
    if not bool(valid[0]):
        return None
    px, py = float(sx[0]), float(sy[0])
    for stage in overlay.prefix_stages:
        ax, ay = stage.forward_arrays(
            np.asarray([px], dtype=np.float64),
            np.asarray([py], dtype=np.float64),
        )
        px, py = float(ax[0]), float(ay[0])
    ox, oy = overlay.target_stage.forward_arrays(
        np.asarray([px], dtype=np.float64),
        np.asarray([py], dtype=np.float64),
    )
    if not (np.isfinite(ox[0]) and np.isfinite(oy[0])):
        return None
    return float(ox[0]), float(oy[0])


def grid_overlay_normalized_delta(
    overlay: GridOverlay, dx: float, dy: float
) -> tuple[float, float]:
    width = max(1e-9, float(overlay.target_logical.width()))
    height = max(1e-9, float(overlay.target_logical.height()))
    return float(dx) / width, float(dy) / height


def grid_mesh_polylines(
    transform, samples_per_cell: int = 8
) -> list[list[list[float]]]:
    """Return warped grid mesh polylines in normalized logical coordinates."""
    try:
        normalized = transform.normalized()
        grid = _GridStage(
            QRectF(0.0, 0.0, 1.0, 1.0),
            QRectF(0.0, 0.0, 1.0, 1.0),
            normalized,
        )
    except Exception:
        return []
    horizontal = max(1, int(normalized.horizontal_divisions))
    vertical = max(1, int(normalized.vertical_divisions))
    samples = max(2, int(samples_per_cell))
    lines: list[list[list[float]]] = []
    xs = np.linspace(0.0, 1.0, horizontal * samples + 1)
    for row in range(vertical + 1):
        ys = np.full_like(xs, row / vertical)
        try:
            out, _, _ = grid._evaluate(xs, ys)
        except Exception:
            return []
        lines.append([[float(point[0]), float(point[1])] for point in out])
    ys = np.linspace(0.0, 1.0, vertical * samples + 1)
    for column in range(horizontal + 1):
        xs_line = np.full_like(ys, column / horizontal)
        try:
            out, _, _ = grid._evaluate(xs_line, ys)
        except Exception:
            return []
        lines.append([[float(point[0]), float(point[1])] for point in out])
    return lines


__all__ = [
    "BlockTransformMapper",
    "GridOverlay",
    "compile_block_transform",
    "compile_grid_overlay",
    "grid_mesh_polylines",
    "grid_overlay_display_points",
    "grid_overlay_mesh",
    "grid_overlay_normalized_delta",
    "grid_overlay_point_to_output",
]
