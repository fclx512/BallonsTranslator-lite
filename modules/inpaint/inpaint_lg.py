"""LGInpaint-20270101-v2 local text-removal inpainting (ONNX Runtime).

A compact 104 MB FFC-ResNet inpainting model tailored to coarse masks from
automated text detection: under-masking (residual strokes, shadows, glows)
and over-masking (line art, screentones, UI borders) are both tolerated.
The ONNX graph already gates its output to a 12 px square L-infinity envelope
around the supplied mask; pixels outside that envelope stay identical to the
input image.  CPU-only via ONNX Runtime; no torch dependency.
"""

from __future__ import annotations

import math
from typing import List

import cv2
import numpy as np

from .base import InpainterBase, TextBlock, register_inpainter

MODEL_DIR = "data/models/lg_inpaint_20270101_v2"
MODEL_PATH = MODEL_DIR + "/model.onnx"
CONFIG_PATH = MODEL_DIR + "/config.json"

_MAX_PIXELS = 768 * 768
_MAX_EDGE = 1280
_STRIDE = 64
_ENVELOPE_RADIUS = 12


@register_inpainter("lg_inpaint")
class LGInpaint(InpainterBase):
    """Dirty-mask tolerant text-removal inpainting, CPU friendly."""

    requires_packages = ["onnxruntime"]
    background_download_only = True

    model_package = {
        "name": "LGInpaint 20270101-v2",
        "dir": MODEL_DIR,
        "size_hint": "104 MB",
    }
    download_file_list = [
        {
            "url": "https://huggingface.co/neavo/LGInpaint-20270101-v2/resolve/07d31b04f5a0c4d6ee266f87cca33ad8974977a7/onnx/model.onnx",
            "files": MODEL_PATH,
            "sha256_pre_calculated": "bef41b7755b86924199352e19ec3b3f5f8ba72c7e8b532a15449422fe62eeeb7",
        },
        {
            "url": "https://huggingface.co/neavo/LGInpaint-20270101-v2/resolve/07d31b04f5a0c4d6ee266f87cca33ad8974977a7/config.json",
            "files": CONFIG_PATH,
            "sha256_pre_calculated": "38c94bf7e0184122b0ac6cb1bfb60e6e26462b4c28262266861ad0c937129e12",
        },
    ]
    _load_model_keys = {"model"}

    params = {
        "description": (
            "LGInpaint text-removal model (102 MB ONNX, CPU). Tolerates coarse "
            "masks and preserves pixels more than 12 px outside the mask."
        ),
    }

    def __init__(self, **params) -> None:
        super().__init__(**params)
        self.model = None

    def _load_model(self) -> None:
        if self.model is not None:
            return
        from utils.lg_onnx import create_session

        self.model = create_session(MODEL_PATH)

    def _inpaint(
        self, img: np.ndarray, mask: np.ndarray, textblock_list: List[TextBlock] = None
    ) -> np.ndarray:
        if mask is None or not np.any(np.asarray(mask) > 0):
            return img.copy()
        rgb = np.ascontiguousarray(img[:, :, :3])
        height, width = rgb.shape[:2]
        scale = min(
            1.0,
            _MAX_EDGE / max(height, width),
            math.sqrt(_MAX_PIXELS / max(1, height * width)),
        )
        new_h = max(1, round(height * scale))
        new_w = max(1, round(width * scale))
        if (new_h, new_w) == (height, width):
            resized = rgb
            scaled_mask = (np.asarray(mask) > 0).astype(np.float32)
        else:
            resized = cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_AREA)
            scaled_mask = cv2.resize(
                (np.asarray(mask) > 0).astype(np.float32),
                (new_w, new_h),
                interpolation=cv2.INTER_AREA,
            )
            scaled_mask = (scaled_mask > 0.5).astype(np.float32)

        img_norm = resized.astype(np.float32) / 255.0
        img_pad, sh, sw = _pad(img_norm, _STRIDE)
        mask_pad, _, _ = _pad(scaled_mask, _STRIDE)
        tensor_img = np.ascontiguousarray(
            img_pad.transpose(2, 0, 1)[None].astype(np.float32)
        )
        tensor_mask = np.ascontiguousarray(mask_pad[None, None].astype(np.float32))
        output = self.model.run(
            ["inpainted"], {"image": tensor_img, "mask": tensor_mask}
        )[0]
        pred = np.clip(
            output[0, :, :sh, :sw].transpose(1, 2, 0) * 255.0 + 0.5, 0, 255
        ).astype(np.uint8)

        native = (new_h, new_w) == (height, width)
        if native:
            pred_full = pred
        else:
            direct = cv2.resize(pred, (width, height), interpolation=cv2.INTER_LINEAR)
            low_rgb = (img_norm * 255.0).astype(np.float32)
            delta = cv2.resize(
                pred.astype(np.float32) - low_rgb,
                (width, height),
                interpolation=cv2.INTER_LINEAR,
            )
            ring = rgb.astype(np.float32) + delta
            full_mask = (np.asarray(mask) > 0).astype(np.float32)
            pred_full = np.where(
                full_mask[:, :, None] > 0, direct.astype(np.float32), ring
            )

        kernel = cv2.getStructuringElement(
            cv2.MORPH_RECT, (2 * _ENVELOPE_RADIUS + 1, 2 * _ENVELOPE_RADIUS + 1)
        )
        envelope = (
            cv2.dilate((np.asarray(mask) > 0).astype(np.uint8), kernel) > 0
        )
        result = rgb.copy()
        result[envelope] = np.clip(
            np.round(pred_full[envelope]), 0, 255
        ).astype(np.uint8)
        if img.ndim == 3 and img.shape[2] == 4:
            result = np.concatenate([result, img[:, :, 3:4]], axis=2)
        return result

    def moveToDevice(self, device: str, precision: str = None):
        pass


def _pad(array: np.ndarray, stride: int):
    height, width = array.shape[:2]
    pad_bottom = (-height) % stride
    pad_right = (-width) % stride
    if pad_bottom == 0 and pad_right == 0:
        return array, height, width
    mode = "reflect" if array.ndim == 3 else "constant"
    pad_width = ((0, pad_bottom), (0, pad_right)) + ((0, 0),) * (array.ndim - 2)
    if mode == "reflect" and (height <= pad_bottom or width <= pad_right):
        padded = np.pad(array, pad_width, mode="edge")
    else:
        padded = np.pad(
            array,
            pad_width,
            mode=mode,
            **({} if mode == "reflect" else {"constant_values": 0.0}),
        )
    return padded, height, width
