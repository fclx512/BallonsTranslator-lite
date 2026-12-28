"""QML rich-text plain-edit propagation (span-preserving text edits)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from ui_qml.rich_text_edit import (  # noqa: E402
    inline_rich_display_html,
    plain_text_from_html,
    update_rich_text_for_edit,
)


class RichTextEditTest(unittest.TestCase):
    def test_insert_inside_span_keeps_span(self):
        html = '<span style="font-weight:700">Hello</span> world'
        out = update_rich_text_for_edit(html, "Hello world", "Hello brave world")
        self.assertIsNotNone(out)
        self.assertIn('font-weight:700">Hello</span> brave', out)
        self.assertEqual(plain_text_from_html(out), "Hello brave world")

    def test_insert_at_span_end_inherits_left_span(self):
        html = '<p style="font-weight:700;">A12B</p>'
        out = update_rich_text_for_edit(html, "A12B", "AX12B")
        self.assertIsNotNone(out)
        self.assertIn("AX12B", out)
        self.assertIn("font-weight:700", out)
        self.assertEqual(plain_text_from_html(out), "AX12B")

    def test_delete_leaves_untouched_styles(self):
        html = '<p>foo<span style="color:#ff0000">bar</span></p>'
        out = update_rich_text_for_edit(html, "foobar", "fooba")
        self.assertIsNotNone(out)
        self.assertIn('color:#ff0000">ba</span>', out)
        self.assertEqual(plain_text_from_html(out), "fooba")

    def test_br_edits(self):
        html = "a<br />b"
        inserted = update_rich_text_for_edit(html, "a\nb", "a\nbc")
        self.assertIsNotNone(inserted)
        self.assertEqual(plain_text_from_html(inserted), "a\nbc")
        removed = update_rich_text_for_edit("a<br />b", "a\nb", "ab")
        self.assertIsNotNone(removed)
        self.assertEqual(removed, "ab")

    def test_ruby_reading_stays_invisible(self):
        html = "<ruby>漢字<rt>かんじ</rt></ruby>です"
        out = update_rich_text_for_edit(html, "漢字です", "漢字です!")
        self.assertIsNotNone(out)
        self.assertIn("<rt>かんじ</rt>", out)
        self.assertEqual(plain_text_from_html(out), "漢字です!")

    def test_newline_insert_becomes_br(self):
        html = '<span style="color:#00ff00">ab</span>'
        out = update_rich_text_for_edit(html, "ab", "a\nb")
        self.assertIsNotNone(out)
        self.assertIn("<br", out)
        self.assertEqual(plain_text_from_html(out), "a\nb")

    def test_structural_delete_falls_back_safely(self):
        html = "<p>foo</p><p>bar</p>"
        self.assertEqual(plain_text_from_html(html), "foo\nbar")
        self.assertIsNone(
            update_rich_text_for_edit(html, "foo\nbar", "foobar")
        )

    def test_mismatched_plain_text_refuses_edit(self):
        html = '<p style="text-align:center">旧译文<ruby>漢字<rt>かんじ</rt></ruby></p>'
        self.assertIsNone(
            update_rich_text_for_edit(html, "旧译文", "新译文")
        )

    def test_qt_exported_document_whitespace_is_not_content(self):
        html = (
            '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0//EN">\n'
            '<html><head><meta charset="utf-8" />'
            '<style type="text/css">p { white-space: pre-wrap; }</style>'
            '</head><body style=" font-size:9pt;">\n'
            '<p style=" margin-top:12px;">Hello '
            '<span style=" font-weight:700;">world</span></p>\n'
            '<p style=" margin-top:12px;">Second line</p></body></html>'
        )
        self.assertEqual(
            plain_text_from_html(html), "Hello world\nSecond line"
        )
        out = update_rich_text_for_edit(
            html, "Hello world\nSecond line",
            "Hello brave world\nSecond line",
        )
        self.assertIsNotNone(out)
        self.assertIn("font-weight:700", out)
        self.assertEqual(
            plain_text_from_html(out),
            "Hello brave world\nSecond line",
        )

    def test_inline_display_html_strips_wrappers_and_injects_color(self):
        display = inline_rich_display_html(
            '<html><head><style>p{}</style></head>'
            '<body style="font-size:9pt"><p><b>Hi</b></p></body></html>',
            "#123456",
        )
        self.assertNotIn("<html", display.lower())
        self.assertNotIn("<body", display.lower())
        self.assertIn("color:#123456", display)
        self.assertIn("<b>Hi</b>", display)
        self.assertEqual(plain_text_from_html(display), "Hi")

    def test_inline_display_html_refuses_ruby(self):
        self.assertEqual(
            inline_rich_display_html(
                "<ruby>漢字<rt>かんじ</rt></ruby>", "#000000"
            ),
            "",
        )


if __name__ == "__main__":
    unittest.main()
