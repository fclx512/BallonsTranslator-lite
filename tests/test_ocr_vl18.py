"""Regression tests for PaddleOCR-VL-1.8 and the shared dual-path loader."""
import sys
import types
import unittest
from unittest import mock

from modules.ocr import ocr_vl_manga  # noqa: F401 - import must not register an engine
from modules.ocr.ocr_vl18 import PaddleOCRVL18


class PaddleOCRVL18CompatibilityTest(unittest.TestCase):
    def setUp(self):
        self.module = PaddleOCRVL18()
        # The mask shim only exists for the pre-Transformers-5 fallback path.
        self.module._native_transformers = False
        self.remote = types.ModuleType("vl18_mask_test")
        self.module.model = type("Model", (), {"__module__": self.remote.__name__})()
        self.patch = mock.patch.dict(sys.modules, {self.remote.__name__: self.remote})
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_first_generation_keyword_is_adapted_and_reload_is_idempotent(self):
        received = []

        def mask(input_embeds, **kwargs):
            received.append((input_embeds, kwargs))
            return input_embeds

        self.remote.create_causal_mask = mask
        self.module._prepare_loaded_model()
        adapted = self.remote.create_causal_mask
        tensor = object()
        self.assertIs(adapted(inputs_embeds=tensor, use_cache=True), tensor)
        self.assertEqual(received, [(tensor, {"use_cache": True})])
        self.module._prepare_loaded_model()
        self.assertIs(self.remote.create_causal_mask, adapted)

    def test_compatible_official_interface_is_left_intact(self):
        def mask(inputs_embeds):
            return inputs_embeds

        self.remote.create_causal_mask = mask
        self.module._prepare_loaded_model()
        self.assertIs(self.remote.create_causal_mask, mask)

    def test_native_mode_never_applies_the_mask_shim(self):
        def mask(input_embeds):
            return input_embeds

        self.remote.create_causal_mask = mask
        self.module._native_transformers = True
        self.module._prepare_loaded_model()
        self.assertIs(self.remote.create_causal_mask, mask)

    def test_broken_inference_reaches_caller_without_partial_text_writeback(self):
        blocks = [types.SimpleNamespace(text=["before"]), types.SimpleNamespace(text=["before"])]
        with mock.patch.object(self.module, "all_model_loaded", return_value=True), \
             mock.patch.object(self.module, "crop_block", return_value=object()), \
             mock.patch.object(self.module, "_run_batch", side_effect=[[["recognized"]], RuntimeError("CUDA failure")]):
            with self.assertRaisesRegex(RuntimeError, "CUDA failure"):
                self.module._ocr_blk_list(object(), blocks)
        self.assertEqual([block.text for block in blocks], [["before"], ["before"]])

    def test_failed_model_load_releases_lock_for_switching_engines(self):
        with mock.patch.object(self.module, "ensure_dependencies"), \
             mock.patch.object(self.module, "_ensure_model_files"), \
             mock.patch.object(self.module, "_load_model", side_effect=RuntimeError("bad model")), \
             mock.patch("modules.base.aquire_model_loading_lock"), \
             mock.patch("modules.base.release_model_loading_lock") as release:
            with self.assertRaisesRegex(RuntimeError, "bad model"):
                self.module.load_model()
        release.assert_called_once_with()

    def test_device_change_unloads_model_but_length_change_does_not(self):
        self.module.params = {key: value.copy() if isinstance(value, dict) else value
                              for key, value in self.module.params.items()}
        self.module.set_param_value("device", "cuda")
        with mock.patch.object(self.module, "unload_model") as unload:
            self.module.updateParam("max_new_tokens", "512")
            unload.assert_not_called()
            self.module.updateParam("device", "cpu")
            unload.assert_called_once_with(empty_cache=True)


class _FakeProcessor:
    tokenizer = None


class _VecProcessor(_FakeProcessor):
    """Creates real tensors so the loader's device/injection code runs."""

    def apply_chat_template(self, message, tokenize=False, add_generation_prompt=True):
        return "OCR:"

    def __call__(self, text, images, return_tensors="pt"):
        import torch

        return {
            "input_ids": torch.tensor([[1, 99, 2]]),
            "attention_mask": torch.ones((1, 3), dtype=torch.long),
        }

    def batch_decode(self, tokens, skip_special_tokens=True):
        return ["first line\nsecond line"]


class _VecModel:
    config = types.SimpleNamespace(image_token_id=99)

    def __init__(self):
        self.generate_kwargs = None

    def forward(self, input_ids, attention_mask, mm_token_type_ids=None):
        return input_ids

    def generate(self, **kwargs):
        import torch

        self.generate_kwargs = kwargs
        return torch.tensor([[1, 99, 2, 7]])


class PaddleOCRVLMMTokenTypesTest(unittest.TestCase):
    def _run(self, model):
        import numpy as np

        module = PaddleOCRVL18()
        module.model = model
        module.processor = _VecProcessor()
        module._device = "cpu"
        return module._run_batch([np.zeros((4, 4, 3), dtype=np.uint8)])

    def test_mm_token_type_ids_are_injected_when_forward_accepts_them(self):
        model = _VecModel()
        result = self._run(model)
        injected = model.generate_kwargs["mm_token_type_ids"]
        self.assertEqual(injected.tolist(), [[0, 1, 0]])
        self.assertEqual(result, [["first line", "second line"]])

    def test_mm_token_type_ids_are_absent_when_forward_rejects_them(self):
        class LegacyModel(_VecModel):
            def forward(self, input_ids, attention_mask):
                return input_ids

        model = LegacyModel()
        self._run(model)
        self.assertNotIn("mm_token_type_ids", model.generate_kwargs)


class PaddleOCRVLNativeTransformersTest(unittest.TestCase):
    def test_fallback_loader_uses_remote_code_and_mask_shim(self):
        remote = types.ModuleType("vl4_fallback_mask_test")

        def create_causal_mask(input_embeds, **kwargs):
            return input_embeds

        remote.create_causal_mask = create_causal_mask

        class FakeFallbackModel:
            def to(self, device):
                self.device = device
                return self

            def eval(self):
                return self

        FakeFallbackModel.__module__ = remote.__name__

        module = PaddleOCRVL18()
        module._resolve_device = lambda: "cpu"
        module._resolve_dtype = lambda device: "dtype-sentinel"
        import transformers  # noqa: F401
        for lazy_name in ("AutoProcessor", "AutoModelForCausalLM"):
            getattr(sys.modules["transformers"], lazy_name)
        transformers_module = sys.modules["transformers"]
        with mock.patch.dict(sys.modules, {remote.__name__: remote}), \
             mock.patch.object(transformers_module, "PaddleOCRVLForConditionalGeneration",
                               None, create=True), \
             mock.patch.object(transformers_module, "AutoModelForCausalLM") as fallback, \
             mock.patch.object(transformers_module, "AutoProcessor") as processor_cls, \
             mock.patch("modules.ocr.ocr_vl_manga.osp.isdir", return_value=True):
            fallback.from_pretrained.return_value = FakeFallbackModel()
            processor_cls.from_pretrained.return_value = _FakeProcessor()
            module._load_model()

            kwargs = fallback.from_pretrained.call_args.kwargs
            self.assertFalse(module._native_transformers)
            self.assertTrue(kwargs["trust_remote_code"])
            self.assertEqual(kwargs["attn_implementation"], "sdpa")
            self.assertTrue(kwargs["local_files_only"])
            # The 4.x adapter is applied after the model loads.
            tensor = object()
            self.assertIs(remote.create_causal_mask(inputs_embeds=tensor), tensor)

    def test_native_class_is_preferred_and_loads_without_v4_shim(self):
        class FakeEmbeddings:
            interpolation_align_corners = True

        class FakeModel:
            def __init__(self):
                self.model = types.SimpleNamespace(
                    visual=types.SimpleNamespace(
                        vision_model=types.SimpleNamespace(embeddings=FakeEmbeddings())
                    ),
                    config=types.SimpleNamespace(image_token_id=99),
                )

            def to(self, device):
                self.device = device
                return self

            def eval(self):
                return self

        remote = types.ModuleType("vl5_native_mask_test")

        def create_causal_mask(input_embeds):
            return input_embeds

        remote.create_causal_mask = create_causal_mask
        FakeModel.__module__ = remote.__name__

        native_calls = {}

        class FakeNative:
            @classmethod
            def from_pretrained(cls, *args, **kwargs):
                native_calls["args"] = args
                native_calls.update(kwargs)
                return FakeModel()

        module = PaddleOCRVL18()
        module._resolve_device = lambda: "cpu"
        module._resolve_dtype = lambda device: "dtype-sentinel"
        # Resolving a lazily-exported name makes transformers swap
        # sys.modules["transformers"], so resolve first and patch the live
        # module object; otherwise the patch is invisible to
        # ``from transformers import ...`` inside the loader.
        import transformers  # noqa: F401
        for lazy_name in ("AutoProcessor", "AutoModelForCausalLM"):
            getattr(sys.modules["transformers"], lazy_name)
        transformers_module = sys.modules["transformers"]
        with mock.patch.dict(sys.modules, {remote.__name__: remote}), \
             mock.patch.object(transformers_module, "PaddleOCRVLForConditionalGeneration",
                               FakeNative, create=True), \
             mock.patch.object(transformers_module, "AutoModelForCausalLM") as fallback, \
             mock.patch.object(transformers_module, "AutoProcessor") as processor_cls, \
             mock.patch("modules.ocr.ocr_vl_manga.osp.isdir", return_value=True):
            processor_cls.from_pretrained.return_value = _FakeProcessor()
            module._load_model()

        self.assertTrue(module._native_transformers)
        self.assertIsInstance(module.model, FakeModel)
        self.assertEqual(native_calls["tie_word_embeddings"], False)
        self.assertEqual(native_calls["dtype"], "dtype-sentinel")
        self.assertTrue(native_calls["local_files_only"])
        self.assertIs(
            module.model.model.visual.vision_model.embeddings.interpolation_align_corners,
            False,
        )
        # The fallback loader and its 4.x mask adapter must stay unused.
        fallback.from_pretrained.assert_not_called()
        self.assertIs(remote.create_causal_mask, create_causal_mask)


class SharedBaseRegistrationTest(unittest.TestCase):
    def test_importing_the_shared_base_does_not_register_a_manga_engine(self):
        from utils.registries import OCR

        self.assertNotIn("paddleocr_vl_manga", OCR.module_dict)
        self.assertIsNot(ocr_vl_manga.PaddleOCRVLBase, PaddleOCRVL18)


if __name__ == "__main__":
    unittest.main()
