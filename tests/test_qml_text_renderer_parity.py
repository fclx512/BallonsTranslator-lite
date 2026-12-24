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
        _GlyphAtom,
        _RunStyle,
        _flow_bounds,
        _font_key,
        _ligature_substitutes,
        _merge_ligature_atoms,
        _parse_rich_text,
        _style_feature_values,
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
