"""LG Layout / LGTextMask / LGInpaint declaration and behavior tests.

Run:
    ./ballontrans_pylibs_win/python.exe -m pytest tests/test_lg_models.py -q
"""

import os
import os.path as osp
import sys
import unittest

import cv2
import numpy as np

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ.setdefault("QT_API", "pyqt6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from modules.inpaint import inpaint_lg  # noqa: E402
from modules.textdetector import detector_lg_layout as lg_layout  # noqa: E402
from utils import lg_textmask  # noqa: E402


def _model_available(path: str) -> bool:
    return osp.isfile(osp.join(APP_ROOT, path))


class LGDeclarationTest(unittest.TestCase):
    def test_lazy_registry_scans_both_modules(self):
        from utils.lazy_registry import init_lazy_module_registries
        from utils.registries import MODULETYPE_TO_REGISTRIES

        init_lazy_module_registries()
        detector = MODULETYPE_TO_REGISTRIES["textdetector"].get("lg_layout")
        inpainter = MODULETYPE_TO_REGISTRIES["inpainter"].get("lg_inpaint")
        self.assertIsNotNone(detector)
        self.assertIsNotNone(inpainter)
        self.assertTrue(detector.background_download_only)
        self.assertTrue(inpainter.background_download_only)
        self.assertEqual(detector.model_package["dir"], lg_layout.MODEL_DIR)
        self.assertEqual(inpainter.model_package["dir"], inpaint_lg.MODEL_DIR)
        self.assertEqual(detector.requires_packages, ["onnxruntime", "onnxocr"])
        self.assertEqual(inpainter.requires_packages, ["onnxruntime"])

    def test_download_manifests_are_consistent(self):
        for download_list in (
            lg_layout.LGLayoutDetector.download_file_list,
            inpaint_lg.LGInpaint.download_file_list,
        ):
            for entry in download_list:
                files = entry["files"]
                files = [files] if isinstance(files, str) else files
                save_files = entry.get("save_files", files)
                save_files = [save_files] if isinstance(save_files, str) else save_files
                shas = entry["sha256_pre_calculated"]
                shas = [shas] if isinstance(shas, str) else shas
                self.assertEqual(len(files), len(save_files))
                self.assertEqual(len(files), len(shas))
                for save_file in save_files:
                    self.assertTrue(save_file.startswith("data/models/"))

    def test_model_intros_exist(self):
        from ui.model_intros import intro_for

        self.assertTrue(intro_for("textdetector", "lg_layout"))
        self.assertTrue(intro_for("inpainter", "lg_inpaint"))


class LGTextMaskPureTest(unittest.TestCase):
    def test_mask_helpers(self):
        mask = np.zeros((40, 40), np.uint8)
        cv2.rectangle(mask, (8, 8), (31, 31), 255, -1)
        mask[15:20, 15:20] = 0
        filled = lg_textmask.close_small_holes(mask / 255 * 255, max_area=64)
        self.assertEqual(filled[17, 17], 255)
        self.assertTrue(np.array_equal(lg_textmask.fill_holes(mask), filled))

        noisy = mask.copy()
        noisy[0:3, 0:3] = 255
        major = lg_textmask.keep_major_mask(noisy)
        self.assertEqual(major[1, 1], 0)
        self.assertEqual(major[10, 10], 255)
        self.assertGreater(lg_textmask.inner_distance(mask).max(), 5)
        self.assertEqual(lg_textmask.inset_radius(500, 100), 2)

    def test_sample_style_extracts_fill_and_stroke(self):
        rgb = np.full((60, 100, 3), 250, np.uint8)
        core = np.zeros((60, 100), np.float32)
        stroke = np.zeros((60, 100), np.float32)
        rgb[20:26, 20:70] = (220, 20, 20)
        core[20:26, 20:70] = 0.95
        rgb[12:20, 20:70] = (20, 20, 220)
        rgb[26:34, 20:70] = (20, 20, 220)
        rgb[20:26, 12:20] = (20, 20, 220)
        rgb[20:26, 70:78] = (20, 20, 220)
        stroke[12:34, 12:78] = 0.85
        stroke[20:26, 20:70] = 0.0
        fill, stroke_rgb, width, glyph = lg_textmask.sample_style(
            rgb, core, stroke
        )
        self.assertEqual(fill, [220, 20, 20])
        self.assertEqual(stroke_rgb, [20, 20, 220])
        self.assertGreater(width, 0)
        self.assertIsNotNone(glyph)

    def test_sample_style_recovers_colored_fill_under_white_outline(self):
        rgb = np.zeros((80, 80, 3), np.uint8)
        rgb[15:65, 15:65] = (255, 255, 255)  # white outline read as core
        rgb[25:55, 25:55] = (255, 153, 253)  # pink fill at low stroke prob
        core = np.zeros((80, 80), np.float32)
        stroke = np.zeros((80, 80), np.float32)
        core[15:65, 15:65] = 0.95
        stroke[25:55, 25:55] = 0.30
        fill, stroke_rgb, _width, _glyph = lg_textmask.sample_style(
            rgb, core, stroke
        )
        self.assertEqual(fill, [255, 153, 253])
        self.assertIsNone(stroke_rgb)

    def test_sample_style_snaps_neutral_colors_and_uses_main_stroke_count(self):
        self.assertEqual(lg_textmask._snap_text_rgb([25, 25, 25]), [0, 0, 0])
        self.assertEqual(lg_textmask._snap_text_rgb([252, 252, 252]), [255, 255, 255])
        self.assertEqual(lg_textmask._snap_text_rgb([200, 20, 20]), [200, 20, 20])
        rgb = np.full((80, 80, 3), 255, np.uint8)
        core = np.zeros((80, 80), np.float32)
        stroke = np.zeros((80, 80), np.float32)
        rgb[30:60, 20:55] = (25, 25, 25)
        core[30:60, 20:55] = 0.9  # 1000 main-tier core pixels
        rgb[10:20, 20:30] = (255, 255, 255)
        stroke[10:20, 20:30] = 0.6  # 100 main-tier stroke pixels
        stroke[10:20, 20:25] = 0.85  # only 50 high-tier pixels
        fill, stroke_rgb, width, _ = lg_textmask.sample_style(rgb, core, stroke)
        self.assertEqual(fill, [0, 0, 0])
        self.assertEqual(stroke_rgb, [255, 255, 255])
        self.assertIsNotNone(width)

    def test_estimate_source_font_size_from_projection_bands(self):
        core = np.zeros((120, 120), np.float32)
        core[20:44, 10:110] = 0.9
        core[70:94, 10:110] = 0.9
        self.assertEqual(
            lg_textmask.estimate_source_font_size(core, "horizontal-tb"),
            round(24 * lg_textmask.SOURCE_FONT_SIZE_SCALE),
        )
        core = np.zeros((120, 120), np.float32)
        core[10:110, 20:44] = 0.9
        core[10:110, 70:94] = 0.9
        self.assertEqual(
            lg_textmask.estimate_source_font_size(core, "vertical-rl"),
            round(24 * lg_textmask.SOURCE_FONT_SIZE_SCALE),
        )
        self.assertIsNone(
            lg_textmask.estimate_source_font_size(np.zeros((20, 20), np.float32), "horizontal-tb")
        )

    def test_orientation_decision_gates_short_text_and_angle(self):
        core = np.zeros((260, 120), np.float32)
        for row in range(10, 250, 30):
            for col in (30, 60, 90):
                core[row : row + 18, col : col + 18] = 0.9
        result = {
            "core_prob": core,
            "is_vertical": 0.95,
            "angle": 12.0,
        }
        vertical, confident, angle = lg_textmask.orientation_decision(
            result, (120, 260)
        )
        self.assertTrue(vertical)
        self.assertTrue(confident)
        self.assertEqual(angle, 12.0)
        vertical, confident, angle = lg_textmask.orientation_decision(
            result, (120, 260), text="啊"
        )
        self.assertFalse(confident)
        self.assertEqual(angle, 0.0)
        result["angle"] = 3.0
        _, _, angle = lg_textmask.orientation_decision(result, (120, 260))
        self.assertEqual(angle, 0.0)


class LGTextMaskIntegrationTest(unittest.TestCase):
    def test_synthetic_region(self):
        path = osp.join(APP_ROOT, lg_textmask.MODEL_PATH)
        if not osp.isfile(path):
            self.skipTest("LGTextMask model file not present")
        from utils.lg_onnx import create_session

        session = create_session(path)
        rgb = np.full((320, 520, 3), 255, np.uint8)
        cv2.putText(
            rgb, "ABC", (120, 190), cv2.FONT_HERSHEY_SIMPLEX, 2.4,
            (220, 20, 20), 4, cv2.LINE_AA,
        )
        prompt = np.zeros((320, 520), np.uint8)
        prompt[100:215, 105:390] = 255
        result = lg_textmask.analyze_region(session, rgb, prompt)
        self.assertEqual(result["fill_rgb"], [220, 20, 20])
        self.assertIsNone(result["stroke_rgb"])
        self.assertGreater(int(np.count_nonzero(result["erase"])), 500)
        self.assertGreater(result["glyph_px"], 20)
        self.assertLess(abs(result["angle"]), 8.0)


class LGInpaintTest(unittest.TestCase):
    def test_declared_model_registers(self):
        from modules.inpaint import INPAINTERS

        self.assertIn("lg_inpaint", INPAINTERS.module_dict)

    def test_model_preserves_outside_envelope_and_cleans_text(self):
        path = osp.join(APP_ROOT, inpaint_lg.MODEL_PATH)
        if not osp.isfile(path):
            self.skipTest("LGInpaint model file not present")
        img = np.full((320, 480, 3), 255, np.uint8)
        cv2.putText(
            img, "Hello", (80, 170), cv2.FONT_HERSHEY_SIMPLEX, 2.2,
            (0, 0, 0), 5, cv2.LINE_AA,
        )
        mask = np.zeros((320, 480), np.uint8)
        mask[90:190, 70:390] = 255
        inpainter = inpaint_lg.LGInpaint()
        out = inpainter.inpaint(img, mask)
        self.assertEqual(out.shape, img.shape)
        self.assertEqual(out.dtype, np.uint8)
        self.assertTrue(np.array_equal(out[:60], img[:60]))
        self.assertGreater(out[130:160, 180:300].mean(), 240)
        self.assertGreater(int(np.count_nonzero(np.any(out != img, axis=2))), 1000)


class LGLayoutDecodeTest(unittest.TestCase):
    def _outputs(self):
        anchors = 8
        output0 = np.zeros((1, 39, anchors), np.float32)
        protos = np.zeros((1, 32, 16, 16), np.float32)
        protos[0, 0] = 4.0
        # anchor 0: bubble box 40x30 centred at (32, 32)
        output0[0, :4, 0] = (32, 32, 40, 30)
        output0[0, 4 + 0, 0] = 0.90
        output0[0, 7, 0] = 1.0
        # anchor 1: duplicate bubble slightly shifted
        output0[0, :4, 1] = (33, 32, 40, 30)
        output0[0, 4 + 0, 1] = 0.60
        output0[0, 7, 1] = 1.0
        # anchor 2: block
        output0[0, :4, 2] = (32, 32, 20, 20)
        output0[0, 4 + 1, 2] = 0.80
        # anchor 3: low-score panel (below threshold)
        output0[0, :4, 3] = (32, 32, 30, 30)
        output0[0, 4 + 2, 3] = 0.20
        return output0, protos

    def test_decode_nms_mask_and_classes(self):
        o0, o1 = self._outputs()
        bubbles, blocks, panels = lg_layout._decode_layout(
            o0, o1, (64, 64), 1.0, (64, 64)
        )
        self.assertEqual(len(bubbles), 1)
        self.assertEqual(bubbles[0]["box"], [12, 17, 52, 47])
        self.assertEqual(bubbles[0]["mask_prob"].shape, (30, 40))
        self.assertGreater(float(bubbles[0]["mask_prob"].mean()), 0.5)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(panels, [])

    def test_dedup_blocks_and_panels_and_bubble_inside(self):
        bubbles = [(10, 10, 40, 40, np.full((40, 40), 255, np.uint8), 2)]
        blocks = [
            {"score": 0.9, "box": [15, 15, 45, 45]},  # inside bubble
            {"score": 0.8, "box": [100, 20, 140, 30]},
            {"score": 0.7, "box": [100, 40, 140, 50]},
            {"score": 0.6, "box": [98, 18, 142, 50]},  # composite outer
        ]
        clean = lg_layout._dedup_blocks(blocks, bubbles)
        boxes = [b["box"] for b in clean]
        self.assertNotIn([15, 15, 45, 45], boxes)
        self.assertNotIn([98, 18, 142, 50], boxes)
        self.assertEqual(len(clean), 2)

        panels = [
            {"score": 0.9, "box": [0, 0, 50, 50]},
            {"score": 0.8, "box": [50, 0, 100, 50]},
            {"score": 0.7, "box": [0, 0, 100, 50]},
        ]
        self.assertEqual(
            sorted(lg_layout._dedup_panels(panels)),
            [[0, 0, 50, 50], [50, 0, 100, 50]],
        )

    def test_resolve_bubbles_keeps_separate_cavities(self):
        mask_a = np.zeros((30, 30), np.float32)
        mask_a[3:27, 3:27] = 0.9
        mask_b = np.zeros((30, 30), np.float32)
        mask_b[3:27, 3:27] = 0.9
        bubbles = [
            {"score": 0.9, "box": [10, 10, 40, 40], "mask_prob": mask_a},
            {"score": 0.8, "box": [60, 10, 90, 40], "mask_prob": mask_b},
        ]
        resolved = lg_layout._resolve_bubbles(bubbles, (100, 100))
        self.assertEqual(len(resolved), 2)
        for x, y, w, h, mask, inset in resolved:
            self.assertGreater(w, 10)
            self.assertGreater(h, 10)
            self.assertTrue(np.any(mask))
            self.assertGreaterEqual(inset, 2)


if __name__ == "__main__":
    unittest.main()
