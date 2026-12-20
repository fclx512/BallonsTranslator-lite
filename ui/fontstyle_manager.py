"""
Font Style Manager — base styles + derived variants across the project.

Left panel: three banded sections (global library → project styles →
ungrouped), each row a two-line node (line 1 = swatch + name + block count,
line 2 = gray parameter summary; variants list only their diff fields) painted
by ``_StyleItemDelegate``. Library entries carry a source capsule instead of a
block count so they can't be mistaken for project styles.

Right panel (StyleDetail) is diff-first (2026-08-30 rework, design doc
查找替换与样式管理器重构_设计方案_存档.md §5): preview card + key-parameter
chip row + four collapsible field groups (``ui/style_format_editor.py``,
shared with the find/replace format editor) + per-page block chips.
Modes keep their previous semantics:

* base style — batch edit flattens the *changed* parameters onto every
  block of the style (other per-block overrides survive); rename, save as
  cross-project preset, delete.
* variant — only the override fields are editable; "reset to base" writes
  the base values back (the variant then dissolves on re-discovery).
* ungrouped signature — full-parameter apply + "promote to base style".

All batch operations go through BatchFontformatCommand (undoable) and
emit pages_dirtied / data_committed like before.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Tuple

from qtpy.QtCore import (
    QCoreApplication,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from qtpy.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPalette,
    QPen,
    QTextDocument,
)
from qtpy.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStyle,
    QStyledItemDelegate,
    QStyleOption,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from utils import global_styles as gstyle_store
from utils import shared
from utils.base_styles import (
    BaseStyle,
    BaseStyleNode,
    StyleEntry,
    StyleTree,
    VariantEntry,
    build_flatten_changes,
    build_variant_changes,
    compute_signature,
    copy_value,
    discover_style_tree,
    overrides_summary,
    variant_display_name,
)
from utils.block_actions import page_data_needs_sync
from utils.design_tokens import SPACE_1, SPACE_2, SPACE_3, SPACE_HALF
from utils.face_resolver import sync_face
from utils.fontformat import FontFormat
from utils.textblock import TextBlock

from .custom_widget import ConfigComboBox, SeparatorWidget
from .custom_widget.combobox import mark_unlisted_combo_item
from .custom_widget.notification import notification
from .style_format_editor import FormatEditorPanel

logger = logging.getLogger("font_style_manager")

# Re-exported for legacy importers (tests import these from this module).
__all__ = [
    "FontStyleManager",
    "StyleDetail",
    "StyleEntry",
    "compute_signature",
    "discover_styles",
]


def discover_styles(proj) -> List[StyleEntry]:
    """Legacy full-signature discovery (no base styles attached)."""
    return discover_style_tree(proj, []).ungrouped


# ═══════════════════════════════════════════════════════════════════════
# Style tree (left panel)
# ═══════════════════════════════════════════════════════════════════════


# 树节点第二行参数摘要的翻译 token（模块级字面量，定义处显式标注上下文）。
_SUMMARY_TOKENS = {
    "vert": QCoreApplication.translate("StyleTreeWidget", "Vertical"),
    "horz": QCoreApplication.translate("StyleTreeWidget", "Horizontal"),
    "italic": QCoreApplication.translate("StyleTreeWidget", "Italic"),
    "underline": QCoreApplication.translate("StyleTreeWidget", "Underline"),
    "strikeout": QCoreApplication.translate("StyleTreeWidget", "Strikeout"),
}


def _base_summary(ffmt: FontFormat) -> str:
    """Line-2 parameter summary for base/ungrouped nodes (translated)."""
    tokens = [ffmt.font_family, f"{ffmt.font_size:g}px"]
    tokens.append(
        _SUMMARY_TOKENS["vert"] if ffmt.vertical else _SUMMARY_TOKENS["horz"]
    )
    for attr in ("italic", "underline", "strikeout"):
        if getattr(ffmt, attr):
            tokens.append(_SUMMARY_TOKENS[attr])
    return " · ".join(tokens)


_DISPLAY_ROLE = Qt.ItemDataRole.UserRole + 1


# 主题色缓存：ui/misc.py 的解析每次都要读主题 JSON，逐行重绘里不能直接调
# （见「QSS 之外上色」的既有做法：其它调用点都在构造期取一次色）。
# 键含主题名，换肤后自动重算。
_ACCENT_CACHE: Dict[tuple, QColor] = {}


def _theme_accent(alpha: int = 255) -> QColor:
    """Current theme's ``@accentPrimary`` as a QColor (cached per theme)."""
    return _theme_var_color("@accentPrimary", alpha)


def _theme_var_color(key: str, alpha: int = 255) -> QColor:
    """Arbitrary theme variable as a QColor (cached per theme + key).

    与 _ACCENT_CACHE 同一缓存策略：ui/misc.py 的解析每次都读主题 JSON，
    只适合构造期调用；绘制路径里须走这里。
    """
    from utils.config import pcfg

    ck = (pcfg.darkmode, pcfg.dark_theme, pcfg.light_theme, key, alpha)
    color = _ACCENT_CACHE.get(ck)
    if color is None:
        from ui.misc import get_theme_color

        color = get_theme_color(alpha=alpha, key=key)
        _ACCENT_CACHE[ck] = color
    return color


class _StyleItemDelegate(QStyledItemDelegate):
    """Tree rows: section band / two-line node (swatch + name + count or tag).

    Section band — ``{"section": True, "title": …, "count": n}``; painted
    full-width with a translucent fill so the three groups (library /
    project / ungrouped) read as separate blocks instead of one flat list.

    Node row — optional ``"tag"`` replaces the right-hand block count with an
    accent capsule (library entries: 块数对模板没有意义，来源才是信息)。
    """

    _SWATCH = 14

    def paint(self, painter: QPainter, option, index):
        data = index.data(_DISPLAY_ROLE)
        if not data:
            super().paint(painter, option, index)
            return
        if data.get("section"):
            self._paint_section(painter, option, data)
            return
        if not data.get("two_line"):
            super().paint(painter, option, index)
            return
        self._paint_node(painter, option, data)

    def _paint_section(self, painter: QPainter, option, data: dict):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(0, 3, -6, -3)

        text_color = option.palette.color(QPalette.ColorRole.Text)
        painter.setPen(Qt.PenStyle.NoPen)
        band = QColor(text_color)
        band.setAlpha(22)
        painter.setBrush(band)
        painter.drawRoundedRect(rect, 5, 5)

        font = painter.font()
        font.setBold(True)
        font.setPixelSize(13)
        painter.setFont(font)
        painter.setPen(text_color)
        count_txt = str(data["count"]) if data.get("count") else ""
        count_w = (
            QFontMetrics(font).horizontalAdvance(count_txt) + 8 if count_txt else 0.0
        )
        inner = rect.adjusted(6, 0, -8, 0)
        title = data.get("title", "")
        avail = inner.width() - count_w
        fm = QFontMetrics(font)
        if fm.horizontalAdvance(title) > avail:
            title = fm.elidedText(title, Qt.TextElideMode.ElideRight, int(avail))
        painter.drawText(
            QRectF(inner.left(), inner.top(), avail, inner.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title,
        )
        if count_txt:
            sub = QColor(text_color)
            sub.setAlpha(150)
            painter.setPen(sub)
            painter.drawText(
                QRectF(
                    inner.right() - count_w,
                    inner.top(),
                    count_w,
                    inner.height(),
                ),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                count_txt,
            )
        painter.restore()

    def _paint_node(self, painter: QPainter, option, data: dict):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(4, 2, -4, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            # 用主题强调色而不是 palette.Highlight：QSS 给整行铺的是
            # @accentPrimary20（含缩进/箭头区），两层不同色会在色板处留接缝。
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_theme_accent(alpha=51))
            painter.drawRoundedRect(rect, 4, 4)

        text_color = option.palette.color(QPalette.ColorRole.Text)
        sub_color = QColor(text_color)
        sub_color.setAlpha(150)

        line1_h = 20.0
        x = rect.left()
        # Swatch: stroke ring outside, foreground inside (base identity).
        if data.get("fg") is not None:
            sw = self._SWATCH
            sw_rect = QRectF(x, rect.top() + (line1_h - sw) / 2, sw, sw)
            painter.setPen(Qt.PenStyle.NoPen)
            if data.get("st"):
                painter.setBrush(QColor(*data["st"]))
                painter.drawRoundedRect(sw_rect, sw / 3, sw / 3)
                inset = sw / 4
                sw_rect = sw_rect.adjusted(inset, inset, -inset, -inset)
            painter.setBrush(QColor(*data["fg"]))
            painter.drawRoundedRect(sw_rect, sw / 3, sw / 3)
            x += sw + 8

        # 右侧槽：库条目显示来源胶囊（块数对模板无意义），其余显示块数
        tag = data.get("tag") or ""
        right_txt = tag or (str(data["count"]) if data.get("count") else "")
        right_w = (
            QFontMetrics(option.font).horizontalAdvance(right_txt) + (14 if tag else 6)
            if right_txt
            else 0.0
        )

        # Line 1: name (elide before eliding — Windows GDI truncation guard).
        title_font = painter.font()
        title_font.setBold(True)
        title_font.setPixelSize(12)
        painter.setFont(title_font)
        avail = rect.right() - right_w - x
        title = data.get("title", "")
        fm = QFontMetrics(title_font)
        if fm.horizontalAdvance(title) > avail:
            title = fm.elidedText(title, Qt.TextElideMode.ElideRight, int(avail))
        painter.setPen(text_color)
        painter.drawText(
            QRectF(x, rect.top(), avail, line1_h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title,
        )
        if tag:
            chip = QRectF(
                rect.right() - right_w, rect.top() + 3, right_w - 2, line1_h - 6
            )
            accent = _theme_accent()
            pen = painter.pen()
            pen.setColor(accent)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(chip, 4, 4)
            chip_font = painter.font()
            chip_font.setBold(False)
            chip_font.setPixelSize(10)
            painter.setFont(chip_font)
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, tag)
        elif right_txt:
            painter.setPen(sub_color)
            painter.drawText(
                QRectF(rect.right() - right_w, rect.top(), right_w, line1_h),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                right_txt,
            )

        # Line 2: gray parameter summary.
        sub_font = painter.font()
        sub_font.setBold(False)
        sub_font.setPixelSize(11)
        painter.setFont(sub_font)
        painter.setPen(sub_color)
        sub = data.get("sub", "")
        fm2 = QFontMetrics(sub_font)
        avail2 = rect.width() - (x - rect.left())
        if fm2.horizontalAdvance(sub) > avail2:
            sub = fm2.elidedText(sub, Qt.TextElideMode.ElideRight, int(avail2))
        painter.drawText(
            QRectF(x, rect.top() + line1_h, avail2, rect.height() - line1_h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            sub,
        )
        painter.restore()


class StyleTreeWidget(QTreeWidget):
    """Left panel: three banded sections — global library / project / ungrouped.

    Node payloads (UserRole):
      {"type": "global",  "name": str}  (global style library entry)
      {"type": "base",    "identity": (family, vertical)}
      {"type": "variant", "identity": (family, vertical), "key": tuple}
      {"type": "sig",     "signature": str}

    Section headers carry no UserRole (not selectable) and hold their display
    data in ``_DISPLAY_ROLE`` — the delegate paints them as bands. ``populate``
    expands every section *after* insertion: ``QTreeWidgetItem.setExpanded``
    before ``addTopLevelItem`` is a no-op, so the sections used to come up
    collapsed (库区收起的直接后果＝库标题紧贴项目样式，两段连成一片).
    """

    node_selected = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StyleTree")
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setRootIsDecorated(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.setItemDelegate(_StyleItemDelegate(self))
        self.currentItemChanged.connect(self._on_current_changed)

    def _add_section(self, title: str, count: int) -> QTreeWidgetItem:
        """Append a non-selectable band row carrying its own display payload."""
        root = QTreeWidgetItem([title])
        root.setFlags(Qt.ItemFlag.ItemIsEnabled)
        root.setData(
            0, _DISPLAY_ROLE, {"section": True, "title": title, "count": count}
        )
        root.setSizeHint(0, QSize(0, 26))
        self.addTopLevelItem(root)
        return root

    def _add_node(self, parent: QTreeWidgetItem, payload: dict, display: dict, tip: str):
        child = QTreeWidgetItem()
        child.setData(0, Qt.ItemDataRole.UserRole, payload)
        child.setData(0, _DISPLAY_ROLE, display)
        child.setSizeHint(0, QSize(0, 42))
        child.setToolTip(0, tip)
        parent.addChild(child)
        return child

    def populate(self, tree: StyleTree, library_styles=None):
        self.blockSignals(True)
        self.clear()
        sections: List[QTreeWidgetItem] = []

        # ── Section 1: global style library (templates, not project data) ──
        if library_styles:
            root = self._add_section(
                self.tr("Global Style Library"), len(library_styles)
            )
            for entry in library_styles:
                ffmt = entry.fontformat
                self._add_node(
                    root,
                    {"type": "global", "name": entry.name},
                    {
                        "two_line": True,
                        "title": entry.name,
                        "sub": _base_summary(ffmt),
                        "tag": self.tr("Template"),
                        "fg": [int(c) for c in ffmt.foreground_color()],
                        "st": [int(c) for c in ffmt.stroke_color()]
                        if ffmt.stroke_width > 0
                        else None,
                    },
                    self.tr("Font: {f}\nOrientation: {o}").format(
                        f=ffmt.font_family,
                        o=self.tr("Vertical")
                        if ffmt.vertical
                        else self.tr("Horizontal"),
                    ),
                )
            sections.append(root)

        # ── Section 2: this project's base styles → variants ──────────────
        if tree.nodes:
            root = self._add_section(self.tr("Project Styles"), len(tree.nodes))
            for node in tree.nodes:
                base = node.base
                item = self._add_node(
                    root,
                    {"type": "base", "identity": base.identity},
                    {
                        "two_line": True,
                        "title": base.name,
                        "sub": _base_summary(base.fontformat),
                        "count": node.total_count,
                        "fg": [int(c) for c in base.fontformat.foreground_color()],
                        "st": [int(c) for c in base.fontformat.stroke_color()]
                        if base.fontformat.stroke_width > 0
                        else None,
                    },
                    self.tr("Font: {f}\nOrientation: {o}").format(
                        f=base.fontformat.font_family,
                        o=self.tr("Vertical")
                        if base.fontformat.vertical
                        else self.tr("Horizontal"),
                    ),
                )
                for var in node.variants:
                    fg = var.overrides.get("frgb")
                    st = var.overrides.get("srgb")
                    if fg is None:
                        fg = [int(c) for c in base.fontformat.foreground_color()]
                    if st is None:
                        st = (
                            [int(c) for c in base.fontformat.stroke_color()]
                            if base.fontformat.stroke_width > 0
                            else None
                        )
                    self._add_node(
                        item,
                        {"type": "variant", "identity": base.identity, "key": var.key},
                        {
                            "two_line": True,
                            # 行1 = 差异摘要（重复父名无信息量），行2 = 归属说明
                            "title": overrides_summary(var.overrides),
                            "sub": base.name,
                            "count": var.count,
                            "fg": [int(c) for c in fg[:3]],
                            "st": [int(c) for c in st[:3]] if st else None,
                        },
                        variant_display_name(base.name, var.overrides),
                    )
            sections.append(root)

        # ── Section 3: ungrouped signatures ───────────────────────────────
        if tree.ungrouped:
            root = self._add_section(self.tr("Ungrouped"), len(tree.ungrouped))
            for entry in tree.ungrouped:
                ffmt = entry.fontformat
                self._add_node(
                    root,
                    {"type": "sig", "signature": entry.signature},
                    {
                        "two_line": True,
                        "title": f"{ffmt.font_family} {ffmt.font_size:.0f}px",
                        "sub": _base_summary(ffmt),
                        "count": entry.count,
                        "fg": [int(c) for c in ffmt.foreground_color()],
                        "st": [int(c) for c in ffmt.stroke_color()]
                        if ffmt.stroke_width > 0
                        else None,
                    },
                    _base_summary(ffmt),
                )
            sections.append(root)

        for root in sections:
            root.setExpanded(True)
        self.blockSignals(False)

    def select_payload(self, payload: dict) -> bool:
        """Programmatically select the item matching *payload*."""
        if not payload:
            return False
        for item in self._iter_items():
            data = item.data(0, Qt.ItemDataRole.UserRole)
            if data is not None and self._payload_matches(data, payload):
                self.setCurrentItem(item)
                return True
        return False

    def _iter_items(self):
        """Depth-first walk over every item (sections added one more level)."""
        stack = [
            self.topLevelItem(i) for i in range(self.topLevelItemCount() - 1, -1, -1)
        ]
        while stack:
            item = stack.pop()
            yield item
            for j in range(item.childCount() - 1, -1, -1):
                stack.append(item.child(j))

    @staticmethod
    def _payload_matches(data: dict, payload: dict) -> bool:
        if data.get("type") != payload.get("type"):
            return False
        if data["type"] == "global":
            return data["name"] == payload["name"]
        if data["type"] == "base":
            return data["identity"] == payload["identity"]
        if data["type"] == "variant":
            return (
                data["identity"] == payload["identity"]
                and data["key"] == payload.get("key")
            )
        return data["signature"] == payload["signature"]

    def current_payload(self) -> dict | None:
        item = self.currentItem()
        if item is None:
            return None
        return item.data(0, Qt.ItemDataRole.UserRole)

    def _on_current_changed(self, current, _previous):
        if current is None:
            return
        data = current.data(0, Qt.ItemDataRole.UserRole)
        if data is not None:
            self.node_selected.emit(data)


# ═══════════════════════════════════════════════════════════════════════
# Reusable chips (preview parameter row + block distribution)
# ═══════════════════════════════════════════════════════════════════════


class _ChipBar(QWidget):
    """Wrapping row of small clickable chips.

    ``set_chips(chips)`` — *chips* is a list of
    ``(chip_id, label, color_hex_or_None)``; clicks re-emit ``chip_clicked``.

    Wrapping is laid out manually in ``resizeEvent`` — PyQt6 下 Python 自定义
    QLayout 子类在布局激活时会原生段错误（最小复现确认），故不走 QLayout。
    """

    chip_clicked = Signal(str)
    _SPACING = 4

    def __init__(self, parent=None):
        super().__init__(parent)
        self._chips: List[QPushButton] = []

    def clear_chips(self):
        for btn in self._chips:
            btn.setParent(None)
            btn.deleteLater()
        self._chips = []

    def set_chips(self, chips: List[Tuple[str, str, str | None]]):
        self.clear_chips()
        for chip_id, label, color in chips:
            btn = QPushButton(label)
            btn.setObjectName("ParamChip")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            if color:
                btn.setStyleSheet(f"ParamChip {{ background-color: {color}; }}")
            btn.clicked.connect(
                lambda _=False, cid=chip_id: self.chip_clicked.emit(cid)
            )
            btn.setParent(self)
            btn.show()
            self._chips.append(btn)
        self._relayout()

    def _relayout(self):
        x = y = 0
        row_h = 0
        avail = max(self.width(), 40)
        for btn in self._chips:
            hint = btn.sizeHint()
            w, h = hint.width(), hint.height()
            if x + w > avail and x > 0:
                x = 0
                y += row_h + self._SPACING
                row_h = 0
            btn.setGeometry(x, y, w, h)
            x += w + self._SPACING
            row_h = max(row_h, h)
        self.setMinimumHeight(y + row_h)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout()


class StylePreviewCard(QWidget):
    """Real-font preview card (QTextDocument approximation, v1 scope:
    family/size/color/weight/style/underline/alignment/line spacing)."""

    SAMPLE = "Aa Bb Gg 123"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StylePreviewCard")
        self.setFixedHeight(64)
        self._doc = QTextDocument(self)
        self._doc.setDefaultFont(QFont())
        opt = self._doc.defaultTextOption()
        opt.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._doc.setDefaultTextOption(opt)
        self._fg = QColor(0, 0, 0)

    def set_format(self, ffmt: FontFormat):
        sample = self.SAMPLE
        if ffmt.vertical:
            sample = "\n".join(self.SAMPLE.replace(" ", ""))
        weight = "bold" if ffmt.bold or (ffmt.font_weight or 0) >= 600 else "normal"
        fg = ffmt.foreground_color()
        self._fg = QColor(int(fg[0]), int(fg[1]), int(fg[2]))
        css = (
            f"font-family: '{ffmt.font_family}'; "
            f"font-size: {max(12, min(int(ffmt.font_size), 32))}px; "
            f"color: rgb({int(fg[0])},{int(fg[1])},{int(fg[2])}); "
            f"font-weight: {weight};"
        )
        if ffmt.italic:
            css += " font-style: italic;"
        if ffmt.underline:
            css += " text-decoration: underline;"
        self._doc.setHtml(
            f'<p style="line-height: 115%;"><span style="{css}">{sample}</span></p>'
        )
        self.update()

    @staticmethod
    def _rel_lum(c: QColor) -> float:
        def chan(v: int) -> float:
            x = v / 255.0
            return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4

        return 0.2126 * chan(c.red()) + 0.7152 * chan(c.green()) + 0.0722 * chan(c.blue())

    @classmethod
    def _contrast_ratio(cls, a: QColor, b: QColor) -> float:
        la, lb = cls._rel_lum(a), cls._rel_lum(b)
        hi, lo = max(la, lb), min(la, lb)
        return (hi + 0.05) / (lo + 0.05)

    def paintEvent(self, event):
        painter = QPainter(self)
        theme_bg = _theme_var_color("@emptyContentBackgroundColor")
        if self._contrast_ratio(self._fg, theme_bg) < 3.0:
            # 自动反色：样式的文字色与面板底色对比不足时，按文字明度反相铺底
            # （深字铺浅底、浅字铺深底），保证任意文字色下预览可读。
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            dark = self._rel_lum(self._fg) >= 0.5
            painter.setPen(
                QPen(_theme_var_color("@borderColor"), 1)
            )
            painter.setBrush(QColor(32, 32, 32) if dark else QColor(245, 245, 245))
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 6, 6)
        else:
            opt = QStyleOption()
            opt.initFrom(self)
            self.style().drawPrimitive(
                QStyle.PrimitiveElement.PE_Widget, opt, painter, self
            )
        self._doc.setTextWidth(self.width() - 16)
        # 直接水平垂直居中绘制，不传裁剪矩形：固定原点/裁剪矩形都会把字形
        # 上缘裁掉（HTML 行高与文档 size 的度量差），由控件自身边界兜底
        doc_size = self._doc.size()
        painter.translate(
            (self.width() - doc_size.width()) / 2,
            (self.height() - doc_size.height()) / 2,
        )
        self._doc.drawContents(painter)
        painter.end()


# ═══════════════════════════════════════════════════════════════════════
# StyleDetail (right panel)
# ═══════════════════════════════════════════════════════════════════════


class _SectionHeader(QLabel):
    """Bold label used as a section divider."""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        font = self.font()
        font.setBold(True)
        font.setPixelSize(13)
        self.setFont(font)


class StyleDetail(QScrollArea):
    """Right panel: base-style / variant / ungrouped-signature detail views."""

    # block navigation signal
    navigate_to_block = Signal(str, int)  # pagename, block_idx
    pages_dirtied = Signal()  # emitted after batch-apply modifies other pages
    data_committed = Signal()  # emitted after changes — caller should persist JSON
    # emitted after an apply / promote / delete; the container re-discovers
    # and reselects the node described by the payload (None = plain refresh)
    styles_changed = Signal(object)

    MODE_BASE = "base"
    MODE_VARIANT = "variant"
    MODE_SIG = "sig"
    MODE_GLOBAL = "global"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StyleDetail")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._mode: str | None = None
        self._base_node: BaseStyleNode | None = None
        self._variant: VariantEntry | None = None
        self._entry: StyleEntry | None = None
        self._lib_style: BaseStyle | None = None
        self._proj = None
        self._scene_manager = None

        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 无选中态（刚打开 / 选中项被删）：显示提示、整套内容收起。六个动作
        # 按钮只在各自模式的 show_* 里显隐，"没有模式"这条路没人隐藏它们，
        # 曾导致刚打开时六个按钮挤在一行被裁、且全都无从触发。
        self._hint = QLabel(self.tr("Select a style on the left to edit it"))
        self._hint.setObjectName("StyleDetailHint")
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setWordWrap(True)
        outer.addWidget(self._hint, 1)

        self._content = QWidget()
        self._layout = QVBoxLayout(self._content)
        self._layout.setSpacing(SPACE_1)
        self._layout.setContentsMargins(SPACE_3, SPACE_2, SPACE_3, SPACE_2)
        outer.addWidget(self._content, 1)

        # ── Header (rename + info) ────────────────────────────────
        self._name_edit = QLineEdit()
        self._name_edit.setToolTip(self.tr("Base style name"))
        self._name_edit.editingFinished.connect(self._on_name_edited)
        self._layout.addWidget(self._name_edit)

        self._header_info = QLabel()
        self._header_info.setWordWrap(True)
        self._layout.addWidget(self._header_info)

        # ── Preview card + key-parameter chips ────────────────────
        self._preview_card = StylePreviewCard()
        self._layout.addWidget(self._preview_card)

        self._chip_bar = _ChipBar()
        self._chip_bar.chip_clicked.connect(self._scroll_to_group)
        self._layout.addWidget(self._chip_bar)

        self._layout.addWidget(SeparatorWidget())

        self._font_migration = QWidget()
        self._font_migration.setObjectName("StyleFontMigration")
        migrate_layout = QVBoxLayout(self._font_migration)
        migrate_layout.setContentsMargins(SPACE_3, SPACE_2, SPACE_3, SPACE_2)
        migrate_layout.setSpacing(SPACE_1)
        self._migrate_title = QLabel()
        self._migrate_title.setObjectName("StyleFontMigrationTitle")
        migrate_layout.addWidget(self._migrate_title)
        migrate_controls = QHBoxLayout()
        migrate_controls.setContentsMargins(0, 0, 0, 0)
        migrate_controls.setSpacing(SPACE_2)
        self._migrate_combo = ConfigComboBox(fix_size=False, stretch=True)
        self._migrate_combo.currentIndexChanged.connect(self._update_migration_hint)
        migrate_controls.addWidget(self._migrate_combo, 1)
        self._migrate_btn = QPushButton(self.tr("Change font"))
        self._migrate_btn.setProperty("btnRole", "accent")
        self._migrate_btn.clicked.connect(self._migrate_variant_font)
        migrate_controls.addWidget(self._migrate_btn)
        migrate_layout.addLayout(migrate_controls)
        self._migrate_hint = QLabel()
        self._migrate_hint.setObjectName("StyleFontMigrationHint")
        self._migrate_hint.setWordWrap(True)
        migrate_layout.addWidget(self._migrate_hint)
        self._layout.addWidget(self._font_migration)
        self._font_migration.hide()

        # ── Four diff-first field groups ──────────────────────────
        self._panel = FormatEditorPanel()
        self._panel.field_changed.connect(self._on_field_changed)
        self._panel.setMinimumHeight(200)
        self._layout.addWidget(self._panel, 1)

        self._layout.addWidget(SeparatorWidget())

        # ── Secondary actions — one shared row, buttons shown per mode ──
        # 每个按钮带 btnRole 属性（config/stylesheet.css 按角色上色）：删除=危险红、
        # 库↔项目转移=强调色描边、重置/提升=中性。文案之外再给一层视觉语义。
        self._actions_row = QWidget()
        actions_lay = QHBoxLayout(self._actions_row)
        actions_lay.setContentsMargins(0, 1, 0, 1)
        actions_lay.setSpacing(SPACE_2)

        self._reset_base_btn = QPushButton(self.tr("Reset to Base"))
        self._reset_base_btn.setToolTip(
            self.tr(
                "Write the base style's values back to this variant's blocks; the variant dissolves when its overrides are gone."
            )
        )
        self._reset_base_btn.clicked.connect(self._reset_variant_to_base)
        actions_lay.addWidget(self._reset_base_btn)

        self._promote_btn = QPushButton(self.tr("Promote to Base Style"))
        self._promote_btn.setToolTip(
            self.tr(
                "Create a base style from this parameter set; blocks with the same font and orientation will join it automatically."
            )
        )
        self._promote_btn.clicked.connect(self._promote_to_base)
        actions_lay.addWidget(self._promote_btn)

        self._add_library_btn = QPushButton(self.tr("Add to Library"))
        self._add_library_btn.setProperty("btnRole", "accent")
        self._add_library_btn.setToolTip(
            self.tr("Save this base style into the global style library")
        )
        self._add_library_btn.clicked.connect(self._add_base_to_library)
        actions_lay.addWidget(self._add_library_btn)

        self._delete_base_btn = QPushButton(self.tr("Delete Style"))
        self._delete_base_btn.setProperty("btnRole", "danger")
        self._delete_base_btn.setToolTip(
            self.tr("Delete this base style; its blocks move to Ungrouped")
        )
        self._delete_base_btn.clicked.connect(self._delete_base_style)
        actions_lay.addWidget(self._delete_base_btn)

        self._copy_project_btn = QPushButton(self.tr("Copy to Project"))
        self._copy_project_btn.setProperty("btnRole", "accent")
        self._copy_project_btn.setToolTip(
            self.tr("Create a project base style from this library entry")
        )
        self._copy_project_btn.clicked.connect(self._copy_global_to_project)
        actions_lay.addWidget(self._copy_project_btn)

        self._delete_library_btn = QPushButton(self.tr("Delete from Library"))
        self._delete_library_btn.setProperty("btnRole", "danger")
        self._delete_library_btn.setToolTip(
            self.tr("Remove this entry from the global style library")
        )
        self._delete_library_btn.clicked.connect(self._delete_library_style)
        actions_lay.addWidget(self._delete_library_btn)

        self._layout.addWidget(self._actions_row)

        # ── Single Apply button ──────────────────────────────────
        self._apply_all_btn = QPushButton(self.tr("Apply Changes"))
        self._apply_all_btn.setObjectName("StyleApplyAllBtn")
        self._apply_all_btn.setProperty("btnRole", "primary")
        self._apply_all_btn.clicked.connect(self._apply_all)
        self._layout.addWidget(self._apply_all_btn)

        self._layout.addWidget(SeparatorWidget())

        # ── Block distribution chips ──────────────────────────────
        self._layout.addWidget(_SectionHeader(self.tr("Blocks Using This Style")))
        self._block_chips = _ChipBar()
        self._block_chips.chip_clicked.connect(self._on_page_chip_clicked)
        self._layout.addWidget(self._block_chips)

        self._layout.addStretch()
        self.setWidget(container)
        self.show_empty()

    # ── Public API ─────────────────────────────────────────────────

    def set_project(self, proj, scene_manager):
        """Store references for applying changes."""
        self._proj = proj
        self._scene_manager = scene_manager

    def show_empty(self):
        """Clear the panel back to the "nothing selected" state.

        Called on construction and whenever the tree ends up without a
        selection (fresh open, or the selected style was just deleted).
        """
        self._mode = None
        self._base_node = None
        self._variant = None
        self._entry = None
        self._lib_style = None
        self._content.hide()
        self._hint.show()

    def _enter_mode(self):
        """Switch from the empty state to a populated detail view."""
        self._content.show()
        self._hint.hide()

    # -- mode dispatch -------------------------------------------------

    def show_base_style(self, node: BaseStyleNode):
        self._enter_mode()
        self._mode = self.MODE_BASE
        self._base_node = node
        self._variant = None
        self._entry = None
        self._lib_style = None
        base = node.base
        ffmt = base.fontformat

        self._name_edit.blockSignals(True)
        self._name_edit.setText(base.name)
        self._name_edit.blockSignals(False)

        self._header_info.setText(
            self.tr("Base style — {n} blocks across {p} pages").format(
                n=node.total_count, p=node.page_count
            )
        )

        self._panel.setMinimumHeight(200)
        self._panel.setMaximumHeight(16777215)
        self._panel.set_format(ffmt)
        self._refresh_preview_and_chips(ffmt)

        blocks = list(node.pure.blocks)
        for var in node.variants:
            blocks.extend(var.blocks)
        self._populate_block_list(blocks)

        self._name_edit.show()
        self._font_migration.hide()
        self._reset_base_btn.hide()
        self._promote_btn.hide()
        self._add_library_btn.show()
        self._delete_base_btn.show()
        self._copy_project_btn.hide()
        self._delete_library_btn.hide()

    def show_variant(self, node: BaseStyleNode, variant: VariantEntry):
        self._enter_mode()
        self._mode = self.MODE_VARIANT
        self._base_node = node
        self._variant = variant
        self._entry = None
        self._lib_style = None
        base = node.base

        rep = self._representative_ffmt(variant, base.fontformat)
        self._header_info.setText(
            self.tr("Variant of “{name}” — {n} blocks across {p} pages").format(
                name=base.name, n=variant.count, p=variant.page_count
            )
        )

        # 差异优先：变体只渲染 override 字段，其余组隐藏
        self._panel.setMinimumHeight(110)
        self._panel.setMaximumHeight(200)
        self._panel.set_format(rep, only_fields=set(variant.overrides))
        self._refresh_preview_and_chips(rep)

        self._populate_block_list(variant.blocks)

        self._name_edit.hide()
        orientation = self.tr("Vertical") if base.fontformat.vertical else self.tr("Horizontal")
        self._migrate_title.setText(
            self.tr("Change this variant's font · %1").replace("%1", orientation)
        )
        self._populate_migration_fonts(base.fontformat.font_family)
        self._font_migration.show()
        self._reset_base_btn.show()
        self._promote_btn.hide()
        self._add_library_btn.hide()
        self._delete_base_btn.hide()
        self._copy_project_btn.hide()
        self._delete_library_btn.hide()

    def show_entry(self, entry: StyleEntry):
        """Ungrouped signature entry (legacy view)."""
        self._enter_mode()
        self._mode = self.MODE_SIG
        self._base_node = None
        self._variant = None
        self._entry = entry
        self._lib_style = None
        ffmt = entry.fontformat
        self._panel.setMinimumHeight(200)
        self._panel.setMaximumHeight(16777215)

        self._header_info.setText(
            self.tr("Ungrouped — applied to {n} blocks across {p} pages").format(
                n=entry.count, p=entry.page_count
            )
        )

        self._panel.set_format(ffmt)
        self._refresh_preview_and_chips(ffmt)

        self._populate_block_list(entry.blocks)

        self._name_edit.hide()
        self._font_migration.hide()
        self._reset_base_btn.hide()
        self._promote_btn.show()
        self._add_library_btn.hide()
        self._delete_base_btn.hide()
        self._copy_project_btn.hide()
        self._delete_library_btn.hide()

    def show_library_style(self, style: BaseStyle):
        """Global style library entry: standalone template, no blocks."""
        self._enter_mode()
        self._mode = self.MODE_GLOBAL
        self._base_node = None
        self._variant = None
        self._entry = None
        self._lib_style = style
        ffmt = style.fontformat
        self._panel.setMinimumHeight(200)
        self._panel.setMaximumHeight(16777215)

        self._name_edit.blockSignals(True)
        self._name_edit.setText(style.name)
        self._name_edit.blockSignals(False)

        self._header_info.setText(
            self.tr(
                "Global style — template only; copy it into the project to apply"
            )
        )

        self._panel.set_format(ffmt)
        self._refresh_preview_and_chips(ffmt)
        self._block_chips.clear_chips()

        self._name_edit.show()
        self._font_migration.hide()
        self._reset_base_btn.hide()
        self._promote_btn.hide()
        self._add_library_btn.hide()
        self._delete_base_btn.hide()
        self._copy_project_btn.show()
        self._delete_library_btn.show()

    def _populate_migration_fonts(self, current_family: str):
        from utils.config import pcfg

        if not shared.ALL_FONT_FAMILIES:
            shared.init_font_list()
        families = list(shared.get_filtered_font_list(pcfg.excluded_fonts))
        self._migrate_combo.blockSignals(True)
        self._migrate_combo.clear()
        if current_family and current_family not in families:
            self._migrate_combo.addItem(current_family)
            mark_unlisted_combo_item(
                self._migrate_combo, 0, current_family in shared.ALL_FONT_FAMILIES
            )
        for family in families:
            self._migrate_combo.addItem(family)
        self._migrate_combo.setCurrentText(current_family)
        self._migrate_combo.blockSignals(False)
        self._update_migration_hint()

    def _update_migration_hint(self, *_args):
        if self._base_node is None or self._proj is None:
            self._migrate_btn.setEnabled(False)
            return
        family = self._migrate_combo.currentText()
        current = self._base_node.base.fontformat
        pending = self._mode == self.MODE_VARIANT and bool(self._panel.changed_values())
        self._migrate_btn.setEnabled(
            bool(family) and family != current.font_family and not pending
        )
        if pending:
            self._migrate_hint.setText(
                self.tr("Apply your other edits before changing the font.")
            )
            return
        if not family or family == current.font_family:
            self._migrate_hint.setText(
                self.tr("Only this variant's blocks move; other styles stay unchanged.")
            )
            return
        target = next(
            (bs for bs in self._proj.base_styles
             if bs.identity == (family, bool(current.vertical))),
            None,
        )
        self._migrate_hint.setText(
            self.tr("Destination: %1 · only this variant's blocks move.").replace(
                "%1", target.name
            )
            if target is not None
            else self.tr("Destination: Ungrouped · no matching project style.")
        )

    def _migrate_variant_font(self):
        if (
            self._mode != self.MODE_VARIANT
            or self._variant is None
            or self._base_node is None
            or self._proj is None
            or self._panel.changed_values()
        ):
            return
        base = self._base_node.base
        family = self._migrate_combo.currentText()
        from utils.config import pcfg

        available = set(shared.get_filtered_font_list(pcfg.excluded_fonts))
        if not family or family == base.fontformat.font_family or family not in available:
            return
        node = next(
            (node for node in discover_style_tree(self._proj, self._proj.base_styles).nodes
             if node.base is base),
            None,
        )
        variant = next(
            (entry for entry in node.variants if entry.key == self._variant.key),
            None,
        ) if node is not None else None
        if variant is None or not variant.blocks:
            QMessageBox.information(
                self, self.tr("Style changed"),
                self.tr("This variant no longer has matching blocks. Refresh and try again."),
            )
            self.styles_changed.emit(None)
            return
        target = next(
            (bs for bs in self._proj.base_styles
             if bs.identity == (family, bool(base.fontformat.vertical))),
            None,
        )
        destination = target.name if target is not None else self.tr("Ungrouped")
        message = self.tr(
            "Change the font of %1 blocks to %2? Other formatting stays unchanged. Destination: %3."
        ).replace("%1", str(variant.count)).replace("%2", family).replace("%3", destination)
        if QMessageBox.question(
            self, self.tr("Change variant font"), message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        changes = build_variant_changes(
            variant.blocks, self._proj, {"font_family": family}
        )
        if not changes:
            return
        reselect = (
            {"type": "base", "identity": target.identity}
            if target is not None
            else {"type": "sig", "signature": compute_signature(changes[0]["new_ffmt"])}
        )
        self._apply_ffmt_changes(changes, reselect, self.tr("Change variant font"))

    def _representative_ffmt(
        self, variant: VariantEntry, fallback: FontFormat
    ) -> FontFormat:
        """First live block of the variant as the display representative."""
        for pname, bidx in variant.blocks:
            page = self._proj.pages.get(pname) if self._proj else None
            if page is not None and 0 <= bidx < len(page):
                return page[bidx].fontformat
        return fallback

    # -- preview & chips ---------------------------------------------------

    def _refresh_preview_and_chips(self, ffmt: FontFormat):
        self._preview_card.set_format(ffmt)

        chips: List[Tuple[str, str, str | None]] = [
            ("text", ffmt.font_family, None),
            ("text", f"{ffmt.font_size:g}px", None),
        ]
        if ffmt.italic:
            chips.append(("text", self.tr("Italic"), None))
        if ffmt.underline:
            chips.append(("text", self.tr("Underline"), None))
        if ffmt.strikeout:
            chips.append(("text", self.tr("Strikeout"), None))
        fg = ffmt.foreground_color()
        fg_hex = "#{:02X}{:02X}{:02X}".format(*[int(c) for c in fg[:3]])
        chips.append(("color", fg_hex, fg_hex))
        if ffmt.stroke_width > 0:
            chips.append(
                ("color", self.tr("Stroke {n}px").format(n=f"{ffmt.stroke_width:g}"), None)
            )
        if ffmt.shadow_radius > 0:
            chips.append(("effects", self.tr("Shadow"), None))
        if ffmt.gradient_enabled:
            chips.append(("effects", self.tr("Gradient"), None))
        if ffmt.opacity < 1.0:
            chips.append(("color", self.tr("Opacity: {o}").format(o=ffmt.opacity), None))
        self._chip_bar.set_chips(chips)

    def _scroll_to_group(self, key: str):
        self._panel.scroll_to_group(key)

    def _on_field_changed(self, _fname: str):
        """Live-update the preview card while the user edits fields."""
        ffmt = self._panel.baseline_copy()
        self._panel.sync_into(ffmt)
        self._refresh_preview_and_chips(ffmt)
        if self._mode == self.MODE_VARIANT:
            self._update_migration_hint()

    # -- block distribution -------------------------------------------------

    def _populate_block_list(self, blocks: List[Tuple[str, int]]):
        """Per-page chips: ``p1.png (3)`` — click jumps to the first block."""
        self._block_chips.clear_chips()
        if self._proj is None:
            return
        page_map: Dict[str, List[int]] = {}
        for pname, bidx in blocks:
            page_map.setdefault(pname, []).append(bidx)

        chips: List[Tuple[str, str, str | None]] = []
        tooltips: List[str] = []
        for pname, bidx_list in sorted(page_map.items()):
            bidx_list = sorted(bidx_list)
            chips.append((f"{pname}\x00{bidx_list[0]}", f"{pname}  ({len(bidx_list)})", None))
            tooltips.append(self.tr("Blocks: {n}").format(
                n=", ".join(str(b) for b in bidx_list[:20])
            ))
        self._block_chips.set_chips(chips)
        chips_widgets = self._block_chips._chips
        for i, tip in enumerate(tooltips):
            if i < len(chips_widgets):
                chips_widgets[i].setToolTip(tip)

    def _on_page_chip_clicked(self, chip_id: str):
        pname, _, bidx = chip_id.partition("\x00")
        if pname:
            self.navigate_to_block.emit(pname, int(bidx))

    # ── Change collection & apply ───────────────────────────────────

    def _collect_changed(self) -> Dict:
        """Quantized diff of the field editors against the baseline format.

        Only fields the user actually changed become part of the change —
        the flatten semantics rely on this (untouched parameters must not
        clobber per-block overrides).
        """
        return self._panel.changed_values()

    def _apply_ffmt_changes(
        self, changes: List[Dict], reselect, description: str, *, base_snapshot=None
    ):
        """Shared batch-apply flow: undo command → apply → rebuild → refresh."""
        # 1. Create the command FIRST — its constructor captures the current
        #    live-item state (HTML / rect) for undo BEFORE we modify anything.
        if changes or base_snapshot is not None:
            if self._scene_manager is not None:
                from .fontstyle_manager_commands import BatchFontformatCommand

                cmd = BatchFontformatCommand(
                    self._proj, self._scene_manager, changes, description,
                    base_snapshot=base_snapshot,
                )
                self._scene_manager.canvas.push_text_command(cmd)
            self._apply_changes_to_blocks(changes)

        # Notify main window to refresh page list (dirty indicators)
        self.pages_dirtied.emit()
        # Notify main window to persist project data (JSON) immediately
        self.data_committed.emit()

        # 2. Rebuild the current page's canvas items from the project data
        #    so the visual is fully in sync with the updated blocks.
        if self._scene_manager is not None and changes:
            self._scene_manager.updateSceneTextitems()

        # 3. Let the container re-discover styles and reselect.
        self.styles_changed.emit(reselect)

    def _apply_changes_to_blocks(self, changes: List[Dict]):
        """Apply new_ffmt to every block in *changes* directly (no undo)."""
        from .fontstyle_manager_commands import _find_blk_item

        current_pname = self._proj.current_img if self._proj else None
        for ch in changes:
            pname = ch["pagename"]
            bidx = ch["block_idx"]
            new_ffmt = ch["new_ffmt"]

            if pname == current_pname:
                item = _find_blk_item(self._scene_manager, bidx)
                if item is not None:
                    item.set_fontformat(new_ffmt, set_char_format=True)
                    continue
                # 画布 item 不在（场景重建/离屏测试）→ 落数据层兜底
            page = self._proj.pages.get(pname)
            if page is None or not 0 <= bidx < len(page):
                continue
            blk = page[bidx]
            blk.fontformat = new_ffmt
            self._proj.mark_page_needs_rerender(pname)

    # -- apply dispatch ----------------------------------------------------

    def _apply_all(self):
        """Apply all field edits at once, per current mode."""
        if self._mode == self.MODE_BASE:
            self._apply_base()
        elif self._mode == self.MODE_VARIANT:
            self._apply_variant()
        elif self._mode == self.MODE_SIG:
            self._apply_sig()
        elif self._mode == self.MODE_GLOBAL:
            self._apply_library_entry()

    def _apply_library_entry(self):
        """Write the edited parameters back into the library entry."""
        if self._lib_style is None:
            return
        if not self._collect_changed():
            return
        ffmt = self._lib_style.fontformat
        self._panel.sync_into(ffmt)
        # face 为派生显示缓存：family/weight 可被编辑，定型后重算
        sync_face(ffmt)
        gstyle_store.save_global_styles()
        self.styles_changed.emit({"type": "global", "name": self._lib_style.name})

    def _apply_base(self):
        """Flatten the *changed* parameters onto every block of the style."""
        if self._base_node is None or self._proj is None:
            return
        changed = self._collect_changed()
        if not changed:
            return
        base_style = self._base_node.base
        new_identity = (
            changed.get("font_family", base_style.fontformat.font_family),
            bool(changed.get("vertical", base_style.fontformat.vertical)),
        )
        if new_identity != base_style.identity and any(
            bs is not base_style and bs.identity == new_identity
            for bs in self._proj.base_styles
        ):
            QMessageBox.warning(
                self, self.tr("Style already exists"),
                self.tr("A project style with this font and orientation already exists. No changes were applied."),
            )
            return
        old_ffmt = base_style.fontformat.deepcopy()
        # Collect first (blocks are matched by the *current* identity key),
        # then update the base — a family/orientation change would otherwise
        # re-key the style before its own blocks are gathered.
        changes = build_flatten_changes(self._proj, base_style, changed)
        for k, v in changed.items():
            setattr(base_style.fontformat, k, copy_value(v))
        sync_face(base_style.fontformat)
        self._apply_ffmt_changes(
            changes,
            {"type": "base", "identity": base_style.identity},
            self.tr("Edit base style"),
            base_snapshot=(base_style, old_ffmt, base_style.fontformat.deepcopy()),
        )

    def _apply_variant(self):
        """Write the *changed* parameters onto this variant's blocks only."""
        if self._variant is None or self._proj is None:
            return
        changed = self._collect_changed()
        if not changed:
            return
        changes = build_variant_changes(self._variant.blocks, self._proj, changed)
        reselect = (
            {"type": "base", "identity": self._base_node.base.identity}
            if self._base_node is not None
            else None
        )
        self._apply_ffmt_changes(changes, reselect, self.tr("Edit variant style"))

    def _reset_variant_to_base(self):
        """Write the base values back for every override field of the variant."""
        if (
            self._mode != self.MODE_VARIANT
            or self._variant is None
            or self._base_node is None
            or self._proj is None
        ):
            return
        base_ffmt = self._base_node.base.fontformat
        changed: Dict = {}
        for f in self._variant.overrides:
            if f not in ("font_family", "vertical"):
                changed[f] = copy_value(getattr(base_ffmt, f, None))
        if not changed:
            return
        changes = build_variant_changes(self._variant.blocks, self._proj, changed)
        if not changes:
            return
        reselect = {"type": "base", "identity": self._base_node.base.identity}
        self._apply_ffmt_changes(
            changes, reselect, self.tr("Reset variant to base")
        )

    def _apply_sig(self):
        """Full-parameter apply onto signature-matched blocks."""
        if self._entry is None or self._proj is None:
            return
        candidate = self._panel.current_values()
        new_ffmt = self._entry.fontformat.deepcopy()
        for k, v in candidate.items():
            setattr(new_ffmt, k, copy_value(v))
        # face 为派生显示缓存：整包定型后重算（快照之前）
        sync_face(new_ffmt)
        changes = self._changes_for_targets(new_ffmt)
        if not changes:
            return
        self._apply_ffmt_changes(
            changes,
            {"type": "base", "identity": (new_ffmt.font_family, bool(new_ffmt.vertical))},
            self.tr("Batch edit font style"),
        )

    def _collect_live_blocks(self) -> List[Tuple[str, int, "TextBlock"]]:
        """Re-derive the entry's blocks by matching signatures at apply time."""
        if self._entry is None or self._proj is None:
            return []
        sig = self._entry.signature
        live = []
        for pname, blklist in self._proj.pages.items():
            for bidx, blk in enumerate(blklist):
                if compute_signature(blk.fontformat) == sig:
                    live.append((pname, bidx, blk))
        return live

    def _changes_for_targets(self, new_ffmt: FontFormat) -> List[Dict]:
        """Full-replacement change list for every block carrying the style."""
        changes = []
        for pname, bidx, blk in self._collect_live_blocks():
            changes.append(
                {
                    "pagename": pname,
                    "block_idx": bidx,
                    "old_ffmt": blk.fontformat.deepcopy(),
                    "new_ffmt": new_ffmt.deepcopy(),
                }
            )
        return changes

    # -- base style management actions ------------------------------------

    def _on_name_edited(self):
        new_name = self._name_edit.text().strip()
        if not new_name:
            return
        if self._mode == self.MODE_BASE and self._base_node is not None:
            base = self._base_node.base
            if new_name != base.name:
                base.name = new_name
                self.data_committed.emit()
                self.styles_changed.emit(
                    {"type": "base", "identity": base.identity}
                )
        elif self._mode == self.MODE_GLOBAL and self._lib_style is not None:
            entry = self._lib_style
            if new_name == entry.name:
                return
            # 库内名字唯一：冲突时自动加后缀，不打扰
            entry.name = gstyle_store.unique_name(new_name)
            gstyle_store.save_global_styles()
            self.styles_changed.emit({"type": "global", "name": entry.name})

    def _add_base_to_library(self):
        """Deepcopy the base style into the global library (项目 → 库)."""
        if self._mode != self.MODE_BASE or self._base_node is None:
            return
        base = self._base_node.base
        existing = gstyle_store.find_by_name(base.name)
        reselect = {"type": "global", "name": base.name}
        if existing is not None:
            ret = QMessageBox.question(
                self,
                self.tr("Add to Library"),
                self.tr("A library style named “{name}” already exists.\nOverwrite it with this base style?").format(name=base.name),
            )
            if ret != QMessageBox.StandardButton.Yes:
                return
            existing.fontformat = base.fontformat.deepcopy()
            sync_face(existing.fontformat)
            gstyle_store.save_global_styles()
        else:
            entry = gstyle_store.add_style(base.name, base.fontformat)
            reselect = {"type": "global", "name": entry.name}
        self.styles_changed.emit(reselect)

    def _copy_global_to_project(self):
        """Create a project base style from the library entry (库 → 项目)."""
        if self._mode != self.MODE_GLOBAL or self._lib_style is None:
            return
        if self._proj is None:
            return
        entry = self._lib_style
        identity = entry.identity
        existing = next(
            (bs for bs in self._proj.base_styles if bs.identity == identity),
            None,
        )
        if existing is not None:
            ret = QMessageBox.question(
                self,
                self.tr("Copy to Project"),
                self.tr("A base style with the same font and orientation already exists in this project: “{name}”.\nOverwrite its parameters with the library style?").format(name=existing.name),
            )
            if ret != QMessageBox.StandardButton.Yes:
                return
        # 名字与项目内其他样式（不同身份键）冲突时自动加后缀，不打扰
        taken = {
            bs.name for bs in self._proj.base_styles if bs is not existing
        }
        final_name = entry.name
        n = 2
        while final_name in taken:
            final_name = f"{entry.name} {n}"
            n += 1
        if existing is not None:
            existing.fontformat = entry.fontformat.deepcopy()
            existing.name = final_name
            sync_face(existing.fontformat)
        else:
            self._proj.base_styles.append(
                BaseStyle(final_name, entry.fontformat.deepcopy())
            )
        self.data_committed.emit()
        self.styles_changed.emit({"type": "base", "identity": identity})

    def _delete_library_style(self):
        if self._mode != self.MODE_GLOBAL or self._lib_style is None:
            return
        entry = self._lib_style
        ret = QMessageBox.question(
            self,
            self.tr("Delete from Library"),
            self.tr("Delete library style “{name}”?").format(name=entry.name),
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        gstyle_store.remove_style(entry)
        self._lib_style = None
        self.styles_changed.emit(None)

    def _delete_base_style(self):
        if self._base_node is None or self._proj is None:
            return
        base = self._base_node.base
        ret = QMessageBox.question(
            self,
            self.tr("Delete Base Style"),
            self.tr(
                "Delete base style “{name}”?\n"
                "No block parameters change; its blocks move to Ungrouped."
            ).format(name=base.name),
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        if base in self._proj.base_styles:
            self._proj.base_styles.remove(base)
        self._base_node = None
        self.data_committed.emit()
        self.styles_changed.emit(None)

    def _promote_to_base(self):
        """Create a base style from this ungrouped parameter set."""
        if self._entry is None or self._proj is None:
            return
        ffmt = self._entry.fontformat
        identity = (ffmt.font_family, bool(ffmt.vertical))
        if any(bs.identity == identity for bs in self._proj.base_styles):
            QMessageBox.warning(
                self,
                self.tr("Promote to Base Style"),
                self.tr("A base style with this font and orientation already exists."),
            )
            return

        new_style = BaseStyle(ffmt.font_family, ffmt.deepcopy())
        self._proj.base_styles.append(new_style)
        self.data_committed.emit()
        self.styles_changed.emit({"type": "base", "identity": identity})


# ═══════════════════════════════════════════════════════════════════════
# FontStyleManager — top-level container
# ═══════════════════════════════════════════════════════════════════════


class FontStyleManager(QWidget):
    """Left-right split panel: style tree + style detail.

    Designed to be used inside a QDialog (see MainWindow
    on_open_fontstyle_manager). While open, any text undo-stack activity
    (single-block edits on the canvas) triggers a debounced re-discovery so
    the tree tracks parameter drift live.
    """

    # Emitted when user clicks a block in the detail panel
    navigate_to_block = Signal(str, int)  # pagename, block_idx
    pages_dirtied = Signal()  # relayed from StyleDetail after batch-apply
    data_committed = Signal()  # relayed from StyleDetail — persist JSON

    _REFRESH_DEBOUNCE_MS = 300

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("FontStyleManager")

        self._proj = None
        self._scene_manager = None
        self._tree: StyleTree | None = None
        self._node_map: Dict[tuple, BaseStyleNode] = {}
        self._sig_map: Dict[str, StyleEntry] = {}

        # ── Left: StyleTree (+ new-library-style action) ─────────
        self.styleTree = StyleTreeWidget()
        self.styleTree.node_selected.connect(self._on_node_selected)

        self._new_style_btn = QPushButton(self.tr("New Library Style"))
        self._new_style_btn.setProperty("btnRole", "accent")
        self._new_style_btn.setToolTip(
            self.tr("Create a new style in the global style library")
        )
        self._new_style_btn.clicked.connect(self._new_library_style)
        self._clean_unused_btn = QPushButton(self.tr("Clean Unused Styles"))
        self._clean_unused_btn.setToolTip(
            self.tr("Delete project styles that no text block uses any more")
        )
        self._clean_unused_btn.clicked.connect(self._clean_unused_styles)
        btn_row = QWidget()
        btn_row.setObjectName("StyleMgrBtnRow")
        btn_lay = QHBoxLayout(btn_row)
        btn_lay.setContentsMargins(SPACE_1, SPACE_HALF, SPACE_1, SPACE_HALF)
        btn_lay.setSpacing(SPACE_1)
        btn_lay.addStretch(1)
        btn_lay.addWidget(self._clean_unused_btn)
        btn_lay.addWidget(self._new_style_btn)

        left_panel = QWidget()
        left_lay = QVBoxLayout(left_panel)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(SPACE_HALF)
        left_lay.addWidget(self.styleTree, 1)
        left_lay.addWidget(btn_row)

        # ── Right: StyleDetail ───────────────────────────────────
        self.detailContent = StyleDetail()
        self.detailContent.navigate_to_block.connect(self.navigate_to_block)
        self.detailContent.pages_dirtied.connect(self.pages_dirtied)
        self.detailContent.data_committed.connect(self.data_committed)
        self.detailContent.styles_changed.connect(self._on_styles_changed)

        # ── Layout ───────────────────────────────────────────────
        hlayout = QHBoxLayout(self)
        hlayout.setContentsMargins(0, 0, 0, 0)
        hlayout.setSpacing(0)
        hlayout.addWidget(left_panel)
        hlayout.addWidget(self.detailContent, 1)

        left_panel.setFixedWidth(260)

        # ── Debounced live refresh on canvas edits ───────────────
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(self._REFRESH_DEBOUNCE_MS)
        self._refresh_timer.timeout.connect(lambda: self.refresh())
        self._undo_stack = None

        # ── Empty state ──────────────────────────────────────────
        self._empty_label = QLabel(
            self.tr(
                "No text blocks in the project.\nRun detection + OCR to populate text blocks."
            )
        )
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setWordWrap(True)
        hlayout.addWidget(self._empty_label)
        self._empty_label.hide()

    # ── Public API ─────────────────────────────────────────────────

    def set_project(self, proj, scene_manager):
        """Store references for style discovery and batch application."""
        self._proj = proj
        self._scene_manager = scene_manager
        self.detailContent.set_project(proj, scene_manager)

        # Live tracking: any text-stack activity (block edits, undos) →
        # debounced re-discovery. QObject teardown disconnects automatically.
        undo_stack = getattr(
            getattr(scene_manager, "canvas", None), "text_undo_stack", None
        )
        if undo_stack is not None and undo_stack is not self._undo_stack:
            if self._undo_stack is not None:
                try:
                    self._undo_stack.indexChanged.disconnect(self._schedule_refresh)
                except TypeError:
                    pass
            self._undo_stack = undo_stack
            self._undo_stack.indexChanged.connect(self._schedule_refresh)

    def _schedule_refresh(self, *_args):
        if self.isVisible():
            self._refresh_timer.start()

    def refresh(self, proj=None, scene_manager=None):
        """Re-discover styles and repopulate the tree, keeping selection."""
        if proj is not None:
            self.set_project(proj, scene_manager)
        if self._proj is None:
            self._empty_label.show()
            self.styleTree.hide()
            self.detailContent.hide()
            return

        keep = self.styleTree.current_payload()
        tree = discover_style_tree(self._proj, self._proj.base_styles)
        self._tree = tree
        self._node_map = {node.base.identity: node for node in tree.nodes}
        self._sig_map = {e.signature: e for e in tree.ungrouped}

        if not tree.nodes and not tree.ungrouped and not gstyle_store.global_styles:
            self._empty_label.show()
            self.styleTree.hide()
            self.detailContent.hide()
            return

        self._empty_label.hide()
        self.styleTree.show()
        self.detailContent.show()
        self.styleTree.populate(tree, gstyle_store.global_styles)
        # 重选旧选中项；节点没了（如刚被删）就退回无选中态——否则右栏会一直
        # 停在被删样式的快照上，动作按钮还指向不存在的目标。
        if keep is None or not self.styleTree.select_payload(keep):
            self.detailContent.show_empty()

    def _new_library_style(self):
        """Create a fresh global library entry and open it for editing."""
        entry = gstyle_store.add_style(self.tr("New Style"), FontFormat())
        self.refresh()
        self.styleTree.select_payload({"type": "global", "name": entry.name})

    def _flush_canvas_edits(self) -> None:
        """把当前页画布上的增删/格式编辑冲进 ``proj.pages``。

        ``utils/base_styles.py::discover_style_tree`` 直读数据层，而画布上的
        删除、合并只改视觉层，要等 ``ui/scenetext_manager.py::SceneTextManager.updateTextBlkList``
        才落回 ``proj.pages``（平时只在切页保存时跑）。清理未使用样式若直接读
        上一次 discovery，刚删掉块的样式仍被算作「在用」，用户得先切一次页才
        看到效果。两道判据与 ``ui/glossary_agent_panel.py`` 的前置对齐同一套：
        撤销栈脏兜格式/文字编辑，``page_data_needs_sync`` 兜结构性增删。
        """
        scene = getattr(self, "_scene_manager", None)
        if scene is None or self._proj is None:
            return
        canvas = getattr(scene, "canvas", None)
        try:
            if canvas is not None and canvas.text_change_unsaved():
                scene.updateTextBlkList()
            elif page_data_needs_sync(
                self._proj.current_block_list(), scene.textblk_item_list
            ):
                scene.updateTextBlkList()
        except Exception as error:
            logger.error(f"Pre-clean block sync failed: {error}")

    def _clean_unused_styles(self):
        """Delete project base styles whose identity key no block hits.

        判据取 discovery 的 ``total_count == 0``（纯零引用，含只有变体、没有
        纯块的情形不可能出现——变体本来就挂在命中样式下）。只动项目大样式，
        样式库模板不参与「未使用」判定。

        重扫前先冲一次画布未回写的编辑（``_flush_canvas_edits``），否则判据看
        的是陈旧数据。
        """
        if self._proj is None or self._tree is None:
            return
        self._flush_canvas_edits()
        self.refresh()
        unused = [node.base for node in self._tree.nodes if node.total_count == 0]
        if not unused:
            QMessageBox.information(
                self,
                self.tr("Clean Unused Styles"),
                self.tr("Every project style still has blocks."),
            )
            return
        ret = QMessageBox.question(
            self,
            self.tr("Clean Unused Styles"),
            self.tr(
                "Delete {n} unused project style(s)?\n"
                "No block parameters change; the styles just leave the list."
            ).format(n=len(unused)),
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        unused_ids = {id(bs) for bs in unused}
        self._proj.base_styles = [
            bs for bs in self._proj.base_styles if id(bs) not in unused_ids
        ]
        self.data_committed.emit()
        self.refresh()
        notification.toast(
            self.tr("Removed %1 unused project style(s).").replace(
                "%1", str(len(unused))
            ),
            kind="success",
        )

    def _on_node_selected(self, payload: dict):
        if payload.get("type") == "global":
            entry = gstyle_store.find_by_name(payload["name"])
            if entry is not None:
                self.detailContent.show_library_style(entry)
        elif payload.get("type") == "base":
            node = self._node_map.get(payload["identity"])
            if node is not None:
                self.detailContent.show_base_style(node)
        elif payload.get("type") == "variant":
            node = self._node_map.get(payload["identity"])
            if node is None:
                return
            for var in node.variants:
                if var.key == payload.get("key"):
                    self.detailContent.show_variant(node, var)
                    return
        elif payload.get("type") == "sig":
            entry = self._sig_map.get(payload["signature"])
            if entry is not None:
                self.detailContent.show_entry(entry)

    def _on_styles_changed(self, reselect):
        """After an apply/promote/delete: re-discover and reselect."""
        self.refresh()
        if reselect is not None:
            self.styleTree.select_payload(reselect)
