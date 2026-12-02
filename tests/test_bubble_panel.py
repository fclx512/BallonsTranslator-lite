"""格式面板「气泡约束」开关：回显、落数据与撤销命令。

钉住的契约（会被 UI/撤销栈后续改动碰到）：

* 选中态驱动开关可用性与勾选（单选／多选全开／闲置禁用）；
* 开启时给无轮廓的块生成矩形 :class:`BubbleShape`；
* 关闭只翻 ``bubble_layout``、**保留** ``bubble_shape``（这样再开启能回到
  用户/检测器给的原轮廓，而不是当前矩形）；
* 一次点击＝一条 ``SetBubbleShapeCommand``，undo/redo 能原样往返。

面板构造复用 ``tests/test_selection_state_panel.py`` 的做法：离屏起
``FontFormatPanel``，用轻量桩替换 ``SW.canvas``（真实画布需要整窗）。

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe -m pytest tests/test_bubble_panel.py -q
"""

import os
import os.path as osp
import sys
import unittest

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ["QT_API"] = "pyqt6"
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from qtpy.QtWidgets import QApplication  # noqa: E402

try:  # PyQt6 把 QUndoStack 放在 QtGui
    from qtpy.QtWidgets import QUndoStack  # noqa: E402
except ImportError:  # pragma: no cover
    from qtpy.QtGui import QUndoStack  # noqa: E402

from utils import config as C  # noqa: E402
from utils.bubble_shape import BubbleShape  # noqa: E402
from utils.fontformat import FontFormat  # noqa: E402
from utils.textblock import TextBlock  # noqa: E402


class _RecordingShapeControl:
    """形状控件桩：只记最后一次挂上的块与 showControls 次数。"""

    def __init__(self):
        self.blk_item = None
        self.shown = 0

    def setBlkItem(self, blk_item):
        self.blk_item = blk_item

    def showControls(self):
        self.shown += 1


class _StubCanvas:
    def __init__(self):
        self.text_undo_stack = QUndoStack()
        self.txtblkShapeControl = _RecordingShapeControl()

    def hasFocus(self):
        return True

    def selected_text_items(self):
        return []

    def push_text_command(self, command):
        # 真实画布还会发 textstack_changed；本用例只关心命令本身。
        self.text_undo_stack.push(command)


def _make_item(idx, frame=(100, 100, 140, 120), text="A short line."):
    from ui.textitem import TextBlkItem

    blk = TextBlock(xyxy=list(frame), translation=text)
    blk._bounding_rect = list(frame)
    return TextBlkItem(blk, idx)


class BubblePanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui import shared_widget as SW
        from ui.text_panel import FontFormatPanel

        cls.SW = SW
        cls.app = QApplication.instance() or QApplication([])
        cls._old_canvas = getattr(SW, "canvas", None)
        cls._old_manager = getattr(SW, "st_manager", None)
        SW.canvas = _StubCanvas()

        cls.panel = FontFormatPanel(cls.app)
        cls.panel.global_format = FontFormat()
        C.active_format = cls.panel.global_format

        class _StubManager:
            formatpanel = cls.panel

        SW.st_manager = _StubManager()

    def setUp(self):
        self.canvas = self.SW.canvas
        self.canvas.text_undo_stack.clear()
        self.panel.set_textblk_item()

    @property
    def checker(self):
        return self.panel.bubbleShapeChecker

    def test_checker_disabled_without_selection(self):
        self.assertFalse(self.checker.isEnabled())
        self.assertFalse(self.checker.isChecked())

    def test_single_selection_reflects_layout_flag(self):
        plain = _make_item(0)
        flow = _make_item(1)
        flow.blk.bubble_shape = BubbleShape.rectangle((100, 100, 140, 120))
        flow.blk.bubble_layout = True

        self.panel.set_textblk_item(plain)
        self.assertTrue(self.checker.isEnabled())
        self.assertFalse(self.checker.isChecked())

        self.panel.set_textblk_item(flow)
        self.assertTrue(self.checker.isEnabled())
        self.assertTrue(self.checker.isChecked())

    def test_enable_builds_rectangle_shape_in_one_command(self):
        item = _make_item(0)
        self.panel.set_textblk_item(item)

        self.panel.on_bubble_shape_changed(True)

        self.assertTrue(item.blk.bubble_layout)
        self.assertIsInstance(item.blk.bubble_shape, BubbleShape)
        self.assertEqual(item.blk.bubble_shape.frame, (100.0, 100.0, 140.0, 120.0))
        self.assertIsNotNone(item.layout.flow_profile)
        self.assertEqual(self.canvas.text_undo_stack.count(), 1)
        self.assertTrue(self.checker.isChecked())
        # 单选：形状控件挂回被选中的块
        self.assertIs(self.canvas.txtblkShapeControl.blk_item, item)
        self.assertGreaterEqual(self.canvas.txtblkShapeControl.shown, 1)

    def test_disable_keeps_shape_and_undo_restores_layout(self):
        item = _make_item(0)
        self.panel.set_textblk_item(item)
        self.panel.on_bubble_shape_changed(True)
        shape = item.blk.bubble_shape

        self.panel.on_bubble_shape_changed(False)

        self.assertFalse(item.blk.bubble_layout)
        # 保留轮廓：关闭只是停止沿轮廓排版，再开启要回到原轮廓。
        self.assertIs(item.blk.bubble_shape, shape)
        self.assertIsNone(item.layout.flow_profile)
        self.assertEqual(self.canvas.text_undo_stack.count(), 2)

        self.canvas.text_undo_stack.undo()
        self.assertTrue(item.blk.bubble_layout)

        self.canvas.text_undo_stack.redo()
        self.assertFalse(item.blk.bubble_layout)

    def test_multi_selection_partial_then_all(self):
        first = _make_item(0)
        second = _make_item(1, frame=(300, 100, 140, 120))
        items = [first, second]

        self.panel.set_textblk_item(second, multi_items=items)
        self.assertTrue(self.checker.isEnabled())
        self.assertFalse(self.checker.isChecked())

        self.panel.on_bubble_shape_changed(True)

        self.assertTrue(first.blk.bubble_layout)
        self.assertTrue(second.blk.bubble_layout)
        self.assertEqual(self.canvas.text_undo_stack.count(), 1)
        self.assertTrue(self.checker.isChecked())
        # 多选：活动块约定＝列表最后一项
        self.assertIs(self.canvas.txtblkShapeControl.blk_item, second)

        # 部分开启：二态复选框显示未勾选（fork 的 QFontChecker 无三态）
        first.blk.bubble_layout = False
        self.panel.sync_bubble_controls()
        self.assertTrue(self.checker.isEnabled())
        self.assertFalse(self.checker.isChecked())

    def test_no_selection_click_is_noop(self):
        self.panel.on_bubble_shape_changed(True)
        self.assertEqual(self.canvas.text_undo_stack.count(), 0)
        self.assertFalse(self.checker.isEnabled())
        self.assertFalse(self.checker.isChecked())

    @classmethod
    def tearDownClass(cls):
        cls.panel.deleteLater()
        cls.app.processEvents()
        # Later test modules reach these globals from Qt slots; a stub left
        # behind turns their AttributeError into a process abort.
        cls.SW.canvas = cls._old_canvas
        cls.SW.st_manager = cls._old_manager


if __name__ == "__main__":
    unittest.main(verbosity=2)
