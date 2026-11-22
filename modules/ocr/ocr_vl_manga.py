"""Shared local PaddleOCR-VL recognition base (recognition-only generative VLM).

Concrete checkpoints subclass :class:`PaddleOCRVLBase` and declare their own
``params``, ``model_package``, ``download_file_list`` and dependency range.
This module is intentionally not registered; the file path stays because
documentation and probes link here.

The model runs on the project's existing PyTorch runtime (PaddlePaddle and a
server are not required) and decodes detector-provided blocks
autoregressively. It is a quality-first recognizer, not the default engine.

Implementation notes:

1. **Whole-block crop, never line by line.** The model is trained on whole
   text-region crops; feeding all lines/columns of a block together lets it use
   its own reading order. The crop is the axis-aligned bounding range of the
   block's ``lines`` vertices (``utils/block_geometry.py::poly_bands``, same
   convention as region re-detection). Do **not** rectify or resample: the
   training crops are axis-aligned, and resampling only adds halftone
   distortion. Also do **not** use
   ``utils/textblock.py::TextBlock.get_transformed_region`` — that one is for
   rendering and would turn vertical text horizontal, while vertical crops must
   keep their original orientation. Feeding a whole page is not viable (dense
   pages lose lines and the output carries no coordinates), so detection must
   come from this project's detectors; this module only recognizes.
2. **``use_cache`` must be passed explicitly as True.** The checkpoint config
   and generation_config both hardcode ``use_cache: false`` (a training-side
   habit); without the override autoregressive decoding skips the KV cache and
   becomes several times slower. Both official inference scripts pass True.
3. **``dtype`` follows device capability**: Ampere and newer (CC>=8) use bf16
   (the weights are bf16), older GPUs use fp16, CPU uses fp32.
4. **No confidence tags.** A generative model exposes only token probabilities,
   not a trustworthy score, so ``utils/block_tags.py::apply_ocr_confidence_tag``
   is not enabled for these engines.
5. **Large checkpoints belong to the background downloader.** Subclasses that
   ship GB-scale weights should set ``background_download_only = True`` and
   declare ``model_package`` plus ``download_file_list`` so the Models page can
   acquire them instead of blocking the UI during ``load_model``.
6. **The processor must receive ``add_prefix_space=None``** (see the long
   comment in ``_load_model``): a repository ``tokenizer_config.json`` with
   ``add_prefix_space: false`` pushes ``LlamaTokenizerFast`` toward the slow
   conversion path, which fails with ``Cannot instantiate this tokenizer from a
   slow version`` when sentencepiece is absent. Both token-id paths were
   measured equivalent, so no sentencepiece dependency is needed. Re-run
   ``scripts/probes/ocr_vl_tokenizer.py`` if weights change.
7. **The processor upscales small crops to ``min_pixels``** (about 384x384)
   before encoding, so a tiny sound-effect box is not much cheaper than a full
   bubble; do not estimate cost by pixel area.
8. **Known error types** (per the checkpoint authors): full-width/half-width
   mixing (``！？`` vs ``!?``) and CJK radical variants (``⼈`` vs ``人``). Prefer
   letting the LLM translation absorb these; NFKC pre-normalization would also
   convert full-width alphanumerics.

Transformers compatibility: with 5.1+ the native
``PaddleOCRVLForConditionalGeneration`` class is used (no trust_remote_code and
no 4.x mask shim). With 4.57.x the loader falls back to
``AutoModelForCausalLM`` + ``trust_remote_code`` and subclasses may adapt the
official mask keyword in ``_prepare_loaded_model``.
"""

import inspect
import os.path as osp
from typing import List

import numpy as np

from modules.base import BF16_SUPPORTED
from modules.ocr.base import OCRBase, TextBlock


class PaddleOCRVLBase(OCRBase):
    _load_model_keys = {"model", "processor"}

    def __init__(self, **params):
        super().__init__(**params)
        self.model = None
        self.processor = None
        # True when loaded through the native Transformers 5 classes; the
        # 4.x remote-code fallback leaves this False.
        self._native_transformers = False

    @property
    def _model_name(self) -> str:
        package = self.model_package or {}
        return package.get("name", type(self).__name__)

    # ── Device / dtype ──────────────────────────────────────────────────

    def _resolve_device(self) -> str:
        device = self.get_param_value("device")
        try:
            import torch

            if device.startswith("cuda") and not torch.cuda.is_available():
                self.logger.warning(
                    "CUDA was selected but is not available — falling back to CPU. "
                    "This model decodes autoregressively and is impractically slow "
                    "on CPU."
                )
                return "cpu"
        except ImportError:
            return "cpu"
        return device

    def _resolve_dtype(self, device: str):
        import torch

        if device.startswith("cuda"):
            # Weights are bf16; pre-Ampere cards (CC<8) have no native bf16
            return torch.bfloat16 if BF16_SUPPORTED else torch.float16
        if device == "mps":
            return torch.bfloat16 if BF16_SUPPORTED else torch.float32
        return torch.float32

    # ── Model lifecycle ─────────────────────────────────────────────────

    def _load_model(self):
        """Load weights and processor from the local package (offline)."""
        try:
            import torch  # noqa: F401 - validate the optional runtime before loading
            from transformers import AutoProcessor
        except ImportError as e:
            raise RuntimeError(
                "This OCR module needs the 'transformers' package. "
                "Install the version range declared in requires_packages."
            ) from e

        model_dir = osp.abspath(self.model_package["dir"])
        if not osp.isdir(model_dir):
            # The normal path already filtered this in BaseModule._ensure_model_files
            raise FileNotFoundError(f"Model directory not found: {model_dir}")

        device = self._resolve_device()
        dtype = self._resolve_dtype(device)

        try:
            from transformers import PaddleOCRVLForConditionalGeneration
        except ImportError:
            PaddleOCRVLForConditionalGeneration = None

        if PaddleOCRVLForConditionalGeneration is not None:
            # Transformers 5 ships the model natively: no trust_remote_code and
            # no 4.x mask compatibility shim.
            model = PaddleOCRVLForConditionalGeneration.from_pretrained(
                model_dir,
                # This checkpoint keeps its output head separate from the
                # token embeddings.
                tie_word_embeddings=False,
                dtype=dtype,
                local_files_only=True,
            )
            model_root = getattr(model, "model", None)
            embeddings = getattr(
                getattr(getattr(model_root, "visual", None), "vision_model", None),
                "embeddings",
                None,
            )
            if embeddings is not None and hasattr(
                embeddings, "interpolation_align_corners"
            ):
                # Transformers 5 changed the checkpoint's position-interpolation
                # default.
                embeddings.interpolation_align_corners = False
            self.model = model.to(device).eval()
            self._native_transformers = True
        else:
            from transformers import AutoModelForCausalLM

            self.model = (
                AutoModelForCausalLM.from_pretrained(
                    model_dir,
                    trust_remote_code=True,
                    dtype=dtype,
                    attn_implementation="sdpa",
                    local_files_only=True,
                )
                .to(device)
                .eval()
            )
            self._native_transformers = False
            self._prepare_loaded_model()
        # add_prefix_space=None is **required**, not optional tuning:
        # a repository tokenizer_config.json with ``add_prefix_space: false``
        # makes transformers' LlamaTokenizerFast overwrite from_slow=True (it
        # assumes the fast backend cannot change prefix spacing afterwards) and
        # skip the bundled tokenizer.json in favour of sentencepiece, which then
        # raises "Cannot instantiate this tokenizer from a slow version…" when
        # absent. This tokenizer.json has a null pre_tokenizer (where
        # add_prefix_space does not apply), and both paths were measured to
        # produce identical token ids (17/17 samples, 101314-entry vocabulary,
        # identical chat-template tokens). Passing None suppresses from_slow,
        # matches the author's path and drops a sentencepiece dependency. Re-run
        # scripts/probes/ocr_vl_tokenizer.py if weights change.
        self.processor = AutoProcessor.from_pretrained(
            model_dir,
            trust_remote_code=True,
            use_fast=True,
            add_prefix_space=None,
            local_files_only=True,
        )
        # Batched generation must pad on the left (right padding + greedy
        # decoding leaks tokens across samples).
        tokenizer = getattr(self.processor, "tokenizer", None)
        if tokenizer is not None:
            tokenizer.padding_side = "left"
        self._device = device
        self.logger.info(f"{self._model_name} loaded on {device} ({dtype}).")

    def _prepare_loaded_model(self):
        """Hook for model-specific compatibility before processor loading."""

    def unload_model(self, empty_cache=False):
        self.model = None
        self.processor = None
        return super().unload_model(empty_cache=empty_cache)

    # ── Cropping ────────────────────────────────────────────────────────

    @staticmethod
    def crop_block(img: np.ndarray, blk: TextBlock):
        """Axis-aligned bounding crop of a block (RGB ndarray), or ``None``.

        Uses the ``lines`` vertices rather than ``xyxy``: they differ for
        rotated boxes, and detector DB quads were measured tilted 11.9°~16.7°
        (see the ``utils/block_geometry.py`` module docstring).
        """
        from utils.block_geometry import poly_bands

        bands = poly_bands(blk)
        if bands is None:
            return None
        h, w = img.shape[:2]
        x1 = max(0, min(int(bands[0]), w - 1))
        y1 = max(0, min(int(bands[1]), h - 1))
        x2 = max(0, min(int(bands[2]), w))
        y2 = max(0, min(int(bands[3]), h))
        if x2 - x1 <= 0 or y2 - y1 <= 0:
            return None
        # Plain slicing = no resampling, preserving halftones and thin strokes
        return img[y1:y2, x1:x2]

    # ── Inference ───────────────────────────────────────────────────────

    def _run_batch(self, images: List[np.ndarray]) -> List[str]:
        """Generate once for a batch of crops; return lines per block."""
        import torch
        from PIL import Image

        device = getattr(self, "_device", None) or self._resolve_device()
        pil_images = [
            Image.fromarray(np.ascontiguousarray(crop)).convert("RGB")
            for crop in images
        ]
        messages = [
            [
                {"role": "user", "content": [
                    {"type": "image", "image": pil_image},
                    {"type": "text", "text": "OCR:"},
                ]}
            ]
            for pil_image in pil_images
        ]
        texts = [
            self.processor.apply_chat_template(
                message,
                tokenize=False,
                add_generation_prompt=True,
            )
            for message in messages
        ]
        inputs = self.processor(
            text=texts, images=pil_images, return_tensors="pt"
        )
        inputs = {
            key: (value.to(device) if isinstance(value, torch.Tensor) else value)
            for key, value in inputs.items()
        }
        # Native Transformers 5 models need modality ids to preserve the
        # image's spatial positions; older remote-code models do not accept it.
        if "mm_token_type_ids" in inspect.signature(self.model.forward).parameters:
            inputs["mm_token_type_ids"] = (
                inputs["input_ids"] == self.model.config.image_token_id
            ).long()
        prompt_len = inputs["input_ids"].shape[1]

        with torch.inference_mode():
            output = self.model.generate(
                **inputs,
                max_new_tokens=int(self.get_param_value("max_new_tokens")),
                do_sample=False,        # greedy
                use_cache=True,         # required: config hardcodes false
            )
        decoded = self.processor.batch_decode(
            output[:, prompt_len:], skip_special_tokens=True
        )

        results = []
        for text in decoded:
            lines = [line.strip() for line in (text or "").splitlines()]
            results.append([line for line in lines if line])
        return results

    def _ocr_blk_list(
        self, img: np.ndarray, blk_list: List[TextBlock], *args, **kwargs
    ):
        if not blk_list:
            return
        if not self.all_model_loaded():
            self.load_model()

        crops: list[np.ndarray] = []
        crop_to_blk: list[int] = []
        for blk_idx, blk in enumerate(blk_list):
            crop = self.crop_block(img, blk)
            if crop is None:
                self.logger.warning(
                    f"Block {blk_idx} has no usable quadrilateral, skipped."
                )
                continue
            crops.append(crop)
            crop_to_blk.append(blk_idx)
        if not crops:
            return

        batch_size = max(1, int(self.get_param_value("batch_size")))
        for start in range(0, len(crops), batch_size):
            chunk = crops[start : start + batch_size]
            chunk_idx = crop_to_blk[start : start + batch_size]
            try:
                texts = self._run_batch(chunk)
            except Exception as e:
                # One failed chunk should not take down the whole page
                self.logger.error(
                    f"{self._model_name} inference failed for blocks {chunk_idx}: {e}"
                )
                continue
            for blk_idx, lines in zip(chunk_idx, texts):
                if lines:
                    blk_list[blk_idx].text = lines

    def ocr_img(self, img: np.ndarray) -> str:
        self.logger.warning(
            "ocr_img() is not supported in recognition-only mode — "
            "use a text detector + OCR pipeline instead."
        )
        return ""
