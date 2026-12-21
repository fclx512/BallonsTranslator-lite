#!/usr/bin/env python3
"""Headless region re-detect worker for the PySide6/QML front-end.

The QML process is pure PySide6 and must never import the legacy Qt stack;
real detection (ONNX/torch models, ``ui.region_redetect``) therefore runs in
this short-lived subprocess launched with the bundled project Python:

    <bundled-python> -u ui_qml/qml_region_redetect_worker.py --job <job.json>

Job JSON (written by ``ui_qml/region_redetect_bridge.py``)::

    {
      "work_dir": "...",                 # isolated config/log/cache root
      "project_dir": "...",              # project directory (read-only)
      "page_key": "001.jpg",             # key in project pages
      "image_path": ".../001.jpg",       # original page image
      "rect": [x1, y1, x2, y2],          # user box in page pixels
      "blocks": [ ... ],                 # current page blocks (QML snapshot)
      "detector_name": "ppocrv6_onnx",
      "device": "cpu",
      "detector_params": {...},          # optional config module params
      "ocr_module": "paddleocr_v6_onnx" | "",
      "fake_detector": {...}             # TEST ONLY: deterministic detector
    }

Protocol (stdout, one JSON object per line, prefix ``BT_REDETECT_EVENT ``;
other stdout/stderr lines are plain logs):

    started -> done

``done.ok`` is false on any failure with an explicit ``error`` message; the
bridge never treats a process exit without a ``done`` event as success.
"""

from __future__ import annotations

import argparse
import base64
import copy
import dataclasses
import json
import os
import sys
import traceback
from pathlib import Path

EVENT_PREFIX = "BT_REDETECT_EVENT "
PROTOCOL_VERSION = 1
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def emit(event: dict) -> None:
    event = dict(event)
    event.setdefault("protocol", PROTOCOL_VERSION)
    sys.stdout.write(
        EVENT_PREFIX
        + json.dumps(event, ensure_ascii=False, default=str)
        + "\n"
    )
    sys.stdout.flush()


def _done(ok: bool, result: dict | None = None, error: str = "") -> None:
    emit({"type": "done", "ok": bool(ok), "result": result or {}, "error": str(error or "")})


def _jsonable(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if hasattr(value, "tolist"):
        try:
            return _jsonable(value.tolist())
        except Exception:
            pass
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if dataclasses.is_dataclass(value):
        return _jsonable(dataclasses.asdict(value))
    return str(value)


def _isolate(work_dir: Path) -> None:
    """Redirect mutable shared paths so the real config/logs stay untouched."""
    from utils import shared

    shared.cache_data = None
    shared.CONFIG_PATH = str(work_dir / "config.json")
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
    config_path = Path(shared.CONFIG_PATH)
    if not config_path.exists():
        config_path.write_text("{}", encoding="utf-8")


class _ProjProxy:
    """Minimal project view consumed by ``ui.region_redetect.RegionRedetect``."""

    def __init__(self, directory: str, page_key: str, img, blocks):
        self.directory = directory
        self.current_img = page_key
        self.img_array = img
        self.img_valid = img is not None
        self.pages = {page_key: list(blocks)}
        self.mask_array = None

    def bump_page_image_generation(self, _page: str) -> None:
        return None

    def mask_dir(self):
        return os.path.join(self.directory, "mask")

    def save_mask(self, _page: str, _mask) -> bool:
        return False


def _legacy_fontformat(raw):
    from utils.fontformat import FontFormat

    data = raw if isinstance(raw, dict) else {}
    allowed = {f.name for f in dataclasses.fields(FontFormat)}
    filtered = {k: copy.deepcopy(v) for k, v in data.items() if k in allowed}
    try:
        return FontFormat(**filtered)
    except Exception:
        ff = FontFormat()
        for key in (
            "font_family",
            "font_size",
            "vertical",
            "alignment",
            "frgb",
            "srgb",
            "stroke_width",
            "font_weight",
            "italic",
            "underline",
            "strikeout",
            "line_spacing",
            "letter_spacing",
        ):
            if key in filtered:
                try:
                    setattr(ff, key, filtered[key])
                except Exception:
                    pass
        return ff


def _legacy_block(raw: dict, index: int):
    from utils.textblock import TextBlock

    raw = raw if isinstance(raw, dict) else {}
    xyxy = list(raw.get("xyxy") or [0, 0, 0, 0])[:4]
    try:
        x1, y1, x2, y2 = (float(v) for v in xyxy)
    except (TypeError, ValueError):
        x1 = y1 = x2 = y2 = 0.0
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    lines = copy.deepcopy(raw.get("lines") or [])
    if not lines and x2 > x1 and y2 > y1:
        # QML synthetic/demo blocks may only carry xyxy; synthesizing the
        # axis-aligned quad keeps overlap/order decisions meaningful.
        lines = [[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]]
    src_vertical = raw.get("src_is_vertical")
    if src_vertical is None:
        src_vertical = bool((raw.get("fontformat") or {}).get("vertical", False))
    blk = TextBlock(
        xyxy=[x1, y1, x2, y2],
        lines=lines,
        text=list(raw.get("text") or []),
        translation=str(raw.get("translation") or ""),
        rich_text=str(raw.get("rich_text") or ""),
        angle=raw.get("angle", 0),
        src_is_vertical=bool(src_vertical),
        fontformat=_legacy_fontformat(raw.get("fontformat")),
    )
    return blk


def _page_blocks(raw_blocks):
    return [
        _legacy_block(raw, idx)
        for idx, raw in enumerate(raw_blocks if isinstance(raw_blocks, list) else [])
        if isinstance(raw, dict)
    ]


class _FakeDetector:
    """Deterministic test detector (job["fake_detector"] only)."""

    name = "fake"

    def __init__(self, spec: dict, crop_rect: list[int]):
        self._spec = spec if isinstance(spec, dict) else {}
        self._cx1, self._cy1, self._cx2, self._cy2 = [int(v) for v in crop_rect]

    def detect(self, crop, _proj):
        import numpy as np

        from utils.textblock import TextBlock

        height, width = crop.shape[:2]

        def to_local_lines(item):
            lines = item.get("lines")
            if not lines:
                xyxy = item.get("xyxy")
                if not isinstance(xyxy, (list, tuple)) or len(xyxy) < 4:
                    return []
                x1, y1, x2, y2 = (float(v) for v in list(xyxy)[:4])
                lines = [[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]]
            local = []
            for line in lines:
                local_line = []
                for pnt in line:
                    local_line.append(
                        [float(pnt[0]) - self._cx1, float(pnt[1]) - self._cy1]
                    )
                local.append(local_line)
            return local

        blocks = []
        for item in self._spec.get("blocks") or []:
            if not isinstance(item, dict):
                continue
            lines = to_local_lines(item)
            if not lines:
                continue
            src_vertical = item.get("src_is_vertical")
            if src_vertical is None:
                src_vertical = bool((item.get("fontformat") or {}).get("vertical", False))
            blocks.append(
                TextBlock(
                    lines=lines,
                    src_is_vertical=bool(src_vertical),
                    text=list(item.get("text") or []),
                )
            )
        mask = None
        mask_rect = self._spec.get("mask_rect")
        if isinstance(mask_rect, (list, tuple)) and len(mask_rect) >= 4:
            mask = np.zeros((height, width), dtype=np.uint8)
            mx1, my1, mx2, my2 = (int(round(float(v))) for v in list(mask_rect)[:4])
            lx1 = max(0, min(width, mx1 - self._cx1))
            ly1 = max(0, min(height, my1 - self._cy1))
            lx2 = max(0, min(width, mx2 - self._cx1))
            ly2 = max(0, min(height, my2 - self._cy1))
            if lx2 > lx1 and ly2 > ly1:
                mask[ly1:ly2, lx1:lx2] = 255
        return mask, blocks

    def unload_model(self, empty_cache: bool = True) -> None:
        return None


def _serialize_block(blk) -> dict:
    ff = getattr(blk, "fontformat", None)
    ff_data = {}
    if ff is not None:
        try:
            ff_data = _jsonable(ff.to_serializable_dict())
        except Exception:
            try:
                ff_data = _jsonable(dataclasses.asdict(ff))
            except Exception:
                ff_data = {}
    text = getattr(blk, "text", None)
    if isinstance(text, str):
        text = [text]
    lines = getattr(blk, "lines", None)
    return {
        "xyxy": _jsonable(getattr(blk, "xyxy", [0, 0, 0, 0])),
        "lines": _jsonable(lines or []),
        "angle": _jsonable(getattr(blk, "angle", 0)),
        "src_is_vertical": bool(getattr(blk, "src_is_vertical", False)),
        "text": _jsonable(list(text or [])),
        "translation": str(getattr(blk, "translation", "") or ""),
        "rich_text": str(getattr(blk, "rich_text", "") or ""),
        "fontformat": ff_data,
    }


def _run_ocr(ocr_name: str, img, blocks) -> str:
    name = str(ocr_name or "").strip()
    if not name or name == "none_ocr":
        return ""
    try:
        from modules.base import init_module_registries
        from utils.config import pcfg
        from utils.registries import OCR

        init_module_registries("ocr")
        cls = OCR.resolve_module(name)
        if cls is None:
            raise RuntimeError(f"unknown OCR module: {name}")
        params = dict((pcfg.module.get_params("ocr") or {}).get(name) or {})
        module = cls(**params)
        module.run_ocr(img, blocks, split_textblk=True)
        return ""
    except Exception as exc:  # OCR failure does not block block insertion
        return str(exc)


def _job_config(job: dict) -> None:
    from utils.config import pcfg

    detector_name = str(job.get("detector_name") or "").strip()
    if detector_name:
        pcfg.region_redetect_detector = detector_name
    device = str(job.get("device") or "cpu").strip().lower() or "cpu"
    pcfg.region_redetect_device = device
    detector_params = job.get("detector_params")
    if isinstance(detector_params, dict) and detector_params:
        clean = {}
        for name, params in detector_params.items():
            if not isinstance(params, dict):
                continue
            entry = {}
            for key, value in params.items():
                if key == "description":
                    continue
                if isinstance(value, dict) and "value" in value:
                    entry[key] = copy.deepcopy(value["value"])
                else:
                    entry[key] = copy.deepcopy(value)
            clean[str(name)] = entry
        if detector_name and detector_name not in clean:
            clean[detector_name] = {}
        if detector_name:
            clean.setdefault(detector_name, {})["device"] = device
        pcfg.module.textdetector_params = clean
    elif detector_name:
        pcfg.module.textdetector_params = {detector_name: {"device": device}}
    ocr_params = job.get("ocr_params")
    if isinstance(ocr_params, dict) and ocr_params:
        pcfg.module.ocr_params = ocr_params


def _run(job: dict) -> dict:
    work_dir = Path(str(job.get("work_dir") or "")).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    _isolate(work_dir)
    os.chdir(ROOT)

    from utils.config import load_config
    from utils.io_utils import imread

    load_config(str(work_dir / "config.json"))
    _job_config(job)

    page_key = str(job.get("page_key") or "")
    rect = [int(round(float(v))) for v in (job.get("rect") or [0, 0, 0, 0])[:4]]
    image_path = str(job.get("image_path") or "")
    if not image_path and job.get("project_dir") and page_key:
        image_path = str(Path(str(job["project_dir"])) / page_key)
    img = imread(image_path) if image_path else None

    blocks = _page_blocks(job.get("blocks") or [])
    proj = _ProjProxy(str(job.get("project_dir") or ""), page_key, img, blocks)

    from ui.region_redetect import RedetectConfig, RegionRedetect

    config = RedetectConfig(device=str(job.get("device") or "cpu").strip().lower() or "cpu")
    fake_spec = job.get("fake_detector")
    if isinstance(fake_spec, dict):
        # Compute the same expanded/clamped crop rect RegionRedetect.plan uses
        # so page-coordinate fake lines can be shifted into crop coordinates.
        img_shape = img.shape[:2] if img is not None else (0, 0)
        x1, y1, x2, y2 = rect
        if x2 < x1:
            x1, x2 = x2, x1
        if y2 < y1:
            y1, y2 = y2, y1
        crop_rect = [
            max(0, x1 - config.expand),
            max(0, y1 - config.expand),
            min(int(img_shape[1]), x2 + config.expand),
            min(int(img_shape[0]), y2 + config.expand),
        ]
        task = RegionRedetect(
            proj,
            config=config,
            detector=_FakeDetector(fake_spec, crop_rect),
            detector_name="fake",
        )
    else:
        from modules.base import init_module_registries

        init_module_registries("textdetector")
        task = RegionRedetect(proj, config=config, detector_name=job.get("detector_name") or None)

    plan = task.plan(page_key, rect)
    ocr_error = ""
    if plan.ok:
        ocr_error = _run_ocr(str(job.get("ocr_module") or ""), img, plan.new_blocks)
    task.unload_detector()

    mask_b64 = ""
    if plan.mask is not None:
        try:
            import cv2
            import numpy as np

            mask = np.asarray(plan.mask)
            if mask.ndim > 2:
                mask = mask[..., 0]
            ok, encoded = cv2.imencode(".png", mask.astype(np.uint8))
            if ok:
                mask_b64 = base64.b64encode(encoded.tobytes()).decode("ascii")
        except Exception:
            mask_b64 = ""

    result = {
        "page_key": plan.page_key,
        "rect": _jsonable(plan.rect),
        "crop_rect": _jsonable(plan.crop_rect),
        "skip": plan.skip,
        "detector": plan.detector,
        "dropped_outside": int(plan.dropped_outside),
        "replaced_indices": _jsonable(plan.replaced_indices),
        "new_blocks": [_serialize_block(blk) for blk in plan.new_blocks],
        "mask_png_b64": mask_b64,
        "ocr_error": ocr_error,
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--job", required=True)
    args = parser.parse_args()
    try:
        with open(args.job, "r", encoding="utf-8") as handle:
            job = json.load(handle)
        if not isinstance(job, dict):
            raise RuntimeError("job must be a JSON object")
        emit({"type": "started", "page_key": str(job.get("page_key") or "")})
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
