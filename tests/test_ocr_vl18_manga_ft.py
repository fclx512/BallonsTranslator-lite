"""Regression tests for the PaddleOCR-VL-1.8 manga-ft (GGUF) OCR engine."""
import os
import os.path as osp
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

from modules.ocr import ocr_vl18_manga_ft as module_file
from modules.ocr.ocr_vl18_manga_ft import PaddleOCRVL18MangaFT, _LlamaServer

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))


class _FakeProcess:
    def __init__(self, returncode=None):
        self.returncode = returncode
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 0

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode or 0


class _FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


class _FakeSession:
    def __init__(self, health=None, post_response=None):
        self.trust_env = True
        self.health = health or _FakeResponse(200, {"status": "ok"})
        self.post_response = post_response
        self.posts = []
        self.closed = False

    def get(self, url, timeout=None):
        self.get_url = url
        if isinstance(self.health, Exception):
            raise self.health
        return self.health

    def post(self, url, json=None, timeout=None):
        self.post_url = url
        self.posts.append(json)
        if isinstance(self.post_response, Exception):
            raise self.post_response
        return self.post_response

    def close(self):
        self.closed = True


class LazyMetadataTest(unittest.TestCase):
    def setUp(self):
        from utils.lazy_registry import _scan_file

        specs = _scan_file(
            osp.join(APP_ROOT, "modules", "ocr", "ocr_vl18_manga_ft.py"), "ocr"
        )
        self.spec = next(s for s in specs if s.key == "paddleocr_vl_1_8_manga_ft")

    def test_metadata_scans_without_warnings(self):
        self.assertEqual(self.spec.metadata_warnings, [])
        self.assertTrue(self.spec.background_download_only)
        self.assertTrue(self.spec.requires_gpu)
        self.assertEqual(
            self.spec.model_package["dir"],
            "data/models/paddleocr_vl_1_8_manga_ft",
        )
        self.assertEqual(self.spec.model_package["size_hint"], "1.4 GB")

    def test_download_list_is_aligned_and_under_package(self):
        dfl = self.spec.download_file_list
        self.assertEqual(len(dfl), 2)
        for entry in dfl:
            self.assertEqual(len(entry["files"]), len(entry["save_files"]))
            self.assertTrue(
                all(
                    path.startswith("data/models/paddleocr_vl_1_8_manga_ft/")
                    for path in entry["save_files"]
                )
            )
        model_entry, runtime_entry = dfl
        self.assertEqual(len(model_entry["files"]), 3)
        self.assertEqual(
            len(model_entry["sha256_pre_calculated"]), len(model_entry["files"])
        )
        self.assertIn("PaddleOCR-VL-1.8-manga-ft-Q8_0.gguf", model_entry["files"])
        self.assertIn("PaddleOCR-VL-1.8-manga-ft-mmproj-BF16.gguf", model_entry["files"])
        self.assertEqual(runtime_entry["archived_files"], ["llama-b13526-bin-win-vulkan-x64.zip"])
        self.assertIn("llama-server.exe", runtime_entry["files"])
        self.assertIn(
            "data/models/paddleocr_vl_1_8_manga_ft/llama/llama-server.exe",
            runtime_entry["save_files"],
        )

    def test_registry_exposes_the_engine(self):
        import modules

        modules.init_module_registries()
        spec = modules.OCR.get("paddleocr_vl_1_8_manga_ft")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.model_package["dir"], "data/models/paddleocr_vl_1_8_manga_ft")
        package = next(
            p for p in modules.GET_MODEL_PACKAGES()
            if (p["module_type"], p["key"]) == ("ocr", "paddleocr_vl_1_8_manga_ft")
        )
        self.assertEqual(package["display_name"], "PaddleOCR-VL-1.8 manga-ft (GGUF)")


class EngineBehaviourTest(unittest.TestCase):
    def setUp(self):
        self.module = PaddleOCRVL18MangaFT()
        self.module.model = None

    def test_missing_packaged_files_raise_before_spawning(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(
            self.module.model_package, {"dir": directory}, clear=False
        ):
            with self.assertRaisesRegex(FileNotFoundError, "missing model"):
                self.module._load_model()

    def test_run_batch_expects_one_block(self):
        with self.assertRaisesRegex(ValueError, "one text block"):
            self.module._run_batch([object(), object()])

    def test_broken_inference_reaches_caller_without_partial_writeback(self):
        blocks = [
            types.SimpleNamespace(text=["before"]),
            types.SimpleNamespace(text=["before"]),
        ]
        with mock.patch.object(self.module, "all_model_loaded", return_value=True), \
             mock.patch.object(self.module, "crop_block", return_value=object()), \
             mock.patch.object(
                 self.module,
                 "_run_batch",
                 side_effect=[[["recognized"]], RuntimeError("server failure")],
             ):
            with self.assertRaisesRegex(RuntimeError, "server failure"):
                self.module._ocr_blk_list(object(), blocks)
        self.assertEqual([block.text for block in blocks], [["before"], ["before"]])

    def test_low_token_probability_tags_block(self):
        from utils.textblock import TextBlock

        block = TextBlock(text=[])
        self.module.model = mock.Mock()
        self.module.model.recognize.return_value = (["recognized"], 0.5)
        with mock.patch.object(self.module, "all_model_loaded", return_value=True), \
             mock.patch.object(
                 self.module,
                 "crop_block",
                 return_value=np.zeros((4, 4, 3), dtype=np.uint8),
             ):
            self.module._ocr_blk_list(object(), [block])
        self.assertEqual(block.text, ["recognized"])
        self.assertEqual(block.tags["ocr_low_conf"]["score"], 0.5)
        self.assertTrue(self.module.model.recognize.call_args.kwargs["with_confidence"])

    def test_high_token_probability_does_not_tag_block(self):
        from utils.textblock import TextBlock

        block = TextBlock(text=[])
        self.module.model = mock.Mock()
        self.module.model.recognize.return_value = (["recognized"], 0.99)
        with mock.patch.object(self.module, "all_model_loaded", return_value=True), \
             mock.patch.object(
                 self.module,
                 "crop_block",
                 return_value=np.zeros((4, 4, 3), dtype=np.uint8),
             ):
            self.module._ocr_blk_list(object(), [block])
        self.assertEqual(block.text, ["recognized"])
        self.assertNotIn("ocr_low_conf", block.tags)

    def test_unload_closes_the_server_process(self):
        server = mock.Mock()
        self.module.model = server
        self.module.unload_model()
        server.close.assert_called_once_with()
        self.assertIsNone(self.module.model)
        self.assertFalse(self.module.all_model_loaded())


class LlamaServerProtocolTest(unittest.TestCase):
    def _start_server(self, health=None):
        server = _LlamaServer("llama-server.exe", "model.gguf", "mmproj.gguf", "unused")
        server.port = 18080
        fake_session = _FakeSession(health=health)
        fake_process = _FakeProcess()
        log_path = osp.join(
            tempfile.gettempdir(), f"test_llama_vl18_manga_ft_{id(server)}.log"
        )
        self.addCleanup(lambda: os.path.exists(log_path) and os.remove(log_path))
        server.log_path = log_path
        with mock.patch.object(module_file.subprocess, "Popen", return_value=fake_process) as popen, \
             mock.patch.object(module_file.requests, "Session", return_value=fake_session):
            server.start()
        cmd = popen.call_args.args[0]
        return server, fake_session, fake_process, cmd

    def test_start_builds_multimodal_command_and_waits_for_health(self):
        server, fake_session, fake_process, cmd = self._start_server()
        self.assertIn("-m", cmd)
        self.assertIn("model.gguf", cmd)
        self.assertIn("--mmproj", cmd)
        self.assertIn("mmproj.gguf", cmd)
        self.assertIn("--jinja", cmd)
        self.assertIn("--mmproj-offload", cmd)
        self.assertEqual(cmd[cmd.index("-ngl") + 1], "99")
        self.assertEqual(cmd[cmd.index("--port") + 1], str(server.port))
        self.assertFalse(fake_session.trust_env)
        self.assertEqual(fake_session.get_url, "http://127.0.0.1:18080/health")
        server.close()
        self.assertTrue(fake_process.terminated)
        self.assertTrue(fake_session.closed)

    def test_startup_exit_surfaces_log_tail(self):
        server = _LlamaServer("llama-server.exe", "model.gguf", "mmproj.gguf", "unused")
        log_path = osp.join(
            tempfile.gettempdir(), f"test_llama_startup_fail_{id(server)}.log"
        )
        self.addCleanup(lambda: os.path.exists(log_path) and os.remove(log_path))
        server.log_path = log_path

        def fake_popen(*args, **kwargs):
            kwargs["stdout"].write(b"boom: missing vulkan driver\n")
            kwargs["stdout"].flush()
            return _FakeProcess(returncode=3)

        with mock.patch.object(module_file.subprocess, "Popen", side_effect=fake_popen), \
             mock.patch.object(module_file.requests, "Session", return_value=_FakeSession()):
            with self.assertRaisesRegex(RuntimeError, "missing vulkan driver"):
                server.start()

    def test_recognize_posts_image_and_splits_lines(self):
        server = _LlamaServer("llama-server.exe", "model.gguf", "mmproj.gguf", "unused")
        server.port = 18080
        response = _FakeResponse(
            200,
            {"choices": [{"message": {"content": " line one \n\nline two\n"}}]},
        )
        server.session = _FakeSession(post_response=response)
        server.process = _FakeProcess()
        lines = server.recognize(np.zeros((8, 8, 3), dtype=np.uint8), "OCR:", 128)
        self.assertEqual(lines, ["line one", "line two"])
        payload = server.session.posts[0]
        content = payload["messages"][0]["content"]
        self.assertEqual(content[0]["type"], "image_url")
        self.assertTrue(content[0]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertEqual(content[1], {"type": "text", "text": "OCR:"})
        self.assertEqual(payload["temperature"], 0)
        self.assertEqual(payload["max_tokens"], 128)
        self.assertEqual(
            server.session.post_url,
            "http://127.0.0.1:18080/v1/chat/completions",
        )
        server.close()

    def test_recognize_raises_on_http_error(self):
        server = _LlamaServer("llama-server.exe", "model.gguf", "mmproj.gguf", "unused")
        server.port = 18080
        server.session = _FakeSession(
            post_response=_FakeResponse(500, text="internal error")
        )
        server.process = _FakeProcess()
        with self.assertRaisesRegex(RuntimeError, "HTTP 500"):
            server.recognize(np.zeros((8, 8, 3), dtype=np.uint8), "OCR:", 128)
        server.close()

    def test_recognize_requests_logprobs_when_confidence_requested(self):
        import math

        server = _LlamaServer("llama-server.exe", "model.gguf", "mmproj.gguf", "unused")
        server.port = 18080
        response = _FakeResponse(
            200,
            {
                "choices": [
                    {
                        "message": {"content": "abc\n"},
                        "logprobs": {
                            "content": [
                                {"logprob": -0.01},
                                {"logprob": -0.4},
                                {"logprob": -0.02},
                            ]
                        },
                    }
                ]
            },
        )
        server.session = _FakeSession(post_response=response)
        server.process = _FakeProcess()
        lines, score = server.recognize(
            np.zeros((8, 8, 3), dtype=np.uint8), "OCR:", 128, with_confidence=True
        )
        self.assertEqual(lines, ["abc"])
        self.assertAlmostEqual(score, math.exp(-0.4))
        payload = server.session.posts[0]
        self.assertTrue(payload["logprobs"])
        self.assertEqual(payload["top_logprobs"], 1)
        server.close()

    def test_min_token_probability_handles_missing_logprobs(self):
        self.assertIsNone(module_file.min_token_probability({"choices": [{}]}))
        self.assertIsNone(
            module_file.min_token_probability(
                {"choices": [{"logprobs": {"content": []}}]}
            )
        )
        self.assertEqual(
            module_file.min_token_probability(
                {"choices": [{"logprobs": {"content": [{"logprob": 0.0}]}}]}
            ),
            1.0,
        )

    def test_recognize_raises_when_server_is_closed(self):
        server = _LlamaServer("llama-server.exe", "model.gguf", "mmproj.gguf", "unused")
        with self.assertRaisesRegex(RuntimeError, "not running"):
            server.recognize(np.zeros((8, 8, 3), dtype=np.uint8), "OCR:", 128)


if __name__ == "__main__":
    unittest.main(verbosity=2)
