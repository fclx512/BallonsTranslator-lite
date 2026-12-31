"""Pure helpers to inspect/edit legacy ``TextEffectStack`` values from QML."""

from __future__ import annotations

import ast
import importlib.util
import logging
import math
import re
import sys
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable, Mapping

from utils.ink_brush import (
    apply as _ink_brush_erode,
    tile_halo as _ink_brush_halo,
)
from utils.raster_assets import RasterAssetRef, coerce_raster_asset_ref
from utils.text_effects import (
    TEXT_EFFECT_BLEND_MODES,
    FilterEffect,
    GlowEffect,
    GradientStop,
    HollowEffect,
    ImageEffect,
    ImageGenerationRecipe,
    LinearGradientPaint,
    ShadowEffect,
    SolidPaint,
    StrokeEffect,
    TextEffect,
    TextFillEffect,
    TexturePaint,
    UnknownEffect,
    effect_paint_fallback_color,
)

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# ── Built-in deterministic filter metadata (mirrors legacy FILTER_META) ────

FILTER_DEFINITIONS: dict[str, dict] = {
    "builtin:noise": {
        "filterId": "builtin:noise",
        "name": "Noise",
        "schemaVersion": 1,
        "order": 10,
        "expandsAlpha": False,
        "params": (
            {
                "key": "amount", "label": "Amount", "kind": "float",
                "default": 0.2, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "mode", "label": "Color", "kind": "choice",
                "default": "monochrome",
                "choices": (("Monochrome", "monochrome"), ("Color", "color")),
            },
            {
                "key": "seed", "label": "Seed", "kind": "int",
                "default": 0, "minimum": 0, "maximum": 2147483647,
                "step": 1,
            },
        ),
    },
    "builtin:grain": {
        "filterId": "builtin:grain",
        "name": "Grain",
        "schemaVersion": 1,
        "order": 20,
        "expandsAlpha": False,
        "params": (
            {
                "key": "amount", "label": "Amount", "kind": "float",
                "default": 0.25, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "size", "label": "Size", "kind": "float",
                "default": 2.0, "minimum": 0.25, "maximum": 8.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "seed", "label": "Seed", "kind": "int",
                "default": 0, "minimum": 0, "maximum": 2147483647,
                "step": 1,
            },
        ),
    },
    "builtin:gaussian_blur": {
        "filterId": "builtin:gaussian_blur",
        "name": "Gaussian Blur",
        "schemaVersion": 1,
        "order": 40,
        "expandsAlpha": True,
        "params": (
            {
                "key": "radius", "label": "Radius", "kind": "float",
                "default": 2.0, "minimum": 0.0, "maximum": 32.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
        ),
    },
    "builtin:bloom": {
        "filterId": "builtin:bloom",
        "name": "Bloom",
        "schemaVersion": 1,
        "order": 50,
        "expandsAlpha": True,
        "params": (
            {
                "key": "threshold", "label": "Threshold", "kind": "float",
                "default": 0.6, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "radius", "label": "Radius", "kind": "float",
                "default": 6.0, "minimum": 0.0, "maximum": 32.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "intensity", "label": "Intensity", "kind": "float",
                "default": 0.8, "minimum": 0.0, "maximum": 3.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
        ),
    },
    "builtin:glitch": {
        "filterId": "builtin:glitch",
        "name": "Glitch",
        "schemaVersion": 1,
        "order": 60,
        "expandsAlpha": True,
        "params": (
            {
                "key": "shift", "label": "Shift", "kind": "float",
                "default": 6.0, "minimum": 0.0, "maximum": 64.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "block_size", "label": "Block Size", "kind": "float",
                "default": 8.0, "minimum": 1.0, "maximum": 64.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "activity", "label": "Activity", "kind": "float",
                "default": 0.25, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "rgb_split", "label": "RGB Split", "kind": "float",
                "default": 2.0, "minimum": 0.0, "maximum": 32.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "seed", "label": "Seed", "kind": "int",
                "default": 0, "minimum": 0, "maximum": 2147483647,
                "step": 1,
            },
        ),
    },
    "builtin:ink_brush": {
        "filterId": "builtin:ink_brush",
        "name": "Ink Brush",
        "schemaVersion": 2,
        "order": 70,
        "expandsAlpha": False,
        "params": (
            {
                "key": "start_density", "label": "Start Density", "kind": "float",
                "default": 0.05, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "end_density", "label": "End Density", "kind": "float",
                "default": 0.25, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "angle", "label": "Gradient Direction", "kind": "float",
                "default": 90.0, "minimum": 0.0, "maximum": 360.0,
                "step": 1.0, "decimals": 0, "suffix": "\u00b0",
            },
            {
                "key": "size", "label": "Grain Size", "kind": "float",
                "default": 2.0, "minimum": 0.5, "maximum": 12.0,
                "step": 0.1, "decimals": 1, "suffix": " px",
            },
            {
                "key": "streak", "label": "Streak", "kind": "float",
                "default": 0.6, "minimum": 0.0, "maximum": 1.0,
                "step": 1.0, "displayFactor": 100.0, "decimals": 1,
                "suffix": "%",
            },
            {
                "key": "streak_angle", "label": "Streak Direction",
                "kind": "float",
                "default": 0.0, "minimum": 0.0, "maximum": 360.0,
                "step": 1.0, "decimals": 0, "suffix": "\u00b0",
            },
            {
                "key": "seed", "label": "Seed", "kind": "int",
                "default": 0, "minimum": 0, "maximum": 2147483647,
                "step": 1,
            },
        ),
    },
}

_FILTER_ALIASES = {
    "noise": "builtin:noise",
    "grain": "builtin:grain",
    "gaussian_blur": "builtin:gaussian_blur",
    "gaussianblur": "builtin:gaussian_blur",
    "blur": "builtin:gaussian_blur",
    "bloom": "builtin:bloom",
    "glitch": "builtin:glitch",
    "ink_brush": "builtin:ink_brush",
    "inkbrush": "builtin:ink_brush",
    "ink-brush": "builtin:ink_brush",
}


def _migrate_ink_brush_params(from_version: int, params: Mapping) -> dict:
    migrated = {
        key: value for key, value in params.items()
        if key not in ("density", "variation")
    }
    if from_version < 2:
        try:
            density = min(max(float(params.get("density", 0.5)), 0.0), 1.0)
            variation = min(max(float(params.get("variation", 0.7)), 0.0), 1.0)
        except (TypeError, ValueError):
            density, variation = 0.5, 0.7
        migrated["start_density"] = 0.6 * density * (1.0 - variation)
        migrated["end_density"] = 0.6 * density
    return migrated


_FILTER_MIGRATIONS = {
    "builtin:ink_brush": _migrate_ink_brush_params,
}

# ── Custom filter discovery (mirrors legacy FilterRegistry) ────────────────

LOGGER = logging.getLogger(__name__)
CUSTOM_FILTER_DIR = Path(__file__).resolve().parent.parent / "custom_modules"
_TEXT_TRANSFORM_PRECISION = 6
_PARAM_KINDS = frozenset(("float", "int", "bool", "choice"))
_FILTER_HALO_MAX_PIXELS = 512
_PARAM_WARNING_LIMIT = 64


class FilterMetadataError(ValueError):
    """Raised when a filter's static FILTER_META contract is invalid."""


class FilterUnavailableError(RuntimeError):
    """Raised when an active custom filter cannot safely be loaded."""


@dataclass(frozen=True)
class _CustomFilterSpec:
    filter_id: str
    definition: dict
    source_path: Path
    resolved_source_path: Path
    source_signature: tuple[int, int, int, int]


_CUSTOM_LOCK = threading.RLock()
_CUSTOM_SPECS: tuple[_CustomFilterSpec, ...] | None = None
_CUSTOM_SNAPSHOT_ROOT: Path | None = None
_CUSTOM_BY_ID: dict[str, _CustomFilterSpec] = {}
_CUSTOM_MODULES: dict[str, object] = {}
_CUSTOM_FAILURES: dict[str, Exception] = {}
_CUSTOM_PARAM_WARNINGS: set[tuple[str, int, str]] = set()


def reload_custom_filters(custom_dir=None) -> None:
    """Reset the restart-scoped custom filter snapshot and load caches."""
    global CUSTOM_FILTER_DIR, _CUSTOM_SPECS, _CUSTOM_SNAPSHOT_ROOT
    global _CUSTOM_BY_ID
    with _CUSTOM_LOCK:
        if custom_dir is not None:
            CUSTOM_FILTER_DIR = Path(custom_dir)
        _CUSTOM_SPECS = None
        _CUSTOM_SNAPSHOT_ROOT = None
        _CUSTOM_BY_ID = {}
        _CUSTOM_MODULES.clear()
        _CUSTOM_FAILURES.clear()
        _CUSTOM_PARAM_WARNINGS.clear()


def _source_signature(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _literal_filter_meta(path: Path) -> Mapping:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeError) as error:
        raise FilterMetadataError(f"cannot parse {path.name}: {error}") from error
    values = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            if any(
                isinstance(target, ast.Name) and target.id == "FILTER_META"
                for target in node.targets
            ):
                values.append(node.value)
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "FILTER_META"
        ):
            values.append(node.value)
    if len(values) != 1:
        raise FilterMetadataError(
            f"{path.name} must define one literal FILTER_META"
        )
    try:
        meta = ast.literal_eval(values[0])
    except (TypeError, ValueError) as error:
        raise FilterMetadataError(
            f"{path.name} FILTER_META must be a literal mapping"
        ) from error
    if not isinstance(meta, Mapping):
        raise FilterMetadataError(f"{path.name} FILTER_META must be a mapping")
    return meta


def _meta_scalar(value: object, label: str):
    if not isinstance(value, (bool, int, float, str, type(None))):
        raise FilterMetadataError(f"{label} must be a JSON scalar")
    if isinstance(value, float) and not math.isfinite(value):
        raise FilterMetadataError(f"{label} must be finite")
    return value


def _meta_finite_number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FilterMetadataError(f"{label} must be numeric")
    try:
        number = float(value)
    except OverflowError as error:
        raise FilterMetadataError(
            f"{label} is outside the numeric range"
        ) from error
    if not math.isfinite(number):
        raise FilterMetadataError(f"{label} must be finite")
    return number


def _validate_param_default(spec: Mapping, value: object):
    kind = spec["kind"]
    label = spec["label"]
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{label} must be true or false")
        return value
    if kind == "choice":
        if not any(value == candidate for _name, candidate in spec["choices"]):
            raise ValueError(f"{label} has an unsupported choice")
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be numeric")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite")
    minimum = spec.get("minimum")
    maximum = spec.get("maximum")
    if minimum is not None and number < minimum:
        raise ValueError(f"{label} is below its minimum")
    if maximum is not None and number > maximum:
        raise ValueError(f"{label} exceeds its maximum")
    if kind == "int":
        if number != int(number):
            raise ValueError(f"{label} must be an integer")
        return int(number)
    return number


def _custom_param_spec(raw: object) -> dict:
    if not isinstance(raw, Mapping):
        raise FilterMetadataError("filter params must be literal mappings")
    key = raw.get("key")
    label = raw.get("label")
    kind = raw.get("kind")
    if not isinstance(key, str) or not key:
        raise FilterMetadataError("filter param key must be a non-empty string")
    if not isinstance(label, str) or not label:
        raise FilterMetadataError(f"filter param {key} needs a label")
    if kind not in _PARAM_KINDS:
        raise FilterMetadataError(f"filter param {key} has invalid kind")
    default = _meta_scalar(raw.get("default"), f"filter param {key} default")
    choices: tuple = ()
    if kind == "choice":
        raw_choices = raw.get("choices")
        if not isinstance(raw_choices, (list, tuple)) or not raw_choices:
            raise FilterMetadataError(f"filter param {key} needs choices")
        parsed = []
        for choice in raw_choices:
            if not isinstance(choice, (list, tuple)) or len(choice) != 2:
                raise FilterMetadataError(f"filter param {key} has invalid choice")
            choice_label, choice_value = choice
            if not isinstance(choice_label, str) or not choice_label:
                raise FilterMetadataError(
                    f"filter param {key} has invalid choice label"
                )
            parsed.append(
                (
                    choice_label,
                    _meta_scalar(choice_value, f"filter param {key} choice"),
                )
            )
        choices = tuple(parsed)
    decimals = raw.get("decimals", 0)
    if (
        isinstance(decimals, bool)
        or not isinstance(decimals, int)
        or not 0 <= decimals <= _TEXT_TRANSFORM_PRECISION
    ):
        raise FilterMetadataError(
            f"filter param {key} decimals must be an integer from 0 to "
            f"{_TEXT_TRANSFORM_PRECISION}"
        )
    suffix = raw.get("suffix", "")
    if not isinstance(suffix, str):
        raise FilterMetadataError(f"filter param {key} suffix must be a string")
    spec: dict = {"key": key, "label": label, "kind": kind, "default": default}
    if kind in ("float", "int"):
        if raw.get("minimum") is None or raw.get("maximum") is None:
            raise FilterMetadataError(
                f"filter param {key} requires minimum and maximum"
            )
        minimum = _meta_finite_number(
            raw["minimum"], f"filter param {key} minimum"
        )
        maximum = _meta_finite_number(
            raw["maximum"], f"filter param {key} maximum"
        )
        if minimum > maximum:
            raise FilterMetadataError(
                f"filter param {key} minimum exceeds maximum"
            )
        step = _meta_finite_number(
            raw.get("step", 1.0), f"filter param {key} step"
        )
        display_factor = _meta_finite_number(
            raw.get("display_factor", 1.0),
            f"filter param {key} display factor",
        )
        if step <= 0.0 or display_factor <= 0.0:
            raise FilterMetadataError(
                f"filter param {key} display values must be positive"
            )
        spec.update(
            {
                "minimum": minimum,
                "maximum": maximum,
                "step": step,
                "displayFactor": display_factor,
                "decimals": decimals,
                "suffix": suffix,
            }
        )
    else:
        spec.update({"decimals": decimals, "suffix": suffix})
    spec["choices"] = choices
    try:
        _validate_param_default(spec, default)
    except (KeyError, OverflowError, TypeError, ValueError) as error:
        raise FilterMetadataError(f"invalid filter param {key}: {error}") from error
    return spec


def _custom_filter_spec(path: Path) -> _CustomFilterSpec:
    meta = _literal_filter_meta(path)
    meta = dict(meta)
    filter_id = meta.get("filter_id")
    name = meta.get("name")
    version = meta.get("schema_version")
    suffix = path.stem.removeprefix("filter_")
    if (
        not isinstance(filter_id, str)
        or ":" not in filter_id
        or filter_id.rsplit(":", 1)[-1] != suffix
    ):
        raise FilterMetadataError(
            f"{path.name} declares a filter_id that does not match its path"
        )
    if not isinstance(name, str) or not name:
        raise FilterMetadataError(f"{path.name} needs a non-empty name")
    if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
        raise FilterMetadataError(f"{path.name} needs a positive schema_version")
    raw_params = meta.get("params", ())
    if not isinstance(raw_params, (list, tuple)):
        raise FilterMetadataError(f"{path.name} params must be a sequence")
    params = tuple(_custom_param_spec(raw) for raw in raw_params)
    if len({parameter["key"] for parameter in params}) != len(params):
        raise FilterMetadataError(f"{path.name} has duplicate param keys")
    order = meta.get("order", 100)
    if isinstance(order, bool) or not isinstance(order, int):
        raise FilterMetadataError(f"{path.name} order must be an integer")
    expands_alpha = meta.get("expands_alpha", False)
    if not isinstance(expands_alpha, bool):
        raise FilterMetadataError(
            f"{path.name} expands_alpha must be true or false"
        )
    definition = {
        "filterId": filter_id,
        "name": name,
        "schemaVersion": version,
        "order": order,
        "expandsAlpha": expands_alpha,
        "params": params,
    }
    return _CustomFilterSpec(
        filter_id=filter_id,
        definition=definition,
        source_path=path,
        resolved_source_path=path.resolve(),
        source_signature=_source_signature(path),
    )


def _scan_custom_filter_dir(root: Path) -> list[_CustomFilterSpec]:
    if not root.is_dir():
        return []
    resolved_root = root.resolve()
    specs: list[_CustomFilterSpec] = []
    for path in sorted(root.glob("filter_*.py")):
        try:
            if path.is_symlink() or not path.is_file():
                raise FilterMetadataError(f"rejecting unsafe path {path}")
            if path.resolve().parent != resolved_root:
                raise FilterMetadataError(
                    f"rejecting path outside {root}"
                )
            specs.append(_custom_filter_spec(path))
        except (FilterMetadataError, OSError) as error:
            LOGGER.warning(
                "Ignoring custom text filter %s (%s).", path, error
            )
    return specs


def _ensure_custom_specs() -> tuple[_CustomFilterSpec, ...]:
    global _CUSTOM_SPECS, _CUSTOM_BY_ID, _CUSTOM_SNAPSHOT_ROOT
    with _CUSTOM_LOCK:
        root = Path(CUSTOM_FILTER_DIR).resolve()
        if _CUSTOM_SPECS is not None and _CUSTOM_SNAPSHOT_ROOT == root:
            return _CUSTOM_SPECS
        if _CUSTOM_SPECS is not None:
            _CUSTOM_BY_ID = {}
            _CUSTOM_MODULES.clear()
            _CUSTOM_FAILURES.clear()
            _CUSTOM_PARAM_WARNINGS.clear()
        by_id: dict[str, _CustomFilterSpec] = {}
        scanned = _scan_custom_filter_dir(Path(CUSTOM_FILTER_DIR))
        for spec in scanned:
            if (
                spec.filter_id in FILTER_DEFINITIONS
                or spec.filter_id in by_id
            ):
                LOGGER.warning(
                    "Ignoring duplicate custom text filter id %s.",
                    spec.filter_id,
                )
                continue
            by_id[spec.filter_id] = spec
        _CUSTOM_BY_ID = by_id
        _CUSTOM_SPECS = tuple(
            sorted(
                by_id.values(),
                key=lambda item: (
                    item.definition["order"],
                    item.definition["filterId"],
                ),
            )
        )
        _CUSTOM_SNAPSHOT_ROOT = root
        return _CUSTOM_SPECS


def _custom_spec(filter_id: object) -> _CustomFilterSpec | None:
    resolved = resolve_filter_id(filter_id)
    _ensure_custom_specs()
    with _CUSTOM_LOCK:
        return _CUSTOM_BY_ID.get(resolved)


def _load_custom_module(spec: _CustomFilterSpec):
    with _CUSTOM_LOCK:
        cached = _CUSTOM_MODULES.get(spec.filter_id)
        if cached is not None:
            return cached
        failure = _CUSTOM_FAILURES.get(spec.filter_id)
        if failure is not None:
            raise failure
        module_name = None
        try:
            root = Path(CUSTOM_FILTER_DIR).resolve()
            resolved = spec.source_path.resolve()
            if (
                spec.source_path.is_symlink()
                or not spec.source_path.is_file()
                or resolved != spec.resolved_source_path
                or resolved.parent != root
            ):
                raise FilterUnavailableError(
                    f"{spec.definition['name']} source path changed; restart is required"
                )
            if _source_signature(spec.source_path) != spec.source_signature:
                raise FilterUnavailableError(
                    f"{spec.definition['name']} changed on disk; restart is required"
                )
            module_name = (
                "_ballontranslator_custom_text_filter_"
                + spec.source_path.stem
            )
            module_spec = importlib.util.spec_from_file_location(
                module_name, spec.source_path
            )
            if module_spec is None or module_spec.loader is None:
                raise FilterUnavailableError(
                    f"cannot import {spec.definition['name']}"
                )
            module = importlib.util.module_from_spec(module_spec)
            sys.modules[module_name] = module
            try:
                module_spec.loader.exec_module(module)
            except Exception:
                sys.modules.pop(module_name, None)
                raise
            runtime_meta = getattr(module, "FILTER_META", None)
            if not isinstance(runtime_meta, Mapping):
                raise FilterUnavailableError(
                    f"{spec.definition['name']} has no runtime metadata"
                )
            if (
                runtime_meta.get("filter_id") != spec.filter_id
                or runtime_meta.get("schema_version")
                != spec.definition["schemaVersion"]
            ):
                raise FilterUnavailableError(
                    f"{spec.definition['name']} runtime metadata does not match discovery"
                )
            if not callable(getattr(module, "apply", None)):
                raise FilterUnavailableError(
                    f"{spec.definition['name']} has no apply function"
                )
            if not callable(getattr(module, "tile_halo", None)):
                raise FilterUnavailableError(
                    f"{spec.definition['name']} has no tile_halo function"
                )
            _CUSTOM_MODULES[spec.filter_id] = module
            return module
        except FilterUnavailableError as error:
            if module_name is not None:
                sys.modules.pop(module_name, None)
            _CUSTOM_FAILURES[spec.filter_id] = error
            raise
        except Exception as error:
            if module_name is not None:
                sys.modules.pop(module_name, None)
            unavailable = FilterUnavailableError(
                f"cannot load {spec.definition['name']}: {error}"
            )
            _CUSTOM_FAILURES[spec.filter_id] = unavailable
            raise unavailable from error


def _normalize_against_definition(
    definition: Mapping, raw: Mapping
) -> dict:
    normalized: dict = {}
    for spec in definition["params"]:
        value = raw.get(spec["key"], spec["default"])
        normalized[spec["key"]] = _normalize_filter_param(spec, value)
    return normalized


def _migrate_custom_params(
    spec: _CustomFilterSpec, from_version: int, params: Mapping
) -> dict | None:
    try:
        module = _load_custom_module(spec)
    except Exception:
        return None
    migrate = getattr(module, "migrate_params", None)
    if not callable(migrate):
        return None
    try:
        migrated = migrate(from_version, dict(params))
    except Exception:
        return None
    if not isinstance(migrated, Mapping):
        return None
    return dict(migrated)


def _resolve_custom_runtime(
    spec: _CustomFilterSpec,
    schema_version: object,
    params: object,
):
    definition = spec.definition
    version = None
    if schema_version is not None:
        try:
            version = int(schema_version)
        except (TypeError, ValueError, OverflowError):
            version = None
        if version is not None and version > definition["schemaVersion"]:
            return None
    try:
        module = _load_custom_module(spec)
    except Exception:
        return None
    raw = dict(params) if isinstance(params, Mapping) else {}
    if version is not None and version < definition["schemaVersion"]:
        migrated = _migrate_custom_params(spec, version, raw)
        if migrated is None:
            return None
        raw = migrated
    else:
        for parameter in definition["params"]:
            if parameter["key"] not in raw:
                continue
            try:
                _validate_param_default(parameter, raw[parameter["key"]])
            except (TypeError, ValueError):
                warning_key = (
                    spec.filter_id,
                    definition["schemaVersion"] if version is None else version,
                    parameter["key"],
                )
                with _CUSTOM_LOCK:
                    if (
                        warning_key in _CUSTOM_PARAM_WARNINGS
                        or len(_CUSTOM_PARAM_WARNINGS) >= _PARAM_WARNING_LIMIT
                    ):
                        warning_key = None
                    else:
                        _CUSTOM_PARAM_WARNINGS.add(warning_key)
                if warning_key is not None:
                    LOGGER.warning(
                        "Ignoring invalid %s parameter %s; using default.",
                        spec.filter_id,
                        parameter["key"],
                    )
    return module, _normalize_against_definition(definition, raw)


def _custom_tile_halo(module, active: Mapping, render_scale: float) -> int | None:
    try:
        raw_halo = module.tile_halo(active, float(render_scale))
        if (
            isinstance(raw_halo, bool)
            or not isinstance(raw_halo, (int, float))
            or not math.isfinite(float(raw_halo))
            or raw_halo < 0
        ):
            raise ValueError("tile_halo must return a nonnegative number")
        halo = int(math.ceil(float(raw_halo)))
        if halo > _FILTER_HALO_MAX_PIXELS:
            raise ValueError(
                f"tile halo exceeds {_FILTER_HALO_MAX_PIXELS} pixels"
            )
        return halo
    except Exception:
        return None


def _custom_result_supported(
    result,
    source,
    spec: _CustomFilterSpec,
    module,
    active: Mapping,
    context: FilterContext,
) -> bool:
    import numpy as np

    if (
        not isinstance(result, np.ndarray)
        or result.shape != source.shape
        or result.dtype != np.uint8
        or not result.flags.c_contiguous
    ):
        return False
    alpha_before = source[:, :, 3]
    expanded = result[:, :, 3] > alpha_before
    if not bool(expanded.any()):
        return True
    if not spec.definition["expandsAlpha"]:
        return False
    halo = _custom_tile_halo(module, active, context.render_scale)
    if halo is None:
        return False
    source_support = (alpha_before > 0).astype(np.uint8)
    if halo > 0:
        try:
            import cv2

            allowed = cv2.dilate(
                source_support,
                np.ones((halo * 2 + 1, halo * 2 + 1), dtype=np.uint8),
                borderType=cv2.BORDER_CONSTANT,
            )
        except Exception:
            return True
    else:
        allowed = source_support
    return not bool(np.any(expanded & (allowed == 0)))


def _filter_ui_text(text: str) -> str:
    """Translate built-in filter metadata in the legacy TextEffectPanel context."""
    try:
        from PySide6.QtCore import QCoreApplication
    except Exception:
        return text
    translations = {
        "Noise": lambda: QCoreApplication.translate("TextEffectPanel", "Noise"),
        "Grain": lambda: QCoreApplication.translate("TextEffectPanel", "Grain"),
        "Gaussian Blur": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Gaussian Blur"
        ),
        "Bloom": lambda: QCoreApplication.translate("TextEffectPanel", "Bloom"),
        "Glitch": lambda: QCoreApplication.translate("TextEffectPanel", "Glitch"),
        "Ink Brush": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Ink Brush"
        ),
        "Amount": lambda: QCoreApplication.translate("TextEffectPanel", "Amount"),
        "Color": lambda: QCoreApplication.translate("TextEffectPanel", "Color"),
        "Monochrome": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Monochrome"
        ),
        "Seed": lambda: QCoreApplication.translate("TextEffectPanel", "Seed"),
        "Size": lambda: QCoreApplication.translate("TextEffectPanel", "Size"),
        "Radius": lambda: QCoreApplication.translate("TextEffectPanel", "Radius"),
        "Threshold": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Threshold"
        ),
        "Intensity": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Intensity"
        ),
        "Shift": lambda: QCoreApplication.translate("TextEffectPanel", "Shift"),
        "Block Size": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Block Size"
        ),
        "Activity": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Activity"
        ),
        "RGB Split": lambda: QCoreApplication.translate(
            "TextEffectPanel", "RGB Split"
        ),
        "Start Density": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Start Density"
        ),
        "End Density": lambda: QCoreApplication.translate(
            "TextEffectPanel", "End Density"
        ),
        "Gradient Direction": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Gradient Direction"
        ),
        "Streak Direction": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Streak Direction"
        ),
        "Grain Size": lambda: QCoreApplication.translate(
            "TextEffectPanel", "Grain Size"
        ),
        "Streak": lambda: QCoreApplication.translate("TextEffectPanel", "Streak"),
    }
    translator = translations.get(text)
    return text if translator is None else translator()


def resolve_filter_id(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    lowered = text.lower()
    if lowered in _FILTER_ALIASES:
        return _FILTER_ALIASES[lowered]
    if lowered.startswith("filter:"):
        return resolve_filter_id(lowered.split(":", 1)[1])
    if lowered.startswith("builtin:"):
        return lowered
    return text


def filter_definition(filter_id: object) -> dict | None:
    resolved = resolve_filter_id(filter_id)
    definition = FILTER_DEFINITIONS.get(resolved)
    if definition is not None:
        return definition
    spec = _custom_spec(resolved)
    return None if spec is None else spec.definition


def _filter_param_payload(spec: Mapping) -> dict:
    entry = {
        key: value
        for key, value in spec.items()
        if key not in ("choices",)
    }
    if "label" in entry:
        entry["label"] = _filter_ui_text(str(entry["label"]))
    entry["choices"] = [
        [_filter_ui_text(str(label)), value]
        for label, value in spec.get("choices", ())
    ]
    return entry


def filter_definitions() -> list[dict]:
    """Return serializable metadata for QML filter selectors/editors."""
    definitions = list(FILTER_DEFINITIONS.values())
    definitions.extend(spec.definition for spec in _ensure_custom_specs())
    result: list[dict] = []
    for definition in sorted(
        definitions,
        key=lambda item: (item["order"], item["filterId"]),
    ):
        params = [
            _filter_param_payload(spec) for spec in definition["params"]
        ]
        result.append(
            {
                "filterId": definition["filterId"],
                "name": _filter_ui_text(definition["name"]),
                "schemaVersion": definition["schemaVersion"],
                "order": definition["order"],
                "expandsAlpha": definition["expandsAlpha"],
                "params": params,
            }
        )
    return result


def _normalize_filter_param(spec: Mapping, value):
    kind = spec["kind"]
    default = spec.get("default")
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if kind == "choice":
        allowed = [choice_value for _label, choice_value in spec.get("choices", ())]
        for candidate in (value, str(value or "").strip().lower()):
            if candidate in allowed:
                return candidate
        return default
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number):
        return default
    minimum = spec.get("minimum")
    maximum = spec.get("maximum")
    if minimum is not None and number < float(minimum):
        return default
    if maximum is not None and number > float(maximum):
        return default
    if kind == "int":
        if number != int(number):
            return default
        return int(number)
    return number


def migrate_filter_params(
    filter_id: object, schema_version: object, params: object = None
) -> dict:
    resolved = resolve_filter_id(filter_id)
    raw = dict(params) if isinstance(params, Mapping) else {}
    definition = FILTER_DEFINITIONS.get(resolved)
    spec = None
    if definition is None:
        spec = _custom_spec(resolved)
        if spec is None:
            return raw
        definition = spec.definition
    try:
        version = int(schema_version)
    except (TypeError, ValueError, OverflowError):
        return raw
    if version >= definition["schemaVersion"]:
        return raw
    if spec is not None:
        migrated = _migrate_custom_params(spec, version, raw)
        return raw if migrated is None else migrated
    migrator = _FILTER_MIGRATIONS.get(resolved)
    if migrator is None:
        return raw
    try:
        return dict(migrator(version, raw))
    except Exception:
        return raw


def normalize_filter_params(
    filter_id: object, params: object = None, schema_version: object = None
) -> dict:
    resolved = resolve_filter_id(filter_id)
    definition = FILTER_DEFINITIONS.get(resolved)
    if definition is None:
        spec = _custom_spec(resolved)
        if spec is None:
            return dict(params) if isinstance(params, Mapping) else {}
        definition = spec.definition
    raw = dict(params) if isinstance(params, Mapping) else {}
    if schema_version is not None:
        raw = migrate_filter_params(resolved, schema_version, raw)
    return _normalize_against_definition(definition, raw)


def filter_tile_halo(
    filter_id: object,
    params: Mapping | None,
    render_scale: float = 1.0,
    *,
    schema_version: object = None,
) -> int:
    resolved = resolve_filter_id(filter_id)
    scale = max(0.0, _as_float(render_scale, 1.0))
    definition = FILTER_DEFINITIONS.get(resolved)
    if definition is not None:
        active = normalize_filter_params(
            resolved, params or {}, schema_version
        )
        if resolved == "builtin:gaussian_blur":
            return int(math.ceil(float(active.get("radius", 0.0)) * scale))
        if resolved == "builtin:bloom":
            if float(active.get("intensity", 0.0)) <= 0.0:
                return 0
            return int(math.ceil(float(active.get("radius", 0.0)) * scale))
        if resolved == "builtin:glitch":
            if float(active.get("activity", 0.0)) <= 0.0:
                return 0
            return int(math.ceil(float(active.get("shift", 0.0)) * scale)) + int(
                math.ceil(float(active.get("rgb_split", 0.0)) * scale)
            )
        if resolved == "builtin:grain":
            return int(math.ceil(float(active.get("size", 0.0)) * scale * 2.0))
        if resolved == "builtin:ink_brush":
            if (
                float(active.get("start_density", 0.0)) <= 0.0
                and float(active.get("end_density", 0.0)) <= 0.0
            ):
                return 0
            return _ink_brush_halo(active, scale)
        return 0
    spec = _custom_spec(resolved)
    if spec is None:
        return 0
    runtime = _resolve_custom_runtime(spec, schema_version, params or {})
    if runtime is None:
        return 0
    module, active = runtime
    halo = _custom_tile_halo(module, active, scale)
    return 0 if halo is None else halo


def filter_expands_alpha(filter_id: object) -> bool:
    definition = filter_definition(filter_id)
    return bool(definition and definition.get("expandsAlpha"))


def _coordinate_noise(height: int, width: int, origin_x: int, origin_y: int, seed: int, channel: int = 0):
    import numpy as np

    x = np.arange(origin_x, origin_x + width, dtype=np.int64).astype(np.uint64)
    y = np.arange(origin_y, origin_y + height, dtype=np.int64).astype(np.uint64)
    seed_term = np.uint64(
        ((seed & 0xFFFFFFFF) * 0x165667B19E3779F9) & 0xFFFFFFFFFFFFFFFF
    )
    channel_term = np.uint64(
        ((channel & 0xFFFFFFFF) * 0x85EBCA77C2B2AE63) & 0xFFFFFFFFFFFFFFFF
    )
    with np.errstate(over="ignore"):
        value = (
            x[np.newaxis, :] * np.uint64(0x9E3779B185EBCA87)
            + y[:, np.newaxis] * np.uint64(0xC2B2AE3D27D4EB4F)
            + seed_term
            + channel_term
        )
        value ^= value >> np.uint64(30)
        value *= np.uint64(0xBF58476D1CE4E5B9)
        value ^= value >> np.uint64(27)
        value *= np.uint64(0x94D049BB133111EB)
        value ^= value >> np.uint64(31)
    unit = (value >> np.uint64(40)).astype(np.float32) / np.float32(0xFFFFFF)
    return unit * np.float32(2.0) - np.float32(1.0)


def _gaussian_blur_2d(array, radius: int, sigma: float):
    import numpy as np

    if radius <= 0 or array.size == 0:
        return array
    try:
        import cv2

        kernel = radius * 2 + 1
        return cv2.GaussianBlur(
            array,
            (kernel, kernel),
            sigmaX=sigma,
            sigmaY=sigma,
            borderType=cv2.BORDER_CONSTANT,
        )
    except Exception:
        pass
    offsets = np.arange(-radius, radius + 1, dtype=np.float32)
    kernel = np.exp(-(offsets * offsets) / (2.0 * max(sigma, 1e-3) ** 2))
    kernel /= float(kernel.sum())
    height, width = array.shape[:2]
    padded = np.pad(array, ((radius, radius), (0, 0)) + ((0, 0),) * (array.ndim - 2))
    rows = np.zeros_like(array, dtype=np.float32)
    for index, weight in enumerate(kernel):
        rows += weight * padded[index:index + height]
    padded = np.pad(rows, ((0, 0), (radius, radius)) + ((0, 0),) * (array.ndim - 2))
    out = np.zeros_like(array, dtype=np.float32)
    for index, weight in enumerate(kernel):
        out += weight * padded[:, index:index + width]
    return out.astype(array.dtype, copy=False)


def _blurred_coordinate_noise(
    height: int, width: int, origin_x: int, origin_y: int,
    seed: int, radius: int, channel: int = 0,
):
    radius = max(0, int(radius))
    if radius == 0:
        return _coordinate_noise(height, width, origin_x, origin_y, seed, channel)
    expanded = _coordinate_noise(
        height + radius * 2,
        width + radius * 2,
        origin_x - radius,
        origin_y - radius,
        seed,
        channel,
    )
    kernel = radius * 2 + 1
    try:
        import cv2

        blurred = cv2.GaussianBlur(
            expanded,
            (kernel, kernel),
            sigmaX=max(0.5, radius / 2.0),
            sigmaY=max(0.5, radius / 2.0),
            borderType=cv2.BORDER_CONSTANT,
        )
    except Exception:
        blurred = _gaussian_blur_2d(
            expanded, radius, max(0.5, radius / 2.0)
        )
    return blurred[radius:radius + height, radius:radius + width]


def _premultiply_rgba_float32(rgba):
    premultiplied = rgba.astype("float32") / 255.0
    premultiplied[:, :, :3] *= premultiplied[:, :, 3:4]
    return premultiplied


def _unpremultiply_rgba_float32(premultiplied):
    import numpy as np

    np.clip(premultiplied, 0.0, 1.0, out=premultiplied)
    alpha = premultiplied[:, :, 3]
    np.divide(
        premultiplied[:, :, :3],
        alpha[:, :, np.newaxis],
        out=premultiplied[:, :, :3],
        where=alpha[:, :, np.newaxis] > 0.0,
    )
    premultiplied[:, :, :3][alpha == 0.0] = 0.0
    np.clip(premultiplied[:, :, :3], 0.0, 1.0, out=premultiplied[:, :, :3])
    premultiplied *= 255.0
    np.rint(premultiplied, out=premultiplied)
    rgba = np.ascontiguousarray(premultiplied.astype(np.uint8))
    rgba[:, :, :3][rgba[:, :, 3] == 0] = 0
    return rgba


def _finite_gaussian(premultiplied, radius: int):
    radius = max(0, int(radius))
    if radius == 0 or premultiplied.size == 0:
        return premultiplied
    sigma = max(0.5, radius / 2.0)
    try:
        import cv2

        diameter = radius * 2 + 1
        cv2.GaussianBlur(
            premultiplied,
            (diameter, diameter),
            sigmaX=sigma,
            sigmaY=sigma,
            borderType=cv2.BORDER_CONSTANT,
            dst=premultiplied,
        )
        return premultiplied
    except Exception:
        return _gaussian_blur_2d(premultiplied, radius, sigma)


class FilterContext:
    """Stable pixel-origin context for deterministic built-in filters."""

    def __init__(
        self,
        render_scale: float = 1.0,
        origin_x: int = 0,
        origin_y: int = 0,
        strict_export: bool = False,
        logical_width: float = 0.0,
        logical_height: float = 0.0,
    ) -> None:
        self.render_scale = float(render_scale)
        self.origin_x = int(origin_x)
        self.origin_y = int(origin_y)
        self.strict_export = bool(strict_export)
        self.logical_width = float(logical_width)
        self.logical_height = float(logical_height)


def _glitch_row_shifts(height: int, params: Mapping, context: FilterContext):
    import numpy as np

    scale = context.render_scale
    block_size = max(1, int(math.ceil(float(params["block_size"]) * scale)))
    absolute_y = context.origin_y + np.arange(height, dtype=np.int64)
    block_ids = np.floor_divide(absolute_y, block_size)
    first_block = int(block_ids[0])
    block_count = int(block_ids[-1] - first_block + 1)
    seed = int(params["seed"])
    active_noise = _coordinate_noise(
        block_count, 1, 0, first_block, seed, channel=20
    )[:, 0]
    shift_noise = _coordinate_noise(
        block_count, 1, 0, first_block, seed, channel=21
    )[:, 0]
    index = (block_ids - first_block).astype(np.intp)
    active = (active_noise[index] + 1.0) * 0.5 < float(params["activity"])
    shift_radius = int(math.ceil(float(params["shift"]) * scale))
    shifts = np.rint(shift_noise[index] * shift_radius).astype(np.int32)
    shifts[~active] = 0
    return shifts, active


def _glitch_sample_rows(source, top: int, bottom: int, offsets):
    import numpy as np

    width = source.shape[1]
    columns = np.arange(width, dtype=np.int32)[np.newaxis, :]
    indices = columns + offsets[:, np.newaxis]
    valid = (indices >= 0) & (indices < width)
    clipped = np.clip(indices, 0, max(0, width - 1))
    rows = np.arange(top, bottom, dtype=np.intp)[:, np.newaxis]
    sampled = source[rows, clipped]
    sampled[~valid] = 0
    return sampled


def _apply_noise(rgba, params: Mapping, context: FilterContext):
    import numpy as np

    amount = float(params["amount"])
    if amount <= 0.0 or rgba.size == 0:
        return rgba
    height, width = rgba.shape[:2]
    seed = int(params["seed"])
    color = params["mode"] == "color"
    strength = np.float32(amount * 64.0)
    for top in range(0, height, 256):
        rows = min(256, height - top)
        if color:
            for channel in range(3):
                noise = _coordinate_noise(
                    rows, width, context.origin_x, context.origin_y + top,
                    seed, channel,
                )
                rgba[top:top + rows, :, channel] = np.clip(
                    rgba[top:top + rows, :, channel].astype(np.float32)
                    + noise * strength,
                    0.0,
                    255.0,
                ).astype(np.uint8)
        else:
            noise = _coordinate_noise(
                rows, width, context.origin_x, context.origin_y + top, seed
            )
            rgba[top:top + rows, :, :3] = np.clip(
                rgba[top:top + rows, :, :3].astype(np.float32)
                + noise[:, :, np.newaxis] * strength,
                0.0,
                255.0,
            ).astype(np.uint8)
    return rgba


def _apply_grain(rgba, params: Mapping, context: FilterContext):
    import numpy as np

    amount = float(params["amount"])
    if amount <= 0.0 or rgba.size == 0:
        return rgba
    height, width = rgba.shape[:2]
    radius = int(math.ceil(float(params["size"]) * context.render_scale * 2.0))
    seed = int(params["seed"])
    for top in range(0, height, 256):
        rows = min(256, height - top)
        grain = _blurred_coordinate_noise(
            rows, width, context.origin_x, context.origin_y + top,
            seed, radius,
        )
        target = rgba[top:top + rows]
        target[:, :, :3] = np.clip(
            target[:, :, :3].astype(np.float32)
            + grain[:, :, np.newaxis] * np.float32(amount * 72.0),
            0.0,
            255.0,
        ).astype(np.uint8)
        alpha_factor = np.clip(
            1.0 + grain * np.float32(amount * 0.35), 0.0, 1.0
        )
        target[:, :, 3] = np.rint(
            target[:, :, 3].astype(np.float32) * alpha_factor
        ).astype(np.uint8)
    return rgba


def _apply_gaussian_blur(rgba, params: Mapping, context: FilterContext):
    radius = int(math.ceil(float(params["radius"]) * context.render_scale))
    if radius <= 0 or rgba.size == 0:
        return rgba
    return _unpremultiply_rgba_float32(
        _finite_gaussian(_premultiply_rgba_float32(rgba), radius)
    )


def _apply_bloom(rgba, params: Mapping, context: FilterContext):
    import numpy as np

    intensity = float(params["intensity"])
    threshold = float(params["threshold"])
    if intensity <= 0.0 or rgba.size == 0:
        return rgba
    source = _premultiply_rgba_float32(rgba)
    peak = np.max(rgba[:, :, :3], axis=2).astype(np.float32)
    peak /= np.float32(255.0)
    if threshold >= 1.0:
        np.greater_equal(peak, np.float32(1.0), out=peak)
    else:
        np.subtract(peak, np.float32(threshold), out=peak)
        np.divide(peak, np.float32(1.0 - threshold), out=peak)
        np.clip(peak, 0.0, 1.0, out=peak)
    bright = source.copy()
    np.multiply(bright, peak[:, :, np.newaxis], out=bright)
    halo = int(math.ceil(float(params["radius"]) * context.render_scale))
    _finite_gaussian(bright, halo)
    bright *= np.float32(intensity)
    np.clip(bright[:, :, 3], 0.0, 1.0, out=bright[:, :, 3])
    np.subtract(np.float32(1.0), source[:, :, 3], out=peak)
    np.multiply(bright[:, :, 3], peak, out=peak)
    np.add(source[:, :, 3], peak, out=source[:, :, 3])
    np.add(source[:, :, :3], bright[:, :, :3], out=source[:, :, :3])
    np.clip(source[:, :, :3], 0.0, 1.0, out=source[:, :, :3])
    np.minimum(source[:, :, :3], source[:, :, 3:4], out=source[:, :, :3])
    return _unpremultiply_rgba_float32(source)


def _apply_glitch(rgba, params: Mapping, context: FilterContext):
    import numpy as np

    activity = float(params["activity"])
    if activity <= 0.0 or rgba.size == 0:
        return rgba
    shift = int(math.ceil(float(params["shift"]) * context.render_scale))
    split = int(math.ceil(float(params["rgb_split"]) * context.render_scale))
    if shift == 0 and split == 0:
        return rgba
    height, width = rgba.shape[:2]
    row_shifts, active = _glitch_row_shifts(height, params, context)
    active_split = np.where(active, split, 0).astype(np.int32)
    output = np.zeros(rgba.shape, dtype=np.uint8)
    for top in range(0, height, 256):
        bottom = min(height, top + 256)
        center_offsets = row_shifts[top:bottom]
        split_offsets = active_split[top:bottom]
        center = _glitch_sample_rows(rgba, top, bottom, center_offsets)
        red = _glitch_sample_rows(rgba, top, bottom, center_offsets + split_offsets)
        blue = _glitch_sample_rows(rgba, top, bottom, center_offsets - split_offsets)
        alpha = np.maximum.reduce((
            center[:, :, 3], red[:, :, 3], blue[:, :, 3]
        ))
        target = output[top:bottom]
        target[:, :, 3] = alpha
        nonzero = alpha > 0
        denominator = alpha.astype(np.uint32)
        for channel, sample in ((0, red), (1, center), (2, blue)):
            numerator = (
                sample[:, :, channel].astype(np.uint32)
                * sample[:, :, 3].astype(np.uint32)
            )
            values = np.zeros(alpha.shape, dtype=np.uint32)
            values[nonzero] = (
                numerator[nonzero] + denominator[nonzero] // 2
            ) // denominator[nonzero]
            target[:, :, channel] = values.astype(np.uint8)
    return output


def _apply_ink_brush(rgba, params: Mapping, context: FilterContext):
    return _ink_brush_erode(
        rgba,
        params,
        context.render_scale,
        context.origin_x,
        context.origin_y,
        context.logical_width,
        context.logical_height,
    )


def apply_filter_rgba(
    rgba,
    filter_id: object,
    params: Mapping | None = None,
    context: FilterContext | None = None,
    schema_version: object = None,
):
    """Apply one deterministic filter to a straight-RGBA8 array.

    Unknown filter ids, unavailable custom modules and unsupported schema
    parameters degrade to a no-op so passive project data never breaks
    rendering.
    """
    resolved = resolve_filter_id(filter_id)
    context = context or FilterContext()
    definition = FILTER_DEFINITIONS.get(resolved)
    if definition is None:
        spec = _custom_spec(resolved)
        if spec is None:
            return rgba
        runtime = _resolve_custom_runtime(spec, schema_version, params or {})
        if runtime is None:
            return rgba
        module, active = runtime
        work = rgba.copy()
        try:
            result = module.apply(work, active, context)
        except Exception as error:
            LOGGER.warning(
                "Text filter %s failed during apply: %s",
                resolved,
                error,
            )
            return rgba
        if not _custom_result_supported(
            result, rgba, spec, module, active, context
        ):
            return rgba
        return result
    if schema_version is not None:
        try:
            if int(schema_version) > definition["schemaVersion"]:
                return rgba
        except (TypeError, ValueError, OverflowError):
            pass
    active = normalize_filter_params(
        resolved, params or {}, schema_version
    )
    work = rgba.copy()
    if resolved == "builtin:noise":
        return _apply_noise(work, active, context)
    if resolved == "builtin:grain":
        return _apply_grain(work, active, context)
    if resolved == "builtin:gaussian_blur":
        return _apply_gaussian_blur(work, active, context)
    if resolved == "builtin:bloom":
        return _apply_bloom(work, active, context)
    if resolved == "builtin:glitch":
        return _apply_glitch(work, active, context)
    if resolved == "builtin:ink_brush":
        return _apply_ink_brush(work, active, context)
    return work


def rgb_to_hex(color: Iterable[int]) -> str:
    values = list(color)
    if len(values) < 3:
        return "#000000"
    r, g, b = (max(0, min(255, int(round(float(v))))) for v in values[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def parse_color(value) -> tuple[int, int, int] | None:
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            return tuple(
                max(0, min(255, int(round(float(v))))) for v in value[:3]
            )  # type: ignore[return-value]
        except (TypeError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if _HEX_RE.match(text):
            return int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)
        if text.startswith("#") and len(text) in (4, 9):
            hex_value = text[1:]
            if len(hex_value) == 3:
                hex_value = "".join(ch * 2 for ch in hex_value)
            if len(hex_value) >= 6:
                return (
                    int(hex_value[0:2], 16),
                    int(hex_value[2:4], 16),
                    int(hex_value[4:6], 16),
                )
        try:
            from PySide6.QtGui import QColor

            color = QColor(text)
            if color.isValid():
                return color.red(), color.green(), color.blue()
        except Exception:
            pass
    return None


def _as_float(value, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _stops_to_payload(stops) -> list[dict]:
    return [
        {
            "position": float(stop.position),
            "color": rgb_to_hex(stop.color),
            "opacity": float(stop.opacity),
        }
        for stop in stops
    ]


def _parse_stops(value, fallback_colors=None) -> tuple[GradientStop, ...] | None:
    if not isinstance(value, (list, tuple)) or not value:
        return None
    stops: list[GradientStop] = []
    for index, item in enumerate(value):
        if isinstance(item, dict):
            position = _as_float(item.get("position"), 0.0 if index == 0 else 1.0)
            rgb = parse_color(item.get("color", "#000000"))
            opacity = _as_float(item.get("opacity", 1.0), 1.0)
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            position = _as_float(item[0], 0.0)
            rgb = parse_color(item[1])
            opacity = _as_float(item[2], 1.0) if len(item) > 2 else 1.0
        else:
            continue
        if rgb is None:
            rgb = (0, 0, 0)
        stops.append(
            GradientStop(
                _clamp(position, 0.0, 1.0),
                rgb,
                _clamp(opacity, 0.0, 1.0),
            )
        )
    if len(stops) < 2:
        return None
    stops.sort(key=lambda stop: stop.position)
    try:
        return tuple(stops)
    except Exception:
        return None


def _paint_payload(paint) -> dict:
    if isinstance(paint, SolidPaint):
        return {
            "paintType": "solid",
            "color": rgb_to_hex(paint.color),
            "startColor": rgb_to_hex(paint.color),
            "endColor": rgb_to_hex(paint.color),
            "stops": [],
            "angle": 0.0,
            "scale": 1.0,
        }
    if isinstance(paint, LinearGradientPaint):
        stops = paint.stops
        return {
            "paintType": "linear_gradient",
            "color": rgb_to_hex(stops[0].color),
            "startColor": rgb_to_hex(stops[0].color),
            "endColor": rgb_to_hex(stops[-1].color),
            "stops": _stops_to_payload(stops),
            "angle": float(paint.angle),
            "scale": float(paint.scale),
        }
    if isinstance(paint, TexturePaint):
        asset = paint.asset
        return {
            "paintType": "texture",
            "color": "#000000",
            "startColor": "#000000",
            "endColor": "#000000",
            "stops": [],
            "angle": 0.0,
            "scale": float(paint.scale),
            "mapping": paint.mapping,
            "asset": None
            if asset is None
            else asset.to_serializable_dict(),
        }
    if isinstance(paint, str):
        return {
            "paintType": "texture",
            "color": "#000000",
            "startColor": "#000000",
            "endColor": "#000000",
            "stops": [],
            "angle": 0.0,
            "scale": 1.0,
            "mapping": paint,
            "asset": None,
        }
    return {
        "paintType": "solid",
        "color": "#000000",
        "startColor": "#000000",
        "endColor": "#000000",
        "stops": [],
        "angle": 0.0,
        "scale": 1.0,
    }


def _paint_from_payload(value) -> object | None:
    if not isinstance(value, dict):
        return None
    paint_type = value.get("paint_type", value.get("paintType", "solid"))
    if paint_type == "solid":
        rgb = parse_color(value.get("color", "#000000")) or (0, 0, 0)
        return SolidPaint(rgb)
    if paint_type == "linear_gradient":
        stops = None
        if "stops" in value:
            stops = _parse_stops(value.get("stops"))
        if stops is None:
            start = parse_color(value.get("start_color", value.get("startColor", "#000000"))) or (0, 0, 0)
            end = parse_color(value.get("end_color", value.get("endColor", "#ffffff"))) or (255, 255, 255)
            stops = (
                GradientStop(0.0, start, 1.0),
                GradientStop(1.0, end, 1.0),
            )
        return LinearGradientPaint(
            stops=stops,
            angle=_as_float(value.get("angle"), 0.0),
            scale=_clamp(_as_float(value.get("scale"), 1.0), 0.1, 4.0),
        )
    if paint_type == "texture":
        asset = None
        raw_asset = value.get("asset")
        if raw_asset:
            try:
                asset = coerce_raster_asset_ref(raw_asset)
            except Exception:
                asset = None
        mapping = str(value.get("mapping", "fill")).strip().lower()
        if mapping not in ("fill", "fit", "crop", "tile"):
            mapping = "fill"
        return TexturePaint(
            asset=asset,
            mapping=mapping,
            scale=_clamp(_as_float(value.get("scale"), 1.0), 0.1, 4.0),
        )
    return None


def _convert_paint(paint, paint_type: str):
    if paint_type == "solid":
        if isinstance(paint, SolidPaint):
            return paint
        return SolidPaint(effect_paint_fallback_color(paint))
    if paint_type == "linear_gradient":
        if isinstance(paint, LinearGradientPaint):
            return paint
        color = effect_paint_fallback_color(paint)
        return LinearGradientPaint(
            stops=(
                GradientStop(0.0, color, 1.0),
                GradientStop(1.0, color, 0.0),
            )
        )
    if paint_type == "texture":
        if isinstance(paint, TexturePaint):
            return paint
        if isinstance(paint, LinearGradientPaint):
            return TexturePaint(
                asset=None,
                mapping="fill",
                scale=paint.scale,
            )
    return None


def _with_paint_param(paint, name: str, value):
    if name in ("paint", "fill_paint"):
        parsed = _paint_from_payload(value)
        return parsed if parsed is not None else paint
    if name == "paint_type":
        key = str(value or "").strip().lower()
        if key in ("solid", "linear_gradient", "texture"):
            converted = _convert_paint(paint, key)
            return converted if converted is not None else paint
        return paint
    if name == "color":
        rgb = parse_color(value)
        if rgb is None:
            return paint
        if isinstance(paint, LinearGradientPaint):
            stops = list(paint.stops)
            for index in range(len(stops)):
                stops[index] = replace(stops[index], color=rgb)
            return LinearGradientPaint(
                stops=tuple(stops), angle=paint.angle, scale=paint.scale
            )
        return SolidPaint(rgb)
    if name in ("start_color", "end_color"):
        rgb = parse_color(value)
        if rgb is None:
            return paint
        if not isinstance(paint, LinearGradientPaint):
            base = effect_paint_fallback_color(paint)
            paint = LinearGradientPaint(
                stops=(
                    GradientStop(0.0, base, 1.0),
                    GradientStop(1.0, base, 1.0),
                )
            )
        stops = list(paint.stops)
        index = 0 if name == "start_color" else len(stops) - 1
        stops[index] = replace(
            stops[index], color=rgb, opacity=max(stops[index].opacity, 1.0)
        )
        return LinearGradientPaint(
            stops=tuple(stops), angle=paint.angle, scale=paint.scale
        )
    if name == "angle":
        if isinstance(paint, LinearGradientPaint):
            return LinearGradientPaint(
                stops=paint.stops,
                angle=_as_float(value, paint.angle),
                scale=paint.scale,
            )
        return paint
    if name == "scale":
        if isinstance(paint, LinearGradientPaint):
            scale = _clamp(_as_float(value, paint.scale), 0.1, 4.0)
            return LinearGradientPaint(
                stops=paint.stops, angle=paint.angle, scale=scale
            )
        if isinstance(paint, TexturePaint):
            scale = _clamp(_as_float(value, paint.scale), 0.1, 4.0)
            return TexturePaint(paint.asset, paint.mapping, scale)
        return paint
    if name == "stops":
        stops = _parse_stops(value)
        if stops is None:
            return paint
        if isinstance(paint, LinearGradientPaint):
            return LinearGradientPaint(
                stops=stops, angle=paint.angle, scale=paint.scale
            )
        return LinearGradientPaint(stops=stops)
    if name == "mapping":
        if isinstance(paint, TexturePaint):
            mapping = str(value or "fill")
            if mapping not in ("fill", "fit", "crop", "tile"):
                return paint
            return TexturePaint(paint.asset, mapping, paint.scale)
        return paint
    if name == "asset":
        if not isinstance(paint, TexturePaint):
            return paint
        asset = None
        if value is not None:
            if isinstance(value, str):
                try:
                    asset = RasterAssetRef(value)
                except Exception:
                    return paint
            else:
                try:
                    asset = coerce_raster_asset_ref(value)
                except Exception:
                    return paint
        return TexturePaint(asset, paint.mapping, paint.scale)
    if name == "pattern":
        # Explicit flat/pattern texture fallback payload: treat as asset-less
        # texture selection when the source was already a TexturePaint.
        if isinstance(paint, TexturePaint):
            return paint
        return paint
    return paint


def _normalize_param(name: str) -> str:
    text = re.sub(r"(?<!^)(?=[A-Z])", "_", str(name or "")).lower()
    aliases = {
        "shadowtype": "shadow_type",
        "glowtype": "glow_type",
        "blendmode": "blend_mode",
        "painttype": "paint_type",
        "startcolor": "start_color",
        "endcolor": "end_color",
        "filterid": "filter_id",
        "filter": "filter_id",
        "schemaversion": "schema_version",
        "overallopacity": "overall_opacity",
        "enabled_": "enabled",
    }
    return aliases.get(text, text)


def new_effect(effect_type: str, *, color=(255, 255, 255)) -> TextEffect | None:
    kind = str(effect_type or "").strip().lower()
    if kind in ("stroke", "stroke_effect"):
        return StrokeEffect(width=0.1, paint=SolidPaint(tuple(color)))
    if kind in ("shadow", "shadow_effect"):
        return ShadowEffect(
            angle=45.0, distance=0.1, blur=0.15, paint=SolidPaint((0, 0, 0))
        )
    if kind in ("glow", "glow_effect"):
        return GlowEffect(size=0.2, paint=SolidPaint(tuple(color)))
    if kind in ("text_fill", "textfill", "gradient", "gradient_fill"):
        return TextFillEffect(paint=LinearGradientPaint())
    if kind in ("texture_fill", "text_fill_texture", "texture"):
        return TextFillEffect(paint=TexturePaint())
    if kind in ("hollow", "hollow_effect"):
        return HollowEffect()
    if kind in ("image", "image_effect"):
        return ImageEffect()
    if kind in ("filter", "filter_effect"):
        return FilterEffect(
            "builtin:noise",
            1,
            True,
            normalize_filter_params("builtin:noise", None, 1),
        )
    filter_id = resolve_filter_id(kind)
    definition = filter_definition(filter_id)
    if definition is not None:
        return FilterEffect(
            filter_id,
            definition["schemaVersion"],
            True,
            normalize_filter_params(
                filter_id, None, definition["schemaVersion"]
            ),
        )
    return None


def effect_to_dict(effect: TextEffect, index: int) -> dict:
    kind = effect.effect_type
    enabled = bool(getattr(effect, "enabled", True))
    opacity = float(getattr(effect, "opacity", 1.0))
    result: dict = {
        "index": int(index),
        "effectType": kind,
        "type": kind,
        "enabled": enabled,
        "opacity": opacity,
        "opacityPercent": int(round(opacity * 100)),
    }
    if isinstance(effect, StrokeEffect):
        result.update(
            {
                "width": float(effect.width),
                "position": effect.position,
                "blendMode": effect.blend_mode,
            }
        )
        result.update(_paint_payload(effect.paint))
    elif isinstance(effect, ShadowEffect):
        result.update(
            {
                "shadowType": effect.shadow_type,
                "shadow_type": effect.shadow_type,
                "angle": float(effect.angle),
                "distance": float(effect.distance),
                "blur": float(effect.blur),
                "spread": float(effect.spread),
                "blendMode": effect.blend_mode,
            }
        )
        result.update(_paint_payload(effect.paint))
        result["angle"] = float(effect.angle)
    elif isinstance(effect, GlowEffect):
        result.update(
            {
                "glowType": effect.glow_type,
                "glow_type": effect.glow_type,
                "size": float(effect.size),
                "spread": float(effect.spread),
                "blendMode": effect.blend_mode,
            }
        )
        result.update(_paint_payload(effect.paint))
    elif isinstance(effect, TextFillEffect):
        result.update(
            {
                "blendMode": effect.blend_mode,
            }
        )
        result.update(_paint_payload(effect.paint))
    elif isinstance(effect, FilterEffect):
        definition = filter_definition(effect.filter_id)
        param_specs = []
        if definition is not None:
            param_specs = [
                _filter_param_payload(spec)
                for spec in definition["params"]
            ]
        display_params = effect.params_dict()
        if (
            definition is not None
            and effect.schema_version <= definition["schemaVersion"]
        ):
            display_params = normalize_filter_params(
                effect.filter_id,
                display_params,
                effect.schema_version,
            )
        result.update(
            {
                "filterId": effect.filter_id,
                "filter_id": effect.filter_id,
                "filterName": (
                    _filter_ui_text(definition["name"])
                    if definition is not None
                    else effect.filter_id
                ),
                "schemaVersion": effect.schema_version,
                "params": display_params,
                "paramSpecs": param_specs,
                "expandsAlpha": bool(
                    definition and definition.get("expandsAlpha")
                ),
            }
        )
    elif isinstance(effect, ImageEffect):
        asset = effect.asset
        result.update(
            {
                "mode": effect.mode,
                "asset": None
                if asset is None
                else asset.to_serializable_dict(),
                "generation": effect.generation.to_serializable_dict(),
            }
        )
    elif isinstance(effect, UnknownEffect):
        result.update(
            {
                "payload": effect.to_serializable_dict(),
            }
        )
    else:
        result.update(
            {
                "mode": getattr(effect, "mode", ""),
            }
        )
    return result


def with_effect_param(effect: TextEffect, name: str, value) -> TextEffect:
    param = _normalize_param(name)
    if param in ("effect_type", "type"):
        return effect
    if param == "enabled":
        if isinstance(value, str):
            bool_value = value.strip().lower() in ("1", "true", "yes", "on")
        else:
            bool_value = bool(value)
        if isinstance(effect, UnknownEffect):
            return effect
        try:
            return replace(effect, enabled=bool_value)
        except Exception:
            return effect
    if param in ("opacity", "overall_opacity"):
        if isinstance(effect, UnknownEffect) or not hasattr(effect, "opacity"):
            return effect
        opacity = _clamp(_as_float(value, float(effect.opacity)), 0.0, 1.0)
        try:
            return replace(effect, opacity=opacity)
        except Exception:
            return effect
    if param == "blend_mode":
        mode = str(value or "normal").strip().lower()
        if mode not in TEXT_EFFECT_BLEND_MODES or not hasattr(effect, "blend_mode"):
            return effect
        return replace(effect, blend_mode=mode)
    if isinstance(effect, StrokeEffect):
        if param == "width":
            width = max(0.0, _as_float(value, effect.width))
            return replace(effect, width=width)
        if param == "position":
            position = str(value or "").strip().lower()
            if position in ("inside", "center", "outside"):
                return replace(effect, position=position)
            return effect
        if param in (
            "paint", "fill_paint", "paint_type", "color", "start_color",
            "end_color", "angle", "scale", "stops",
        ):
            return replace(effect, paint=_with_paint_param(effect.paint, param, value))
        return effect
    if isinstance(effect, ShadowEffect):
        if param == "shadow_type":
            shadow_type = str(value or "").strip().lower()
            if shadow_type in ("drop", "inner", "long"):
                return replace(effect, shadow_type=shadow_type)
            return effect
        if param == "angle":
            return replace(effect, angle=_as_float(value, effect.angle) % 360.0)
        if param == "distance":
            return replace(effect, distance=_clamp(_as_float(value, effect.distance), 0.0, 10.0))
        if param == "blur":
            return replace(effect, blur=_clamp(_as_float(value, effect.blur), 0.0, 10.0))
        if param == "spread":
            return replace(effect, spread=_clamp(_as_float(value, effect.spread), 0.0, 10.0))
        if param in (
            "paint", "fill_paint", "paint_type", "color", "start_color",
            "end_color", "angle_paint", "scale", "stops",
        ):
            return replace(effect, paint=_with_paint_param(effect.paint, param, value))
        if param in ("paint", "paint_type", "color", "start_color", "end_color", "scale", "stops"):
            return replace(effect, paint=_with_paint_param(effect.paint, param, value))
        return effect
    if isinstance(effect, GlowEffect):
        if param == "glow_type":
            glow_type = str(value or "").strip().lower()
            if glow_type in ("outer", "inner"):
                return replace(effect, glow_type=glow_type)
            return effect
        if param == "size":
            return replace(effect, size=_clamp(_as_float(value, effect.size), 0.0, 10.0))
        if param == "spread":
            return replace(effect, spread=_clamp(_as_float(value, effect.spread), 0.0, 10.0))
        if param in (
            "paint", "fill_paint", "paint_type", "color", "start_color",
            "end_color", "angle", "scale", "stops",
        ):
            return replace(effect, paint=_with_paint_param(effect.paint, param, value))
        return effect
    if isinstance(effect, TextFillEffect):
        if param in (
            "paint", "fill_paint", "paint_type", "color", "start_color",
            "end_color", "angle", "scale", "stops", "mapping", "asset",
        ):
            new_paint = _with_paint_param(effect.paint, param, value)
            if isinstance(new_paint, TexturePaint):
                return replace(effect, paint=new_paint)
            if isinstance(new_paint, LinearGradientPaint):
                return replace(effect, paint=new_paint)
            return effect
        return effect
    if isinstance(effect, ImageEffect):
        if param == "mode":
            mode = str(value or "foreground").strip().lower()
            if mode not in ("foreground", "background"):
                return effect
            return replace(effect, mode=mode)
        if param == "asset":
            if value is None:
                return replace(effect, asset=None)
            try:
                asset = (
                    RasterAssetRef(value)
                    if isinstance(value, str)
                    else coerce_raster_asset_ref(value)
                )
            except Exception:
                return effect
            return replace(effect, asset=asset)
        if param == "generation" and isinstance(value, Mapping):
            try:
                return replace(
                    effect, generation=ImageGenerationRecipe(**dict(value))
                )
            except Exception:
                return effect
        return effect
    if isinstance(effect, FilterEffect):
        if param in ("filter_id", "filter"):
            raw_id = str(value or "").strip()
            if raw_id and not any(ch.isspace() for ch in raw_id):
                filter_id = resolve_filter_id(raw_id)
                if not filter_id:
                    return effect
                if filter_id == effect.filter_id:
                    return effect
                target = filter_definition(filter_id)
                schema_version = (
                    target["schemaVersion"]
                    if target is not None
                    else effect.schema_version
                )
                params = (
                    normalize_filter_params(
                        filter_id, None, schema_version
                    )
                    if target is not None
                    else ()
                )
                try:
                    return FilterEffect(
                        filter_id,
                        schema_version,
                        effect.enabled,
                        params,
                    )
                except Exception:
                    return effect
            return effect
        if param == "schema_version":
            version = int(_as_float(value, effect.schema_version))
            if version > 0:
                try:
                    return FilterEffect(
                        effect.filter_id, version, effect.enabled, effect.params
                    )
                except Exception:
                    return effect
            return effect
        definition = filter_definition(effect.filter_id)
        if param == "params" and isinstance(value, Mapping):
            try:
                schema_version = effect.schema_version
                if (
                    definition is not None
                    and schema_version < definition["schemaVersion"]
                ):
                    schema_version = definition["schemaVersion"]
                normalized = normalize_filter_params(
                    effect.filter_id,
                    value,
                    effect.schema_version,
                )
                return FilterEffect(
                    effect.filter_id,
                    schema_version,
                    effect.enabled,
                    normalized,
                )
            except Exception:
                return effect
        if definition is not None:
            spec = next(
                (item for item in definition["params"] if item["key"] == param),
                None,
            )
            if spec is not None:
                schema_version = effect.schema_version
                base = dict(effect.params_dict())
                if schema_version < definition["schemaVersion"]:
                    base = normalize_filter_params(
                        effect.filter_id, base, schema_version
                    )
                    schema_version = definition["schemaVersion"]
                params = dict(base)
                params[param] = _normalize_filter_param(spec, value)
                try:
                    updated = FilterEffect(
                        effect.filter_id,
                        schema_version,
                        effect.enabled,
                        params,
                    )
                except Exception:
                    return effect
                return updated if updated != effect else effect
        return effect
    return effect


def move_effect(stack, index: int, direction: int):
    effects = list(stack.effects)
    target = index + int(direction)
    if not (0 <= index < len(effects)) or not (0 <= target < len(effects)):
        return stack
    effects[index], effects[target] = effects[target], effects[index]
    return replace(stack, effects=tuple(effects))
