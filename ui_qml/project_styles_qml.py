"""Pure-Python project-level base styles, variant discovery and batch diffs.

Mirrors legacy ``utils/base_styles.py`` semantics without importing it (that
module pulls in ``utils.face_resolver`` -> qtpy, which must not enter the
PySide6-only QML process).  Base styles are project data persisted under the
project JSON ``base_styles`` key as ``[{"name": str, "fontformat": {...}}]``;
variants are never stored — they are derived from quantized field diffs
between each block's ``FontFormat`` and its style's template.

All functions here are data-only: the controller owns undo snapshots, dirty
flags and disk persistence.  ``FontFormat`` values are treated as live or
copied by the caller as appropriate.
"""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from utils.fontformat import FontFormat, TextTransformStack

# Fields entering the full-parameter signature (ungrouped clustering).
_SIGNATURE_FIELDS = (
    "font_family",
    "font_size",
    "text_effects",
    "frgb",
    "italic",
    "underline",
    "alignment",
    "vertical",
    "font_weight",
    "line_spacing",
    "letter_spacing",
    "line_spacing_type",
)

_FLOAT_QUANT = {
    "font_size": 0.5,
    "line_spacing": 0.05,
    "letter_spacing": 0.05,
}

IDENTITY_FIELDS = ("font_family", "vertical")

DIFF_FIELDS = (
    "font_size",
    "text_effects",
    "frgb",
    "italic",
    "underline",
    "strikeout",
    "alignment",
    "font_weight",
    "line_spacing",
    "letter_spacing",
    "standard_vertical_roman_alignment",
    "ligature_common",
    "ligature_discretionary",
    "ligature_contextual",
    "oldstyle_nums",
    "line_spacing_type",
    "text_transform",
    "glyph_slant_angle",
)

_VALID_FF_FIELDS = frozenset(FontFormat.__dataclass_fields__.keys())


def parse_fontformat(raw: Any) -> FontFormat:
    """Tolerantly coerce a serialized/project payload into a ``FontFormat``."""
    if isinstance(raw, FontFormat):
        return raw.deepcopy()
    if not isinstance(raw, Mapping):
        return FontFormat()
    try:
        return FontFormat(**copy.deepcopy(dict(raw)))
    except Exception:
        filtered = {
            key: copy.deepcopy(value)
            for key, value in raw.items()
            if key in _VALID_FF_FIELDS
        }
        try:
            return FontFormat(**filtered)
        except Exception:
            return FontFormat()


def _stack_key(value: Any) -> Any:
    if isinstance(value, TextTransformStack):
        return tuple(value)
    return value


def quantize_field(fname: str, value: Any) -> Any:
    """Return a hashable, noise-free comparison key for one field value."""
    if fname == "text_transform":
        return _stack_key(value)
    if fname == "text_effects":
        return value
    step = _FLOAT_QUANT.get(fname)
    if step is not None:
        try:
            return round(round(float(value) / step) * step, 4)
        except (TypeError, ValueError):
            return value
    if isinstance(value, (list, tuple)):
        try:
            return tuple(round(float(v), 2) for v in value)
        except (TypeError, ValueError):
            return tuple(value)
    return value


def compute_signature(ffmt: FontFormat) -> str:
    parts = [
        repr(quantize_field(fname, getattr(ffmt, fname)))
        for fname in _SIGNATURE_FIELDS
    ]
    return hashlib.md5("|".join(parts).encode()).hexdigest()[:12]


def compute_override(block_ffmt: FontFormat, base_ffmt: FontFormat) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    for fname in DIFF_FIELDS:
        bval = getattr(block_ffmt, fname)
        pval = getattr(base_ffmt, fname)
        if quantize_field(fname, bval) != quantize_field(fname, pval):
            overrides[fname] = bval
    return overrides


def override_key(overrides: Mapping[str, Any]) -> tuple:
    return tuple(
        (fname, quantize_field(fname, overrides[fname]))
        for fname in DIFF_FIELDS
        if fname in overrides
    )


def identity(ffmt: FontFormat) -> tuple[str, bool]:
    return (str(ffmt.font_family or ""), bool(ffmt.vertical))


def copy_value(value: Any) -> Any:
    if isinstance(value, TextTransformStack):
        return value
    return copy.deepcopy(value)


def apply_changed(ffmt: FontFormat, changed: Mapping[str, Any]) -> FontFormat:
    """Return a deepcopy of ``ffmt`` with *changed* fields written onto it."""
    new_ffmt = ffmt.deepcopy()
    for key, value in changed.items():
        if key in _VALID_FF_FIELDS:
            setattr(new_ffmt, key, copy_value(value))
    return new_ffmt


# ═══════════════════════════════════════════════════════════════════════
# Persistence (project JSON `base_styles`)
# ═══════════════════════════════════════════════════════════════════════


def load_base_styles(raw: Any, seed: FontFormat | None = None) -> list[dict]:
    """Parse project ``base_styles`` entries; seed one default when empty."""
    styles: list[dict] = []
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        for entry in raw:
            if not isinstance(entry, Mapping) or "fontformat" not in entry:
                continue
            styles.append(
                {
                    "name": str(entry.get("name") or ""),
                    "fontformat": parse_fontformat(entry.get("fontformat")),
                }
            )
    if not styles:
        seed_ffmt = parse_fontformat(seed) if seed is not None else FontFormat()
        styles.append(
            {
                "name": str(seed_ffmt.font_family or "Style"),
                "fontformat": seed_ffmt,
            }
        )
    return styles


def serialize_base_styles(styles: Iterable[Mapping[str, Any]]) -> list[dict]:
    payload: list[dict] = []
    for entry in styles or []:
        ffmt = parse_fontformat(entry.get("fontformat"))
        payload.append(
            {
                "name": str(entry.get("name") or ""),
                "fontformat": ffmt.to_serializable_dict(),
            }
        )
    return payload


def seed_from_style_names(blocks: Iterable[tuple[str, Any, FontFormat]]) -> list[dict]:
    """Seed base styles from non-empty block ``_style_name`` groups (upstream)."""
    styles: list[dict] = []
    seen: set[tuple[str, bool]] = set()
    for _pname, _bid, ffmt in blocks:
        name = str(getattr(ffmt, "_style_name", "") or "")
        if not name:
            continue
        ident = identity(ffmt)
        if ident in seen:
            continue
        seen.add(ident)
        rep = ffmt.deepcopy()
        rep._style_name = name
        styles.append({"name": name, "fontformat": rep})
    return styles


def unique_style_name(existing: Iterable[str], name: str) -> str:
    cleaned = str(name or "").strip() or "Style"
    names = {str(item) for item in existing}
    if cleaned not in names:
        return cleaned
    n = 2
    while f"{cleaned} {n}" in names:
        n += 1
    return f"{cleaned} {n}"


# ═══════════════════════════════════════════════════════════════════════
# Discovery
# ═══════════════════════════════════════════════════════════════════════


@dataclass
class VariantEntry:
    overrides: dict[str, Any] = field(default_factory=dict)
    blocks: list[tuple[str, Any]] = field(default_factory=list)
    key: tuple = ()

    @property
    def count(self) -> int:
        return len(self.blocks)

    @property
    def page_count(self) -> int:
        return len({page for page, _ in self.blocks})

    @property
    def is_pure(self) -> bool:
        return not self.overrides


@dataclass
class StyleEntry:
    signature: str
    fontformat: FontFormat
    blocks: list[tuple[str, Any]] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.blocks)

    @property
    def page_count(self) -> int:
        return len({page for page, _ in self.blocks})


@dataclass
class BaseStyleNode:
    base_index: int
    name: str
    fontformat: FontFormat
    pure: VariantEntry = field(default_factory=VariantEntry)
    variants: list[VariantEntry] = field(default_factory=list)

    @property
    def identity(self) -> tuple[str, bool]:
        return identity(self.fontformat)

    @property
    def total_count(self) -> int:
        return self.pure.count + sum(v.count for v in self.variants)

    @property
    def page_count(self) -> int:
        pages = {p for p, _ in self.pure.blocks}
        for variant in self.variants:
            pages |= {p for p, _ in variant.blocks}
        return len(pages)


@dataclass
class StyleTree:
    nodes: list[BaseStyleNode] = field(default_factory=list)
    ungrouped: list[StyleEntry] = field(default_factory=list)


def discover_style_tree(
    blocks: Iterable[tuple[str, Any, FontFormat]],
    base_styles: Sequence[Mapping[str, Any]],
) -> StyleTree:
    """Group *blocks* into base-style variants + ungrouped signatures.

    Duplicate identity keys among *base_styles*: first wins.  Zero-block base
    nodes remain visible so their template can still be edited.
    """
    id_map: dict[tuple[str, bool], dict] = {}
    for entry in base_styles or []:
        ffmt = parse_fontformat(entry.get("fontformat"))
        ident = identity(ffmt)
        if ident not in id_map:
            id_map[ident] = {
                "name": str(entry.get("name") or ffmt.font_family or ""),
                "fontformat": ffmt,
                "index": len(id_map),
            }
    node_map: dict[tuple[str, bool], BaseStyleNode] = {}
    for ident, data in id_map.items():
        node_map[ident] = BaseStyleNode(
            base_index=data["index"],
            name=data["name"],
            fontformat=data["fontformat"],
        )
    var_map: dict[tuple[str, bool], dict[tuple, VariantEntry]] = {
        key: {} for key in node_map
    }
    sig_map: dict[str, StyleEntry] = {}

    for page_name, bid, ffmt in blocks:
        ident = identity(ffmt)
        node = node_map.get(ident)
        if node is not None:
            overrides = compute_override(ffmt, node.fontformat)
            vkey = override_key(overrides)
            vmap = var_map[ident]
            entry = vmap.get(vkey)
            if entry is None:
                entry = VariantEntry(overrides=overrides, key=vkey)
                vmap[vkey] = entry
            entry.blocks.append((page_name, bid))
        else:
            sig = compute_signature(ffmt)
            entry = sig_map.get(sig)
            if entry is None:
                entry = StyleEntry(signature=sig, fontformat=ffmt.deepcopy())
                sig_map[sig] = entry
            entry.blocks.append((page_name, bid))

    tree = StyleTree()
    for ident, node in node_map.items():
        for entry in var_map[ident].values():
            if entry.is_pure:
                node.pure = entry
            else:
                node.variants.append(entry)
        node.variants.sort(key=lambda variant: variant.count, reverse=True)
        tree.nodes.append(node)
    tree.nodes.sort(key=lambda node: node.total_count, reverse=True)
    tree.ungrouped = sorted(sig_map.values(), key=lambda entry: entry.count, reverse=True)
    return tree


# ═══════════════════════════════════════════════════════════════════════
# Variant auto-naming (generated ASCII tokens — untranslated)
# ═══════════════════════════════════════════════════════════════════════

_TOKEN_ORDER = ["font_size"] + [f for f in DIFF_FIELDS if f != "font_size"]
_BOOL_TOKENS = {"italic": "I", "underline": "U", "strikeout": "S"}
_COLOR_FIELDS = {
    "frgb": "fg",
    "srgb": "st",
    "shadow_color": "sh",
    "gradient_start_color": "g0",
    "gradient_end_color": "g1",
}
_NUM_PREFIX = {
    "stroke_width": "stw",
    "line_spacing": "ls",
    "letter_spacing": "lsp",
    "opacity": "op",
    "shadow_radius": "shr",
    "shadow_strength": "shs",
    "shadow_offset": "sho",
    "gradient_angle": "ga",
    "gradient_size": "gs",
    "glyph_slant_angle": "slant",
}
_MAX_TOKENS = 4


def _fmt_num(value: float) -> str:
    return f"{value:g}"


def _fmt_color(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        try:
            return "#{:02X}{:02X}{:02X}".format(
                *(max(0, min(255, int(round(c)))) for c in value[:3])
            )
        except (ValueError, TypeError):
            pass
    return str(value)


def _override_token(fname: str, value: Any) -> str:
    value = quantize_field(fname, value)
    if fname == "font_size":
        return _fmt_num(float(value)) + "px"
    if fname in _BOOL_TOKENS:
        return _BOOL_TOKENS[fname] if value else "-" + _BOOL_TOKENS[fname]
    if fname in _COLOR_FIELDS:
        return _COLOR_FIELDS[fname] + _fmt_color(value)
    if fname == "alignment":
        return {0: "L", 1: "C", 2: "R"}.get(value, f"al{value}")
    if fname in _NUM_PREFIX:
        if isinstance(value, (list, tuple)):
            return (
                _NUM_PREFIX[fname]
                + "["
                + ",".join(_fmt_num(float(v)) for v in value)
                + "]"
            )
        return _NUM_PREFIX[fname] + _fmt_num(float(value))
    if fname == "text_transform":
        n = len(_stack_key(value))
        return f"T{n}" if n else "T-"
    if fname == "line_spacing_type":
        return "lsAbs" if value else "lsPct"
    if fname == "standard_vertical_roman_alignment":
        return "SVR" if value else "SVR-"
    if isinstance(value, bool):
        return f"{fname[:3]}{'+' if value else '-'}"
    if isinstance(value, (int, float)):
        return f"{fname[:3]}{_fmt_num(float(value))}"
    return f"{fname[:3]}:{value}"


def overrides_summary(overrides: Mapping[str, Any]) -> str:
    tokens: list[str] = []
    for fname in _TOKEN_ORDER:
        if fname in overrides:
            tokens.append(_override_token(fname, overrides[fname]))
            if len(tokens) >= _MAX_TOKENS:
                break
    rest = len(overrides) - len(tokens)
    label = " · ".join(tokens)
    if rest > 0:
        label += f" +{rest}"
    return label or "-"


def variant_display_name(base_name: str, overrides: Mapping[str, Any]) -> str:
    if not overrides:
        return base_name
    return f"{base_name} · {overrides_summary(overrides)}"


# ═══════════════════════════════════════════════════════════════════════
# Batch change lists
# ═══════════════════════════════════════════════════════════════════════


def build_flatten_changes(
    blocks: Iterable[tuple[str, Any, FontFormat]],
    base_style: Mapping[str, Any],
    changed: Mapping[str, Any],
) -> list[tuple[str, Any, FontFormat, FontFormat]]:
    """Flatten *changed* onto every block matching ``base_style.identity``.

    Caller must collect/apply before mutating the base style's identity so
    blocks are still matched by the old ``(font_family, vertical)`` key.
    """
    base_ffmt = parse_fontformat(base_style.get("fontformat"))
    target = identity(base_ffmt)
    changes: list[tuple[str, Any, FontFormat, FontFormat]] = []
    for page_name, bid, ffmt in blocks:
        if identity(ffmt) != target:
            continue
        changes.append(
            (page_name, bid, ffmt.deepcopy(), apply_changed(ffmt, changed))
        )
    return changes


def build_variant_changes(
    blocks: Iterable[tuple[str, Any, FontFormat]],
    targets: Iterable[tuple[str, Any]],
    changed: Mapping[str, Any],
) -> list[tuple[str, Any, FontFormat, FontFormat]]:
    """Write *changed* onto the explicit variant *targets* list."""
    by_key = {(page_name, bid): ffmt for page_name, bid, ffmt in blocks}
    changes: list[tuple[str, Any, FontFormat, FontFormat]] = []
    for key in targets:
        ffmt = by_key.get((key[0], key[1]))
        if ffmt is None:
            continue
        changes.append(
            (key[0], key[1], ffmt.deepcopy(), apply_changed(ffmt, changed))
        )
    return changes


def build_signature_changes(
    blocks: Iterable[tuple[str, Any, FontFormat]],
    signature: str,
    new_ffmt: FontFormat,
) -> list[tuple[str, Any, FontFormat, FontFormat]]:
    """Full-parameter replacement for every ungrouped block with *signature*."""
    changes: list[tuple[str, Any, FontFormat, FontFormat]] = []
    for page_name, bid, ffmt in blocks:
        if compute_signature(ffmt) != signature:
            continue
        changes.append((page_name, bid, ffmt.deepcopy(), new_ffmt.deepcopy()))
    return changes
