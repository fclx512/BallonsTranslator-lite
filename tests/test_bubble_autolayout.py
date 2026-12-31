"""气泡自动排版的引擎契约：约束挂接、轮廓内拟合与命令撤销。

这一层只钉会被后续 UI 与管线碰到的行为：``TextBlkItem.set_bubble_shape``
切 flow，``fit_text_in_shape`` 只改布局不改文本，``AutoLayoutCommand``
一次手势一条撤销命令并能还原文本与框。

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe -m pytest tests/test_bubble_autolayout.py -q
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
from qtpy.QtWidgets import QApplication  # noqa: E402

from utils.bubble_shape import BubbleShape  # noqa: E402
from utils.textblock import TextBlock  # noqa: E402

RECT_NODES = (
    (0, 0, 0, 0, 0, 0),
    (1, 0, 1, 0, 1, 0),
    (1, 1, 1, 1, 1, 1),
    (0, 1, 0, 1, 0, 1),
)


class BubbleAutolayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui.textitem import TextBlkItem

        cls.TextBlkItem = TextBlkItem
        cls.app = QApplication.instance() or QApplication([])

    def _make_item(self, frame=(100, 100, 140, 120), text="A short line.", vertical=False):
        from utils.fontformat import FontFormat

        blk = TextBlock(xyxy=list(frame), translation=text)
        blk._bounding_rect = list(frame)
        blk.vertical = vertical
        blk.fontformat = FontFormat(font_family="DejaVu Sans", font_size=18)
        blk.fontformat.vertical = vertical
        blk.bubble_shape = BubbleShape(frame, RECT_NODES)
        blk.bubble_layout = True
        return self.TextBlkItem(blk, 0)

    def test_set_bubble_shape_attaches_and_clears_flow(self):
        item = self._make_item()
        item.layout.set_flow_shape(None)
        shape = item.blk.bubble_shape
        item.set_bubble_shape(shape, True, QRectF(100, 100, 140, 120))
        self.assertIsNotNone(item.layout.flow_profile)
        self.assertTrue(item.blk.bubble_layout)

        item.set_bubble_shape(None, False, QRectF(100, 100, 140, 120))
        self.assertIsNone(item.layout.flow_profile)
        self.assertFalse(item.blk.bubble_layout)
        self.assertIsNone(item.blk.bubble_shape)

    def test_fit_text_in_shape_keeps_text_and_sets_flow(self):
        from ui.text_engine.bubble_layout import fit_text_in_shape

        item = self._make_item(
            frame=(100, 100, 120, 90),
            text="A longer sentence that has to wrap inside the bubble.",
        )
        before = item.toPlainText()
        result = fit_text_in_shape(item, auto_size=True, use_bubble_frame=True)
        self.assertEqual(item.toPlainText(), before)
        self.assertIsNotNone(item.layout.flow_profile)
        self.assertGreater(item.layout.flow_line, 1)
        self.assertLessEqual(result.font_size + 0.1, item.layout.max_font_size(to_px=True) + 0.1)
        self.assertEqual(
            item.absBoundingRect(qrect=True), QRectF(100, 100, 120, 90)
        )

    def test_fit_applies_size_when_block_starts_at_zero(self):
        """Legacy blocks may carry size 0; relative scaling would be a no-op."""
        from ui.text_engine.bubble_layout import fit_text_in_shape

        item = self._make_item(
            frame=(100, 100, 260, 200),
            text="A sentence that must be fitted into the bubble.",
        )
        item.blk.fontformat.font_size = 0
        item.setFontSize(0)
        fit_text_in_shape(item, auto_size=True, use_bubble_frame=True)
        self.assertGreater(item.layout.max_font_size(to_px=True), 1)

    def test_traced_frame_margin_does_not_force_minimum_size(self):
        """Handles can reach the frame edge while the anchors stay inset."""
        from ui.text_engine.bubble_layout import fit_text_in_shape

        frame = (0, 0, 200, 260)
        traced = BubbleShape(
            frame,
            (
                (0.31639, 0.89315, 0.53653, 1.0, 0.09625, 0.78631),
                (0.1014, 0.30654, 0.0, 0.52367, 0.20281, 0.08941),
                (0.68361, 0.10685, 0.46347, 0.0, 0.90375, 0.21369),
                (0.8986, 0.69346, 1.0, 0.47633, 0.79719, 0.91059),
            ),
        )
        for alignment in (0, 1, 2):
            with self.subTest(alignment=alignment):
                item = self._make_item(
                    frame=frame, text="请给我\n一处容身之地", vertical=True
                )
                item.blk.bubble_shape = traced
                item.blk.fontformat.alignment = alignment
                item.set_bubble_shape(traced, True, QRectF(*frame))
                result = fit_text_in_shape(item, auto_size=True, use_bubble_frame=True)
                self.assertFalse(result.overflow)
                self.assertGreater(result.font_size, 9.0)
                self.assertTrue(all(slot.height() > 1 for slot in item.layout.flow_slots))

    def test_auto_layout_command_undoes_text_and_frame(self):
        from ui.text_engine.bubble_layout import fit_text_in_shape
        from ui.text_engine.editing.upstream_commands import AutoLayoutCommand

        item = self._make_item(
            frame=(100, 100, 110, 80),
            text="Another long line that must shrink to fit the frame.",
        )
        before_rect = item.absBoundingRect(qrect=True)
        before_html = item.toHtml()
        before_size = item.fontformat.font_size

        command = AutoLayoutCommand(
            [item],
            lambda target: fit_text_in_shape(target, auto_size=True),
        )
        after_rect = item.absBoundingRect(qrect=True)
        after_size = item.fontformat.font_size
        self.assertNotEqual(after_size, before_size)

        command.redo()  # QUndoStack applies a newly pushed command once.
        command.undo()
        self.assertEqual(item.toHtml(), before_html)
        self.assertEqual(item.absBoundingRect(qrect=True), before_rect)
        self.assertAlmostEqual(item.fontformat.font_size, before_size, places=3)

        command.redo()
        self.assertEqual(item.absBoundingRect(qrect=True), after_rect)
        self.assertAlmostEqual(item.fontformat.font_size, after_size, places=3)

    def test_fit_caps_size_at_source_prior(self):
        """A short translation must not balloon past the original's weight."""
        from ui.text_engine.bubble_layout import fit_text_in_shape

        item = self._make_item(
            frame=(100, 100, 420, 420), text="短句", vertical=True
        )
        uncapped = fit_text_in_shape(
            item, auto_size=True, use_bubble_frame=True
        ).font_size
        self.assertGreater(uncapped, 24.0)

        item = self._make_item(
            frame=(100, 100, 420, 420), text="短句", vertical=True
        )
        capped = fit_text_in_shape(
            item, auto_size=True, use_bubble_frame=True, max_font_size=23.0
        ).font_size
        self.assertLessEqual(capped, 23.5)
        self.assertGreater(capped, 9.0)

    def test_fitting_syncs_insertion_size_at_the_start(self):
        from ui.text_engine.bubble_layout import fit_text_in_shape

        item = self._make_item(frame=(100, 100, 300, 160), text="Hello")
        original = item.layout.max_font_size(to_px=True)
        result = fit_text_in_shape(item, auto_size=True, use_bubble_frame=True)
        fitted = item.layout.max_font_size(to_px=True)
        self.assertGreater(fitted, original)
        self.assertAlmostEqual(result.font_size, fitted, delta=0.1)
        self.assertAlmostEqual(item.fontformat.font_size, fitted, delta=0.1)
        self.assertAlmostEqual(item.minFontSize(), fitted, delta=0.1)

        fitted_pt = item.document().firstBlock().begin().fragment().charFormat().font().pointSizeF()
        self.assertAlmostEqual(item.textCursor().charFormat().font().pointSizeF(), fitted_pt, delta=0.01)
        item.startEdit()
        item.insert_plain_text_at_cursor("A")
        self.assertEqual(item.toPlainText(), "AHello")
        self.assertAlmostEqual(
            item.document().find("A").charFormat().font().pointSizeF(),
            fitted_pt,
            delta=0.01,
        )

    def test_auto_layout_command_undoes_centering(self):
        from ui.text_engine.bubble_layout import fit_text_in_shape
        from ui.text_engine.editing.upstream_commands import AutoLayoutCommand

        item = self._make_item(
            frame=(100, 100, 160, 200), text="居中", vertical=True
        )
        item.fontformat.alignment = 0
        item.setAlignment(0, repaint_background=False)

        def layout(target):
            # Production order: centre first, then fit (a refit re-reads the
            # paragraph alignment from the document and would undo a later set).
            target.setAlignment(1, repaint_background=False)
            fit_text_in_shape(target, auto_size=True, use_bubble_frame=True)

        command = AutoLayoutCommand([item], layout)
        self.assertEqual(int(item.fontformat.alignment), 1)
        command.redo()  # QUndoStack applies a newly pushed command once.
        command.undo()
        self.assertEqual(int(item.fontformat.alignment), 0)
        command.redo()
        self.assertEqual(int(item.fontformat.alignment), 1)

    def test_source_font_size_prefers_detected_then_line_thickness(self):
        from ui.scenetext_manager import source_font_size

        detected = TextBlock(xyxy=[0, 0, 40, 200], translation="x")
        detected._detected_font_size = 26.0
        detected.vertical = True
        self.assertAlmostEqual(source_font_size(detected), 26.0)

        measured = TextBlock(xyxy=[0, 0, 40, 200], translation="x")
        measured._detected_font_size = 26.0
        measured._source_font_size = 18.0
        measured.vertical = True
        self.assertAlmostEqual(source_font_size(measured), 18.0)

        bubble = TextBlock(xyxy=[0, 0, 40, 200], translation="x")
        bubble._detected_font_size = 26.0
        bubble._source_font_size = 18.0
        bubble.vertical = True
        bubble.bubble_layout = True
        bubble.bubble_shape = BubbleShape.rectangle((0, 0, 40, 200))
        self.assertAlmostEqual(source_font_size(bubble), 26.0)

        # Region fallback: -1 plus one whole-region polygon is not a line box.
        region = TextBlock(xyxy=[0, 0, 90, 200], translation="x")
        region._detected_font_size = -1.0
        region.vertical = True
        region.lines = [[[0, 0], [90, 0], [90, 200], [0, 200]]]
        self.assertIsNone(source_font_size(region))

        lines = TextBlock(xyxy=[0, 0, 90, 200], translation="x")
        lines._detected_font_size = -1.0
        lines.vertical = True
        lines.lines = [
            [[10, 10], [36, 10], [36, 190], [10, 190]],
            [[50, 10], [76, 10], [76, 190], [50, 190]],
        ]
        self.assertAlmostEqual(source_font_size(lines), 26.0)

    def test_vertical_alignment_field_round_trips(self):
        from utils.fontformat import FontFormat, VerticalAlignment

        self.assertEqual(
            int(FontFormat().vertical_alignment), VerticalAlignment.Top
        )
        self.assertEqual(
            int(FontFormat(vertical_alignment=0).vertical_alignment),
            VerticalAlignment.Top,
        )
        self.assertEqual(
            FontFormat(vertical_alignment=0).to_serializable_dict()[
                "vertical_alignment"
            ],
            0,
        )
        self.assertEqual(
            int(FontFormat(vertical_alignment=7).vertical_alignment),
            VerticalAlignment.Top,
        )


    def test_koharu_region_without_outline_fits_its_frame(self):
        """A region fallback block has no contour and must still fit its box."""
        from ui.text_engine.bubble_layout import fit_text_in_shape
        from utils.fontformat import FontFormat

        frame = (20, 20, 200, 100)
        blk = TextBlock(xyxy=list(frame), translation="A plain region fallback block.")
        blk._bounding_rect = list(frame)
        blk.det_model = "koharu"
        blk._detected_font_size = -1
        blk.fontformat = FontFormat(font_family="DejaVu Sans", font_size=22)
        item = self.TextBlkItem(blk, 0)
        result = fit_text_in_shape(item, auto_size=True, use_bubble_frame=False)
        self.assertFalse(result.overflow)
        self.assertGreater(result.font_size, 9.0)
        self.assertEqual(item.absBoundingRect(qrect=True), QRectF(*frame))

    def test_bubble_margin_ratio_reflows_existing_flow_slots(self):
        from unittest.mock import patch
        from utils.config import pcfg

        item = self._make_item(frame=(100, 100, 140, 120), text="A short line.")
        baseline = item.layout.flow_slots[0]
        with patch.object(pcfg, "bubble_margin_ratio", 0.0):
            item.refresh_layout()
            narrow = item.layout.flow_slots[0]
        with patch.object(pcfg, "bubble_margin_ratio", 1.0):
            item.refresh_layout()
            wide = item.layout.flow_slots[0]
        self.assertLess(narrow.left(), baseline.left())
        self.assertGreater(wide.left(), narrow.left())

    def test_textfit_consistent_sizes_balance_shared_and_page_dialogue(self):
        from unittest.mock import patch
        from ui.text_engine.bubble_layout import TextFit, limit_dialogue_sizes
        from utils.config import pcfg
        from utils.fontformat import FontFormat, TextAlignment

        def fit(width, source, group=None):
            frame = [0, 0, width, 300]
            blk = TextBlock(
                xyxy=frame, translation="Hello there", det_model="koharu",
                label="text",
            )
            blk._bounding_rect = frame
            blk._detected_font_size = source
            blk.bubble_shape = BubbleShape.rectangle(tuple(frame))
            blk.bubble_layout = True
            blk.bubble_group = group
            blk.fontformat = FontFormat(
                font_family="DejaVu Sans", font_size=30,
                alignment=int(TextAlignment.Center),
            )
            item = self.TextBlkItem(blk, 0)
            return TextFit(
                item, auto_size=True, use_bubble_frame=True,
                max_font_size=source,
            )

        with patch.object(pcfg, "bubble_margin_ratio", 0.75):
            # Two members in one shared bubble with near source sizes share a
            # fitted size; a >15% source difference keeps them separate.
            alike = [fit(120, 20, "a" * 32), fit(190, 17, "a" * 32)]
            limit_dialogue_sizes(alike)
            self.assertAlmostEqual(alike[0].fitted, alike[1].fitted, delta=0.2)
            results = [item.apply() for item in alike]
            self.assertFalse(any(result.overflow for result in results))
            self.assertAlmostEqual(results[0].font_size, results[1].font_size)

            unlike = [fit(80, 20, "b" * 32), fit(240, 16, "b" * 32)]
            limit_dialogue_sizes(unlike)
            self.assertNotAlmostEqual(unlike[0].fitted, unlike[1].fitted, delta=0.5)

            # The widest page dialogue may exceed the median in a roomy
            # independent bubble, but never the source-size ceiling.
            page = [fit(90, 100), fit(140, 100), fit(240, 100)]
            self.assertGreater(page[2].fitted, page[1].fitted)
            limit_dialogue_sizes(page)
            self.assertLessEqual(page[2].fitted, 100.0 + 0.01)

    def test_roomy_dialogue_grows_within_fork_source_limit(self):
        from unittest.mock import patch
        from ui.text_engine.bubble_layout import TextFit, limit_dialogue_sizes
        from utils.config import pcfg
        from utils.fontformat import FontFormat, TextAlignment

        def fit(text, width, height, *, source, max_font, vertical=False):
            frame = [0, 0, width, height]
            blk = TextBlock(
                xyxy=frame, translation=text, det_model="koharu", label="text",
            )
            blk._bounding_rect = frame
            blk._source_font_size = source
            blk.bubble_shape = BubbleShape.rectangle(tuple(frame))
            blk.bubble_layout = True
            blk.fontformat = FontFormat(
                font_family="DejaVu Sans", font_size=18,
                alignment=int(TextAlignment.Center), vertical=vertical,
            )
            item = self.TextBlkItem(blk, 0)
            return TextFit(
                item, auto_size=True, use_bubble_frame=True,
                max_font_size=max_font,
            )

        with patch.object(pcfg, "bubble_margin_ratio", 0.75):
            for vertical in (False, True):
                with self.subTest(vertical=vertical):
                    small = (96, 146) if vertical else (146, 96)
                    large = (300, 490) if vertical else (490, 300)
                    ordinary = [
                        fit("AB", *small, source=20, max_font=20, vertical=vertical)
                        for _ in range(5)
                    ]
                    short = fit("Hi", *large, source=40, max_font=37, vertical=vertical)
                    punctuation = fit(
                        "...", *large, source=40, max_font=37, vertical=vertical
                    )
                    limit_dialogue_sizes(ordinary + [short, punctuation])
                    self.assertGreater(short.fitted, ordinary[0].fitted + 1.0)
                    # The fork's source-size prior still caps the growth.
                    self.assertLessEqual(short.fitted, 37.0 + 0.01)
                    self.assertAlmostEqual(
                        punctuation.fitted, ordinary[0].fitted, delta=0.1
                    )
                    for candidate in ordinary + [short, punctuation]:
                        result = candidate.apply()
                        self.assertFalse(result.overflow)
                        self.assertAlmostEqual(
                            candidate.item.blk.font_size, result.font_size, delta=0.1
                        )

    def test_shared_bubble_uses_measured_source_sizes(self):
        from unittest.mock import patch
        from ui.text_engine.bubble_layout import TextFit, limit_dialogue_sizes
        from utils.config import pcfg
        from utils.fontformat import FontFormat, TextAlignment

        def fit(width, height, *, source, max_font, group="a" * 32, detected=-1):
            frame = [0, 0, width, height]
            blk = TextBlock(
                xyxy=frame, translation="Hi", det_model="koharu", label="text",
            )
            blk._bounding_rect = frame
            blk._source_font_size = source
            blk._detected_font_size = detected
            blk.bubble_shape = BubbleShape.rectangle(tuple(frame))
            blk.bubble_layout = True
            blk.bubble_group = group
            blk.fontformat = FontFormat(
                font_family="DejaVu Sans", font_size=18,
                alignment=int(TextAlignment.Center),
            )
            item = self.TextBlkItem(blk, 0)
            return TextFit(
                item, auto_size=True, use_bubble_frame=True,
                max_font_size=max_font,
            )

        with patch.object(pcfg, "bubble_margin_ratio", 0.75):
            alike = [
                fit(160, 100, source=18, max_font=18),
                fit(320, 260, source=20, max_font=20),
            ]
            limit_dialogue_sizes(alike)
            self.assertAlmostEqual(alike[0].fitted, alike[1].fitted, delta=0.2)

            unlike = [
                fit(160, 100, source=10, max_font=10),
                fit(320, 260, source=20, max_font=20),
            ]
            limit_dialogue_sizes(unlike)
            self.assertLess(unlike[0].fitted, unlike[1].fitted - 0.5)

            # Measured ink takes precedence over the detector estimate when
            # deciding whether two members share a size.
            source_group = [
                fit(160, 100, source=20, max_font=20, detected=5),
                fit(320, 260, source=None, max_font=8, detected=5),
            ]
            limit_dialogue_sizes(source_group)
            self.assertGreater(source_group[0].fitted, source_group[1].fitted + 0.5)

    def test_source_font_size_validation_and_persistence(self):
        import json
        from utils.proj_imgtrans import TextBlkEncoder

        self.assertIsNone(TextBlock()._source_font_size)
        for invalid in (False, 0, -1, "12", [], float("nan"), float("inf"), 10**400):
            with self.subTest(invalid=invalid):
                block = TextBlock(translation="keep", _source_font_size=invalid)
                self.assertEqual(block.translation, "keep")
                self.assertIsNone(block._source_font_size)
                block._source_font_size = invalid
                with self.assertRaises(ValueError):
                    block.to_dict()

        block = TextBlock(translation="hi", _source_font_size=18.5)
        payload = json.loads(json.dumps(block, cls=TextBlkEncoder))
        self.assertEqual(payload["_source_font_size"], 18.5)
        self.assertEqual(TextBlock(**payload)._source_font_size, 18.5)

    def test_bubble_group_validation_and_serialization(self):
        shape = BubbleShape.rectangle((10, 10, 60, 40))
        valid = TextBlock(
            bubble_shape=shape, bubble_layout=True, bubble_group="a" * 32
        )
        self.assertEqual(valid.to_dict()["bubble_group"], "a" * 32)
        self.assertNotIn("bubble_group", TextBlock().to_dict())
        for invalid in (5, [], "", "a" * 33, "q" * 32):
            with self.subTest(invalid=invalid):
                block = TextBlock(
                    translation="keep", bubble_shape=shape,
                    bubble_layout=True, bubble_group=invalid,
                )
                self.assertIsNone(block.bubble_group)
                self.assertEqual(block.translation, "keep")
                block.bubble_group = invalid
                with self.assertRaises(ValueError):
                    block.to_dict()

    def test_item_clearing_shape_clears_shared_group(self):
        item = self._make_item()
        item.blk.bubble_group = "a" * 32
        item.set_bubble_shape(None, False, QRectF(100, 100, 140, 120))
        self.assertIsNone(item.blk.bubble_group)


    def test_bubble_layout_config_validation(self):
        from utils.config import ProgramConfig

        cfg = ProgramConfig(
            bubble_margin_ratio=2.0, consistent_dialogue_size="yes"
        )
        self.assertEqual(cfg.bubble_margin_ratio, 0.75)
        self.assertFalse(cfg.consistent_dialogue_size)
        cfg = ProgramConfig(
            bubble_margin_ratio=0.35, consistent_dialogue_size=True
        )
        self.assertEqual(cfg.bubble_margin_ratio, 0.35)
        self.assertTrue(cfg.consistent_dialogue_size)


if __name__ == "__main__":
    unittest.main()
