"""Contracts for the built-in Ink Brush text filter (legacy + QML parity)."""

import os
import os.path as osp
import sys
import unittest

import numpy as np

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ.setdefault("QT_API", "pyqt6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ui.text_engine.effects.filters import (  # noqa: E402
    FilterContext,
    get_filter_registry,
)
from ui_qml.block_format_effects import (  # noqa: E402
    FILTER_DEFINITIONS,
    FilterContext as QmlFilterContext,
    apply_filter_rgba,
    effect_to_dict,
    filter_definitions,
    filter_tile_halo,
    new_effect,
    normalize_filter_params,
    resolve_filter_id,
    with_effect_param,
)
from utils.text_effects import FilterEffect  # noqa: E402

FILTER_ID = "builtin:ink_brush"
DEFAULTS = {
    "start_density": 0.05,
    "end_density": 0.25,
    "angle": 90.0,
    "size": 2.0,
    "streak": 0.6,
    "streak_angle": 0.0,
    "seed": 0,
}


def _solid_rect(height=240, width=240, inset=20, value=255):
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[inset:height - inset, inset:width - inset] = (20, 30, 40, value)
    return rgba


def _pattern(height=200, width=220):
    alpha = np.zeros((height, width), dtype=np.uint8)
    alpha[20:height - 20, width // 3:width // 2] = 255
    alpha[height // 2:height // 2 + 18, 16:width - 16] = 255
    alpha[height // 4:3 * height // 4, width // 5:width // 5 + 22] = 255
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[:, :, 3] = alpha
    rgba[:, :, :3][alpha > 0] = (20, 30, 40)
    return rgba


def _eroded_fraction(source, result, rows):
    ink = source[rows, :, 3] > 0
    gone = ink & (result[rows, :, 3] == 0)
    return float(gone.sum()) / max(int(ink.sum()), 1)


class InkBrushAlgorithmTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = get_filter_registry()
        cls.spec = cls.registry.get_spec(FILTER_ID)
        cls.runtime = cls.registry.resolve(
            FilterEffect(FILTER_ID, schema_version=cls.spec.schema_version)
        )

    def _apply(self, image, params, context):
        return self.runtime.apply(image.copy(), params, context)

    def test_metadata_defaults_and_neutral_halo(self):
        self.assertIsNotNone(self.spec)
        self.assertEqual(self.spec.name, "Ink Brush")
        self.assertEqual(self.spec.order, 70)
        self.assertEqual(self.spec.schema_version, 2)
        self.assertFalse(self.spec.expands_alpha)
        self.assertEqual(self.spec.default_params(), DEFAULTS)
        self.assertEqual(
            self.runtime.params, self.spec.normalize_params(DEFAULTS)
        )
        neutral = dict(
            self.runtime.params, start_density=0.0, end_density=0.0
        )
        self.assertEqual(self.runtime.tile_halo(neutral, 1.0), 0)
        self.assertGreater(self.runtime.tile_halo(self.runtime.params, 1.0), 0)
        self.assertGreater(
            self.runtime.tile_halo(self.runtime.params, 2.0),
            self.runtime.tile_halo(self.runtime.params, 1.0),
        )

    def test_zero_density_is_identity(self):
        image = _pattern()
        params = dict(
            self.runtime.params, start_density=0.0, end_density=0.0
        )
        result = self.runtime.apply(
            image, params, FilterContext(1.0, 0, 0, False, 220, 200)
        )
        self.assertIs(result, image)

    def test_full_density_erases_the_ink(self):
        image = _solid_rect(height=200, width=200, inset=10)
        params = dict(
            self.runtime.params, start_density=1.0, end_density=1.0
        )
        result = self._apply(
            image, params, FilterContext(1.0, 0, 0, False, 200, 200)
        )
        self.assertEqual(int(np.count_nonzero(result[:, :, 3])), 0)

    def test_density_interpolates_linearly_along_direction(self):
        image = _solid_rect(height=300, width=120, inset=20)
        params = dict(
            self.runtime.params, start_density=0.10, end_density=0.50,
            angle=90.0, size=2.0,
        )
        result = self._apply(
            image, params, FilterContext(1.0, 0, 0, False, 120, 300)
        )
        center = slice(55, 65)
        bands = (slice(35, 65), slice(135, 165), slice(235, 265))
        fractions = [_eroded_fraction(image, result, band) for band in bands]
        self.assertLess(fractions[0], fractions[1])
        self.assertLess(fractions[1], fractions[2])
        for fraction, expected in zip(fractions, (0.15, 0.30, 0.45)):
            self.assertAlmostEqual(fraction, expected, delta=0.10)
        self.assertGreater(
            int(np.count_nonzero(result[40:260, center, 3] == 0)), 0
        )

    def test_uniform_density_matches_hole_fraction(self):
        image = _solid_rect(height=240, width=240, inset=20)
        params = dict(
            self.runtime.params, start_density=0.4, end_density=0.4,
            angle=90.0, size=2.0, streak=0.6,
        )
        result = self._apply(
            image, params, FilterContext(1.0, 0, 0, False, 240, 240)
        )
        holes = result[60:180, 60:180, 3] == 0
        self.assertAlmostEqual(float(holes.mean()), 0.4, delta=0.06)

    def test_streak_direction_rotates_anisotropy(self):
        image = _solid_rect(height=240, width=240, inset=20)
        params = dict(
            self.runtime.params, start_density=0.4, end_density=0.4,
            angle=90.0, size=2.0, streak=0.9,
        )

        def correlations(streak_angle):
            result = self._apply(
                image,
                dict(params, streak_angle=streak_angle),
                FilterContext(1.0, 0, 0, False, 240, 240),
            )
            holes = (result[60:180, 60:180, 3] == 0).astype(np.float32)
            return (
                float((holes[:, 1:] * holes[:, :-1]).mean()),
                float((holes[1:, :] * holes[:-1, :]).mean()),
            )

        horizontal, vertical = correlations(0.0)
        self.assertGreater(horizontal, vertical)
        rotated_horizontal, rotated_vertical = correlations(90.0)
        self.assertGreater(rotated_vertical, rotated_horizontal)

    def test_schema_one_density_and_variation_migrate_to_endpoints(self):
        effect = FilterEffect(
            FILTER_ID, schema_version=1,
            params={"density": 1.0, "variation": 0.5, "opaque": "kept"},
        )
        runtime = self.registry.resolve(effect)
        self.assertAlmostEqual(runtime.params["start_density"], 0.3)
        self.assertAlmostEqual(runtime.params["end_density"], 0.6)
        self.assertEqual(effect.params_dict()["opaque"], "kept")

    def test_alpha_contract_and_determinism(self):
        image = _pattern()
        context = FilterContext(1.0, -7, 5, False, 220, 200)
        first = self.runtime.apply(
            image.copy(), self.runtime.params, context
        )
        second = self.runtime.apply(
            image.copy(), self.runtime.params, context
        )
        np.testing.assert_array_equal(first, second)
        self.assertEqual(first.shape, image.shape)
        self.assertEqual(first.dtype, image.dtype)
        self.assertTrue(first.flags.c_contiguous)
        self.assertFalse(np.any(first[:, :, 3] > image[:, :, 3]))
        np.testing.assert_array_equal(first[:, :, :3], image[:, :, :3])
        empty = image[:, :, 3] == 0
        self.assertTrue(np.all(first[:, :, 3][empty] == 0))

    def test_density_gradient_follows_direction(self):
        image = _solid_rect()
        params = dict(
            self.runtime.params, start_density=0.15, end_density=0.75
        )
        top = slice(20, 80)
        bottom = slice(160, 220)

        down = self._apply(
            image, dict(params, angle=90.0),
            FilterContext(1.0, 0, 0, False, 240, 240),
        )
        up = self._apply(
            image, dict(params, angle=270.0),
            FilterContext(1.0, 0, 0, False, 240, 240),
        )

        self.assertGreater(
            _eroded_fraction(image, down, bottom),
            _eroded_fraction(image, down, top),
        )
        self.assertGreater(
            _eroded_fraction(image, up, top),
            _eroded_fraction(image, up, bottom),
        )

    def test_tiles_match_full_surface_at_one_and_two_x(self):
        params = dict(
            self.runtime.params, start_density=0.1, end_density=0.45
        )
        for scale in (1.0, 2.0):
            with self.subTest(scale=scale):
                height = int(200 * scale)
                width = int(220 * scale)
                source = _pattern(height, width)
                halo = self.runtime.tile_halo(params, scale)
                full = self.runtime.apply(
                    source.copy(), params,
                    FilterContext(scale, 0, 0, False, 220, 200),
                )
                for top in range(0, height, 56):
                    for left in range(0, width, 56):
                        bottom = min(top + 56, height)
                        right = min(left + 56, width)
                        crop_top = max(0, top - halo)
                        crop_left = max(0, left - halo)
                        crop_bottom = min(height, bottom + halo)
                        crop_right = min(width, right + halo)
                        crop = source[
                            crop_top:crop_bottom, crop_left:crop_right
                        ].copy()
                        filtered = self.runtime.apply(
                            crop, params,
                            FilterContext(
                                scale, crop_left, crop_top, False, 220, 200
                            ),
                        )
                        core = filtered[
                            top - crop_top:bottom - crop_top,
                            left - crop_left:right - crop_left,
                        ]
                        np.testing.assert_array_equal(
                            core, full[top:bottom, left:right]
                        )

    def test_invalid_active_params_use_declared_defaults(self):
        effect = FilterEffect(
            FILTER_ID, schema_version=2,
            params={"start_density": 9.0, "opaque_future": "preserved"},
        )
        runtime = self.registry.resolve(effect)
        self.assertEqual(
            runtime.params["start_density"], DEFAULTS["start_density"]
        )
        self.assertEqual(
            effect.params_dict()["opaque_future"], "preserved"
        )


class InkBrushQmlParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = get_filter_registry()
        cls.spec = cls.registry.get_spec(FILTER_ID)
        cls.runtime = cls.registry.resolve(
            FilterEffect(FILTER_ID, schema_version=cls.spec.schema_version)
        )

    def test_qml_metadata_and_aliases_match_legacy(self):
        definition = FILTER_DEFINITIONS[FILTER_ID]
        self.assertEqual(definition["name"], self.spec.name)
        self.assertEqual(
            definition["schemaVersion"], self.spec.schema_version
        )
        self.assertEqual(definition["order"], self.spec.order)
        self.assertEqual(definition["expandsAlpha"], self.spec.expands_alpha)
        qml_defaults = normalize_filter_params(FILTER_ID, None, 2)
        self.assertEqual(qml_defaults, self.spec.default_params())
        for alias in ("ink_brush", "inkbrush", "ink-brush", "filter:ink_brush"):
            self.assertEqual(resolve_filter_id(alias), FILTER_ID)
        definitions = filter_definitions()
        ids = [item["filterId"] for item in definitions]
        self.assertIn(FILTER_ID, ids)
        self.assertEqual(ids[-1], FILTER_ID)

    def test_qml_apply_matches_legacy_bytes_and_halo(self):
        image = _pattern()
        params = dict(
            DEFAULTS,
            start_density=0.1,
            end_density=0.45,
            streak_angle=37.0,
            seed=1234,
        )
        legacy_context = FilterContext(1.0, -7, 5, False, 220, 200)
        qml_context = QmlFilterContext(1.0, -7, 5, False, 220, 200)
        expected = self.runtime.apply(image.copy(), params, legacy_context)
        actual = apply_filter_rgba(
            image.copy(), "inkbrush", params, qml_context, schema_version=2
        )
        np.testing.assert_array_equal(actual, expected)
        for scale in (1.0, 2.0):
            self.assertEqual(
                filter_tile_halo(FILTER_ID, params, scale),
                int(self.runtime.tile_halo(params, scale)),
            )
        self.assertEqual(
            filter_tile_halo(
                FILTER_ID,
                dict(DEFAULTS, start_density=0.0, end_density=0.0),
                1.0,
            ),
            0,
        )

    def test_qml_schema_migration_matches_legacy(self):
        old_params = {"density": 1.0, "variation": 0.5, "opaque": "kept"}
        legacy_effect = FilterEffect(
            FILTER_ID, schema_version=1, params=old_params
        )
        legacy_params = self.registry.resolve(legacy_effect).params
        qml_params = normalize_filter_params(FILTER_ID, old_params, 1)
        self.assertEqual(qml_params, dict(legacy_params))
        card = effect_to_dict(legacy_effect, 0)
        self.assertAlmostEqual(card["params"]["start_density"], 0.3)
        self.assertAlmostEqual(card["params"]["end_density"], 0.6)
        updated = with_effect_param(legacy_effect, "start_density", 0.4)
        self.assertEqual(updated.schema_version, 2)
        self.assertAlmostEqual(updated.params_dict()["start_density"], 0.4)
        self.assertAlmostEqual(updated.params_dict()["end_density"], 0.6)

    def test_qml_new_effect_uses_current_schema_and_defaults(self):
        for alias in (FILTER_ID, "ink_brush", "inkbrush"):
            effect = new_effect(alias)
            self.assertIsInstance(effect, FilterEffect)
            self.assertEqual(effect.filter_id, FILTER_ID)
            self.assertEqual(effect.schema_version, 2)
            self.assertEqual(effect.params_dict(), DEFAULTS)

    def test_qml_invalid_params_and_future_schema_degrade(self):
        active = normalize_filter_params(
            FILTER_ID, {"start_density": 9.0, "seed": -1}, 2
        )
        self.assertEqual(active["start_density"], DEFAULTS["start_density"])
        self.assertEqual(active["seed"], DEFAULTS["seed"])
        image = _pattern()
        context = QmlFilterContext(1.0, 0, 0, False, 220, 200)
        future = apply_filter_rgba(
            image.copy(), FILTER_ID, DEFAULTS, context, schema_version=3
        )
        np.testing.assert_array_equal(future, image)


class InkBrushLegacyRendererTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from qtpy.QtCore import QRectF
        from qtpy.QtGui import QColor, QImage, QPainter
        from qtpy.QtWidgets import QApplication, QGraphicsScene

        cls.QRectF = QRectF
        cls.QColor, cls.QImage, cls.QPainter = QColor, QImage, QPainter
        cls.app = QApplication.instance() or QApplication([])
        cls.scene = QGraphicsScene()

    def setUp(self):
        self.scene.clear()

    def _new_item(self, effects):
        from ui.textitem import TextBlkItem
        from utils.text_effects import TextEffectStack
        from utils.textblock import TextBlock

        blk = TextBlock(xyxy=[100, 100, 400, 220], translation="测试文字")
        blk._bounding_rect = [100, 100, 400, 220]
        blk.fontformat.font_size = 60
        blk.fontformat.frgb = [255, 255, 255]
        item = TextBlkItem(blk=blk, idx=0)
        self.scene.addItem(item)
        blk.fontformat.text_effects = TextEffectStack(effects=tuple(effects))
        item.repaint_background()
        return item, blk

    def _scene_bytes(self, item):
        image = self.QImage(
            600, 400, self.QImage.Format.Format_ARGB32_Premultiplied
        )
        image.fill(self.QColor(255, 255, 255))
        painter = self.QPainter(image)
        try:
            self.scene.render(painter, target=self.QRectF(0, 0, 600, 400))
        finally:
            painter.end()
        return bytes(image.constBits().asarray(image.sizeInBytes()))

    def test_renderer_renders_and_edits_ink_brush_params(self):
        from ui.text_engine.effects.edit_session import TextEffectEditSession
        from utils.fontformat import FontFormat
        from utils.text_effects import TextEffectStack

        baseline_item, _ = self._new_item(())
        baseline = self._scene_bytes(baseline_item)
        effect = FilterEffect(
            FILTER_ID, schema_version=2, params=dict(DEFAULTS)
        )
        item, blk = self._new_item((effect,))
        pm = item.effect_renderer.background_pixmap
        self.assertIsNotNone(pm)
        self.assertFalse(pm.isNull())
        filtered = self._scene_bytes(item)
        self.assertNotEqual(filtered, baseline)

        stack = TextEffectStack(effects=(effect,))
        edited = TextEffectEditSession._with_value(
            stack, 0, "param:start_density", 0.5
        )
        self.assertAlmostEqual(
            edited.effects[0].params_dict()["start_density"], 0.5
        )
        payload = FontFormat(
            text_effects={"effects": [edited.effects[0].to_serializable_dict()]}
        ).to_serializable_dict()
        restored = FontFormat(**payload)
        restored_effect = restored.text_effects[0]
        self.assertIsInstance(restored_effect, FilterEffect)
        self.assertEqual(restored_effect.filter_id, FILTER_ID)
        self.assertEqual(restored_effect.schema_version, 2)
        self.assertAlmostEqual(
            restored_effect.params_dict()["start_density"], 0.5
        )


if __name__ == "__main__":
    unittest.main()
