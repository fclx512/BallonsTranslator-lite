"""气泡锚点接到形状控件宿主上的契约。

只钉会被后续改动碰到的接线：

- 带气泡排版的块绑上去 → 锚点显示、8 个矩形手柄让位、锚点数 = ``nodes * 3``；
- 解绑 → 锚点收起；无气泡排版的块仍走原来的矩形手柄分支；
- 外框画的是气泡轮廓（每节点一条三次曲线），不是外接矩形；
- 选中锚点后方向键归锚点所有（落一条撤销命令），不落成「移动文本框」。

同一套契约跑两份 ``TextBlkShapeControl``：``ui/text_engine/shape_control.py``
与画布实际使用的 ``ui/texteditshapecontrol.py``——宿主的接线必须一致，否则
迁移其中一份时气泡会静默失效。

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe -m pytest tests/test_shape_control_bubble.py -q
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

from qtpy.QtCore import QPointF, QRectF, Qt, Signal  # noqa: E402
from qtpy.QtGui import QPainterPath  # noqa: E402
from qtpy.QtWidgets import (  # noqa: E402
    QApplication,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
)

from utils.bubble_shape import BubbleShape  # noqa: E402
from utils.textblock import TextBlock  # noqa: E402

TRIANGLE_NODES = (
    (0.5, 0.0, 0.5, 0.0, 0.5, 0.0),
    (1.0, 1.0, 1.0, 1.0, 1.0, 1.0),
    (0.0, 1.0, 0.0, 1.0, 0.0, 1.0),
)
FRAME = (100, 100, 140, 120)


class _SceneStub(QGraphicsScene):
    """画布侧唯一被 bubble_control 用到的两个入口。"""

    bubble_edit_started = Signal()

    def __init__(self):
        super().__init__()
        self.commands = []

    def push_text_command(self, command, update_pushed_step=True):
        self.commands.append(command)
        # QUndoStack.push 会执行一次命令，桩也照做。
        command.redo()


class _HostContractMixin:
    """两份形状控件共用的断言；子类只指定模块名。"""

    CONTROL_MODULE = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        from ui.textitem import TextBlkItem

        cls.TextBlkItem = TextBlkItem

    def setUp(self):
        from utils.fontformat import FontFormat

        self.FontFormat = FontFormat
        self.scene = _SceneStub()
        self.view = QGraphicsView(self.scene)
        self.view.resize(800, 600)
        self.view.show()
        QApplication.setActiveWindow(self.view)
        self.base = QGraphicsRectItem(QRectF(0, 0, 400, 400))
        self.scene.addItem(self.base)

    def tearDown(self):
        self.scene.removeItem(self.base)
        self.view.close()

    def _make_item(self, bubble=True, nodes=TRIANGLE_NODES):
        blk = TextBlock(xyxy=list(FRAME), translation="Inside the bubble.")
        blk._bounding_rect = list(FRAME)
        blk.fontformat = self.FontFormat(
            font_family="DejaVu Sans", font_size=18
        )
        if bubble:
            blk.bubble_shape = BubbleShape(FRAME, nodes)
            blk.bubble_layout = True
        item = self.TextBlkItem(blk, 0)
        self.scene.addItem(item)
        return item

    def _make_control(self):
        import importlib

        module = importlib.import_module(self.CONTROL_MODULE)
        control = module.TextBlkShapeControl(self.view)
        control.setParentItem(self.base)
        return control

    # ── 接线 ──────────────────────────────────────────────────────
    def test_bubble_item_shows_anchors_and_hides_rect_handles(self):
        item = self._make_item()
        control = self._make_control()
        control.setBlkItem(item)

        self.assertTrue(control.bubble_control.isVisible())
        self.assertEqual(
            len(control.bubble_control.points), len(TRIANGLE_NODES) * 3
        )
        self.assertFalse(
            any(block.isVisible() for block in control.ctrlblock_group),
            "气泡排版下 8 个矩形手柄必须让位给锚点",
        )

    def test_unbind_hides_anchors(self):
        control = self._make_control()
        control.setBlkItem(self._make_item())
        control.setBlkItem(None)
        self.assertFalse(control.bubble_control.isVisible())

    def test_plain_item_keeps_rectangle_handles(self):
        control = self._make_control()
        control.setBlkItem(self._make_item(bubble=False))

        self.assertFalse(control.bubble_control.isVisible())
        self.assertTrue(all(b.isVisible() for b in control.ctrlblock_group))

    # ── 外框轮廓 ──────────────────────────────────────────────────
    def test_outline_follows_bubble_contour(self):
        item = self._make_item()
        control = self._make_control()
        control.setBlkItem(item)

        outline = control.shape()
        # 矩形分支是 1 moveTo + 4 lineTo = 5 个元素；气泡轮廓是
        # 每节点一条三次曲线（1 + 3 * nodes），3 个节点即 10。
        self.assertEqual(outline.elementCount(), 1 + 3 * len(TRIANGLE_NODES))
        self.assertEqual(control.bubble_control.path(), outline)
        # 与独立算出的气泡轮廓（父坐标、平移到控制项原点）一致。
        scene_outline = item.sceneTransform().map(
            item.geometry_controller.bubble_outline_in_item()
        )
        inverse, invertible = self.base.sceneTransform().inverted()
        self.assertTrue(invertible)
        expected = QPainterPath(inverse.map(scene_outline))
        expected.translate(-expected.boundingRect().topLeft())
        self.assertEqual(outline, expected)

    # ── 快捷键归属 ────────────────────────────────────────────────
    def test_arrow_key_moves_anchor_not_block(self):
        control = self._make_control()
        control.setBlkItem(self._make_item())
        bubble = control.bubble_control

        self.assertFalse(
            bubble.handle_shortcut(
                Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier
            ),
            "没选中锚点时不该吞掉方向键（那是移动文本框）",
        )

        bubble.select_anchor(0, False)
        self.assertTrue(
            bubble.handle_shortcut(
                Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier
            )
        )
        self.assertEqual(len(self.scene.commands), 1)

    def test_bubble_rotation_handle_rotates_and_cancels_preview(self):
        item = self._make_item()
        control = self._make_control()
        control.setBlkItem(item)
        handle = control.bubble_control.rotation_handle
        self.assertTrue(handle.isVisible())
        center = control.visualCenterInScene()
        start = handle.scenePos()
        radial = start - center
        quarter = center + QPointF(-radial.y(), radial.x())

        control.beginRotation(start)
        self.assertTrue(control.rotating)
        control.rotateFromScene(quarter)
        self.assertNotEqual(item.rotation(), item.angle)
        control.cancelDrag()
        self.assertFalse(control.rotating)
        self.assertAlmostEqual(item.rotation(), item.angle, places=3)

        # Finish emits rotated; the manager reads the pre-drag angle through
        # rotationUndoAngle while the signal is synchronous.
        captured = {}

        def on_rotated(angle):
            captured["before"] = control.rotationUndoAngle(item)
            captured["after"] = angle
            item.setAngle(angle)

        item.rotated.connect(on_rotated)
        control.beginRotation(start)
        control.rotateFromScene(quarter)
        control.finishRotation(quarter)
        self.assertFalse(control.rotating)
        self.assertEqual(captured["before"], 0.0)
        self.assertAlmostEqual(captured["after"], 90.0, delta=1.0)
        self.assertAlmostEqual(item.rotation(), captured["after"], places=3)
        self.assertAlmostEqual(item.angle, captured["after"], places=3)


class EngineShapeControlBubbleTest(_HostContractMixin, unittest.TestCase):
    CONTROL_MODULE = "ui.text_engine.shape_control"


class LiveShapeControlBubbleTest(_HostContractMixin, unittest.TestCase):
    CONTROL_MODULE = "ui.texteditshapecontrol"


class CanvasBubbleShortcutRouteTest(unittest.TestCase):
    """Canvas 路由：选中锚点后按方向键，动的是锚点、落一条气泡命令。

    用真 Canvas（``keyPressEvent`` → ``_handle_bubble_shortcut`` →
    ``bubble_control.handle_shortcut`` → 一条 ``SetBubbleShapeCommand``），
    顺带钉住 ``bubble_edit_started``/``push_text_command`` 的接线。
    """

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        from ui.canvas import Canvas
        from ui.textitem import TextBlkItem
        from utils.fontformat import FontFormat

        cls.Canvas = Canvas
        cls.TextBlkItem = TextBlkItem
        cls.FontFormat = FontFormat

    def setUp(self):
        from types import SimpleNamespace

        from ui.image_edit import ImageEditMode

        canvas = self.Canvas()
        canvas.imgtrans_proj = SimpleNamespace(
            img_valid=True, inpainted_valid=False
        )
        canvas.editor_index = 1  # 文本框编辑页
        canvas.image_edit_mode = ImageEditMode.NONE
        canvas.alignment_enabled = False
        canvas.setSceneRect(QRectF(0, 0, 800, 800))
        canvas.gv.setSceneRect(canvas.sceneRect())
        canvas.gv.resize(820, 820)
        canvas.gv.show()
        QApplication.setActiveWindow(canvas.gv)
        self.canvas = canvas

    def _bind_bubble_item(self):
        blk = TextBlock(xyxy=list(FRAME), translation="Inside the bubble.")
        blk._bounding_rect = list(FRAME)
        blk.fontformat = self.FontFormat(
            font_family="DejaVu Sans", font_size=18
        )
        blk.bubble_shape = BubbleShape(FRAME, TRIANGLE_NODES)
        blk.bubble_layout = True
        item = self.TextBlkItem(blk, 0)
        self.canvas.addItem(item)
        item.setParentItem(self.canvas.textLayer)
        control = self.canvas.txtblkShapeControl
        control.setBlkItem(item)
        return item, control

    def test_arrow_key_moves_anchor_not_block(self):
        from qtpy.QtGui import QKeyEvent

        item, control = self._bind_bubble_item()
        self.assertTrue(control.bubble_control.isVisible())
        control.bubble_control.select_anchor(0, False)
        pos_before = QPointF(item.pos())
        node_before = tuple(item.blk.bubble_shape.nodes[0])

        event = QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_Right,
            Qt.KeyboardModifier.NoModifier,
        )
        self.canvas.keyPressEvent(event)

        self.assertTrue(event.isAccepted())
        self.assertEqual(self.canvas.text_undo_stack.count(), 1)
        self.assertNotEqual(
            tuple(item.blk.bubble_shape.nodes[0]),
            node_before,
            "方向键应该挪锚点",
        )
        self.assertEqual(item.pos(), pos_before, "文本框本身不该被移动")

        # 撤销回到原锚点，锚点列表跟着刷回来。
        self.canvas.undo_textedit()
        self.assertEqual(tuple(item.blk.bubble_shape.nodes[0]), node_before)
        self.assertEqual(len(control.bubble_control.points), 9)


if __name__ == "__main__":
    unittest.main()
