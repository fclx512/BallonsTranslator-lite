"""气泡流式布局的基类 API 契约（``ui/text_engine/layout.py::SceneTextLayout``）。

这一层只钉横向/竖向布局会依赖的「会动」行为：形状挂载与缓存、无形状时
pass 只跑一次、矩形气泡产出可用的 band 矩形与越界溢出标记。
``bubble_layout.py`` 由另一轮并行引入，未落地时用例跳过。

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe -m pytest tests/test_layout_flow.py -q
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

from qtpy.QtCore import QRectF  # noqa: E402
from qtpy.QtGui import QTextDocument  # noqa: E402
from qtpy.QtWidgets import QApplication  # noqa: E402

from utils.bubble_shape import BubbleShape  # noqa: E402
from utils.fontformat import FontFormat  # noqa: E402
from ui.text_engine.layout import SceneTextLayout  # noqa: E402

BUBBLE_LAYOUT = osp.join(APP_ROOT, 'ui', 'text_engine', 'bubble_layout.py')
HAS_BUBBLE_LAYOUT = osp.exists(BUBBLE_LAYOUT)
NEEDS_BUBBLE_LAYOUT = unittest.skipUnless(
    HAS_BUBBLE_LAYOUT,
    'ui/text_engine/bubble_layout.py not present yet',
)

TEXT = '测试文字测试文字测试文字'


class _FlowTestLayout(SceneTextLayout):
    """Bare concrete layout: enough for the flow API, no painting or shaping."""

    def __init__(self, doc, fontformat):
        super().__init__(doc, fontformat)
        self.need_ideal_height = True
        self._ruby_metrics = []

    def reLayout(self):
        pass

    @staticmethod
    def _cursor_x(line, position):
        value = line.cursorToX(position)
        if isinstance(value, (tuple, list)):
            value = value[0]
        return float(value)


def _make_layout(width=240, height=240):
    doc = QTextDocument()
    doc.setPlainText(TEXT)
    layout = _FlowTestLayout(doc, FontFormat(font_size=24))
    layout.relayout_on_changed = False
    doc.setDocumentLayout(layout)
    layout.setMaxSize(width, height, relayout=False)
    layout.reLayoutEverything()
    return doc, layout


class FlowShapeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_clear_shape_drops_profile_and_slots(self):
        _doc, layout = _make_layout()
        layout.flow_slots = [QRectF(0, 0, 10, 10)]
        layout.flow_overflow = True
        layout.set_flow_shape(None)
        self.assertIsNone(layout.flow_profile)
        self.assertEqual(layout.flow_slots, [])
        self.assertFalse(layout.flow_overflow)

    @NEEDS_BUBBLE_LAYOUT
    def test_same_shape_reuses_profile(self):
        _doc, layout = _make_layout()
        shape = BubbleShape.rectangle((0, 0, 200, 200))
        layout.set_flow_shape(shape)
        profile = layout.flow_profile
        self.assertIsNotNone(profile)
        self.assertIs(profile.shape, shape)

        # An equal-valued shape must not rebuild the raster profile.
        layout.set_flow_shape(BubbleShape(tuple(shape.frame), shape.nodes))
        self.assertIs(layout.flow_profile, profile)

        layout.set_flow_shape(BubbleShape.rectangle((0, 0, 180, 200)))
        self.assertIsNot(layout.flow_profile, profile)

    def test_passes_without_profile_yield_once_and_keep_state(self):
        _doc, layout = _make_layout()
        passes = list(layout.flow_layout_passes())
        self.assertEqual(len(passes), 1)
        self.assertIsNone(passes[0])
        self.assertIsNone(layout.flow_profile)
        self.assertEqual(layout.flow_slots, [])
        self.assertFalse(layout.flow_overflow)
        self.assertFalse(layout.flow_vertical)

    @NEEDS_BUBBLE_LAYOUT
    def test_rect_shape_bands_and_overflow(self):
        _doc, layout = _make_layout()
        frame = QRectF(0, 0, 240, 240)
        layout.set_flow_shape(BubbleShape.rectangle((0, 0, 240, 240)))

        passes = 0
        for _ in layout.flow_layout_passes():
            passes += 1
        self.assertGreater(passes, 0)
        self.assertTrue(layout.flow_slots)

        first = layout.flow_rect(0)
        self.assertTrue(frame.adjusted(-1, -1, 1, 1).contains(first))
        self.assertGreaterEqual(first.width(), 1)
        self.assertGreaterEqual(first.height(), 1)

        layout.flow_overflow = False
        beyond = layout.flow_rect(len(layout.flow_slots) + 5)
        self.assertTrue(layout.flow_overflow)
        self.assertFalse(beyond.isEmpty())
        self.assertGreaterEqual(beyond.width(), 1)
        self.assertGreaterEqual(beyond.height(), 1)


if __name__ == '__main__':
    unittest.main()
