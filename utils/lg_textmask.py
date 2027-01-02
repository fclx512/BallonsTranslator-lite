"""LGTextMask-20270101-v2 ONNX wrapper and block-level text analysis.

The model takes an RGB crop plus a coarse binary prompt mask and returns three
glyph-aware probability maps (erase / core / stroke) plus a block orientation
vector.  Higher-level helpers sample fill and outline colors, estimate outline
thickness and build the page-level cleanup mask.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

MODEL_PATH = "data/models/lg_layout_20270101_v2/text_mask.onnx"
MODEL_CONFIG_PATH = "data/models/lg_layout_20270101_v2/text_mask_config.json"

# Recommended thresholds from the model card / LinguaGacha implementation.
ERASE_THRESHOLD = 0.42
CORE_HIGH_PROB = 0.72
CORE_MAIN_PROB = 0.55
CORE_LOW_PROB = 0.35
CORE_MIN_PIXELS = 6
STROKE_HIGH_PROB = 0.72
STROKE_MAIN_PROB = 0.55
STROKE_MIN_PIXELS = 16
STROKE_MIN_CORE_RATIO = 0.08
HIGH_PROB_MIN_FACTOR = 2
HIGH_PROB_MIN_RATIO = 0.25
STROKE_MIN_LAB_DE = 24.0
TEXT_CORE_BIN = 12
TEXT_CORE_DISTANCE = 18
SNAP_BLACK_L = 24.0
SNAP_BLACK_C = 20.0
SNAP_WHITE_L = 84.0
SNAP_WHITE_C = 12.0
MAX_HOLE_AREA = 512

SEG_MAX_PIXELS = 768 * 768
SEG_MAX_EDGE = 1280
SEG_STRIDE = 32
SEG_PAD = (0.25, 36, 80)  # ratio / min / max context padding around the prompt
SEG_ENVELOPE = (0.15, 16, 36)  # reject responses far from the prompt

# Orientation gating (mirrors LinguaGacha).
DIR_MIN_PIXELS = 10
ORIENT_CONFIDENT_PROB = 0.75
DIR_SHORT_WORD_CHARS = 3
DIR_SHORT_SPAN_RATIO = 2.5
DIR_BOX_RATIO = 1.15
ANGLE_DEADZONE_DEG = 8.0
ANGLE_MAX_DEG = 50.0
ANGLE_MIN_SPAN = 32

# Source font size projection bands (mirrors LinguaGacha layout measurement).
WORD_CHAR_RE = re.compile(r"\w", re.UNICODE)
CORE_ALIGN_PROB = 0.45
SOURCE_FONT_SIZE_MIN = 4
SOURCE_FONT_SIZE_SCALE = 1.15
BAND_PROJ_RATIO = 0.08
BAND_SPLIT_RATIO = 0.25
BAND_CORE_MASS_RATIO = 0.25
BAND_MAIN_RATIO = 0.60
BAND_CAP_MAX_GAP = 2
ALIGN_MIN_HEIGHT = 4


def model_abs_path(relative: str = MODEL_PATH) -> str:
    from utils import shared

    return os.path.join(shared.PROGRAM_PATH, relative)


@dataclass
class TextMaskResult:
    window: Tuple[slice, slice]
    prompt: np.ndarray
    erase_prob: np.ndarray
    core_prob: np.ndarray
    stroke_prob: np.ndarray
    is_vertical: float
    angle: float
    erase: np.ndarray
    fill_rgb: Optional[List[int]]
    stroke_rgb: Optional[List[int]]
    stroke_width_px: Optional[float]
    glyph_px: Optional[float]


def _scale_radius(size: int, spec: Tuple[float, int, int]) -> int:
    ratio, low, high = spec
    return min(high, max(low, round(size * ratio)))


def _model_input(
    rgb: np.ndarray,
    prompt: np.ndarray,
    edge: int,
    stride: int,
    max_pixels: Optional[int] = None,
):
    height, width = prompt.shape
    scale = min(1.0, edge / max(height, width))
    if max_pixels is not None:
        scale = min(scale, math.sqrt(max_pixels / max(1, height * width)))
    sh, sw = max(1, round(height * scale)), max(1, round(width * scale))
    bottom, right = -sh % stride, -sw % stride
    if (sh, sw) == (height, width):
        resized, scaled = rgb, prompt
    else:
        resized = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
        scaled = cv2.resize(prompt, (sw, sh), interpolation=cv2.INTER_AREA)
    pad_mode = (
        cv2.BORDER_REFLECT_101
        if min(sh, sw) > 1
        else cv2.BORDER_REFLECT
    )
    padded = cv2.copyMakeBorder(
        resized, 0, bottom, 0, right, pad_mode
    )
    tensor = np.zeros((1, 4, sh + bottom, sw + right), np.float32)
    tensor[0, :3] = padded.transpose(2, 0, 1)
    tensor[0, :3] /= 255.0
    tensor[0, 3, :sh, :sw] = scaled > 0
    return tensor, (sh, sw)


def run_text_mask(
    session,
    rgb: np.ndarray,
    prompt: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
    """Run on an RGB crop and binary prompt mask; return full-crop maps + orient."""
    rgb = np.ascontiguousarray(rgb[:, :, :3])
    prompt = (np.asarray(prompt) > 0).astype(np.uint8)
    tensor, (sh, sw) = _model_input(rgb, prompt, SEG_MAX_EDGE, SEG_STRIDE, SEG_MAX_PIXELS)
    mask_out, orient_out = session.run(["mask", "orient"], {"input": tensor})
    channels = mask_out[0, :, :sh, :sw]
    if (sh, sw) != prompt.shape:
        size = prompt.shape[::-1]
        channels = [
            cv2.resize(channel, size, interpolation=cv2.INTER_LINEAR)
            for channel in channels
        ]
    is_vertical = float(orient_out[0, 0])
    sin_t, cos_t = float(orient_out[0, 1]), float(orient_out[0, 2])
    angle = math.degrees(math.atan2(sin_t, cos_t))
    erase_prob, core_prob, stroke_prob = (np.asarray(c, np.float32) for c in channels)
    return erase_prob, core_prob, stroke_prob, is_vertical, angle


def close_small_holes(mask: np.ndarray, max_area: int = MAX_HOLE_AREA) -> np.ndarray:
    """Fill enclosed holes no larger than ``max_area`` pixels in a binary mask."""
    binary = (np.asarray(mask) > 0).astype(np.uint8)
    if not np.any(binary):
        return binary * 255
    height, width = binary.shape
    _, labels, stats, _ = cv2.connectedComponentsWithStats((binary == 0).astype(np.uint8))
    x, y, bw, bh, area = stats.T
    keep = (area <= max_area) & (x > 0) & (y > 0) & (x + bw < width) & (y + bh < height)
    keep[0] = True
    return keep.astype(np.uint8)[labels] * 255


def fill_holes(mask: np.ndarray) -> np.ndarray:
    """Fill every enclosed hole, keeping the outer silhouette."""
    binary = (np.asarray(mask) > 0).astype(np.uint8) * 255
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    result = np.zeros_like(binary)
    cv2.drawContours(result, contours, -1, 255, cv2.FILLED)
    return result


def keep_major_mask(mask: np.ndarray) -> np.ndarray:
    """Keep only substantial connected components (drop detached fragments)."""
    binary = (np.asarray(mask) > 0).astype(np.uint8) * 255
    total = int(np.count_nonzero(binary))
    if total < 64:
        return np.zeros_like(binary)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
    threshold = max(64, total * 0.12)
    keep = stats[:, cv2.CC_STAT_AREA] >= threshold
    keep[0] = False
    return keep.astype(np.uint8)[labels] * 255


def keep_connected(mask: np.ndarray, seed: np.ndarray, *, connectivity: int = 8) -> np.ndarray:
    """Keep only components of ``mask`` that intersect ``seed``."""
    binary = (np.asarray(mask) > 0).astype(np.uint8)
    count, labels = cv2.connectedComponents(binary, connectivity=connectivity)
    keep = np.zeros(count, bool)
    keep[labels[np.asarray(seed) > 0]] = True
    keep[0] = False
    return keep.astype(np.uint8)[labels] * 255


def inner_distance(mask: np.ndarray) -> np.ndarray:
    """Euclidean distance to the outside border (with one-pixel zero frame)."""
    return cv2.distanceTransform(
        np.pad((np.asarray(mask) != 0).astype(np.uint8), 1),
        cv2.DIST_L2,
        cv2.DIST_MASK_PRECISE,
    )[1:-1, 1:-1]


def inset_radius(width: int, height: int) -> int:
    return max(2, min(6, round(min(width, height) * 0.008)))


def _rgb_to_lab(rgb: Sequence[int]) -> np.ndarray:
    pixel = np.asarray(rgb, np.float32).reshape(1, 1, 3) / 255.0
    return cv2.cvtColor(pixel, cv2.COLOR_RGB2LAB)[0, 0]


def _lab_distance(rgb_a: Sequence[int], rgb_b: Sequence[int]) -> float:
    return float(np.linalg.norm(_rgb_to_lab(rgb_a) - _rgb_to_lab(rgb_b)))


def _snap_text_rgb(rgb: Sequence[int]) -> List[int]:
    """Snap near-black / near-white low-chroma ink to pure black or white."""
    lightness, a_val, b_val = _rgb_to_lab(rgb)
    chroma = math.hypot(float(a_val), float(b_val))
    if float(lightness) < SNAP_BLACK_L and chroma < SNAP_BLACK_C:
        return [0, 0, 0]
    if float(lightness) > SNAP_WHITE_L and chroma < SNAP_WHITE_C:
        return [255, 255, 255]
    return [int(round(float(v))) for v in rgb[:3]]


def _dominant_color(
    pixels: np.ndarray,
    *,
    bin_size: int = TEXT_CORE_BIN,
    distance: int = TEXT_CORE_DISTANCE,
) -> Optional[List[int]]:
    if pixels.shape[0] == 0:
        return None
    pixels = np.asarray(pixels, np.uint8)
    bins = (pixels // bin_size).astype(np.int32)
    stride = 255 // bin_size + 1
    keys = bins[:, 0]
    for channel in range(1, bins.shape[1]):
        keys = keys * stride + bins[:, channel]
    counts = np.bincount(keys)
    dominant = int(np.argmax(counts))
    seed = np.median(pixels[keys == dominant], axis=0)
    nearby = pixels[np.max(np.abs(pixels.astype(np.int16) - seed.astype(np.int16)), axis=1) <= distance]
    median = np.median(nearby, axis=0)
    return [int(round(float(v))) for v in median]


def _select_layer(
    rgb: np.ndarray,
    prob: np.ndarray,
    valid: Optional[np.ndarray],
    *,
    high: float,
    main: float,
    low: Optional[float],
    min_pixels: int,
) -> Tuple[Optional[List[int]], int]:
    # Main-tier count is the area ratio basis; high-tier pixels are preferred
    # for color only when they sufficiently cover the main tier.
    main_mask = prob >= main
    if valid is not None:
        main_mask &= valid
    main_count = int(np.count_nonzero(main_mask))
    if main_count >= min_pixels:
        high_mask = prob >= high
        if valid is not None:
            high_mask &= valid
        high_count = int(np.count_nonzero(high_mask))
        selected = main_mask
        if high_count >= max(min_pixels * HIGH_PROB_MIN_FACTOR, int(main_count * HIGH_PROB_MIN_RATIO)):
            selected = high_mask
        color = _dominant_color(rgb[selected])
        return (_snap_text_rgb(color) if color is not None else None), main_count
    if low is not None:
        low_mask = prob >= low
        if valid is not None:
            low_mask &= valid
        low_count = int(np.count_nonzero(low_mask))
        if low_count >= min_pixels:
            color = _dominant_color(rgb[low_mask])
            return (_snap_text_rgb(color) if color is not None else None), low_count
    return None, 0


def sample_style(
    rgb: np.ndarray,
    core_prob: np.ndarray,
    stroke_prob: np.ndarray,
    valid: Optional[np.ndarray] = None,
    palette=None,
) -> Tuple[Optional[List[int]], Optional[List[int]], Optional[float], Optional[float]]:
    """Extract ``(fill_rgb, stroke_rgb, stroke_width_px, glyph_px)`` from maps."""
    rgb = np.asarray(rgb, np.uint8)
    core_rgb, core_count = _select_layer(
        rgb,
        core_prob,
        valid,
        high=CORE_HIGH_PROB,
        main=CORE_MAIN_PROB,
        low=CORE_LOW_PROB,
        min_pixels=CORE_MIN_PIXELS,
    )
    if core_rgb is not None and palette:
        from utils.color_extract import PALETTE_SNAP_DIST, nearest_palette_entry

        entry = nearest_palette_entry(core_rgb, palette)
        if entry is not None and entry[0] <= PALETTE_SNAP_DIST:
            from utils.color_extract import _palette_rgbs

            snapped = _palette_rgbs(palette)[entry[1]]
            core_rgb = [int(v) for v in snapped]

    not_core = core_prob < CORE_MAIN_PROB
    stroke_valid = not_core if valid is None else (valid & not_core)
    stroke_rgb, stroke_count = _select_layer(
        rgb,
        stroke_prob,
        stroke_valid,
        high=STROKE_HIGH_PROB,
        main=STROKE_MAIN_PROB,
        low=None,
        min_pixels=STROKE_MIN_PIXELS,
    )
    width_px = None
    if (
        stroke_rgb is not None
        and core_rgb is not None
        and core_count
        and stroke_count >= round(core_count * STROKE_MIN_CORE_RATIO)
        and _lab_distance(core_rgb, stroke_rgb) >= STROKE_MIN_LAB_DE
    ):
        stroke_binary = (
            (stroke_prob >= STROKE_MAIN_PROB) & (core_prob < CORE_MAIN_PROB)
        )
        if valid is not None:
            stroke_binary &= valid
        if np.any(stroke_binary):
            dist = cv2.distanceTransform(
                stroke_binary.astype(np.uint8), cv2.DIST_L2, 5
            )
            width_px = float(2.0 * np.percentile(dist[stroke_binary], 90.0))
    else:
        stroke_rgb = None

    fill_rgb = core_rgb
    # White-outline colored lettering: the model often puts the white outline
    # in ``core`` and the colored strokes at low ``stroke`` probability
    # (below the 0.55 sampling gate), which would turn the fill color white.
    # When core is bright and achromatic and no regular stroke was sampled,
    # fall back to a chromatic low-probability stroke color.
    if (
        core_rgb is not None
        and stroke_rgb is None
        and min(core_rgb) >= 200
        and core_count
    ):
        from utils.color_extract import CHROMA_LOW, color_difference_lab

        _, core_a, core_b = _rgb_to_lab(core_rgb)
        if math.hypot(float(core_a), float(core_b)) < CHROMA_LOW:
            for threshold in (0.30, 0.25, 0.20):
                low_mask = stroke_prob >= threshold
                if valid is not None:
                    low_mask &= valid
                if int(np.count_nonzero(low_mask)) < 32:
                    continue
                color = _dominant_color(rgb[low_mask])
                if color is None:
                    continue
                candidate = _snap_text_rgb(color)
                _, cand_a, cand_b = _rgb_to_lab(candidate)
                if (
                    math.hypot(float(cand_a), float(cand_b)) >= CHROMA_LOW
                    or color_difference_lab(list(core_rgb), list(candidate)) >= 24.0
                ):
                    fill_rgb = candidate
                    break

    glyph_px = _glyph_span(core_prob, valid)
    return fill_rgb, stroke_rgb, width_px, glyph_px


def _glyph_span(core_prob: np.ndarray, valid: Optional[np.ndarray] = None) -> Optional[float]:
    binary = (core_prob >= CORE_MAIN_PROB).astype(np.uint8)
    if valid is not None:
        binary &= valid.astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    if count <= 1:
        binary = (core_prob >= CORE_LOW_PROB).astype(np.uint8)
        if valid is not None:
            binary &= valid.astype(np.uint8)
        count, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
        if count <= 1:
            return None
    stats = stats[1:]
    areas = stats[:, cv2.CC_STAT_AREA]
    valid_stats = areas >= max(4, float(areas.max()) * 0.08)
    if not np.any(valid_stats):
        return None
    sizes = np.maximum(
        stats[valid_stats, cv2.CC_STAT_WIDTH],
        stats[valid_stats, cv2.CC_STAT_HEIGHT],
    )
    return float(np.percentile(sizes, 80.0))


def _active_runs(mask: np.ndarray, offset: int = 0):
    edges = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    return [
        (offset + int(s), offset + int(e))
        for s, e in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))
    ]


def _project_bands(proj: np.ndarray):
    nz = proj[proj > 0]
    if not len(nz):
        return []
    ref = float(np.percentile(nz, 75))
    initial_runs = _active_runs(proj >= max(1.0, ref * BAND_PROJ_RATIO))
    split_thresh = max(1.0, ref * BAND_SPLIT_RATIO)
    runs = []
    for s, e in initial_runs:
        if e - s > ALIGN_MIN_HEIGHT * 2:
            sub_runs = [
                span
                for span in _active_runs(proj[s:e] >= split_thresh, s)
                if span[1] - span[0] >= ALIGN_MIN_HEIGHT
            ]
            if len(sub_runs) >= 2:
                runs.extend(sub_runs)
                continue
        runs.append((s, e))
    raw = [(idx, s, e) for idx, (s, e) in enumerate(runs) if e - s >= ALIGN_MIN_HEIGHT]
    if not raw:
        return []
    masses = [float(proj[s:e].sum()) for _, s, e in raw]
    min_core_mass = max(masses) * BAND_CORE_MASS_RATIO
    ref_width = float(
        np.percentile(
            [e - s for (_, s, e), m in zip(raw, masses) if m >= min_core_mass], 75
        )
    )
    main = [(idx, s, e) for idx, s, e in raw if (e - s) >= ref_width * BAND_MAIN_RATIO]
    main_indices = {idx for idx, _, _ in main}
    attached = []
    for idx, start, end in main:
        cap_limit = (end - start) * BAND_MAIN_RATIO
        new_start, new_end = start, end
        if idx > 0 and (idx - 1) not in main_indices:
            prev_s, prev_e = runs[idx - 1]
            if (
                (prev_e - prev_s) < cap_limit
                and start - prev_e <= BAND_CAP_MAX_GAP
                and np.all(proj[prev_e:start] > 0)
            ):
                new_start = prev_s
        if idx + 1 < len(runs) and (idx + 1) not in main_indices:
            next_s, next_e = runs[idx + 1]
            if (
                (next_e - next_s) < cap_limit
                and next_s - end <= BAND_CAP_MAX_GAP
                and np.all(proj[end:next_s] > 0)
            ):
                new_end = next_e
        attached.append((new_start, new_end))
    return attached


def estimate_source_font_size(
    core_prob: np.ndarray,
    direction,
    angle: float = 0.0,
    *,
    text: str = "",
) -> Optional[int]:
    """Estimate source font size from P75 ink band height along the wrap axis."""
    if text and not WORD_CHAR_RE.search(text):
        return None
    binary = (np.asarray(core_prob) >= CORE_ALIGN_PROB).astype(np.uint8)
    if int(np.count_nonzero(binary)) < DIR_MIN_PIXELS:
        return None
    vertical = (
        direction == "vertical-rl"
        if isinstance(direction, str)
        else bool(direction)
    )
    if angle != 0.0:
        ys, xs = np.nonzero(binary)
        cx, cy = float(xs.mean()), float(ys.mean())
        rad = math.radians(angle)
        c, s = math.cos(rad), math.sin(rad)
        dx = xs.astype(np.float64) - cx
        dy = ys.astype(np.float64) - cy
        coord = (c * dx + s * dy) if vertical else (-s * dx + c * dy)
        bins = np.floor(coord - math.floor(float(coord.min()))).astype(np.int32)
        proj = np.bincount(bins).astype(np.float64)
    else:
        proj = binary.sum(axis=0 if vertical else 1).astype(np.float64)
    bands = _project_bands(proj)
    if not bands:
        return None
    ink_size = float(np.percentile([e - s for s, e in bands], 75))
    return max(SOURCE_FONT_SIZE_MIN, round(ink_size * SOURCE_FONT_SIZE_SCALE))


def analyze_region(
    session,
    rgb_page: np.ndarray,
    prompt_page: np.ndarray,
    *,
    palette=None,
) -> Dict[str, object]:
    """Analyze one prompt region on a page-level RGB image.

    Returns page-level ``erase_mask`` (uint8 0/255), colors/thickness metrics
    and orientation.  ``window`` and probability maps are crop-local.
    """
    height, width = rgb_page.shape[:2]
    prompt = (np.asarray(prompt_page) > 0).astype(np.uint8)
    x, y, w, h = cv2.boundingRect(prompt)
    if w <= 0 or h <= 0:
        return {}
    short = min(w, h)
    pad = _scale_radius(short, SEG_PAD)
    left, top = max(0, x - pad), max(0, y - pad)
    right, bottom = min(width, x + w + pad), min(height, y + h + pad)
    window = np.s_[top:bottom, left:right]
    crop = np.ascontiguousarray(rgb_page[window][:, :, :3])
    local_prompt = prompt[top:bottom, left:right]

    erase_prob, core_prob, stroke_prob, is_vertical, angle = run_text_mask(
        session, crop, local_prompt
    )
    envelope = _prompt_envelope(local_prompt, short)
    inside = envelope > 0
    erase = close_small_holes(
        (erase_prob >= ERASE_THRESHOLD).astype(np.uint8) * 255
    )
    erase &= (envelope.astype(np.uint8) * 255)
    core_prob = np.where(inside, core_prob, 0.0)
    stroke_prob = np.where(inside, stroke_prob, 0.0)

    fill_rgb, stroke_rgb, stroke_width_px, glyph_px = sample_style(
        crop, core_prob, stroke_prob, valid=inside, palette=palette
    )
    full_erase = np.zeros((height, width), np.uint8)
    full_erase[window] = erase
    return {
        "window": window,
        "prompt": local_prompt,
        "erase_prob": erase_prob,
        "core_prob": core_prob,
        "stroke_prob": stroke_prob,
        "is_vertical": is_vertical,
        "angle": angle,
        "erase": full_erase,
        "fill_rgb": fill_rgb,
        "stroke_rgb": stroke_rgb,
        "stroke_width_px": stroke_width_px,
        "glyph_px": glyph_px,
    }


def _prompt_envelope(prompt: np.ndarray, short: int) -> np.ndarray:
    radius = _scale_radius(short, SEG_ENVELOPE)
    kernel = cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1)
    )
    return cv2.dilate((np.asarray(prompt) > 0).astype(np.uint8), kernel)


def orientation_decision(
    result: Dict[str, object],
    box_wh: Tuple[float, float],
    *,
    text: str = "",
) -> Tuple[bool, bool, float]:
    """Apply the same short-text / confidence gates as LinguaGacha.

    Returns ``(vertical, confident, angle_deg)``.
    """
    core = result.get("core_prob")
    bw, bh = box_wh
    fallback_vertical = bh > bw * DIR_BOX_RATIO
    if core is None or not np.any(core >= CORE_LOW_PROB):
        return fallback_vertical, False, 0.0
    binary = (core >= CORE_MAIN_PROB).astype(np.uint8)
    if int(np.count_nonzero(binary)) < DIR_MIN_PIXELS:
        binary = (core >= CORE_LOW_PROB).astype(np.uint8)
    if int(np.count_nonzero(binary)) < DIR_MIN_PIXELS:
        return fallback_vertical, False, 0.0
    _, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    stats = stats[1:]
    if not len(stats):
        return fallback_vertical, False, 0.0
    areas = stats[:, cv2.CC_STAT_AREA]
    valid = areas >= max(4, float(areas.max()) * 0.08)
    if not np.any(valid):
        return fallback_vertical, False, 0.0
    sizes = np.maximum(
        stats[valid, cv2.CC_STAT_WIDTH], stats[valid, cv2.CC_STAT_HEIGHT]
    )
    ref_size = float(np.percentile(sizes, 80.0))
    bx, by, tw, th = cv2.boundingRect(binary)
    short_text = (
        bool(text) and len([c for c in text if c.isalnum()]) <= DIR_SHORT_WORD_CHARS
    ) or max(tw, th) < ref_size * DIR_SHORT_SPAN_RATIO
    is_vertical = float(result.get("is_vertical", 0.0))
    raw_angle = float(result.get("angle", 0.0))
    model_vertical = is_vertical >= 0.5
    if short_text:
        if bh > bw * DIR_BOX_RATIO:
            return True, False, 0.0
        if bw > bh * DIR_BOX_RATIO:
            return False, False, 0.0
        return model_vertical, False, 0.0
    confident = max(is_vertical, 1.0 - is_vertical) >= ORIENT_CONFIDENT_PROB
    if (
        max(tw, th) >= ANGLE_MIN_SPAN
        and ANGLE_DEADZONE_DEG <= abs(raw_angle) <= ANGLE_MAX_DEG
    ):
        angle = round(raw_angle, 1)
    else:
        angle = 0.0
    return model_vertical, confident, angle
