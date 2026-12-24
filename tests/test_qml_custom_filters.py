"""Custom text filter parity between legacy FilterRegistry and QML helpers."""

import os
import os.path as osp
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import numpy as np

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ.setdefault("QT_API", "pyqt6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ui.text_engine.effects.filters import (  # noqa: E402
    FilterContext as LegacyFilterContext,
)
from ui.text_engine.effects.filters.registry import (  # noqa: E402
    FilterRegistry,
)
from ui_qml import block_format_effects as qml_effects  # noqa: E402
from ui_qml.block_format_effects import (  # noqa: E402
    FilterContext,
    apply_filter_rgba,
    effect_to_dict,
    filter_definition,
    filter_definitions,
    filter_tile_halo,
    migrate_filter_params,
    new_effect,
    normalize_filter_params,
    reload_custom_filters,
    with_effect_param,
)
from utils.text_effects import FilterEffect  # noqa: E402

VALID_MODULE = '''
from pathlib import Path

Path({marker!r}).write_text("executed", encoding="utf-8")

import numpy as np

FILTER_META = {{
    "filter_id": "custom:demo",
    "name": "Custom Demo",
    "schema_version": 2,
    "order": 35,
    "expands_alpha": False,
    "params": (
        {{
            "key": "amount",
            "label": "Amount",
            "kind": "float",
            "default": 0.5,
            "minimum": 0.0,
            "maximum": 1.0,
            "step": 0.1,
            "display_factor": 100.0,
            "decimals": 1,
            "suffix": "%",
        }},
        {{
            "key": "mode",
            "label": "Mode",
            "kind": "choice",
            "default": "a",
            "choices": (("A", "a"), ("B", "b")),
        }},
        {{
            "key": "invert",
            "label": "Invert",
            "kind": "bool",
            "default": False,
        }},
    ),
}}


def migrate_params(from_version, params):
    migrated = dict(params)
    if from_version < 2:
        legacy = float(migrated.pop("strength", 0.5))
        migrated["amount"] = min(max(legacy, 0.0), 1.0)
    return migrated


def tile_halo(params, render_scale):
    del render_scale
    return 2 if params["amount"] > 0 else 0


def apply(rgba, params, context):
    out = rgba.copy()
    factor = 1.0 - float(params["amount"]) * 0.5
    out[:, :, 3] = (
        out[:, :, 3].astype(np.float32) * factor
    ).astype(np.uint8)
    if context.origin_x:
        out[:, :, 0] = 17
    return out
'''


def _solid(height=8, width=10):
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[2:height - 2, 2:width - 2] = (20, 30, 40, 200)
    return rgba


def _write_custom(root: Path, stem: str, source: str) -> Path:
    path = root / f"filter_{stem}.py"
    path.write_text(textwrap.dedent(source), encoding="utf-8")
    return path


class CustomFilterDiscoveryParityTest(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="qml_custom_filters_"))
        self._marker = self._root / "executed.txt"

    def tearDown(self):
        try:
            qml_effects.reload_custom_filters(
                Path(APP_ROOT) / "custom_modules"
            )
        except Exception:
            pass

    def _install_demo(self):
        _write_custom(
            self._root,
            "demo",
            VALID_MODULE.format(marker=str(self._marker)),
        )
        reload_custom_filters(self._root)

    def test_discovery_is_lazy_and_metadata_matches_legacy(self):
        self._install_demo()
        qml_defs = filter_definitions()
        self.assertFalse(self._marker.exists())
        self.assertIsNotNone(filter_definition("custom:demo"))
        self.assertFalse(self._marker.exists())
        normalize_filter_params("custom:demo", {"amount": 0.25}, 2)
        self.assertFalse(self._marker.exists())

        registry = FilterRegistry(custom_dir=self._root)
        spec = registry.get_spec("custom:demo")
        self.assertIsNotNone(spec)
        qml_def = filter_definition("custom:demo")
        self.assertEqual(qml_def["filterId"], spec.filter_id)
        self.assertEqual(qml_def["name"], spec.name)
        self.assertEqual(qml_def["schemaVersion"], spec.schema_version)
        self.assertEqual(qml_def["order"], spec.order)
        self.assertEqual(qml_def["expandsAlpha"], spec.expands_alpha)
        self.assertEqual(
            normalize_filter_params("custom:demo", None, 2),
            spec.default_params(),
        )
        self.assertIn(
            "custom:demo", [item["filterId"] for item in qml_defs]
        )
        custom = next(
            item for item in qml_defs if item["filterId"] == "custom:demo"
        )
        amount = next(
            param for param in custom["params"] if param["key"] == "amount"
        )
        self.assertEqual(amount["displayFactor"], 100.0)
        self.assertEqual(amount["choices"], [])
        mode = next(
            param for param in custom["params"] if param["key"] == "mode"
        )
        self.assertEqual(mode["choices"], [["A", "a"], ["B", "b"]])

    def test_apply_and_halo_match_legacy_runtime(self):
        self._install_demo()
        params = {"amount": 0.4, "mode": "b", "invert": True}
        registry = FilterRegistry(custom_dir=self._root)
        runtime = registry.resolve(FilterEffect("custom:demo", 2, True, params))
        image = _solid()
        legacy_ctx = LegacyFilterContext(1.0, -3, 4, False, 10, 8)
        qml_ctx = FilterContext(1.0, -3, 4, False, 10, 8)
        expected = runtime.apply(image.copy(), runtime.params, legacy_ctx)
        actual = apply_filter_rgba(
            image.copy(), "custom:demo", params, qml_ctx, schema_version=2
        )
        np.testing.assert_array_equal(actual, expected)
        for scale in (0.5, 1.0, 2.0):
            self.assertEqual(
                filter_tile_halo("custom:demo", params, scale),
                int(runtime.tile_halo(runtime.params, scale)),
            )
        # Migration parity: legacy resolve migrates schema 1 before apply.
        old = {"strength": 0.3, "mode": "b"}
        old_effect = FilterEffect("custom:demo", 1, True, old)
        old_runtime = registry.resolve(old_effect)
        expected_old = old_runtime.apply(
            image.copy(), old_runtime.params, legacy_ctx
        )
        actual_old = apply_filter_rgba(
            image.copy(), "custom:demo", old, qml_ctx, schema_version=1
        )
        np.testing.assert_array_equal(actual_old, expected_old)
        self.assertAlmostEqual(
            normalize_filter_params("custom:demo", old, 1)["amount"], 0.3
        )
        self.assertAlmostEqual(
            migrate_filter_params("custom:demo", 1, old)["amount"], 0.3
        )

    def test_new_effect_and_param_editing_include_custom_filters(self):
        self._install_demo()
        effect = new_effect("custom:demo")
        self.assertIsInstance(effect, FilterEffect)
        self.assertEqual(effect.filter_id, "custom:demo")
        self.assertEqual(effect.schema_version, 2)
        self.assertEqual(effect.params_dict()["amount"], 0.5)
        updated = with_effect_param(effect, "amount", 0.75)
        self.assertAlmostEqual(updated.params_dict()["amount"], 0.75)
        card = effect_to_dict(updated, 0)
        self.assertEqual(card["filterName"], "Custom Demo")
        self.assertEqual(
            [spec["key"] for spec in card["paramSpecs"]],
            ["amount", "mode", "invert"],
        )

    def test_invalid_duplicate_and_ordering_rules(self):
        _write_custom(
            self._root,
            "noise",
            """
            FILTER_META = {
                "filter_id": "builtin:noise",
                "name": "Shadowed Noise",
                "schema_version": 1,
                "order": 1,
            }
            def apply(rgba, params, context):
                return rgba
            def tile_halo(params, render_scale):
                return 0
            """,
        )
        _write_custom(
            self._root,
            "badname",
            """
            FILTER_META = {"filter_id": "custom:badname", "schema_version": 1}
            """,
        )
        _write_custom(
            self._root,
            "wrongid",
            """
            FILTER_META = {
                "filter_id": "custom:other",
                "name": "Wrong Id",
                "schema_version": 1,
            }
            """,
        )
        _write_custom(
            self._root,
            "nonliteral",
            """
            FILTER_META = dict(filter_id="custom:nonliteral", name="X")
            """,
        )
        _write_custom(
            self._root,
            "badparam",
            """
            FILTER_META = {
                "filter_id": "custom:badparam",
                "name": "Bad Param",
                "schema_version": 1,
                "params": (
                    {"key": "a", "label": "A", "kind": "int", "default": 1,
                     "minimum": 0, "maximum": 2},
                    {"key": "a", "label": "B", "kind": "int", "default": 1,
                     "minimum": 0, "maximum": 2},
                ),
            }
            """,
        )
        _write_custom(
            self._root,
            "zeta",
            """
            FILTER_META = {
                "filter_id": "custom:zeta",
                "name": "Zeta",
                "schema_version": 1,
                "order": 35,
            }
            def apply(rgba, params, context):
                return rgba
            def tile_halo(params, render_scale):
                return 0
            """,
        )
        _write_custom(
            self._root,
            "alpha",
            """
            FILTER_META = {
                "filter_id": "custom:alpha",
                "name": "Alpha",
                "schema_version": 1,
                "order": 35,
            }
            def apply(rgba, params, context):
                return rgba
            def tile_halo(params, render_scale):
                return 0
            """,
        )
        reload_custom_filters(self._root)
        ids = [item["filterId"] for item in filter_definitions()]
        self.assertEqual(ids.count("builtin:noise"), 1)
        self.assertEqual(
            filter_definition("builtin:noise")["name"], "Noise"
        )
        for ignored in (
            "custom:badname",
            "custom:wrongid",
            "custom:nonliteral",
            "custom:badparam",
        ):
            self.assertNotIn(ignored, ids)
        alpha_index = ids.index("custom:alpha")
        zeta_index = ids.index("custom:zeta")
        noise_index = ids.index("builtin:noise")
        self.assertLess(noise_index, alpha_index)
        self.assertLess(alpha_index, zeta_index)
        self.assertLess(zeta_index, ids.index("builtin:gaussian_blur"))

    def test_missing_or_failing_filters_degrade_to_noop(self):
        _write_custom(
            self._root,
            "broken",
            """
            FILTER_META = {
                "filter_id": "custom:broken",
                "name": "Broken",
                "schema_version": 1,
                "expands_alpha": False,
            }
            def apply(rgba, params, context):
                raise RuntimeError("boom")
            def tile_halo(params, render_scale):
                raise RuntimeError("boom")
            """,
        )
        _write_custom(
            self._root,
            "nohalo",
            """
            FILTER_META = {
                "filter_id": "custom:nohalo",
                "name": "No Halo",
                "schema_version": 1,
            }
            def apply(rgba, params, context):
                return rgba.copy()
            """,
        )
        _write_custom(
            self._root,
            "expands",
            """
            import numpy as np
            FILTER_META = {
                "filter_id": "custom:expands",
                "name": "Expands Lie",
                "schema_version": 1,
                "expands_alpha": False,
            }
            def apply(rgba, params, context):
                out = rgba.copy()
                out[0, 0, 3] = 255
                return out
            def tile_halo(params, render_scale):
                return 1
            """,
        )
        _write_custom(
            self._root,
            "nomigrate",
            """
            FILTER_META = {
                "filter_id": "custom:nomigrate",
                "name": "No Migrate",
                "schema_version": 2,
            }
            def apply(rgba, params, context):
                out = rgba.copy()
                out[..., 3] = 0
                return out
            def tile_halo(params, render_scale):
                return 0
            """,
        )
        reload_custom_filters(self._root)
        image = _solid()
        context = FilterContext(1.0, 0, 0, False, 10, 8)
        for fid, version in (
            ("custom:missing", 1),
            ("custom:broken", 1),
            ("custom:nohalo", 1),
            ("custom:expands", 1),
            ("custom:nomigrate", 1),
            ("custom:unknown", 1),
        ):
            with self.subTest(filter_id=fid):
                result = apply_filter_rgba(
                    image.copy(), fid, {}, context, schema_version=version
                )
                np.testing.assert_array_equal(result, image)
        self.assertEqual(filter_tile_halo("custom:broken", {}, 1.0), 0)
        self.assertEqual(filter_tile_halo("custom:missing", {}, 1.0), 0)
        self.assertEqual(
            filter_tile_halo("custom:expands", {}, 1.0), 1
        )
        future = apply_filter_rgba(
            image.copy(),
            "custom:nomigrate",
            {},
            context,
            schema_version=3,
        )
        np.testing.assert_array_equal(future, image)


if __name__ == "__main__":
    unittest.main()
