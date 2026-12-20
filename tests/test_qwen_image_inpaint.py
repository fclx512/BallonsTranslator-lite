"""Qwen-Image 2.1 Turbo 修复适配的纯函数、声明与离屏 UI 回归。

不加载真实权重、不访问网络；推理用 Mock 管线代替。运行：

    ./ballontrans_pylibs_win/python.exe -m pytest tests/test_qwen_image_inpaint.py -q
"""

import json
import os
import os.path as osp
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PIL import Image

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

from modules.inpaint import qwen_image_weights as weights  # noqa: E402
from modules.inpaint.inpaint_qwen_image import (  # noqa: E402
    DEFAULT_PROMPT,
    MODEL_DIR,
    QwenImageTurboInpainter,
    QwenInpaintStopped,
    _composite,
    _edit_windows,
    _QwenRuntime,
)
from modules.inpaint.qwen_placement import QwenPlacement  # noqa: E402
from utils.config import pcfg  # noqa: E402
from utils.imgproc_utils import QwenPadding, inpaint_crop, qwen_inpaint_window  # noqa: E402
from utils.textblock import TextBlock  # noqa: E402


class QwenPureFunctionsTest(unittest.TestCase):
    def test_padding_validation_and_window(self):
        self.assertEqual(QwenPadding().ratio, 2.5)
        with self.assertRaises(ValueError):
            QwenPadding(minimum=100, maximum=50)
        with self.assertRaises(ValueError):
            QwenPadding(ratio=0)
        self.assertEqual(
            qwen_inpaint_window([351, 322, 617, 708], 2297, 3123),
            [259, 230, 709, 800],
        )
        self.assertEqual(
            qwen_inpaint_window([0, 80, 12, 90], 1200, 1000), [0, 16, 76, 154]
        )
        self.assertEqual(
            qwen_inpaint_window(
                [100, 100, 300, 300], 500, 500, QwenPadding(ratio=4)
            ),
            [0, 0, 400, 400],
        )
        self.assertEqual(
            qwen_inpaint_window(
                [200, 200, 1200, 240], 1500, 500, QwenPadding(minimum=0)
            ),
            [173, 180, 1227, 260],
        )

    def test_inpaint_crop_pads_mask_and_alpha_region(self):
        page = np.zeros((200, 200, 3), np.uint8)
        mask = np.ones((10, 10), np.uint8)
        img, padded, bounds, alpha_region = inpaint_crop(
            page, mask, [0, 0, 10, 10], QwenPadding()
        )
        self.assertEqual(bounds, [0, 0, 74, 74])
        self.assertEqual(img.shape, (74, 74, 3))
        self.assertEqual(padded.shape, (74, 74))
        self.assertIsNone(alpha_region)
        self.assertEqual(padded[:10, :10].sum(), 100)

        rgba = np.zeros((120, 120, 4), np.uint8)
        local = np.ones((20, 20), np.uint8)
        _, padded, bounds, alpha_region = inpaint_crop(
            rgba,
            local,
            [50, 50, 70, 70],
            QwenPadding(1, 0, 0),
            alpha_bounds=(40, 40, 80, 80),
        )
        self.assertIsNotNone(alpha_region)
        # alpha_bounds keeps the 7px sampling ring even with zero RGB padding.
        self.assertEqual(bounds, [43, 43, 77, 77])
        self.assertEqual(padded.shape, (34, 34))

    def test_vae_key_mapping(self):
        self.assertEqual(
            weights._vae_key("decoder.upsamples.1.upsamples.3.time_conv.weight"),
            "decoder.up_blocks.1.upsampler.time_conv.weight",
        )
        self.assertEqual(
            weights._vae_key("conv1.weight"), "quant_conv.weight"
        )
        self.assertEqual(
            weights._vae_key("decoder.downsamples.2.residual.6.weight"),
            "decoder.down_blocks.2.conv2.weight",
        )

    def test_edit_windows_cover_each_pixel_once(self):
        mask = np.eye(4, dtype=np.uint8)
        total = sum(int(owned.sum()) for _, owned in _edit_windows(mask, None, QwenPadding()))
        self.assertEqual(total, 4)

        rect = np.zeros((40, 40), np.uint8)
        rect[10:20, 12:22] = 255
        windows = list(_edit_windows(rect, None, QwenPadding(2.5, 4, 16)))
        self.assertEqual(len(windows), 1)
        region, owned = windows[0]
        self.assertEqual(region, (slice(6, 24), slice(8, 26)))
        self.assertEqual(int(owned.sum()), 100)

    def test_composite_preserves_outside_and_feathers_one_pixel_stroke(self):
        paper = np.zeros((12, 12, 3), np.uint8)
        result = _composite(paper, paper + 80, np.eye(12, dtype=bool), False)
        self.assertEqual(result[4, 4].tolist(), [80, 80, 80])
        self.assertEqual(result[0, 11].tolist(), [0, 0, 0])

        source = np.zeros((60, 80, 3), np.uint8)
        mask = np.zeros((60, 80), np.uint8)
        mask[25, 10:65] = 255
        edited = np.full_like(source, 255)
        result = _composite(source, edited, mask > 0, False)
        np.testing.assert_array_equal(result[mask > 0], 255)
        np.testing.assert_array_equal(result[mask == 0], source[mask == 0])

    def test_alignment_and_cleanup_pure_helpers(self):
        paper = np.full((100, 120, 3), (240, 215, 120), np.uint8)
        paper[:, 60:] = (140, 125, 160)
        source = paper.copy()
        source[40:60, 34:86] = 20
        mask = np.zeros(source.shape[:2], np.uint8)
        mask[25:75, 24:96] = 255
        drawn = paper.copy()
        drawn[:, :60] -= 9
        drawn[:, 60:] += 12
        cleaned = _composite(source, drawn, mask > 0, cleanup=True)
        np.testing.assert_array_equal(cleaned[mask == 0], source[mask == 0])
        np.testing.assert_allclose(cleaned, paper, atol=1)


class QwenPlacementTest(unittest.TestCase):
    def test_capture_and_activate(self):
        params = {"low vram mode": {"value": True}, "gpu blocks": {"value": 4}}
        with QwenPlacement.capture(params).activate():
            params["gpu blocks"]["value"] = 32
            self.assertEqual(QwenPlacement.capture(params).blocks, 4)
        self.assertEqual(QwenPlacement.capture(params).blocks, 32)
        self.assertEqual(
            QwenPlacement.capture({"low vram mode": False}),
            QwenPlacement(low_vram=False, blocks=0),
        )


class QwenDeclarationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import modules

        cls.modules = modules
        modules.init_module_registries()

    def test_registered_with_lazy_metadata(self):
        modules = self.modules
        self.assertIn("qwen-image-2-1-turbo", modules.GET_VALID_INPAINTERS())
        self.assertNotIn("qwen-image-2-1-turbo", modules.HIDDEN_INPAINTERS)
        spec = modules.INPAINTERS.get_spec("qwen-image-2-1-turbo")
        self.assertIsNotNone(spec)
        self.assertTrue(spec.promptable_inpainter)
        self.assertTrue(spec.background_download_only)
        self.assertEqual(
            set(spec.params),
            {
                "device",
                "prompt",
                "wide color correction",
                "low vram mode",
                "gpu blocks",
            },
        )
        self.assertEqual(spec.params["prompt"]["value"], DEFAULT_PROMPT)
        self.assertEqual(spec.model_package["dir"], MODEL_DIR)
        self.assertEqual(spec.model_package["name"], "Qwen-Image 2.1 Turbo")
        self.assertTrue(spec.model_package["size_hint"])
        self.assertEqual(spec.requires_packages, QwenImageTurboInpainter.requires_packages)
        self.assertEqual(
            QwenImageTurboInpainter.dependencies, QwenImageTurboInpainter.requires_packages
        )

    def test_download_list_uses_fork_fields_and_model_dir(self):
        from utils.model_files import declared_save_files

        entries = QwenImageTurboInpainter.download_file_list
        self.assertEqual(len(entries), 4)
        for entry in entries:
            self.assertNotIn("save_dir", entry)
            files = entry["files"]
            files = [files] if isinstance(files, str) else files
            save_files = entry.get("save_files") or files
            if isinstance(save_files, str):
                save_files = [save_files]
            self.assertEqual(len(files), len(save_files))
            for path in save_files:
                self.assertTrue(
                    path.startswith(MODEL_DIR + "/"),
                    f"{path} must live under {MODEL_DIR}",
                )
        declared = declared_save_files(entries)
        self.assertEqual(len(declared), 13)
        self.assertEqual(len(set(declared)), 13)
        info = self.modules.GET_MODULE_REQUIREMENTS(
            "inpainter", "qwen-image-2-1-turbo"
        )
        self.assertEqual(info["package_dir"], MODEL_DIR)
        self.assertEqual(info["files"], declared)
        self.assertIn(
            "diffusers>=0.41.0", QwenImageTurboInpainter.requires_packages
        )

    def test_module_imports_without_optional_inference_packages(self):
        script = """
import os
import sys

sys.path.insert(0, os.getcwd())

class _Block:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in {"diffusers", "gguf", "accelerate"}:
            raise ImportError("blocked optional backend")
        return None

sys.meta_path.insert(0, _Block())

import modules.inpaint.qwen_placement as placement
import modules.inpaint.qwen_image_weights as weights
import modules.inpaint.inpaint_qwen_image as module

inpainter = module.QwenImageTurboInpainter()
assert inpainter.inpaint_by_block is False
assert inpainter.promptable_inpainter is True
assert weights._vae_key("conv1.weight") == "quant_conv.weight"
try:
    weights.load_pipeline(module.Path("data/models/qwen-image-2.1-turbo"), "cpu")
except ImportError:
    pass
else:
    raise AssertionError("load_pipeline must fail cleanly when backends are missing")
assert "diffusers" not in sys.modules
print("OK")
"""
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=APP_ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_config_roundtrip_and_bad_qwen_padding_is_recovered(self):
        from utils.config import ProgramConfig, json_dump_program_config

        dumped = json.loads(json_dump_program_config(ProgramConfig()))
        self.assertEqual(
            dumped["drawpanel"]["qwen_padding"],
            {"ratio": 2.5, "minimum": 64, "maximum": 256},
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "drawpanel": {
                            "qwen_padding": {
                                "ratio": 99,
                                "minimum": "bad",
                                "maximum": 32,
                                "extra": 1,
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            loaded = ProgramConfig.load(str(path))
            self.assertEqual(
                loaded.drawpanel.qwen_padding, QwenPadding(2.5, 32, 32)
            )
            path.write_text(
                json.dumps(
                    {
                        "drawpanel": {
                            "qwen_padding": {
                                "ratio": 3.2,
                                "minimum": 32,
                                "maximum": 768,
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            loaded = ProgramConfig.load(str(path))
            self.assertEqual(
                loaded.drawpanel.qwen_padding, QwenPadding(3.2, 32, 768)
            )


class QwenImageInpaintTest(unittest.TestCase):
    def setUp(self):
        self.module = QwenImageTurboInpainter()
        # Mock pipelines only cover the CPU placement branch; keep the tests
        # independent of whether the host has a CUDA device available.
        self.module.updateParam("device", "cpu")
        self.pipe = mock.Mock()
        self.module._runtime = _QwenRuntime(self.module.device, self.pipe)
        self._old_padding = pcfg.drawpanel.qwen_padding
        self.addCleanup(
            lambda: setattr(pcfg.drawpanel, "qwen_padding", self._old_padding)
        )

    def test_page_and_direct_edits_share_configured_ratio_and_limits(self):
        image = np.zeros((500, 500, 3), np.uint8)
        image[:] = 10
        mask = np.zeros(image.shape[:2], np.uint8)
        mask[150:350, 150:350] = 255
        with mock.patch.object(
            self.module, "generate_image", side_effect=lambda image, prompt: image
        ) as generate:
            for blocks in (None, [TextBlock(xyxy=[150, 150, 350, 350])]):
                with mock.patch.object(
                    pcfg.drawpanel, "qwen_padding", QwenPadding(2.0, 0, 120)
                ):
                    self.module.inpaint(image, mask.copy(), blocks)
                    self.assertEqual(generate.call_args.args[0].shape[:2], (282, 282))
                with mock.patch.object(
                    pcfg.drawpanel, "qwen_padding", QwenPadding(4, 0, 80)
                ):
                    self.module.inpaint(image, mask.copy(), blocks)
                    self.assertEqual(generate.call_args.args[0].shape[:2], (360, 360))

    def test_wide_color_correction_requires_reference_beyond_border(self):
        source = np.full((80, 80, 3), 150, np.uint8)
        mask = np.zeros(source.shape[:2], np.uint8)
        mask[30:50, 30:50] = 255
        self.pipe.side_effect = lambda image, **_: SimpleNamespace(
            images=[Image.new("RGB", image.size, (130, 130, 130))]
        )
        narrow = QwenPadding(minimum=0)
        regular = self.module.inpaint(source, mask.copy(), qwen_padding=narrow)
        np.testing.assert_array_equal(regular[40, 40], 150)
        self.module.updateParam("wide color correction", True)
        wide = self.module.inpaint(source, mask.copy(), qwen_padding=narrow)
        np.testing.assert_array_equal(wide[40, 40], 130)
        np.testing.assert_array_equal(wide[mask == 0], source[mask == 0])
        mask[20:60, 20:60] = 255
        np.testing.assert_array_equal(
            self.module.inpaint(source, mask.copy())[40, 40], 150
        )
        np.testing.assert_array_equal(
            self.module.inpaint(source, mask, prompt="Recolor")[40, 40], 130
        )
        self.module.updateParam("prompt", "Recolor")
        np.testing.assert_array_equal(self.module.inpaint(source, mask)[40, 40], 130)

    def test_page_merges_nearby_lettering_and_preserves_unselected_art(self):
        image = np.zeros((120, 400, 3), np.uint8)
        mask = np.zeros(image.shape[:2], np.uint8)
        mask[10:30, :20] = mask[10:30, 45:65] = mask[10:30, 70:90] = 255
        mask[70:90, 300:320] = 255
        blocks = [
            TextBlock(xyxy=[0, 10, 65, 30]),
            TextBlock(xyxy=[70, 10, 90, 30]),
            TextBlock(xyxy=[300, 70, 320, 90]),
        ]
        self.pipe.side_effect = lambda image, **_: SimpleNamespace(
            images=[Image.new("RGB", image.size, "white")]
        )
        result = self.module.inpaint(
            image, mask.copy(), blocks, prompt="Fill with white"
        )
        sizes = [call.kwargs["image"].size for call in self.pipe.call_args_list]
        self.assertEqual(sizes, [(154, 94), (148, 114)])
        np.testing.assert_array_equal(result[mask == 0], image[mask == 0])
        np.testing.assert_array_equal(
            result[[20, 20, 20, 80], [10, 55, 80, 310]], 255
        )
        np.testing.assert_array_equal(image, 0)

    def test_tiny_rectangle_and_empty_mask(self):
        image = np.zeros((7, 13, 3), np.uint8)
        self.pipe.side_effect = lambda image, **_: SimpleNamespace(
            images=[Image.new("RGBA", (32, 32), "red")]
        )
        self.module.inpaint(image, np.zeros((7, 13), np.uint8))
        self.pipe.assert_not_called()
        result = self.module.inpaint(
            image, np.full((7, 13), 255, np.uint8), prompt="Red"
        )
        self.assertEqual(result.shape, image.shape)
        np.testing.assert_array_equal(result[..., 0], 255)
        np.testing.assert_array_equal(result[..., 1:], 0)

    def test_alpha_region_is_forwarded_and_preserved(self):
        source = np.zeros((40, 40, 4), np.uint8)
        source[10:30, 10:30] = (20, 40, 60, 255)
        mask = np.zeros((40, 40), np.uint8)
        mask[15:25, 15:25] = 255
        self.pipe.side_effect = lambda image, **_: SimpleNamespace(
            images=[Image.new("RGB", image.size, (200, 200, 200))]
        )
        result = self.module.inpaint(source, mask)
        self.assertEqual(result.shape, source.shape)
        np.testing.assert_array_equal(result[20, 20], (200, 200, 200, 255))
        np.testing.assert_array_equal(result[0, 0, 3], 0)

    def test_runtime_place_resident_and_low_vram(self):
        runtime = _QwenRuntime("cpu", self.pipe)
        runtime.place(True)
        self.assertFalse(runtime.offload)
        self.pipe.to.assert_called_once_with("cpu")
        runtime.place(False)
        self.pipe.to.assert_called_once_with("cpu")

        mps_pipe = mock.Mock()
        mps = _QwenRuntime("mps", mps_pipe)
        mps.place(True)
        mps_pipe.enable_model_cpu_offload.assert_called_once_with(device="mps")
        mps.place(False)
        mps_pipe.remove_all_hooks.assert_called()
        mps_pipe.to.assert_called_once_with("mps")

    def test_gpu_blocks_validation_and_device_update(self):
        self.module.updateParam("gpu blocks", 4)
        self.assertEqual(self.module.get_param_value("gpu blocks"), 4)
        with self.assertRaises(ValueError):
            self.module.updateParam("gpu blocks", 33)
        with self.assertRaises(ValueError):
            self.module.updateParam("gpu blocks", "4")
        self.module.updateParam("device", "cpu")
        self.assertEqual(self.module.device, "cpu")

    def test_stop_event_cancels_edit(self):
        from threading import Event

        stop = Event()
        stop.set()
        self.module.set_stop_event(stop)
        with self.assertRaises(QwenInpaintStopped):
            self.module.generate_image(None, "Draw")


class QwenUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from qtpy.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_padding_panel_updates_config_with_custom_widgets(self):
        from ui.drawingpanel import QwenPaddingPanel

        old = pcfg.drawpanel.qwen_padding
        self.addCleanup(setattr, pcfg.drawpanel, "qwen_padding", old)
        with mock.patch("ui.drawingpanel.save_config") as save:
            panel = QwenPaddingPanel()
            panel.ratio.setValue(3.2)
            panel.minimum.setValue(32)
            panel.maximum.setValue(768)
            self.assertEqual(
                pcfg.drawpanel.qwen_padding, QwenPadding(3.2, 32, 768)
            )
            self.assertEqual(panel.ratio_slider.value(), 32)
            self.assertGreaterEqual(save.call_count, 1)
            panel.set_padding(QwenPadding(2.0, 16, 128))
            self.assertEqual(panel.ratio.value(), 2.0)
            self.assertEqual(panel.minimum.value(), 16)
            self.assertEqual(panel.maximum.value(), 128)

    def test_int_slider_param_zero_is_default(self):
        from ui.module_parse_widgets import ParamIntSlider

        spec = QwenImageTurboInpainter.params["gpu blocks"]
        widget = ParamIntSlider("gpu blocks", spec, "GPU blocks")
        self.assertEqual(widget.slider.minimum(), 1)
        self.assertEqual(widget.slider.maximum(), spec["maximum"] + 1)
        self.assertEqual(widget.editor.minimum(), 0)
        self.assertEqual(widget.editor.maximum(), spec["maximum"])
        self.assertEqual(widget.slider.value(), widget.slider.maximum())
        values = []
        widget.paramwidget_edited.connect(lambda key, value: values.append((key, value)))
        widget.slider.setValue(10)
        self.assertEqual(widget.editor.value(), 10)
        self.assertEqual(values[-1], ("gpu blocks", 10))
        widget.slider.setValue(widget.slider.maximum())
        self.assertEqual(widget.editor.value(), 0)
        self.assertEqual(values[-1], ("gpu blocks", 0))

    def test_drawing_panel_qwen_request_uses_context_padding(self):
        from ui.canvas import Canvas
        from ui.drawingpanel import DrawingPanel
        from ui.module_parse_widgets import InpaintConfigPanel

        old_inpainter = pcfg.module.inpainter
        old_padding = pcfg.drawpanel.qwen_padding
        self.addCleanup(setattr, pcfg.module, "inpainter", old_inpainter)
        self.addCleanup(setattr, pcfg.drawpanel, "qwen_padding", old_padding)
        pcfg.module.inpainter = "qwen-image-2-1-turbo"
        pcfg.drawpanel.qwen_padding = QwenPadding(2.5, 64, 256)

        canvas = Canvas()
        canvas.setSceneRect(0, 0, 200, 200)
        canvas.baseLayer.setRect(0, 0, 200, 200)
        canvas.imgtrans_proj = SimpleNamespace(
            img_valid=True,
            inpainted_valid=True,
            inpainted_array=np.zeros((160, 160, 3), np.uint8),
            img_array=np.zeros((160, 160, 3), np.uint8),
            mask_array=np.zeros((160, 160), np.uint8),
        )
        panel = DrawingPanel(canvas, InpaintConfigPanel(""))
        mask = np.zeros((10, 10), np.uint8)
        mask[5, 5] = 255
        request = panel._qwen_padded_request(
            {
                "img": canvas.imgtrans_proj.inpainted_array.copy(),
                "mask": mask,
                "inpaint_rect": [75, 75, 85, 85],
            }
        )
        self.assertEqual(request["inpaint_rect"], [11, 11, 149, 149])
        self.assertEqual(request["img"].shape, (138, 138, 3))
        self.assertEqual(request["mask"].shape, (138, 138))
        self.assertEqual(int(request["mask"].sum()), 255)
        canvas.deleteLater()

    def test_control_panel_offers_qwen_inpainter(self):
        import modules
        from modules import GET_VALID_INPAINTERS, INPAINTERS, merge_config_module_params
        from ui.module_parse_widgets import InpaintConfigPanel

        modules.init_module_registries()
        panel = InpaintConfigPanel("")
        params = merge_config_module_params(
            pcfg.module.inpainter_params, GET_VALID_INPAINTERS(), INPAINTERS.get
        )
        panel.addModulesParamWidgets(params, None)
        items = [
            panel.module_combobox.itemText(i)
            for i in range(panel.module_combobox.count())
        ]
        self.assertIn("qwen-image-2-1-turbo", items)
        self.assertNotIn("LLMInpaint", panel.exclude_modules.symmetric_difference({"LLMInpaint"}))


if __name__ == "__main__":
    unittest.main()
