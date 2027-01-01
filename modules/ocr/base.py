from collections import OrderedDict
from typing import List, Union

import cv2
import numpy as np

from utils.registries import OCR
from utils.textblock import TextBlock

from ..base import (
    DEFAULT_DEVICE,  # noqa: F401 — re-exported for OCR modules
    DEVICE_SELECTOR,  # noqa: F401 — re-exported for OCR modules
    BaseModule,
)

register_OCR = OCR.register_module


class OCRBase(BaseModule):
    _postprocess_hooks = OrderedDict()
    _preprocess_hooks = OrderedDict()
    _line_only: bool = False

    def __init__(self, **params) -> None:
        super().__init__(**params)
        self.name = ""
        for key in OCR.module_dict:
            if OCR.module_dict[key] == self.__class__:
                self.name = key
                break

    def run_ocr(
        self, img: np.ndarray, blk_list: List[TextBlock] = None, *args, **kwargs
    ) -> Union[List[TextBlock], str]:

        if not self.all_model_loaded():
            self.load_model()

        if img.ndim == 3 and img.shape[-1] == 4:
            img = cv2.cvtColor(img, cv2.COLOR_RGBA2RGB)

        if blk_list is None:
            text = self.ocr_img(img)
            return text
        elif isinstance(blk_list, TextBlock):
            blk_list = [blk_list]

        for blk in blk_list:
            if self.name != "none_ocr":
                blk.text = []
                from utils.block_tags import clear_program_ocr_confidence_tag

                clear_program_ocr_confidence_tag(blk)

        self._ocr_blk_list(img, blk_list, *args, **kwargs)
        if self.name != "none_ocr":
            self._apply_text_anomaly_tags(blk_list)
        for callback_name, callback in self._postprocess_hooks.items():
            callback(textblocks=blk_list, img=img, ocr_module=self)

        return blk_list

    @staticmethod
    def _apply_text_anomaly_tags(blk_list: List[TextBlock]) -> None:
        """Merge model-independent OCR text anomaly reasons into the tag."""
        from utils.block_tags import apply_ocr_text_anomaly_tag
        from utils.ocr_quality import detect_ocr_text_anomalies

        for blk in blk_list:
            text = getattr(blk, "text", "")
            if isinstance(text, (list, tuple)):
                joined = chr(10).join(str(line or "") for line in text)
            else:
                joined = str(text or "")
            apply_ocr_text_anomaly_tag(blk, detect_ocr_text_anomalies(joined))

    def _ocr_blk_list(
        self, img: np.ndarray, blk_list: List[TextBlock], *args, **kwargs
    ) -> None:
        raise NotImplementedError

    def ocr_img(self, img: np.ndarray) -> str:
        raise NotImplementedError
