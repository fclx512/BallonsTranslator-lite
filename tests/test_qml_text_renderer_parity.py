"""QML text renderer parity contracts (padding, flow bounds, ligatures)."""

from __future__ import annotations

import os
import os.path as osp
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

HAS_QML = True
try:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
except Exception:  # pragma: no cover - legacy env has no PySide6
    HAS_QML = False

if HAS_QML:
    from ui_qml.block_text_renderer import (
        _FlowUnit,
        _GlyphAtom,
        _RunStyle,
        _atom_horizontal_width,
        _balanced_flow_breaks,
        _effect_stack_for_block,
        _flow_bounds,
        _flow_break_penalty,
        _font_key,
        _ligature_substitutes,
        _merge_ligature_atoms,
        _parse_rich_text,
        _style_feature_values,
        block_edit_layout,
        block_effect_padding,
        block_flow_extent,
        flow_inset,
        measure_block_layout,
        measure_block_render_metrics,
        paint_block_text_image,
    )
    from utils.raster_assets import RasterAssetRef
    from utils.text_effects import (
        FilterEffect,
        GlowEffect,
        ImageEffect,
        ShadowEffect,
        SolidPaint,
        StrokeEffect,
        TextEffectStack,
        TextFillEffect,
        TexturePaint,
        primary_stroke,
    )


def _make_block(
    text="H",
    *,
    size=20,
    rect=(100, 100),
    vertical=False,
    alignment=1,
    effects=(),
    rich_text="",
    letter_spacing=1.0,
    line_spacing=1.2,
):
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
        letter_spacing=letter_spacing,
        line_spacing=line_spacing,
        alignment=alignment,
        vertical_alignment=1,
        frgb=(255, 255, 255),
        text_effects=TextEffectStack(1.0, tuple(effects)),
        font_format=None,
        bubble=None,
        bubble_shape=None,
        bubble_layout=False,
        glyph_slant_angle=0.0,
    )


def _alpha(image: QImage) -> np.ndarray:
    width, height = image.width(), image.height()
    converted = image.convertToFormat(QImage.Format.Format_RGBA8888)
    raw = np.frombuffer(
        converted.constBits(), dtype=np.uint8, count=converted.sizeInBytes()
    )
    return (
        raw.reshape(height, converted.bytesPerLine())[:, : width * 4]
        .reshape(height, width, 4)
        .copy()
    )


class _FakeProfile:
    def __init__(self, bounds):
        self.bounds = bounds

    def band(self, start, end, vertical=False):
        del vertical
        if start < 0.0 or end > 1.0 or start >= end:
            return 0.5, 0.5
        return 0.0, 1.0


@unittest.skipUnless(HAS_QML, "PySide6 environment required")
class QmlRendererParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    # ── item 3: flow bounds and vertical column centering ────────────────

    def test_flow_inset_uses_bubble_margin_ratio(self):
        from ui_qml.typography_rules import TypographyRules

        self.assertEqual(
            flow_inset(20.0, rules=TypographyRules(bubble_margin_ratio=0.25)),
            5.0,
        )
        self.assertEqual(
            flow_inset(20.0, rules=TypographyRules(bubble_margin_ratio=0.0)),
            4.0,
        )
        self.assertEqual(
            flow_inset(
                20.0, 0.25, TypographyRules(bubble_margin_ratio=0.75)
            ),
            20.0,
        )
        blk = _make_block(
            "AAAA AAAA AAAA AAAA AAAA AAAA", size=20, rect=(120, 120)
        )
        self.assertGreater(block_flow_extent(blk, 20), 20.0)
        rect = QRectF(0.0, 0.0, 120.0, 120.0)
        profile = _FakeProfile(QRectF(0.0, 0.0, 1.0, 1.0))
        narrow = measure_block_layout(
            blk,
            rect,
            20.0,
            flow_profile=profile,
            rules=TypographyRules(bubble_margin_ratio=0.0),
        )
        wide = measure_block_layout(
            blk,
            rect,
            20.0,
            flow_profile=profile,
            rules=TypographyRules(bubble_margin_ratio=0.75),
        )
        self.assertTrue(narrow.fits)
        self.assertGreater(wide.height, narrow.height)
        self.assertFalse(wide.fits)

    def test_concave_band_uses_widest_continuous_span(self):
        from ui_qml.block_format_bubble import (
            BubbleBandProfile,
            BubbleShape,
        )

        points = [
            (0.0, 0.0), (0.4, 0.0), (0.4, 0.6), (0.8, 0.6),
            (0.8, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0),
        ]
        shape = BubbleShape(
            (0.0, 0.0, 1.0, 1.0),
            [(x, y, x, y, x, y) for x, y in points],
        )
        profile = BubbleBandProfile(shape)
        low, high = profile.band(0.25, 0.35)
        self.assertLess(low, 0.01)
        self.assertAlmostEqual(high, 0.4, delta=0.01)
        low_wide, high_wide = profile.band(0.65, 0.75)
        self.assertLess(low_wide, 0.01)
        self.assertGreater(high_wide, 0.99)

    def test_flow_bounds_fallback_and_vertical_centering(self):
        self.assertEqual(
            _flow_bounds(_FakeProfile(QRectF())), QRectF(0.0, 0.0, 1.0, 1.0)
        )
        self.assertEqual(
            _flow_bounds(_FakeProfile(QRectF(0.1, 0.0, 0.5, 1.0))),
            QRectF(0.1, 0.0, 0.5, 1.0),
        )
        blk = _make_block(
            "AB", size=20, rect=(100, 100), vertical=True, alignment=1
        )
        rect = QRectF(0.0, 0.0, 100.0, 100.0)
        asym = measure_block_layout(
            blk,
            rect,
            20.0,
            flow_profile=_FakeProfile(QRectF(0.1, 0.0, 0.5, 1.0)),
        )
        self.assertFalse(asym.flow_overflow)
        self.assertAlmostEqual(asym.ink.center().x(), 35.0, delta=4.0)
        fallback = measure_block_layout(
            blk,
            rect,
            20.0,
            flow_profile=_FakeProfile(QRectF()),
        )
        self.assertAlmostEqual(
            fallback.ink.center().x(), 50.0, delta=4.0
        )

    def test_vertical_alignment_defaults_to_top(self):
        rect = QRectF(0.0, 0.0, 100.0, 100.0)

        def measure(alignment):
            blk = _make_block(
                "AB\nCD", size=20, rect=(100, 100), vertical=True
            )
            if alignment is None:
                delattr(blk, "vertical_alignment")
            else:
                blk.vertical_alignment = alignment
            return measure_block_layout(blk, rect, 20.0, flow_profile=None)

        default = measure(None)
        top = measure(0)
        center = measure(1)
        self.assertAlmostEqual(default.ink.top(), top.ink.top(), delta=0.5)
        self.assertLess(default.ink.top(), center.ink.top() - 5.0)

    # ── balanced flow breaking ───────────────────────────────────────────

    def test_balanced_breaks_do_not_fill_first_line_or_column(self):
        blk = _make_block("A" * 17, size=20, rect=(100, 100))
        layout = block_edit_layout(blk, 100, 100)
        bands = layout["bands"]
        widths = [float(band["w"]) for band in bands]
        self.assertGreaterEqual(len(widths), 3)
        self.assertGreater(min(widths), 0.6 * max(widths))
        self.assertLess(max(widths), 85.0)
        measure = measure_block_layout(
            blk,
            QRectF(0.0, 0.0, 100.0, 100.0),
            20.0,
            flow_profile=None,
        )
        self.assertTrue(measure.fits)
        image = QImage(100, 100, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        paint_block_text_image(image, blk)
        alpha = _alpha(image)[..., 3]
        ys, xs = np.nonzero(alpha > 0)
        self.assertGreater(len(xs), 0)
        self.assertAlmostEqual(float(xs.min()), measure.ink.left(), delta=2.0)
        self.assertAlmostEqual(float(xs.max()) + 1.0, measure.ink.right(), delta=2.5)
        self.assertAlmostEqual(float(ys.min()), measure.ink.top(), delta=2.0)
        self.assertAlmostEqual(float(ys.max()) + 1.0, measure.ink.bottom(), delta=2.5)

        vertical = _make_block("A" * 17, size=20, rect=(100, 100), vertical=True)
        vertical_layout = block_edit_layout(vertical, 100, 100)
        heights = [float(band["h"]) for band in vertical_layout["bands"]]
        self.assertGreaterEqual(len(heights), 3)
        self.assertGreater(min(heights), 0.65 * max(heights))
        self.assertTrue(
            measure_block_layout(
                vertical,
                QRectF(0.0, 0.0, 100.0, 100.0),
                20.0,
                flow_profile=None,
            ).fits
        )

    def test_explicit_newlines_and_rich_paragraphs_force_breaks(self):
        blk = _make_block("AB\nCD", rect=(200, 80))
        layout = block_edit_layout(blk, 200, 80)
        pieces = [
            layout["text"][band["s"]:band["e"]]
            for band in layout["bands"]
        ]
        self.assertEqual(pieces, ["AB", "CD"])

        blank = _make_block("AB\n\nCD", rect=(200, 120))
        layout = block_edit_layout(blank, 200, 120)
        pieces = [
            layout["text"][band["s"]:band["e"]]
            for band in layout["bands"]
        ]
        self.assertEqual(pieces, ["AB", "", "CD"])

        rich = _make_block(
            "AB\nCD",
            rich_text="<p>AB</p><p>CD</p>",
            rect=(200, 80),
        )
        layout = block_edit_layout(rich, 200, 80)
        pieces = [
            layout["text"][band["s"]:band["e"]]
            for band in layout["bands"]
        ]
        self.assertEqual(pieces, ["AB", "CD"])

        vertical = _make_block("AB\nCD", rect=(80, 200), vertical=True)
        layout = block_edit_layout(vertical, 80, 200)
        pieces = [
            layout["text"][band["s"]:band["e"]]
            for band in layout["bands"]
        ]
        self.assertEqual(pieces, ["AB", "CD"])
        self.assertGreater(layout["bands"][0]["x"], layout["bands"][1]["x"])

    def test_flow_break_penalty_prioritizes_pauses_and_cjk_breaks(self):
        self.assertEqual(_flow_break_penalty("Stop! ", "Now"), 0.0)
        self.assertEqual(_flow_break_penalty("Stop, ", "now"), 20.0)
        self.assertEqual(_flow_break_penalty("stop ", "and then"), 40.0)
        self.assertEqual(_flow_break_penalty("walked ", "home"), 100.0)
        self.assertEqual(_flow_break_penalty("the ", "book"), 300.0)
        self.assertEqual(_flow_break_penalty("theory ", "book"), 100.0)
        self.assertEqual(_flow_break_penalty("停。", "然后"), 0.0)
        self.assertEqual(_flow_break_penalty("停，", "然后"), 20.0)
        self.assertGreaterEqual(_flow_break_penalty("你好", "，世界"), 1000.0)
        self.assertGreaterEqual(_flow_break_penalty("（", "你好"), 1000.0)
        self.assertLess(
            _flow_break_penalty("停。", "然后"),
            _flow_break_penalty("停天", "然后"),
        )
        units = [
            _FlowUnit(i + 1, 10.0, 0.0, True, i == 5, 0.0)
            for i in range(6)
        ]
        breaks = _balanced_flow_breaks(units, [40.0, 40.0])
        self.assertIsNotNone(breaks)
        self.assertEqual(breaks.ends, [3, 6])

    def test_breaks_keep_punctuation_and_brackets_off_edges(self):
        glyph_w = _atom_horizontal_width(
            _GlyphAtom("你", _RunStyle(family="DejaVu Sans", size=20.0)),
            1.0,
        )
        cases = (
            ("你好，世界", glyph_w * 2.5),
            ("（你好）世界", glyph_w * 2.25),
        )
        for text, width in cases:
            with self.subTest(text=text):
                blk = _make_block(text, size=20, rect=(width, 120))
                layout = block_edit_layout(blk, width, 120)
                pieces = [
                    layout["text"][band["s"]:band["e"]]
                    for band in layout["bands"]
                    if band["e"] > band["s"]
                ]
                self.assertGreaterEqual(len(pieces), 2)
                for piece in pieces:
                    self.assertNotIn(piece[0], "，。、！？；：）】」』")
                    self.assertNotIn(piece[-1], "（【「『〔［｛([{")

    def test_cjk_sentence_pause_wins_balanced_split(self):
        glyph_w = _atom_horizontal_width(
            _GlyphAtom("今", _RunStyle(family="DejaVu Sans", size=20.0)),
            1.0,
        )
        width = glyph_w * 9.25
        blk = _make_block(
            "今天天气。我们一起去玩吧", size=20, rect=(width, 120)
        )
        layout = block_edit_layout(blk, width, 120)
        bands = layout["bands"]
        self.assertEqual(len(bands), 2)
        first = layout["text"][bands[0]["s"]:bands[0]["e"]]
        self.assertTrue(first.endswith("。"))
        self.assertTrue(
            layout["text"][bands[1]["s"]:bands[1]["e"]].startswith("我们")
        )

    def test_flow_profile_uses_contour_slots_without_overflow(self):
        from ui_qml.block_format_bubble import (
            BubbleBandProfile,
            BubbleShape,
        )
        from ui_qml.typography_rules import TypographyRules

        points = (
            (0.15, 0.15), (0.85, 0.15), (0.85, 0.85), (0.15, 0.85),
        )
        shape = BubbleShape(
            (0.0, 0.0, 1.0, 1.0),
            tuple((x, y, x, y, x, y) for x, y in points),
        )
        profile = BubbleBandProfile(shape)
        rules = TypographyRules(bubble_margin_ratio=0.05)
        bounds = profile.bounds

        horizontal = _make_block("A" * 15, size=20, rect=(240, 200))
        rect = QRectF(0.0, 0.0, 240.0, 200.0)
        with_profile = measure_block_layout(
            horizontal, rect, 20.0, flow_profile=profile, rules=rules
        )
        plain = measure_block_layout(
            horizontal, rect, 20.0, flow_profile=None, rules=rules
        )
        self.assertFalse(with_profile.flow_overflow)
        self.assertTrue(with_profile.fits)
        self.assertGreater(with_profile.height, plain.height)
        self.assertGreaterEqual(
            with_profile.ink.left(),
            rect.left() + bounds.left() * rect.width() - 2.0,
        )
        self.assertLessEqual(
            with_profile.ink.right(),
            rect.left() + bounds.right() * rect.width() + 2.0,
        )
        self.assertGreaterEqual(
            with_profile.ink.top(),
            rect.top() + bounds.top() * rect.height() - 2.0,
        )
        self.assertLessEqual(
            with_profile.ink.bottom(),
            rect.top() + bounds.bottom() * rect.height() + 2.0,
        )

        vertical = _make_block(
            "A" * 18, size=20, rect=(120, 240), vertical=True
        )
        v_rect = QRectF(0.0, 0.0, 120.0, 240.0)
        v_profile = measure_block_layout(
            vertical, v_rect, 20.0, flow_profile=profile, rules=rules
        )
        v_plain = measure_block_layout(
            vertical, v_rect, 20.0, flow_profile=None, rules=rules
        )
        self.assertFalse(v_profile.flow_overflow)
        self.assertTrue(v_profile.fits)
        self.assertGreater(v_profile.width, v_plain.width)
        self.assertGreaterEqual(
            v_profile.ink.left(),
            v_rect.left() + bounds.left() * v_rect.width() - 2.0,
        )
        self.assertLessEqual(
            v_profile.ink.right(),
            v_rect.left() + bounds.right() * v_rect.width() + 2.0,
        )
        self.assertGreaterEqual(
            v_profile.ink.top(),
            v_rect.top() + bounds.top() * v_rect.height() - 2.0,
        )
        self.assertLessEqual(
            v_profile.ink.bottom(),
            v_rect.top() + bounds.bottom() * v_rect.height() + 2.0,
        )

        # Top/Left aligns every row/column to one shared start edge while the
        # longest one stays centered on the contour axis.
        for alignment in (0, 1, 2):
            blk = _make_block(
                "AAAA\nAA\nA", size=20, rect=(240, 200), alignment=alignment
            )
            blk.bubble_shape = shape
            blk.bubble_layout = True
            bands = block_edit_layout(blk, 240.0, 200.0)["bands"]
            self.assertEqual(len(bands), 3)
            if alignment == 0:
                edges = [band["x"] for band in bands]
            elif alignment == 2:
                edges = [band["x"] + band["w"] for band in bands]
            else:
                edges = [band["x"] + band["w"] / 2.0 for band in bands]
            self.assertLess(max(edges) - min(edges), 0.75)

        for vertical_alignment in (0, 1, 2):
            blk = _make_block(
                "AAAA\nAA\nA",
                size=20,
                rect=(240, 200),
                vertical=True,
                alignment=1,
            )
            blk.vertical_alignment = vertical_alignment
            blk.bubble_shape = shape
            blk.bubble_layout = True
            bands = block_edit_layout(blk, 240.0, 200.0)["bands"]
            self.assertEqual(len(bands), 3)
            if vertical_alignment == 0:
                edges = [band["y"] for band in bands]
                longest = max(bands, key=lambda band: band["h"])
                self.assertAlmostEqual(
                    longest["y"] + longest["h"] / 2.0, 100.0, delta=1.0
                )
            elif vertical_alignment == 2:
                edges = [band["y"] + band["h"] for band in bands]
            else:
                edges = [band["y"] + band["h"] / 2.0 for band in bands]
            self.assertLess(max(edges) - min(edges), 0.75)

    def test_quote_normalization_uses_fullwidth_corner_brackets(self) -> None:
        # Half/curly brackets normalize to full-width 「」; vertical layout
        # rotates/aligns them and the halfwidth option compacts them.
        vertical = _make_block(
            "“坐标”和｢佩加索斯｣和『旧友』", vertical=True, rect=(80, 240)
        )
        self.assertEqual(
            block_edit_layout(vertical, 80.0, 240.0)["text"],
            "「坐标」和「佩加索斯」和『旧友』",
        )
        horizontal = _make_block(
            "“坐标”和\"测试\"", vertical=False, rect=(240, 80)
        )
        self.assertEqual(
            block_edit_layout(horizontal, 240.0, 80.0)["text"],
            "「坐标」和「测试」",
        )
        from ui_qml.typography_rules import TypographyRules

        full = _make_block("「坐标」", size=24, vertical=True, rect=(80, 260))
        raw_half = _make_block("｢坐标｣", size=24, vertical=True, rect=(80, 260))
        rect = QRectF(0.0, 0.0, 80.0, 260.0)
        compact = TypographyRules(halfwidth_jp_corner_brackets=True)
        natural = TypographyRules(halfwidth_jp_corner_brackets=False)
        compact_height = measure_block_layout(
            full, rect, 24.0, flow_profile=None, rules=compact
        ).height
        normalized_height = measure_block_layout(
            raw_half, rect, 24.0, flow_profile=None, rules=compact
        ).height
        natural_height = measure_block_layout(
            full, rect, 24.0, flow_profile=None, rules=natural
        ).height
        self.assertAlmostEqual(compact_height, normalized_height, delta=0.05)
        self.assertLess(compact_height, natural_height - 1.0)

    # ── item 5: layout-sourced overflow metrics ──────────────────────────

    def test_measure_block_render_metrics_follows_layout(self):
        short = _make_block("A", size=20, rect=(120, 100))
        overflow, width, height = measure_block_render_metrics(short)
        self.assertFalse(overflow)
        self.assertAlmostEqual(width, 120.0)
        self.assertAlmostEqual(height, 100.0)

        long_text = "\n".join(f"Line {index}" for index in range(30))
        tall = _make_block(long_text, size=16, rect=(120, 40))
        overflow, width, height = measure_block_render_metrics(tall)
        self.assertTrue(overflow)
        self.assertGreater(height, 40.5)
        self.assertGreaterEqual(width, 119.5)

        vertical = _make_block(
            "ABCDEFGHIJKLMNOP", size=20, rect=(40, 30), vertical=True
        )
        overflow, width, height = measure_block_render_metrics(vertical)
        self.assertTrue(overflow)
        self.assertGreater(width, 40.5)

    # ── item 2: missing raster assets degrade like legacy ────────────────

    def test_missing_texture_falls_back_to_plain_glyphs(self):
        asset_dir = Path(tempfile.mkdtemp(prefix="qml_missing_asset_"))
        missing = RasterAssetRef("assets/" + ("c" * 64) + ".png", "missing")
        baseline = _make_block("A", size=28, rect=(80, 60))
        image = QImage(80, 60, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        paint_block_text_image(image, baseline)
        expected = _alpha(image)
        self.assertGreater(int(expected[..., 3].sum()), 0)
        for effects in (
            (TextFillEffect(paint=TexturePaint(missing, "fill", 1.0)),),
            (ImageEffect(missing, mode="foreground"),),
            (ImageEffect(missing, mode="background"),),
        ):
            with self.subTest(effects=effects):
                blk = _make_block(
                    "A", size=28, rect=(80, 60), effects=effects
                )
                test_image = QImage(
                    80, 60, QImage.Format.Format_ARGB32_Premultiplied
                )
                test_image.fill(Qt.GlobalColor.transparent)
                paint_block_text_image(
                    test_image, blk, asset_dir=str(asset_dir)
                )
                actual = _alpha(test_image)
                np.testing.assert_array_equal(actual, expected)

    # ── item 1: effect padding and filter halo ───────────────────────────

    def test_effect_padding_matches_legacy_conservative_extent(self):
        blur = _make_block(
            size=24,
            effects=(
                FilterEffect(
                    "builtin:gaussian_blur", 1, True, {"radius": 6.0}
                ),
            ),
        )
        self.assertAlmostEqual(block_effect_padding(blur), 6.0, places=3)
        noise = _make_block(
            size=24,
            effects=(
                FilterEffect(
                    "builtin:gaussian_blur", 1, True, {"radius": 0.0}
                ),
            ),
        )
        self.assertEqual(block_effect_padding(noise), 0.0)
        stroke = _make_block(
            size=40,
            effects=(
                StrokeEffect(
                    width=0.2,
                    paint=SolidPaint((255, 255, 255)),
                    position="outside",
                ),
            ),
        )
        self.assertAlmostEqual(block_effect_padding(stroke), 5.0, places=3)
        shadow = _make_block(
            size=20,
            effects=(
                ShadowEffect(
                    shadow_type="drop",
                    angle=0.0,
                    distance=0.5,
                    blur=0.25,
                    spread=0.1,
                    paint=SolidPaint((0, 0, 0)),
                ),
            ),
        )
        # 20 * (blur .25 + spread .1 + distance .5) + 2px raster guard
        self.assertAlmostEqual(block_effect_padding(shadow), 19.0, places=3)
        glow = _make_block(
            size=20,
            effects=(
                GlowEffect(
                    glow_type="outer",
                    size=0.25,
                    spread=0.1,
                    paint=SolidPaint((255, 255, 255)),
                ),
            ),
        )
        self.assertAlmostEqual(block_effect_padding(glow), 9.0, places=3)

    def test_padded_surface_keeps_filter_halo_and_coordinates(self):
        effects = (
            FilterEffect("builtin:gaussian_blur", 1, True, {"radius": 6.0}),
        )
        blk = _make_block("H", size=40, rect=(60, 40), effects=effects)
        padding = int(round(block_effect_padding(blk)))
        self.assertEqual(padding, 6)
        plain = QImage(60, 40, QImage.Format.Format_ARGB32_Premultiplied)
        plain.fill(Qt.GlobalColor.transparent)
        paint_block_text_image(plain, blk)
        plain_rgba = _alpha(plain)
        padded = QImage(
            60 + padding * 2,
            40 + padding * 2,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        padded.fill(Qt.GlobalColor.transparent)
        paint_block_text_image(padded, blk, padding=padding)
        padded_rgba = _alpha(padded)
        self.assertGreater(
            int(padded_rgba[..., 3].sum()), int(plain_rgba[..., 3].sum())
        )
        inner = padded_rgba[
            padding:-padding, padding:-padding
        ]
        np.testing.assert_array_equal(inner, plain_rgba)
        # Coordinates stay anchored to the logical block origin.
        noise_effects = (
            FilterEffect("builtin:noise", 1, True, {"amount": 0.8, "seed": 7}),
        )
        noise_blk = _make_block(
            "H", size=30, rect=(60, 40), effects=noise_effects
        )
        noise_plain = QImage(
            60, 40, QImage.Format.Format_ARGB32_Premultiplied
        )
        noise_plain.fill(Qt.GlobalColor.transparent)
        paint_block_text_image(noise_plain, noise_blk)
        padding = 4
        noise_padded = QImage(
            60 + padding * 2,
            40 + padding * 2,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        noise_padded.fill(Qt.GlobalColor.transparent)
        paint_block_text_image(noise_padded, noise_blk, padding=padding)
        np.testing.assert_array_equal(
            _alpha(noise_padded)[padding:-padding, padding:-padding],
            _alpha(noise_plain),
        )

    def test_padding_reaches_beyond_block_rect_for_stroke(self):
        blk = _make_block(
            "H",
            size=40,
            rect=(100, 44),
            effects=(
                StrokeEffect(
                    width=0.5,
                    paint=SolidPaint((255, 0, 0)),
                    position="outside",
                ),
            ),
        )
        padding = int(round(block_effect_padding(blk)))
        self.assertGreater(padding, 0)
        image = QImage(
            100 + padding * 2,
            44 + padding * 2,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)
        paint_block_text_image(image, blk, padding=padding)
        rgba = _alpha(image)
        border = np.concatenate(
            (
                rgba[:padding, :, 3].ravel(),
                rgba[-padding:, :, 3].ravel(),
                rgba[:, :padding, 3].ravel(),
                rgba[:, -padding:, 3].ravel(),
            )
        )
        self.assertGreater(int(border.max()), 0)

    def test_legacy_auto_follow_stroke_color_is_resolved_before_paint(self):
        from utils.config import pcfg
        from utils.fontformat import FontFormat

        ff = FontFormat()
        ff.frgb = [0, 0, 0]
        ff.stroke_color_custom = False
        legacy_stack = TextEffectStack(
            1.0,
            (
                StrokeEffect(
                    width=0.3,
                    paint=SolidPaint((0, 0, 0)),
                    position="outside",
                ),
            ),
        )
        ff.text_effects = legacy_stack
        blk = _make_block(
            "H",
            size=40,
            rect=(100, 50),
            effects=legacy_stack.effects,
        )
        blk.frgb = (0, 0, 0)
        blk.font_format = ff
        previous = pcfg.stroke_auto_follow
        try:
            pcfg.stroke_auto_follow = True
            resolved = _effect_stack_for_block(blk, 40.0)
            self.assertEqual(
                tuple(primary_stroke(resolved).paint.color), (255, 255, 255)
            )
            self.assertEqual(
                tuple(primary_stroke(legacy_stack).paint.color), (0, 0, 0)
            )
            padding = int(round(block_effect_padding(blk)))
            image = QImage(
                100 + padding * 2,
                50 + padding * 2,
                QImage.Format.Format_ARGB32_Premultiplied,
            )
            image.fill(Qt.GlobalColor.transparent)
            paint_block_text_image(image, blk, padding=padding)
            rgba = _alpha(image)
            white_pixels = (
                (rgba[..., 0] > 240)
                & (rgba[..., 1] > 240)
                & (rgba[..., 2] > 240)
                & (rgba[..., 3] > 200)
            )
            self.assertGreater(int(white_pixels.sum()), 0)

            ff.stroke_color_custom = True
            custom = _effect_stack_for_block(blk, 40.0)
            self.assertEqual(
                tuple(primary_stroke(custom).paint.color), (0, 0, 0)
            )

            ff.stroke_color_custom = False
            pcfg.stroke_auto_follow = False
            disabled = _effect_stack_for_block(blk, 40.0)
            self.assertEqual(
                tuple(primary_stroke(disabled).paint.color), (0, 0, 0)
            )
        finally:
            pcfg.stroke_auto_follow = previous

    # ── item 4: ligature parsing/features/tracking fallback ──────────────

    def test_historical_ligature_parse_and_feature_values(self):
        base = _RunStyle(family="DejaVu Sans", size=24.0)
        paragraphs = _parse_rich_text(
            '<span style="font-variant-ligatures: historical-ligatures">fi</span>',
            base,
        )
        self.assertIsNotNone(paragraphs)
        style = paragraphs[0].runs[0].style
        self.assertEqual(style.ligature_historical, "enabled")
        features = dict(_style_feature_values(style))
        self.assertEqual(features.get("hlig"), 1)
        tracked = _RunStyle(
            family="DejaVu Sans", size=24.0, letter_spacing=1.2,
            ligature_historical="enabled",
        )
        self.assertNotIn("hlig", dict(_style_feature_values(tracked)))
        disabled = _parse_rich_text(
            '<span style="font-variant-ligatures: none">fi</span>', base
        )
        disabled_style = disabled[0].runs[0].style
        self.assertEqual(disabled_style.ligature_common, "disabled")
        self.assertEqual(disabled_style.ligature_historical, "disabled")
        historical = _parse_rich_text(
            '<span style="font-variant-ligatures: no-historical-ligatures">fi</span>',
            base,
        )
        self.assertEqual(
            historical[0].runs[0].style.ligature_historical, "disabled"
        )

    def test_ligature_merge_respects_tracking_suppression(self):
        family = "Calibri"
        style = _RunStyle(
            family=family,
            size=40.0,
            ligature_common="default",
            ligature_discretionary="enabled",
        )
        atoms = [_GlyphAtom(char, style) for char in "fi"]
        if not _ligature_substitutes("fi", *_font_key(style, 1.0)):
            self.skipTest("test environment font has no fi ligature")
        merged = _merge_ligature_atoms(atoms, 1.0)
        self.assertEqual([atom.text for atom in merged], ["fi"])
        tracked_style = _RunStyle(
            family=family,
            size=40.0,
            letter_spacing=1.2,
            ligature_common="default",
        )
        tracked_atoms = [_GlyphAtom(char, tracked_style) for char in "fi"]
        tracked = _merge_ligature_atoms(tracked_atoms, 1.0)
        self.assertEqual([atom.text for atom in tracked], ["f", "i"])
        enabled_style = _RunStyle(
            family=family,
            size=40.0,
            letter_spacing=1.2,
            ligature_common="enabled",
        )
        enabled_atoms = [_GlyphAtom(char, enabled_style) for char in "fi"]
        enabled = _merge_ligature_atoms(enabled_atoms, 1.0)
        self.assertEqual([atom.text for atom in enabled], ["fi"])


    # ── item 6: transform stacks and Grid overlay composition ────────────

    def test_transform_stack_forward_inverse_roundtrip(self):
        from types import SimpleNamespace

        from utils.fontformat import (
            GridTextTransform,
            ProjectiveTextTransform,
            TextTransformStack,
        )
        from ui_qml.block_format_transform import compile_block_transform

        grid = GridTextTransform(2, 2, "catmull_rom").normalized()
        points = list(grid.control_points)
        points[4] = (0.62, 0.38)
        stack = TextTransformStack(
            (
                ProjectiveTextTransform(1.1, 0.9, 4.0),
                grid.with_control_points(points),
                ProjectiveTextTransform(rotation_y=30.0, perspective=0.25),
            )
        )
        source_x = np.asarray([40.0, 180.0, 350.0])
        source_y = np.asarray([30.0, 80.0, 170.0])
        for vertical in (False, True):
            with self.subTest(vertical=vertical):
                blk = SimpleNamespace(
                    text_transform=stack, vertical=vertical
                )
                mapper = compile_block_transform(
                    blk, QRectF(10.0, 20.0, 420.0, 160.0)
                )
                self.assertIsNotNone(mapper)
                visual_x, visual_y = mapper.forward_arrays(
                    source_x, source_y
                )
                restored_x, restored_y, valid = mapper.inverse_arrays(
                    visual_x, visual_y
                )
                self.assertTrue(bool(valid.all()))
                np.testing.assert_allclose(
                    restored_x, source_x, atol=2e-2
                )
                np.testing.assert_allclose(
                    restored_y, source_y, atol=2e-2
                )

    def test_grid_overlay_composes_prefix_and_suffix_stages(self):
        from types import SimpleNamespace

        from utils.fontformat import (
            GridTextTransform,
            SineTextTransform,
            TextTransformStack,
        )
        from ui_qml.block_format_transform import (
            compile_grid_overlay,
            grid_mesh_polylines,
            grid_overlay_display_points,
            grid_overlay_mesh,
            grid_overlay_normalized_delta,
            grid_overlay_point_to_output,
        )

        rect = QRectF(0.0, 0.0, 200.0, 120.0)
        grid = GridTextTransform(1, 1).normalized()
        points = ((0.12, 0.02), (0.86, 0.12), (0.14, 0.9), (0.9, 0.98))
        grid = grid.with_control_points(points)
        prefix = SineTextTransform(
            frequency_x=0, frequency_y=2, amplitude_y=0.08
        )
        suffix = SineTextTransform(
            frequency_x=2, frequency_y=0, amplitude_x=0.06
        )
        blk = SimpleNamespace(
            vertical=False,
            text_transform=TextTransformStack((prefix, grid, suffix)),
        )
        overlay = compile_grid_overlay(blk, rect, 1)
        self.assertIsNotNone(overlay)
        self.assertTrue(overlay.target_compiled)
        self.assertEqual(len(overlay.prefix_stages), 1)
        self.assertEqual(len(overlay.suffix_stages), 1)
        display = grid_overlay_display_points(overlay)
        self.assertEqual(len(display), 4)
        width = overlay.target_logical.width()
        height = overlay.target_logical.height()
        for actual, control in zip(display, overlay.transform.control_points):
            local_x = overlay.target_logical.left() + control[0] * width
            local_y = overlay.target_logical.top() + control[1] * height
            fx, fy = overlay.suffix_stages[0].forward_arrays(
                np.asarray([local_x]), np.asarray([local_y])
            )
            self.assertAlmostEqual(actual[0], float(fx[0]) / rect.width(), 5)
            self.assertAlmostEqual(actual[1], float(fy[0]) / rect.height(), 5)
        mesh = grid_overlay_mesh(overlay)
        raw_mesh = grid_mesh_polylines(overlay.transform)
        self.assertEqual(len(mesh), 4)
        self.assertNotEqual(mesh[0][0], raw_mesh[0][0])
        # Dragging maps visual coordinates back through suffix stages.
        source = (80.0, 60.0)
        visual_x, visual_y = overlay.compiled.forward_arrays(
            np.asarray([source[0]]), np.asarray([source[1]])
        )
        output = grid_overlay_point_to_output(
            overlay, float(visual_x[0]), float(visual_y[0])
        )
        self.assertIsNotNone(output)
        back_x, back_y = overlay.suffix_stages[0].forward_arrays(
            np.asarray([output[0]]), np.asarray([output[1]])
        )
        self.assertAlmostEqual(float(back_x[0]), float(visual_x[0]), 4)
        self.assertAlmostEqual(float(back_y[0]), float(visual_y[0]), 4)
        dx, dy = grid_overlay_normalized_delta(overlay, 10.0, -6.0)
        self.assertAlmostEqual(dx, 10.0 / width, 9)
        self.assertAlmostEqual(dy, -6.0 / height, 9)

        # A neutral selected Grid still composes prefix/suffix stages.
        neutral = SimpleNamespace(
            vertical=False,
            text_transform=TextTransformStack(
                (
                    prefix,
                    GridTextTransform(1, 1),
                    suffix,
                )
            ),
        )
        neutral_overlay = compile_grid_overlay(neutral, rect, 1)
        self.assertIsNotNone(neutral_overlay)
        self.assertFalse(neutral_overlay.target_compiled)
        visual_x, visual_y = neutral_overlay.compiled.forward_arrays(
            np.asarray([source[0]]), np.asarray([source[1]])
        )
        output = grid_overlay_point_to_output(
            neutral_overlay, float(visual_x[0]), float(visual_y[0])
        )
        self.assertIsNotNone(output)
        back_x, back_y = neutral_overlay.suffix_stages[0].forward_arrays(
            np.asarray([output[0]]), np.asarray([output[1]])
        )
        self.assertAlmostEqual(float(back_x[0]), float(visual_x[0]), 4)
        self.assertAlmostEqual(float(back_y[0]), float(visual_y[0]), 4)
        neutral_display = grid_overlay_display_points(neutral_overlay)
        self.assertEqual(len(neutral_display), 4)
        self.assertNotEqual(neutral_display, [[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])


if __name__ == "__main__":
    unittest.main()
