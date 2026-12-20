"""PS-style panel rail: launcher icons docked to the format area.

A narrow (~26px) vertical strip on the left edge of the text panel's
format row (``ui/scenetext_manager.py::TextPanel``).  Launcher icons open
``ui/custom_widget/rail_dock_panel.py::RailDockPanel`` canvas panels —
hard-docked to the rail's left side (not freely draggable).  The strip
paints no background itself: it stays transparent, only the icon buttons
carry their hover/checked cues.

Row numbering, the selection accent cue and drag initiation stay inside
the row cards themselves (``ui/textedit_area.py::TransPairWidget``).
"""

from qtpy.QtCore import Qt
from qtpy.QtGui import QColor, QPainter, QPen
from qtpy.QtWidgets import QToolButton, QVBoxLayout, QWidget

from utils.design_tokens import SPACE_1, SPACE_3

# 26px icons + 1px side margins inside the tube.  Width was bumped to 30 during
# the icon enlargement; trim back to 28 so the format area to the right of the
# rail keeps its width (the fixed 360px right panel would otherwise clip it).
RAIL_WIDTH = 28


class RailLauncherButton(QToolButton):
    """Checkable rail icon button rendering a themed SVG glyph.

    ``icon_name`` is an svg filename under ``icons/`` without extension
    (see the ``rail_*`` set).  The icon is repainted per state: normal
    uses the palette text color, checked paints white on the accent
    background, disabled fades — colors applied through
    ``ui/icon_rendering.py::render_svg_pixmap``'s ``override_fill``.
    ``set_dot(True)`` shows an accent dot at the top-right corner —
    "current block has content in this panel" hint.  Checked (panel
    open) paints the accent background procedurally; hover draws a 1px
    border outline instead of a fill.

    ``rail_*`` 图标的 SVG 硬约定（2026-09-08 定稿）：24×24 Material 网格
    （``viewBox="0 0 24 24"``，坐标取整数或 .5，缩到 16–18px 仍清晰）；
    单色纯 fill——需要「线条」的形状一律用填充路径勾勒，不用渐变/多色/
    内嵌 CSS：本类状态换色走 ``override_fill``，只替换 ``fill=`` 字面量，
    stroke 不会跟着变。**不加 ``*_activate`` 变体**——窄栏选中态是 accent
    圆角底 + 白色图形，accent 色图形落在 accent 底上会消失。
    """

    ICON_SIZE = 20

    def __init__(self, icon_name: str, parent=None):
        super().__init__(parent)
        self._icon_name = icon_name
        self._dot = False
        self.setCheckable(True)
        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTipDuration(6000)

    def set_dot(self, dot: bool) -> None:
        if self._dot != dot:
            self._dot = dot
            self.update()

    def paintEvent(self, event) -> None:
        from ui.icon_rendering import render_svg_pixmap
        from ui.misc import get_theme_color, themed_icon_path

        checked = self.isChecked()
        hovered = self.isEnabled() and self.underMouse()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # 状态底色自绘：PyQt6 的 Python 子类匹配不到任何 QSS 背景规则
        # （QToolButton / RailLauncherButton 类型选择器都无效），hover /
        # checked 的状态必须在这里画；idle 态保持透明透出格式区底色。
        # 与右上角 dot 角标同源（get_theme_color，暗色主题自动适配）。
        if checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(get_theme_color(key="@accentPrimary"))
            painter.drawRoundedRect(0, 0, self.width(), self.height(), 6, 6)
        elif hovered:
            # 悬停不填充，只描 1px 边框（比底色更轻，不与激活态混淆）
            pen = QPen(get_theme_color(key="@borderColor"))
            pen.setWidthF(1.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(0, 0, self.width() - 1, self.height() - 1, 6, 6)
        color = (
            get_theme_color(key="@inverseTextColor")
            if checked
            else self.palette().text().color()
        )
        if not self.isEnabled():
            color.setAlpha(110)
        pixmap = render_svg_pixmap(
            themed_icon_path(f"{self._icon_name}.svg"),
            self.ICON_SIZE,
            self.ICON_SIZE,
            self.devicePixelRatioF(),
            override_fill=color.name(QColor.NameFormat.HexArgb)
            if color.alpha() < 255
            else color.name(),
        )
        offset = (self.width() - self.ICON_SIZE) // 2
        painter.drawPixmap(offset, offset, pixmap)
        if self._dot:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(
                get_theme_color(key="@inverseTextColor")
                if checked
                else get_theme_color()
            )
            painter.drawEllipse(self.width() - 7, 2, 5, 5)


class PanelRail(QWidget):
    """Vertical launcher icon column; hosts ``RailLauncherButton``s."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(RAIL_WIDTH)
        # 透明窄条：不画底色也不声明 WA_StyledBackground，
        # 背后格式区底色透出，图标 hover/checked 由 CSS 承担
        layout = QVBoxLayout(self)
        # 按钮 26px 在 28px 窄栏内靠 AlignHCenter 居中，横向不再额外留边
        layout.setContentsMargins(0, SPACE_1, 0, SPACE_1)
        layout.setSpacing(SPACE_1)
        layout.addStretch(1)

    def add_launcher(self, button: RailLauncherButton) -> None:
        self.layout().insertWidget(
            self.layout().count() - 1, button, 0, Qt.AlignmentFlag.AlignHCenter
        )

    def add_group_gap(self, height: int = SPACE_3) -> None:
        """在已装按钮后插入组间距——选中级（注解/着重号）与块级
        （变换/样式/历史）之间的视觉分隔。"""
        self.layout().insertSpacing(self.layout().count() - 1, height)

    def launcher_at(self, index: int) -> RailLauncherButton:
        return self.layout().itemAt(index).widget()
