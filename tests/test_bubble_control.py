"""气泡锚点编辑的引擎契约：撤销命令与 ``BubbleShapeControl`` 手势。

这一层只钉会被画布/工具栏接进来的行为：``SetBubbleShapeCommand`` 的
redo/undo 往返，以及增点/删点/平滑折角/拖拽/快捷键各产生恰好一条命令
（或按预期不产生命令）。不拉主窗口，也不假设 Canvas 的具体实现——
scene 用最小桩（``push_text_command`` + ``bubble_edit_started``）。

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe -m pytest tests/test_bubble_control.py -q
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

from qtpy.QtCore import QPointF, Qt, Signal  # noqa: E402
from qtpy.QtWidgets import (  # noqa: E402
    QApplication,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
)

from utils.bubble_shape import BubbleShape, bubble_path  # noqa: E402
from utils.textblock import TextBlock  # noqa: E402

RECT_NODES = (
    (0, 0, 0, 0, 0, 0),
    (1, 0, 1, 0, 1, 0),
    (1, 1, 1, 1, 1, 1),
    (0, 1, 0, 1, 0, 1),
)
TRIANGLE_NODES = (
    (0.5, 0.0, 0.5, 0.0, 0.5, 0.0),
    (1.0, 1.0, 1.0, 1.0, 1.0, 1.0),
    (0.0, 1.0, 0.0, 1.0, 0.0, 1.0),
)


class _SceneStub(QGraphicsScene):
    """Minimal canvas contract: record pushes and the gesture-start signal."""

    bubble_edit_started = Signal()

    def __init__(self):
        super().__init__()
        self.commands = []
        self.edit_starts = 0
        self.bubble_edit_started.connect(self._on_edit_started)

    def _on_edit_started(self):
        self.edit_starts += 1

    def push_text_command(self, command, update_pushed_step=True):
        self.commands.append(command)
        # QUndoStack pushes execute the command once.
        command.redo()


class _OwnerStub(QGraphicsRectItem):
    """The only surface ``BubbleShapeControl`` asks of its owner."""

    def __init__(self):
        super().__init__()
        self.gv = None


class BubbleControlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui.textitem import TextBlkItem

        cls.TextBlkItem = TextBlkItem
        cls.app = QApplication.instance() or QApplication([])

    def _make_item(self, frame=(100, 100, 140, 120), nodes=RECT_NODES,
                   text="Inside the bubble."):
        from utils.fontformat import FontFormat

        blk = TextBlock(xyxy=list(frame), translation=text)
        blk._bounding_rect = list(frame)
        blk.fontformat = FontFormat(font_family="DejaVu Sans", font_size=18)
        blk.bubble_shape = BubbleShape(frame, nodes)
        blk.bubble_layout = True
        return self.TextBlkItem(blk, 0)

    def _make_control(self, item):
        from ui.text_engine.bubble_control import BubbleShapeControl

        scene = _SceneStub()
        owner = _OwnerStub()
        scene.addItem(owner)
        control = BubbleShapeControl(owner)
        scene.addItem(item)
        # A view must exist and be the active window: hasFocus() is false while
        # the scene is inactive, and the shortcut layer gates on it.
        view = QGraphicsView(scene)
        view.show()
        QApplication.setActiveWindow(view)
        control.bind(item)
        control.refresh()
        control.show()
        scene.view = view
        return scene, control

    # ── undo command ────────────────────────────────────────────────
    def test_set_bubble_shape_command_round_trip(self):
        from ui.text_engine.editing.commands import SetBubbleShapeCommand

        item = self._make_item()
        original = item.blk.bubble_shape
        rect = item.absBoundingRect(qrect=True)
        before = (None, False, rect.getRect())
        after = (original, True, rect.getRect())

        item.set_bubble_shape(None, False, rect)
        self.assertIsNone(item.layout.flow_profile)

        command = SetBubbleShapeCommand([item], [before], [after])
        command.redo()
        self.assertIs(item.blk.bubble_shape, original)
        self.assertTrue(item.blk.bubble_layout)
        self.assertIsNotNone(item.layout.flow_profile)

        command.undo()
        self.assertIsNone(item.blk.bubble_shape)
        self.assertFalse(item.blk.bubble_layout)
        self.assertIsNone(item.layout.flow_profile)

    def test_set_bubble_shape_command_rejects_mismatched_states(self):
        from ui.text_engine.editing.commands import SetBubbleShapeCommand

        item = self._make_item()
        rect = item.absBoundingRect(qrect=True)
        state = (item.blk.bubble_shape, True, rect.getRect())
        with self.assertRaises(ValueError):
            SetBubbleShapeCommand([item], [state, state], [state])

    # ── anchor insertion / deletion / conversion ────────────────────
    def test_insert_anchor_adds_one_node_and_one_command(self):
        scene, control = self._make_control(item := self._make_item())

        control.insert_anchor(QPointF(170, 100))  # middle of the top edge
        control.refresh()

        self.assertEqual(len(item.blk.bubble_shape.nodes), 5)
        self.assertEqual(len(control.points), 15)
        self.assertEqual(len(scene.commands), 1)
        self.assertEqual(scene.edit_starts, 1)
        self.assertTrue(bubble_path(item.blk.bubble_shape.nodes)
                        .toFillPolygon().isClosed())
        self.assertEqual(control.selected_indices, {1})

    def test_delete_selected_commits_one_command(self):
        scene, control = self._make_control(self._make_item())

        control.selected_indices = {0}
        control.delete_selected()

        self.assertEqual(len(control._bound_item.blk.bubble_shape.nodes), 3)
        self.assertEqual(len(scene.commands), 1)

    def test_delete_selected_refuses_below_three_nodes(self):
        scene, control = self._make_control(self._make_item(nodes=TRIANGLE_NODES))

        control.selected_indices = {0}
        control.delete_selected()

        self.assertEqual(len(control._bound_item.blk.bubble_shape.nodes), 3)
        self.assertEqual(scene.commands, [])

    def test_delete_selected_refuses_removing_too_many_at_once(self):
        scene, control = self._make_control(self._make_item())

        control.selected_indices = {0, 1}
        control.delete_selected()

        self.assertEqual(len(control._bound_item.blk.bubble_shape.nodes), 4)
        self.assertEqual(scene.commands, [])

    def test_convert_selected_toggles_smooth_and_corner(self):
        scene, control = self._make_control(self._make_item())
        node0 = control._bound_item.blk.bubble_shape.nodes[0]
        self.assertFalse(control.is_smooth(0))

        control.selected_indices = {0}
        control.convert_selected(True)

        self.assertTrue(control.is_smooth(0))
        node0 = control._bound_item.blk.bubble_shape.nodes[0]
        self.assertNotEqual(node0[2:4], node0[:2])
        self.assertEqual(len(scene.commands), 1)

        control.selected_indices = {0}
        control.convert_selected(False)

        self.assertFalse(control.is_smooth(0))
        node0 = control._bound_item.blk.bubble_shape.nodes[0]
        self.assertEqual(node0[2:4], node0[:2])
        self.assertEqual(len(scene.commands), 2)

    # ── drag gesture ────────────────────────────────────────────────
    def test_drag_commits_exactly_one_command(self):
        scene, control = self._make_control(item := self._make_item())
        anchor = self._anchor_scene(item, 0)

        control.begin_drag(0, 0, anchor, Qt.KeyboardModifier.NoModifier)
        self.assertTrue(control.dragging)
        control.move_drag(anchor + QPointF(12, 6), Qt.KeyboardModifier.NoModifier)
        control.finish_drag()

        self.assertFalse(control.dragging)
        self.assertEqual(len(scene.commands), 1)
        self.assertFalse(item.blk.bubble_shape.nodes == RECT_NODES)

    def test_cancel_drag_restores_and_commits_nothing(self):
        scene, control = self._make_control(item := self._make_item())
        before = item.blk.bubble_shape
        anchor = self._anchor_scene(item, 0)

        control.begin_drag(0, 0, anchor, Qt.KeyboardModifier.NoModifier)
        control.move_drag(anchor + QPointF(15, 9), Qt.KeyboardModifier.NoModifier)
        control.cancel_drag()

        self.assertFalse(control.dragging)
        self.assertEqual(item.blk.bubble_shape, before)
        self.assertEqual(item.layout.flow_profile.shape, before)
        self.assertEqual(scene.commands, [])

    def _anchor_scene(self, item, index):
        shape = item.blk.bubble_shape
        frame = item.logical_unpadded_rect()
        node = shape.nodes[index]
        source = QPointF(frame.left() + node[0] * frame.width(),
                         frame.top() + node[1] * frame.height())
        return item.geometry_controller.map_source_to_scene(source)

    # ── shortcuts ───────────────────────────────────────────────────
    def test_shortcut_delete_and_escape(self):
        scene, control = self._make_control(item := self._make_item())
        control.setFocus()

        self.assertTrue(control.hasFocus())
        self.assertTrue(control.handle_shortcut(
            Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier))
        self.assertEqual(control.selected_indices,
                         set(range(len(item.blk.bubble_shape.nodes))))

        self.assertTrue(control.handle_shortcut(
            Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(control.selected_indices, set())
        self.assertFalse(control.hasFocus())

        control.setFocus()
        control.selected_indices = {0}
        self.assertTrue(control.handle_shortcut(
            Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(len(item.blk.bubble_shape.nodes), 3)
        self.assertEqual(len(scene.commands), 1)

    def test_shortcut_arrow_moves_selected_anchor(self):
        scene, control = self._make_control(item := self._make_item())
        control.setFocus()
        control.selected_indices = {1}
        before = item.blk.bubble_shape.frame[2]

        self.assertTrue(control.handle_shortcut(
            Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))

        # Moving a corner grows the derived frame; normalization keeps the
        # node itself pinned at the new bounds edge.
        self.assertGreater(item.blk.bubble_shape.frame[2], before)
        self.assertEqual(len(scene.commands), 1)

    def test_shortcut_ignored_without_focus(self):
        scene, control = self._make_control(self._make_item())
        control.clearFocus()

        self.assertFalse(control.handle_shortcut(
            Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(scene.commands, [])


if __name__ == "__main__":
    unittest.main()
