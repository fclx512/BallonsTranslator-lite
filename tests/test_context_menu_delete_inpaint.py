"""右键菜单：单独抹字与删除蒙版命令回归。

Del 快捷键删除文本框并清理其底层蒙版/修复结果（mode=1），右键原有
「Delete」仅删除文本框（mode=0）；右键菜单现在补齐两个显式入口：
- 单独抹字：不跑 OCR/翻译，只对选中块执行 inpaint（mode=3）；
- 删除蒙版：恢复选中块蒙版下的原图像素并清零蒙版，保留文本框/文本。
"""

import os
import os.path as osp
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtpy.QtWidgets import QApplication, QMenu  # noqa: E402

from utils.config import ProgramConfig  # noqa: E402
from ui.context_menu_config import (  # noqa: E402
    CAT_BASIC,
    CAT_PIPELINE,
    COMMAND_REGISTRY,
    DEFAULT_ORDER,
    _merge_default_order,
    cmd_enabled,
    run_cmd,
)


class ContextMenuDeleteInpaintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def _mw(self, selected=True):
        canvas = SimpleNamespace(
            run_blktrans=MagicMock(),
            delete_textblks=MagicMock(),
            delete_blk_masks=MagicMock(),
            have_selected_blkitem=selected,
        )
        return SimpleNamespace(canvas=canvas)

    def test_commands_registered_and_in_default_order(self):
        self.assertIn("inpaint", COMMAND_REGISTRY)
        self.assertIn("delete_mask", COMMAND_REGISTRY)
        self.assertIn("inpaint", DEFAULT_ORDER)
        self.assertIn("delete_mask", DEFAULT_ORDER)
        self.assertEqual(COMMAND_REGISTRY["inpaint"].category, CAT_PIPELINE)
        self.assertEqual(COMMAND_REGISTRY["delete_mask"].category, CAT_BASIC)

    def test_old_saved_order_gets_new_commands_merged(self):
        old = [
            "copy", "paste", "delete",
            "copy_src", "paste_src",
            "translate", "ocr", "ocr_translate", "ocr_translate_inpaint",
        ]
        merged = _merge_default_order(old)
        self.assertIn("delete_mask", merged)
        self.assertIn("inpaint", merged)
        self.assertLess(merged.index("delete"), merged.index("delete_mask"))
        self.assertLess(
            merged.index("ocr_translate_inpaint"), merged.index("inpaint")
        )

    def test_default_config_order_exposes_both(self):
        order = ProgramConfig().context_menu_order
        self.assertIn("inpaint", order)
        self.assertIn("delete_mask", order)
        self.assertLess(order.index("delete"), order.index("delete_mask"))

    def test_inpaint_runs_only_mode_three(self):
        mw = self._mw()
        self.assertTrue(run_cmd(mw, "inpaint"))
        mw.canvas.run_blktrans.emit.assert_called_once_with(3)

    def test_delete_mask_uses_dedicated_signal(self):
        mw = self._mw()
        self.assertTrue(run_cmd(mw, "delete_mask"))
        mw.canvas.delete_blk_masks.emit.assert_called_once_with()
        # 原有 Delete 仍然只删除文本框（mode 0）。
        run_cmd(mw, "delete")
        mw.canvas.delete_textblks.emit.assert_called_with(0)

    def test_enabled_requires_selection(self):
        self.assertTrue(cmd_enabled(self._mw(True), "delete_mask"))
        self.assertFalse(cmd_enabled(self._mw(False), "delete_mask"))

    def test_menu_actions_trigger_expected_signals(self):
        canvas = SimpleNamespace(
            run_blktrans=MagicMock(),
            delete_textblks=MagicMock(),
            delete_blk_masks=MagicMock(),
            have_selected_blkitem=True,
        )
        menu = QMenu()
        COMMAND_REGISTRY["delete_mask"].build_fn(menu, canvas)
        COMMAND_REGISTRY["inpaint"].build_fn(menu, canvas)
        actions = [a for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(len(actions), 2)
        for action in actions:
            action.trigger()
        canvas.delete_blk_masks.emit.assert_called_once_with()
        canvas.run_blktrans.emit.assert_called_once_with(3)


class DeleteBlockMaskCommandTest(unittest.TestCase):
    """onDeleteBlkMask 只清蒙版/恢复像素，不删块，并保证可撤销。"""

    def test_clears_mask_and_restores_original_pixels_only(self):
        from ui.scenetext_manager import SceneTextManager
        from ui.textitem import TextBlkItem

        class FakeItem(TextBlkItem):
            def __init__(self):
                pass

            def absBoundingRect(self):
                return [1, 1, 12, 10]

            def rotation(self):
                return 0

        original = np.full((20, 30, 3), 10, np.uint8)
        inpainted = np.zeros((20, 30, 3), np.uint8)
        mask = np.zeros((20, 30), np.uint8)
        mask[2:8, 3:10] = 255

        pushed = []

        class FakeCanvas:
            def __init__(self):
                self.imgtrans_proj = SimpleNamespace(
                    img_valid=False,
                    inpainted_valid=False,
                    img_array=original,
                    inpainted_array=inpainted,
                    mask_array=mask,
                )

            def selected_text_items(self):
                return [self.item]

            def push_undo_command(self, command):
                pushed.append(command)
                command.redo()

            def updateLayers(self):
                pass

        canvas = FakeCanvas()
        canvas.item = FakeItem()
        ctrl = SimpleNamespace(
            canvas=canvas,
            txtblkShapeControl=SimpleNamespace(blk_item=None),
        )
        SceneTextManager.onDeleteBlkMask(ctrl)

        self.assertEqual(len(pushed), 1)
        cmd = pushed[0]
        # 蒙版区域恢复原图像素、蒙版清零；块外保持修复后状态。
        np.testing.assert_array_equal(inpainted[2:8, 3:10], 10)
        self.assertEqual(int(mask[2:8, 3:10].sum()), 0)
        np.testing.assert_array_equal(inpainted[12:16, 12:18], 0)
        # 文本框仍在选中列表里，没被删除。
        self.assertIs(canvas.selected_text_items()[0], canvas.item)

        cmd.undo()
        np.testing.assert_array_equal(inpainted, 0)
        np.testing.assert_array_equal(mask[2:8, 3:10], 255)
        cmd.redo()
        np.testing.assert_array_equal(inpainted[2:8, 3:10], 10)
        self.assertEqual(int(mask[2:8, 3:10].sum()), 0)


if __name__ == "__main__":
    unittest.main()
