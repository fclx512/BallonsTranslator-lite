"""Python boundary for the QML main-window shell POC (PySide6 only).

This file intentionally does not import legacy ``ui/`` / ``utils.proj_imgtrans``
/ ``utils.textblock`` modules: those pull in QtWidgets (via ``qtpy``) and would
mix PyQt6/PySide6 in one process.  Instead it reads the project JSON shape
directly (``pages[name][].xyxy/text/translation/angle/fontformat``) and loads
images with ``QImageReader`` on a worker thread.

Data flow is one-way: QML binds read-only ``Property`` values and calls
``@Slot`` methods for user actions.  Canvas drag/zoom/pan happen locally in
QML; only the final geometry commit (``commitBlockMove`` / ``resizeBlock``)
crosses back into Python.  Those two slots are the future undo-stack commit
points.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter, OrderedDict
from dataclasses import asdict, dataclass, field, fields as dataclass_fields, replace as dataclass_replace
from pathlib import Path
from typing import Iterable, Sequence

from PySide6.QtCore import (
    QAbstractListModel,
    QBuffer,
    QCoreApplication,
    QEvent,
    QIODevice,
    QModelIndex,
    QObject,
    Property,
    QPointF,
    QProcess,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QCursor,
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QImageReader,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
)
from PySide6.QtQuick import QQuickImageProvider

from utils import shared
from utils.config import (
    json_dump_program_config,
    pcfg,
    save_text_styles,
    text_styles,
)
from utils.fontformat import (
    FontFormat,
    TEXT_TRANSFORM_GLYPH_SLANT_MAX,
    TEXT_TRANSFORM_GLYPH_SLANT_MIN,
    TEXT_TRANSFORM_PROJECTIVE_ROTATION_XY_MAX,
    TEXT_TRANSFORM_PROJECTIVE_ROTATION_XY_MIN,
    TEXT_TRANSFORM_PROJECTIVE_ROTATION_Z_MAX,
    TEXT_TRANSFORM_PROJECTIVE_ROTATION_Z_MIN,
    TEXT_TRANSFORM_SCALE_MAX,
    TEXT_TRANSFORM_SCALE_MIN,
    TEXT_TRANSFORM_TYPES,
    TextTransform,
    TextTransformStack,
    VerticalAlignment,
    coerce_text_transform_stack,
    create_text_transform,
    normalize_text_transform_value,
)
from utils.text_effects import (
    GlowEffect,
    HollowEffect,
    LinearGradientPaint,
    ShadowEffect,
    SolidPaint,
    TextEffectStack,
    TextFillEffect,
    coerce_text_effect_stack,
    effect_paint_fallback_color,
    primary_stroke,
    with_primary_stroke,
)
from utils.text_normalize import normalize_softbreaks

from . import bubble_edit_geometry as bubble_geom
from .config_persistence import (
    flush_config_save,
    save_config_now,
    schedule_config_save,
)
from . import global_styles_qml, point_align_ops, project_styles_qml, region_redetect_logic, workbench_extra, workbench_ops
from .batch_versions import BatchVersionStore as QmlBatchVersionStore
from .block_format_bubble import (
    BubbleShape,
    BubbleStyle,
    BubbleTail,
    bubble_payload_from,
    bubble_region,
    load_bubble_shape,
    normalize_bubble_payload,
)
from .block_format_effects import (
    effect_to_dict,
    filter_definitions,
    move_effect,
    new_effect,
    parse_color as parse_effect_color,
    with_effect_param,
)
from .block_text_renderer import (
    block_effect_padding,
    block_edit_layout,
    block_edit_plain_text,
    measure_block_render_metrics,
    paint_block_text_image,
)
from .rich_text_edit import rich_text_for_plain_edit
from .inpaint_bridge import InpaintBridge
from .pipeline_bridge import PipelineBridge, PipelineJob
from .project_styles_mixin import ProjectStylesMixin
from .region_redetect_bridge import RegionRedetectBridge
from .rich_text_edit import (
    plain_text_from_html,
    update_rich_text_for_edit,
)
from .settings_quickmenus import _CATALOG as _PIE_COMMAND_CATALOG
from .settings_quickmenus import _display_name as _pie_menu_display_name
from .settings_quickmenus import _normalize_menu as _normalize_pie_menu
from .settings_shortcuts import _DEFAULT_SHORTCUTS, default_keys_for
from .settings_typesetting import ensure_font_table
from .tcy_html import auto_tcy_plain_text, auto_tcy_rich_text
from .theme_bridge import ThemeBridge

_FONTFORMAT_FIELDS = frozenset(f.name for f in dataclass_fields(FontFormat))
_DEFAULT_FONT_FAMILIES = (
    "Microsoft YaHei UI",
    "Microsoft YaHei",
    "SimSun",
    "SimHei",
    "KaiTi",
    "Arial",
    "Times New Roman",
)


def _parse_fontformat(raw: dict) -> FontFormat:
    allowed = {k: v for k, v in raw.items() if k in _FONTFORMAT_FIELDS}
    try:
        return FontFormat(**allowed)
    except Exception:
        fallback = {
            k: raw[k]
            for k in (
                "font_family",
                "font_size",
                "vertical",
                "frgb",
                "srgb",
                "stroke_width",
                "alignment",
                "opacity",
                "line_spacing",
                "letter_spacing",
                "font_weight",
                "italic",
                "underline",
                "strikeout",
                "shadow_radius",
                "shadow_strength",
                "shadow_color",
                "shadow_offset",
                "shadow_include_stroke",
                "gradient_enabled",
                "gradient_start_color",
                "gradient_end_color",
                "gradient_angle",
                "gradient_size",
                "line_spacing_type",
                "standard_vertical_roman_alignment",
                "glyph_slant_angle",
            )
            if k in raw
        }
        try:
            return FontFormat(**fallback)
        except Exception:
            return FontFormat()

try:  # natsort is part of the portable env; keep a deterministic fallback.
    from natsort import natsorted as _natsorted
except Exception:  # pragma: no cover - fallback only
    def _natsorted(items: Iterable[str]) -> list[str]:
        def key(value: str):
            return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value)]
        return sorted(items, key=key)

_IMG_EXTS = frozenset({".bmp", ".jpg", ".jpeg", ".png", ".webp", ".jxl"})
_CANVAS_SCALE_MIN = 0.01
_CANVAS_SCALE_MAX = 10.0
_THUMB_PX = 96  # 48 logical px thumbnail at 2x for crisp high-DPI lists.
_IMAGE_CACHE_LIMIT = 4
# Unified repair: only these low-footprint models may remember an automatic
# repair choice; costly models always require an explicit Start click.
_LOW_COST_REPAIR_MODELS = frozenset({"lama_large_512px", "patchmatch"})
# Selecting a mask larger than this share of the page asks for confirmation
# even on low-cost models (protects against accidental huge jobs).
_REPAIR_AREA_CONFIRM_RATIO = 0.25

# Right-click canvas menu (legacy ui/context_menu_config.py order semantics).
# `act_ocr_fix` / `act_retranslate` stay out of QML: fork does not implement
# the AI-assist block actions.  normalize_breaks / reorder are fork commands
# already present in pcfg.context_menu_order.
_CONTEXT_MENU_DEFAULT_ORDER = [
    "copy", "paste", "delete", "delete_mask", "delete_recover",
    "copy_src", "paste_src",
    "---",
    "apply_fontformat", "reset_angle", "squeeze", "auto_layout", "normalize_breaks",
    "---",
    "reorder",
    "---",
    "align", "merge", "behavior",
    "---",
    "translate", "ocr", "ocr_translate", "ocr_translate_inpaint", "inpaint",
]
_CONTEXT_MENU_IDS = frozenset(
    cmd for cmd in _CONTEXT_MENU_DEFAULT_ORDER if cmd != "---"
)



def _as_str_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [line for line in value.splitlines()] or [value]
    if isinstance(value, (list, tuple)):
        result: list[str] = []
        for item in value:
            if item is None:
                continue
            text = str(item)
            if text != "":
                result.append(text)
        return result
    return [str(value)]


def _as_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_source_font_size(value) -> float | None:
    if type(value) in (int, float) and 0 < value <= 1e7:
        return float(value)
    return None


def _as_rgb(value, default: tuple[int, int, int] = (0, 0, 0)) -> tuple[int, int, int]:
    try:
        parts = list(value)[:3]
        if len(parts) == 3:
            return tuple(max(0, min(255, int(round(float(p))))) for p in parts)  # type: ignore[return-value]
    except (TypeError, ValueError):
        pass
    return default


_CJK_PATTERN = re.compile(r"[\uac00-\ud7a3\u3040-\u30ff\u4e00-\u9FFF]")


def _source_text_from_lines(lines: list[str]) -> str:
    """Join source lines the same way legacy ``TextBlock.get_text`` does."""
    text = ""
    for line in lines or []:
        part = str(line)
        if (
            text
            and part
            and text[-1].isalpha()
            and part[0].isalpha()
            and _CJK_PATTERN.search(text[-1]) is None
            and _CJK_PATTERN.search(part[0]) is None
        ):
            text += " "
        text += part
    return text.strip()


def _json_number(value) -> int | float:
    number = float(value)
    if abs(number - round(number)) < 1e-9:
        return int(round(number))
    return number


def _rgb_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(v))) for v in list(rgb)[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def _normalize_hex_color(value, default: str = "#000000") -> str:
    parsed = _parse_color_value(value)
    return _rgb_hex(parsed) if parsed is not None else default


def _parse_color_value(value) -> tuple[int, int, int] | None:
    if isinstance(value, QColor):
        if not value.isValid():
            return None
        return (value.red(), value.green(), value.blue())
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            return tuple(max(0, min(255, int(round(float(v))))) for v in value[:3])  # type: ignore[return-value]
        except (TypeError, ValueError):
            return None
    text = str(value or "").strip()
    if not text:
        return None
    color = QColor(text)
    if color.isValid():
        return (color.red(), color.green(), color.blue())
    return None


def _format_number(value: float) -> str:
    number = float(value)
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return f"{number:g}"


def _json_safe(value):
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    try:
        return _json_safe(value.to_serializable_dict())
    except Exception:
        return str(value)


def _command_label(command) -> str:
    if isinstance(command, _MaskCommand):
        return str(command.label or "") or QCoreApplication.translate("UndoCommand", "Mask Paint")
    if isinstance(command, _TextCommand):
        return str(command.label or "") or QCoreApplication.translate("UndoCommand", "Text Edit")
    if isinstance(command, _GeometryCommand):
        kind = str(getattr(command, "kind", ""))
        if kind == "squeeze":
            return QCoreApplication.translate("UndoCommand", "Squeeze")
        if kind == "align":
            return QCoreApplication.translate("Canvas", "Align")
        if kind == "move":
            return QCoreApplication.translate("UndoCommand", "Move Blocks")
        return QCoreApplication.translate("UndoCommand", "Resize Block")
    if isinstance(command, _AngleCommand):
        return QCoreApplication.translate("UndoCommand", "Reset Rotation")
    if isinstance(command, _BlocksCommand):
        kind = str(getattr(command, "kind", ""))
        if kind == "redetect":
            return QCoreApplication.translate("UndoCommand", "Region Re-detect")
        if kind == "paste":
            return QCoreApplication.translate("UndoCommand", "Paste")
        if kind == "delete":
            return QCoreApplication.translate("UndoCommand", "Delete")
        if kind == "create":
            return QCoreApplication.translate("UndoCommand", "Create Text Block")
        return QCoreApplication.translate("UndoCommand", "Merge Text Blocks")
    if isinstance(command, _OrderCommand):
        if str(getattr(command, "kind", "")) == "move":
            return QCoreApplication.translate("UndoCommand", "Reorder Text Blocks")
        return QCoreApplication.translate("MainWindow", "Path Reorder")
    if isinstance(command, _InpaintCommand):
        label = str(getattr(command, "label", "") or "")
        if label:
            return label
        if str(getattr(command, "kind", "")) == "photoshop":
            return QCoreApplication.translate("DrawingPanel", "Refresh from Photoshop")
        return QCoreApplication.translate("UndoCommand", "Background Fill")
    return str(getattr(command, "kind", "Edit") or "Edit")


def _command_page_name(command) -> str:
    if isinstance(command, _MaskCommand):
        return str(command.page_name or "")
    if isinstance(command, (_GeometryCommand, _OrderCommand, _AngleCommand)):
        return str(getattr(command, "page_name", "") or "")
    if isinstance(command, _BlocksCommand):
        pages = getattr(command, "pages", None) or []
        return str(pages[0][0]) if pages else ""
    if isinstance(command, _TextCommand):
        entries = getattr(command, "entries", None) or []
        if entries:
            return str(entries[0][0])
        geometry = getattr(command, "geometry", None) or []
        if geometry:
            return str(geometry[0][0])
        return ""
    if isinstance(command, _InpaintCommand):
        entries = getattr(command, "entries", None) or []
        if entries:
            return str(entries[0][0])
        return str(getattr(command, "mask_page_name", "") or "")
    return ""


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass


_TXT_PAGE_START_PATTERN = re.compile(r"^###\s+", re.MULTILINE)
_TXT_BLK_ID_PATTERN = re.compile(r"^\d+\.", re.MULTILINE)


def _parse_txt_translation(file_path: str) -> list[dict]:
    """Parse the legacy ``dump_txt`` format into ``[{page_name, blk_list}]``."""
    with open(file_path, "r", encoding="utf8") as handle:
        content = handle.read()
    page_start = None
    page_list: list[dict] = []
    for matched in _TXT_PAGE_START_PATTERN.finditer(content):
        start = matched.start()
        if page_start is not None:
            page_list.append({"page_content": content[page_start:start]})
        page_start = start
    if page_start is not None:
        page_list.append({"page_content": content[page_start:]})

    for page_dict in page_list:
        page_content = page_dict["page_content"]
        page_dict["page_name"] = _TXT_PAGE_START_PATTERN.sub(
            "", page_content.split("\n")[0]
        ).strip()
        blkid_start = blkid_end = None
        blk_list: list[str] = []
        for matched in _TXT_BLK_ID_PATTERN.finditer(page_content):
            start, end = matched.span()
            if blkid_start is not None:
                blk_list.append(page_content[blkid_end:start].strip())
            blkid_start = start
            blkid_end = end
        if blkid_start is not None:
            blk_list.append(page_content[blkid_end:].strip())
        page_dict["blk_list"] = blk_list
    return page_list


def _coerce_effect_stack(value) -> TextEffectStack:
    if isinstance(value, TextEffectStack):
        return value
    try:
        return coerce_text_effect_stack(value)
    except Exception:
        return TextEffectStack()


def _coerce_transform_stack(value) -> TextTransformStack:
    if isinstance(value, TextTransformStack):
        return value
    if isinstance(value, TextTransform):
        return TextTransformStack((value,))
    try:
        return coerce_text_transform_stack(value)
    except Exception:
        try:
            transforms = [
                coerce_text_transform_stack([item])[0] for item in list(value or [])
            ]
            return TextTransformStack(tuple(transforms))
        except Exception:
            return TextTransformStack()


class BlockRecord:
    """TextBlock-compatible view backed by a real legacy ``FontFormat``.

    Legacy callers may still pass/read flat fields (``font_size``, ``frgb``,
    ``stroke_width``, ``shadow_*``, ``gradient_*`` ...).  They are views over
    ``font_format`` and its immutable ``TextEffectStack`` /
    ``TextTransformStack`` so the QML process shares legacy load/save semantics
    without importing QtWidgets.
    """

    def __init__(
        self,
        bid: int,
        xyxy: Sequence[float],
        angle: float = 0.0,
        source_lines: list[str] | None = None,
        translation: str = "",
        rich_text: str = "",
        font_format: FontFormat | dict | None = None,
        fontformat: FontFormat | dict | None = None,
        src_is_vertical: bool | None = None,
        lines: list | None = None,
        tags: dict | None = None,
        merged: bool = False,
        selected: bool = False,
        dirty: bool = False,
        bubble: dict | BubbleStyle | None = None,
        bubble_shape: object | None = None,
        bubble_layout: bool = False,
        bubble_group: str | None = None,
        det_model: str | None = None,
        detected_font_size: float = -1.0,
        source_font_size: float | None = None,
        **legacy,
    ) -> None:
        self.bid = int(bid)
        self.xyxy = [float(v) for v in list(xyxy)[:4]]
        self.angle = float(angle or 0.0)
        self.source_lines = list(source_lines or [])
        self.translation = str(translation or "")
        self.rich_text = str(rich_text or "")
        self.lines = lines if isinstance(lines, list) else []
        self.tags = tags if isinstance(tags, dict) else {}
        self.merged = bool(merged)
        self.selected = bool(selected)
        self.dirty = bool(dirty)
        self.det_model = str(det_model) if det_model else None
        self._detected_font_size = _as_float(detected_font_size, -1.0)
        self._source_font_size = _as_source_font_size(source_font_size)
        raw_ff = font_format if font_format is not None else fontformat
        if isinstance(raw_ff, FontFormat):
            ff = raw_ff
        elif isinstance(raw_ff, dict):
            ff = _parse_fontformat(raw_ff)
        else:
            ff = FontFormat()
        if not str(ff.font_family or "").strip():
            ff.font_family = "Microsoft YaHei UI"
        self._font_format = ff
        if "font_format" in legacy:
            legacy.pop("font_format", None)
        if "fontformat" in legacy:
            legacy.pop("fontformat", None)
        self._apply_legacy_format_kwargs(legacy)
        self._bubble = None
        self._bubble_shape = None
        self._bubble_layout = bool(bubble_layout)
        self._bubble_group = None
        self.bubble = bubble
        self.bubble_shape = bubble_shape
        if isinstance(bubble_layout, bool):
            self._bubble_layout = bubble_layout
        self.bubble_group = bubble_group
        self.src_is_vertical = bool(self.vertical) if src_is_vertical is None else bool(src_is_vertical)

    @property
    def font_format(self) -> FontFormat:
        return self._font_format

    @font_format.setter
    def font_format(self, value) -> None:
        if isinstance(value, FontFormat):
            self._font_format = value
        elif isinstance(value, dict):
            self._font_format = _parse_fontformat(value)
        else:
            raise TypeError("font_format requires FontFormat or dict")

    @property
    def fontformat(self) -> FontFormat:
        return self._font_format

    @fontformat.setter
    def fontformat(self, value) -> None:
        self.font_format = value

    def _apply_legacy_format_kwargs(self, legacy: dict) -> None:
        if not legacy:
            return
        aliases = {
            "shadow_rgb": "shadow_color",
            "bold": "bold",
        }
        ordered = [
            "font_family", "font_size", "vertical", "alignment", "frgb",
            "stroke_width", "srgb", "stroke_color_custom", "opacity",
            "line_spacing", "letter_spacing", "font_weight", "italic",
            "underline", "strikeout", "line_spacing_type",
            "standard_vertical_roman_alignment", "vertical_alignment",
            "ligature_common", "ligature_discretionary",
            "ligature_contextual", "oldstyle_nums", "_style_name",
            "shadow_radius", "shadow_strength", "shadow_color",
            "shadow_offset", "shadow_include_stroke",
            "gradient_enabled", "gradient_start_color",
            "gradient_end_color", "gradient_angle", "gradient_size",
        ]
        rest = dict(legacy)
        effects = rest.pop("text_effects", None)
        transforms = rest.pop("text_transform", None)
        slant = rest.pop("glyph_slant_angle", None)
        keys = ordered + [k for k in rest if k not in ordered]
        for key in keys:
            if key not in rest:
                continue
            target = aliases.get(key, key)
            value = rest[key]
            try:
                if target == "bold":
                    if bool(value):
                        self._font_format.font_weight = 700
                    continue
                if target == "font_weight":
                    self._font_format.font_weight = (
                        None if value is None else int(value)
                    )
                    continue
                if target in ("frgb", "srgb", "shadow_color", "gradient_start_color", "gradient_end_color"):
                    setattr(self._font_format, target, [int(v) for v in _as_rgb(value)])
                    continue
                if target == "shadow_offset":
                    parts = list(value) if isinstance(value, (list, tuple)) else [0.0, 0.0]
                    x = _as_float(parts[0] if len(parts) > 0 else 0.0)
                    y = _as_float(parts[1] if len(parts) > 1 else 0.0)
                    self._font_format.shadow_offset = [x, y]
                    continue
                if target in _FONTFORMAT_FIELDS:
                    setattr(self._font_format, target, value)
            except Exception:
                continue
        if effects is not None:
            self._font_format.text_effects = _coerce_effect_stack(effects)
        if transforms is not None:
            self._font_format.text_transform = _coerce_transform_stack(transforms)
        if slant is not None:
            self.glyph_slant_angle = slant

    # ── legacy FontFormat flat views ─────────────────────────

    @property
    def text_effects(self) -> TextEffectStack:
        return self._font_format.text_effects

    @text_effects.setter
    def text_effects(self, value) -> None:
        self._font_format.text_effects = _coerce_effect_stack(value)

    @property
    def text_transform(self) -> TextTransformStack:
        return self._font_format.text_transform

    @text_transform.setter
    def text_transform(self, value) -> None:
        self._font_format.text_transform = _coerce_transform_stack(value)

    @property
    def glyph_slant_angle(self) -> float:
        return float(getattr(self._font_format, "glyph_slant_angle", 0.0) or 0.0)

    @glyph_slant_angle.setter
    def glyph_slant_angle(self, value) -> None:
        try:
            normalized = normalize_text_transform_value(
                float(value),
                TEXT_TRANSFORM_GLYPH_SLANT_MIN,
                TEXT_TRANSFORM_GLYPH_SLANT_MAX,
            )
        except (TypeError, ValueError):
            normalized = 0.0
        self._font_format.glyph_slant_angle = normalized

    @property
    def font_family(self) -> str:
        return str(self._font_format.font_family or "Microsoft YaHei UI")

    @font_family.setter
    def font_family(self, value) -> None:
        self._font_format.font_family = str(value or "Microsoft YaHei UI")

    @property
    def font_size(self) -> float:
        try:
            return max(1.0, float(self._font_format.font_size))
        except (TypeError, ValueError):
            return 24.0

    @font_size.setter
    def font_size(self, value) -> None:
        try:
            self._font_format.font_size = max(1.0, float(value))
        except (TypeError, ValueError):
            pass

    @property
    def vertical(self) -> bool:
        return bool(self._font_format.vertical)

    @vertical.setter
    def vertical(self, value) -> None:
        self._font_format.vertical = bool(value)

    @property
    def alignment(self) -> int:
        return _as_int(self._font_format.alignment, 0)

    @alignment.setter
    def alignment(self, value) -> None:
        self._font_format.alignment = _as_int(value, 0)

    @property
    def frgb(self) -> tuple[int, int, int]:
        return _as_rgb(self._font_format.frgb)

    @frgb.setter
    def frgb(self, value) -> None:
        self._font_format.frgb = [int(v) for v in _as_rgb(value)]

    @property
    def srgb(self) -> tuple[int, int, int]:
        try:
            return _as_rgb(self._font_format.srgb)
        except Exception:
            return (0, 0, 0)

    @srgb.setter
    def srgb(self, value) -> None:
        self._font_format.srgb = [int(v) for v in _as_rgb(value)]

    @property
    def stroke_width(self) -> float:
        try:
            return max(0.0, float(self._font_format.stroke_width))
        except (TypeError, ValueError):
            return 0.0

    @stroke_width.setter
    def stroke_width(self, value) -> None:
        try:
            self._font_format.stroke_width = max(0.0, float(value))
        except (TypeError, ValueError):
            pass

    @property
    def stroke_color_custom(self) -> bool:
        return bool(getattr(self._font_format, "stroke_color_custom", False))

    @stroke_color_custom.setter
    def stroke_color_custom(self, value) -> None:
        self._font_format.stroke_color_custom = bool(value)

    @property
    def stroke_rgb(self) -> tuple[int, int, int]:
        try:
            return _as_rgb(
                self._font_format.effective_stroke_color(
                    auto_follow=bool(getattr(pcfg, "stroke_auto_follow", True))
                )
            )
        except Exception:
            return (255, 255, 255)

    @stroke_rgb.setter
    def stroke_rgb(self, value) -> None:
        rgb = _as_rgb(value, (255, 255, 255))
        stroke = primary_stroke(self._font_format.text_effects)
        if stroke is not None:
            self._font_format.text_effects = with_primary_stroke(
                self._font_format.text_effects, paint=SolidPaint(rgb)
            )
        else:
            self._font_format.srgb = list(rgb)

    @property
    def opacity(self) -> float:
        try:
            return max(0.0, min(1.0, float(self._font_format.opacity)))
        except (TypeError, ValueError):
            return 1.0

    @opacity.setter
    def opacity(self, value) -> None:
        try:
            clamped = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            clamped = 1.0
        self._font_format.opacity = clamped

    @property
    def line_spacing(self) -> float:
        return _as_float(getattr(self._font_format, "line_spacing", 1.2), 1.2)

    @line_spacing.setter
    def line_spacing(self, value) -> None:
        self._font_format.line_spacing = _as_float(value, 1.2)

    @property
    def letter_spacing(self) -> float:
        return _as_float(getattr(self._font_format, "letter_spacing", 1.0), 1.0)

    @letter_spacing.setter
    def letter_spacing(self, value) -> None:
        self._font_format.letter_spacing = _as_float(value, 1.0)

    @property
    def font_weight(self) -> int:
        value = getattr(self._font_format, "font_weight", None)
        try:
            return int(value) if value is not None else 0
        except (TypeError, ValueError):
            return 0

    @font_weight.setter
    def font_weight(self, value) -> None:
        self._font_format.font_weight = None if value is None else int(value)

    @property
    def bold(self) -> bool:
        return self.font_weight >= 600

    @bold.setter
    def bold(self, value) -> None:
        self.font_weight = 700 if bool(value) else 400

    @property
    def italic(self) -> bool:
        return bool(self._font_format.italic)

    @italic.setter
    def italic(self, value) -> None:
        self._font_format.italic = bool(value)

    @property
    def underline(self) -> bool:
        return bool(self._font_format.underline)

    @underline.setter
    def underline(self, value) -> None:
        self._font_format.underline = bool(value)

    @property
    def strikeout(self) -> bool:
        return bool(getattr(self._font_format, "strikeout", False))

    @strikeout.setter
    def strikeout(self, value) -> None:
        self._font_format.strikeout = bool(value)

    @property
    def shadow_radius(self) -> float:
        try:
            return max(0.0, float(self._font_format.shadow_radius))
        except (TypeError, ValueError):
            return 0.0

    @shadow_radius.setter
    def shadow_radius(self, value) -> None:
        try:
            self._font_format.shadow_radius = max(0.0, float(value))
        except (TypeError, ValueError):
            pass

    @property
    def shadow_strength(self) -> float:
        try:
            return max(0.0, float(self._font_format.shadow_strength))
        except (TypeError, ValueError):
            return 1.0

    @shadow_strength.setter
    def shadow_strength(self, value) -> None:
        try:
            self._font_format.shadow_strength = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            pass

    @property
    def shadow_rgb(self) -> tuple[int, int, int]:
        try:
            return _as_rgb(self._font_format.shadow_color)
        except Exception:
            return (0, 0, 0)

    @shadow_rgb.setter
    def shadow_rgb(self, value) -> None:
        self._font_format.shadow_color = [int(v) for v in _as_rgb(value)]

    @property
    def shadow_color(self) -> tuple[int, int, int]:
        return self.shadow_rgb

    @shadow_color.setter
    def shadow_color(self, value) -> None:
        self.shadow_rgb = value

    @property
    def shadow_offset(self) -> tuple[float, float]:
        try:
            raw = list(self._font_format.shadow_offset)
            return (
                _as_float(raw[0] if len(raw) > 0 else 0.0),
                _as_float(raw[1] if len(raw) > 1 else 0.0),
            )
        except Exception:
            return (0.0, 0.0)

    @shadow_offset.setter
    def shadow_offset(self, value) -> None:
        try:
            raw = list(value)
            self._font_format.shadow_offset = [
                _as_float(raw[0] if len(raw) > 0 else 0.0),
                _as_float(raw[1] if len(raw) > 1 else 0.0),
            ]
        except Exception:
            pass

    @property
    def shadow_include_stroke(self) -> bool:
        try:
            return bool(self._font_format.shadow_include_stroke)
        except Exception:
            return False

    @shadow_include_stroke.setter
    def shadow_include_stroke(self, value) -> None:
        try:
            self._font_format.shadow_include_stroke = bool(value)
        except Exception:
            pass

    @property
    def gradient_enabled(self) -> bool:
        try:
            return bool(self._font_format.gradient_enabled)
        except Exception:
            return False

    @gradient_enabled.setter
    def gradient_enabled(self, value) -> None:
        self._font_format.gradient_enabled = bool(value)

    @property
    def gradient_start_color(self) -> tuple[int, int, int]:
        try:
            return _as_rgb(self._font_format.gradient_start_color)
        except Exception:
            return (0, 0, 0)

    @gradient_start_color.setter
    def gradient_start_color(self, value) -> None:
        self._font_format.gradient_start_color = [int(v) for v in _as_rgb(value)]

    @property
    def gradient_end_color(self) -> tuple[int, int, int]:
        try:
            return _as_rgb(self._font_format.gradient_end_color)
        except Exception:
            return (255, 255, 255)

    @gradient_end_color.setter
    def gradient_end_color(self, value) -> None:
        self._font_format.gradient_end_color = [int(v) for v in _as_rgb(value)]

    @property
    def gradient_angle(self) -> float:
        try:
            return float(self._font_format.gradient_angle)
        except (TypeError, ValueError):
            return 0.0

    @gradient_angle.setter
    def gradient_angle(self, value) -> None:
        try:
            self._font_format.gradient_angle = float(value)
        except (TypeError, ValueError):
            pass

    @property
    def gradient_size(self) -> float:
        try:
            return float(self._font_format.gradient_size)
        except (TypeError, ValueError):
            return 1.0

    @gradient_size.setter
    def gradient_size(self, value) -> None:
        try:
            self._font_format.gradient_size = float(value)
        except (TypeError, ValueError):
            pass

    @property
    def line_spacing_type(self) -> int:
        return _as_int(getattr(self._font_format, "line_spacing_type", 0), 0)

    @line_spacing_type.setter
    def line_spacing_type(self, value) -> None:
        self._font_format.line_spacing_type = _as_int(value, 0)

    @property
    def standard_vertical_roman_alignment(self) -> bool:
        return bool(
            getattr(self._font_format, "standard_vertical_roman_alignment", True)
        )

    @standard_vertical_roman_alignment.setter
    def standard_vertical_roman_alignment(self, value) -> None:
        self._font_format.standard_vertical_roman_alignment = bool(value)

    @property
    def vertical_alignment(self) -> int:
        try:
            return max(
                0,
                min(2, int(getattr(self._font_format, "vertical_alignment", 1))),
            )
        except (TypeError, ValueError):
            return 1

    @vertical_alignment.setter
    def vertical_alignment(self, value) -> None:
        try:
            self._font_format.vertical_alignment = VerticalAlignment(
                max(0, min(2, int(value)))
            )
        except (TypeError, ValueError):
            self._font_format.vertical_alignment = VerticalAlignment.Center

    @property
    def ligature_common(self) -> str:
        value = str(getattr(self._font_format, "ligature_common", "default"))
        return value if value in ("default", "enabled", "disabled") else "default"

    @ligature_common.setter
    def ligature_common(self, value) -> None:
        text = str(value or "default").strip().lower()
        self._font_format.ligature_common = (
            text if text in ("default", "enabled", "disabled") else "default"
        )

    @property
    def ligature_discretionary(self) -> str:
        value = str(
            getattr(self._font_format, "ligature_discretionary", "enabled")
        )
        return value if value in ("default", "enabled", "disabled") else "enabled"

    @ligature_discretionary.setter
    def ligature_discretionary(self, value) -> None:
        text = str(value or "enabled").strip().lower()
        self._font_format.ligature_discretionary = (
            text if text in ("default", "enabled", "disabled") else "enabled"
        )

    @property
    def ligature_contextual(self) -> str:
        value = str(getattr(self._font_format, "ligature_contextual", "default"))
        return value if value in ("default", "enabled", "disabled") else "default"

    @ligature_contextual.setter
    def ligature_contextual(self, value) -> None:
        text = str(value or "default").strip().lower()
        self._font_format.ligature_contextual = (
            text if text in ("default", "enabled", "disabled") else "default"
        )

    @property
    def oldstyle_nums(self) -> str:
        value = str(getattr(self._font_format, "oldstyle_nums", "default"))
        return value if value in ("default", "enabled", "disabled") else "default"

    @oldstyle_nums.setter
    def oldstyle_nums(self, value) -> None:
        text = str(value or "default").strip().lower()
        self._font_format.oldstyle_nums = (
            text if text in ("default", "enabled", "disabled") else "default"
        )

    def effective_stroke_color(self, auto_follow: bool = True) -> list[int]:
        try:
            return list(
                self._font_format.effective_stroke_color(auto_follow=auto_follow)
            )
        except Exception:
            return [255, 255, 255]

    # ── block bubble / flow shape data ──────────────────────

    @property
    def bubble(self) -> dict | None:
        return self._bubble

    @bubble.setter
    def bubble(self, value) -> None:
        if value is None:
            self._bubble = None
            return
        self._bubble = normalize_bubble_payload(value)

    @property
    def bubble_shape(self) -> BubbleShape | None:
        return self._bubble_shape

    @bubble_shape.setter
    def bubble_shape(self, value) -> None:
        shape = load_bubble_shape(value)
        self._bubble_shape = shape
        if shape is None:
            self._bubble_group = None

    @property
    def bubble_layout(self) -> bool:
        return bool(self._bubble_layout and self._bubble_shape is not None)

    @bubble_layout.setter
    def bubble_layout(self, value) -> None:
        self._bubble_layout = bool(value)

    @property
    def bubble_group(self) -> str | None:
        return self._bubble_group

    @bubble_group.setter
    def bubble_group(self, value) -> None:
        if (
            value is not None
            and self._bubble_shape is not None
            and isinstance(value, str)
            and re.fullmatch(r"[0-9a-f]{32}", value) is not None
        ):
            self._bubble_group = value
        else:
            self._bubble_group = None

    def rect(self) -> QRectF:
        x1, y1, x2, y2 = self.xyxy
        return QRectF(x1, y1, max(1.0, x2 - x1), max(1.0, y2 - y1))


@dataclass
class _GeometryCommand:
    """One undoable canvas geometry transaction (single or multi-page)."""

    kind: str
    page_name: str
    entries: list[tuple[int, list[float], list[float]]]
    other_pages: list[tuple[str, list[tuple[int, list[float], list[float]]]]] = field(default_factory=list)


@dataclass
class _TextCommand:
    """One undoable source/translation/style transaction (multi-block/page)."""

    kind: str
    entries: list[tuple[str, int, dict, dict]]
    geometry: list[tuple[str, int, list[float], list[float]]] = field(default_factory=list)
    label: str = ""


@dataclass
class _AngleCommand:
    """One undoable block rotation transaction (reset angle)."""

    kind: str
    page_name: str
    entries: list[tuple[int, float, float]]


@dataclass
class _MaskCommand:
    """One undoable mask transaction storing before/after page masks."""

    kind: str
    page_name: str
    before: QImage
    after: QImage
    label: str = "Mask Paint"


@dataclass
class _BlocksCommand:
    """One undoable page block-list replacement (merge/delete workbench)."""

    kind: str
    pages: list[tuple[str, list, list, list, list]]
    image_entry: tuple | None = None
    mask_page_name: str = ""
    mask_before: QImage | None = None
    mask_after: QImage | None = None


@dataclass
class _OrderCommand:
    """One undoable in-page block order transaction (path reorder)."""

    kind: str
    page_name: str
    before_ids: list[int]
    after_ids: list[int]


@dataclass
class _InpaintCommand:
    """One undoable inpainted-layer pixel transaction."""

    kind: str
    entries: list[tuple]
    label: str = ""
    mask_page_name: str = ""
    mask_before: QImage | None = None
    mask_after: QImage | None = None
    text_entries: list[tuple] = field(default_factory=list)


@dataclass
class _DrawingCommand:
    """One undoable patch on the in-memory drawing layer."""

    page_name: str
    rect: tuple[int, int, int, int]
    before: QImage
    after: QImage
    label: str = ""


_TEXT_SNAPSHOT_FIELDS = (
    "source_lines",
    "translation",
    "rich_text",
    "font_format",
    "src_is_vertical",
    "bubble",
    "bubble_shape",
    "bubble_layout",
    "bubble_group",
    "_source_font_size",
    "angle",
)


def _snapshot_block(blk: BlockRecord) -> dict:
    snap: dict = {}
    for name in _TEXT_SNAPSHOT_FIELDS:
        value = getattr(blk, name)
        if name == "font_format":
            snap[name] = copy.deepcopy(value)
        elif name == "bubble" and isinstance(value, dict):
            snap[name] = copy.deepcopy(value)
        elif isinstance(value, list):
            snap[name] = list(value)
        elif isinstance(value, tuple):
            snap[name] = tuple(value)
        else:
            snap[name] = value
    return snap


def _restore_block_snapshot(blk: BlockRecord, snap: dict) -> None:
    for name in _TEXT_SNAPSHOT_FIELDS:
        if name not in snap:
            continue
        value = snap[name]
        if name == "font_format":
            blk.font_format = copy.deepcopy(value)
        elif name == "bubble" and isinstance(value, dict):
            blk.bubble = copy.deepcopy(value)
        elif name == "bubble_shape":
            blk.bubble_shape = value
        elif name == "angle":
            blk.angle = _as_float(value, 0.0)
        elif isinstance(value, list):
            setattr(blk, name, list(value))
        elif isinstance(value, tuple):
            setattr(blk, name, tuple(value))
        else:
            setattr(blk, name, value)


def _apply_rich_text_edit(
    markup: str, before_plain: str, after_plain: str
) -> str | None:
    """Best-effort rich-text preservation for one plain-text edit."""
    try:
        return update_rich_text_for_edit(markup, after_plain, before_plain)
    except Exception:
        return None


def _map_bubble_shape_rect(
    blk: BlockRecord, source_rect: Sequence[float], target_rect: Sequence[float]
) -> None:
    """Keep bubble_shape.frame aligned with block geometry transactions.

    QML renders the contour scaled to the block rect, while the project format
    stores its unrotated page frame separately.  Move/resize/align and their
    undo/redo must transform that frame too, matching legacy
    ``TextBlock.translate_layout_frames`` / ``saved_rect`` semantics; otherwise
    auto layout reads a stale frame and snaps the block back after moving it.
    """
    shape = blk.bubble_shape
    if shape is None:
        return
    sx, sy, ex, ey = (float(v) for v in list(source_rect)[:4])
    tx, ty, tex, tey = (float(v) for v in list(target_rect)[:4])
    sw, sh = ex - sx, ey - sy
    tw, th = tex - tx, tey - ty
    if sw <= 0.0 or sh <= 0.0 or tw <= 0.0 or th <= 0.0:
        return
    fx, fy, fw, fh = shape.frame
    frame = (
        tx + (fx - sx) / sw * tw,
        ty + (fy - sy) / sh * th,
        fw / sw * tw,
        fh / sh * th,
    )
    if all(abs(a - b) <= 1e-9 for a, b in zip(frame, shape.frame)):
        return
    blk.bubble_shape = BubbleShape(frame, shape.nodes)


@dataclass
class PageData:
    name: str
    original_path: str
    base_path: str
    width: int = 0
    height: int = 0
    blocks: list[BlockRecord] = field(default_factory=list)
    raw_blocks: list = field(default_factory=list)
    mask_image: QImage | None = None
    drawing_image: QImage | None = None


def _parse_block(raw: dict, bid: int) -> BlockRecord:
    raw = raw if isinstance(raw, dict) else {}
    fontformat = raw.get("fontformat")
    if not isinstance(fontformat, dict):
        fontformat = {}

    xyxy_raw = raw.get("xyxy")
    if not isinstance(xyxy_raw, (list, tuple)) or len(xyxy_raw) < 4:
        lines = raw.get("lines") or []
        points: list[tuple[float, float]] = []
        for line in lines:
            if isinstance(line, (list, tuple)):
                for pt in line:
                    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                        points.append((_as_float(pt[0]), _as_float(pt[1])))
        if points:
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            xyxy_raw = [min(xs), min(ys), max(xs), max(ys)]
        else:
            xyxy_raw = [0, 0, 0, 0]
    x1, y1, x2, y2 = (_as_float(v) for v in list(xyxy_raw)[:4])
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1

    flat = {k: raw[k] for k in _FONTFORMAT_FIELDS if k in raw}
    if "alignment" not in flat and "_alignment" in raw:
        flat["alignment"] = raw["_alignment"]
    if "frgb" not in flat and any(k in raw for k in ("fg_r", "fg_g", "fg_b")):
        flat["frgb"] = [raw.get("fg_r", 0), raw.get("fg_g", 0), raw.get("fg_b", 0)]
    if "srgb" not in flat and any(k in raw for k in ("bg_r", "bg_g", "bg_b")):
        flat["srgb"] = [raw.get("bg_r", 0), raw.get("bg_g", 0), raw.get("bg_b", 0)]
    ff = _parse_fontformat({**flat, **fontformat})
    if not str(ff.font_family or "").strip():
        ff.font_family = "Microsoft YaHei UI"

    raw_lines = raw.get("lines")
    lines = copy.deepcopy(raw_lines) if isinstance(raw_lines, list) else []
    raw_tags = raw.get("tags")
    tags = copy.deepcopy(raw_tags) if isinstance(raw_tags, dict) else {}

    return BlockRecord(
        bid=bid,
        xyxy=[x1, y1, x2, y2],
        angle=_as_float(raw.get("angle", 0.0), 0.0),
        source_lines=_as_str_list(raw.get("text")),
        translation=str(raw.get("translation") or ""),
        rich_text=str(raw.get("rich_text") or ""),
        font_format=ff,
        src_is_vertical=raw.get("src_is_vertical"),
        lines=lines,
        tags=tags,
        merged=bool(raw.get("merged", False)),
        bubble=raw.get("bubble") if isinstance(raw.get("bubble"), dict) else None,
        bubble_shape=raw.get("bubble_shape"),
        bubble_layout=bool(raw.get("bubble_layout", False)),
        bubble_group=raw.get("bubble_group") if isinstance(raw.get("bubble_group"), str) else None,
        det_model=raw.get("det_model"),
        detected_font_size=raw.get("_detected_font_size", -1.0),
        source_font_size=raw.get("_source_font_size"),
    )


class PageListModel(QAbstractListModel):
    NameRole = int(Qt.ItemDataRole.UserRole) + 1
    ThumbRole = int(Qt.ItemDataRole.UserRole) + 2
    DirtyRole = int(Qt.ItemDataRole.UserRole) + 3
    CurrentRole = int(Qt.ItemDataRole.UserRole) + 4

    currentIndexChanged = Signal()

    def __init__(self, controller: "MainWindowController"):
        super().__init__(controller)
        self._controller = controller
        self._names: list[str] = []
        self._dirty: set[int] = set()
        self._current = -1
        self._thumb_token = 0

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._names)

    def roleNames(self) -> dict[int, bytes]:
        return {
            self.NameRole: b"name",
            self.ThumbRole: b"thumbUrl",
            self.DirtyRole: b"dirty",
            self.CurrentRole: b"current",
        }

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._names)):
            return None
        row = index.row()
        if role in (Qt.ItemDataRole.DisplayRole, self.NameRole):
            return self._names[row]
        if role == self.ThumbRole:
            return f"image://thumb/{row}/{self._thumb_token}"
        if role == self.DirtyRole:
            return row in self._dirty
        if role == self.CurrentRole:
            return row == self._current
        return None

    @Property(int, notify=currentIndexChanged)
    def currentIndex(self) -> int:
        return self._current

    def set_pages(self, names: list[str], dirty: set[int] | None = None, thumb_token: int = 0) -> None:
        self.beginResetModel()
        self._names = list(names)
        self._dirty = set(dirty or set())
        self._thumb_token = int(thumb_token)
        self._current = -1
        self.endResetModel()
        self.currentIndexChanged.emit()

    def set_current_index(self, index: int) -> None:
        index = int(index)
        if index == self._current:
            return
        old = self._current
        self._current = index
        for row in (old, index):
            if 0 <= row < len(self._names):
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, [self.CurrentRole])
        self.currentIndexChanged.emit()

    def set_dirty(self, rows: set[int]) -> None:
        self._dirty = set(rows)
        if self._names:
            top = self.index(0, 0)
            bottom = self.index(len(self._names) - 1, 0)
            self.dataChanged.emit(top, bottom, [self.DirtyRole])


class TextBlockModel(QAbstractListModel):
    IdRole = int(Qt.ItemDataRole.UserRole) + 1
    OrderRole = int(Qt.ItemDataRole.UserRole) + 2
    SourceRole = int(Qt.ItemDataRole.UserRole) + 3
    TranslationRole = int(Qt.ItemDataRole.UserRole) + 4
    SelectedRole = int(Qt.ItemDataRole.UserRole) + 5
    VerticalRole = int(Qt.ItemDataRole.UserRole) + 6
    XRole = int(Qt.ItemDataRole.UserRole) + 7
    YRole = int(Qt.ItemDataRole.UserRole) + 8
    WRole = int(Qt.ItemDataRole.UserRole) + 9
    HRole = int(Qt.ItemDataRole.UserRole) + 10
    AngleRole = int(Qt.ItemDataRole.UserRole) + 11
    TextUrlRole = int(Qt.ItemDataRole.UserRole) + 12
    TextOverflowRole = int(Qt.ItemDataRole.UserRole) + 13
    RenderWRole = int(Qt.ItemDataRole.UserRole) + 14
    RenderHRole = int(Qt.ItemDataRole.UserRole) + 15
    OutlineNodesRole = int(Qt.ItemDataRole.UserRole) + 16
    TextPaddingRole = int(Qt.ItemDataRole.UserRole) + 17
    TagRole = int(Qt.ItemDataRole.UserRole) + 18

    def __init__(self, controller: "MainWindowController"):
        super().__init__(controller)
        self._controller = controller
        self._blocks: list[BlockRecord] = []

    def _block_roles(self) -> list[int]:
        return [
            self.IdRole,
            self.OrderRole,
            self.SourceRole,
            self.TranslationRole,
            self.SelectedRole,
            self.VerticalRole,
            self.XRole,
            self.YRole,
            self.WRole,
            self.HRole,
            self.AngleRole,
            self.TextUrlRole,
            self.TextOverflowRole,
            self.RenderWRole,
            self.RenderHRole,
            self.OutlineNodesRole,
            self.TextPaddingRole,
            self.TagRole,
        ]

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._blocks)

    def roleNames(self) -> dict[int, bytes]:
        return {
            self.IdRole: b"blockId",
            self.OrderRole: b"order",
            self.SourceRole: b"sourceText",
            self.TranslationRole: b"translationText",
            self.SelectedRole: b"selected",
            self.VerticalRole: b"vertical",
            self.XRole: b"blockX",
            self.YRole: b"blockY",
            self.WRole: b"blockW",
            self.HRole: b"blockH",
            self.AngleRole: b"blockAngle",
            self.TextUrlRole: b"textImageUrl",
            self.TextOverflowRole: b"textOverflows",
            self.RenderWRole: b"textRenderW",
            self.RenderHRole: b"textRenderH",
            self.OutlineNodesRole: b"outlineNodes",
            self.TextPaddingRole: b"textPadding",
            self.TagRole: b"hasLowConfTag",
        }

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._blocks)):
            return None
        row = index.row()
        blk = self._blocks[row]
        rect = blk.rect()
        if role == self.IdRole:
            return blk.bid
        if role == self.OrderRole:
            return row + 1
        if role in (Qt.ItemDataRole.DisplayRole, self.SourceRole):
            return blk.translation if (role == Qt.ItemDataRole.DisplayRole and blk.translation) else _source_text_from_lines(blk.source_lines)
        if role == self.TranslationRole:
            return blk.translation
        if role == self.SelectedRole:
            return blk.selected
        if role == self.VerticalRole:
            return blk.vertical
        if role == self.XRole:
            return rect.x()
        if role == self.YRole:
            return rect.y()
        if role == self.WRole:
            return rect.width()
        if role == self.HRole:
            return rect.height()
        if role == self.AngleRole:
            return float(blk.angle or 0.0)
        if role == self.TagRole:
            return "ocr_low_conf" in (blk.tags or {})
        if role == self.TextUrlRole:
            page = self._controller.currentPageIndex
            rev = self._controller.textRevision
            return f"image://blocktext/{page}/{row}/{rev}"
        if role in (self.TextOverflowRole, self.RenderWRole, self.RenderHRole):
            overflow, render_w, render_h = self._controller.block_render_metrics(
                self._controller.currentPageIndex, row
            )
            if role == self.TextOverflowRole:
                return bool(overflow)
            if role == self.RenderWRole:
                return float(render_w)
            return float(render_h)
        if role == self.TextPaddingRole:
            return float(
                self._controller.block_text_padding(
                    self._controller.currentPageIndex, row
                )
            )
        if role == self.OutlineNodesRole:
            # Mirror legacy ui/text_engine/item.py::_paint_ui_guide: only an
            # active bubble flow constraint (bubble_layout + bubble_shape)
            # replaces the rectangular block outline with the cubic contour.
            shape = blk.bubble_shape if blk.bubble_layout else None
            if shape is None:
                return []
            return [[float(v) for v in node] for node in shape.nodes]
        return None

    def set_blocks(self, blocks: list[BlockRecord]) -> None:
        self.beginResetModel()
        self._blocks = list(blocks)
        self.endResetModel()

    def notify_block(self, block: BlockRecord) -> None:
        for row, item in enumerate(self._blocks):
            if item.bid == block.bid:
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, self._block_roles())
                return

    def notify_all(self) -> None:
        if self._blocks:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._blocks) - 1, 0),
                self._block_roles(),
            )


class ThumbnailProvider(QQuickImageProvider):
    def __init__(self, controller: "MainWindowController"):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._controller = controller

    def requestImage(self, id: str, size: QSize, requestedSize: QSize) -> QImage:  # noqa: N802
        parts = str(id).split("/")
        try:
            row = int(parts[0])
        except (ValueError, IndexError):
            return QImage()
        edge = max(requestedSize.width(), requestedSize.height())
        edge = max(48, min(192, edge if edge > 0 else _THUMB_PX))
        image = self._controller.thumbnail_for_row(row, edge)
        if image is not None and size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image if image is not None else QImage()


class ProjectImageProvider(QQuickImageProvider):
    """Returns cached page originals/inpainted bases loaded off the main thread."""

    def __init__(self, controller: "MainWindowController"):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._controller = controller

    def requestImage(self, id: str, size: QSize, requestedSize: QSize) -> QImage:  # noqa: N802
        parts = str(id).split("/")
        if len(parts) < 2:
            return QImage()
        kind, raw_index = parts[0], parts[1]
        try:
            index = int(raw_index)
        except ValueError:
            return QImage()
        if kind == "wand":
            image = self._controller.magic_wand_preview_image()
            if image is None or image.isNull():
                image = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
                image.fill(Qt.GlobalColor.transparent)
            if size is not None:
                size.setWidth(image.width())
                size.setHeight(image.height())
            return image
        if kind == "drawing":
            image = self._controller.drawing_layer_image(index)
            if image is None or image.isNull():
                image = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
                image.fill(Qt.GlobalColor.transparent)
            if size is not None:
                size.setWidth(image.width())
                size.setHeight(image.height())
            return image
        if kind not in ("base", "orig"):
            return QImage()
        image = self._controller.cached_page_image(kind, index)
        if image is not None:
            self._controller.remember_page_image(kind, image)
        else:
            fallback = self._controller.last_page_image(kind)
            if fallback is not None and not fallback.isNull():
                image = fallback
            else:
                # Return a transparent placeholder while the worker thread
                # decodes the page; QQuickImage warns on a null image.
                image = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
                image.fill(Qt.GlobalColor.transparent)
        if size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image


class _LoadSignals(QObject):
    loaded = Signal(int, str, QImage, int)


class BlockTextProvider(QQuickImageProvider):
    """Renders each block's placeholder translation into a small QImage texture.

    Final CJK rich text stays in the legacy text engine; this provider only
    supplies the POC placeholder texture consumed by the QML block overlay
    (matches the migration note's QQuickImageProvider / texture strategy).
    """

    def __init__(self, controller: "MainWindowController"):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._controller = controller

    def requestImage(self, id: str, size: QSize, requestedSize: QSize) -> QImage:  # noqa: N802
        parts = str(id).split("/")
        if len(parts) < 2:
            return QImage()
        try:
            page_index = int(parts[0])
            row = int(parts[1])
        except ValueError:
            return QImage()
        image = self._controller.block_text_image(page_index, row)
        if image is not None and size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image if image is not None else QImage()





class MaskImageProvider(QQuickImageProvider):
    """Tinted ARGB preview of the current page's grayscale mask."""

    def __init__(self, controller: "MainWindowController"):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._controller = controller

    def requestImage(self, id: str, size: QSize, requestedSize: QSize) -> QImage:  # noqa: N802
        parts = str(id).split("/")
        if parts and parts[0] == "preview":
            image = self._controller.staged_mask_preview_image()
            if image is not None and size is not None:
                size.setWidth(image.width())
                size.setHeight(image.height())
            return image if image is not None else QImage()
        try:
            page_index = int(parts[0]) if parts and parts[0] else -1
        except ValueError:
            page_index = -1
        image = self._controller.mask_preview_image(page_index)
        if image is not None and size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image if image is not None else QImage()


class MainWindowController(ProjectStylesMixin, QObject):
    projectOpenChanged = Signal()
    projectPathChanged = Signal()
    projectNameChanged = Signal()
    titleTextChanged = Signal()
    currentPageIndexChanged = Signal()
    pageCountChanged = Signal()
    currentPageNameChanged = Signal()
    pageSizeChanged = Signal()
    imagesChanged = Signal()
    pageSerialChanged = Signal()
    blocksChanged = Signal()
    selectionChanged = Signal()
    selectedBlockCountChanged = Signal()
    originalCompareChanged = Signal()
    textLayerOpacityChanged = Signal()
    drawingLayerChanged = Signal()
    magicWandPreviewChanged = Signal()
    modeChanged = Signal()
    inlineEditingChanged = Signal()
    hoveredBlockChanged = Signal()
    blockVisibilityRequested = Signal(int)
    contextMenuRequested = Signal(float, float)
    panelEditorFocusRequested = Signal(int, str)
    leftPanelChanged = Signal()
    modulesChanged = Signal()
    overflowModeChanged = Signal()
    softKeyboardChanged = Signal()
    configPanelOpenChanged = Signal()
    settingsChanged = Signal()
    statusChanged = Signal()
    displayLangChanged = Signal()
    recentChanged = Signal()
    fitRequested = Signal()
    zoomInRequested = Signal()
    zoomOutRequested = Signal()
    repaintRequested = Signal()
    actionRequested = Signal(str)
    geometryCommitted = Signal(str)
    undoStateChanged = Signal()
    textPanelChanged = Signal()
    textPanelVisibilityChanged = Signal()
    fontFamilyOptionsChanged = Signal()
    drawingStateChanged = Signal()
    maskChanged = Signal()
    searchChanged = Signal()
    searchCurrentChanged = Signal()
    searchFocusChanged = Signal()
    searchResultFocusChanged = Signal()
    searchRollbackChanged = Signal()
    paletteChanged = Signal()
    colorSampleChanged = Signal()
    alignModeChanged = Signal()
    alignGuideChanged = Signal()
    alignGhostsChanged = Signal()
    alignBlockPicked = Signal(int)
    alignPageRefreshed = Signal()
    alignCancelRequested = Signal()
    translationPrepChanged = Signal()
    globalStylesChanged = Signal()
    projectStylesChanged = Signal()
    workbenchChanged = Signal()
    noTextChanged = Signal()
    pathReorderChanged = Signal()
    aboutInfoChanged = Signal()
    redetectStateChanged = Signal()
    inpaintHistoryChanged = Signal()
    inpaintStateChanged = Signal()
    inpaintProgressChanged = Signal()
    inpaintConfirmChanged = Signal()
    stylePresetsChanged = Signal()
    shortcutsChanged = Signal()
    pieMenuChanged = Signal()
    pieMenusChanged = Signal()
    bubbleEditChanged = Signal()

    def __init__(
        self,
        theme: ThemeBridge | None = None,
        parent: QObject | None = None,
        persist: bool = False,
        global_styles_path: str | None = None,
    ):
        super().__init__(parent)
        self._theme = theme or ThemeBridge()
        self._persist = bool(persist)
        self._directory: str | None = None
        self._project_name = ""
        self._project_json: dict = {}
        self._project_styles: list[dict] = []
        self._project_styles_message = ""
        self._project_json_path: str | None = None
        self._pages: list[PageData] = []
        self._page_index = -1
        self._page_serial = 0
        self._selected: set[int] = set()
        self._selection_anchor_id: int | None = None
        self._selected_transform_index = -1
        self._grid_drag: dict | None = None
        self._grid_modal: dict | None = None
        self._projective_modal: dict | None = None
        self._page_width = 0
        self._page_height = 0
        self._image_revision = 0
        self._image_cache: OrderedDict[tuple[str, int], QImage] = OrderedDict()
        # Last page textures handed to QML, used as the provider fallback while
        # the next page decodes so page switches do not flash transparent.
        self._last_page_images: dict[str, QImage] = {}
        self._thumb_cache: OrderedDict[tuple[int, int], QImage] = OrderedDict()
        self._block_text_cache: OrderedDict[tuple[int, int, int], QImage] = OrderedDict()
        self._block_metric_cache: dict[tuple, tuple[bool, float, float]] = {}
        self._text_revision = 0
        self._load_signals = _LoadSignals(self)
        self._load_signals.loaded.connect(self._on_image_loaded, Qt.ConnectionType.QueuedConnection)
        self._request_token = 0
        self._pending_images: set[tuple[str, int]] = set()
        self._project_serial = 0
        self._save_state = ""
        self._error = ""
        self._undo_stack: list[_GeometryCommand] = []
        self._redo_stack: list[_GeometryCommand] = []
        self._saved_history_index = 0
        self._text_edit_session: dict | None = None
        self._text_edit_preview: tuple[int, str] | None = None
        self._canvas_render_scale = 1.0
        self._text_edit_timer = QTimer(self)
        self._text_edit_timer.setSingleShot(True)
        self._text_edit_timer.setInterval(1500)
        self._text_edit_timer.timeout.connect(self.commitTextEdit)
        # Image providers with asynchronous Images are called off the GUI
        # thread; guard the shared caches/mask buffers against concurrent clears.
        self._cache_lock = threading.RLock()

        self._original_compare = int(round(float(getattr(pcfg, "original_transparency", 0.0)) * 100))
        self._text_layer_opacity = 100

        self._paint_mode = False
        self._text_edit_mode = bool(getattr(pcfg, "imgtrans_textedit", True))
        if self._text_edit_mode:
            self._paint_mode = False
        else:
            self._paint_mode = bool(getattr(pcfg, "imgtrans_paintmode", False))
        # Legacy MainWindow's bottom-bar text-block checkbox starts unchecked
        # and setTextEditMode() syncs the canvas guide from it, so text-block
        # outlines start off (the saved pcfg flag is not restored until a
        # page save/reload runs restore_interface()).
        self._text_block_mode = False
        self._redetect_mode = False
        self._redetect_running = False
        self._redetect_job_serial = 0
        self._redetect_last_mask_written = False
        self._inpaint_history_visible = False
        self._redetect_bridge = RegionRedetectBridge(self)
        self._redetect_bridge.runningChanged.connect(self._on_redetect_running_changed)
        self._redetect_bridge.finished.connect(self._on_redetect_finished)
        self._inpaint_busy = False
        self._auto_inpaint_enabled = True
        self._auto_inpaint_models = self._load_auto_inpaint_models()
        self._inpaint_bridge = InpaintBridge(self)
        self._inpaint_bridge_connected = False
        self._bind_inpaint_bridge(self._inpaint_bridge)
        self._last_mask_paint: dict | None = None
        self._staged_rect: dict | None = None
        self._staged_rect_revision = 0
        self._accum_state: dict | None = None
        self._accum_mask_timer = QTimer(self)
        self._accum_mask_timer.setInterval(50)
        self._accum_mask_timer.timeout.connect(self._poll_accumulated_ctrl)
        self._pending_inpaint: dict | None = None
        self._inpaint_request_serial = 0
        self._inpaint_confirm: dict | None = None
        self._inpaint_stage = "idle"
        self._inpaint_elapsed_seconds = 0
        self._inpaint_started_at = 0.0
        self._inpaint_last_durations: dict[str, float] = {}
        self._inpaint_cancel_requested = False
        self._inpaint_progress_timer = QTimer(self)
        self._inpaint_progress_timer.setInterval(200)
        self._inpaint_progress_timer.timeout.connect(self._on_inpaint_progress_tick)
        self._block_task_bridge = PipelineBridge(self)
        self._block_task_bridge.finished.connect(self._on_block_task_finished)
        self._block_task_bridge.failed.connect(self._on_block_task_failed)
        self._block_task_bridge.logMessage.connect(self._on_block_task_log)
        self._pending_block_task: dict | None = None
        self._block_task_serial = 0
        self._page_list_visible = False
        self._search_panel_visible = False
        self._overflow_mode = bool(getattr(pcfg, "overflow_mode", False))
        self._soft_keyboard_enabled = bool(
            getattr(pcfg, "symbol_keyboard_enabled", False)
        )
        self._config_panel_open = False
        drawpanel = getattr(pcfg, "drawpanel", None)
        tool_mode = _as_int(getattr(drawpanel, "current_tool", 0), 0)
        self._drawing_tool = {
            0: "hand",
            1: "inpaint",
            2: "ai",
            3: "rect",
            5: "pen",
            6: "shape",
        }.get(tool_mode, "hand")
        self._mask_opacity = max(
            0, min(100, int(round(_as_float(getattr(pcfg, "mask_transparency", 0.0), 0.0) * 100)))
        )
        self._mask_revision = 0
        self._mask_color = "#7f007f"  # legacy INPAINT_BRUSH_COLOR (magenta preview)
        self._brush_size = max(
            1.0, min(1000.0, _as_float(getattr(drawpanel, "inpainter_width", 30.0), 30.0))
        )
        self._brush_shape = {
            1: "rect",
            2: "magicwand",
        }.get(_as_int(getattr(drawpanel, "inpainter_shape", 0), 0), "circle")
        self._wand_tolerance = max(
            0, min(255, _as_int(getattr(drawpanel, "magicwand_tolerance", 32), 32))
        )
        self._wand_range = max(
            -50, min(50, _as_int(getattr(drawpanel, "magicwand_range", 0), 0))
        )
        self._wand_fill_mode = max(
            0, min(2, _as_int(getattr(drawpanel, "magicwand_fill_mode", 0), 0))
        )
        self._wand_preview_image: QImage | None = None
        self._wand_preview_rect: list[float] = []
        self._wand_preview_seed: tuple | None = None
        self._wand_preview_revision = 0
        self._drawing_revision = 0
        pen_color = list(getattr(drawpanel, "pentool_color", [0, 0, 0]) or [0, 0, 0])
        self._pen_color = "#000000"
        self._pen_alpha = 255
        if len(pen_color) >= 3:
            try:
                self._pen_color = "#%02x%02x%02x" % (
                    max(0, min(255, int(pen_color[0]))),
                    max(0, min(255, int(pen_color[1]))),
                    max(0, min(255, int(pen_color[2]))),
                )
                if len(pen_color) >= 4:
                    self._pen_alpha = max(0, min(255, int(pen_color[3])))
            except (TypeError, ValueError):
                self._pen_color = "#000000"
        self._pen_size = max(
            1.0,
            min(1000.0, _as_float(getattr(drawpanel, "pentool_width", 30.0), 30.0)),
        )
        self._pen_shape = (
            "rect"
            if _as_int(getattr(drawpanel, "pentool_shape", 0), 0) == 1
            else "circle"
        )
        self._shape_fill_shape = (
            "ellipse"
            if str(getattr(drawpanel, "shape_fill_shape", "rectangle")).lower()
            == "ellipse"
            else "rectangle"
        )
        self._shape_fill_color = _normalize_hex_color(
            getattr(drawpanel, "shape_fill_color", "#ffffff"), "#ffffff"
        )
        self._shape_fill_alpha = max(
            0, min(255, _as_int(getattr(drawpanel, "shape_fill_alpha", 255), 255))
        )
        self._shape_border_enabled = bool(
            getattr(drawpanel, "shape_border_enabled", False)
        )
        self._shape_border_width = max(
            1, min(1000, _as_int(getattr(drawpanel, "shape_border_width", 5), 5))
        )
        self._shape_border_color = _normalize_hex_color(
            getattr(drawpanel, "shape_border_color", "#000000"), "#000000"
        )
        self._rect_auto = bool(getattr(drawpanel, "rectool_auto", False))
        self._last_import_message = ""
        self._search_query = ""
        self._search_replace = ""
        self._search_case = bool(getattr(pcfg, "gsearch_case", False))
        self._search_whole_word = bool(getattr(pcfg, "gsearch_whole_word", False))
        self._search_regex = bool(getattr(pcfg, "gsearch_regex", False))
        self._search_range = max(0, min(2, _as_int(getattr(pcfg, "gsearch_range", 0), 0)))
        self._search_invalid_regex = False
        self._search_find_format: dict = {}
        self._search_replace_format: dict = {}
        self._search_replace_mode = 0
        self._search_replace_base_style = -1
        self._search_results: list[dict] = []
        self._search_current = -1
        self._search_revision = 0
        self._search_scope = "global"
        self._search_focus_revision = 0
        self._search_result_focus_revision = 0
        self._search_result_focus_block = -1
        self._search_result_focus_field = "translation"
        self._search_result_focus_start = 0
        self._search_result_focus_end = 0
        # Batch replace rollback state (pre-replace snapshot in .bt_batch_backup).
        self._search_replace_version_seq: int | None = None
        self._search_replace_block_count = 0
        self._search_replace_page_count = 0
        # Palette (project JSON fg_palette/fg_palette_seq) & sampling state.
        self._fg_palette: list[dict] = []
        self._fg_palette_seq = 0
        self._palette_message = ""
        self._color_sample_mode = False
        self._color_sample_message = ""
        # Whole-book alignment canvas mode (guide line + ghost previews).
        self._align_mode = False
        self._align_axis = "y"
        self._align_target = 0.0
        self._align_ghosts: list[list[float]] = []
        # Translation preparation drafts (glossary + story context).
        self._translation_prep_loaded = False
        self._glossary_rows: list[dict] = []
        self._glossary_path = ""
        self._glossary_message = ""
        self._prep_message = ""
        self._story_synopsis = ""
        self._story_page_summaries: dict[str, str] = {}
        # Global style library (template store only; never applied to blocks).
        self._global_styles: list[dict] = []
        self._global_styles_loaded = False
        self._global_styles_path = (
            str(global_styles_path) if global_styles_path else ""
        )
        self._global_styles_message = ""
        self._font_family_options: list[str] | None = None
        self._font_family_options_revision = 0
        self._fonts_controller = None
        self._workbench_merge_rows: list[dict] = []
        self._workbench_simple_rows: list[dict] = []
        self._workbench_merge_summary = ""
        self._workbench_merge_detail = ""
        self._workbench_simple_summary = ""
        self._workbench_simple_detail = ""
        self._no_text_pairs: list[dict] = []
        self._no_text_folder = ""
        self._no_text_message = ""
        self._path_reorder_order: list[int] = []
        self._path_reorder_points: list[tuple[float, float]] = []
        self._path_reorder_message = ""
        self._app_info: tuple[str, str, str] | None = None

        self._detector_name = str(getattr(pcfg.module, "textdetector", "ysgyolo"))
        self._ocr_name = str(getattr(pcfg.module, "ocr", "paddleocr_v6_onnx"))
        self._inpaint_name = str(getattr(pcfg.module, "inpainter", "lama_large_512px"))
        persisted_repair = str(
            getattr(getattr(pcfg, "drawpanel", None), "repair_model", "") or ""
        )
        self._repair_override = (
            "LLMInpaint" if persisted_repair == "LLMInpaint" else ""
        )
        if self._inpaint_name == "LLMInpaint":
            self._repair_override = "LLMInpaint"
            self._inpaint_name = "lama_large_512px"
        self._translator_name = str(getattr(pcfg.module, "translator", "None"))
        self._last_action = ""
        self._status_message = ""
        self._active_style_index = -1
        self._format_drag_snapshots = None
        self._format_drag_global_before = None
        self._interactive_snapshots = None
        self._interactive_suppress = False
        self._interactive_label = ""
        self._display_lang = str(getattr(pcfg, "display_lang", "English"))
        self._recent = [str(p) for p in list(getattr(pcfg, "recent_proj_list", []) or [])]

        # Dynamic shortcuts / quick-menu runtime state (QML main window).
        self._settings_controller = None
        self._window = None
        self._canvas_item = None
        self._event_filter_installed = False
        self._inline_editing = False
        self._pie_state = "hidden"
        self._pie_token = 0
        self._pie_menu_index = -1
        self._pie_payload: dict = {}
        self._pie_anchor_x = 0.0
        self._pie_anchor_y = 0.0
        self._pie_started = 0.0
        self._pie_hold_key = -1
        self._pie_hover_cmd = ""
        self._pie_menus_revision = 0
        self._clipboard_blocks: list[BlockRecord] = []
        self._canvas_cursor_x = 0.0
        self._canvas_cursor_y = 0.0
        self._bubble_anchor_selection: set[int] = set()
        self._bubble_drag: dict | None = None
        self._resize_preview_session: dict | None = None
        self._bubble_rotation: dict | None = None
        self._bubble_focus = False
        self._hovered_block_id = -1

        self._pages_model = PageListModel(self)
        self._blocks_model = TextBlockModel(self)

    # ── models ────────────────────────────────────────────────

    @property
    def pages_model(self) -> PageListModel:
        return self._pages_model

    @property
    def blocks_model(self) -> TextBlockModel:
        return self._blocks_model

    # ── runtime hooks: dynamic shortcuts + quick menus ────────

    def attach_window(self, window) -> None:
        """Bind the QML main window for pie-menu cursor/focus routing."""
        self._window = window
        self._canvas_item = None
        app = QGuiApplication.instance()
        if app is not None and not self._event_filter_installed:
            app.installEventFilter(self)
            self._event_filter_installed = True
            try:
                app.applicationStateChanged.connect(self._on_app_state_changed)
            except Exception:
                pass
        if window is not None:
            try:
                window.activeChanged.connect(self._on_window_active_changed)
            except Exception:
                pass

    def attach_settings(self, settings) -> None:
        """Expose the shared QML Settings controller for toggle commands."""
        self._settings_controller = settings

    def _on_app_state_changed(self, state) -> None:
        if state != Qt.ApplicationState.ApplicationActive:
            self.cancelPieMenu()
            self._reset_bubble_edit()

    def _on_window_active_changed(self) -> None:
        if self._window is not None and not self._window.isActive():
            self.cancelPieMenu()
            self._reset_bubble_edit()

    # ── dynamic shortcuts ─────────────────────────────────────

    def _compute_shortcut_map(self) -> dict[str, list[str]]:
        shortcuts = getattr(pcfg, "shortcuts", None)
        if not isinstance(shortcuts, dict):
            shortcuts = {}
        action_ids = set(_DEFAULT_SHORTCUTS.keys())
        action_ids.update(str(key) for key in shortcuts.keys())
        mapping: dict[str, list[str]] = {}
        for action_id in sorted(action_ids):
            if action_id in shortcuts:
                keys = shortcuts[action_id]
                if not isinstance(keys, list):
                    keys = [keys] if keys else []
                mapping[action_id] = [
                    key for key in keys if isinstance(key, str) and key
                ]
            else:
                mapping[action_id] = list(default_keys_for(action_id))
        return mapping

    @Property("QVariantMap", notify=shortcutsChanged)
    def shortcutMap(self):
        return self._compute_shortcut_map()

    @Slot(str, result="QVariantList")
    def shortcutKeys(self, action_id: str):
        return list(self._compute_shortcut_map().get(str(action_id), []))

    @Slot()
    def refreshShortcuts(self) -> None:
        self.shortcutsChanged.emit()

    @Slot()
    def onTextRenderConfigChanged(self) -> None:
        """Invalidate block textures after typesetting config changes."""
        self._invalidate_text_texture()
        self._blocks_model.notify_all()
        self.blocksChanged.emit()
        self.repaintRequested.emit()

    @Property(bool, notify=inlineEditingChanged)
    def inlineEditing(self) -> bool:
        return self._inline_editing

    @Slot(bool)
    def setInlineEditing(self, editing: bool) -> None:
        editing = bool(editing)
        if editing and not self._inline_editing:
            self._reset_bubble_edit()
        if editing == self._inline_editing:
            return
        self._inline_editing = editing
        if not editing:
            self._clear_text_edit_preview()
        with self._cache_lock:
            self._block_text_cache.clear()
        self._text_revision += 1
        self._blocks_model.notify_all()
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        self.inlineEditingChanged.emit()

    # ── quick menu (pie/ring) runtime ─────────────────────────

    @Property(int, notify=pieMenusChanged)
    def pieMenuRevision(self) -> int:
        return self._pie_menus_revision

    @Slot()
    def refreshPieMenus(self) -> None:
        self._pie_menus_revision += 1
        self.pieMenusChanged.emit()

    @Property(str, notify=pieMenuChanged)
    def pieMenuState(self) -> str:
        return self._pie_state

    @Property("QVariantMap", notify=pieMenuChanged)
    def pieMenuData(self):
        if self._pie_state == "hidden" or not self._pie_payload:
            return {"state": "hidden"}
        data = dict(self._pie_payload)
        data["state"] = self._pie_state
        data["anchorX"] = float(self._pie_anchor_x)
        data["anchorY"] = float(self._pie_anchor_y)
        return data

    @Slot(str)
    def setPieMenuHover(self, cmd_id: str) -> None:
        self._pie_hover_cmd = (
            str(cmd_id or "") if self._pie_state != "hidden" else ""
        )

    @Slot()
    def cancelPieMenu(self) -> None:
        if self._pie_state == "hidden":
            return
        self._close_pie_menu()

    @Slot(str, result=bool)
    def activatePieCommand(self, cmd_id: str) -> bool:
        cmd = str(cmd_id or "")
        if self._pie_state != "pin" or not cmd:
            return False
        if not self._pie_command_in_payload(cmd) or not self._pie_command_enabled(cmd):
            self._close_pie_menu()
            return False
        self._close_pie_menu()
        return self._execute_pie_command(cmd)

    @staticmethod
    def _event_key_value(key) -> int:
        try:
            return int(getattr(key, "value", key))
        except Exception:
            return -1

    @classmethod
    def _event_key_sequence(cls, key, mods) -> str:
        try:
            key_value = cls._event_key_value(key)
            mod_value = int(getattr(mods, "value", mods))
            if key_value < 0:
                return ""
            return QKeySequence(key_value | mod_value).toString(
                QKeySequence.SequenceFormat.PortableText
            )
        except Exception:
            return ""

    @staticmethod
    def _effective_pie_menus() -> list[dict]:
        raw = getattr(pcfg, "pie_menus", None) or []
        if not isinstance(raw, list):
            return []
        return [_normalize_pie_menu(item) for item in raw]

    def _pie_menu_for_event(self, key, mods):
        seq = self._event_key_sequence(key, mods)
        if not seq:
            return -1, None
        for index, menu in enumerate(self._effective_pie_menus()):
            trigger = str(menu.get("trigger") or "")
            if not trigger:
                continue
            try:
                norm = QKeySequence(trigger).toString(
                    QKeySequence.SequenceFormat.PortableText
                )
            except Exception:
                norm = trigger
            if norm == seq:
                return index, menu
        return -1, None

    def _find_canvas_item(self):
        if self._canvas_item is not None:
            try:
                self._canvas_item.objectName()
                return self._canvas_item
            except RuntimeError:
                self._canvas_item = None
        window = self._window
        if window is None:
            return None
        try:
            root = window.contentItem()
        except Exception:
            return None
        if root is None:
            return None
        queue = [root]
        index = 0
        while index < len(queue):
            item = queue[index]
            index += 1
            try:
                name = item.objectName()
            except Exception:
                name = ""
            if name == "canvasView":
                self._canvas_item = item
                return item
            try:
                queue.extend(item.childItems())
            except Exception:
                pass
        return None

    def _cursor_on_canvas(self) -> bool:
        item = self._find_canvas_item()
        if item is None:
            return False
        try:
            if not item.isVisible():
                return False
            width = float(item.width())
            height = float(item.height())
            if width <= 0 or height <= 0:
                return False
            origin = item.mapToGlobal(QPointF(0.0, 0.0))
        except Exception:
            return False
        cursor = QCursor.pos()
        return (
            origin.x() <= cursor.x() <= origin.x() + width
            and origin.y() <= cursor.y() <= origin.y() + height
        )

    def _watched_in_main(self, watched) -> bool:
        window = self._window
        if window is None:
            return False
        if watched is window:
            return True
        try:
            if isinstance(watched, QObject):
                obj = watched
                guard = 0
                while obj is not None and guard < 64:
                    if obj is window:
                        return True
                    obj = obj.parent()
                    guard += 1
        except Exception:
            pass
        try:
            return bool(window.isActive())
        except Exception:
            return False

    def _focused_text_input(self, watched=None) -> bool:
        candidates = []
        if watched is not None:
            candidates.append(watched)
        try:
            if self._window is not None:
                focus = self._window.activeFocusItem()
                if focus is not None:
                    candidates.append(focus)
        except Exception:
            pass
        for obj in candidates:
            try:
                cls = obj.metaObject().className()
            except Exception:
                cls = type(obj).__name__
            if any(
                token in cls
                for token in ("TextInput", "TextEdit", "TextField", "TextArea")
            ):
                return True
        return False

    def _pie_trigger_ready(self) -> bool:
        return (
            self._text_edit_mode
            and not self._paint_mode
            and not self._inline_editing
        )

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if self._window is None:
            return False
        try:
            event_type = event.type()
        except Exception:
            return False
        if event_type == QEvent.Type.ShortcutOverride:
            if self._bubble_handle_shortcut_override(watched, event):
                return True
            if self._pie_handle_shortcut_override(watched, event):
                return True
        elif event_type == QEvent.Type.KeyPress:
            if self._bubble_handle_keypress(watched, event):
                return True
            if self._pie_handle_keypress(watched, event):
                return True
        elif event_type == QEvent.Type.KeyRelease:
            if self._pie_handle_keyrelease(event):
                return True
        return False

    def _pie_handle_shortcut_override(self, watched, event) -> bool:
        _index, menu = self._pie_menu_for_event(event.key(), event.modifiers())
        if menu is None:
            return False
        if self._pie_state != "hidden":
            event.accept()
            return True
        if not (self._pie_trigger_ready() and self._cursor_on_canvas()):
            return False
        if not self._watched_in_main(watched):
            return False
        key_value = self._event_key_value(event.key())
        if (
            self._focused_text_input(watched)
            and key_value != self._event_key_value(Qt.Key.Key_Tab)
        ):
            return False
        event.accept()
        return True

    def _pie_handle_keypress(self, watched, event) -> bool:
        key_value = self._event_key_value(event.key())
        if self._pie_state != "hidden":
            if key_value == self._event_key_value(Qt.Key.Key_Escape):
                self.cancelPieMenu()
                event.accept()
                return True
            _index, menu = self._pie_menu_for_event(
                event.key(), event.modifiers()
            )
            if menu is not None:
                if not event.isAutoRepeat():
                    self.cancelPieMenu()
                event.accept()
                return True
            return False
        if event.isAutoRepeat():
            return False
        menu_index, menu = self._pie_menu_for_event(
            event.key(), event.modifiers()
        )
        if menu is None:
            return False
        if not self._pie_trigger_ready():
            return False
        if not self._watched_in_main(watched):
            return False
        if self._focused_text_input(watched):
            # Text inputs: Tab stays inert (no focus jump / tab char); letter
            # and combo triggers pass through so the user can type them.
            if key_value == self._event_key_value(Qt.Key.Key_Tab):
                event.accept()
                return True
            return False
        if not self._cursor_on_canvas():
            return False
        self._start_pie_hold(menu_index, menu, key_value)
        event.accept()
        return True

    def _pie_handle_keyrelease(self, event) -> bool:
        if event.isAutoRepeat():
            return False
        if self._pie_state != "holding":
            return False
        key_value = self._event_key_value(event.key())
        if self._pie_hold_key >= 0 and key_value != self._pie_hold_key:
            return False
        self._release_pie_hold(event.modifiers())
        return True

    def _start_pie_hold(self, menu_index: int, menu: dict, key_value: int) -> None:
        if self._pie_state != "hidden":
            self._close_pie_menu()
        payload = self._build_pie_payload(menu)
        self._pie_token += 1
        payload["token"] = self._pie_token
        self._pie_payload = payload
        self._pie_state = "holding"
        self._pie_menu_index = int(menu_index)
        self._pie_started = time.monotonic()
        self._pie_hold_key = int(key_value)
        self._pie_hover_cmd = ""
        self._update_pie_anchor()
        self.pieMenuChanged.emit()

    def _update_pie_anchor(self) -> None:
        cursor = QCursor.pos()
        if self._window is not None:
            try:
                local = self._window.mapFromGlobal(cursor)
                if local is not None:
                    self._pie_anchor_x = float(local.x())
                    self._pie_anchor_y = float(local.y())
                    return
            except Exception:
                pass
        self._pie_anchor_x = float(cursor.x())
        self._pie_anchor_y = float(cursor.y())

    def _release_pie_hold(self, _modifiers=None) -> None:
        if self._pie_state != "holding":
            return
        if (time.monotonic() - self._pie_started) < 0.25:
            self._pie_state = "pin"
            self.pieMenuChanged.emit()
            return
        self._commit_pie_hover()

    def _commit_pie_hover(self) -> None:
        cmd_id = self._pie_hover_cmd
        if cmd_id and self._pie_command_enabled(cmd_id):
            self._close_pie_menu()
            self._execute_pie_command(cmd_id)
        else:
            self._close_pie_menu()

    def _close_pie_menu(self) -> None:
        self._pie_state = "hidden"
        self._pie_hover_cmd = ""
        self._pie_hold_key = -1
        self._pie_payload = {}
        self._pie_menu_index = -1
        self.pieMenuChanged.emit()

    def _pie_command_in_payload(self, cmd_id: str) -> bool:
        for group in self._pie_payload.get("groups", []):
            for item in group:
                if item.get("cmdId") == cmd_id:
                    return True
        return False

    def _pie_command_info(self, cmd_id: str) -> dict:
        entry = _PIE_COMMAND_CATALOG.get(cmd_id)
        if entry is not None:
            source, context, _category, is_toggle = entry
            label = QCoreApplication.translate(context, source)
        else:
            label = cmd_id
            is_toggle = False
        return {
            "cmdId": cmd_id,
            "label": label,
            "isToggle": bool(is_toggle),
            "checked": bool(self._pie_command_checked(cmd_id)) if is_toggle else False,
            "enabled": bool(self._pie_command_enabled(cmd_id)),
        }

    def _build_pie_payload(self, menu: dict) -> dict:
        layout = menu.get("layout", "ring")
        groups_key = "panels" if layout == "list" else "slots"
        raw_groups = menu.get(groups_key, [])
        if not isinstance(raw_groups, list):
            raw_groups = []
        groups: list[list[dict]] = []
        for group in raw_groups:
            items = []
            if isinstance(group, list):
                for cmd_id in group:
                    if isinstance(cmd_id, str) and cmd_id:
                        items.append(self._pie_command_info(cmd_id))
            groups.append(items)
        title = _pie_menu_display_name(menu) or QCoreApplication.translate(
            "PieMenu", "Actions"
        )
        return {
            "title": title,
            "layout": layout,
            "sectors": int(menu.get("sectors", 8) or 8),
            "direction": menu.get("direction", "right"),
            "groups": groups,
        }

    def _pie_command_enabled(self, cmd_id: str) -> bool:
        if cmd_id in (
            "copy",
            "delete",
            "delete_mask",
            "apply_fontformat",
            "reset_angle",
            "squeeze",
            "auto_layout",
        ):
            return bool(self._selected)
        if cmd_id in ("paste", "copy_src", "paste_src"):
            return True
        if cmd_id in (
            "align_left",
            "align_right",
            "align_top",
            "align_bottom",
            "align_hcenter",
            "align_vcenter",
            "merge",
        ):
            return len(self._selected) >= 2
        if cmd_id in ("align", "behavior"):
            # Submenu/legacy-only commands without a direct run_fn: legacy
            # cmd_enabled returns False for these.
            return False
        if cmd_id in (
            "translate",
            "ocr",
            "ocr_translate",
            "ocr_translate_inpaint",
            "inpaint",
        ):
            return bool(self._selected)
        if cmd_id in ("normalize_breaks", "reorder"):
            return True
        if cmd_id == "undo":
            return bool(self._undo_stack)
        if cmd_id == "redo":
            return bool(self._redo_stack)
        if cmd_id in (
            "fit_window",
            "zoom_in",
            "zoom_out",
            "prev_page",
            "next_page",
            "snap_alignment",
            "seq_badge",
            "tag_badge",
            "clip_overflow",
            "overflow_mode",
            "drag_decorations",
        ):
            return True
        return False

    def _pie_command_checked(self, cmd_id: str) -> bool:
        if cmd_id == "snap_alignment":
            return bool(getattr(pcfg, "snap_alignment", True))
        if cmd_id == "seq_badge":
            return bool(getattr(pcfg, "show_seq_badge", True))
        if cmd_id == "tag_badge":
            return bool(getattr(pcfg, "show_tag_badge", True))
        if cmd_id == "clip_overflow":
            return bool(getattr(pcfg, "clip_text_overflow", True))
        if cmd_id == "overflow_mode":
            return bool(self._overflow_mode)
        if cmd_id == "drag_decorations":
            return bool(getattr(pcfg, "show_decorations_during_drag", False))
        return False

    def _toggle_pcfg_flag(self, attr: str, default: bool = False) -> bool:
        target = not bool(getattr(pcfg, attr, default))
        setattr(pcfg, attr, target)
        if self._persist:
            try:
                save_config_now()
            except Exception:
                pass
        return target

    def _execute_pie_command(self, cmd_id: str) -> bool:
        if not self._pie_command_enabled(cmd_id):
            return False
        settings = self._settings_controller
        if cmd_id == "copy":
            self._copy_selected_blocks()
            return True
        if cmd_id == "paste":
            self._paste_clipboard_content()
            return True
        if cmd_id == "delete":
            self.deleteSelectedBlocks(0)
            return True
        if cmd_id == "delete_mask":
            self._delete_selected_mask()
            return True
        if cmd_id == "apply_fontformat":
            return self.applyGlobalFontFormat()
        if cmd_id == "copy_src":
            self._copy_selected_source()
            return True
        if cmd_id == "paste_src":
            self._paste_source_to_selected()
            return True
        if cmd_id == "reset_angle":
            self._reset_selected_angle()
            return True
        if cmd_id == "squeeze":
            self._squeeze_selected_blocks()
            return True
        if cmd_id == "auto_layout":
            self._auto_layout_selected_blocks()
            return True
        align_ops = {
            "align_left": "left",
            "align_right": "right",
            "align_top": "top",
            "align_bottom": "bottom",
            "align_hcenter": "hcenter",
            "align_vcenter": "vcenter",
        }
        if cmd_id in align_ops:
            self._align_selected_blocks(align_ops[cmd_id])
            return True
        if cmd_id == "merge":
            self.mergeSelectedBlocks()
            return True
        if cmd_id == "undo":
            self.undo()
            return True
        if cmd_id == "redo":
            self.redo()
            return True
        if cmd_id == "fit_window":
            self.requestFitToWindow()
            return True
        if cmd_id == "zoom_in":
            self.requestZoomIn()
            return True
        if cmd_id == "zoom_out":
            self.requestZoomOut()
            return True
        if cmd_id == "prev_page":
            if self._pages:
                self.selectPage((self._page_index - 1) % len(self._pages))
            return True
        if cmd_id == "next_page":
            if self._pages:
                self.selectPage((self._page_index + 1) % len(self._pages))
            return True
        if cmd_id == "snap_alignment":
            self._toggle_pcfg_flag("snap_alignment", True)
            return True
        if cmd_id == "seq_badge":
            if settings is not None and hasattr(settings, "setShowSeqBadge"):
                settings.setShowSeqBadge(
                    not bool(getattr(pcfg, "show_seq_badge", True))
                )
            else:
                self._toggle_pcfg_flag("show_seq_badge", True)
            return True
        if cmd_id == "tag_badge":
            if settings is not None and hasattr(settings, "setShowTagBadge"):
                settings.setShowTagBadge(
                    not bool(getattr(pcfg, "show_tag_badge", True))
                )
            else:
                self._toggle_pcfg_flag("show_tag_badge", True)
            return True
        if cmd_id == "clip_overflow":
            if settings is not None and hasattr(settings, "setClipTextOverflow"):
                settings.setClipTextOverflow(
                    not bool(getattr(pcfg, "clip_text_overflow", True))
                )
            else:
                self._toggle_pcfg_flag("clip_text_overflow", True)
            self.onClipTextOverflowChanged()
            return True
        if cmd_id == "overflow_mode":
            self.setOverflowMode(not self._overflow_mode)
            return True
        if cmd_id == "drag_decorations":
            if settings is not None and hasattr(
                settings, "setShowDecorationsDuringDrag"
            ):
                settings.setShowDecorationsDuringDrag(
                    not bool(
                        getattr(pcfg, "show_decorations_during_drag", False)
                    )
                )
            else:
                self._toggle_pcfg_flag("show_decorations_during_drag", False)
            return True
        block_modes = {
            "translate": -1,
            "ocr": 0,
            "ocr_translate": 1,
            "ocr_translate_inpaint": 2,
            "inpaint": 3,
        }
        if cmd_id in block_modes:
            return self._start_block_task(block_modes[cmd_id])
        return False

    # ── right-click canvas context menu ───────────────────────

    @staticmethod
    def _merge_context_menu_order(saved: Sequence[str]) -> list[str]:
        """Keep the user's saved order and insert new default commands."""
        if not saved:
            return list(_CONTEXT_MENU_DEFAULT_ORDER)
        merged = list(saved)
        known = {cmd for cmd in merged if cmd != "---"}
        predecessor: dict[str, str | None] = {}
        previous: str | None = None
        for cmd in _CONTEXT_MENU_DEFAULT_ORDER:
            if cmd == "---":
                continue
            predecessor[cmd] = previous
            previous = cmd
        for cmd in _CONTEXT_MENU_DEFAULT_ORDER:
            if cmd == "---" or cmd in known:
                continue
            pred = predecessor.get(cmd)
            if pred is not None and pred in known:
                pos = merged.index(pred) + 1
            else:
                try:
                    pos = merged.index("translate")
                except ValueError:
                    pos = len(merged)
            merged.insert(pos, cmd)
            known.add(cmd)
        return merged

    @Slot(result="QVariantList")
    def contextMenuOrder(self) -> list[str]:
        raw = getattr(pcfg, "context_menu_order", None)
        saved = (
            [str(item) for item in raw if isinstance(item, str)]
            if isinstance(raw, (list, tuple))
            else []
        )
        order = self._merge_context_menu_order(saved)
        cleaned: list[str] = []
        previous_separator = True
        for cmd in order:
            if cmd == "---":
                if not previous_separator:
                    cleaned.append(cmd)
                    previous_separator = True
                continue
            if cmd not in _CONTEXT_MENU_IDS:
                continue
            cleaned.append(cmd)
            previous_separator = False
        while cleaned and cleaned[-1] == "---":
            cleaned.pop()
        return cleaned or list(_CONTEXT_MENU_DEFAULT_ORDER)

    @Slot(str, result=bool)
    def contextMenuChecked(self, cmd_id: str) -> bool:
        if cmd_id == "behavior":
            return bool(getattr(pcfg, "snap_alignment", True))
        return bool(self._pie_command_checked(str(cmd_id or "")))

    @Slot(str, result=bool)
    def runContextMenuCommand(self, cmd_id: str) -> bool:
        cmd_id = str(cmd_id or "")
        if cmd_id == "behavior":
            self._toggle_pcfg_flag("snap_alignment", True)
            return True
        if cmd_id == "delete_recover":
            self.deleteSelectedBlocks(1)
            return True
        if cmd_id == "normalize_breaks":
            self.triggerAction("normalize_breaks")
            return True
        if cmd_id == "reorder":
            self.triggerAction("path_reorder")
            return True
        align_ops = {
            "align_left": "left",
            "align_right": "right",
            "align_top": "top",
            "align_bottom": "bottom",
            "align_hcenter": "hcenter",
            "align_vcenter": "vcenter",
            "dist_h": "dist_h",
            "dist_v": "dist_v",
        }
        if cmd_id in align_ops:
            return self._align_selected_blocks(align_ops[cmd_id])
        block_modes = {
            "translate": -1,
            "ocr": 0,
            "ocr_translate": 1,
            "ocr_translate_inpaint": 2,
            "inpaint": 3,
        }
        if cmd_id in block_modes:
            return self._start_block_task(block_modes[cmd_id])
        return self._execute_pie_command(cmd_id)

    # ── selected-block pipeline tasks (context/pie menu) ───────

    @staticmethod
    def _block_task_label() -> str:
        return QCoreApplication.translate("UndoCommand", "Run Pipeline")

    @Slot(int, result=bool)
    def _start_block_task(self, mode: int) -> bool:
        import numpy as np

        mode = int(mode)
        if mode not in (-1, 0, 1, 2, 3):
            return False
        bridge = getattr(self, "_block_task_bridge", None)
        if bridge is None or bridge.is_running() or self._inpaint_busy:
            self._set_status(
                QCoreApplication.translate(
                    "PipelineTasks", "Wait for the current background task to finish."
                )
            )
            return False
        if not self._directory or not self._pages or not (
            0 <= self._page_index < len(self._pages)
        ):
            return False
        selected = self._selected_blocks()
        if not selected:
            return False
        page = self._pages[self._page_index]
        base_path = Path(page.base_path or page.original_path)
        if not base_path.is_file():
            return False
        try:
            base_bytes = base_path.read_bytes()
            base_digest = hashlib.sha256(base_bytes).hexdigest()
        except Exception as exc:
            self._error = str(exc)
            return False
        try:
            config_snapshot = json.loads(json_dump_program_config(pcfg))
        except Exception:
            config_snapshot = {}
        blocks_payload: list[dict] = []
        for blk in page.blocks:
            raw: dict = {}
            self._sync_block_payload(raw, blk, page.name)
            blocks_payload.append({"id": int(blk.bid), "block": raw})
        selected_ids = [int(blk.bid) for blk in selected]
        before_snapshots = {
            int(blk.bid): _snapshot_block(blk) for blk in selected
        }
        mask_before_array = None
        mask_before_image = None
        if mode > 1:
            mask_image = self._ensure_page_mask(page)
            if mask_image is not None:
                mask_before_array = self._qimage_gray_array(mask_image)
                if mask_before_array is not None:
                    mask_before_array = np.ascontiguousarray(
                        mask_before_array, dtype=np.uint8
                    ).copy()
                    mask_before_image = self._array_to_gray_qimage(
                        mask_before_array
                    )
        self._block_task_serial += 1
        request_id = self._block_task_serial
        payload = {
            "mode": mode,
            "page": page.name,
            "request_id": request_id,
            "blocks": blocks_payload,
            "selected_ids": selected_ids,
        }
        project_json = None
        if self._project_json_path:
            try:
                candidate = Path(self._project_json_path)
                if candidate.is_file():
                    project_json = str(candidate)
            except OSError:
                project_json = None
        job = PipelineJob(
            project_dir=self._directory,
            config_data=config_snapshot,
            project_json=project_json,
            task_mode="block",
            payload=payload,
        )
        self._pending_block_task = {
            "request_id": request_id,
            "project_serial": self._project_serial,
            "page_serial": self._page_serial,
            "directory": self._directory,
            "page_name": page.name,
            "mode": mode,
            "selected_ids": selected_ids,
            "before_snapshots": before_snapshots,
            "base_path": str(base_path),
            "base_digest": base_digest,
            "mask_before_array": mask_before_array,
            "mask_before_image": mask_before_image,
        }
        self._set_status(self._block_task_label())
        try:
            started = bool(bridge.start(job))
        except Exception as exc:
            started = False
            self._error = str(exc)
        if not started:
            self._pending_block_task = None
            self._set_status(f"{self._block_task_label()}: {self._error}")
            return False
        return True

    @Slot(str)
    def _on_block_task_log(self, message: str) -> None:
        # Worker logs are diagnostic; do not overwrite the status toast.
        return None

    @Slot(str)
    def _on_block_task_failed(self, message: str) -> None:
        self._pending_block_task = None
        label = self._block_task_label()
        text = str(message or "")
        self._set_status(f"{label}: {text}" if text else label)

    @Slot(object)
    def _on_block_task_finished(self, summary) -> None:
        import numpy as np

        pending = self._pending_block_task
        self._pending_block_task = None
        if pending is None:
            return
        data = summary if isinstance(summary, dict) else {}

        error_notice = ""
        block_errors = data.get("errors")
        if isinstance(block_errors, list) and block_errors:
            parts: list[str] = []
            for item in block_errors:
                if isinstance(item, dict):
                    bid = item.get("id")
                    stage = str(item.get("stage") or "").strip()
                    msg = str(item.get("message") or "").strip()
                    labels = [part for part in (f"#{bid}" if bid is not None else "", stage) if part]
                    prefix = " ".join(labels)
                    detail = f"{prefix}: {msg}" if prefix and msg else prefix or msg
                    parts.append(detail)
                elif item:
                    parts.append(str(item))
            if parts:
                error_notice = (
                    QCoreApplication.translate(
                        "PipelineTasks", "Task finished with block errors: "
                    )
                    + "; ".join(parts)
                )

        def _reject(reason: str) -> None:
            self._set_status(
                QCoreApplication.translate(
                    "PipelineTasks", "Edited during the task; rerun this page: "
                )
                + reason
            )

        if str(data.get("request_id")) != str(pending["request_id"]):
            return
        if str(data.get("page") or "") != pending["page_name"]:
            return
        if int(data.get("mode", pending["mode"]) or 0) != int(pending["mode"]):
            return
        if self._project_serial != pending["project_serial"]:
            _reject(pending["page_name"])
            return
        if self._directory != pending["directory"]:
            _reject(pending["page_name"])
            return
        if self._page_serial != pending["page_serial"]:
            _reject(pending["page_name"])
            return
        if self._current_page_name() != pending["page_name"]:
            _reject(pending["page_name"])
            return
        page = next(
            (p for p in self._pages if p.name == pending["page_name"]), None
        )
        if page is None:
            return
        for bid in pending["selected_ids"]:
            blk = next((b for b in page.blocks if b.bid == bid), None)
            if blk is None or _snapshot_block(blk) != pending["before_snapshots"].get(bid):
                _reject(pending["page_name"])
                return
        base_path = Path(pending["base_path"])
        try:
            current_digest = hashlib.sha256(base_path.read_bytes()).hexdigest()
        except Exception:
            _reject(pending["page_name"])
            return
        if current_digest != pending["base_digest"]:
            _reject(pending["page_name"])
            return
        if int(pending["mode"]) > 1 and pending["mask_before_array"] is not None:
            current_mask = self._page_mask_numpy(page)
            if (
                current_mask is None
                or current_mask.shape != pending["mask_before_array"].shape
                or not np.array_equal(current_mask, pending["mask_before_array"])
            ):
                _reject(pending["page_name"])
                return

        text_entries: list[tuple] = []
        for item in data.get("blocks") or []:
            if not isinstance(item, dict):
                continue
            try:
                bid = int(item.get("id", -1))
            except (TypeError, ValueError):
                continue
            before = pending["before_snapshots"].get(bid)
            if before is None:
                continue
            after = copy.deepcopy(before)
            if item.get("source_lines") is not None:
                after["source_lines"] = _as_str_list(item.get("source_lines"))
            if item.get("translation") is not None:
                after["translation"] = str(item.get("translation") or "")
            if item.get("clear_rich_text"):
                after["rich_text"] = ""
            if before != after:
                text_entries.append((pending["page_name"], bid, before, after))

        patches = data.get("inpaint_patches") or []
        inpaint_applied = False
        inpaint_command = None
        if int(pending["mode"]) > 1 and isinstance(patches, list) and patches:
            base_image = self._read_image_auto(pending["base_path"])
            base_array = self._qimage_rgba_array(base_image)
            if base_array is not None:
                height, width = base_array.shape[:2]
                if pending["mask_before_array"] is not None:
                    mask_array = pending["mask_before_array"].copy()
                else:
                    mask_array = np.zeros((height, width), dtype=np.uint8)
                changed = False
                for item in patches:
                    if not isinstance(item, dict):
                        continue
                    try:
                        rx1, ry1, rx2, ry2 = (
                            int(round(float(v)))
                            for v in list(item.get("rect") or [])[:4]
                        )
                    except (TypeError, ValueError):
                        continue
                    rx1 = max(0, min(width, rx1))
                    ry1 = max(0, min(height, ry1))
                    rx2 = max(0, min(width, rx2))
                    ry2 = max(0, min(height, ry2))
                    if rx2 <= rx1 or ry2 <= ry1:
                        continue
                    try:
                        patch_bytes = base64.b64decode(
                            str(item.get("image_png_b64") or "")
                        )
                    except Exception:
                        continue
                    patch_image = QImage()
                    if not patch_image.loadFromData(patch_bytes, "PNG"):
                        continue
                    patch_array = self._qimage_rgba_array(patch_image)
                    if (
                        patch_array is None
                        or patch_array.shape[:2] != (ry2 - ry1, rx2 - rx1)
                    ):
                        continue
                    base_array[ry1:ry2, rx1:rx2] = patch_array
                    try:
                        mask_bytes = base64.b64decode(
                            str(item.get("mask_png_b64") or "")
                        )
                    except Exception:
                        mask_bytes = b""
                    if mask_bytes:
                        mask_image = QImage()
                        if mask_image.loadFromData(mask_bytes, "PNG"):
                            mask_patch = self._qimage_gray_array(mask_image)
                            if (
                                mask_patch is not None
                                and mask_patch.shape[:2] == (ry2 - ry1, rx2 - rx1)
                            ):
                                mask_array[ry1:ry2, rx1:rx2] = mask_patch
                    changed = True
                if changed:
                    after_image = self._array_to_rgba_qimage(base_array)
                    after_bytes = self._qimage_to_png_bytes(after_image)
                    if after_bytes:
                        target_rel = f"inpainted/{Path(page.name).stem}.png"
                        target = Path(self._directory) / target_rel
                        before_bytes = (
                            target.read_bytes() if target.is_file() else None
                        )
                        before_base = str(
                            page.base_path or page.original_path
                        )
                        mask_after_image = self._array_to_gray_qimage(mask_array)
                        inpaint_command = _InpaintCommand(
                            "inpaint",
                            [
                                (
                                    page.name,
                                    before_bytes,
                                    after_bytes,
                                    before_base,
                                    str(target),
                                    target_rel,
                                )
                            ],
                            label=self._block_task_label(),
                            mask_page_name=page.name,
                            mask_before=pending["mask_before_image"],
                            mask_after=mask_after_image,
                            text_entries=text_entries,
                        )
                        inpaint_applied = True

        if inpaint_command is not None and inpaint_applied:
            self._push_undo_command(inpaint_command)
            self._apply_inpaint_command(inpaint_command, use_before=False)
            if error_notice:
                self._set_status(error_notice)
            elif int(pending["mode"]) == 3:
                self._set_status(
                    QCoreApplication.translate("UndoCommand", "Run Pipeline")
                )
            else:
                self._set_status(
                    QCoreApplication.translate("PipelineTasks", "Task finished")
                )
            return

        if text_entries:
            command = _TextCommand(
                "pipeline",
                text_entries,
                label=self._block_task_label(),
            )
            self._push_undo_command(command)
            self._apply_text_entries(command, use_before=False)
        self._set_status(
            error_notice
            or QCoreApplication.translate("PipelineTasks", "Task finished")
        )

    # ── project loading ───────────────────────────────────────

    @staticmethod
    def _local_path(value: str) -> str:
        text = str(value or "")
        if text.startswith("file:"):
            return QUrl(text).toLocalFile()
        return text

    @staticmethod
    def _inpainted_base_path(directory: Path, page_name: str) -> Path | None:
        """Resolve the inpainted layer shown for a page.

        Legacy projects store the canonical intermediate as
        ``inpainted/<stem>.png``; the QML simple-fill path writes
        ``inpainted/<page.name>``.  Accept both and prefer the newer file.
        """
        candidates = [directory / "inpainted" / page_name]
        stem_png = directory / "inpainted" / f"{Path(page_name).stem}.png"
        if stem_png != candidates[0]:
            candidates.append(stem_png)
        existing = []
        for candidate in candidates:
            try:
                if candidate.is_file():
                    existing.append(candidate)
            except OSError:
                continue
        if not existing:
            return None
        if len(existing) == 1:
            return existing[0]
        return max(existing, key=lambda p: p.stat().st_mtime_ns)

    @Slot(str, result=bool)
    def loadProject(self, path: str) -> bool:
        return self.load_project(path)

    def load_project(self, path: str) -> bool:
        if self._inpaint_busy_block():
            return False
        self._clear_inpaint_confirm()
        raw_path = self._local_path(path)
        target = Path(raw_path)
        json_path: Path | None = None
        data: dict = {}
        if target.is_file() and target.suffix.lower() == ".json":
            json_path = target
            directory = target.parent
            try:
                data = json.loads(json_path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    data = {}
            except Exception as exc:
                self._error = str(exc)
                self._set_status(f"Failed to load project: {exc}")
                return False
            json_dir = data.get("directory")
            if isinstance(json_dir, str) and json_dir and Path(json_dir).is_dir():
                directory = Path(json_dir)
        elif target.is_dir():
            directory = target
            json_path = self._find_project_json(directory)
            if json_path is not None:
                try:
                    data = json.loads(json_path.read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        data = {}
                except Exception as exc:
                    self._error = str(exc)
                    self._set_status(f"Failed to load project: {exc}")
                    return False
        else:
            self._error = f"Path does not exist: {raw_path}"
            self._set_status(self._error)
            return False

        if not directory.is_dir():
            self._error = f"Directory does not exist: {directory}"
            self._set_status(self._error)
            return False

        page_names = list(
            _natsorted(p.name for p in directory.iterdir() if p.is_file() and p.suffix.lower() in _IMG_EXTS)
        )
        pages_json = data.get("pages") if isinstance(data.get("pages"), dict) else {}
        if not page_names:
            page_names = list(_natsorted(str(k) for k in pages_json.keys() if (directory / str(k)).exists()))
        if not page_names:
            self._error = "No images found in project directory"
            self._set_status(self._error)
            return False

        pages: list[PageData] = []
        for name in page_names:
            original_path = directory / name
            inpainted_path = MainWindowController._inpainted_base_path(directory, name)
            base_path = inpainted_path if inpainted_path is not None else original_path
            reader = QImageReader(str(original_path))
            reader.setAutoTransform(True)
            size = reader.size()
            width = size.width() if size.isValid() else 0
            height = size.height() if size.isValid() else 0
            raw_blocks = pages_json.get(name) if isinstance(pages_json, dict) else None
            raw_blocks_list = copy.deepcopy(raw_blocks) if isinstance(raw_blocks, list) else []
            blocks: list[BlockRecord] = []
            if isinstance(raw_blocks, list):
                for raw_blk in raw_blocks:
                    if isinstance(raw_blk, dict):
                        blocks.append(_parse_block(raw_blk, len(blocks)))
            pages.append(
                PageData(
                    name=name,
                    original_path=str(original_path),
                    base_path=str(base_path),
                    width=width,
                    height=height,
                    blocks=blocks,
                    raw_blocks=raw_blocks_list,
                )
            )

        current_name = data.get("current_img")
        current_index = 0
        if isinstance(current_name, str):
            for i, page in enumerate(pages):
                if page.name == current_name:
                    current_index = i
                    break

        self._directory = str(directory)
        self._project_name = directory.name
        self._project_json = copy.deepcopy(data) if isinstance(data, dict) else {}
        self._project_json_path = str(json_path) if json_path is not None else None
        self.init_project_styles(self._project_json.get("base_styles"))
        self._pages = pages
        self._page_index = -1
        self._selected.clear()
        self._selection_anchor_id = None
        self._selected_transform_index = -1
        self._grid_drag = None
        self._save_state = ""
        self._search_query = ""
        self._search_results = []
        self._search_current = -1
        self._search_revision += 1
        self._search_replace_version_seq = None
        self._search_replace_block_count = 0
        self._search_replace_page_count = 0
        self._search_replace_base_style = (
            0 if self._search_replace_mode == 1 and self._ensure_project_styles() else -1
        )
        self._fg_palette, self._fg_palette_seq = (
            workbench_extra.parse_palette_from_project(self._project_json)
        )
        self._palette_message = ""
        self._color_sample_mode = False
        self._color_sample_message = ""
        self._align_mode = False
        self._align_ghosts = []
        self.alignModeChanged.emit()
        self.alignGhostsChanged.emit()
        self._translation_prep_loaded = False
        self._glossary_rows = []
        self._glossary_path = ""
        self._glossary_message = ""
        self._prep_message = ""
        self._story_synopsis = ""
        self._story_page_summaries = {}
        self._text_edit_session = None
        self._text_edit_timer.stop()
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._saved_history_index = 0
        self.undoStateChanged.emit()
        with self._cache_lock:
            self._image_cache.clear()
            self._thumb_cache.clear()
            self._block_text_cache.clear()
        self._block_metric_cache.clear()
        self._project_serial += 1
        self._text_revision += 1
        self._image_revision += 1
        self._mask_revision += 1
        self._last_import_message = ""
        self._workbench_merge_rows = []
        self._workbench_simple_rows = []
        self._workbench_merge_summary = ""
        self._workbench_merge_detail = ""
        self._workbench_simple_summary = ""
        self._workbench_simple_detail = ""
        self._no_text_pairs = []
        self._no_text_folder = ""
        self._no_text_message = ""
        self._path_reorder_order = []
        self._path_reorder_points = []
        self._path_reorder_message = ""
        self._request_token += 1
        self._pending_images.clear()
        self._error = ""
        self._pages_model.set_pages([p.name for p in pages], thumb_token=self._project_serial)
        if self._directory and self._directory not in self._recent:
            self._recent.insert(0, self._directory)
            self._recent = self._recent[:14]
            try:
                pcfg.recent_proj_list = list(self._recent)
                if self._persist:
                    save_config_now()
            except Exception:
                pass
            self.recentChanged.emit()

        self.projectOpenChanged.emit()
        self.projectPathChanged.emit()
        self.projectNameChanged.emit()
        self.pageCountChanged.emit()
        self.maskChanged.emit()
        self.searchChanged.emit()
        self.searchRollbackChanged.emit()
        self.paletteChanged.emit()
        self.colorSampleChanged.emit()
        self.translationPrepChanged.emit()
        self.projectStylesChanged.emit()
        self.workbenchChanged.emit()
        self.noTextChanged.emit()
        self.pathReorderChanged.emit()
        self._select_page(current_index, force=True)
        return True

    @staticmethod
    def _find_project_json(directory: Path) -> Path | None:
        preferred = directory / f"imgtrans_{directory.name}.json"
        if preferred.is_file():
            return preferred
        candidates = sorted(directory.glob("imgtrans_*.json"))
        if candidates:
            return candidates[0]
        candidates = sorted(p for p in directory.glob("*.json") if p.is_file())
        return candidates[0] if candidates else None

    # ── project save / export ────────────────────────────────

    def _sync_block_payload(
        self, raw_blk: dict, blk: BlockRecord, page_name: str | None = None
    ) -> None:
        xyxy = list(blk.xyxy)
        session = getattr(self, "_resize_preview_session", None)
        if (
            session
            and session.get("bid") == blk.bid
            and (page_name is None or session.get("page_name") == page_name)
        ):
            # A transient resize preview must never leak into saved JSON.
            xyxy = list(session.get("before") or xyxy)
        raw_blk["xyxy"] = [_json_number(v) for v in xyxy]
        raw_blk["text"] = list(blk.source_lines)
        raw_blk["translation"] = blk.translation
        raw_blk["rich_text"] = blk.rich_text
        raw_blk["angle"] = _json_number(blk.angle)
        if isinstance(blk.lines, list) and (blk.lines or "lines" in raw_blk):
            raw_blk["lines"] = copy.deepcopy(blk.lines)
        if isinstance(blk.tags, dict) and (blk.tags or "tags" in raw_blk):
            raw_blk["tags"] = copy.deepcopy(blk.tags)
        if blk.merged or "merged" in raw_blk:
            raw_blk["merged"] = bool(blk.merged)
        if getattr(blk, "det_model", None):
            raw_blk["det_model"] = str(blk.det_model)
        try:
            detected_size = float(getattr(blk, "_detected_font_size", -1.0) or -1.0)
        except (TypeError, ValueError):
            detected_size = -1.0
        if detected_size > 0:
            raw_blk["_detected_font_size"] = detected_size
        source_size = _as_source_font_size(getattr(blk, "_source_font_size", None))
        if source_size is not None:
            raw_blk["_source_font_size"] = source_size
        if blk.src_is_vertical is not None and (
            "src_is_vertical" in raw_blk
            or bool(blk.src_is_vertical) != bool(blk.vertical)
        ):
            raw_blk["src_is_vertical"] = bool(blk.src_is_vertical)

        ff = raw_blk.get("fontformat")
        if not isinstance(ff, dict):
            ff = {}
        serialized = copy.deepcopy(blk.font_format.to_serializable_dict())
        # Keep fork-only default values pruned like legacy FontFormat.
        for key in ("strikeout", "shadow_include_stroke", "stroke_color_custom"):
            if not serialized.get(key):
                serialized.pop(key, None)
        serialized.pop("punctuation_alignment", None)
        ff.update(serialized)
        raw_blk["fontformat"] = ff
        # Keep deprecated flat keys coherent when a legacy block carries them.
        for key in list(raw_blk.keys()):
            if key in serialized and key not in ("fontformat", "text_effects", "text_transform"):
                raw_blk[key] = copy.deepcopy(serialized[key])
        if "bold" in raw_blk:
            raw_blk["bold"] = bool(blk.font_weight >= 600)
        if "_alignment" in raw_blk:
            raw_blk["_alignment"] = int(blk.alignment)
        if any(k in raw_blk for k in ("fg_r", "fg_g", "fg_b")):
            raw_blk["fg_r"], raw_blk["fg_g"], raw_blk["fg_b"] = [int(v) for v in blk.frgb]
        if any(k in raw_blk for k in ("bg_r", "bg_g", "bg_b")):
            raw_blk["bg_r"], raw_blk["bg_g"], raw_blk["bg_b"] = [int(v) for v in blk.srgb]

        # Block bubble / flow-shape keys follow legacy TextBlock.to_dict:
        # absent when unset, present (even {}) for a default-style bubble.
        if blk.bubble is None:
            raw_blk.pop("bubble", None)
        else:
            raw_blk["bubble"] = copy.deepcopy(blk.bubble)
        if blk.bubble_shape is None:
            raw_blk.pop("bubble_shape", None)
        else:
            raw_blk["bubble_shape"] = blk.bubble_shape.to_serializable_dict()
        if blk.bubble_layout:
            raw_blk["bubble_layout"] = True
        else:
            raw_blk.pop("bubble_layout", None)
        if blk.bubble_group is None:
            raw_blk.pop("bubble_group", None)
        else:
            raw_blk["bubble_group"] = str(blk.bubble_group)

    def _build_project_payload(self) -> dict:
        payload = copy.deepcopy(self._project_json) if isinstance(self._project_json, dict) else {}
        pages_out = payload.get("pages")
        if not isinstance(pages_out, dict):
            pages_out = {}
            payload["pages"] = pages_out
        for page in self._pages:
            raw_blocks = page.raw_blocks if isinstance(page.raw_blocks, list) else []
            new_blocks: list = []
            for index, blk in enumerate(page.blocks):
                raw_blk = (
                    copy.deepcopy(raw_blocks[index])
                    if index < len(raw_blocks) and isinstance(raw_blocks[index], dict)
                    else {}
                )
                self._sync_block_payload(raw_blk, blk, page.name)
                new_blocks.append(raw_blk)
            for extra in raw_blocks[len(page.blocks):]:
                new_blocks.append(copy.deepcopy(extra))
            pages_out[page.name] = new_blocks
        if self._directory:
            payload["directory"] = self._directory
        current_name = self._current_page_name()
        if current_name:
            payload["current_img"] = current_name
        workbench_extra.sync_palette_to_project(
            payload, self._fg_palette, self._fg_palette_seq
        )
        self.sync_project_styles_to_payload(payload)
        return payload

    def _resolve_save_target(self, path: str | None) -> tuple[Path, bool] | None:
        """Return ``(json_path, is_directory_target)`` for a save request."""
        raw_target = self._local_path(path) if path else ""
        if raw_target:
            target = Path(raw_target)
            is_dir = target.is_dir() or target.suffix.lower() != ".json"
            if is_dir:
                return (target, True)
            return (target, False)
        if self._project_json_path:
            return (Path(self._project_json_path), False)
        if self._directory:
            directory = Path(self._directory)
            return (directory / f"imgtrans_{directory.name}.json", False)
        return None

    def _prepare_save_directory(self, dest_dir: Path) -> bool:
        current = Path(self._directory) if self._directory else None
        same = current is not None and os.path.normcase(
            os.path.abspath(str(current))
        ) == os.path.normcase(os.path.abspath(str(dest_dir)))
        if not same:
            if current is None:
                return False
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
                shutil.copytree(current, dest_dir, dirs_exist_ok=True)
            except Exception as exc:
                self._error = str(exc)
                self._set_status(f"Failed to copy project directory: {exc}")
                return False
            old_json_name = (
                Path(self._project_json_path).name if self._project_json_path else ""
            )
            target_json_name = f"imgtrans_{dest_dir.name}.json"
            if old_json_name and old_json_name != target_json_name:
                stale = dest_dir / old_json_name
                try:
                    if stale.is_file():
                        stale.unlink()
                except OSError:
                    pass
            self._directory = str(dest_dir)
            self._project_name = dest_dir.name
            self._project_json_path = str(dest_dir / target_json_name)
            for page in self._pages:
                original = dest_dir / page.name
                inpainted = MainWindowController._inpainted_base_path(dest_dir, page.name)
                page.original_path = str(original)
                page.base_path = str(inpainted if inpainted is not None else original)
            self.projectPathChanged.emit()
            self.projectNameChanged.emit()
            self.titleTextChanged.emit()
        return True

    # ── mask persistence / rendering ─────────────────────────

    def _mask_dir_for(self, page: PageData) -> Path:
        if self._directory:
            base = Path(self._directory)
        else:
            base = Path(page.original_path).parent
        return base / "mask"

    def _mask_path_for(self, page: PageData) -> Path:
        # Legacy ProjImgTrans.get_mask_path: <project>/mask/<stem><ext>.
        return self._mask_dir_for(page) / f"{Path(page.name).stem}.png"

    def _ensure_page_mask(self, page: PageData) -> QImage | None:
        with self._cache_lock:
            return self._ensure_page_mask_locked(page)

    def _ensure_page_mask_locked(self, page: PageData) -> QImage | None:
        if page.mask_image is not None:
            return page.mask_image
        width = int(page.width or 0)
        height = int(page.height or 0)
        if width <= 0 or height <= 0:
            return None
        image: QImage | None = None
        mask_dir = self._mask_dir_for(page)
        stem = Path(page.name).stem
        candidates = [mask_dir / f"{stem}.png"]
        try:
            ext = str(getattr(pcfg, "intermediate_imgsave_ext", ".png") or ".png")
        except Exception:
            ext = ".png"
        if ext and ext != ".png":
            candidates.append(mask_dir / f"{stem}{ext}")
        candidates.append(mask_dir / f"{stem}.jxl")
        for candidate in candidates:
            if not candidate.is_file():
                continue
            loaded = QImage(str(candidate))
            if not loaded.isNull():
                image = loaded
                break
        if image is None:
            image = QImage(width, height, QImage.Format.Format_Grayscale8)
            image.fill(0)
        else:
            if image.width() != width or image.height() != height:
                image = image.scaled(
                    width,
                    height,
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                )
            image = image.convertToFormat(QImage.Format.Format_Grayscale8)
        page.mask_image = image
        return image

    def _persist_page_mask(self, page: PageData) -> bool:
        if page.mask_image is None:
            return False
        path = self._mask_path_for(page)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            gray = page.mask_image.convertToFormat(QImage.Format.Format_Grayscale8)
            if not gray.save(str(tmp_path), "PNG"):
                raise OSError(f"QImage could not write {tmp_path}")
            os.replace(tmp_path, path)
            return True
        except Exception as exc:
            self._error = str(exc)
            self._set_status(f"Failed to save mask: {exc}")
            return False

    @staticmethod
    def _qimage_bytes(image: QImage) -> bytes:
        gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
        bits = gray.constBits()
        try:
            return bytes(bits)
        except Exception:
            return gray.bits().tobytes()

    def mask_preview_image(self, page_index: int = -1) -> QImage:
        with self._cache_lock:
            return self._mask_preview_image_locked(page_index)

    def _mask_preview_image_locked(self, page_index: int = -1) -> QImage:
        index = self._page_index if page_index < 0 else int(page_index)
        if not (0 <= index < len(self._pages)):
            return QImage()
        page = self._pages[index]
        mask = self._ensure_page_mask_locked(page)
        if mask is None:
            return QImage()
        gray = mask.convertToFormat(QImage.Format.Format_Grayscale8)
        width, height = gray.width(), gray.height()
        if width <= 0 or height <= 0:
            return QImage()
        try:
            import numpy as np

            bpl = gray.bytesPerLine()
            buf = np.frombuffer(
                gray.constBits(), dtype=np.uint8, count=bpl * height
            ).reshape(height, bpl)[:, :width]
            rgb = _parse_color_value(self._mask_color) or (127, 0, 127)
            out = np.empty((height, width, 4), dtype=np.uint8)
            out[..., 0] = rgb[2]
            out[..., 1] = rgb[1]
            out[..., 2] = rgb[0]
            out[..., 3] = buf
            return QImage(
                out.tobytes(), width, height, width * 4, QImage.Format.Format_ARGB32
            ).copy()
        except Exception:
            return QImage()

    def mask_pixel_value(self, x: int, y: int) -> int:
        if not (0 <= self._page_index < len(self._pages)):
            return 0
        page = self._pages[self._page_index]
        mask = self._ensure_page_mask(page)
        if mask is None:
            return 0
        x, y = int(x), int(y)
        if not (0 <= x < mask.width() and 0 <= y < mask.height()):
            return 0
        return int(mask.pixelColor(x, y).red())

    def _set_page_mask_image(
        self, page: PageData, image: QImage, *, persist: bool = True
    ) -> None:
        page.mask_image = image.convertToFormat(QImage.Format.Format_Grayscale8)
        self._mask_revision += 1
        if persist and self._directory:
            self._persist_page_mask(page)
        self.maskChanged.emit()
        self.repaintRequested.emit()

    def _apply_mask_operation(
        self,
        page: PageData,
        draw_fn,
        *,
        label: str,
        erase: bool = False,
    ) -> bool:
        if self._inpaint_busy_block():
            return False
        self._clear_inpaint_confirm()
        self._last_mask_paint = None
        before = self._ensure_page_mask(page)
        if before is None:
            return False
        before_copy = before.copy()
        working = before.copy()
        painter = QPainter(working)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            draw_fn(painter, working)
        finally:
            painter.end()
        working = working.convertToFormat(QImage.Format.Format_Grayscale8)
        if self._qimage_bytes(before) == self._qimage_bytes(working):
            return False
        after_copy = working.copy()
        self._set_page_mask_image(page, working)
        command = _MaskCommand("mask", page.name, before_copy, after_copy, label)
        self._push_undo_command(command)
        self._last_mask_paint = self._capture_mask_paint(
            page,
            command,
            before_copy,
            after_copy,
            draw_fn,
            erase=erase,
        )
        self._mark_unsaved()
        self._set_status(label)
        return True

    def _capture_mask_paint(
        self,
        page: PageData,
        command: _MaskCommand,
        before: QImage,
        after: QImage,
        draw_fn,
        *,
        erase: bool,
    ) -> dict:
        """Record the just-painted region for optional auto-inpaint dispatch."""
        record = {
            "page_name": page.name,
            "command": command,
            "before": before,
            "after": after,
            "erase": bool(erase),
            "stroke_mask": None,
            "rect": None,
        }
        if erase:
            return record
        stroke = QImage(before.width(), before.height(), QImage.Format.Format_Grayscale8)
        stroke.fill(0)
        painter = QPainter(stroke)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            draw_fn(painter, stroke)
        finally:
            painter.end()
        stroke_arr = self._qimage_gray_array(stroke)
        if stroke_arr is None:
            return record
        try:
            import numpy as np

            ys, xs = np.nonzero(stroke_arr > 127)
            if xs.size == 0:
                return record
            x1 = int(xs.min())
            y1 = int(ys.min())
            x2 = int(xs.max()) + 1
            y2 = int(ys.max()) + 1
            record["rect"] = [x1, y1, x2, y2]
            record["stroke_mask"] = np.ascontiguousarray(
                stroke_arr[y1:y2, x1:x2]
            )
        except Exception:
            return record
        return record

    def paint_mask_stroke(
        self,
        points,
        size: float | None = None,
        erase: bool = False,
        shape: str = "",
    ) -> bool:
        if not (0 <= self._page_index < len(self._pages)):
            return False
        page = self._pages[self._page_index]
        if self._ensure_page_mask(page) is None:
            return False
        parsed: list[tuple[float, float]] = []
        if isinstance(points, (list, tuple)):
            for point in points:
                if isinstance(point, (list, tuple)) and len(point) >= 2:
                    parsed.append((_as_float(point[0]), _as_float(point[1])))
                elif isinstance(point, dict) and "x" in point and "y" in point:
                    parsed.append((_as_float(point["x"]), _as_float(point["y"])))
        if not parsed:
            return False
        width = max(1.0, min(1000.0, _as_float(size, self._brush_size)))
        shape_name = str(shape or self._brush_shape).lower()
        if shape_name in ("rectangle", "rect", "square"):
            shape_name = "rect"
        else:
            shape_name = "circle"
        color = QColor(0, 0, 0) if erase else QColor(255, 255, 255)
        pen = QPen(color, width)
        if shape_name == "rect":
            pen.setCapStyle(Qt.PenCapStyle.SquareCap)
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        else:
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

        def _draw(painter: QPainter, image: QImage) -> None:
            painter.setClipRect(0, 0, image.width(), image.height())
            painter.setPen(pen)
            if shape_name == "rect":
                painter.setBrush(color)
                half = width / 2.0
                for px, py in parsed:
                    painter.drawRect(QRectF(px - half, py - half, width, width))
            else:
                if len(parsed) == 1:
                    px, py = parsed[0]
                    half = width / 2.0
                    painter.setBrush(color)
                    painter.drawEllipse(QRectF(px - half, py - half, width, width))
                else:
                    for index in range(len(parsed) - 1):
                        x1, y1 = parsed[index]
                        x2, y2 = parsed[index + 1]
                        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        label = "Eraser" if erase else "Brush Stroke"
        return self._apply_mask_operation(page, _draw, label=label, erase=erase)

    def paint_mask_rect(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        erase: bool = False,
    ) -> bool:
        if not (0 <= self._page_index < len(self._pages)):
            return False
        page = self._pages[self._page_index]
        if self._ensure_page_mask(page) is None:
            return False
        left, right = sorted((float(x1), float(x2)))
        top, bottom = sorted((float(y1), float(y2)))
        if right - left < 1.0 or bottom - top < 1.0:
            return False
        color = QColor(0, 0, 0) if erase else QColor(255, 255, 255)

        def _draw(painter: QPainter, image: QImage) -> None:
            painter.setClipRect(0, 0, image.width(), image.height())
            painter.fillRect(
                QRectF(left, top, right - left, bottom - top), color
            )

        label = "Rect Erase" if erase else "Rectangle Mask"
        return self._apply_mask_operation(page, _draw, label=label, erase=erase)

    def clear_mask(self) -> bool:
        if self._inpaint_busy_block():
            return False
        self._clear_inpaint_confirm()
        if not (0 <= self._page_index < len(self._pages)):
            return False
        page = self._pages[self._page_index]
        before = self._ensure_page_mask(page)
        if before is None:
            return False
        before_copy = before.copy()
        working = QImage(before.width(), before.height(), QImage.Format.Format_Grayscale8)
        working.fill(0)
        if self._qimage_bytes(before) == self._qimage_bytes(working):
            return False
        after_copy = working.copy()
        self._set_page_mask_image(page, working)
        self._push_undo_command(
            _MaskCommand("mask", page.name, before_copy, after_copy, "Clear Mask")
        )
        self._last_mask_paint = None
        self._clear_staged_rect()
        self._mark_unsaved()
        self._set_status("Clear Mask")
        return True

    # ── rectangle tool (segmentation + staged preview) ─────────

    def _clear_staged_rect(self) -> None:
        if self._staged_rect is None:
            return
        self._clear_inpaint_confirm()
        self._staged_rect = None
        self._staged_rect_revision += 1
        self.maskChanged.emit()
        self.drawingStateChanged.emit()

    @Slot(result=bool)
    def cancelStagedRect(self) -> bool:
        """Discard the staged rectangle selection (Delete / Ctrl+D in rect tool)."""
        if self._inpaint_busy_block():
            return False
        if self._staged_rect is None:
            return False
        self._clear_staged_rect()
        self._set_status(QCoreApplication.translate("RectPanel", "Delete"))
        return True

    @Slot(result=bool)
    def clearRepairSelection(self) -> bool:
        """Clear both the staged rectangle and the painted page mask."""
        if self._inpaint_busy_block():
            return False
        self._clear_inpaint_confirm()
        cleared = False
        if self._staged_rect is not None:
            self._clear_staged_rect()
            cleared = True
        if self.clear_mask():
            cleared = True
        return cleared

    @staticmethod
    def _dilate_mask_array(mask, ksize: int):
        import cv2
        import numpy as np

        if mask is None:
            return None
        k = max(0, int(ksize))
        base = np.ascontiguousarray(np.asarray(mask, dtype=np.uint8))
        if k <= 0:
            return base
        element = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1), (k, k)
        )
        return cv2.dilate(base, element)

    def _rect_segmentation(self, page: PageData, x1: int, y1: int, x2: int, y2: int):
        import numpy as np

        from utils.textblock_mask import (
            canny_flood,
            connected_canny_flood,
            existing_mask,
        )

        page_index = self._page_index_by_name(page.name)
        image = self.cached_page_image("base", page_index)
        if image is None or image.isNull():
            image = self._read_image_auto(page.base_path or page.original_path)
        if image is None or image.isNull():
            return None
        arr = self._qimage_rgba_array(image)
        if arr is None or arr.shape[0] < y2 or arr.shape[1] < x2:
            return None
        crop = np.ascontiguousarray(arr[y1:y2, x1:x2, :3])
        mask_img = self._ensure_page_mask(page)
        mask_crop = None
        if mask_img is not None:
            mask_arr = self._qimage_gray_array(mask_img)
            if (
                mask_arr is not None
                and mask_arr.shape[0] >= y2
                and mask_arr.shape[1] >= x2
            ):
                mask_crop = np.ascontiguousarray(mask_arr[y1:y2, x1:x2])
        if mask_crop is None:
            mask_crop = np.zeros((y2 - y1, x2 - x1), dtype=np.uint8)
        method = max(0, min(2, self.rectMethod))
        fn = [canny_flood, connected_canny_flood, existing_mask][method]
        try:
            result = fn(crop, mask=mask_crop)
        except Exception as exc:
            self._error = str(exc)
            return None
        seg = result[0] if isinstance(result, tuple) else result
        seg = np.asarray(seg)
        if seg.ndim == 3:
            seg = seg[..., 0]
        if seg.shape[:2] != (y2 - y1, x2 - x1):
            return None
        return np.ascontiguousarray((seg > 127).astype(np.uint8) * 255)

    def _rebuild_staged_rect_mask(self, *, recompute_base: bool = False) -> None:
        staged = self._staged_rect
        if staged is None:
            return
        page = next(
            (p for p in self._pages if p.name == staged["page_name"]), None
        )
        if page is None:
            self._clear_staged_rect()
            return
        x1, y1, x2, y2 = staged["rect"]
        if recompute_base or staged.get("method") != self.rectMethod:
            base = self._rect_segmentation(page, x1, y1, x2, y2)
            if base is None:
                self._clear_staged_rect()
                return
            staged["base_mask"] = base
            staged["method"] = self.rectMethod
        staged["mask"] = self._dilate_mask_array(
            staged["base_mask"], self.rectDilate
        )
        self._staged_rect_revision += 1
        self.maskChanged.emit()
        self.drawingStateChanged.emit()

    def staged_mask_preview_image(self) -> QImage:
        import numpy as np

        staged = self._staged_rect
        if staged is None:
            return QImage()
        mask = staged.get("mask")
        if mask is None:
            return QImage()
        arr = np.asarray(mask, dtype=np.uint8)
        if arr.ndim != 2 or arr.size == 0:
            return QImage()
        height, width = arr.shape[:2]
        rgb = _parse_color_value(self._mask_color) or (127, 0, 127)
        out = np.empty((height, width, 4), dtype=np.uint8)
        out[..., 0] = rgb[2]
        out[..., 1] = rgb[1]
        out[..., 2] = rgb[0]
        out[..., 3] = (arr.astype(np.uint16) // 2).astype(np.uint8)
        return QImage(
            out.tobytes(), width, height, width * 4, QImage.Format.Format_ARGB32
        ).copy()

    @Property(str, notify=maskChanged)
    def stagedRectPreviewUrl(self) -> str:
        if self._staged_rect is None:
            return ""
        return (
            f"image://mask/preview/{self._staged_rect_revision}/"
            f"{self._mask_color.lstrip('#')}"
        )

    @Property(int, notify=maskChanged)
    def stagedRectX(self) -> int:
        return int(self._staged_rect["rect"][0]) if self._staged_rect else 0

    @Property(int, notify=maskChanged)
    def stagedRectY(self) -> int:
        return int(self._staged_rect["rect"][1]) if self._staged_rect else 0

    @Property(int, notify=maskChanged)
    def stagedRectWidth(self) -> int:
        if not self._staged_rect:
            return 0
        rect = self._staged_rect["rect"]
        return int(rect[2] - rect[0])

    @Property(int, notify=maskChanged)
    def stagedRectHeight(self) -> int:
        if not self._staged_rect:
            return 0
        rect = self._staged_rect["rect"]
        return int(rect[3] - rect[1])

    @Slot(float, float, float, float, bool, result=bool)
    def performRectTool(
        self, x1: float, y1: float, x2: float, y2: float, erase: bool = False
    ) -> bool:
        """Finish a rectangle selection: segment text or restore original pixels."""
        if self._inpaint_busy_block():
            return False
        if not (self._pages and 0 <= self._page_index < len(self._pages)):
            return False
        self._clear_inpaint_confirm()
        page = self._pages[self._page_index]
        left, right = sorted((float(x1), float(x2)))
        top, bottom = sorted((float(y1), float(y2)))
        width, height = page.width, page.height
        if width > 0 and height > 0:
            left = max(0.0, min(float(width - 1), left))
            right = max(0.0, min(float(width), right))
            top = max(0.0, min(float(height - 1), top))
            bottom = max(0.0, min(float(height), bottom))
        ix1, iy1, ix2, iy2 = (
            int(round(left)),
            int(round(top)),
            int(round(right)),
            int(round(bottom)),
        )
        if ix2 - ix1 < 2 or iy2 - iy1 < 2:
            return False
        if erase:
            return self.restoreMaskRect(ix1, iy1, ix2, iy2)
        base = self._rect_segmentation(page, ix1, iy1, ix2, iy2)
        if base is None:
            self._set_status(
                QCoreApplication.translate("InpaintThread", "Inpainting Failed.")
            )
            return False
        masked = self._dilate_mask_array(base, self.rectDilate)
        self._staged_rect = {
            "page_name": page.name,
            "rect": [ix1, iy1, ix2, iy2],
            "base_mask": base,
            "mask": masked,
            "method": self.rectMethod,
        }
        self._staged_rect_revision += 1
        self.maskChanged.emit()
        self.drawingStateChanged.emit()
        self._set_status(QCoreApplication.translate("RectPanel", "Rectangle Mask"))
        if self._should_auto_inpaint():
            self._request_staged_rect_inpaint()
        return True

    def _staged_rect_request(self):
        import numpy as np

        staged = self._staged_rect
        if not isinstance(staged, dict):
            return None
        page = next(
            (p for p in self._pages if p.name == staged.get("page_name")), None
        )
        if page is None or page.name != self._current_page_name():
            self._clear_staged_rect()
            return None
        rect = staged.get("rect")
        mask = staged.get("mask")
        if not isinstance(rect, (list, tuple)) or len(rect) < 4 or mask is None:
            self._clear_staged_rect()
            return None
        x1, y1, x2, y2 = (int(v) for v in list(rect)[:4])
        mask_arr = np.ascontiguousarray(np.asarray(mask, dtype=np.uint8))
        if mask_arr.shape[:2] != (y2 - y1, x2 - x1):
            self._clear_staged_rect()
            return None
        return staged, page, mask_arr, [x1, y1, x2, y2]

    def _repair_area_ratio(self, page: PageData, mask_arr) -> float:
        try:
            import numpy as np

            total = max(1, int(page.width) * int(page.height))
            arr = np.asarray(mask_arr, dtype=np.uint8)
            return float(np.count_nonzero(arr > 127)) / float(total)
        except Exception:
            return 0.0

    def _repair_needs_confirm(self, model: str, area_ratio: float) -> bool:
        if model == "none":
            return False
        if model not in _LOW_COST_REPAIR_MODELS:
            return True
        return float(area_ratio) >= _REPAIR_AREA_CONFIRM_RATIO

    def _repair_confirm_reason(self, model: str, area_ratio: float) -> str:
        costly = model not in _LOW_COST_REPAIR_MODELS and model != "none"
        large = float(area_ratio) >= _REPAIR_AREA_CONFIRM_RATIO
        if costly and large:
            return "both"
        if costly:
            return "model"
        return "area"

    def _stage_inpaint_confirm(
        self,
        *,
        kind: str,
        model: str,
        area_ratio: float,
        info: dict | None = None,
        mode: str = "",
    ) -> None:
        self._inpaint_confirm = {
            "kind": kind,
            "model": model,
            "area_ratio": float(area_ratio),
            "estimate_seconds": float(self._inpaint_last_durations.get(model, 0.0)),
            "reason": self._repair_confirm_reason(model, area_ratio),
            "info": info,
            "mode": mode,
        }
        self.inpaintConfirmChanged.emit()

    def _request_staged_rect_inpaint(self) -> bool:
        if self._inpaint_busy_block():
            return False
        request = self._staged_rect_request()
        if request is None:
            self._set_status(
                QCoreApplication.translate("DrawingPanel", "No mask to inpaint")
            )
            return False
        _staged, page, mask_arr, _rect = request
        model = self._repair_model_value()
        area_ratio = self._repair_area_ratio(page, mask_arr)
        if self._repair_needs_confirm(model, area_ratio):
            self._stage_inpaint_confirm(
                kind="staged_rect", model=model, area_ratio=area_ratio
            )
            return True
        self._clear_inpaint_confirm()
        return self._dispatch_staged_rect_repair(model)

    def _trigger_staged_rect_inpaint(self) -> bool:
        return self._request_staged_rect_inpaint()

    def _dispatch_staged_rect_repair(self, model: str | None = None) -> bool:
        if self._inpaint_busy_block():
            return False
        request = self._staged_rect_request()
        if request is None:
            self._set_status(
                QCoreApplication.translate("DrawingPanel", "No mask to inpaint")
            )
            return False
        _staged, page, mask_arr, rect = request
        x1, y1, x2, y2 = rect
        before = self._ensure_page_mask(page)
        if before is None:
            return False
        before_copy = before.copy()
        mask_before_arr = self._qimage_gray_array(before)
        if mask_before_arr is None:
            return False
        working = mask_before_arr.copy()
        working[y1:y2, x1:x2] = mask_arr
        after_img = self._array_to_gray_qimage(working)
        if after_img is None or after_img.isNull():
            return False
        after_copy = after_img.copy()
        self._set_page_mask_image(page, after_img)
        command = _MaskCommand(
            "mask",
            page.name,
            before_copy,
            after_copy,
            QCoreApplication.translate("RectPanel", "Rectangle Mask"),
        )
        self._push_undo_command(command)
        info = {
            "page_name": page.name,
            "stroke_mask": mask_arr,
            "rect": [x1, y1, x2, y2],
            "command": command,
            "before": before_copy,
            "after": after_copy,
            "erase": False,
            "is_rect": True,
        }
        self._last_mask_paint = info
        self._clear_staged_rect()
        return self._trigger_mask_inpaint(
            info, "rect", model=model or self._repair_model_value()
        )

    def _rollback_mask_command(self, command, page_name: str, before_image) -> bool:
        if command is None:
            self._last_mask_paint = None
            return False
        if self._undo_stack and self._undo_stack[-1] is command:
            self._undo_stack.pop()
            self.undoStateChanged.emit()
        page = next((p for p in self._pages if p.name == page_name), None)
        if page is not None and isinstance(before_image, QImage):
            page.mask_image = before_image.copy().convertToFormat(
                QImage.Format.Format_Grayscale8
            )
            self._mask_revision += 1
            if self._directory:
                self._persist_page_mask(page)
            self.maskChanged.emit()
            self.repaintRequested.emit()
        self._last_mask_paint = None
        return True

    def _apply_restore_region(
        self,
        page: PageData,
        region_mask,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        *,
        label: str,
    ) -> bool:
        import numpy as np

        if not self._directory:
            return False
        original = self._read_image_auto(page.original_path)
        base = self._read_image_auto(page.base_path or page.original_path)
        if original.isNull() or base.isNull():
            return False
        orig_arr = self._qimage_rgba_array(original)
        base_arr = self._qimage_rgba_array(base)
        if (
            orig_arr is None
            or base_arr is None
            or orig_arr.shape[:2] != base_arr.shape[:2]
        ):
            return False
        region = np.asarray(region_mask, dtype=np.uint8)
        if region.shape[:2] != (y2 - y1, x2 - x1):
            return False
        edited = base_arr.copy()
        target = edited[y1:y2, x1:x2]
        src = orig_arr[y1:y2, x1:x2]
        take = region > 127
        if not bool(np.any(take)):
            return False
        target[take] = src[take]
        edited[y1:y2, x1:x2] = target
        after_image = self._array_to_rgba_qimage(edited)
        after_bytes = self._qimage_to_png_bytes(after_image)
        if not after_bytes:
            return False
        target_rel = f"inpainted/{Path(page.name).stem}.png"
        target_path = Path(self._directory) / target_rel
        before_bytes = target_path.read_bytes() if target_path.is_file() else None
        before_base = str(page.base_path or page.original_path)
        after_base = str(target_path)
        mask_before = self._ensure_page_mask(page)
        if mask_before is None:
            return False
        mask_before_copy = mask_before.copy()
        mask_arr = self._qimage_gray_array(mask_before)
        if mask_arr is None:
            return False
        mask_after_arr = mask_arr.copy()
        mask_after_arr[y1:y2, x1:x2][take] = 0
        mask_after = self._array_to_gray_qimage(mask_after_arr)
        if mask_after is None or mask_after.isNull():
            return False
        command = _InpaintCommand(
            "inpaint",
            [
                (
                    page.name,
                    before_bytes,
                    after_bytes,
                    before_base,
                    after_base,
                    target_rel,
                )
            ],
            label=label,
            mask_page_name=page.name,
            mask_before=mask_before_copy,
            mask_after=mask_after,
        )
        self._push_undo_command(command)
        self._apply_inpaint_command(command, use_before=False)
        self._set_status(label)
        return True

    @Slot(float, float, float, float, result=bool)
    def restoreMaskRect(
        self, x1: float, y1: float, x2: float, y2: float
    ) -> bool:
        import numpy as np

        if self._inpaint_busy_block():
            return False
        self._clear_inpaint_confirm()
        if not (self._pages and 0 <= self._page_index < len(self._pages)):
            return False
        page = self._pages[self._page_index]
        left, right = sorted((float(x1), float(x2)))
        top, bottom = sorted((float(y1), float(y2)))
        width, height = page.width, page.height
        if width > 0 and height > 0:
            left = max(0.0, min(float(width - 1), left))
            right = max(0.0, min(float(width), right))
            top = max(0.0, min(float(height - 1), top))
            bottom = max(0.0, min(float(height), bottom))
        ix1, iy1, ix2, iy2 = (
            int(round(left)),
            int(round(top)),
            int(round(right)),
            int(round(bottom)),
        )
        if ix2 - ix1 < 1 or iy2 - iy1 < 1:
            return False
        region = np.full((iy2 - iy1, ix2 - ix1), 255, dtype=np.uint8)
        return self._apply_restore_region(
            page,
            region,
            ix1,
            iy1,
            ix2,
            iy2,
            label=QCoreApplication.translate("UndoCommand", "Erase Inpaint"),
        )

    @Slot("QVariantList", float, str, result=bool)
    def restoreMaskStroke(
        self, points, size: float = 0.0, shape: str = ""
    ) -> bool:
        import numpy as np

        if self._inpaint_busy_block():
            return False
        self._clear_inpaint_confirm()
        if not (self._pages and 0 <= self._page_index < len(self._pages)):
            return False
        page = self._pages[self._page_index]
        mask_image = self._ensure_page_mask(page)
        if mask_image is None:
            return False
        parsed: list[tuple[float, float]] = []
        if isinstance(points, (list, tuple)):
            for point in points:
                if isinstance(point, (list, tuple)) and len(point) >= 2:
                    parsed.append((_as_float(point[0]), _as_float(point[1])))
                elif isinstance(point, dict) and "x" in point and "y" in point:
                    parsed.append((_as_float(point["x"]), _as_float(point["y"])))
        if not parsed:
            return False
        width = max(1.0, min(1000.0, _as_float(size, self._brush_size)))
        shape_name = str(shape or self._brush_shape).lower()
        if shape_name in ("rectangle", "rect", "square"):
            shape_name = "rect"
        else:
            shape_name = "circle"
        stroke = QImage(
            mask_image.width(),
            mask_image.height(),
            QImage.Format.Format_Grayscale8,
        )
        stroke.fill(0)
        painter = QPainter(stroke)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.setClipRect(0, 0, stroke.width(), stroke.height())
            pen = QPen(QColor(255, 255, 255), width)
            if shape_name == "rect":
                pen.setCapStyle(Qt.PenCapStyle.SquareCap)
                pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            else:
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            if shape_name == "rect":
                painter.setBrush(QColor(255, 255, 255))
                half = width / 2.0
                for px, py in parsed:
                    painter.drawRect(QRectF(px - half, py - half, width, width))
            else:
                if len(parsed) == 1:
                    px, py = parsed[0]
                    half = width / 2.0
                    painter.setBrush(QColor(255, 255, 255))
                    painter.drawEllipse(QRectF(px - half, py - half, width, width))
                else:
                    for index in range(len(parsed) - 1):
                        x1, y1 = parsed[index]
                        x2, y2 = parsed[index + 1]
                        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        finally:
            painter.end()
        stroke_arr = self._qimage_gray_array(stroke)
        existing_arr = self._qimage_gray_array(mask_image)
        if stroke_arr is None or existing_arr is None:
            return False
        effective = np.where(
            (stroke_arr > 127) & (existing_arr > 127), 255, 0
        ).astype(np.uint8)
        ys, xs = np.nonzero(effective > 0)
        if xs.size == 0:
            return False
        x1 = int(xs.min())
        y1 = int(ys.min())
        x2 = int(xs.max()) + 1
        y2 = int(ys.max()) + 1
        region = np.ascontiguousarray(effective[y1:y2, x1:x2])
        return self._apply_restore_region(
            page,
            region,
            x1,
            y1,
            x2,
            y2,
            label=QCoreApplication.translate("UndoCommand", "Erase Inpaint"),
        )

    def save_mask(self) -> bool:
        if not (0 <= self._page_index < len(self._pages)):
            return False
        page = self._pages[self._page_index]
        self._ensure_page_mask(page)
        ok = self._persist_page_mask(page)
        if ok:
            self._set_status(f"Saved mask: {self._mask_path_for(page)}")
        return ok

    @Slot(float, float, result=int)
    def maskPixelValue(self, x: int, y: int) -> int:
        return self.mask_pixel_value(int(x), int(y))

    @Slot(int, result=str)
    def maskPathForPage(self, page_index: int) -> str:
        index = int(page_index)
        if not (0 <= index < len(self._pages)):
            return ""
        return str(self._mask_path_for(self._pages[index]))

    @Slot(result=bool)
    def saveMask(self) -> bool:
        return self.save_mask()

    @Slot(result=bool)
    def clearMask(self) -> bool:
        return self.clear_mask()

    @Slot("QVariantList", float, bool, str, result=bool)
    def paintMaskStroke(
        self, points, size: float, erase: bool, shape: str
    ) -> bool:
        return self.paint_mask_stroke(points, size, erase, shape)

    @Slot(float, float, float, float, bool, result=bool)
    def paintMaskRect(
        self, x1: float, y1: float, x2: float, y2: float, erase: bool
    ) -> bool:
        return self.paint_mask_rect(x1, y1, x2, y2, erase)

    def save_project(self, path: str | None = None) -> bool:
        self.commitTextEdit()
        if not self._pages or not self._directory:
            self._set_status("No project to save")
            return False
        resolved = self._resolve_save_target(path)
        if resolved is None:
            self._set_status("No save target")
            return False
        self._bake_all_drawing_layers()
        target, is_directory = resolved
        if is_directory:
            if not self._prepare_save_directory(target):
                return False
            target = Path(self._project_json_path or (target / f"imgtrans_{target.name}.json"))
            self._project_json_path = str(target)
        else:
            self._project_json_path = str(target)
        for page in self._pages:
            if page.mask_image is not None:
                self._persist_page_mask(page)
        payload = self._build_project_payload()
        try:
            _atomic_write_text(
                target, json.dumps(payload, ensure_ascii=False, indent=2)
            )
        except Exception as exc:
            self._error = str(exc)
            self._set_status(f"Failed to save project: {exc}")
            return False
        self._project_json = copy.deepcopy(payload)
        self._save_state = ""
        self._saved_history_index = len(self._undo_stack)
        for page in self._pages:
            for blk in page.blocks:
                blk.dirty = False
        self._pages_model.set_dirty(set())
        self._blocks_model.notify_all()
        self.titleTextChanged.emit()
        self.undoStateChanged.emit()
        self._set_status(f"Saved: {target}")
        return True

    @Slot(result=bool)
    def saveProject(self) -> bool:
        return self.save_project()

    @Slot(str, result=bool)
    def saveProjectAs(self, path: str) -> bool:
        local = self._local_path(path)
        if not local:
            return False
        return self.save_project(local)

    def _default_txt_path(self, dump_target: str) -> Path | None:
        if not self._directory:
            return None
        directory = Path(self._directory)
        return directory / f"imgtrans_{directory.name}_{dump_target}.txt"

    def _export_txt_content(self, dump_target: str) -> str:
        if dump_target not in ("source", "translation"):
            raise ValueError(f"Unsupported export target: {dump_target}")
        pages_text: list[str] = []
        for page in self._pages:
            lines = ["### " + page.name]
            for index, blk in enumerate(page.blocks):
                if dump_target == "translation":
                    text = (
                        (blk.translation or "")
                        .strip()
                        .replace("\r\n", " ")
                        .replace("\n", " ")
                        .replace("\r", " ")
                    )
                else:
                    text = _source_text_from_lines(blk.source_lines).strip()
                lines.append(f"{index + 1}. {text}")
            pages_text.append("\n\n".join(lines))
        return "\n\n\n".join(pages_text)

    def export_txt(self, dump_target: str, path: str = "") -> bool:
        target = str(dump_target)
        if target not in ("source", "translation"):
            self._set_status(f"Unsupported export target: {target}")
            return False
        if not self._pages:
            self._set_status("No project to export")
            return False
        local = self._local_path(path) if path else ""
        out_path = Path(local) if local else self._default_txt_path(target)
        if out_path is None:
            self._set_status("No export target")
            return False
        try:
            content = self._export_txt_content(target)
            _atomic_write_text(out_path, content)
        except Exception as exc:
            self._error = str(exc)
            self._set_status(f"Failed to export TXT: {exc}")
            return False
        self._set_status(f"Exported: {out_path}")
        return True

    @Slot(str, str, result=bool)
    def exportTxt(self, dump_target: str, path: str) -> bool:
        return self.export_txt(dump_target, path)

    @Slot(result=bool)
    def exportSourceTxt(self) -> bool:
        return self.export_txt("source")

    @Slot(str, result=bool)
    def exportSourceTxtTo(self, path: str) -> bool:
        return self.export_txt("source", path)

    @Slot(result=bool)
    def exportTranslationTxt(self) -> bool:
        return self.export_txt("translation")

    @Slot(str, result=bool)
    def exportTranslationTxtTo(self, path: str) -> bool:
        return self.export_txt("translation", path)

    @Slot(str, result=str)
    def defaultExportPath(self, dump_target: str) -> str:
        target = str(dump_target)
        if target not in ("source", "translation"):
            return ""
        path = self._default_txt_path(target)
        return str(path) if path is not None else ""

    def import_translation_txt(self, path: str) -> bool:
        local = self._local_path(path)
        if not local or not os.path.isfile(local):
            self._last_import_message = f"TXT file not found: {local}"
            self._set_status(self._last_import_message)
            return False
        if not self._pages:
            self._last_import_message = "No project to import into"
            self._set_status(self._last_import_message)
            return False
        try:
            page_list = _parse_txt_translation(local)
        except Exception as exc:
            self._last_import_message = f"Failed to parse TXT: {exc}"
            self._set_status(self._last_import_message)
            return False

        pages_by_name = {page.name: page for page in self._pages}
        missing_pages: list[str] = []
        unmatched_pages: list[str] = []
        unexpected_pages: list[str] = []
        matched_pages: list[str] = []
        changed_by_page: dict[str, list[BlockRecord]] = {}
        for page_dict in page_list:
            page_name = str(page_dict.get("page_name", ""))
            page = pages_by_name.get(page_name)
            if page is None:
                unexpected_pages.append(page_name)
                continue
            matched_pages.append(page_name)
            src_blk_list = list(page_dict.get("blk_list", []))
            n_blk = len(page.blocks)
            n_src = len(src_blk_list)
            if n_src != n_blk:
                unmatched_pages.append(page_name)
            changed: list[BlockRecord] = []
            for index in range(min(n_blk, n_src)):
                blk = page.blocks[index]
                new_text = str(src_blk_list[index])
                if blk.rich_text != "" or blk.translation != new_text:
                    blk.rich_text = ""
                    blk.translation = new_text
                    blk.dirty = True
                    changed.append(blk)
            if changed:
                changed_by_page[page_name] = changed
        matched_set = set(matched_pages)
        for page in self._pages:
            if page.name not in matched_set:
                missing_pages.append(page.name)

        all_matched = not missing_pages and not unmatched_pages and not unexpected_pages
        if all_matched:
            message = "Translation imported and matched successfully."
        else:
            message = (
                'Imported txt file not fully matched with current project, '
                'please make sure source txt file structured like results from '
                '"export TXT"'
            )
            if missing_pages:
                message += "\nMissing pages:\n" + "\n".join(missing_pages)
            if unexpected_pages:
                message += "\nUnexpected pages:\n" + "\n".join(unexpected_pages)
            if unmatched_pages:
                message += "\nUnmatched pages:\n" + "\n".join(unmatched_pages)
            message = message.strip()
        self._last_import_message = message

        # Whole-page translation rewrite invalidates the unified history, like
        # the legacy importer's page barrier.
        if matched_pages:
            self._undo_stack.clear()
            self._redo_stack.clear()
            self.undoStateChanged.emit()
        if changed_by_page:
            for page_name, blocks in changed_by_page.items():
                page = pages_by_name.get(page_name)
                if page is not None and page is self._pages[self._page_index]:
                    for blk in blocks:
                        self._blocks_model.notify_block(blk)
            self._invalidate_text_texture()
            self._mark_unsaved()
            self._refresh_page_dirty()
            self.blocksChanged.emit()
            self.repaintRequested.emit()
            self.textPanelChanged.emit()
            self._refresh_search_after_edit()
        if matched_pages and self._directory:
            self.save_project()
        self._set_status(message)
        self.statusChanged.emit()
        return bool(matched_pages)

    @Slot(str, result=bool)
    def importTranslationTxt(self, path: str) -> bool:
        return self.import_translation_txt(path)

    def open_image_files(self, paths: list[str]) -> bool:
        if self._inpaint_busy_block():
            return False
        self._clear_inpaint_confirm()
        valid = [
            Path(self._local_path(str(item)))
            for item in (paths or [])
            if str(item or "").strip()
        ]
        valid = [p for p in valid if p.is_file() and p.suffix.lower() in _IMG_EXTS]
        if not valid:
            self._set_status("No image files selected")
            return False
        base = valid[0].stem
        temp_root = str(getattr(pcfg, "temp_project_dir", "") or "").strip()
        if temp_root:
            root = Path(temp_root)
        else:
            root = Path(tempfile.gettempdir()) / "ballontranslator_qml_images"
        try:
            root.mkdir(parents=True, exist_ok=True)
            work_dir = Path(tempfile.mkdtemp(prefix=f"{base}_", dir=str(root)))
            for source in valid:
                shutil.copy2(source, work_dir / source.name)
        except Exception as exc:
            self._error = str(exc)
            self._set_status(f"Failed to prepare image project: {exc}")
            return False
        ok = self.load_project(str(work_dir))
        if ok:
            self._set_status(f"Opened image: {valid[0].name}")
        return ok

    @Slot(str, result=bool)
    def openImageFile(self, path: str) -> bool:
        return self.open_image_files([path])

    @Slot("QVariantList", result=bool)
    def openDroppedUrls(self, urls) -> bool:
        paths: list[str] = []
        for item in list(urls or []):
            if isinstance(item, QUrl):
                path = item.toLocalFile()
            else:
                text = str(item or "").strip()
                if text.startswith("file:"):
                    path = QUrl(text).toLocalFile()
                else:
                    path = text
            if not path:
                continue
            local = Path(self._local_path(path))
            if local.is_dir():
                return self.load_project(str(local))
            if local.is_file() and local.suffix.lower() in _IMG_EXTS:
                paths.append(str(local))
        if not paths:
            return False
        return self.open_image_files(paths)

    @Slot("QVariantList", result=bool)
    def openImages(self, paths) -> bool:
        if isinstance(paths, str):
            return self.open_image_files([paths])
        return self.open_image_files(list(paths or []))

    @Property(int, notify=projectOpenChanged)
    def textRevision(self) -> int:
        return self._text_revision

    def block_render_metrics(
        self, page_index: int, row: int
    ) -> tuple[bool, float, float]:
        """Return ``(overflows, needed_width, needed_height)`` for a block.

        Uses the renderer's own layout measurement (same flow layout, contour
        and typography as the painted texture), cached until text state edits
        invalidate the text textures.
        """
        if not (0 <= page_index < len(self._pages)):
            return False, 0.0, 0.0
        blocks = self._pages[page_index].blocks
        if not (0 <= row < len(blocks)):
            return False, 0.0, 0.0
        blk = blocks[row]
        x1, y1, x2, y2 = [float(v) for v in blk.xyxy[:4]]
        base_w = max(1.0, x2 - x1)
        base_h = max(1.0, y2 - y1)
        key = (
            self._project_serial,
            page_index,
            row,
            id(blk),
            blk.translation,
            blk.rich_text,
            tuple(round(v, 2) for v in blk.xyxy[:4]),
            round(float(blk.font_size), 2),
            bool(blk.vertical),
            round(float(blk.line_spacing), 3),
            round(float(blk.letter_spacing), 3),
            str(blk.font_family or ""),
            blk.font_weight,
            bool(blk.italic),
        )
        cached = self._block_metric_cache.get(key)
        if cached is not None:
            return cached
        text = blk.translation or re.sub(r"<[^>]+>", "", blk.rich_text or "")
        if not text.strip():
            result = (False, base_w, base_h)
            self._block_metric_cache[key] = result
            return result
        try:
            result = measure_block_render_metrics(blk, base_w, base_h)
        except Exception:
            result = (False, base_w, base_h)
        if len(self._block_metric_cache) > 4096:
            self._block_metric_cache.clear()
        self._block_metric_cache[key] = result
        return result

    def block_text_padding(self, page_index: int, row: int) -> float:
        if not (0 <= page_index < len(self._pages)):
            return 0.0
        blocks = self._pages[page_index].blocks
        if not (0 <= row < len(blocks)):
            return 0.0
        try:
            padding = float(block_effect_padding(blocks[row]))
        except Exception:
            return 0.0
        if padding <= 0.0:
            return 0.0
        return float(math.ceil(padding))

    @Slot()
    def onClipTextOverflowChanged(self) -> None:
        """Re-render text textures after the Overflow Clip setting toggles."""
        with self._cache_lock:
            self._block_text_cache.clear()
        self._block_metric_cache.clear()
        self._text_revision += 1
        self._blocks_model.notify_all()
        self.blocksChanged.emit()

    def block_text_image(self, page_index: int, row: int) -> QImage | None:
        with self._cache_lock:
            if not (0 <= page_index < len(self._pages)):
                return None
            blocks = self._pages[page_index].blocks
            if not (0 <= row < len(blocks)):
                return None
            key = (self._project_serial, page_index, row)
            cached = self._block_text_cache.get(key)
            if cached is not None:
                self._block_text_cache.move_to_end(key)
                return cached
            blk = blocks[row]
            width = max(1, int(round(blk.xyxy[2] - blk.xyxy[0])))
            height = max(1, int(round(blk.xyxy[3] - blk.xyxy[1])))
            editing_block = (
                self._inline_editing and self._primary_block() is blk
            )
            if (not bool(getattr(pcfg, "clip_text_overflow", True))
                    or editing_block):
                overflow, render_w, render_h = self.block_render_metrics(
                    page_index, row
                )
                if overflow:
                    # Legacy grows horizontal blocks only in height and
                    # vertical blocks only in width; changing the other axis
                    # would re-wrap the text during layout.
                    if bool(getattr(blk, "vertical", False)):
                        width = max(width, int(math.ceil(render_w)))
                    else:
                        height = max(height, int(math.ceil(render_h)))
            pad = int(round(self.block_text_padding(page_index, row)))
            render_scale = float(self._canvas_render_scale)
            pixel_w = max(1, int(math.ceil((width + 2 * pad) * render_scale)))
            pixel_h = max(1, int(math.ceil((height + 2 * pad) * render_scale)))
            image = QImage(
                pixel_w,
                pixel_h,
                QImage.Format.Format_ARGB32_Premultiplied,
            )
            image.fill(Qt.GlobalColor.transparent)
            preview = None
            if (
                self._text_edit_preview is not None
                and self._text_edit_preview[0] == blk.bid
            ):
                preview = self._text_edit_preview[1]
            paint_block_text_image(
                image,
                blk,
                asset_dir=self.projectPath or None,
                padding=float(pad),
                render_scale=render_scale,
                preview_text=preview,
            )
            self._block_text_cache[key] = image
            self._block_text_cache.move_to_end(key)
            while len(self._block_text_cache) > 256:
                self._block_text_cache.popitem(last=False)
            return image

    def _select_page(self, index: int, force: bool = False) -> None:
        if not self._pages:
            return
        if self._inpaint_busy and not force:
            self._set_inpaint_blocked_status()
            return
        self._clear_inpaint_confirm()
        self.commitTextEdit()
        self._cancel_resize_preview()
        self._cancel_accumulated_inpaint()
        self._reset_bubble_edit()
        self._reset_grid_drag()
        self._reset_transform_modals()
        self.clearMagicWandPreview()
        self._clear_staged_rect()
        index = max(0, min(len(self._pages) - 1, int(index)))
        if not force and index == self._page_index:
            return
        page = self._pages[index]
        self._page_index = index
        self._page_serial += 1
        self._last_mask_paint = None
        self._selected.clear()
        self._selection_anchor_id = None
        self._selected_transform_index = -1
        if self._hovered_block_id != -1:
            self._hovered_block_id = -1
            self.hoveredBlockChanged.emit()
        for pages in self._pages:
            for blk in pages.blocks:
                blk.selected = False
        self._page_width = page.width
        self._page_height = page.height
        self._mask_revision += 1
        self._ensure_page_mask(page)
        if self._path_reorder_order or self._path_reorder_points or self._path_reorder_message:
            self._path_reorder_order = []
            self._path_reorder_points = []
            self._path_reorder_message = ""
            self.pathReorderChanged.emit()
        self._blocks_model.set_blocks(page.blocks)
        self._pages_model.set_current_index(index)
        self._request_page_images(index)

        self.currentPageIndexChanged.emit()
        self.currentPageNameChanged.emit()
        self.pageSizeChanged.emit()
        self.pageSerialChanged.emit()
        self.drawingLayerChanged.emit()
        self.titleTextChanged.emit()
        self.blocksChanged.emit()
        self.selectionChanged.emit()
        self.selectedBlockCountChanged.emit()
        self.textPanelChanged.emit()
        self.maskChanged.emit()
        if self._align_mode:
            if self._align_ghosts:
                self._align_ghosts = []
                self.alignGhostsChanged.emit()
            self.alignPageRefreshed.emit()
        if self._search_query and self._search_scope == "page":
            self._search_results = self._compute_search(self._search_query)
            self._search_current = -1
            self.searchCurrentChanged.emit()
            self._search_revision += 1
            self.searchChanged.emit()
        self.repaintRequested.emit()
        self.bubbleEditChanged.emit()

    @Slot(int)
    def selectPage(self, index: int) -> None:
        self._select_page(index)

    # ── image loading / caching ───────────────────────────────

    def _request_page_images(self, index: int) -> None:
        if not (0 <= index < len(self._pages)):
            return
        page = self._pages[index]
        self._request_token += 1
        token = self._request_token
        self._pending_images = set()
        same_path = os.path.normcase(os.path.abspath(page.base_path)) == os.path.normcase(
            os.path.abspath(page.original_path)
        )
        jobs: list[tuple[str, str, list[tuple[str, int]]]] = []
        if same_path:
            jobs.append(("both", page.original_path, [("base", index), ("orig", index)]))
        else:
            jobs.append(("base", page.base_path, [("base", index)]))
            jobs.append(("orig", page.original_path, [("orig", index)]))
        for kind, path, keys in jobs:
            self._pending_images.update(keys)
            threading.Thread(
                target=self._load_image_worker,
                args=(index, kind, path, token),
                daemon=True,
            ).start()
        if not jobs:
            self._bump_images()

    def _load_image_worker(self, index: int, kind: str, path: str, token: int) -> None:
        image = QImage()
        try:
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            image = reader.read()
        except Exception:
            image = QImage()
        try:
            self._load_signals.loaded.emit(index, kind, image, token)
        except RuntimeError:
            pass  # controller already destroyed during shutdown

    @Slot(int, str, QImage, int)
    def _on_image_loaded(self, index: int, kind: str, image: QImage, token: int) -> None:
        if token != self._request_token:
            return
        if kind == "both":
            self._cache_image(("base", index), image)
            self._cache_image(("orig", index), image)
            self._pending_images.discard(("base", index))
            self._pending_images.discard(("orig", index))
        else:
            self._cache_image((kind, index), image)
            self._pending_images.discard((kind, index))
        if not image.isNull() and 0 <= index < len(self._pages):
            page = self._pages[index]
            if page.width <= 0 or page.height <= 0:
                page.width = image.width()
                page.height = image.height()
                if index == self._page_index:
                    self._page_width = page.width
                    self._page_height = page.height
                    self.pageSizeChanged.emit()
        if 0 <= index < len(self._pages) and index == self._page_index:
            page = self._pages[index]
            if page.mask_image is None and page.width > 0 and page.height > 0:
                self._ensure_page_mask(page)
                self._mask_revision += 1
                self.maskChanged.emit()
        if not self._pending_images:
            self._bump_images()

    def _bump_images(self) -> None:
        self._image_revision += 1
        self.imagesChanged.emit()

    def _cache_image(self, key: tuple[str, int], image: QImage) -> None:
        with self._cache_lock:
            self._image_cache[key] = image
            self._image_cache.move_to_end(key)
            current_keys = {("base", self._page_index), ("orig", self._page_index)}
            while len(self._image_cache) > _IMAGE_CACHE_LIMIT:
                oldest_key = next(iter(self._image_cache))
                if oldest_key in current_keys and len(self._image_cache) > 2:
                    self._image_cache.move_to_end(oldest_key)
                    oldest_key = next(iter(self._image_cache))
                self._image_cache.pop(oldest_key, None)

    def cached_page_image(self, kind: str, index: int) -> QImage | None:
        key = (kind, int(index))
        with self._cache_lock:
            image = self._image_cache.get(key)
            if image is not None:
                self._image_cache.move_to_end(key)
                return image
        return None

    def remember_page_image(self, kind: str, image: QImage) -> None:
        if image is None or image.isNull():
            return
        with self._cache_lock:
            self._last_page_images[kind] = image

    def last_page_image(self, kind: str) -> QImage | None:
        with self._cache_lock:
            return self._last_page_images.get(kind)

    def thumbnail_for_row(self, row: int, edge: int = _THUMB_PX) -> QImage | None:
        if not (0 <= row < len(self._pages)):
            return None
        key = (row, edge)
        with self._cache_lock:
            cached = self._thumb_cache.get(key)
            if cached is not None:
                self._thumb_cache.move_to_end(key)
                return cached
        reader = QImageReader(self._pages[row].original_path)
        reader.setAutoTransform(True)
        reader.setScaledSize(QSize(edge, edge))
        image = reader.read()
        if image.isNull():
            return QImage()
        if image.width() > edge or image.height() > edge:
            image = image.scaled(edge, edge, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        with self._cache_lock:
            self._thumb_cache[key] = image
            self._thumb_cache.move_to_end(key)
            while len(self._thumb_cache) > 256:
                self._thumb_cache.popitem(last=False)
        return image

    # ── read-only properties ──────────────────────────────────

    @Property(bool, notify=projectOpenChanged)
    def projectOpen(self) -> bool:
        return bool(self._pages)

    @Property(str, notify=projectPathChanged)
    def projectPath(self) -> str:
        return self._directory or ""

    @Property(str, notify=projectNameChanged)
    def projectName(self) -> str:
        return self._project_name

    @Property(str, notify=titleTextChanged)
    def titleText(self) -> str:
        if not self._pages or not self._project_name:
            return "BallonsTranslator-lite"
        title = f"{self._project_name} - {self.currentPageName}"
        if self._save_state:
            title += f" - {self._save_state}"
        return title

    @Property(int, notify=currentPageIndexChanged)
    def currentPageIndex(self) -> int:
        return self._page_index

    @Property(int, notify=pageCountChanged)
    def pageCount(self) -> int:
        return len(self._pages)

    @Property(str, notify=currentPageNameChanged)
    def currentPageName(self) -> str:
        if 0 <= self._page_index < len(self._pages):
            return self._pages[self._page_index].name
        return ""

    @Property(int, notify=pageSizeChanged)
    def pageWidth(self) -> int:
        return self._page_width

    @Property(int, notify=pageSizeChanged)
    def pageHeight(self) -> int:
        return self._page_height

    @Property(str, notify=imagesChanged)
    def baseImageUrl(self) -> str:
        if not self._pages or self._page_index < 0:
            return ""
        return f"image://project/base/{self._page_index}/{self._image_revision}"

    @Property(str, notify=imagesChanged)
    def originalImageUrl(self) -> str:
        if not self._pages or self._page_index < 0:
            return ""
        return f"image://project/orig/{self._page_index}/{self._image_revision}"

    @Property(int, notify=pageSerialChanged)
    def pageSerial(self) -> int:
        return self._page_serial

    @Property(int, notify=originalCompareChanged)
    def originalCompare(self) -> int:
        return self._original_compare

    @Slot(int)
    def setOriginalCompare(self, value: int) -> None:
        value = max(0, min(100, int(value)))
        if value == self._original_compare:
            return
        self._original_compare = value
        pcfg.original_transparency = value / 100.0
        if self._persist:
            try:
                schedule_config_save()
            except Exception:
                pass
        self.originalCompareChanged.emit()

    @Property(bool, notify=textPanelVisibilityChanged)
    def showSourceText(self) -> bool:
        return bool(getattr(pcfg, "show_source_text", True))

    @Slot(bool)
    def setShowSourceText(self, visible: bool) -> None:
        visible = bool(visible)
        if visible == bool(getattr(pcfg, "show_source_text", True)):
            return
        pcfg.show_source_text = visible
        if self._persist:
            try:
                save_config_now()
            except Exception:
                pass
        self.textPanelVisibilityChanged.emit()

    @Property(bool, notify=textPanelVisibilityChanged)
    def showTranslationText(self) -> bool:
        return bool(getattr(pcfg, "show_trans_text", True))

    @Slot(bool)
    def setShowTranslationText(self, visible: bool) -> None:
        visible = bool(visible)
        if visible == bool(getattr(pcfg, "show_trans_text", True)):
            return
        pcfg.show_trans_text = visible
        if self._persist:
            try:
                save_config_now()
            except Exception:
                pass
        self.textPanelVisibilityChanged.emit()

    @Slot()
    def toggleOriginalOpacity(self) -> None:
        """Legacy shortcutToggleOriginalOpacity: snap between preset and 100%."""
        try:
            preset = int(getattr(pcfg, "original_transparency_preset", 50))
        except Exception:
            preset = 50
        preset = max(0, min(100, preset))
        target = preset if self._original_compare > preset else 100
        self.setOriginalCompare(target)

    def _delete_mask_restore(
        self, page: PageData, deleted_blocks: list[BlockRecord]
    ):
        import numpy as np

        from utils.imgproc_utils import get_block_mask

        if not self._directory:
            return None
        mask_img = self._ensure_page_mask(page)
        if mask_img is None:
            return None
        mask_arr = self._qimage_gray_array(mask_img)
        if mask_arr is None:
            return None
        original = self._read_image_auto(page.original_path)
        base = self._read_image_auto(page.base_path or page.original_path)
        if original.isNull() or base.isNull():
            return None
        orig_arr = self._qimage_rgba_array(original)
        base_arr = self._qimage_rgba_array(base)
        if (
            orig_arr is None
            or base_arr is None
            or orig_arr.shape[:2] != base_arr.shape[:2]
        ):
            return None
        edited = base_arr.copy()
        mask_after = mask_arr.copy()
        changed = False
        for blk in deleted_blocks:
            x1, y1, x2, y2 = blk.xyxy
            xywh = [
                int(round(float(x1))),
                int(round(float(y1))),
                max(1, int(round(float(x2) - float(x1)))),
                max(1, int(round(float(y2) - float(y1)))),
            ]
            msk, xyxy = get_block_mask(
                xywh, mask_arr, int(round(float(getattr(blk, "angle", 0.0) or 0.0)))
            )
            if msk is None or xyxy is None:
                continue
            bx1, by1, bx2, by2 = (int(v) for v in xyxy)
            take = np.asarray(msk) > 0
            if not bool(np.any(take)):
                continue
            edited[by1:by2, bx1:bx2][take] = orig_arr[by1:by2, bx1:bx2][take]
            mask_after[by1:by2, bx1:bx2][take] = 0
            changed = True
        if not changed:
            return None
        after_image = self._array_to_rgba_qimage(edited)
        after_bytes = self._qimage_to_png_bytes(after_image)
        if not after_bytes:
            return None
        target_rel = f"inpainted/{Path(page.name).stem}.png"
        target = Path(self._directory) / target_rel
        before_bytes = target.read_bytes() if target.is_file() else None
        before_base = str(page.base_path or page.original_path)
        after_base = str(target)
        mask_after_img = self._array_to_gray_qimage(mask_after)
        if mask_after_img is None or mask_after_img.isNull():
            return None
        entry = (
            page.name,
            before_bytes,
            after_bytes,
            before_base,
            after_base,
            target_rel,
        )
        return entry, mask_img.copy(), mask_after_img

    @Slot(int)
    def deleteSelectedBlocks(self, mode: int = 1) -> None:
        """Delete selected blocks; mode=1 also restores original pixels and mask."""
        if not self._selected:
            return
        page = next((p for p in self._pages if p.name == self._current_page_name()), None)
        if page is None:
            return
        before_blocks = copy.deepcopy(page.blocks)
        before_raw = copy.deepcopy(page.raw_blocks)
        selected = set(self._selected)
        deleted_blocks = [blk for blk in page.blocks if blk.bid in selected]
        after_blocks: list[BlockRecord] = []
        after_raw: list[dict] = []
        for index, blk in enumerate(page.blocks):
            if blk.bid in selected:
                continue
            after_blocks.append(copy.deepcopy(blk))
            raw = (
                page.raw_blocks[index]
                if index < len(page.raw_blocks) and isinstance(page.raw_blocks[index], dict)
                else {}
            )
            after_raw.append(copy.deepcopy(raw))
        if len(after_blocks) == len(before_blocks):
            return
        image_entry = None
        mask_before = None
        mask_after = None
        if int(mode) == 1:
            restore = self._delete_mask_restore(page, deleted_blocks)
            if restore is not None:
                image_entry, mask_before, mask_after = restore
        command = _BlocksCommand(
            "delete",
            [
                (
                    page.name,
                    before_blocks,
                    before_raw,
                    after_blocks,
                    after_raw,
                )
            ],
            image_entry=image_entry,
            mask_page_name=page.name if image_entry is not None else "",
            mask_before=mask_before,
            mask_after=mask_after,
        )
        self._push_undo_command(command)
        self._apply_blocks_command(command, use_before=False)
        self._set_status(
            QCoreApplication.translate("UndoCommand", "Delete")
            + f": {len(before_blocks) - len(after_blocks)}"
        )

    @Property(int, notify=textLayerOpacityChanged)
    def textLayerOpacity(self) -> int:
        return self._text_layer_opacity

    @Slot(int)
    def setTextLayerOpacity(self, value: int) -> None:
        value = max(0, min(100, int(value)))
        if value == self._text_layer_opacity:
            return
        self._text_layer_opacity = value
        self.textLayerOpacityChanged.emit()

    # ── modes ─────────────────────────────────────────────────

    @Property(bool, notify=modeChanged)
    def paintMode(self) -> bool:
        return self._paint_mode

    @Slot(bool)
    def setPaintMode(self, enabled: bool) -> None:
        if self._inpaint_busy_block():
            return
        enabled = bool(enabled)
        self._reset_bubble_edit()
        if enabled:
            self._paint_mode = True
            self._text_edit_mode = False
            self._redetect_mode = False
        else:
            self._paint_mode = False
            if self._inpaint_history_visible:
                self._inpaint_history_visible = False
                self.inpaintHistoryChanged.emit()
        pcfg.imgtrans_paintmode = bool(self._paint_mode)
        pcfg.imgtrans_textedit = bool(self._text_edit_mode)
        if self._persist:
            try:
                save_config_now()
            except Exception:
                pass
        self.modeChanged.emit()
        self.repaintRequested.emit()

    @Property(bool, notify=modeChanged)
    def textEditMode(self) -> bool:
        return self._text_edit_mode

    @Slot(bool)
    def setTextEditMode(self, enabled: bool) -> None:
        if self._inpaint_busy_block():
            return
        enabled = bool(enabled)
        self._reset_bubble_edit()
        if enabled:
            self._text_edit_mode = True
            self._paint_mode = False
            if self._inpaint_history_visible:
                self._inpaint_history_visible = False
                self.inpaintHistoryChanged.emit()
        else:
            self._text_edit_mode = False
            self._redetect_mode = False
            if self._inpaint_history_visible:
                self._inpaint_history_visible = False
                self.inpaintHistoryChanged.emit()
        pcfg.imgtrans_paintmode = bool(self._paint_mode)
        pcfg.imgtrans_textedit = bool(self._text_edit_mode)
        if self._persist:
            try:
                save_config_now()
            except Exception:
                pass
        self.modeChanged.emit()
        self.repaintRequested.emit()

    @Property(bool, notify=modeChanged)
    def textBlockMode(self) -> bool:
        return self._text_block_mode

    @Slot(bool)
    def setTextBlockMode(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._text_block_mode:
            return
        self._text_block_mode = enabled
        pcfg.imgtrans_textblock = enabled
        if self._persist:
            try:
                save_config_now()
            except Exception:
                pass
        self.modeChanged.emit()
        self.repaintRequested.emit()

    @Property(bool, notify=modeChanged)
    def redetectMode(self) -> bool:
        return self._redetect_mode

    @Slot(bool)
    def setRedetectMode(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self._reset_bubble_edit()
        if enabled and not self._text_edit_mode:
            return
        if enabled == self._redetect_mode:
            return
        self._redetect_mode = enabled
        self.modeChanged.emit()

    @Property(bool, notify=redetectStateChanged)
    def redetectRunning(self) -> bool:
        return self._redetect_running

    @Property(bool, notify=inpaintHistoryChanged)
    def inpaintHistoryVisible(self) -> bool:
        return self._inpaint_history_visible

    @Slot(bool)
    def setInpaintHistoryVisible(self, visible: bool) -> None:
        visible = bool(visible)
        if visible == self._inpaint_history_visible:
            return
        self._inpaint_history_visible = visible
        self.inpaintHistoryChanged.emit()

    @Slot()
    def toggleInpaintHistory(self) -> None:
        self.setInpaintHistoryVisible(not self._inpaint_history_visible)

    def _set_redetect_running(self, running: bool) -> None:
        running = bool(running)
        if running == self._redetect_running:
            return
        self._redetect_running = running
        self.redetectStateChanged.emit()

    @Slot(bool)
    def _on_redetect_running_changed(self, running: bool) -> None:
        self._set_redetect_running(bool(running))

    def _build_redetect_job(self, page: PageData, rect: list[int]) -> dict:
        raw_blocks: list[dict] = []
        raw_list = page.raw_blocks if isinstance(page.raw_blocks, list) else []
        for index, blk in enumerate(page.blocks):
            raw = (
                copy.deepcopy(raw_list[index])
                if index < len(raw_list) and isinstance(raw_list[index], dict)
                else {}
            )
            self._sync_block_payload(raw, blk, page.name)
            raw_blocks.append(raw)
        detector_name = str(
            getattr(pcfg, "region_redetect_detector", "ppocrv6_onnx")
            or "ppocrv6_onnx"
        )
        detector_params = {}
        try:
            detector_params = _json_safe(
                pcfg.module.get_params("textdetector") or {}
            )
        except Exception:
            detector_params = {}
        return {
            "project_dir": str(self._directory or ""),
            "page_key": page.name,
            "image_path": str(page.original_path),
            "rect": [int(v) for v in rect],
            "blocks": raw_blocks,
            "detector_name": detector_name,
            "device": str(getattr(pcfg, "region_redetect_device", "cpu") or "cpu"),
            "detector_params": detector_params,
            "ocr_module": str(self._ocr_name or ""),
        }

    @Slot(float, float, float, float, result=bool)
    def requestRegionRedetect(self, x1: float, y1: float, x2: float, y2: float) -> bool:
        """Run region re-detect for a canvas drag rectangle (page pixels)."""
        left, right = sorted((float(x1), float(x2)))
        top, bottom = sorted((float(y1), float(y2)))
        rect = [
            int(round(left)),
            int(round(top)),
            int(round(right)),
            int(round(bottom)),
        ]
        if (
            not self._pages
            or not (0 <= self._page_index < len(self._pages))
            or not self._directory
        ):
            self._set_status(
                QCoreApplication.translate(
                    "RegionRedetectTool", "Region re-detect needs the page image to run"
                )
            )
            return False
        if self._redetect_running:
            self._set_status(
                QCoreApplication.translate(
                    "RegionRedetectTool", "Region re-detect is already running"
                )
            )
            return False
        side = min(rect[2] - rect[0], rect[3] - rect[1])
        if side < region_redetect_logic.RedetectConfig().min_side:
            self._set_status(
                QCoreApplication.translate("RegionRedetectTool", "The box is too small")
            )
            return False
        page = self._pages[self._page_index]
        if not page.original_path or not Path(page.original_path).is_file():
            self._set_status(
                QCoreApplication.translate(
                    "RegionRedetectTool", "Region re-detect needs the page image to run"
                )
            )
            return False
        job = self._build_redetect_job(page, rect)
        self._redetect_job_serial = self._project_serial
        self._set_redetect_running(True)
        self._set_status(
            QCoreApplication.translate("RegionRedetectTool", "Region re-detect: detecting …")
        )
        bridge = self._redetect_bridge
        if bridge is None or not bridge.run(job):
            self._set_redetect_running(False)
            error = getattr(bridge, "last_error", "") if bridge is not None else "bridge-missing"
            message = QCoreApplication.translate(
                "RegionRedetectTool", "Region re-detect failed, see the log for details"
            )
            self._error = str(error or "")
            self._set_status(f"{message}: {error}" if error else message)
            return False
        return True

    @Slot(object)
    def _on_redetect_finished(self, payload) -> None:
        self._set_redetect_running(False)
        data = payload if isinstance(payload, dict) else {}
        if not data.get("ok"):
            message = QCoreApplication.translate(
                "RegionRedetectTool", "Region re-detect failed, see the log for details"
            )
            error = str(data.get("error") or "")
            if error:
                self._error = error
                message = f"{message}: {error}"
            self._set_status(message)
            return
        result = data.get("result") if isinstance(data.get("result"), dict) else {}
        page_key = str(result.get("page_key") or "")
        if (
            self._redetect_job_serial != self._project_serial
            or not (0 <= self._page_index < len(self._pages))
            or self._current_page_name() != page_key
        ):
            self._set_status(
                QCoreApplication.translate(
                    "RegionRedetectTool", "Page changed — region re-detect cancelled"
                )
            )
            return
        skip = result.get("skip")
        if skip:
            self._set_status(self._redetect_skip_message(str(skip)))
            return
        new_payloads = result.get("new_blocks")
        if not isinstance(new_payloads, list) or not new_payloads:
            self._set_status(
                QCoreApplication.translate(
                    "RegionRedetectTool", "No text detected in the region"
                )
            )
            return
        page = self._pages[self._page_index]
        before_blocks = copy.deepcopy(page.blocks)
        before_raw = copy.deepcopy(page.raw_blocks)
        next_bid = max((blk.bid for blk in page.blocks), default=-1) + 1
        new_records: list[BlockRecord] = []
        new_raws: list[dict] = []
        for raw in new_payloads:
            if not isinstance(raw, dict):
                continue
            raw_copy = copy.deepcopy(raw)
            rec = _parse_block(raw_copy, next_bid)
            rec.dirty = True
            next_bid += 1
            new_records.append(rec)
            new_raws.append(raw_copy)
        if not new_records:
            self._set_status(
                QCoreApplication.translate(
                    "RegionRedetectTool", "No text detected in the region"
                )
            )
            return
        replaced = result.get("replaced_indices")
        replaced = replaced if isinstance(replaced, list) else []
        report = region_redetect_logic.build_page(
            page.blocks, new_records, replaced
        )
        after_blocks = report["blocks"]
        raw_by_bid: dict[int, dict] = {}
        for index, blk in enumerate(page.blocks):
            raw = (
                copy.deepcopy(before_raw[index])
                if index < len(before_raw) and isinstance(before_raw[index], dict)
                else {}
            )
            raw_by_bid[blk.bid] = raw
        for rec, raw in zip(new_records, new_raws):
            raw_by_bid[rec.bid] = copy.deepcopy(raw)
        after_raw = [
            copy.deepcopy(raw_by_bid.get(blk.bid, {})) for blk in after_blocks
        ]
        command = _BlocksCommand(
            "redetect",
            [
                (
                    page.name,
                    before_blocks,
                    before_raw,
                    after_blocks,
                    after_raw,
                )
            ],
        )
        self._push_undo_command(command)
        self._apply_blocks_command(command, use_before=False)
        mask_written = self._apply_redetect_mask(
            page,
            result.get("crop_rect") or [],
            str(result.get("mask_png_b64") or ""),
        )
        self._redetect_last_mask_written = mask_written
        ocr_error = str(result.get("ocr_error") or "")
        if ocr_error:
            self._error = ocr_error
            message = QCoreApplication.translate(
                "RegionRedetectTool",
                "Region re-detect OCR failed; blocks were added without source text",
            )
        else:
            message = QCoreApplication.translate(
                "RegionRedetectTool", "Region re-detect: added %1, replaced %2"
            ).replace("%1", str(len(new_records))).replace(
                "%2", str(len(report.get("replaced") or []))
            )
        self._set_status(message)

    @staticmethod
    def _redetect_skip_message(skip: str) -> str:
        if skip == region_redetect_logic.SKIP_TOO_SMALL:
            return QCoreApplication.translate("RegionRedetectTool", "The box is too small")
        if skip == region_redetect_logic.SKIP_NO_IMAGE:
            return QCoreApplication.translate(
                "RegionRedetectTool", "Region re-detect needs the page image to run"
            )
        if skip == region_redetect_logic.SKIP_NO_DETECTION:
            return QCoreApplication.translate(
                "RegionRedetectTool", "No text detected in the region"
            )
        return QCoreApplication.translate(
            "RegionRedetectTool", "Region re-detect found nothing to do"
        )

    def _apply_redetect_mask(self, page: PageData, crop_rect, mask_png_b64: str) -> bool:
        """OR the detected crop mask into the page mask (outside undo scope)."""
        if not mask_png_b64:
            return False
        try:
            import base64

            import numpy as np

            raw = base64.b64decode(mask_png_b64.encode("ascii"))
            mask_image = QImage()
            if not mask_image.loadFromData(raw):
                return False
            mask_image = mask_image.convertToFormat(QImage.Format.Format_Grayscale8)
            mask_array = self._qimage_gray_array(mask_image)
            existing = self._ensure_page_mask(page)
            if existing is None:
                return False
            existing_array = self._qimage_gray_array(existing).copy()
            try:
                x1, y1, x2, y2 = (int(round(float(v))) for v in list(crop_rect)[:4])
            except (TypeError, ValueError):
                return False
            height = min(
                mask_array.shape[0],
                existing_array.shape[0] - y1,
                y2 - y1,
            )
            width = min(
                mask_array.shape[1],
                existing_array.shape[1] - x1,
                x2 - x1,
            )
            if height <= 0 or width <= 0:
                return False
            region = existing_array[y1 : y1 + height, x1 : x1 + width]
            np.bitwise_or(region, mask_array[:height, :width], out=region)
            page.mask_image = self._array_to_gray_qimage(existing_array)
            self._mask_revision += 1
            if self._directory:
                self._persist_page_mask(page)
            self._mark_unsaved()
            self.maskChanged.emit()
            self.repaintRequested.emit()
            return True
        except Exception as exc:
            self._error = str(exc)
            return False

    @Property(bool, notify=modeChanged)
    def rightPanelVisible(self) -> bool:
        return self._paint_mode or self._text_edit_mode

    @Property(int, notify=modeChanged)
    def rightPanelIndex(self) -> int:
        return 0 if self._paint_mode else 1

    @Property(bool, notify=modeChanged)
    def showBlocks(self) -> bool:
        return self._text_edit_mode

    @Property(bool, notify=overflowModeChanged)
    def overflowMode(self) -> bool:
        return self._overflow_mode

    @Slot(bool)
    def setOverflowMode(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._overflow_mode:
            return
        self._overflow_mode = enabled
        pcfg.overflow_mode = enabled
        if self._persist:
            try:
                save_config_now()
            except Exception:
                pass
        self.overflowModeChanged.emit()

    @Property(bool, notify=softKeyboardChanged)
    def softKeyboardEnabled(self) -> bool:
        return self._soft_keyboard_enabled

    @Slot(bool)
    def setSoftKeyboardEnabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._soft_keyboard_enabled:
            return
        self._soft_keyboard_enabled = enabled
        pcfg.symbol_keyboard_enabled = enabled
        if self._persist:
            try:
                save_config_now()
            except Exception:
                pass
        self.softKeyboardChanged.emit()

    @Property(bool, notify=softKeyboardChanged)
    def softKeyboardSourceOnly(self) -> bool:
        return bool(getattr(pcfg, "symbol_keyboard_source_only", True))

    @Property(str, notify=softKeyboardChanged)
    def quickSymbolCustomChars(self) -> str:
        return str(getattr(pcfg, "quick_insert_characters", "") or "")

    @Slot(str)
    def setQuickSymbolCustomChars(self, text: str) -> None:
        value = str(text or "")
        if value == str(getattr(pcfg, "quick_insert_characters", "") or ""):
            return
        pcfg.quick_insert_characters = value
        if self._persist:
            try:
                save_config_now()
            except Exception:
                pass
        self.softKeyboardChanged.emit()

    @Property(bool, notify=configPanelOpenChanged)
    def configPanelOpen(self) -> bool:
        return self._config_panel_open

    @Slot(bool)
    def setConfigPanelOpen(self, opened: bool) -> None:
        opened = bool(opened)
        if opened == self._config_panel_open:
            return
        self._config_panel_open = opened
        self.configPanelOpenChanged.emit()
        self.triggerAction("config_panel")

    @Slot()
    def toggleConfigPanel(self) -> None:
        self.setConfigPanelOpen(not self._config_panel_open)

    # ── left panels ───────────────────────────────────────────

    @Property(bool, notify=leftPanelChanged)
    def pageListVisible(self) -> bool:
        return self._page_list_visible

    @Property(bool, notify=leftPanelChanged)
    def searchPanelVisible(self) -> bool:
        return self._search_panel_visible

    @Slot()
    def togglePageList(self) -> None:
        show = not self._page_list_visible
        self._page_list_visible = show
        if show:
            self._search_panel_visible = False
        self.leftPanelChanged.emit()

    @Slot()
    def toggleSearchPanel(self) -> None:
        if self._search_panel_visible:
            self._search_panel_visible = False
            self.leftPanelChanged.emit()
            return
        self._open_search_panel("global")

    @Slot(bool)
    def setPageListVisible(self, visible: bool) -> None:
        visible = bool(visible)
        if visible == self._page_list_visible and not (visible and self._search_panel_visible):
            return
        self._page_list_visible = visible
        if visible:
            self._search_panel_visible = False
        self.leftPanelChanged.emit()

    @Slot(bool)
    def setSearchPanelVisible(self, visible: bool) -> None:
        visible = bool(visible)
        if visible == self._search_panel_visible and not (visible and self._page_list_visible):
            return
        self._search_panel_visible = visible
        if visible:
            self._page_list_visible = False
        self.leftPanelChanged.emit()

    # ── module selectors / status ─────────────────────────────

    @Property(str, notify=modulesChanged)
    def detectorName(self) -> str:
        return self._detector_name

    @Property(str, notify=modulesChanged)
    def ocrName(self) -> str:
        return self._ocr_name

    def _repair_model_value(self) -> str:
        override = getattr(self, "_repair_override", "")
        if override:
            return override
        return getattr(self, "_inpaint_name", "lama_large_512px")

    def _load_auto_inpaint_models(self) -> set[str]:
        raw = getattr(getattr(pcfg, "drawpanel", None), "auto_inpaint_models", [])
        if not isinstance(raw, (list, tuple, set)):
            return set()
        return {
            str(name)
            for name in raw
            if str(name) in _LOW_COST_REPAIR_MODELS
        }

    def _set_inpaint_blocked_status(self) -> None:
        self._set_status(
            QCoreApplication.translate(
                "DrawingPanel",
                "A repair is still in progress. Please cancel it first.",
            )
        )

    def _inpaint_busy_block(self) -> bool:
        if getattr(self, "_inpaint_busy", False):
            self._set_inpaint_blocked_status()
            return True
        return False

    @Property(str, notify=modulesChanged)
    def inpaintName(self) -> str:
        return self._repair_model_value()

    @Property(str, notify=modulesChanged)
    def repairModel(self) -> str:
        return self._repair_model_value()

    @Slot(result="QVariantList")
    def repairModelOptions(self) -> list[str]:
        options = list(self.moduleOptions("inpainter"))
        if "LLMInpaint" not in options:
            options.append("LLMInpaint")
        return options

    @Slot(str)
    def setRepairModel(self, value: str) -> None:
        if self._inpaint_busy_block():
            return
        name = str(value or "")
        if name:
            self.setModuleChoice("inpainter", name)

    @Property(bool, notify=drawingStateChanged)
    def repairAutoAvailable(self) -> bool:
        return self._repair_model_value() in _LOW_COST_REPAIR_MODELS

    @Property(bool, notify=drawingStateChanged)
    def repairAutoEnabled(self) -> bool:
        model = self._repair_model_value()
        return (
            model in _LOW_COST_REPAIR_MODELS
            and model in getattr(self, "_auto_inpaint_models", set())
        )

    @Slot(bool)
    def setRepairAutoEnabled(self, enabled: bool) -> None:
        if self._inpaint_busy_block():
            return
        model = self._repair_model_value()
        if model not in _LOW_COST_REPAIR_MODELS:
            return
        value = bool(enabled)
        models = set(getattr(self, "_auto_inpaint_models", set()))
        if value:
            if model in models:
                return
            models.add(model)
        else:
            if model not in models:
                return
            models.discard(model)
        self._auto_inpaint_models = models
        try:
            pcfg.drawpanel.auto_inpaint_models = sorted(models)
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    def _should_auto_inpaint(self) -> bool:
        return bool(
            getattr(self, "_auto_inpaint_enabled", True)
            and self.repairAutoEnabled
        )

    @Property(bool, notify=drawingStateChanged)
    def repairHasSelection(self) -> bool:
        return self._repair_selection_available()

    def _repair_selection_available(self) -> bool:
        if not (0 <= self._page_index < len(self._pages)):
            return False
        staged = self._staged_rect
        if (
            isinstance(staged, dict)
            and staged.get("page_name") == self._current_page_name()
            and staged.get("mask") is not None
        ):
            return True
        page = self._pages[self._page_index]
        mask = self._ensure_page_mask(page)
        if mask is None:
            return False
        arr = self._qimage_gray_array(mask)
        if arr is None:
            return False
        try:
            import numpy as np

            return bool(np.any(arr > 127))
        except Exception:
            return False

    @Property(str, notify=drawingStateChanged)
    def repairSelectionMode(self) -> str:
        if self._drawing_tool == "rect":
            return "rect"
        if self._drawing_tool in ("inpaint", "ai"):
            return (
                "wand" if self._brush_shape == "magicwand" and self._drawing_tool == "inpaint"
                else "brush"
            )
        return ""

    @Slot(str)
    def setRepairSelection(self, mode: str) -> None:
        if self._inpaint_busy_block():
            return
        self._clear_inpaint_confirm()
        value = str(mode or "")
        if value == "rect":
            self.setDrawingTool("rect")
            return
        if value == "wand":
            self.setDrawingTool("inpaint")
            self.setBrushShape("magicwand")
            return
        if value == "brush":
            self.setDrawingTool("inpaint")
            if self._brush_shape == "magicwand":
                self.setBrushShape("circle")
            return

    @Property(str, notify=modulesChanged)
    def translatorName(self) -> str:
        return self._translator_name

    def _registry_module_options(self, kind: str) -> list[str]:
        try:
            from .settings_common import module_registry

            registry = module_registry(kind)
            if registry is None:
                return []
            names = [str(key) for key in registry.module_dict.keys()]
            if str(kind) == "inpainter":
                try:
                    from .run_pipeline_controller import HIDDEN_INPAINTERS
                except Exception:
                    HIDDEN_INPAINTERS = frozenset({"LLMInpaint"})
                names = [name for name in names if name not in HIDDEN_INPAINTERS]
            return names
        except Exception:
            return []

    def _module_option_data(self, kind: str):
        from .settings_common import (
            module_dependency_notes,
            module_option_groups,
            module_registry,
            module_separator_index,
        )

        kind = str(kind)
        options = self._registry_module_options(kind)
        current = self._module_value(kind)
        if not options and current:
            options = [current]
        if current and current not in options:
            options = list(options) + [current]
        notes = module_dependency_notes(module_registry(kind))
        skip, normal, dep = module_option_groups(options, notes)
        ordered = skip + normal + dep
        return ordered, notes, module_separator_index(ordered, notes)

    @Slot(str, result="QVariantList")
    def moduleOptions(self, kind: str) -> list[str]:
        ordered, _notes, _separator = self._module_option_data(kind)
        return ordered

    @Slot(str, result="QVariantList")
    def moduleOptionTooltips(self, kind: str) -> list[str]:
        ordered, notes, _separator = self._module_option_data(kind)
        return [str(notes.get(name) or "") for name in ordered]

    @Slot(str, result="QVariantList")
    def moduleOptionSeparatorIndexes(self, kind: str) -> list[int]:
        _ordered, _notes, separator = self._module_option_data(kind)
        return [separator] if separator >= 0 else []

    @Slot(str, result="QVariantList")
    def moduleOptionRows(self, kind: str) -> list[dict]:
        ordered, notes, separator = self._module_option_data(kind)
        current = self._module_value(str(kind))
        return [
            {
                "name": name,
                "tooltip": str(notes.get(name) or ""),
                "separatorBefore": index == separator,
                "checked": name == current,
            }
            for index, name in enumerate(ordered)
        ]

    @Slot(result="QVariantMap")
    def translatorLanguageMenu(self) -> dict:
        try:
            from .run_pipeline_controller import (
                DEFAULT_SOURCE_LANGUAGES,
                DEFAULT_TARGET_LANGUAGES,
            )
        except Exception:
            return {}
        source_options = list(DEFAULT_SOURCE_LANGUAGES)
        target_options = list(DEFAULT_TARGET_LANGUAGES)
        source = str(getattr(pcfg.module, "translate_source", "") or "")
        target = str(getattr(pcfg.module, "translate_target", "") or "")
        if source and source not in source_options:
            source_options.insert(0, source)
        if target and target not in target_options:
            target_options.insert(0, target)
        return {
            "source": source,
            "target": target,
            "sourceOptions": source_options,
            "targetOptions": target_options,
        }

    @Slot(str, str)
    def setTranslateLanguage(self, which: str, value: str) -> None:
        value = str(value or "")
        if not value:
            return
        attr = "translate_source" if str(which) == "source" else "translate_target"
        if str(getattr(pcfg.module, attr, "")) == value:
            return
        setattr(pcfg.module, attr, value)
        if self._persist:
            try:
                save_config_now()
            except Exception as exc:
                self._error = str(exc)
        self.modulesChanged.emit()
        self._set_status(f"{attr}: {value}")

    def _translator_active_profile_name(self) -> str:
        translator = self._translator_name
        params = getattr(pcfg.module, "translator_params", {})
        item = params.get(translator) if isinstance(params, dict) else None
        profile = item.get("active_profile") if isinstance(item, dict) else ""
        if isinstance(profile, dict):
            profile = profile.get("value", "")
        return str(profile or "")

    @Slot(result="QVariantMap")
    def translatorModelMenu(self) -> dict:
        profile_name = self._translator_active_profile_name()
        if not profile_name:
            return {}
        try:
            from .settings_llm_data import find_profile
        except Exception:
            return {}
        profile = find_profile(profile_name)
        if not isinstance(profile, dict):
            return {}
        options = [
            str(option)
            for option in (profile.get("model_options") or [])
            if str(option)
        ]
        if not options:
            return {}
        return {
            "options": options,
            "current": str(profile.get("model") or ""),
        }

    @Slot(str)
    def setTranslatorModel(self, model: str) -> None:
        model = str(model or "")
        profile_name = self._translator_active_profile_name()
        if not model or not profile_name:
            return
        try:
            from .settings_llm_data import (
                load_profiles,
                remember_model_option,
                save_all_profiles,
            )

            profiles = load_profiles()
            target = next(
                (p for p in profiles if p.get("name") == profile_name), None
            )
            if target is None or str(target.get("model") or "") == model:
                return
            target["model"] = model
            remember_model_option(target, "model", model)
            save_all_profiles(profiles, persist=self._persist)
        except Exception as exc:
            self._error = str(exc)
            return
        self.modulesChanged.emit()
        self._set_status(f"translator model: {model}")

    @Slot(str)
    def openModuleSettings(self, kind: str) -> None:
        tabs = {
            "textdetector": 0,
            "ocr": 1,
            "inpainter": 2,
            "translator": 3,
        }
        settings = self._settings_controller
        if settings is not None and hasattr(settings, "setSettingsTarget"):
            settings.setSettingsTarget("pipeline", tabs.get(str(kind), 0))
        self.setConfigPanelOpen(True)

    def _module_value(self, kind: str) -> str:
        if kind == "textdetector":
            return self._detector_name
        if kind == "ocr":
            return self._ocr_name
        if kind == "inpainter":
            return self._repair_model_value()
        if kind == "translator":
            return self._translator_name
        return ""

    @Slot(str, str)
    def setModuleChoice(self, kind: str, value: str) -> None:
        value = str(value)
        if kind == "inpainter":
            if self._inpaint_busy_block():
                return
            changed = False
            if value == "LLMInpaint":
                if self._repair_override != "LLMInpaint":
                    self._repair_override = "LLMInpaint"
                    changed = True
            else:
                if self._repair_override:
                    self._repair_override = ""
                    changed = True
                if self._inpaint_name != value:
                    self._inpaint_name = value
                    changed = True
            if changed:
                self._clear_inpaint_confirm()
                try:
                    pcfg.module.inpainter = self._inpaint_name
                    pcfg.drawpanel.repair_model = self._repair_override
                    if self._persist:
                        save_config_now()
                except Exception as exc:
                    self._error = str(exc)
                self.modulesChanged.emit()
                self.drawingStateChanged.emit()
                self._set_status(f"inpainter: {self._repair_model_value()}")
            return
        changed = False
        if kind == "textdetector" and self._detector_name != value:
            self._detector_name = value
            changed = True
        elif kind == "ocr" and self._ocr_name != value:
            self._ocr_name = value
            changed = True
        elif kind == "translator" and self._translator_name != value:
            self._translator_name = value
            changed = True
        if changed:
            if kind in ("textdetector", "ocr", "inpainter", "translator"):
                try:
                    setattr(pcfg.module, kind, value)
                    if self._persist:
                        save_config_now()
                except Exception as exc:
                    self._error = str(exc)
            self.modulesChanged.emit()
            self._set_status(f"{kind}: {value}")

    @Property(str, notify=statusChanged)
    def statusMessage(self) -> str:
        return self._status_message

    @Slot(str)
    def setStatus(self, message: str) -> None:
        self._set_status(message)

    @Property(str, notify=statusChanged)
    def lastAction(self) -> str:
        return self._last_action

    def _set_status(self, message: str) -> None:
        self._status_message = message
        self.statusChanged.emit()

    @Slot(result=bool)
    def flushPendingConfigSave(self) -> bool:
        """Persist coalesced slider/field config edits immediately."""
        return flush_config_save()

    @Slot(str)
    def triggerAction(self, action_id: str) -> None:
        self._last_action = str(action_id)
        if self._inpaint_busy_block():
            self.statusChanged.emit()
            return
        if self._inpaint_confirm is not None and self._last_action not in (
            "inpaint_history",
        ):
            self._clear_inpaint_confirm()
        if self._last_action == "undo":
            self.undo()
        elif self._last_action == "redo":
            self.redo()
        elif self._last_action == "save_project":
            self.saveProject()
        elif self._last_action == "export_src_txt":
            self.exportSourceTxt()
        elif self._last_action == "export_trans_txt":
            self.exportTranslationTxt()
        elif self._last_action == "page_search":
            self._open_search_panel("page")
        elif self._last_action == "global_search":
            self._open_search_panel("global")
        elif self._last_action == "edit_in_photoshop":
            self.edit_in_photoshop()
        elif self._last_action == "refresh_from_photoshop":
            self.refresh_from_photoshop()
        elif self._last_action == "inpaint_history":
            self.toggleInpaintHistory()
        self.statusChanged.emit()
        self.actionRequested.emit(self._last_action)

    @Property(int, notify=selectionChanged)
    def selectedBlockCount(self) -> int:
        return len(self._selected)

    @Property(int, notify=selectionChanged)
    def singleSelectedBlockId(self) -> int:
        if len(self._selected) == 1:
            return next(iter(self._selected))
        return -1

    @Property(int, notify=selectionChanged)
    def selectedBlockId(self) -> int:
        blk = self._primary_block()
        return blk.bid if blk is not None else -1

    @Property(str, notify=displayLangChanged)
    def displayLang(self) -> str:
        return self._display_lang

    @Slot(str)
    def setDisplayLang(self, lang: str) -> None:
        lang = str(lang)
        changed = False
        if lang != self._display_lang:
            self._display_lang = lang
            self.displayLangChanged.emit()
            changed = True
        if lang != str(getattr(pcfg, "display_lang", "English")):
            pcfg.display_lang = lang
            if self._persist:
                try:
                    save_config_now()
                except Exception as exc:
                    self._error = str(exc)
            changed = True
        if changed:
            message = (
                QCoreApplication.translate(
                    "MainWindow", "Restart to apply changes? \n"
                )
                .replace("\n", "")
                .replace("\\n", "")
                .strip()
            )
            self._set_status(message)

    @Slot(result="QVariantList")
    def recentProjects(self) -> list[str]:
        return list(self._recent)

    @Property(int, notify=recentChanged)
    def recentProjectCount(self) -> int:
        return len(self._recent)

    @Slot()
    def clearRecentProjects(self) -> None:
        if not self._recent and not list(getattr(pcfg, "recent_proj_list", []) or []):
            return
        self._recent.clear()
        try:
            pcfg.recent_proj_list = []
            if self._persist:
                save_config_now()
        except Exception:
            pass
        self.recentChanged.emit()

    @Slot(int)
    def revealPageFile(self, index: int) -> None:
        row = int(index)
        if not (0 <= row < len(self._pages)):
            return
        page = self._pages[row]
        path = str(page.original_path or "")
        if not path and self._directory:
            path = os.path.join(self._directory, page.name)
        if not path or not os.path.exists(path):
            return
        try:
            if sys.platform == "win32":
                quoted = '"' + str(Path(path)) + '"'
                subprocess.Popen("explorer.exe /select," + quoted, shell=True)
            elif sys.platform == "darwin":
                subprocess.run(["open", "-R", str(path)])
            else:
                subprocess.run(["xdg-open", str(Path(path).parent)])
        except Exception as exc:
            self._error = str(exc)

    # ── selected block text / format panel ────────────────────

    def _selected_blocks(self) -> list[BlockRecord]:
        if not self._selected:
            return []
        return [blk for blk in self.current_blocks() if blk.bid in self._selected]

    def _primary_block(self) -> BlockRecord | None:
        blocks = self._selected_blocks()
        return blocks[0] if blocks else None

    def _global_format_target(self) -> FontFormat | None:
        fmt = getattr(pcfg, "global_fontformat", None)
        return fmt if isinstance(fmt, FontFormat) else None

    def _active_format_target(self) -> FontFormat | None:
        blk = self._primary_block()
        if blk is not None:
            return blk.font_format
        return self._global_format_target()

    def _active_format_targets(self) -> list[FontFormat]:
        blocks = self._selected_blocks()
        if blocks:
            return [blk.font_format for blk in blocks]
        fmt = self._global_format_target()
        return [fmt] if fmt is not None else []

    def _persist_text_styles(self) -> None:
        if not self._persist:
            return
        try:
            save_text_styles()
        except Exception:
            pass

    def _sync_active_style_from_global(self, fmt: FontFormat | None) -> None:
        if fmt is None:
            return
        if not (0 <= self._active_style_index < len(text_styles)):
            return
        preset = text_styles[self._active_style_index]
        try:
            updated = preset.merge(fmt, compare=True)
            if updated:
                self._persist_text_styles()
                self.stylePresetsChanged.emit()
        except Exception:
            pass

    def _apply_format(self, mutator) -> bool:
        """Apply a format mutation to selected blocks, or the global default.

        Legacy FontFormatPanel enters global mode when nothing is selected and
        edits pcfg.global_fontformat (the new-block default).
        """
        blocks = self._selected_blocks()
        if blocks:
            return self._apply_selected(mutator)
        fmt = self._global_format_target()
        if fmt is None:
            return False
        proxy = BlockRecord(-1, [0.0, 0.0, 0.0, 0.0], font_format=fmt)
        try:
            changed = bool(mutator(proxy))
        except Exception:
            return False
        if changed:
            self._sync_active_style_from_global(fmt)
            if self._persist:
                try:
                    schedule_config_save()
                except Exception:
                    pass
            self.textPanelChanged.emit()
        return changed

    @Property(str, notify=textPanelChanged)
    def formatPanelTitle(self) -> str:
        blocks = self._selected_blocks()
        if blocks:
            order = next(
                (
                    index + 1
                    for index, blk in enumerate(self.current_blocks())
                    if blk.bid == blocks[0].bid
                ),
                blocks[0].bid + 1,
            )
            return f"TextBlock #{order}"
        base = QCoreApplication.translate("FontFormatPanel", "New Block Default Format")
        if 0 <= self._active_style_index < len(text_styles):
            preset = text_styles[self._active_style_index]
            name = str(getattr(preset, "_style_name", "") or "").strip()
            if name:
                return f"{base} - {name}"
        return base

    @Property(str, notify=textPanelChanged)
    def effectsCountLabel(self) -> str:
        counts = [
            len(fmt.text_effects.effects) if fmt is not None else 0
            for fmt in self._active_format_targets()
        ] or [0]
        low, high = min(counts), max(counts)
        return str(low) if low == high else f"{low}–{high}"

    @Property(str, notify=textPanelChanged)
    def transformsCountLabel(self) -> str:
        counts = []
        for fmt in self._active_format_targets():
            if fmt is None:
                counts.append(0)
                continue
            try:
                stack_count = len(fmt.text_transform)
            except Exception:
                stack_count = 0
            slant = 1 if abs(float(getattr(fmt, "glyph_slant_angle", 0.0) or 0.0)) > 1e-6 else 0
            counts.append(stack_count + slant)
        counts = counts or [0]
        low, high = min(counts), max(counts)
        return str(low) if low == high else f"{low}–{high}"

    @Property("QVariantList", notify=stylePresetsChanged)
    def stylePresets(self) -> list[dict]:
        default_word = QCoreApplication.translate("TextStylePresetPanel", "Style")
        result: list[dict] = []
        for index, fmt in enumerate(text_styles):
            name = str(getattr(fmt, "_style_name", "") or "").strip()
            if not name:
                number = str(index + 1)
                name = (
                    f"{default_word} {number}"
                    if len(number) < 2
                    else f"{default_word}{number}"
                )
            stroke = primary_stroke(fmt.text_effects)
            stroke_color = ""
            stroke_width = 0.0
            if stroke is not None and not stroke.is_neutral():
                stroke_color = _rgb_hex(effect_paint_fallback_color(stroke.paint))
                stroke_width = float(stroke.width)
            result.append(
                {
                    "index": index,
                    "name": name,
                    "color": _rgb_hex(fmt.frgb),
                    "active": index == self._active_style_index,
                    "fontFamily": str(fmt.font_family or ""),
                    "strokeColor": stroke_color,
                    "strokeWidth": stroke_width,
                }
            )
        return result

    @Property(int, notify=stylePresetsChanged)
    def activeStyleIndex(self) -> int:
        return int(self._active_style_index)

    @Slot(result=int)
    def addStylePreset(self) -> int:
        target = self._active_format_target()
        preset = target.deepcopy() if target is not None else FontFormat()
        default_word = QCoreApplication.translate("TextStylePresetPanel", "Style")
        number = str(len(text_styles) + 1)
        preset._style_name = (
            f"{default_word} {number}" if len(number) < 2 else f"{default_word}{number}"
        )
        text_styles.append(preset)
        self._persist_text_styles()
        self.stylePresetsChanged.emit()
        return len(text_styles) - 1

    @Slot(int, str)
    def renameStylePreset(self, index: int, name: str) -> None:
        idx = int(index)
        if not (0 <= idx < len(text_styles)):
            return
        text_styles[idx]._style_name = str(name or "").strip()
        self._persist_text_styles()
        self.stylePresetsChanged.emit()
        self.textPanelChanged.emit()

    @Slot(int, int)
    def moveStylePreset(self, fromIndex: int, toIndex: int) -> None:
        src = int(fromIndex)
        dst = int(toIndex)
        count = len(text_styles)
        if src == dst or not (0 <= src < count) or not (0 <= dst < count):
            return
        preset = text_styles.pop(src)
        text_styles.insert(dst, preset)
        active = self._active_style_index
        if active == src:
            active = dst
        elif src < active <= dst:
            active -= 1
        elif dst <= active < src:
            active += 1
        self._active_style_index = active
        self._persist_text_styles()
        self.stylePresetsChanged.emit()

    @Slot(int)
    def deleteStylePreset(self, index: int) -> None:
        idx = int(index)
        if not (0 <= idx < len(text_styles)):
            return
        text_styles.pop(idx)
        if self._active_style_index == idx:
            self._active_style_index = -1
        elif self._active_style_index > idx:
            self._active_style_index -= 1
        self._persist_text_styles()
        self.stylePresetsChanged.emit()

    @Slot()
    def clearStylePresets(self) -> None:
        text_styles.clear()
        self._active_style_index = -1
        self._persist_text_styles()
        self.stylePresetsChanged.emit()

    @Slot(int)
    def activateStylePreset(self, index: int) -> None:
        idx = int(index)
        if not (0 <= idx < len(text_styles)):
            return
        if self._active_style_index == idx:
            self._active_style_index = -1
            self.stylePresetsChanged.emit()
            self.textPanelChanged.emit()
            return
        self._active_style_index = idx
        self._apply_style_preset(idx)
        self.stylePresetsChanged.emit()
        self.textPanelChanged.emit()

    def _apply_style_preset(self, index: int) -> bool:
        if not (0 <= index < len(text_styles)):
            return False
        preset = text_styles[index]
        blocks = self._selected_blocks()
        if blocks:
            return self._apply_selected(
                lambda blk: bool(blk.font_format.merge(preset, compare=True))
            )
        fmt = self._global_format_target()
        if fmt is None:
            return False
        try:
            changed = bool(fmt.merge(preset, compare=True))
        except Exception:
            return False
        if changed:
            self._sync_active_style_from_global(fmt)
            if self._persist:
                try:
                    save_config_now()
                except Exception:
                    pass
            self.textPanelChanged.emit()
        return changed

    @Slot(int)
    def applyStylePreset(self, index: int) -> None:
        self._apply_style_preset(int(index))

    @Slot(int)
    def updateStylePreset(self, index: int) -> None:
        idx = int(index)
        if not (0 <= idx < len(text_styles)):
            return
        target = self._active_format_target()
        if target is None:
            return
        updated = text_styles[idx].merge(target, compare=True)
        if not updated:
            return
        self._persist_text_styles()
        self.stylePresetsChanged.emit()

    @Slot()
    def resetGlobalFormat(self) -> None:
        fmt = self._global_format_target()
        if fmt is None:
            return
        fmt.merge(FontFormat(), compare=False)
        self._sync_active_style_from_global(fmt)
        if self._persist:
            try:
                save_config_now()
            except Exception:
                pass
        self.textPanelChanged.emit()

    @Slot()
    def beginFormatSpacingDrag(self) -> None:
        self._format_drag_snapshots = None
        self._format_drag_global_before = None
        blocks = self._selected_blocks()
        if blocks:
            self._format_drag_snapshots = [
                (self._current_page_name(), blk.bid, _snapshot_block(blk), blk)
                for blk in blocks
            ]
            return
        fmt = self._global_format_target()
        if fmt is not None:
            self._format_drag_global_before = copy.deepcopy(fmt)

    @Slot(int, float)
    def previewSelectedSpacing(self, kind: int, value: float) -> None:
        attr = "line_spacing" if int(kind) == 0 else "letter_spacing"
        target_value = max(0.1, float(value))
        if self._format_drag_snapshots is None and self._format_drag_global_before is None:
            self.beginFormatSpacingDrag()
        if self._format_drag_snapshots:
            changed_blocks: list[BlockRecord] = []
            for _page, _bid, _before, blk in self._format_drag_snapshots:
                try:
                    if abs(float(getattr(blk.font_format, attr)) - target_value) < 1e-6:
                        continue
                    setattr(blk.font_format, attr, target_value)
                    changed_blocks.append(blk)
                except Exception:
                    continue
            if changed_blocks:
                self._after_blocks_edited(changed_blocks)
            return
        if self._format_drag_global_before is not None:
            fmt = self._global_format_target()
            if fmt is None:
                return
            try:
                if abs(float(getattr(fmt, attr)) - target_value) < 1e-6:
                    return
                setattr(fmt, attr, target_value)
            except Exception:
                return
            # Avoid rewriting text_styles on every drag step; commitSelectedSpacing
            # syncs the active preset once the gesture finishes.
            self.textPanelChanged.emit()

    @Slot()
    def commitSelectedSpacing(self) -> None:
        snapshots = self._format_drag_snapshots
        global_before = self._format_drag_global_before
        self._format_drag_snapshots = None
        self._format_drag_global_before = None
        if snapshots:
            entries = []
            for page_name, bid, before, blk in snapshots:
                after = _snapshot_block(blk)
                if before != after:
                    entries.append((page_name, bid, before, after))
            if entries:
                self._push_undo_command(_TextCommand("text", entries))
            return
        if global_before is not None:
            fmt = self._global_format_target()
            if fmt is None:
                return
            self._sync_active_style_from_global(fmt)
            if self._persist:
                try:
                    save_config_now()
                except Exception:
                    pass
            self.textPanelChanged.emit()

    @Property(bool, notify=undoStateChanged)
    def interactiveEditActive(self) -> bool:
        return self._interactive_snapshots is not None

    @Slot()
    def beginInteractiveEdit(self, label: str = "") -> None:
        if self._interactive_snapshots is not None:
            return
        self.commitTextEdit()
        blocks = self._selected_blocks()
        page_name = self._current_page_name()
        self._interactive_snapshots = [
            (page_name, blk.bid, _snapshot_block(blk), blk) for blk in blocks
        ]
        self._interactive_label = str(label or "")
        self._interactive_suppress = True
        self.undoStateChanged.emit()

    @Slot()
    def commitInteractiveEdit(self) -> None:
        snapshots = self._interactive_snapshots
        label = self._interactive_label
        self._interactive_snapshots = None
        self._interactive_suppress = False
        self._interactive_label = ""
        self.undoStateChanged.emit()
        if not snapshots:
            return
        entries = []
        for page_name, bid, before, blk in snapshots:
            after = _snapshot_block(blk)
            if before != after:
                entries.append((page_name, bid, before, after))
        if entries:
            self._push_undo_command(_TextCommand("text", entries, label=label))

    @Slot()
    def cancelInteractiveEdit(self) -> None:
        snapshots = self._interactive_snapshots
        self._interactive_snapshots = None
        self._interactive_suppress = False
        self._interactive_label = ""
        changed: list[BlockRecord] = []
        if snapshots:
            for _page_name, _bid, before, blk in snapshots:
                if _snapshot_block(blk) == before:
                    continue
                _restore_block_snapshot(blk, before)
                changed.append(blk)
        if changed:
            self._after_blocks_edited(changed)
        self.undoStateChanged.emit()

    def _invalidate_text_texture(self) -> None:
        with self._cache_lock:
            self._block_text_cache.clear()
        self._block_metric_cache.clear()
        self._text_revision += 1

    def _refresh_page_dirty(self) -> None:
        dirty_rows = {
            row
            for row, page in enumerate(self._pages)
            if any(blk.dirty for blk in page.blocks)
        }
        self._pages_model.set_dirty(dirty_rows)

    def _refresh_search_after_edit(self) -> None:
        if self._search_query:
            self._search_results = self._compute_search(self._search_query)
            self._search_revision += 1
            self.searchChanged.emit()

    def _after_blocks_edited(self, blocks: list[BlockRecord]) -> None:
        for blk in blocks:
            blk.dirty = True
            self._blocks_model.notify_block(blk)
        self._invalidate_text_texture()
        self._mark_unsaved()
        self._refresh_page_dirty()
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        self.textPanelChanged.emit()
        self.bubbleEditChanged.emit()
        self._refresh_search_after_edit()

    def _apply_selected(self, mutator) -> bool:
        blocks = self._selected_blocks()
        if not blocks:
            return False
        page_name = self._current_page_name()
        changed_blocks: list[BlockRecord] = []
        entries: list[tuple[str, int, dict, dict]] = []
        for blk in blocks:
            before = _snapshot_block(blk)
            if mutator(blk):
                after = _snapshot_block(blk)
                if before != after:
                    changed_blocks.append(blk)
                    entries.append((page_name, blk.bid, before, after))
        if not changed_blocks:
            return False
        if entries:
            self._push_undo_command(_TextCommand("text", entries))
        self._after_blocks_edited(changed_blocks)
        return True

    @Slot(result=bool)
    def applyGlobalFontFormat(self) -> bool:
        """Upstream "Apply font formatting": assign the global default format."""
        if not self._selected:
            return False
        fmt = self._global_format_target()
        if fmt is None:
            return False

        def mutate(blk: BlockRecord) -> bool:
            blk.font_format = fmt.deepcopy()
            blk.rich_text = ""
            return True

        return self._apply_selected(mutate)

    @Slot(result=int)
    def applyAutoTateChuYoko(self) -> int:
        """Apply automatic tate-chu-yoko across the project's blocks.

        Mirrors legacy ``apply_auto_tate_chu_yoko``: vertical blocks without
        rich text get qualified runs wrapped; blocks with rich text (vertical
        or horizontal) have old TCY spans replaced while preserving every
        other span/attribute/ruby markup.
        """
        settings = getattr(pcfg, "auto_tate_chu_yoko", None)
        if settings is None or not bool(getattr(settings, "enabled", False)):
            return 0
        allowed = frozenset(settings.allowed_characters())
        max_length = max(1, int(getattr(settings, "max_length", 4)))
        no_chars: frozenset[str] = frozenset()

        changed_blocks: list[BlockRecord] = []
        entries: list[tuple[str, int, dict, dict]] = []
        for page in self._pages:
            for blk in page.blocks:
                if not blk.rich_text and not blk.translation:
                    continue
                if not blk.rich_text:
                    if (
                        not blk.vertical
                        or not allowed
                        or not any(char in allowed for char in blk.translation)
                    ):
                        continue
                    new_html, changed = auto_tcy_plain_text(
                        blk.translation, allowed, max_length
                    )
                    if not changed or new_html == blk.rich_text:
                        continue
                else:
                    block_allowed = allowed if blk.vertical else no_chars
                    new_html = auto_tcy_rich_text(
                        blk.rich_text, block_allowed, max_length
                    )
                    if new_html == blk.rich_text:
                        continue
                before = _snapshot_block(blk)
                blk.rich_text = new_html
                changed_blocks.append(blk)
                entries.append((page.name, blk.bid, before, _snapshot_block(blk)))
        if changed_blocks:
            if entries:
                self._push_undo_command(_TextCommand("text", entries))
            self._after_blocks_edited(changed_blocks)
        return len(changed_blocks)

    @Property(str, notify=textPanelChanged)
    def selectedSourceText(self) -> str:
        blk = self._primary_block()
        return _source_text_from_lines(blk.source_lines) if blk is not None else ""

    @staticmethod
    def _block_text_field(blk: BlockRecord, field: int) -> str:
        if field == 0:
            return _source_text_from_lines(blk.source_lines)
        return blk.translation

    @staticmethod
    def _block_field_from_snapshot(snap: dict, field: int) -> str:
        if field == 0:
            return _source_text_from_lines(snap.get("source_lines") or [])
        return str(snap.get("translation") or "")

    @Slot(int, int)
    def beginTextEdit(self, bid: int, field: int) -> None:
        """Start a coalesced text-edit session (field: 0 source, 1 translation)."""
        page_name = self._current_page_name()
        blk = self._find_block(int(bid))
        if blk is None:
            return
        field = 0 if int(field) == 0 else 1
        session = self._text_edit_session
        if (
            session is not None
            and session["page_name"] == page_name
            and session["bid"] == blk.bid
            and session["field"] == field
        ):
            return
        self.commitTextEdit()
        self._text_edit_session = {
            "page_name": page_name,
            "bid": blk.bid,
            "field": field,
            "before": _snapshot_block(blk),
        }
        self._text_edit_timer.start()

    @Slot(int, int, str, result=bool)
    def setTextEditValue(self, bid: int, field: int, text: str) -> bool:
        """Apply a live edit inside the active typing session (no undo push yet)."""
        value = str(text)
        page_name = self._current_page_name()
        blk = self._find_block(int(bid))
        if blk is None:
            return False
        field = 0 if int(field) == 0 else 1
        session = self._text_edit_session
        if (
            session is None
            or session["page_name"] != page_name
            or session["bid"] != blk.bid
            or session["field"] != field
        ):
            self.beginTextEdit(blk.bid, field)
            session = self._text_edit_session
            if session is None or session["bid"] != blk.bid:
                return False
        if field == 0:
            lines = [value] if value != "" else []
            if lines == blk.source_lines:
                return False
            blk.source_lines = lines
        else:
            if blk.translation == value:
                return False
            before_rich = blk.rich_text
            before_translation = blk.translation
            before_snapshot = session.get("before") or {}
            if blk.rich_text:
                old_plain = block_edit_plain_text(blk)
                blk.rich_text = rich_text_for_plain_edit(
                    blk.rich_text, value, old_plain
                )
            if value == str(before_snapshot.get("translation", "")):
                # Typing back to the pre-session plain text restores the
                # original markup instead of losing spans during the session.
                blk.rich_text = str(before_snapshot.get("rich_text", "") or "")
            blk.translation = value
            self._clear_text_edit_preview()
            if (
                blk.translation == before_translation
                and blk.rich_text == before_rich
            ):
                return False
        self._after_blocks_edited([blk])
        self._text_edit_timer.start()
        return True

    def _invalidate_block_texture(self, blk: BlockRecord) -> None:
        self._invalidate_text_texture()
        self._blocks_model.notify_block(blk)
        self.blocksChanged.emit()
        self.repaintRequested.emit()

    def _clear_text_edit_preview(self) -> None:
        preview = self._text_edit_preview
        if preview is None:
            return
        self._text_edit_preview = None
        blk = self._find_block(preview[0])
        if blk is not None:
            self._invalidate_block_texture(blk)

    @Slot(int, str)
    def setBlockEditPreview(self, bid: int, text: str) -> None:
        """Transient IME preedit rendering; never touches model or history."""
        blk = self._find_block(int(bid))
        if blk is None:
            return
        value = str(text)
        if value == "":
            self.clearBlockEditPreview(int(bid))
            return
        if self._text_edit_preview == (blk.bid, value):
            return
        self._text_edit_preview = (blk.bid, value)
        self._invalidate_block_texture(blk)

    @Slot(int)
    def clearBlockEditPreview(self, bid: int) -> None:
        preview = self._text_edit_preview
        if preview is None or preview[0] != int(bid):
            return
        self._text_edit_preview = None
        blk = self._find_block(int(bid))
        if blk is not None:
            self._invalidate_block_texture(blk)

    @Slot(int, result=str)
    def inlineEditPlainText(self, bid: int) -> str:
        blk = self._find_block(int(bid))
        if blk is None:
            return ""
        if blk.rich_text:
            return block_edit_plain_text(blk)
        return blk.translation

    @Slot(int, result=str)
    def inlineEditLayoutJson(self, bid: int) -> str:
        blk = self._find_block(int(bid))
        if blk is None:
            return "{}"
        rect = blk.rect()
        preview = None
        if self._text_edit_preview is not None and self._text_edit_preview[0] == blk.bid:
            preview = self._text_edit_preview[1]
        try:
            layout = block_edit_layout(
                blk, rect.width(), rect.height(), preview_text=preview
            )
        except Exception:
            return "{}"
        return json.dumps(layout, ensure_ascii=False)

    @Slot(float)
    def setCanvasRenderScale(self, scale: float) -> None:
        """Quantized texture supersampling tied to canvas zoom / DPR."""
        value = max(1.0, min(3.0, round(float(scale) * 2.0) / 2.0))
        if abs(value - self._canvas_render_scale) < 1e-6:
            return
        self._canvas_render_scale = value
        with self._cache_lock:
            self._block_text_cache.clear()
        self._block_metric_cache.clear()
        self._text_revision += 1
        self._blocks_model.notify_all()
        self.blocksChanged.emit()
        self.repaintRequested.emit()

    @Slot(int, int)
    def endTextEdit(self, bid: int, field: int) -> None:
        """Commit the active session only when it belongs to (bid, field)."""
        session = self._text_edit_session
        if session is None:
            return
        if session["bid"] != int(bid) or session["field"] != (0 if int(field) == 0 else 1):
            return
        self.commitTextEdit()
        self.clearBlockEditPreview(int(bid))

    @Slot()
    def commitTextEdit(self) -> None:
        """Close the active typing session and push one undo command."""
        session = self._text_edit_session
        if session is None:
            return
        self._text_edit_session = None
        self._text_edit_timer.stop()
        page = next((p for p in self._pages if p.name == session["page_name"]), None)
        if page is None:
            return
        blk = next((b for b in page.blocks if b.bid == session["bid"]), None)
        if blk is None:
            return
        after = _snapshot_block(blk)
        field = session["field"]
        if self._block_field_from_snapshot(session["before"], field) == self._block_text_field(blk, field):
            restored = str((session["before"] or {}).get("rich_text", "") or "")
            if field == 1 and blk.rich_text != restored:
                blk.rich_text = restored
                self._blocks_model.notify_block(blk)
                self._invalidate_text_texture()
                self.blocksChanged.emit()
                self.textPanelChanged.emit()
                self.repaintRequested.emit()
            return
        command = _TextCommand(
            "text", [(session["page_name"], session["bid"], session["before"], after)]
        )
        self._push_undo_command(command, _from_session=True)

    @Slot(str)
    def setSelectedSourceText(self, text: str) -> None:
        value = str(text)

        def mutate(blk: BlockRecord) -> bool:
            lines = [value] if value != "" else []
            if lines == blk.source_lines:
                return False
            blk.source_lines = lines
            return True

        self._apply_selected(mutate)

    @Property(str, notify=textPanelChanged)
    def selectedTranslationText(self) -> str:
        blk = self._primary_block()
        return blk.translation if blk is not None else ""

    @Slot(int, str, result=bool)
    def setBlockSourceText(self, bid: int, text: str) -> bool:
        blk = self._find_block(int(bid))
        if blk is None:
            return False
        value = str(text)
        lines = [value] if value != "" else []
        if lines == blk.source_lines:
            return False
        before = _snapshot_block(blk)
        blk.source_lines = lines
        self._push_undo_command(
            _TextCommand(
                "text",
                [(self._current_page_name(), blk.bid, before, _snapshot_block(blk))],
            )
        )
        self._after_blocks_edited([blk])
        return True

    @Slot(int, str, result=bool)
    def setBlockTranslationText(self, bid: int, text: str) -> bool:
        blk = self._find_block(int(bid))
        if blk is None:
            return False
        value = str(text)
        if blk.translation == value:
            return False
        before = _snapshot_block(blk)
        old_translation = blk.translation
        old_rich = blk.rich_text
        blk.translation = value
        if old_rich:
            updated = _apply_rich_text_edit(old_rich, old_translation, value)
            blk.rich_text = updated if updated is not None else ""
        self._push_undo_command(
            _TextCommand(
                "text",
                [(self._current_page_name(), blk.bid, before, _snapshot_block(blk))],
            )
        )
        self._after_blocks_edited([blk])
        return True

    @Slot(str)
    def setSelectedTranslationText(self, text: str) -> None:
        value = str(text)

        def mutate(blk: BlockRecord) -> bool:
            if blk.translation == value:
                return False
            old_translation = blk.translation
            old_rich = blk.rich_text
            blk.translation = value
            if old_rich:
                updated = _apply_rich_text_edit(old_rich, old_translation, value)
                blk.rich_text = updated if updated is not None else ""
            if blk.translation == old_translation and blk.rich_text == old_rich:
                return False
            return True

        self._apply_selected(mutate)

    @Slot("QVariantList", result=bool)
    def setSelectedTranslationTextList(self, texts) -> bool:
        blocks = self._selected_blocks()
        if not blocks:
            return False
        values = list(texts or [])
        page_name = self._current_page_name()
        changed_blocks: list[BlockRecord] = []
        entries: list[tuple[str, int, dict, dict]] = []
        for index, blk in enumerate(blocks):
            if index >= len(values):
                break
            raw = values[index]
            value = "" if raw is None else str(raw)
            if blk.translation == value and blk.rich_text == "":
                continue
            before = _snapshot_block(blk)
            blk.translation = value
            blk.rich_text = ""
            changed_blocks.append(blk)
            entries.append((page_name, blk.bid, before, _snapshot_block(blk)))
        if not changed_blocks:
            return False
        if entries:
            self._push_undo_command(_TextCommand("text", entries))
        self._after_blocks_edited(changed_blocks)
        return True

    @Property(str, notify=textPanelChanged)
    def selectedRichText(self) -> str:
        blk = self._primary_block()
        return blk.rich_text if blk is not None else ""

    @staticmethod
    def _rich_text_has_tcy(markup: str) -> bool:
        return (
            re.search(
                r"text-combine-upright\s*:\s*all",
                str(markup or ""),
                re.IGNORECASE,
            )
            is not None
        )

    @Property(bool, notify=textPanelChanged)
    def selectedTcyEnabled(self) -> bool:
        blk = self._primary_block()
        return bool(blk is not None and self._rich_text_has_tcy(blk.rich_text))

    @Slot(str)
    def setSelectedRichText(self, markup: str) -> None:
        value = str(markup)

        def mutate(blk: BlockRecord) -> bool:
            if blk.rich_text == value:
                return False
            blk.rich_text = value
            return True

        self._apply_selected(mutate)

    @Property(str, notify=textPanelChanged)
    def selectedFontFamily(self) -> str:
        fmt = self._active_format_target()
        return fmt.font_family if fmt is not None else "Microsoft YaHei UI"

    @Property(int, notify=fontFamilyOptionsChanged)
    def fontFamilyOptionsRevision(self) -> int:
        return self._font_family_options_revision

    def attach_font_controller(self, fonts) -> None:
        """Re-filter font options whenever exclusions/simplifications apply."""
        self._fonts_controller = fonts
        if fonts is not None and hasattr(fonts, "fontExclusionChanged"):
            fonts.fontExclusionChanged.connect(self.refreshFontFamilyOptions)

    @Slot()
    def refreshFontFamilyOptions(self) -> None:
        self._font_family_options = None
        self._font_family_options_revision += 1
        self.fontFamilyOptionsChanged.emit()

    def _base_font_families(self) -> list[str]:
        if self._font_family_options is not None:
            return self._font_family_options
        ensure_font_table()
        if shared.ALL_FONT_FAMILIES:
            options = list(shared.get_filtered_font_list(pcfg.excluded_fonts))
        else:
            excluded = set(pcfg.excluded_fonts or [])
            excluded.update(pcfg.simplified_font_map or {})
            options = [f for f in _DEFAULT_FONT_FAMILIES if f not in excluded]
            if not options:
                options = list(_DEFAULT_FONT_FAMILIES)
        self._font_family_options = options
        return options

    @Slot(result="QVariantList")
    def fontFamilyOptions(self) -> list[str]:
        families = list(self._base_font_families())
        current = self.selectedFontFamily
        if current and current not in families:
            families.insert(0, current)
        return families

    @Slot(str)
    def setSelectedFontFamily(self, family: str) -> None:
        value = str(family or "").strip()
        if not value:
            return
        self._apply_format(
            lambda blk: False if blk.font_family == value else (setattr(blk, "font_family", value) or True)
        )

    @Property(float, notify=textPanelChanged)
    def selectedFontSize(self) -> float:
        fmt = self._active_format_target()
        return float(fmt.font_size) if fmt is not None else 24.0

    @Slot(float)
    def setSelectedFontSize(self, size: float) -> None:
        value = max(1.0, float(size))

        def mutate(blk: BlockRecord) -> bool:
            if abs(blk.font_size - value) < 1e-6:
                return False
            blk.font_size = value
            return True

        self._apply_format(mutate)

    @Property(bool, notify=textPanelChanged)
    def selectedBold(self) -> bool:
        fmt = self._active_format_target()
        return bool(fmt is not None and int(fmt.font_weight or 0) >= 600)

    @Slot(bool)
    def setSelectedBold(self, enabled: bool) -> None:
        bold = bool(enabled)

        def mutate(blk: BlockRecord) -> bool:
            if bold:
                if blk.font_weight >= 600:
                    return False
                blk.font_weight = 700
                return True
            if blk.font_weight < 600:
                return False
            blk.font_weight = 400
            return True

        self._apply_format(mutate)

    def _font_style_weights(self, family: str) -> list[tuple[str, int]]:
        ensure_font_table()
        candidates = [family]
        candidates.extend(shared.FONT_FAMILY_ALIAS.get(family) or [])
        for candidate in candidates:
            styles = list(shared.FONT_STYLES.get(candidate) or [])
            if not styles and candidate == family:
                styles = list(QFontDatabase.styles(candidate))
            result = []
            for style in styles:
                weight = int(QFontDatabase.weight(candidate, style))
                if weight > 0:
                    result.append((style, weight))
            if result:
                return result
        return []

    @Property(int, notify=textPanelChanged)
    def selectedFontWeight(self) -> int:
        fmt = self._active_format_target()
        value = getattr(fmt, "font_weight", None) if fmt is not None else None
        if isinstance(value, int) and value > 0:
            return value
        face = str(getattr(fmt, "_style_name", "") or "") if fmt is not None else ""
        if face:
            for style, weight in self._font_style_weights(self.selectedFontFamily):
                if style == face:
                    return weight
        return 400

    @Slot(int)
    def setSelectedFontWeight(self, weight: int) -> None:
        value = max(1, min(1000, int(weight)))

        def mutate(blk: BlockRecord) -> bool:
            if int(blk.font_weight or 0) == value:
                return False
            blk.font_weight = value
            return True

        self._apply_format(mutate)

    @Slot(result="QVariantList")
    def fontWeightOptions(self) -> list[dict]:
        options: list[dict] = []
        seen: set[int] = set()
        for style, weight in self._font_style_weights(self.selectedFontFamily):
            if weight in seen:
                continue
            seen.add(weight)
            options.append({"weight": weight, "style": style})
        options.sort(key=lambda entry: entry["weight"])
        current = self.selectedFontWeight
        if current not in seen:
            options.append({"weight": current, "style": ""})
            options.sort(key=lambda entry: entry["weight"])
        return options

    @Property(bool, notify=textPanelChanged)
    def selectedItalic(self) -> bool:
        fmt = self._active_format_target()
        return bool(fmt.italic) if fmt is not None else False

    @Slot(bool)
    def setSelectedItalic(self, enabled: bool) -> None:
        value = bool(enabled)

        def mutate(blk: BlockRecord) -> bool:
            if blk.italic == value:
                return False
            blk.italic = value
            return True

        self._apply_format(mutate)

    @Property(bool, notify=textPanelChanged)
    def selectedUnderline(self) -> bool:
        fmt = self._active_format_target()
        return bool(fmt.underline) if fmt is not None else False

    @Slot(bool)
    def setSelectedUnderline(self, enabled: bool) -> None:
        value = bool(enabled)

        def mutate(blk: BlockRecord) -> bool:
            if blk.underline == value:
                return False
            blk.underline = value
            return True

        self._apply_format(mutate)

    @Property(bool, notify=textPanelChanged)
    def selectedStrikeout(self) -> bool:
        fmt = self._active_format_target()
        return bool(fmt.strikeout) if fmt is not None else False

    @Slot(bool)
    def setSelectedStrikeout(self, enabled: bool) -> None:
        value = bool(enabled)

        def mutate(blk: BlockRecord) -> bool:
            if blk.strikeout == value:
                return False
            blk.strikeout = value
            return True

        self._apply_format(mutate)

    @Property(bool, notify=textPanelChanged)
    def selectedVertical(self) -> bool:
        fmt = self._active_format_target()
        return bool(fmt.vertical) if fmt is not None else False

    @Slot(bool)
    def setSelectedVertical(self, enabled: bool) -> None:
        value = bool(enabled)

        def mutate(blk: BlockRecord) -> bool:
            if blk.vertical == value:
                return False
            blk.vertical = value
            return True

        self._apply_format(mutate)

    @Property(bool, notify=textPanelChanged)
    def selectedRomanAlignment(self) -> bool:
        fmt = self._active_format_target()
        return bool(fmt.standard_vertical_roman_alignment) if fmt is not None else True

    @Slot(bool)
    def setSelectedRomanAlignment(self, enabled: bool) -> None:
        value = bool(enabled)

        def mutate(blk: BlockRecord) -> bool:
            if blk.standard_vertical_roman_alignment == value:
                return False
            blk.standard_vertical_roman_alignment = value
            return True

        self._apply_format(mutate)

    @Property(int, notify=textPanelChanged)
    def selectedVerticalAlignment(self) -> int:
        fmt = self._active_format_target()
        return int(fmt.vertical_alignment) if fmt is not None else 1

    @Slot(int)
    def setSelectedVerticalAlignment(self, alignment: int) -> None:
        try:
            value = max(0, min(2, int(alignment)))
        except (TypeError, ValueError):
            return

        def mutate(blk: BlockRecord) -> bool:
            if int(blk.vertical_alignment) == value:
                return False
            blk.vertical_alignment = value
            return True

        self._apply_format(mutate)

    def _set_selected_typography(self, name: str, value: str) -> bool:
        text = str(value or "").strip().lower()
        if text not in ("default", "enabled", "disabled"):
            return False

        def mutate(blk: BlockRecord) -> bool:
            if str(getattr(blk, name)) == text:
                return False
            setattr(blk, name, text)
            return True

        return self._apply_format(mutate)

    @Property(str, notify=textPanelChanged)
    def selectedLigatureCommon(self) -> str:
        fmt = self._active_format_target()
        return fmt.ligature_common if fmt is not None else "default"

    @Slot(str, result=bool)
    def setSelectedLigatureCommon(self, value: str) -> bool:
        return self._set_selected_typography("ligature_common", value)

    @Property(str, notify=textPanelChanged)
    def selectedLigatureDiscretionary(self) -> str:
        fmt = self._active_format_target()
        return fmt.ligature_discretionary if fmt is not None else "enabled"

    @Slot(str, result=bool)
    def setSelectedLigatureDiscretionary(self, value: str) -> bool:
        return self._set_selected_typography("ligature_discretionary", value)

    @Property(str, notify=textPanelChanged)
    def selectedLigatureContextual(self) -> str:
        fmt = self._active_format_target()
        return fmt.ligature_contextual if fmt is not None else "default"

    @Slot(str, result=bool)
    def setSelectedLigatureContextual(self, value: str) -> bool:
        return self._set_selected_typography("ligature_contextual", value)

    @Property(str, notify=textPanelChanged)
    def selectedOldstyleNums(self) -> str:
        fmt = self._active_format_target()
        return fmt.oldstyle_nums if fmt is not None else "default"

    @Slot(str, result=bool)
    def setSelectedOldstyleNums(self, value: str) -> bool:
        return self._set_selected_typography("oldstyle_nums", value)

    @Property(int, notify=textPanelChanged)
    def selectedAlignment(self) -> int:
        fmt = self._active_format_target()
        return max(0, min(2, int(fmt.alignment))) if fmt is not None else 0

    @Slot(int)
    def setSelectedAlignment(self, alignment: int) -> None:
        value = max(0, min(2, int(alignment)))

        def mutate(blk: BlockRecord) -> bool:
            if int(blk.alignment) == value:
                return False
            blk.alignment = value
            return True

        self._apply_format(mutate)

    @Property(float, notify=textPanelChanged)
    def selectedLineSpacing(self) -> float:
        fmt = self._active_format_target()
        return float(fmt.line_spacing) if fmt is not None else 1.2

    @Slot(float)
    def setSelectedLineSpacing(self, spacing: float) -> None:
        value = max(0.1, float(spacing))

        def mutate(blk: BlockRecord) -> bool:
            if abs(blk.line_spacing - value) < 1e-6:
                return False
            blk.line_spacing = value
            return True

        self._apply_format(mutate)

    @Property(float, notify=textPanelChanged)
    def selectedLetterSpacing(self) -> float:
        fmt = self._active_format_target()
        return float(fmt.letter_spacing) if fmt is not None else 1.0

    @Slot(float)
    def setSelectedLetterSpacing(self, spacing: float) -> None:
        value = max(0.1, float(spacing))

        def mutate(blk: BlockRecord) -> bool:
            if abs(blk.letter_spacing - value) < 1e-6:
                return False
            blk.letter_spacing = value
            return True

        self._apply_format(mutate)

    @Property(int, notify=textPanelChanged)
    def selectedLineSpacingType(self) -> int:
        fmt = self._active_format_target()
        return int(fmt.line_spacing_type) if fmt is not None else 0

    @Slot(int)
    def setSelectedLineSpacingType(self, spacing_type: int) -> None:
        value = 1 if int(spacing_type) else 0

        def mutate(blk: BlockRecord) -> bool:
            if int(blk.line_spacing_type) == value:
                return False
            blk.line_spacing_type = value
            return True

        self._apply_format(mutate)

    @Property(str, notify=textPanelChanged)
    def selectedTextColor(self) -> str:
        fmt = self._active_format_target()
        return _rgb_hex(fmt.frgb) if fmt is not None else "#000000"

    @Slot("QVariant")
    def setSelectedTextColor(self, color) -> None:
        rgb = _parse_color_value(color)
        if rgb is None:
            return

        def mutate(blk: BlockRecord) -> bool:
            if tuple(blk.frgb) == rgb:
                return False
            blk.frgb = list(rgb)
            return True

        self._apply_format(mutate)

    # ── per-block rich text for multi-selection panels ───────

    @Slot(result="QVariantList")
    def selectedBlockRichTexts(self) -> list[dict]:
        blocks = self._selected_blocks()
        return [
            {
                "id": blk.bid,
                "richText": blk.rich_text,
                "translation": blk.translation,
                "primary": index == 0,
            }
            for index, blk in enumerate(blocks)
        ]

    @Slot("QVariantList", result=bool)
    def setSelectedRichTextList(self, markups) -> bool:
        blocks = self._selected_blocks()
        if not blocks:
            return False
        values = list(markups or [])
        page_name = self._current_page_name()
        changed_blocks: list[BlockRecord] = []
        entries: list[tuple[str, int, dict, dict]] = []
        for index, blk in enumerate(blocks):
            if index >= len(values):
                break
            raw = values[index]
            value = "" if raw is None else str(raw)
            if blk.rich_text == value:
                continue
            before = _snapshot_block(blk)
            blk.rich_text = value
            changed_blocks.append(blk)
            entries.append((page_name, blk.bid, before, _snapshot_block(blk)))
        if not changed_blocks:
            return False
        if entries:
            self._push_undo_command(_TextCommand("text", entries))
        self._after_blocks_edited(changed_blocks)
        return True

    @Slot(int, str, result=bool)
    def setBlockRichText(self, bid: int, markup: str) -> bool:
        blk = self._find_block(int(bid))
        if blk is None:
            return False
        value = str(markup or "")
        if blk.rich_text == value:
            return False
        before = _snapshot_block(blk)
        blk.rich_text = value
        self._push_undo_command(
            _TextCommand(
                "text",
                [(self._current_page_name(), blk.bid, before, _snapshot_block(blk))],
            )
        )
        self._after_blocks_edited([blk])
        return True

    # ── text effect stack ────────────────────────────────────

    def _apply_stack_mutator(self, mutator) -> bool:
        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_effects
            new_stack = mutator(stack)
            if new_stack is None or new_stack == stack:
                return False
            blk.text_effects = new_stack
            return True

        return self._apply_selected(mutate)

    def _with_stack(self, stack: TextEffectStack, effects) -> TextEffectStack:
        return TextEffectStack(stack.overall_opacity, tuple(effects))

    @Property(float, notify=textPanelChanged)
    def selectedOverallOpacity(self) -> float:
        fmt = self._active_format_target()
        return float(fmt.opacity) if fmt is not None else 1.0

    @Slot(float)
    def setSelectedOverallOpacity(self, value: float) -> None:
        try:
            opacity = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return

        def mutate(blk: BlockRecord) -> bool:
            if abs(blk.opacity - opacity) < 1e-9:
                return False
            blk.opacity = opacity
            return True

        self._apply_format(mutate)

    @Property("QVariantList", notify=textPanelChanged)
    def selectedEffects(self) -> list[dict]:
        blk = self._primary_block()
        if blk is None:
            return []
        stack = blk.text_effects
        include_stroke = bool(blk.shadow_include_stroke)
        effects = []
        for index, effect in enumerate(stack.effects):
            payload = effect_to_dict(effect, index)
            if isinstance(effect, ShadowEffect):
                payload["include_stroke"] = include_stroke
                payload["includeStroke"] = include_stroke
            effects.append(payload)
        return effects

    @Property("QVariantList", notify=textPanelChanged)
    def filterDefinitions(self) -> list[dict]:
        return filter_definitions()

    @Slot(str, result=bool)
    def addSelectedEffect(self, effect_type: str) -> bool:
        effect = new_effect(str(effect_type or ""))
        if effect is None:
            return False

        def mutate(stack: TextEffectStack) -> TextEffectStack:
            if isinstance(effect, HollowEffect) and any(
                isinstance(item, HollowEffect) for item in stack.effects
            ):
                return stack
            return self._with_stack(stack, (effect,) + stack.effects)

        return self._apply_stack_mutator(mutate)

    @Slot(int, str, "QVariant", result=bool)
    def setSelectedEffectParam(self, index: int, param: str, value) -> bool:
        idx = int(index)
        name = str(param or "")
        if name in ("include_stroke", "includeStroke", "shadow_include_stroke"):
            blk = self._primary_block()
            if blk is None or not (0 <= idx < len(blk.text_effects.effects)):
                return False
            if not isinstance(blk.text_effects.effects[idx], ShadowEffect):
                return False
            if isinstance(value, str):
                enabled = value.strip().lower() in ("1", "true", "yes", "on")
            else:
                enabled = bool(value)
            self.setSelectedShadowIncludeStroke(enabled)
            return True

        def mutate(stack: TextEffectStack) -> TextEffectStack:
            effects = list(stack.effects)
            if not (0 <= idx < len(effects)):
                return stack
            old = effects[idx]
            new = with_effect_param(old, name, value)
            if new is old or new == old:
                return stack
            effects[idx] = new
            return self._with_stack(stack, effects)

        return self._apply_stack_mutator(mutate)

    @Slot(int, bool, result=bool)
    def setSelectedEffectEnabled(self, index: int, enabled: bool) -> bool:
        return self.setSelectedEffectParam(index, "enabled", bool(enabled))

    @Slot(int, result=bool)
    def removeSelectedEffect(self, index: int) -> bool:
        idx = int(index)

        def mutate(stack: TextEffectStack) -> TextEffectStack:
            effects = list(stack.effects)
            if not (0 <= idx < len(effects)):
                return stack
            effects.pop(idx)
            return self._with_stack(stack, effects)

        return self._apply_stack_mutator(mutate)

    @Slot(int, int, result=bool)
    def moveSelectedEffect(self, index: int, direction: int) -> bool:
        idx = int(index)
        delta = int(direction)

        def mutate(stack: TextEffectStack) -> TextEffectStack:
            return move_effect(stack, idx, delta)

        return self._apply_stack_mutator(mutate)

    # Legacy convenience views over the primary stroke / shadow / gradient.

    def _primary_stroke_effect(self, blk: BlockRecord):
        return primary_stroke(blk.text_effects)

    def _shadow_effect(self, blk: BlockRecord):
        return next(
            (e for e in blk.text_effects.effects if isinstance(e, ShadowEffect)),
            None,
        )

    def _glow_effect(self, blk: BlockRecord):
        return next(
            (e for e in blk.text_effects.effects if isinstance(e, GlowEffect)),
            None,
        )

    def _gradient_fill(self, blk: BlockRecord):
        return next(
            (
                e
                for e in blk.text_effects.effects
                if isinstance(e, TextFillEffect)
                and isinstance(e.paint, LinearGradientPaint)
            ),
            None,
        )

    @Property(bool, notify=textPanelChanged)
    def selectedStrokeEnabled(self) -> bool:
        blk = self._primary_block()
        if blk is None:
            return False
        stroke = self._primary_stroke_effect(blk)
        return bool(stroke is not None and not stroke.is_neutral())

    @Slot(bool)
    def setSelectedStrokeEnabled(self, enabled: bool) -> None:
        value = bool(enabled)

        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_effects
            stroke = primary_stroke(stack)
            if value:
                if stroke is None:
                    stack = with_primary_stroke(
                        stack, width=0.1, enabled=True
                    )
                else:
                    params = {"enabled": True}
                    if stroke.width <= 0.0:
                        params["width"] = 0.1
                    stack = with_primary_stroke(stack, **params)
            elif stroke is None:
                return False
            else:
                stack = with_primary_stroke(stack, enabled=False)
            if stack == blk.text_effects:
                return False
            blk.text_effects = stack
            return True

        self._apply_selected(mutate)

    @Property(float, notify=textPanelChanged)
    def selectedStrokeWidth(self) -> float:
        blk = self._primary_block()
        return float(blk.stroke_width) if blk is not None else 0.0

    @Slot(float)
    def setSelectedStrokeWidth(self, value: float) -> None:
        try:
            width = max(0.0, float(value))
        except (TypeError, ValueError):
            return

        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_effects
            stroke = primary_stroke(stack)
            if width <= 0.0:
                if stroke is None:
                    return False
                stack = with_primary_stroke(stack, width=0.0, enabled=False)
            elif stroke is None:
                stack = with_primary_stroke(stack, width=width, enabled=True)
            else:
                stack = with_primary_stroke(
                    stack, width=width, enabled=bool(stroke.enabled or width > 0.0)
                )
            if stack == blk.text_effects:
                return False
            blk.text_effects = stack
            return True

        self._apply_selected(mutate)

    @Property(str, notify=textPanelChanged)
    def selectedStrokeColor(self) -> str:
        blk = self._primary_block()
        if blk is None:
            return "#000000"
        stroke = self._primary_stroke_effect(blk)
        if stroke is not None:
            try:
                return _rgb_hex(effect_paint_fallback_color(stroke.paint))
            except Exception:
                pass
        return _rgb_hex(blk.stroke_rgb)

    @Slot("QVariant")
    def setSelectedStrokeColor(self, color) -> None:
        rgb = parse_effect_color(color)
        if rgb is None:
            return

        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_effects
            stroke = primary_stroke(stack)
            if stroke is None:
                stack = with_primary_stroke(
                    stack, width=0.1, enabled=True, paint=SolidPaint(rgb)
                )
            else:
                updated = with_effect_param(stroke, "color", rgb)
                if updated == stroke:
                    return False
                stack = with_primary_stroke(stack, paint=updated.paint)
            if stack == blk.text_effects:
                return False
            blk.text_effects = stack
            blk.font_format.stroke_color_custom = True
            return True

        self._apply_selected(mutate)

    @Property(str, notify=textPanelChanged)
    def selectedStrokePosition(self) -> str:
        blk = self._primary_block()
        if blk is None:
            return "outside"
        stroke = self._primary_stroke_effect(blk)
        return stroke.position if stroke is not None else "outside"

    @Slot(str)
    def setSelectedStrokePosition(self, position: str) -> None:
        value = str(position or "outside").strip().lower()
        if value not in ("inside", "center", "outside"):
            return

        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_effects
            stroke = primary_stroke(stack)
            if stroke is None:
                return False
            stack = with_primary_stroke(stack, position=value)
            if stack == blk.text_effects:
                return False
            blk.text_effects = stack
            return True

        self._apply_selected(mutate)

    @Property(bool, notify=textPanelChanged)
    def selectedShadowEnabled(self) -> bool:
        blk = self._primary_block()
        if blk is None:
            return False
        shadow = self._shadow_effect(blk)
        return bool(shadow is not None and not shadow.is_neutral())

    @Slot(bool)
    def setSelectedShadowEnabled(self, enabled: bool) -> None:
        value = bool(enabled)

        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_effects
            shadow = next(
                (e for e in stack.effects if isinstance(e, ShadowEffect)), None
            )
            if value:
                if shadow is None:
                    shadow = ShadowEffect(
                        enabled=True,
                        opacity=1.0,
                        distance=0.1,
                        blur=0.15,
                        paint=SolidPaint((0, 0, 0)),
                    )
                    stack = self._with_stack(stack, (shadow,) + stack.effects)
                else:
                    effects = tuple(
                        dataclass_replace(e, enabled=True) if e is shadow else e
                        for e in stack.effects
                    )
                    stack = self._with_stack(stack, effects)
            elif shadow is None:
                return False
            else:
                effects = tuple(
                    dataclass_replace(e, enabled=False) if e is shadow else e
                    for e in stack.effects
                )
                stack = self._with_stack(stack, effects)
            if stack == blk.text_effects:
                return False
            blk.text_effects = stack
            return True

        self._apply_selected(mutate)

    @Property(float, notify=textPanelChanged)
    def selectedShadowBlur(self) -> float:
        blk = self._primary_block()
        return float(blk.shadow_radius) if blk is not None else 0.0

    @Slot(float)
    def setSelectedShadowBlur(self, value: float) -> None:
        try:
            blur = max(0.0, float(value))
        except (TypeError, ValueError):
            return
        self._apply_selected(
            lambda blk: False
            if abs(blk.shadow_radius - blur) < 1e-9
            else (setattr(blk, "shadow_radius", blur) or True)
        )

    @Property(float, notify=textPanelChanged)
    def selectedShadowOpacity(self) -> float:
        blk = self._primary_block()
        return float(blk.shadow_strength) if blk is not None else 1.0

    @Slot(float)
    def setSelectedShadowOpacity(self, value: float) -> None:
        try:
            strength = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return
        self._apply_selected(
            lambda blk: False
            if abs(blk.shadow_strength - strength) < 1e-9
            else (setattr(blk, "shadow_strength", strength) or True)
        )

    @Property(str, notify=textPanelChanged)
    def selectedShadowColor(self) -> str:
        blk = self._primary_block()
        return _rgb_hex(blk.shadow_rgb) if blk is not None else "#000000"

    @Slot("QVariant")
    def setSelectedShadowColor(self, color) -> None:
        rgb = parse_effect_color(color)
        if rgb is None:
            return
        self._apply_selected(
            lambda blk: False
            if tuple(blk.shadow_rgb) == rgb
            else (setattr(blk, "shadow_rgb", rgb) or True)
        )

    @Property(str, notify=textPanelChanged)
    def selectedShadowType(self) -> str:
        blk = self._primary_block()
        if blk is None:
            return "drop"
        shadow = self._shadow_effect(blk)
        return shadow.shadow_type if shadow is not None else "drop"

    @Slot(str)
    def setSelectedShadowType(self, shadow_type: str) -> None:
        value = str(shadow_type or "drop").strip().lower()
        if value not in ("drop", "inner", "long"):
            return

        def mutate(stack: TextEffectStack) -> TextEffectStack:
            shadow = next(
                (e for e in stack.effects if isinstance(e, ShadowEffect)), None
            )
            if shadow is None:
                new_shadow = ShadowEffect(
                    enabled=True, shadow_type=value, paint=SolidPaint((0, 0, 0))
                )
                return self._with_stack(stack, (new_shadow,) + stack.effects)
            updated = dataclass_replace(shadow, shadow_type=value)
            if updated == shadow:
                return stack
            effects = tuple(updated if e is shadow else e for e in stack.effects)
            return self._with_stack(stack, effects)

        self._apply_stack_mutator(mutate)

    @Property(float, notify=textPanelChanged)
    def selectedShadowDistance(self) -> float:
        blk = self._primary_block()
        shadow = self._shadow_effect(blk) if blk is not None else None
        return float(shadow.distance) if shadow is not None else 0.0

    @Slot(float)
    def setSelectedShadowDistance(self, value: float) -> None:
        try:
            distance = max(0.0, min(10.0, float(value)))
        except (TypeError, ValueError):
            return

        def mutate(stack: TextEffectStack) -> TextEffectStack:
            shadow = next(
                (e for e in stack.effects if isinstance(e, ShadowEffect)), None
            )
            if shadow is None:
                shadow = ShadowEffect(enabled=True, paint=SolidPaint((0, 0, 0)))
                return self._with_stack(
                    stack,
                    (dataclass_replace(shadow, distance=distance),) + stack.effects,
                )
            updated = dataclass_replace(shadow, distance=distance)
            if updated == shadow:
                return stack
            effects = tuple(updated if e is shadow else e for e in stack.effects)
            return self._with_stack(stack, effects)

        self._apply_stack_mutator(mutate)

    @Property(float, notify=textPanelChanged)
    def selectedShadowAngle(self) -> float:
        blk = self._primary_block()
        shadow = self._shadow_effect(blk) if blk is not None else None
        return float(shadow.angle) if shadow is not None else 0.0

    @Slot(float)
    def setSelectedShadowAngle(self, value: float) -> None:
        try:
            angle = float(value) % 360.0
        except (TypeError, ValueError):
            return

        def mutate(stack: TextEffectStack) -> TextEffectStack:
            shadow = next(
                (e for e in stack.effects if isinstance(e, ShadowEffect)), None
            )
            if shadow is None:
                shadow = ShadowEffect(enabled=True, paint=SolidPaint((0, 0, 0)))
                return self._with_stack(
                    stack,
                    (dataclass_replace(shadow, angle=angle),) + stack.effects,
                )
            updated = dataclass_replace(shadow, angle=angle)
            if updated == shadow:
                return stack
            effects = tuple(updated if e is shadow else e for e in stack.effects)
            return self._with_stack(stack, effects)

        self._apply_stack_mutator(mutate)

    @Property(bool, notify=textPanelChanged)
    def selectedShadowIncludeStroke(self) -> bool:
        blk = self._primary_block()
        return bool(blk.shadow_include_stroke) if blk is not None else False

    @Slot(bool)
    def setSelectedShadowIncludeStroke(self, enabled: bool) -> None:
        value = bool(enabled)
        self._apply_selected(
            lambda blk: False
            if blk.shadow_include_stroke == value
            else (setattr(blk, "shadow_include_stroke", value) or True)
        )

    @Property(bool, notify=textPanelChanged)
    def selectedGradientEnabled(self) -> bool:
        blk = self._primary_block()
        if blk is None:
            return False
        fill = self._gradient_fill(blk)
        return bool(fill is not None and not fill.is_neutral())

    @Slot(bool)
    def setSelectedGradientEnabled(self, enabled: bool) -> None:
        value = bool(enabled)
        self._apply_selected(
            lambda blk: False
            if blk.gradient_enabled == value
            else (setattr(blk, "gradient_enabled", value) or True)
        )

    def _with_gradient_paint(self, mutator) -> bool:
        def mutate(stack: TextEffectStack) -> TextEffectStack:
            fill = next(
                (
                    e
                    for e in stack.effects
                    if isinstance(e, TextFillEffect)
                    and isinstance(e.paint, LinearGradientPaint)
                ),
                None,
            )
            if fill is None:
                fill = TextFillEffect(paint=LinearGradientPaint())
                stack = self._with_stack(stack, (fill,) + stack.effects)
                fill = next(
                    e
                    for e in stack.effects
                    if isinstance(e, TextFillEffect)
                    and isinstance(e.paint, LinearGradientPaint)
                )
            new_paint = mutator(fill.paint)
            if new_paint is None or new_paint == fill.paint:
                return stack
            updated = dataclass_replace(fill, paint=new_paint)
            effects = tuple(updated if e is fill else e for e in stack.effects)
            return self._with_stack(stack, effects)

        return self._apply_stack_mutator(mutate)

    @Property(str, notify=textPanelChanged)
    def selectedGradientStart(self) -> str:
        blk = self._primary_block()
        return _rgb_hex(blk.gradient_start_color) if blk is not None else "#000000"

    @Slot("QVariant")
    def setSelectedGradientStart(self, color) -> None:
        rgb = parse_effect_color(color)
        if rgb is None:
            return

        def update(paint: LinearGradientPaint) -> LinearGradientPaint:
            stops = list(paint.stops)
            stops[0] = dataclass_replace(
                stops[0], color=rgb, opacity=max(stops[0].opacity, 1.0)
            )
            return LinearGradientPaint(
                stops=tuple(stops), angle=paint.angle, scale=paint.scale
            )

        self._with_gradient_paint(update)

    @Property(str, notify=textPanelChanged)
    def selectedGradientEnd(self) -> str:
        blk = self._primary_block()
        return _rgb_hex(blk.gradient_end_color) if blk is not None else "#ffffff"

    @Slot("QVariant")
    def setSelectedGradientEnd(self, color) -> None:
        rgb = parse_effect_color(color)
        if rgb is None:
            return

        def update(paint: LinearGradientPaint) -> LinearGradientPaint:
            stops = list(paint.stops)
            stops[-1] = dataclass_replace(
                stops[-1], color=rgb, opacity=max(stops[-1].opacity, 1.0)
            )
            return LinearGradientPaint(
                stops=tuple(stops), angle=paint.angle, scale=paint.scale
            )

        self._with_gradient_paint(update)

    @Property(float, notify=textPanelChanged)
    def selectedGradientAngle(self) -> float:
        blk = self._primary_block()
        return float(blk.gradient_angle) if blk is not None else 0.0

    @Slot(float)
    def setSelectedGradientAngle(self, value: float) -> None:
        try:
            angle = float(value)
        except (TypeError, ValueError):
            return

        def update(paint: LinearGradientPaint) -> LinearGradientPaint:
            if abs(paint.angle - (angle % 360.0)) < 1e-9:
                return paint
            return LinearGradientPaint(
                stops=paint.stops, angle=angle, scale=paint.scale
            )

        self._with_gradient_paint(update)

    @Property(float, notify=textPanelChanged)
    def selectedGradientSize(self) -> float:
        blk = self._primary_block()
        return float(blk.gradient_size) if blk is not None else 1.0

    @Slot(float)
    def setSelectedGradientSize(self, value: float) -> None:
        try:
            size = max(0.1, min(2.0, float(value)))
        except (TypeError, ValueError):
            return
        scale = max(0.1, min(4.0, 2.0 * size))

        def update(paint: LinearGradientPaint) -> LinearGradientPaint:
            if abs(paint.scale - scale) < 1e-9:
                return paint
            return LinearGradientPaint(
                stops=paint.stops, angle=paint.angle, scale=scale
            )

        self._with_gradient_paint(update)

    @Property(bool, notify=textPanelChanged)
    def selectedHollowEnabled(self) -> bool:
        blk = self._primary_block()
        if blk is None:
            return False
        hollow = next(
            (e for e in blk.text_effects.effects if isinstance(e, HollowEffect)),
            None,
        )
        return bool(hollow is not None and hollow.enabled)

    @Slot(bool)
    def setSelectedHollowEnabled(self, enabled: bool) -> None:
        value = bool(enabled)

        def mutate(stack: TextEffectStack) -> TextEffectStack:
            hollow = next(
                (e for e in stack.effects if isinstance(e, HollowEffect)), None
            )
            if hollow is None:
                if not value:
                    return stack
                return self._with_stack(stack, (HollowEffect(True),) + stack.effects)
            updated = dataclass_replace(hollow, enabled=value)
            if updated == hollow:
                return stack
            effects = tuple(updated if e is hollow else e for e in stack.effects)
            return self._with_stack(stack, effects)

        self._apply_stack_mutator(mutate)

    # ── text transform stack ─────────────────────────────────

    @Property("QVariantList", notify=textPanelChanged)
    def selectedTransforms(self) -> list[dict]:
        blk = self._primary_block()
        if blk is None:
            return []
        result = []
        for index, transform in enumerate(blk.text_transform):
            payload = _json_safe(asdict(transform))
            payload["index"] = index
            payload["type"] = transform.transform_type
            payload["transformType"] = transform.transform_type
            result.append(payload)
        return result

    @Property(float, notify=textPanelChanged)
    def selectedGlyphSlant(self) -> float:
        blk = self._primary_block()
        return float(blk.glyph_slant_angle) if blk is not None else 0.0

    @Slot(float)
    def setSelectedGlyphSlant(self, value: float) -> None:
        try:
            slant = normalize_text_transform_value(
                float(value),
                TEXT_TRANSFORM_GLYPH_SLANT_MIN,
                TEXT_TRANSFORM_GLYPH_SLANT_MAX,
            )
        except (TypeError, ValueError):
            return
        self._apply_selected(
            lambda blk: False
            if abs(blk.glyph_slant_angle - slant) < 1e-9
            else (setattr(blk, "glyph_slant_angle", slant) or True)
        )

    @Slot(str, result=bool)
    def addSelectedTransform(self, transform_type: str) -> bool:
        kind = str(transform_type or "").strip().lower()
        aliases = {
            "scale": "projective",
            "affine": "projective",
            "projective": "projective",
            "slant": "projective",
            "3d": "projective",
            "bend": "bend",
            "sine": "sine",
            "sine_wave": "sine",
            "grid": "grid",
        }
        kind = aliases.get(kind, kind)
        if kind not in TEXT_TRANSFORM_TYPES:
            return False
        try:
            transform = create_text_transform(kind)
        except Exception:
            return False

        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_transform
            new_stack = TextTransformStack(stack.transforms + (transform,))
            if new_stack == stack:
                return False
            blk.text_transform = new_stack
            return True

        return self._apply_selected(mutate)

    @Slot(int, result=bool)
    def removeSelectedTransform(self, index: int) -> bool:
        idx = int(index)

        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_transform
            transforms = list(stack.transforms)
            if not (0 <= idx < len(transforms)):
                return False
            transforms.pop(idx)
            blk.text_transform = TextTransformStack(tuple(transforms))
            return True

        return self._apply_selected(mutate)

    @Slot(int, int, result=bool)
    def moveSelectedTransform(self, index: int, direction: int) -> bool:
        idx = int(index)
        delta = int(direction)

        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_transform
            transforms = list(stack.transforms)
            target = idx + delta
            if not (0 <= idx < len(transforms)) or not (
                0 <= target < len(transforms)
            ):
                return False
            if idx == target:
                return False
            transforms[idx], transforms[target] = transforms[target], transforms[idx]
            blk.text_transform = TextTransformStack(tuple(transforms))
            return True

        return self._apply_selected(mutate)

    @Slot(int, str, "QVariant", result=bool)
    def setSelectedTransformParam(self, index: int, param: str, value) -> bool:
        idx = int(index)
        raw_name = str(param or "")
        snake = re.sub(r"(?<!^)(?=[A-Z])", "_", raw_name).lower()
        aliases = {
            "glyphslant": "glyph_slant_angle",
            "glyph_slant": "glyph_slant_angle",
            "glyph_slant_angle": "glyph_slant_angle",
            "controlpoints": "control_points",
        }
        name = aliases.get(snake, snake)
        if idx == -1 or name == "glyph_slant_angle":
            self.setSelectedGlyphSlant(value)  # type: ignore[arg-type]
            return True

        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_transform
            transforms = list(stack.transforms)
            if not (0 <= idx < len(transforms)):
                return False
            transform = transforms[idx]
            try:
                if name == "control_points":
                    updated = transform.with_control_points(value)
                elif name == "interpolation":
                    updated = transform.with_value(name, str(value))
                else:
                    current = getattr(transform, name)
                    if isinstance(current, bool):
                        converted = bool(value)
                    elif isinstance(current, int):
                        converted = int(float(value))
                    elif isinstance(current, float):
                        converted = float(value)
                    else:
                        converted = value
                    updated = transform.with_value(name, converted)
            except Exception:
                return False
            if updated == transform:
                return False
            transforms[idx] = updated
            blk.text_transform = TextTransformStack(tuple(transforms))
            return True

        return self._apply_selected(mutate)

    def _active_transform_index(self, blk: BlockRecord) -> int:
        index = int(self._selected_transform_index)
        if index < 0 or index >= len(blk.text_transform):
            return -1
        return index

    def _selected_grid_index(self, blk: BlockRecord) -> int:
        active = int(self._selected_transform_index)
        if active >= 0:
            transforms = blk.text_transform
            if active >= len(transforms):
                return -1
            transform = transforms[active]
            if str(getattr(transform, "transform_type", "")) == "grid":
                return active
            return -1
        for index, transform in enumerate(blk.text_transform):
            if str(getattr(transform, "transform_type", "")) == "grid":
                return index
        return -1

    @Property(int, notify=textPanelChanged)
    def selectedTransformIndex(self) -> int:
        blk = self._primary_block()
        if blk is None:
            return -1
        return self._active_transform_index(blk)

    @Slot(int)
    def selectTransform(self, index: int) -> None:
        blk = self._primary_block()
        if blk is None:
            target = -1
        else:
            target = int(index)
            if not (0 <= target < len(blk.text_transform)):
                target = -1
        self._reset_grid_drag()
        if target == self._selected_transform_index:
            self.textPanelChanged.emit()
            return
        self._selected_transform_index = target
        self.textPanelChanged.emit()

    @Property(int, notify=textPanelChanged)
    def selectedGridTransformIndex(self) -> int:
        blk = self._primary_block()
        return self._selected_grid_index(blk) if blk is not None else -1

    def _selected_grid_overlay(self, preview_points=None):
        blk = self._primary_block()
        if blk is None:
            return None
        index = self._selected_grid_index(blk)
        if index < 0:
            return None
        try:
            x1, y1, x2, y2 = [float(value) for value in blk.xyxy[:4]]
            rect = QRectF(
                0.0,
                0.0,
                max(1.0, x2 - x1),
                max(1.0, y2 - y1),
            )
            from .block_format_transform import compile_grid_overlay

            return compile_grid_overlay(
                blk, rect, index, preview_points=preview_points
            )
        except Exception:
            return None

    def _reset_grid_drag(self) -> None:
        self._grid_drag = None

    @Property("QVariantList", notify=textPanelChanged)
    def selectedGridMeshLines(self) -> list[list[list[float]]]:
        overlay = self._selected_grid_overlay()
        if overlay is None:
            return []
        try:
            from .block_format_transform import grid_overlay_mesh

            return grid_overlay_mesh(overlay)
        except Exception:
            return []

    @Property("QVariantList", notify=textPanelChanged)
    def selectedGridDisplayPoints(self) -> list[list[float]]:
        overlay = self._selected_grid_overlay()
        if overlay is None:
            return []
        try:
            from .block_format_transform import grid_overlay_display_points

            return grid_overlay_display_points(overlay)
        except Exception:
            return []

    @Slot("QVariantList", result="QVariantList")
    def gridMeshLinesForPoints(self, points) -> list[list[list[float]]]:
        parsed = self._parse_grid_points(points)
        if not parsed:
            return []
        overlay = self._selected_grid_overlay(parsed)
        if overlay is None:
            return []
        try:
            from .block_format_transform import grid_overlay_mesh

            return grid_overlay_mesh(overlay)
        except Exception:
            return []

    @Slot("QVariantList", result="QVariantList")
    def gridDisplayPointsForPoints(self, points) -> list[list[float]]:
        parsed = self._parse_grid_points(points)
        if not parsed:
            return []
        overlay = self._selected_grid_overlay(parsed)
        if overlay is None:
            return []
        try:
            from .block_format_transform import grid_overlay_display_points

            return grid_overlay_display_points(overlay)
        except Exception:
            return []

    @Slot(int, float, float, result=bool)
    def beginGridControlDrag(self, index: int, norm_x: float, norm_y: float) -> bool:
        self._grid_drag = None
        blk = self._primary_block()
        if blk is None or not self._directory:
            return False
        overlay = self._selected_grid_overlay()
        if overlay is None:
            return False
        try:
            point_index = int(index)
            points = [
                [float(point[0]), float(point[1])]
                for point in overlay.transform.normalized().control_points
            ]
        except Exception:
            return False
        if not (0 <= point_index < len(points)):
            return False
        try:
            from .block_format_transform import grid_overlay_point_to_output

            local_x = overlay.rect.left() + float(norm_x) * overlay.rect.width()
            local_y = overlay.rect.top() + float(norm_y) * overlay.rect.height()
            start = grid_overlay_point_to_output(overlay, local_x, local_y)
        except Exception:
            return False
        if start is None:
            return False
        self._grid_drag = {
            "bid": int(blk.bid),
            "page_name": self._current_page_name(),
            "project_serial": self._project_serial,
            "page_serial": self._page_serial,
            "stack_index": int(overlay.stack_index),
            "index": point_index,
            "points": [list(point) for point in points],
            "latest": [list(point) for point in points],
            "overlay": overlay,
            "start_output": (float(start[0]), float(start[1])),
        }
        return True

    @Slot(float, float, result="QVariantList")
    def updateGridControlDrag(self, norm_x: float, norm_y: float) -> list[list[float]]:
        session = self._grid_drag
        if session is None:
            return []
        blk = self._find_block(session["bid"])
        if (
            blk is None
            or self._directory is None
            or self._current_page_name() != session["page_name"]
            or self._project_serial != session["project_serial"]
            or self._page_serial != session["page_serial"]
        ):
            self._grid_drag = None
            return []
        try:
            from .block_format_transform import (
                grid_overlay_normalized_delta,
                grid_overlay_point_to_output,
            )

            overlay = session["overlay"]
            local_x = overlay.rect.left() + float(norm_x) * overlay.rect.width()
            local_y = overlay.rect.top() + float(norm_y) * overlay.rect.height()
            current = grid_overlay_point_to_output(overlay, local_x, local_y)
            if current is None:
                return []
            dx = current[0] - session["start_output"][0]
            dy = current[1] - session["start_output"][1]
            ndx, ndy = grid_overlay_normalized_delta(overlay, dx, dy)
            latest = [list(point) for point in session["points"]]
            point = latest[session["index"]]
            point[0] += ndx
            point[1] += ndy
            session["latest"] = latest
            return [[float(p[0]), float(p[1])] for p in latest]
        except Exception:
            return []

    @Slot()
    def cancelGridControlDrag(self) -> None:
        self._grid_drag = None

    @Property("QVariantList", notify=textPanelChanged)
    def selectedGridControlPoints(self) -> list[list[float]]:
        blk = self._primary_block()
        if blk is None:
            return []
        index = self._selected_grid_index(blk)
        if index < 0:
            return []
        transform = blk.text_transform[index]
        try:
            normalized = transform.normalized()
            return [
                [float(point[0]), float(point[1])]
                for point in normalized.control_points
            ]
        except Exception:
            return []

    def _parse_grid_points(self, points) -> list[list[float]] | None:
        try:
            result = []
            for point in list(points or []):
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    return None
                x = float(point[0])
                y = float(point[1])
                if not (x == x and y == y) or abs(x) > 1e6 or abs(y) > 1e6:
                    return None
                result.append([x, y])
            return result
        except (TypeError, ValueError):
            return None

    @Slot("QVariantList", result=bool)
    def setSelectedGridControlPoints(self, points) -> bool:
        parsed = self._parse_grid_points(points)
        if not parsed:
            return False

        def mutate(blk: BlockRecord) -> bool:
            stack = blk.text_transform
            transforms = list(stack.transforms)
            index = self._selected_grid_index(blk)
            if not (0 <= index < len(transforms)):
                return False
            transform = transforms[index]
            try:
                expected = len(transform.normalized().control_points)
                if len(parsed) != expected:
                    return False
                updated = transform.with_control_points(parsed)
            except Exception:
                return False
            if updated == transform:
                return False
            transforms[index] = updated
            blk.text_transform = TextTransformStack(tuple(transforms))
            return True

        return self._apply_selected(mutate)

    @Slot(int, float, float, result=bool)
    def setSelectedGridControlPoint(self, index: int, x: float, y: float) -> bool:
        point_index = int(index)
        current = [
            [float(point[0]), float(point[1])]
            for point in self.selectedGridControlPoints
        ]
        if not (0 <= point_index < len(current)):
            return False
        current[point_index] = [float(x), float(y)]
        return self.setSelectedGridControlPoints(current)

    def _reset_transform_modals(self) -> None:
        self._grid_modal = None
        self._projective_modal = None

    @Slot(str, float, float, result=bool)
    def beginGridModal(self, mode: str, norm_x: float, norm_y: float) -> bool:
        if str(mode) not in ("translate", "rotate", "scale"):
            return False
        self._grid_modal = None
        blk = self._primary_block()
        if blk is None or not self._directory:
            return False
        overlay = self._selected_grid_overlay()
        if overlay is None:
            return False
        try:
            normalized = [
                [float(point[0]), float(point[1])]
                for point in overlay.transform.normalized().control_points
            ]
        except Exception:
            return False
        if not normalized:
            return False
        width = max(1e-6, float(overlay.rect.width()))
        height = max(1e-6, float(overlay.rect.height()))
        initial_px = [(p[0] * width, p[1] * height) for p in normalized]
        origin = (
            sum(p[0] for p in initial_px) / len(initial_px),
            sum(p[1] for p in initial_px) / len(initial_px),
        )
        mouse_px = (float(norm_x) * width, float(norm_y) * height)
        self._grid_modal = {
            "bid": int(blk.bid),
            "page_name": self._current_page_name(),
            "project_serial": self._project_serial,
            "page_serial": self._page_serial,
            "stack_index": int(overlay.stack_index),
            "mode": str(mode),
            "axis": None,
            "width": width,
            "height": height,
            "initial_norm": normalized,
            "initial_px": initial_px,
            "result_px": list(initial_px),
            "latest_norm": normalized,
            "origin": origin,
            "start_mouse": mouse_px,
            "current_mouse": mouse_px,
            "current_norm": (float(norm_x), float(norm_y)),
            "rotation": 0.0,
        }
        return True

    def _grid_modal_valid(self) -> dict | None:
        session = self._grid_modal
        if not isinstance(session, dict):
            return None
        blk = self._find_block(session["bid"])
        if (
            blk is None
            or self._current_page_name() != session["page_name"]
            or self._project_serial != session["project_serial"]
            or self._page_serial != session["page_serial"]
            or self._selected_grid_index(blk) != session["stack_index"]
        ):
            self._grid_modal = None
            return None
        return session

    def _update_grid_modal_points(self, norm_x: float, norm_y: float) -> list[list[float]]:
        session = self._grid_modal_valid()
        if session is None:
            return []
        mouse_px = (
            float(norm_x) * session["width"],
            float(norm_y) * session["height"],
        )
        mode = session["mode"]
        origin = session["origin"]
        initial = session["initial_px"]
        axis = session["axis"]
        if mode == "rotate":
            previous = (
                session["current_mouse"][0] - origin[0],
                session["current_mouse"][1] - origin[1],
            )
            current = (mouse_px[0] - origin[0], mouse_px[1] - origin[1])
            if (
                math.hypot(previous[0], previous[1]) > 1e-9
                and math.hypot(current[0], current[1]) > 1e-9
            ):
                delta = math.atan2(current[1], current[0]) - math.atan2(
                    previous[1], previous[0]
                )
                delta = (delta + math.pi) % (2.0 * math.pi) - math.pi
                session["rotation"] += math.degrees(delta)
        session["current_mouse"] = mouse_px
        session["current_norm"] = (float(norm_x), float(norm_y))
        if mode == "translate":
            dx = mouse_px[0] - session["start_mouse"][0]
            dy = mouse_px[1] - session["start_mouse"][1]
            if axis == "x":
                dy = 0.0
            elif axis == "y":
                dx = 0.0
            result = [(p[0] + dx, p[1] + dy) for p in initial]
        elif mode == "rotate":
            angle = math.radians(session["rotation"])
            cosine, sine = math.cos(angle), math.sin(angle)
            result = []
            for px, py in initial:
                vx, vy = px - origin[0], py - origin[1]
                result.append(
                    (
                        origin[0] + cosine * vx - sine * vy,
                        origin[1] + sine * vx + cosine * vy,
                    )
                )
        else:
            start_distance = math.hypot(
                session["start_mouse"][0] - origin[0],
                session["start_mouse"][1] - origin[1],
            )
            current_distance = math.hypot(
                mouse_px[0] - origin[0], mouse_px[1] - origin[1]
            )
            factor = (
                current_distance / start_distance
                if start_distance > 1e-9
                else 1.0
            )
            result = []
            for px, py in initial:
                vx = px - origin[0]
                vy = py - origin[1]
                result.append(
                    (
                        origin[0]
                        + (vx * (factor if axis != "y" else 1.0)),
                        origin[1]
                        + (vy * (factor if axis != "x" else 1.0)),
                    )
                )
        session["result_px"] = result
        normalized = [
            [px / session["width"], py / session["height"]]
            for px, py in result
        ]
        session["latest_norm"] = normalized
        return [[float(p[0]), float(p[1])] for p in normalized]

    @Slot(float, float, result="QVariantList")
    def updateGridModal(self, norm_x: float, norm_y: float) -> list[list[float]]:
        return self._update_grid_modal_points(norm_x, norm_y)

    @Slot(str, result="QVariantList")
    def constrainGridModal(self, axis: str) -> list[list[float]]:
        session = self._grid_modal_valid()
        if session is None:
            return []
        key = str(axis or "").lower()
        if session["mode"] == "rotate" or key not in ("x", "y"):
            return []
        session["axis"] = key
        session["rotation"] = 0.0
        session["start_mouse"] = session["current_mouse"]
        session["result_px"] = list(session["initial_px"])
        return self._update_grid_modal_points(*session["current_norm"])

    @Slot(bool, result=bool)
    def finishGridModal(self, commit: bool = True) -> bool:
        session = self._grid_modal_valid()
        if session is None:
            self._grid_modal = None
            return False
        latest = [list(point) for point in session["latest_norm"]]
        initial = [list(point) for point in session["initial_norm"]]
        self._grid_modal = None
        if bool(commit) and latest != initial:
            return self.setSelectedGridControlPoints(latest)
        return False

    @Property(int, notify=textPanelChanged)
    def selectedProjectiveTransformIndex(self) -> int:
        blk = self._primary_block()
        if blk is None:
            return -1
        active = int(self._selected_transform_index)
        transforms = blk.text_transform
        if active >= 0:
            if active >= len(transforms):
                return -1
            transform = transforms[active]
            if str(getattr(transform, "transform_type", "")) == "projective":
                return active
            return -1
        for index, transform in enumerate(transforms):
            if str(getattr(transform, "transform_type", "")) == "projective":
                return index
        return -1

    def _projective_modal_valid(self) -> dict | None:
        session = self._projective_modal
        if not isinstance(session, dict):
            return None
        blk = self._find_block(session["bid"])
        if (
            blk is None
            or self._current_page_name() != session["page_name"]
            or self._project_serial != session["project_serial"]
            or self._page_serial != session["page_serial"]
            or not (0 <= session["stack_index"] < len(blk.text_transform))
        ):
            self._projective_modal = None
            return None
        return session

    def _projective_center(self, blk: BlockRecord) -> tuple[float, float]:
        try:
            x1, y1, x2, y2 = [float(v) for v in blk.xyxy[:4]]
            return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)
        except Exception:
            return (0.0, 0.0)

    def _apply_projective_transform(
        self, session: dict, transform
    ) -> bool:
        blk = self._find_block(session["bid"])
        if blk is None:
            return False
        index = int(session["stack_index"])
        transforms = list(blk.text_transform.transforms)
        if not (0 <= index < len(transforms)):
            return False
        transforms[index] = transform
        new_stack = TextTransformStack(tuple(transforms))
        if new_stack == blk.text_transform:
            return False
        blk.text_transform = new_stack
        session["latest"] = transform
        self._after_blocks_edited([blk])
        return True

    @Slot(str, float, float, str, result=bool)
    def beginProjectiveModal(
        self,
        mode: str,
        page_x: float,
        page_y: float,
        axis: str = "",
    ) -> bool:
        mode_value = str(mode or "")
        if mode_value not in ("rotate", "scale"):
            return False
        self._projective_modal = None
        blk = self._primary_block()
        if blk is None or not self._directory:
            return False
        index = self._selected_projective_index(blk)
        if index < 0:
            return False
        try:
            transform = blk.text_transform[index]
        except Exception:
            return False
        if str(getattr(transform, "transform_type", "")) != "projective":
            return False
        axis_value = str(axis or "").lower()
        if mode_value == "rotate" and axis_value not in ("x", "y", "z"):
            axis_value = "z"
        if mode_value == "scale" and axis_value not in ("x", "y"):
            axis_value = ""
        center = self._projective_center(blk)
        self._projective_modal = {
            "bid": int(blk.bid),
            "page_name": self._current_page_name(),
            "project_serial": self._project_serial,
            "page_serial": self._page_serial,
            "stack_index": int(index),
            "mode": mode_value,
            "axis": axis_value or None,
            "before": _snapshot_block(blk),
            "initial": transform,
            "latest": transform,
            "center": center,
            "start_mouse": (float(page_x), float(page_y)),
            "current_mouse": (float(page_x), float(page_y)),
            "rotation": 0.0,
        }
        return True

    @Slot(float, float, result=bool)
    def updateProjectiveModal(self, page_x: float, page_y: float) -> bool:
        session = self._projective_modal_valid()
        if session is None:
            return False
        mouse = (float(page_x), float(page_y))
        center = session["center"]
        if session["mode"] == "rotate":
            previous = (
                session["current_mouse"][0] - center[0],
                session["current_mouse"][1] - center[1],
            )
            current = (mouse[0] - center[0], mouse[1] - center[1])
            if (
                math.hypot(previous[0], previous[1]) > 1e-9
                and math.hypot(current[0], current[1]) > 1e-9
            ):
                delta = math.atan2(current[1], current[0]) - math.atan2(
                    previous[1], previous[0]
                )
                delta = (delta + math.pi) % (2.0 * math.pi) - math.pi
                session["rotation"] += math.degrees(delta)
        session["current_mouse"] = mouse
        initial = session["initial"]
        if session["mode"] == "rotate":
            axis = session["axis"] or "z"
            minimum, maximum = (
                (
                    TEXT_TRANSFORM_PROJECTIVE_ROTATION_Z_MIN,
                    TEXT_TRANSFORM_PROJECTIVE_ROTATION_Z_MAX,
                )
                if axis == "z"
                else (
                    TEXT_TRANSFORM_PROJECTIVE_ROTATION_XY_MIN,
                    TEXT_TRANSFORM_PROJECTIVE_ROTATION_XY_MAX,
                )
            )
            value = float(getattr(initial, f"rotation_{axis}", 0.0))
            value += session["rotation"]
            value = max(minimum, min(maximum, value))
            value = round(value, 6)
            if value == 0.0:
                value = 0.0
            transform = initial.with_value(f"rotation_{axis}", value)
        else:
            start_distance = math.hypot(
                session["start_mouse"][0] - center[0],
                session["start_mouse"][1] - center[1],
            )
            current_distance = math.hypot(
                mouse[0] - center[0], mouse[1] - center[1]
            )
            factor = (
                current_distance / start_distance
                if start_distance > 1e-9
                else 1.0
            )
            updates: dict[str, float] = {}
            axis = session["axis"]
            if axis != "y":
                value = max(
                    TEXT_TRANSFORM_SCALE_MIN,
                    min(TEXT_TRANSFORM_SCALE_MAX, initial.horizontal_scale * factor),
                )
                updates["horizontal_scale"] = round(value, 6)
            if axis != "x":
                value = max(
                    TEXT_TRANSFORM_SCALE_MIN,
                    min(TEXT_TRANSFORM_SCALE_MAX, initial.vertical_scale * factor),
                )
                updates["vertical_scale"] = round(value, 6)
            transform = dataclass_replace(initial, **updates)
        session["latest"] = transform
        return self._apply_projective_transform(session, transform)

    @Slot(str, result=bool)
    def constrainProjectiveModal(self, axis: str) -> bool:
        session = self._projective_modal_valid()
        if session is None:
            return False
        key = str(axis or "").lower()
        if session["mode"] == "rotate":
            if key not in ("x", "y", "z"):
                return False
        elif key not in ("x", "y"):
            return False
        session["axis"] = key
        session["rotation"] = 0.0
        session["start_mouse"] = session["current_mouse"]
        session["latest"] = session["initial"]
        self._apply_projective_transform(session, session["initial"])
        return True

    @Slot(bool, result=bool)
    def finishProjectiveModal(self, commit: bool = True) -> bool:
        session = self._projective_modal_valid()
        if session is None:
            self._projective_modal = None
            return False
        blk = self._find_block(session["bid"])
        self._projective_modal = None
        if blk is None:
            return False
        if bool(commit):
            changed = session["latest"] != session["initial"]
            if changed:
                after = _snapshot_block(blk)
                command = _TextCommand(
                    "text",
                    [(session["page_name"], int(session["bid"]), session["before"], after)],
                    label=QCoreApplication.translate("UndoCommand", "Transform"),
                )
                self._push_undo_command(command)
            self._after_blocks_edited([blk])
            return changed
        _restore_block_snapshot(blk, session["before"])
        self._after_blocks_edited([blk])
        return False

    def _selected_projective_index(self, blk: BlockRecord) -> int:
        active = int(self._selected_transform_index)
        transforms = blk.text_transform
        if active >= 0:
            if active >= len(transforms):
                return -1
            transform = transforms[active]
            if str(getattr(transform, "transform_type", "")) == "projective":
                return active
            return -1
        for index, transform in enumerate(transforms):
            if str(getattr(transform, "transform_type", "")) == "projective":
                return index
        return -1

    # ── block bubble / flow shape ────────────────────────────

    @Property(bool, notify=textPanelChanged)
    def selectedBubbleEnabled(self) -> bool:
        blk = self._primary_block()
        return bool(blk is not None and blk.bubble is not None)

    @Slot(bool)
    def setSelectedBubbleEnabled(self, enabled: bool) -> None:
        value = bool(enabled)

        def mutate(blk: BlockRecord) -> bool:
            if value:
                if blk.bubble is not None:
                    return False
                blk.bubble = {}
                return True
            if blk.bubble is None:
                return False
            blk.bubble = None
            return True

        self._apply_selected(mutate)

    @Property("QVariant", notify=textPanelChanged)
    def selectedBubblePayload(self):
        blk = self._primary_block()
        if blk is None or blk.bubble is None:
            return None
        return _json_safe(blk.bubble)

    def _bubble_style(self, blk: BlockRecord) -> BubbleStyle:
        return BubbleStyle.from_payload(blk.bubble or {})

    def _update_bubble_style(self, mutator) -> bool:
        def mutate(blk: BlockRecord) -> bool:
            current = blk.bubble
            style = BubbleStyle.from_payload(current or {})
            region = bubble_region(current)
            new_style, new_region = mutator(style, region)
            payload = bubble_payload_from(new_style.normalized(), new_region)
            if payload == current:
                return False
            blk.bubble = payload
            return True

        return self._apply_selected(mutate)

    @Property(str, notify=textPanelChanged)
    def selectedBubbleShape(self) -> str:
        blk = self._primary_block()
        return self._bubble_style(blk).shape if blk is not None else "rect"

    @Property(float, notify=textPanelChanged)
    def selectedBubbleCorner(self) -> float:
        blk = self._primary_block()
        return float(self._bubble_style(blk).corner) if blk is not None else 0.0

    @Property(str, notify=textPanelChanged)
    def selectedBubbleFill(self) -> str:
        blk = self._primary_block()
        return self._bubble_style(blk).fill if blk is not None else "#ffffff"

    @Property(int, notify=textPanelChanged)
    def selectedBubbleAlpha(self) -> int:
        blk = self._primary_block()
        return int(self._bubble_style(blk).alpha) if blk is not None else 255

    @Property(bool, notify=textPanelChanged)
    def selectedBubbleBorder(self) -> bool:
        blk = self._primary_block()
        return bool(self._bubble_style(blk).border) if blk is not None else False

    @Property(float, notify=textPanelChanged)
    def selectedBubbleBorderWidth(self) -> float:
        blk = self._primary_block()
        return float(self._bubble_style(blk).border_width) if blk is not None else 4.0

    @Property(str, notify=textPanelChanged)
    def selectedBubbleBorderColor(self) -> str:
        blk = self._primary_block()
        return self._bubble_style(blk).border_color if blk is not None else "#000000"

    @Property(bool, notify=textPanelChanged)
    def selectedBubbleTailEnabled(self) -> bool:
        blk = self._primary_block()
        return bool(
            blk is not None and self._bubble_style(blk).tail is not None
        )

    @Property(float, notify=textPanelChanged)
    def selectedBubbleTailAngle(self) -> float:
        blk = self._primary_block()
        tail = self._bubble_style(blk).tail if blk is not None else None
        return float(tail.angle) if tail is not None else 90.0

    @Property(float, notify=textPanelChanged)
    def selectedBubbleTailLength(self) -> float:
        blk = self._primary_block()
        tail = self._bubble_style(blk).tail if blk is not None else None
        return float(tail.length) if tail is not None else 0.35

    @Property(float, notify=textPanelChanged)
    def selectedBubbleTailWidth(self) -> float:
        blk = self._primary_block()
        tail = self._bubble_style(blk).tail if blk is not None else None
        return float(tail.width) if tail is not None else 0.32

    @Property(bool, notify=textPanelChanged)
    def selectedBubbleRegionCustom(self) -> bool:
        blk = self._primary_block()
        return bool(blk is not None and bubble_region(blk.bubble) is not None)

    @Property(float, notify=textPanelChanged)
    def selectedBubbleRegionX(self) -> float:
        blk = self._primary_block()
        rect = bubble_region(blk.bubble) if blk is not None else None
        return float(rect.x()) if rect is not None else 0.0

    @Property(float, notify=textPanelChanged)
    def selectedBubbleRegionY(self) -> float:
        blk = self._primary_block()
        rect = bubble_region(blk.bubble) if blk is not None else None
        return float(rect.y()) if rect is not None else 0.0

    @Property(float, notify=textPanelChanged)
    def selectedBubbleRegionW(self) -> float:
        blk = self._primary_block()
        rect = bubble_region(blk.bubble) if blk is not None else None
        if rect is not None:
            return float(rect.width())
        return float(blk.rect().width()) if blk is not None else 0.0

    @Property(float, notify=textPanelChanged)
    def selectedBubbleRegionH(self) -> float:
        blk = self._primary_block()
        rect = bubble_region(blk.bubble) if blk is not None else None
        if rect is not None:
            return float(rect.height())
        return float(blk.rect().height()) if blk is not None else 0.0

    @Property(bool, notify=textPanelChanged)
    def selectedBubbleHasShape(self) -> bool:
        blk = self._primary_block()
        return bool(blk is not None and blk.bubble_shape is not None)

    @Property(bool, notify=textPanelChanged)
    def selectedBubbleLayout(self) -> bool:
        blk = self._primary_block()
        return bool(blk is not None and blk.bubble_layout)

    @Property("QVariant", notify=textPanelChanged)
    def selectedBubbleShapeData(self):
        blk = self._primary_block()
        if blk is None or blk.bubble_shape is None:
            return None
        return _json_safe(blk.bubble_shape.to_serializable_dict())

    @Slot(str, "QVariant", result=bool)
    def setSelectedBubbleParam(self, name: str, value) -> bool:
        param = re.sub(r"(?<!^)(?=[A-Z])", "_", str(name or "")).lower()
        aliases = {
            "tail_enabled": "tail_enabled",
            "tail_angle": "tail_angle",
            "tail_length": "tail_length",
            "tail_width": "tail_width",
            "border_width": "border_width",
            "border_color": "border_color",
        }
        param = aliases.get(param, param)

        def apply(style: BubbleStyle, region):
            if param == "shape":
                shape = str(value or "rect").strip().lower()
                if shape not in ("rect", "ellipse"):
                    return style, region
                return dataclass_replace(style, shape=shape), region
            if param == "corner":
                return (
                    dataclass_replace(
                        style, corner=max(0.0, _as_float(value, style.corner))
                    ),
                    region,
                )
            if param == "fill":
                rgb = parse_effect_color(value)
                if rgb is None:
                    return style, region
                return dataclass_replace(style, fill=_rgb_hex(rgb)), region
            if param == "alpha":
                alpha = int(round(_as_float(value, style.alpha)))
                return (
                    dataclass_replace(style, alpha=max(0, min(255, alpha))),
                    region,
                )
            if param == "border":
                return dataclass_replace(style, border=bool(value)), region
            if param == "border_width":
                return (
                    dataclass_replace(
                        style,
                        border_width=max(
                            0.0, _as_float(value, style.border_width)
                        ),
                    ),
                    region,
                )
            if param == "border_color":
                rgb = parse_effect_color(value)
                if rgb is None:
                    return style, region
                return dataclass_replace(style, border_color=_rgb_hex(rgb)), region
            tail = style.tail
            if param == "tail_enabled":
                tail = tail or BubbleTail() if bool(value) else None
                return dataclass_replace(style, tail=tail), region
            if param in ("tail_angle", "tail_length", "tail_width"):
                if tail is None:
                    tail = BubbleTail()
                if param == "tail_angle":
                    tail = dataclass_replace(
                        tail, angle=_as_float(value, tail.angle) % 360.0
                    )
                elif param == "tail_length":
                    tail = dataclass_replace(
                        tail,
                        length=max(0.0, min(2.0, _as_float(value, tail.length))),
                    )
                else:
                    tail = dataclass_replace(
                        tail,
                        width=max(0.02, min(1.0, _as_float(value, tail.width))),
                    )
                return (
                    dataclass_replace(style, tail=tail.normalized()),
                    region,
                )
            return style, region

        return self._update_bubble_style(apply)

    @Slot(bool, float, float, float, float, result=bool)
    def setSelectedBubbleRegion(
        self, custom: bool, x: float, y: float, width: float, height: float
    ) -> bool:
        is_custom = bool(custom)
        rx = _as_float(x)
        ry = _as_float(y)
        rw = _as_float(width)
        rh = _as_float(height)

        def mutate(blk: BlockRecord) -> bool:
            if blk.bubble is None:
                return False
            payload = copy.deepcopy(blk.bubble)
            if is_custom:
                if rw < 1.0 or rh < 1.0:
                    return False
                payload["region"] = [
                    round(rx, 2), round(ry, 2), round(rw, 2), round(rh, 2)
                ]
            else:
                if "region" not in payload:
                    return False
                payload.pop("region", None)
            normalized = normalize_bubble_payload(payload)
            if normalized == blk.bubble:
                return False
            blk.bubble = normalized
            return True

        return self._apply_selected(mutate)

    @Slot(result=bool)
    def createSelectedBubbleOutline(self) -> bool:
        def mutate(blk: BlockRecord) -> bool:
            if blk.bubble_shape is not None:
                return False
            rect = blk.rect()
            if rect.width() < 1.0 or rect.height() < 1.0:
                return False
            blk.bubble_shape = BubbleShape.rectangle(
                (rect.x(), rect.y(), rect.width(), rect.height())
            )
            return True

        return self._apply_selected(mutate)

    @Slot(bool, result=bool)
    def setSelectedBubbleConstraint(self, enabled: bool) -> bool:
        value = bool(enabled)
        if not value:
            self._reset_bubble_edit()

        def mutate(blk: BlockRecord) -> bool:
            changed = False
            if value and blk.bubble_shape is None:
                rect = blk.rect()
                if rect.width() < 1.0 or rect.height() < 1.0:
                    return False
                blk.bubble_shape = BubbleShape.rectangle(
                    (rect.x(), rect.y(), rect.width(), rect.height())
                )
                changed = True
            if blk.bubble_layout != value:
                blk.bubble_layout = value
                changed = True
            return changed

        return self._apply_selected(mutate)

    @Slot(bool, result=bool)
    def setSelectedBubbleLayout(self, enabled: bool) -> bool:
        value = bool(enabled)
        if not value:
            self._reset_bubble_edit()

        def mutate(blk: BlockRecord) -> bool:
            if value and blk.bubble_shape is None:
                return False
            if blk.bubble_layout == value:
                return False
            blk.bubble_layout = value
            return True

        return self._apply_selected(mutate)

    @Slot(result=bool)
    def clearSelectedBubbleShape(self) -> bool:
        self._reset_bubble_edit()

        def mutate(blk: BlockRecord) -> bool:
            if blk.bubble_shape is None and not blk.bubble_layout and blk.bubble_group is None:
                return False
            blk.bubble_shape = None
            blk.bubble_layout = False
            blk.bubble_group = None
            return True

        return self._apply_selected(mutate)

    # ── direct bubble anchor / tangent editing ────────────────

    def _bubble_block(self) -> BlockRecord | None:
        if len(self._selected) != 1:
            return None
        if (
            not self._text_edit_mode
            or self._paint_mode
            or self._redetect_mode
            or self._align_mode
            or self._color_sample_mode
            or self._inline_editing
            or self._inpaint_busy
        ):
            return None
        blk = self._primary_block()
        if blk is None or blk.bubble_shape is None or not blk.bubble_layout:
            return None
        if self._selected_grid_index(blk) >= 0:
            return None
        return blk

    @staticmethod
    def _bubble_rect(blk: BlockRecord) -> tuple[float, float, float, float]:
        rect = blk.rect()
        return (rect.x(), rect.y(), rect.width(), rect.height())

    def _bubble_selected_indices(self, blk: BlockRecord | None) -> set[int]:
        if blk is None or blk.bubble_shape is None:
            self._bubble_anchor_selection.clear()
            return set()
        self._bubble_anchor_selection.intersection_update(
            range(len(blk.bubble_shape.nodes))
        )
        return set(self._bubble_anchor_selection)

    def _bubble_state_from_nodes(
        self, nodes: list[list[float]], session: dict
    ):
        result = bubble_geom.state_from_nodes(
            nodes, session["rect"], session["angle"]
        )
        if result is None:
            return None
        frame, normalized = result
        try:
            shape = BubbleShape(frame, normalized)
        except ValueError:
            return None
        return shape, True, frame

    def _bubble_apply_shape(self, blk: BlockRecord, shape, frame) -> None:
        blk.bubble_shape = shape
        blk.bubble_layout = True
        x, y, width, height = frame
        blk.xyxy = [x, y, x + width, y + height]

    @staticmethod
    def _bubble_restore_session(blk: BlockRecord, session: dict) -> None:
        _restore_block_snapshot(blk, session["before_snapshot"])
        blk.xyxy = list(session["before_xyxy"])

    def _bubble_notify_preview(self, blk: BlockRecord, *, shape_changed: bool) -> None:
        if shape_changed:
            self._invalidate_text_texture()
        self._blocks_model.notify_block(blk)
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        self.textPanelChanged.emit()
        self.bubbleEditChanged.emit()

    def _bubble_capture(self, blk: BlockRecord | None) -> dict | None:
        if blk is None or blk.bubble_shape is None or not blk.bubble_layout:
            return None
        rect = self._bubble_rect(blk)
        before_shape = blk.bubble_shape
        before_state = (before_shape, True, rect)
        return {
            "page_name": self._current_page_name(),
            "bid": blk.bid,
            "before_snapshot": _snapshot_block(blk),
            "before_xyxy": list(blk.xyxy[:4]),
            "rect": rect,
            "angle": float(blk.angle or 0.0),
            "nodes": bubble_geom.expand_nodes(
                before_shape.nodes, rect[2], rect[3]
            ),
            "before_state": before_state,
            "after": before_state,
        }

    def _bubble_commit_session(self, blk: BlockRecord, session: dict) -> bool:
        before_snapshot = session["before_snapshot"]
        after_snapshot = _snapshot_block(blk)
        before_xyxy = session["before_xyxy"]
        after_xyxy = [float(v) for v in blk.xyxy[:4]]
        entries: list[tuple[str, int, dict, dict]] = []
        if before_snapshot != after_snapshot:
            entries.append(
                (session["page_name"], session["bid"], before_snapshot, after_snapshot)
            )
        geometry: list[tuple[str, int, list[float], list[float]]] = []
        if any(abs(a - b) > 1e-9 for a, b in zip(before_xyxy, after_xyxy)):
            geometry.append(
                (session["page_name"], session["bid"], before_xyxy, after_xyxy)
            )
        if not entries and not geometry:
            return False
        self._push_undo_command(
            _TextCommand(
                "bubble",
                entries,
                geometry=geometry,
                label=QCoreApplication.translate("UndoCommand", "Bubble Shape"),
            )
        )
        self._after_blocks_edited([blk])
        return True

    def _bubble_commit_nodes(
        self, blk: BlockRecord, session: dict, nodes: list[list[float]]
    ) -> bool:
        if nodes == session["nodes"]:
            return False
        state = self._bubble_state_from_nodes(nodes, session)
        if state is None:
            return False
        session["after"] = state
        shape, _enabled, frame = state
        self._bubble_apply_shape(blk, shape, frame)
        return self._bubble_commit_session(blk, session)

    def _bubble_cancel_drag(self, *, notify: bool = True) -> bool:
        session = self._bubble_drag
        if session is None:
            return False
        self._bubble_drag = None
        blk = self._find_block(session["bid"])
        if blk is not None:
            snapshot = session["before_snapshot"]
            diverged = (
                blk.bubble_shape != snapshot.get("bubble_shape")
                or blk.bubble_layout != snapshot.get("bubble_layout")
                or abs(float(blk.angle or 0.0) - float(snapshot.get("angle", 0.0))) > 1e-9
                or list(blk.xyxy[:4]) != session["before_xyxy"]
            )
            self._bubble_restore_session(blk, session)
            if notify and diverged:
                self._bubble_notify_preview(blk, shape_changed=True)
        return True

    def _bubble_cancel_rotation(self, *, notify: bool = True) -> bool:
        session = self._bubble_rotation
        if session is None:
            return False
        self._bubble_rotation = None
        blk = self._find_block(session["bid"])
        if blk is not None:
            original = float(session["original_angle"])
            diverged = abs(float(blk.angle or 0.0) - original) > 1e-9
            blk.angle = original
            if notify and diverged:
                self._bubble_notify_preview(blk, shape_changed=False)
        return True

    def _reset_bubble_edit(self) -> None:
        self._reset_grid_drag()
        had_drag = self._bubble_drag is not None
        had_rotation = self._bubble_rotation is not None
        had_focus = bool(self._bubble_focus or self._bubble_anchor_selection)
        if had_drag:
            self._bubble_cancel_drag(notify=True)
        if had_rotation:
            self._bubble_cancel_rotation(notify=True)
        self._bubble_anchor_selection.clear()
        self._bubble_focus = False
        if had_drag or had_rotation or had_focus:
            self.bubbleEditChanged.emit()

    def _bubble_select_anchor(
        self, blk: BlockRecord, index: int, extend: bool
    ) -> None:
        count = len(blk.bubble_shape.nodes)
        if not 0 <= index < count:
            return
        if extend:
            self._bubble_anchor_selection.symmetric_difference_update({index})
        elif index not in self._bubble_anchor_selection:
            self._bubble_anchor_selection = {index}
        self._bubble_focus = True

    @Property("QVariantList", notify=bubbleEditChanged)
    def selectedBubbleAnchors(self) -> list[int]:
        blk = self._bubble_block()
        if blk is None:
            return []
        return sorted(self._bubble_selected_indices(blk))

    @Property("QVariant", notify=bubbleEditChanged)
    def selectedBubbleEditData(self):
        blk = self._bubble_block()
        if blk is None or blk.bubble_shape is None:
            return None
        rect = self._bubble_rect(blk)
        angle = float(blk.angle or 0.0)
        shape = blk.bubble_shape
        selected = self._bubble_selected_indices(blk)
        anchors: list[list[float]] = []
        in_handles: list[list[float]] = []
        out_handles: list[list[float]] = []
        in_visible: list[bool] = []
        out_visible: list[bool] = []
        selected_flags: list[bool] = []
        width, height = rect[2], rect[3]
        for index, node in enumerate(shape.nodes):
            local = (
                node[0] * width,
                node[1] * height,
                node[2] * width,
                node[3] * height,
                node[4] * width,
                node[5] * height,
            )
            anchor_x, anchor_y = bubble_geom.local_to_page(
                rect, angle, local[0], local[1]
            )
            in_x, in_y = bubble_geom.local_to_page(rect, angle, local[2], local[3])
            out_x, out_y = bubble_geom.local_to_page(rect, angle, local[4], local[5])
            anchors.append([anchor_x, anchor_y])
            in_handles.append([in_x, in_y])
            out_handles.append([out_x, out_y])
            is_selected = index in selected
            selected_flags.append(is_selected)
            in_visible.append(bool(is_selected and node[2:4] != node[:2]))
            out_visible.append(bool(is_selected and node[4:6] != node[:2]))
        base_x, base_y = bubble_geom.top_center_base(
            bubble_geom.expand_nodes(shape.nodes, width, height)
        )
        base_page = bubble_geom.local_to_page(rect, angle, base_x, base_y)
        return {
            "active": True,
            "blockId": blk.bid,
            "angle": angle,
            "nodeCount": len(shape.nodes),
            "selected": sorted(selected),
            "selectedFlags": selected_flags,
            "anchors": anchors,
            "inHandles": in_handles,
            "outHandles": out_handles,
            "inVisible": in_visible,
            "outVisible": out_visible,
            "rotationBase": [base_page[0], base_page[1]],
            "dragging": self._bubble_drag is not None,
            "rotating": self._bubble_rotation is not None,
            "canAddAnchor": len(shape.nodes) < 64,
            "canDeleteSelected": bool(selected)
            and len(shape.nodes) - len(selected) >= 3,
        }

    def _bubble_clear_text_focus(self) -> None:
        window = self._window
        if window is None:
            return
        try:
            focus = window.activeFocusItem()
        except Exception:
            return
        if focus is None:
            return
        try:
            cls = focus.metaObject().className()
        except Exception:
            cls = type(focus).__name__
        if not any(
            token in cls
            for token in ("TextInput", "TextEdit", "TextField", "TextArea")
        ):
            return
        try:
            focus.setFocus(False)
        except Exception:
            try:
                focus.clearFocus()
            except Exception:
                pass

    @Slot(int, bool)
    def bubbleEditSelectAnchor(self, index: int, extend: bool) -> None:
        self._bubble_clear_text_focus()
        blk = self._bubble_block()
        if blk is None:
            return
        self._bubble_selected_indices(blk)
        self._bubble_select_anchor(blk, int(index), bool(extend))
        self.bubbleEditChanged.emit()

    @Slot()
    def bubbleEditClearSelection(self) -> None:
        blk = self._bubble_block()
        if blk is None:
            return
        if not self._bubble_anchor_selection and self._bubble_focus:
            return
        self._bubble_anchor_selection.clear()
        self._bubble_focus = True
        self.bubbleEditChanged.emit()

    @Slot(int, int, float, float, bool, bool, result=bool)
    def bubbleEditPress(
        self,
        index: int,
        part: int,
        page_x: float,
        page_y: float,
        shift: bool,
        alt: bool,
    ) -> bool:
        self._bubble_clear_text_focus()
        blk = self._bubble_block()
        if blk is None:
            return False
        index = int(index)
        part = int(part)
        if part not in (0, 1, 2) or not 0 <= index < len(blk.bubble_shape.nodes):
            return False
        self._bubble_cancel_drag(notify=True)
        self._bubble_cancel_rotation(notify=True)
        self._bubble_selected_indices(blk)
        self._bubble_select_anchor(blk, index, bool(part == 0 and shift))
        if part == 0 and index not in self._bubble_anchor_selection:
            self.bubbleEditChanged.emit()
            return False
        session = self._bubble_capture(blk)
        if session is None:
            return False
        local_x, local_y = bubble_geom.page_to_local(
            session["rect"], session["angle"], float(page_x), float(page_y)
        )
        session.update(
            {
                "drag_index": index,
                "drag_part": part,
                "drag_start": (local_x, local_y),
                "pull_handles": bool(part == 0 and alt),
                "smooth": bool(
                    bubble_geom.is_smooth(blk.bubble_shape.nodes[index])
                ),
            }
        )
        self._bubble_drag = session
        self._bubble_focus = True
        self.bubbleEditChanged.emit()
        return True

    @Slot(float, float, bool, bool, result=bool)
    def bubbleEditMove(
        self, page_x: float, page_y: float, shift: bool, alt: bool
    ) -> bool:
        session = self._bubble_drag
        if session is None:
            return False
        blk = self._find_block(session["bid"])
        if blk is None:
            return False
        local_x, local_y = bubble_geom.page_to_local(
            session["rect"], session["angle"], float(page_x), float(page_y)
        )
        delta = (
            local_x - session["drag_start"][0],
            local_y - session["drag_start"][1],
        )
        if session["drag_part"] == 0:
            nodes = bubble_geom.drag_anchors(
                session["nodes"],
                self._bubble_selected_indices(blk),
                delta,
                bool(shift),
            )
        else:
            nodes = bubble_geom.drag_handle(
                session["nodes"],
                session["drag_index"],
                session["drag_part"],
                delta,
                shift=bool(shift),
                pull_handles=bool(session["pull_handles"]),
                smooth=bool(session["smooth"]),
                alt=bool(alt),
            )
        if nodes == session["nodes"]:
            state = session["before_state"]
        else:
            state = self._bubble_state_from_nodes(nodes, session)
        if state is None or state == session["after"]:
            return False
        session["after"] = state
        shape, _enabled, frame = state
        self._bubble_apply_shape(blk, shape, frame)
        self._bubble_notify_preview(blk, shape_changed=True)
        return True

    @Slot(result=bool)
    def bubbleEditRelease(self) -> bool:
        session = self._bubble_drag
        if session is None:
            return False
        self._bubble_drag = None
        blk = self._find_block(session["bid"])
        committed = False
        if blk is not None:
            if session["after"] == session["before_state"]:
                snapshot = session["before_snapshot"]
                diverged = (
                    blk.bubble_shape != snapshot.get("bubble_shape")
                    or blk.bubble_layout != snapshot.get("bubble_layout")
                    or abs(float(blk.angle or 0.0) - float(snapshot.get("angle", 0.0))) > 1e-9
                    or list(blk.xyxy[:4]) != session["before_xyxy"]
                )
                if diverged:
                    self._bubble_restore_session(blk, session)
                    self._bubble_notify_preview(blk, shape_changed=True)
            else:
                committed = self._bubble_commit_session(blk, session)
        self.bubbleEditChanged.emit()
        return committed

    @Slot(result=bool)
    def bubbleEditCancel(self) -> bool:
        changed = False
        if self._bubble_drag is not None:
            changed = self._bubble_cancel_drag(notify=True) or changed
        if self._bubble_rotation is not None:
            changed = self._bubble_cancel_rotation(notify=True) or changed
        if changed:
            self.bubbleEditChanged.emit()
        return changed

    @Slot(int, result=bool)
    def bubbleEditDoubleClickAnchor(self, index: int) -> bool:
        self._bubble_clear_text_focus()
        blk = self._bubble_block()
        if blk is None:
            return False
        index = int(index)
        if not 0 <= index < len(blk.bubble_shape.nodes):
            return False
        self._bubble_cancel_drag(notify=True)
        self._bubble_selected_indices(blk)
        self._bubble_select_anchor(blk, index, False)
        smooth = not bubble_geom.is_smooth(blk.bubble_shape.nodes[index])
        session = self._bubble_capture(blk)
        if session is None:
            return False
        selected = self._bubble_selected_indices(blk)
        nodes = bubble_geom.convert_nodes(session["nodes"], selected, bool(smooth))
        return self._bubble_commit_nodes(blk, session, nodes)

    @Slot(bool, result=bool)
    def bubbleEditConvertSelected(self, smooth: bool) -> bool:
        self._bubble_clear_text_focus()
        blk = self._bubble_block()
        if blk is None:
            return False
        self._bubble_cancel_drag(notify=True)
        selected = self._bubble_selected_indices(blk)
        if not selected:
            return False
        session = self._bubble_capture(blk)
        if session is None:
            return False
        nodes = bubble_geom.convert_nodes(session["nodes"], selected, bool(smooth))
        return self._bubble_commit_nodes(blk, session, nodes)

    @Slot(result=bool)
    def bubbleEditDeleteSelected(self) -> bool:
        self._bubble_clear_text_focus()
        blk = self._bubble_block()
        if blk is None:
            return False
        self._bubble_cancel_drag(notify=True)
        session = self._bubble_capture(blk)
        if session is None:
            return False
        selected = self._bubble_selected_indices(blk)
        if not selected:
            return False
        nodes = bubble_geom.delete_nodes(session["nodes"], selected)
        if len(nodes) < 3 or len(nodes) == len(session["nodes"]):
            return False
        self._bubble_anchor_selection.clear()
        return self._bubble_commit_nodes(blk, session, nodes)

    @Slot(float, float, result=bool)
    def bubbleEditInsertAt(self, page_x: float, page_y: float) -> bool:
        self._bubble_clear_text_focus()
        blk = self._bubble_block()
        if blk is None or blk.bubble_shape is None:
            return False
        if len(blk.bubble_shape.nodes) >= 64:
            return False
        self._bubble_cancel_drag(notify=True)
        session = self._bubble_capture(blk)
        if session is None:
            return False
        local_x, local_y = bubble_geom.page_to_local(
            session["rect"], session["angle"], float(page_x), float(page_y)
        )
        index, t, _distance = bubble_geom.insert_anchor_params(
            session["nodes"], (local_x, local_y)
        )
        t = max(1e-6, min(1.0 - 1e-6, float(t)))
        try:
            split_nodes = bubble_geom.split_segment(
                blk.bubble_shape.nodes, index, t
            )
            new_shape = BubbleShape(
                blk.bubble_shape.frame,
                tuple(tuple(node) for node in split_nodes),
            )
        except ValueError:
            return False
        session["after"] = (new_shape, True, session["rect"])
        blk.bubble_shape = new_shape
        blk.bubble_layout = True
        self._bubble_anchor_selection = {index + 1}
        self._bubble_focus = True
        self._bubble_commit_session(blk, session)
        self.bubbleEditChanged.emit()
        return True

    @Slot(float, float, float, result=bool)
    def bubbleEditCurveHit(self, page_x: float, page_y: float, tolerance: float) -> bool:
        blk = self._bubble_block()
        if blk is None or blk.bubble_shape is None:
            return False
        rect = self._bubble_rect(blk)
        angle = float(blk.angle or 0.0)
        local_x, local_y = bubble_geom.page_to_local(
            rect, angle, float(page_x), float(page_y)
        )
        nodes = bubble_geom.expand_nodes(blk.bubble_shape.nodes, rect[2], rect[3])
        _index, _t, distance_sq = bubble_geom.insert_anchor_params(
            nodes, (local_x, local_y)
        )
        limit = max(0.0, float(tolerance))
        return distance_sq <= limit * limit

    @Slot(float, float, float, result=bool)
    def bubbleEditDoubleClickCurve(
        self, page_x: float, page_y: float, tolerance: float
    ) -> bool:
        if not self.bubbleEditCurveHit(page_x, page_y, tolerance):
            return False
        return self.bubbleEditInsertAt(page_x, page_y)

    def _bubble_move_selected(self, dx: float, dy: float, step: int) -> bool:
        blk = self._bubble_block()
        if blk is None:
            return False
        selected = self._bubble_selected_indices(blk)
        if not selected:
            return False
        self._bubble_cancel_drag(notify=True)
        session = self._bubble_capture(blk)
        if session is None:
            return False
        nodes = bubble_geom.drag_anchors(
            session["nodes"], selected, (dx * step, dy * step), False
        )
        if nodes == session["nodes"]:
            return False
        return self._bubble_commit_nodes(blk, session, nodes)

    @Slot(float, float, result=bool)
    def bubbleEditRotationPress(self, page_x: float, page_y: float) -> bool:
        self._bubble_clear_text_focus()
        blk = self._bubble_block()
        if blk is None:
            return False
        self._bubble_cancel_drag(notify=True)
        self._bubble_cancel_rotation(notify=True)
        rect = self._bubble_rect(blk)
        center = (rect[0] + rect[2] / 2.0, rect[1] + rect[3] / 2.0)
        original = float(blk.angle or 0.0)
        start = bubble_geom.pointer_angle_degrees(
            center, (float(page_x), float(page_y))
        )
        self._bubble_rotation = {
            "page_name": self._current_page_name(),
            "bid": blk.bid,
            "center": center,
            "original_angle": original,
            "start_angle": start,
            "before_snapshot": _snapshot_block(blk),
            "before_xyxy": list(blk.xyxy[:4]),
        }
        self._bubble_focus = True
        self.bubbleEditChanged.emit()
        return True

    @Slot(float, float, result=bool)
    def bubbleEditRotationMove(self, page_x: float, page_y: float) -> bool:
        session = self._bubble_rotation
        if session is None:
            return False
        blk = self._find_block(session["bid"])
        if blk is None:
            return False
        pointer = bubble_geom.pointer_angle_degrees(
            session["center"], (float(page_x), float(page_y))
        )
        current = float(blk.angle or 0.0)
        preview = bubble_geom.rotation_preview_angle(
            float(session["original_angle"]),
            float(session["start_angle"]),
            pointer,
            current,
        )
        if abs(preview - current) < 1e-9:
            return False
        blk.angle = float(preview)
        self._blocks_model.notify_block(blk)
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        self.textPanelChanged.emit()
        self.bubbleEditChanged.emit()
        return True

    @Slot(result=bool)
    def bubbleEditRotationRelease(self) -> bool:
        session = self._bubble_rotation
        if session is None:
            return False
        self._bubble_rotation = None
        blk = self._find_block(session["bid"])
        committed = False
        if blk is not None:
            original = float(session["original_angle"])
            current = float(blk.angle or 0.0)
            changed = not math.isclose(
                math.remainder(current - original, 360.0), 0.0, abs_tol=1e-9
            )
            if changed:
                after_snapshot = _snapshot_block(blk)
                entries = [
                    (
                        session["page_name"],
                        session["bid"],
                        session["before_snapshot"],
                        after_snapshot,
                    )
                ]
                self._push_undo_command(
                    _TextCommand(
                        "bubble",
                        entries,
                        label=QCoreApplication.translate("UndoCommand", "Rotate"),
                    )
                )
                self._after_blocks_edited([blk])
                committed = True
            else:
                blk.angle = original
                self._blocks_model.notify_block(blk)
                self.blocksChanged.emit()
                self.repaintRequested.emit()
                self.textPanelChanged.emit()
        self.bubbleEditChanged.emit()
        return committed

    def _bubble_key_context(self, watched):
        blk = self._bubble_block()
        if blk is None:
            return None
        if self._focused_text_input(watched):
            return None
        if not self._watched_in_main(watched):
            return None
        if self._bubble_drag is None and self._bubble_rotation is None:
            if not self._bubble_focus and not self._bubble_anchor_selection:
                return None
        return blk

    def _bubble_handle_shortcut_override(self, watched, event) -> bool:
        blk = self._bubble_key_context(watched)
        if blk is None:
            return False
        if self._bubble_drag is not None or self._bubble_rotation is not None:
            event.accept()
            return True
        key = self._event_key_value(event.key())
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if key in (
            self._event_key_value(Qt.Key.Key_Escape),
            self._event_key_value(Qt.Key.Key_Delete),
            self._event_key_value(Qt.Key.Key_Backspace),
        ):
            event.accept()
            return True
        if key == self._event_key_value(Qt.Key.Key_A) and ctrl:
            event.accept()
            return True
        if key in (
            self._event_key_value(Qt.Key.Key_Left),
            self._event_key_value(Qt.Key.Key_Right),
            self._event_key_value(Qt.Key.Key_Up),
            self._event_key_value(Qt.Key.Key_Down),
        ) and self._bubble_selected_indices(blk):
            event.accept()
            return True
        return False

    def _bubble_handle_keypress(self, watched, event) -> bool:
        blk = self._bubble_key_context(watched)
        if blk is None:
            return False
        key = self._event_key_value(event.key())
        mods = event.modifiers()
        if self._bubble_drag is not None or self._bubble_rotation is not None:
            if key == self._event_key_value(Qt.Key.Key_Escape):
                self.bubbleEditCancel()
            event.accept()
            return True
        if key == self._event_key_value(Qt.Key.Key_Escape):
            self._bubble_anchor_selection.clear()
            self._bubble_focus = False
            self.bubbleEditChanged.emit()
            event.accept()
            return True
        if key in (
            self._event_key_value(Qt.Key.Key_Delete),
            self._event_key_value(Qt.Key.Key_Backspace),
        ):
            if self._bubble_anchor_selection:
                self.bubbleEditDeleteSelected()
            event.accept()
            return True
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if key == self._event_key_value(Qt.Key.Key_A) and ctrl:
            self._bubble_anchor_selection = set(
                range(len(blk.bubble_shape.nodes))
            )
            self._bubble_focus = True
            self.bubbleEditChanged.emit()
            event.accept()
            return True
        directions = {
            self._event_key_value(Qt.Key.Key_Left): (-1, 0),
            self._event_key_value(Qt.Key.Key_Right): (1, 0),
            self._event_key_value(Qt.Key.Key_Up): (0, -1),
            self._event_key_value(Qt.Key.Key_Down): (0, 1),
        }
        if key in directions and self._bubble_anchor_selection:
            dx, dy = directions[key]
            step = (
                10
                if bool(mods & Qt.KeyboardModifier.ShiftModifier)
                else 1
            )
            self._bubble_move_selected(dx, dy, step)
            event.accept()
            return True
        return False

    # ── drawing panel state ───────────────────────────────────

    @Property(str, notify=drawingStateChanged)
    def drawingTool(self) -> str:
        return self._drawing_tool

    @Slot(str)
    def setDrawingTool(self, tool: str) -> None:
        if self._inpaint_busy_block():
            return
        value = str(tool or "hand")
        if value not in ("hand", "inpaint", "pen", "rect", "shape", "ai", "eraser"):
            value = "hand"
        if value == self._drawing_tool:
            return
        self._clear_inpaint_confirm()
        self._drawing_tool = value
        if value != "inpaint" or self._brush_shape != "magicwand":
            self.clearMagicWandPreview()
        if value != "rect":
            self._clear_staged_rect()
        try:
            # 2/3 are the fork's legacy AI/Rect values; pen/shape use the next
            # free slots so existing saved configs keep their tool.
            pcfg.drawpanel.current_tool = {
                "hand": 0,
                "inpaint": 1,
                "eraser": 1,
                "ai": 2,
                "rect": 3,
                "pen": 5,
                "shape": 6,
            }.get(value, 0)
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    @Property(int, notify=drawingStateChanged)
    def maskOpacity(self) -> int:
        return self._mask_opacity

    @Slot(int)
    def setMaskOpacity(self, opacity: int) -> None:
        value = max(0, min(100, int(opacity)))
        if value == self._mask_opacity:
            return
        self._mask_opacity = value
        try:
            pcfg.mask_transparency = value / 100.0
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()
        self.repaintRequested.emit()

    @Property(str, notify=drawingStateChanged)
    def maskColor(self) -> str:
        return self._mask_color

    @Slot("QVariant")
    def setMaskColor(self, color) -> None:
        parsed = _parse_color_value(color)
        if parsed is None:
            return
        value = _rgb_hex(parsed)
        if value == self._mask_color:
            return
        self._mask_color = value
        self._mask_revision += 1
        self.drawingStateChanged.emit()
        self.maskChanged.emit()

    @Property(float, notify=drawingStateChanged)
    def brushSize(self) -> float:
        return self._brush_size

    @Slot(float)
    def setBrushSize(self, size: float) -> None:
        if self._inpaint_busy_block():
            return
        value = max(1.0, min(1000.0, float(size)))
        if abs(value - self._brush_size) < 0.01:
            return
        self._clear_inpaint_confirm()
        self._brush_size = value
        try:
            pcfg.drawpanel.inpainter_width = value
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    @Property(str, notify=drawingStateChanged)
    def brushShape(self) -> str:
        return self._brush_shape

    @Slot(str)
    def setBrushShape(self, shape: str) -> None:
        if self._inpaint_busy_block():
            return
        value = str(shape or "circle").lower()
        if value in ("rect", "rectangle", "square"):
            value = "rect"
        elif value in ("magicwand", "magic_wand", "wand"):
            value = "magicwand"
        else:
            value = "circle"
        if value == self._brush_shape:
            return
        self._clear_inpaint_confirm()
        self._brush_shape = value
        if value != "magicwand":
            self.clearMagicWandPreview()
        try:
            pcfg.drawpanel.inpainter_shape = {
                "circle": 0,
                "rect": 1,
                "magicwand": 2,
            }[value]
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    @Property(int, notify=drawingStateChanged)
    def wandTolerance(self) -> int:
        return self._wand_tolerance

    @Slot(int)
    def setWandTolerance(self, value: int) -> None:
        if self._inpaint_busy_block():
            return
        v = max(0, min(255, int(value)))
        if v == self._wand_tolerance:
            return
        self._clear_inpaint_confirm()
        self._wand_tolerance = v
        try:
            pcfg.drawpanel.magicwand_tolerance = v
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
        self.clearMagicWandPreview()
        self.drawingStateChanged.emit()

    @Property(int, notify=drawingStateChanged)
    def wandRange(self) -> int:
        return self._wand_range

    @Slot(int)
    def setWandRange(self, value: int) -> None:
        if self._inpaint_busy_block():
            return
        v = max(-50, min(50, int(value)))
        if v == self._wand_range:
            return
        self._clear_inpaint_confirm()
        self._wand_range = v
        try:
            pcfg.drawpanel.magicwand_range = v
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
        self.clearMagicWandPreview()
        self.drawingStateChanged.emit()

    @Property(int, notify=drawingStateChanged)
    def wandFillMode(self) -> int:
        return self._wand_fill_mode

    @Slot(int)
    def setWandFillMode(self, value: int) -> None:
        if self._inpaint_busy_block():
            return
        v = max(0, min(2, int(value)))
        if v == self._wand_fill_mode:
            return
        self._clear_inpaint_confirm()
        self._wand_fill_mode = v
        try:
            pcfg.drawpanel.magicwand_fill_mode = v
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
        self.clearMagicWandPreview()
        self.drawingStateChanged.emit()

    @Property(int, notify=maskChanged)
    def maskRevision(self) -> int:
        return self._mask_revision

    @Property(str, notify=magicWandPreviewChanged)
    def magicWandPreviewUrl(self) -> str:
        if self._wand_preview_image is None or self._wand_preview_image.isNull():
            return ""
        return f"image://mask/wand/{self._wand_preview_revision}"

    @Property("QVariantList", notify=magicWandPreviewChanged)
    def magicWandPreviewRect(self) -> list[float]:
        return [float(value) for value in self._wand_preview_rect]

    def magic_wand_preview_image(self) -> QImage | None:
        image = self._wand_preview_image
        if image is None or image.isNull():
            return None
        return image

    @Slot(float, float, result=bool)
    def updateMagicWandPreview(self, x: float, y: float) -> bool:
        import numpy as np

        if not (self._pages and 0 <= self._page_index < len(self._pages)):
            self.clearMagicWandPreview()
            return False
        page = self._pages[self._page_index]
        base_path = Path(page.base_path or page.original_path)
        try:
            base_digest = (str(base_path), base_path.stat().st_mtime_ns)
        except OSError:
            base_digest = (str(base_path), 0)
        seed = (
            page.name,
            self._project_serial,
            self._page_serial,
            base_digest,
            int(round(float(x))),
            int(round(float(y))),
            self._wand_tolerance,
            self._wand_range,
            self._wand_fill_mode,
        )
        if seed == self._wand_preview_seed:
            return self._wand_preview_image is not None
        base_image = self._read_image_auto(base_path)
        if base_image.isNull():
            self.clearMagicWandPreview()
            return False
        base_array = self._qimage_rgba_array(base_image)
        if base_array is None:
            self.clearMagicWandPreview()
            return False
        height, width = base_array.shape[:2]
        seed_x = int(round(float(x)))
        seed_y = int(round(float(y)))
        if not (0 <= seed_x < width and 0 <= seed_y < height):
            self.clearMagicWandPreview()
            return False
        try:
            from utils.imgproc_utils import magic_wand_mask
        except Exception:
            return False
        mask = magic_wand_mask(
            base_array,
            (seed_x, seed_y),
            self._wand_tolerance,
            self._wand_range,
            self._wand_fill_mode,
        )
        if mask is None or mask.size == 0 or int(mask.max()) == 0:
            self._wand_preview_seed = seed
            self._wand_preview_image = None
            self._wand_preview_rect = []
            self._wand_preview_revision += 1
            self.magicWandPreviewChanged.emit()
            return False
        ys, xs = np.nonzero(mask)
        if xs.size == 0:
            return False
        x1 = int(xs.min())
        y1 = int(ys.min())
        x2 = int(xs.max()) + 1
        y2 = int(ys.max()) + 1
        crop = mask[y1:y2, x1:x2]
        rgba = np.zeros((y2 - y1, x2 - x1, 4), dtype=np.uint8)
        rgba[crop > 0] = (150, 210, 255, 96)
        overlay = self._array_to_rgba_qimage(rgba)
        if overlay.isNull():
            return False
        self._wand_preview_seed = seed
        self._wand_preview_image = overlay
        self._wand_preview_rect = [
            float(x1),
            float(y1),
            float(x2 - x1),
            float(y2 - y1),
        ]
        self._wand_preview_revision += 1
        self.magicWandPreviewChanged.emit()
        return True

    @Slot()
    def clearMagicWandPreview(self) -> None:
        if (
            self._wand_preview_seed is None
            and self._wand_preview_image is None
            and not self._wand_preview_rect
        ):
            return
        self._wand_preview_seed = None
        self._wand_preview_image = None
        self._wand_preview_rect = []
        self._wand_preview_revision += 1
        self.magicWandPreviewChanged.emit()

    # ── pen / shape fill drawing layer ────────────────────────

    @Property(str, notify=drawingLayerChanged)
    def drawingLayerUrl(self) -> str:
        if not self._pages or self._page_index < 0:
            return ""
        page = self._pages[self._page_index]
        if page.drawing_image is None or page.drawing_image.isNull():
            return ""
        return (
            f"image://project/drawing/{self._page_index}/{self._drawing_revision}"
        )

    def drawing_layer_image(self, page_index: int) -> QImage | None:
        index = int(page_index)
        if not (0 <= index < len(self._pages)):
            return None
        page = self._pages[index]
        if page.drawing_image is None or page.drawing_image.isNull():
            return None
        return page.drawing_image

    @Property(str, notify=drawingStateChanged)
    def penColor(self) -> str:
        return self._pen_color

    @Slot(str)
    def setPenColor(self, color: str) -> None:
        value = _normalize_hex_color(color, self._pen_color)
        if value == self._pen_color:
            return
        self._pen_color = value
        self._save_pen_config()
        self.drawingStateChanged.emit()

    @Property(int, notify=drawingStateChanged)
    def penAlpha(self) -> int:
        return self._pen_alpha

    @Slot(int)
    def setPenAlpha(self, alpha: int) -> None:
        value = max(0, min(255, int(alpha)))
        if value == self._pen_alpha:
            return
        self._pen_alpha = value
        self._save_pen_config()
        self.drawingStateChanged.emit()

    @Property(float, notify=drawingStateChanged)
    def penSize(self) -> float:
        return self._pen_size

    @Slot(float)
    def setPenSize(self, size: float) -> None:
        value = max(1.0, min(1000.0, float(size)))
        if abs(value - self._pen_size) < 0.01:
            return
        self._pen_size = value
        try:
            pcfg.drawpanel.pentool_width = value
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    @Property(str, notify=drawingStateChanged)
    def penShape(self) -> str:
        return self._pen_shape

    @Slot(str)
    def setPenShape(self, shape: str) -> None:
        value = "rect" if str(shape or "").lower() in (
            "rect",
            "rectangle",
            "square",
        ) else "circle"
        if value == self._pen_shape:
            return
        self._pen_shape = value
        try:
            pcfg.drawpanel.pentool_shape = 1 if value == "rect" else 0
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    def _save_pen_config(self) -> None:
        try:
            rgb = _parse_color_value(self._pen_color) or (0, 0, 0)
            pcfg.drawpanel.pentool_color = [
                int(rgb[0]),
                int(rgb[1]),
                int(rgb[2]),
                int(self._pen_alpha),
            ]
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)

    @Property(str, notify=drawingStateChanged)
    def shapeFillShape(self) -> str:
        return self._shape_fill_shape

    @Slot(str)
    def setShapeFillShape(self, shape: str) -> None:
        value = (
            "ellipse"
            if str(shape or "").lower() in ("ellipse", "oval")
            else "rectangle"
        )
        if value == self._shape_fill_shape:
            return
        self._shape_fill_shape = value
        try:
            pcfg.drawpanel.shape_fill_shape = value
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    @Property(str, notify=drawingStateChanged)
    def shapeFillColor(self) -> str:
        return self._shape_fill_color

    @Slot(str)
    def setShapeFillColor(self, color: str) -> None:
        value = _normalize_hex_color(color, self._shape_fill_color)
        if value == self._shape_fill_color:
            return
        self._shape_fill_color = value
        try:
            pcfg.drawpanel.shape_fill_color = value
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    @Property(int, notify=drawingStateChanged)
    def shapeFillAlpha(self) -> int:
        return self._shape_fill_alpha

    @Slot(int)
    def setShapeFillAlpha(self, alpha: int) -> None:
        value = max(0, min(255, int(alpha)))
        if value == self._shape_fill_alpha:
            return
        self._shape_fill_alpha = value
        try:
            pcfg.drawpanel.shape_fill_alpha = value
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    @Property(bool, notify=drawingStateChanged)
    def shapeBorderEnabled(self) -> bool:
        return self._shape_border_enabled

    @Slot(bool)
    def setShapeBorderEnabled(self, enabled: bool) -> None:
        value = bool(enabled)
        if value == self._shape_border_enabled:
            return
        self._shape_border_enabled = value
        try:
            pcfg.drawpanel.shape_border_enabled = value
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    @Property(int, notify=drawingStateChanged)
    def shapeBorderWidth(self) -> int:
        return self._shape_border_width

    @Slot(int)
    def setShapeBorderWidth(self, width: int) -> None:
        value = max(1, min(1000, int(width)))
        if value == self._shape_border_width:
            return
        self._shape_border_width = value
        try:
            pcfg.drawpanel.shape_border_width = value
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    @Property(str, notify=drawingStateChanged)
    def shapeBorderColor(self) -> str:
        return self._shape_border_color

    @Slot(str)
    def setShapeBorderColor(self, color: str) -> None:
        value = _normalize_hex_color(color, self._shape_border_color)
        if value == self._shape_border_color:
            return
        self._shape_border_color = value
        try:
            pcfg.drawpanel.shape_border_color = value
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    def _ensure_drawing_image(self, page: PageData) -> QImage | None:
        if page.drawing_image is not None and not page.drawing_image.isNull():
            return page.drawing_image
        width, height = int(page.width or 0), int(page.height or 0)
        if (width <= 0 or height <= 0) and page.base_path:
            base = self._read_image_auto(page.base_path)
            if not base.isNull():
                width, height = base.width(), base.height()
                page.width, page.height = width, height
        if width <= 0 or height <= 0:
            return None
        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        page.drawing_image = image
        return image

    def _push_drawing_patch(
        self,
        page: PageData,
        rect: tuple[int, int, int, int],
        before: QImage,
        after: QImage,
        label: str,
    ) -> bool:
        if before == after:
            return False
        command = _DrawingCommand(
            page.name,
            (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])),
            before,
            after,
            label=label,
        )
        self._push_undo_command(command)
        self._after_drawing_layer_edited()
        return True

    def _after_drawing_layer_edited(self) -> None:
        self._drawing_revision += 1
        self._mark_unsaved()
        self.drawingLayerChanged.emit()
        self.repaintRequested.emit()

    def _parse_drawing_points(self, points) -> list[tuple[float, float]]:
        parsed: list[tuple[float, float]] = []
        if not isinstance(points, (list, tuple)):
            return parsed
        for point in points:
            if isinstance(point, (list, tuple)) and len(point) >= 2:
                parsed.append((_as_float(point[0]), _as_float(point[1])))
            elif isinstance(point, dict) and "x" in point and "y" in point:
                parsed.append((_as_float(point["x"]), _as_float(point["y"])))
        return parsed

    @Slot("QVariantList", float, str, int, bool, str, result=bool)
    def paintDrawingStroke(
        self,
        points,
        width: float = 30.0,
        color: str = "#000000",
        alpha: int = 255,
        erase: bool = False,
        shape: str = "circle",
    ) -> bool:
        if not (self._pages and 0 <= self._page_index < len(self._pages)):
            return False
        parsed = self._parse_drawing_points(points)
        if not parsed:
            return False
        page = self._pages[self._page_index]
        image = self._ensure_drawing_image(page)
        if image is None:
            return False
        stroke_width = max(1.0, min(1000.0, float(width)))
        rgb = _parse_color_value(color) or (0, 0, 0)
        rgba = QColor(
            255 if erase else rgb[0],
            255 if erase else rgb[1],
            255 if erase else rgb[2],
            255 if erase else max(0, min(255, int(alpha))),
        )
        pad = stroke_width / 2.0 + 2.0
        xs = [p[0] for p in parsed]
        ys = [p[1] for p in parsed]
        x1 = max(0, int(math.floor(min(xs) - pad)))
        y1 = max(0, int(math.floor(min(ys) - pad)))
        x2 = min(image.width(), int(math.ceil(max(xs) + pad)))
        y2 = min(image.height(), int(math.ceil(max(ys) + pad)))
        if x2 <= x1 or y2 <= y1:
            return False
        rect = (x1, y1, x2 - x1, y2 - y1)
        before = image.copy(x1, y1, x2 - x1, y2 - y1)
        painter = QPainter(image)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setClipRect(x1, y1, x2 - x1, y2 - y1)
            if erase:
                painter.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_DestinationOut
                )
            rect_shape = str(shape or "").lower() in ("rect", "rectangle", "square")
            if rect_shape:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(rgba)
                half = stroke_width / 2.0
                if len(parsed) > 1:
                    step = max(0.5, stroke_width / 2.0)
                    for index in range(len(parsed) - 1):
                        ax, ay = parsed[index]
                        bx, by = parsed[index + 1]
                        dist = math.hypot(bx - ax, by - ay)
                        count = max(1, int(math.ceil(dist / step)))
                        for i in range(count + 1):
                            t = i / count
                            px = ax + (bx - ax) * t
                            py = ay + (by - ay) * t
                            painter.drawRect(
                                QRectF(px - half, py - half, stroke_width, stroke_width)
                            )
                else:
                    px, py = parsed[0]
                    painter.drawRect(
                        QRectF(px - half, py - half, stroke_width, stroke_width)
                    )
            elif len(parsed) == 1:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(rgba)
                half = stroke_width / 2.0
                px, py = parsed[0]
                painter.drawEllipse(QRectF(px - half, py - half, stroke_width, stroke_width))
            else:
                pen = QPen(rgba, stroke_width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for index in range(len(parsed) - 1):
                    ax, ay = parsed[index]
                    bx, by = parsed[index + 1]
                    painter.drawLine(QPointF(ax, ay), QPointF(bx, by))
        finally:
            painter.end()
        after = image.copy(x1, y1, x2 - x1, y2 - y1)
        label = QCoreApplication.translate("UndoCommand", "Erase Pen") if erase else QCoreApplication.translate("UndoCommand", "Pen")
        return self._push_drawing_patch(page, rect, before, after, label)

    @Slot(float, float, float, float, bool, result=bool)
    def fillDrawingShape(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        erase: bool = False,
    ) -> bool:
        if not (self._pages and 0 <= self._page_index < len(self._pages)):
            return False
        page = self._pages[self._page_index]
        image = self._ensure_drawing_image(page)
        if image is None:
            return False
        left, right = sorted((float(x1), float(x2)))
        top, bottom = sorted((float(y1), float(y2)))
        left = max(0.0, min(float(image.width()), left))
        right = max(0.0, min(float(image.width()), right))
        top = max(0.0, min(float(image.height()), top))
        bottom = max(0.0, min(float(image.height()), bottom))
        if right - left < 1.0 or bottom - top < 1.0:
            return False
        ix1 = max(0, int(math.floor(left)))
        iy1 = max(0, int(math.floor(top)))
        ix2 = min(image.width(), int(math.ceil(right)))
        iy2 = min(image.height(), int(math.ceil(bottom)))
        if ix2 <= ix1 or iy2 <= iy1:
            return False
        rect = (ix1, iy1, ix2 - ix1, iy2 - iy1)
        before = image.copy(ix1, iy1, ix2 - ix1, iy2 - iy1)
        shape_rect = QRectF(left, top, right - left, bottom - top)
        outline = QPainterPath()
        if self._shape_fill_shape == "ellipse":
            outline.addEllipse(shape_rect)
        else:
            outline.addRect(shape_rect)
        fill_rgb = _parse_color_value(self._shape_fill_color) or (255, 255, 255)
        border_rgb = _parse_color_value(self._shape_border_color) or (0, 0, 0)
        painter = QPainter(image)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setClipRect(ix1, iy1, ix2 - ix1, iy2 - iy1)
            if erase:
                painter.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_DestinationOut
                )
                painter.fillPath(outline, QColor(255, 255, 255, 255))
            else:
                painter.fillPath(
                    outline,
                    QColor(
                        fill_rgb[0],
                        fill_rgb[1],
                        fill_rgb[2],
                        self._shape_fill_alpha,
                    ),
                )
                if (
                    self._shape_border_enabled
                    and self._shape_border_width > 0
                    and min(right - left, bottom - top)
                    > self._shape_border_width * 2.0
                ):
                    stroker = QPainterPathStroker()
                    stroker.setWidth(self._shape_border_width * 2.0)
                    stroker.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
                    ring = stroker.createStroke(outline).intersected(outline)
                    painter.fillPath(ring, QColor(*border_rgb))
        finally:
            painter.end()
        after = image.copy(ix1, iy1, ix2 - ix1, iy2 - iy1)
        label = (
            QCoreApplication.translate("UndoCommand", "Shape Erase")
            if erase
            else QCoreApplication.translate("UndoCommand", "Shape Fill")
        )
        return self._push_drawing_patch(page, rect, before, after, label)

    def _apply_drawing_command(
        self, command: _DrawingCommand, *, use_before: bool
    ) -> None:
        page = next(
            (p for p in self._pages if p.name == command.page_name), None
        )
        if page is None:
            return
        image = self._ensure_drawing_image(page)
        if image is None:
            return
        patch = command.before if use_before else command.after
        x1, y1, width, height = command.rect
        painter = QPainter(image)
        try:
            painter.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_Source
            )
            painter.drawImage(x1, y1, patch)
        finally:
            painter.end()
        if page.name == self._current_page_name():
            self._after_drawing_layer_edited()

    def _bake_all_drawing_layers(self) -> bool:
        changed = False
        for page in self._pages:
            if page.drawing_image is None or page.drawing_image.isNull():
                continue
            base_path = Path(page.base_path or page.original_path)
            base = self._read_image_auto(base_path)
            if base.isNull():
                continue
            if base.size() != page.drawing_image.size():
                continue
            composed = base.convertToFormat(
                QImage.Format.Format_ARGB32_Premultiplied
            )
            painter = QPainter(composed)
            try:
                painter.drawImage(0, 0, page.drawing_image)
            finally:
                painter.end()
            after_bytes = self._qimage_to_png_bytes(composed)
            if not after_bytes:
                continue
            target_rel = f"inpainted/{Path(page.name).stem}.png"
            target = Path(self._directory) / target_rel
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
                tmp.write_bytes(after_bytes)
                os.replace(tmp, target)
            except Exception as exc:
                self._error = str(exc)
                continue
            page.base_path = str(target)
            page.drawing_image = None
            page_idx = self._page_index_by_name(page.name)
            with self._cache_lock:
                for key in [("base", page_idx), ("orig", page_idx)]:
                    self._image_cache.pop(key, None)
                for key in [k for k in self._thumb_cache if k[0] == page_idx]:
                    self._thumb_cache.pop(key, None)
            changed = True
        if changed:
            self._undo_stack = [
                c
                for c in self._undo_stack
                if not isinstance(c, _DrawingCommand)
            ]
            self._redo_stack = [
                c
                for c in self._redo_stack
                if not isinstance(c, _DrawingCommand)
            ]
            self._drawing_revision += 1
            if 0 <= self._page_index < len(self._pages):
                self._request_page_images(self._page_index)
            self.drawingLayerChanged.emit()
            self.undoStateChanged.emit()
            self.repaintRequested.emit()
        return changed

    @Slot(result=bool)
    def commitDrawingLayers(self) -> bool:
        return self._bake_all_drawing_layers()

    # ── interactive canvas inpainting ─────────────────────────

    @Property(bool, notify=inpaintStateChanged)
    def inpaintBusy(self) -> bool:
        return self._inpaint_busy

    def _set_inpaint_busy(self, busy: bool) -> None:
        busy = bool(busy)
        if busy == self._inpaint_busy:
            return
        if busy:
            self._reset_bubble_edit()
            self._inpaint_stage = "preparing"
            self._inpaint_elapsed_seconds = 0
            self._inpaint_progress_timer.start()
            self.inpaintProgressChanged.emit()
        else:
            self._inpaint_progress_timer.stop()
            self._inpaint_stage = "idle"
        self._inpaint_busy = busy
        self.inpaintStateChanged.emit()

    @Property(str, notify=inpaintStateChanged)
    def inpaintStage(self) -> str:
        return self._inpaint_stage

    @Property(int, notify=inpaintProgressChanged)
    def inpaintElapsedSeconds(self) -> int:
        return int(self._inpaint_elapsed_seconds)

    @Property(bool, notify=inpaintConfirmChanged)
    def inpaintConfirmPending(self) -> bool:
        return self._inpaint_confirm is not None

    @Property(str, notify=inpaintConfirmChanged)
    def inpaintConfirmModel(self) -> str:
        if not isinstance(self._inpaint_confirm, dict):
            return ""
        return str(self._inpaint_confirm.get("model") or "")

    @Property(float, notify=inpaintConfirmChanged)
    def inpaintConfirmAreaPercent(self) -> float:
        if not isinstance(self._inpaint_confirm, dict):
            return 0.0
        return round(float(self._inpaint_confirm.get("area_ratio") or 0.0) * 100.0, 1)

    @Property(int, notify=inpaintConfirmChanged)
    def inpaintConfirmEstimateSeconds(self) -> int:
        if not isinstance(self._inpaint_confirm, dict):
            return 0
        return int(round(float(self._inpaint_confirm.get("estimate_seconds") or 0.0)))

    @Property(str, notify=inpaintConfirmChanged)
    def inpaintConfirmReason(self) -> str:
        if not isinstance(self._inpaint_confirm, dict):
            return ""
        return str(self._inpaint_confirm.get("reason") or "")

    def _clear_inpaint_confirm(self) -> None:
        if self._inpaint_confirm is None:
            return
        self._inpaint_confirm = None
        self.inpaintConfirmChanged.emit()

    def _start_inpaint_clock(self) -> None:
        self._inpaint_started_at = time.monotonic()
        self._inpaint_elapsed_seconds = 0
        self._inpaint_progress_timer.start()
        self.inpaintProgressChanged.emit()

    def _on_inpaint_progress_tick(self) -> None:
        if not self._inpaint_busy:
            self._inpaint_progress_timer.stop()
            return
        elapsed = int(max(0.0, time.monotonic() - self._inpaint_started_at))
        if elapsed != self._inpaint_elapsed_seconds:
            self._inpaint_elapsed_seconds = elapsed
            self.inpaintProgressChanged.emit()

    def _on_inpaint_bridge_stage(self, stage: str) -> None:
        if not self._inpaint_busy:
            return
        value = str(stage or "")
        if not value or value == self._inpaint_stage:
            return
        self._inpaint_stage = value
        self.inpaintStateChanged.emit()

    @Slot(result=bool)
    def confirmInpaint(self) -> bool:
        request = self._inpaint_confirm
        if not isinstance(request, dict):
            return False
        self._clear_inpaint_confirm()
        kind = str(request.get("kind") or "")
        if kind == "staged_rect":
            return self._dispatch_staged_rect_repair()
        if kind == "mask":
            info = request.get("info")
            if not isinstance(info, dict):
                return False
            return self._dispatch_mask_repair(info, str(request.get("mode") or "brush"))
        return False

    @Slot(result=bool)
    def cancelInpaintConfirm(self) -> bool:
        if self._inpaint_confirm is None:
            return False
        self._clear_inpaint_confirm()
        return True

    @Slot(result=bool)
    def cancelInpaint(self) -> bool:
        if self._inpaint_confirm is not None:
            self._clear_inpaint_confirm()
            self._set_status(
                QCoreApplication.translate("DrawingPanel", "Repair cancelled")
            )
            return True
        if not self._inpaint_busy:
            return False
        self._inpaint_cancel_requested = True
        bridge = self._inpaint_bridge
        cancel = getattr(bridge, "cancel", None)
        if callable(cancel):
            try:
                if bool(cancel()):
                    self._set_status(
                        QCoreApplication.translate(
                            "DrawingPanel", "Cancelling repair..."
                        )
                    )
            except Exception as exc:
                self._error = str(exc)
        else:
            self._on_inpaint_bridge_finished(
                {"ok": False, "cancelled": True, "error": ""}
            )
        return True

    @Property(int, notify=drawingStateChanged)
    def rectDilate(self) -> int:
        try:
            return max(0, min(100, int(getattr(pcfg.drawpanel, "recttool_dilate_ksize", 0))))
        except Exception:
            return 0

    @Slot(int)
    def setRectDilate(self, value: int) -> None:
        if self._inpaint_busy_block():
            return
        v = max(0, min(100, int(value)))
        try:
            if int(getattr(pcfg.drawpanel, "recttool_dilate_ksize", 0)) == v:
                return
            pcfg.drawpanel.recttool_dilate_ksize = v
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
            return
        self._clear_inpaint_confirm()
        self._rebuild_staged_rect_mask()
        self.drawingStateChanged.emit()

    @Property(int, notify=drawingStateChanged)
    def rectMethod(self) -> int:
        try:
            return max(0, min(2, int(getattr(pcfg.drawpanel, "rectool_method", 0))))
        except Exception:
            return 0

    @Slot(int)
    def setRectMethod(self, value: int) -> None:
        if self._inpaint_busy_block():
            return
        v = max(0, min(2, int(value)))
        try:
            if int(getattr(pcfg.drawpanel, "rectool_method", 0)) == v:
                return
            pcfg.drawpanel.rectool_method = v
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
            return
        self._clear_inpaint_confirm()
        self._rebuild_staged_rect_mask(recompute_base=True)
        self.drawingStateChanged.emit()

    @Property(bool, notify=drawingStateChanged)
    def rectAutoInpaint(self) -> bool:
        return self.repairAutoEnabled

    @Slot(bool)
    def setRectAutoInpaint(self, enabled: bool) -> None:
        self.setRepairAutoEnabled(enabled)

    @Slot(bool)
    def setAutoInpaintEnabled(self, enabled: bool) -> None:
        """Test/demo seam; auto repair also requires a low-cost model preference."""
        self._auto_inpaint_enabled = bool(enabled)

    # ── AI inpaint tool config / Qwen padding ─────────────────

    def _ai_profile_name(self) -> str:
        try:
            llm = pcfg.module.inpainter_params.get("LLMInpaint") or {}
            profile = llm.get("profile") if isinstance(llm, dict) else None
            value = profile.get("value", "") if isinstance(profile, dict) else profile
            name = str(value or "")
            if name:
                return name
        except Exception:
            pass
        try:
            from .settings_llm_data import get_image_profile_names

            names = get_image_profile_names()
            return names[0] if names else ""
        except Exception:
            return ""

    @Slot(result="QVariantList")
    def aiProfileNames(self) -> list[str]:
        try:
            from .settings_llm_data import get_image_profile_names

            names = list(get_image_profile_names())
        except Exception:
            names = []
        current = self._ai_profile_name()
        if current and current not in names:
            names.insert(0, current)
        return names

    @Property(str, notify=drawingStateChanged)
    def aiProfile(self) -> str:
        return self._ai_profile_name()

    @Slot(str)
    def setAiProfile(self, name: str) -> None:
        value = str(name or "")
        if not value or value == self._ai_profile_name():
            return
        try:
            llm = pcfg.module.inpainter_params.setdefault("LLMInpaint", {})
            if not isinstance(llm, dict):
                llm = {}
                pcfg.module.inpainter_params["LLMInpaint"] = llm
            profile = llm.get("profile")
            if not isinstance(profile, dict):
                profile = {"value": value}
                llm["profile"] = profile
            else:
                profile["value"] = value
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    def _ai_profile_dict(self) -> dict:
        name = self._ai_profile_name()
        if not name:
            return {}
        try:
            from .settings_llm_data import find_profile

            return find_profile(name) or {}
        except Exception:
            return {}

    @Slot(result="QVariantList")
    def aiImageModelOptions(self) -> list[str]:
        profile = self._ai_profile_dict()
        options = [str(item) for item in (profile.get("image_model_options") or []) if str(item)]
        current = str(profile.get("image_model") or "")
        if current and current not in options:
            options.append(current)
        return options

    @Property(str, notify=drawingStateChanged)
    def aiImageModel(self) -> str:
        return str(self._ai_profile_dict().get("image_model") or "")

    @Slot(str)
    def setAiImageModel(self, model: str) -> None:
        text = str(model or "").strip()
        name = self._ai_profile_name()
        if not name:
            return
        try:
            from .settings_llm_data import (
                load_profiles,
                remember_model_option,
                save_all_profiles,
            )

            profiles = load_profiles()
            target = next((p for p in profiles if p.get("name") == name), None)
            if target is None:
                return
            before = (
                str(target.get("image_model") or ""),
                list(target.get("image_model_options") or []),
            )
            if text:
                remember_model_option(target, "image_model", text)
            target["image_model"] = text
            after = (
                str(target.get("image_model") or ""),
                list(target.get("image_model_options") or []),
            )
            if before == after:
                return
            save_all_profiles(profiles, persist=self._persist)
        except Exception as exc:
            self._error = str(exc)
        self.drawingStateChanged.emit()

    @Property(int, notify=drawingStateChanged)
    def aiMaskMode(self) -> int:
        try:
            return 1 if int(getattr(pcfg.drawpanel, "ai_mask_mode", 0)) == 1 else 0
        except Exception:
            return 0

    @Slot(int)
    def setAiMaskMode(self, mode: int) -> None:
        value = 1 if int(mode) == 1 else 0
        try:
            if int(getattr(pcfg.drawpanel, "ai_mask_mode", 0)) == value:
                return
            pcfg.drawpanel.ai_mask_mode = value
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
            return
        self.drawingStateChanged.emit()

    @Property(str, notify=drawingStateChanged)
    def aiCropRatio(self) -> str:
        try:
            label = str(getattr(pcfg.drawpanel, "inpaint_crop_ratio", "") or "")
            return label or "16:9"
        except Exception:
            return "16:9"

    @Slot(str)
    def setAiCropRatio(self, label: str) -> None:
        value = str(label or "16:9")
        if value == self.aiCropRatio:
            return
        try:
            pcfg.drawpanel.inpaint_crop_ratio = value
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
            return
        self.drawingStateChanged.emit()

    @Property(bool, notify=drawingStateChanged)
    def aiCropMode(self) -> bool:
        try:
            return bool(getattr(pcfg.drawpanel, "inpaint_crop_mode", False))
        except Exception:
            return False

    @Slot(bool)
    def setAiCropMode(self, enabled: bool) -> None:
        value = bool(enabled)
        if value == self.aiCropMode:
            return
        try:
            pcfg.drawpanel.inpaint_crop_mode = value
            if self._persist:
                save_config_now()
        except Exception as exc:
            self._error = str(exc)
            return
        self.drawingStateChanged.emit()

    def _qwen_padding_state(self) -> tuple[float, int, int]:
        try:
            padding = pcfg.drawpanel.qwen_padding
            ratio = float(getattr(padding, "ratio", 2.5))
            minimum = int(getattr(padding, "minimum", 64))
            maximum = int(getattr(padding, "maximum", 256))
            return (
                max(1.0, min(10.0, ratio)),
                max(0, min(2048, minimum)),
                max(0, min(2048, maximum)),
            )
        except Exception:
            return 2.5, 64, 256

    @Property(bool, notify=drawingStateChanged)
    def qwenPaddingVisible(self) -> bool:
        return (
            self._repair_model_value() == "qwen-image-2-1-turbo"
            and str(self._drawing_tool) in ("inpaint", "rect")
        )

    @Property(float, notify=drawingStateChanged)
    def qwenAreaRatio(self) -> float:
        return self._qwen_padding_state()[0]

    @Slot(float)
    def setQwenAreaRatio(self, ratio: float) -> None:
        value = max(1.0, min(10.0, float(ratio)))
        if abs(value - self.qwenAreaRatio) < 0.005:
            return
        try:
            pcfg.drawpanel.qwen_padding.ratio = round(value, 1)
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
            return
        self.drawingStateChanged.emit()

    @Property(int, notify=drawingStateChanged)
    def qwenPaddingMin(self) -> int:
        return self._qwen_padding_state()[1]

    @Property(int, notify=drawingStateChanged)
    def qwenPaddingMax(self) -> int:
        return self._qwen_padding_state()[2]

    @Slot(int)
    def setQwenPaddingMin(self, value: int) -> None:
        v = max(0, min(2048, int(value)))
        _, cur_min, cur_max = self._qwen_padding_state()
        v = min(v, cur_max)
        if v == cur_min:
            return
        try:
            pcfg.drawpanel.qwen_padding.minimum = v
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
            return
        self.drawingStateChanged.emit()

    @Slot(int)
    def setQwenPaddingMax(self, value: int) -> None:
        v = max(0, min(2048, int(value)))
        _, cur_min, cur_max = self._qwen_padding_state()
        v = max(v, cur_min)
        if v == cur_max:
            return
        try:
            pcfg.drawpanel.qwen_padding.maximum = v
            if self._persist:
                schedule_config_save()
        except Exception as exc:
            self._error = str(exc)
            return
        self.drawingStateChanged.emit()

    def _disconnect_inpaint_bridge(self, bridge) -> None:
        if bridge is None or not self._inpaint_bridge_connected:
            return
        for signal_name, handler in (
            ("finished", self._on_inpaint_bridge_finished),
            ("logMessage", self._on_inpaint_bridge_log),
            ("stageChanged", self._on_inpaint_bridge_stage),
        ):
            signal = getattr(bridge, signal_name, None)
            if signal is None:
                continue
            try:
                signal.disconnect(handler)
            except Exception:
                pass

    def _bind_inpaint_bridge(self, bridge) -> None:
        if bridge is None:
            return
        self._inpaint_bridge = bridge
        self._inpaint_bridge_connected = False
        for signal_name, handler in (
            ("finished", self._on_inpaint_bridge_finished),
            ("logMessage", self._on_inpaint_bridge_log),
            ("stageChanged", self._on_inpaint_bridge_stage),
        ):
            signal = getattr(bridge, signal_name, None)
            if signal is None:
                continue
            try:
                signal.connect(handler)
            except Exception:
                pass
        self._inpaint_bridge_connected = True

    @Slot(QObject)
    def setInpaintBridge(self, bridge: QObject | None) -> None:
        """Replace the repair bridge (tests/demo); None restores the real one."""
        self._disconnect_inpaint_bridge(getattr(self, "_inpaint_bridge", None))
        if bridge is None:
            self._bind_inpaint_bridge(InpaintBridge(self))
            return
        self._bind_inpaint_bridge(bridge)

    @Slot(str)
    def _on_inpaint_bridge_log(self, message: str) -> None:
        # Worker logs are diagnostic only; never show them in the status toast.
        return None

    @Slot(object)
    def _on_inpaint_bridge_finished(self, payload) -> None:
        data = payload if isinstance(payload, dict) else {}
        pending = self._pending_inpaint
        self._pending_inpaint = None
        cancelled = bool(data.get("cancelled")) or bool(
            self._inpaint_cancel_requested
        )
        self._inpaint_cancel_requested = False
        elapsed = 0.0
        if pending is not None and self._inpaint_started_at:
            elapsed = max(0.0, time.monotonic() - self._inpaint_started_at)
        model_key = str(
            (pending or {}).get("model") or self._repair_model_value()
        )
        if pending is not None and elapsed >= 0.2:
            self._inpaint_last_durations[model_key] = elapsed
        self._set_inpaint_busy(False)
        if pending is None:
            return
        if cancelled:
            self._set_status(
                QCoreApplication.translate("DrawingPanel", "Repair cancelled")
            )
            return
        if not data.get("ok"):
            error = str(data.get("error") or "Inpainting failed")
            # Keep the mask/selection so the user can adjust or retry.
            self._set_status(
                QCoreApplication.translate("InpaintThread", "Inpainting Failed.")
                + (f": {error}" if error else "")
            )
            return
        result = data.get("result")
        try:
            self._apply_inpaint_result(
                pending, result if isinstance(result, dict) else {}
            )
        except Exception as exc:
            self._error = str(exc)
            self._set_status(
                QCoreApplication.translate("InpaintThread", "Inpainting Failed.")
                + f": {exc}"
            )

    def _request_mask_inpaint(self, info: dict, mode: str) -> bool:
        if self._inpaint_busy_block():
            return False
        if not isinstance(info, dict):
            return False
        page = next(
            (p for p in self._pages if p.name == str(info.get("page_name") or "")),
            None,
        )
        if page is None:
            return False
        model = "LLMInpaint" if mode == "ai" else self._repair_model_value()
        area_ratio = self._repair_area_ratio(page, info.get("stroke_mask"))
        if self._repair_needs_confirm(model, area_ratio):
            self._stage_inpaint_confirm(
                kind="mask",
                model=model,
                area_ratio=area_ratio,
                info=dict(info),
                mode=str(mode),
            )
            return True
        self._clear_inpaint_confirm()
        return self._dispatch_mask_repair(info, mode, model=model)

    def _dispatch_mask_repair(
        self, info: dict, mode: str, *, model: str | None = None
    ) -> bool:
        if self._inpaint_busy_block():
            return False
        chosen = str(model or self._repair_model_value())
        if mode == "ai":
            chosen = "LLMInpaint"
        self._clear_inpaint_confirm()
        return self._trigger_mask_inpaint(info, mode, model=chosen)

    def _cancel_accumulated_inpaint(self) -> None:
        self._accum_mask_timer.stop()
        self._accum_state = None

    def _accumulate_stroke(self, info: dict, mode: str) -> bool:
        import numpy as np

        state = self._accum_state
        page = next(
            (p for p in self._pages if p.name == info.get("page_name")), None
        )
        if page is None:
            return False
        if state is None:
            state = {
                "page_name": page.name,
                "page_serial": self._page_serial,
                "mode": mode,
                "commands": [],
                "before": None,
                "after": None,
            }
            self._accum_state = state
        info["is_rect"] = False
        command = info.get("command")
        if command is not None:
            state["commands"].append(command)
        if state["before"] is None and isinstance(info.get("before"), QImage):
            state["before"] = info["before"].copy()
        if isinstance(info.get("after"), QImage):
            state["after"] = info["after"].copy()
        state["mode"] = mode
        # Selection union for the eventual worker request.
        rect = info.get("rect")
        stroke = info.get("stroke_mask")
        if isinstance(rect, (list, tuple)) and len(rect) >= 4 and stroke is not None:
            x1, y1, x2, y2 = (int(v) for v in list(rect)[:4])
            union = state.get("mask")
            if union is None:
                union = np.zeros((page.height, page.width), dtype=np.uint8)
                state["mask"] = union
            arr = np.asarray(stroke, dtype=np.uint8)
            if arr.shape[:2] == (y2 - y1, x2 - x1):
                union[y1:y2, x1:x2] = np.maximum(union[y1:y2, x1:x2], arr)
        if not self._accum_mask_timer.isActive():
            self._accum_mask_timer.start()
        return True

    def _poll_accumulated_ctrl(self) -> None:
        mods = QGuiApplication.keyboardModifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            return
        self._finish_accumulated_inpaint()

    def _finish_accumulated_inpaint(self, *, cancel: bool = False) -> bool:
        import numpy as np

        state = self._accum_state
        self._accum_mask_timer.stop()
        self._accum_state = None
        if state is None or cancel:
            return False
        if state.get("page_serial") != self._page_serial:
            return False
        if state.get("page_name") != self._current_page_name():
            return False
        # Collapse consecutive per-stroke mask commands into one before repair.
        commands = state.get("commands") or []
        combined = None
        if commands:
            stack = self._undo_stack
            # Drop all pushed mask commands from the stack and replace with one.
            ids = {id(cmd) for cmd in commands}
            self._undo_stack = [cmd for cmd in stack if id(cmd) not in ids]
            combined = _MaskCommand(
                "mask",
                state["page_name"],
                state["before"],
                state["after"],
                QCoreApplication.translate("UndoCommand", "Brush Stroke"),
            )
            self._undo_stack.append(combined)
            if self._saved_history_index > len(self._undo_stack):
                self._saved_history_index = -1
            self.undoStateChanged.emit()
        union = state.get("mask")
        if union is None:
            return False
        ys, xs = np.nonzero(union > 127)
        if xs.size == 0:
            return False
        x1 = int(xs.min())
        y1 = int(ys.min())
        x2 = int(xs.max()) + 1
        y2 = int(ys.max()) + 1
        crop = np.ascontiguousarray(union[y1:y2, x1:x2])
        info = {
            "page_name": state["page_name"],
            "stroke_mask": crop,
            "rect": [x1, y1, x2, y2],
            "command": combined,
            "before": state["before"],
            "after": state["after"],
            "erase": False,
        }
        return self._request_mask_inpaint(info, state.get("mode") or "brush")

    @Slot(bool, bool, bool, result=bool)
    def finishMaskPaint(self, erase: bool, is_rect: bool, hold: bool = False) -> bool:
        """Called after the canvas commits a mask stroke/box (auto-repair hook)."""
        if bool(erase):
            return False
        if not self._should_auto_inpaint():
            return False
        if self._inpaint_busy_block():
            return False
        info = self._last_mask_paint
        if not isinstance(info, dict):
            return False
        if info.get("page_name") != self._current_page_name():
            return False
        info["is_rect"] = bool(is_rect)
        tool = self._drawing_tool
        if tool == "inpaint":
            mode = "brush"
        elif tool == "rect":
            mode = "rect"
        elif tool == "ai":
            mode = "ai"
        else:
            return False
        if bool(hold) and not bool(is_rect):
            return self._accumulate_stroke(info, mode)
        if self._accum_state is not None:
            self._finish_accumulated_inpaint()
        return self._request_mask_inpaint(info, mode)

    @Slot(result=bool)
    def inpaintCurrentMask(self) -> bool:
        """Start the unified repair for the current mask / staged rectangle."""
        if self._inpaint_busy_block():
            return False
        if not (self._pages and 0 <= self._page_index < len(self._pages)):
            return False
        page = self._pages[self._page_index]
        if self._drawing_tool == "rect" and self._staged_rect is not None:
            return self._request_staged_rect_inpaint()
        mask = self._page_mask_numpy(page)
        if mask is None:
            self._set_status(
                QCoreApplication.translate("DrawingPanel", "No mask to inpaint")
            )
            return False
        try:
            import numpy as np

            ys, xs = np.nonzero(mask > 127)
        except Exception:
            return False
        if xs.size == 0:
            self._set_status(
                QCoreApplication.translate("DrawingPanel", "No mask to inpaint")
            )
            return False
        x1, y1 = int(xs.min()), int(ys.min())
        x2, y2 = int(xs.max()) + 1, int(ys.max()) + 1
        cursor_mask = np.ascontiguousarray(mask[y1:y2, x1:x2])
        if self._drawing_tool == "rect":
            mode = "rect"
        elif self._drawing_tool == "ai":
            mode = "ai"
        else:
            mode = "brush"
        return self._request_mask_inpaint(
            {
                "page_name": page.name,
                "stroke_mask": cursor_mask,
                "rect": [x1, y1, x2, y2],
                "command": None,
                "before": None,
                "after": None,
                "erase": False,
            },
            mode,
        )

    @Slot(float, float, bool, result=bool)
    def magicWandClick(self, x: float, y: float, erase: bool = False) -> bool:
        import cv2
        import numpy as np

        self.clearMagicWandPreview()
        if self._inpaint_busy_block():
            return False
        self._clear_inpaint_confirm()
        if not (self._pages and 0 <= self._page_index < len(self._pages)):
            return False
        if not self._directory:
            return False
        page = self._pages[self._page_index]
        base_path = Path(page.base_path or page.original_path)
        base_image = self._read_image_auto(base_path)
        if base_image.isNull():
            return False
        base_array = self._qimage_rgba_array(base_image)
        if base_array is None:
            return False
        height, width = base_array.shape[:2]
        seed_x = int(round(float(x)))
        seed_y = int(round(float(y)))
        if not (0 <= seed_x < width and 0 <= seed_y < height):
            return False
        try:
            from utils.imgproc_utils import magic_wand_mask
        except Exception:
            return False
        mask = magic_wand_mask(
            base_array,
            (seed_x, seed_y),
            self._wand_tolerance,
            self._wand_range,
            self._wand_fill_mode,
        )
        if mask is None or mask.size == 0 or int(mask.max()) == 0:
            return False
        ys, xs = np.nonzero(mask)
        if xs.size == 0:
            return False
        x1 = int(xs.min())
        y1 = int(ys.min())
        x2 = int(xs.max()) + 1
        y2 = int(ys.max()) + 1
        region = np.ascontiguousarray(mask[y1:y2, x1:x2])
        if bool(erase):
            mask_image = self._ensure_page_mask(page)
            existing_arr = (
                self._qimage_gray_array(mask_image)
                if mask_image is not None
                else None
            )
            if (
                existing_arr is None
                or existing_arr.shape[0] < y2
                or existing_arr.shape[1] < x2
            ):
                return False
            restore = cv2.bitwise_and(
                region, existing_arr[y1:y2, x1:x2]
            )
            if int(restore.max()) == 0:
                return False
            return self._apply_restore_region(
                page,
                restore,
                x1,
                y1,
                x2,
                y2,
                label=QCoreApplication.translate("UndoCommand", "Erase Inpaint"),
            )
        info = self._commit_mask_region(
            page,
            region,
            x1,
            y1,
            x2,
            y2,
            label=QCoreApplication.translate("InpaintPanel", "Magic Wand"),
        )
        if info is None:
            return False
        if self._should_auto_inpaint():
            return self._request_mask_inpaint(info, "brush")
        return True

    def _commit_mask_region(
        self,
        page: PageData,
        region,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        *,
        label: str,
    ) -> dict | None:
        import numpy as np

        if self._inpaint_busy_block():
            return None
        if not (0 <= self._page_index < len(self._pages)):
            return None
        before = self._ensure_page_mask(page)
        if before is None:
            return None
        before_arr = self._qimage_gray_array(before)
        if before_arr is None:
            return None
        arr = np.ascontiguousarray(np.asarray(region, dtype=np.uint8))
        if arr.shape[:2] != (y2 - y1, x2 - x1):
            return None
        if before_arr.shape[0] < y2 or before_arr.shape[1] < x2:
            return None
        working = before_arr.copy()
        sub = working[y1:y2, x1:x2]
        merged = np.maximum(sub, arr)
        if np.array_equal(merged, sub):
            return None
        working[y1:y2, x1:x2] = merged
        before_copy = before.copy()
        after_img = self._array_to_gray_qimage(working)
        if after_img is None or after_img.isNull():
            return None
        after_copy = after_img.copy()
        self._set_page_mask_image(page, after_img)
        command = _MaskCommand("mask", page.name, before_copy, after_copy, label)
        self._push_undo_command(command)
        info = {
            "page_name": page.name,
            "stroke_mask": np.ascontiguousarray(merged),
            "rect": [x1, y1, x2, y2],
            "command": command,
            "before": before_copy,
            "after": after_copy,
            "erase": False,
        }
        self._last_mask_paint = info
        self._mark_unsaved()
        self._set_status(label)
        return info

    def _trigger_mask_inpaint(
        self, info: dict, mode: str, model: str | None = None
    ) -> bool:
        if self._inpaint_busy_block():
            return False
        if not self._directory:
            self._set_status(
                QCoreApplication.translate(
                    "DrawingPanel", "No project or image is open. Open a project first."
                )
            )
            return False
        page = next(
            (p for p in self._pages if p.name == str(info.get("page_name") or "")),
            None,
        )
        if page is None:
            return False
        rect = info.get("rect")
        stroke_mask = info.get("stroke_mask")
        if (
            not isinstance(rect, (list, tuple))
            or len(rect) < 4
            or stroke_mask is None
        ):
            return False
        base_path = Path(page.base_path or page.original_path)
        if not base_path.is_file():
            self._set_status(
                QCoreApplication.translate(
                    "DrawingPanel", "No project or image is open. Open a project first."
                )
            )
            return False
        x1, y1, x2, y2 = (int(v) for v in list(rect)[:4])
        if x2 <= x1 or y2 <= y1:
            return False
        try:
            import numpy as np

            selection_array = np.ascontiguousarray(np.asarray(stroke_mask, dtype=np.uint8))
            if selection_array.ndim != 2 or selection_array.shape[:2] != (
                y2 - y1,
                x2 - x1,
            ):
                return False
        except Exception:
            return False
        try:
            source_digest = hashlib.sha256(base_path.read_bytes()).hexdigest()
        except Exception as exc:
            self._error = str(exc)
            self._set_status(
                QCoreApplication.translate("InpaintThread", "Inpainting Failed.")
            )
            return False
        mask_image = self._array_to_gray_qimage(selection_array)
        mask_bytes = self._qimage_to_png_bytes(mask_image)
        if not mask_bytes:
            self._set_status(
                QCoreApplication.translate("InpaintThread", "Inpainting Failed.")
            )
            return False
        try:
            config_snapshot = json.loads(json_dump_program_config(pcfg))
        except Exception:
            config_snapshot = {}
        model_name = str(model or self._repair_model_value())
        if mode == "ai":
            model_name = "LLMInpaint"
        engine_name = model_name or str(
            getattr(pcfg.module, "inpainter", "") or ""
        )
        self._inpaint_request_serial += 1
        request_id = self._inpaint_request_serial
        job = {
            "config_data": config_snapshot,
            "base_image_path": str(base_path),
            "page_name": page.name,
            "rect": [x1, y1, x2, y2],
            "mask_png_b64": base64.b64encode(mask_bytes).decode("ascii"),
            "mode": mode,
            "inpainter": engine_name,
            "request_id": request_id,
        }
        page_mask_crop = None
        page_mask = self._page_mask_numpy(page)
        if page_mask is None:
            self._ensure_page_mask(page)
            page_mask = self._page_mask_numpy(page)
        if (
            page_mask is not None
            and page_mask.shape[0] >= y2
            and page_mask.shape[1] >= x2
        ):
            page_mask_crop = np.ascontiguousarray(
                page_mask[y1:y2, x1:x2]
            ).copy()
        before_mask = info.get("before")
        after_mask = info.get("after")
        self._pending_inpaint = {
            "request_id": request_id,
            "project_serial": self._project_serial,
            "page_serial": self._page_serial,
            "directory": self._directory,
            "page_name": page.name,
            "mode": mode,
            "model": engine_name,
            "rect": [x1, y1, x2, y2],
            "base_path": str(base_path),
            "source_digest": source_digest,
            "selection_mask": selection_array.copy(),
            "page_mask_crop": page_mask_crop,
            "mask_command": info.get("command"),
            "mask_before": before_mask.copy() if isinstance(before_mask, QImage) else None,
            "mask_after": after_mask.copy() if isinstance(after_mask, QImage) else None,
        }
        self._last_mask_paint = None
        self._clear_inpaint_confirm()
        self._inpaint_cancel_requested = False
        self._inpaint_started_at = time.monotonic()
        self._set_inpaint_busy(True)
        self._set_status(
            QCoreApplication.translate("DrawingPanel", "Inpainting...")
        )
        bridge = self._inpaint_bridge
        try:
            started = bool(bridge.run(job))
        except Exception as exc:
            started = False
            self._error = str(exc)
        if not started:
            self._pending_inpaint = None
            self._set_inpaint_busy(False)
            # Keep the selection/mask so the user can retry or adjust it.
            self._set_status(
                QCoreApplication.translate("InpaintThread", "Inpainting Failed.")
            )
            return False
        return True

    def _apply_inpaint_result(self, pending: dict, result: dict) -> None:
        import numpy as np

        pending_request_id = pending.get("request_id")
        result_request_id = result.get("request_id")
        if (
            pending_request_id is not None
            and result_request_id is not None
            and result_request_id != pending_request_id
        ):
            raise ValueError("Stale inpaint result")
        pending_page_name = str(pending.get("page_name") or "")
        result_page_name = result.get("page_name")
        if result_page_name and str(result_page_name) != pending_page_name:
            raise ValueError("Inpaint result belongs to another page")
        pending_mode = pending.get("mode")
        result_mode = result.get("mode")
        if result_mode and pending_mode and str(result_mode) != str(pending_mode):
            raise ValueError("Inpaint result belongs to another tool")
        if self._project_serial != pending.get("project_serial"):
            raise ValueError("Project changed while inpainting")
        if pending.get("directory") != self._directory:
            raise ValueError("Project changed while inpainting")
        if self._page_serial != pending.get("page_serial"):
            raise ValueError("Page changed while inpainting")
        if self._current_page_name() != pending_page_name:
            raise ValueError("Page changed while inpainting")
        rect_raw = result.get("rect")
        if not isinstance(rect_raw, (list, tuple)) or len(rect_raw) < 4:
            raise ValueError("Inpaint worker returned no rect")
        rx1, ry1, rx2, ry2 = (
            int(round(float(v))) for v in list(rect_raw)[:4]
        )
        if rx2 <= rx1 or ry2 <= ry1:
            raise ValueError("Inpaint worker returned an empty rect")
        selection_raw = pending.get("rect")
        if isinstance(selection_raw, (list, tuple)) and len(selection_raw) >= 4:
            x1, y1, x2, y2 = (int(v) for v in list(selection_raw)[:4])
        else:
            x1, y1, x2, y2 = rx1, ry1, rx2, ry2
        if x2 <= x1 or y2 <= y1:
            raise ValueError("Inpaint selection is empty")
        if not (rx1 <= x1 and ry1 <= y1 and rx2 >= x2 and ry2 >= y2):
            raise ValueError("Inpaint result does not cover the selection")
        crop_b64 = str(result.get("crop_png_b64") or "")
        crop_bytes = base64.b64decode(crop_b64)
        crop = QImage()
        if not crop.loadFromData(crop_bytes, "PNG"):
            raise ValueError("Inpaint worker returned an unreadable crop")
        if crop.width() != rx2 - rx1 or crop.height() != ry2 - ry1:
            raise ValueError("Inpaint worker returned an unexpected crop size")
        if (rx1, ry1, rx2, ry2) != (x1, y1, x2, y2):
            crop = crop.copy(x1 - rx1, y1 - ry1, x2 - x1, y2 - y1)
        page = next(
            (p for p in self._pages if p.name == pending_page_name),
            None,
        )
        if page is None or not self._directory:
            raise ValueError("Project page is no longer available")
        base_path = Path(page.base_path or page.original_path)
        if pending.get("base_path") and str(base_path) != str(pending.get("base_path")):
            raise ValueError("Page image changed while inpainting")
        source_digest = pending.get("source_digest")
        if source_digest:
            try:
                current_digest = hashlib.sha256(base_path.read_bytes()).hexdigest()
            except Exception as exc:
                raise ValueError(f"Failed to read the current page image: {exc}") from exc
            if current_digest != source_digest:
                raise ValueError("Page image changed while inpainting")
        page_mask_snapshot = pending.get("page_mask_crop")
        if page_mask_snapshot is not None:
            mask_image = self._ensure_page_mask(page)
            current_mask = self._qimage_gray_array(mask_image)
            if (
                current_mask is None
                or current_mask.shape[0] < y2
                or current_mask.shape[1] < x2
            ):
                raise ValueError("Selection changed while inpainting")
            current_crop = current_mask[y1:y2, x1:x2]
            if current_crop.shape != page_mask_snapshot.shape or not np.array_equal(
                current_crop, page_mask_snapshot
            ):
                raise ValueError("Selection changed while inpainting")
        base_image = QImage(str(base_path))
        if base_image.isNull():
            cached = self.cached_page_image(
                "base", self._page_index_by_name(page.name)
            )
            if cached is not None:
                base_image = cached
        if base_image.isNull():
            raise ValueError("Failed to read the current page image")
        if x2 > base_image.width() or y2 > base_image.height():
            raise ValueError("Inpaint selection is outside the page image")
        base_array = self._qimage_rgba_array(base_image)
        crop_array = self._qimage_rgba_array(crop)
        if base_array is None or crop_array is None:
            raise ValueError("Failed to convert the repaired selection")
        if crop_array.shape[:2] != (y2 - y1, x2 - x1):
            raise ValueError("Inpaint worker returned an unexpected crop size")
        region = base_array[y1:y2, x1:x2].copy()
        selection_mask = pending.get("selection_mask")
        if (
            isinstance(selection_mask, np.ndarray)
            and selection_mask.shape[:2] == region.shape[:2]
        ):
            edit = selection_mask > 127
            if bool(np.any(edit)):
                region[edit] = crop_array[edit]
        else:
            region[:] = crop_array
        base_array[y1:y2, x1:x2] = region
        after_image = self._array_to_rgba_qimage(base_array)
        after_bytes = self._qimage_to_png_bytes(after_image)
        if not after_bytes:
            raise ValueError("Failed to encode the repaired image")

        target_rel = f"inpainted/{Path(page.name).stem}.png"
        target = Path(self._directory) / target_rel
        before_bytes = target.read_bytes() if target.is_file() else None
        before_base = str(page.base_path or page.original_path)

        mask_command = pending.get("mask_command")
        combine_mask = (
            mask_command is not None
            and bool(self._undo_stack)
            and self._undo_stack[-1] is mask_command
        )
        if combine_mask:
            self._undo_stack.pop()
        command = _InpaintCommand(
            "inpaint",
            [(page.name, before_bytes, after_bytes, before_base, str(target), target_rel)],
            label=QCoreApplication.translate("UndoCommand", "Inpaint"),
            mask_page_name=str(pending.get("page_name") or "") if combine_mask else "",
            mask_before=pending.get("mask_before") if combine_mask else None,
            mask_after=pending.get("mask_after") if combine_mask else None,
        )
        self._push_undo_command(command)
        self._apply_inpaint_command(command, use_before=False)
        self._last_mask_paint = None
        self._set_status(
            QCoreApplication.translate("DrawingPanel", "Inpainting finished")
        )

    # ── Photoshop external editing ─────────────────────────────

    @staticmethod
    def _find_photoshop_path_registry() -> str | None:
        try:
            import winreg
        except ImportError:
            return None
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Photoshop.exe",
            ) as key:
                path = winreg.QueryValue(key, None)
                if path and Path(path).exists():
                    return str(Path(path))
        except OSError:
            pass
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Adobe\Photoshop") as key:
                versions = []
                index = 0
                while True:
                    try:
                        versions.append(winreg.EnumKey(key, index))
                        index += 1
                    except OSError:
                        break
                versions.sort(reverse=True)
                for version in versions:
                    try:
                        with winreg.OpenKey(key, f"{version}\\ApplicationPath") as vkey:
                            path = winreg.QueryValue(vkey, None)
                            if path and Path(path).exists():
                                return str(Path(path))
                    except OSError:
                        continue
        except OSError:
            pass
        return None

    def _launch_detached_program(self, program: str, args: list[str]) -> bool:
        return bool(QProcess.startDetached(program, list(args)))

    @staticmethod
    def _qimage_to_png_bytes(image: QImage) -> bytes:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        ok = image.save(buffer, "PNG")
        data = bytes(buffer.data()) if ok else b""
        buffer.close()
        return data

    def _cached_base_png_bytes(self, page_index: int) -> bytes | None:
        image = self.cached_page_image("base", page_index)
        if image is None or image.isNull():
            return None
        data = self._qimage_to_png_bytes(image)
        return data or None

    @Slot(result=bool)
    def editInPhotoshop(self) -> bool:
        return self.edit_in_photoshop()

    def edit_in_photoshop(self) -> bool:
        if self._inpaint_busy_block():
            return False
        self._clear_inpaint_confirm()
        proj_ok = (
            self._pages
            and 0 <= self._page_index < len(self._pages)
            and self._directory
            and bool(self._pages[self._page_index].original_path)
        )
        if not proj_ok:
            self._set_status(
                QCoreApplication.translate(
                    "DrawingPanel", "No project or image is open. Open a project first."
                )
            )
            return False
        page = self._pages[self._page_index]
        photoshop_path = str(getattr(pcfg.drawpanel, "photoshop_path", "") or "")
        if not photoshop_path or not Path(photoshop_path).exists():
            found = self._find_photoshop_path_registry()
            if found:
                photoshop_path = found
                pcfg.drawpanel.photoshop_path = found
                if self._persist:
                    try:
                        save_config_now()
                    except Exception:
                        pass
            else:
                self._set_status(
                    QCoreApplication.translate(
                        "DrawingPanel",
                        "Photoshop was not found.\n\nPlease set the path in:\nSettings → App → Photoshop Path",
                    )
                )
                return False
        source_path = Path(page.base_path) if page.base_path else Path(page.original_path)
        if not source_path.is_file():
            source_path = Path(page.original_path)
        image = QImage(str(source_path))
        if image.isNull():
            self._set_status(
                QCoreApplication.translate(
                    "DrawingPanel", "Failed to read the edited image file."
                )
            )
            return False
        inpainted_dir = Path(self._directory) / "inpainted"
        try:
            inpainted_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            self._error = str(exc)
            self._set_status(f"Failed to prepare Photoshop image: {exc}")
            return False
        png_path = inpainted_dir / f"{Path(page.name).stem}.png"
        if not image.save(str(png_path), "PNG"):
            self._set_status(f"Failed to write Photoshop image: {png_path}")
            return False
        if not self._launch_detached_program(photoshop_path, [str(png_path)]):
            self._set_status(
                QCoreApplication.translate(
                    "DrawingPanel",
                    "Failed to launch Photoshop. Please check the path in Settings.",
                )
            )
            return False
        self._set_status(
            QCoreApplication.translate("DrawingPanel", "Edit in Photoshop")
        )
        return True

    @Slot(result=bool)
    def refreshFromPhotoshop(self) -> bool:
        return self.refresh_from_photoshop()

    def refresh_from_photoshop(self) -> bool:
        if self._inpaint_busy_block():
            return False
        self._clear_inpaint_confirm()
        if not (
            self._pages
            and 0 <= self._page_index < len(self._pages)
            and self._directory
        ):
            return False
        page = self._pages[self._page_index]
        png_path = Path(self._directory) / "inpainted" / f"{Path(page.name).stem}.png"
        if not png_path.is_file():
            self._set_status(
                QCoreApplication.translate(
                    "DrawingPanel",
                    "No edited image found. Please save your changes in Photoshop first.",
                )
            )
            return False
        edited = QImage(str(png_path))
        if edited.isNull():
            self._set_status(
                QCoreApplication.translate(
                    "DrawingPanel", "Failed to read the edited image file."
                )
            )
            return False
        width, height = int(page.width or 0), int(page.height or 0)
        if width <= 0 or height <= 0:
            original = QImage(str(page.original_path))
            width, height = original.width(), original.height()
        if edited.width() != width or edited.height() != height:
            self._set_status(
                QCoreApplication.translate(
                    "DrawingPanel",
                    "Image dimensions changed. Please undo in Photoshop and save again with the original dimensions.",
                )
            )
            return False
        target_rel = f"inpainted/{png_path.name}"
        old_base = str(page.base_path or page.original_path)
        old_path = Path(old_base)
        before_bytes: bytes | None
        try:
            same_target = os.path.normcase(os.path.abspath(str(old_path))) == os.path.normcase(
                os.path.abspath(str(png_path))
            )
        except Exception:
            same_target = False
        if old_path.is_file() and not same_target:
            try:
                before_bytes = old_path.read_bytes()
            except Exception:
                before_bytes = None
        elif same_target:
            before_bytes = self._cached_base_png_bytes(self._page_index)
        else:
            before_bytes = None
        after_bytes = self._qimage_to_png_bytes(edited)
        if not after_bytes:
            self._set_status(
                QCoreApplication.translate(
                    "DrawingPanel", "Failed to read the edited image file."
                )
            )
            return False
        mask_page_name = ""
        mask_before = None
        mask_after = None
        mask_image = self._ensure_page_mask(page)
        if mask_image is not None and not mask_image.isNull():
            mask_page_name = page.name
            mask_before = mask_image.copy()
            mask_after = QImage(
                max(1, int(width)),
                max(1, int(height)),
                QImage.Format.Format_Grayscale8,
            )
            mask_after.fill(255)
        command = _InpaintCommand(
            "photoshop",
            [
                (
                    page.name,
                    before_bytes,
                    after_bytes,
                    old_base,
                    str(png_path),
                    target_rel,
                )
            ],
            label=QCoreApplication.translate("DrawingPanel", "Refresh from Photoshop"),
            mask_page_name=mask_page_name,
            mask_before=mask_before,
            mask_after=mask_after,
        )
        self._push_undo_command(command)
        self._apply_inpaint_command(command, use_before=False)
        self._set_status(
            QCoreApplication.translate("DrawingPanel", "Refresh from Photoshop")
        )
        return True

    @Property(str, notify=maskChanged)
    def maskImageUrl(self) -> str:
        if not self._pages or self._page_index < 0:
            return ""
        return (
            f"image://mask/{self._page_index}/{self._mask_revision}/"
            f"{self._mask_color.lstrip('#')}"
        )

    @Property(str, notify=maskChanged)
    def currentMaskPath(self) -> str:
        if not (0 <= self._page_index < len(self._pages)):
            return ""
        return str(self._mask_path_for(self._pages[self._page_index]))

    @Property(str, notify=statusChanged)
    def importMessage(self) -> str:
        return self._last_import_message

    # ── global search ─────────────────────────────────────────

    @Property(str, notify=searchChanged)
    def searchQuery(self) -> str:
        return self._search_query

    @Property(int, notify=searchChanged)
    def searchRevision(self) -> int:
        return self._search_revision

    @Property(int, notify=searchChanged)
    def searchResultCount(self) -> int:
        return len(self._search_results)

    @Property(int, notify=searchResultFocusChanged)
    def searchResultFocusRevision(self) -> int:
        return self._search_result_focus_revision

    @Property(int, notify=searchResultFocusChanged)
    def searchResultFocusBlockId(self) -> int:
        return self._search_result_focus_block

    @Property(str, notify=searchResultFocusChanged)
    def searchResultFocusField(self) -> str:
        return self._search_result_focus_field

    @Property(int, notify=searchResultFocusChanged)
    def searchResultFocusStart(self) -> int:
        return self._search_result_focus_start

    @Property(int, notify=searchResultFocusChanged)
    def searchResultFocusEnd(self) -> int:
        return self._search_result_focus_end

    @Property(str, notify=searchChanged)
    def searchScope(self) -> str:
        return self._search_scope

    @Property(str, notify=searchChanged)
    def searchReplace(self) -> str:
        return self._search_replace

    @Slot(str)
    def setSearchReplace(self, text: str) -> None:
        value = str(text or "")
        if value == self._search_replace:
            return
        self._search_replace = value
        self.searchChanged.emit()

    @Property(bool, notify=searchChanged)
    def searchCase(self) -> bool:
        return self._search_case

    @Slot(bool)
    def setSearchCase(self, enabled: bool) -> None:
        value = bool(enabled)
        if value == self._search_case:
            return
        self._search_case = value
        try:
            pcfg.gsearch_case = value
            if self._persist:
                save_config_now()
        except Exception:
            pass
        self.refreshSearch()

    @Property(bool, notify=searchChanged)
    def searchWholeWord(self) -> bool:
        return self._search_whole_word

    @Slot(bool)
    def setSearchWholeWord(self, enabled: bool) -> None:
        value = bool(enabled)
        if value == self._search_whole_word:
            return
        self._search_whole_word = value
        try:
            pcfg.gsearch_whole_word = value
            if self._persist:
                save_config_now()
        except Exception:
            pass
        self.refreshSearch()

    @Property(bool, notify=searchChanged)
    def searchRegex(self) -> bool:
        return self._search_regex

    @Slot(bool)
    def setSearchRegex(self, enabled: bool) -> None:
        value = bool(enabled)
        if value == self._search_regex:
            return
        self._search_regex = value
        try:
            pcfg.gsearch_regex = value
            if self._persist:
                save_config_now()
        except Exception:
            pass
        self.refreshSearch()

    @Property(int, notify=searchChanged)
    def searchRange(self) -> int:
        return self._search_range

    @Slot(int)
    def setSearchRange(self, index: int) -> None:
        value = max(0, min(2, int(index)))
        if value == self._search_range:
            return
        self._search_range = value
        try:
            pcfg.gsearch_range = value
            if self._persist:
                save_config_now()
        except Exception:
            pass
        self.refreshSearch()

    @Property(bool, notify=searchChanged)
    def searchInvalidRegex(self) -> bool:
        return self._search_invalid_regex

    @Property("QVariantMap", notify=searchChanged)
    def searchFindFormat(self) -> dict:
        return dict(self._search_find_format)

    @Property("QVariantMap", notify=searchChanged)
    def searchReplaceFormat(self) -> dict:
        return dict(self._search_replace_format)

    @Property(int, notify=searchChanged)
    def searchReplaceMode(self) -> int:
        return self._search_replace_mode

    @Property(int, notify=searchChanged)
    def searchReplaceBaseStyle(self) -> int:
        return self._search_replace_base_style

    _SEARCH_STYLE_FIELDS = {
        "fontFamily": "font_family",
        "fontSize": "font_size",
        "vertical": "vertical",
        "alignment": "alignment",
        "fontWeight": "font_weight",
        "italic": "italic",
        "underline": "underline",
        "strikeout": "strikeout",
        "textColor": "frgb",
        "strokeWidth": "stroke_width",
        "strokeColor": "srgb",
        "opacity": "opacity",
        "lineSpacing": "line_spacing",
        "letterSpacing": "letter_spacing",
    }

    @classmethod
    def _style_field_equals(cls, key: str, a, b) -> bool:
        if key in ("textColor", "strokeColor"):
            try:
                ra = global_styles_qml.parse_hex_color(a)
                rb = global_styles_qml.parse_hex_color(b)
                if ra is not None and rb is not None:
                    legacy_key = cls._SEARCH_STYLE_FIELDS[key]
                    return project_styles_qml.quantize_field(
                        legacy_key, list(ra)
                    ) == project_styles_qml.quantize_field(legacy_key, list(rb))
            except Exception:
                pass
            return str(a).lower() == str(b).lower()
        legacy_key = cls._SEARCH_STYLE_FIELDS.get(key)
        if legacy_key is None:
            return str(a) == str(b)
        if key in ("vertical", "italic", "underline", "strikeout"):
            return bool(a) == bool(b)
        if key in ("alignment", "fontWeight"):
            try:
                return int(float(a)) == int(float(b))
            except (TypeError, ValueError):
                return False
        if key == "fontFamily":
            return str(a) == str(b)
        try:
            return project_styles_qml.quantize_field(
                legacy_key, float(a)
            ) == project_styles_qml.quantize_field(legacy_key, float(b))
        except (TypeError, ValueError):
            return str(a) == str(b)

    def _store_style_field(self, target: dict, key: str, value) -> bool:
        defaults = global_styles_qml.field_values("", FontFormat())
        if key not in defaults:
            return False
        if self._style_field_equals(key, value, defaults[key]):
            target.pop(key, None)
        else:
            target[key] = value
        return True

    @Slot(str, "QVariant")
    def setSearchFindFormatField(self, key: str, value) -> None:
        key = str(key)
        if not self._store_style_field(self._search_find_format, key, value):
            return
        self.refreshSearch()

    @Slot()
    def clearSearchFindFormat(self) -> None:
        if not self._search_find_format:
            return
        self._search_find_format.clear()
        self.refreshSearch()

    @Slot(str, "QVariant")
    def setSearchReplaceFormatField(self, key: str, value) -> None:
        key = str(key)
        if not self._store_style_field(self._search_replace_format, key, value):
            return
        self.searchChanged.emit()

    @Slot()
    def clearSearchReplaceFormat(self) -> None:
        if not self._search_replace_format:
            return
        self._search_replace_format.clear()
        self.searchChanged.emit()

    @Slot(int)
    def setSearchReplaceMode(self, mode: int) -> None:
        value = 1 if int(mode) == 1 else 0
        if value == self._search_replace_mode:
            return
        self._search_replace_mode = value
        if value == 1:
            styles = self._ensure_project_styles()
            if not (0 <= self._search_replace_base_style < len(styles)):
                self._search_replace_base_style = 0 if styles else -1
        self.searchChanged.emit()

    @Slot(int)
    def setSearchReplaceBaseStyle(self, index: int) -> None:
        value = int(index)
        if value == self._search_replace_base_style:
            return
        self._search_replace_base_style = value
        self.searchChanged.emit()

    @Slot(result="QVariantList")
    def searchBaseStyles(self) -> list[dict]:
        styles = self._ensure_project_styles()
        return [
            {
                "index": idx,
                "name": str(entry.get("name") or ""),
                "fields": global_styles_qml.field_values(
                    str(entry.get("name") or ""), entry["fontformat"]
                ),
            }
            for idx, entry in enumerate(styles)
            if isinstance(entry, dict) and isinstance(entry.get("fontformat"), FontFormat)
        ]

    def _format_conditions_match(self, blk: BlockRecord) -> bool:
        if not self._search_find_format:
            return True
        values = global_styles_qml.field_values("", blk.font_format)
        for key, expected in self._search_find_format.items():
            if key not in values:
                continue
            if not self._style_field_equals(key, values[key], expected):
                return False
        return True

    def _replace_format_payload(self):
        """Replacement-side format payload: (field patch, base-style ffmt)."""
        if self._search_replace_mode == 1:
            styles = self._ensure_project_styles()
            idx = int(self._search_replace_base_style)
            if not (0 <= idx < len(styles)) and styles:
                idx = 0
            if 0 <= idx < len(styles):
                entry = styles[idx]
                ffmt = entry.get("fontformat") if isinstance(entry, dict) else None
                if isinstance(ffmt, FontFormat):
                    return None, ffmt.deepcopy()
            return None, None
        if not self._search_replace_format:
            return None, None
        return (
            {key: copy.deepcopy(value) for key, value in self._search_replace_format.items()},
            None,
        )

    @Property(int, notify=searchFocusChanged)
    def searchFocusRevision(self) -> int:
        return self._search_focus_revision

    def _open_search_panel(self, scope: str) -> None:
        scope = "page" if str(scope) == "page" else "global"
        panel_changed = False
        if not self._search_panel_visible:
            self._search_panel_visible = True
            panel_changed = True
        if self._page_list_visible:
            self._page_list_visible = False
            panel_changed = True
        if panel_changed:
            self.leftPanelChanged.emit()
        # A newer batch operation may have superseded our rollback version;
        # re-evaluate the strip availability whenever the panel is opened.
        self.searchRollbackChanged.emit()
        if scope != self._search_scope or scope == "page":
            self._search_scope = scope
            self._search_results = self._compute_search(self._search_query)
            self._search_revision += 1
            self.searchChanged.emit()
        self._search_focus_revision += 1
        self.searchFocusChanged.emit()

    @Slot(str)
    def openSearchScope(self, scope: str) -> None:
        self._open_search_panel(scope)

    @Slot(result="QVariantList")
    def searchResults(self) -> list[dict]:
        return list(self._search_results)

    @Slot(result="QVariantList")
    def searchGroups(self) -> list[dict]:
        groups: list[dict] = []
        by_page: dict[int, dict] = {}
        for item in self._search_results:
            page_index = int(item.get("pageIndex", -1))
            group = by_page.get(page_index)
            if group is None:
                group = {
                    "pageIndex": page_index,
                    "pageName": str(item.get("pageName", "")),
                    "pageCount": int(item.get("pageCount", 0)),
                    "items": [],
                }
                by_page[page_index] = group
                groups.append(group)
            group["items"].append(item)
        return groups

    def _search_pattern(self, query: str):
        text = str(query or "")
        if not text.strip():
            self._search_invalid_regex = False
            return None
        body = text if self._search_regex else re.escape(text)
        if self._search_whole_word:
            body = r"\b" + body + r"\b"
        flags = re.DOTALL
        if not self._search_case:
            flags |= re.IGNORECASE
        try:
            pattern = re.compile(body, flags)
        except re.error:
            self._search_invalid_regex = True
            return None
        self._search_invalid_regex = False
        return pattern

    def _compute_search(self, query: str) -> list[dict]:
        text = str(query or "")
        pattern = self._search_pattern(text)
        format_only = pattern is None and not text.strip() and bool(self._search_find_format)
        if pattern is None and not format_only:
            return []
        results: list[dict] = []
        page_scope = self._search_scope == "page"
        match_src = self._search_range != 0
        match_trans = self._search_range != 1
        for page_index, page in enumerate(self._pages):
            if page_scope and page_index != self._page_index:
                continue
            page_results: list[dict] = []
            for order, blk in enumerate(page.blocks, start=1):
                if not self._format_conditions_match(blk):
                    continue
                source = _source_text_from_lines(blk.source_lines)
                translation = blk.translation or ""
                if format_only:
                    field_name = "source"
                    display = source or translation
                    page_results.append(
                        {
                            "pageIndex": page_index,
                            "pageName": page.name,
                            "blockId": blk.bid,
                            "order": order,
                            "source": source.replace("\n", " ")[:160],
                            "translation": translation.replace("\n", " ")[:160],
                            "matchField": field_name,
                            "field": field_name,
                            "is_src": field_name == "source",
                            "text": display.replace("\n", " "),
                            "start": 0,
                            "end": 0,
                            "spans": [],
                            "formatOnly": True,
                        }
                    )
                    continue
                fields: list[tuple[str, str]] = []
                if match_src:
                    fields.append(("source", source))
                if match_trans:
                    fields.append(("translation", translation))
                for field_name, field_text in fields:
                    spans = [list(match.span()) for match in pattern.finditer(field_text)]
                    if not spans:
                        continue
                    for start, end in spans:
                        page_results.append(
                            {
                                "pageIndex": page_index,
                                "pageName": page.name,
                                "blockId": blk.bid,
                                "order": order,
                                "source": source.replace("\n", " ")[:160],
                                "translation": translation.replace("\n", " ")[:160],
                                "matchField": field_name,
                                "field": field_name,
                                "is_src": field_name == "source",
                                "text": field_text.replace("\n", " "),
                                "start": int(start),
                                "end": int(end),
                                "spans": [spans],
                            }
                        )
            page_count = len(page_results)
            for item in page_results:
                item["pageCount"] = page_count
            results.extend(page_results)
        return results

    @Slot(str)
    def setSearchQuery(self, query: str) -> None:
        value = str(query or "")
        self._search_query = value
        self._search_results = self._compute_search(value)
        self._search_current = -1
        self.searchCurrentChanged.emit()
        self._search_revision += 1
        self.searchChanged.emit()

    @Slot(str, result=int)
    def searchText(self, query: str) -> int:
        self.setSearchQuery(query)
        return len(self._search_results)

    @Slot()
    def refreshSearch(self) -> None:
        self._search_results = self._compute_search(self._search_query)
        self._search_current = -1
        self.searchCurrentChanged.emit()
        self._search_revision += 1
        self.searchChanged.emit()

    @Slot(int, int, result=bool)
    def openSearchResult(
        self,
        page_index: int,
        block_id: int,
        field: str | bool = "",
        start: int = 0,
        end: int = 0,
    ) -> bool:
        return self._open_search_result(
            page_index, block_id, self._normalize_focus_field(field), start, end
        )

    @Slot(int, int, str, int, int, result=bool)
    def openSearchResultRange(
        self,
        page_index: int,
        block_id: int,
        field: str,
        start: int,
        end: int,
    ) -> bool:
        return self._open_search_result(
            page_index, block_id, self._normalize_focus_field(field), start, end
        )

    @staticmethod
    def _normalize_focus_field(field: str | bool) -> str:
        if isinstance(field, bool):
            return "source" if field else "translation"
        text = str(field or "")
        if not text:
            return ""
        return "source" if text == "source" else "translation"

    def _set_search_current(self, index: int) -> None:
        count = len(self._search_results)
        value = int(index) if 0 <= int(index) < count else -1
        if value == self._search_current:
            return
        self._search_current = value
        self.searchCurrentChanged.emit()

    @Property(int, notify=searchCurrentChanged)
    def searchCurrentMatch(self) -> int:
        return self._search_current + 1 if self._search_current >= 0 else 0

    def _sync_search_current_from_result(
        self,
        page_index: int,
        block_id: int,
        field: str,
        start: int,
        end: int,
    ) -> None:
        for index, item in enumerate(self._search_results):
            item_field = "source" if bool(item.get("is_src")) else "translation"
            if (
                int(item.get("pageIndex", -1)) != int(page_index)
                or int(item.get("blockId", -1)) != int(block_id)
                or item_field != field
            ):
                continue
            if bool(item.get("formatOnly")) or (
                int(item.get("start", 0)) == int(start)
                and int(item.get("end", 0)) == int(end)
            ):
                self._set_search_current(index)
                return

    @Slot(int, result=int)
    def stepSearchResult(self, direction: int) -> int:
        count = len(self._search_results)
        if count <= 0:
            return 0
        if direction >= 0:
            index = 0 if self._search_current < 0 else (self._search_current + 1) % count
        else:
            index = count - 1 if self._search_current < 0 else (self._search_current - 1) % count
        if not self.activateSearchResult(index):
            return 0
        return index + 1

    @Slot(result=bool)
    def replaceCurrentSearch(self) -> bool:
        if not self._search_results:
            return False
        pattern = self._search_pattern(self._search_query)
        if pattern is None:
            return False
        index = self._search_current if 0 <= self._search_current < len(self._search_results) else 0
        result = self._search_results[index]
        page = next(
            (p for p in self._pages if p.name == str(result.get("pageName", ""))),
            None,
        )
        if page is None:
            return False
        blk = next((b for b in page.blocks if b.bid == int(result.get("blockId", -1))), None)
        if blk is None:
            return False
        field = "source" if result.get("is_src") else "translation"
        text = (
            _source_text_from_lines(blk.source_lines)
            if field == "source"
            else str(blk.translation or "")
        )
        start = int(result.get("start", 0))
        end = int(result.get("end", 0))
        try:
            match = pattern.match(text, start)
        except Exception:
            match = None
        if match is None or match.end() != end:
            self.refreshSearch()
            return False
        try:
            replacement = pattern.sub(self._search_replace, match.group(0), count=1)
        except Exception:
            return False
        before = _snapshot_block(blk)
        if field == "source":
            replaced = text[:start] + replacement + text[end:]
            if replaced == text:
                return False
            blk.source_lines = [replaced] if replaced else []
        else:
            replaced = text[:start] + replacement + text[end:]
            if replaced == text:
                return False
            blk.translation = replaced
            blk.rich_text = ""
        after = _snapshot_block(blk)
        command = _TextCommand("replace_one", [(page.name, blk.bid, before, after)])
        self._push_undo_command(command)
        self._apply_text_entries(command, use_before=False, switch_page=True)
        self._refresh_search_after_edit()
        if self._directory and self._pages:
            self.save_project()
        self._set_status(
            QCoreApplication.translate("GlobalSearchWidget", "Replaced %1 block(s)").replace(
                "%1", "1"
            )
        )
        return True

    def _open_search_result(
        self,
        page_index: int,
        block_id: int,
        field: str,
        start: int,
        end: int,
    ) -> bool:
        page_index = int(page_index)
        block_id = int(block_id)
        if not (0 <= page_index < len(self._pages)):
            return False
        if page_index != self._page_index:
            self._select_page(page_index)
        if self._page_index != page_index:
            return False
        blk = self._find_block(block_id)
        if blk is None:
            return False
        if not self._text_edit_mode:
            self.setTextEditMode(True)
        self._set_selection({block_id})
        if field:
            text = (
                _source_text_from_lines(blk.source_lines)
                if field == "source"
                else (blk.translation or "")
            )
            doc_len = len(text)
            self._search_result_focus_block = block_id
            self._search_result_focus_field = field
            self._search_result_focus_start = max(0, min(int(start), doc_len))
            self._search_result_focus_end = max(0, min(int(end), doc_len))
            self._search_result_focus_revision += 1
            self.searchResultFocusChanged.emit()
        self._sync_search_current_from_result(
            page_index, block_id, field, start, end
        )
        return True

    @Slot(int)
    def activateSearchResult(self, index: int) -> bool:
        index = int(index)
        if not (0 <= index < len(self._search_results)):
            return False
        result = self._search_results[index]
        field = "source" if result.get("is_src") else "translation"
        return self._open_search_result(
            result["pageIndex"],
            result["blockId"],
            field,
            int(result.get("start", 0)),
            int(result.get("end", 0)),
        )

    def _search_batch_store(self) -> QmlBatchVersionStore | None:
        if not self._directory:
            return None
        try:
            limit = _as_int(getattr(pcfg, "batch_backup_versions", 1), 1)
        except Exception:
            limit = 1
        return QmlBatchVersionStore(self._directory, version_limit=limit)

    def _active_search_replace_version(self) -> int | None:
        seq = self._search_replace_version_seq
        if seq is None:
            return None
        store = self._search_batch_store()
        if store is None:
            return None
        latest = store.latest()
        if latest is None or latest.seq != int(seq):
            return None
        return int(seq)

    def _set_search_replace_rollback(
        self, seq: int | None, block_count: int = 0, page_count: int = 0
    ) -> None:
        new_seq = int(seq) if seq is not None else None
        new_blocks = int(block_count) if new_seq is not None else 0
        new_pages = int(page_count) if new_seq is not None else 0
        if (
            new_seq == self._search_replace_version_seq
            and new_blocks == self._search_replace_block_count
            and new_pages == self._search_replace_page_count
        ):
            return
        self._search_replace_version_seq = new_seq
        self._search_replace_block_count = new_blocks
        self._search_replace_page_count = new_pages
        self.searchRollbackChanged.emit()

    @Property(int, notify=searchRollbackChanged)
    def searchReplaceVersion(self) -> int:
        return self._active_search_replace_version() or 0

    @Property(bool, notify=searchRollbackChanged)
    def searchReplaceUndoAvailable(self) -> bool:
        return self._active_search_replace_version() is not None

    @Property(int, notify=searchRollbackChanged)
    def searchReplaceBlockCount(self) -> int:
        return self._search_replace_block_count

    @Property(int, notify=searchRollbackChanged)
    def searchReplacePageCount(self) -> int:
        return self._search_replace_page_count

    @Property(str, notify=searchRollbackChanged)
    def searchReplaceSummary(self) -> str:
        return QCoreApplication.translate(
            "GlobalSearchWidget", "Replaced %d block(s) across %d page(s)"
        ) % (self._search_replace_block_count, self._search_replace_page_count)

    @Slot(result=int)
    def replaceAllSearch(self) -> int:
        """Replace all current search matches across pages as one undo step.

        A pre-replace project snapshot is written through the batch version
        store so the rollback strip can restore it later (the snapshot lives
        in the project directory and preserves unknown payload fields).
        Matches are recomputed against live text so stale result spans cannot
        corrupt edited text. Returns the number of edited blocks.
        """
        pattern = self._search_pattern(self._search_query)
        has_query = bool(str(self._search_query or "").strip())
        format_only = pattern is None and not has_query and bool(self._search_find_format)
        if pattern is None and not format_only:
            return 0
        if self._search_invalid_regex or not self._search_results:
            return 0
        target = self._search_replace
        fmt_patch, style_ffmt = self._replace_format_payload()
        want_ffmt = fmt_patch is not None or style_ffmt is not None

        store = self._search_batch_store()
        version_seq: int | None = None
        if store is not None and self._pages and self._directory:
            # Legacy replace_preparing: flush/save the pre-replace state first
            # so the backup mirrors manual edits on the current page.
            self.save_project()
            dirty_pages = [
                name for name in [self._current_page_name()] if name
            ]
            meta = store.begin(
                self._build_project_payload(),
                QCoreApplication.translate("MainWindow", "Global replace"),
                dirty_pages=dirty_pages,
            )
            version_seq = meta.seq if meta is not None else None

        match_src = self._search_range != 0
        match_trans = self._search_range != 1
        page_scope = self._search_scope == "page"
        entries: list[tuple[str, int, dict, dict]] = []
        for page_index, page in enumerate(self._pages):
            if page_scope and page_index != self._page_index:
                continue
            for blk in page.blocks:
                if not self._format_conditions_match(blk):
                    continue
                before = _snapshot_block(blk)
                changed = False
                if pattern is not None:
                    if match_src:
                        source = _source_text_from_lines(blk.source_lines)
                        replaced = pattern.sub(target, source)
                        if replaced != source:
                            blk.source_lines = [replaced] if replaced else []
                            changed = True
                    if match_trans:
                        translation = blk.translation or ""
                        replaced = pattern.sub(target, translation)
                        if replaced != translation:
                            blk.translation = replaced
                            blk.rich_text = ""
                            changed = True
                if want_ffmt:
                    if style_ffmt is not None:
                        new_ffmt = style_ffmt.deepcopy()
                    else:
                        new_ffmt = blk.font_format.deepcopy()
                        global_styles_qml.apply_patch(new_ffmt, fmt_patch)
                    blk.font_format = new_ffmt
                    changed = True
                if changed:
                    after = _snapshot_block(blk)
                    if before != after:
                        entries.append((page.name, blk.bid, before, after))
        if not entries:
            if store is not None and version_seq is not None:
                store.discard_latest(expect_seq=version_seq)
            self._set_search_replace_rollback(None)
            self.refreshSearch()
            return 0
        command = _TextCommand("replace_all", entries)
        self._push_undo_command(command)
        self._apply_text_entries(command, use_before=False, switch_page=False)
        self._refresh_search_after_edit()
        if self._directory and self._pages:
            self.save_project()
        block_keys = {(page_name, bid) for page_name, bid, _before, _after in entries}
        page_count = len({page_name for page_name, _bid in block_keys})
        count = len(block_keys)
        if version_seq is not None:
            self._set_search_replace_rollback(version_seq, count, page_count)
        else:
            self._set_search_replace_rollback(None)
        self._set_status(
            QCoreApplication.translate("GlobalSearchWidget", "Replaced %1 block(s)").replace(
                "%1", str(count)
            )
        )
        return count

    @Slot(result=bool)
    def rollbackSearchReplace(self) -> bool:
        """Restore the pre-replace batch snapshot (rollback strip action)."""
        seq = self._active_search_replace_version()
        store = self._search_batch_store()
        if seq is None or store is None:
            self._set_search_replace_rollback(None)
            self._set_status(
                QCoreApplication.translate(
                    "MainWindow",
                    "Rollback failed: the backup version is missing or was superseded by a newer batch operation.",
                )
            )
            return False
        try:
            meta, payload = store.read_latest(expect_seq=seq)
        except Exception as exc:
            self._error = str(exc)
            latest = store.latest()
            can_retry = latest is not None and latest.seq == seq
            if not can_retry:
                self._set_search_replace_rollback(None)
            message = (
                "Rollback failed. The backup was kept. See the log for details."
                if can_retry
                else "Rollback failed: the backup version is missing or was superseded by a newer batch operation."
            )
            self._set_status(QCoreApplication.translate("MainWindow", message))
            return False
        saved_query = self._search_query
        saved_scope = self._search_scope
        saved_replace = self._search_replace
        saved_page = self._current_page_name()
        restored = copy.deepcopy(payload)
        if self._directory:
            restored["directory"] = self._directory
        if saved_page:
            pages_payload = restored.get("pages")
            if isinstance(pages_payload, dict) and saved_page in pages_payload:
                restored["current_img"] = saved_page
        target = (
            Path(self._project_json_path)
            if self._project_json_path
            else Path(self._directory or "") / f"imgtrans_{Path(self._directory or '').name}.json"
        )
        try:
            _atomic_write_text(
                target, json.dumps(restored, ensure_ascii=False, indent=2)
            )
            loaded = self.load_project(str(target))
        except Exception as exc:
            self._error = str(exc)
            loaded = False
        if not loaded:
            self._set_status(
                QCoreApplication.translate(
                    "MainWindow",
                    "Rollback failed. The backup was kept. See the log for details.",
                )
            )
            return False
        self._search_query = saved_query
        self._search_scope = saved_scope
        self._search_replace = saved_replace
        self._search_results = self._compute_search(saved_query)
        self._search_revision += 1
        self.searchChanged.emit()
        store.consume(meta)
        self._set_search_replace_rollback(None)
        self._set_status(
            QCoreApplication.translate("MainWindow", "Batch replace rolled back")
        )
        return True

    # ── canvas selection / geometry commits ───────────────────

    def current_blocks(self) -> list[BlockRecord]:
        if 0 <= self._page_index < len(self._pages):
            return self._pages[self._page_index].blocks
        return []

    def _point_in_block(self, blk: BlockRecord, x: float, y: float) -> bool:
        cx = (blk.xyxy[0] + blk.xyxy[2]) / 2.0
        cy = (blk.xyxy[1] + blk.xyxy[3]) / 2.0
        angle = float(blk.angle or 0.0)
        if abs(angle) >= 0.01:
            import math

            rad = math.radians(-angle)
            dx = x - cx
            dy = y - cy
            x = cx + dx * math.cos(rad) - dy * math.sin(rad)
            y = cy + dx * math.sin(rad) + dy * math.cos(rad)
        return blk.xyxy[0] <= x <= blk.xyxy[2] and blk.xyxy[1] <= y <= blk.xyxy[3]

    @Slot(float, float, result=int)
    def blockAt(self, page_x: float, page_y: float) -> int:
        blocks = self.current_blocks()
        for blk in reversed(blocks):
            if self._point_in_block(blk, float(page_x), float(page_y)):
                return blk.bid
        return -1

    def _find_block(self, bid: int) -> BlockRecord | None:
        for blk in self.current_blocks():
            if blk.bid == int(bid):
                return blk
        return None

    @Slot(float, float, result=int)
    def hitTestBlock(self, page_x: float, page_y: float) -> int:
        return self.blockAt(page_x, page_y)

    @Slot(int, result=int)
    def currentBlockRow(self, bid: int) -> int:
        for row, blk in enumerate(self.current_blocks()):
            if blk.bid == int(bid):
                return row
        return -1

    @Slot(int, bool, result=bool)
    def clickBlock(self, bid: int, additive: bool) -> bool:
        blk = self._find_block(bid)
        if blk is None:
            return False
        self.commitTextEdit()
        if additive:
            if blk.bid in self._selected:
                self._selected.discard(blk.bid)
                blk.selected = False
                if self._selection_anchor_id == blk.bid:
                    self._selection_anchor_id = next(iter(self._selected), None)
                self._selection_changed()
                return False
            self._selected.add(blk.bid)
            blk.selected = True
            self._selection_anchor_id = blk.bid
            self._selection_changed()
            return True
        if blk.bid not in self._selected:
            self._set_selection({blk.bid})
            self._selection_anchor_id = blk.bid
        elif len(self._selected) == 1:
            self._selection_anchor_id = blk.bid
        return True

    @Slot(int)
    def selectBlockOnly(self, bid: int) -> None:
        self._set_selection({int(bid)})
        self._selection_anchor_id = int(bid)

    @Slot(int, bool, result=bool)
    def selectBlockRange(self, bid: int, additive: bool = False) -> bool:
        blocks = self.current_blocks()
        if not blocks:
            return False
        ids = [blk.bid for blk in blocks]
        if bid not in ids:
            return False
        anchor = self._selection_anchor_id
        if anchor is None or anchor not in ids:
            target_set = {int(bid)}
            if bool(additive):
                target_set |= set(self._selected)
            self._set_selection(target_set)
            self._selection_anchor_id = int(bid)
            return True
        anchor_row = ids.index(anchor)
        target_row = ids.index(int(bid))
        low, high = sorted((anchor_row, target_row))
        range_ids = {ids[row] for row in range(low, high + 1)}
        new_selection = (
            set(self._selected) | range_ids if bool(additive) else range_ids
        )
        self._set_selection(new_selection)
        self._selection_anchor_id = anchor
        return True

    @Slot(float, float)
    def requestContextMenuAt(self, window_x: float, window_y: float) -> None:
        self.contextMenuRequested.emit(float(window_x), float(window_y))

    @Slot(result=bool)
    def hasClipboardText(self) -> bool:
        clipboard = self._clipboard()
        try:
            return bool(clipboard is not None and str(clipboard.text() or ""))
        except Exception:
            return False

    def _panel_text_editor_field(self) -> str:
        if self._window is None:
            return ""
        try:
            focus = self._window.activeFocusItem()
        except Exception:
            return ""
        if focus is None:
            return ""
        try:
            name = str(focus.objectName())
        except Exception:
            name = ""
        if name == "sourceTextEditor":
            return "source"
        if name == "translationTextEditor":
            return "translation"
        return ""

    @Slot(int, result=bool)
    def switchBlockFromPanelEditor(self, delta: int) -> bool:
        """Mirror legacy A/D/PgUp/PgDn while editing a right-panel editor."""
        if not self._text_edit_mode or self._paint_mode:
            return False
        field = self._panel_text_editor_field()
        if not field:
            return False
        target = self.switchSelectedBlock(delta)
        if target >= 0:
            self.panelEditorFocusRequested.emit(int(target), field)
        return True

    @Slot(int, int, result=bool)
    def handlePanelEditorNavigationKey(self, key: int, modifiers: int) -> bool:
        """Consume a configured page/block shortcut pressed inside a panel editor."""
        if not self._text_edit_mode or self._paint_mode:
            return False
        field = self._panel_text_editor_field()
        if not field:
            return False
        try:
            pressed = QKeySequence(int(key) | int(modifiers)).toString(
                QKeySequence.SequenceFormat.PortableText
            )
        except Exception:
            return False
        if not pressed:
            return False
        mapping = self._compute_shortcut_map()
        for action_id, delta in (
            ("prev_page", -1),
            ("prev_page_alt", -1),
            ("next_page", 1),
            ("next_page_alt", 1),
        ):
            for bound in mapping.get(action_id, []):
                try:
                    normalized = QKeySequence(bound).toString(
                        QKeySequence.SequenceFormat.PortableText
                    )
                except Exception:
                    continue
                if normalized and normalized == pressed:
                    target = self.switchSelectedBlock(delta)
                    if target >= 0:
                        self.panelEditorFocusRequested.emit(int(target), field)
                    return True
        return False

    @Property(int, notify=hoveredBlockChanged)
    def hoveredBlockId(self) -> int:
        return self._hovered_block_id

    @Slot(int)
    def requestBlockVisible(self, bid: int) -> None:
        if self._find_block(int(bid)) is not None:
            self.blockVisibilityRequested.emit(int(bid))

    @Slot(int)
    def setHoveredBlock(self, bid: int) -> None:
        value = int(bid)
        if value >= 0:
            blk = self._find_block(value)
            value = blk.bid if blk is not None else -1
        if value == self._hovered_block_id:
            return
        self._hovered_block_id = value
        self.hoveredBlockChanged.emit()

    @Slot(int, result=int)
    def switchSelectedBlock(self, delta: int) -> int:
        """Select the previous/next block in page order (wrapping)."""
        blocks = self.current_blocks()
        if not blocks:
            return -1
        ids = [blk.bid for blk in blocks]
        step = 1 if int(delta) >= 0 else -1
        primary = self._primary_block()
        if primary is not None and primary.bid in ids:
            index = ids.index(primary.bid)
        elif self._selected:
            chosen = next((bid for bid in ids if bid in self._selected), None)
            index = ids.index(chosen) if chosen is not None else (
                0 if step > 0 else len(ids) - 1
            )
        else:
            index = 0 if step > 0 else len(ids) - 1
        target = ids[(index + step) % len(ids)]
        self.selectBlockOnly(target)
        return target

    @Slot()
    def clearBlockSelection(self) -> None:
        if not self._selected:
            return
        self._set_selection(set())

    @Slot()
    def selectAllBlocks(self) -> None:
        self._set_selection({blk.bid for blk in self.current_blocks()})

    @Slot(float, float, float, float, bool, result=int)
    def selectBlocksInRect(self, x1: float, y1: float, x2: float, y2: float, additive: bool) -> int:
        left, right = min(float(x1), float(x2)), max(float(x1), float(x2))
        top, bottom = min(float(y1), float(y2)), max(float(y1), float(y2))
        rect = QRectF(left, top, max(1.0, right - left), max(1.0, bottom - top))
        ids = set(self._selected) if additive else set()
        for blk in self.current_blocks():
            if rect.intersects(blk.rect()):
                ids.add(blk.bid)
        self._set_selection(ids)
        return len(ids)

    def _set_selection(self, ids: set[int]) -> None:
        self.commitTextEdit()
        self._reset_bubble_edit()
        self._reset_grid_drag()
        self._selected = set(ids)
        if not self._selected:
            self._selection_anchor_id = None
        elif self._selection_anchor_id not in self._selected:
            self._selection_anchor_id = next(iter(self._selected))
        self._selected_transform_index = -1
        for blk in self.current_blocks():
            blk.selected = blk.bid in self._selected
        self._selection_changed()

    def _selection_changed(self) -> None:
        self._blocks_model.notify_all()
        self.selectionChanged.emit()
        self.selectedBlockCountChanged.emit()
        self.textPanelChanged.emit()
        self.repaintRequested.emit()
        self.bubbleEditChanged.emit()

    @Slot(int, result="QVariantList")
    def blockRect(self, bid: int) -> list[float]:
        blk = self._find_block(bid)
        if blk is None:
            return []
        rect = blk.rect()
        return [rect.x(), rect.y(), rect.width(), rect.height()]

    @Slot(int, result=float)
    def blockAngle(self, bid: int) -> float:
        blk = self._find_block(bid)
        return float(blk.angle) if blk is not None else 0.0

    @Slot(float, float)
    def commitBlockMove(self, dx: float, dy: float) -> None:
        """Commit a finished drag as one undoable geometry transaction."""
        dx = float(dx)
        dy = float(dy)
        if not self._selected or (abs(dx) < 1e-6 and abs(dy) < 1e-6):
            return
        entries: list[tuple[int, list[float], list[float]]] = []
        for blk in self.current_blocks():
            if blk.bid in self._selected:
                before = list(blk.xyxy)
                after = [before[0] + dx, before[1] + dy, before[2] + dx, before[3] + dy]
                blk.xyxy = after
                _map_bubble_shape_rect(blk, before, after)
                blk.dirty = True
                entries.append((blk.bid, before, list(after)))
                self._blocks_model.notify_block(blk)
        if entries:
            self._push_geometry_command(
                _GeometryCommand("move", self._current_page_name(), entries)
            )
            self._mark_unsaved()
            self._refresh_page_dirty()
            self.blocksChanged.emit()
            self.repaintRequested.emit()
            self.bubbleEditChanged.emit()
            self.geometryCommitted.emit("move")

    @Slot(float, float, result=bool)
    def moveSelectedBlocksByKey(self, dx: float, dy: float) -> bool:
        """Nudge selected blocks by one step; same-direction repeats merge."""
        dx = float(dx)
        dy = float(dy)
        if not self._selected or (dx == 0.0 and dy == 0.0):
            return False
        page_name = self._current_page_name()
        blocks = [blk for blk in self.current_blocks() if blk.bid in self._selected]
        if not blocks:
            return False
        top = self._undo_stack[-1] if self._undo_stack else None
        can_merge = (
            isinstance(top, _GeometryCommand)
            and str(getattr(top, "kind", "")) == "nudge"
            and getattr(top, "nudge_dx", None) == dx
            and getattr(top, "nudge_dy", None) == dy
            and top.page_name == page_name
            and not top.other_pages
            and [entry[0] for entry in top.entries] == [blk.bid for blk in blocks]
        )
        entries: list[tuple[int, list[float], list[float]]] = []
        for blk in blocks:
            before = list(blk.xyxy)
            after = [before[0] + dx, before[1] + dy, before[2] + dx, before[3] + dy]
            blk.xyxy = after
            _map_bubble_shape_rect(blk, before, after)
            blk.dirty = True
            entries.append((blk.bid, before, list(after)))
            self._blocks_model.notify_block(blk)
        if can_merge:
            top.entries = [
                (entry[0], entry[1], new[2])
                for entry, new in zip(top.entries, entries)
            ]
        else:
            command = _GeometryCommand("nudge", page_name, entries)
            command.nudge_dx = dx
            command.nudge_dy = dy
            self._push_geometry_command(command)
        self._mark_unsaved()
        self._refresh_page_dirty()
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        self.bubbleEditChanged.emit()
        self.geometryCommitted.emit("move")
        return True

    def _cancel_resize_preview(self) -> bool:
        session = getattr(self, "_resize_preview_session", None)
        self._resize_preview_session = None
        if not session:
            return False
        page = next(
            (p for p in self._pages if p.name == session.get("page_name")),
            None,
        )
        blk = (
            next(
                (b for b in page.blocks if b.bid == session.get("bid")),
                None,
            )
            if page is not None
            else None
        )
        if blk is None:
            return False
        before = list(session.get("before") or blk.xyxy)
        if [float(v) for v in blk.xyxy] == [float(v) for v in before]:
            return False
        blk.xyxy = before
        if page.name == self._current_page_name():
            self._blocks_model.notify_block(blk)
        self._invalidate_text_texture()
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        return True

    @Slot(result=bool)
    def cancelResizePreview(self) -> bool:
        """Drop a pending interactive resize preview without touching history."""
        return self._cancel_resize_preview()

    @Slot(int, float, float, float, float, result=bool)
    def previewResizeBlock(
        self, bid: int, x: float, y: float, w: float, h: float
    ) -> bool:
        """Apply a debounced resize preview without recording an undo step.

        The original geometry is retained in a session until ``resizeBlock``
        commits it as one transaction (or ``cancelResizePreview`` restores
        it).  Text textures are invalidated so the canvas reflows at the
        preview size instead of stretching the old bitmap.
        """
        blk = self._find_block(bid)
        if blk is None:
            return False
        page_name = self._current_page_name()
        session = getattr(self, "_resize_preview_session", None)
        if (
            session is None
            or session.get("bid") != blk.bid
            or session.get("page_name") != page_name
        ):
            self._cancel_resize_preview()
            session = {
                "page_name": page_name,
                "bid": blk.bid,
                "before": list(blk.xyxy),
            }
            self._resize_preview_session = session
        x1 = float(x)
        y1 = float(y)
        x2 = x1 + max(4.0, float(w))
        y2 = y1 + max(4.0, float(h))
        target = [x1, y1, x2, y2]
        if target == [float(v) for v in blk.xyxy]:
            return False
        blk.xyxy = target
        self._blocks_model.notify_block(blk)
        self._invalidate_text_texture()
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        return True

    @Slot(int, float, float, float, float)
    def resizeBlock(self, bid: int, x: float, y: float, w: float, h: float) -> None:
        """Commit a finished resize as one undoable geometry transaction."""
        blk = self._find_block(bid)
        if blk is None:
            return
        page_name = self._current_page_name()
        session = getattr(self, "_resize_preview_session", None)
        has_session = bool(
            session
            and session.get("bid") == blk.bid
            and session.get("page_name") == page_name
        )
        before = (
            list(session["before"])
            if has_session
            else list(blk.xyxy)
        )
        self._resize_preview_session = None
        x1 = float(x)
        y1 = float(y)
        x2 = x1 + max(4.0, float(w))
        y2 = y1 + max(4.0, float(h))
        after = [x1, y1, x2, y2]
        if after == before:
            if [float(v) for v in blk.xyxy] != [float(v) for v in before]:
                blk.xyxy = before
                self._blocks_model.notify_block(blk)
                self._invalidate_text_texture()
                self.blocksChanged.emit()
                self.repaintRequested.emit()
            return
        blk.xyxy = after
        _map_bubble_shape_rect(blk, before, after)
        blk.dirty = True
        self._blocks_model.notify_block(blk)
        self._invalidate_text_texture()
        self._push_geometry_command(
            _GeometryCommand("resize", page_name, [(bid, before, after)])
        )
        self._mark_unsaved()
        self._refresh_page_dirty()
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        self.bubbleEditChanged.emit()
        self.geometryCommitted.emit("resize")

    # ── block-level edits (shortcuts / pie menu / context) ────

    @staticmethod
    def _block_plain_text(blk: BlockRecord) -> str:
        translation = str(getattr(blk, "translation", "") or "")
        if translation:
            return translation
        rich = str(getattr(blk, "rich_text", "") or "")
        return html.unescape(re.sub(r"<[^>]+>", "", rich))

    @staticmethod
    def _clipboard():
        try:
            return QGuiApplication.clipboard()
        except Exception:
            return None

    @staticmethod
    def _block_source_font_size(blk: BlockRecord) -> float | None:
        source = _as_source_font_size(getattr(blk, "_source_font_size", None))
        if source is not None:
            return source
        raw = getattr(blk, "_detected_font_size", None)
        try:
            if raw is not None and float(raw) > 0:
                return float(raw)
        except (TypeError, ValueError):
            pass
        lines = getattr(blk, "lines", None)
        if not isinstance(lines, list) or len(lines) < 2:
            return None
        thickness: list[float] = []
        vertical = bool(getattr(blk, "vertical", False))
        for line in lines:
            if not isinstance(line, (list, tuple)):
                continue
            points = [
                (float(point[0]), float(point[1]))
                for point in line
                if isinstance(point, (list, tuple)) and len(point) >= 2
            ]
            if not points:
                continue
            if vertical:
                across = max(pt[0] for pt in points) - min(pt[0] for pt in points)
            else:
                across = max(pt[1] for pt in points) - min(pt[1] for pt in points)
            if across > 0:
                thickness.append(across)
        if not thickness:
            return None
        thickness.sort()
        middle = len(thickness) // 2
        if len(thickness) % 2:
            return float(thickness[middle])
        return (thickness[middle - 1] + thickness[middle]) / 2.0

    @Slot(float, float)
    def setCanvasCursorPos(self, page_x: float, page_y: float) -> None:
        self._canvas_cursor_x = float(page_x)
        self._canvas_cursor_y = float(page_y)

    def _canvas_cursor_page_pos(self) -> tuple[float, float]:
        if self._canvas_cursor_x or self._canvas_cursor_y:
            return self._canvas_cursor_x, self._canvas_cursor_y
        return 0.0, 0.0

    @staticmethod
    def _shifted_block_copy(
        blk: BlockRecord, dx: float, dy: float
    ) -> BlockRecord:
        clone = copy.deepcopy(blk)
        x1, y1, x2, y2 = [float(v) for v in clone.xyxy[:4]]
        clone.xyxy = [x1 + dx, y1 + dy, x2 + dx, y2 + dy]
        shape = getattr(clone, "bubble_shape", None)
        if shape is not None:
            try:
                clone.bubble_shape = shape.translated(dx, dy)
            except Exception:
                pass
        return clone

    def _copy_selected_blocks(self) -> bool:
        blocks = self._selected_blocks()
        if not blocks:
            return False
        clipboard = self._clipboard()
        if clipboard is None:
            return False
        first = blocks[0]
        x1, y1, x2, y2 = [float(v) for v in first.xyxy[:4]]
        pos_x = int(x1 + (x2 - x1) / 2.0)
        pos_y = int(y1 + (y2 - y1) / 2.0)
        copied: list[BlockRecord] = []
        texts: list[str] = []
        for blk in blocks:
            clone = self._shifted_block_copy(blk, -pos_x, -pos_y)
            clone.selected = False
            copied.append(clone)
            texts.append(self._block_plain_text(blk).strip())
        self._clipboard_blocks = copied
        clipboard.setText("\n".join(texts))
        return True

    def _paste_text_into_selected(self, blocks: list[BlockRecord], text: str) -> bool:
        n = len(blocks)
        values = [text] * n
        if n > 1:
            text_list = text.rstrip().split("\n")
            if len(text_list) > 1:
                if len(text_list) > n:
                    text_list = text_list[:n]
                elif len(text_list) < n:
                    text_list = text_list + [text_list[-1]] * (n - len(text_list))
                values = text_list
        page_name = self._current_page_name()
        entries: list[tuple[str, int, dict, dict]] = []
        changed: list[BlockRecord] = []
        for blk, value in zip(blocks, values):
            if blk.translation == value and blk.rich_text == "":
                continue
            before = _snapshot_block(blk)
            blk.translation = value
            blk.rich_text = ""
            entries.append((page_name, blk.bid, before, _snapshot_block(blk)))
            changed.append(blk)
        if not changed:
            return False
        self._push_undo_command(
            _TextCommand(
                "text",
                entries,
                label=QCoreApplication.translate("UndoCommand", "Paste"),
            )
        )
        self._after_blocks_edited(changed)
        return True

    def _paste_blocks_from_clipboard(self) -> bool:
        if not self._clipboard_blocks or not self._pages:
            return False
        if not (0 <= self._page_index < len(self._pages)):
            return False
        page = self._pages[self._page_index]
        pos_x, pos_y = self._canvas_cursor_page_pos()
        dx, dy = int(pos_x), int(pos_y)
        before_blocks = copy.deepcopy(page.blocks)
        before_raw = copy.deepcopy(page.raw_blocks)
        next_bid = max((blk.bid for blk in page.blocks), default=-1) + 1
        groups: dict[str, str] = {}
        pasted: list[BlockRecord] = []
        for source in self._clipboard_blocks:
            clone = self._shifted_block_copy(source, dx, dy)
            clone.bid = next_bid
            next_bid += 1
            clone.selected = True
            clone.dirty = True
            if clone.bubble_group is not None:
                group = str(clone.bubble_group)
                if group not in groups:
                    groups[group] = uuid.uuid4().hex
                clone.bubble_group = groups[group]
            pasted.append(clone)
        if not pasted:
            return False
        after_blocks = copy.deepcopy(page.blocks) + copy.deepcopy(pasted)
        after_raw = copy.deepcopy(page.raw_blocks) + [{} for _ in pasted]
        command = _BlocksCommand(
            "paste",
            [(page.name, before_blocks, before_raw, after_blocks, after_raw)],
        )
        self._push_undo_command(command)
        self._apply_blocks_command(command, use_before=False)
        self._set_selection({blk.bid for blk in pasted})
        return True

    def _paste_clipboard_content(self) -> bool:
        clipboard = self._clipboard()
        text = clipboard.text() if clipboard is not None else ""
        blocks = self._selected_blocks()
        if blocks:
            return self._paste_text_into_selected(blocks, str(text or ""))
        return self._paste_blocks_from_clipboard()

    def _copy_selected_source(self) -> bool:
        blocks = self._selected_blocks()
        if not blocks:
            return False
        clipboard = self._clipboard()
        if clipboard is None:
            return False
        lines = [
            _source_text_from_lines(blk.source_lines).strip().replace("\n", " ")
            for blk in blocks
        ]
        clipboard.setText("\n".join(lines))
        return True

    def _paste_source_to_selected(self) -> bool:
        blocks = self._selected_blocks()
        if not blocks:
            return False
        clipboard = self._clipboard()
        if clipboard is None:
            return False
        text_list = str(clipboard.text() or "").split("\n")
        count = min(len(blocks), len(text_list))
        if count < 1:
            return False
        page_name = self._current_page_name()
        entries: list[tuple[str, int, dict, dict]] = []
        changed: list[BlockRecord] = []
        for blk, value in zip(blocks[:count], text_list[:count]):
            new_lines = [value] if value != "" else []
            if blk.source_lines == new_lines:
                continue
            before = _snapshot_block(blk)
            blk.source_lines = new_lines
            entries.append((page_name, blk.bid, before, _snapshot_block(blk)))
            changed.append(blk)
        if not changed:
            return False
        self._push_undo_command(
            _TextCommand(
                "text",
                entries,
                label=QCoreApplication.translate("UndoCommand", "Paste Source"),
            )
        )
        self._after_blocks_edited(changed)
        return True

    @staticmethod
    def _qimage_rgba_array(image: QImage):
        import numpy as np

        if image is None or image.isNull():
            return None
        rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
        width, height = rgba.width(), rgba.height()
        if width <= 0 or height <= 0:
            return None
        stride = rgba.bytesPerLine()
        try:
            raw = bytes(rgba.constBits())
        except Exception:
            raw = rgba.bits().tobytes()
        if len(raw) < stride * height:
            return None
        arr = np.frombuffer(raw, dtype=np.uint8, count=stride * height).reshape(
            height, stride
        )
        return np.ascontiguousarray(arr[:, : width * 4]).reshape(height, width, 4).copy()

    @staticmethod
    def _array_to_rgba_qimage(array) -> QImage:
        import numpy as np

        arr = np.ascontiguousarray(array, dtype=np.uint8)
        height, width = arr.shape[:2]
        data = arr.tobytes()
        return QImage(
            data,
            width,
            height,
            width * 4,
            QImage.Format.Format_RGBA8888,
        ).copy()

    @staticmethod
    def _read_image_auto(path: str | Path) -> QImage:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        image = reader.read()
        if not image.isNull():
            return image
        return QImage(str(path))

    def _delete_selected_mask(self) -> bool:
        import math

        import numpy as np

        if not self._selected or not (0 <= self._page_index < len(self._pages)):
            return False
        if not self._directory:
            return False
        page = self._pages[self._page_index]
        mask_image = self._ensure_page_mask(page)
        if mask_image is None:
            return False
        mask_arr = self._qimage_gray_array(mask_image)
        if mask_arr is None:
            return False
        base_path = Path(page.base_path or page.original_path)
        base_image = self._read_image_auto(base_path)
        original_image = self._read_image_auto(page.original_path)
        if base_image.isNull() or original_image.isNull():
            return False
        if base_image.size() != original_image.size():
            return False
        height, width = mask_arr.shape[:2]
        if base_image.width() != width or base_image.height() != height:
            return False
        base_arr = self._qimage_rgba_array(base_image)
        original_arr = self._qimage_rgba_array(original_image)
        if base_arr is None or original_arr is None:
            return False
        selected = np.zeros((height, width), dtype=bool)
        for blk in self._selected_blocks():
            x1, y1, x2, y2 = [float(v) for v in blk.xyxy[:4]]
            if x2 < x1:
                x1, x2 = x2, x1
            if y2 < y1:
                y1, y2 = y2, y1
            if x2 - x1 < 2 or y2 - y1 < 2:
                continue
            angle = float(blk.angle or 0.0)
            cx = (x1 + x2) / 2.0
            cy = (y1 + y2) / 2.0
            half_w = (x2 - x1) / 2.0
            half_h = (y2 - y1) / 2.0
            if abs(angle) < 1e-6:
                ix1 = max(0, min(width, int(round(x1))))
                ix2 = max(0, min(width, int(round(x2))))
                iy1 = max(0, min(height, int(round(y1))))
                iy2 = max(0, min(height, int(round(y2))))
                if ix2 - ix1 < 2 or iy2 - iy1 < 2:
                    continue
                selected[iy1:iy2, ix1:ix2] |= mask_arr[iy1:iy2, ix1:ix2] > 0
                continue
            radians = math.radians(angle)
            cos_v, sin_v = math.cos(radians), math.sin(radians)
            corners = [
                (
                    cx + dx * cos_v - dy * sin_v,
                    cy + dx * sin_v + dy * cos_v,
                )
                for dx, dy in (
                    (-half_w, -half_h),
                    (half_w, -half_h),
                    (half_w, half_h),
                    (-half_w, half_h),
                )
            ]
            bx1 = max(0, min(width, int(math.floor(min(pt[0] for pt in corners)))))
            bx2 = max(0, min(width, int(math.ceil(max(pt[0] for pt in corners)))))
            by1 = max(0, min(height, int(math.floor(min(pt[1] for pt in corners)))))
            by2 = max(0, min(height, int(math.ceil(max(pt[1] for pt in corners)))))
            if bx2 - bx1 < 2 or by2 - by1 < 2:
                continue
            ys, xs = np.mgrid[by1:by2, bx1:bx2]
            dx = xs - cx
            dy = ys - cy
            local_x = dx * cos_v + dy * sin_v
            local_y = -dx * sin_v + dy * cos_v
            inside = (np.abs(local_x) <= half_w + 1e-6) & (
                np.abs(local_y) <= half_h + 1e-6
            )
            selected[by1:by2, bx1:bx2] |= inside & (
                mask_arr[by1:by2, bx1:bx2] > 0
            )
        if not selected.any():
            return False
        ys, xs = np.nonzero(selected)
        base_arr[ys, xs, :] = original_arr[ys, xs, :]
        mask_arr = mask_arr.copy()
        mask_arr[ys, xs] = 0
        after_image = self._array_to_rgba_qimage(base_arr)
        after_bytes = self._qimage_to_png_bytes(after_image)
        if not after_bytes:
            return False
        target_rel = f"inpainted/{Path(page.name).stem}.png"
        target = Path(self._directory) / target_rel
        before_bytes = target.read_bytes() if target.is_file() else None
        before_base = str(page.base_path or page.original_path)
        command = _InpaintCommand(
            "delete_mask",
            [
                (
                    page.name,
                    before_bytes,
                    after_bytes,
                    before_base,
                    str(target),
                    target_rel,
                )
            ],
            label=QCoreApplication.translate("UndoCommand", "Delete mask"),
            mask_page_name=page.name,
            mask_before=mask_image.copy().convertToFormat(
                QImage.Format.Format_Grayscale8
            ),
            mask_after=self._array_to_gray_qimage(mask_arr),
        )
        self._last_mask_paint = None
        self._push_undo_command(command)
        self._apply_inpaint_command(command, use_before=False)
        return True

    @Slot(int, float, result=bool)
    def setBlockAngle(self, bid: int, angle: float) -> bool:
        blk = self._find_block(int(bid))
        if blk is None:
            return False
        before = float(blk.angle or 0.0)
        after = float(angle)
        if abs(after - before) < 1e-6:
            return False
        blk.angle = after
        blk.dirty = True
        self._blocks_model.notify_block(blk)
        command = _AngleCommand(
            "angle", self._current_page_name(), [(blk.bid, before, after)]
        )
        self._push_undo_command(command)
        self._after_blocks_edited([blk])
        return True

    @Slot(float, float, float, float, result=int)
    def createTextBlockAt(
        self, x1: float, y1: float, x2: float, y2: float
    ) -> int:
        """Create a manual text block from a canvas drag (one undo command)."""
        if not (self._pages and 0 <= self._page_index < len(self._pages)):
            return -1
        page = self._pages[self._page_index]
        left, right = sorted((float(x1), float(x2)))
        top, bottom = sorted((float(y1), float(y2)))
        width, height = page.width, page.height
        if width > 0 and height > 0:
            left = max(0.0, min(float(width - 1), left))
            right = max(0.0, min(float(width), right))
            top = max(0.0, min(float(height - 1), top))
            bottom = max(0.0, min(float(height), bottom))
        ix1, iy1, ix2, iy2 = (
            int(round(left)),
            int(round(top)),
            int(round(right)),
            int(round(bottom)),
        )
        if ix2 - ix1 <= 1 or iy2 - iy1 <= 1:
            return -1
        next_bid = max((blk.bid for blk in page.blocks), default=-1) + 1
        global_fmt = getattr(pcfg, "global_fontformat", None)
        font_format = copy.deepcopy(global_fmt) if global_fmt is not None else None
        blk = BlockRecord(
            next_bid,
            [float(ix1), float(iy1), float(ix2), float(iy2)],
            source_lines=[],
            translation="",
            font_format=font_format,
            src_is_vertical=bool(getattr(global_fmt, "vertical", False)),
        )
        blk.lines = [
            [
                [float(ix1), float(iy1)],
                [float(ix2), float(iy1)],
                [float(ix2), float(iy2)],
                [float(ix1), float(iy2)],
            ]
        ]
        blk.selected = True
        blk.dirty = True
        before_blocks = copy.deepcopy(page.blocks)
        before_raw = copy.deepcopy(page.raw_blocks)
        after_blocks = copy.deepcopy(page.blocks) + [copy.deepcopy(blk)]
        after_raw = copy.deepcopy(page.raw_blocks) + [{}]
        command = _BlocksCommand(
            "create",
            [
                (
                    page.name,
                    before_blocks,
                    before_raw,
                    after_blocks,
                    after_raw,
                )
            ],
        )
        self._push_undo_command(command)
        self._apply_blocks_command(command, use_before=False)
        self._set_selection({next_bid})
        self._set_status(QCoreApplication.translate("UndoCommand", "Create Text Block"))
        return next_bid

    def _reset_selected_angle(self) -> bool:
        entries: list[tuple[int, float, float]] = []
        changed: list[BlockRecord] = []
        for blk in self._selected_blocks():
            angle = float(blk.angle or 0.0)
            if angle == 0.0:
                continue
            entries.append((blk.bid, angle, 0.0))
            blk.angle = 0.0
            blk.dirty = True
            changed.append(blk)
        if not changed:
            return False
        command = _AngleCommand("angle", self._current_page_name(), entries)
        self._push_undo_command(command)
        self._after_blocks_edited(changed)
        return True

    def _squeeze_selected_blocks(self) -> bool:
        if not self._selected_blocks():
            return False
        page_name = self._current_page_name()
        geometry: list[tuple[str, int, list[float], list[float]]] = []
        changed: list[BlockRecord] = []
        for blk in self._selected_blocks():
            if not self._block_plain_text(blk).strip():
                continue
            before_xy = [float(v) for v in blk.xyxy[:4]]
            after_xy = [float(v) for v in self._squeezed_rect(blk)]
            if all(abs(a - b) <= 0.01 for a, b in zip(before_xy, after_xy)):
                continue
            blk.xyxy = after_xy
            blk.dirty = True
            geometry.append((page_name, blk.bid, before_xy, list(after_xy)))
            changed.append(blk)
        if not changed:
            return False
        self._push_undo_command(
            _TextCommand(
                "text",
                [],
                geometry=geometry,
                label=QCoreApplication.translate("UndoCommand", "Squeeze"),
            )
        )
        self._after_blocks_edited(changed)
        return True

    def _auto_layout_selected_blocks(self) -> bool:
        if not self._selected_blocks():
            return False
        from .block_auto_layout import AutoLayoutFit, limit_dialogue_sizes
        from .block_text_renderer import flow_profile_for_block

        eligible: list[BlockRecord] = []
        for blk in self._selected_blocks():
            if not (
                blk.bubble_layout or getattr(blk, "det_model", None) == "koharu"
            ):
                continue
            if not self._block_plain_text(blk).strip():
                continue
            eligible.append(blk)
        if not eligible:
            return False
        page_name = self._current_page_name()
        snapshots = [
            (
                blk,
                _snapshot_block(blk),
                [float(v) for v in blk.xyxy[:4]],
            )
            for blk in eligible
        ]
        targets: list[QRectF] = []
        for blk in eligible:
            if int(blk.alignment) != 1:
                blk.alignment = 1
            if blk.bubble_layout and blk.bubble_shape is not None:
                fx, fy, fw, fh = blk.bubble_shape.frame
                targets.append(
                    QRectF(float(fx), float(fy), float(fw), float(fh))
                )
            else:
                x1, y1, x2, y2 = [float(v) for v in blk.xyxy[:4]]
                targets.append(
                    QRectF(
                        x1,
                        y1,
                        max(1.0, x2 - x1),
                        max(1.0, y2 - y1),
                    )
                )
        auto_size = int(getattr(pcfg, "let_fntsize_flag", 0) or 0) == 0
        try:
            if auto_size:
                fits = []
                for blk, target in zip(eligible, targets):
                    cap = self._block_source_font_size(blk)
                    if cap is None or cap <= 0:
                        cap = max(float(blk.font_size), 4.0)
                    fits.append(
                        AutoLayoutFit(
                            blk,
                            target,
                            flow_profile_for_block(blk),
                            cap,
                        )
                    )
                if (
                    bool(getattr(pcfg, "consistent_dialogue_size", False))
                    and len(eligible) > 1
                ):
                    limit_dialogue_sizes(fits)
                for fit in fits:
                    blk = fit.blk
                    if abs(float(blk.font_size) - float(fit.target)) > 0.05:
                        blk.font_size = fit.target
            for blk, target in zip(eligible, targets):
                rect = [
                    float(target.x()),
                    float(target.y()),
                    float(target.x() + target.width()),
                    float(target.y() + target.height()),
                ]
                if any(abs(a - b) > 0.01 for a, b in zip(blk.xyxy, rect)):
                    blk.xyxy = rect
        except Exception:
            for blk, before_snap, before_xy in snapshots:
                _restore_block_snapshot(blk, before_snap)
                blk.xyxy = before_xy
            raise
        entries: list[tuple[str, int, dict, dict]] = []
        geometry: list[tuple[str, int, list[float], list[float]]] = []
        changed: list[BlockRecord] = []
        for blk, before_snap, before_xy in snapshots:
            after = _snapshot_block(blk)
            after_xy = [float(v) for v in blk.xyxy[:4]]
            if before_snap != after:
                entries.append((page_name, blk.bid, before_snap, after))
            moved = any(
                abs(a - b) > 0.01 for a, b in zip(before_xy, after_xy)
            )
            if moved:
                geometry.append((page_name, blk.bid, before_xy, after_xy))
            if before_snap != after or moved:
                blk.dirty = True
                changed.append(blk)
        if not changed:
            return False
        self._push_undo_command(
            _TextCommand(
                "text",
                entries,
                geometry=geometry,
                label=QCoreApplication.translate("Canvas", "Auto layout"),
            )
        )
        self._after_blocks_edited(changed)
        return True

    def _align_selected_blocks(self, operation: str) -> bool:
        blocks = self._selected_blocks()
        if len(blocks) < 2:
            return False
        data = [(blk, [float(v) for v in blk.xyxy[:4]]) for blk in blocks]
        if operation == "left":
            target = min(rect[0] for _, rect in data)
            deltas = [(target - rect[0], 0.0) for _, rect in data]
        elif operation == "right":
            target = max(rect[2] for _, rect in data)
            deltas = [(target - rect[2], 0.0) for _, rect in data]
        elif operation == "top":
            target = min(rect[1] for _, rect in data)
            deltas = [(0.0, target - rect[1]) for _, rect in data]
        elif operation == "bottom":
            target = max(rect[3] for _, rect in data)
            deltas = [(0.0, target - rect[3]) for _, rect in data]
        elif operation == "hcenter":
            target = sum((rect[0] + rect[2]) / 2.0 for _, rect in data) / len(data)
            deltas = [(target - (rect[0] + rect[2]) / 2.0, 0.0) for _, rect in data]
        elif operation == "vcenter":
            target = sum((rect[1] + rect[3]) / 2.0 for _, rect in data) / len(data)
            deltas = [(0.0, target - (rect[1] + rect[3]) / 2.0) for _, rect in data]
        elif operation in ("dist_h", "dist_v"):
            if len(data) < 3:
                return False
            horizontal = operation == "dist_h"
            ordered = sorted(
                data,
                key=lambda item: item[1][0] if horizontal else item[1][1],
            )
            index = 0 if horizontal else 1
            extent = 2 if horizontal else 3
            sizes = [rect[extent] - rect[index] for _, rect in ordered]
            start = ordered[0][1][index]
            end = ordered[-1][1][extent]
            gap = (end - start - sum(sizes)) / (len(ordered) - 1)
            cursor = start
            targets: dict[int, float] = {}
            for (blk, rect), size in zip(ordered, sizes):
                targets[blk.bid] = cursor - rect[index]
                cursor += size + gap
            deltas = [
                (targets[blk.bid], 0.0)
                if horizontal
                else (0.0, targets[blk.bid])
                for blk, _rect in data
            ]
        else:
            return False
        entries: list[tuple[int, list[float], list[float]]] = []
        for (blk, before), (dx, dy) in zip(data, deltas):
            if abs(dx) <= 0.5 and abs(dy) <= 0.5:
                continue
            after = [
                before[0] + dx,
                before[1] + dy,
                before[2] + dx,
                before[3] + dy,
            ]
            entries.append((blk.bid, before, after))
        if not entries:
            return False
        command = _GeometryCommand("align", self._current_page_name(), entries)
        self._push_undo_command(command)
        self._apply_geometry_entries(command, use_before=False)
        return True

    @Slot()
    def mergeSelectedBlocks(self) -> None:
        if not self._text_edit_mode:
            return
        selected = self._selected_blocks()
        if len(selected) < 2 or not self._pages:
            return
        page = self._pages[self._page_index]
        selected_ids = {blk.bid for blk in selected}
        survivor_id = selected[0].bid
        x1s = [float(blk.xyxy[0]) for blk in selected]
        y1s = [float(blk.xyxy[1]) for blk in selected]
        x2s = [float(blk.xyxy[2]) for blk in selected]
        y2s = [float(blk.xyxy[3]) for blk in selected]
        translations = [
            str(blk.translation or "").strip()
            for blk in selected
            if str(blk.translation or "").strip()
        ]
        all_lines: list = []
        for blk in selected:
            if isinstance(blk.lines, list):
                all_lines.extend(copy.deepcopy(blk.lines))
        merged = copy.deepcopy(selected[0])
        merged.source_lines = [
            _source_text_from_lines(blk.source_lines) for blk in selected
        ]
        merged.translation = "\n".join(translations)
        merged.rich_text = "<br>".join(
            str(blk.rich_text or "") for blk in selected
        )
        merged.xyxy = [min(x1s), min(y1s), max(x2s), max(y2s)]
        merged.lines = all_lines
        merged.merged = True
        merged.selected = True
        merged.dirty = True
        before_blocks = copy.deepcopy(page.blocks)
        before_raw = copy.deepcopy(page.raw_blocks)
        raw_by_bid: dict[int, dict] = {}
        for index, blk in enumerate(page.blocks):
            raw = (
                page.raw_blocks[index]
                if index < len(page.raw_blocks)
                and isinstance(page.raw_blocks[index], dict)
                else {}
            )
            raw_by_bid[blk.bid] = copy.deepcopy(raw)
        after_blocks: list[BlockRecord] = []
        for blk in page.blocks:
            if blk.bid == survivor_id:
                after_blocks.append(merged)
            elif blk.bid not in selected_ids:
                after_blocks.append(copy.deepcopy(blk))
        after_raw = [
            copy.deepcopy(raw_by_bid.get(blk.bid, {})) for blk in after_blocks
        ]
        command = _BlocksCommand(
            "merge",
            [
                (
                    page.name,
                    before_blocks,
                    before_raw,
                    after_blocks,
                    after_raw,
                )
            ],
        )
        self._push_undo_command(command)
        self._apply_blocks_command(command, use_before=False)

    @Slot(str)
    def moveSelectedBlocks(self, mode: str) -> None:
        if not self._text_edit_mode or not self._pages:
            return
        blocks = self.current_blocks()
        n = len(blocks)
        if n < 2 or not self._selected:
            return
        selected_idxs = sorted(
            index
            for index, blk in enumerate(blocks)
            if blk.bid in self._selected
        )
        num_selected = len(selected_idxs)
        if num_selected == 0 or num_selected == n:
            return
        selected_set = set(selected_idxs)
        first_selected = selected_idxs[0]
        last_selected = selected_idxs[-1]
        others = [index for index in range(n) if index not in selected_set]
        mode = str(mode or "")
        if mode == "top":
            if first_selected == 0:
                return
            insert_at = 0
        elif mode == "bottom":
            if last_selected == n - 1:
                return
            insert_at = len(others)
        elif mode == "up":
            if first_selected == 0:
                return
            insert_at = first_selected - 1
        elif mode == "down":
            if first_selected + num_selected >= n:
                return
            insert_at = first_selected + 1
        else:
            return
        insert_at = max(0, min(insert_at, len(others)))
        result_indices = others[:insert_at] + selected_idxs + others[insert_at:]
        if len(result_indices) != n:
            return
        before_ids = [blk.bid for blk in blocks]
        after_ids = [blocks[index].bid for index in result_indices]
        if after_ids == before_ids:
            return
        command = _OrderCommand("move", self._current_page_name(), before_ids, after_ids)
        self._push_undo_command(command)
        self._apply_order_command(command, use_before=False)

    @Slot(int, result=bool)
    def reorderSelectedBlocksBefore(self, row: int) -> bool:
        if not self._text_edit_mode or not self._pages:
            return False
        blocks = self.current_blocks()
        n = len(blocks)
        if n < 2 or not self._selected:
            return False
        selected_idxs = sorted(
            index
            for index, blk in enumerate(blocks)
            if blk.bid in self._selected
        )
        num_selected = len(selected_idxs)
        if num_selected == 0 or num_selected == n:
            return False
        selected_set = set(selected_idxs)
        target_row = max(0, min(n, int(row)))
        if target_row in selected_set:
            return False
        others = [index for index in range(n) if index not in selected_set]
        insert_at = sum(1 for index in others if index < target_row)
        result_indices = (
            others[:insert_at] + selected_idxs + others[insert_at:]
        )
        before_ids = [blk.bid for blk in blocks]
        after_ids = [blocks[index].bid for index in result_indices]
        if after_ids == before_ids:
            return False
        command = _OrderCommand(
            "reorder", self._current_page_name(), before_ids, after_ids
        )
        self._push_undo_command(command)
        self._apply_order_command(command, use_before=False)
        return True

    def _current_page_name(self) -> str:
        if 0 <= self._page_index < len(self._pages):
            return self._pages[self._page_index].name
        return ""

    def _push_geometry_command(self, command: _GeometryCommand) -> None:
        self._push_undo_command(command)

    def _push_undo_command(self, command, *, _from_session: bool = False) -> None:
        if self._interactive_suppress:
            return
        if not _from_session:
            self.commitTextEdit()
        limit = int(getattr(pcfg, "undo_steps_limit", 0) or 0)
        if self._saved_history_index > len(self._undo_stack):
            self._saved_history_index = -1
        self._undo_stack.append(command)
        if limit > 0 and len(self._undo_stack) > limit:
            drop = len(self._undo_stack) - limit
            del self._undo_stack[:drop]
            if self._saved_history_index >= 0:
                self._saved_history_index = max(0, self._saved_history_index - drop)
        self._redo_stack.clear()
        self.undoStateChanged.emit()

    @Property(bool, notify=undoStateChanged)
    def canUndo(self) -> bool:
        return bool(self._undo_stack)

    @Property(bool, notify=undoStateChanged)
    def canRedo(self) -> bool:
        return bool(self._redo_stack)

    @Property("QVariantList", notify=undoStateChanged)
    def historyEntries(self) -> list[dict]:
        entries: list[dict] = []
        states: list[tuple[object, bool]] = [
            (command, True) for command in self._undo_stack
        ]
        states.extend((command, False) for command in reversed(self._redo_stack))
        position = 0
        last_page: str | None = None
        for command, applied in states:
            position += 1
            page = _command_page_name(command) or "—"
            if page != last_page:
                entries.append(
                    {
                        "index": 0,
                        "label": page,
                        "kind": "header",
                        "applied": True,
                        "header": True,
                        "page": page,
                        "saved": False,
                    }
                )
                last_page = page
            entries.append(
                {
                    "index": position,
                    "label": _command_label(command),
                    "kind": str(getattr(command, "kind", "") or ""),
                    "applied": applied,
                    "header": False,
                    "page": page,
                    "saved": bool(
                        self._saved_history_index >= 0
                        and position == self._saved_history_index
                    ),
                }
            )
        return entries

    @Property(int, notify=undoStateChanged)
    def currentHistoryIndex(self) -> int:
        return len(self._undo_stack)

    @Property(int, notify=undoStateChanged)
    def historyCount(self) -> int:
        return len(self._undo_stack) + len(self._redo_stack)

    @Slot(int)
    def jumpHistory(self, index: int) -> bool:
        target = max(0, min(int(index), len(self._undo_stack) + len(self._redo_stack)))
        while len(self._undo_stack) > target:
            if not self._undo_stack:
                break
            command = self._undo_stack.pop()
            self._apply_command(command, use_before=True)
            self._redo_stack.append(command)
            self.undoStateChanged.emit()
        while len(self._undo_stack) < target:
            if not self._redo_stack:
                break
            command = self._redo_stack.pop()
            self._apply_command(command, use_before=False)
            self._undo_stack.append(command)
            self.undoStateChanged.emit()
        return len(self._undo_stack) == target

    def _apply_text_entries(
        self, command: _TextCommand, *, use_before: bool, switch_page: bool = True
    ) -> None:
        page_names = {entry[0] for entry in command.entries}
        page_names.update(entry[0] for entry in command.geometry)
        if switch_page and len(page_names) == 1:
            page_name = next(iter(page_names))
            page_index = next(
                (i for i, page in enumerate(self._pages) if page.name == page_name),
                -1,
            )
            if page_index < 0:
                return
            if page_index != self._page_index:
                self._select_page(page_index)
        changed_any = False
        for page_name, bid, before, after in command.entries:
            page = next((p for p in self._pages if p.name == page_name), None)
            if page is None:
                continue
            blk = next((b for b in page.blocks if b.bid == bid), None)
            if blk is None:
                continue
            _restore_block_snapshot(blk, before if use_before else after)
            blk.dirty = True
            changed_any = True
            if page.name == self._current_page_name():
                self._blocks_model.notify_block(blk)
        for page_name, bid, before_xy, after_xy in command.geometry:
            page = next((p for p in self._pages if p.name == page_name), None)
            if page is None:
                continue
            blk = next((b for b in page.blocks if b.bid == bid), None)
            if blk is None:
                continue
            blk.xyxy = list(before_xy if use_before else after_xy)
            blk.dirty = True
            changed_any = True
            if page.name == self._current_page_name():
                self._blocks_model.notify_block(blk)
        if not changed_any:
            return
        self._invalidate_text_texture()
        self._mark_unsaved()
        self._refresh_page_dirty()
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        self.textPanelChanged.emit()
        self.bubbleEditChanged.emit()
        self._refresh_search_after_edit()

    def _apply_mask_command(
        self, command: _MaskCommand, *, use_before: bool
    ) -> None:
        page_index = next(
            (i for i, page in enumerate(self._pages) if page.name == command.page_name),
            -1,
        )
        if page_index < 0:
            return
        if page_index != self._page_index:
            self._select_page(page_index)
        page = self._pages[page_index]
        image = command.before if use_before else command.after
        page.mask_image = image.copy().convertToFormat(
            QImage.Format.Format_Grayscale8
        )
        self._mask_revision += 1
        if self._directory:
            self._persist_page_mask(page)
        self._mark_unsaved()
        self.maskChanged.emit()
        self.repaintRequested.emit()

    def _apply_geometry_entries(
        self, command: _GeometryCommand, *, use_before: bool
    ) -> None:
        page_groups = [(command.page_name, command.entries)] + list(command.other_pages)
        page_groups = [(name, entries) for name, entries in page_groups if entries]
        if not page_groups:
            return
        if len(page_groups) == 1:
            page_index = next(
                (i for i, page in enumerate(self._pages) if page.name == page_groups[0][0]),
                -1,
            )
            if page_index < 0:
                return
            if page_index != self._page_index:
                self._select_page(page_index)
        current_name = self._current_page_name()
        changed_any = False
        for page_name, entries in page_groups:
            page = next((p for p in self._pages if p.name == page_name), None)
            if page is None:
                continue
            by_id = {blk.bid: blk for blk in page.blocks}
            for bid, before, after in entries:
                blk = by_id.get(bid)
                if blk is None:
                    continue
                source_rect = after if use_before else before
                target_rect = before if use_before else after
                blk.xyxy = list(target_rect)
                _map_bubble_shape_rect(blk, source_rect, target_rect)
                blk.dirty = True
                changed_any = True
                if page_name == current_name:
                    self._blocks_model.notify_block(blk)
        if changed_any:
            self._mark_unsaved()
            self._refresh_page_dirty()
            self.blocksChanged.emit()
            self.repaintRequested.emit()
            self.bubbleEditChanged.emit()

    def _apply_angle_command(
        self, command: _AngleCommand, *, use_before: bool
    ) -> None:
        page_index = next(
            (i for i, page in enumerate(self._pages) if page.name == command.page_name),
            -1,
        )
        if page_index < 0:
            return
        if page_index != self._page_index:
            self._select_page(page_index)
        page = self._pages[page_index]
        by_id = {blk.bid: blk for blk in page.blocks}
        changed_any = False
        for bid, before, after in command.entries:
            blk = by_id.get(bid)
            if blk is None:
                continue
            blk.angle = float(before if use_before else after)
            blk.dirty = True
            changed_any = True
            if page.name == self._current_page_name():
                self._blocks_model.notify_block(blk)
        if changed_any:
            self._invalidate_text_texture()
            self._mark_unsaved()
            self._refresh_page_dirty()
            self.blocksChanged.emit()
            self.repaintRequested.emit()
            self.bubbleEditChanged.emit()

    def _selection_ids(self) -> set[int]:
        return set(self._selected)

    def _sync_selection_after_structure_change(self, page: PageData) -> None:
        if page.name != self._current_page_name():
            return
        valid = {blk.bid for blk in page.blocks}
        removed = self._selected - valid
        if removed:
            self._selected &= valid
            self.selectionChanged.emit()
            self.selectedBlockCountChanged.emit()
            self.textPanelChanged.emit()
        for blk in page.blocks:
            blk.selected = blk.bid in self._selected

    def _apply_blocks_command(
        self, command: _BlocksCommand, *, use_before: bool
    ) -> None:
        changed_any = False
        current_name = self._current_page_name()
        for page_name, before_blocks, before_raw, after_blocks, after_raw in command.pages:
            page = next((p for p in self._pages if p.name == page_name), None)
            if page is None:
                continue
            page.blocks = copy.deepcopy(before_blocks if use_before else after_blocks)
            page.raw_blocks = copy.deepcopy(before_raw if use_before else after_raw)
            for blk in page.blocks:
                blk.dirty = True
            changed_any = True
            if page_name == current_name:
                self._blocks_model.set_blocks(page.blocks)
                self._sync_selection_after_structure_change(page)
        if command.image_entry is not None or command.mask_page_name:
            inpaint_command = _InpaintCommand(
                "inpaint",
                [command.image_entry] if command.image_entry is not None else [],
                mask_page_name=command.mask_page_name,
                mask_before=command.mask_before,
                mask_after=command.mask_after,
            )
            self._apply_inpaint_command(inpaint_command, use_before=use_before)
            changed_any = True
        if not changed_any:
            return
        self._invalidate_text_texture()
        self._mark_unsaved()
        self._refresh_page_dirty()
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        self.textPanelChanged.emit()
        self.bubbleEditChanged.emit()
        self._refresh_search_after_edit()

    def _apply_order_command(
        self, command: _OrderCommand, *, use_before: bool
    ) -> None:
        page = next((p for p in self._pages if p.name == command.page_name), None)
        if page is None:
            return
        ids = command.before_ids if use_before else command.after_ids
        by_id = {blk.bid: blk for blk in page.blocks}
        raw_by_bid = {}
        for i, blk in enumerate(page.blocks):
            raw = (
                page.raw_blocks[i]
                if i < len(page.raw_blocks) and isinstance(page.raw_blocks[i], dict)
                else {}
            )
            raw_by_bid[blk.bid] = raw
        ordered = [by_id[bid] for bid in ids if bid in by_id]
        seen = {blk.bid for blk in ordered}
        ordered.extend(blk for blk in page.blocks if blk.bid not in seen)
        page.blocks = ordered
        page.raw_blocks = [raw_by_bid.get(blk.bid, {}) for blk in ordered]
        for blk in page.blocks:
            blk.dirty = True
        if page.name == self._current_page_name():
            self._blocks_model.set_blocks(page.blocks)
            self._sync_selection_after_structure_change(page)
        self._invalidate_text_texture()
        self._mark_unsaved()
        self._refresh_page_dirty()
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        self.textPanelChanged.emit()
        self.bubbleEditChanged.emit()
        self._refresh_search_after_edit()

    def _apply_inpaint_command(
        self, command: _InpaintCommand, *, use_before: bool
    ) -> None:
        changed_any = False
        current_reload = False
        for entry in command.entries:
            page_name, before_bytes, after_bytes, before_base, after_base = entry[:5]
            target_rel = entry[5] if len(entry) > 5 and entry[5] else None
            page = next((p for p in self._pages if p.name == page_name), None)
            if page is None or not self._directory:
                continue
            target = (
                Path(self._directory) / str(target_rel)
                if target_rel
                else Path(self._directory) / "inpainted" / page.name
            )
            data = before_bytes if use_before else after_bytes
            try:
                if data is None:
                    if target.exists():
                        target.unlink()
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
                    tmp.write_bytes(data)
                    os.replace(tmp, target)
            except Exception as exc:
                self._error = str(exc)
                continue
            page.base_path = before_base if use_before else after_base
            page_idx = self._page_index_by_name(page_name)
            with self._cache_lock:
                for key in [("base", page_idx), ("orig", page_idx)]:
                    self._image_cache.pop(key, None)
                thumb_keys = [key for key in self._thumb_cache if key[0] == page_idx]
                for key in thumb_keys:
                    self._thumb_cache.pop(key, None)
            changed_any = True
            if page_idx == self._page_index:
                current_reload = True
        mask_changed = False
        if command.mask_page_name:
            mask_page = next(
                (p for p in self._pages if p.name == command.mask_page_name),
                None,
            )
            mask_image = command.mask_before if use_before else command.mask_after
            if mask_page is not None and mask_image is not None:
                mask_page.mask_image = mask_image.copy().convertToFormat(
                    QImage.Format.Format_Grayscale8
                )
                self._mask_revision += 1
                if self._directory:
                    self._persist_page_mask(mask_page)
                mask_changed = True
        text_changed = False
        if command.text_entries:
            for page_name, bid, before, after in command.text_entries:
                page = next((p for p in self._pages if p.name == page_name), None)
                if page is None:
                    continue
                blk = next((b for b in page.blocks if b.bid == bid), None)
                if blk is None:
                    continue
                _restore_block_snapshot(blk, before if use_before else after)
                blk.dirty = True
                text_changed = True
                if page.name == self._current_page_name():
                    self._blocks_model.notify_block(blk)
            if text_changed:
                self._invalidate_text_texture()
                self._refresh_page_dirty()
        if not changed_any and not mask_changed and not text_changed:
            return
        if current_reload and 0 <= self._page_index < len(self._pages):
            self._request_page_images(self._page_index)
        self._mark_unsaved()
        if mask_changed:
            self.maskChanged.emit()
        if text_changed:
            self.blocksChanged.emit()
            self.textPanelChanged.emit()
            self.bubbleEditChanged.emit()
            self._refresh_search_after_edit()
        self.repaintRequested.emit()

    def _apply_command(self, command, *, use_before: bool) -> None:
        if isinstance(command, _GeometryCommand):
            self._apply_geometry_entries(command, use_before=use_before)
        elif isinstance(command, _AngleCommand):
            self._apply_angle_command(command, use_before=use_before)
        elif isinstance(command, _TextCommand):
            snapshots = getattr(command, "style_snapshots", None)
            if snapshots:
                self.restore_style_snapshots(snapshots, use_before=use_before)
            self._apply_text_entries(command, use_before=use_before)
        elif isinstance(command, _MaskCommand):
            self._apply_mask_command(command, use_before=use_before)
        elif isinstance(command, _BlocksCommand):
            self._apply_blocks_command(command, use_before=use_before)
        elif isinstance(command, _OrderCommand):
            self._apply_order_command(command, use_before=use_before)
        elif isinstance(command, _InpaintCommand):
            self._apply_inpaint_command(command, use_before=use_before)
        elif isinstance(command, _DrawingCommand):
            self._apply_drawing_command(command, use_before=use_before)

    @Slot()
    def undo(self) -> None:
        self.commitTextEdit()
        self._cancel_resize_preview()
        if not self._undo_stack:
            return
        command = self._undo_stack.pop()
        self._apply_command(command, use_before=True)
        self._redo_stack.append(command)
        self.undoStateChanged.emit()

    @Slot()
    def redo(self) -> None:
        self.commitTextEdit()
        self._cancel_resize_preview()
        if not self._redo_stack:
            return
        command = self._redo_stack.pop()
        self._apply_command(command, use_before=False)
        self._undo_stack.append(command)
        self.undoStateChanged.emit()

    def _mark_unsaved(self) -> None:
        if self._save_state:
            return
        self._save_state = QCoreApplication.translate("MainWindow", "unsaved")
        self.titleTextChanged.emit()

    # ── shortcuts / fits ──────────────────────────────────────

    @Slot()
    def requestFitToWindow(self) -> None:
        self.fitRequested.emit()

    @Slot()
    def requestZoomIn(self) -> None:
        self.zoomInRequested.emit()

    @Slot()
    def requestZoomOut(self) -> None:
        self.zoomOutRequested.emit()

    # ── page helpers ──────────────────────────────────────────

    @Slot(int, result=str)
    def pageNameAt(self, index: int) -> str:
        i = int(index)
        if 0 <= i < len(self._pages):
            return self._pages[i].name
        return ""

    def _page_index_by_name(self, name: str) -> int:
        return next(
            (i for i, page in enumerate(self._pages) if page.name == name), -1
        )

    # ── About info (no launch import: launch imports utils/Qt at module scope) ──

    def _load_app_info(self) -> tuple[str, str, str]:
        if self._app_info is not None:
            return self._app_info
        try:
            from utils.version import APP_VERSION
        except Exception:
            APP_VERSION = "0.0.0"
        repo = Path(__file__).resolve().parent.parent
        commit = "?"
        branch = "main"
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--short=8", "HEAD"],
                cwd=str(repo),
                capture_output=True,
                text=True,
                timeout=4,
            )
            if result.returncode == 0 and result.stdout.strip():
                commit = result.stdout.strip()
        except Exception:
            pass
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=str(repo),
                capture_output=True,
                text=True,
                timeout=4,
            )
            if result.returncode == 0 and result.stdout.strip():
                branch = result.stdout.strip()
        except Exception:
            pass
        self._app_info = (str(APP_VERSION), branch, commit)
        return self._app_info

    @Property(str, notify=aboutInfoChanged)
    def appVersion(self) -> str:
        return self._load_app_info()[0]

    @Property(str, notify=aboutInfoChanged)
    def appBranch(self) -> str:
        return self._load_app_info()[1]

    @Property(str, notify=aboutInfoChanged)
    def appCommit(self) -> str:
        return self._load_app_info()[2]

    # ── Normalize Breaks ──────────────────────────────────────

    def _squeezed_rect(self, blk: BlockRecord) -> list[float]:
        text = self._block_plain_text(blk)
        lines = text.split("\n") or [""]
        from PySide6.QtGui import QGuiApplication

        needed_w = needed_h = None
        if QGuiApplication.instance() is not None:
            try:
                from .block_text_renderer import (
                    block_effect_padding,
                    measure_block_layout,
                )

                measure = measure_block_layout(
                    blk,
                    QRectF(0.0, 0.0, 1e7, 1e7),
                    max(4.0, float(blk.font_size)),
                    flow_profile=None,
                )
                if measure.width > 0.0 and measure.height > 0.0:
                    pad = max(0.0, float(block_effect_padding(blk)))
                    needed_w = float(measure.width) + 2.0 * pad
                    needed_h = float(measure.height) + 2.0 * pad
            except Exception:
                needed_w = needed_h = None
        if needed_w is None or needed_h is None:
            font = QFont(blk.font_family or "Microsoft YaHei UI")
            font.setPixelSize(max(4, int(round(blk.font_size))))
            font.setBold(blk.font_weight >= 600)
            font.setItalic(bool(blk.italic))
            if QGuiApplication.instance() is None:
                fm = None
                char_w = blk.font_size * 0.8
                line_h = blk.font_size * 1.2
            else:
                fm = QFontMetricsF(font)
                char_w = 0.0
                line_h = 0.0
            if blk.vertical:
                col_w = max(1.0, blk.font_size * max(1.0, blk.line_spacing))
                needed_w = max(1, len(lines)) * col_w
                max_chars = max(1, max(len(line) for line in lines))
                needed_h = (
                    max_chars * blk.font_size * max(0.5, blk.letter_spacing)
                )
            elif fm is not None:
                needed_w = max(
                    1.0, max(fm.horizontalAdvance(line) for line in lines)
                )
                needed_h = (
                    max(1, len(lines))
                    * max(1.0, fm.height())
                    * max(1.0, blk.line_spacing)
                )
            else:
                needed_w = max(
                    1.0, max(len(line) for line in lines) * char_w
                )
                needed_h = (
                    max(1, len(lines)) * line_h * max(1.0, blk.line_spacing)
                )
            needed_w += 6.0
            needed_h += 6.0
        needed_w = float(max(8, int(math.ceil(needed_w))))
        needed_h = float(max(8, int(math.ceil(needed_h))))
        x1, y1, x2, y2 = blk.xyxy
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        nx1 = cx - needed_w / 2.0
        ny1 = cy - needed_h / 2.0
        return [nx1, ny1, nx1 + needed_w, ny1 + needed_h]

    @Slot(bool, "QVariantList", str, bool, result=str)
    def applyNormalizeBreaks(
        self,
        all_pages: bool,
        page_indices,
        mode: str,
        squeeze: bool,
    ) -> str:
        if not self._pages:
            self._set_status(QCoreApplication.translate("MainWindow", "No pages in project"))
            return ""
        if all_pages:
            indices = list(range(len(self._pages)))
        else:
            seen: set[int] = set()
            indices = []
            for raw in page_indices or []:
                idx = _as_int(raw, -1)
                if 0 <= idx < len(self._pages) and idx not in seen:
                    seen.add(idx)
                    indices.append(idx)
        mode = "delete" if str(mode) == "delete" else "space"
        processed = 0
        skipped = 0
        text_entries: list[tuple[str, int, dict, dict]] = []
        geo_entries: list[tuple[str, int, list[float], list[float]]] = []
        changed_blocks: list[BlockRecord] = []
        for page_index in indices:
            page = self._pages[page_index]
            for blk in page.blocks:
                if blk.vertical:
                    skipped += 1
                    continue
                if not isinstance(blk.translation, str) or blk.translation == "":
                    continue
                new_text = normalize_softbreaks(blk.translation, mode)
                if new_text == blk.translation:
                    continue
                before = _snapshot_block(blk)
                before_xy = list(blk.xyxy)
                blk.translation = new_text
                blk.rich_text = ""
                if squeeze:
                    after_xy = self._squeezed_rect(blk)
                    if any(abs(a - b) > 0.01 for a, b in zip(after_xy, before_xy)):
                        blk.xyxy = after_xy
                after = _snapshot_block(blk)
                text_entries.append((page.name, blk.bid, before, after))
                if list(blk.xyxy) != before_xy:
                    geo_entries.append((page.name, blk.bid, before_xy, list(blk.xyxy)))
                changed_blocks.append(blk)
                processed += 1
        if changed_blocks:
            self._push_undo_command(
                _TextCommand("text", text_entries, geometry=geo_entries)
            )
            self._after_blocks_edited(changed_blocks)
        message = QCoreApplication.translate(
            "MainWindow", "已整理 {} 块 / 跳过 {} 块（竖排）"
        ).format(processed, skipped)
        self._set_status(message)
        return message

    # ── Whole-book Alignment ──────────────────────────────────

    @staticmethod
    def _block_edge_value(rect: Sequence[float], axis: str, mode: str) -> float:
        x1, y1, x2, y2 = (float(v) for v in list(rect)[:4])
        w, h = x2 - x1, y2 - y1
        if axis == "y":
            return {"top": y1, "center": y1 + h / 2.0, "bottom": y2}.get(mode, y1)
        return {"left": x1, "center": x1 + w / 2.0, "right": x2}.get(mode, x1)

    def _smart_default_target(self, axis: str, mode: str, blocks) -> int:
        return point_align_ops.smart_default_target(blocks, axis, mode)

    @Slot(str, str, result=int)
    def alignDefaultTarget(self, axis: str, mode: str) -> int:
        axis = "x" if str(axis) == "x" else "y"
        current = self.current_blocks()
        return self._smart_default_target(axis, mode, current)

    @Slot(result="QVariantMap")
    def alignDialogSettings(self) -> dict:
        """Persisted whole-book align choices (legacy ``pcfg.point_align_*``)."""
        axis = str(getattr(pcfg, "point_align_axis", "y") or "y")
        if axis not in ("x", "y"):
            axis = "y"
        edge_y = str(getattr(pcfg, "point_align_edge_y", "top") or "top")
        if edge_y not in ("top", "center", "bottom"):
            edge_y = "top"
        edge_x = str(getattr(pcfg, "point_align_edge_x", "left") or "left")
        if edge_x not in ("left", "center", "right"):
            edge_x = "left"
        return {
            "axis": axis,
            "edge": edge_y if axis == "y" else edge_x,
            "edgeY": edge_y,
            "edgeX": edge_x,
            "allPages": bool(getattr(pcfg, "point_align_all_pages", True)),
        }

    def _persist_align_settings(self) -> None:
        if not self._persist:
            return
        try:
            save_config_now()
        except Exception as exc:
            self._error = str(exc)

    @Slot(str)
    def setAlignDialogAxis(self, axis: str) -> None:
        value = "x" if str(axis) == "x" else "y"
        if getattr(pcfg, "point_align_axis", "y") == value:
            return
        pcfg.point_align_axis = value
        self._persist_align_settings()

    @Slot(str, str)
    def setAlignDialogEdge(self, axis: str, edge: str) -> None:
        axis = "x" if str(axis) == "x" else "y"
        if axis == "y":
            valid = ("top", "center", "bottom")
            if edge not in valid or getattr(pcfg, "point_align_edge_y", "top") == edge:
                return
            pcfg.point_align_edge_y = edge
        else:
            valid = ("left", "center", "right")
            if edge not in valid or getattr(pcfg, "point_align_edge_x", "left") == edge:
                return
            pcfg.point_align_edge_x = edge
        self._persist_align_settings()

    @Slot(bool)
    def setAlignDialogAllPages(self, enabled: bool) -> None:
        value = bool(enabled)
        if bool(getattr(pcfg, "point_align_all_pages", True)) == value:
            return
        pcfg.point_align_all_pages = value
        self._persist_align_settings()

    # ── Whole-book alignment canvas mode ──────────────────────

    @Property(bool, notify=alignModeChanged)
    def alignModeActive(self) -> bool:
        return self._align_mode

    @Property(str, notify=alignGuideChanged)
    def alignAxis(self) -> str:
        return self._align_axis

    @Property(float, notify=alignGuideChanged)
    def alignTarget(self) -> float:
        return self._align_target

    @Property("QVariantList", notify=alignGhostsChanged)
    def alignGhosts(self) -> list[list[float]]:
        return [list(rect) for rect in self._align_ghosts]

    @Slot(str, float)
    def enterAlignMode(self, axis: str, target: float) -> None:
        axis = "x" if str(axis) == "x" else "y"
        if self._color_sample_mode:
            self.setColorSampleMode(False)
        self._reset_bubble_edit()
        self._align_mode = True
        self._align_axis = axis
        self._align_target = float(target)
        self._align_ghosts = []
        self.alignModeChanged.emit()
        self.alignGuideChanged.emit()
        self.alignGhostsChanged.emit()

    @Slot()
    def leaveAlignMode(self) -> None:
        if not self._align_mode and not self._align_ghosts:
            return
        self._align_mode = False
        self._align_ghosts = []
        self.alignModeChanged.emit()
        self.alignGhostsChanged.emit()

    @Slot(str, float)
    def setAlignGuide(self, axis: str, target: float) -> None:
        if not self._align_mode:
            return
        axis = "x" if str(axis) == "x" else "y"
        target = float(target)
        if axis == self._align_axis and abs(target - self._align_target) < 1e-9:
            return
        self._align_axis = axis
        self._align_target = target
        self.alignGuideChanged.emit()

    @Slot(float)
    def updateAlignTarget(self, value: float) -> None:
        if not self._align_mode:
            return
        target = float(int(round(float(value))))
        if abs(target - self._align_target) < 1e-9:
            return
        self._align_target = target
        self.alignGuideChanged.emit()

    @Slot("QVariantList")
    def setAlignGhosts(self, rects) -> None:
        ghosts: list[list[float]] = []
        for raw in rects or []:
            try:
                values = [float(v) for v in list(raw)[:4]]
            except (TypeError, ValueError):
                continue
            if len(values) == 4:
                ghosts.append(values)
        self._align_ghosts = ghosts
        self.alignGhostsChanged.emit()

    @Slot(int)
    def pickAlignBlock(self, bid: int) -> None:
        if not self._align_mode:
            return
        if self._find_block(bid) is None:
            return
        self.alignBlockPicked.emit(int(bid))

    @Slot(int, result=bool)
    def alignBlockExists(self, bid: int) -> bool:
        return self._find_block(bid) is not None

    @Slot(int, str, str, result=float)
    def alignBlockEdge(self, bid: int, axis: str, mode: str) -> float:
        blk = self._find_block(bid)
        if blk is None:
            return 0.0
        axis = "x" if str(axis) == "x" else "y"
        modes = (
            ("left", "center", "right")
            if axis == "x"
            else ("top", "center", "bottom")
        )
        if mode not in modes:
            mode = modes[0]
        return float(point_align_ops.block_edge_value_for_block(blk, axis, mode))

    @Slot(str, str, float, result="QVariantList")
    def alignGhostRects(self, axis: str, mode: str, target: float) -> list[list[float]]:
        axis = "x" if str(axis) == "x" else "y"
        modes = (
            ("left", "center", "right")
            if axis == "x"
            else ("top", "center", "bottom")
        )
        if mode not in modes:
            mode = modes[0]
        return point_align_ops.ghost_rects(
            self.current_blocks(), axis, mode, float(target)
        )

    @Slot()
    def requestAlignCancel(self) -> None:
        if self._align_mode:
            self.alignCancelRequested.emit()

    @Slot(bool, int, int, str, str, float, result=int)
    def applyWholeBookAlign(
        self,
        all_pages: bool,
        start_index: int,
        end_index: int,
        axis: str,
        mode: str,
        target: float,
    ) -> int:
        if not self._pages:
            self._set_status(QCoreApplication.translate("MainWindow", "No pages in project"))
            return 0
        axis = "x" if str(axis) == "x" else "y"
        valid_modes = (
            ("left", "center", "right") if axis == "x" else ("top", "center", "bottom")
        )
        if mode not in valid_modes:
            mode = valid_modes[0]
        if all_pages:
            page_indices = list(range(len(self._pages)))
        else:
            lo = max(0, min(len(self._pages) - 1, int(start_index)))
            hi = max(0, min(len(self._pages) - 1, int(end_index)))
            if lo > hi:
                lo, hi = hi, lo
            page_indices = list(range(lo, hi + 1))
        target = float(target)
        page_entries: list[tuple[str, list[tuple[int, list[float], list[float]]]]] = []
        total = 0
        for page_index in page_indices:
            page = self._pages[page_index]
            entries: list[tuple[int, list[float], list[float]]] = []
            for blk in page.blocks:
                if float(blk.angle or 0.0) != 0.0:
                    continue
                edge = self._block_edge_value(blk.xyxy, axis, mode)
                delta = target - edge
                if abs(delta) < 0.5:
                    continue
                before = list(blk.xyxy)
                if axis == "y":
                    after = [before[0], before[1] + delta, before[2], before[3] + delta]
                else:
                    after = [before[0] + delta, before[1], before[2] + delta, before[3]]
                entries.append((blk.bid, before, after))
            if entries:
                page_entries.append((page.name, entries))
                total += len(entries)
        if not page_entries:
            self._set_status(
                QCoreApplication.translate("MainWindow", "No movable text blocks found")
            )
            return 0
        command = _GeometryCommand(
            "align",
            page_entries[0][0],
            page_entries[0][1],
            other_pages=page_entries[1:],
        )
        self._push_undo_command(command)
        self._apply_geometry_entries(command, use_before=False)
        self._set_status(f"Aligned {total} block(s)")
        return total

    # ── Pair No-text Images ───────────────────────────────────

    @staticmethod
    def _image_signature(path: Path):
        import numpy as np
        from PIL import Image

        with Image.open(path) as im:
            width, height = im.size
            gray = im.convert("L").resize((32, 32), Image.Resampling.BILINEAR)
            arr = np.asarray(gray, dtype=np.float32) / 255.0
            aspect = (float(width) / float(height)) if height else 1.0
            return arr.reshape(-1), aspect

    @Property("QVariantList", notify=noTextChanged)
    def noTextPairs(self) -> list[dict]:
        return list(self._no_text_pairs)

    @Property(str, notify=noTextChanged)
    def noTextFolder(self) -> str:
        return self._no_text_folder

    @Property(str, notify=noTextChanged)
    def noTextMessage(self) -> str:
        return self._no_text_message

    @Slot(str, result=int)
    def scanNoTextFolder(self, folder: str) -> int:
        import numpy as np
        from PIL import Image

        path = Path(self._local_path(folder))
        if not path.is_dir():
            self._no_text_message = f"Folder not found: {path}"
            self._no_text_pairs = []
            self.noTextChanged.emit()
            self._set_status(self._no_text_message)
            return 0
        names = _natsorted(
            p.name for p in path.iterdir() if p.is_file() and p.suffix.lower() in _IMG_EXTS
        )
        candidates = [path / name for name in names]
        self._no_text_folder = str(path)
        page_sigs: list[tuple[int, object, object]] = []
        for idx, page in enumerate(self._pages):
            try:
                if Path(page.original_path).is_file():
                    page_sigs.append((idx, page, self._image_signature(Path(page.original_path))))
            except Exception:
                continue
        cand_sigs: list[tuple[int, Path, object]] = []
        for cidx, cand in enumerate(candidates):
            try:
                cand_sigs.append((cidx, cand, self._image_signature(cand)))
            except Exception:
                continue
        scored = []
        for pidx, page, (pvec, paspect) in page_sigs:
            for cidx, cand, (cvec, caspect) in cand_sigs:
                cost = float(np.mean(np.abs(pvec - cvec))) + 0.25 * abs(paspect - caspect)
                scored.append((cost, pidx, cidx))
        scored.sort(key=lambda item: (item[0], item[1], item[2]))
        used_pages: set[int] = set()
        used_cands: set[int] = set()
        cand_by_idx = {cidx: cand for cidx, cand, _ in cand_sigs}
        page_by_idx = {pidx: page for pidx, page, _ in page_sigs}
        pairs: list[dict] = []
        for cost, pidx, cidx in scored:
            if pidx in used_pages or cidx in used_cands:
                continue
            used_pages.add(pidx)
            used_cands.add(cidx)
            page = page_by_idx[pidx]
            cand = cand_by_idx[cidx]
            similarity = max(0.0, min(1.0, 1.0 - cost))
            pairs.append(
                {
                    "pairIndex": len(pairs),
                    "pageIndex": pidx,
                    "pageName": page.name,
                    "candidatePath": str(cand),
                    "candidateName": cand.name,
                    "score": round(similarity, 4),
                    "confidence": int(round(similarity * 100)),
                }
            )
        pairs.sort(key=lambda item: item["pageIndex"])
        for i, item in enumerate(pairs):
            item["pairIndex"] = i
        self._no_text_pairs = pairs
        self._no_text_message = f"Found {len(pairs)} pair(s)"
        self._set_status(self._no_text_message)
        self.noTextChanged.emit()
        return len(pairs)

    @Slot("QVariantList", result=str)
    def applyNoTextPairs(self, selected_indices) -> str:
        if not self._directory:
            self._no_text_message = "No project directory"
            self._set_status(self._no_text_message)
            self.noTextChanged.emit()
            return self._no_text_message
        indices: list[int] = []
        for raw in selected_indices or []:
            idx = _as_int(raw, -1)
            if 0 <= idx < len(self._no_text_pairs) and idx not in indices:
                indices.append(idx)
        if not indices:
            self._no_text_message = "No pairs selected"
            self._set_status(self._no_text_message)
            self.noTextChanged.emit()
            return self._no_text_message
        out_dir = Path(self._directory) / "notext"
        copied = 0
        errors = 0
        name_counts: dict[str, int] = {}
        for idx in indices:
            item = self._no_text_pairs[idx]
            src = Path(str(item.get("candidatePath") or ""))
            if not src.is_file():
                errors += 1
                continue
            base = Path(str(item.get("pageName") or "page")).stem
            count = name_counts.get(base, 0) + 1
            name_counts[base] = count
            dest_name = f"{base}{src.suffix}" if count == 1 else f"{base}_{count}{src.suffix}"
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, out_dir / dest_name)
                copied += 1
            except Exception:
                errors += 1
        message = f"Paired {copied} image(s)" + (
            f", {errors} failed" if errors else ""
        )
        self._no_text_message = message
        self._set_status(message)
        self.noTextChanged.emit()
        return message

    # ── Path Reorder ──────────────────────────────────────────

    @Property("QVariantList", notify=blocksChanged)
    def pathReorderBlocks(self) -> list[dict]:
        out: list[dict] = []
        for order, blk in enumerate(self.current_blocks(), start=1):
            x1, y1, x2, y2 = blk.xyxy
            out.append(
                {
                    "id": blk.bid,
                    "order": order,
                    "x": x1,
                    "y": y1,
                    "w": x2 - x1,
                    "h": y2 - y1,
                }
            )
        return out

    @Property("QVariantList", notify=pathReorderChanged)
    def pathReorderOrder(self) -> list[int]:
        return list(self._path_reorder_order)

    @Property(str, notify=pathReorderChanged)
    def pathReorderMessage(self) -> str:
        return self._path_reorder_message

    def _path_point_block(self, x: float, y: float) -> int:
        for blk in reversed(self.current_blocks()):
            if self._point_in_block(blk, float(x), float(y)):
                return blk.bid
        return -1

    @Slot()
    def beginPathReorderStroke(self) -> None:
        self._path_reorder_points = []
        self._path_reorder_order = []
        self._path_reorder_message = ""
        self.pathReorderChanged.emit()

    @Slot(float, float, result=int)
    def extendPathReorderStroke(self, x: float, y: float) -> int:
        x, y = float(x), float(y)
        added = 0
        if not self._path_reorder_points:
            self._path_reorder_points.append((x, y))
            bid = self._path_point_block(x, y)
            if bid >= 0 and bid not in self._path_reorder_order:
                self._path_reorder_order.append(bid)
                added += 1
        else:
            px, py = self._path_reorder_points[-1]
            self._path_reorder_points.append((x, y))
            dx, dy = x - px, y - py
            distance = (dx * dx + dy * dy) ** 0.5
            steps = max(1, min(512, int(distance / 4.0) + 1))
            for step in range(1, steps + 1):
                t = step / steps
                sx, sy = px + dx * t, py + dy * t
                bid = self._path_point_block(sx, sy)
                if bid >= 0 and bid not in self._path_reorder_order:
                    self._path_reorder_order.append(bid)
                    added += 1
        if added or len(self._path_reorder_points) <= 1:
            self.pathReorderChanged.emit()
        return added

    @Slot(result=int)
    def finishPathReorderStroke(self) -> int:
        count = len(self._path_reorder_order)
        if count < 2:
            self._path_reorder_message = QCoreApplication.translate(
                "MainWindow",
                "Not enough text blocks touched by the path (need at least 2).",
            )
        else:
            self._path_reorder_message = f"{count} block(s) touched — ready to apply"
        self.pathReorderChanged.emit()
        return count

    @Slot("QVariantList", result=bool)
    def applyPathReorderOrder(self, ids) -> bool:
        current = self.current_blocks()
        valid = {blk.bid for blk in current}
        order: list[int] = []
        for raw in ids or []:
            bid = _as_int(raw, -1)
            if bid in valid and bid not in order:
                order.append(bid)
        if len(order) < 2:
            self._path_reorder_message = QCoreApplication.translate(
                "MainWindow",
                "Not enough text blocks touched by the path (need at least 2).",
            )
            self.pathReorderChanged.emit()
            return False
        self._path_reorder_order = order
        return self.applyPathReorder()

    @Slot(result=bool)
    def applyPathReorder(self) -> bool:
        if not self._pages:
            return False
        current = self.current_blocks()
        valid = {blk.bid for blk in current}
        order = [bid for bid in self._path_reorder_order if bid in valid]
        order = list(dict.fromkeys(order))
        if len(order) < 2:
            self._path_reorder_message = QCoreApplication.translate(
                "MainWindow",
                "Not enough text blocks touched by the path (need at least 2).",
            )
            self.pathReorderChanged.emit()
            return False
        before_ids = [blk.bid for blk in current]
        after_ids = list(order) + [bid for bid in before_ids if bid not in set(order)]
        if after_ids == before_ids:
            self._path_reorder_message = ""
            self.pathReorderChanged.emit()
            return True
        page_name = self._current_page_name()
        command = _OrderCommand("reorder", page_name, before_ids, after_ids)
        self._push_undo_command(command)
        self._apply_order_command(command, use_before=False)
        self._path_reorder_order = []
        self._path_reorder_points = []
        self._path_reorder_message = ""
        self.pathReorderChanged.emit()
        message = QCoreApplication.translate(
            "MainWindow", "{n} text blocks reordered successfully"
        ).replace("{n}", str(len(order)))
        self._set_status(message)
        return True

    # ── Workbench: palette / translation prep / global style library ──

    def _palette_payload(self) -> list[dict]:
        payload: list[dict] = []
        for index, entry in enumerate(self._fg_palette):
            rgb = workbench_extra.normalize_rgb(entry.get("rgb")) or [0, 0, 0]
            role = str(entry.get("role") or "")
            payload.append(
                {
                    "index": index,
                    "rgb": rgb,
                    "hex": workbench_extra.rgb_hex(rgb),
                    "role": role,
                    "displayRole": workbench_extra.speaker_display_name(role),
                }
            )
        return payload

    @Property("QVariantList", notify=paletteChanged)
    def fgPalette(self) -> list[dict]:
        return self._palette_payload()

    @Property(str, notify=paletteChanged)
    def paletteMessage(self) -> str:
        return self._palette_message

    @Property(bool, notify=colorSampleChanged)
    def colorSampleMode(self) -> bool:
        return self._color_sample_mode

    @Property(str, notify=colorSampleChanged)
    def colorSampleMessage(self) -> str:
        return self._color_sample_message

    def _commit_palette(self, message: str | None = None) -> None:
        workbench_extra.sync_palette_to_project(
            self._project_json, self._fg_palette, self._fg_palette_seq
        )
        if self._pages and self._directory:
            self.save_project()
        if message is not None:
            self._palette_message = message
            self._set_status(message)
        self.paletteChanged.emit()

    def _append_palette_rgb(self, rgb: list[int]) -> tuple[str, str | None]:
        distance = workbench_extra.nearest_palette_distance(rgb, self._fg_palette)
        if distance is not None and distance <= workbench_extra.PALETTE_DUP_DIST:
            message = QCoreApplication.translate(
                "FgPalettePage", "%1 is already in the palette"
            ).replace("%1", workbench_extra.rgb_hex(rgb))
            self._palette_message = message
            self.paletteChanged.emit()
            return message, None
        self._fg_palette_seq += 1
        role = workbench_extra.palette_seq_to_name(self._fg_palette_seq)
        self._fg_palette.append({"rgb": list(rgb), "role": role})
        message = (
            workbench_extra.rgb_hex(rgb)
            + " "
            + QCoreApplication.translate(
                "FgPalettePage", "added to palette as %1 (%2 colors)"
            )
            .replace("%1", workbench_extra.speaker_display_name(role))
            .replace("%2", str(len(self._fg_palette)))
        )
        self._commit_palette(message)
        return message, role

    @Slot(str, result=str)
    def addPaletteColorHex(self, hex_color: str) -> str:
        rgb = workbench_extra.parse_hex_color(hex_color)
        if rgb is None:
            return ""
        message, _role = self._append_palette_rgb(rgb)
        return message

    @Slot(QColor, result=str)
    def addPaletteColor(self, color: QColor) -> str:
        if color is None or not color.isValid():
            return ""
        rgb = [int(color.red()), int(color.green()), int(color.blue())]
        message, _role = self._append_palette_rgb(rgb)
        return message

    @Slot(int, str, result=str)
    def setPaletteRole(self, index: int, role: str) -> str:
        idx = _as_int(index, -1)
        if not (0 <= idx < len(self._fg_palette)):
            return ""
        value = workbench_extra.normalize_role_input(role)
        if str(self._fg_palette[idx].get("role") or "") == value:
            return value
        self._fg_palette[idx]["role"] = value
        self._commit_palette()
        return value

    @Slot(int, result=str)
    def removePaletteColor(self, index: int) -> str:
        idx = _as_int(index, -1)
        if not (0 <= idx < len(self._fg_palette)):
            return ""
        entry = self._fg_palette.pop(idx)
        rgb = workbench_extra.normalize_rgb(entry.get("rgb")) or [0, 0, 0]
        role = str(entry.get("role") or "")
        message = ""
        if role:
            target = rgb
            used = 0
            for page in self._pages:
                for blk in page.blocks:
                    if workbench_extra.normalize_rgb(blk.frgb) == target:
                        used += 1
            message = QCoreApplication.translate(
                "FgPalettePage", "Removed %1; the color was used by %2 block(s)"
            ).replace(
                "%1", workbench_extra.speaker_display_name(role)
            ).replace("%2", str(used))
        self._commit_palette(message)
        return message

    @Slot()
    def clearPalette(self) -> None:
        if not self._fg_palette:
            return
        self._fg_palette.clear()
        self._commit_palette("")

    @Slot(bool)
    def setColorSampleMode(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._color_sample_mode:
            return
        if enabled:
            self._reset_bubble_edit()
        self._color_sample_mode = enabled
        self._color_sample_message = (
            QCoreApplication.translate(
                "GlossaryAgentPanel",
                "Sampling colors — click a text glyph on the canvas (Esc to stop)",
            )
            if enabled
            else ""
        )
        self.colorSampleChanged.emit()

    @Slot()
    def cancelColorSample(self) -> None:
        self.setColorSampleMode(False)

    @Slot(float, float, result=str)
    def samplePaletteAt(self, page_x: float, page_y: float) -> str:
        if not (0 <= self._page_index < len(self._pages)):
            return ""
        page = self._pages[self._page_index]
        image = self.cached_page_image("orig", self._page_index)
        if image is None or image.isNull():
            reader = QImageReader(page.original_path)
            reader.setAutoTransform(True)
            image = reader.read()
        if image is None or image.isNull():
            message = QCoreApplication.translate(
                "FgPalettePage", "Failed to load page image: %1"
            ).replace("%1", page.name)
            self._color_sample_message = message
            self.colorSampleChanged.emit()
            return message
        x = int(round(float(page_x)))
        y = int(round(float(page_y)))
        if not (0 <= x < image.width() and 0 <= y < image.height()):
            return ""
        color = image.pixelColor(x, y)
        rgb = [int(color.red()), int(color.green()), int(color.blue())]
        message, _role = self._append_palette_rgb(rgb)
        self._color_sample_message = message
        self.colorSampleChanged.emit()
        return message

    # ── translation preparation (glossary + story) ─────────────

    @Property(str, notify=translationPrepChanged)
    def glossaryPath(self) -> str:
        return self._glossary_path

    @Property("QVariantList", notify=translationPrepChanged)
    def glossaryRows(self) -> list[dict]:
        return [dict(row) for row in self._glossary_rows]

    @Property(str, notify=translationPrepChanged)
    def glossaryMessage(self) -> str:
        return self._glossary_message

    @Property(str, notify=translationPrepChanged)
    def prepMessage(self) -> str:
        return self._prep_message

    @Property(str, notify=translationPrepChanged)
    def storySynopsis(self) -> str:
        return self._story_synopsis

    @Property("QVariantList", notify=translationPrepChanged)
    def storyPageSummaries(self) -> list[dict]:
        rows: list[dict] = []
        seen: set[str] = set()
        for page in self._pages:
            seen.add(page.name)
            rows.append(
                {
                    "pageName": page.name,
                    "summary": str(self._story_page_summaries.get(page.name, "") or ""),
                }
            )
        for page_name, summary in self._story_page_summaries.items():
            if page_name in seen:
                continue
            rows.append({"pageName": page_name, "summary": str(summary or "")})
        return rows

    @Slot()
    def loadTranslationPrep(self) -> None:
        self._glossary_path = str(
            getattr(pcfg.module, "llm_glossary_path", "") or ""
        ).strip()
        entries: list[dict] = []
        glossary_message = ""
        if self._glossary_path:
            try:
                entries = workbench_extra.load_glossary_rows(self._glossary_path)
            except Exception as exc:
                entries = []
                glossary_message = QCoreApplication.translate(
                    "GlossaryAgentWorker", "Failed to load glossary '%1': %2"
                ).replace("%1", self._glossary_path).replace("%2", str(exc))
        self._glossary_rows = [
            {"src": row["src"], "dst": row["dst"], "info": row.get("info", "")}
            for row in entries
        ]
        self._glossary_message = glossary_message
        synopsis, summaries = workbench_extra.load_story_from_project(self._project_json)
        self._story_synopsis = synopsis
        self._story_page_summaries = {
            page.name: summaries.get(page.name, "") for page in self._pages
        }
        for page_name, summary in summaries.items():
            if page_name not in self._story_page_summaries:
                self._story_page_summaries[page_name] = summary
        self._translation_prep_loaded = True
        self._prep_message = QCoreApplication.translate(
            "GlossaryAgentWorker",
            "Draft loaded: %1 glossary entries, %2 page summaries.",
        ).replace("%1", str(len(self._glossary_rows))).replace(
            "%2", str(sum(1 for v in summaries.values() if str(v).strip()))
        )
        if glossary_message:
            self._prep_message = glossary_message
        self.translationPrepChanged.emit()

    @Slot(int, str, str, str)
    def setGlossaryRow(self, index: int, src: str, dst: str, info: str) -> None:
        idx = _as_int(index, -1)
        if not (0 <= idx < len(self._glossary_rows)):
            return
        self._glossary_rows[idx] = {
            "src": str(src or ""),
            "dst": str(dst or ""),
            "info": str(info or ""),
        }

    @Slot()
    def addGlossaryRow(self) -> None:
        self._glossary_rows.append({"src": "", "dst": "", "info": ""})
        self.translationPrepChanged.emit()

    @Slot(int)
    def removeGlossaryRow(self, index: int) -> None:
        idx = _as_int(index, -1)
        if 0 <= idx < len(self._glossary_rows):
            self._glossary_rows.pop(idx)
            self.translationPrepChanged.emit()

    @Slot(str)
    def setStorySynopsis(self, text: str) -> None:
        self._story_synopsis = str(text or "")

    @Slot(str, str)
    def setStoryPageSummary(self, page_name: str, summary: str) -> None:
        name = str(page_name or "")
        if not name:
            return
        self._story_page_summaries[name] = str(summary or "")

    @Slot(result=int)
    def prefillGlossaryFromFrequency(self) -> int:
        pages = {page.name: page.blocks for page in self._pages}
        candidates = workbench_extra.extract_frequency_rows(pages)
        existing = {
            str(row.get("src") or "").strip().casefold()
            for row in self._glossary_rows
            if str(row.get("src") or "").strip()
        }
        merged = 0
        skipped = 0
        for row in candidates:
            key = row["src"].strip().casefold()
            if not key or key in existing:
                skipped += 1
                continue
            existing.add(key)
            self._glossary_rows.append(
                {"src": row["src"], "dst": row["dst"], "info": row.get("info", "")}
            )
            merged += 1
        self._prep_message = QCoreApplication.translate(
            "GlossaryAgentWorker", "Prefill: %1 rows merged, %2 skipped."
        ).replace("%1", str(merged)).replace("%2", str(skipped))
        self.translationPrepChanged.emit()
        return merged

    @Slot(result=str)
    def applyTranslationPrep(self) -> str:
        messages: list[str] = []
        # ── glossary draft (external json/txt/tsv path) ──
        invalid = False
        rows: list[dict] = []
        for row in self._glossary_rows:
            source = str(row.get("src") or "").strip()
            translation = str(row.get("dst") or "").strip()
            note = str(row.get("info") or "").strip()
            if not source and not translation:
                continue
            if not source or not translation:
                invalid = True
                continue
            rows.append({"src": source, "dst": translation, "info": note})
        if invalid:
            messages.append(
                "Glossary rows need both source and translation; incomplete rows were skipped."
            )
        if self._glossary_path:
            try:
                workbench_extra.save_glossary_rows(self._glossary_path, rows)
                messages.append(
                    QCoreApplication.translate(
                        "GlossaryAgentWorker", "Glossary saved: %1"
                    ).replace("%1", self._glossary_path)
                )
                self._glossary_rows = [dict(row) for row in rows]
            except Exception as exc:
                messages.append(
                    QCoreApplication.translate(
                        "GlossaryAgentWorker", "Failed to load glossary '%1': %2"
                    ).replace("%1", self._glossary_path).replace("%2", str(exc))
                )
        else:
            messages.append("No glossary path configured.")
        # ── story draft (project memory + image_info page summaries) ──
        page_names = [page.name for page in self._pages]
        summary_count = workbench_extra.apply_story_to_project(
            self._project_json,
            page_names,
            self._story_synopsis,
            self._story_page_summaries,
        )
        if self._pages and self._directory:
            self.save_project()
        messages.append(
            QCoreApplication.translate(
                "GlossaryAgentWorker", "Story context applied to project (%1 pages)."
            ).replace("%1", str(summary_count))
        )
        message = " ".join(part for part in messages if part)
        self._prep_message = message
        self._glossary_message = message
        self.translationPrepChanged.emit()
        self._set_status(message)
        return message

    # ── global style library (template store; never applies to blocks) ──

    def _global_styles_file(self) -> str:
        return self._global_styles_path or str(
            getattr(shared, "GLOBAL_STYLES_PATH", "")
        )

    def set_global_styles_path(self, path: str | None) -> None:
        """Point the library at another file (tests use a temp path)."""
        self._global_styles_path = str(path or "")
        self._global_styles_loaded = False
        self._global_styles = []
        self._global_styles_message = ""
        self.globalStylesChanged.emit()

    def _ensure_global_styles_loaded(self) -> None:
        if self._global_styles_loaded:
            return
        self._global_styles = global_styles_qml.load_styles(self._global_styles_file())
        self._global_styles_loaded = True

    @staticmethod
    def _global_style_summary(ffmt: FontFormat) -> str:
        tokens = [
            str(ffmt.font_family or ""),
            f"{float(ffmt.font_size):g}px",
            QCoreApplication.translate(
                "StyleTreeWidget",
                "Vertical" if bool(ffmt.vertical) else "Horizontal",
            ),
        ]
        for attr in ("italic", "underline", "strikeout"):
            if bool(getattr(ffmt, attr, False)):
                tokens.append(
                    QCoreApplication.translate(
                        "StyleTreeWidget",
                        {
                            "italic": "Italic",
                            "underline": "Underline",
                            "strikeout": "Strikeout",
                        }[attr],
                    )
                )
        return " · ".join(token for token in tokens if token)

    def _global_styles_payload(self) -> list[dict]:
        self._ensure_global_styles_loaded()
        payload: list[dict] = []
        for index, entry in enumerate(self._global_styles):
            ffmt = entry["fontformat"]
            data = global_styles_qml.field_values(entry["name"], ffmt)
            data["index"] = index
            data["summary"] = self._global_style_summary(ffmt)
            payload.append(data)
        return payload

    def _save_global_styles(self, message: str = "") -> None:
        ok = global_styles_qml.save_styles(
            self._global_styles_file(), self._global_styles
        )
        self._global_styles_message = (
            message if ok else "Failed to save global style library."
        )
        self.globalStylesChanged.emit()

    @Property("QVariantList", notify=globalStylesChanged)
    def globalStyles(self) -> list[dict]:
        return self._global_styles_payload()

    @Property(str, notify=globalStylesChanged)
    def globalStylesMessage(self) -> str:
        return self._global_styles_message

    @Property(str, notify=globalStylesChanged)
    def globalStylesPath(self) -> str:
        return self._global_styles_file()

    @Slot()
    def reloadGlobalStyles(self) -> None:
        self._global_styles_loaded = False
        self._global_styles_message = ""
        self._ensure_global_styles_loaded()
        self.globalStylesChanged.emit()

    @Slot(result=int)
    def newGlobalStyle(self) -> int:
        self._ensure_global_styles_loaded()
        names = [entry["name"] for entry in self._global_styles]
        name = global_styles_qml.unique_name(
            names, QCoreApplication.translate("FontStyleManager", "New Style")
        )
        self._global_styles.append({"name": name, "fontformat": FontFormat()})
        self._save_global_styles()
        return len(self._global_styles) - 1

    @Slot(int, result=int)
    def duplicateGlobalStyle(self, index: int) -> int:
        self._ensure_global_styles_loaded()
        idx = _as_int(index, -1)
        if not (0 <= idx < len(self._global_styles)):
            return -1
        source = self._global_styles[idx]
        copy_label = QCoreApplication.translate("Canvas", "Copy")
        names = [entry["name"] for entry in self._global_styles]
        name = global_styles_qml.unique_name(
            names, f"{source['name']} {copy_label}"
        )
        self._global_styles.append(
            {"name": name, "fontformat": source["fontformat"].deepcopy()}
        )
        self._save_global_styles()
        return len(self._global_styles) - 1

    @Slot(int, str, result=str)
    def renameGlobalStyle(self, index: int, new_name: str) -> str:
        self._ensure_global_styles_loaded()
        idx = _as_int(index, -1)
        if not (0 <= idx < len(self._global_styles)):
            return ""
        value = str(new_name or "").strip()
        entry = self._global_styles[idx]
        if not value or value == entry["name"]:
            return entry["name"]
        others = [
            other["name"]
            for i, other in enumerate(self._global_styles)
            if i != idx
        ]
        final_name = global_styles_qml.unique_name(others, value)
        if final_name != entry["name"]:
            entry["name"] = final_name
            self._save_global_styles()
        return final_name

    @Slot(int, "QVariantMap", result=bool)
    def updateGlobalStyle(self, index: int, patch) -> bool:
        self._ensure_global_styles_loaded()
        idx = _as_int(index, -1)
        if not (0 <= idx < len(self._global_styles)):
            return False
        entry = self._global_styles[idx]
        if "name" in patch:
            self.renameGlobalStyle(idx, str(patch.get("name") or ""))
        field_patch = dict(patch)
        field_patch.pop("name", None)
        field_patch.pop("index", None)
        field_patch.pop("summary", None)
        changed = global_styles_qml.apply_patch(entry["fontformat"], field_patch)
        if changed:
            self._save_global_styles()
        return changed

    @Slot(int, result=bool)
    def deleteGlobalStyle(self, index: int) -> bool:
        self._ensure_global_styles_loaded()
        idx = _as_int(index, -1)
        if not (0 <= idx < len(self._global_styles)):
            return False
        self._global_styles.pop(idx)
        self._save_global_styles()
        return True

    # ── Workbench: merge adjacent blocks / simple background fill ──

    @staticmethod
    def _workbench_skip_format(skipped: dict[str, str]) -> str:
        if not skipped:
            return QCoreApplication.translate("WorkbenchTasks", "No pages were skipped.")
        labels = {
            workbench_ops.SKIP_NO_BLOCKS: QCoreApplication.translate(
                "WorkbenchTasks", "no text blocks"
            ),
            workbench_ops.SKIP_NO_GROUPS: QCoreApplication.translate(
                "WorkbenchTasks", "no merge groups"
            ),
            workbench_ops.SKIP_NO_MASK: QCoreApplication.translate(
                "WorkbenchTasks", "no mask"
            ),
            workbench_ops.SKIP_NO_IMAGE: QCoreApplication.translate(
                "WorkbenchTasks", "page image unavailable"
            ),
            workbench_ops.SKIP_MASK_MISMATCH: QCoreApplication.translate(
                "WorkbenchTasks", "mask size does not match the page"
            ),
            workbench_ops.SKIP_NO_SIMPLE: QCoreApplication.translate(
                "WorkbenchTasks", "no simple-background blocks"
            ),
        }
        counts: dict[str, int] = {}
        for reason in skipped.values():
            counts[reason] = counts.get(reason, 0) + 1
        parts = []
        for reason, count in sorted(counts.items()):
            label = labels.get(reason, reason)
            parts.append(
                QCoreApplication.translate(
                    "WorkbenchTasks", "%1 %2 page(s)"
                )
                .replace("%1", str(count))
                .replace("%2", label)
            )
        return QCoreApplication.translate("WorkbenchTasks", "Skipped: %1.").replace(
            "%1", ", ".join(parts)
        )

    @Property("QVariantList", notify=workbenchChanged)
    def workbenchMergeRows(self) -> list[dict]:
        return list(self._workbench_merge_rows)

    @Property("QVariantList", notify=workbenchChanged)
    def workbenchSimpleRows(self) -> list[dict]:
        return list(self._workbench_simple_rows)

    @Property(str, notify=workbenchChanged)
    def workbenchMergeSummary(self) -> str:
        return self._workbench_merge_summary

    @Property(str, notify=workbenchChanged)
    def workbenchMergeDetail(self) -> str:
        return self._workbench_merge_detail

    @Property(str, notify=workbenchChanged)
    def workbenchSimpleSummary(self) -> str:
        return self._workbench_simple_summary

    @Property(str, notify=workbenchChanged)
    def workbenchSimpleDetail(self) -> str:
        return self._workbench_simple_detail

    def _page_size_tuple(self, name: str) -> tuple[int, int] | None:
        page = next((p for p in self._pages if p.name == name), None)
        if page is None:
            return None
        if page.width and page.height:
            return int(page.width), int(page.height)
        try:
            reader = QImageReader(page.original_path)
            size = reader.size()
            if size.isValid() and size.width() > 0 and size.height() > 0:
                return int(size.width()), int(size.height())
        except Exception:
            pass
        return None

    @Slot()
    def planWorkbenchMerge(self) -> None:
        pages = {page.name: page.blocks for page in self._pages}
        report = workbench_ops.plan_merge(pages, self._page_size_tuple)
        rows: list[dict] = []
        for group in report["groups"]:
            marks = []
            if group.oversize:
                marks.append(QCoreApplication.translate("WorkbenchTasks", "False grouping"))
            if group.order_suspect:
                marks.append(QCoreApplication.translate("WorkbenchTasks", "Order suspect"))
            direction = (
                QCoreApplication.translate("WorkbenchTasks", "Vertical")
                if group.vertical
                else QCoreApplication.translate("WorkbenchTasks", "Horizontal")
            )
            page = next((p for p in self._pages if p.name == group.pagename), None)
            blocks = page.blocks if page is not None else []
            pieces = []
            for idx in group.indices[:8]:
                if 0 <= idx < len(blocks):
                    blk = blocks[idx]
                    preview = (blk.translation or _source_text_from_lines(blk.source_lines)).replace("\n", " ")
                    pieces.append(f"{idx + 1}: {preview[:18]}")
            rows.append(
                {
                    "key": f"{group.pagename}|{min(group.indices)}",
                    "pageName": group.pagename,
                    "size": group.size,
                    "direction": direction,
                    "marks": ", ".join(marks) or "—",
                    "checked": not group.oversize,
                    "indices": list(group.indices),
                    "detail": "; ".join(pieces),
                }
            )
        self._workbench_merge_rows = rows
        self._workbench_merge_summary = (
            QCoreApplication.translate(
                "WorkbenchTasks", "%1 group(s) covering %2 block(s); %3 rotated skipped."
            )
            .replace("%1", str(report["group_count"]))
            .replace("%2", str(report["member_count"]))
            .replace("%3", str(report["rotated"]))
        )
        self._workbench_merge_detail = self._workbench_skip_format(report["skipped"])
        self.workbenchChanged.emit()

    @Slot("QVariantList", bool, "QVariantList", result=str)
    def applyWorkbenchMerge(self, keys, flatten_lines: bool, reversed_keys=None) -> str:
        wanted: set[tuple[str, int]] = set()
        for raw in keys or []:
            text = str(raw)
            if "|" not in text:
                continue
            pagename, _, raw_idx = text.rpartition("|")
            idx = _as_int(raw_idx, -1)
            if pagename and idx >= 0:
                wanted.add((pagename, idx))
        reversed_set: set[tuple[str, int]] = set()
        for raw in reversed_keys or []:
            text = str(raw)
            if "|" not in text:
                continue
            pagename, _, raw_idx = text.rpartition("|")
            idx = _as_int(raw_idx, -1)
            if pagename and idx >= 0:
                reversed_set.add((pagename, idx))
        if not wanted:
            message = QCoreApplication.translate("WorkbenchTasks", "No candidates")
            self._set_status(message)
            return message
        pages = {page.name: page.blocks for page in self._pages}
        report = workbench_ops.plan_merge(pages, self._page_size_tuple)
        chosen = [g for g in report["groups"] if g.key in wanted]
        if not chosen:
            message = QCoreApplication.translate(
                "WorkbenchBatchView",
                "No group could be merged (suspect false groupings are excluded).",
            )
            self._set_status(message)
            return message
        command_pages = []
        applied_keys: list[tuple[str, int]] = []
        for pagename in dict.fromkeys(g.pagename for g in chosen):
            page = next((p for p in self._pages if p.name == pagename), None)
            if page is None:
                continue
            groups = [g for g in chosen if g.pagename == pagename]
            page_reversed = [key for key in reversed_set if key[0] == pagename]
            new_blocks, applied = workbench_ops.merge_blocks(
                page.blocks,
                groups,
                flatten_lines=bool(flatten_lines),
                reversed_keys=page_reversed,
            )
            if not applied:
                continue
            raw_by_bid: dict[int, dict] = {}
            for i, blk in enumerate(page.blocks):
                raw = (
                    page.raw_blocks[i]
                    if i < len(page.raw_blocks) and isinstance(page.raw_blocks[i], dict)
                    else {}
                )
                raw_by_bid[blk.bid] = copy.deepcopy(raw)
            new_raw = [
                copy.deepcopy(raw_by_bid.get(blk.bid, {})) for blk in new_blocks
            ]
            command_pages.append(
                (
                    pagename,
                    copy.deepcopy(page.blocks),
                    copy.deepcopy(page.raw_blocks),
                    copy.deepcopy(new_blocks),
                    copy.deepcopy(new_raw),
                )
            )
            applied_keys.extend(applied)
        if not command_pages:
            message = QCoreApplication.translate(
                "WorkbenchBatchView",
                "No group could be merged (suspect false groupings are excluded).",
            )
            self._set_status(message)
            return message
        command = _BlocksCommand("merge", command_pages)
        self._push_undo_command(command)
        self._apply_blocks_command(command, use_before=False)
        message = (
            QCoreApplication.translate("WorkbenchTasks", "Merge %1 group(s)").replace(
                "%1", str(len(applied_keys))
            )
            + " — "
            + QCoreApplication.translate("BatchTaskView", "Done.")
        )
        self._set_status(message)
        self.planWorkbenchMerge()
        return message

    @staticmethod
    def _qimage_gray_array(image: QImage):
        import numpy as np

        if image is None or image.isNull():
            return None
        gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
        width, height = gray.width(), gray.height()
        if width <= 0 or height <= 0:
            return None
        stride = gray.bytesPerLine()
        try:
            raw = bytes(gray.constBits())
        except Exception:
            raw = bytes(gray.bits())
        if len(raw) < stride * height:
            return None
        arr = np.frombuffer(raw, dtype=np.uint8, count=stride * height).reshape(
            height, stride
        )
        return np.ascontiguousarray(arr[:, :width])

    @staticmethod
    def _array_to_gray_qimage(array) -> QImage:
        import numpy as np

        arr = np.ascontiguousarray(array, dtype=np.uint8)
        height, width = arr.shape[:2]
        stride = (width + 3) & ~3
        if stride == width:
            data = arr.tobytes()
        else:
            padded = np.zeros((height, stride), dtype=np.uint8)
            padded[:, :width] = arr
            data = padded.tobytes()
        return QImage(
            data,
            width,
            height,
            stride,
            QImage.Format.Format_Grayscale8,
        ).copy()

    @staticmethod
    def _page_mask_numpy(page: PageData):
        image = page.mask_image
        if image is None or image.isNull():
            return None
        return MainWindowController._qimage_gray_array(image)

    def _mask_file_exists(self, page: PageData) -> bool:
        path = self._mask_path_for(page)
        if path.is_file():
            return True
        return path.with_suffix(".jxl").is_file()

    def _simple_inputs(self, page: PageData):
        from utils.io_utils import imread

        if not page.blocks:
            return None, None, workbench_ops.SKIP_NO_BLOCKS
        if not self._mask_file_exists(page):
            return None, None, workbench_ops.SKIP_NO_MASK
        self._ensure_page_mask(page)
        mask = self._page_mask_numpy(page)
        if mask is None:
            return None, None, workbench_ops.SKIP_NO_MASK
        img = imread(page.original_path)
        if img is None:
            return None, None, workbench_ops.SKIP_NO_IMAGE
        if mask.shape[:2] != img.shape[:2]:
            return None, None, workbench_ops.SKIP_MASK_MISMATCH
        return img, mask, None

    @Slot()
    def planWorkbenchSimpleInpaint(self) -> None:
        report_pages: dict[str, dict] = {}
        skipped: dict[str, str] = {}
        totals = {"simple": 0, "complex": 0, "unknown": 0}
        for page in self._pages:
            img, mask, reason = self._simple_inputs(page)
            if reason is not None:
                skipped[page.name] = reason
                continue
            entry = workbench_ops.scan_simple_page(page.blocks, img, mask)
            for kind in totals:
                totals[kind] += entry[kind]
            if not entry["rects"]:
                skipped[page.name] = workbench_ops.SKIP_NO_SIMPLE
                continue
            report_pages[page.name] = entry
        rows = [
            {
                "key": pagename,
                "pageName": pagename,
                "simple": entry["simple"],
                "complex": entry["complex"],
                "unknown": entry["unknown"],
                "checked": True,
                "detail": ", ".join(
                    f"{r[0]},{r[1]} {r[2] - r[0]}x{r[3] - r[1]}"
                    for r in entry["rects"][:8]
                ),
            }
            for pagename, entry in report_pages.items()
        ]
        self._workbench_simple_rows = rows
        self._workbench_simple_summary = (
            QCoreApplication.translate(
                "WorkbenchTasks",
                "%1 page(s) will be filled (%2 block(s) in total); %3 complex and %4 undecided block(s) across the book stay untouched.",
            )
            .replace("%1", str(len(report_pages)))
            .replace("%2", str(totals["simple"]))
            .replace("%3", str(totals["complex"]))
            .replace("%4", str(totals["unknown"]))
        )
        self._workbench_simple_detail = self._workbench_skip_format(skipped)
        self.workbenchChanged.emit()

    @staticmethod
    def _encode_image_bytes(image, suffix: str) -> bytes:
        import io

        from PIL import Image

        suffix = (suffix or ".png").lower()
        fmt = {
            ".jpg": "JPEG",
            ".jpeg": "JPEG",
            ".webp": "WEBP",
            ".bmp": "BMP",
        }.get(suffix, "PNG")
        buffer = io.BytesIO()
        Image.fromarray(image).save(buffer, format=fmt)
        return buffer.getvalue()

    @Slot("QVariantList", result=str)
    def applyWorkbenchSimpleInpaint(self, keys) -> str:
        selected = [str(k) for k in (keys or [])]
        if not selected:
            message = QCoreApplication.translate("WorkbenchTasks", "No candidates")
            self._set_status(message)
            return message
        if not self._directory:
            message = "No project directory"
            self._set_status(message)
            return message
        entries: list[tuple[str, bytes | None, bytes | None, str, str]] = []
        filled_blocks = 0
        applied_pages: list[str] = []
        for page in self._pages:
            if page.name not in selected:
                continue
            img, mask, reason = self._simple_inputs(page)
            if reason is not None:
                continue
            filled, entry = workbench_ops.fill_simple_page(page.blocks, img, mask)
            if not entry["rects"]:
                continue
            dest = Path(self._directory) / "inpainted" / page.name
            before_base = page.base_path
            before_bytes = dest.read_bytes() if dest.is_file() else None
            existing = None
            if before_bytes is not None:
                try:
                    from utils.io_utils import imread

                    existing = imread(str(dest))
                except Exception:
                    existing = None
            if existing is not None and existing.shape == filled.shape:
                filled = workbench_ops.transfer_covered(
                    existing, img, filled, entry["rects"]
                )
            after_bytes = self._encode_image_bytes(filled, dest.suffix)
            after_base = str(dest)
            entries.append(
                (page.name, before_bytes, after_bytes, before_base, after_base)
            )
            filled_blocks += len(entry["rects"])
            applied_pages.append(page.name)
        if not entries:
            message = QCoreApplication.translate(
                "WorkbenchBatchView", "No page could be filled."
            )
            self._set_status(message)
            return message
        command = _InpaintCommand("inpaint", entries)
        self._push_undo_command(command)
        self._apply_inpaint_command(command, use_before=False)
        message = (
            QCoreApplication.translate("WorkbenchTasks", "Fill %1 page(s)").replace(
                "%1", str(len(applied_pages))
            )
            + f" · {filled_blocks} block(s)"
        )
        self._set_status(message)
        self.planWorkbenchSimpleInpaint()
        return message

    # ── demo data generation ──────────────────────────────────

    @classmethod
    def generate_demo_project(cls, directory: str | Path) -> Path:
        """Create a synthetic project (original + inpainted images + JSON).

        Kept under tmp/mainshell_agent/ and never committed.  Uses Pillow so
        the demo images exercise large-image decoding without pulling legacy
        QtWidgets modules into the QML process.
        """
        from PIL import Image, ImageDraw, ImageFont

        out = Path(directory)
        out.mkdir(parents=True, exist_ok=True)
        inpaint_dir = out / "inpainted"
        inpaint_dir.mkdir(exist_ok=True)

        def _font(size: int):
            for candidate in (
                "C:/Windows/Fonts/msyh.ttc",
                "C:/Windows/Fonts/msyhbd.ttc",
                "C:/Windows/Fonts/simsun.ttc",
            ):
                try:
                    return ImageFont.truetype(candidate, size)
                except Exception:
                    continue
            return ImageFont.load_default()

        pages_spec = [
            (
                "page_001.png",
                760,
                1040,
                [
                    {
                        "xyxy": [120, 120, 610, 320],
                        "text": ["こんにちは、", "元気ですか？"],
                        "translation": "你好，\n最近好吗？",
                        "font_size": 34,
                        "vertical": False,
                        "alignment": 1,
                    },
                    {
                        "xyxy": [150, 420, 390, 640],
                        "text": ["これはテストです"],
                        "translation": "这是测试文本",
                        "font_size": 30,
                        "vertical": True,
                        "alignment": 1,
                    },
                    {
                        "xyxy": [380, 700, 650, 880],
                        "text": ["See you tomorrow!"],
                        "translation": "明天见！",
                        "font_size": 28,
                        "vertical": False,
                        "alignment": 1,
                    },
                ],
            ),
            (
                "page_002.png",
                820,
                1120,
                [
                    {
                        "xyxy": [100, 150, 690, 380],
                        "text": ["Second page", "translation demo"],
                        "translation": "第二页\n翻译演示",
                        "font_size": 36,
                        "vertical": False,
                        "alignment": 1,
                    },
                    {
                        "xyxy": [160, 520, 620, 760],
                        "text": ["テキストボックス"],
                        "translation": "文本框示例",
                        "font_size": 32,
                        "vertical": True,
                        "alignment": 1,
                    },
                ],
            ),
            (
                "page_003.png",
                700,
                960,
                [
                    {
                        "xyxy": [120, 180, 580, 390],
                        "text": ["The end!"],
                        "translation": "完！",
                        "font_size": 42,
                        "vertical": False,
                        "alignment": 1,
                    }
                ],
            ),
        ]

        json_pages: dict[str, list[dict]] = {}
        image_info: dict[str, dict] = {}
        for page_index, (name, width, height, blocks) in enumerate(pages_spec):
            original = Image.new("RGB", (width, height), (248, 246, 240))
            draw = ImageDraw.Draw(original)
            # Page margin + decorative panel lines to make zoom/pan visible.
            for y in range(0, height, 80):
                draw.line([(0, y), (width, y)], fill=(238, 234, 224), width=1)
            for x in range(0, width, 80):
                draw.line([(x, 0), (x, height)], fill=(238, 234, 224), width=1)
            draw.rectangle([20, 20, width - 20, height - 20], outline=(190, 182, 168), width=2)
            draw.text((28, height - 44), f"Demo page {page_index + 1} / {len(pages_spec)}", fill=(120, 112, 100), font=_font(18))

            inpainted = original.copy()
            inpaint_draw = ImageDraw.Draw(inpainted)
            title_font = _font(26)
            for block_index, spec in enumerate(blocks):
                x1, y1, x2, y2 = spec["xyxy"]
                # White speech bubble + outline.
                draw.rounded_rectangle([x1, y1, x2, y2], radius=36, fill=(255, 255, 255), outline=(40, 40, 40), width=3)
                source_text = "\n".join(spec["text"]) if not spec["vertical"] else "|".join(spec["text"])
                draw.multiline_text(
                    ((x1 + x2) / 2, (y1 + y2) / 2),
                    source_text,
                    fill=(20, 20, 20),
                    font=title_font,
                    anchor="mm",
                    align="center",
                    spacing=8,
                )
                # Inpainted base: bubble cleared to white (no original glyphs).
                inpaint_draw.rounded_rectangle([x1, y1, x2, y2], radius=36, fill=(255, 255, 255), outline=(40, 40, 40), width=3)

            original.save(out / name)
            inpainted.save(inpaint_dir / name)
            image_info[name] = {"width": width, "height": height, "finish_code": 0}
            raw_blocks = []
            for spec in blocks:
                raw_blocks.append(
                    {
                        "xyxy": list(spec["xyxy"]),
                        "lines": [],
                        "language": "ja",
                        "angle": 0,
                        "text": list(spec["text"]),
                        "translation": spec["translation"],
                        "rich_text": "",
                        "fontformat": {
                            "font_family": "Microsoft YaHei UI",
                            "font_size": spec["font_size"],
                            "vertical": spec["vertical"],
                            "alignment": spec["alignment"],
                            "frgb": [24, 24, 24],
                            "srgb": [255, 255, 255],
                            "stroke_width": 0.0,
                            "opacity": 1.0,
                            "line_spacing": 1.2,
                            "letter_spacing": 1.0,
                        },
                    }
                )
            json_pages[name] = raw_blocks

        project_json = {
            "directory": str(out.resolve()),
            "current_img": pages_spec[0][0],
            "pages": json_pages,
            "image_info": image_info,
            "base_styles": [],
        }
        project_name = f"imgtrans_{out.name}.json"
        (out / project_name).write_text(json.dumps(project_json, ensure_ascii=False, indent=2), encoding="utf-8")
        return out

    # keep unused helper referenced for static checkers / future view helpers
    @staticmethod
    def _clamp_scale(value: float) -> float:
        return max(_CANVAS_SCALE_MIN, min(_CANVAS_SCALE_MAX, float(value)))
