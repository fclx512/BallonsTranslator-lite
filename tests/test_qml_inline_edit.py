"""Contracts for layout-driven canvas inline editing."""

from __future__ import annotations

import os
import os.path as osp
import sys
import unittest
from types import SimpleNamespace

import numpy as np

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

HAS_QT = True
try:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
except Exception:  # pragma: no cover - legacy env has no PySide6
    HAS_QT = False

if HAS_QT:
    from ui_qml.block_text_renderer import (
        block_edit_layout,
        block_edit_plain_text,
        paint_block_text_image,
    )
    from ui_qml.rich_text_edit import (
        plain_text_from_html,
        update_rich_text_for_edit,
    )
    from utils.text_effects import FilterEffect, TextEffectStack


def _make_block(text="H", *, size=20, rect=(120, 80), vertical=False, rich_text=""):
    return SimpleNamespace(
        xyxy=[0.0, 0.0, float(rect[0]), float(rect[1])],
        translation=text,
        rich_text=rich_text,
        vertical=vertical,
        font_family="DejaVu Sans",
        font_size=size,
        font_weight=400,
        italic=False,
        underline=False,
        strikeout=False,
        letter_spacing=1.0,
        line_spacing=1.2,
        alignment=1,
        vertical_alignment=1,
        frgb=(255, 255, 255),
        text_effects=TextEffectStack(1.0, ()),
        font_format=None,
        bubble=None,
        bubble_shape=None,
        bubble_layout=False,
        glyph_slant_angle=0.0,
    )


def _alpha_sum(image: QImage) -> int:
    converted = image.convertToFormat(QImage.Format.Format_RGBA8888)
    raw = np.frombuffer(
        converted.constBits(),
        dtype=np.uint8,
        count=converted.sizeInBytes(),
    )
    arr = raw.reshape(converted.height(), converted.bytesPerLine())[
        :, : converted.width() * 4
    ].reshape(converted.height(), converted.width(), 4)
    return int(arr[..., 3].astype(np.uint64).sum())


@unittest.skipUnless(HAS_QT, "PySide6 environment required")
class CanvasInlineLayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_horizontal_layout_offsets_include_newlines(self):
        blk = _make_block("你好\n世界")
        layout = block_edit_layout(blk, 120, 80)
        self.assertEqual(layout["text"], "你好\n世界")
        self.assertFalse(layout["vertical"])
        bands = layout["bands"]
        self.assertEqual(len(bands), 2)
        self.assertEqual((bands[0]["s"], bands[0]["e"]), (0, 2))
        self.assertEqual([c["s"] for c in bands[0]["cells"]], [0, 1])
        self.assertEqual((bands[1]["s"], bands[1]["e"]), (3, 5))
        self.assertEqual([c["s"] for c in bands[1]["cells"]], [3, 4])

    def test_vertical_layout_bands_read_right_to_left(self):
        blk = _make_block("你好\n世界", vertical=True)
        layout = block_edit_layout(blk, 120, 80)
        self.assertTrue(layout["vertical"])
        bands = layout["bands"]
        self.assertEqual(len(bands), 2)
        self.assertGreater(bands[0]["x"], bands[1]["x"])
        self.assertEqual((bands[0]["s"], bands[0]["e"]), (0, 2))
        self.assertEqual((bands[1]["s"], bands[1]["e"]), (3, 5))
        first_cell = bands[0]["cells"][0]
        second_cell = bands[0]["cells"][1]
        self.assertGreater(second_cell["y"], first_cell["y"])

    def test_rich_text_plain_mapping_excludes_ruby_reading(self):
        rich = (
            '<p>你<span style="color:#ff0000">好</span></p>'
            "<p>世<ruby>界<rt>jie</rt></ruby></p>"
        )
        blk = _make_block("你好\n世界", rich_text=rich)
        self.assertEqual(block_edit_plain_text(blk), "你好\n世界")
        layout = block_edit_layout(blk, 120, 80)
        self.assertEqual(layout["text"], "你好\n世界")
        cells = [cell for band in layout["bands"] for cell in band["cells"]]
        self.assertEqual(
            [(cell["s"], cell["e"]) for cell in cells],
            [(0, 1), (1, 2), (3, 4), (4, 5)],
        )

    def test_preview_text_drives_layout_offsets(self):
        blk = _make_block("你好")
        layout = block_edit_layout(blk, 120, 80, preview_text="你好吗")
        self.assertEqual(layout["text"], "你好吗")
        cells = layout["bands"][0]["cells"]
        self.assertEqual(len(cells), 3)
        self.assertEqual(cells[-1]["e"], 3)


@unittest.skipUnless(HAS_QT, "PySide6 environment required")
class RichTextPlainEditTest(unittest.TestCase):
    def test_single_node_edit_preserves_spans(self):
        rich = '<p>你<span style="color:#ff0000">好</span></p>'
        self.assertEqual(plain_text_from_html(rich), "你好")
        updated = update_rich_text_for_edit(rich, "你x好", "你好")
        self.assertIsNotNone(updated)
        self.assertIn('style="color:#ff0000"', updated)
        self.assertEqual(plain_text_from_html(updated), "你x好")

    def test_append_and_delete_preserve_following_nodes(self):
        rich = '<p><b>ab</b>cd<ruby>漢<rt>kan</rt></ruby></p>'
        plain = plain_text_from_html(rich)
        self.assertEqual(plain, "abcd漢")
        appended = update_rich_text_for_edit(rich, plain + "z", plain)
        self.assertIsNotNone(appended)
        self.assertEqual(plain_text_from_html(appended), plain + "z")
        removed = update_rich_text_for_edit(rich, "acd漢", plain)
        self.assertIsNotNone(removed)
        self.assertEqual(plain_text_from_html(removed), "acd漢")
        self.assertIn("<ruby>漢<rt>kan</rt></ruby>", removed)

    def test_structural_edits_clear_rich_text(self):
        rich = '<p><b>ab</b>cd</p>'
        plain = "abcd"
        # Escaped markup and in-paragraph newlines stay inside the existing
        # rich structure instead of discarding spans.
        escaped = update_rich_text_for_edit(rich, "a<d", plain)
        self.assertIsNotNone(escaped)
        self.assertEqual(plain_text_from_html(escaped), "a<d")
        broken = update_rich_text_for_edit(rich, "ab\ncd", plain)
        self.assertIsNotNone(broken)
        self.assertEqual(plain_text_from_html(broken), "ab\ncd")
        multi = '<p>ab</p><p>cd</p>'
        self.assertIsNone(
            update_rich_text_for_edit(multi, "abcd", "ab\ncd")
        )


@unittest.skipUnless(HAS_QT, "PySide6 environment required")
class RenderScaleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _paint(self, blk, scale):
        width = int(round(120 * scale))
        height = int(round(80 * scale))
        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        paint_block_text_image(image, blk, render_scale=scale)
        return image

    def test_supersampled_texture_scales_coverage(self):
        blk = _make_block("你好世界 HELLO", size=24, rect=(120, 80))
        base = self._paint(blk, 1.0)
        doubled = self._paint(blk, 2.0)
        self.assertEqual((base.width(), base.height()), (120, 80))
        self.assertEqual((doubled.width(), doubled.height()), (240, 160))
        base_alpha = _alpha_sum(base)
        doubled_alpha = _alpha_sum(doubled)
        self.assertGreater(doubled_alpha, base_alpha * 3)
        self.assertLess(doubled_alpha, base_alpha * 5)

    def test_filters_receive_render_scale(self):
        plain = _make_block("你好世界 HELLO", size=24, rect=(120, 80))
        glitch = _make_block("你好世界 HELLO", size=24, rect=(120, 80))
        glitch.text_effects = TextEffectStack(
            1.0,
            (
                FilterEffect(
                    "builtin:glitch", 1, True, {"shift": 8.0}
                ),
            ),
        )
        self.assertNotEqual(
            _alpha_sum(self._paint(plain, 2.0)),
            _alpha_sum(self._paint(glitch, 2.0)),
        )
