from typing import Optional, Union

import numpy as np
from qtpy.QtCore import QCoreApplication, QThread, Signal
from qtpy.QtGui import QImage, QPixmap
from qtpy.QtWidgets import QDialog, QWidget

from utils import shared
from utils.io_utils import imwrite
from utils.message import create_error_dialog
from utils.proj_imgtrans import ProjImgTrans

from .custom_widget import ProgressMessageBox
from .misc import pixmap2ndarray


class ThreadBase(QThread):
    _thread_exception_type = None
    # Subclasses override this with an explicit-context translate at the
    # literal (runtime tr context is the subclass, not ThreadBase, so the
    # base default is intentionally left untranslated).
    _thread_error_msg = "Thread job failed."

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.job = None

    def on_exec_failed(self):
        return

    def run(self):
        if self.job is not None:
            try:
                self.job()
            except Exception as e:
                self.on_exec_failed()
                create_error_dialog(e, self._thread_error_msg, self._thread_exception_type)
        self.job = None


class ImgSaveThread(ThreadBase):
    img_writed = Signal(str)
    _thread_exception_type = "ImgSaveThread"
    _thread_error_msg = QCoreApplication.translate(
        "ImgSaveThread", "Failed to save image.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.im_save_list = []
        # saveImg can append after the last empty check but before run returns.
        self.finished.connect(self._start_pending_saves)
        self.failure_count = 0

    def wait_for_saves(self, parent: Optional[QWidget]) -> bool:
        """Wait for the worker and all queued writes, including saves added on exit.

        With a GUI parent, cancelling the dialog leaves the saves running.
        Headless runs and final shutdown pass None to drain without a Qt event loop.
        """
        progress = None
        if (
            parent is not None
            and not shared.HEADLESS
            and (self.isRunning() or self.im_save_list)
        ):
            progress = ProgressMessageBox(self.tr("Saving image..."), False, parent)
            progress.task_progress_bar.progressbar.setRange(0, 0)
            self.finished.connect(progress.accept)
        try:
            while True:
                self._start_pending_saves()
                if progress is not None and self.isRunning():
                    if progress.exec_() != QDialog.DialogCode.Accepted:
                        return False
                    continue
                # Qt can report idle during finished delivery. Join before
                # shutdown, then check for saves queued as the worker exited.
                if not self.wait():
                    return False
                if not self.im_save_list:
                    return True
        finally:
            if progress is not None:
                self.finished.disconnect(progress.accept)
                progress.deleteLater()

    def saveImg(
        self,
        save_path: str,
        img: Union[QImage, QPixmap, np.ndarray],
        pagename_in_proj: str = "",
        save_params: Optional[dict] = None,
        keep_alpha: bool = False,
    ) -> None:
        self.im_save_list.append(
            (save_path, img, pagename_in_proj, save_params, keep_alpha)
        )
        self._start_pending_saves()

    def _start_pending_saves(self) -> None:
        # Called on the owner thread. An old finished signal can arrive
        # after saveImg has already started a new run.
        if not self.im_save_list or self.isRunning():
            return
        self.wait()
        self.job = self._save_img
        self.start()

    def _save_img(self):
        while True:
            if len(self.im_save_list) == 0:
                break
            save_path, img, pagename_in_proj, save_params, keep_alpha = (
                self.im_save_list[0]
            )
            if save_params is None:
                save_params = {}
            if isinstance(img, QImage) or isinstance(img, QPixmap):
                img = pixmap2ndarray(img, keep_alpha=keep_alpha)
            imwrite(save_path, img, **save_params)
            self.img_writed.emit(pagename_in_proj)
            self.im_save_list.pop(0)

    def on_exec_failed(self):
        self.failure_count += 1
        if len(self.im_save_list) > 0:
            self.im_save_list.pop(0)
            if len(self.im_save_list) == 0:
                self.job = None
            else:
                try:
                    self.job()
                except Exception as e:
                    self.on_exec_failed()
                    create_error_dialog(e, self._thread_error_msg, self._thread_exception_type)


class ImgTransProjFileIOThread(ThreadBase):
    fin_page = Signal()
    fin_io = Signal()

    _thread_exception_type = "ImgTransProjFileIOThread"
    _thread_error_msg = QCoreApplication.translate(
        "ImgTransProjFileIOThread", "Thread job failed.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.proj: ProjImgTrans = None
        self.fin_counter = 0
        self.num_pages = 0
        self.fin_page.connect(self.on_fin_page)
        self.progress_bar = ProgressMessageBox("task")

    def on_fin_page(self):
        self.fin_counter += 1
        progress = int(self.fin_counter / self.num_pages * 100)
        self.progress_bar.updateTaskProgress(progress)
        if self.fin_counter == self.num_pages:
            self.progress_bar.hide()

    def on_exec_failed(self):
        self.progress_bar.hide()
