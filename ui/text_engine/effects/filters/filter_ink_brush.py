"""Dry-brush ink erosion with a directional noise-density gradient."""

from __future__ import annotations

from typing import Mapping

import numpy as np

from utils.ink_brush import apply as _apply_ink_brush
from utils.ink_brush import tile_halo as _tile_halo
from utils.text_effects import FilterScalar

from .registry import FilterContext

FILTER_META = {
    'filter_id': 'builtin:ink_brush',
    'name': 'Ink Brush',
    'schema_version': 2,
    'order': 70,
    'params': (
        {
            'key': 'start_density', 'label': 'Start Density', 'kind': 'float',
            'default': 0.05, 'minimum': 0.0, 'maximum': 1.0,
            'step': 1.0, 'display_factor': 100.0, 'decimals': 1,
            'suffix': '%',
        },
        {
            'key': 'end_density', 'label': 'End Density', 'kind': 'float',
            'default': 0.25, 'minimum': 0.0, 'maximum': 1.0,
            'step': 1.0, 'display_factor': 100.0, 'decimals': 1,
            'suffix': '%',
        },
        {
            'key': 'angle', 'label': 'Gradient Direction', 'kind': 'float',
            'default': 90.0, 'minimum': 0.0, 'maximum': 360.0,
            'step': 1.0, 'decimals': 0, 'suffix': '\u00b0',
        },
        {
            'key': 'size', 'label': 'Grain Size', 'kind': 'float',
            'default': 2.0, 'minimum': 0.5, 'maximum': 12.0,
            'step': 0.1, 'decimals': 1, 'suffix': ' px',
        },
        {
            'key': 'streak', 'label': 'Streak', 'kind': 'float',
            'default': 0.6, 'minimum': 0.0, 'maximum': 1.0,
            'step': 1.0, 'display_factor': 100.0, 'decimals': 1,
            'suffix': '%',
        },
        {
            'key': 'streak_angle', 'label': 'Streak Direction',
            'kind': 'float',
            'default': 0.0, 'minimum': 0.0, 'maximum': 360.0,
            'step': 1.0, 'decimals': 0, 'suffix': '\u00b0',
        },
        {
            'key': 'seed', 'label': 'Seed', 'kind': 'int',
            'default': 0, 'minimum': 0, 'maximum': 2147483647,
            'step': 1,
        },
    ),
}


def migrate_params(
    from_version: int, params: Mapping[str, FilterScalar]
) -> Mapping[str, FilterScalar]:
    """Map the removed density/variation pair onto start/end endpoints.

    The old pair described one strength at the gradient start and another at
    its end. The endpoint density is a hole fraction rather than a strength
    multiplier, so the mapping keeps the directional intent at a comparable
    visual weight instead of preserving pixels exactly.
    """
    migrated = {
        key: value for key, value in params.items()
        if key not in ('density', 'variation')
    }
    if from_version < 2:
        try:
            density = min(max(float(params.get('density', 0.5)), 0.0), 1.0)
            variation = min(max(float(params.get('variation', 0.7)), 0.0), 1.0)
        except (TypeError, ValueError):
            density, variation = 0.5, 0.7
        migrated['start_density'] = 0.6 * density * (1.0 - variation)
        migrated['end_density'] = 0.6 * density
    return migrated


def tile_halo(params: Mapping[str, FilterScalar], render_scale: float) -> int:
    """Cover the rim-distance reach used by the edge bias."""
    return _tile_halo(params, render_scale)


def apply(
    rgba: np.ndarray,
    params: Mapping[str, FilterScalar],
    context: FilterContext,
) -> np.ndarray:
    """Erode alpha with anisotropic bristle noise.

    >>> rgba = np.zeros((2, 3, 4), dtype=np.uint8)
    >>> apply(
    ...     rgba, {'start_density': 0.0, 'end_density': 0.0},
    ...     FilterContext(1.0, 0, 0),
    ... ) is rgba
    True
    """
    return _apply_ink_brush(
        rgba,
        params,
        context.render_scale,
        context.origin_x,
        context.origin_y,
        context.logical_width,
        context.logical_height,
    )
