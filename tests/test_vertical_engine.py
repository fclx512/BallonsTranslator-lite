"""Offscreen regression tests for the engine vertical layout (port node 2b).

The engine ``ui/text_engine/vertical_layout.py`` gained two fork-compatible
typography members (``punctuation_position``, ``halfwidth_jp_corner_brackets``)
that the settings panel drives through hasattr-guarded calls.  This test pins:

- constructor defaults read from ``pcfg``,
- ``setPunctuationPosition`` re-layout behaviour,
- explicit tate-chu-yoko annotation injection into ``text_combine_ranges``,
- ``centers_vertical_glyph`` honouring Simplified/Traditional.

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe tests/test_vertical_engine.py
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

from utils.config import pcfg  # noqa: E402
from utils.fontformat import FontFormat, PunctuationPosition  # noqa: E402
from ui.text_engine.vertical_layout import (  # noqa: E402
    PUNSET_ALIGNCENTER,
    PUNSET_CORNER_BRACKET,
    VerticalTextDocumentLayout,
)


def _make_layout(text, **layout_kwargs):
    from qtpy.QtGui import QTextDocument

    doc = QTextDocument()
    doc.setPlainText(text)
    fontformat = FontFormat(vertical=True)
    layout = VerticalTextDocumentLayout(doc, fontformat, **layout_kwargs)
    doc.setDocumentLayout(layout)
    layout.relayout_on_changed = False
    layout.setMaxSize(200, 200, relayout=False)
    layout.reLayoutEverything()
    return doc, layout


class TestVerticalEngineLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_constructor_reads_pcfg_defaults(self):
        _doc, layout = _make_layout("测试")
        self.assertEqual(
            layout.punctuation_position, int(pcfg.punctuation_position)
        )
        self.assertEqual(
            layout.halfwidth_jp_corner_brackets,
            bool(pcfg.halfwidth_jp_corner_brackets),
        )

    def test_set_punctuation_position_relayouts(self):
        _doc, layout = _make_layout("测试")
        generation = layout.layout_generation
        layout.setPunctuationPosition(
            PunctuationPosition.Traditional
        )
        self.assertGreater(layout.layout_generation, generation)
        # Same value is a no-op.
        generation = layout.layout_generation
        layout.setPunctuationPosition(PunctuationPosition.Traditional)
        self.assertEqual(layout.layout_generation, generation)

    def test_centers_vertical_glyph_stop_marks(self):
        _doc, layout = _make_layout("。")
        # Stop marks follow punctuation_position again (fork edge-alignment
        # restored): Simplified upper-right (not centered), Traditional
        # centered. standard_vertical_roman_alignment no longer hijacks them.
        layout.punctuation_position = PunctuationPosition.Simplified
        self.assertFalse(layout.centers_vertical_glyph("。"))
        layout.fontformat.standard_vertical_roman_alignment = False
        self.assertFalse(layout.centers_vertical_glyph("。"))
        layout.fontformat.standard_vertical_roman_alignment = True
        layout.punctuation_position = PunctuationPosition.Traditional
        self.assertTrue(layout.centers_vertical_glyph("。"))
        # Alignment-center marks always center regardless of position.
        self.assertTrue(layout.centers_vertical_glyph("·"))

    def test_explicit_tate_chu_yoko_injection(self):
        # The engine drives tate-chu-yoko from explicit TEXT_COMBINE_UPRIGHT
        # annotation ranges (the fork's threshold detector was removed).
        from qtpy.QtCore import Qt
        from qtpy.QtGui import QTextCursor, QTextDocument

        from ui.text_engine.annotations import AnnotationProperty

        doc = QTextDocument()
        doc.setPlainText("AB 测试")
        cursor = QTextCursor(doc)
        cursor.setPosition(0)
        cursor.setPosition(2, QTextCursor.MoveMode.KeepAnchor)
        fmt = cursor.charFormat()
        fmt.setProperty(
            int(AnnotationProperty.TEXT_COMBINE_UPRIGHT), "all"
        )
        fmt.setProperty(
            int(AnnotationProperty.TEXT_COMBINE_ID), "test-id"
        )
        cursor.mergeCharFormat(fmt)
        fontformat = FontFormat(vertical=True)
        layout = VerticalTextDocumentLayout(doc, fontformat)
        doc.setDocumentLayout(layout)
        layout.relayout_on_changed = False
        layout.setMaxSize(200, 200, relayout=False)
        layout.reLayoutEverything()
        ranges = layout.text_combine_ranges[0]
        lengths = {
            start: length for start, length, _group_id in ranges
        }
        self.assertEqual(lengths.get(0), 2)

    def test_no_annotation_no_tate_chu_yoko(self):
        # Without an explicit annotation the engine no longer auto-detects
        # [A-Za-z0-9] runs (fork threshold detector removed).
        _doc, layout = _make_layout("ABC 中文 abc")
        layout.reLayout()
        self.assertEqual(layout.text_combine_ranges[0], ())

    def test_corner_bracket_member_default(self):
        _doc, layout = _make_layout("「」")
        self.assertIsInstance(
            layout.halfwidth_jp_corner_brackets, bool
        )

    def test_punset_corner_bracket_constants(self):
        self.assertTrue("「" in PUNSET_CORNER_BRACKET)
        self.assertTrue("』" in PUNSET_CORNER_BRACKET)
        self.assertTrue("·" in PUNSET_ALIGNCENTER)

    def test_full_feature_vertical_render(self):
        """Render a vertical document with TCY + punctuation + corner
        brackets in every position mode without raising."""
        from qtpy.QtCore import QRectF
        from qtpy.QtGui import (
            QAbstractTextDocumentLayout,
            QImage,
            QPainter,
            QTextDocument,
        )

        doc = QTextDocument()
        doc.setPlainText("「AB」テスト。！abc")
        fontformat = FontFormat(vertical=True)
        layout = VerticalTextDocumentLayout(doc, fontformat)
        doc.setDocumentLayout(layout)
        layout.relayout_on_changed = False
        layout.setMaxSize(160, 160, relayout=False)
        layout.halfwidth_jp_corner_brackets = True
        layout.reLayoutEverything()
        for position in (
            PunctuationPosition.Simplified,
            PunctuationPosition.Traditional,
        ):
            layout.punctuation_position = position
            image = QImage(160, 160, QImage.Format.Format_ARGB32)
            image.fill(0xFFFFFFFF)
            painter = QPainter(image)
            context = QAbstractTextDocumentLayout.PaintContext()
            context.clip = QRectF(0, 0, 160, 160)
            layout.draw(painter, context)
            painter.end()
            self.assertFalse(image.isNull())


class TestVerticalEditSelectionRender(unittest.TestCase):
    """双击编辑 + 选区时竖排绘制路径不得崩溃。

    钉住 v1.5.12 移植缺口：``draw_slanted_line`` 的
    ``background_overlays``/``horizontal_shifts`` 参数曾缺失，竖排选区
    背景经 ``_vertical_selection_backgrounds`` 传入时抛 TypeError。
    """

    @classmethod
    def setUpClass(cls):
        from qtpy.QtGui import QImage, QPainter, QTextCursor
        from qtpy.QtWidgets import QGraphicsScene

        from ui.textitem import TextBlkItem

        cls.TextBlkItem = TextBlkItem
        cls.QImage = QImage
        cls.QPainter = QPainter
        cls.QTextCursor = QTextCursor
        cls.QGraphicsScene = QGraphicsScene
        cls.app = QApplication.instance() or QApplication([])

    def _render_editing_item(self, vertical: bool) -> None:
        from utils.textblock import TextBlock

        xyxy = [100, 100, 260, 420] if vertical else [100, 100, 500, 220]
        blk = TextBlock(xyxy=list(xyxy), translation="縦書きテスト文字列")
        blk._bounding_rect = list(xyxy)
        blk.vertical = vertical
        blk.fontformat.vertical = vertical
        scene = self.QGraphicsScene()
        item = self.TextBlkItem(blk=blk, idx=0)
        scene.addItem(item)
        item.startEdit()
        cursor = item.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(4, self.QTextCursor.MoveMode.KeepAnchor)
        item.setTextCursor(cursor)
        image = self.QImage(600, 700, self.QImage.Format.Format_ARGB32)
        image.fill(0xFFFFFFFF)
        painter = self.QPainter(image)
        try:
            scene.render(painter)
        finally:
            painter.end()
        self.assertFalse(image.isNull())

    def test_vertical_selection_render(self):
        self._render_editing_item(vertical=True)

    def test_horizontal_selection_render(self):
        self._render_editing_item(vertical=False)


class VerticalDrawOffsetPreeditGuardTest(unittest.TestCase):
    """输入法预编辑期间字符度量可能只有方向信息、没有列宽。

    钉住上游 v1.5.23 的修复：``updateDrawOffsets`` 曾直接下标取
    ``char_records[char_idx]['line_width']``，预编辑态缺键即 KeyError。
    """

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_missing_line_width_falls_back_to_format_width(self):
        from utils.textblock import TextBlock
        from ui.textitem import TextBlkItem

        xyxy = [100, 100, 260, 420]
        blk = TextBlock(xyxy=list(xyxy), translation="縦書きテスト")
        blk._bounding_rect = list(xyxy)
        blk.vertical = True
        blk.fontformat.vertical = True
        item = TextBlkItem(blk=blk, idx=0)
        layout = item.layout
        layout.updateDrawOffsets()
        records = layout.per_char_records[0]
        records[0] = {"orientation_char": "縦"}  # 预编辑态：缺 line_width
        layout.updateDrawOffsets()


class StrokeCloneOffsetGuardTest(unittest.TestCase):
    """描边克隆共享 _draw_offset 的形状失配守卫（快速切图闪退回归）。

    渲染描边时 effects/renderer 用克隆文档共享原布局的 ``_draw_offset``；
    两文档结构漂移（toHtml 往返丢 letter-spacing、bitmap 字体首次 outline
    绘制改变 advance）曾让克隆用原布局的旧行结构索引自身新结构，
    在 ``vertical_line_placement`` 处 IndexError 闪退。
    """

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _clone_layout(self, doc, layout, shared_offsets):
        from qtpy.QtGui import QTextDocument

        clone = QTextDocument()
        clone.setUndoRedoEnabled(False)
        clone.setDocumentMargin(layout.effectPadding())
        clone.setDefaultFont(doc.defaultFont())
        clone.setHtml(doc.toHtml())
        clone.setDefaultTextOption(doc.defaultTextOption())
        clone_layout = VerticalTextDocumentLayout(
            clone, FontFormat(vertical=True)
        )
        clone_layout._is_painting_stroke = True
        clone_layout._draw_offset = shared_offsets
        clone_layout.setMaxSize(layout.max_width, layout.max_height, False)
        return clone, clone_layout

    @staticmethod
    def _offset_shape(layout):
        return [len(entries) for entries in layout._draw_offset]

    @staticmethod
    def _doc_line_shape(doc):
        block = doc.firstBlock()
        shape = []
        while block.isValid():
            shape.append(block.layout().lineCount())
            block = block.next()
        return shape

    def test_shared_offsets_shape_mismatch_rebuilds_detached(self):
        doc, layout = _make_layout("描边克隆漂移回归测试文本")
        shared = [[0.0, 0.0]]  # 模拟漂移后的旧形状：行数与克隆文档不符
        clone, clone_layout = self._clone_layout(doc, layout, shared)
        clone.setDocumentLayout(clone_layout)  # 修复前：IndexError 闪退
        clone_layout.relayout_on_changed = False
        self.assertEqual(
            self._offset_shape(clone_layout), self._doc_line_shape(clone)
        )
        # 失配时须脱离共享列表重建，且不污染原布局仍持有的对象
        self.assertIsNot(clone_layout._draw_offset, shared)
        self.assertEqual(len(shared), 1)

    def test_matching_shared_offsets_stay_shared(self):
        doc, layout = _make_layout("描边克隆共享保持测试文本")
        clone, clone_layout = self._clone_layout(
            doc, layout, layout._draw_offset
        )
        clone.setDocumentLayout(clone_layout)
        clone_layout.relayout_on_changed = False
        # 形状一致时保持共享（描边与正文按同一偏移绘制的前提）
        self.assertIs(clone_layout._draw_offset, layout._draw_offset)


if __name__ == "__main__":
    unittest.main(verbosity=2)
