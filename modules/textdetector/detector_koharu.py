"""Koharu Layout HighRes RF-DETR detector with hybrid line-level refinement.

Koharu's own output is region-level (text / onomatopoeia / bubble / panel
instance masks). Feeding those region boxes straight to line-level OCR
truncates or garbles text, so this detector uses a two-stage design:

1. RF-DETR localizes text, sound effects and bubbles on the full page.
2. Every bubble (and every Koharu text region that belongs to no bubble) is
   cropped and handed to a conventional rectangular line detector
   (``ysgyolo`` by default, ``ppocrv6_onnx`` optional, ``none`` allowed). The
   returned line boxes are offset back to page coordinates and merged into one
   ``TextBlock`` per proposal, so the existing line-level OCR / translation
   pipeline keeps working unchanged.

The cleanup mask keeps Koharu's text / onomatopoeia instance masks; the line
boxes only drive OCR, so their rectangular outlines never become the mask.

Bubble masks are traced into an editable ``BubbleShape`` and stored on the
block (``bubble_shape`` / ``bubble_layout``). Automatic text fitting inside
that shape is deliberately out of scope for this round; only the data is kept.

When the line detector is disabled or finds no lines, one region-level block is
emitted from the proposal box so no text is silently lost.
"""

import json
import math
from copy import deepcopy
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from uuid import uuid4

import cv2
import numpy as np

from utils.textblock import TextBlock, examine_textblk, sort_regions

from .base import (
    DEVICE_SELECTOR,
    ProjImgTrans,
    TextDetectorBase,
    dilate_mask,
    register_textdetectors,
)

# ── Model metadata ───────────────────────────────────────────────────────────
# The download lists are kept as module-level literals (not imported from the
# line-detector modules) because the lazy AST scanner evaluates this file
# without importing anything. Keep the two copied entries in sync with
# modules/textdetector/detector_ysg.py::_YSGYOLO_DOWNLOAD_FILE_LIST and
# modules/textdetector/detector_paddlev6.py::PPOCRv6Detector.download_file_list.

_KOHARU_DOWNLOAD_FILE_LIST = [
    {
        "url": (
            "https://huggingface.co/mayocream/koharu-layout-highres/resolve/"
            "68077eb09401a46e548190ff2786bd405113ea8b/"
        ),
        "files": ["model.safetensors", "config.json"],
        "save_files": [
            "data/models/koharu-layout-highres/model.safetensors",
            "data/models/koharu-layout-highres/config.json",
        ],
        "sha256_pre_calculated": [
            "03de2f77281974f5084cdd8652ace2b55dc15ac0378aed66654e62537cdda255",
            "ef4697d18fcdab4e9237e1e6890ea6e7efe4efa063f0088e3600e43fb72a7c29",
        ],
        "concatenate_url_filename": 1,
    },
]

_YSGYOLO_DOWNLOAD_FILE_LIST = [
    {
        "url": "https://huggingface.co/YSGforMTL/YSGYoloDetector/resolve/main/",
        "files": "data/models/ysgyolo_yolo26_2.0.pt",
        "concatenate_url_filename": 2,
    },
]

_PPOCRV6_DOWNLOAD_FILE_LIST = [
    {
        "url": (
            "https://huggingface.co/PaddlePaddle/"
            "PP-OCRv6_medium_det_onnx/resolve/main/inference.onnx"
        ),
        "files": "data/models/ppocrv6_onnx/medium/det.onnx",
    },
]


_TEXT, _SFX, _BUBBLE = 0, 1, 2
_NMS_IOU = 0.5
_NESTED_COVERAGE = 0.8


def _suppress_duplicates(
    queries: np.ndarray,
    labels: np.ndarray,
    boxes: np.ndarray,
    image_shape: Tuple[int, int],
) -> np.ndarray:
    """Return surviving indices from thresholded query/class pairs.

    ``boxes`` are original float ``[x1, y1, x2, y2]`` boxes in descending
    score order. One class per query is kept (text preferred, matching
    Koharu's own ``one_label_per_query``), then class-aware NMS removes
    duplicate/nested text while preserving nested bubbles.

    >>> boxes = np.array([[0, 0, 20, 20], [0, 0, 20, 20], [2, 2, 8, 8]])
    >>> _suppress_duplicates(
    ...     np.array([4, 4, 7]), np.array([1, 0, 0]), boxes, (32, 32)
    ... ).tolist()
    [1]
    """
    chosen = {}
    for index, (query, label) in enumerate(zip(queries, labels)):
        if label == _TEXT or query not in chosen:
            chosen[query] = index
    keep = np.zeros(len(labels), dtype=bool)
    keep[list(chosen.values())] = True

    # Off-page boxes cannot suppress visible lettering. Compare the original
    # float boxes for NMS, before rounding and clipping them for OCR.
    height, width = image_shape
    left, top, right, bottom = boxes.T
    visible = (
        (np.minimum(right, width) > np.maximum(left, 0))
        & (np.minimum(bottom, height) > np.maximum(top, 0))
    )
    keep &= visible | (labels == _BUBBLE)
    if not np.any(keep & (labels != _BUBBLE)):
        return np.empty(0, dtype=np.intp)

    area = np.maximum(0, right - left) * np.maximum(0, bottom - top)
    for label in (_TEXT, _SFX, _BUBBLE):
        ranked = np.flatnonzero(keep & visible & (labels == label))
        while len(ranked) > 1:
            best, rest = ranked[0], ranked[1:]
            dx = np.minimum(right[best], right[rest]) - np.maximum(
                left[best], left[rest]
            )
            dy = np.minimum(bottom[best], bottom[rest]) - np.maximum(
                top[best], top[rest]
            )
            intersection = np.maximum(0, dx) * np.maximum(0, dy)
            duplicate = intersection >= _NMS_IOU * (
                area[best] + area[rest] - intersection
            )
            # Nested bubbles are valid. Use Koharu's text rule for SFX too,
            # in place of its separate glyph-mask merging pass.
            if label != _BUBBLE:
                duplicate |= intersection >= _NESTED_COVERAGE * np.minimum(
                    area[best], area[rest]
                )
            duplicate &= intersection > 0
            keep[rest[duplicate]] = False
            ranked = rest[~duplicate]
    return np.flatnonzero(keep)


def _source_breadth(profile: np.ndarray) -> Optional[float]:
    """Estimate line breadth in mask pixels from the projection across the lines.

    >>> _source_breadth(np.array([0, 2, 2, 0, 10, 10, 10, 10, 0]))
    4.0
    """
    # As in Koharu's measure.rs, split faint bridges and weight runs by ink.
    # Taking the median again among the broader lines discounts ruby and
    # columns of narrow glyphs without choosing the widest outlier.
    edges = np.flatnonzero(np.diff(profile > profile.max() / 8, prepend=False, append=False))
    if not len(edges):
        return None
    widths = edges[1::2] - edges[::2]
    ink = np.diff(np.concatenate(([0], profile.cumsum()))[edges])[::2]
    order = widths.argsort()
    widths, ink = widths[order], ink[order]
    cumulative = ink.cumsum()
    middle = widths[np.searchsorted(cumulative, cumulative[-1] / 2)]
    broad = np.searchsorted(widths, middle)
    if broad:
        middle = widths[np.searchsorted(cumulative, (cumulative[broad - 1] + cumulative[-1]) / 2)]
    return float(middle) if middle > 1 else None


def _mask_typography(
    mask: np.ndarray, box: np.ndarray, *, measure_size: bool = True,
) -> Tuple[float, bool, Optional[float]]:
    """Infer rotation, writing direction and ink size from the same projections.

    ``box`` must be in the same coordinate grid as ``mask`` (the native mask
    grid for this detector).

    >>> mask = np.zeros((90, 60), bool)
    >>> mask[10:14, 10:50] = mask[40:44, 10:50] = mask[70:74, 10:50] = True
    >>> _mask_typography(mask, np.array([0, 0, 60, 90]))
    (0.0, False, 4.0)
    """
    # Match koharu-pipeline/stages/detection.rs: sample pixel centers within a
    # 2px margin.
    left, top, right, bottom = box
    height, width = mask.shape
    x1, y1 = max(0, math.floor(left - 2)), max(0, math.floor(top - 2))
    x2, y2 = min(width, math.ceil(right + 2)), min(height, math.ceil(bottom + 2))
    y, x = np.nonzero(mask[y1:y2, x1:x2])
    fallback_vertical = bool(bottom - top > right - left)
    if not len(x):
        return 0.0, fallback_vertical, None
    x = x.astype(np.float64) + x1 + 0.5
    y = y.astype(np.float64) + y1 + 0.5
    min_x, max_x, min_y, max_y = x.min(), x.max(), y.min(), y.max()
    scores = [float("-inf"), float("-inf")]
    # Retain only the winning axes, not two arrays of all foreground pixels.
    axes = [(0.0, 0.0, 1.0), (0.0, 1.0, 0.0)]
    for step in range(-90, 91):
        angle = step * 0.5
        radians = math.radians(angle)
        sin, cos = math.sin(radians), math.cos(radians)
        for direction, (axis_x, axis_y) in enumerate(((-sin, cos), (cos, sin))):
            minimum = (
                (min_x if axis_x >= 0 else max_x) * axis_x
                + (min_y if axis_y >= 0 else max_y) * axis_y
            )
            maximum = (
                (max_x if axis_x >= 0 else min_x) * axis_x
                + (max_y if axis_y >= 0 else min_y) * axis_y
            )
            origin = math.floor(minimum)
            length = math.ceil(maximum) - origin + 2
            projection = x * axis_x + y * axis_y - origin
            indices = projection.astype(np.intp)
            fraction = projection - indices
            histogram = np.bincount(indices, weights=1 - fraction, minlength=length)
            histogram += np.bincount(indices + 1, weights=fraction, minlength=length)
            score = float(histogram @ histogram) / len(x)
            if score > scores[direction]:
                scores[direction] = score
                axes[direction] = angle, axis_x, axis_y
    close = abs(scores[0] - scores[1]) <= max(scores) * 0.02
    vertical = fallback_vertical if close else scores[1] > scores[0]
    angle, axis_x, axis_y = axes[int(vertical)]
    size = None
    if measure_size:
        # Bin from the first ink pixel before snapping small tilts for OCR.
        # The interpolated angle histogram spreads each edge over two bins.
        across = x * axis_x + y * axis_y
        across -= across.min()
        size = _source_breadth(np.bincount(across.astype(np.intp)))
    return (0.0 if abs(angle) < 3 else angle), vertical, size


def _bounding_rect(xyxy: List[int]) -> List[int]:
    x1, y1, x2, y2 = xyxy
    return [int(x1), int(y1), int(x2 - x1), int(y2 - y1)]


@register_textdetectors("koharu")
class KoharuDetector(TextDetectorBase):
    """Koharu region proposals refined into line-level text blocks."""

    requires_packages = [
        "torch",
        "torchvision",
        "rfdetr==1.7.0",
        "transformers>=5.1,<6",
        "safetensors",
        "ultralytics>=8.4.0",
    ]

    download_file_list = (
        _KOHARU_DOWNLOAD_FILE_LIST
        + deepcopy(_YSGYOLO_DOWNLOAD_FILE_LIST)
        + deepcopy(_PPOCRV6_DOWNLOAD_FILE_LIST)
    )

    model_package = {
        "name": "Koharu Layout HighRes",
        "dir": "data/models/koharu-layout-highres",
        "size_hint": "178 MB",
    }

    _load_model_keys = {"model"}

    params = {
        "model path": {
            "type": "selector",
            "options": ["data/models/koharu-layout-highres/model.safetensors"],
            "value": "data/models/koharu-layout-highres/model.safetensors",
            "editable": True,
            "path_selector": True,
            "path_filter": "*.safetensors",
            "size": "median",
            "display_name": "Model path",
            "description": (
                "Default files download automatically. Custom weights need "
                "config.json in the same folder."
            ),
        },
        "device": {
            **DEVICE_SELECTOR(not_supported=["xpu", "privateuseone"]),
            "display_name": "Device",
        },
        "detect size": {
            "type": "selector",
            "options": [768, 1152, 1536, 1920],
            "value": 1152,
            "display_name": "Detect size",
            "description": (
                "1152 by default. Larger sizes may recover small text but use "
                "more memory."
            ),
        },
        "text threshold": {
            "value": 0.25,
            "display_name": "Text threshold",
            "description": "Minimum text confidence, from 0 to 1.",
        },
        "sfx threshold": {
            "value": 0.3,
            "display_name": "SFX threshold",
            "description": "Minimum sound-effect confidence, from 0 to 1.",
        },
        "label": {
            "type": "check_group",
            "value": {"text": True, "onomatopoeia": True},
            "display_name": "Types",
            "description": (
                "text: dialogue/captions. onomatopoeia: sound effects. "
                "Unchecked types add no blocks or cleanup masks."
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
            "value": "ysgyolo",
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
            "value": 8,
            "display_name": "Mask expansion size",
            "description": "Dilation kernel size for the final text region mask.",
        },
        # Older configs stored a nonzero "mask dilate size" even when it was
        # inactive, so the new dilation keeps its own zero-defaulted setting.
        "extra mask dilation": {
            "type": "int_slider",
            "value": 0,
            "minimum": 0,
            "maximum": 100,
            "display_name": "Mask dilation",
            "description": (
                "Expand the cleaned mask by this many pixels. "
                "Set to 0 to disable."
            ),
        },
        "extract colors": {
            "type": "checkbox",
            "value": True,
            "display_name": "Extract colors",
            "description": (
                "Extract per-block font colors from the page "
                "(classical binarization; this detector has no prob map)."
            ),
        },
        "description": (
            "RF-DETR localizes text, sound effects and bubbles; a conventional "
            "line detector then measures the dialogue lines inside each region."
        ),
    }

    def __init__(self, **params) -> None:
        # Keep the class template immutable: BaseModule patches the instance
        # params dict in place, so each detector needs its own copy.
        self.params = deepcopy(self.params)
        raw_dilation = params.get("extra mask dilation")
        if raw_dilation is not None:
            value = (
                raw_dilation.get("value", raw_dilation)
                if isinstance(raw_dilation, dict)
                else raw_dilation
            )
            maximum = self.params["extra mask dilation"]["maximum"]
            if type(value) is not int or not 0 <= value <= maximum:
                self.logger.warning(
                    "Discard invalid Koharu setting 'extra mask dilation': %r",
                    value,
                )
                params = {
                    key: content
                    for key, content in params.items()
                    if key != "extra mask dilation"
                }
        super().__init__(**params)
        self.model = None
        self.line_detector = None
        self.num_select = 160

    # ── Parameter updates / model lifecycle ─────────────────────────────────

    def updateParam(self, param_key: str, param_content) -> None:
        if param_key == "extra mask dilation":
            maximum = self.params[param_key]["maximum"]
            if type(param_content) is not int or not 0 <= param_content <= maximum:
                raise ValueError(
                    f"Mask dilation must be an integer from 0 to {maximum}."
                )
        super().updateParam(param_key, param_content)
        if param_key in {"model path", "device"}:
            # The RF-DETR checkpoint and the line detector both bind a device.
            self.unload_model()
        if param_key in {
            "device",
            "line detector",
            "line confidence",
            "line IoU",
            "line merge text lines",
            "line detect size",
        }:
            self._drop_line_detector()

    def _drop_line_detector(self) -> None:
        detector = getattr(self, "line_detector", None)
        if detector is not None:
            try:
                detector.unload_model()
            except Exception:
                pass
        self.line_detector = None

    def _load_model(self) -> None:
        if self.model is not None:
            return
        path = Path(self.get_param_value("model path"))
        config_path = path.with_name("config.json")
        if not path.is_file() or not config_path.is_file():
            raise FileNotFoundError(
                "Koharu needs model.safetensors and config.json together. "
                f"Check Model path (currently {path}), or select the default "
                "path and reload Koharu to download its files automatically."
            )
        with config_path.open(encoding="utf-8") as handle:
            config = json.load(handle)
        expected_classes = {
            "0": "text",
            "1": "onomatopoeia",
            "2": "bubble",
            "3": "panel",
        }
        if (
            not isinstance(config, dict)
            or config.get("architecture") != "RFDETRSeg2XLarge"
            or config.get("classes") != expected_classes
        ):
            raise ValueError(
                "Expected a Koharu RFDETRSeg2XLarge config with text, "
                "onomatopoeia, bubble and panel classes"
            )
        resolution, num_select = config.get("resolution"), config.get("num_select")
        if type(resolution) is not int or resolution <= 0 or resolution % 24:
            raise ValueError("Koharu config resolution must be a positive multiple of 24")
        if type(num_select) is not int or not 1 <= num_select <= 1500:
            raise ValueError("Koharu config num_select must be between 1 and 1500")
        try:
            from rfdetr import RFDETRSeg2XLarge
            from safetensors.torch import load_file
        except ImportError as error:
            raise ImportError(
                "Koharu requires Python 3.10+, rfdetr==1.7.0, "
                "transformers>=5.1,<6 and safetensors."
            ) from error
        # Keep checkpoint positional embeddings at their trained size even when
        # inference is smaller; pretrain_weights=None prevents unrelated
        # downloads.
        model = RFDETRSeg2XLarge(
            pretrain_weights=None,
            resolution=resolution,
            positional_encoding_size=resolution // 12,
            num_classes=4,
            num_select=num_select,
            device="cpu",
        ).model.model
        model.load_state_dict(load_file(str(path)), strict=True)
        model = model.to(self.get_param_value("device")).eval()
        self.num_select = num_select
        self.model = model

    def _ensure_line_detector(self):
        """Create the line detector on first use; never during ``_load_model``."""
        name = self.get_param_value("line detector")
        if name == "none":
            return None
        if self.line_detector is not None:
            return self.line_detector
        device = self.get_param_value("device")
        if name == "ysgyolo":
            from .detector_ysg import YSGYoloDetector

            self.line_detector = YSGYoloDetector(
                device=device,
                **{
                    "confidence threshold": self.get_param_value("line confidence"),
                    "IoU threshold": self.get_param_value("line IoU"),
                    "merge text lines": self.get_param_value("line merge text lines"),
                    "detect size": self.get_param_value("line detect size"),
                    # The crop mask is discarded; skip its dilation work.
                    "mask dilate size": 0,
                },
            )
        elif name == "ppocrv6_onnx":
            from .detector_paddlev6 import PPOCRv6Detector

            # PPOCRv6 exposes no detect-size / confidence knobs that match the
            # line parameters, so only the device is forwarded.
            self.line_detector = PPOCRv6Detector(device=device)
        else:
            raise ValueError(f"Unknown Koharu line detector: {name}")
        return self.line_detector

    # ── Detection ───────────────────────────────────────────────────────────

    def _detect(
        self, img: np.ndarray, proj: Optional[ProjImgTrans] = None
    ) -> Tuple[np.ndarray, List[TextBlock]]:
        import torch
        import torch.nn.functional as F

        if (
            img.ndim != 3
            or img.shape[2] != 3
            or img.dtype != np.uint8
            or not all(img.shape[:2])
        ):
            raise ValueError("Koharu expects a non-empty RGB uint8 image")
        if not any(self.get_param_value("label").values()):
            return np.zeros(img.shape[:2], np.uint8), []

        size = int(self.get_param_value("detect size"))
        with torch.inference_mode():
            pixels = torch.from_numpy(np.ascontiguousarray(img)).permute(2, 0, 1)
            pixels = pixels.unsqueeze(0).to(
                device=self.get_param_value("device"), dtype=torch.float32
            ) / 255
            # Match Koharu's bilinear RGB resize and ImageNet normalization.
            pixels = F.interpolate(
                pixels, (size, size), mode="bilinear", align_corners=False
            )
            mean = pixels.new_tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
            std = pixels.new_tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)
            output = self.model((pixels - mean) / std)
        return self._postprocess(output, img, proj)

    def _postprocess(
        self,
        output: Dict[str, object],
        img: np.ndarray,
        proj: Optional[ProjImgTrans] = None,
    ) -> Tuple[np.ndarray, List[TextBlock]]:
        height, width = img.shape[:2]
        proposals, cleanup_masks = self._build_proposals(
            output, (height, width)
        )

        blocks = []
        for proposal in proposals:
            try:
                block = self._proposal_to_block(proposal, img)
            except Exception as error:  # one bad region must not kill the page
                self.logger.warning("Koharu proposal failed: %s", error)
                continue
            if block is not None:
                blocks.append(block)

        mask = self._mask_from_instances(cleanup_masks, (height, width))
        blocks = sort_regions(blocks)
        palette = getattr(proj, "fg_palette", None) if proj is not None else None
        self.extract_colors(img, blocks, palette=palette)
        return mask, blocks

    # ── Query selection / proposal building ─────────────────────────────────

    def _build_proposals(
        self, output: Dict[str, object], image_shape: Tuple[int, int]
    ) -> Tuple[List[Dict[str, object]], List[object]]:
        """Select query/class pairs, then turn them into crop proposals.

        Returns the proposals and the native instance masks of the accepted
        text / SFX detections, used to build the cleanup mask.
        """
        import torch

        height, width = image_shape
        logits = output["pred_logits"][0]
        scores, indexes = logits.sigmoid().flatten().topk(self.num_select)
        labels = indexes % logits.shape[-1]
        queries = indexes // logits.shape[-1]
        enabled = self.get_param_value("label")
        thresholds = scores.new_tensor(
            [
                self.get_param_value("text threshold")
                if enabled.get("text")
                else float("inf"),
                self.get_param_value("sfx threshold")
                if enabled.get("onomatopoeia")
                else float("inf"),
                0.5,
                float("inf"),
                float("inf"),
            ]
        )
        pairs = torch.stack((queries, labels), dim=1)[
            scores > thresholds[labels]
        ]
        if not len(pairs):
            return [], []
        # Even a 256 x 256 box overflows a half-precision area calculation.
        boxes = output["pred_boxes"][0, pairs[:, 0]].float()
        centers, half_sizes = boxes[:, :2], boxes[:, 2:] / 2
        boxes = torch.cat((centers - half_sizes, centers + half_sizes), dim=-1)
        boxes = (
            boxes * boxes.new_tensor([width, height, width, height])
        ).cpu().numpy()
        queries, labels = pairs.cpu().numpy().T
        invalid = ~np.isfinite(boxes).all(axis=1)
        if invalid.any():
            if np.any(labels[invalid] != _BUBBLE):
                raise ValueError("Koharu returned non-finite box coordinates")
            # Bubble association uses only the mask. Exclude an unusable
            # bubble box from NMS without losing its layout constraint.
            boxes[invalid] = 0
        kept = _suppress_duplicates(queries, labels, boxes, image_shape)
        if not len(kept):
            return [], []
        labels, boxes, queries = labels[kept], boxes[kept], queries[kept]
        pred_masks = output["pred_masks"][0]
        mask_queries = torch.as_tensor(queries, device=pred_masks.device)
        selected_masks = (
            pred_masks.index_select(0, mask_queries).detach().cpu().float()
        )
        native_masks = selected_masks.numpy() > 0
        native_h, native_w = native_masks.shape[1], native_masks.shape[2]
        mask_scale = np.array(
            [native_w / width, native_h / height], dtype=np.float64
        )

        # Smaller bubbles win containment ties, as in Koharu's own processor.
        bubbles = sorted(
            (i for i, label in enumerate(labels) if label == 2),
            key=lambda i: np.count_nonzero(native_masks[i]),
        )
        associations: Dict[int, List[Tuple[int, np.ndarray, List[int]]]] = {
            i: [] for i in bubbles
        }
        proposals: List[Dict[str, object]] = []
        cleanup_masks: List[object] = []

        for index, (label, box) in enumerate(zip(labels, boxes)):
            if label == 2:
                continue
            bbox = self._clip_bbox(box, width, height)
            if bbox is None:
                continue
            cleanup_masks.append(selected_masks[index])

            member = native_masks[index]
            # Association only looks at the part of the text mask inside its
            # predicted box; outliers must not guide bubble layout.
            clipped = member.copy()
            mx1 = max(0, int(math.floor(bbox[0] * mask_scale[0])))
            my1 = max(0, int(math.floor(bbox[1] * mask_scale[1])))
            mx2 = min(native_w, int(math.ceil(bbox[2] * mask_scale[0])))
            my2 = min(native_h, int(math.ceil(bbox[3] * mask_scale[1])))
            clipped[:my1] = clipped[my2:] = False
            clipped[:, :mx1] = clipped[:, mx2:] = False

            bubble = self._containing_bubble(clipped, bubbles, native_masks)
            if bubble is not None:
                # Keep the predicted box: it is the anchor used to partition a
                # shared bubble into per-member cells.
                associations[bubble].append((index, clipped, bbox))
                continue

            # Unassigned text/sfx becomes a rectangular proposal at its mask
            # bbox, so a loose predicted box does not add empty space.
            text_bbox = self._bbox_from_mask(
                member, mask_scale, width, height
            ) or bbox
            label_name = ("text", "onomatopoeia")[label]
            angle, vertical, source_size = self._mask_angle_for(
                member, text_bbox, mask_scale, measure_size=label_name == "text"
            )
            proposals.append(
                {
                    "bbox": text_bbox,
                    "label": label_name,
                    "bubble_mask": None,
                    "text_mask": None,
                    "angle": angle,
                    "vertical": vertical,
                    "source_font_size": source_size,
                }
            )

        for bubble in bubbles:
            members = associations[bubble]
            if not members:
                continue
            bubble_mask = native_masks[bubble]
            bubble_box = self._clip_bbox(boxes[bubble], width, height)
            bbox = bubble_box or self._bbox_from_mask(
                bubble_mask, mask_scale, width, height
            )
            if bbox is None:
                continue

            # A shared bubble (two text members in one mask) needs one block
            # per member, otherwise both lines merge into a single region.
            if len(members) > 1:
                anchors = np.array(
                    [
                        [
                            (member_bbox[0] + member_bbox[2]) / 2,
                            (member_bbox[1] + member_bbox[3]) / 2,
                        ]
                        for _, _, member_bbox in members
                    ],
                    dtype=np.float64,
                )
                cells = self._partition_bubble(bubble_mask, (width, height), anchors)
                if (
                    cells is not None
                    and len(cells) == len(members)
                    and all(np.any(cell) for cell in cells)
                ):
                    # Partitioned contours no longer identify their common source.
                    group = uuid4().hex
                    for (index, clipped, member_bbox), cell in zip(members, cells):
                        cell_bbox = self._bbox_from_mask(
                            cell, mask_scale, width, height
                        ) or member_bbox
                        source_mask = clipped if np.any(clipped) else cell
                        label_name = ("text", "onomatopoeia")[labels[index]]
                        angle, vertical, source_size = self._mask_angle_for(
                            source_mask,
                            member_bbox,
                            mask_scale,
                            measure_size=label_name == "text",
                        )
                        proposals.append(
                            {
                                "bbox": cell_bbox,
                                "label": label_name,
                                "bubble_mask": cell,
                                "text_mask": clipped if np.any(clipped) else None,
                                "angle": angle,
                                "vertical": vertical,
                                "bubble_group": group,
                                "source_font_size": source_size,
                            }
                        )
                    continue

            # Single member, or the partition produced nothing usable: keep
            # the full bubble union as one proposal.
            text_mask = np.zeros_like(bubble_mask)
            for _, clipped, _ in members:
                text_mask |= clipped
            member_labels = {labels[index] for index, _, _ in members}
            label_name = "onomatopoeia" if member_labels == {1} else "text"
            source_mask = text_mask if np.any(text_mask) else bubble_mask
            angle, vertical, source_size = self._mask_angle_for(
                source_mask, bbox, mask_scale, measure_size=label_name == "text"
            )
            proposals.append(
                {
                    "bbox": bbox,
                    "label": label_name,
                    "bubble_mask": bubble_mask,
                    "text_mask": text_mask if np.any(text_mask) else None,
                    "angle": angle,
                    "vertical": vertical,
                    "source_font_size": source_size,
                }
            )
        return proposals, cleanup_masks

    @staticmethod
    def _containing_bubble(
        clipped: np.ndarray, bubbles: List[int], native_masks: np.ndarray
    ) -> Optional[int]:
        if not bubbles:
            return None
        y, x = np.nonzero(clipped)
        count = len(x)
        if not count:
            return None
        for bubble in bubbles:
            if np.count_nonzero(native_masks[bubble, y, x]) >= 0.9 * count:
                return bubble
        return None

    # ── Proposal -> TextBlock ───────────────────────────────────────────────

    def _proposal_to_block(
        self, proposal: Dict[str, object], img: np.ndarray
    ) -> Optional[TextBlock]:
        height, width = img.shape[:2]
        bbox = proposal["bbox"]
        padding = max(0, int(self.get_param_value("bubble padding")))
        x1 = max(0, bbox[0] - padding)
        y1 = max(0, bbox[1] - padding)
        x2 = min(width, bbox[2] + padding)
        y2 = min(height, bbox[3] + padding)

        line_blocks = []
        if x2 > x1 and y2 > y1:
            crop = img[y1:y2, x1:x2]
            try:
                detector = self._ensure_line_detector()
            except Exception as error:
                # A missing optional dependency must not lose the region text.
                self.logger.warning(
                    "Koharu line detector unavailable: %s", error
                )
                detector = None
            if detector is not None and crop.size:
                try:
                    _, line_blocks = detector.detect(crop, None)
                except Exception as error:
                    self.logger.warning(
                        "Koharu line detector failed: %s", error
                    )
                    line_blocks = []

        block = None
        if line_blocks:
            block = self._merge_line_blocks(
                line_blocks, x1, y1, width, height
            )
        if block is None:
            if self.get_param_value("line detector") != "none":
                self.logger.warning(
                    "Koharu line detector returned no lines; "
                    "using the region box instead"
                )
            block = self._region_block(proposal, width, height)

        block.label = proposal["label"]
        block._source_font_size = proposal.get("source_font_size")
        # Always materialize both fields so downstream code can read them even
        # before the automatic-layout round adds this contract to TextBlock.
        block.bubble_shape = None
        block.bubble_layout = False
        block.bubble_group = None
        bubble_mask = proposal["bubble_mask"]
        if bubble_mask is not None:
            shape = self._trace_bubble(
                bubble_mask,
                (width, height),
                block.angle,
                proposal["text_mask"],
            )
            block.bubble_shape = shape
            block.bubble_layout = shape is not None
            if block.bubble_layout:
                block.bubble_group = proposal.get("bubble_group")
        return block

    def _merge_line_blocks(
        self,
        line_blocks: List[TextBlock],
        x_offset: int,
        y_offset: int,
        width: int,
        height: int,
    ) -> Optional[TextBlock]:
        """Merge every returned line into a single page-coordinate block."""
        lines = []
        verticals = []
        for sub_block in line_blocks:
            if not getattr(sub_block, "lines", None):
                continue
            verticals.append(bool(getattr(sub_block, "src_is_vertical", False)))
            for line in sub_block.lines:
                points = np.asarray(line, dtype=np.float64).reshape(-1, 2)
                lines.append((points + [x_offset, y_offset]).tolist())
        if not lines:
            return None

        block = TextBlock(lines=lines)
        block.src_is_vertical = sum(verticals) > len(verticals) / 2
        block.vertical = block.src_is_vertical
        block.adjust_bbox()
        # Page dimensions matter for distance/angle/font size.
        examine_textblk(block, width, height)
        multiplier = self.get_param_value("font size multiplier")
        block.font_size = float(block.font_size) * multiplier
        block._detected_font_size = block.font_size
        block._bounding_rect = _bounding_rect(block.xyxy)
        return block

    def _region_block(
        self, proposal: Dict[str, object], width: int, height: int
    ) -> TextBlock:
        """Region-level fallback used when no line boxes are available."""
        x1, y1, x2, y2 = proposal["bbox"]
        angle, vertical = proposal["angle"], proposal["vertical"]
        block = TextBlock(
            xyxy=[x1, y1, x2, y2],
            src_is_vertical=vertical,
            label=proposal["label"],
        )
        block.set_lines_by_xywh([x1, y1, x2 - x1, y2 - y1], angle=-angle)
        block.vertical = vertical
        examine_textblk(block, width, height)
        block.angle = angle
        # The OCR crop is a region, not a measured source line, so keep a
        # numeric fallback and let later layout measure its own range.
        multiplier = self.get_param_value("font size multiplier")
        block.font_size = max(1.0, min(x2 - x1, y2 - y1) * 0.25) * multiplier
        block._detected_font_size = -1
        block._bounding_rect = _bounding_rect(block.xyxy)
        return block

    def _trace_bubble(
        self,
        mask: np.ndarray,
        page_size: Tuple[int, int],
        angle: float,
        text_mask: Optional[np.ndarray],
    ):
        try:
            from utils.bubble_shape import trace_bubble
        except Exception as error:  # module added with the layout round
            self.logger.warning("Bubble shape support unavailable: %s", error)
            return None
        if text_mask is not None and not np.any(text_mask):
            text_mask = None
        try:
            return trace_bubble(mask, page_size, angle, text_mask)
        except Exception as error:
            self.logger.warning("Bubble shape tracing failed: %s", error)
            return None

    def _partition_bubble(
        self, mask: np.ndarray, page_size: Tuple[int, int], anchors: np.ndarray
    ) -> Optional[List[np.ndarray]]:
        """Split a shared bubble into one cell per text member."""
        try:
            from utils.bubble_shape import partition_bubble
        except Exception as error:
            self.logger.warning("Bubble partition support unavailable: %s", error)
            return None
        try:
            return partition_bubble(mask, page_size, anchors)
        except Exception as error:
            self.logger.warning("Bubble partition failed: %s", error)
            return None

    # ── Geometry helpers ────────────────────────────────────────────────────

    @staticmethod
    def _clip_bbox(box: np.ndarray, width: int, height: int) -> Optional[List[int]]:
        if not np.isfinite(box).all():
            return None
        x1, y1 = np.maximum(np.floor(box[:2]), 0).astype(int)
        x2, y2 = np.minimum(np.ceil(box[2:]), [width, height]).astype(int)
        if x2 <= x1 or y2 <= y1:
            return None
        return [int(x1), int(y1), int(x2), int(y2)]

    @staticmethod
    def _bbox_from_mask(
        mask: np.ndarray,
        mask_scale: np.ndarray,
        width: int,
        height: int,
    ) -> Optional[List[int]]:
        y, x = np.nonzero(mask)
        if not len(x):
            return None
        scale_x = max(float(mask_scale[0]), 1e-6)
        scale_y = max(float(mask_scale[1]), 1e-6)
        x1 = max(0, int(math.floor(x.min() / scale_x)))
        y1 = max(0, int(math.floor(y.min() / scale_y)))
        x2 = min(width, int(math.ceil((x.max() + 1) / scale_x)))
        y2 = min(height, int(math.ceil((y.max() + 1) / scale_y)))
        if x2 <= x1 or y2 <= y1:
            return None
        return [x1, y1, x2, y2]

    @staticmethod
    def _mask_angle_for(
        mask: np.ndarray,
        page_bbox: List[int],
        mask_scale: np.ndarray,
        *,
        measure_size: bool = True,
    ) -> Tuple[float, bool, Optional[float]]:
        native_box = np.array(
            [
                page_bbox[0] * mask_scale[0],
                page_bbox[1] * mask_scale[1],
                page_bbox[2] * mask_scale[0],
                page_bbox[3] * mask_scale[1],
            ],
            dtype=np.float64,
        )
        angle, vertical, breadth = _mask_typography(
            mask, native_box, measure_size=measure_size
        )
        source_size = None
        if breadth is not None:
            scale = float(mask_scale[0] if vertical else mask_scale[1])
            if scale > 0:
                source_size = breadth / scale
        return angle, vertical, source_size

    def _mask_from_instances(
        self, instances: List[object], image_shape: Tuple[int, int]
    ) -> np.ndarray:
        """Project Koharu's text / SFX instance masks onto the page.

        The line detector only supplies rectangular boxes for OCR; filling
        those boxes would erase the segmentation shape, so the cleanup mask
        keeps the model's own instance contours.
        """
        import torch.nn.functional as F

        height, width = image_shape
        mask = np.zeros((height, width), np.uint8)
        for instance in instances:
            projected = F.interpolate(
                instance[None, None].float(),
                (height, width),
                mode="bilinear",
                align_corners=False,
            )[0, 0]
            mask[projected.numpy() > 0] = 255
        ksize = int(self.get_param_value("mask dilate size"))
        if ksize > 0:
            element = cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (2 * ksize + 1, 2 * ksize + 1), (ksize, ksize)
            )
            mask = cv2.dilate(mask, element)
        mask = dilate_mask(
            mask, int(self.get_param_value("extra mask dilation"))
        )
        return mask
