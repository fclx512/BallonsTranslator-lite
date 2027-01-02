"""LGLayout-20270101-v2 page layout + LGTextMask text analysis (ONNX Runtime).

LGLayout is a 37.6 MB CPU-friendly detector (LibreYOLO26s-seg) that finds
``bubble`` (box + instance mask), unframed ``block`` and comic ``panel`` in
one forward pass.  Like Koharu it is macroscopic layout only: a conventional
line detector still produces the line boxes inside each region.

Each resulting block is refined with LGTextMask: its glyph-aware ``erase``
mask replaces the coarse rectangular cleanup mask, ``core`` / ``stroke``
sample the fill and outline colors (and outline width), and its orientation
head provides the writing direction when no line detector is used.

Bubble masks are resolved with the same competition / cavity-inset and
block/panel de-duplication as the reference LinguaGacha scan stage, so
composite multi-bubble detections and bubble-vs-block duplicates do not
create double blocks.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

import cv2
import numpy as np

from utils import lg_textmask
from utils.textblock import TextBlock, sort_regions

from .base import DEVICE_SELECTOR, dilate_mask, register_textdetectors
from .detector_koharu import KoharuDetector

MODEL_DIR = "data/models/lg_layout_20270101_v2"
LAYOUT_MODEL_PATH = MODEL_DIR + "/layout.onnx"
LAYOUT_CONFIG_PATH = MODEL_DIR + "/layout_config.json"
TEXT_MASK_MODEL_PATH = MODEL_DIR + "/text_mask.onnx"
TEXT_MASK_CONFIG_PATH = MODEL_DIR + "/text_mask_config.json"

CLASS_NAMES = ("bubble", "block", "panel")
THRESHOLDS = (0.35, 0.35, 0.45)
NMS_IOU = 0.70
MAX_DET = 300
_MIN_LONG = 320
_MAX_EDGE = 1024
_MAX_UPSCALE = 4.0
_LAYOUT_STRIDE = 32
_BUBBLE_PROB_FLOOR = 0.50
_MIN_BUBBLE_INNER_RADIUS = 4.0
_BLOCK_CONTAIN_RATIO = 0.85
_BLOCK_OUTER_COVER_RATIO = 0.55
_COMPOSITE_CONTAIN_RATIO = 0.70
_DUP_BOX_IOU = 0.50


@register_textdetectors("lg_layout")
class LGLayoutDetector(KoharuDetector):
    """LGLayout regions refined into line-level blocks with LGTextMask cleanup."""

    requires_packages = ["onnxruntime", "onnxocr"]
    background_download_only = True

    download_file_list = [
        {
            "url": "https://huggingface.co/PaddlePaddle/PP-OCRv6_medium_det_onnx/resolve/main/inference.onnx",
            "files": "data/models/ppocrv6_onnx/medium/det.onnx",
            "sha256_pre_calculated": "eb13b44b25bb36f89528b68720af8a61d9cf381176107f465db1757b65d086e1",
        },
        {
            "url": (
                "https://huggingface.co/neavo/LGLayout-20270101-v2/resolve/"
                "1990ef48b88b3ce8d1aa7e120637ef3bda54e5f6/"
            ),
            "concatenate_url_filename": 1,
            "files": ["onnx/model.onnx", "config.json"],
            "save_files": [LAYOUT_MODEL_PATH, LAYOUT_CONFIG_PATH],
            "sha256_pre_calculated": [
                "7e8360d052a9ceb7aa45052385833b625a84878bcba44be2691b079780e83fc2",
                "42ef15909c63416057e89a7c2c20e358247f563def0be9fb1d92cca7b532cf8d",
            ],
        },
        {
            "url": (
                "https://huggingface.co/neavo/LGTextMask-20270101-v2/resolve/"
                "b8b6d0eafe9abcb34803d2c89f21e28f3bc87c08/"
            ),
            "concatenate_url_filename": 1,
            "files": ["onnx/model.onnx", "config.json"],
            "save_files": [TEXT_MASK_MODEL_PATH, TEXT_MASK_CONFIG_PATH],
            "sha256_pre_calculated": [
                "c2ca8cd78c8e212849b36728b8cdb347466a7c55c0c842fb0b2fae56f700dab4",
                "5ec9b8ab69faf26b3ffb2958770caaddd2693aaf6443b142857766ae715f08e6",
            ],
        },
    ]
    model_package = {
        "name": "LG Layout + TextMask",
        "dir": MODEL_DIR,
        "size_hint": "67 MB",
    }

    _load_model_keys = {"model"}

    params = {
        "device": {
            **DEVICE_SELECTOR(not_supported=["xpu", "privateuseone"]),
            "display_name": "Line detector device",
        },
        "label": {
            "type": "check_group",
            "value": {"bubble": True, "block": True},
            "display_name": "Types",
            "description": (
                "bubble: speech balloons and caption boxes. block: unframed "
                "text blocks, narration and UI labels."
            ),
        },
        "font size multiplier": {
            "value": 1.0,
            "display_name": "Font size multiplier",
            "description": "Scales the fallback size and the measured line size.",
        },
        "line detector": {
            "type": "selector",
            "options": ["ysgyolo", "ppocrv6_onnx", "none"],
            "value": "ppocrv6_onnx",
            "display_name": "Line detector",
            "description": (
                "Conventional detector used on each cropped region to obtain "
                "line boxes. none emits one region-level block per proposal."
            ),
        },
        "line confidence": {
            "value": 0.3,
            "display_name": "Line confidence",
            "description": "Confidence threshold forwarded to the line detector.",
        },
        "line IoU": {
            "value": 0.5,
            "display_name": "Line IoU",
            "description": "IoU threshold forwarded to the line detector.",
        },
        "line merge text lines": {
            "type": "checkbox",
            "value": True,
            "display_name": "Line merge text lines",
            "description": "Merge adjacent line fragments inside each crop.",
        },
        "line detect size": {
            "type": "line_editor",
            "value": 1024,
            "display_name": "Line detect size",
            "description": "Input image size for the line detector.",
        },
        "bubble padding": {
            "type": "line_editor",
            "value": 8,
            "display_name": "Bubble padding",
            "description": "Pixels added around a region before cropping for lines.",
        },
        "mask dilate size": {
            "type": "line_editor",
            "value": 0,
            "display_name": "Mask expansion size",
            "description": (
                "Extra dilation for the LGTextMask erase mask. Zero keeps "
                "the glyph-tight mask; the repair model tolerates coarse masks."
            ),
        },
        "extra mask dilation": {
            "type": "int_slider",
            "value": 0,
            "minimum": 0,
            "maximum": 100,
            "display_name": "Mask dilation",
            "description": "Expand the cleaned mask by this many pixels.",
        },
        "extract colors": {
            "type": "checkbox",
            "value": True,
            "display_name": "Extract colors and stroke",
            "description": (
                "Use LGTextMask core/stroke maps to set the font color, "
                "outline presence, outline color and outline width."
            ),
        },
        "panel reading order": {
            "type": "checkbox",
            "value": True,
            "display_name": "Panel-aware reading order",
            "description": (
                "Order blocks panel by panel using the detected comic frames "
                "before falling back to the global region sort."
            ),
        },
        "description": (
            "LGLayout finds bubbles, unframed text blocks and panels; "
            "a conventional line detector measures lines inside each region, "
            "and LGTextMask supplies the glyph-tight erase mask, colors and "
            "outline information."
        ),
    }

    def __init__(self, **params) -> None:
        super().__init__(**params)
        self.model = None

    def _load_model(self) -> None:
        if self.model is not None:
            return
        import os.path as osp

        for path in (LAYOUT_MODEL_PATH, TEXT_MASK_MODEL_PATH):
            if not osp.isfile(path):
                raise FileNotFoundError(
                    "LG Layout needs layout.onnx and text_mask.onnx under "
                    f"{MODEL_DIR}. Download the model package from Settings > "
                    "Models > Model files."
                )
        from utils.lg_onnx import create_session

        self.model = {
            "layout": create_session(LAYOUT_MODEL_PATH),
            "text_mask": create_session(TEXT_MASK_MODEL_PATH),
        }

    def _load_layout_model(self):
        if self.model is None:
            self.load_model()
        return self.model["layout"], self.model["text_mask"]

    # ── ONNX layout inference ───────────────────────────────────────────────

    def _detect(
        self, img: np.ndarray, proj=None
    ) -> Tuple[np.ndarray, List[TextBlock]]:
        if (
            img.ndim != 3
            or img.shape[2] != 3
            or img.dtype != np.uint8
            or not all(img.shape[:2])
        ):
            raise ValueError("LG Layout expects a non-empty RGB uint8 image")
        layout_session, text_mask_session = self._load_layout_model()
        height, width = img.shape[:2]
        tensor, scale, resized = _preprocess_layout(img)
        output0, output1 = layout_session.run(
            ["output0", "output1"], {"images": tensor}
        )
        raw_bubbles, raw_blocks, raw_panels = _decode_layout(
            output0, output1, (height, width), scale, resized
        )
        resolved_bubbles = _resolve_bubbles(raw_bubbles, (height, width))
        clean_blocks = _dedup_blocks(raw_blocks, resolved_bubbles)
        panels = _dedup_panels(raw_panels)

        enabled = self.get_param_value("label")
        proposals: List[Dict[str, object]] = []
        if enabled.get("bubble"):
            for x, y, w, h, bubble_mask, _inset in resolved_bubbles:
                page_mask = np.zeros((height, width), bool)
                page_mask[y : y + h, x : x + w] = bubble_mask > 0
                if not np.any(page_mask):
                    continue
                proposals.append(
                    {
                        "bbox": [x, y, x + w, y + h],
                        "label": "text",
                        "bubble_mask": page_mask,
                        "text_mask": None,
                        "angle": 0.0,
                        "vertical": bool(h > w * 1.15),
                        "source_font_size": None,
                    }
                )
        if enabled.get("block"):
            for blk in clean_blocks:
                box = blk["box"]
                if box[2] - box[0] < 2 or box[3] - box[1] < 2:
                    continue
                proposals.append(
                    {
                        "bbox": box,
                        "label": "text",
                        "bubble_mask": None,
                        "text_mask": None,
                        "angle": 0.0,
                        "vertical": bool(
                            (box[3] - box[1]) > (box[2] - box[0]) * 1.15
                        ),
                        "source_font_size": None,
                    }
                )

        blocks: List[TextBlock] = []
        cleanup_mask = np.zeros((height, width), np.uint8)
        palette = getattr(proj, "fg_palette", None) if proj is not None else None
        no_color: List[TextBlock] = []
        for proposal in proposals:
            try:
                block = self._proposal_to_block(proposal, img)
            except Exception as error:
                self.logger.warning("LGLayout proposal failed: %s", error)
                continue
            if block is None:
                continue
            self._apply_text_mask(
                block, img, text_mask_session, cleanup_mask, palette, no_color
            )
            blocks.append(block)

        if no_color and self._color_extract_enabled():
            self.extract_colors(img, no_color, palette=palette)

        ksize = int(self.get_param_value("mask dilate size"))
        if ksize > 0:
            element = cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (2 * ksize + 1, 2 * ksize + 1), (ksize, ksize)
            )
            cleanup_mask = cv2.dilate(cleanup_mask, element)
        cleanup_mask = dilate_mask(
            cleanup_mask, int(self.get_param_value("extra mask dilation"))
        )
        if not blocks:
            return cleanup_mask, blocks

        if self.get_param_value("panel reading order") and panels:
            blocks = _order_blocks(blocks, panels)
        else:
            blocks = sort_regions(blocks)
        return cleanup_mask, blocks

    # ── LGTextMask per-block pass ───────────────────────────────────────────

    def _prompt_mask(self, block: TextBlock, shape: Tuple[int, int]) -> np.ndarray:
        height, width = shape
        prompt = np.zeros((height, width), np.uint8)
        lines = getattr(block, "lines", None) or []
        drew = False
        for line in lines:
            try:
                pts = np.asarray(line, dtype=np.float32).reshape(-1, 2)
            except Exception:
                continue
            if len(pts) < 3:
                continue
            cv2.fillPoly(prompt, [np.round(pts).astype(np.int32)], 255)
            drew = True
        if not drew:
            x1, y1, x2, y2 = (int(v) for v in block.xyxy)
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(width, x2), min(height, y2)
            if x2 > x1 and y2 > y1:
                prompt[y1:y2, x1:x2] = 255
        return prompt

    def _apply_text_mask(
        self,
        block: TextBlock,
        img: np.ndarray,
        session,
        cleanup_mask: np.ndarray,
        palette,
        no_color: List[TextBlock],
    ) -> None:
        prompt = self._prompt_mask(block, img.shape[:2])
        if not np.any(prompt):
            x1, y1, x2, y2 = (int(v) for v in block.xyxy)
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(img.shape[1], x2), min(img.shape[0], y2)
            if x2 > x1 and y2 > y1:
                prompt[y1:y2, x1:x2] = 255
        analysis: Dict[str, object] = {}
        try:
            analysis = lg_textmask.analyze_region(
                session, img, prompt, palette=palette
            )
        except Exception as error:
            self.logger.warning("LGTextMask failed: %s", error)

        if analysis:
            cleanup_mask[:] = np.maximum(cleanup_mask, analysis["erase"])
            if self._color_extract_enabled():
                fill = analysis.get("fill_rgb")
                if fill is not None:
                    block.fg_colors = fill
                else:
                    no_color.append(block)
                stroke_rgb = analysis.get("stroke_rgb")
                width_px = analysis.get("stroke_width_px")
                if fill is not None and stroke_rgb is not None and width_px:
                    font_px = float(getattr(block, "font_size", 0.0) or 0.0)
                    if font_px <= 0:
                        font_px = float(analysis.get("glyph_px") or 0.0) * 1.15
                    if font_px > 0:
                        ratio = width_px / font_px
                        ratio = min(0.30, max(0.04, round(ratio, 2)))
                        block.stroke_width = ratio
                        block.bg_colors = stroke_rgb
                        inverse = [255 - int(v) for v in fill]
                        if _color_distance(stroke_rgb, inverse) > 25.0:
                            block.fontformat.stroke_color_custom = True
            x1, y1, x2, y2 = block.xyxy
            vertical, confident, angle = lg_textmask.orientation_decision(
                analysis, (x2 - x1, y2 - y1)
            )
            if (
                self.get_param_value("line detector") == "none"
                or getattr(block, "_detected_font_size", -1) <= 0
            ):
                if confident or vertical != bool(block.vertical):
                    block.vertical = vertical
                    block.src_is_vertical = vertical
                if angle and abs(angle) >= 8.0:
                    block.angle = int(round(angle))
            source_px = lg_textmask.estimate_source_font_size(
                analysis.get("core_prob"), vertical, angle=angle
            )
            if source_px:
                block._source_font_size = float(source_px)
            else:
                glyph_px = analysis.get("glyph_px")
                if glyph_px and block._source_font_size is None:
                    block._source_font_size = round(float(glyph_px) * 1.15, 1)
        else:
            cleanup_mask[:] = np.maximum(cleanup_mask, prompt)
            no_color.append(block)


def _color_distance(rgb_a, rgb_b) -> float:
    from utils.color_extract import color_difference_lab

    return color_difference_lab(list(rgb_a), list(rgb_b))


def _overlap_area(a, b) -> int:
    ix = min(a[2], b[2]) - max(a[0], b[0])
    iy = min(a[3], b[3]) - max(a[1], b[1])
    return ix * iy if ix > 0 and iy > 0 else 0


def _ellipse(radius: int) -> np.ndarray:
    return cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1)
    )


def _preprocess_layout(rgb: np.ndarray):
    height, width = rgb.shape[:2]
    long_edge = max(height, width)
    scale = min(1.0, _MAX_EDGE / max(1, long_edge))
    if long_edge < _MIN_LONG:
        scale = min(_MAX_UPSCALE, _MIN_LONG / max(1, long_edge))
    new_h = max(1, round(height * scale))
    new_w = max(1, round(width * scale))
    resized = cv2.resize(
        rgb,
        (new_w, new_h),
        interpolation=cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR,
    )
    pad_bottom = (-new_h) % _LAYOUT_STRIDE
    pad_right = (-new_w) % _LAYOUT_STRIDE
    padded = cv2.copyMakeBorder(
        resized,
        0,
        pad_bottom,
        0,
        pad_right,
        cv2.BORDER_CONSTANT,
        value=(114, 114, 114),
    )
    tensor = (
        np.ascontiguousarray(padded.transpose(2, 0, 1)[None], dtype=np.float32)
        / 255.0
    )
    return tensor, scale, (new_h, new_w)


def _decode_layout(
    output0: np.ndarray,
    output1: np.ndarray,
    image_shape: Tuple[int, int],
    scale: float,
    resized_shape: Tuple[int, int],
):
    """Decode LGLayout ONNX outputs into bubbles, blocks and panels."""
    height, width = image_shape
    new_h, new_w = resized_shape
    preds = output0[0].T
    scores = preds[:, 4:7]
    classes = np.argmax(scores, axis=1)
    confidence = scores[np.arange(len(classes)), classes]
    centers, sizes = preds[:, :2], preds[:, 2:4]
    starts = centers - sizes * 0.5
    ends = centers + sizes * 0.5
    protos = output1[0]
    sx = new_w / (4.0 * max(1, width))
    sy = new_h / (4.0 * max(1, height))

    bubbles: List[Dict[str, object]] = []
    blocks: List[Dict[str, object]] = []
    panels: List[Dict[str, object]] = []
    for cid, threshold in enumerate(THRESHOLDS):
        indices = np.flatnonzero((classes == cid) & (confidence >= threshold))
        if not len(indices):
            continue
        boxes = np.column_stack((starts[indices], ends[indices] - starts[indices]))
        kept = cv2.dnn.NMSBoxes(
            boxes.tolist(), confidence[indices].tolist(), float(threshold), NMS_IOU
        )
        for k in np.asarray(kept).reshape(-1)[:MAX_DET]:
            i = int(indices[int(k)])
            x0, y0 = np.floor(starts[i] / scale).astype(int).tolist()
            x1, y1 = np.ceil(ends[i] / scale).astype(int).tolist()
            x0, y0, x1, y1 = max(0, x0), max(0, y0), min(width, x1), min(height, y1)
            if x1 <= x0 or y1 <= y0:
                continue
            score = float(confidence[i])
            if cid == 0:
                raw = np.tensordot(preds[i, 7:], protos, axes=(0, 0))
                prob = 1.0 / (1.0 + np.exp(-np.clip(raw, -40.0, 40.0)))
                mat = np.array(
                    [
                        [sx, 0.0, (x0 + 0.5) * sx - 0.5],
                        [0.0, sy, (y0 + 0.5) * sy - 0.5],
                    ],
                    dtype=np.float32,
                )
                local_prob = cv2.warpAffine(
                    prob,
                    mat,
                    (x1 - x0, y1 - y0),
                    flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                    borderMode=cv2.BORDER_REPLICATE,
                )
                bubbles.append(
                    {"score": score, "box": [x0, y0, x1, y1], "mask_prob": local_prob}
                )
            elif cid == 1:
                blocks.append({"score": score, "box": [x0, y0, x1, y1]})
            else:
                panels.append({"score": score, "box": [x0, y0, x1, y1]})
    return bubbles, blocks, panels


def _bubble_owners(bubbles, shape):
    best = np.zeros(shape, np.float32)
    raw_owner = np.zeros(shape, np.uint16)
    for idx, bubble in enumerate(bubbles, 1):
        x0, y0, x1, y1 = bubble["box"]
        prob = bubble["mask_prob"]
        weighted = prob * bubble["score"]
        roi_best = best[y0:y1, x0:x1]
        take = (weighted > roi_best) & (prob >= _BUBBLE_PROB_FLOOR)
        roi_best[take] = weighted[take]
        raw_owner[y0:y1, x0:x1][take] = idx
    return raw_owner


def _distinct_box_indices(boxes, areas, indices):
    distinct: List[int] = []
    for idx in indices:
        box, area = boxes[idx], areas[idx]
        if not any(
            (ov := _overlap_area(box, boxes[prev]))
            >= _DUP_BOX_IOU * (area + areas[prev] - ov)
            for prev in distinct
        ):
            distinct.append(idx)
    return distinct


def _composite_indices(boxes, areas):
    composites = set()
    for i, outer in enumerate(boxes):
        children = [
            j
            for j, box in enumerate(boxes)
            if areas[j] < areas[i]
            and _overlap_area(outer, box) >= _COMPOSITE_CONTAIN_RATIO * areas[j]
        ]
        if (
            len(children) >= 2
            and len(_distinct_box_indices(boxes, areas, children)) >= 2
        ):
            composites.add(i)
    return composites


def _drop_composite_bubbles(bubbles):
    if len(bubbles) < 3:
        return bubbles
    ordered = sorted(bubbles, key=lambda bubble: bubble["score"], reverse=True)
    boxes = [bubble["box"] for bubble in ordered]
    areas = [(x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in boxes]
    composites = _composite_indices(boxes, areas)
    return [bubble for i, bubble in enumerate(ordered) if i not in composites]


def _resolve_bubbles(bubbles, shape):
    if not bubbles:
        return []
    bubbles = _drop_composite_bubbles(bubbles)
    raw_owner = _bubble_owners(bubbles, shape)
    cleaned_owner = np.zeros(shape, np.uint16)
    boxes = {}
    for idx, bubble in enumerate(bubbles, 1):
        x0, y0, x1, y1 = bubble["box"]
        sub = (raw_owner[y0:y1, x0:x1] == idx).astype(np.uint8)
        sub = lg_textmask.keep_major_mask(lg_textmask.fill_holes(sub))
        cx, cy, cw, ch = cv2.boundingRect(sub)
        if cw:
            cleaned_owner[y0:y1, x0:x1][sub > 0] = idx
            boxes[idx] = (x0 + cx, y0 + cy, cw, ch)
    resolved = []
    for idx, (x, y, bw, bh) in boxes.items():
        inset = lg_textmask.inset_radius(bw, bh)
        left, top = max(0, x - inset), max(0, y - inset)
        owners = cleaned_owner[
            top : y + bh + inset, left : x + bw + inset
        ]
        inner = lg_textmask.keep_major_mask(
            (
                (owners == idx)
                & (lg_textmask.inner_distance(owners) > inset)
            ).astype(np.uint8)
            * 255
        )
        ix, iy, iw, ih = cv2.boundingRect(inner)
        if not iw:
            continue
        mask = inner[iy : iy + ih, ix : ix + iw]
        if lg_textmask.inner_distance(mask).max() >= _MIN_BUBBLE_INNER_RADIUS:
            resolved.append((left + ix, top + iy, iw, ih, mask.copy(), inset))
    return resolved


def _inside_bubble(box, bubbles) -> bool:
    x0, y0, x1, y1 = box
    block_area = (x1 - x0) * (y1 - y0)
    required = block_area * _BLOCK_CONTAIN_RATIO
    for x, y, w, h, mask, inset in bubbles:
        bounds = (x - inset, y - inset, x + w + inset, y + h + inset)
        if _overlap_area(box, bounds) < required:
            continue
        outline = cv2.dilate(np.pad(mask, inset), _ellipse(inset))
        left, top = bounds[:2]
        overlap = outline[
            max(0, y0 - top) : y1 - top, max(0, x0 - left) : x1 - left
        ]
        if (
            cv2.countNonZero(overlap)
            >= min(block_area, cv2.countNonZero(outline))
            * _BLOCK_CONTAIN_RATIO
        ):
            return True
    return False


def _dedup_blocks(blocks, bubbles):
    blocks = [b for b in blocks if not _inside_bubble(b["box"], bubbles)]
    if len(blocks) < 2:
        return blocks
    ordered = sorted(blocks, key=lambda block: block["score"], reverse=True)
    boxes = [block["box"] for block in ordered]
    areas = [(x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in boxes]
    children = [[] for _ in ordered]
    drop = set()
    for i, outer in enumerate(boxes):
        for j, child in enumerate(boxes):
            if (
                areas[j] < areas[i]
                and _overlap_area(outer, child) >= _BLOCK_CONTAIN_RATIO * areas[j]
            ):
                children[i].append(j)
        stronger = _distinct_box_indices(
            boxes,
            areas,
            [j for j in children[i] if ordered[j]["score"] > ordered[i]["score"]],
        )
        if len(stronger) >= 2:
            x0, y0, x1, y1 = outer
            covered = np.zeros((y1 - y0, x1 - x0), np.uint8)
            for j in stronger:
                left, top, right, bottom = boxes[j]
                covered[
                    max(0, top - y0) : bottom - y0,
                    max(0, left - x0) : right - x0,
                ] = 1
            if cv2.countNonZero(covered) >= _BLOCK_OUTER_COVER_RATIO * areas[i]:
                drop.add(i)
    for i in sorted(range(len(ordered)), key=areas.__getitem__, reverse=True):
        if i not in drop:
            drop.update(children[i])
    return [block for i, block in enumerate(ordered) if i not in drop]


def _dedup_panels(panels):
    if len(panels) < 2:
        return [panel["box"] for panel in panels]
    ordered = sorted(panels, key=lambda panel: panel["score"], reverse=True)
    boxes = [panel["box"] for panel in ordered]
    areas = [(x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in boxes]
    composites = _composite_indices(boxes, areas)
    candidates = [i for i in range(len(boxes)) if i not in composites]
    kept = _distinct_box_indices(boxes, areas, candidates)
    return [boxes[i] for i in kept]


def _order_blocks(blocks: List[TextBlock], panels: List[List[int]]) -> List[TextBlock]:
    if not blocks:
        return []
    if not panels:
        return sort_regions(blocks)
    rtl = any(block.vertical for block in blocks)
    sequence = _panel_sequence(panels, rtl)
    assigned, unassigned = _assign_blocks_to_panels(blocks, panels)
    for block in unassigned:
        x1, y1, x2, y2 = block.xyxy
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        nearest = min(
            range(len(panels)),
            key=lambda i: (
                max(panels[i][0] - cx, 0, cx - panels[i][2]) ** 2
                + max(panels[i][1] - cy, 0, cy - panels[i][3]) ** 2
            ),
        )
        assigned.setdefault(nearest, []).append(block)
    ordered: List[TextBlock] = []
    for index in sequence:
        ordered.extend(sort_regions(assigned.get(index, []), rtl))
    return ordered


def _panel_sequence(panels: List[List[int]], rtl: bool) -> List[int]:
    rows: List[List[int]] = []
    for index in sorted(
        range(len(panels)), key=lambda i: (panels[i][1], panels[i][0])
    ):
        panel = panels[index]
        placed = False
        for row in rows:
            ref = panels[row[0]]
            overlap = min(ref[3], panel[3]) - max(ref[1], panel[1])
            if overlap > 0:
                row.append(index)
                placed = True
                break
        if not placed:
            rows.append([index])
    sequence: List[int] = []
    for row in rows:
        row.sort(key=lambda i: panels[i][0], reverse=rtl)
        sequence.extend(row)
    return sequence


def _assign_blocks_to_panels(
    blocks: List[TextBlock], panels: List[List[int]]
) -> Tuple[Dict[int, List[TextBlock]], List[TextBlock]]:
    assigned: Dict[int, List[TextBlock]] = {i: [] for i in range(len(panels))}
    unassigned: List[TextBlock] = []
    for block in blocks:
        x1, y1, x2, y2 = block.xyxy
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        best = None
        best_area = None
        for index, panel in enumerate(panels):
            px1, py1, px2, py2 = panel
            if not (px1 <= cx <= px2 and py1 <= cy <= py2):
                continue
            ix1, iy1 = max(x1, px1), max(y1, py1)
            ix2, iy2 = min(x2, px2), min(y2, py2)
            inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
            area = max(1, (x2 - x1) * (y2 - y1))
            if inter / area < 0.45:
                continue
            panel_area = max(1, (px2 - px1) * (py2 - py1))
            if best is None or panel_area < best_area:
                best = index
                best_area = panel_area
        if best is None:
            unassigned.append(block)
        else:
            assigned[best].append(block)
    return assigned, unassigned
