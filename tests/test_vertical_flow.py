"""Offscreen regression tests for vertical contour (bubble) flow.

The engine vertical layout consumes ``SceneTextLayout.flow_layout_passes``:
each pass hands the block layout a set of contour-band slots, and the block
layout must place columns inside those slots, report overflow, and leave the
ordinary rectangular path untouched.

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe -m pytest tests/test_vertical_flow.py -q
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

from qtpy.QtCore import QPointF  # noqa: E402
from qtpy.QtGui import QTextDocument  # noqa: E402
from qtpy.QtWidgets import QApplication  # noqa: E402

from utils.bubble_shape import BubbleShape  # noqa: E402
from utils.fontformat import FontFormat, VerticalAlignment  # noqa: E402
from ui.text_engine.vertical_layout import (  # noqa: E402
    VerticalTextDocumentLayout,
)


def _make_layout(text, width, height, shape=None, vertical_alignment=None):
    doc = QTextDocument()
    doc.setPlainText(text)
    if vertical_alignment is None:
        fontformat = FontFormat(vertical=True)
    else:
        fontformat = FontFormat(
            vertical=True, vertical_alignment=vertical_alignment
        )
    layout = VerticalTextDocumentLayout(doc, fontformat)
    doc.setDocumentLayout(layout)
    layout.relayout_on_changed = False
    layout.setMaxSize(width, height, relayout=False)
    if shape is not None:
        layout.set_flow_shape(shape)
    layout.reLayoutEverything()
    return doc, layout


def _rectangle(width, height):
    return BubbleShape.rectangle((0.0, 0.0, float(width), float(height)))


def _line_columns(doc, layout):
    """Group vertical lines by settled column x (absolute layout space)."""
    columns = {}
    block = doc.firstBlock()
    while block.isValid():
        text_layout = block.layout()
        for line_number in range(text_layout.lineCount()):
            line = text_layout.lineAt(line_number)
            if line.textLength() <= 0:
                continue
            key = round(line.x(), 6)
            columns.setdefault(key, []).append((block, line_number))
        block = block.next()
    return columns


def _slot_for_column(layout, x):
    margin = layout.effectPadding()
    for slot in layout.flow_slots:
        if abs((margin + slot.left()) - x) < 0.01:
            return slot
    return None


class TestVerticalFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_short_text_stays_inside_contour_slots(self):
        text = "测试竖排短句一二三四五六七八九十"
        doc, layout = _make_layout(text, 200, 200, _rectangle(200, 200))

        self.assertIsNotNone(layout.flow_profile)
        self.assertGreaterEqual(len(layout.flow_slots), 1)
        # Every planned slot was consumed and nothing spilled past the plan.
        self.assertEqual(layout.flow_line, len(layout.flow_slots))
        self.assertFalse(layout.flow_overflow)
        self.assertGreater(layout.flow_line, 1)
        self.assertLess(layout.flow_line, len(text))

        margin = layout.effectPadding()
        block = doc.firstBlock()
        columns = _line_columns(doc, layout)
        self.assertEqual(len(columns), layout.flow_line)

        for x, members in columns.items():
            slot = _slot_for_column(layout, x)
            self.assertIsNotNone(
                slot, "column x does not sit on a contour slot"
            )
            bottoms = []
            for member_block, line_number in members:
                cells = layout._vertical_line_cells(
                    member_block, line_number
                )
                self.assertTrue(cells)
                bottoms.append(max(cell[3] for cell in cells))
            # Cell coordinates include the effect padding.
            self.assertLessEqual(
                max(bottoms) - margin,
                slot.bottom() + 0.1,
                "column text overran its flow slot",
            )

        # The frame is the bubble; contour layout must not grow it.
        self.assertEqual(layout.max_width, 200)
        self.assertEqual(layout.max_height, 200)

    def test_narrow_tall_text_reports_overflow(self):
        text = "测试" * 50
        doc, layout = _make_layout(text, 60, 400, _rectangle(60, 400))

        self.assertIsNotNone(layout.flow_profile)
        self.assertTrue(layout.flow_overflow)
        # Overset columns extend past the planned slots.
        self.assertGreater(layout.flow_line, len(layout.flow_slots))

        tbr_width = layout.block_charfmt_lst[0][0].tbr.width()
        for slot in layout.flow_slots:
            # Slot width is one ink band (extent = tight width + 0.5).
            self.assertGreaterEqual(slot.width(), tbr_width)
            self.assertLessEqual(slot.width() - tbr_width, 0.6)
            self.assertGreater(slot.width(), 0.0)
        for record in layout.per_char_records[0].values():
            self.assertLessEqual(
                record["line_width"],
                layout.flow_slots[-1].width() + 0.1,
            )

        # flow_rect keeps the planned band width for overset columns too.
        overset = layout.flow_rect(layout.flow_line)
        self.assertEqual(overset.width(), layout.flow_slots[-1].width())

        self.assertEqual(layout.max_width, 60)
        self.assertEqual(layout.max_height, 400)

    def test_rectangular_vertical_layout_unchanged_without_flow(self):
        # Recorded before the flow port: 200x200 box, six 12px glyphs, one
        # column at x=4 with line pitch equal to the tight glyph height.
        text = "测试竖排文本"
        doc, layout = _make_layout(
            text, 200, 200,
            vertical_alignment=VerticalAlignment.Top,
        )

        self.assertIsNone(layout.flow_profile)
        self.assertEqual(layout.flow_slots, [])
        self.assertFalse(layout.flow_overflow)

        self.assertEqual(layout.max_width, 200)
        self.assertEqual(layout.max_height, 200)
        self.assertAlmostEqual(layout.layout_left, 4.0, places=6)
        self.assertAlmostEqual(layout.x_offset_lst[0], 16.0, places=6)
        self.assertAlmostEqual(layout.x_offset_lst[1], 4.0, places=6)

        block = doc.firstBlock()
        text_layout = block.layout()
        self.assertEqual(text_layout.lineCount(), len(text))
        first = text_layout.lineAt(0)
        # Single left-aligned column starting at the effect padding.
        self.assertAlmostEqual(first.x(), 4.0, places=6)
        self.assertAlmostEqual(first.y(), 4.0, places=6)

        pitch = layout.block_charfmt_lst[0][0].tbr.height() * (
            layout.block_charfmt_lst[0][0].letter_spacing
        )
        for line_number in range(1, text_layout.lineCount()):
            previous = text_layout.lineAt(line_number - 1)
            current = text_layout.lineAt(line_number)
            self.assertAlmostEqual(current.x(), first.x(), places=6)
            self.assertAlmostEqual(
                current.y() - previous.y(), pitch, delta=0.01
            )

        tbr_width = layout.block_charfmt_lst[0][0].tbr.width()
        for record in layout.per_char_records[0].values():
            self.assertAlmostEqual(
                record["line_width"], tbr_width, places=6
            )

    def test_clearing_flow_shape_restores_rectangular_layout(self):
        doc, layout = _make_layout("测试文本", 200, 200, _rectangle(200, 200))
        self.assertIsNotNone(layout.flow_profile)

        layout.set_flow_shape(None)
        layout.reLayout()

        self.assertIsNone(layout.flow_profile)
        self.assertEqual(layout.flow_slots, [])
        self.assertAlmostEqual(layout.layout_left, 4.0, places=6)


    def test_non_flow_vertical_alignment_moves_column_ink(self):
        from qtpy.QtCore import QRectF
        from ui.text_engine.rendering.glyph import glyph_geometry

        for alignment in (VerticalAlignment.Top, VerticalAlignment.Center, VerticalAlignment.Bottom):
            with self.subTest(alignment=alignment):
                doc, layout = _make_layout(
                    "天地玄黄宇宙", 200, 300,
                    vertical_alignment=alignment,
                )
                ink = QRectF()
                block = doc.firstBlock()
                text_layout = block.layout()
                for number in range(text_layout.lineCount()):
                    placement = layout.vertical_line_placement(block, number)
                    self.assertIsNotNone(placement)
                    line, offset, orientation = placement
                    bounds = glyph_geometry(
                        line, line.textStart(), line.textLength(),
                        offset, orientation, 0.,
                    ).bounds
                    if not bounds.isEmpty():
                        ink = bounds if ink.isEmpty() else ink.united(bounds)
                self.assertFalse(ink.isEmpty())
                padding = layout.effectPadding()
                if alignment == VerticalAlignment.Top:
                    self.assertAlmostEqual(ink.top(), padding, delta=3.0)
                elif alignment == VerticalAlignment.Bottom:
                    self.assertAlmostEqual(
                        ink.bottom(), padding + layout.available_height, delta=1.0
                    )
                else:
                    self.assertAlmostEqual(
                        ink.center().y(),
                        padding + layout.available_height / 2,
                        delta=1.0,
                    )


if __name__ == "__main__":
    unittest.main()
