"""Rectangle inpaint context/selection/undo regressions (legacy + QML worker).

Covers the fork-aligned semantics of upstream 74f3e20:
- local rectangle inference may read surrounding context (also at page corners)
- writeback/undo stay inside the user selection
- selection is consumed once and stale source results are rejected
- LaMa Large skips unused MPE position encoding
"""

import base64
import io
import json
import os
import os.path as osp
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ.setdefault("QT_API", "pyqt6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from scripts.test_config_sandbox import install_config_sandbox  # noqa: E402

install_config_sandbox()

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402


class _RecordingManager:
    def __init__(self) -> None:
        self.requests: list[dict] = []

    def canvas_inpaint(self, inpaint_dict, inpainter=None) -> bool:
        self.requests.append(dict(inpaint_dict))
        return True


class LegacyRectInpaintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from qtpy.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def _make_panel(self, page: np.ndarray):
        from ui.canvas import Canvas
        from ui.drawingpanel import DrawingPanel
        from ui.module_parse_widgets import InpaintConfigPanel

        self.canvas = Canvas()
        self.canvas.setSceneRect(0, 0, 200, 200)
        self.canvas.baseLayer.setRect(0, 0, 200, 200)
        mask = np.zeros(page.shape[:2], np.uint8)
        self.canvas.imgtrans_proj = SimpleNamespace(
            img_valid=True,
            inpainted_valid=True,
            inpainted_array=page,
            img_array=page,
            mask_array=mask,
        )
        panel = DrawingPanel(self.canvas, InpaintConfigPanel(""))
        manager = _RecordingManager()
        panel.module_manager = manager
        return panel, manager

    def _setup_engine(self):
        from utils.config import pcfg

        old_inpainter = pcfg.module.inpainter
        old_check = pcfg.module.check_need_inpaint
        self.addCleanup(setattr, pcfg.module, "inpainter", old_inpainter)
        self.addCleanup(setattr, pcfg.module, "check_need_inpaint", old_check)
        pcfg.module.inpainter = "lama_large_512px"
        pcfg.module.check_need_inpaint = False

    def _request(self, page: np.ndarray, rect=(20, 15, 50, 35)):
        x1, y1, x2, y2 = rect
        mask = np.full((y2 - y1, x2 - x1), 255, np.uint8)
        return {
            "img": page[y1:y2, x1:x2].copy(),
            "mask": mask,
            "inpaint_rect": [x1, y1, x2, y2],
            "need_inpaint": True,
            "bground_rgb": [255, 255, 255],
            "ballon_mask": mask,
        }

    def test_rect_request_context_and_selection_once(self):
        self._setup_engine()
        page = np.full((80, 100, 3), 90, np.uint8)
        panel, manager = self._make_panel(page)
        request = self._request(page)
        panel.rect_inpaint_dict = request
        panel.on_rect_inpaintbtn_clicked()
        panel.on_rect_inpaintbtn_clicked()
        self.assertEqual(len(manager.requests), 1)
        self.assertIsNone(panel.rect_inpaint_dict)
        sent = manager.requests[0]
        self.assertEqual(sent["edit_rect"], [20, 15, 50, 35])
        left, top, right, bottom = sent["inpaint_rect"]
        self.assertTrue(left < 20 and top < 15 and right > 50 and bottom > 35)
        np.testing.assert_array_equal(sent["img"], page[top:bottom, left:right])
        expected_mask = np.zeros((bottom - top, right - left), np.uint8)
        expected_mask[15 - top:35 - top, 20 - left:50 - left] = 255
        np.testing.assert_array_equal(sent["mask"], expected_mask)
        self.canvas.deleteLater()

    def test_rgba_rect_keeps_alpha_sampling_inside_selection(self):
        self._setup_engine()
        page = np.zeros((80, 100, 4), np.uint8)
        page[15:35, 20:50] = (10, 20, 30, 255)
        panel, manager = self._make_panel(page)
        panel.rect_inpaint_dict = self._request(page)
        panel.inpaintRect(panel.rect_inpaint_dict)
        sent = manager.requests[0]
        left, top, _right, _bottom = sent["inpaint_rect"]
        self.assertIsNotNone(sent.get("alpha_region"))
        region = sent["alpha_region"]
        expected = np.s_[15 - top:35 - top, 20 - left:50 - left]
        self.assertEqual(sent["img"][region].shape[:2], (20, 30))
        self.assertEqual(
            (region[0].start, region[0].stop, region[1].start, region[1].stop),
            (expected[0].start, expected[0].stop, expected[1].start, expected[1].stop),
        )
        self.canvas.deleteLater()

    def test_changed_source_discards_staged_rect(self):
        self._setup_engine()
        page = np.full((80, 100, 3), 90, np.uint8)
        panel, manager = self._make_panel(page)
        request = self._request(page)
        panel.rect_inpaint_dict = request
        page[20, 30] = 200
        panel.on_rect_inpaintbtn_clicked()
        self.assertEqual(manager.requests, [])
        self.assertIsNone(panel.rect_inpaint_dict)
        self.canvas.deleteLater()


class ModuleManagerCropTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from qtpy.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_finish_crops_to_edit_rect_and_discards_stale_source(self):
        from ui.module_manager import ModuleManager
        from utils.proj_imgtrans import ProjImgTrans

        proj = ProjImgTrans()
        page = np.full((80, 100, 3), 90, np.uint8)
        proj.inpainted_array = page
        manager = ModuleManager(proj)
        finished = []
        failed = []
        manager.canvas_inpaint_finished.connect(finished.append)
        manager.canvas_inpaint_failed.connect(lambda: failed.append(True))
        bounds = [10, 10, 60, 50]
        edit_rect = [20, 15, 50, 35]
        context = page[bounds[1]:bounds[3], bounds[0]:bounds[2]].copy()
        manager._canvas_inpaint_request = {
            "source": proj.inpainted_array,
            "img": context.copy(),
            "inpaint_rect": bounds,
            "edit_rect": edit_rect,
        }
        manager.run_canvas_inpaint = True
        repaired = np.full_like(context, 200)
        padded_mask = np.zeros(context.shape[:2], np.uint8)
        padded_mask[15 - 10:35 - 10, 20 - 10:50 - 10] = 255
        manager.on_finish_inpaint(
            {
                "img": context,
                "inpainted": repaired,
                "mask": padded_mask,
                "inpaint_rect": bounds,
            }
        )
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0]["inpaint_rect"], edit_rect)
        self.assertEqual(finished[0]["inpainted"].shape, (20, 30, 3))
        self.assertTrue(np.all(finished[0]["inpainted"] == 200))
        self.assertEqual(finished[0]["mask"].shape, (20, 30))
        self.assertEqual(failed, [])

        manager._canvas_inpaint_request = {
            "source": proj.inpainted_array,
            "img": context.copy(),
            "inpaint_rect": bounds,
            "edit_rect": edit_rect,
        }
        manager.run_canvas_inpaint = True
        page[12, 12] = 1
        manager.on_finish_inpaint(
            {
                "img": context,
                "inpainted": repaired,
                "mask": padded_mask,
                "inpaint_rect": bounds,
            }
        )
        self.assertEqual(failed, [True])
        self.assertEqual(len(finished), 1)
        self.assertIsNone(manager._canvas_inpaint_request)
        self.assertFalse(manager.run_canvas_inpaint)


class LamaMpeSkipTest(unittest.TestCase):
    def test_lama_large_skips_position_encoding(self):
        from modules.inpaint.base import LamaInpainterMPE, LamaLarge, torch

        if torch is None:
            self.skipTest("LaMa preprocessing requires PyTorch.")
        image = np.full((64, 64, 3), 255, np.uint8)
        mask = np.zeros((64, 64), np.uint8)
        mask[16:48, 16:48] = 255
        for cls, enabled in ((LamaLarge, False), (LamaInpainterMPE, True)):
            with self.subTest(inpainter=cls.__name__):
                module = cls()
                module.device = "cpu"
                calls = []

                def encode(value):
                    calls.append(1)
                    return mask, None, np.zeros((64, 64, 4), np.int32)

                module.model = SimpleNamespace(
                    mpe=object() if enabled else None,
                    load_masked_position_encoding=encode,
                )
                _, _, positions, directions, *_ = module.inpaint_preprocess(image, mask)
                if enabled:
                    self.assertEqual(calls, [1])
                    self.assertEqual(positions.dtype, torch.long)
                    self.assertEqual(directions.dtype, torch.long)
                else:
                    self.assertEqual(calls, [])
                    self.assertIsNone(positions)
                    self.assertIsNone(directions)


class QmlWorkerRectTest(unittest.TestCase):
    def test_worker_returns_selection_crop_with_larger_inference_window(self):
        root = Path(tempfile.mkdtemp(prefix="bt_qml_worker_rect_"))
        try:
            work = root / "work"
            work.mkdir()
            base = work / "page.png"
            Image.fromarray(np.full((40, 50, 3), 80, np.uint8)).save(base)
            mask_buf = io.BytesIO()
            Image.fromarray(np.full((10, 12), 255, np.uint8)).save(
                mask_buf, format="PNG"
            )
            job = {
                "work_dir": str(root / "isolated"),
                "base_image_path": str(base),
                "page_name": "page.png",
                "rect": [0, 0, 12, 10],
                "mask_png_b64": base64.b64encode(mask_buf.getvalue()).decode("ascii"),
                "mode": "rect",
                "inpainter": "lama_large_512px",
                "request_id": 7,
                "fake_inpaint": {"color": [10, 20, 30]},
            }
            job_path = work / "job.json"
            job_path.write_text(json.dumps(job), encoding="utf-8")
            worker = Path(APP_ROOT) / "ui_qml" / "qml_inpaint_worker.py"
            env = os.environ.copy()
            env["QT_QPA_PLATFORM"] = "offscreen"
            proc = subprocess.run(
                [sys.executable, "-u", str(worker), "--job", str(job_path)],
                cwd=APP_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            done = None
            for line in proc.stdout.splitlines():
                if line.startswith("BT_INPAINT_EVENT "):
                    event = json.loads(line[len("BT_INPAINT_EVENT "):])
                    if event.get("type") == "done":
                        done = event
            self.assertIsNotNone(done, proc.stdout + "\n" + proc.stderr)
            self.assertTrue(done.get("ok"), done)
            result = done["result"]
            self.assertEqual(result["rect"], [0, 0, 12, 10])
            self.assertEqual(result["inference_rect"][0], 0)
            self.assertEqual(result["inference_rect"][1], 0)
            self.assertGreater(result["inference_rect"][2], 12)
            self.assertGreater(result["inference_rect"][3], 10)
            self.assertEqual(result["request_id"], 7)
            crop = Image.open(io.BytesIO(base64.b64decode(result["crop_png_b64"])))
            self.assertEqual(crop.size, (12, 10))
        finally:
            import shutil

            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
