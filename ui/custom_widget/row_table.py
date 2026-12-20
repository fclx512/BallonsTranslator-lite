"""RowTable — 工作台批量任务的自绘候选列表（2026-09-19，替换裸 QTableWidget）。

两种行呈现模式（由 ``RowTable(mode=...)`` 定，一个实例只用一种）：

``MODE_TABLE``
    紧凑表格：列头 + 单行文本，列对齐可比较（框扩张的新旧矩形、背景修复的
    计数）。无竖网格线、无外框，只有极淡的行分隔线；选中＝主题色淡染整行。
``MODE_CARD``
    审批卡片：一行一张圆角卡（主文 + 次行元数据 + 右侧徽章），无列头
    （误识别清理、合并相邻框这类"字段少、靠预览图判断"的任务）。

**绘制全部在 delegate 里**（数据经 ``Qt.UserRole`` 传整行 dict），QSS 只管
底色与列头（``QTableView#WorkbenchRowTable``，见 ``config/stylesheet.css``
工作台段）——逐格 QSS 边框在 Qt 里渲染不全（会画出残缺竖线），且裸
QTableWidgetItem 无法画徽章/卡片。行 dict 的字段：

- 公共：``checked``（勾选态）、``tooltip``（悬浮全文）；
- MODE_TABLE：``cells``（与列头等长的文本列表）、可选 ``rejected``
  （整行删除线 + 弱化色）；
- MODE_CARD：``primary``（主文）、``meta``（次行）、``badge``（徽章文本，
  空＝不画）、``badge_tone``（``"warning"``/``"muted"``/``"accent"``）、
  ``rejected``。

主题配色走 ``ui/misc.py::get_theme_color``（按 key 现查），缓存于 delegate、
在 ``StyleChange``（全局换肤会重发样式表）时失效——不要在 paint 里直接
``_resolve_theme``（每次 json 落盘读，滚动会卡）。

整行点击勾选是**默认关闭的可选行为**（``set_row_click_toggles_check``）：
开启后点行内任意位置都切换勾选，不必瞄准 13px 的小方框。工作台的候选列表
把勾选当「本次要操作哪些行」，与选中/点击预览是两回事，不能全局翻转——
只有 ``ui/model_files_panel.py`` 这类「勾选即唯一选择方式」的列表才开。
"""

from qtpy.QtCore import (  # noqa: E402
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from qtpy.QtGui import (  # noqa: E402
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
)
from qtpy.QtWidgets import (  # noqa: E402
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QStyle,
    QStyledItemDelegate,
    QTableView,
)

MODE_TABLE = "table"
MODE_CARD = "card"

# 勾选框（对齐 ConfigCheckBox 的 13px 视觉，delegate 里自绘——icons 里的
# 对勾 svg 是蓝色描边，放在主题色填充上会隐形，故勾选态的白勾直接画）
_CHECK_SIZE = 14
_CHECK_RADIUS = 4
# MODE_TABLE 行高 / 非拉伸列宽上限（超宽交给省略号 + tooltip）
_ROW_HEIGHT = 34
_COLUMN_WIDTH_CAP = 120
# MODE_CARD 卡片行高与圆角
_CARD_HEIGHT = 56
_CARD_RADIUS = 8


def _theme_color(key: str, alpha: int = 255) -> QColor:
    from ui.misc import get_theme_color

    return get_theme_color(key=key, alpha=alpha)


def _luma(color: QColor) -> float:
    """感知亮度（0~1，够用于挑对比色，不做精确的线性化）。"""
    return (
        0.2126 * color.redF() + 0.7152 * color.greenF() + 0.0722 * color.blueF()
    )


def _derive_small_font(base: QFont, strike: bool = False) -> QFont:
    """卡片次行/徽章的字体（比正文小半号）。"""
    font = QFont(base)
    font.setPointSizeF(max(8.0, base.pointSizeF() - 0.5))
    font.setStrikeOut(strike)
    return font


def _composite(tint: QColor, base: QColor) -> QColor:
    """半透明染底叠在底色上的实际观感色（对比度要按它算）。"""
    a = tint.alphaF()
    return QColor.fromRgbF(
        tint.redF() * a + base.redF() * (1 - a),
        tint.greenF() * a + base.greenF() * (1 - a),
        tint.blueF() * a + base.blueF() * (1 - a),
    )


class _RowModel(QAbstractTableModel):
    """行 dict 列表 + 列头；DisplayRole 只服务表格模式的文本。"""

    def __init__(self, mode, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.labels: list = []
        self.rows: list = []

    # QAbstractTableModel ────────────────────────────────────────────

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return 1 if self.mode == MODE_CARD else 1 + len(self.labels)

    def flags(self, index):
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == 0:
            base |= Qt.ItemFlag.ItemIsUserCheckable
        return base

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = self.rows[index.row()] if 0 <= index.row() < len(self.rows) else {}
        if role == Qt.ItemDataRole.UserRole:
            return row
        if role == Qt.ItemDataRole.CheckStateRole:
            if index.column() == 0:
                return (
                    Qt.CheckState.Checked
                    if row.get("checked")
                    else Qt.CheckState.Unchecked
                )
            return None
        if role == Qt.ItemDataRole.ToolTipRole:
            return row.get("tooltip") or ""
        if self.mode == MODE_TABLE and role == Qt.ItemDataRole.DisplayRole:
            cells = row.get("cells") or []
            col = index.column()
            if 1 <= col <= len(cells):
                return cells[col - 1]
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        # 勾选态只经 RowTable._set_check 写入（用户点击 / 程序设置共用），
        # 模型自身不响应 setData，避免两条写路径
        return False

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (
            orientation == Qt.Orientation.Horizontal
            and role == Qt.ItemDataRole.DisplayRole
            and 1 <= section <= len(self.labels)
        ):
            return self.labels[section - 1]
        return None


class _RowDelegate(QStyledItemDelegate):
    """全部行视觉都在这里：选中染底、行分隔线、勾选框、徽章、卡片。"""

    def __init__(self, view: "RowTable", parent=None):
        super().__init__(parent)
        self.view = view
        self._color_cache: dict = {}
        # 整行点击勾选的按下锚点（见 editorEvent）：只认「按下-抬起同一行
        # 且没拖动」的一次完整点击，避免把滚动/框选的抬手算成勾选
        self._press_row = -1
        self._press_pos = None

    def invalidate_colors(self):
        self._color_cache.clear()

    def color(self, key: str, alpha: int = 255) -> QColor:
        cache_key = (key, alpha)
        if cache_key not in self._color_cache:
            self._color_cache[cache_key] = _theme_color(key, alpha)
        return self._color_cache[cache_key]

    def selection_text(self):
        """高亮态（选中染底）上的文字颜色：``(主文色, 次要色)``。

        部分主题的 ``@dragTextColor`` 是暗色（浅色主题用它），落在深色
        染底上就看不清——按染底的实际观感（主题色半透明叠在卡片底色上）
        的明暗，在 ``@dragTextColor``／``@inverseTextColor`` 两个候选里
        挑对比更高的那个（"反色"）；次要色取主文色降不透明度。
        """
        cached = self._color_cache.get("@_selection_text")
        if cached is None:
            bg = _composite(
                self.color("@accentPrimary", 46),
                self.color("@inputBackgroundColor"),
            )
            primary = max(
                (self.color("@dragTextColor"), self.color("@inverseTextColor")),
                key=lambda c: abs(_luma(c) - _luma(bg)),
            )
            sub = QColor(primary)
            sub.setAlpha(170)
            cached = (primary, sub)
            self._color_cache["@_selection_text"] = cached
        return cached

    # 尺寸 ───────────────────────────────────────────────────────────

    def sizeHint(self, option, index):
        if self.view.mode == MODE_CARD:
            return QSize(120, 52 if self.view.compact_rows else _CARD_HEIGHT)
        width = _ROW_HEIGHT  # 首列：勾选框列
        if index.column() > 0:
            text = index.data(Qt.ItemDataRole.DisplayRole) or ""
            metrics = QFontMetrics(option.font)
            width = min(
                metrics.horizontalAdvance(text) + 16, self.view.column_width_cap()
            )
        return QSize(width, _ROW_HEIGHT)

    # 绘制 ───────────────────────────────────────────────────────────

    def paint(self, painter: QPainter, option, index):
        painter.save()
        row = index.data(Qt.ItemDataRole.UserRole) or {}
        selected = bool(option.state & QStyle.State_Selected)
        hovered = (
            not selected
            and index.row() == getattr(self.view, "_hovered_row", -1)
            and index.row() >= 0
        )
        if self.view.mode == MODE_CARD:
            # 圆角卡/徽章/勾选框是形状绘制，须开 AA；文本不受该开关影响
            painter.setRenderHint(QPainter.Antialiasing, True)
            if self.view.compact_rows:
                self._paint_compact(painter, option.rect, row, selected, hovered)
            else:
                self._paint_card(painter, option.rect, row, selected, hovered)
        else:
            self._paint_cell(painter, option, index, row, selected, hovered)
        painter.restore()

    def _paint_cell(self, painter, option, index, row, selected, hovered):
        rect = QRectF(option.rect)
        if selected:
            painter.fillRect(option.rect, self.color("@accentPrimary", 46))
        elif hovered:
            painter.fillRect(option.rect, self.color("@hoverBackgroundColor", 90))
        # 行分隔线：每个格子画自己脚下的那段，拼起来即通栏细线
        painter.setPen(QPen(self.color("@borderColor", 70), 1))
        painter.drawLine(
            int(rect.left()), int(rect.bottom()), int(rect.right()), int(rect.bottom())
        )
        if index.column() == 0:
            # 勾选框是圆角矩形 + 斜线对勾，开 AA；行分隔线与文本保持硬边
            painter.setRenderHint(QPainter.Antialiasing, True)
            self._paint_check(
                painter, self._check_rect(option.rect), bool(row.get("checked"))
            )
            painter.setRenderHint(QPainter.Antialiasing, False)
            return
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        metrics = QFontMetrics(painter.font())
        if row.get("rejected") and not selected:
            font = painter.font()
            font.setStrikeOut(True)
            painter.setFont(font)
            painter.setPen(QPen(self.color("@disabledForegroundColor")))
        else:
            if selected:
                pen_color = self.selection_text()[0]
            else:
                pen_color = self.color("@textColor")
            if row.get("rejected"):
                font = painter.font()
                font.setStrikeOut(True)
                painter.setFont(font)
            painter.setPen(QPen(pen_color))
        painter.drawText(
            rect.adjusted(4, 0, -6, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            metrics.elidedText(
                text, Qt.TextElideMode.ElideRight, max(10, int(rect.width()) - 10)
            ),
        )

    def _paint_compact(self, painter, rect, row, selected, hovered):
        if selected:
            painter.fillRect(rect, self.color("@accentPrimary20Solid"))
        elif hovered:
            painter.fillRect(rect, self.color("@hoverBackgroundColor"))
        painter.setPen(self.color("@borderColor", 90))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        self._paint_check(painter, self._check_rect(rect, inside_card=True), bool(row.get("checked")))
        font = QFont(painter.font())
        font.setPixelSize(13)
        font.setStrikeOut(bool(row.get("rejected")))
        painter.setFont(font)
        painter.setPen(self.color("@dragTextColor"))
        width = max(0, rect.width() - 46)
        badge = row.get("badge") or ""
        badge_font = QFont(font)
        badge_font.setPixelSize(12)
        badge_font.setStrikeOut(False)
        badge_width = min(int(width * .45), QFontMetrics(badge_font).horizontalAdvance(badge)) if badge else 0
        primary_width = max(0, width - badge_width - (12 if badge else 0))
        painter.drawText(QRectF(rect.left()+38, rect.top()+4, primary_width, 22),
                         Qt.AlignmentFlag.AlignVCenter, self._elided(painter, row.get("primary") or "", primary_width))
        if badge:
            painter.setFont(badge_font)
            painter.setPen(self.color("@warningColor" if row.get("badge_tone") == "warning" else "@qwidgetForegroundColor"))
            painter.drawText(QRectF(rect.right()-badge_width-8, rect.top()+4, badge_width, 22),
                             Qt.AlignmentFlag.AlignVCenter, self._elided(painter, badge, badge_width))
        font.setPixelSize(12)
        font.setStrikeOut(False)
        painter.setFont(font)
        meta = row.get("meta") or ""
        painter.setPen(self.color("@qwidgetForegroundColor", 195))
        painter.drawText(QRectF(rect.left()+38, rect.top()+28, width, 19),
                         Qt.AlignmentFlag.AlignVCenter, self._elided(painter, meta, width))

    def _paint_card(self, painter, rect, row, selected, hovered):
        card = QRectF(rect).adjusted(2, 3, -2, -3)
        path = QPainterPath()
        path.addRoundedRect(card, _CARD_RADIUS, _CARD_RADIUS)
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.color("@accentPrimary", 36))
            painter.drawPath(path)
            painter.setPen(QPen(self.color("@accentPrimary"), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            if hovered:
                painter.setBrush(self.color("@hoverBackgroundColor", 90))
            else:
                painter.setBrush(self.color("@inputBackgroundColor"))
            painter.drawPath(path)

        rejected = bool(row.get("rejected"))
        self._paint_check(
            painter,
            self._check_rect(QRect(rect.topLeft(), rect.size()), inside_card=True),
            bool(row.get("checked")),
        )
        text_left = card.left() + _CHECK_SIZE + 24
        badge = row.get("badge") or ""
        # 让位宽度按徽章实际文字算：固定值会让长徽章（英文 "Missing package"
        # 之类）压到主文上
        reserve = 12
        if badge:
            badge_width, _ = self._badge_metrics(painter.font(), badge)
            reserve = badge_width + 20
        text_right = card.right() - reserve
        primary = row.get("primary") or ""
        base_font = painter.font()  # 徽章按它派生字号（别用下面带删除线的副本）
        font = QFont(base_font)
        if rejected:
            font.setStrikeOut(True)
        painter.setFont(font)
        # 高亮态（选中）文字按染底反色挑选；hover 只是轻微提亮底色，沿用常规色。
        # 已驳回行选中时同样反色（可读性优先，驳回感由删除线传达）
        if selected:
            primary_pen = QPen(self.selection_text()[0])
        else:
            primary_pen = QPen(
                self.color("@disabledForegroundColor" if rejected else "@dragTextColor")
            )
        painter.setPen(primary_pen)
        painter.drawText(
            QRectF(text_left, card.top() + 8, text_right - text_left, 20),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._elided(painter, primary, text_right - text_left),
        )
        sub_font = _derive_small_font(font, rejected)
        painter.setFont(sub_font)
        # 次行（元数据）原用 disabled 灰，落在选中染底上几乎不可见（2026-09-19
        # 实测）：选中时改用反色挑选出的次要色，未选中维持原灰
        if selected:
            painter.setPen(QPen(self.selection_text()[1]))
        else:
            painter.setPen(QPen(self.color("@disabledForegroundColor")))
        painter.drawText(
            QRectF(text_left, card.top() + 29, text_right - text_left, 16),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._elided(painter, row.get("meta") or "", text_right - text_left),
        )
        if badge:
            self._paint_badge(
                painter, card, badge, row.get("badge_tone") or "muted", base_font
            )

    @staticmethod
    def _badge_metrics(font: QFont, text: str):
        """徽章尺寸（按 ``font`` 派生的小号字算）。

        卡片主文/meta 的右边界要先按它让位——让位与绘制必须同源度量，
        否则长徽章（英文 "Missing package" 之类）仍会压到文字上。
        """
        metrics = QFontMetrics(_derive_small_font(font))
        return metrics.horizontalAdvance(text) + 16, metrics.height() + 4

    def _paint_badge(self, painter, card: QRectF, text: str, tone: str, base_font: QFont):
        fg_key = {
            "warning": "@warningColor",
            "accent": "@accentPrimary",
        }.get(tone, "@disabledForegroundColor")
        fg = self.color(fg_key)
        bg = QColor(fg)
        bg.setAlpha(32 if tone != "muted" else 20)
        painter.setFont(_derive_small_font(base_font))
        width, height = self._badge_metrics(base_font, text)
        rect = QRectF(
            card.right() - width - 10,
            card.center().y() - height / 2,
            width,
            height,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, height / 2, height / 2)
        painter.setPen(QPen(fg))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_check(self, painter, rect: QRect, checked: bool):
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), _CHECK_RADIUS, _CHECK_RADIUS)
        if checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.color("@accentPrimary"))
            painter.drawPath(path)
            painter.setPen(QPen(self.color("@inverseTextColor"), 2))
            x, y = rect.left(), rect.top()
            s = rect.width()
            painter.drawPolyline(
                [
                    QPointF(x + s * 0.25, y + s * 0.55),
                    QPointF(x + s * 0.42, y + s * 0.72),
                    QPointF(x + s * 0.78, y + s * 0.28),
                ]
            )
        else:
            painter.setPen(QPen(self.color("@borderColor"), 1))
            painter.setBrush(self.color("@inputBackgroundColor"))
            painter.drawPath(path)

    def _check_rect(self, cell_rect: QRect, inside_card: bool = False) -> QRect:
        size = _CHECK_SIZE
        if inside_card:
            return QRect(
                cell_rect.left() + 12, cell_rect.center().y() - size // 2, size, size
            )
        return QRect(
            cell_rect.left() + (cell_rect.width() - size) // 2,
            cell_rect.top() + (cell_rect.height() - size) // 2,
            size,
            size,
        )

    @staticmethod
    def _elided(painter: QPainter, text: str, width: float) -> str:
        metrics = QFontMetrics(painter.font())
        return metrics.elidedText(
            text, Qt.TextElideMode.ElideRight, max(10, int(width))
        )

    # 用户点击 → 切换（编辑事件不走 paint，须在此命中判定） ──────────────

    def editorEvent(self, event, model, option, index):
        if index.column() != 0:
            return super().editorEvent(event, model, option, index)
        etype = event.type()
        pos = (
            event.position().toPoint() if hasattr(event, "position") else event.pos()
        )
        if etype == QEvent.Type.MouseButtonPress:
            # 只记锚点，不消费：按下仍要走 view 的选中处理（返回 True 会吞掉）
            self._press_row = index.row()
            self._press_pos = pos
        elif etype == QEvent.Type.MouseButtonRelease:
            hit_check = self._check_rect(
                option.rect, inside_card=self.view.mode == MODE_CARD
            ).contains(pos)
            # 勾选框命中与整行命中互斥（if/elif 效果）：同一次抬手只切换一次
            if hit_check or (
                self.view.row_click_toggles_check()
                and self._is_plain_click(index.row(), pos)
            ):
                self._press_row = -1
                self._press_pos = None
                self.view._user_toggled(index.row())
                return True
            self._press_row = -1
            self._press_pos = None
        return super().editorEvent(event, model, option, index)

    def _is_plain_click(self, row: int, pos) -> bool:
        """整行勾选的防误触判据：按下与抬起在同一行、且位移未达拖动阈值。

        拖动（滚动条拖拽、框选、拖到别行）的抬手 Qt 本就不会再送
        editorEvent（view 进了拖拽状态），这里的锚点判定是第二道保险，
        也让「同一次点击只切换一次」有明确依据。
        """
        if self._press_row != row or self._press_pos is None:
            return False
        delta = pos - self._press_pos
        return (
            abs(delta.x()) <= QApplication.startDragDistance()
            and abs(delta.y()) <= QApplication.startDragDistance()
        )


class RowTable(QTableView):
    """自绘行列表（见模块 docstring；调用面见 ``set_rows`` 等方法）。"""

    checkToggled = Signal(int, bool)  # 用户切了勾选框 (行, 新状态)
    rowSelected = Signal(int)  # 选中行变化（-1 = 无）
    cellClicked = Signal(int, int)  # 点击某行（已选中行也会发；列号=视觉列）
    cellDoubleClicked = Signal(int, int)

    def __init__(self, mode=MODE_TABLE, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.compact_rows = False
        self.setObjectName("WorkbenchRowTable")
        self._stretch_column = -1
        self._column_cap = _COLUMN_WIDTH_CAP
        self._hovered_row = -1  # 悬停高亮（delegate 读，见 _paint_card/_paint_cell）
        # 整行点击勾选：默认关闭（工作台的候选列表靠点行预览、勾选另有语义）
        self._row_click_toggles_check = False

        self._model = _RowModel(mode, self)
        self.setModel(self._model)
        self._delegate = _RowDelegate(self, self)
        self.setItemDelegate(self._delegate)

        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setShowGrid(False)
        self.setWordWrap(False)
        # 悬停行高亮要收 mouse move（默认只在按压时才有 move 事件）
        self.setMouseTracking(True)

        header = self.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        header.setHighlightSections(False)
        header.setVisible(mode == MODE_TABLE)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(0, _ROW_HEIGHT)

        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(
            _CARD_HEIGHT if mode == MODE_CARD else _ROW_HEIGHT
        )

        # 卡片模式没有表头，`set_header_labels` 不会被调用——不在这里先套一次
        # 列宽规则，那一列会停在默认宽度，卡片被压成窄条（2026-09-20 实测）
        self._apply_header_layout()

        self.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self.clicked.connect(self._on_clicked)
        self.doubleClicked.connect(self._on_double_clicked)

    # ── 对外 API ─────────────────────────────────────────────────────

    def set_compact_rows(self, enabled: bool):
        """工作台两行紧凑列表；不改变点击预览与勾选的独立语义。"""
        self.compact_rows = enabled
        self.verticalHeader().setDefaultSectionSize(
            52 if enabled and self.mode == MODE_CARD else
            (_CARD_HEIGHT if self.mode == MODE_CARD else _ROW_HEIGHT)
        )
        self.viewport().update()

    def set_header_labels(self, labels) -> None:
        """表格模式列头（不含勾选列）。"""
        self._model.labels = list(labels)
        self._apply_header_layout()
        count = self._model.columnCount()
        if count > 1:
            self._model.headerDataChanged.emit(
                Qt.Orientation.Horizontal, 1, count - 1
            )

    def set_stretch_column(self, column: int) -> None:
        """拉伸列号（含勾选列的表格列号；<0 ＝最后一列）。"""
        self._stretch_column = column
        self._apply_header_layout()

    def set_row_click_toggles_check(self, enabled: bool) -> None:
        """整行点击即切换勾选（默认关闭）。

        只给「勾选就是唯一选择方式」的列表开（``ui/model_files_panel.py``）：
        那类列表点行没有别的含义，13px 的勾选框太难点。工作台的候选列表
        不能开——它用点行预览、复选框批处理，整行翻转会混淆两种语义。
        仍然只经 ``_user_toggled`` 这一条写路径，且照旧只认一次完整点击
        （按下-抬起同行、位移未达拖动阈值），不会与勾选框命中重复触发。
        """
        self._row_click_toggles_check = bool(enabled)

    def row_click_toggles_check(self) -> bool:
        return self._row_click_toggles_check

    def set_rows(self, rows) -> None:
        """整表替换行（dict 形状见模块 docstring）。"""
        self._model.beginResetModel()
        self._model.rows = list(rows)
        self._model.endResetModel()
        self.clearSelection()

    def set_checked(self, row: int, checked: bool) -> None:
        """程序设置勾选（不发 ``checkToggled``）。"""
        self._set_check(row, checked)

    def update_row(self, row: int, fields: dict) -> None:
        """就地合并某行的字段并重绘该行（不重置模型）。

        高频刷新（下载进度）用 ``set_rows`` 会 ``beginResetModel``：选中被清、
        滚动位置跳回顶部、每帧重建整表。字段合并没有这些副作用。
        """
        if not (0 <= row < len(self._model.rows)):
            return
        self._model.rows[row].update(fields)
        first = self._model.index(row, 0)
        last = self._model.index(row, max(0, self._model.columnCount() - 1))
        self._model.dataChanged.emit(first, last)

    def current_row(self) -> int:
        index = self.currentIndex()
        return index.row() if index.isValid() else -1

    def setCurrentCell(self, row: int, column: int):
        """兼容 QTableWidget 调用点（``BatchTaskView`` 的既有用户）。

        列号超出本控件的列数（如旧调用点按多列表格传列 1，而本表已是
        卡片模式单列）时夹回有效范围，保证选中确实发生。
        """
        if 0 <= row < len(self._model.rows):
            count = self._model.columnCount()
            index = self._model.index(row, max(0, min(column, count - 1)))
            self.setCurrentIndex(index)
            self.selectionModel().select(
                index,
                self.selectionModel().SelectionFlag.ClearAndSelect
                | self.selectionModel().SelectionFlag.Rows,
            )

    def column_width_cap(self) -> int:
        return self._column_cap

    # ── 内部 ─────────────────────────────────────────────────────────

    def _set_check(self, row: int, checked: bool) -> None:
        if 0 <= row < len(self._model.rows):
            self._model.rows[row]["checked"] = bool(checked)
            index = self._model.index(row, 0)
            self._model.dataChanged.emit(index, index)

    def _user_toggled(self, row: int) -> None:
        if 0 <= row < len(self._model.rows):
            state = not bool(self._model.rows[row].get("checked"))
            self._set_check(row, state)
            self.checkToggled.emit(row, state)

    def _apply_header_layout(self):
        if self.mode == MODE_CARD:
            header = self.horizontalHeader()
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            return
        header = self.horizontalHeader()
        count = self._model.columnCount()
        stretch = self._stretch_column
        if stretch < 0 or stretch >= count:
            stretch = count - 1
        for col in range(count):
            if col == 0:
                header.setSectionResizeMode(
                    col, QHeaderView.ResizeMode.Fixed
                )
            elif col == stretch:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(
                    col, QHeaderView.ResizeMode.Interactive
                )
        header.resizeSection(0, _ROW_HEIGHT)

    def _on_selection_changed(self, *_):
        self.rowSelected.emit(self.current_row())

    def mouseMoveEvent(self, event):
        self._update_hover(event.position().toPoint())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hovered_row != -1:
            self._hovered_row = -1
            self.viewport().update()
        super().leaveEvent(event)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        # 滚动后光标下的行变了但 move 事件不会来，跟着重算一次悬停行
        if self.viewport().underMouse():
            self._update_hover(self.viewport().mapFromGlobal(QCursor.pos()))

    def _update_hover(self, pos):
        index = self.indexAt(pos)
        row = index.row() if index.isValid() else -1
        if row != self._hovered_row:
            self._hovered_row = row
            # 行少、重绘便宜：整视口重绘比算新旧行区域并集更省心
            self.viewport().update()

    def _on_clicked(self, index: QModelIndex):
        if index.isValid():
            self.cellClicked.emit(index.row(), index.column())

    def _on_double_clicked(self, index: QModelIndex):
        if index.isValid():
            self.cellDoubleClicked.emit(index.row(), index.column())

    def changeEvent(self, event):
        # 全局换肤会重发样式表 → StyleChange：delegate 配色缓存失效
        if event.type() == QEvent.Type.StyleChange:
            self._delegate.invalidate_colors()
        super().changeEvent(event)
