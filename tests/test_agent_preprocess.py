"""Headless preprocessing runner contract (config isolation + worker protocol)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from ui_qml import agent_preprocess as preprocess  # noqa: E402


class PreprocessHelperTest(unittest.TestCase):
    def test_stage_parsing(self) -> None:
        self.assertEqual(preprocess.parse_stages(None), ["recognize", "inpaint"])
        self.assertEqual(
            preprocess.parse_stages("ocr,repair,translate"),
            ["recognize", "inpaint", "translate"],
        )
        self.assertEqual(
            preprocess.parse_stages("recognize", translate=True),
            ["recognize", "translate"],
        )
        with self.assertRaises(preprocess.PreprocessError):
            preprocess.parse_stages("bogus")

    def test_page_spec(self) -> None:
        self.assertIsNone(preprocess._parse_pages(None, 5))
        self.assertEqual(preprocess._parse_pages("0,2-3", 5), [0, 2, 3])
        with self.assertRaises(preprocess.PreprocessError):
            preprocess._parse_pages("9", 5)

    def test_heavy_cuda_inpainter_rejected_on_cpu(self) -> None:
        with self.assertRaises(preprocess.PreprocessError) as ctx:
            preprocess.ensure_inpainter_usable(
                "qwen-image-2-1-turbo", cpu=True, pipeline_python=sys.executable
            )
        self.assertIn("CUDA", str(ctx.exception))
        # Low-footprint inpainters are always allowed.
        preprocess.ensure_inpainter_usable(
            "patchmatch", cpu=True, pipeline_python=sys.executable
        )
        preprocess.ensure_inpainter_usable(
            "lg_inpaint", cpu=True, pipeline_python=sys.executable
        )

    def test_missing_root_environment_prompts_download(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(preprocess.PreprocessError) as ctx:
                preprocess.root_pipeline_python(tmp)
            message = str(ctx.exception)
            self.assertIn("ballontrans_pylibs_win", message)
            self.assertIn("下载", message)

    def test_config_overrides_and_stage_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            cfg.write_text(
                json.dumps(
                    {
                        "module": {
                            "textdetector": "old_det",
                            "ocr": "old_ocr",
                            "inpainter": "old_inp",
                            "translator": "None",
                            "enable_detect": False,
                            "enable_ocr": False,
                            "enable_inpaint": False,
                            "render_after_pipeline": True,
                        }
                    }
                ),
                encoding="utf-8",
            )
            result = preprocess.build_preprocess_config(
                config_path=cfg,
                stages=("recognize", "inpaint"),
                detector="ysgyolo",
                ocr="paddleocr_v6_onnx",
                inpainter="patchmatch",
                source_lang="Japanese",
                target_lang="Chinese",
                pipeline_python=sys.executable,
            )
            module = result["module"]
            self.assertEqual(module["textdetector"], "ysgyolo")
            self.assertEqual(module["ocr"], "paddleocr_v6_onnx")
            self.assertEqual(module["inpainter"], "patchmatch")
            self.assertEqual(module["translate_source"], "Japanese")
            self.assertEqual(module["translate_target"], "Chinese")
            self.assertTrue(module["enable_detect"])
            self.assertTrue(module["enable_ocr"])
            self.assertTrue(module["enable_inpaint"])
            self.assertFalse(module["render_after_pipeline"])

            with self.assertRaises(preprocess.PreprocessError):
                preprocess.build_preprocess_config(
                    config_path=cfg,
                    stages=("recognize", "translate"),
                    pipeline_python=sys.executable,
                )
            translated = preprocess.build_preprocess_config(
                config_path=cfg,
                stages=("recognize", "translate"),
                translator="LLM_API_Translator",
                pipeline_python=sys.executable,
            )
            self.assertTrue(translated["module"]["enable_translate"])


class _FakeWorkerMixin:
    def _make_fake_worker(self, root: Path, status: str = "succeeded") -> Path:
        script = root / "fake_worker.py"
        script.write_text(
            "import json, sys\n"
            "job = json.loads(open(sys.argv[2], encoding='utf-8').read())\n"
            "print('BT_PIPE_EVENT ' + json.dumps({'type': 'log', 'message': 'fake log'}))\n"
            "print('BT_PIPE_EVENT ' + json.dumps({\n"
            "  'type': 'done',\n"
            f"  'status': {status!r},\n"
            "  'message': 'fake done',\n"
            "  'summary': {'completed': [job['project_dir']], 'skipped': [], 'failed': {}, 'errors': []},\n"
            "}))\n",
            encoding="utf-8",
        )
        return script


class PreprocessWorkerProtocolTest(_FakeWorkerMixin, unittest.TestCase):
    def _make_project(self, root: Path) -> Path:
        project = root / "proj"
        project.mkdir()
        (project / "001.png").write_bytes(b"fake image bytes")
        (project / "imgtrans_proj.json").write_text(
            json.dumps(
                {
                    "directory": str(project),
                    "current_img": "001.png",
                    "pages": {"001.png": [{"xyxy": [0, 0, 10, 10], "text": ["x"]}]},
                }
            ),
            encoding="utf-8",
        )
        return project

    def _write_config(self, root: Path) -> Path:
        cfg = root / "base_config.json"
        cfg.write_text(json.dumps({"module": {"translator": "None"}}), encoding="utf-8")
        return cfg

    def test_runs_stages_and_writes_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = self._make_project(root)
            work = root / "work"
            cfg = self._write_config(root)
            worker = self._make_fake_worker(root)
            result = preprocess.run_preprocess(
                project,
                work,
                stages="recognize,inpaint",
                config_path=cfg,
                pipeline_python=sys.executable,
                worker_script=worker,
                repo_root=root,
            )
            self.assertTrue(result["ok"])
            self.assertEqual(result["blocks"], 1)
            self.assertEqual(
                [stage["stage"] for stage in result["stages"]],
                ["recognize", "inpaint"],
            )
            report = json.loads((work / "preprocess.json").read_text(encoding="utf-8"))
            self.assertTrue(report["ok"])
            self.assertEqual(report["type"], "preprocess_report")
            self.assertTrue((work / "preprocess" / "config.json").is_file())
            self.assertTrue((work / "preprocess" / "job_recognize.json").is_file())
            self.assertTrue((work / "preprocess" / "job_inpaint.json").is_file())
            job = json.loads(
                (work / "preprocess" / "job_recognize.json").read_text(encoding="utf-8")
            )
            self.assertEqual(job["task_mode"], "recognize")
            self.assertFalse(job["render_after_pipeline"])

    def test_failed_stage_raises_and_records_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = self._make_project(root)
            work = root / "work"
            cfg = self._write_config(root)
            worker = self._make_fake_worker(root, status="failed")
            with self.assertRaises(preprocess.PreprocessError):
                preprocess.run_preprocess(
                    project,
                    work,
                    stages="recognize",
                    config_path=cfg,
                    pipeline_python=sys.executable,
                    worker_script=worker,
                    repo_root=root,
                )
            report = json.loads((work / "preprocess.json").read_text(encoding="utf-8"))
            self.assertFalse(report["ok"])
            self.assertIn("recognize", report["error"])


if __name__ == "__main__":
    unittest.main()
