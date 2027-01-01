"""LG Layout 版式检测器（LGLayout + LGTextMask，ONNX Runtime）。

两段式：
1. ``LGLayout-20270101`` 整页给出 ``bubble``（带实例掩膜）/ ``block`` /
   ``panel`` 容器；bubble / block 再裁块交给行级检测器（``ysgyolo`` /
   ``ppocrv6_onnx`` / ``none``）恢复每行框，合并为单个 ``TextBlock``。
   bubble 的掩膜经 ``utils/bubble_shape.py::trace_bubble`` 存成可编辑
   ``BubbleShape``，供气泡自动排版使用。
2. ``LGTextMask-20270101`` 对每个最终块（局部 RGB + 行框填充的粗选区）给出
   ``erase`` / ``core`` / ``stroke`` 概率与方向：
   - ``erase``（阈值 0.42）用作整页擦除掩膜，连阴影/发光/注音一起覆盖；
   - ``core`` 概率按模型卡阈值采样中位色，写入块前景色 ``fg_colors``；
   - 行级检测器缺位时，用方向输出兜底区域块的方向与倾角。

这个检测器是纯 ONNX 栈（无 torch / ultralytics 也能跑；默认行检测器仍可选
ysgyolo/ppocrv6），不预测阅读顺序，只输出容器与块，排序沿用 ``sort_regions``。
"""

import math
from copy import deepcopy
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from modules.base import DEVICE_SELECTOR
from modules.textdetector.base import (
    ProjImgTrans,
    TextBlock,
    TextDetectorBase,
    register_textdetectors,
)
from utils.lg_models import (
    LAYOUT_THRESHOLDS,
    make_erase_mask,
    predict_layout,
    predict_text_mask,
    resolve_bubble_masks,
    sample_text_colors,
)
from utils.onnx_session import create_session
from utils.textblock import examine_textblk, sort_regions

_MODEL_PATH = "data/models/lg_layout/onnx/model.onnx"
_TEXTMASK_PATH = "data/models/lg_layout/text_mask/model.onnx"

_LG_LAYOUT_DOWNLOAD_FILE_LIST = [
    {
        "url": "https://huggingface.co/neavo/LGLayout-20270101/resolve/main/",
        "concatenate_url_filename": 1,
        "files": ["config.json", "onnx/model.onnx"],
        "save_files": [
            "data/models/lg_layout/config.json",
            "data/models/lg_layout/onnx/model.onnx",
        ],
        "sha256_pre_calculated": [
            "df1b7a8aa752c8923f053ed0e603d6dfa026a8cda15eb3011c2d2277cb335189",
            "7542efffea9e70769b5eebcd3ba70b35c0bc95ff634d1e87bdce3e5472209984",
        ],
    },
]

_LG_TEXTMASK_DOWNLOAD_FILE_LIST = [
    {
        "url": "https://huggingface.co/neavo/LGTextMask-20270101/resolve/main/",
        "concatenate_url_filename": 1,
        "files": ["config.json", "onnx/model.onnx"],
        "save_files": [
            "data/models/lg_layout/text_mask/config.json",
            "data/models/lg_layout/text_mask/model.onnx",
        ],
        "sha256_pre_calculated": [
            "a3b15b5fcd5c84f1b4e85c25a56cef8fcdcada71196ed1e438c85529af2a29ca",
            "04684b3fbbe2bf8241f1cbdc7fc58b33be4d4f27a0f60525a8af0dc679c695cd",
        ],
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


def _bbox_ints(box) -> Optional[List[int]]:
    x1, y1, x2, y2 = [int(round(float(v))) for v in box]
    if x2 <= x1 or y2 <= y1:
        return None
    return [x1, y1, x2, y2]


@register_textdetectors("lg_layout")
class LGLayoutDetector(TextDetectorBase):
    """LGLayout page containers + optional line detector + LGTextMask."""

    requires_packages = ["onnxruntime", "ultralytics>=8.4.0"]

    download_file_list = (
        _LG_LAYOUT_DOWNLOAD_FILE_LIST
        + _LG_TEXTMASK_DOWNLOAD_FILE_LIST
        + deepcopy(_YSGYOLO_DOWNLOAD_FILE_LIST)
        + deepcopy(_PPOCRV6_DOWNLOAD_FILE_LIST)
    )
    model_package = {
        "name": "LG Layout + TextMask",
        "dir": "data/models/lg_layout",
        "size_hint": "72 MB",
    }

    _load_model_keys = {"layout_session", "text_mask_session"}

    params = {
        "model path": {
            "type": "selector",
            "options": ["data/models/lg_layout/onnx/model.onnx"],
            "value": "data/models/lg_layout/onnx/model.onnx",
            "editable": True,
            "path_selector": True,
            "path_filter": "*.onnx",
            "size": "median",
            "display_name": "Model path",
            "description": "LGLayout ONNX weights. LGTextMask is loaded from data/models/lg_layout/text_mask/model.onnx.",
        },
        "device": {
            **DEVICE_SELECTOR(not_supported=["xpu", "mps", "privateuseone"]),
            "display_name": "Device",
        },
        "bubble threshold": {
            "value": 0.35,
            "display_name": "Bubble threshold",
            "description": "Minimum confidence for speech bubbles, from 0 to 1.",
        },
        "block threshold": {
            "value": 0.35,
            "display_name": "Block threshold",
            "description": "Minimum confidence for unframed text blocks, from 0 to 1.",
        },
        "line detector": {
            "type": "selector",
            "options": ["ysgyolo", "ppocrv6_onnx", "none"],
            "value": "ysgyolo",
            "display_name": "Line detector",
            "description": "Line-level detector run on each container crop; none emits one region-level block per container.",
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
            "description": "Pixels added around a container before cropping for lines.",
        },
        "font size multiplier": {
            "type": "line_editor",
            "value": 1.0,
            "display_name": "Font size multiplier",
            "description": "Scale factor applied to detected line font sizes.",
        },
        "mask dilate size": {
            "type": "line_editor",
            "value": 2,
            "display_name": "Mask expansion size",
            "description": "Final dilation kernel radius applied to the erase mask.",
        },
        "refine mask with text mask": {
            "type": "checkbox",
            "value": True,
            "display_name": "Refine mask with TextMask",
            "description": "Use LGTextMask erase probabilities (shadow, glow and ruby included) as the page erase mask instead of block polygons.",
        },
        "extract colors": {
            "type": "checkbox",
            "value": True,
            "display_name": "Extract colors",
            "description": "Extract per-block fill colors from LGTextMask core probabilities.",
        },
        "description": (
            "LGLayout detects bubbles, blocks and panels; LGTextMask refines "
            "erase masks, orientations and font colors."
        ),
    }

    def __init__(self, **params) -> None:
        self.params = deepcopy(self.params)
        super().__init__(**params)
        self.layout_session = None
        self.text_mask_session = None
        self.line_detector = None

    # ── Parameter updates / model lifecycle ─────────────────────────────────

    def updateParam(self, param_key: str, param_content) -> None:
        super().updateParam(param_key, param_content)
        if param_key in {"model path", "device"}:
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
        device = self.get_param_value("device")
        layout_path = Path(self.get_param_value("model path"))
        text_mask_path = Path(_TEXTMASK_PATH)
        for path, label in ((layout_path, "LGLayout"), (text_mask_path, "LGTextMask")):
            if not path.is_file():
                raise FileNotFoundError(
                    f"{label} model not found: {path}. Select the default path and "
                    "reload, or download it from Settings > Models > Model files."
                )
        # 单会话：LGTextMask 由封装固定为方形输入（不在会话里动态换形状），
        # LGLayout 每页一次；不再多开会话池（多个 ORT CUDA 会话会吃显存，
        # 实测在 12GB 机器上把 GPU 驱动顶到 TDR 0x116 重启）。
        self.layout_session = create_session(str(layout_path), device=device)
        self.text_mask_session = create_session(str(text_mask_path), device=device)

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
                    "mask dilate size": 0,
                },
            )
        elif name == "ppocrv6_onnx":
            from .detector_paddlev6 import PPOCRv6Detector

            self.line_detector = PPOCRv6Detector(device=device)
        else:
            raise ValueError(f"Unknown LG line detector: {name}")
        return self.line_detector

    # ── Detection ───────────────────────────────────────────────────────────

    def _detect(
        self, img: np.ndarray, proj: Optional[ProjImgTrans] = None
    ) -> Tuple[np.ndarray, List[TextBlock]]:
        if (
            img.ndim != 3
            or img.shape[2] != 3
            or img.dtype != np.uint8
            or not all(img.shape[:2])
        ):
            raise ValueError("LG expects a non-empty RGB uint8 image")
        height, width = img.shape[:2]
        thresholds = {
            0: float(self.get_param_value("bubble threshold")),
            1: float(self.get_param_value("block threshold")),
            2: LAYOUT_THRESHOLDS[2],
        }
        detections = predict_layout(
            self.layout_session, img, thresholds=thresholds, max_edge=1024
        )
        resolve_bubble_masks(detections, (height, width))
        containers = [d for d in detections if int(d["class_id"]) in (0, 1)]

        palette = getattr(proj, "fg_palette", None) if proj is not None else None
        blocks: List[Tuple[TextBlock, Optional[Dict[str, object]], bool]] = []
        for det in containers:
            try:
                built = self._container_to_block(det, img)
            except Exception as error:  # one bad container must not kill the page
                self.logger.warning("LG container failed: %s", error)
                continue
            if built is not None:
                blocks.append(built)

        page_mask = np.zeros((height, width), np.uint8)
        refine_mask = bool(self.get_param_value("refine mask with text mask"))
        extract_colors = self._color_extract_enabled()
        final_blocks: List[TextBlock] = []
        for block, container, is_region in blocks:
            erase_placed = None
            if self.text_mask_session is not None and (refine_mask or extract_colors):
                try:
                    erase_placed, textmask = self._text_mask_for_block(
                        block, img, palette if extract_colors else None
                    )
                except Exception as error:
                    self.logger.warning("LGTextMask failed: %s", error)
                    erase_placed, textmask = None, None
                if textmask is not None and is_region and container is not None:
                    self._apply_region_orientation(
                        block, textmask, container.get("box_xyxy"), width, height
                    )
            if refine_mask and erase_placed is not None:
                page_mask = cv2.bitwise_or(page_mask, erase_placed)
            else:
                self._paint_block_mask(page_mask, block)
            final_blocks.append(block)

        ksize = int(self.get_param_value("mask dilate size"))
        if ksize > 0:
            element = cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (2 * ksize + 1, 2 * ksize + 1), (ksize, ksize)
            )
            page_mask = cv2.dilate(page_mask, element)

        final_blocks = sort_regions(final_blocks)
        return page_mask, final_blocks

    # ── Container → TextBlock ───────────────────────────────────────────────

    def _container_to_block(
        self, det: Dict[str, object], img: np.ndarray
    ) -> Optional[Tuple[TextBlock, Optional[Dict[str, object]], bool]]:
        height, width = img.shape[:2]
        bbox = _bbox_ints(det["box_xyxy"])
        if bbox is None:
            return None
        x1, y1, x2, y2 = bbox
        padding = max(0, int(self.get_param_value("bubble padding")))
        cx1 = max(0, x1 - padding)
        cy1 = max(0, y1 - padding)
        cx2 = min(width, x2 + padding)
        cy2 = min(height, y2 + padding)

        line_blocks: List[TextBlock] = []
        if cx2 > cx1 and cy2 > cy1:
            try:
                detector = self._ensure_line_detector()
            except Exception as error:
                self.logger.warning("LG line detector unavailable: %s", error)
                detector = None
            if detector is not None:
                crop = img[cy1:cy2, cx1:cx2]
                try:
                    _, line_blocks = detector.detect(crop, None)
                except Exception as error:
                    self.logger.warning("LG line detector failed: %s", error)
                    line_blocks = []

        block = None
        if line_blocks:
            block = self._merge_line_blocks(line_blocks, cx1, cy1, width, height)
        is_region = block is None
        if is_region:
            block = self._region_block(bbox, det, width, height)

        if int(det["class_id"]) == 0 and det.get("binary_mask") is not None:
            shape = self._trace_bubble(det["binary_mask"], (height, width), block)
            block.bubble_shape = shape
            block.bubble_layout = shape is not None
        else:
            block.bubble_shape = None
            block.bubble_layout = False
        block.label = "text"
        return block, det, is_region

    def _merge_line_blocks(
        self,
        line_blocks: List[TextBlock],
        x_offset: int,
        y_offset: int,
        width: int,
        height: int,
    ) -> Optional[TextBlock]:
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
        block.xyxy = [int(v) for v in block.xyxy]
        examine_textblk(block, width, height)
        block.xyxy = [int(v) for v in block.xyxy]
        multiplier = float(self.get_param_value("font size multiplier"))
        block.font_size = float(block.font_size) * multiplier
        block._detected_font_size = block.font_size
        return block

    def _region_block(
        self,
        bbox: List[int],
        det: Dict[str, object],
        width: int,
        height: int,
    ) -> TextBlock:
        x1, y1, x2, y2 = bbox
        block = TextBlock(xyxy=[x1, y1, x2, y2], label="text")
        block.set_lines_by_xywh([x1, y1, x2 - x1, y2 - y1], angle=0)
        block.src_is_vertical = bool(y2 - y1 > x2 - x1)
        block.vertical = block.src_is_vertical
        examine_textblk(block, width, height)
        multiplier = float(self.get_param_value("font size multiplier"))
        block.font_size = max(1.0, min(x2 - x1, y2 - y1) * 0.25) * multiplier
        block._detected_font_size = -1
        return block

    def _apply_region_orientation(
        self,
        block: TextBlock,
        textmask: Dict[str, object],
        box,
        width: int,
        height: int,
    ) -> None:
        """区域级块用 LGTextMask 方向输出补竖排与倾角（行级块保持行框口径）。

        ``angle_deg`` 是相对块主轴（竖排为竖轴 / 横排为横轴）的夹角：横排时
        ``set_lines_by_xywh`` 取 ``-angle`` 才得到与模型同向的顺时针倾角；
        竖排时需取 ``+angle``（长轴由竖直转向右下）。``examine_textblk`` 会
        按实际多边形反算 ``block.angle``，无需再手写。
        """
        if box is None:
            return
        x1, y1, x2, y2 = [int(round(float(v))) for v in box]
        angle = float(textmask.get("angle_deg", 0.0))
        if abs(angle) < 0.5:
            angle = 0.0
        vertical = bool(textmask.get("is_vertical", False))
        rotation = angle if vertical else -angle
        block.set_lines_by_xywh([x1, y1, x2 - x1, y2 - y1], angle=rotation)
        block.src_is_vertical = vertical
        block.vertical = vertical
        examine_textblk(block, width, height)
        block.xyxy = [int(v) for v in block.xyxy]

    def _trace_bubble(
        self, mask: np.ndarray, page_size: Tuple[int, int], block: TextBlock
    ):
        try:
            from utils.bubble_shape import trace_bubble

            text_mask = None
            if block.lines:
                text_mask = np.zeros(mask.shape[:2], np.uint8)
                for line in np.asarray(block.lines, dtype=np.int32):
                    cv2.fillPoly(text_mask, [line.reshape(-1, 2)], 255)
            return trace_bubble(mask, page_size, getattr(block, "angle", 0), text_mask)
        except Exception as error:
            self.logger.warning("LG bubble shape tracing failed: %s", error)
            return None

    # ── LGTextMask per-block pass ───────────────────────────────────────────

    def _text_mask_for_block(
        self,
        block: TextBlock,
        img: np.ndarray,
        palette=None,
    ) -> Tuple[Optional[np.ndarray], Optional[Dict[str, object]]]:
        """裁块 + 行框拟合选区 → TextMask；回贴 erase 掩膜、写入前景色。"""
        height, width = img.shape[:2]
        bx1, by1, bx2, by2 = [int(round(float(v))) for v in block.xyxy]
        bx1, by1 = max(0, bx1), max(0, by1)
        bx2, by2 = min(width, bx2), min(height, by2)
        if bx2 <= bx1 or by2 <= by1:
            return None, None
        pad = max(16, min(64, int(0.15 * max(bx2 - bx1, by2 - by1))))
        x1, y1 = max(0, bx1 - pad), max(0, by1 - pad)
        x2, y2 = min(width, bx2 + pad), min(height, by2 + pad)
        crop = img[y1:y2, x1:x2]
        prompt = np.zeros(crop.shape[:2], np.uint8)
        if block.lines:
            for line in block.lines:
                points = np.asarray(line, dtype=np.float64).reshape(-1, 2)
                points = np.round(points - [x1, y1]).astype(np.int32)
                cv2.fillPoly(prompt, [points.reshape(-1, 1, 2)], 255)
        if not prompt.any():
            cv2.rectangle(prompt, (bx1 - x1, by1 - y1), (bx2 - x1 - 1, by2 - y1 - 1), 255, -1)

        textmask = predict_text_mask(self.text_mask_session, crop, prompt)
        erase = make_erase_mask(textmask["erase_prob"])
        placed = None
        if erase.any():
            placed = np.zeros((height, width), np.uint8)
            placed[y1:y2, x1:x2] = erase
        if self._color_extract_enabled():
            colors = sample_text_colors(
                crop, textmask["core_prob"], textmask["stroke_prob"]
            )
            core = colors.get("fill_rgb")
            if core is not None:
                if palette:
                    try:
                        from utils.color_extract import _snap_to_palette

                        snapped = _snap_to_palette(core, palette)
                        if snapped is not None:
                            core = snapped
                    except Exception:
                        pass
                block.fg_colors = core
        return placed, textmask

    @staticmethod
    def _paint_block_mask(page_mask: np.ndarray, block: TextBlock) -> None:
        if block.lines:
            for line in np.asarray(block.lines, dtype=np.int32):
                cv2.fillPoly(page_mask, [line.reshape(-1, 2)], 255)
        else:
            x1, y1, x2, y2 = [int(round(float(v))) for v in block.xyxy]
            cv2.rectangle(page_mask, (x1, y1), (x2, y2), 255, -1)
