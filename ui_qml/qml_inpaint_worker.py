#!/usr/bin/env python3
"""Headless canvas inpaint worker for the PySide6/QML front-end.

The QML process never imports PyQt6/qtpy/QtWidgets or torch; interactive
brush/rect/AI repairs therefore run in this bundled-Python subprocess:

    <bundled-python> -u ui_qml/qml_inpaint_worker.py --job <job.json>

Job JSON (written by ``ui_qml/inpaint_bridge.py``)::

    {
      "work_dir": "...",              # isolated config/log/cache root
      "config_path": ".../config.json",
      "base_image_path": ".../page.png",
      "page_name": "001.jpg",
      "rect": [x1, y1, x2, y2],       # painted mask bounds (page pixels)
      "mask_png_b64": "...",          # grayscale mask crop, same size as rect
      "mode": "brush" | "rect" | "ai",
      "inpainter": "" | "LLMInpaint", # optional engine override
      "request_id": 1,                # echoed back for stale-result checks
      "fake_inpaint": {...}           # TEST ONLY: deterministic fill
    }

Protocol (stdout, one JSON object per line, prefix ``BT_INPAINT_EVENT ``):

    started -> done

``done.result`` carries the user selection ``rect`` and a PNG crop (base64) of
the repaired selection, plus the larger ``inference_rect`` window used to give
local inpainters surrounding context. The controller composites the selection
crop onto the project's inpainted layer and records one unified undo command.
"""

from __future__ import annotations

import argparse
import base64
import copy
import io
import json
import os
import sys
import traceback
from pathlib import Path

EVENT_PREFIX = "BT_INPAINT_EVENT "
PROTOCOL_VERSION = 1
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def emit(event: dict) -> None:
    event = dict(event)
    event.setdefault("protocol", PROTOCOL_VERSION)
    sys.stdout.write(
        EVENT_PREFIX + json.dumps(event, ensure_ascii=False, default=str) + "\n"
    )
    sys.stdout.flush()


def _done(ok: bool, result: dict | None = None, error: str = "") -> None:
    emit(
        {
            "type": "done",
            "ok": bool(ok),
            "result": result or {},
            "error": str(error or ""),
        }
    )


def _isolate(work_dir: Path, config_path: Path) -> None:
    from utils import shared

    shared.cache_data = None
    shared.CONFIG_PATH = str(config_path)
    shared.LOGGING_PATH = str(work_dir / "logs")
    shared.DEFAULT_TEXTSTYLE_DIR = str(work_dir / "textstyles")
    shared.GLOBAL_STYLES_PATH = str(work_dir / "global_styles.json")
    shared.CUSTOM_THEME_PATH = str(work_dir / "custom_themes.json")
    shared.cache_dir = str(work_dir / "cache")
    shared.cache_path = str(work_dir / "cache" / "cache.json")
    shared.HEADLESS = True
    shared.FLAG_QT6 = True
    shared.USE_PYSIDE6 = False
    os.makedirs(shared.LOGGING_PATH, exist_ok=True)


def _merge_inpainter_params() -> None:
    from modules import GET_VALID_INPAINTERS, merge_config_module_params
    from modules.inpaint.base import InpainterBase
    from utils.config import pcfg
    from utils.registries import INPAINTERS

    InpainterBase.check_need_inpaint = bool(pcfg.module.check_need_inpaint)
    merge_config_module_params(
        pcfg.module.inpainter_params,
        GET_VALID_INPAINTERS(),
        INPAINTERS.get,
    )


def _decode_mask(raw_b64: str, width: int, height: int):
    import numpy as np
    from PIL import Image

    raw = base64.b64decode(str(raw_b64 or ""))
    image = Image.open(io.BytesIO(raw)).convert("L")
    if image.size != (width, height):
        raise RuntimeError(
            f"Mask crop size mismatch: expected {width}x{height}, got {image.size[0]}x{image.size[1]}"
        )
    return np.asarray(image, dtype=np.uint8)


def _encode_png(array) -> str:
    import numpy as np
    from PIL import Image

    arr = np.asarray(array)
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(arr).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _fake_repair(img_crop, mask_pad, spec: dict):
    import numpy as np

    color = spec.get("color") if isinstance(spec, dict) else None
    if not isinstance(color, (list, tuple)) or len(color) < 3:
        color = [200, 30, 30]
    result = np.array(img_crop, copy=True)
    region = mask_pad > 127
    if result.ndim == 3:
        result[region] = np.array([int(v) for v in color[:3]], dtype=np.uint8)
    else:
        result[region] = int(sum(color[:3]) / 3)
    return result


def _run(job: dict) -> dict:
    work_dir = Path(str(job.get("work_dir") or "")).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    config_path = work_dir / "config.json"
    if not config_path.is_file():
        config_path.write_text("{}", encoding="utf-8")
    _isolate(work_dir, config_path)
    from utils import shared

    emit({"type": "stage", "stage": "preparing"})
    shared.load_cache()
    os.chdir(ROOT)

    import cv2
    import numpy as np
    from utils.config import load_config, pcfg
    from utils.imgproc_utils import (
        QwenPadding,
        enlarge_window,
        inpaint_crop,
        qwen_inpaint_window,
    )
    from utils.io_utils import imread
    from utils.lazy_registry import init_lazy_module_registries

    load_config(str(config_path))
    init_lazy_module_registries()
    import modules as _modules  # noqa: F401
    _merge_inpainter_params()

    base_path = str(job.get("base_image_path") or "")
    if not base_path or not os.path.isfile(base_path):
        raise RuntimeError(f"Base image not found: {base_path}")
    img = imread(base_path)
    if img is None:
        raise RuntimeError(f"Failed to read base image: {base_path}")
    page_h, page_w = img.shape[:2]

    rect_raw = [int(round(float(v))) for v in (job.get("rect") or [0, 0, 0, 0])[:4]]
    x1, y1, x2, y2 = rect_raw
    x1 = max(0, min(page_w, x1))
    x2 = max(0, min(page_w, x2))
    y1 = max(0, min(page_h, y1))
    y2 = max(0, min(page_h, y2))
    if x2 <= x1 or y2 <= y1:
        raise RuntimeError("Empty inpaint region")
    rect = [x1, y1, x2, y2]
    mask = _decode_mask(str(job.get("mask_png_b64") or ""), x2 - x1, y2 - y1)
    if not np.any(mask > 127):
        raise RuntimeError("Empty inpaint mask")

    mode = str(job.get("mode") or "brush")
    fake_spec = job.get("fake_inpaint")
    if isinstance(fake_spec, dict):
        engine_name = "fake"
        engine = None
        qwen_active = False
    else:
        engine_name = str(job.get("inpainter") or "").strip()
        if not engine_name:
            engine_name = "LLMInpaint" if mode == "ai" else str(pcfg.module.inpainter)
        if mode == "ai" and not str(job.get("inpainter") or "").strip():
            engine_name = "LLMInpaint"
        from utils.registries import INPAINTERS

        cls = INPAINTERS.resolve_module(engine_name)
        if cls is None:
            raise RuntimeError(f"Unknown inpainting module: {engine_name}")
        params = (pcfg.module.get_params("inpainter") or {}).get(engine_name)
        kwargs = copy.deepcopy(params) if isinstance(params, dict) else {}
        engine = cls(**kwargs) if kwargs else cls()
        qwen_active = engine_name == "qwen-image-2-1-turbo"

    padding = getattr(getattr(pcfg, "drawpanel", None), "qwen_padding", None)
    if not isinstance(padding, QwenPadding):
        padding = QwenPadding()
    is_rgba = img.ndim == 3 and img.shape[2] == 4
    is_llm = engine_name == "LLMInpaint"
    alpha_region = None
    if qwen_active:
        alpha_bounds = None
        if is_rgba:
            # Preserve each tool's original alpha neighborhood as RGB padding changes.
            alpha_bounds = (
                qwen_inpaint_window(rect, page_w, page_h, QwenPadding(minimum=0))
                if mode == "rect"
                else enlarge_window(rect, page_w, page_h)
            )
        img_crop, mask_pad, bounds, alpha_region = inpaint_crop(
            img, mask, rect, padding, alpha_bounds=alpha_bounds
        )
        options = {"qwen_padding": padding}
        if alpha_region is not None:
            options["alpha_region"] = alpha_region
    elif mode == "rect" and not is_llm:
        # Give local rectangle inpainters surrounding pixels, including at page
        # corners, while keeping alpha sampling inside the selection.
        alpha_bounds = rect if is_rgba else None
        img_crop, mask_pad, bounds, alpha_region = inpaint_crop(
            img, mask, rect, QwenPadding(minimum=0), alpha_bounds=alpha_bounds
        )
        options = {}
        if alpha_region is not None:
            options["alpha_region"] = alpha_region
    else:
        bounds = enlarge_window(rect, page_w, page_h)
        left, top, right, bottom = bounds
        if right <= left or bottom <= top:
            raise RuntimeError("Inpaint window is empty")
        mask_pad = cv2.copyMakeBorder(
            mask,
            max(0, y1 - top),
            max(0, bottom - y2),
            max(0, x1 - left),
            max(0, right - x2),
            cv2.BORDER_CONSTANT,
            value=0,
        )
        img_crop = img[top:bottom, left:right]
        options = {}

    if isinstance(fake_spec, dict):
        emit({"type": "stage", "stage": "inferring"})
        inpainted_crop = _fake_repair(img_crop, mask_pad, fake_spec)
    else:
        emit({"type": "stage", "stage": "loading_model"})
        try:
            loaded = getattr(engine, "all_model_loaded", None)
            if callable(loaded) and not loaded():
                loader = getattr(engine, "load_model", None)
                if callable(loader):
                    loader()
            emit({"type": "stage", "stage": "inferring"})
            inpainted_crop = engine.inpaint(img_crop, mask_pad, **options)
        finally:
            unload = getattr(engine, "unload_model", None)
            if callable(unload):
                try:
                    unload(empty_cache=True)
                except Exception:
                    pass

    if inpainted_crop is None:
        raise RuntimeError("Inpainter returned no image")
    inpainted_crop = np.asarray(inpainted_crop)
    expected_shape = (bounds[3] - bounds[1], bounds[2] - bounds[0])
    if inpainted_crop.shape[:2] != expected_shape:
        raise RuntimeError("Inpainter returned an unexpected crop size")
    # Inference may read extra context, but the callback owns only the selection.
    left, top, _right, _bottom = bounds
    sx1, sy1 = x1 - left, y1 - top
    sx2, sy2 = x2 - left, y2 - top
    if sx2 <= sx1 or sy2 <= sy1:
        raise RuntimeError("Selection is outside the inference window")
    emit({"type": "stage", "stage": "writing_result"})
    selection_crop = inpainted_crop[sy1:sy2, sx1:sx2]
    return {
        "rect": [int(v) for v in rect],
        "inference_rect": [int(v) for v in bounds],
        "crop_png_b64": _encode_png(selection_crop),
        "engine": engine_name,
        "mode": mode,
        "request_id": job.get("request_id"),
        "page_name": str(job.get("page_name") or ""),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--job", required=True)
    args = parser.parse_args()
    try:
        with open(args.job, "r", encoding="utf-8") as handle:
            job = json.load(handle)
        if not isinstance(job, dict):
            raise RuntimeError("job must be a JSON object")
        emit({"type": "started", "page_name": str(job.get("page_name") or "")})
        result = _run(job)
        _done(True, result)
        return 0
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        try:
            sys.stderr.flush()
        except Exception:
            pass
        _done(False, {}, f"{type(exc).__name__}: {exc}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
