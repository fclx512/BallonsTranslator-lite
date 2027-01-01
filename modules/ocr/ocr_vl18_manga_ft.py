"""PaddleOCR-VL-1.8 manga-ft (GGUF) recognition of detector-provided text blocks.

Same architecture as the official PaddleOCR-VL-1.8 recognizer, fine-tuned on
manga crops (speech balloons, narration, drawn sound effects) and shipped as
GGUF weights for ``llama.cpp``. This module runs the bundled ``llama-server``
(Vulkan build, see ``download_file_list``) as a local child process and talks
to its OpenAI-compatible endpoint; PyTorch and ``transformers`` are not used.

Behaviour notes:

1. **Recognizer only.** Detection still comes from the project's detectors;
   crops use the same axis-aligned whole-block convention as the official
   engine (``PaddleOCRVLBase.crop_block``).
2. **Prompt is ``OCR:`` (main text).** The fine-tune also understands
   ``OCR2:`` (furigana / sub-text), but furigana must not enter the source
   text handed to translation, so ``OCR2:`` is deliberately not merged here.
3. **Greedy decoding, bounded output.** Requests use ``temperature=0`` and
   ``max_tokens`` from the ``max_new_tokens`` parameter. Keep the bound
   moderate: like the base model, ambiguous short crops can repeat.
4. **NFKC-style normalization is baked into the fine-tune.** Full-width
   punctuation may come back as ASCII (``？`` -> ``?``); do not post-process
   it away when comparing outputs against the official checkpoint.
5. **Model files are a self-contained package.** ``data/models/
   paddleocr_vl_1_8_manga_ft/`` holds Q8_0 decoder + BF16 mmproj (pinned
   HuggingFace revision, Q8_0 was measured output-identical to BF16 by the
   publisher) and the minimal llama.cpp Vulkan runtime under ``llama/``.
   The weights are declared per-file with hashes; the runtime is a pinned
   GitHub release archive extracted into ``llama/``.
6. **Failures propagate.** A missing/failed llama-server or failed request
   raises to the pipeline error UI instead of writing partial/blank text.
"""

import atexit
import base64
import io
import math
import os
import os.path as osp
import socket
import subprocess
import time
from typing import List

import numpy as np
import requests

from utils.block_tags import apply_ocr_confidence_tag

from .base import register_OCR
from .ocr_vl_manga import PaddleOCRVLBase

_MODEL_DIR = "data/models/paddleocr_vl_1_8_manga_ft"
_MODEL_FILE = "PaddleOCR-VL-1.8-manga-ft-Q8_0.gguf"
_MMPROJ_FILE = "PaddleOCR-VL-1.8-manga-ft-mmproj-BF16.gguf"
_SERVER_REL = "llama/llama-server.exe"
_STARTUP_TIMEOUT = 120.0
_REQUEST_TIMEOUT = 300.0

# llama-server token logprobs: min per-token probability below this threshold
# flags the block. 2027-01 样张 27 块实测 normal >0.97, suspicious 0.28-0.92;
# kept next to the request code so model-card/docs can reference one number.
GGUF_OCR_CONF_TAG_THRESHOLD = 0.95


def min_token_probability(payload) -> float | None:
    """Extract the minimum token probability from a chat-completion payload."""
    try:
        content = payload["choices"][0]["logprobs"]["content"]
    except (KeyError, IndexError, TypeError):
        return None
    if not isinstance(content, list):
        return None
    probs: list[float] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        logprob = item.get("logprob")
        if isinstance(logprob, bool) or not isinstance(logprob, (int, float)):
            continue
        value = float(logprob)
        if not math.isfinite(value):
            continue
        probs.append(math.exp(max(-50.0, min(0.0, value))))
    if not probs:
        return None
    return float(max(0.0, min(1.0, min(probs))))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _LlamaServer:
    """Owns one ``llama-server`` child process and its HTTP session."""

    def __init__(self, server_path: str, model_path: str, mmproj_path: str, log_path: str):
        self.server_path = server_path
        self.model_path = model_path
        self.mmproj_path = mmproj_path
        self.log_path = log_path
        self.port = _free_port()
        self.process = None
        self.session = None
        self._log_file = None
        self._closed = False

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        cmd = [
            self.server_path,
            "-m", self.model_path,
            "--mmproj", self.mmproj_path,
            "--jinja",
            "-ngl", "99",
            "--mmproj-offload",
            "-c", "4096",
            "-np", "1",
            "-fa", "on",
            "--temp", "0",
            "--host", "127.0.0.1",
            "--port", str(self.port),
        ]
        os.makedirs(osp.dirname(self.log_path), exist_ok=True)
        self._log_file = open(self.log_path, "wb")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.process = subprocess.Popen(
                cmd,
                cwd=osp.dirname(self.server_path),
                stdin=subprocess.DEVNULL,
                stdout=self._log_file,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
        except OSError:
            self._close_log()
            raise
        atexit.register(self.close)
        self.session = requests.Session()
        self.session.trust_env = False
        deadline = time.monotonic() + _STARTUP_TIMEOUT
        last_error = ""
        try:
            while time.monotonic() < deadline:
                returncode = self.process.poll()
                if returncode is not None:
                    raise RuntimeError(
                        f"llama-server exited during startup (code {returncode}): "
                        f"{self._log_tail()}"
                    )
                try:
                    response = self.session.get(
                        f"{self.base_url}/health", timeout=2
                    )
                    if response.status_code == 200:
                        return
                    last_error = response.text[:200]
                except requests.RequestException as exc:
                    last_error = str(exc)
                time.sleep(0.2)
            raise RuntimeError(
                f"llama-server did not become ready within {_STARTUP_TIMEOUT:.0f}s "
                f"({last_error}): {self._log_tail()}"
            )
        except Exception:
            self.close()
            raise

    def _log_tail(self, lines: int = 8) -> str:
        try:
            with open(self.log_path, "rb") as stream:
                tail = stream.read().decode("utf-8", "replace").splitlines()
            return " | ".join(tail[-lines:]) or "(empty log)"
        except OSError:
            return "(no log)"

    def recognize(
        self,
        image: np.ndarray,
        prompt: str,
        max_tokens: int,
        *,
        with_confidence: bool = False,
    ):
        if self.session is None or self.process is None:
            raise RuntimeError("llama-server is not running.")
        from PIL import Image

        buffer = io.BytesIO()
        Image.fromarray(np.ascontiguousarray(image)).convert("RGB").save(
            buffer, format="PNG"
        )
        data_uri = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
        payload = {
            "model": "paddleocr-vl-1.8-manga-ft",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_uri}},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
            "temperature": 0,
            "max_tokens": int(max_tokens),
            "stream": False,
        }
        if with_confidence:
            payload["logprobs"] = True
            payload["top_logprobs"] = 1
        try:
            response = self.session.post(
                f"{self.base_url}/v1/chat/completions",
                json=payload,
                timeout=_REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise RuntimeError(f"llama-server request failed: {exc}") from exc
        if response.status_code != 200:
            raise RuntimeError(
                f"llama-server returned HTTP {response.status_code}: "
                f"{response.text[:300]}"
            )
        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(
                f"Unexpected llama-server response: {response.text[:300]}"
            ) from exc
        lines = [line.strip() for line in (content or "").splitlines()]
        lines = [line for line in lines if line]
        if with_confidence:
            return lines, min_token_probability(data)
        return lines

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            atexit.unregister(self.close)
        except Exception:
            pass
        if self.session is not None:
            self.session.close()
            self.session = None
        process = self.process
        self.process = None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        self._close_log()

    def _close_log(self) -> None:
        if self._log_file is not None:
            try:
                self._log_file.close()
            except OSError:
                pass
            self._log_file = None


@register_OCR("paddleocr_vl_1_8_manga_ft")
class PaddleOCRVL18MangaFT(PaddleOCRVLBase):
    params = {
        "max_new_tokens": {
            "type": "selector",
            "options": [128, 256, 512, 1024],
            "value": 256,
            "description": "Maximum output length per text block. Keep 256 for dialogue; try 512 or 1024 if dense text is cut off. Higher limits can take longer.",
        },
        "description": "PaddleOCR-VL-1.8 manga-ft (GGUF) — manga-fine-tuned recognition via a local llama.cpp server; GPU required.",
    }
    requires_packages = []
    requires_gpu = True
    background_download_only = True
    _load_model_keys = {"model"}
    model_package = {
        "name": "PaddleOCR-VL-1.8 manga-ft (GGUF)",
        "dir": "data/models/paddleocr_vl_1_8_manga_ft",
        "size_hint": "1.4 GB",
    }
    # Literal paths are required by the lazy metadata scanner (no f-strings).
    download_file_list = [
        {
            "url": "https://huggingface.co/rroke/PaddleOCR-VL-1.8-manga-ft-GGUF/resolve/b1dd79235f0565edf769cf6933a34208b59140b3/",
            "concatenate_url_filename": 1,
            "files": [
                "PaddleOCR-VL-1.8-manga-ft-Q8_0.gguf",
                "PaddleOCR-VL-1.8-manga-ft-mmproj-BF16.gguf",
                "LICENSE",
            ],
            "save_files": [
                "data/models/paddleocr_vl_1_8_manga_ft/PaddleOCR-VL-1.8-manga-ft-Q8_0.gguf",
                "data/models/paddleocr_vl_1_8_manga_ft/PaddleOCR-VL-1.8-manga-ft-mmproj-BF16.gguf",
                "data/models/paddleocr_vl_1_8_manga_ft/LICENSE",
            ],
            "sha256_pre_calculated": [
                "f98fe9cfe5e5de824b762a72c1825afd9aad45d33d094b2fcc9987cd1e09bbe6",
                "c6207ae548c0905121d90558415cdf095230e09efcf60d8569554be0afbbd5ba",
                "b8c4d7deccd236af023af1c88c4d4e8f0fc2f41914e0fb23a3ec9678fb5a8456",
            ],
        },
        {
            "url": "https://github.com/ggml-org/llama.cpp/releases/download/b13526/llama-b13526-bin-win-vulkan-x64.zip",
            "archived_files": ["llama-b13526-bin-win-vulkan-x64.zip"],
            "archive_sha256_pre_calculated": "c33bd0cfc352f926aed876feee6648c48e95ca96c06e4bf4a2d8024ff1ceeb61",
            "files": [
                "ggml-base.dll",
                "ggml-cpu-alderlake.dll",
                "ggml-cpu-cannonlake.dll",
                "ggml-cpu-cascadelake.dll",
                "ggml-cpu-cooperlake.dll",
                "ggml-cpu-haswell.dll",
                "ggml-cpu-icelake.dll",
                "ggml-cpu-ivybridge.dll",
                "ggml-cpu-piledriver.dll",
                "ggml-cpu-sandybridge.dll",
                "ggml-cpu-sapphirerapids.dll",
                "ggml-cpu-skylakex.dll",
                "ggml-cpu-sse42.dll",
                "ggml-cpu-x64.dll",
                "ggml-cpu-zen4.dll",
                "ggml-vulkan.dll",
                "ggml.dll",
                "libomp.dll",
                "llama-common.dll",
                "llama-server-impl.dll",
                "llama-server.exe",
                "llama.dll",
                "mtmd.dll",
                "LICENSE-LLVM-OpenMP",
            ],
            "save_files": [
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-base.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-alderlake.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-cannonlake.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-cascadelake.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-cooperlake.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-haswell.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-icelake.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-ivybridge.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-piledriver.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-sandybridge.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-sapphirerapids.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-skylakex.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-sse42.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-x64.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-cpu-zen4.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml-vulkan.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/ggml.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/libomp.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/llama-common.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/llama-server-impl.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/llama-server.exe",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/llama.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/mtmd.dll",
                "data/models/paddleocr_vl_1_8_manga_ft/llama/LICENSE-LLVM-OpenMP",
            ],
        },
    ]

    def _load_model(self):
        model_dir = osp.abspath(self.model_package["dir"])
        model_path = osp.join(model_dir, _MODEL_FILE)
        mmproj_path = osp.join(model_dir, _MMPROJ_FILE)
        server_path = osp.join(model_dir, _SERVER_REL)
        for label, path in (
            ("model", model_path),
            ("mmproj", mmproj_path),
            ("llama-server", server_path),
        ):
            if not osp.isfile(path):
                raise FileNotFoundError(f"{self._model_name}: missing {label}: {path}")
        from utils import shared

        log_path = osp.join(shared.LOGGING_PATH, "llama_vl18_manga_ft.log")
        server = _LlamaServer(server_path, model_path, mmproj_path, log_path)
        try:
            server.start()
        except Exception:
            self.unload_model(empty_cache=True)
            raise
        self.model = server
        self.logger.info(
            f"{self._model_name} loaded via llama-server on 127.0.0.1:{server.port}."
        )

    def unload_model(self, empty_cache=False):
        server = getattr(self, "model", None)
        if server is not None and hasattr(server, "close"):
            server.close()
        return super().unload_model(empty_cache=empty_cache)

    def _run_batch(self, images: List[np.ndarray]) -> List[str]:
        if len(images) != 1:
            raise ValueError("PaddleOCR-VL-1.8 manga-ft expects one text block per call.")
        if self.model is None:
            raise RuntimeError(f"{self._model_name} is not loaded.")
        self._last_batch_scores = []
        lines, score = self.model.recognize(
            images[0],
            prompt="OCR:",
            max_tokens=int(self.get_param_value("max_new_tokens")),
            with_confidence=True,
        )
        self._last_batch_scores = [score]
        return [lines]

    def _ocr_blk_list(self, img, blk_list, *args, **kwargs):
        if not blk_list:
            return
        if not self.all_model_loaded():
            self.load_model()
        self._last_batch_scores = []
        recognized = []
        for index, block in enumerate(blk_list):
            crop = self.crop_block(img, block)
            if crop is None:
                self.logger.warning(f"Block {index} has no usable quadrilateral, skipped.")
                continue
            lines = self._run_batch([crop])[0]
            scores = getattr(self, "_last_batch_scores", None) or []
            score = scores.pop(0) if scores else None
            recognized.append((block, lines, score))
        for block, lines, score in recognized:
            block.text = lines
            if score is not None:
                apply_ocr_confidence_tag(block, score, GGUF_OCR_CONF_TAG_THRESHOLD)
