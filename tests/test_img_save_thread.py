"""ImgSaveThread queue-drain regressions (upstream d1b2668).

Covers saves enqueued while the writer thread is exiting and the synchronous
shutdown/headless drain path. No Qt event loop is required for wait_for_saves.
"""

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_API", "pyqt6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from qtpy.QtCore import QCoreApplication
from qtpy.QtWidgets import QApplication

from ui.io_thread import ImgSaveThread
from utils import shared
from utils.io_utils import imread


class _PausedSaveThread(ImgSaveThread):
    """Pause on the worker thread after a save batch before run returns."""

    def __init__(self):
        super().__init__()
        self.paused = threading.Event()
        self.release = threading.Event()
        self.pause_count = 0

    def _save_img(self):
        super()._save_img()
        self.pause_count += 1
        self.paused.set()
        self.release.wait(5)


class ImgSaveThreadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.old_headless = shared.HEADLESS
        shared.HEADLESS = True
        self.addCleanup(setattr, shared, "HEADLESS", self.old_headless)

    def test_wait_for_saves_drains_save_queued_while_worker_exits(self):
        image = np.full((8, 8, 3), 80, np.uint8)
        first = os.path.join(self.directory.name, "first.png")
        last = os.path.join(self.directory.name, "last.png")
        writer = _PausedSaveThread()
        try:
            writer.saveImg(first, image)
            self.assertTrue(writer.paused.wait(5))
            writer.saveImg(last, image + 1)
        finally:
            writer.release.set()
            self.assertTrue(writer.wait_for_saves(None))

        self.assertEqual(writer.pause_count, 2)
        self.assertFalse(writer.isRunning())
        self.assertEqual(writer.im_save_list, [])
        np.testing.assert_array_equal(imread(last), image + 1)

    def test_finished_signal_resumes_saves_queued_during_exit(self):
        image = np.full((8, 8, 3), 60, np.uint8)
        first = os.path.join(self.directory.name, "first.png")
        last = os.path.join(self.directory.name, "last.png")
        writer = _PausedSaveThread()
        try:
            writer.saveImg(first, image)
            self.assertTrue(writer.paused.wait(5))
            writer.saveImg(last, image + 1)
            writer.release.set()
            deadline = time.monotonic() + 5
            while (
                not Path(last).is_file()
                or writer.isRunning()
                or writer.im_save_list
            ) and time.monotonic() < deadline:
                QCoreApplication.processEvents()
                time.sleep(0.01)
            self.assertTrue(writer.wait(5000))
        finally:
            writer.release.set()
        self.assertEqual(writer.pause_count, 2)
        np.testing.assert_array_equal(imread(last), image + 1)

    def test_rapid_batch_is_fully_written_by_shutdown_drain(self):
        shared.HEADLESS = False
        writer = ImgSaveThread()
        paths = [
            os.path.join(self.directory.name, f"batch-{index}.png")
            for index in range(10)
        ]
        for index, path in enumerate(paths):
            writer.saveImg(path, np.full((4, 4, 3), index, np.uint8))
        self.assertTrue(writer.wait_for_saves(None))
        self.assertFalse(writer.isRunning())
        self.assertEqual(writer.im_save_list, [])
        for index, path in enumerate(paths):
            np.testing.assert_array_equal(
                imread(path), np.full((4, 4, 3), index, np.uint8)
            )

    def test_empty_queue_drains_immediately(self):
        writer = ImgSaveThread()
        self.assertTrue(writer.wait_for_saves(None))


if __name__ == "__main__":
    unittest.main()
