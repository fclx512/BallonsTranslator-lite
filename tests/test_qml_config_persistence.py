"""QML controller config persistence: coalesced slider writes + final flush."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))
os.chdir(APP_ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

HAS_PYSIDE6 = True
try:
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QGuiApplication
except Exception:  # legacy PyQt6 test env has no PySide6
    HAS_PYSIDE6 = False

if HAS_PYSIDE6:
    import utils.config as config_module
    from utils import shared
    from utils.config import pcfg
    from ui_qml import config_persistence
    from ui_qml.main_window_controller import MainWindowController
    from ui_qml.settings_project import ProjectController
    from ui_qml.theme_bridge import ThemeBridge


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@unittest.skipUnless(HAS_PYSIDE6, "PySide6 environment required")
class QmlConfigPersistenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        config_persistence._reset_for_tests()
        self._tmp = tempfile.TemporaryDirectory(prefix="btl_qml_persist_")
        self.addCleanup(self._tmp.cleanup)
        self._old_config_path = shared.CONFIG_PATH
        shared.CONFIG_PATH = str(Path(self._tmp.name) / "config.json")
        self.addCleanup(self._restore_config_path)
        self._old_save = config_module.save_config
        self.writes: list[bytes] = []

        def counting_save():
            ok = self._old_save()
            if ok:
                self.writes.append(Path(shared.CONFIG_PATH).read_bytes())
            return ok

        config_module.save_config = counting_save
        self.addCleanup(self._restore_save)

    def _restore_config_path(self):
        config_persistence._reset_for_tests()
        shared.CONFIG_PATH = self._old_config_path

    def _restore_save(self):
        config_module.save_config = self._old_save

    def _saved(self) -> dict:
        path = Path(shared.CONFIG_PATH)
        if not path.is_file():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    # ── coalescing helper ────────────────────────────────────────────────

    def test_multiple_schedules_produce_one_write_after_delay(self):
        pcfg.original_transparency = 0.37
        for _ in range(12):
            config_persistence.schedule_config_save(delay_ms=80)
        self.assertEqual(self.writes, [], "debounced step wrote immediately")
        self.assertTrue(config_persistence.config_save_pending())
        _wait(220)
        self.assertEqual(len(self.writes), 1)
        self.assertFalse(config_persistence.config_save_pending())
        self.assertAlmostEqual(self._saved()["original_transparency"], 0.37)

    def test_flush_writes_pending_value_immediately(self):
        pcfg.original_transparency = 0.61
        config_persistence.schedule_config_save(delay_ms=5000)
        self.assertEqual(self.writes, [])
        self.assertTrue(config_persistence.flush_config_save())
        self.assertEqual(len(self.writes), 1)
        self.assertAlmostEqual(self._saved()["original_transparency"], 0.61)
        self.assertFalse(config_persistence.config_save_pending())
        # The canceled timer must not write a duplicate later.
        _wait(60)
        self.assertEqual(len(self.writes), 1)

    def test_save_config_now_cancels_pending_timer(self):
        pcfg.original_transparency = 0.22
        config_persistence.schedule_config_save(delay_ms=5000)
        self.assertTrue(config_persistence.save_config_now())
        self.assertEqual(len(self.writes), 1)
        self.assertFalse(config_persistence.config_save_pending())
        _wait(60)
        self.assertEqual(len(self.writes), 1)

    # ── real controller paths ────────────────────────────────────────────

    def test_slider_controller_setters_coalesce_and_persist_final_value(self):
        old_original = pcfg.original_transparency
        old_mask = pcfg.mask_transparency
        old_wand = pcfg.drawpanel.magicwand_tolerance
        self.addCleanup(self._restore_pcfg, old_original, old_mask, old_wand)
        controller = MainWindowController(ThemeBridge(), persist=True)
        for step in range(1, 11):
            controller.setOriginalCompare(step)
            controller.setMaskOpacity(step)
            controller.setWandTolerance(step + 100)
        # In-memory state updates immediately; no per-step disk write.
        self.assertEqual(controller.originalCompare, 10)
        self.assertEqual(controller.maskOpacity, 10)
        self.assertEqual(controller.wandTolerance, 110)
        self.assertAlmostEqual(pcfg.original_transparency, 0.10)
        self.assertAlmostEqual(pcfg.mask_transparency, 0.10)
        self.assertEqual(pcfg.drawpanel.magicwand_tolerance, 110)
        self.assertEqual(self.writes, [])
        _wait(450)
        self.assertEqual(len(self.writes), 1)
        saved = self._saved()
        self.assertAlmostEqual(saved["original_transparency"], 0.10)
        self.assertAlmostEqual(saved["mask_transparency"], 0.10)
        self.assertEqual(saved["drawpanel"]["magicwand_tolerance"], 110)

        # Immediate flush behaves like window close: no waiting for debounce.
        controller.setOriginalCompare(42)
        controller.setMaskOpacity(17)
        self.assertEqual(len(self.writes), 1)
        self.assertTrue(controller.flushPendingConfigSave())
        self.assertEqual(len(self.writes), 2)
        saved = self._saved()
        self.assertAlmostEqual(saved["original_transparency"], 0.42)
        self.assertAlmostEqual(saved["mask_transparency"], 0.17)

    def test_settings_controller_numeric_edits_coalesce_and_flush(self):
        old_quality = pcfg.imgsave_quality
        self.addCleanup(setattr, pcfg, "imgsave_quality", old_quality)
        controller = ProjectController(persist=True)
        for value in range(91, 99):
            controller.setImgsaveQuality(value)
        self.assertEqual(controller.imgsaveQuality, 98)
        self.assertEqual(self.writes, [])
        _wait(450)
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self._saved()["imgsave_quality"], 98)

        controller.setImgsaveQuality(63)
        self.assertTrue(controller.flushPendingConfigSave())
        self.assertEqual(len(self.writes), 2)
        self.assertEqual(self._saved()["imgsave_quality"], 63)

    def _restore_pcfg(self, original, mask, wand):
        pcfg.original_transparency = original
        pcfg.mask_transparency = mask
        pcfg.drawpanel.magicwand_tolerance = wand


if __name__ == "__main__":
    unittest.main()
