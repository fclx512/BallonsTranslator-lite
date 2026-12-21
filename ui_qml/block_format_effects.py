"""Pure helpers to inspect/edit legacy ``TextEffectStack`` values from QML."""

from __future__ import annotations

import math
import re
from dataclasses import replace
from typing import Iterable, Mapping

from utils.raster_assets import RasterAssetRef, coerce_raster_asset_ref
from utils.text_effects import (
    TEXT_EFFECT_BLEND_MODES,
    FilterEffect,
    GlowEffect,
    GradientStop,
    HollowEffect,
    ImageEffect,
    ImageGenerationRecipe,
    LinearGradientPaint,
    ShadowEffect,
    SolidPaint,
    StrokeEffect,
    TextEffect,
    TextFillEffect,
    TexturePaint,
    UnknownEffect,
    effect_paint_fallback_color,
)

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# ── Built-in deterministic filter metadata (mirrors legacy FILTER_META) ────

FILTER_DEFINITIONS: dict[str, dict] = {
    "builtin:noise": {
        "filterId": "builtin:noise",
        "name": "Noise",
        "schemaVersion": 1,
        "order": 10,
        "expandsAlpha": False,
        "params": (
            {
                "key": "amount", "label": "Amount", "kind": "float",
                "default": 0.2, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "mode", "label": "Color", "kind": "choice",
                "default": "monochrome",
                "choices": (("Monochrome", "monochrome"), ("Color", "color")),
            },
            {
                "key": "seed", "label": "Seed", "kind": "int",
                "default": 0, "minimum": 0, "maximum": 2147483647,
                "step": 1,
            },
        ),
    },
    "builtin:grain": {
        "filterId": "builtin:grain",
        "name": "Grain",
        "schemaVersion": 1,
        "order": 20,
        "expandsAlpha": False,
        "params": (
            {
                "key": "amount", "label": "Amount", "kind": "float",
                "default": 0.25, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "size", "label": "Size", "kind": "float",
                "default": 2.0, "minimum": 0.25, "maximum": 8.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "seed", "label": "Seed", "kind": "int",
                "default": 0, "minimum": 0, "maximum": 2147483647,
                "step": 1,
            },
        ),
    },
    "builtin:gaussian_blur": {
        "filterId": "builtin:gaussian_blur",
        "name": "Gaussian Blur",
        "schemaVersion": 1,
        "order": 40,
        "expandsAlpha": True,
        "params": (
            {
                "key": "radius", "label": "Radius", "kind": "float",
                "default": 2.0, "minimum": 0.0, "maximum": 32.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
        ),
    },
    "builtin:bloom": {
        "filterId": "builtin:bloom",
        "name": "Bloom",
        "schemaVersion": 1,
        "order": 50,
        "expandsAlpha": True,
        "params": (
            {
                "key": "threshold", "label": "Threshold", "kind": "float",
                "default": 0.6, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "radius", "label": "Radius", "kind": "float",
                "default": 6.0, "minimum": 0.0, "maximum": 32.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "intensity", "label": "Intensity", "kind": "float",
                "default": 0.8, "minimum": 0.0, "maximum": 3.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
        ),
    },
    "builtin:glitch": {
        "filterId": "builtin:glitch",
        "name": "Glitch",
        "schemaVersion": 1,
        "order": 60,
        "expandsAlpha": True,
        "params": (
            {
                "key": "shift", "label": "Shift", "kind": "float",
                "default": 6.0, "minimum": 0.0, "maximum": 64.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "block_size", "label": "Block Size", "kind": "float",
                "default": 8.0, "minimum": 1.0, "maximum": 64.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "activity", "label": "Activity", "kind": "float",
                "default": 0.25, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "rgb_split", "label": "RGB Split", "kind": "float",
                "default": 2.0, "minimum": 0.0, "maximum": 32.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "seed", "label": "Seed", "kind": "int",
                "default": 0, "minimum": 0, "maximum": 2147483647,
                "step": 1,
            },
        ),
    },
}

_FILTER_ALIASES = {
    "noise": "builtin:noise",
    "grain": "builtin:grain",
    "gaussian_blur": "builtin:gaussian_blur",
    "gaussianblur": "builtin:gaussian_blur",
    "blur": "builtin:gaussian_blur",
    "bloom": "builtin:bloom",
    "glitch": "builtin:glitch",
}


def resolve_filter_id(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    lowered = text.lower()
    if lowered in _FILTER_ALIASES:
        return _FILTER_ALIASES[lowered]
    if lowered.startswith("filter:"):
        return resolve_filter_id(lowered.split(":", 1)[1])
    if lowered.startswith("builtin:"):
        return lowered
    return text


def filter_definition(filter_id: object) -> dict | None:
    return FILTER_DEFINITIONS.get(resolve_filter_id(filter_id))


def filter_definitions() -> list[dict]:
    """Return serializable metadata for QML filter selectors/editors."""
    result: list[dict] = []
    for definition in sorted(
        FILTER_DEFINITIONS.values(), key=lambda item: item["order"]
    ):
        params = []
        for spec in definition["params"]:
            entry = {
                key: value
                for key, value in spec.items()
                if key not in ("choices",)
            }
            entry["choices"] = [
                [label, value] for label, value in spec.get("choices", ())
            ]
            params.append(entry)
        result.append(
            {
                "filterId": definition["filterId"],
                "name": definition["name"],
                "schemaVersion": definition["schemaVersion"],
                "order": definition["order"],
                "expandsAlpha": definition["expandsAlpha"],
                "params": params,
            }
        )
    return result


def _normalize_filter_param(spec: Mapping, value):
    kind = spec["kind"]
    default = spec.get("default")
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if kind == "choice":
        allowed = [choice_value for _label, choice_value in spec.get("choices", ())]
        for candidate in (value, str(value or "").strip().lower()):
            if candidate in allowed:
                return candidate
        return default
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number):
        return default
    minimum = spec.get("minimum")
    maximum = spec.get("maximum")
    if minimum is not None and number < float(minimum):
        return default
    if maximum is not None and number > float(maximum):
        return default
    if kind == "int":
        if number != int(number):
            return default
        return int(number)
    return number


def normalize_filter_params(filter_id: object, params: object = None) -> dict:
    definition = filter_definition(filter_id)
    raw = dict(params) if isinstance(params, Mapping) else {}
    if definition is None:
        return raw
    normalized: dict = {}
    for spec in definition["params"]:
        value = raw.get(spec["key"], spec["default"])
        normalized[spec["key"]] = _normalize_filter_param(spec, value)
    return normalized


def filter_tile_halo(filter_id: object, params: Mapping | None, render_scale: float = 1.0) -> int:
    resolved = resolve_filter_id(filter_id)
    active = normalize_filter_params(resolved, params or {})
    scale = max(0.0, _as_float(render_scale, 1.0))
    if resolved == "builtin:gaussian_blur":
        return int(math.ceil(float(active.get("radius", 0.0)) * scale))
    if resolved == "builtin:bloom":
        if float(active.get("intensity", 0.0)) <= 0.0:
            return 0
        return int(math.ceil(float(active.get("radius", 0.0)) * scale))
    if resolved == "builtin:glitch":
        if float(active.get("activity", 0.0)) <= 0.0:
            return 0
        return int(math.ceil(float(active.get("shift", 0.0)) * scale)) + int(
            math.ceil(float(active.get("rgb_split", 0.0)) * scale)
        )
    if resolved == "builtin:grain":
        return int(math.ceil(float(active.get("size", 0.0)) * scale * 2.0))
    return 0


def filter_expands_alpha(filter_id: object) -> bool:
    definition = filter_definition(filter_id)
    return bool(definition and definition.get("expandsAlpha"))


def _coordinate_noise(height: int, width: int, origin_x: int, origin_y: int, seed: int, channel: int = 0):
    import numpy as np

    x = np.arange(origin_x, origin_x + width, dtype=np.int64).astype(np.uint64)
    y = np.arange(origin_y, origin_y + height, dtype=np.int64).astype(np.uint64)
    seed_term = np.uint64(
        ((seed & 0xFFFFFFFF) * 0x165667B19E3779F9) & 0xFFFFFFFFFFFFFFFF
    )
    channel_term = np.uint64(
        ((channel & 0xFFFFFFFF) * 0x85EBCA77C2B2AE63) & 0xFFFFFFFFFFFFFFFF
    )
    with np.errstate(over="ignore"):
        value = (
            x[np.newaxis, :] * np.uint64(0x9E3779B185EBCA87)
            + y[:, np.newaxis] * np.uint64(0xC2B2AE3D27D4EB4F)
            + seed_term
            + channel_term
        )
        value ^= value >> np.uint64(30)
        value *= np.uint64(0xBF58476D1CE4E5B9)
        value ^= value >> np.uint64(27)
        value *= np.uint64(0x94D049BB133111EB)
        value ^= value >> np.uint64(31)
    unit = (value >> np.uint64(40)).astype(np.float32) / np.float32(0xFFFFFF)
    return unit * np.float32(2.0) - np.float32(1.0)


def _gaussian_blur_2d(array, radius: int, sigma: float):
    import numpy as np

    if radius <= 0 or array.size == 0:
        return array
    try:
        import cv2

        kernel = radius * 2 + 1
        return cv2.GaussianBlur(
            array,
            (kernel, kernel),
            sigmaX=sigma,
            sigmaY=sigma,
            borderType=cv2.BORDER_CONSTANT,
        )
    except Exception:
        pass
    offsets = np.arange(-radius, radius + 1, dtype=np.float32)
    kernel = np.exp(-(offsets * offsets) / (2.0 * max(sigma, 1e-3) ** 2))
    kernel /= float(kernel.sum())
    height, width = array.shape[:2]
    padded = np.pad(array, ((radius, radius), (0, 0)) + ((0, 0),) * (array.ndim - 2))
    rows = np.zeros_like(array, dtype=np.float32)
    for index, weight in enumerate(kernel):
        rows += weight * padded[index:index + height]
    padded = np.pad(rows, ((0, 0), (radius, radius)) + ((0, 0),) * (array.ndim - 2))
    out = np.zeros_like(array, dtype=np.float32)
    for index, weight in enumerate(kernel):
        out += weight * padded[:, index:index + width]
    return out.astype(array.dtype, copy=False)


def _blurred_coordinate_noise(
    height: int, width: int, origin_x: int, origin_y: int,
    seed: int, radius: int, channel: int = 0,
):
    radius = max(0, int(radius))
    if radius == 0:
        return _coordinate_noise(height, width, origin_x, origin_y, seed, channel)
    expanded = _coordinate_noise(
        height + radius * 2,
        width + radius * 2,
        origin_x - radius,
        origin_y - radius,
        seed,
        channel,
    )
    kernel = radius * 2 + 1
    try:
        import cv2

        blurred = cv2.GaussianBlur(
            expanded,
            (kernel, kernel),
            sigmaX=max(0.5, radius / 2.0),
            sigmaY=max(0.5, radius / 2.0),
            borderType=cv2.BORDER_CONSTANT,
        )
    except Exception:
        blurred = _gaussian_blur_2d(
            expanded, radius, max(0.5, radius / 2.0)
        )
    return blurred[radius:radius + height, radius:radius + width]


def _premultiply_rgba_float32(rgba):
    premultiplied = rgba.astype("float32") / 255.0
    premultiplied[:, :, :3] *= premultiplied[:, :, 3:4]
    return premultiplied


def _unpremultiply_rgba_float32(premultiplied):
    import numpy as np

    np.clip(premultiplied, 0.0, 1.0, out=premultiplied)
    alpha = premultiplied[:, :, 3]
    np.divide(
        premultiplied[:, :, :3],
        alpha[:, :, np.newaxis],
        out=premultiplied[:, :, :3],
        where=alpha[:, :, np.newaxis] > 0.0,
    )
    premultiplied[:, :, :3][alpha == 0.0] = 0.0
    np.clip(premultiplied[:, :, :3], 0.0, 1.0, out=premultiplied[:, :, :3])
    premultiplied *= 255.0
    np.rint(premultiplied, out=premultiplied)
    rgba = np.ascontiguousarray(premultiplied.astype(np.uint8))
    rgba[:, :, :3][rgba[:, :, 3] == 0] = 0
    return rgba


def _finite_gaussian(premultiplied, radius: int):
    radius = max(0, int(radius))
    if radius == 0 or premultiplied.size == 0:
        return premultiplied
    sigma = max(0.5, radius / 2.0)
    try:
        import cv2

        diameter = radius * 2 + 1
        cv2.GaussianBlur(
            premultiplied,
            (diameter, diameter),
            sigmaX=sigma,
            sigmaY=sigma,
            borderType=cv2.BORDER_CONSTANT,
            dst=premultiplied,
        )
        return premultiplied
    except Exception:
        return _gaussian_blur_2d(premultiplied, radius, sigma)


class FilterContext:
    """Stable pixel-origin context for deterministic built-in filters."""

    def __init__(
        self,
        render_scale: float = 1.0,
        origin_x: int = 0,
        origin_y: int = 0,
        strict_export: bool = False,
    ) -> None:
        self.render_scale = float(render_scale)
        self.origin_x = int(origin_x)
        self.origin_y = int(origin_y)
        self.strict_export = bool(strict_export)


def _glitch_row_shifts(height: int, params: Mapping, context: FilterContext):
    import numpy as np

    scale = context.render_scale
    block_size = max(1, int(math.ceil(float(params["block_size"]) * scale)))
    absolute_y = context.origin_y + np.arange(height, dtype=np.int64)
    block_ids = np.floor_divide(absolute_y, block_size)
    first_block = int(block_ids[0])
    block_count = int(block_ids[-1] - first_block + 1)
    seed = int(params["seed"])
    active_noise = _coordinate_noise(
        block_count, 1, 0, first_block, seed, channel=20
    )[:, 0]
    shift_noise = _coordinate_noise(
        block_count, 1, 0, first_block, seed, channel=21
    )[:, 0]
    index = (block_ids - first_block).astype(np.intp)
    active = (active_noise[index] + 1.0) * 0.5 < float(params["activity"])
    shift_radius = int(math.ceil(float(params["shift"]) * scale))
    shifts = np.rint(shift_noise[index] * shift_radius).astype(np.int32)
    shifts[~active] = 0
    return shifts, active


def _glitch_sample_rows(source, top: int, bottom: int, offsets):
    import numpy as np

    width = source.shape[1]
    columns = np.arange(width, dtype=np.int32)[np.newaxis, :]
    indices = columns + offsets[:, np.newaxis]
    valid = (indices >= 0) & (indices < width)
    clipped = np.clip(indices, 0, max(0, width - 1))
    rows = np.arange(top, bottom, dtype=np.intp)[:, np.newaxis]
    sampled = source[rows, clipped]
    sampled[~valid] = 0
    return sampled


def _apply_noise(rgba, params: Mapping, context: FilterContext):
    import numpy as np

    amount = float(params["amount"])
    if amount <= 0.0 or rgba.size == 0:
        return rgba
    height, width = rgba.shape[:2]
    seed = int(params["seed"])
    color = params["mode"] == "color"
    strength = np.float32(amount * 64.0)
    for top in range(0, height, 256):
        rows = min(256, height - top)
        if color:
            for channel in range(3):
                noise = _coordinate_noise(
                    rows, width, context.origin_x, context.origin_y + top,
                    seed, channel,
                )
                rgba[top:top + rows, :, channel] = np.clip(
                    rgba[top:top + rows, :, channel].astype(np.float32)
                    + noise * strength,
                    0.0,
                    255.0,
                ).astype(np.uint8)
        else:
            noise = _coordinate_noise(
                rows, width, context.origin_x, context.origin_y + top, seed
            )
            rgba[top:top + rows, :, :3] = np.clip(
                rgba[top:top + rows, :, :3].astype(np.float32)
                + noise[:, :, np.newaxis] * strength,
                0.0,
                255.0,
            ).astype(np.uint8)
    return rgba


def _apply_grain(rgba, params: Mapping, context: FilterContext):
    import numpy as np

    amount = float(params["amount"])
    if amount <= 0.0 or rgba.size == 0:
        return rgba
    height, width = rgba.shape[:2]
    radius = int(math.ceil(float(params["size"]) * context.render_scale * 2.0))
    seed = int(params["seed"])
    for top in range(0, height, 256):
        rows = min(256, height - top)
        grain = _blurred_coordinate_noise(
            rows, width, context.origin_x, context.origin_y + top,
            seed, radius,
        )
        target = rgba[top:top + rows]
        target[:, :, :3] = np.clip(
            target[:, :, :3].astype(np.float32)
            + grain[:, :, np.newaxis] * np.float32(amount * 72.0),
            0.0,
            255.0,
        ).astype(np.uint8)
        alpha_factor = np.clip(
            1.0 + grain * np.float32(amount * 0.35), 0.0, 1.0
        )
        target[:, :, 3] = np.rint(
            target[:, :, 3].astype(np.float32) * alpha_factor
        ).astype(np.uint8)
    return rgba


def _apply_gaussian_blur(rgba, params: Mapping, context: FilterContext):
    radius = int(math.ceil(float(params["radius"]) * context.render_scale))
    if radius <= 0 or rgba.size == 0:
        return rgba
    return _unpremultiply_rgba_float32(
        _finite_gaussian(_premultiply_rgba_float32(rgba), radius)
    )


def _apply_bloom(rgba, params: Mapping, context: FilterContext):
    import numpy as np

    intensity = float(params["intensity"])
    threshold = float(params["threshold"])
    if intensity <= 0.0 or rgba.size == 0:
        return rgba
    source = _premultiply_rgba_float32(rgba)
    peak = np.max(rgba[:, :, :3], axis=2).astype(np.float32)
    peak /= np.float32(255.0)
    if threshold >= 1.0:
        np.greater_equal(peak, np.float32(1.0), out=peak)
    else:
        np.subtract(peak, np.float32(threshold), out=peak)
        np.divide(peak, np.float32(1.0 - threshold), out=peak)
        np.clip(peak, 0.0, 1.0, out=peak)
    bright = source.copy()
    np.multiply(bright, peak[:, :, np.newaxis], out=bright)
    halo = int(math.ceil(float(params["radius"]) * context.render_scale))
    _finite_gaussian(bright, halo)
    bright *= np.float32(intensity)
    np.clip(bright[:, :, 3], 0.0, 1.0, out=bright[:, :, 3])
    np.subtract(np.float32(1.0), source[:, :, 3], out=peak)
    np.multiply(bright[:, :, 3], peak, out=peak)
    np.add(source[:, :, 3], peak, out=source[:, :, 3])
    np.add(source[:, :, :3], bright[:, :, :3], out=source[:, :, :3])
    np.clip(source[:, :, :3], 0.0, 1.0, out=source[:, :, :3])
    np.minimum(source[:, :, :3], source[:, :, 3:4], out=source[:, :, :3])
    return _unpremultiply_rgba_float32(source)


def _apply_glitch(rgba, params: Mapping, context: FilterContext):
    import numpy as np

    activity = float(params["activity"])
    if activity <= 0.0 or rgba.size == 0:
        return rgba
    shift = int(math.ceil(float(params["shift"]) * context.render_scale))
    split = int(math.ceil(float(params["rgb_split"]) * context.render_scale))
    if shift == 0 and split == 0:
        return rgba
    height, width = rgba.shape[:2]
    row_shifts, active = _glitch_row_shifts(height, params, context)
    active_split = np.where(active, split, 0).astype(np.int32)
    output = np.zeros(rgba.shape, dtype=np.uint8)
    for top in range(0, height, 256):
        bottom = min(height, top + 256)
        center_offsets = row_shifts[top:bottom]
        split_offsets = active_split[top:bottom]
        center = _glitch_sample_rows(rgba, top, bottom, center_offsets)
        red = _glitch_sample_rows(rgba, top, bottom, center_offsets + split_offsets)
        blue = _glitch_sample_rows(rgba, top, bottom, center_offsets - split_offsets)
        alpha = np.maximum.reduce((
            center[:, :, 3], red[:, :, 3], blue[:, :, 3]
        ))
        target = output[top:bottom]
        target[:, :, 3] = alpha
        nonzero = alpha > 0
        denominator = alpha.astype(np.uint32)
        for channel, sample in ((0, red), (1, center), (2, blue)):
            numerator = (
                sample[:, :, channel].astype(np.uint32)
                * sample[:, :, 3].astype(np.uint32)
            )
            values = np.zeros(alpha.shape, dtype=np.uint32)
            values[nonzero] = (
                numerator[nonzero] + denominator[nonzero] // 2
            ) // denominator[nonzero]
            target[:, :, channel] = values.astype(np.uint8)
    return output


def apply_filter_rgba(
    rgba,
    filter_id: object,
    params: Mapping | None = None,
    context: FilterContext | None = None,
):
    """Apply one built-in deterministic filter to a straight-RGBA8 array.

    Unknown filter ids and unsupported schema parameters degrade to a no-op
    so passive project data never breaks rendering.
    """
    resolved = resolve_filter_id(filter_id)
    context = context or FilterContext()
    if resolved not in FILTER_DEFINITIONS:
        return rgba
    active = normalize_filter_params(resolved, params or {})
    work = rgba.copy()
    if resolved == "builtin:noise":
        return _apply_noise(work, active, context)
    if resolved == "builtin:grain":
        return _apply_grain(work, active, context)
    if resolved == "builtin:gaussian_blur":
        return _apply_gaussian_blur(work, active, context)
    if resolved == "builtin:bloom":
        return _apply_bloom(work, active, context)
    if resolved == "builtin:glitch":
        return _apply_glitch(work, active, context)
    return work


def rgb_to_hex(color: Iterable[int]) -> str:
    values = list(color)
    if len(values) < 3:
        return "#000000"
    r, g, b = (max(0, min(255, int(round(float(v))))) for v in values[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def parse_color(value) -> tuple[int, int, int] | None:
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            return tuple(
                max(0, min(255, int(round(float(v))))) for v in value[:3]
            )  # type: ignore[return-value]
        except (TypeError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if _HEX_RE.match(text):
            return int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)
        if text.startswith("#") and len(text) in (4, 9):
            hex_value = text[1:]
            if len(hex_value) == 3:
                hex_value = "".join(ch * 2 for ch in hex_value)
            if len(hex_value) >= 6:
                return (
                    int(hex_value[0:2], 16),
                    int(hex_value[2:4], 16),
                    int(hex_value[4:6], 16),
                )
        try:
            from PySide6.QtGui import QColor

            color = QColor(text)
            if color.isValid():
                return color.red(), color.green(), color.blue()
        except Exception:
            pass
    return None


def _as_float(value, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _stops_to_payload(stops) -> list[dict]:
    return [
        {
            "position": float(stop.position),
            "color": rgb_to_hex(stop.color),
            "opacity": float(stop.opacity),
        }
        for stop in stops
    ]


def _parse_stops(value, fallback_colors=None) -> tuple[GradientStop, ...] | None:
    if not isinstance(value, (list, tuple)) or not value:
        return None
    stops: list[GradientStop] = []
    for index, item in enumerate(value):
        if isinstance(item, dict):
            position = _as_float(item.get("position"), 0.0 if index == 0 else 1.0)
            rgb = parse_color(item.get("color", "#000000"))
            opacity = _as_float(item.get("opacity", 1.0), 1.0)
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            position = _as_float(item[0], 0.0)
            rgb = parse_color(item[1])
            opacity = _as_float(item[2], 1.0) if len(item) > 2 else 1.0
        else:
            continue
        if rgb is None:
            rgb = (0, 0, 0)
        stops.append(
            GradientStop(
                _clamp(position, 0.0, 1.0),
                rgb,
                _clamp(opacity, 0.0, 1.0),
            )
        )
    if len(stops) < 2:
        return None
    stops.sort(key=lambda stop: stop.position)
    try:
        return tuple(stops)
    except Exception:
        return None


def _paint_payload(paint) -> dict:
    if isinstance(paint, SolidPaint):
        return {
            "paintType": "solid",
            "color": rgb_to_hex(paint.color),
            "startColor": rgb_to_hex(paint.color),
            "endColor": rgb_to_hex(paint.color),
            "stops": [],
            "angle": 0.0,
            "scale": 1.0,
        }
    if isinstance(paint, LinearGradientPaint):
        stops = paint.stops
        return {
            "paintType": "linear_gradient",
            "color": rgb_to_hex(stops[0].color),
            "startColor": rgb_to_hex(stops[0].color),
            "endColor": rgb_to_hex(stops[-1].color),
            "stops": _stops_to_payload(stops),
            "angle": float(paint.angle),
            "scale": float(paint.scale),
        }
    if isinstance(paint, TexturePaint):
        asset = paint.asset
        return {
            "paintType": "texture",
            "color": "#000000",
            "startColor": "#000000",
            "endColor": "#000000",
            "stops": [],
            "angle": 0.0,
            "scale": float(paint.scale),
            "mapping": paint.mapping,
            "asset": None
            if asset is None
            else asset.to_serializable_dict(),
        }
    if isinstance(paint, str):
        return {
            "paintType": "texture",
            "color": "#000000",
            "startColor": "#000000",
            "endColor": "#000000",
            "stops": [],
            "angle": 0.0,
            "scale": 1.0,
            "mapping": paint,
            "asset": None,
        }
    return {
        "paintType": "solid",
        "color": "#000000",
        "startColor": "#000000",
        "endColor": "#000000",
        "stops": [],
        "angle": 0.0,
        "scale": 1.0,
    }


def _paint_from_payload(value) -> object | None:
    if not isinstance(value, dict):
        return None
    paint_type = value.get("paint_type", value.get("paintType", "solid"))
    if paint_type == "solid":
        rgb = parse_color(value.get("color", "#000000")) or (0, 0, 0)
        return SolidPaint(rgb)
    if paint_type == "linear_gradient":
        stops = None
        if "stops" in value:
            stops = _parse_stops(value.get("stops"))
        if stops is None:
            start = parse_color(value.get("start_color", value.get("startColor", "#000000"))) or (0, 0, 0)
            end = parse_color(value.get("end_color", value.get("endColor", "#ffffff"))) or (255, 255, 255)
            stops = (
                GradientStop(0.0, start, 1.0),
                GradientStop(1.0, end, 1.0),
            )
        return LinearGradientPaint(
            stops=stops,
            angle=_as_float(value.get("angle"), 0.0),
            scale=_clamp(_as_float(value.get("scale"), 1.0), 0.1, 4.0),
        )
    if paint_type == "texture":
        asset = None
        raw_asset = value.get("asset")
        if raw_asset:
            try:
                asset = coerce_raster_asset_ref(raw_asset)
            except Exception:
                asset = None
        mapping = str(value.get("mapping", "fill")).strip().lower()
        if mapping not in ("fill", "fit", "crop", "tile"):
            mapping = "fill"
        return TexturePaint(
            asset=asset,
            mapping=mapping,
            scale=_clamp(_as_float(value.get("scale"), 1.0), 0.1, 4.0),
        )
    return None


def _convert_paint(paint, paint_type: str):
    if paint_type == "solid":
        if isinstance(paint, SolidPaint):
            return paint
        return SolidPaint(effect_paint_fallback_color(paint))
    if paint_type == "linear_gradient":
        if isinstance(paint, LinearGradientPaint):
            return paint
        color = effect_paint_fallback_color(paint)
        return LinearGradientPaint(
            stops=(
                GradientStop(0.0, color, 1.0),
                GradientStop(1.0, color, 0.0),
            )
        )
    if paint_type == "texture":
        if isinstance(paint, TexturePaint):
            return paint
        if isinstance(paint, LinearGradientPaint):
            return TexturePaint(
                asset=None,
                mapping="fill",
                scale=paint.scale,
            )
    return None


def _with_paint_param(paint, name: str, value):
    if name in ("paint", "fill_paint"):
        parsed = _paint_from_payload(value)
        return parsed if parsed is not None else paint
    if name == "paint_type":
        key = str(value or "").strip().lower()
        if key in ("solid", "linear_gradient", "texture"):
            converted = _convert_paint(paint, key)
            return converted if converted is not None else paint
        return paint
    if name == "color":
        rgb = parse_color(value)
        if rgb is None:
            return paint
        if isinstance(paint, LinearGradientPaint):
            stops = list(paint.stops)
            for index in range(len(stops)):
                stops[index] = replace(stops[index], color=rgb)
            return LinearGradientPaint(
                stops=tuple(stops), angle=paint.angle, scale=paint.scale
            )
        return SolidPaint(rgb)
    if name in ("start_color", "end_color"):
        rgb = parse_color(value)
        if rgb is None:
            return paint
        if not isinstance(paint, LinearGradientPaint):
            base = effect_paint_fallback_color(paint)
            paint = LinearGradientPaint(
                stops=(
                    GradientStop(0.0, base, 1.0),
                    GradientStop(1.0, base, 1.0),
                )
            )
        stops = list(paint.stops)
        index = 0 if name == "start_color" else len(stops) - 1
        stops[index] = replace(
            stops[index], color=rgb, opacity=max(stops[index].opacity, 1.0)
        )
        return LinearGradientPaint(
            stops=tuple(stops), angle=paint.angle, scale=paint.scale
        )
    if name == "angle":
        if isinstance(paint, LinearGradientPaint):
            return LinearGradientPaint(
                stops=paint.stops,
                angle=_as_float(value, paint.angle),
                scale=paint.scale,
            )
        return paint
    if name == "scale":
        if isinstance(paint, LinearGradientPaint):
            scale = _clamp(_as_float(value, paint.scale), 0.1, 4.0)
            return LinearGradientPaint(
                stops=paint.stops, angle=paint.angle, scale=scale
            )
        if isinstance(paint, TexturePaint):
            scale = _clamp(_as_float(value, paint.scale), 0.1, 4.0)
            return TexturePaint(paint.asset, paint.mapping, scale)
        return paint
    if name == "stops":
        stops = _parse_stops(value)
        if stops is None:
            return paint
        if isinstance(paint, LinearGradientPaint):
            return LinearGradientPaint(
                stops=stops, angle=paint.angle, scale=paint.scale
            )
        return LinearGradientPaint(stops=stops)
    if name == "mapping":
        if isinstance(paint, TexturePaint):
            mapping = str(value or "fill")
            if mapping not in ("fill", "fit", "crop", "tile"):
                return paint
            return TexturePaint(paint.asset, mapping, paint.scale)
        return paint
    if name == "asset":
        if not isinstance(paint, TexturePaint):
            return paint
        asset = None
        if value is not None:
            if isinstance(value, str):
                try:
                    asset = RasterAssetRef(value)
                except Exception:
                    return paint
            else:
                try:
                    asset = coerce_raster_asset_ref(value)
                except Exception:
                    return paint
        return TexturePaint(asset, paint.mapping, paint.scale)
    if name == "pattern":
        # Explicit flat/pattern texture fallback payload: treat as asset-less
        # texture selection when the source was already a TexturePaint.
        if isinstance(paint, TexturePaint):
            return paint
        return paint
    return paint


def _normalize_param(name: str) -> str:
    text = re.sub(r"(?<!^)(?=[A-Z])", "_", str(name or "")).lower()
    aliases = {
        "shadowtype": "shadow_type",
        "glowtype": "glow_type",
        "blendmode": "blend_mode",
        "painttype": "paint_type",
        "startcolor": "start_color",
        "endcolor": "end_color",
        "filterid": "filter_id",
        "filter": "filter_id",
        "schemaversion": "schema_version",
        "overallopacity": "overall_opacity",
        "enabled_": "enabled",
    }
    return aliases.get(text, text)


def new_effect(effect_type: str, *, color=(255, 255, 255)) -> TextEffect | None:
    kind = str(effect_type or "").strip().lower()
    if kind in ("stroke", "stroke_effect"):
        return StrokeEffect(width=0.1, paint=SolidPaint(tuple(color)))
    if kind in ("shadow", "shadow_effect"):
        return ShadowEffect(
            angle=45.0, distance=0.1, blur=0.15, paint=SolidPaint((0, 0, 0))
        )
    if kind in ("glow", "glow_effect"):
        return GlowEffect(size=0.2, paint=SolidPaint(tuple(color)))
    if kind in ("text_fill", "textfill", "gradient", "gradient_fill"):
        return TextFillEffect(paint=LinearGradientPaint())
    if kind in ("texture_fill", "text_fill_texture", "texture"):
        return TextFillEffect(paint=TexturePaint())
    if kind in ("hollow", "hollow_effect"):
        return HollowEffect()
    if kind in ("image", "image_effect"):
        return ImageEffect()
    if kind in ("filter", "filter_effect"):
        return FilterEffect("builtin:noise")
    filter_id = resolve_filter_id(kind)
    if filter_id in FILTER_DEFINITIONS:
        return FilterEffect(filter_id)
    return None


def effect_to_dict(effect: TextEffect, index: int) -> dict:
    kind = effect.effect_type
    enabled = bool(getattr(effect, "enabled", True))
    opacity = float(getattr(effect, "opacity", 1.0))
    result: dict = {
        "index": int(index),
        "effectType": kind,
        "type": kind,
        "enabled": enabled,
        "opacity": opacity,
        "opacityPercent": int(round(opacity * 100)),
    }
    if isinstance(effect, StrokeEffect):
        result.update(
            {
                "width": float(effect.width),
                "position": effect.position,
                "blendMode": effect.blend_mode,
            }
        )
        result.update(_paint_payload(effect.paint))
    elif isinstance(effect, ShadowEffect):
        result.update(
            {
                "shadowType": effect.shadow_type,
                "shadow_type": effect.shadow_type,
                "angle": float(effect.angle),
                "distance": float(effect.distance),
                "blur": float(effect.blur),
                "spread": float(effect.spread),
                "blendMode": effect.blend_mode,
            }
        )
        result.update(_paint_payload(effect.paint))
    elif isinstance(effect, GlowEffect):
        result.update(
            {
                "glowType": effect.glow_type,
                "glow_type": effect.glow_type,
                "size": float(effect.size),
                "spread": float(effect.spread),
                "blendMode": effect.blend_mode,
            }
        )
        result.update(_paint_payload(effect.paint))
    elif isinstance(effect, TextFillEffect):
        result.update(
            {
                "blendMode": effect.blend_mode,
            }
        )
        result.update(_paint_payload(effect.paint))
    elif isinstance(effect, FilterEffect):
        definition = filter_definition(effect.filter_id)
        param_specs = []
        if definition is not None:
            for spec in definition["params"]:
                entry = {
                    key: value
                    for key, value in spec.items()
                    if key != "choices"
                }
                entry["choices"] = [
                    [label, value] for label, value in spec.get("choices", ())
                ]
                param_specs.append(entry)
        result.update(
            {
                "filterId": effect.filter_id,
                "filter_id": effect.filter_id,
                "filterName": (
                    definition["name"] if definition is not None else effect.filter_id
                ),
                "schemaVersion": effect.schema_version,
                "params": effect.params_dict(),
                "paramSpecs": param_specs,
                "expandsAlpha": bool(
                    definition and definition.get("expandsAlpha")
                ),
            }
        )
    elif isinstance(effect, ImageEffect):
        asset = effect.asset
        result.update(
            {
                "mode": effect.mode,
                "asset": None
                if asset is None
                else asset.to_serializable_dict(),
                "generation": effect.generation.to_serializable_dict(),
            }
        )
    elif isinstance(effect, UnknownEffect):
        result.update(
            {
                "payload": effect.to_serializable_dict(),
            }
        )
    else:
        result.update(
            {
                "mode": getattr(effect, "mode", ""),
            }
        )
    return result


def with_effect_param(effect: TextEffect, name: str, value) -> TextEffect:
    param = _normalize_param(name)
    if param in ("effect_type", "type"):
        return effect
    if param == "enabled":
        if isinstance(value, str):
            bool_value = value.strip().lower() in ("1", "true", "yes", "on")
        else:
            bool_value = bool(value)
        if isinstance(effect, UnknownEffect):
            return effect
        try:
            return replace(effect, enabled=bool_value)
        except Exception:
            return effect
    if param in ("opacity", "overall_opacity"):
        if isinstance(effect, UnknownEffect) or not hasattr(effect, "opacity"):
            return effect
        opacity = _clamp(_as_float(value, float(effect.opacity)), 0.0, 1.0)
        try:
            return replace(effect, opacity=opacity)
        except Exception:
            return effect
    if param == "blend_mode":
        mode = str(value or "normal").strip().lower()
        if mode not in TEXT_EFFECT_BLEND_MODES or not hasattr(effect, "blend_mode"):
            return effect
        return replace(effect, blend_mode=mode)
    if isinstance(effect, StrokeEffect):
        if param == "width":
            width = max(0.0, _as_float(value, effect.width))
            return replace(effect, width=width)
        if param == "position":
            position = str(value or "").strip().lower()
            if position in ("inside", "center", "outside"):
                return replace(effect, position=position)
            return effect
        if param in (
            "paint", "fill_paint", "paint_type", "color", "start_color",
            "end_color", "angle", "scale", "stops",
        ):
            return replace(effect, paint=_with_paint_param(effect.paint, param, value))
        return effect
    if isinstance(effect, ShadowEffect):
        if param == "shadow_type":
            shadow_type = str(value or "").strip().lower()
            if shadow_type in ("drop", "inner", "long"):
                return replace(effect, shadow_type=shadow_type)
            return effect
        if param == "angle":
            return replace(effect, angle=_as_float(value, effect.angle) % 360.0)
        if param == "distance":
            return replace(effect, distance=_clamp(_as_float(value, effect.distance), 0.0, 10.0))
        if param == "blur":
            return replace(effect, blur=_clamp(_as_float(value, effect.blur), 0.0, 10.0))
        if param == "spread":
            return replace(effect, spread=_clamp(_as_float(value, effect.spread), 0.0, 10.0))
        if param in (
            "paint", "fill_paint", "paint_type", "color", "start_color",
            "end_color", "angle_paint", "scale", "stops",
        ):
            return replace(effect, paint=_with_paint_param(effect.paint, param, value))
        if param in ("paint", "paint_type", "color", "start_color", "end_color", "scale", "stops"):
            return replace(effect, paint=_with_paint_param(effect.paint, param, value))
        return effect
    if isinstance(effect, GlowEffect):
        if param == "glow_type":
            glow_type = str(value or "").strip().lower()
            if glow_type in ("outer", "inner"):
                return replace(effect, glow_type=glow_type)
            return effect
        if param == "size":
            return replace(effect, size=_clamp(_as_float(value, effect.size), 0.0, 10.0))
        if param == "spread":
            return replace(effect, spread=_clamp(_as_float(value, effect.spread), 0.0, 10.0))
        if param in (
            "paint", "fill_paint", "paint_type", "color", "start_color",
            "end_color", "angle", "scale", "stops",
        ):
            return replace(effect, paint=_with_paint_param(effect.paint, param, value))
        return effect
    if isinstance(effect, TextFillEffect):
        if param in (
            "paint", "fill_paint", "paint_type", "color", "start_color",
            "end_color", "angle", "scale", "stops", "mapping", "asset",
        ):
            new_paint = _with_paint_param(effect.paint, param, value)
            if isinstance(new_paint, TexturePaint):
                return replace(effect, paint=new_paint)
            if isinstance(new_paint, LinearGradientPaint):
                return replace(effect, paint=new_paint)
            return effect
        return effect
    if isinstance(effect, ImageEffect):
        if param == "mode":
            mode = str(value or "foreground").strip().lower()
            if mode not in ("foreground", "background"):
                return effect
            return replace(effect, mode=mode)
        if param == "asset":
            if value is None:
                return replace(effect, asset=None)
            try:
                asset = (
                    RasterAssetRef(value)
                    if isinstance(value, str)
                    else coerce_raster_asset_ref(value)
                )
            except Exception:
                return effect
            return replace(effect, asset=asset)
        if param == "generation" and isinstance(value, Mapping):
            try:
                return replace(
                    effect, generation=ImageGenerationRecipe(**dict(value))
                )
            except Exception:
                return effect
        return effect
    if isinstance(effect, FilterEffect):
        if param in ("filter_id", "filter"):
            raw_id = str(value or "").strip()
            if raw_id and not any(ch.isspace() for ch in raw_id):
                filter_id = resolve_filter_id(raw_id)
                if not filter_id:
                    return effect
                if filter_id == effect.filter_id:
                    return effect
                try:
                    return FilterEffect(
                        filter_id,
                        effect.schema_version,
                        effect.enabled,
                        (),
                    )
                except Exception:
                    return effect
            return effect
        if param == "schema_version":
            version = int(_as_float(value, effect.schema_version))
            if version > 0:
                try:
                    return FilterEffect(
                        effect.filter_id, version, effect.enabled, effect.params
                    )
                except Exception:
                    return effect
            return effect
        if param == "params" and isinstance(value, Mapping):
            try:
                normalized = normalize_filter_params(effect.filter_id, value)
                return FilterEffect(
                    effect.filter_id,
                    effect.schema_version,
                    effect.enabled,
                    normalized,
                )
            except Exception:
                return effect
        definition = filter_definition(effect.filter_id)
        if definition is not None:
            spec = next(
                (item for item in definition["params"] if item["key"] == param),
                None,
            )
            if spec is not None:
                params = dict(effect.params_dict())
                params[param] = _normalize_filter_param(spec, value)
                try:
                    updated = FilterEffect(
                        effect.filter_id,
                        effect.schema_version,
                        effect.enabled,
                        params,
                    )
                except Exception:
                    return effect
                return updated if updated != effect else effect
        return effect
    return effect


def move_effect(stack, index: int, direction: int):
    effects = list(stack.effects)
    target = index + int(direction)
    if not (0 <= index < len(effects)) or not (0 <= target < len(effects)):
        return stack
    effects[index], effects[target] = effects[target], effects[index]
    return replace(stack, effects=tuple(effects))
