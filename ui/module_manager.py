import importlib
import os.path as osp
import sys
import threading
import time
from typing import List, Union

import numpy as np
from qtpy.QtCore import QLocale, QObject, QThread, QTimer, Signal
from qtpy.QtWidgets import QFileDialog, QMessageBox

import modules
from modules import (
    GET_VALID_INPAINTERS,
    GET_VALID_OCR,
    GET_VALID_TEXTDETECTORS,
    GET_VALID_TRANSLATORS,
    INPAINTERS,
    OCR,
    TEXTDETECTOR_PARAM_INHERITANCE,
    TEXTDETECTOR_PARAM_INHERITANCE_EXCLUDE,
    TEXTDETECTORS,
    TRANSLATORS,
    BaseTranslator,
    InpainterBase,
    OCRBase,
    TextDetectorBase,
    merge_config_module_params,
)
from modules.base import MissingModelFilesError, soft_empty_cache
from modules.translators import MissingTranslatorParams
from utils import shared
from utils.config import RunStatus, pcfg, select_module
from utils.font_size_estimate import apply_mask_font_sizes_from_detector
from utils.imgproc_utils import enlarge_window, inpaint_crop
from utils.logger import logger as LOGGER
from utils.message import create_error_dialog, create_info_dialog
from utils.proj_imgtrans import ProjImgTrans
from utils.registry import Registry
from utils.textblock import TextBlock, sort_regions

from .configpanel import ConfigPanel
from .custom_widget import (
    ImgtransProgressMessageBox,
    MessageBox,
    ParamComboBox,
    ProgressMessageBox,
)
from .funcmaps import get_maskseg_method
from .model_downloads import missing_model_files_hint

modules.translators.SYSTEM_LANG = QLocale.system().name()
cfg_module = pcfg.module


def _build_dep_notes(registry: Registry) -> dict[str, str]:
    """Build ``{module_name: dependency_hint_or_None}`` for ComboBox grouping.

    Checks each registered module's ``requires_packages`` and
    ``download_file_list``.  Returns a dict where:
    - ``None`` / missing means no extra dependencies
    - a non-empty string describes what's needed (shown as tooltip)
    """
    notes: dict[str, str] = {}
    for name in registry.module_dict:
        cls = registry.get(name)
        parts: list[str] = []
        # 惰性 spec 与真实类都声明 requires_packages；dependencies 是旧名字作回落
        pkgs = getattr(cls, "requires_packages", None) or getattr(
            cls, "dependencies", None
        ) or []
        for pkg in pkgs:
            if "torch" in pkg.lower():
                parts.append("PyTorch")
            elif "paddle" in pkg.lower():
                parts.append("PaddlePaddle")
            else:
                # Strip version specifiers for display
                pkg_name = (
                    pkg.split(">")[0].split("<")[0].split("=")[0].split("[")[0].strip()
                )
                if pkg_name:
                    parts.append(pkg_name)
        dfl = getattr(cls, "download_file_list", None) or []
        n_models = 0
        for dl_entry in dfl:
            raw = dl_entry.get("files") or []
            if isinstance(raw, str):
                raw = [raw]
            n_models += len(raw)
        if n_models:
            parts.append(f"{n_models} model file{'s' if n_models > 1 else ''}")
        notes[name] = ", ".join(parts) if parts else None
    return notes


class ModuleThread(QThread):
    finish_set_module = Signal()
    module_prepare_progress = Signal(dict)
    _failed_set_module_msg = "Failed to set module."
    module_thread_stopped = Signal()

    def __init__(
        self, module_key: str, MODULE_REGISTER: Registry, *args, **kwargs
    ) -> None:
        super().__init__(*args, **kwargs)
        self.job = None
        self.module: Union[TextDetectorBase, BaseTranslator, InpainterBase, OCRBase] = (
            None
        )
        self.module_register = MODULE_REGISTER
        self.module_key = module_key

        self.pipeline_pagekey_queue = []
        self.finished_counter = 0
        self.num_process_pages = 0
        self.imgtrans_proj: ProjImgTrans = None
        self.stop_requested = False
        # Thread-safe cancel for module preparation (downloads, imports).
        self.cancel_event = threading.Event()
        self.last_set_success = False
        self.last_set_module_name = ""
        self.last_error = None
        self.last_missing_requirements = []

    def _emit_prepare_progress(self, payload: dict):
        """Emit preparation progress with module_key context."""
        payload = dict(payload)
        payload.setdefault("module_key", self.module_key)
        payload.setdefault("module", self.last_set_module_name)
        self.module_prepare_progress.emit(payload)

    def _prepare_module_class(self, module_name: str):
        """Resolve module class after dependency checks (override for richer flow)."""
        self._emit_prepare_progress({
            "event": "importing",
            "message": self.tr("Importing module"),
        })
        if self.cancel_event.is_set():
            return None
        spec = self.module_register.get_spec(module_name)
        if spec is None and module_name not in self.module_register.module_dict:
            raise KeyError(f"Unknown {self.module_key} module: {module_name}")
        module_class = self.module_register.resolve_module(module_name)
        if module_class is None:
            raise KeyError(f"Failed to resolve {self.module_key} module: {module_name}")
        return module_class

    def _discard_module_instance(self, module):
        """Safely unload a module that won't be used."""
        if module is None:
            return
        try:
            module.unload_model(empty_cache=True)
        except Exception as e:
            LOGGER.warning(
                f"Failed to unload {self.module_key} module after failed preparation: {e}"
            )

    def _set_module(self, module_name: str):
        old_module = self.module
        new_module = None
        self.last_set_module_name = module_name
        self.last_set_success = False
        self.last_error = None
        self.last_missing_requirements = []
        self.cancel_event.clear()

        try:
            if module_name not in self.module_register.module_dict:
                raise KeyError(f"Unknown {self.module_key} module: {module_name}")

            # Skip re-load if already loaded and complete
            same_module = old_module is not None and old_module.name == module_name
            if same_module and old_module.all_model_loaded():
                self.last_set_success = True
                self.finish_set_module.emit()
                return

            module_class = self._prepare_module_class(module_name)
            if self.cancel_event.is_set():
                raise RuntimeError("Module preparation cancelled by user.")

            if same_module:
                new_module = old_module
                old_module = None
            else:
                self._emit_prepare_progress({
                    "event": "instantiating",
                    "message": self.tr("Creating module"),
                })
                params = cfg_module.get_params(self.module_key).get(module_name)
                if params is not None:
                    new_module = module_class(**params)
                else:
                    new_module = module_class()

            if self.cancel_event.is_set():
                raise RuntimeError("Module preparation cancelled by user.")

            if not pcfg.module.load_model_on_demand:
                self._emit_prepare_progress({
                    "event": "loading_model",
                    "message": self.tr("Loading model"),
                })
                new_module.load_model()

            if self.cancel_event.is_set():
                raise RuntimeError("Module preparation cancelled by user.")

            if old_module is not None:
                old_module.unload_model(empty_cache=True)
                old_module = None

            self.module = new_module
            new_module = None
            self.last_set_success = True

        except MissingModelFilesError as e:
            # 声明了 background_download_only 的模块加载期只检查不下载：缺文件时
            # 给「去哪儿下」的明确指引，而不是让它去撞 from_pretrained 的路径错。
            # 注意必须排在 RuntimeError 之前——它正是 RuntimeError 的子类，
            # 落到那个分支会变成一声不吭（只记 last_error、不弹窗）。
            self.module = None
            self._discard_module_instance(new_module)
            self._discard_module_instance(old_module)
            self.last_error = e
            create_error_dialog(
                e,
                missing_model_files_hint(
                    e.module_name, requires_gpu=getattr(e, "requires_gpu", False)
                ),
            )
        except RuntimeError as e:
            if "cancelled" in str(e).lower():
                LOGGER.info(f"Cancelled preparing {self.module_key} module {module_name}.")
            self.module = None
            self._discard_module_instance(new_module)
            self._discard_module_instance(old_module)
            self.last_error = e
        except Exception as e:
            self.module = None
            self._discard_module_instance(new_module)
            self._discard_module_instance(old_module)
            self.last_error = e
            create_error_dialog(e, self._failed_set_module_msg)

        self.finish_set_module.emit()

    def installMissingPackagesAndSetModule(
        self,
        module_name: str,
        requirements: List[str],
    ):
        """Install missing packages then retry _set_module in thread."""
        self.job = lambda: self._install_missing_then_set(module_name, requirements)
        self.start()

    def _install_missing_then_set(self, module_name: str, requirements: List[str]):
        self.last_set_module_name = module_name
        self.last_set_success = False
        self.last_error = None
        self.last_missing_requirements = []
        self.cancel_event.clear()
        self._emit_prepare_progress({
            "event": "installing_packages",
            "message": self.tr("Installing packages"),
        })
        try:
            import subprocess
            python = sys.executable
            for req in requirements:
                subprocess.run(
                    [python, "-m", "pip", "install", req, "--prefer-binary"],
                    capture_output=True, timeout=300, check=True,
                )
        except Exception as e:
            self.last_error = e
            self.finish_set_module.emit()
            return
        self._set_module(module_name)

    def pipeline_finished(self):
        if self.imgtrans_proj is None:
            return True
        elif self.finished_counter >= self.num_process_pages:
            return True
        return False

    def initImgtransPipeline(self, proj: ProjImgTrans):
        if self.isRunning():
            self.terminate()
        self.imgtrans_proj = proj
        self.finished_counter = 0
        self.pipeline_pagekey_queue.clear()

    def requestStop(self):
        self.stop_requested = True

    def requestCancelModuleInit(self):
        """Request cooperative cancellation of module preparation."""
        self.cancel_event.set()

    def run(self):
        if self.job is not None:
            try:
                self.job()
            except Exception as e:
                create_error_dialog(
                    e, self.tr("Module task failed."), f"ModuleThreadFailed:{self.module_key}"
                )
        self.job = None


class InpaintThread(ModuleThread):
    finish_inpaint = Signal(dict)
    inpainting = False
    inpaint_failed = Signal()

    def __init__(self, *args, **kwargs) -> None:
        super().__init__("inpainter", INPAINTERS, *args, **kwargs)

    @property
    def inpainter(self) -> InpainterBase:
        return self.module

    def setInpainter(self, inpainter: str):
        self.job = lambda: self._set_module(inpainter)
        self.start()

    def inpaint(
        self, img: np.ndarray, mask: np.ndarray, img_key: str = None, inpaint_rect=None, inpainter=None,
        *, qwen_padding=None, prompt=None, alpha_region=None,
    ):
        self.job = lambda: self._inpaint(
            img, mask, img_key, inpaint_rect, inpainter,
            qwen_padding=qwen_padding, prompt=prompt, alpha_region=alpha_region,
        )
        self.start()

    def _inpaint(
        self, img: np.ndarray, mask: np.ndarray, img_key: str = None, inpaint_rect=None, inpainter=None,
        *, qwen_padding=None, prompt=None, alpha_region=None,
    ):
        inpaint_dict = {}
        self.inpainting = True
        try:
            engine = inpainter or self.inpainter
            options = {}
            if qwen_padding is not None:
                options["qwen_padding"] = qwen_padding
            if prompt is not None:
                options["prompt"] = prompt
            if alpha_region is not None:
                options["alpha_region"] = alpha_region
            inpainted = engine.inpaint(img, mask, **options)
            inpaint_dict = {
                "inpainted": inpainted,
                "img": img,
                "mask": mask,
                "img_key": img_key,
                "inpaint_rect": inpaint_rect,
            }
            self.finish_inpaint.emit(inpaint_dict)
        except Exception as e:
            create_error_dialog(e, self.tr("Inpainting Failed."), "InpaintFailed")
            self.inpainting = False
            self.inpaint_failed.emit()
        self.inpainting = False


class TextDetectThread(ModuleThread):
    finish_detect_page = Signal(str)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__("textdetector", TEXTDETECTORS, *args, **kwargs)

    def setTextDetector(self, textdetector: str):
        self.job = lambda: self._set_module(textdetector)
        self.start()

    @property
    def textdetector(self) -> TextDetectorBase:
        return self.module


class OCRThread(ModuleThread):
    finish_ocr_page = Signal(str)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__("ocr", OCR, *args, **kwargs)

    def setOCR(self, ocr: str):
        self.job = lambda: self._set_module(ocr)
        self.start()

    @property
    def ocr(self) -> OCRBase:
        return self.module


class TranslateThread(ModuleThread):
    finish_translate_page = Signal(str)
    progress_changed = Signal(int)
    # agent 翻译每轮状态(page_key, turn, tool_names),阶段 5 F 类不黑盒反馈
    agent_status = Signal(str, int, object)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__("translator", TRANSLATORS, *args, **kwargs)
        self.translator: BaseTranslator = self.module

    def _emit_agent_status(self, page_key, turn, tool_names, usage=None):
        self.agent_status.emit(page_key, turn, tool_names)

    def _set_translator(self, translator: str):

        old_translator = self.translator
        source, target = cfg_module.translate_source, cfg_module.translate_target
        if self.translator is not None:
            if getattr(self.translator, "name", None) == translator:
                return

        try:
            params = cfg_module.translator_params[translator]
            translator_module: BaseTranslator = TRANSLATORS.resolve_module(translator)
            if params is not None:
                self.translator = translator_module(
                    source, target, raise_unsupported_lang=False, **params
                )
            else:
                self.translator = translator_module(
                    source, target, raise_unsupported_lang=False
                )
            cfg_module.translate_source = self.translator.lang_source
            cfg_module.translate_target = self.translator.lang_target
            cfg_module.translator = self.translator.name
        except Exception as e:
            if old_translator is None:
                fallback_name = next(iter(TRANSLATORS.module_dict))
                fallback_cls = TRANSLATORS.resolve_module(fallback_name)
                old_translator = fallback_cls(
                    "简体中文", "English", raise_unsupported_lang=False
                )
            self.translator = old_translator
            msg = self.tr("Failed to set translator ") + translator
            create_error_dialog(e, msg, "FailedSetTranslator")

        if hasattr(self.translator, "set_status_callback"):
            self.translator.set_status_callback(self._emit_agent_status)
        self.module = self.translator
        self.finish_set_module.emit()

    def setTranslator(self, translator: str):
        self.job = lambda: self._set_translator(translator)
        self.start()

    def _translate_page(self, page_dict, page_key: str, emit_finished=True, project=None):
        page = page_dict[page_key]
        try:
            self.translator.translate_textblk_lst(
                page,
                project=project or getattr(self, 'imgtrans_proj', None),
                page_key=page_key,
            )
        except Exception as e:
            create_error_dialog(e, self.tr("Translation Failed."), "TranslationFailed")
        if emit_finished:
            self.finish_translate_page.emit(page_key)

    def translatePage(self, page_dict, page_key: str):
        self.job = lambda: self._translate_page(page_dict, page_key)
        self.start()

    def push_pagekey_queue(self, page_key: str):
        self.pipeline_pagekey_queue.append(page_key)

    def runTranslatePipeline(self, imgtrans_proj: ProjImgTrans):
        self.initImgtransPipeline(imgtrans_proj)
        if hasattr(self.translator, "set_project"):
            self.translator.set_project(imgtrans_proj)
        self.job = self._run_translate_pipeline
        self.start()

    def _run_translate_pipeline(self):
        delay = self.translator.delay()

        while not self.pipeline_finished():
            if self.stop_requested:
                self.module_thread_stopped.emit()
                self.stop_requested = False
                break

            if len(self.pipeline_pagekey_queue) == 0:
                time.sleep(0.1)
                continue

            page_key = self.pipeline_pagekey_queue.pop(0)
            trans_success = True
            try:
                self._translate_page(
                    self.imgtrans_proj.pages, page_key,
                    emit_finished=False, project=self.imgtrans_proj,
                )
            except Exception as e:
                # TODO: allowing retry/skip/terminate
                trans_success = False
                msg = self.tr("Translation Failed.")
                if isinstance(e, MissingTranslatorParams):
                    msg = (
                        msg
                        + "\n"
                        + str(e)
                        + (self.tr(" is required for %s") % self.translator.name)
                    )

                self.blockSignals(False)
                create_error_dialog(e, msg, "TranslationFailed")
            self.finished_counter += 1
            if trans_success:
                self.imgtrans_proj.update_page_progress(
                    page_key, RunStatus.FIN_TRANSLATE
                )
            self.progress_changed.emit(self.finished_counter)

            if not self.pipeline_finished() and delay > 0:
                time.sleep(delay)


class ImgtransThread(QThread):
    pipeline_stopped = Signal()
    update_detect_progress = Signal(int)
    update_ocr_progress = Signal(int)
    update_translate_progress = Signal(int)
    update_inpaint_progress = Signal(int)

    finish_blktrans_stage = Signal(str, int)
    finish_blktrans = Signal(int, list)
    unload_modules = Signal(list)

    detect_counter = 0
    ocr_counter = 0
    translate_counter = 0
    inpaint_counter = 0

    def __init__(
        self,
        textdetect_thread: TextDetectThread,
        ocr_thread: OCRThread,
        translate_thread: TranslateThread,
        inpaint_thread: InpaintThread,
        *args,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.textdetect_thread = textdetect_thread
        self.ocr_thread = ocr_thread
        self.translate_thread = translate_thread
        self.translate_thread.module_thread_stopped.connect(
            self.on_module_thread_stopped
        )
        self.inpaint_thread = inpaint_thread
        self.job = None
        self.imgtrans_proj: ProjImgTrans = None
        self.stop_requested = False
        self.pages_to_process = None  # 需要处理的页面列表（用于继续运行模式）

    def on_module_thread_stopped(self):
        while True:
            # might freeze UI
            if (
                self.translate_thread.isRunning()
                or self.inpaint_thread.isRunning()
                or self.ocr_thread.isRunning()
                or self.textdetect_thread.isRunning()
            ):
                time.sleep(0.05)
                continue
            break

        self.pipeline_stopped.emit()

    @property
    def textdetector(self) -> TextDetectorBase:
        return self.textdetect_thread.textdetector

    @property
    def ocr(self) -> OCRBase:
        return self.ocr_thread.ocr

    @property
    def translator(self) -> BaseTranslator:
        return self.translate_thread.translator

    @property
    def inpainter(self) -> InpainterBase:
        return self.inpaint_thread.inpainter

    def runImgtransPipeline(self, imgtrans_proj: ProjImgTrans, pages_to_process=None):
        self.imgtrans_proj = imgtrans_proj
        self.pages_to_process = pages_to_process  # 保存需要处理的页面列表
        self.num_pages = len(self.imgtrans_proj.pages)
        self.stop_requested = False
        # 创建处理索引到实际页面索引的映射
        self.process_idx_to_page_idx = {}
        self.job = self._imgtrans_pipeline
        self.start()

    def requestStop(self):
        """Request stop current task"""
        if self.isRunning():
            self.stop_requested = True
        # 同时停止翻译线程
        if self.translate_thread.isRunning():
            self.translate_thread.requestStop()

    def runBlktransPipeline(
        self,
        blk_list: List[TextBlock],
        tgt_img: np.ndarray,
        mode: int,
        blk_ids: List[int],
        tgt_mask,
        page_key: str = None,
    ):
        # 单框/选区翻译所在页(设计 §9:page_key 此前恒 None,导致单框任务定位不到页面)
        self.current_page_key = page_key
        self.job = lambda: self._blktrans_pipeline(
            blk_list, tgt_img, mode, blk_ids, tgt_mask
        )
        self.start()

    def _blktrans_pipeline(
        self,
        blk_list: List[TextBlock],
        tgt_img: np.ndarray,
        mode: int,
        blk_ids: List[int],
        tgt_mask,
    ):
        if mode >= 0 and mode < 3:
            try:
                ocr_mod = self.ocr_thread.module
                if ocr_mod is None:
                    LOGGER.warning(
                        "OCR module not loaded, skipping OCR in blktrans"
                    )
                else:
                    ocr_mod.run_ocr(tgt_img, blk_list, split_textblk=True)
            except Exception as e:
                create_error_dialog(e, self.tr("OCR Failed."), "OCRFailed")

        if mode != 0 and mode < 3:
            try:
                trans_mod = self.translate_thread.module
                if trans_mod is None:
                    LOGGER.warning(
                        "Translator module not loaded, "
                        "skipping translate in blktrans"
                    )
                else:
                    trans_mod.translate_textblk_lst(
                        blk_list,
                        project=getattr(self, 'imgtrans_proj', None),
                        page_key=getattr(self, 'current_page_key', None),
                    )
            except Exception as e:
                create_error_dialog(
                    e, self.tr("Translation Failed."), "TranslationFailed"
                )
        if mode > 1:
            im_h, im_w = tgt_img.shape[:2]
            progress_prod = 100.0 / len(blk_list) if len(blk_list) > 0 else 0
            try:
                for ii, blk in enumerate(blk_list):
                    xyxy_ori = np.array(blk.xyxy, dtype=np.int64)
                    xyxy_ori[::2] = np.clip(xyxy_ori[::2], 0, im_w)
                    xyxy_ori[1::2] = np.clip(xyxy_ori[1::2], 0, im_h)
                    edit_rect = xyxy_ori.tolist()
                    xyxy = enlarge_window(edit_rect, im_w, im_h)
                    xyxy = np.array(xyxy)
                    x1, y1, x2, y2 = xyxy.astype(np.int64)
                    blk.region_inpaint_dict = None
                    if y2 - y1 > 2 and x2 - x1 > 2:
                        im = np.copy(tgt_img[y1:y2, x1:x2])
                        maskseg_method = get_maskseg_method()
                        inpaint_mask_array, ballon_mask, bub_dict = maskseg_method(
                            im, mask=tgt_mask[y1:y2, x1:x2]
                        )
                        mask = self.post_process_mask(inpaint_mask_array)
                        inpainter = self.inpaint_thread.inpainter
                        inpainter_name = (
                            getattr(inpainter, "name", "") or cfg_module.inpainter
                        )
                        qwen = inpainter_name == "qwen-image-2-1-turbo"
                        ox1, oy1, ox2, oy2 = edit_rect
                        if qwen:
                            # Keep segmentation independent of Qwen's context.
                            # Nearby lettering in the extra margin is reference
                            # artwork only, not part of the edit mask.
                            mask = mask[
                                max(0, oy1 - y1) : max(0, oy2 - y1),
                                max(0, ox1 - x1) : max(0, ox2 - x1),
                            ]
                        if mask is not None and mask.sum() > 0:
                            if inpainter is None:
                                LOGGER.warning(
                                    "Inpainter not loaded, "
                                    "skipping inpaint in blktrans"
                                )
                            elif qwen:
                                padding = pcfg.drawpanel.qwen_padding
                                crop_img, crop_mask, bounds, alpha_region = inpaint_crop(
                                    tgt_img,
                                    mask,
                                    edit_rect,
                                    padding,
                                    alpha_bounds=(x1, y1, x2, y2),
                                )
                                options = {"qwen_padding": padding}
                                if alpha_region is not None:
                                    options["alpha_region"] = alpha_region
                                inpainted = inpainter.inpaint(
                                    crop_img, crop_mask, **options
                                )
                                rx1, ry1 = (
                                    max(0, ox1 - bounds[0]),
                                    max(0, oy1 - bounds[1]),
                                )
                                rx2, ry2 = (
                                    min(bounds[2] - bounds[0], ox2 - bounds[0]),
                                    min(bounds[3] - bounds[1], oy2 - bounds[1]),
                                )
                                if ry2 > ry1 and rx2 > rx1:
                                    region = np.s_[ry1:ry2, rx1:rx2]
                                    blk.region_inpaint_dict = {
                                        "img": crop_img[region].copy(),
                                        "mask": crop_mask[region].copy(),
                                        "inpaint_rect": edit_rect,
                                        "inpainted": inpainted[region].copy(),
                                    }
                            else:
                                inpainted = inpainter.inpaint(im, mask)
                                blk.region_inpaint_dict = {
                                    "img": im,
                                    "mask": mask,
                                    "inpaint_rect": [x1, y1, x2, y2],
                                    "inpainted": inpainted,
                                }
                    self.finish_blktrans_stage.emit(
                        "inpaint", int((ii + 1) * progress_prod)
                    )
            except Exception as e:
                create_error_dialog(
                    e, self.tr("Inpaint Failed."), "InpaintFailed"
                )
        self.finish_blktrans.emit(mode, blk_ids)

    def _imgtrans_pipeline(self):
        self.detect_counter = 0
        self.ocr_counter = 0
        self.translate_counter = 0
        self.inpaint_counter = 0

        # 如果指定了pages_to_process，只处理这些页面
        all_pages = list(self.imgtrans_proj.pages.keys())
        if self.pages_to_process is not None and len(self.pages_to_process) > 0:
            pages_to_iterate = self.pages_to_process
            self.num_pages = num_pages = len(self.pages_to_process)
            # 建立处理索引到实际页面索引的映射
            for process_idx, page_name in enumerate(pages_to_iterate):
                if page_name in all_pages:
                    self.process_idx_to_page_idx[process_idx] = all_pages.index(
                        page_name
                    )
            LOGGER.info(f"Processing specific pages: {len(pages_to_iterate)} pages")
        else:
            pages_to_iterate = all_pages
            self.num_pages = num_pages = len(self.imgtrans_proj.pages)
            # 处理索引等于实际页面索引
            for i in range(num_pages):
                self.process_idx_to_page_idx[i] = i
            LOGGER.info(f"Processing all {num_pages} pages")
        self.textdetect_thread.num_process_pages = self.num_pages
        self.ocr_thread.num_process_pages = self.num_pages
        self.inpaint_thread.num_process_pages = self.num_pages
        self.translate_thread.num_process_pages = self.num_pages

        low_vram_trans = False
        if self.translator is not None:
            low_vram_trans = self.translator.low_vram_mode
            self.parallel_trans = (
                not self.translator.is_computational_intensive() and not low_vram_trans
            )
        else:
            self.parallel_trans = False
        if self.parallel_trans and cfg_module.enable_translate:
            self.translate_thread.runTranslatePipeline(self.imgtrans_proj)

        if cfg_module.enable_translate and hasattr(self.translator, "set_project"):
            self.translator.set_project(self.imgtrans_proj)

        for imgname in pages_to_iterate:
            # 检查是否请求停止
            if self.stop_requested:
                LOGGER.info("Image translation pipeline stopped by user")
                break

            img = self.imgtrans_proj.read_img(imgname)
            mask = blk_list = None
            need_save_mask = False
            if cfg_module.enable_detect:
                try:
                    mask, blk_list = self.textdetector.detect(img, self.imgtrans_proj)
                    need_save_mask = True
                except Exception as e:
                    create_error_dialog(
                        e, self.tr("Text Detection Failed."), "TextDetectFailed"
                    )
                    blk_list = []
                self.detect_counter += 1
                if pcfg.module.keep_exist_textlines:
                    blk_list = self.imgtrans_proj.pages[imgname] + blk_list
                    blk_list = sort_regions(blk_list)
                    existed_mask = self.imgtrans_proj.load_mask_by_imgname(imgname)
                    if existed_mask is not None:
                        mask = np.bitwise_or(mask, existed_mask)
                self.imgtrans_proj.pages[imgname] = blk_list
                # 页屏障（阶段 4）：检测管线整体换新 blk_list，该页既有
                # 撤销命令的 blk 锚点全部失效，代数 +1 使其判定为僵尸；
                # 检测遮罩重写同属图像栈外写入（3b），图像代数一并 +1
                self.imgtrans_proj.bump_page_generation(imgname)
                self.imgtrans_proj.bump_page_image_generation(imgname)

                if mask is not None and not cfg_module.enable_ocr:
                    self.imgtrans_proj.save_mask(imgname, mask)
                    need_save_mask = False

                self.imgtrans_proj.update_page_progress(imgname, RunStatus.FIN_DET)
                self.update_detect_progress.emit(self.detect_counter)

            if blk_list is None:
                blk_list = (
                    self.imgtrans_proj.pages[imgname]
                    if imgname in self.imgtrans_proj.pages
                    else []
                )

            if cfg_module.enable_ocr:
                if self.ocr is None:
                    LOGGER.warning("OCR module not loaded, skipping OCR stage")
                else:
                    try:
                        self.ocr.run_ocr(img, blk_list)
                    except Exception as e:
                        create_error_dialog(
                            e, self.tr("OCR Failed."), "OCRFailed"
                        )
                self.ocr_counter += 1

                # 字形掩膜 -> 原文字号；只有声明 provides_glyph_mask 的检测器生效。
                estimates = apply_mask_font_sizes_from_detector(
                    blk_list, mask, self.textdetector
                )
                if estimates:
                    LOGGER.debug(
                        "glyph-mask font size: %d blocks, %d matched",
                        len(estimates),
                        sum(1 for estimate in estimates if estimate.final_em),
                    )

                self.imgtrans_proj.update_page_progress(imgname, RunStatus.FIN_OCR)
                self.update_ocr_progress.emit(self.ocr_counter)

            if need_save_mask and mask is not None:
                self.imgtrans_proj.save_mask(imgname, mask)
                need_save_mask = False

            if cfg_module.enable_translate:
                if self.parallel_trans:
                    self.translate_thread.push_pagekey_queue(imgname)
                elif not low_vram_trans:
                    if self.translator is None:
                        LOGGER.warning(
                            "Translator not loaded, skipping translate stage"
                        )
                    else:
                        self.translator.translate_textblk_lst(
                            blk_list,
                            project=self.imgtrans_proj,
                            page_key=imgname,
                        )
                        self.translate_counter += 1
                        self.update_translate_progress.emit(self.translate_counter)

            if cfg_module.enable_inpaint:
                if mask is None:
                    mask = self.imgtrans_proj.load_mask_by_imgname(imgname)

                if mask is not None:
                    if self.inpainter is None:
                        LOGGER.warning(
                            "Inpainter not loaded, skipping inpaint stage"
                        )
                    else:
                        try:
                            inpainted = self.inpainter.inpaint(
                                img, mask, blk_list
                            )
                            self.imgtrans_proj.save_inpainted(
                                imgname, inpainted
                            )
                            # 修复阶段直写图像（3b 页屏障）：该页修复撤销
                            # 历史的端点已与磁盘态脱节，作废成僵尸
                            self.imgtrans_proj.bump_page_image_generation(
                                imgname
                            )
                        except Exception as e:
                            create_error_dialog(
                                e,
                                self.tr("Inpainting Failed."),
                                "InpaintFailed",
                            )

                self.inpaint_counter += 1
                self.imgtrans_proj.update_page_progress(imgname, RunStatus.FIN_INPAINT)
                self.update_inpaint_progress.emit(self.inpaint_counter)
        if cfg_module.enable_translate and low_vram_trans:
            unload_modules(self, ["textdetector", "inpainter", "ocr"])
            for imgname in pages_to_iterate:
                # 检查是否请求停止
                if self.stop_requested:
                    LOGGER.info("Translation stopped by user")
                    break

                blk_list = self.imgtrans_proj.pages[imgname]
                if self.translator is None:
                    LOGGER.warning(
                        "Translator not loaded, skipping low-vram translate"
                    )
                else:
                    self.translator.translate_textblk_lst(
                        blk_list,
                        project=self.imgtrans_proj,
                        page_key=imgname,
                    )
                    self.translate_counter += 1
                    self.imgtrans_proj.update_page_progress(
                        imgname, RunStatus.FIN_TRANSLATE
                    )
                    self.update_translate_progress.emit(
                        self.translate_counter
                    )

        if cfg_module.enable_translate and hasattr(self.translator, "finalize"):
            self.translator.finalize()

        if self.stop_requested and (
            not cfg_module.enable_translate or not self.parallel_trans
        ):
            self.pipeline_stopped.emit()

    def detect_finished(self) -> bool:
        if self.imgtrans_proj is None:
            return True
        return self.detect_counter == self.num_pages or not cfg_module.enable_detect

    def ocr_finished(self) -> bool:
        if self.imgtrans_proj is None:
            return True
        return self.ocr_counter == self.num_pages or not cfg_module.enable_ocr

    def translate_finished(self) -> bool:
        if (
            self.imgtrans_proj is None
            or not cfg_module.enable_translate
        ):
            return True
        if self.parallel_trans:
            # 检查翻译计数器是否达到需要处理的页面数
            return self.translate_thread.finished_counter >= self.num_pages
        return (
            self.translate_counter == self.num_pages or not cfg_module.enable_translate
        )

    def inpaint_finished(self) -> bool:
        if self.imgtrans_proj is None or not cfg_module.enable_inpaint:
            return True
        return self.inpaint_counter == self.num_pages or not cfg_module.enable_inpaint

    def run(self):
        if self.job is not None:
            self.job()
        self.job = None

    def recent_finished_index(self, ref_counter: int) -> int:
        if cfg_module.enable_detect:
            ref_counter = min(ref_counter, self.detect_counter)
        if cfg_module.enable_ocr:
            ref_counter = min(ref_counter, self.ocr_counter)
        if cfg_module.enable_inpaint:
            ref_counter = min(ref_counter, self.inpaint_counter)
        if cfg_module.enable_translate:
            if self.parallel_trans:
                ref_counter = min(ref_counter, self.translate_thread.finished_counter)
            else:
                ref_counter = min(ref_counter, self.translate_counter)

        process_idx = ref_counter - 1
        # 将处理索引转换为实际页面索引
        if (
            hasattr(self, "process_idx_to_page_idx")
            and process_idx in self.process_idx_to_page_idx
        ):
            return self.process_idx_to_page_idx[process_idx]
        return process_idx


def unload_modules(self, module_names):
    model_deleted = False
    for module in module_names:
        module = getattr(self, module)
        if hasattr(module, "unload_model"):
            model_deleted = model_deleted or module.unload_model()
    if model_deleted:
        soft_empty_cache()


def _ensure_module_deps(module_type: str, key: str) -> bool:
    """选中模块时把「缺的 pip 包 / 权重文件」交给后台下载任务，**立即返回**。

    行为定稿见 ``docs/技术实现/模型文件管理_设计方案_存档.md`` §5：选模块只负责
    **启动**后台下载——不弹确认、不弹进度窗、不阻断交互，模块照常切换；
    进度与结果只进终端与 ``logs/*.log``。真正「用不了」时才由运行前检查
    （``ui/mainwindow.py`` 的 ``run_imgtrans``）与加载期异常弹窗（§5.4）。

    判定走 ``modules/__init__.py::GET_MODULE_REQUIREMENTS``——**只读注册表元数据，
    不导入模块体**：resolve 会触发 torch/cv2 等重量级 C 扩展导入，在主线程上会
    冻住界面好几秒。

    例外一条：模块声明了 ``requires_gpu`` 而本机没有加速设备时**不下**，改弹一次
    说明窗（``ui/model_downloads.py::gpu_required_message``）——那种机器上装完也用
    不了，白白吃掉 1.9GB 权重与 128MB 依赖。模块本身照常切换，缺文件后头还有运行前
    检查兜着。

    返回值恒为 ``True``，保留它只为调用点可读；原先 ``False`` 表示用户点了
    「Later」、调用方要把选择器回滚回去，那个分支已随模态窗一起消失。
    """
    try:
        from ui.model_downloads import gpu_requirement_block, model_downloads

        reason = gpu_requirement_block(module_type, key)
        if reason:
            create_info_dialog(reason, btn_type=QMessageBox.StandardButton.Ok)
            return True
        model_downloads().start(module_type, key)
    except Exception as e:
        # 起任务失败不该拦住模块切换——缺文件后头还有运行前检查兜着
        LOGGER.warning(
            "Failed to start background download for %s/%s: %s",
            module_type,
            key,
            e,
        )
    return True


class ModuleManager(QObject):
    imgtrans_proj: ProjImgTrans = None

    finish_translate_page = Signal(str)
    canvas_inpaint_finished = Signal(dict)
    canvas_inpaint_failed = Signal()
    ai_inpaint_progress = Signal(dict)
    inpaint_th_finished = Signal()

    imgtrans_pipeline_finished = Signal()
    blktrans_pipeline_finished = Signal(int, list)
    page_trans_finished = Signal(int)

    run_canvas_inpaint = False
    is_waiting_th = False
    block_set_inpainter = False

    def __init__(self, imgtrans_proj: ProjImgTrans, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.imgtrans_proj = imgtrans_proj
        self.check_inpaint_fin_timer = QTimer(self)
        self.check_inpaint_fin_timer.timeout.connect(self.check_inpaint_th_finished)
        # Pending inpainter switch: set when the user changes the inpainter while
        # a repair is still running, so the switch is applied once the thread is
        # idle instead of locking the UI behind a modal "Set Inpainter..." box.
        self._pending_inpainter = None
        self._wait_inpainter_dialog = None
        # Cached online-LLM inpainter for the dedicated "AI 修图" canvas tool.
        # The auto-pipeline never uses it (LLMInpaint is filtered from the local
        # engine dropdown); it is dispatched only when the AI tool requests one.
        self._ai_inpainter = None
        self._ai_inpainter_profile = None
        self._canvas_inpaint_request = None

    def setupThread(
        self,
        config_panel: ConfigPanel,
        imgtrans_progress_msgbox: ImgtransProgressMessageBox,
    ):
        self.config_panel = config_panel
        self.textdetect_thread = TextDetectThread()

        self.ocr_thread = OCRThread()

        self.translate_thread = TranslateThread()
        self.translate_thread.progress_changed.connect(
            self.on_update_translate_progress
        )
        self.translate_thread.finish_translate_page.connect(
            self.on_finish_translate_page
        )
        self.translate_thread.agent_status.connect(self.on_agent_turn_status)

        self.inpaint_thread = InpaintThread()
        self.inpaint_thread.finish_inpaint.connect(self.on_finish_inpaint)

        # ── Module preparation progress dialog ─────────────────────
        self.prepare_msgbox = ProgressMessageBox(
            "", True, None
        )
        self.prepare_msgbox.stop_clicked.connect(self.cancelModulePreparation)

        for module_thread in [
            self.textdetect_thread,
            self.ocr_thread,
            self.translate_thread,
            self.inpaint_thread,
        ]:
            module_thread.module_prepare_progress.connect(
                self.on_module_prepare_progress
            )
            module_thread.finish_set_module.connect(
                lambda th=module_thread: self.on_module_prepare_finished(th)
            )

        self.progress_msgbox = imgtrans_progress_msgbox
        self.progress_msgbox.stop_clicked.connect(self.stopImgtransPipeline)

        self.imgtrans_thread = ImgtransThread(
            self.textdetect_thread,
            self.ocr_thread,
            self.translate_thread,
            self.inpaint_thread,
        )
        self.imgtrans_thread.update_detect_progress.connect(
            self.on_update_detect_progress
        )
        self.imgtrans_thread.update_ocr_progress.connect(self.on_update_ocr_progress)
        self.imgtrans_thread.update_translate_progress.connect(
            self.on_update_translate_progress
        )
        self.imgtrans_thread.update_inpaint_progress.connect(
            self.on_update_inpaint_progress
        )
        self.imgtrans_thread.finish_blktrans_stage.connect(
            self.on_finish_blktrans_stage
        )
        self.imgtrans_thread.finish_blktrans.connect(self.on_finish_blktrans)
        self.imgtrans_thread.pipeline_stopped.connect(self.on_imgtrans_thread_stopped)

        self.translator_panel = translator_panel = config_panel.trans_config_panel
        translator_params = merge_config_module_params(
            cfg_module.translator_params, GET_VALID_TRANSLATORS(), TRANSLATORS.get
        )
        translator_panel.addModulesParamWidgets(
            translator_params, _build_dep_notes(TRANSLATORS)
        )
        translator_panel.setModule(cfg_module.translator)
        translator_panel.translator_changed.connect(self.setTranslator)
        translator_panel.paramwidget_edited.connect(self.on_translatorparam_edited)
        from modules.translators.hooks import chs2cht

        BaseTranslator.register_postprocess_hooks({"chs2cht": chs2cht})

        self.inpaint_panel = inpainter_panel = config_panel.inpaint_config_panel
        inpainter_params = merge_config_module_params(
            cfg_module.inpainter_params, GET_VALID_INPAINTERS(), INPAINTERS.get
        )
        # Populate image-capable profile options for the online LLM inpainter
        from utils.profile_manager import get_image_profile_names

        for mod_key in ("LLMInpaint",):
            if mod_key in inpainter_params and isinstance(inpainter_params[mod_key], dict):
                profile_cfg = inpainter_params[mod_key].get("profile")
                if isinstance(profile_cfg, dict):
                    profile_cfg["options"] = get_image_profile_names()
        inpainter_panel.addModulesParamWidgets(
            inpainter_params, _build_dep_notes(INPAINTERS)
        )
        inpainter_panel.setModule(cfg_module.inpainter)
        inpainter_panel.paramwidget_edited.connect(self.on_inpainterparam_edited)
        inpainter_panel.inpainter_changed.connect(self.setInpainter)
        # "Skip simple cases" moved to the run dialog; push the persisted value
        # into the inpainter class attribute it gates.
        InpainterBase.check_need_inpaint = bool(cfg_module.check_need_inpaint)

        self.textdetect_panel = textdetector_panel = config_panel.detect_config_panel
        textdetector_params = merge_config_module_params(
            cfg_module.textdetector_params,
            GET_VALID_TEXTDETECTORS(),
            TEXTDETECTORS.get,
            inherit_from=TEXTDETECTOR_PARAM_INHERITANCE,
            inherit_exclude=TEXTDETECTOR_PARAM_INHERITANCE_EXCLUDE,
        )
        textdetector_panel.addModulesParamWidgets(
            textdetector_params, _build_dep_notes(TEXTDETECTORS)
        )
        textdetector_panel.setModule(cfg_module.textdetector)
        textdetector_panel.paramwidget_edited.connect(self.on_textdetectorparam_edited)
        textdetector_panel.detector_changed.connect(self.setTextDetector)

        self.ocr_panel = ocr_panel = config_panel.ocr_config_panel
        ocr_params = merge_config_module_params(
            cfg_module.ocr_params, GET_VALID_OCR(), OCR.get
        )
        # Populate vision profile options for LLM OCR
        from utils.profile_manager import (
            get_vision_profile_names,
            heal_profile_selector,
        )

        for mod_key in ("llm_ocr",):
            if mod_key in ocr_params and isinstance(ocr_params[mod_key], dict):
                profile_cfg = ocr_params[mod_key].get("profile")
                if isinstance(profile_cfg, dict):
                    profile_cfg["options"] = get_vision_profile_names()
                    heal_profile_selector(profile_cfg, vision=True)
        ocr_panel.addModulesParamWidgets(ocr_params, _build_dep_notes(OCR))
        ocr_panel.setModule(cfg_module.ocr)
        ocr_panel.paramwidget_edited.connect(self.on_ocrparam_edited)
        ocr_panel.ocr_changed.connect(self.setOCR)
        config_panel.profiles_changed.connect(self._on_profiles_changed)
        config_panel.unload_models.connect(self.unload_all_models)
        config_panel.model_unload_requested.connect(self.unload_module_for)

    def unload_module_for(self, module_type: str):
        if getattr(self, "background_task_active", False):
            return False
        """卸载某个阶段当前加载的模块。

        「模型文件」节删除权重前必须先走这一步：Windows 上被加载的模型握着
        文件句柄，直接删会失败（见 ``docs/技术实现/模型文件管理_设计方案_存档.md`` §7.1）。
        只卸该阶段而不是全部，免得删一个 OCR 权重顺手把检测器也从显存里赶走。
        """
        if module_type not in {"textdetector", "inpainter", "ocr", "translator"}:
            LOGGER.warning("Unknown module type for unload: %s", module_type)
            return
        try:
            unload_modules(self, {module_type})
        except Exception as e:
            LOGGER.error("unload_module_for(%s) failed: %s", module_type, e)

    def unload_all_models(self) -> bool:
        if getattr(self, "background_task_active", False):
            return False
        """卸载四个阶段的模型（设置页「卸载全部模型」与「释放内存」共用）。

        返回"是否卸干净"：正常卸载（含"本来就没载东西"）为 ``True``；卸载过程抛
        异常为 ``False``——调用方（`ui/mainwindow.py::MainWindow` 的释放内存流程）
        据此把结果提示降级成 warning，后续的交回工作集照常走。**卸载本身没清掉多少
        内存**（实测 1503MB 只掉 0~75MB），大头在交回工作集那一步。
        """
        try:
            unload_modules(self, {"textdetector", "inpainter", "ocr", "translator"})
        except Exception as e:
            LOGGER.error(f"unload_all_models failed: {e}")
            return False
        return True

    def on_module_prepare_progress(self, payload: dict):
        """Update prepare progress dialog with current step."""
        event = payload.get("event", "")
        message = payload.get("message", "")
        module_key = payload.get("module_key", "")
        module_name = payload.get("module", "")
        if event == "installing_packages":
            self.prepare_msgbox.updateTaskProgress(0,
                self.tr("Installing packages for {module}...").format(module=module_name or module_key)
            )
        elif event == "checking_dependencies":
            self.prepare_msgbox.updateTaskProgress(0,
                self.tr("Checking dependencies for {module}...").format(module=module_name or module_key)
            )
        elif event == "downloading":
            self.prepare_msgbox.updateTaskProgress(0,
                self.tr("Downloading files for {module}...").format(module=module_name or module_key)
            )
        elif event == "importing":
            self.prepare_msgbox.updateTaskProgress(0,
                self.tr("Importing {module}...").format(module=module_name or module_key)
            )
        elif event == "loading_model":
            self.prepare_msgbox.updateTaskProgress(0,
                self.tr("Loading model for {module}...").format(module=module_name or module_key)
            )
        else:
            self.prepare_msgbox.updateTaskProgress(0, message or module_name or module_key)

    def on_module_prepare_finished(self, thread: ModuleThread):
        """Check if thread succeeded; close progress if done, show error otherwise."""
        self.prepare_msgbox.hide()
        if not thread.last_set_success and thread.last_error is not None:
            LOGGER.error(
                f"Failed to set {thread.module_key} module '{thread.last_set_module_name}': {thread.last_error}"
            )

    def cancelModulePreparation(self):
        """Cancel any in-progress module preparation."""
        for thread in [
            self.textdetect_thread,
            self.ocr_thread,
            self.translate_thread,
            self.inpaint_thread,
        ]:
            if thread.isRunning():
                thread.requestCancelModuleInit()
        self.prepare_msgbox.hide()

    @property
    def translator(self) -> BaseTranslator:
        return self.translate_thread.translator

    @property
    def inpainter(self) -> InpainterBase:
        return self.inpaint_thread.inpainter

    @property
    def textdetector(self) -> TextDetectorBase:
        return self.textdetect_thread.textdetector

    @property
    def ocr(self) -> OCRBase:
        return self.ocr_thread.ocr

    def translatePage(self, run_target: bool, page_key: str):
        if getattr(self, "background_task_active", False):
            return False
        if not run_target:
            if self.translate_thread.isRunning():
                LOGGER.warning("Terminating a running translation thread.")
                self.translate_thread.terminate()
            return
        self.translate_thread.translatePage(self.imgtrans_proj.pages, page_key)

    def inpainterBusy(self):
        return self.inpaint_thread.isRunning()

    def inpaint(
        self,
        img: np.ndarray,
        mask: np.ndarray,
        img_key: str = None,
        inpaint_rect=None,
        **kwargs,
    ):
        if getattr(self, "background_task_active", False):
            return False
        if self.inpaint_thread.isRunning():
            LOGGER.warning("Waiting for inpainting to finish")
            return
        inpainter = kwargs.pop("inpainter", None)
        qwen_padding = kwargs.pop("qwen_padding", None)
        prompt = kwargs.pop("prompt", None)
        alpha_region = kwargs.pop("alpha_region", None)
        self.inpaint_thread.inpaint(
            img, mask, img_key, inpaint_rect, inpainter,
            qwen_padding=qwen_padding, prompt=prompt, alpha_region=alpha_region,
        )

    def terminateRunningThread(self):
        if self.textdetect_thread.isRunning():
            self.textdetect_thread.quit()
        if self.ocr_thread.isRunning():
            self.ocr_thread.quit()
        if self.inpaint_thread.isRunning():
            self.inpaint_thread.quit()
        if self.translate_thread.isRunning():
            self.translate_thread.quit()

    def check_inpaint_th_finished(self):
        if self.inpaint_thread.isRunning():
            return
        self.check_inpaint_fin_timer.stop()
        if not self.block_set_inpainter:
            return
        # The running repair finally settled — apply the deferred switch (or just
        # clear the pending state if the user cancelled it in the meantime).
        pending = self._pending_inpainter
        self._pending_inpainter = None
        self.block_set_inpainter = False
        self._wait_inpainter_dialog = None
        self.inpaint_th_finished.emit()
        if pending is not None:
            self.setInpainter(pending)

    def runImgtransPipeline(self, pages_to_process=None):
        if getattr(self, "background_task_active", False):
            return False
        if self.imgtrans_proj.is_empty:
            LOGGER.info("proj file is empty, nothing to do")
            self.progress_msgbox.hide()
            return
        self.last_finished_index = -1
        self.terminateRunningThread()

        if (
            cfg_module.all_stages_disabled()
            and self.imgtrans_proj is not None
            and self.imgtrans_proj.num_pages > 0
        ):
            for ii in range(self.imgtrans_proj.num_pages):
                self.page_trans_finished.emit(ii)
            self.imgtrans_pipeline_finished.emit()
            return

        self.progress_msgbox.detect_bar.setVisible(cfg_module.enable_detect)
        self.progress_msgbox.ocr_bar.setVisible(cfg_module.enable_ocr)
        self.progress_msgbox.translate_bar.setVisible(cfg_module.enable_translate)
        self.progress_msgbox.inpaint_bar.setVisible(cfg_module.enable_inpaint)
        self.progress_msgbox.zero_progress()
        self.progress_msgbox.show()
        self.imgtrans_thread.runImgtransPipeline(self.imgtrans_proj, pages_to_process)

    def stopImgtransPipeline(self):
        """Stop image translation pipeline"""
        LOGGER.info("Stopping image translation pipeline...")
        self.imgtrans_thread.requestStop()

    def runBlktransPipeline(
        self,
        blk_list: List[TextBlock],
        tgt_img: np.ndarray,
        mode: int,
        blk_ids: List[int],
        tgt_mask,
        page_key: str = None,
    ):
        if getattr(self, "background_task_active", False):
            return False
        self.terminateRunningThread()
        self.progress_msgbox.hide_all_bars()
        if mode >= 0 and mode < 3:
            self.progress_msgbox.ocr_bar.show()
        if mode >= 2:
            self.progress_msgbox.inpaint_bar.show()
        if mode != 0 and mode < 3:
            self.progress_msgbox.translate_bar.show()
        self.progress_msgbox.zero_progress()
        self.progress_msgbox.show()
        self.imgtrans_thread.runBlktransPipeline(
            blk_list, tgt_img, mode, blk_ids, tgt_mask, page_key=page_key
        )

    def on_finish_blktrans_stage(self, stage: str, progress: int):
        if stage == "ocr":
            self.progress_msgbox.updateOCRProgress(progress)
        elif stage == "translate":
            self.progress_msgbox.updateTranslateProgress(progress)
        elif stage == "inpaint":
            self.progress_msgbox.updateInpaintProgress(progress)
        else:
            raise NotImplementedError(f"Unknown stage: {stage}")

    def on_finish_blktrans(self, mode: int, blk_ids: List):
        self.blktrans_pipeline_finished.emit(mode, blk_ids)
        self.progress_msgbox.hide()

    def on_update_detect_progress(self, progress: int):
        ri = self.imgtrans_thread.recent_finished_index(progress)
        if "detect" in shared.pbar:
            shared.pbar["detect"].update(1)
        progress = int(progress / self.imgtrans_thread.num_pages * 100)
        self.progress_msgbox.updateDetectProgress(progress)
        if ri != self.last_finished_index:
            self.last_finished_index = ri
            self.page_trans_finished.emit(ri)
        if progress == 100:
            self.finishImgtransPipeline()

    def on_update_ocr_progress(self, progress: int):
        ri = self.imgtrans_thread.recent_finished_index(progress)
        if "ocr" in shared.pbar:
            shared.pbar["ocr"].update(1)
        progress = int(progress / self.imgtrans_thread.num_pages * 100)
        self.progress_msgbox.updateOCRProgress(progress)
        if ri != self.last_finished_index:
            self.last_finished_index = ri
            self.page_trans_finished.emit(ri)
        if progress == 100:
            self.finishImgtransPipeline()

    def on_agent_turn_status(self, page_key: str, turn: int, tool_names: List):
        """agent 每轮状态:写进翻译进度条消息,长任务不再黑盒(阶段 5 F 类)。"""
        if not self.progress_msgbox.isVisible():
            return
        tools = ", ".join(tool_names) if tool_names else self.tr("waiting for model")
        msg = (
            self.tr("Page %1 · agent turn %2: %3")
            .replace("%1", str(page_key or ""))
            .replace("%2", str(turn))
            .replace("%3", tools)
        )
        bar = self.progress_msgbox.translate_bar
        bar.updateProgress(bar.progressbar.value(), msg)

    def on_update_translate_progress(self, progress: int):
        ri = self.imgtrans_thread.recent_finished_index(progress)
        if "translate" in shared.pbar:
            shared.pbar["translate"].update(1)
        progress = int(progress / self.imgtrans_thread.num_pages * 100)
        self.progress_msgbox.updateTranslateProgress(progress)
        if ri != self.last_finished_index:
            self.last_finished_index = ri
            self.page_trans_finished.emit(ri)
        if progress == 100:
            self.finishImgtransPipeline()

    def on_update_inpaint_progress(self, progress: int):
        ri = self.imgtrans_thread.recent_finished_index(progress)
        if "inpaint" in shared.pbar:
            shared.pbar["inpaint"].update(1)
        progress = int(progress / self.imgtrans_thread.num_pages * 100)
        self.progress_msgbox.updateInpaintProgress(progress)
        if ri != self.last_finished_index:
            self.last_finished_index = ri
            self.page_trans_finished.emit(ri)
        if progress == 100:
            self.finishImgtransPipeline()

    def progress(self):
        progress = {}
        num_pages = self.imgtrans_thread.num_pages
        if cfg_module.enable_detect:
            progress["detect"] = self.imgtrans_thread.detect_counter / num_pages
        if cfg_module.enable_ocr:
            progress["ocr"] = self.imgtrans_thread.ocr_counter / num_pages
        if cfg_module.enable_inpaint:
            progress["inpaint"] = self.imgtrans_thread.inpaint_counter / num_pages
        if cfg_module.enable_translate:
            progress["translate"] = self.imgtrans_thread.translate_counter / num_pages
        return progress

    def proj_finished(self):
        if (
            self.imgtrans_thread.detect_finished()
            and self.imgtrans_thread.ocr_finished()
            and self.imgtrans_thread.translate_finished()
            and self.imgtrans_thread.inpaint_finished()
        ):
            return True
        return False

    def finishImgtransPipeline(self):
        if self.proj_finished():
            self.progress_msgbox.hide()
            self.imgtrans_pipeline_finished.emit()

    def on_imgtrans_thread_stopped(self):
        """Thread finished [] ensure progress dialog is closed"""
        # 线程完成了，直接关闭窗口
        self.progress_msgbox.hide()
        self.imgtrans_pipeline_finished.emit()

    def setTranslator(self, translator: str = None, offer_deps: bool = True):
        if getattr(self, "background_task_active", False):
            return False
        if translator is None:
            translator = cfg_module.translator
        if offer_deps:
            select_module("translator", translator)
        cls = TRANSLATORS.get(translator)
        if cls and offer_deps:
            _ensure_module_deps("translator", translator)
        if self.translate_thread.isRunning():
            LOGGER.warning("Terminating a running translation thread.")
            self.translate_thread.terminate()
        self.prepare_msgbox.updateTaskProgress(0,
            self.tr("Preparing module: {module}...").format(module=translator)
        )
        self.prepare_msgbox.show()
        self.translate_thread.setTranslator(translator)

    def setInpainter(self, inpainter: str = None, offer_deps: bool = True):
        if getattr(self, "background_task_active", False):
            return False
        if inpainter is None:
            inpainter = cfg_module.inpainter
        if not self.inpaint_thread.isRunning() and self.block_set_inpainter:
            # A deferred switch was queued but the poll timer hasn't fired yet —
            # drop the stale queue and apply this request directly instead of
            # letting the old pending target override the user's newest choice.
            self._close_wait_inpainter_dialog()
            self._pending_inpainter = None
            self.block_set_inpainter = False
        if self.inpaint_thread.isRunning():
            # A repair is still in flight (e.g. a slow online-LLM request). Defer
            # the switch instead of locking the whole UI behind a modal: remember
            # the target, wait for the running inpaint to finish, then apply it.
            # The user can cancel the wait at any time.
            self._pending_inpainter = inpainter
            self.block_set_inpainter = True
            self._show_wait_inpainter_dialog(inpainter)
            self.check_inpaint_fin_timer.start(300)
            return
        self._start_set_inpainter(inpainter, offer_deps=offer_deps)

    def _start_set_inpainter(self, inpainter: str, offer_deps: bool = True):
        if offer_deps:
            select_module("inpainter", inpainter)
        cls = INPAINTERS.get(inpainter)
        if cls and offer_deps:
            _ensure_module_deps("inpainter", inpainter)
        self.prepare_msgbox.updateTaskProgress(
            0, self.tr("Preparing module: {module}...").format(module=inpainter)
        )
        self.prepare_msgbox.show()
        self.inpaint_thread.setInpainter(inpainter)

    def _show_wait_inpainter_dialog(self, inpainter: str):
        """Non-blocking "waiting to finish" note with a Cancel button."""
        self._close_wait_inpainter_dialog()
        dlg = MessageBox(
            self.tr(
                "Waiting for the current inpainting to finish. It will switch to '{inpainter}' afterwards."
            ).format(inpainter=inpainter),
            modal=False,
        )
        # NoRole so clicking Cancel does not auto-close the box; our handler
        # closes it (via inpaint_th_finished -> done) after resetting state.
        dlg.addButton(self.tr("Cancel"), QMessageBox.ButtonRole.NoRole)
        dlg.buttonClicked.connect(self.cancelPendingInpainter)
        dlg.connect_signals([{"signal": self.inpaint_th_finished, "slot": "done"}])
        dlg.show()
        dlg.raise_()
        self._wait_inpainter_dialog = dlg

    def cancelPendingInpainter(self):
        """Cancel a deferred inpainter switch (user clicked 'Cancel')."""
        self._close_wait_inpainter_dialog()
        self.check_inpaint_fin_timer.stop()
        self._pending_inpainter = None
        self.block_set_inpainter = False
        self.inpaint_th_finished.emit()

    def _close_wait_inpainter_dialog(self):
        dlg = self._wait_inpainter_dialog
        self._wait_inpainter_dialog = None
        if dlg is not None:
            try:
                dlg.done(0)
            except Exception:
                pass

    def setTextDetector(self, textdetector: str = None, offer_deps: bool = True):
        if getattr(self, "background_task_active", False):
            return False
        if textdetector is None:
            textdetector = cfg_module.textdetector
        if offer_deps:
            select_module("textdetector", textdetector)
        cls = TEXTDETECTORS.get(textdetector)
        if cls and offer_deps:
            _ensure_module_deps("textdetector", textdetector)
        # Refresh param widget after dep install so dynamic model lists
        # (e.g. ysgyolo's CKPT_LIST) are picked up.
        self._refresh_module_widget(
            self.config_panel.detect_config_panel, textdetector, cls
        )
        if self.textdetect_thread.isRunning():
            LOGGER.warning("Terminating a running text detection thread.")
            self.textdetect_thread.terminate()
        self.prepare_msgbox.updateTaskProgress(0,
            self.tr("Preparing module: {module}...").format(module=textdetector)
        )
        self.prepare_msgbox.show()
        self.textdetect_thread.setTextDetector(textdetector)

    def setOCR(self, ocr: str = None, offer_deps: bool = True):
        if getattr(self, "background_task_active", False):
            return False
        if ocr is None:
            ocr = cfg_module.ocr
        if offer_deps:
            select_module("ocr", ocr)
        cls = OCR.get(ocr)
        if cls and offer_deps:
            _ensure_module_deps("ocr", ocr)
        if self.ocr_thread.isRunning():
            LOGGER.warning("Terminating a running OCR thread.")
            self.ocr_thread.terminate()
        self.prepare_msgbox.updateTaskProgress(0,
            self.tr("Preparing module: {module}...").format(module=ocr)
        )
        self.prepare_msgbox.show()
        self.ocr_thread.setOCR(ocr)

    def on_finish_translate_page(self, page_key: str):
        self.finish_translate_page.emit(page_key)

    def on_finish_inpaint(self, inpaint_dict: dict):
        if not self.run_canvas_inpaint:
            return
        request = self._canvas_inpaint_request
        apply_result = request is not None and self._canvas_inpaint_source_matches(request)
        self._canvas_inpaint_request = None
        self.run_canvas_inpaint = False
        if not apply_result:
            if request is not None:
                LOGGER.info(
                    "Draw inpaint result discarded: source image changed, rectangle=%s",
                    request.get("inpaint_rect"),
                )
                self.canvas_inpaint_failed.emit()
            return
        edit_rect = request.get("edit_rect")
        if edit_rect is not None:
            left, top = request["inpaint_rect"][:2]
            x1, y1, x2, y2 = edit_rect
            region = np.s_[y1 - top : y2 - top, x1 - left : x2 - left]
            for key in ("img", "inpainted", "mask"):
                value = inpaint_dict.get(key)
                if value is not None:
                    inpaint_dict[key] = value[region].copy()
            inpaint_dict["inpaint_rect"] = list(edit_rect)
        self.canvas_inpaint_finished.emit(inpaint_dict)

    def _canvas_inpaint_source_matches(self, request: dict) -> bool:
        source = request.get("source")
        if source is None or source is not self.imgtrans_proj.inpainted_array:
            return False
        rect = request.get("inpaint_rect")
        img = request.get("img")
        if img is None:
            return False
        if rect is not None:
            x1, y1, x2, y2 = (int(v) for v in rect[:4])
            if (
                x1 < 0
                or y1 < 0
                or y2 > source.shape[0]
                or x2 > source.shape[1]
                or y2 <= y1
                or x2 <= x1
            ):
                return False
            source = source[y1:y2, x1:x2]
        if source.shape[:2] != img.shape[:2]:
            return False
        return np.array_equal(source, img)

    def canvas_inpaint(self, inpaint_dict, inpainter=None):
        if getattr(self, "background_task_active", False):
            return False
        """Dispatch a canvas repair.

        Returns ``True`` when the request was handed to the inpainting thread,
        ``False`` when a previous repair is still running (so the caller can show
        feedback instead of silently losing the request).  The flag is only set
        when the request is actually dispatched, so a dropped request never leaks
        ``run_canvas_inpaint`` into the next finish.  A request carrying
        ``edit_rect`` is cropped back to that selection after the worker finishes.

        ``inpainter`` is an optional module name (e.g. ``"LLMInpaint"``) to force
        a specific engine for this request — used by the "AI 修图" tool so it can
        reach the online-LLM inpainter even though that engine was removed from
        the regular local-engine dropdown.
        """
        if self.inpaint_thread.isRunning():
            LOGGER.warning("Canvas inpaint skipped: inpainting thread is busy.")
            return False
        if inpainter == "LLMInpaint":
            inpainter = self._get_ai_inpainter()
            # Report polling progress (elapsed / % / queued) to the UI via a
            # signal; the engine calls this on the worker thread, so Qt bridges
            # it back to the GUI-thread slots automatically.
            inpainter.set_progress_callback(self.ai_inpaint_progress.emit)
        request = dict(inpaint_dict)
        edit_rect = request.pop("edit_rect", None)
        if not isinstance(inpainter, str):
            active_name = getattr(inpainter or self.inpainter, "name", None)
        else:
            active_name = inpainter
        active_name = active_name or cfg_module.inpainter
        if active_name == "qwen-image-2-1-turbo":
            request.setdefault("qwen_padding", pcfg.drawpanel.qwen_padding)
        snapshot = {
            **request,
            "source": self.imgtrans_proj.inpainted_array
            if self.imgtrans_proj is not None
            else None,
            "img": np.array(request["img"], copy=True),
            "mask": np.array(request["mask"], copy=True)
            if request.get("mask") is not None
            else None,
        }
        if edit_rect is not None:
            snapshot["edit_rect"] = list(edit_rect)
        if not self._canvas_inpaint_source_matches(snapshot):
            LOGGER.info(
                "Canvas inpaint skipped: source image changed, rectangle=%s",
                request.get("inpaint_rect"),
            )
            return False
        worker_request = dict(request)
        if worker_request.get("img") is not None:
            worker_request["img"] = np.array(worker_request["img"], copy=True)
        if worker_request.get("mask") is not None:
            worker_request["mask"] = np.array(worker_request["mask"], copy=True)
        self._canvas_inpaint_request = snapshot
        self.run_canvas_inpaint = True
        try:
            self.inpaint(**worker_request, inpainter=inpainter)
        except Exception:
            self._canvas_inpaint_request = None
            self.run_canvas_inpaint = False
            raise
        return True

    def _get_ai_inpainter(self):
        """Return a cached online-LLM inpainter bound to the current config.

        The engine is recreated only when the active profile name changes, so the
        per-instance rate-limit state survives repeated AI crop dispatches.
        """
        params = cfg_module.inpainter_params.get("LLMInpaint")
        if not isinstance(params, dict):
            params = {}
        profile_obj = params.get("profile")
        profile_name = profile_obj.get("value") if isinstance(profile_obj, dict) else None
        if self._ai_inpainter is None or self._ai_inpainter_profile != profile_name:
            ai_class = INPAINTERS.resolve_module("LLMInpaint")
            self._ai_inpainter = ai_class(**params)
            self._ai_inpainter_profile = profile_name
        return self._ai_inpainter

    def on_translatorparam_edited(self, param_key: str, param_content: dict):
        if getattr(self, "background_task_active", False):
            return False
        if self.translator is not None:
            self.updateModuleSetupParam(self.translator, param_key, param_content)
            cfg_module.translator_params[self.translator.name] = self.translator.params

    def on_inpainterparam_edited(self, param_key: str, param_content: dict):
        if getattr(self, "background_task_active", False):
            return False
        if self.inpainter is not None:
            self.updateModuleSetupParam(self.inpainter, param_key, param_content)
            cfg_module.inpainter_params[self.inpainter.name] = self.inpainter.params

    def on_textdetectorparam_edited(self, param_key: str, param_content: dict):
        if self.textdetector is not None:
            self.updateModuleSetupParam(self.textdetector, param_key, param_content)
            cfg_module.textdetector_params[self.textdetector.name] = (
                self.textdetector.params
            )

    def on_ocrparam_edited(self, param_key: str, param_content: dict):
        if self.ocr is not None:
            self.updateModuleSetupParam(self.ocr, param_key, param_content)
            cfg_module.ocr_params[self.ocr.name] = self.ocr.params

    def _on_profiles_changed(self):
        """Refresh profile-dependent selectors after profiles are edited."""
        # Refresh OCR vision profile options (class-level params)
        from modules import INPAINTERS as _INP
        from modules import OCR as _OCR
        from utils.profile_manager import (
            get_image_profile_names,
            get_profile_names,
            get_vision_profile_names,
            heal_profile_selector,
        )

        ocr_cls = _OCR.module_dict.get("llm_ocr")
        if ocr_cls and hasattr(ocr_cls, "params"):
            profile_cfg = ocr_cls.params.get("profile")
            if isinstance(profile_cfg, dict):
                profile_cfg["options"] = get_vision_profile_names()
                heal_profile_selector(profile_cfg, vision=True)
        # Refresh translator active_profile options (class-level params)
        from modules import TRANSLATORS as _TRANS

        trans_cls = _TRANS.module_dict.get("LLM_API_Translator")
        if trans_cls and hasattr(trans_cls, "params"):
            active_cfg = trans_cls.params.get("active_profile")
            if isinstance(active_cfg, dict):
                active_cfg["options"] = get_profile_names()
                heal_profile_selector(active_cfg)
        # Refresh inpaint LLM profile options (class-level params)
        inp_cls = _INP.module_dict.get("LLMInpaint")
        if inp_cls and hasattr(inp_cls, "params"):
            image_cfg = inp_cls.params.get("profile")
            if isinstance(image_cfg, dict):
                image_cfg["options"] = get_image_profile_names()
                heal_profile_selector(image_cfg, image=True)
        # Invalidate cached param widgets so they get rebuilt with new options
        for panel, module_key in [
            (self.config_panel.ocr_config_panel, "llm_ocr"),
            (self.config_panel.trans_config_panel, "LLM_API_Translator"),
            (self.config_panel.inpaint_config_panel, "LLMInpaint"),
        ]:
            if module_key in panel.param_widget_map:
                old_widget = panel.param_widget_map[module_key]
                if old_widget is not None:
                    old_widget.deleteLater()
                panel.param_widget_map[module_key] = None
        # Rebuild param widgets to reflect new options
        self.config_panel.ocr_config_panel.updateModuleParamWidget()
        self.config_panel.trans_config_panel.updateModuleParamWidget()

    def updateModuleSetupParam(
        self,
        module: Union[InpainterBase, BaseTranslator],
        param_key: str,
        param_content: dict,
    ):

        if param_content.get("flush", False):
            param_widget: ParamComboBox = param_content["widget"]
            result = module.flush(param_key)
            if result is None:
                return
            if not result:
                from qtpy.QtWidgets import QMessageBox

                QMessageBox.warning(
                    self.parent(),
                    self.tr("Refresh failed"),
                    self.tr(
                        "Failed to fetch model list. Please check your API key and host configuration."
                    ),
                )
                return
            param_widget.blockSignals(True)
            current_item = param_widget.currentText()
            param_widget.clear()
            param_widget.addItems(result)
            param_widget.setCurrentText(current_item)
            param_widget.blockSignals(False)
        elif param_content.get("select_path", False):
            dialog = QFileDialog()
            f = module.params[param_key].get("path_filter", None)
            p = dialog.getOpenFileUrl(self.parent(), filter=f)[0].toLocalFile()
            if osp.exists(p):
                param_widget: ParamComboBox = param_content["widget"]
                param_widget.setCurrentText(p)
        else:
            module.updateParam(param_key, param_content["content"])

    def _refresh_module_widget(self, panel, module_name, cls):
        """Refresh a module's param widget after its dependencies were installed.

        Calls module-level refresh hooks (e.g. ``update_ckpt_list()`` for
        ysgyolo) then invalidates the cached ``ParamWidget`` so it is rebuilt
        with current options on next render.
        """
        # 1. Call module-level refresh hooks if they exist
        mod_name = getattr(cls, "__module__", None)
        if mod_name:
            try:
                py_mod = importlib.import_module(mod_name)
                if hasattr(py_mod, "update_ckpt_list"):
                    py_mod.update_ckpt_list()
            except Exception:
                pass
        # 2. Invalidate cached ParamWidget so it gets rebuilt
        if module_name in panel.param_widget_map:
            old = panel.param_widget_map[module_name]
            if old is not None:
                old.deleteLater()
            panel.param_widget_map[module_name] = None
        panel.updateModuleParamWidget()

    def handle_page_changed(self):
        if not self.imgtrans_thread.isRunning():
            if self.inpaint_thread.inpainting:
                self.run_canvas_inpaint = False
                self.inpaint_thread.terminate()

