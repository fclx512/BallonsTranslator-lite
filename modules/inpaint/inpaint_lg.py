"""LGInpaint 图像修复模块（neavo LGInpaint-20270101，ONNX Runtime）。

面向「脏蒙版」的文字清除：上游给出的粗蒙版常见欠遮（残留描边/阴影/发光）、
过遮（误盖线稿）与错位，模型在 12px 方形包络内自己判断擦除与保留，线稿、
网点、UI 边框不丢。输入图像必须保持**未挖空**原样（模型靠蒙版内像素区分
误遮线稿），因此与 LaMa 的「先按 mask 清零」预处理不同；本模块不走 torch，
有 onnxruntime 即可跑，GPU 走 CUDA ExecutionProvider，CPU 也可用但慢。

下载清单与包描述按《模型文件管理_设计方案_存档》声明：两个字面量路径
（config.json + onnx/model.onnx），落盘在 ``data/models/lg_inpaint/``。
"""

from typing import List

import numpy as np

from modules.base import DEVICE_SELECTOR
from modules.inpaint.base import (
    InpainterBase,
    TextBlock,
    register_inpainter,
)
from utils.lg_models import inpaint_lg
from utils.onnx_session import create_session

_MODEL_PATH = "data/models/lg_inpaint/onnx/model.onnx"


@register_inpainter("lg_inpaint")
class LGInpaintInpainter(InpainterBase):
    """LGInpaint 脏蒙版容忍修复器（ONNX Runtime，GPU/CPU）。"""

    requires_packages = ["onnxruntime"]

    download_file_list = [
        {
            "url": "https://huggingface.co/neavo/LGInpaint-20270101/resolve/main/",
            "concatenate_url_filename": 1,
            "files": ["config.json", "onnx/model.onnx"],
            "save_files": [
                "data/models/lg_inpaint/config.json",
                "data/models/lg_inpaint/onnx/model.onnx",
            ],
            "sha256_pre_calculated": [
                "262053e461127feed807ed885c37dcaa23c6c74489eae67d64fcc436c509a778",
                "5cf4fb91a46ff706c195eb096015542c9b63fc625ef39e11569513734c1d2a59",
            ],
        },
    ]
    model_package = {
        "name": "LGInpaint",
        "dir": "data/models/lg_inpaint",
        "size_hint": "104 MB",
    }

    _load_model_keys = {"session"}

    params = {
        "device": DEVICE_SELECTOR(),
        "max size": {
            "type": "selector",
            "options": [1024, 1536, 2048, 3072],
            "value": 2048,
            "description": (
                "Largest crop side sent to the model; larger crops are "
                "resized down and blended back inside the 12px mask envelope."
            ),
        },
        "description": "LGInpaint: dirty-mask tolerant text removal (ONNX Runtime).",
    }

    def __init__(self, **params) -> None:
        super().__init__(**params)
        self.session = None
        self.max_side = int(self.params["max size"]["value"])

    def updateParam(self, param_key: str, param_content):
        super().updateParam(param_key, param_content)
        if param_key == "device":
            self.unload_model()
        elif param_key == "max size":
            self.max_side = int(self.get_param_value("max size"))

    def _load_model(self):
        import os.path as osp

        if not osp.isfile(_MODEL_PATH):
            raise FileNotFoundError(
                f"LGInpaint model not found: {_MODEL_PATH}. Download it from "
                "Settings > Models > Model files."
            )
        self.max_side = int(self.get_param_value("max size"))
        device = self.get_param_value("device")
        self.session = create_session(_MODEL_PATH, device=device, intra_op_threads=4)

    def _inpaint(
        self,
        img: np.ndarray,
        mask: np.ndarray,
        textblock_list: List[TextBlock] = None,
    ) -> np.ndarray:
        try:
            return inpaint_lg(self.session, img, mask, max_side=self.max_side)
        except Exception as error:
            # ORT CUDA OOM 没有统一异常类型：按消息粗判后退回 CPU 重试一次。
            if "memory" in str(error).lower() and self.get_param_value("device") == "cuda":
                self.logger.warning(
                    "LGInpaint failed on CUDA (%s); retrying on CPU", error
                )
                self.session = create_session(
                    _MODEL_PATH, device="cpu", intra_op_threads=4
                )
                return inpaint_lg(self.session, img, mask, max_side=self.max_side)
            raise

    def moveToDevice(self, device: str, precision: str = None):
        self.set_param_value("device", device)
        self.session = None

    def is_computational_intensive(self) -> bool:
        return True
