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

import json
import os
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from PySide6.QtCore import (
    QAbstractListModel,
    QCoreApplication,
    QModelIndex,
    QObject,
    Property,
    QRectF,
    QSize,
    Qt,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QImageReader,
    QPainter,
    QPen,
)
from PySide6.QtQuick import QQuickImageProvider

from utils.config import pcfg

from .theme_bridge import ThemeBridge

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


def _as_rgb(value, default: tuple[int, int, int] = (0, 0, 0)) -> tuple[int, int, int]:
    try:
        parts = list(value)[:3]
        if len(parts) == 3:
            return tuple(max(0, min(255, int(round(float(p))))) for p in parts)  # type: ignore[return-value]
    except (TypeError, ValueError):
        pass
    return default


@dataclass
class BlockRecord:
    """Minimal TextBlock view shared with the QML overlay and list model."""

    bid: int
    xyxy: list[float]
    angle: float = 0.0
    source_lines: list[str] = field(default_factory=list)
    translation: str = ""
    rich_text: str = ""
    font_family: str = "Microsoft YaHei UI"
    font_size: float = 24.0
    vertical: bool = False
    alignment: int = 0
    frgb: tuple[int, int, int] = (0, 0, 0)
    srgb: tuple[int, int, int] = (0, 0, 0)
    stroke_width: float = 0.0
    opacity: float = 1.0
    selected: bool = False
    dirty: bool = False

    def rect(self) -> QRectF:
        x1, y1, x2, y2 = self.xyxy
        return QRectF(x1, y1, max(1.0, x2 - x1), max(1.0, y2 - y1))


@dataclass
class PageData:
    name: str
    original_path: str
    base_path: str
    width: int = 0
    height: int = 0
    blocks: list[BlockRecord] = field(default_factory=list)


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

    font_family = fontformat.get("font_family") or raw.get("font_family") or "Microsoft YaHei UI"
    font_size = _as_float(fontformat.get("font_size", raw.get("font_size", 24.0)), 24.0)
    if font_size <= 0:
        font_size = 24.0
    vertical = bool(fontformat.get("vertical", raw.get("vertical", False)))
    alignment = _as_int(fontformat.get("alignment", raw.get("_alignment", 0)), 0)
    frgb = fontformat.get("frgb")
    if not isinstance(frgb, (list, tuple)):
        if any(k in raw for k in ("fg_r", "fg_g", "fg_b")):
            frgb = [raw.get("fg_r", 0), raw.get("fg_g", 0), raw.get("fg_b", 0)]
        else:
            frgb = [0, 0, 0]
    srgb = fontformat.get("srgb")
    if not isinstance(srgb, (list, tuple)):
        if any(k in raw for k in ("bg_r", "bg_g", "bg_b")):
            srgb = [raw.get("bg_r", 0), raw.get("bg_g", 0), raw.get("bg_b", 0)]
        else:
            srgb = [0, 0, 0]

    return BlockRecord(
        bid=bid,
        xyxy=[x1, y1, x2, y2],
        angle=_as_float(raw.get("angle", 0.0), 0.0),
        source_lines=_as_str_list(raw.get("text")),
        translation=str(raw.get("translation") or ""),
        rich_text=str(raw.get("rich_text") or ""),
        font_family=str(font_family),
        font_size=font_size,
        vertical=vertical,
        alignment=alignment,
        frgb=_as_rgb(frgb),
        srgb=_as_rgb(srgb),
        stroke_width=_as_float(fontformat.get("stroke_width", raw.get("default_stroke_width", 0.0)), 0.0),
        opacity=max(0.0, min(1.0, _as_float(fontformat.get("opacity", 1.0), 1.0))),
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
            return blk.translation if (role == Qt.ItemDataRole.DisplayRole and blk.translation) else "\n".join(blk.source_lines)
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
        if role == self.TextUrlRole:
            page = self._controller.currentPageIndex
            rev = self._controller.textRevision
            return f"image://blocktext/{page}/{row}/{rev}"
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
        if kind not in ("base", "orig"):
            return QImage()
        image = self._controller.cached_page_image(kind, index)
        if image is not None and size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image if image is not None else QImage()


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


def _block_alignment(blk: BlockRecord) -> int:
    return 0 if blk.alignment == 0 else 2 if blk.alignment == 2 else 1


def _paint_block_text_image(image: QImage, blk: BlockRecord) -> None:
    text = blk.translation
    if not text:
        return
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setOpacity(max(0.0, min(1.0, blk.opacity)))
    rect = QRectF(0, 0, image.width(), image.height())
    color = QColor(*blk.frgb)
    base_px = max(6.0, blk.font_size)
    if blk.vertical:
        _paint_vertical_text(painter, text, rect, base_px, color)
    else:
        _paint_horizontal_text(painter, blk, text, rect, base_px, color)
    painter.end()


def _paint_horizontal_text(painter: QPainter, blk: BlockRecord, text: str, rect: QRectF, base_px: float, color: QColor) -> None:
    lines = [line for line in text.split("\n")] or [text]
    font = QFont(blk.font_family or "Microsoft YaHei UI")
    font.setPixelSize(max(6, int(round(base_px))))
    for _ in range(16):
        metrics = QFontMetricsF(font)
        widest = max((metrics.horizontalAdvance(line) for line in lines), default=0.0)
        line_h = metrics.lineSpacing()
        total_h = line_h * len(lines)
        if widest <= max(rect.width(), 1.0) and total_h <= max(rect.height(), 1.0):
            break
        if font.pixelSize() <= 6:
            break
        font.setPixelSize(max(6, int(font.pixelSize() * 0.9)))
    painter.setFont(font)
    painter.setPen(QPen(color))
    metrics = QFontMetricsF(font)
    line_h = metrics.lineSpacing()
    total_h = line_h * len(lines)
    y = rect.center().y() - total_h / 2.0
    alignment = _block_alignment(blk)
    for line in lines:
        line_w = metrics.horizontalAdvance(line)
        if alignment == 0:
            x = rect.left()
        elif alignment == 2:
            x = rect.right() - line_w
        else:
            x = rect.center().x() - line_w / 2.0
        painter.drawText(QRectF(x, y, max(line_w, 1.0), line_h), Qt.AlignmentFlag.AlignVCenter, line)
        y += line_h


def _paint_vertical_text(painter: QPainter, text: str, rect: QRectF, base_px: float, color: QColor) -> None:
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(max(6, int(round(base_px))))
    columns = [col for col in text.split("\n") if col] or [text]
    max_chars = max((len(col) for col in columns), default=1)
    for _ in range(16):
        metrics = QFontMetricsF(font)
        cell = max(metrics.height(), font.pixelSize() * 1.02)
        if cell * max_chars <= max(rect.height(), 1.0) or font.pixelSize() <= 6:
            break
        font.setPixelSize(max(6, int(font.pixelSize() * 0.9)))
    painter.setFont(font)
    painter.setPen(QPen(color))
    metrics = QFontMetricsF(font)
    cell = max(metrics.height(), font.pixelSize() * 1.02)
    col_w = max(metrics.horizontalAdvance("\u56fd"), font.pixelSize() * 0.92)
    total_w = col_w * len(columns)
    x_right = rect.center().x() + total_w / 2.0
    for col_index, column in enumerate(columns):
        cx = x_right - col_w * (col_index + 0.5)
        y = rect.center().y() - (cell * len(column)) / 2.0
        for char in column:
            painter.drawText(QRectF(cx - col_w / 2.0, y, col_w, cell), Qt.AlignmentFlag.AlignCenter, char)
            y += cell


class MainWindowController(QObject):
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
    modeChanged = Signal()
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
    geometryCommitted = Signal(str)  # future undo-stack commit hook

    def __init__(self, theme: ThemeBridge | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self._theme = theme or ThemeBridge()
        self._directory: str | None = None
        self._project_name = ""
        self._pages: list[PageData] = []
        self._page_index = -1
        self._page_serial = 0
        self._selected: set[int] = set()
        self._page_width = 0
        self._page_height = 0
        self._image_revision = 0
        self._image_cache: OrderedDict[tuple[str, int], QImage] = OrderedDict()
        self._thumb_cache: OrderedDict[tuple[int, int], QImage] = OrderedDict()
        self._block_text_cache: OrderedDict[tuple[int, int, int], QImage] = OrderedDict()
        self._text_revision = 0
        self._load_signals = _LoadSignals(self)
        self._load_signals.loaded.connect(self._on_image_loaded, Qt.ConnectionType.QueuedConnection)
        self._request_token = 0
        self._pending_images: set[tuple[str, int]] = set()
        self._project_serial = 0
        self._save_state = ""
        self._error = ""

        self._original_compare = int(round(float(getattr(pcfg, "original_transparency", 0.0)) * 100))
        self._text_layer_opacity = 100

        self._paint_mode = False
        self._text_edit_mode = bool(getattr(pcfg, "imgtrans_textedit", True))
        if self._text_edit_mode:
            self._paint_mode = False
        else:
            self._paint_mode = bool(getattr(pcfg, "imgtrans_paintmode", False))
        self._text_block_mode = bool(getattr(pcfg, "imgtrans_textblock", True))
        self._redetect_mode = False
        self._page_list_visible = False
        self._search_panel_visible = False
        self._overflow_mode = bool(getattr(pcfg, "overflow_mode", False))
        self._soft_keyboard_enabled = False
        self._config_panel_open = False

        self._detector_name = str(getattr(pcfg.module, "textdetector", "ysgyolo"))
        self._ocr_name = str(getattr(pcfg.module, "ocr", "paddleocr_v6_onnx"))
        self._inpaint_name = str(getattr(pcfg.module, "inpainter", "lama_large_512px"))
        self._translator_name = str(getattr(pcfg.module, "translator", "None"))
        self._last_action = ""
        self._status_message = ""
        self._display_lang = str(getattr(pcfg, "display_lang", "English"))
        self._recent = [str(p) for p in list(getattr(pcfg, "recent_proj_list", []) or [])]

        self._pages_model = PageListModel(self)
        self._blocks_model = TextBlockModel(self)

    # ── models ────────────────────────────────────────────────

    @property
    def pages_model(self) -> PageListModel:
        return self._pages_model

    @property
    def blocks_model(self) -> TextBlockModel:
        return self._blocks_model

    # ── project loading ───────────────────────────────────────

    @staticmethod
    def _local_path(value: str) -> str:
        text = str(value or "")
        if text.startswith("file:"):
            return QUrl(text).toLocalFile()
        return text

    @Slot(str, result=bool)
    def loadProject(self, path: str) -> bool:
        return self.load_project(path)

    def load_project(self, path: str) -> bool:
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
            inpainted_path = directory / "inpainted" / name
            base_path = inpainted_path if inpainted_path.exists() else original_path
            reader = QImageReader(str(original_path))
            reader.setAutoTransform(True)
            size = reader.size()
            width = size.width() if size.isValid() else 0
            height = size.height() if size.isValid() else 0
            raw_blocks = pages_json.get(name) if isinstance(pages_json, dict) else None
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
        self._pages = pages
        self._page_index = -1
        self._selected.clear()
        self._save_state = ""
        self._image_cache.clear()
        self._thumb_cache.clear()
        self._block_text_cache.clear()
        self._project_serial += 1
        self._text_revision += 1
        self._image_revision += 1
        self._request_token += 1
        self._pending_images.clear()
        self._error = ""
        self._pages_model.set_pages([p.name for p in pages], thumb_token=self._project_serial)
        if self._directory not in self._recent:
            self._recent.insert(0, self._directory)
            self._recent = self._recent[:14]
            self.recentChanged.emit()

        self.projectOpenChanged.emit()
        self.projectPathChanged.emit()
        self.projectNameChanged.emit()
        self.pageCountChanged.emit()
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

    @Property(int, notify=projectOpenChanged)
    def textRevision(self) -> int:
        return self._text_revision

    def block_text_image(self, page_index: int, row: int) -> QImage | None:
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
        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        _paint_block_text_image(image, blk)
        self._block_text_cache[key] = image
        self._block_text_cache.move_to_end(key)
        while len(self._block_text_cache) > 256:
            self._block_text_cache.popitem(last=False)
        return image

    def _select_page(self, index: int, force: bool = False) -> None:
        if not self._pages:
            return
        index = max(0, min(len(self._pages) - 1, int(index)))
        if not force and index == self._page_index:
            return
        page = self._pages[index]
        self._page_index = index
        self._page_serial += 1
        self._selected.clear()
        self._page_width = page.width
        self._page_height = page.height
        self._blocks_model.set_blocks(page.blocks)
        self._pages_model.set_current_index(index)
        self._request_page_images(index)

        self.currentPageIndexChanged.emit()
        self.currentPageNameChanged.emit()
        self.pageSizeChanged.emit()
        self.pageSerialChanged.emit()
        self.titleTextChanged.emit()
        self.blocksChanged.emit()
        self.selectionChanged.emit()
        self.selectedBlockCountChanged.emit()
        self.repaintRequested.emit()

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
        if not self._pending_images:
            self._bump_images()

    def _bump_images(self) -> None:
        self._image_revision += 1
        self.imagesChanged.emit()

    def _cache_image(self, key: tuple[str, int], image: QImage) -> None:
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
        image = self._image_cache.get(key)
        if image is not None:
            self._image_cache.move_to_end(key)
            return image
        return None

    def thumbnail_for_row(self, row: int, edge: int = _THUMB_PX) -> QImage | None:
        if not (0 <= row < len(self._pages)):
            return None
        key = (row, edge)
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
        self.originalCompareChanged.emit()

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
        enabled = bool(enabled)
        if enabled:
            self._paint_mode = True
            self._text_edit_mode = False
            self._redetect_mode = False
        else:
            self._paint_mode = False
        self.modeChanged.emit()
        self.repaintRequested.emit()

    @Property(bool, notify=modeChanged)
    def textEditMode(self) -> bool:
        return self._text_edit_mode

    @Slot(bool)
    def setTextEditMode(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled:
            self._text_edit_mode = True
            self._paint_mode = False
        else:
            self._text_edit_mode = False
            self._redetect_mode = False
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
        self.modeChanged.emit()
        self.repaintRequested.emit()

    @Property(bool, notify=modeChanged)
    def redetectMode(self) -> bool:
        return self._redetect_mode

    @Slot(bool)
    def setRedetectMode(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled and not self._text_edit_mode:
            return
        if enabled == self._redetect_mode:
            return
        self._redetect_mode = enabled
        self.modeChanged.emit()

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
        show = not self._search_panel_visible
        self._search_panel_visible = show
        if show:
            self._page_list_visible = False
        self.leftPanelChanged.emit()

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

    @Property(str, notify=modulesChanged)
    def inpaintName(self) -> str:
        return self._inpaint_name

    @Property(str, notify=modulesChanged)
    def translatorName(self) -> str:
        return self._translator_name

    _MODULE_OPTIONS = {
        "textdetector": ["ysgyolo", "ctd", "none"],
        "ocr": ["paddleocr_v6_onnx", "mit48px", "none"],
        "inpainter": ["lama_large_512px", "none"],
        "translator": ["None", "LLM", "Google"],
    }

    @Slot(str, result="QVariantList")
    def moduleOptions(self, kind: str) -> list[str]:
        options = list(self._MODULE_OPTIONS.get(str(kind), []))
        current = self._module_value(str(kind))
        if current and current not in options:
            options.insert(0, current)
        return options

    def _module_value(self, kind: str) -> str:
        if kind == "textdetector":
            return self._detector_name
        if kind == "ocr":
            return self._ocr_name
        if kind == "inpainter":
            return self._inpaint_name
        if kind == "translator":
            return self._translator_name
        return ""

    @Slot(str, str)
    def setModuleChoice(self, kind: str, value: str) -> None:
        value = str(value)
        changed = False
        if kind == "textdetector" and self._detector_name != value:
            self._detector_name = value
            changed = True
        elif kind == "ocr" and self._ocr_name != value:
            self._ocr_name = value
            changed = True
        elif kind == "inpainter" and self._inpaint_name != value:
            self._inpaint_name = value
            changed = True
        elif kind == "translator" and self._translator_name != value:
            self._translator_name = value
            changed = True
        if changed:
            self.modulesChanged.emit()
            self._set_status(f"{kind}: {value}")

    @Property(str, notify=statusChanged)
    def statusMessage(self) -> str:
        return self._status_message

    @Property(str, notify=statusChanged)
    def lastAction(self) -> str:
        return self._last_action

    def _set_status(self, message: str) -> None:
        self._status_message = message
        self.statusChanged.emit()

    @Slot(str)
    def triggerAction(self, action_id: str) -> None:
        self._last_action = str(action_id)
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

    @Property(str, notify=displayLangChanged)
    def displayLang(self) -> str:
        return self._display_lang

    @Slot(str)
    def setDisplayLang(self, lang: str) -> None:
        lang = str(lang)
        if lang == self._display_lang:
            return
        self._display_lang = lang
        self.displayLangChanged.emit()

    @Slot(result="QVariantList")
    def recentProjects(self) -> list[str]:
        return list(self._recent)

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

    @Slot(int, bool, result=bool)
    def clickBlock(self, bid: int, additive: bool) -> bool:
        blk = self._find_block(bid)
        if blk is None:
            return False
        if additive:
            if blk.bid in self._selected:
                self._selected.discard(blk.bid)
                blk.selected = False
                self._selection_changed()
                return False
            self._selected.add(blk.bid)
            blk.selected = True
            self._selection_changed()
            return True
        if blk.bid not in self._selected:
            self._set_selection({blk.bid})
        return True

    @Slot(int)
    def selectBlockOnly(self, bid: int) -> None:
        self._set_selection({int(bid)})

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
        self._selected = set(ids)
        for blk in self.current_blocks():
            blk.selected = blk.bid in self._selected
        self._selection_changed()

    def _selection_changed(self) -> None:
        self._blocks_model.notify_all()
        self.selectionChanged.emit()
        self.selectedBlockCountChanged.emit()
        self.repaintRequested.emit()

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
        """Commit a finished drag.  This is the future undo-stack push point."""
        dx = float(dx)
        dy = float(dy)
        if not self._selected or (abs(dx) < 1e-6 and abs(dy) < 1e-6):
            return
        before = []
        for blk in self.current_blocks():
            if blk.bid in self._selected:
                before.append((blk.bid, list(blk.xyxy)))
                blk.xyxy = [blk.xyxy[0] + dx, blk.xyxy[1] + dy, blk.xyxy[2] + dx, blk.xyxy[3] + dy]
                blk.dirty = True
                self._blocks_model.notify_block(blk)
        if before:
            self._mark_unsaved()
            self.blocksChanged.emit()
            self.repaintRequested.emit()
            self.geometryCommitted.emit("move")

    @Slot(int, float, float, float, float)
    def resizeBlock(self, bid: int, x: float, y: float, w: float, h: float) -> None:
        """Commit a finished resize.  Undo-stack hook mirrors commitBlockMove."""
        blk = self._find_block(bid)
        if blk is None:
            return
        x1 = float(x)
        y1 = float(y)
        x2 = x1 + max(4.0, float(w))
        y2 = y1 + max(4.0, float(h))
        if [x1, y1, x2, y2] == blk.xyxy:
            return
        blk.xyxy = [x1, y1, x2, y2]
        blk.dirty = True
        self._blocks_model.notify_block(blk)
        self._mark_unsaved()
        self.blocksChanged.emit()
        self.repaintRequested.emit()
        self.geometryCommitted.emit("resize")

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
