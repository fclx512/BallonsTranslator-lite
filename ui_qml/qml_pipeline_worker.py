#!/usr/bin/env python3
"""Headless pipeline worker for the PySide6/QML front-end.

The QML process is pure PySide6 and must never import PyQt6 / qtpy /
QtWidgets.  Real pipeline execution therefore happens in this subprocess,
launched with the bundled project Python (PyQt6 + torch + model modules):

    <bundled-python> -u ui_qml/qml_pipeline_worker.py --job <job.json>

Job JSON (written by ``ui_qml/pipeline_bridge.py::PipelineBridge``)::

    {
      "config_path": ".../config.json",   # isolated copy, never config/config.json
      "project_dir": ".../project",       # real or isolated project copy
      "project_json": "imgtrans_proj.json" | null,
      "pages": ["001.jpg", ...],          # explicit page names; null = all pages
      "task_mode": "recognize|translate|inpaint|render",
      "overwrite": false,
      "render_after_pipeline": true,
      "work_dir": "...",                  # isolated logs/cache/text styles
      "cancel_flag": ".../cancel.flag"    # bridge creates it to request stop
    }

Protocol (stdout, one JSON object per line, prefixed with
``BT_PIPE_EVENT ``; all other stdout/stderr lines are plain logs):

    started -> phase/page -> done

``done.status`` is ``succeeded`` / ``cancelled`` / ``failed``; the bridge
never treats a process exit without a ``done`` event as success.

Pipeline semantics mirror the desktop path (``ui/pipeline_runner.py::
PipelineRunner`` + ``ui/batch_ops.py::BatchWriteback`` + the same per-page
post-processing/settlement used by ``ui/pipeline_tasks.py``), without
importing QtWidgets into the QML process.  Result rendering reuses
``ui/pipeline_render.py::render_page_image`` in this offscreen subprocess.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

EVENT_PREFIX = "BT_PIPE_EVENT "
PROTOCOL_VERSION = 1
ROOT = Path(__file__).resolve().parent.parent


def emit(event: dict) -> None:
    """Write one protocol event to stdout (flushed immediately)."""
    event = dict(event)
    event.setdefault("protocol", PROTOCOL_VERSION)
    sys.stdout.write(EVENT_PREFIX + json.dumps(event, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def log(message: str, level: str = "info") -> None:
    emit({"type": "log", "level": level, "message": str(message)})


class WorkerError(RuntimeError):
    """User/configuration-facing startup error (no traceback needed)."""


def _done(status: str, message: str, summary: dict | None = None) -> None:
    emit(
        {
            "type": "done",
            "status": status,
            "message": str(message),
            "summary": summary or {},
        }
    )


def _page_index_map(pages: list[str]) -> dict[str, int]:
    return {page: index + 1 for index, page in enumerate(pages)}


def _load_isolation(work_dir: Path, config_path: Path) -> None:
    """Redirect every mutable shared path into the job work directory.

    The worker must never write the real ``config/config.json`` or pollute
    ``logs/`` of the main repository.  ``load_config`` still reads the
    supplied isolated config file (``shared.CONFIG_PATH`` points at it), but
    styles/cache/logs created during the run land in ``work_dir``.
    """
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
    # Model-file checks (e.g. LaMa Large) read shared.cache_data; leaving it
    # None makes download_and_check_files raise TypeError during load_model.
    shared.load_cache()


def _merge_module_params() -> None:
    """Merge saved config with module templates, same order as legacy startup."""
    from utils.config import pcfg
    from utils.registries import INPAINTERS, OCR, TEXTDETECTORS, TRANSLATORS
    from modules import (
        GET_VALID_INPAINTERS,
        GET_VALID_OCR,
        GET_VALID_TEXTDETECTORS,
        GET_VALID_TRANSLATORS,
        TEXTDETECTOR_PARAM_INHERITANCE,
        TEXTDETECTOR_PARAM_INHERITANCE_EXCLUDE,
        merge_config_module_params,
    )
    from modules.inpaint.base import InpainterBase

    InpainterBase.check_need_inpaint = bool(pcfg.module.check_need_inpaint)
    merge_config_module_params(
        pcfg.module.translator_params,
        GET_VALID_TRANSLATORS(),
        TRANSLATORS.get,
    )
    merge_config_module_params(
        pcfg.module.inpainter_params,
        GET_VALID_INPAINTERS(),
        INPAINTERS.get,
    )
    merge_config_module_params(
        pcfg.module.textdetector_params,
        GET_VALID_TEXTDETECTORS(),
        TEXTDETECTORS.get,
        inherit_from=TEXTDETECTOR_PARAM_INHERITANCE,
        inherit_exclude=TEXTDETECTOR_PARAM_INHERITANCE_EXCLUDE,
    )
    merge_config_module_params(
        pcfg.module.ocr_params,
        GET_VALID_OCR(),
        OCR.get,
    )


def _required_module_types(task_mode: str) -> list[str]:
    from utils.config import pcfg

    if task_mode == "recognize":
        required = []
        if pcfg.module.enable_detect:
            required.append("textdetector")
        if pcfg.module.enable_ocr:
            required.append("ocr")
        if not required:
            raise WorkerError("No recognition stage is enabled (detect/OCR).")
        return required
    if task_mode == "translate":
        if not pcfg.module.enable_translate:
            raise WorkerError("The translation stage is not enabled.")
        return ["translator"]
    if task_mode == "inpaint":
        if not pcfg.module.enable_inpaint:
            raise WorkerError("The repair stage is not enabled.")
        return ["inpainter"]
    if task_mode == "render":
        return []
    raise WorkerError(f"Unsupported task mode: {task_mode}")


def _load_modules(required: list[str]) -> dict:
    """Instantiate configured modules; never auto-download missing weights."""
    from modules import GET_MISSING_MODEL_FILES, GET_MISSING_PACKAGES
    from modules.translators import BaseTranslator
    from modules.translators.hooks import chs2cht
    from utils.config import pcfg
    from utils.registries import MODULETYPE_TO_REGISTRIES

    # Same post-processing hook registration as ui/module_manager.py setup.
    BaseTranslator.register_postprocess_hooks({"chs2cht": chs2cht})

    modules_map: dict = {}
    for module_type in required:
        module_name = str(getattr(pcfg.module, module_type) or "")
        registry = MODULETYPE_TO_REGISTRIES.get(module_type)
        if registry is None or not module_name or module_name not in registry:
            raise WorkerError(
                f"Unknown {module_type} module '{module_name}'. Pick an available module."
            )
        spec = registry.get_spec(module_name)
        if spec is not None and not getattr(spec, "available", True):
            raise WorkerError(
                f"Module '{module_name}' is not available: "
                f"{getattr(spec, 'availability_error', '') or 'unsupported platform'}"
            )

        missing_files = GET_MISSING_MODEL_FILES(module_type, module_name)
        missing_pkgs = GET_MISSING_PACKAGES(module_type, module_name)
        if missing_files or missing_pkgs:
            parts = []
            if missing_files:
                parts.append("model files: " + ", ".join(missing_files))
            if missing_pkgs:
                parts.append("packages: " + ", ".join(missing_pkgs))
            raise WorkerError(
                f"Module '{module_name}' ({module_type}) is missing "
                + "; ".join(parts)
                + ". Download/install it in Settings and retry."
            )

        try:
            cls = registry.resolve_module(module_name)
        except Exception as exc:
            raise WorkerError(
                f"Could not load {module_type} module '{module_name}': {exc}"
            ) from exc
        if cls is None:
            raise WorkerError(f"Could not resolve {module_type} module '{module_name}'.")

        params = pcfg.module.get_params(module_type).get(module_name)
        kwargs = copy.deepcopy(params) if isinstance(params, dict) else {}
        try:
            if module_type == "translator":
                source = str(pcfg.module.translate_source or "")
                target = str(pcfg.module.translate_target or "")
                module = cls(source, target, raise_unsupported_lang=False, **kwargs)
                # Keep the same normalization ModuleThread._set_translator does.
                pcfg.module.translate_source = getattr(module, "lang_source", source)
                pcfg.module.translate_target = getattr(module, "lang_target", target)
                pcfg.module.translator = getattr(module, "name", module_name) or module_name
            else:
                module = cls(**kwargs) if kwargs else cls()
        except Exception as exc:
            raise WorkerError(
                f"Failed to initialize {module_type} module '{module_name}': {exc}"
            ) from exc
        modules_map[module_type] = module
        log(f"Module ready: {module_type}={module_name}")
    return modules_map


def _postprocess_translations(blocks) -> None:
    """Mirror MainWindow.postprocess_translations."""
    from utils.config import pcfg
    from utils.text_processing import is_cjk
    from utils.textblock import TextAlignment

    src_is_cjk = is_cjk(pcfg.module.translate_source)
    tgt_is_cjk = is_cjk(pcfg.module.translate_target)
    if tgt_is_cjk:
        if not src_is_cjk:
            for blk in blocks:
                blk.translation = re.sub(r'([?.!"])\s+', r"\1", blk.translation)
    else:
        for blk in blocks:
            if blk.vertical:
                blk.alignment = TextAlignment.Center
            blk.vertical = False
    for blk in blocks:
        if pcfg.let_uppercase_flag:
            blk.translation = blk.translation.upper()


def _save_result_image(project, page: str, image) -> str:
    """Save a rendered QImage to the project's result path."""
    from utils.config import pcfg
    from utils.io_utils import imwrite
    from utils.qt_image import pixmap2ndarray

    result_path = project.get_result_path(page)
    ext = os.path.splitext(result_path)[1]
    arr = pixmap2ndarray(image, keep_alpha=image.hasAlphaChannel())
    imwrite(result_path, arr, ext=ext, quality=int(pcfg.imgsave_quality))
    return result_path


def _encode_png(array) -> str:
    """Encode an RGB/RGBA/grayscale array as base64 PNG."""
    import base64
    import io

    import numpy as np
    from PIL import Image

    arr = np.asarray(array)
    if arr.ndim == 3 and arr.shape[2] == 4:
        arr = np.ascontiguousarray(arr[..., :4])
        image = Image.fromarray(arr, mode="RGBA")
    elif arr.ndim == 3:
        arr = np.ascontiguousarray(arr[..., :3])
        image = Image.fromarray(arr, mode="RGB")
    else:
        if arr.dtype != np.uint8:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        arr = np.ascontiguousarray(arr)
        image = Image.fromarray(arr, mode="L")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _decode_png(data: str):
    """Decode a base64 PNG produced by ``_encode_png`` into a numpy array."""
    import base64
    import io

    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(base64.b64decode(str(data)))) as image:
        return np.array(image)


def _apply_inpaint_patches(
    project, page_name: str, patches: list
) -> tuple[list[int], list[dict]]:
    """Composite block-task inpaint patches onto the page's inpainted image.

    Only masked pixels are taken from each patch, so untouched pixels of the
    patch window never overwrite earlier cleanup. The saved page mask is
    widened by the same pixels so a later page-level inpaint keeps them.
    """
    import numpy as np

    if project.img_array is None or project.current_img != page_name:
        project.set_current_img(page_name)
    base = (
        np.copy(project.inpainted_array)
        if getattr(project, "inpainted_array", None) is not None
        else np.copy(project.img_array)
    )
    mask = getattr(project, "mask_array", None)
    page_mask = (
        np.copy(mask)
        if mask is not None
        else np.zeros(base.shape[:2], dtype=np.uint8)
    )
    applied: list[int] = []
    errors: list[dict] = []
    im_h, im_w = base.shape[:2]
    for patch in patches:
        try:
            image = _decode_png(patch["image_png_b64"])
            patch_mask = _decode_png(patch["mask_png_b64"])
            x1, y1, x2, y2 = (int(v) for v in patch["rect"])
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(im_w, x2), min(im_h, y2)
            if x2 <= x1 or y2 <= y1:
                continue
            image = image[: y2 - y1, : x2 - x1]
            patch_mask = patch_mask[: y2 - y1, : x2 - x1]
            selected = np.asarray(patch_mask) > 0
            if not selected.any():
                continue
            region = base[y1:y2, x1:x2]
            if base.ndim == 3:
                channels = region.shape[2]
                src = image[..., :channels] if image.ndim == 3 else image[..., None]
                region[selected] = src[selected][:, :channels]
            else:
                region[selected] = image[selected]
            page_mask[y1:y2, x1:x2] = np.maximum(
                page_mask[y1:y2, x1:x2], selected.astype(np.uint8) * 255
            )
            applied.append(int(patch.get("id", len(applied))))
        except Exception as exc:  # noqa: BLE001 - report per patch, keep going
            errors.append({"id": patch.get("id"), "stage": "apply", "message": str(exc)})
    if applied:
        project.save_inpainted(page_name, base)
        project.save_mask(page_name, page_mask)
        project.mask_array = page_mask
        project.inpainted_array = base
        # The project JSON is deliberately not rewritten: serializing blocks
        # again would change the Agent package hash and force a re-package.
    return applied, errors


def _run_block_task(job: dict, project) -> int:
    """Run one selected-block task (translate / OCR / inpaint combinations)."""
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    mode = int(payload.get("mode", 0))
    page_name = str(payload.get("page") or "")
    request_id = payload.get("request_id")
    if mode not in (-1, 0, 1, 2, 3):
        raise WorkerError(f"Unsupported block task mode: {mode}")
    if not page_name or page_name not in project.pages:
        raise WorkerError(f"Page not found: {page_name}")
    block_specs = payload.get("blocks")
    if not isinstance(block_specs, list) or not block_specs:
        raise WorkerError("No page blocks were sent.")
    selected_ids = []
    for value in payload.get("selected_ids") or []:
        try:
            selected_ids.append(int(value))
        except (TypeError, ValueError):
            continue
    if not selected_ids:
        raise WorkerError("No text blocks selected.")

    fake = payload.get("fake_block_task")
    if isinstance(fake, dict):
        summary = copy.deepcopy(fake)
        summary.setdefault("page", page_name)
        summary.setdefault("mode", mode)
        summary.setdefault("request_id", request_id)
        summary.setdefault("blocks", [])
        summary.setdefault("inpaint_patches", [])
        summary.setdefault("errors", [])
        if job.get("apply_inpaint_patches"):
            applied, apply_errors = _apply_inpaint_patches(
                project, page_name, summary["inpaint_patches"]
            )
            summary["applied_patches"] = applied
            summary["errors"] = list(summary["errors"]) + apply_errors
        _done("succeeded", "Block task finished.", summary)
        return 0

    import numpy as np

    from utils.config import pcfg
    from utils.proj_imgtrans import _normalize_textblock_effect_payload
    from utils.textblock import TextBlock

    id_map: dict[int, object] = {}
    ordered_blocks: list[object] = []
    for index, item in enumerate(block_specs):
        if not isinstance(item, dict):
            continue
        raw = item.get("block")
        if not isinstance(raw, dict):
            continue
        try:
            block_id = int(item.get("id", raw.get("id", index)))
        except (TypeError, ValueError):
            block_id = index
        data = _normalize_textblock_effect_payload(copy.deepcopy(raw))
        if not data.get("lines"):
            try:
                x1, y1, x2, y2 = (float(v) for v in list(data.get("xyxy") or [0, 0, 0, 0])[:4])
                if x2 > x1 and y2 > y1:
                    data["lines"] = [[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]]
            except (TypeError, ValueError):
                pass
        if isinstance(data.get("text"), str):
            data["text"] = [data["text"]]
        try:
            block = TextBlock(**data)
        except Exception as exc:
            raise WorkerError(f"Invalid block snapshot: {exc}") from exc
        id_map[block_id] = block
        ordered_blocks.append(block)
    missing = [bid for bid in selected_ids if bid not in id_map]
    if missing:
        raise WorkerError(f"Selected block(s) missing: {missing[:5]}")
    # Replace in-memory page blocks with current QML snapshots so translators
    # see up-to-date surrounding context (project file on disk stays untouched).
    project.pages[page_name] = ordered_blocks
    try:
        project.set_current_img(page_name)
    except Exception as exc:
        raise WorkerError(f"Failed to load page image: {exc}") from exc
    selected = [id_map[bid] for bid in selected_ids]
    tgt_img = project.img_array
    if tgt_img is None:
        raise WorkerError("Page image is not loaded")

    cancel_flag = Path(job.get("cancel_flag") or "")

    def _is_cancelled() -> bool:
        try:
            return bool(str(cancel_flag) and cancel_flag.exists())
        except OSError:
            return False

    required: list[str] = []
    if 0 <= mode < 3:
        required.append("ocr")
    if mode != 0 and mode < 3:
        required.append("translator")
    if mode > 1:
        required.append("inpainter")
    modules = _load_modules(required) if required else {}
    if _is_cancelled():
        _done("cancelled", "Block task cancelled.", {})
        return 0

    if 0 <= mode < 3:
        ocr_module = modules.get("ocr")
        if ocr_module is None:
            raise WorkerError("OCR module is not available.")
        ocr_module.run_ocr(tgt_img, selected, split_textblk=True)
    if mode != 0 and mode < 3:
        translator = modules.get("translator")
        if translator is None:
            raise WorkerError("Translator module is not available.")
        translator.translate_textblk_lst(
            selected, project=project, page_key=page_name
        )
    if _is_cancelled():
        _done("cancelled", "Block task cancelled.", {})
        return 0

    patches: list[dict] = []
    block_errors: list[dict] = []
    if mode > 1:
        inpainter = modules.get("inpainter")
        if inpainter is not None:
            import cv2

            from utils.imgproc_utils import QwenPadding, enlarge_window, inpaint_crop
            from utils.textblock_mask import (
                canny_flood,
                connected_canny_flood,
                existing_mask,
            )

            im_h, im_w = tgt_img.shape[:2]
            tgt_mask = project.mask_array
            if tgt_mask is None:
                tgt_mask = np.zeros((im_h, im_w), dtype=np.uint8)
            method_index = max(
                0, min(2, int(getattr(pcfg.drawpanel, "rectool_method", 0) or 0))
            )
            maskseg_method = (canny_flood, connected_canny_flood, existing_mask)[
                method_index
            ]
            dilate_ksize = max(
                0, int(getattr(pcfg.drawpanel, "rectool_dilate_ksize", 0) or 0)
            )
            inpainter_name = (
                getattr(inpainter, "name", "")
                or str(getattr(pcfg.module, "inpainter", "") or "")
            )
            qwen = inpainter_name == "qwen-image-2-1-turbo"
            for block_id, blk in zip(selected_ids, selected):
                if _is_cancelled():
                    _done("cancelled", "Block task cancelled.", {})
                    return 0
                xyxy_ori = np.array(blk.xyxy, dtype=np.int64)
                xyxy_ori[::2] = np.clip(xyxy_ori[::2], 0, im_w)
                xyxy_ori[1::2] = np.clip(xyxy_ori[1::2], 0, im_h)
                edit_rect = xyxy_ori.tolist()
                window = np.array(enlarge_window(edit_rect, im_w, im_h))
                x1, y1, x2, y2 = window.astype(np.int64)
                if y2 - y1 <= 2 or x2 - x1 <= 2:
                    continue
                crop = np.copy(tgt_img[y1:y2, x1:x2])
                try:
                    inpaint_mask_array, _ballon_mask, _bub_dict = maskseg_method(
                        crop, mask=tgt_mask[y1:y2, x1:x2]
                    )
                except Exception as exc:
                    log(f"Mask segmentation failed for block {block_id}: {exc}", "error")
                    block_errors.append(
                        {"id": int(block_id), "stage": "mask", "message": str(exc)}
                    )
                    continue
                mask = inpaint_mask_array
                if mask is not None and dilate_ksize > 0:
                    element = cv2.getStructuringElement(
                        cv2.MORPH_ELLIPSE,
                        (2 * dilate_ksize + 1, 2 * dilate_ksize + 1),
                        (dilate_ksize, dilate_ksize),
                    )
                    mask = cv2.dilate(np.asarray(mask, dtype=np.uint8), element)
                ox1, oy1, ox2, oy2 = (int(v) for v in edit_rect)
                if qwen and mask is not None:
                    mask = np.asarray(mask)
                    mask = mask[
                        max(0, oy1 - int(y1)) : max(0, oy2 - int(y1)),
                        max(0, ox1 - int(x1)) : max(0, ox2 - int(x1)),
                    ]
                if mask is None or not bool(np.any(np.asarray(mask) > 0)):
                    continue
                try:
                    if qwen:
                        padding = getattr(
                            pcfg.drawpanel, "qwen_padding", QwenPadding()
                        )
                        crop_img, crop_mask, bounds, alpha_region = inpaint_crop(
                            tgt_img,
                            mask,
                            edit_rect,
                            padding,
                            alpha_bounds=(int(x1), int(y1), int(x2), int(y2)),
                        )
                        options = {"qwen_padding": padding}
                        if alpha_region is not None:
                            options["alpha_region"] = alpha_region
                        inpainted = inpainter.inpaint(crop_img, crop_mask, **options)
                        rx1, ry1 = (
                            max(0, ox1 - bounds[0]),
                            max(0, oy1 - bounds[1]),
                        )
                        rx2, ry2 = (
                            min(bounds[2] - bounds[0], ox2 - bounds[0]),
                            min(bounds[3] - bounds[1], oy2 - bounds[1]),
                        )
                        if ry2 <= ry1 or rx2 <= rx1:
                            continue
                        region = np.s_[ry1:ry2, rx1:rx2]
                        patch_image = inpainted[region]
                        patch_mask = np.asarray(crop_mask)[region]
                        rect = [ox1, oy1, ox2, oy2]
                    else:
                        inpainted = inpainter.inpaint(crop, mask)
                        patch_image = inpainted
                        patch_mask = np.asarray(mask)
                        rect = [int(x1), int(y1), int(x2), int(y2)]
                except Exception as exc:
                    log(f"Inpaint failed for block {block_id}: {exc}", "error")
                    block_errors.append(
                        {"id": int(block_id), "stage": "inpaint", "message": str(exc)}
                    )
                    continue
                patches.append(
                    {
                        "id": int(block_id),
                        "rect": rect,
                        "image_png_b64": _encode_png(patch_image),
                        "mask_png_b64": _encode_png(patch_mask),
                    }
                )

    result_blocks: list[dict] = []
    if mode < 3:
        for block_id in selected_ids:
            blk = id_map[block_id]
            text = getattr(blk, "text", None)
            if isinstance(text, str):
                source_lines = [text]
            elif isinstance(text, (list, tuple)):
                source_lines = [str(line) for line in text]
            else:
                source_lines = []
            entry: dict = {"id": int(block_id), "clear_rich_text": True}
            if mode >= 0:
                entry["source_lines"] = source_lines
            if mode != 0:
                entry["translation"] = str(getattr(blk, "translation", "") or "")
            result_blocks.append(entry)
    summary = {
        "page": page_name,
        "mode": mode,
        "request_id": request_id,
        "blocks": result_blocks,
        "inpaint_patches": patches,
        "errors": block_errors,
    }
    if job.get("apply_inpaint_patches") and patches:
        applied, apply_errors = _apply_inpaint_patches(project, page_name, patches)
        summary["applied_patches"] = applied
        summary["errors"] = block_errors + apply_errors
    _done(
        "succeeded",
        f"Block task finished ({len(selected)} blocks).",
        summary,
    )
    return 0


def _run_job(job_path: str) -> int:
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    work_dir = Path(job.get("work_dir") or Path(job_path).resolve().parent).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    config_path = Path(job["config_path"]).resolve()
    if not config_path.is_file():
        raise WorkerError(f"Isolated config file not found: {config_path}")
    cancel_flag = Path(job.get("cancel_flag") or (work_dir / "cancel.flag"))

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if ROOT not in sys.path:
        sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)

    _load_isolation(work_dir, config_path)

    # Offscreen QApplication is needed only inside this worker subprocess
    # (rendering uses QGraphicsScene/TextBlkItem); the QML process stays clean.
    from qtpy.QtCore import QObject, QTimer, Slot
    from qtpy.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(
        ["qml-pipeline-worker", "-platform", "offscreen"]
    )

    from utils.config import load_config, pcfg
    from utils.lazy_registry import init_lazy_module_registries

    load_config(str(config_path))
    init_lazy_module_registries()
    import modules as _modules  # noqa: F401  (built-in registrations / base classes)
    _merge_module_params()

    task_mode = str(job.get("task_mode") or "recognize")
    if task_mode not in {"recognize", "translate", "inpaint", "render", "block"}:
        raise WorkerError(f"Unsupported task mode: {task_mode}")
    project_dir = str(job.get("project_dir") or "")
    if not project_dir or not os.path.isdir(project_dir):
        raise WorkerError(f"Project directory not found: {project_dir}")

    from utils.proj_imgtrans import ProjImgTrans

    project_json = job.get("project_json") or None
    if project_json and not os.path.isabs(project_json):
        # The worker runs with cwd=repo root; a relative project JSON name
        # (the docstring's default shape) must resolve inside the project.
        project_json = str((Path(project_dir) / project_json).resolve())

    project = ProjImgTrans()
    try:
        project.load(project_dir, json_path=project_json)
    except Exception as exc:
        raise WorkerError(f"Failed to open project {project_dir}: {exc}") from exc

    if task_mode == "block":
        return _run_block_task(job, project)

    all_pages = list(project.pages.keys())
    requested_pages = job.get("pages")
    if requested_pages is None:
        pages = list(all_pages)
    else:
        pages = [str(name) for name in requested_pages]
        unknown = [name for name in pages if name not in project.pages]
        if unknown:
            raise WorkerError("Unknown page(s): " + ", ".join(unknown[:5]))
    if not pages:
        raise WorkerError("No pages selected.")

    overwrite = bool(job.get("overwrite", False))
    render_after = bool(
        job.get("render_after_pipeline", bool(pcfg.module.render_after_pipeline))
    )
    page_index = _page_index_map(pages)

    emit(
        {
            "type": "started",
            "taskMode": task_mode,
            "pages": list(pages),
            "pageCount": len(pages),
            "projectDir": str(project_dir),
            "configPath": str(config_path),
        }
    )

    class PipelineWorkerHost(QObject):
        """Main-thread host for PipelineRunner settlement (headless PipelineTasks)."""

        def __init__(self, application):
            super().__init__()
            self.app = application
            self.runner = None
            self.cancel_requested = False
            self.started_at = time.monotonic()
            self.applied = 0
            self.blocks = 0
            self.errors: list[str] = []
            self.rendered_pages: list[str] = []
            self.failed_pages: dict[str, str] = {}
            self.completed_pages: list[str] = []
            self.skipped_pages: list[str] = []
            self.current_page = ""
            self.current_stage = ""
            self._render_index = 0
            self._finished = False
            self.exit_code = 0
            self.cancel_timer = QTimer(self)
            self.cancel_timer.setInterval(100)
            self.cancel_timer.timeout.connect(self._poll_cancel)

        # ── progress helpers ────────────────────────────────────
        def _fraction(self, page_name: str = "", stage: str = "", state: str = "") -> float:
            total = len(pages)
            if total <= 0:
                return 0.0
            done = len(self.completed_pages) + len(self.skipped_pages) + len(self.failed_pages)
            if not page_name or stage not in ("detect", "ocr", "translate", "inpaint", "render"):
                base = min(done, total) / total
                if page_name in page_index:
                    return max(base, (page_index[page_name] - 1) / total)
                return base
            index = page_index.get(page_name, 1)
            enabled = self._enabled_stages()
            if stage not in enabled:
                return max(min(done, total) / total, (index - 1) / total)
            stage_pos = enabled.index(stage)
            stage_frac = (stage_pos + (1.0 if state == "done" else 0.25)) / max(1, len(enabled))
            return min(1.0, ((index - 1) + stage_frac) / total)

        def _enabled_stages(self) -> list[str]:
            if task_mode == "recognize":
                stages = []
                if pcfg.module.enable_detect:
                    stages.append("detect")
                if pcfg.module.enable_ocr:
                    stages.append("ocr")
                stages.append("render")
                return stages
            if task_mode == "translate":
                return ["translate", "render"]
            if task_mode == "inpaint":
                return ["inpaint", "render"]
            return ["render"]

        def _emit_page(self, page_name: str, state: str, message: str = "") -> None:
            total = len(pages)
            done = len(self.completed_pages) + len(self.skipped_pages) + len(self.failed_pages)
            emit(
                {
                    "type": "page",
                    "page": page_name,
                    "pageIndex": page_index.get(page_name, 0),
                    "pageCount": total,
                    "state": state,
                    "completed": min(done, total),
                    "fraction": self._fraction(page_name, "render" if task_mode == "render" else "", state),
                    "message": message,
                }
            )

        def _emit_phase(
            self,
            stage: str,
            state: str,
            page_name: str = "",
            message: str = "",
            **extra,
        ) -> None:
            event = {
                "type": "phase",
                "phase": stage,
                "state": state,
                "page": page_name or self.current_page,
                "pageIndex": page_index.get(page_name or self.current_page, 0),
                "pageCount": len(pages),
                "completed": len(self.completed_pages) + len(self.skipped_pages) + len(self.failed_pages),
                "fraction": self._fraction(page_name or self.current_page, stage, state),
                "message": message,
            }
            event.update({key: value for key, value in extra.items() if value is not None})
            emit(event)

        # ── cancellation ────────────────────────────────────────
        def _poll_cancel(self) -> None:
            if self.cancel_requested:
                return
            if cancel_flag.exists():
                self.cancel_requested = True
                log("Cancel requested; stopping after the current step.", "warning")
                if self.runner is not None:
                    self.runner.cancel()

        # ── completion ──────────────────────────────────────────
        def _finish(
            self,
            status: str,
            message: str,
            completed: list[str],
            skipped: list[str],
            failed: dict[str, str],
            errors: list[str],
            rendered: list[str] | None = None,
        ) -> None:
            if self._finished:
                return
            self._finished = True
            self.cancel_timer.stop()
            summary = {
                "taskMode": task_mode,
                "projectDir": str(project.directory),
                "resultDir": str(project.result_dir()),
                "pages": list(pages),
                "pageCount": len(pages),
                "completed": list(completed),
                "skipped": list(skipped),
                "failed": dict(failed),
                "errors": list(errors),
                "applied": int(self.applied),
                "blocks": int(self.blocks),
                "rendered": list(rendered or []),
                "cancelled": status == "cancelled",
                "elapsed": round(time.monotonic() - self.started_at, 3),
            }
            self.exit_code = 0 if status in ("succeeded", "cancelled") else 1
            _done(status, message, summary)
            QTimer.singleShot(0, lambda: self.app.exit(self.exit_code))

        # ── pipeline runner callbacks ───────────────────────────
        @Slot(object)
        def _on_activity(self, payload) -> None:
            data = dict(payload or {})
            if data.get("waiting"):
                number = int(data.get("number") or 0)
                page_name = str(data.get("page") or "")
                total = int(data.get("total") or len(pages))
                self.current_page = page_name
                self.current_stage = ""
                emit(
                    {
                        "type": "page",
                        "page": page_name,
                        "pageIndex": page_index.get(page_name, number),
                        "pageCount": total,
                        "state": "running",
                        "completed": max(0, number - 1),
                        "fraction": self._fraction(page_name, "", ""),
                        "message": f"Starting page {number}/{total}",
                    }
                )
                return
            if data.get("error"):
                page_name = str(data.get("page") or self.current_page)
                stage = str(data.get("stage") or self.current_stage or "")
                message = str(data.get("error"))
                self._emit_phase(stage or "page", "failed", page_name, message, error=message)
                log(f"{page_name}: {message}", "error")
                return
            stage = str(data.get("stage") or "")
            state = str(data.get("state") or "running")
            if stage in ("detect", "ocr", "translate", "inpaint"):
                self.current_stage = stage
                page_name = str(data.get("page") or self.current_page)
                total_blocks = data.get("total")
                seconds = data.get("seconds")
                self._emit_phase(
                    stage,
                    state,
                    page_name,
                    count=total_blocks,
                    seconds=seconds,
                )
            elif data.get("turn"):
                page_name = str(data.get("page") or self.current_page)
                self.current_stage = "translate"
                self._emit_phase(
                    "translate",
                    "running",
                    page_name,
                    turn=data.get("turn"),
                    tools=data.get("tools") or [],
                    tokens=data.get("tokens"),
                )

        @Slot(object)
        def _on_page_ready(self, result) -> None:
            page_name = str(result.get("page") or "")
            self.current_page = page_name
            accepted = None
            try:
                from ui.batch_ops import BatchWriteback
                from ui.text_engine.pipeline_formatting import apply_auto_tate_chu_yoko
                from utils.config import RunStatus

                self._emit_phase("render", "running", page_name)
                self._emit_page(page_name, "saving")

                if task_mode == "translate":
                    translated = [result["blocks"][i] for i in result.get("indexes", [])]
                    _postprocess_translations(translated)
                    if pcfg.auto_tate_chu_yoko.enabled:
                        apply_auto_tate_chu_yoko(translated, pcfg.auto_tate_chu_yoko)
                elif task_mode == "recognize" and pcfg.module.enable_detect:
                    for block in result.get("blocks", []):
                        if block.font_size <= 0:
                            block.font_size = pcfg.global_fontformat.font_size
                        if not block.font_family:
                            block.font_family = pcfg.global_fontformat.font_family

                if result.get("mask") is not None:
                    project.save_mask(page_name, result["mask"])
                if result.get("inpainted") is not None:
                    project.save_inpainted(page_name, result["inpainted"])
                image_changed = (
                    result.get("mask") is not None or result.get("inpainted") is not None
                )

                report = BatchWriteback(project, None).apply(
                    {page_name: result["blocks"]}, image_changed=image_changed
                )
                if not report.get("verified", False):
                    raise RuntimeError("Data writeback failed verification.")

                if task_mode == "recognize" and pcfg.module.enable_detect:
                    preserved = project._image_info[page_name].get(
                        "finish_code", 0
                    ) & RunStatus.FIN_INPAINT
                    project.set_page_progress(page_name, int(result.get("bits", 0)) | preserved)
                else:
                    project.update_page_progress(page_name, int(result.get("bits", 0)))
                for key in ("width", "height"):
                    if key in (result.get("image_info") or {}):
                        project._image_info[page_name][key] = result["image_info"][key]
                project.save()

                if render_after:
                    from ui.pipeline_render import render_page_image

                    self._emit_phase("render", "running", page_name)
                    image = render_page_image(project, page_name)
                    _save_result_image(project, page_name, image)
                    if page_name not in self.rendered_pages:
                        self.rendered_pages.append(page_name)
                project.clear_page_needs_rerender(page_name)

                self.applied += 1
                self.blocks += int(result.get("count", len(result.get("blocks", []))))
                if page_name not in self.completed_pages:
                    self.completed_pages.append(page_name)
                accepted = project.pages.get(page_name)
                self._emit_phase("render", "done", page_name)
                self._emit_page(page_name, "done", "Page saved")
            except Exception as exc:  # noqa: BLE001 - report page failure, keep running
                message = str(exc)
                self.failed_pages[page_name] = message
                self.errors.append(f"{page_name}: {message}")
                log(f"{page_name}: {message}", "error")
                log(traceback.format_exc(), "error")
                self._emit_phase("render", "failed", page_name, message, error=message)
                self._emit_page(page_name, "failed", message)
            finally:
                if self.runner is not None:
                    self.runner.acknowledge(accepted)

        @Slot()
        def _on_runner_finished(self) -> None:
            runner = self.runner
            if runner is None:
                return
            report = dict(getattr(runner, "report", {}) or {})
            try:
                runner.wait(1000)
            except Exception:
                pass
            completed = [
                page
                for page in report.get("completed", [])
                if page in pages and page not in self.failed_pages
            ]
            skipped = [page for page in report.get("skipped", []) if page in pages]
            failed = {page: str(err) for page, err in (report.get("failed") or {}).items()}
            if "task" in failed:
                self.errors.append(f"task: {failed.pop('task')}")
            for page in completed:
                if page not in self.completed_pages:
                    self.completed_pages.append(page)
            for page in skipped:
                if page not in self.skipped_pages:
                    self.skipped_pages.append(page)
                    self._emit_page(page, "skipped", "Page skipped (no text to process)")
                log(f"Skipped page: {page}")
            for page, message in failed.items():
                if page in pages:
                    self.failed_pages.setdefault(page, message)
                    if page not in self.completed_pages:
                        self._emit_page(page, "failed", message)
            errors = list(self.errors) + [f"{page}: {msg}" for page, msg in failed.items()]
            cancelled = bool(report.get("cancelled")) or (
                self.cancel_requested and len(completed) + len(skipped) < len(pages)
            )
            if cancelled:
                status = "cancelled"
                message = "Task cancelled."
            elif errors:
                status = "failed"
                message = errors[0]
            else:
                status = "succeeded"
                message = f"Completed {len(completed)} page(s)."
            self.runner = None
            try:
                runner.deleteLater()
            except Exception:
                pass
            self._finish(
                status,
                message,
                completed,
                skipped,
                dict(self.failed_pages),
                errors,
                self.rendered_pages,
            )

        # ── render-only loop ────────────────────────────────────
        def _start_render_only(self) -> None:
            self.current_stage = "render"
            self._render_step()

        def _render_step(self) -> None:
            if self._finished:
                return
            if self.cancel_requested or cancel_flag.exists():
                self.cancel_requested = True
                completed = list(self.completed_pages)
                self._finish(
                    "cancelled",
                    "Task cancelled.",
                    completed,
                    [],
                    dict(self.failed_pages),
                    list(self.errors),
                    list(self.rendered_pages),
                )
                return
            if self._render_index >= len(pages):
                errors = list(self.errors)
                status = "failed" if errors else "succeeded"
                message = errors[0] if errors else f"Rendered {len(self.rendered_pages)} page(s)."
                self._finish(
                    status,
                    message,
                    list(self.completed_pages),
                    [],
                    dict(self.failed_pages),
                    errors,
                    list(self.rendered_pages),
                )
                return
            page_name = pages[self._render_index]
            self.current_page = page_name
            self._emit_phase("render", "running", page_name)
            self._emit_page(page_name, "running", "Rendering page")
            try:
                from ui.pipeline_render import render_page_image

                image = render_page_image(project, page_name)
                _save_result_image(project, page_name, image)
                self.rendered_pages.append(page_name)
                self.completed_pages.append(page_name)
                self.applied += 1
                project.clear_page_needs_rerender(page_name)
                project.save()
                self._emit_phase("render", "done", page_name)
                self._emit_page(page_name, "done", "Page rendered")
            except Exception as exc:  # noqa: BLE001
                message = str(exc)
                self.failed_pages[page_name] = message
                self.errors.append(f"{page_name}: {message}")
                log(f"{page_name}: {message}", "error")
                log(traceback.format_exc(), "error")
                self._emit_phase("render", "failed", page_name, message, error=message)
                self._emit_page(page_name, "failed", message)
            self._render_index += 1
            QTimer.singleShot(0, self._render_step)

        # ── start ───────────────────────────────────────────────
        def start(self) -> None:
            self.cancel_timer.start()
            if task_mode == "render":
                self._start_render_only()
                return
            try:
                required = _required_module_types(task_mode)
                self._emit_phase("prepare", "running", "", "Preparing modules")
                modules_map = _load_modules(required)
                self._emit_phase("prepare", "done", "")
                from ui.pipeline_runner import PipelineRunner

                self.runner = PipelineRunner(
                    project,
                    pages,
                    task_mode,
                    pcfg.module,
                    modules_map,
                    overwrite=overwrite,
                    await_settlement=True,
                )
                self.runner.activity.connect(self._on_activity)
                self.runner.page_ready.connect(self._on_page_ready)
                self.runner.finished.connect(self._on_runner_finished)
                self.runner.start()
            except Exception as exc:  # noqa: BLE001
                message = str(exc) if isinstance(exc, WorkerError) else f"{type(exc).__name__}: {exc}"
                log(message, "error")
                if not isinstance(exc, WorkerError):
                    log(traceback.format_exc(), "error")
                self._finish(
                    "failed",
                    message,
                    [],
                    [],
                    {},
                    [message],
                    [],
                )

    host = PipelineWorkerHost(app)
    QTimer.singleShot(0, host.start)
    return int(app.exec())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Headless pipeline worker for QML")
    parser.add_argument("--job", required=True, help="Path to job JSON")
    args = parser.parse_args(argv)
    try:
        return _run_job(args.job)
    except WorkerError as exc:
        log(str(exc), "error")
        _done("failed", str(exc), {})
        return 1
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        message = f"{type(exc).__name__}: {exc}"
        _done("failed", message, {})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
