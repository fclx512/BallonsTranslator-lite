"""横排流式布局离屏用例：气泡轮廓按扫描线宽度折行。

覆盖 ``ui/text_engine/horizontal_layout.py`` 接入 ``SceneTextLayout`` 的
flow API 后必须成立的几条契约：

- 矩形气泡轮廓：短句在每条 slot 宽度内折行，行宽不超过对应 slot + 0.1；
- 椭圆/窄气泡：slot 逐行变窄，放不下的长文本置 ``flow_overflow``；
- 无 flow 的普通块行为不变：行宽仍由 ``available_width`` 决定，
  ``AlignCenter`` 的纵向居中仍然生效。

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe -m pytest tests/test_horizontal_flow.py -q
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

from qtpy.QtCore import Qt  # noqa: E402
from qtpy.QtGui import QTextDocument  # noqa: E402
from qtpy.QtWidgets import QApplication  # noqa: E402

from ui.text_engine.horizontal_layout import (  # noqa: E402
    HorizontalTextDocumentLayout,
)
from utils.bubble_shape import BubbleShape  # noqa: E402
from utils.fontformat import FontFormat  # noqa: E402


def _ellipse_shape(radius_ratio=0.5):
    """Four cubic arcs inscribed in the normalized frame."""
    k = radius_ratio * 0.5523
    center = 0.5
    nodes = (
        (1.0, center, 1.0, center + k, 1.0, center - k),
        (center, 0.0, center + k, 0.0, center - k, 0.0),
        (0.0, center, 0.0, center - k, 0.0, center + k),
        (center, 1.0, center - k, 1.0, center + k, 1.0),
    )
    return BubbleShape((0.0, 0.0, 200.0, 200.0), nodes)


def _make_layout(text, width, height, shape=None, alignment=None):
    doc = QTextDocument()
    doc.setPlainText(text)
    if alignment is not None:
        option = doc.defaultTextOption()
        option.setAlignment(alignment)
        doc.setDefaultTextOption(option)
    layout = HorizontalTextDocumentLayout(doc, FontFormat(vertical=False))
    doc.setDocumentLayout(layout)
    layout.relayout_on_changed = False
    layout.setMaxSize(width, height, relayout=False)
    if shape is not None:
        layout.set_flow_shape(shape)
    layout.reLayoutEverything()
    return doc, layout


def _lines(doc):
    ordered = []
    block = doc.firstBlock()
    while block.isValid():
        text_layout = block.layout()
        for index in range(text_layout.lineCount()):
            ordered.append(text_layout.lineAt(index))
        block = block.next()
    return ordered


class TestHorizontalFlowLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_rectangle_flow_wraps_inside_each_slot(self):
        doc, layout = _make_layout(
            "这是一段用来测试气泡内横排折行的示例文本内容",
            200,
            320,
            shape=BubbleShape.rectangle((0.0, 0.0, 200.0, 320.0)),
        )
        lines = _lines(doc)
        self.assertIsNotNone(layout.flow_profile)
        self.assertGreater(layout.flow_line, 1)
        self.assertFalse(layout.flow_overflow)
        self.assertGreaterEqual(len(layout.flow_slots), layout.flow_line)
        for index, line in enumerate(lines):
            slot = layout.flow_slots[index]
            self.assertLessEqual(
                line.naturalTextWidth(),
                slot.width() + 0.1,
                f"line {index} wider than its slot",
            )

    def test_narrow_ellipse_narrows_per_line_and_overflows(self):
        doc, layout = _make_layout(
            "很长的气泡内测试文本" * 12,
            120,
            120,
            shape=_ellipse_shape(),
        )
        widths = [slot.width() for slot in layout.flow_slots]
        self.assertGreater(len(widths), 1)
        # Scanline bands of an ellipse: the top/bottom rows are narrower than
        # the middle ones, so a flow plan must never assume one fixed width.
        self.assertGreater(max(widths), min(widths) + 2.0)
        self.assertTrue(layout.flow_overflow)
        self.assertEqual(layout.flow_line, len(_lines(doc)))

    def test_plain_block_width_and_centering_unchanged(self):
        text = "普通横排版块没有气泡轮廓时仍然按可用宽度折行"
        left_doc, left_layout = _make_layout(text, 160, 160)
        self.assertIsNone(left_layout.flow_profile)
        for line in _lines(left_doc):
            self.assertLessEqual(
                line.naturalTextWidth(),
                left_layout.available_width + 0.1,
            )
        widest = max(line.naturalTextWidth() for line in _lines(left_doc))
        self.assertGreater(widest, left_layout.available_width * 0.7)

        center_doc, center_layout = _make_layout(
            text, 160, 160, alignment=Qt.AlignmentFlag.AlignCenter
        )
        self.assertIsNone(center_layout.flow_profile)
        left_first_y = _lines(left_doc)[0].y()
        center_first_y = _lines(center_doc)[0].y()
        # AlignCenter still shifts the block down into the available height.
        self.assertGreater(center_first_y, left_first_y)


if __name__ == "__main__":
    unittest.main()
