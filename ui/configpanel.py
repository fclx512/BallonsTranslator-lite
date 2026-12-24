import html
import os
import os.path as osp
import sys
from functools import partial
from typing import Dict, List, Union

from qtpy.QtCore import (
    QBuffer,
    QCoreApplication,
    QEasingCurve,
    QElapsedTimer,
    QEvent,
    QIODevice,
    QPoint,
    QProcess,
    Qt,
    QTime,
    QTimer,
    Signal,
)
from qtpy.QtGui import (
    QFocusEvent,
    QFont,
    QGuiApplication,
    QImageReader,
    QIntValidator,
    QKeySequence,
    QMovie,
    QPainter,
    QPen,
    QShortcut,
    QValidator,
)
from qtpy.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from modules import GET_VALID_TEXTDETECTORS
from ui.misc import get_theme_color, parse_stylesheet
from utils.config import export_config, import_config, pcfg
from utils.design_tokens import (
    CONFIG_LABEL_WIDTH,
    SPACE_1,
    SPACE_2,
    SPACE_3,
    SPACE_4,
)
from utils.message import create_error_dialog, create_info_dialog
from utils.shared import (
    CONFIG_COMBOBOX_LONG,
    CONFIG_COMBOBOX_MIDEAN,
    CONFIG_COMBOBOX_SHORT,
    CONFIG_FONTSIZE_CONTENT,
    CONFIGBLOCK_CONTENT_MARGINS,
    GROUPBOX_CONTENT_MARGINS,
    NAVLIST_WIDTH,
    PROGRAM_PATH,
)
from utils.shortcut_conflicts import find_conflict_keys
from utils.version import APP_VERSION

from .custom_widget import (
    ConfigCheckBox,
    ConfigComboBox,
    ConfigLineEdit,
    ConfigScrollBar,
    NoArrowsDoubleSpinBox,
    NoArrowsSpinBox,
    PanelGroupBox,
    Widget,
)
from .custom_widget.view_panel import add_section_card
from .module_parse_widgets import (
    InpaintConfigPanel,
    OCRConfigPanel,
    TextDetectConfigPanel,
    TranslatorConfigPanel,
)


class CustomIntValidator(QIntValidator):
    def __init__(self, bottom: int, top: int, ndigits: int = None, parent=None):
        super().__init__(bottom=bottom, top=top, parent=parent)
        self.ndigits = ndigits

    def validate(self, s: str, pos: int) -> object:
        if not s.isnumeric():
            if s != "":
                return (QValidator.State.Invalid, s, pos)
            else:
                return (QValidator.State.Intermediate, s, pos)

        s_ori = s
        d = int(s)
        s = str(d)
        if len(s) != len(s_ori):
            pos -= len(s_ori) - len(s)
        if len(s) > self.ndigits:
            ndel = len(s) - self.ndigits
            s = s[ndel:]
            pos -= ndel
        else:
            if d > self.top():
                if s[-1] == "0":
                    d = self.top()
                else:
                    d = d % self.top()
            d = max(d, self.bottom())
            s = str(d)
        return (QValidator.State.Acceptable, s, pos)


class PercentageLineEdit(ConfigLineEdit):
    finish_edited = Signal(str)

    def __init__(self, default_value: str = "100", parent=None) -> None:
        super().__init__(default_value, parent=parent)
        validator = CustomIntValidator(0, 100, 3)
        self.setValidator(validator)
        self.textEdited.connect(self.on_text_edited)
        self._edited = False

    def on_text_edited(self):
        self._edited = True

    def focusOutEvent(self, e: QFocusEvent) -> None:
        if self._edited:
            text = self.text()
            if not text.isnumeric():
                text = "100"
                self.setText(text)
            self.finish_edited.emit(text)

        return super().focusOutEvent(e)


class ConfigTextLabel(QLabel):
    def __init__(
        self, text: str, fontsize: int, font_weight: int = None, *args, **kwargs
    ) -> None:
        super().__init__(*args, **kwargs)
        self.setText(text)
        font = self.font()
        if font_weight is not None:
            font.setWeight(font_weight)
        font.setPointSizeF(fontsize)
        self.setFont(font)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.setOpenExternalLinks(True)

    def setActiveBackground(self):
        from ui.misc import get_theme_color

        c = get_theme_color()
        self.setStyleSheet(
            f"background-color: rgba({c.red()}, {c.green()}, {c.blue()}, 51);"
        )


def _make_note_btn(note_text: str, anim_key: str = None) -> QPushButton:
    """Build a themed ``?`` button that pops up ``note_text`` on click.

    ``anim_key`` names a demo animation under ``config/help_anims/`` (see
    ``scripts/gen_help_anim.py``); it plays above the note text. The path is
    resolved at click time (``_help_anim_path`` prefers the local override
    folder), so popups opened after a regeneration pick up the new files
    without rebuilding this panel. The note text is captured in the click
    closure so the popup never loses it (the old per-instance
    ``_note_text`` attribute was clobbered by ConfigSubBlock.__init__ when
    a subclass passed ``name=None``).
    """
    btn = QPushButton("?")
    btn.setObjectName("ConfigNoteBtn")
    btn.setFixedSize(20, 20)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)

    def _show_note_popup(checked: bool = False):
        anim_path = _help_anim_path(anim_key) if anim_key else None
        popup = ConfigNotePopup(btn, note_text, anim_path)
        popup.show()
        btn._note_popup = popup  # keep alive: popup has no parent

    btn.clicked.connect(_show_note_popup)
    return btn


class ConfigFlatContainer(QWidget):
    """只做排版分组、**不画底色**的容器（QSS: ConfigFlatContainer）。

    设置页里唯一该画底色的是卡片（``PanelGroupBox``）：卡片描边画在卡片自己的
    矩形上，而子控件是后画的、且不随父级圆角裁剪，所以任何不透明的中间容器都会
    把描边和圆角整段吃掉；卡片之间也会被同色填充连成一片，看不出分界。

    裸 ``QWidget`` 会落回全局 ``QWidget { background-color }`` 规则（值通常是
    ``@widgetBackgroundColor``，与卡片同色，默认主题里看不出来、换主题就露馅）。
    本类覆盖该规则为透明，构造函数也用不到 ``Widget`` 的 ``WA_StyledBackground``。
    """


class ConfigSubBlock(ConfigFlatContainer):
    def __init__(
        self,
        widget: Union[QWidget, QLayout] = None,
        name: str = None,
        description: str = None,
        note: str = None,
        anim: str = None,
        vertical_layout=True,
        insert_stretch: bool = False,
        content_margins=(24, 6, 24, 6),
    ) -> None:
        super().__init__()
        if vertical_layout:
            layout = QVBoxLayout(self)
        else:
            layout = QHBoxLayout(self)
        self.name = name
        if name is not None and note is not None:
            # Name row: label + ? button
            name_row = ConfigFlatContainer()
            name_row_layout = QHBoxLayout(name_row)
            name_row_layout.setContentsMargins(0, 0, 0, 0)
            name_row_layout.setSpacing(4)
            textlabel = ConfigTextLabel(
                name, CONFIG_FONTSIZE_CONTENT, QFont.Weight.Normal
            )
            self.name_label = textlabel
            name_row_layout.addWidget(textlabel)
            self._note_btn = _make_note_btn(note, anim)
            name_row_layout.addWidget(self._note_btn)
            name_row_layout.addStretch()
            layout.addWidget(name_row)
        elif name is not None:
            textlabel = ConfigTextLabel(
                name, CONFIG_FONTSIZE_CONTENT, QFont.Weight.Normal
            )
            self.name_label = textlabel
            layout.addWidget(textlabel)
        if description is not None:
            layout.addWidget(ConfigTextLabel(description, CONFIG_FONTSIZE_CONTENT - 2))
        if insert_stretch:
            layout.insertStretch(-1)
        if widget is not None:
            if isinstance(widget, QWidget):
                layout.addWidget(widget)
            else:
                layout.addLayout(widget)
        self.widget = widget
        self.setContentsMargins(*content_margins)

    # ── Disabled-state auto-styling ────────────────────────────────
    _disabled_color = None  # class-level cache

    def changeEvent(self, e: QEvent):
        # name_label only exists for instances built with a name; guard with
        # getattr so name-less sublocks (e.g. module pages) don't crash on
        # enabled-state changes.
        if (
            e.type() == QEvent.Type.EnabledChange
            and getattr(self, "name_label", None) is not None
        ):
            if self.isEnabled():
                self.name_label.setStyleSheet("")
            else:
                if type(self)._disabled_color is None:
                    from ui.misc import _resolve_theme
                    theme = _resolve_theme("")
                    type(self)._disabled_color = theme.get(
                        "@disabledForegroundColor", "#5d6170"
                    )
                self.name_label.setStyleSheet(
                    f"color: {type(self)._disabled_color};"
                )
        super().changeEvent(e)


class ConfigFormRow(ConfigSubBlock):
    """Compact label-control row for settings forms.

    Left side: a fixed-width, right-aligned label (with optional ? note button).
    Right side: the actual control widget.
    Use this to align controls vertically in a two-column layout.
    """

    def __init__(
        self,
        label: str,
        widget: Union[QWidget, QLayout],
        note: str = None,
        anim: str = None,
        label_width: int = CONFIG_LABEL_WIDTH,
        parent: QWidget = None,
    ) -> None:
        row_widget = ConfigFlatContainer(parent)
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(SPACE_3)
        row_layout.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )

        self.name_label = QLabel(label)
        self.name_label.setFixedWidth(label_width)
        self.name_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        row_layout.addWidget(self.name_label)

        if isinstance(widget, QWidget):
            row_layout.addWidget(widget)
        else:
            row_layout.addLayout(widget)

        if note is not None:
            self._note_btn = _make_note_btn(note, anim)
            row_layout.addWidget(self._note_btn)
        else:
            self._note_btn = None

        row_layout.addStretch()

        # content_margins tuned for dense form pages
        super().__init__(
            row_widget,
            name=None,
            vertical_layout=False,
            content_margins=(SPACE_4, SPACE_1, SPACE_4, SPACE_1),
        )
        self.layout().setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )


def _section_body(root_layout, title: str) -> QVBoxLayout:
    """Open a new section card inside ``root_layout``; return its rows' layout.

    Every row added after the call lands inside the card, and the *next*
    section is opened from the page's own layout again::

        page_root = page_layout                  # the page's own layout
        page_layout = _section_body(page_root, self.tr(...))
        page_layout.addWidget(row)               # → inside that section's card
        page_layout = _section_body(page_root, self.tr(...))

    The card is a ``PanelGroupBox`` with the ``compact`` title — the same box
    the Shortcuts page uses, and the same one the pipeline tabs build with
    ``ui/custom_widget/view_panel.py::add_section_card`` (pipeline panel code
    cannot import from here: this module imports it).
    """
    return add_section_card(root_layout, title).contentLayout()


def _scroll_interval() -> int:
    """Determine timer interval (ms) based on animation_fps or display refresh."""
    fps = pcfg.animation_fps
    if fps > 0:
        return int(round(1000.0 / fps))
    try:
        app = QGuiApplication.instance()
        if app is None:
            return 8
        screens = app.screens()
        if not screens:
            return 8
        hz = screens[0].refreshRate()
        if hz <= 0:
            return 8
        interval = int(round(1000.0 / (hz + 10)))
        return max(4, min(interval, 16))
    except Exception:
        return 8


HELP_ANIM_DIR = osp.join(PROGRAM_PATH, "config", "help_anims")
# 本机覆盖层：按钮重生成的产物落这里（.gitignore），展示优先于仓库默认
HELP_ANIM_LOCAL_DIR = osp.join(PROGRAM_PATH, "config", "help_anims_local")

# 备注演示动画的显示口径：产物为 1x 逻辑像素（scripts/gen_help_anim.py，
# 460×262），播放严格 1 图像像素 = 1 设备像素——每帧 pixmap 标真实屏幕
# DPR、label 逻辑尺寸 = 物理尺寸 / DPR，任何缩放比的屏幕都不插值。


def _help_anim_path(anim_key: str) -> str:
    """备注演示动画的落盘路径：本机覆盖层（``HELP_ANIM_LOCAL_DIR``）优先，
    回落仓库默认（``HELP_ANIM_DIR``）。覆盖层是点击时才查的，按钮重生成
    之后新开的弹层立即换新动画。"""
    local = osp.join(HELP_ANIM_LOCAL_DIR, f"{anim_key}.webp")
    if osp.exists(local):
        return local
    return osp.join(HELP_ANIM_DIR, f"{anim_key}.webp")


def _get_help_anim_scene_count() -> int:
    """动态获取演示动画场景数量（消除硬编码「7」）。

    延迟导入避免循环依赖；失败回退到 7（兜底，理论上不会触发）。
    """
    try:
        import os.path as osp
        import sys
        script_dir = osp.join(PROGRAM_PATH, "scripts")
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        from gen_help_anim import get_scene_count
        return get_scene_count()
    except Exception:
        return 7  # 回退默认值


class ConfigNotePopup(QFrame):
    """Floating popup for ConfigSubBlock notes. Anchors to a ? button and
    auto-closes on focus loss via Qt.Popup flag. An optional demo animation
    (``anim_path``) plays above the text; the loop file itself carries the
    repeat count (generated with ``loop=0`` = infinite).

    The stylesheet is set on the popup itself: this is a parentless top-level
    window, so the MainWindow-level ``setStyleSheet`` never reaches it.
    弹层自己的底色不走 QSS——原生透明窗口（WA_TranslucentBackground）上
    QSS 底在真机合成路径下不画（除子控件外全透明，实测），改由
    ``paintEvent`` 自绘圆角矩形 + 描边；QSS 仍负责子控件的前景色。
    淡入用原生 ``setWindowOpacity``（窗口级不透明度，Windows 分层窗口原生
    支持），**不用** QGraphicsOpacityEffect——图形效果接管重绘后透明窗口
    的 QSS 底会丢，且本仓库有 QGraphicsEffect alpha 淡入 qFatal 的前科。
    """

    _DURATION = 200

    def __init__(self, anchor: QWidget, text: str, anim_path: str = None):
        super().__init__(
            None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        # 自持样式表：弹层是顶层 Popup，不是主窗口后代，收不到挂在 MainWindow
        # 上的 QSS（结果会落到 Qt 默认调色板 = 白底直角框）。build 有缓存、
        # 弹层又是点击才创建，解析开销可忽略；每次创建即取当前主题。
        # 只管子控件（QLabel 前景色等）；弹层底色在 paintEvent 里自绘。
        self.setStyleSheet(parse_stylesheet())
        # 真圆角需要：露出 paintEvent 圆角矩形之外的四个角
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setObjectName("ConfigNotePopup")
        self._anchor = anchor
        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim_timer.timeout.connect(self._tick)
        self._elapsed = QElapsedTimer()
        self._movie = None
        self._frame_size = None   # (w, h) 图像像素；show 时按屏幕 DPR 换算
        self._dpr = 1.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        self._movie_label = None
        if anim_path and osp.exists(anim_path):
            # QMovie 从内存缓冲播放：文件字节读进 QBuffer、QMovie.setDevice，
            # 全程不持文件句柄。此前 QMovie(路径) 只要弹层开着就一直握着
            # webp 的文件句柄，重生成脚本 os.replace 的目标被占即
            # WinError 5（拒绝访问）——这里是弹层文件锁的根修。
            with open(anim_path, "rb") as fh:
                raw = fh.read()
            probe = QBuffer()
            probe.setData(raw)
            probe.open(QIODevice.OpenModeFlag.ReadOnly)
            reader = QImageReader(probe)
            reader.setFormat(b"webp")
            frame_size = reader.size()
            movie_label = QLabel()
            self._movie = QMovie(self)
            buffer = QBuffer(self._movie)  # parent 给 movie，同生命周期保活
            buffer.setData(raw)
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            self._movie.setDevice(buffer)
            self._movie.setFormat(b"webp")
            self._movie.setCacheMode(QMovie.CacheMode.CacheAll)
            if frame_size.isValid():
                # 产物 1x 逻辑像素（如 460×262）；显示严格 1 图像像素 =
                # 1 设备像素：label 逻辑尺寸 = 物理/DPR、每帧 pixmap 标屏幕
                # DPR（show 时定，见 _apply_frame）。DPR 在 show 前拿不到
                # 屏幕真值，这里先不钉尺寸。
                self._frame_size = (frame_size.width(), frame_size.height())
                self._movie_label = movie_label
                self._movie.frameChanged.connect(self._apply_frame)
            else:
                movie_label.setMovie(self._movie)
            layout.addWidget(movie_label)
            layout.addSpacing(6)
        label = QLabel(text)
        label.setWordWrap(True)
        label.setMaximumWidth(320)
        label.setTextFormat(Qt.TextFormat.RichText)
        font = label.font()
        font.setPointSize(max(font.pointSize() - 2, 1))
        label.setFont(font)
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction
        )
        layout.addWidget(label)

    def paintEvent(self, event):
        """弹层底色自绘：原生透明窗口上 QSS 底不可靠（真机实测除子控件外
        全透明），QPainter 画圆角矩形照原 QSS 规则的视觉。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(get_theme_color(key="@borderColor"), 1))
        p.setBrush(get_theme_color(key="@widgetBackgroundColor"))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 8, 8)

    def _apply_frame(self, _index: int = 0):
        """把当前帧按设备像素 1:1 贴到 label 上（每帧 pixmap 标屏幕 DPR）。"""
        if self._movie is None or self._movie_label is None:
            return
        pixmap = self._movie.currentPixmap()
        if pixmap.isNull():
            return
        pixmap.setDevicePixelRatio(self._dpr)
        self._movie_label.setPixmap(pixmap)

    def _pin_movie_label(self):
        """按真实屏幕 DPR 把动画 label 钉成 物理/DPR 的逻辑尺寸。"""
        if self._frame_size is None:
            return
        w, h = self._frame_size
        self._movie_label.setFixedSize(
            round(w / self._dpr), round(h / self._dpr)
        )

    def show(self):
        # 真实屏幕缩放比：show 前弹层还没落到屏幕上，先按锚点所在屏取
        # （弹层贴着锚点弹），show 后再校正一次并重贴首帧
        screen = self._anchor.screen()
        self._dpr = (
            screen.devicePixelRatio() if screen is not None
            else self.devicePixelRatioF()
        ) or 1.0
        self._pin_movie_label()
        # Position: to the left of anchor, vertically centered
        btn_global = self._anchor.mapToGlobal(QPoint(0, 0))
        btn_h = self._anchor.height()
        self.adjustSize()
        pw = self.sizeHint().width()
        ph = self.sizeHint().height()
        x = btn_global.x() - pw - 12
        y = btn_global.y() + (btn_h - ph) // 2
        screen_rect = QGuiApplication.primaryScreen().availableGeometry()
        if x < screen_rect.left():
            x = btn_global.x() + self._anchor.width() + 12
        y = max(screen_rect.top(), min(y, screen_rect.bottom() - ph))
        self.move(x, y)

        super().show()
        # show 落屏后 DPR 才是弹层自己的真值；换了屏/混合 DPI 时重钉尺寸
        real_dpr = self.devicePixelRatioF() or 1.0
        if abs(real_dpr - self._dpr) > 0.01:
            self._dpr = real_dpr
            self._pin_movie_label()
            self.adjustSize()
        if self._movie is not None:
            # 先贴首帧再起播：frameChanged 首触发前 label 不能空着
            self._movie.jumpToFrame(0)
            self._apply_frame()
            if pcfg.animation_fps >= 0:
                self._movie.start()
        if pcfg.animation_fps < 0:
            self.setWindowOpacity(1.0)
            return
        self.setWindowOpacity(0.0)
        self._elapsed.start()
        self._anim_timer.start(_scroll_interval())

    def _tick(self):
        elapsed = self._elapsed.elapsed()
        progress = min(elapsed / self._DURATION, 1.0)
        eased = QEasingCurve(QEasingCurve.Type.OutCubic).valueForProgress(progress)
        self.setWindowOpacity(eased)
        if progress >= 1.0:
            self._anim_timer.stop()
            self.setWindowOpacity(1.0)

    def hideEvent(self, event):
        if (
            self._movie is not None
            and self._movie.state() == QMovie.MovieState.Running
        ):
            self._movie.stop()
        super().hideEvent(event)


class ConfigNavItem(QPushButton):
    """One navigable settings page: a checkable chip on a group card.

    Was a ``QTreeView`` row before 2026-09-20 — the tree's list styling read
    as "a bigger row" rather than a group heading, and the only selected-state
    cue was bold text.  A checkable button gives hover/pressed/checked states
    the stylesheet can express (``QPushButton#ConfigNavItem``), so "where am
    I" no longer depends on guessing the font weight.
    """

    def __init__(self, text: str, section_key: str, parent=None):
        super().__init__(text, parent)
        self.section_key = section_key
        self.setObjectName("ConfigNavItem")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(text)  # 窄栏下长标签可能被裁，tooltip 兜底


class ConfigNavGroup(QFrame):
    """A card holding one group's items, title centred on top."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("ConfigNavGroup")
        self.setFrameShape(QFrame.Shape.NoFrame)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_2, 0, SPACE_2, SPACE_2)
        layout.setSpacing(SPACE_1)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("ConfigNavGroupTitle")
        self.title_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        layout.addWidget(self.title_label)
        self.items_layout = layout

    def add_item(self, item: ConfigNavItem):
        self.items_layout.addWidget(item)


class ConfigNavRail(QScrollArea):
    """Card-based settings navigation (replaces the old nav tree).

    Keeps the API the panel already wires against — ``section_pressed``,
    ``addHeader`` / ``addSection`` / ``section_items`` / ``setCurrentSection``
    — so page switching, ``_nav_select`` and the ``focusOn*`` entries are
    unchanged.  One ``QButtonGroup`` spans every group, so exactly one chip is
    checked at a time.
    """

    section_pressed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ConfigNavScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBar(ConfigScrollBar(self))
        self.setMinimumWidth(NAVLIST_WIDTH)
        self.setMaximumWidth(NAVLIST_WIDTH)

        body = QWidget()
        body.setObjectName("ConfigNavBody")
        self._body_layout = QVBoxLayout(body)
        self._body_layout.setContentsMargins(SPACE_2, SPACE_2, SPACE_2, SPACE_2)
        self._body_layout.setSpacing(SPACE_4)
        self._body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.setWidget(body)

        self.section_items: Dict[str, ConfigNavItem] = {}
        self._button_group = QButtonGroup(self)
        self._button_group.setExclusive(True)
        self._current_key = None

    def addHeader(self, header: str) -> ConfigNavGroup:
        group = ConfigNavGroup(header)
        self._body_layout.addWidget(group)
        return group

    def addSection(
        self, parent: ConfigNavGroup, text: str, section_key: str, target_widget=None
    ) -> ConfigNavItem:
        item = ConfigNavItem(text, section_key)
        item.clicked.connect(lambda _=False, key=section_key: self._on_item_clicked(key))
        parent.add_item(item)
        self._button_group.addButton(item)
        self.section_items[section_key] = item
        return item

    def _on_item_clicked(self, section_key: str):
        # Clicking the checked chip again re-emits — same behaviour the tree
        # had via its mousePressEvent, and what the bottom-bar gears rely on
        # when the panel is already showing the requested page.
        self._current_key = section_key
        self.section_pressed.emit(section_key)

    def setCurrentSection(self, section_key: str):
        item = self.section_items.get(section_key)
        if item is None or self._current_key == section_key:
            return
        self._current_key = section_key
        item.setChecked(True)


DEFAULT_SHORTCUTS = {
    "prev_page": ["A"],
    "next_page": ["D"],
    "prev_page_alt": ["PgUp"],
    "next_page_alt": ["PgDown"],
    "textedit_mode": ["T"],
    "textblock_mode": ["W"],
    "drawboard_mode": ["P"],
    "zoom_in": ["Ctrl++"],
    "zoom_out": ["Ctrl+-"],
    "delete_blks": ["Del"],
    "delete_blks_alt": ["Ctrl+D"],
    "select_all": ["Ctrl+A"],
    "strike": [],
    "italic": ["Ctrl+I"],
    "underline": ["Ctrl+U"],
    "undo": ["Ctrl+Z"],
    "redo": ["Ctrl+Y"],
    "page_search": ["Ctrl+F"],
    "global_search": ["Ctrl+G"],
    "escape": ["Escape"],
    "space_inpaint": ["Space"],
    "hand_tool": ["H"],
    "rect_tool": ["R"],
    "inpaint_tool": ["J"],
    # Temporarily unbound — the previous "A" collided with prev_page (also "A").
    "ai_tool": [],
    "quick_symbol": [],
    "advanced_align": [],
    "merge_blks": [],
    "toggle_original_opacity": [],
    "path_reorder": [],
    "move_up": [],
    "move_down": [],
    "move_top": [],
    "move_bottom": [],
}

# Display names are translated at table definition (QCoreApplication.translate
# with an explicit context) so the strings are plain literals — i18n_check can
# extract them without the orphan whitelist.  Context names match the existing
# zh_CN.ts contexts; launch.py installs the translator before this module is
# imported.
_ACTION_NAMES = {
    "prev_page": QCoreApplication.translate("_ShortcutRow", "Page Up"),
    "next_page": QCoreApplication.translate("_ShortcutRow", "Page Down"),
    "prev_page_alt": QCoreApplication.translate("_ShortcutRow", "Page Up (alt)"),
    "next_page_alt": QCoreApplication.translate("_ShortcutRow", "Page Down (alt)"),
    "textedit_mode": QCoreApplication.translate("_ShortcutRow", "Text Editor"),
    "textblock_mode": QCoreApplication.translate("_ShortcutRow", "Text Block"),
    "drawboard_mode": QCoreApplication.translate("_ShortcutRow", "Draw Board"),
    "zoom_in": QCoreApplication.translate("_ShortcutRow", "Zoom In"),
    "zoom_out": QCoreApplication.translate("_ShortcutRow", "Zoom Out"),
    "delete_blks": QCoreApplication.translate("_ShortcutRow", "Delete"),
    "delete_blks_alt": QCoreApplication.translate("_ShortcutRow", "Delete (alt)"),
    "select_all": QCoreApplication.translate("_ShortcutRow", "Select All"),
    "strike": QCoreApplication.translate("_ShortcutRow", "Strike-through"),
    "italic": QCoreApplication.translate("_ShortcutRow", "Italic"),
    "underline": QCoreApplication.translate("_ShortcutRow", "Underline"),
    "undo": QCoreApplication.translate("_ShortcutRow", "Undo"),
    "redo": QCoreApplication.translate("_ShortcutRow", "Redo"),
    "page_search": QCoreApplication.translate("_ShortcutRow", "Page Search"),
    "global_search": QCoreApplication.translate("_ShortcutRow", "Global Search"),
    "escape": QCoreApplication.translate("_ShortcutRow", "Escape"),
    "space_inpaint": QCoreApplication.translate("_ShortcutRow", "Inpaint"),
    "hand_tool": QCoreApplication.translate("_ShortcutRow", "Hand Tool"),
    "rect_tool": QCoreApplication.translate("_ShortcutRow", "Rect Tool"),
    "inpaint_tool": QCoreApplication.translate("_ShortcutRow", "Inpaint Tool"),
    "ai_tool": QCoreApplication.translate("_ShortcutRow", "AI Inpaint"),
    "quick_symbol": QCoreApplication.translate("_ShortcutRow", "Soft Keyboard"),
    "advanced_align": QCoreApplication.translate("_ShortcutRow", "Whole-book Alignment"),
    "merge_blks": QCoreApplication.translate("_ShortcutRow", "Merge Text Blocks"),
    "toggle_original_opacity": QCoreApplication.translate("_ShortcutRow", "Toggle Original Compare"),
    "path_reorder": QCoreApplication.translate("_ShortcutRow", "Path Reorder"),
    "move_up": QCoreApplication.translate("_ShortcutRow", "Move Up"),
    "move_down": QCoreApplication.translate("_ShortcutRow", "Move Down"),
    "move_top": QCoreApplication.translate("_ShortcutRow", "Move to Top"),
    "move_bottom": QCoreApplication.translate("_ShortcutRow", "Move to Bottom"),
}

# Actions whose factory default resolves through a Qt StandardKey so macOS
# users get native Command-based bindings instead of literal Ctrl+... .
# Windows is unaffected — for this set, QKeySequence(StandardKey).toString(
# PortableText) equals the literal in DEFAULT_SHORTCUTS above, so behavior is
# byte-identical there (guarded by tests/test_shortcut_system.py).
_STANDARD_DEFAULT_KEYS = {
    "undo": QKeySequence.StandardKey.Undo,
    "redo": QKeySequence.StandardKey.Redo,
    "select_all": QKeySequence.StandardKey.SelectAll,
    "italic": QKeySequence.StandardKey.Italic,
    "underline": QKeySequence.StandardKey.Underline,
    "page_search": QKeySequence.StandardKey.Find,
    "delete_blks": QKeySequence.StandardKey.Delete,
    "zoom_in": QKeySequence.StandardKey.ZoomIn,
    "zoom_out": QKeySequence.StandardKey.ZoomOut,
}


def default_keys_for(action_id: str) -> List[str]:
    """Factory-default key sequences (PortableText) for ``action_id``.

    Standard-keyed actions resolve through Qt so macOS picks up Command-based
    bindings; the rest fall back to the literal ``DEFAULT_SHORTCUTS``.
    """
    std = _STANDARD_DEFAULT_KEYS.get(action_id)
    if std is not None:
        return [
            QKeySequence(std).toString(QKeySequence.SequenceFormat.PortableText)
        ]
    return list(DEFAULT_SHORTCUTS.get(action_id, []))


def native_key_display(seq: str) -> str:
    """Render a PortableText key sequence in the current platform's native form."""
    try:
        return QKeySequence(seq).toString(QKeySequence.SequenceFormat.NativeText)
    except Exception:
        return seq


# Shortcut groups for organized display (titles translated at definition, see
# _ACTION_NAMES note above)
_SHORTCUT_GROUPS = [
    (
        QCoreApplication.translate("ShortcutEditor", "Navigation"),
        ["prev_page", "next_page", "prev_page_alt", "next_page_alt"],
    ),
    (
        QCoreApplication.translate("ShortcutEditor", "View"),
        ["zoom_in", "zoom_out", "toggle_original_opacity"],
    ),
    (
        QCoreApplication.translate("ShortcutEditor", "Edit"),
        [
            "textedit_mode",
            "textblock_mode",
            "drawboard_mode",
            "delete_blks",
            "delete_blks_alt",
            "select_all",
            "strike",
            "italic",
            "underline",
            "undo",
            "redo",
            "merge_blks",
        ],
    ),
    (
        QCoreApplication.translate("ShortcutEditor", "Tools"),
        [
            "hand_tool",
            "rect_tool",
            "inpaint_tool",
            "ai_tool",
            "path_reorder",
            "space_inpaint",
            "quick_symbol",
            "advanced_align",
        ],
    ),
    (
        QCoreApplication.translate("ShortcutEditor", "Reorder"),
        ["move_up", "move_down", "move_top", "move_bottom"],
    ),
    (
        QCoreApplication.translate("ShortcutEditor", "Search"),
        ["page_search", "global_search"],
    ),
    (QCoreApplication.translate("ShortcutEditor", "General"), ["escape"]),
]


class _ShortcutRow(QWidget):
    """A row for editing shortcuts of a single action."""

    shortcut_changed = Signal()

    def __init__(self, action_id: str, parent=None):
        super().__init__(parent)
        self.action_id = action_id
        self._disabled_placeholder = None
        self._conflict_keys: set = set()

        from .theme_helpers import shortcut_styles

        s = shortcut_styles()

        h = QHBoxLayout(self)
        h.setContentsMargins(2, 6, 2, 6)
        h.setSpacing(6)

        # Action name — left column (already translated, see _ACTION_NAMES)
        name = QLabel(_ACTION_NAMES.get(action_id, action_id))
        name.setStyleSheet(
            f"color: {s['name_clr']}; background: transparent; border: none;"
        )
        name.setFixedWidth(140)
        h.addWidget(name)

        # Shortcuts pills — middle column (stretches)
        self.shortcuts_widget = ConfigFlatContainer()
        self.shortcuts_layout = QHBoxLayout(self.shortcuts_widget)
        self.shortcuts_layout.setContentsMargins(0, 0, 0, 0)
        self.shortcuts_layout.setSpacing(4)
        self.shortcuts_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        h.addWidget(self.shortcuts_widget, 1)

        # Buttons — right column
        btn_container = ConfigFlatContainer()
        btn_container.setFixedWidth(86)
        btn_layout = QHBoxLayout(btn_container)
        btn_layout.setContentsMargins(0, 0, 0, 0)
        btn_layout.setSpacing(2)

        # Add button
        self._add_btn = QPushButton("+")
        self._add_btn.setFixedSize(24, 24)
        self._add_btn.setStyleSheet(
            f"QPushButton {{ border: 1px solid {s['add_bdr']}; border-radius: 3px; "
            f"color: {s['add_clr']}; background: transparent; padding: 0px; }}"
            f"QPushButton:hover {{ border-color: {s['add_hvr_bdr']}; color: {s['add_hvr_clr']}; }}"
        )
        self._add_btn.clicked.connect(self._add_shortcut)
        btn_layout.addWidget(self._add_btn)

        # Clear button
        self._clear_btn = QPushButton(self.tr("Del"))
        self._clear_btn.setFixedSize(28, 24)
        self._clear_btn.setStyleSheet(
            f"QPushButton {{ border: none; border-radius: 3px; color: {s['btn_clr']}; "
            f"background: transparent; padding: 0px; }}"
            f"QPushButton:hover {{ color: {s['close_hvr']}; }}"
        )
        self._clear_btn.clicked.connect(self._clear)
        btn_layout.addWidget(self._clear_btn)

        # Reset button
        self._reset_btn = QPushButton(self.tr("Rst"))
        self._reset_btn.setFixedSize(28, 24)
        self._reset_btn.setStyleSheet(
            f"QPushButton {{ border: none; border-radius: 3px; color: {s['btn_clr']}; "
            f"background: transparent; padding: 0px; }}"
            f"QPushButton:hover {{ color: {s['reset_hvr']}; }}"
        )
        self._reset_btn.clicked.connect(self._reset)
        btn_layout.addWidget(self._reset_btn)

        h.addWidget(btn_container)

        self._rebuild_pills()

    def _get_keys(self) -> list:
        """Get current shortcut keys respecting explicit empty-list (disabled)."""
        if self.action_id in pcfg.shortcuts:
            keys = pcfg.shortcuts[self.action_id]
            if not isinstance(keys, list):
                keys = [keys] if keys else []
            return [k for k in keys if isinstance(k, str) and k]
        return default_keys_for(self.action_id)

    def _rebuild_pills(self):
        # Clear existing pills and placeholder
        while self.shortcuts_layout.count():
            item = self.shortcuts_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._disabled_placeholder = None

        keys = self._get_keys()
        if keys:
            from .theme_helpers import shortcut_styles

            s = shortcut_styles()
            for k in keys:
                # Pill: QFrame container — QFrame selector works reliably in PyQt6
                frame = QFrame()
                frame.setFrameShape(QFrame.Shape.NoFrame)
                fl = QHBoxLayout(frame)
                fl.setContentsMargins(8, 1, 4, 1)
                fl.setSpacing(2)
                # Conflict keys (bound to another action) render in red
                is_conflict = k in self._conflict_keys
                pill_bg = s["conflict_pill_bg"] if is_conflict else s["pill_bg"]
                pill_text = s["conflict_pill_text"] if is_conflict else s["pill_text"]
                lbl = QLabel(native_key_display(k))
                lbl.setStyleSheet(
                    f"color: {pill_text}; background: transparent; border: none;"
                )
                fl.addWidget(lbl)
                close_btn = QPushButton("x")
                close_btn.setFixedSize(22, 22)
                close_btn.setStyleSheet(
                    f"QPushButton {{ border: none; border-radius: 2px; color: {s['close_clr']}; "
                    f"background: transparent; padding: 0px; }}"
                    f"QPushButton:hover {{ color: {s['close_hvr']}; "
                    f"background: {s['close_hvr_bg']}; }}"
                )
                close_btn.clicked.connect(partial(self._remove_shortcut, k))
                fl.addWidget(close_btn)
                frame.setStyleSheet(
                    f"QFrame {{ background: {pill_bg}; border-radius: 4px; }}"
                )
                self.shortcuts_layout.addWidget(frame)
        else:
            # Show disabled placeholder
            from .theme_helpers import shortcut_styles

            s = shortcut_styles()
            self._disabled_placeholder = QLabel(self.tr("— None —"))
            self._disabled_placeholder.setStyleSheet(
                f"color: {s['disabled_clr']}; background: transparent; font-style: italic;"
            )
            self.shortcuts_layout.addWidget(self._disabled_placeholder)

    def _add_shortcut(self):
        edit = QKeySequenceEdit()
        edit.setFixedWidth(120)
        edit.setFixedHeight(24)
        edit.setStyleSheet("QKeySequenceEdit { padding: 1px 4px; }")
        self.shortcuts_layout.addWidget(edit)
        edit.setFocus()
        edit.editingFinished.connect(self._on_add_sequence_finished)

    def _on_add_sequence_finished(self):
        edit = self.sender()
        if not isinstance(edit, QKeySequenceEdit):
            return
        seq = edit.keySequence().toString()
        edit.deleteLater()
        if seq:
            keys = self._get_keys()
            if seq not in keys:
                keys.append(seq)
                pcfg.shortcuts[self.action_id] = keys
            self._rebuild_pills()
            self.shortcut_changed.emit()
        else:
            self._rebuild_pills()

    def _remove_shortcut(self, key_seq: str):
        keys = self._get_keys()
        if key_seq in keys:
            keys.remove(key_seq)
            pcfg.shortcuts[self.action_id] = keys
        self._rebuild_pills()
        self.shortcut_changed.emit()

    def _clear(self):
        pcfg.shortcuts[self.action_id] = []
        self._rebuild_pills()
        self.shortcut_changed.emit()

    def _reset(self):
        defaults = default_keys_for(self.action_id)
        if defaults:
            pcfg.shortcuts[self.action_id] = list(defaults)
        elif self.action_id in pcfg.shortcuts:
            del pcfg.shortcuts[self.action_id]
        self._rebuild_pills()
        self.shortcut_changed.emit()

    def refresh(self, conflict_keys=None):
        self._conflict_keys = conflict_keys or set()
        self._rebuild_pills()

    def effective_keys(self) -> list:
        """Current effective keys (user override or default)."""
        return self._get_keys()


class ShortcutEditor(QWidget):
    """Grouped shortcut rows. Flat widget — the settings page provides
    scrolling via _wrap_page (same pattern as LLMProfileListWidget)."""

    shortcut_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = {}

        layout = QVBoxLayout(self)
        # 8px 横向留白 = 让分组卡与其它页的分节卡同处一条竖线（页边距 24 + 8）
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(0)

        # Build grouped layout
        from .theme_helpers import shortcut_styles

        s = shortcut_styles()

        for group_name, action_ids in _SHORTCUT_GROUPS:
            group_box = PanelGroupBox(group_name)
            group_box.setProperty("compact", True)  # 与设置页分节卡同一套标题
            group_layout = group_box.contentLayout()
            # 卡片标题的内边距是 16px：行只有 2px 自己的边距，这里补齐对齐
            group_layout.setContentsMargins(16, 2, 16, 6)

            for idx, action_id in enumerate(action_ids):
                if idx > 0:
                    sep = QWidget()
                    sep.setFixedHeight(1)
                    sep.setStyleSheet(f"background: {s['add_bdr']};")
                    group_layout.addWidget(sep)
                row = _ShortcutRow(action_id)
                row.shortcut_changed.connect(self._on_row_changed)
                self._rows[action_id] = row
                group_layout.addWidget(row)

            layout.addWidget(group_box)
            layout.addSpacing(10)

        layout.addStretch()

        self.refresh()

    def _on_row_changed(self):
        """Recompute conflicts and re-render all rows, then forward signal."""
        self.refresh()
        self.shortcut_changed.emit()

    def _compute_conflicts(self) -> set:
        """Return the set of key sequences bound to more than one action."""
        return find_conflict_keys({
            row.action_id: row.effective_keys() for row in self._rows.values()
        })

    def refresh(self):
        conflicts = self._compute_conflicts()
        for row in self._rows.values():
            row.refresh(conflicts)


class FontExcludeDialog(QDialog):
    """Dialog for selecting which fonts to exclude from the font list."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Font Exclusion"))
        self.setMinimumSize(700, 500)

        layout = QVBoxLayout(self)

        # Search bar
        self.search_edit = ConfigLineEdit()
        self.search_edit.setPlaceholderText(self.tr("Search fonts..."))
        self.search_edit.textChanged.connect(self._filter_lists)
        layout.addWidget(self.search_edit)

        # Side-by-side list widgets
        lists_layout = QHBoxLayout()

        # Available fonts list
        left_layout = QVBoxLayout()
        left_layout.addWidget(QLabel(self.tr("Available Fonts")))
        self.available_list = QListWidget()
        self.available_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        left_layout.addWidget(self.available_list)
        lists_layout.addLayout(left_layout)

        # Center buttons
        btn_layout = QVBoxLayout()
        btn_layout.addStretch()
        self.hide_btn = QPushButton(">")
        self.hide_btn.setFixedWidth(40)
        self.hide_btn.setToolTip(self.tr("Hide selected fonts"))
        self.hide_btn.clicked.connect(self._hide_fonts)
        btn_layout.addWidget(self.hide_btn)
        self.show_btn = QPushButton("<")
        self.show_btn.setFixedWidth(40)
        self.show_btn.setToolTip(self.tr("Show selected fonts"))
        self.show_btn.clicked.connect(self._show_fonts)
        btn_layout.addWidget(self.show_btn)
        btn_layout.addStretch()
        lists_layout.addLayout(btn_layout)

        # Excluded fonts list
        right_layout = QVBoxLayout()
        right_layout.addWidget(QLabel(self.tr("Hidden Fonts")))
        self.excluded_list = QListWidget()
        self.excluded_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        right_layout.addWidget(self.excluded_list)
        lists_layout.addLayout(right_layout)

        layout.addLayout(lists_layout)

        # Legacy fonts button
        self.legacy_btn = QPushButton(self.tr("Add Legacy Fonts to Hidden List"))
        self.legacy_btn.setObjectName("ConfigButton")
        self.legacy_btn.clicked.connect(self._on_add_legacy_fonts)
        layout.addWidget(self.legacy_btn)

        # Fork-private one-shot simplify button
        self.simplify_btn = QPushButton(self.tr("Simplify Font List"))
        self.simplify_btn.setObjectName("ConfigButton")
        # 规则本身语言无关，但触发场景几乎全是中文字体的多重命名
        # （字重后缀家族 + 中文/英文双名 + 简/繁变体），文案点明定位
        self.simplify_btn.setToolTip(
            self.tr("Hide duplicate font name variants (mainly for CJK fonts)")
        )
        self.simplify_btn.clicked.connect(self._on_simplify)
        layout.addWidget(self.simplify_btn)

        # OK / Cancel buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        # 「一键精简」当前对话框状态：{隐藏家族名: 规范名}，确定时写回
        # pcfg。必须从 pcfg 播种——否则重开对话框看不到已精简条目，
        # 点 OK 会把 pcfg.simplified_font_map 覆盖成空 dict 丢盘
        from utils.config import pcfg as _pcfg

        self._simplify_map: Dict[str, str] = dict(_pcfg.simplified_font_map)
        # Populate lists
        self._populate_lists()

    def _add_font_item(
        self, list_widget: QListWidget, font_name: str, simplified: bool = False
    ):
        """Add a font name to a list widget.

        Legacy fonts skip the typeface preview and get a "[Legacy]" suffix.
        Simplified entries get a "(Simplified)" suffix. The original font
        name is stored in ``Qt.UserRole``.
        """
        from qtpy.QtCore import Qt

        from utils.shared import LEGACY_FONTS

        is_legacy = font_name in LEGACY_FONTS
        display = font_name
        if simplified:
            display += f"（{self.tr('Simplified')}）"
        elif is_legacy:
            display = f"{font_name} [{self.tr('Legacy')}]"
        item = QListWidgetItem(display)
        item.setData(Qt.ItemDataRole.UserRole, font_name)
        if not is_legacy:
            item.setFont(QFont(font_name, 11))
        list_widget.addItem(item)

    @staticmethod
    def _real_name(item: QListWidgetItem) -> str:
        """Return the original font name stored in UserRole."""
        name = item.data(Qt.ItemDataRole.UserRole)
        return name if name else item.text()

    def _populate_lists(self):
        from utils import shared
        from utils.config import pcfg

        self.available_list.clear()
        self.excluded_list.clear()

        available = shared.get_filtered_font_list(pcfg.excluded_fonts)
        for font in available:
            if font not in self._simplify_map:
                self._add_font_item(self.available_list, font)

        # 精简条目与手动排除同住 excluded_fonts（同一条落盘路径，
        # 复刻「老旧字体」按钮的持久化方式）；标记映射只负责
        # 「已精简」后缀与恢复跟踪
        for font in pcfg.excluded_fonts:
            self._add_font_item(
                self.excluded_list, font, simplified=font in self._simplify_map
            )

        # 对话框内新精简的名字在确定前还没写进 excluded_fonts，补进隐藏列表
        hidden = {
            self._real_name(self.excluded_list.item(i))
            for i in range(self.excluded_list.count())
        }
        for font in sorted(self._simplify_map):
            if font not in hidden:
                self._add_font_item(self.excluded_list, font, simplified=True)

    def _filter_lists(self):
        text = self.search_edit.text().lower()
        for i in range(self.available_list.count()):
            item = self.available_list.item(i)
            item.setHidden(bool(text) and text not in self._real_name(item).lower())
        for i in range(self.excluded_list.count()):
            item = self.excluded_list.item(i)
            item.setHidden(bool(text) and text not in self._real_name(item).lower())

    def _move_to_hidden(self, font_name: str, simplified: bool = False):
        """把一个家族从可用列表移入隐藏列表（只动 widget，确定时才落盘）。

        必须走增量移动而非 ``_populate_lists()`` 重建：重建只认持久化的
        ``pcfg.excluded_fonts``，会把本会话内已隐藏但尚未确定的条目
        （老旧字体/手动 >）冲回可用列表——「老旧→精简」互相覆盖的根因。
        """
        self._add_font_item(self.excluded_list, font_name, simplified=simplified)
        for i in range(self.available_list.count()):
            if self._real_name(self.available_list.item(i)) == font_name:
                self.available_list.takeItem(i)
                break

    def _hide_fonts(self):
        for item in self.available_list.selectedItems():
            self.available_list.takeItem(self.available_list.row(item))
            self._move_to_hidden(self._real_name(item))

    def _show_fonts(self):
        for item in self.excluded_list.selectedItems():
            name = self._real_name(item)
            self.excluded_list.takeItem(self.excluded_list.row(item))
            self._add_font_item(self.available_list, name)
            # 移回可用列表 = 撤销该条的「已精简」隐藏
            self._simplify_map.pop(name, None)

    def _on_simplify(self):
        """按本项目规则把字重/语言变体一次性加入隐藏列表。

        结果在对话框内生效并标记「已精简」，确定时才写回 pcfg；
        选中标记条目点 "<" 可随时恢复。
        """
        from utils import font_scan

        mapping = font_scan.compute_simplify_map()
        # 已在隐藏列表的（手动排除或上一轮精简）不再重复标记
        hidden = {
            self._real_name(self.excluded_list.item(i))
            for i in range(self.excluded_list.count())
        }
        mapping = {a: c for a, c in mapping.items() if a not in hidden}
        if not mapping:
            QMessageBox.information(
                self,
                self.tr("Simplify Font List"),
                self.tr("No simplifiable font entries detected."),
            )
            return

        names = sorted(mapping)
        preview = "\n".join(names[:15])
        if len(names) > 15:
            preview += "\n..."
        answer = QMessageBox.question(
            self,
            self.tr("Simplify Font List"),
            self.tr(
                "Detected {count} duplicate entries (weight/language variants):\n\n{fonts}\n\nHide them all? You can move them back later."
            )
            .replace("{count}", str(len(names)))
            .replace("{fonts}", preview),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._simplify_map.update(mapping)
        # 增量并入隐藏列表（与「老旧字体」按钮同路径），不重建列表，
        # 否则本会话内已隐藏的条目会被冲回可用列表
        for font in sorted(mapping):
            self._move_to_hidden(font, simplified=True)

    def _on_add_legacy_fonts(self):
        """Detect legacy Windows fonts and add them to the hidden list automatically."""
        from utils.shared import ALL_FONT_FAMILIES, LEGACY_FONTS

        # Fonts that exist on this system AND are legacy
        exist_legacy = set(ALL_FONT_FAMILIES) & LEGACY_FONTS
        already_excluded = {
            self._real_name(self.excluded_list.item(i))
            for i in range(self.excluded_list.count())
        }
        to_add = sorted(exist_legacy - already_excluded)

        if not to_add:
            QMessageBox.information(
                self,
                self.tr("Legacy Fonts"),
                self.tr("No additional legacy fonts detected on this system."),
            )
            return

        for font_name in to_add:
            self._move_to_hidden(font_name)

        QMessageBox.information(
            self,
            self.tr("Legacy Fonts"),
            self.tr(
                "Added {count} legacy font(s) to the hidden list:\n\n{fonts}"
            ).replace("{count}", str(len(to_add))).replace("{fonts}", "\n".join(to_add)),
        )

    def get_excluded_fonts(self) -> List[str]:
        """隐藏列表全量返回：精简条目与手动排除同走 excluded_fonts 落盘。"""
        return [
            self._real_name(self.excluded_list.item(i))
            for i in range(self.excluded_list.count())
        ]

    def get_simplify_map(self) -> Dict[str, str]:
        """「一键精简」标记映射（含本对话框内被移回撤销的扣除）。"""
        return dict(self._simplify_map)


class _DeadLayout:
    """No-op layout target: addWidget(head_widget) registers it as a page."""

    def addWidget(self, widget):
        ConfigPanel._active_panel._add_page(widget)


class _DeadBlock:
    """No-op layout target: addWidget(head_widget) registers it as a page."""

    def __init__(self, header: str):
        self.header = header
        self.vlayout = _DeadLayout()
        self.subblock_list = []

    def addGroupedBlock(self, group_title, widget, object_name=None, name=None, description=None):
        return ConfigPanel._active_panel._add_grouped_page(
            group_title, widget, object_name, name, description
        )


class ConfigPanel(Widget):
    # Whitelist: widgets whose active presence prevents outside-click closing.
    # When a dialog from this set is open, clicking outside the config panel
    # won't close it.
    PRESERVE_ACTIVE_WIDGET_CLASS_NAMES = {
        'FrameLessMessageBox',
        'ImgtransProgressMessageBox',
        'KeywordSubWidget',
        'MessageBox',
        'ProgressMessageBox',
    }

    # Tab order of the merged pipeline page (``_build_pipeline_page``).
    PIPELINE_STAGE_DETECT = 0
    PIPELINE_STAGE_OCR = 1
    PIPELINE_STAGE_INPAINT = 2
    PIPELINE_STAGE_TRANSLATOR = 3

    save_config = Signal()
    unload_models = Signal()
    # 「模型文件」节删除权重前请求卸载对应阶段的模型（接线在 ui/module_manager.py）
    model_unload_requested = Signal(str)
    # 「模型文件」节改变了装载状态（下载完成 / 删除）——主窗据此重刷选择器警示色
    model_files_changed = Signal()
    # 手动释放内存（卸载模型 + 交回工作集，见 utils/memory_release.py；销毁 CUDA
    # 上下文那一步已删除）：接线在 ui/mainwindow.py，因为它还要挡掉"还有后台活在
    # 跑"的状态。
    release_memory = Signal()
    font_exclusion_changed = Signal()
    profiles_changed = Signal()
    shortcuts_changed = Signal()
    presets_changed = Signal()
    seq_badge_changed = Signal()
    tag_badge_changed = Signal()
    clip_overflow_changed = Signal()
    bubble_margin_changed = Signal()
    apply_auto_tate_chu_yoko_requested = Signal()
    theme_changed = Signal()
    check_update = Signal()
    check_commit_update = Signal()

    # Active instance used by _DeadBlock/_DeadLayout to find the page stack
    # during __init__ construction.
    _active_panel: "ConfigPanel | None" = None

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.setObjectName("ConfigPanel")
        # Independent OS window with standard dialog title bar, no taskbar entry.
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle(self.tr("Settings"))
        self.setMinimumSize(700, 450)
        ConfigPanel._active_panel = self
        self._modal_ref = None  # OverlayModal, injected by MainWindow
        self._outside_click_filter_installed = False
        # 备注演示动画重生成子进程（QProcess，见 on_regen_help_anim）
        self._help_anim_proc: QProcess | None = None
        self._help_anim_done = 0
        # 场景总数从子进程 stdout 的 TOTAL 行解析，兜底用场景表动态数量——
        # 新增弹层场景时状态条不再静默错
        self._help_anim_total = _get_help_anim_scene_count()
        self._help_anim_stderr = ""

        # Right-hand side is now a page stack: each nav item switches a page
        # (no long scroll). ``configContent`` is kept as a back-compat alias
        # for ``pageStack`` to minimize external direct-access churn.
        self.pageStack = QStackedWidget()
        self.configContent = self.pageStack
        # Map: section_widget (PanelGroupBox) -> page index in pageStack
        self._page_index: dict = {}
        # Legacy-style builders (Project/Typesetting/Interface/App) register
        # their sections as pages through _DeadBlock.addGroupedBlock.
        generalConfigPanel = _DeadBlock(self.tr("General"))

        label_translator = self.tr("Translator")
        label_project = self.tr("Project")
        label_typesetting = self.tr("Typesetting")
        label_interface = self.tr("Interface")
        label_shortcuts = self.tr("Shortcuts")

        # === Models group ===
        models_group = PanelGroupBox(self.tr("Models"))
        self.models_group = models_group
        models_group.setProperty("cfgPage", True)
        models_group.setObjectName("GroupModels")
        models_vlayout = models_group.contentLayout()
        models_vlayout.setContentsMargins(*GROUPBOX_CONTENT_MARGINS)
        models_vlayout.setSpacing(8)
        # 分节卡从 models_root 开（见 _section_body）；models_vlayout 之后指向"当前分节"
        models_root = models_vlayout

        # -- Model Loading section --
        models_vlayout = _section_body(models_root, self.tr("Model Loading"))

        self.load_model_checker = ConfigCheckBox(
            self.tr("Load models on demand to save memory.")
        )
        self.load_model_checker.stateChanged.connect(self.on_load_model_changed)
        models_vlayout.addWidget(
            ConfigFormRow(
                "",
                self.load_model_checker,
                note=self.tr("<p>When enabled, models are loaded only on <b>first use</b> instead of at startup. Reduces initial memory and launch time. Recommended for systems with limited GPU memory.</p>"),
            )
        )

        self.empty_runcache_checker = ConfigCheckBox(
            self.tr("Empty cache after RUN to save memory.")
        )
        self.empty_runcache_checker.stateChanged.connect(self.on_runcache_changed)
        models_vlayout.addWidget(
            ConfigFormRow(
                "",
                self.empty_runcache_checker,
                note=self.tr("<p>Clears intermediate inference data after each pipeline run. Frees <b>GPU/CPU memory</b> between runs. Useful when working with large projects or limited hardware.</p>"),
            )
        )

        # -- Management section --
        models_vlayout = _section_body(models_root, self.tr("Management"))

        unload_btn = QPushButton(self.tr("Unload All Models"))
        unload_btn.setObjectName("ConfigButton")
        unload_btn.clicked.connect(self.unload_models)
        models_vlayout.addWidget(
            ConfigFormRow(
                self.tr("Unload models"),
                unload_btn,
                note=self.tr("<p>Immediately releases all loaded models from memory. Use this to free <b>GPU/CPU resources</b> without restarting the application.</p>"),
            )
        )

        # 「释放内存」比上面那个按钮多把工作集交回系统（实测 1503MB → 111MB，才是
        # 大头；卸载本身只掉 0~75MB）。点击后由 ui/mainwindow.py 弹确认提示（要写清
        # "接下来会怎样"），此处只发信号。
        release_btn = QPushButton(self.tr("Release memory"))
        release_btn.setObjectName("ConfigButton")
        release_btn.clicked.connect(self.release_memory)
        models_vlayout.addWidget(
            ConfigFormRow(
                self.tr("Release memory"),
                release_btn,
                note=self.tr("<p>For the memory that stays after a pipeline run: unloads all models and hands the working set back to Windows. The next run reloads models, so it is a few seconds slower.</p>"),
            )
        )

        network_btn = QPushButton(self.tr("Network & Mirror Settings..."))
        network_btn.setObjectName("ConfigButton")
        network_btn.clicked.connect(self._open_network_settings)
        models_vlayout.addWidget(
            ConfigFormRow(
                self.tr("Network"),
                network_btn,
                note=self.tr("<p>Configure network proxies, mirror servers, and download sources. Useful for systems behind <b>firewalls</b> or in restricted environments.</p>"),
            )
        )

        # -- Model Files section --
        # 权重文件的获取/总览/释放。落点排在 Model Loading / Management 之后：
        # 前两节是「怎么载」与「怎么放」，这一节是「从哪来、占多大、怎么卸」。
        from ui.model_files_panel import ModelFilesSection

        self.model_files_section = ModelFilesSection()
        self.model_files_section.unload_requested.connect(
            self.model_unload_requested.emit
        )
        self.model_files_section.changed.connect(self.model_files_changed.emit)
        # 这一节也由卡片承载：标题由卡片给，ModelFilesSection 不再自画标题
        models_vlayout = _section_body(models_root, self.tr("Model Files"))
        models_vlayout.addWidget(self.model_files_section)

        # Register Models as its own page
        self._add_page(models_group)

        self.detect_config_panel = TextDetectConfigPanel(
            self.tr("Detector"), scrollWidget=self
        )
        self.ocr_config_panel = OCRConfigPanel(self.tr("OCR"), scrollWidget=self)
        self.inpaint_config_panel = InpaintConfigPanel(
            self.tr("Inpainter"), scrollWidget=self
        )
        self.trans_config_panel = TranslatorConfigPanel(
            label_translator, scrollWidget=self
        )
        self.trans_config_panel.navigate_to_llm_profile.connect(
            self.focusOnLLMProfile
        )
        self.ocr_config_panel.navigate_to_llm_profile.connect(
            self.focusOnLLMProfile
        )
        self.inpaint_config_panel.navigate_to_llm_profile.connect(
            self.focusOnLLMProfile
        )
        # One merged page, one tab per stage (see ``_build_pipeline_page``).
        self.pipeline_page = self._build_pipeline_page()
        # Registered without an outer scroll area: the tab bar stays pinned
        # above the stack, and each tab brings its own scroll area.
        self._page_index[id(self.pipeline_page)] = self.pageStack.addWidget(
            self.pipeline_page
        )

        # === LLM Profile page (card list) ===
        from ui.llm_profile_cards import LLMProfileListWidget

        self.llm_profiles_panel = LLMProfileListWidget()
        self.llm_profiles_panel.set_modal_runner(self._run_modal_dialog)
        self.llm_profiles_panel.profiles_changed.connect(self.profiles_changed.emit)
        self._add_page(self.llm_profiles_panel)

        # === General: Project (startup + save merged) ===
        project_widget = ConfigFlatContainer()
        project_layout = QVBoxLayout(project_widget)
        project_layout.setContentsMargins(0, 0, 0, 0)
        # 卡片之间留出凹陷底色（见 _section_body）
        project_layout.setSpacing(SPACE_4)
        project_root = project_layout

        # Startup
        self.open_on_startup_checker = ConfigCheckBox(
            self.tr("Reopen last project on startup")
        )
        self.open_on_startup_checker.stateChanged.connect(
            self.on_open_onstartup_changed
        )
        project_layout = _section_body(project_root, self.tr("Startup"))
        project_layout.addWidget(
            ConfigFormRow(
                "",
                self.open_on_startup_checker,
                note=self.tr("<p>Reopen the last project automatically when the application starts. Saves time when continuing work on the same project.</p>"),
            )
        )

        # Output
        project_layout = _section_body(project_root, self.tr("Output"))

        self.rst_imgformat_combobox = ConfigComboBox(scrollWidget=self)
        self.rst_imgformat_combobox.addItems(["PNG", "JPG", "WEBP", "JXL"])
        self.rst_imgformat_combobox.activated.connect(self.on_rst_imgformat_changed)
        self.rst_imgsave_sublock = ConfigFormRow(
            self.tr("Result image format"),
            self.rst_imgformat_combobox,
            note=self.tr("<p>Choose the output format for translated images:</p><p><b>PNG</b> — lossless quality<br/><b>JPG / WEBP</b> — smaller files, some quality loss<br/><b>JXL</b> — high compression efficiency with lossless option</p>"),
        )
        project_layout.addWidget(self.rst_imgsave_sublock)

        self.rst_imgquality_edit = PercentageLineEdit("100")
        self.rst_imgquality_edit.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.rst_imgquality_edit.finish_edited.connect(self.on_edit_quality_changed)
        self.rst_quality_sublock = ConfigFormRow(
            self.tr("Quality"),
            self.rst_imgquality_edit,
            note=self.tr("<p>Output image quality (<code>0-100</code>). Higher values give better quality but larger file sizes. Applies to <b>JPG</b> and <b>WEBP</b> only. Also used when <b>Auto detect source format</b> matches a lossy source.</p>"),
        )
        project_layout.addWidget(self.rst_quality_sublock)

        self.rst_autoformat_checker = ConfigCheckBox(
            self.tr("Auto detect source format")
        )
        self.rst_autoformat_checker.stateChanged.connect(self.on_autoformat_changed)
        project_layout.addWidget(
            ConfigFormRow(
                "",
                self.rst_autoformat_checker,
                note=self.tr("<p>When enabled, the output format automatically matches the <b>source image format</b>. Overrides the format selected above. If the source uses a lossy format (<b>JPG</b>, <b>WEBP</b>), the <b>Quality</b> setting above is used.</p>"),
            )
        )

        self.intermediate_imgformat_combobox = ConfigComboBox(scrollWidget=self)
        self.intermediate_imgformat_combobox.addItems(["PNG", "JXL"])
        self.intermediate_imgformat_combobox.activated.connect(
            self.on_intermediate_imgformat_changed
        )
        project_layout.addWidget(
            ConfigFormRow(
                self.tr("Intermediate image format"),
                self.intermediate_imgformat_combobox,
                note=self.tr("<p>Format used for intermediate processing data:</p><p><b>PNG</b> — default lossless option<br/><b>JXL</b> — better compression for mask and inpainted images</p>"),
            )
        )

        # Backup
        project_layout = _section_body(project_root, self.tr("Backup"))

        self.batch_versions_spin = NoArrowsSpinBox()
        self.batch_versions_spin.setRange(1, 5)
        self.batch_versions_spin.setValue(pcfg.batch_backup_versions)
        self.batch_versions_spin.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.batch_versions_spin.valueChanged.connect(
            lambda v: setattr(pcfg, "batch_backup_versions", v)
        )
        project_layout.addWidget(
            ConfigFormRow(
                self.tr("Backup Versions"),
                self.batch_versions_spin,
                note=self.tr("<p>How many <b>batch operations</b> stay undoable. A batch operation is <b>Replace All</b> in the search panel or a batch task in the workbench: each one writes a backup version into a <code>.bt_batch_backup</code> folder inside the project directory before it runs (the project data, plus the affected image regions for workbench tasks). <b>Undo</b> takes the newest version back and consumes it, so <b>1</b> means only the most recent batch operation can be undone; the oldest version is dropped once the limit is exceeded. Versions live in the project folder, so they travel with the project and outlive a restart.</p>"),
            )
        )

        # Temporary Projects
        project_layout = _section_body(
            project_root, self.tr("Temporary Projects")
        )

        self.temp_clean_checker = ConfigCheckBox(
            self.tr("Clean up imported image projects on exit")
        )
        self.temp_clean_checker.stateChanged.connect(
            self.on_auto_clean_temp_changed
        )
        project_layout.addWidget(
            ConfigFormRow(
                "",
                self.temp_clean_checker,
                note=self.tr(
                    "<p>When enabled, projects created by importing individual images (via drag-drop or <b>Open Image…</b>) will be <b>automatically deleted</b> when the application closes.</p><p>Use <b>Save Project As…</b> to keep a project permanently.</p>"
                ),
            )
        )

        self.project_block = generalConfigPanel.addGroupedBlock(
            label_project, project_widget, object_name="GroupGeneral"
        )

        dec_program_str = self.tr("decide by program")
        use_global_str = self.tr("use global setting")

        self._preset_editors = {}

        def _make_preset_row(label: str, config_key: str, target_layout: QVBoxLayout):
            """Build a compact form row for a preset list."""
            edit = ConfigLineEdit()
            edit.setText(", ".join(str(v) for v in getattr(pcfg, config_key)))
            edit.setFixedWidth(CONFIG_COMBOBOX_MIDEAN)
            edit.setPlaceholderText(self.tr("comma-separated values"))
            target_layout.addWidget(
                ConfigFormRow(label, edit, label_width=110)
            )
            self._preset_editors[config_key] = edit
            edit.editingFinished.connect(
                lambda k=config_key, e=edit: self._on_preset_edited(k, e)
            )

        # Build typesetting wrapper widget
        ts_widget = ConfigFlatContainer()
        ts_layout = QVBoxLayout(ts_widget)
        ts_layout.setContentsMargins(0, 0, 0, 0)
        ts_layout.setSpacing(SPACE_4)
        ts_root = ts_layout

        # Default Font Format section
        ts_layout = _section_body(ts_root, self.tr("Default Font Format"))

        # 边框与底色由分节卡提供（曾是 #CompactDelegationFrame，卡片化后退役）
        delegation_frame = ConfigFlatContainer()
        delegation_layout = QVBoxLayout(delegation_frame)
        delegation_layout.setContentsMargins(16, 8, 16, 8)
        delegation_layout.setSpacing(8)

        global_fntfmt_widget = ConfigFlatContainer()
        global_fntfmt_layout = QGridLayout(global_fntfmt_widget)
        global_fntfmt_layout.setContentsMargins(0, 0, 0, 0)
        global_fntfmt_layout.setHorizontalSpacing(16)
        global_fntfmt_layout.setVerticalSpacing(8)
        global_fntfmt_layout.setColumnStretch(2, 1)
        delegation_layout.addWidget(global_fntfmt_widget)

        DELEGATION_COMBO_WIDTH = 140

        def _add_fontfmt_cell(row, col, label, items, signal, attr_name, tooltip=None):
            cell = ConfigFlatContainer()
            cell_layout = QVBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.setSpacing(2)
            lbl = ConfigTextLabel(label, CONFIG_FONTSIZE_CONTENT - 2)
            combo = ConfigComboBox(scrollWidget=self)
            combo.addItems(items)
            combo.setFixedWidth(DELEGATION_COMBO_WIDTH)
            if tooltip:
                combo.setToolTip(tooltip)
            combo.activated.connect(signal)
            cell_layout.addWidget(lbl)
            cell_layout.addWidget(combo)
            global_fntfmt_layout.addWidget(cell, row, col)
            setattr(self, attr_name, combo)

        _add_fontfmt_cell(
            0, 0, self.tr("Font Size"),
            [dec_program_str, use_global_str],
            self.on_fntsize_flag_changed, "let_fntsize_combox",
            tooltip=self.tr(
                "decide by program: Use OCR-detected font size and enable adaptive resizing to fit text regions."
            ),
        )
        _add_fontfmt_cell(
            0, 1, self.tr("Stroke Size"),
            [dec_program_str, use_global_str],
            self.on_fntstroke_flag_changed, "let_fntstroke_combox",
            tooltip=self.tr(
                "decide by program: Calculate stroke width from OCR-detected text properties."
            ),
        )
        _add_fontfmt_cell(
            0, 2, self.tr("Alignment"),
            [dec_program_str, use_global_str],
            self.on_alignment_flag_changed, "let_alignment_combox",
            tooltip=self.tr(
                "decide by program: Detect alignment (left/center/right) from the text region shape."
            ),
        )
        _add_fontfmt_cell(
            1, 0, self.tr("Writing-mode"),
            [dec_program_str, use_global_str],
            self.on_writing_mode_flag_changed, "let_writing_mode_combox",
            tooltip=self.tr(
                "decide by program: Preserve the detected writing mode (horizontal/vertical) from source text."
            ),
        )
        _add_fontfmt_cell(
            1, 1, self.tr("Font Family"),
            [self.tr("Keep existing"), self.tr("Always use global setting")],
            self.on_family_flag_changed, "let_family_combox",
            tooltip=self.tr(
                "Keep existing: Preserve each block's existing font family (if set). Always use global setting: Override all blocks with the global default font family."
            ),
        )
        _add_fontfmt_cell(
            1, 2, self.tr("Font Color"),
            [dec_program_str, use_global_str],
            self.on_fntcolor_flag_changed, "let_fntcolor_combox",
            tooltip=self.tr(
                "decide by program: Use the color auto-extracted from the source image for each block. Stroke color still follows the global setting."
            ),
        )

        ts_layout.addWidget(ConfigSubBlock(delegation_frame, content_margins=(16, 4, 16, 4)))

        # Fonts section — font-management items (dropdown filtering and the
        # render-time size clamp); kept out of the vertical-typography group.
        ts_layout = _section_body(ts_root, self.tr("Fonts"))

        self.exclude_fonts_btn = QPushButton(self.tr("Exclude Fonts..."), parent=self)
        self.exclude_fonts_btn.setObjectName("ConfigButton")
        # Match the max-font-size spinbox width below for a uniform column
        self.exclude_fonts_btn.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.exclude_fonts_btn.clicked.connect(self.on_exclude_fonts_clicked)
        ts_layout.addWidget(
            ConfigFormRow(
                self.tr("Font Exclusion"),
                self.exclude_fonts_btn,
                note=self.tr("<p>Hide selected fonts from all font selection dropdowns. Useful for filtering out <b>unusable or decorative</b> fonts.</p>"),
            )
        )

        self.max_font_size_edit = NoArrowsSpinBox()
        self.max_font_size_edit.setRange(10, 1000)
        self.max_font_size_edit.setValue(pcfg.max_font_size)
        self.max_font_size_edit.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.max_font_size_edit.valueChanged.connect(self.on_max_font_size_changed)
        ts_layout.addWidget(
            ConfigFormRow(
                self.tr("Max Font Size (px)"),
                self.max_font_size_edit,
                note=self.tr("<p>Maximum allowed font size in pixels. Text that would render larger than this limit is <b>scaled down</b> automatically.</p>"),
            )
        )

        # Text formatting section
        ts_layout = _section_body(ts_root, self.tr("Text formatting"))

        self.let_uppercase_checker = ConfigCheckBox(self.tr("To uppercase"))
        self.let_uppercase_checker.stateChanged.connect(self.on_uppercase_changed)
        ts_layout.addWidget(
            ConfigFormRow(
                "",
                self.let_uppercase_checker,
                note=self.tr("<p>Convert all translated text to uppercase. Useful for certain <b>typographic styles</b> or all-caps conventions.</p>"),
            )
        )

        self.auto_squeeze_checker = ConfigCheckBox(
            self.tr("Shrink text blocks after running")
        )
        self.auto_squeeze_checker.stateChanged.connect(
            self.on_auto_squeeze_changed
        )
        ts_layout.addWidget(
            ConfigFormRow(
                "",
                self.auto_squeeze_checker,
                note=self.tr("<p>After a run, shrink each text block to fit its translated text. Disable to keep the blocks exactly as you placed them — useful when you want to run background cleanup (inpaint) before translating, since empty blocks would otherwise collapse to a tiny sliver.</p>"),
            )
        )

        self.let_autolayout_checker = ConfigCheckBox(
            self.tr("Fit text inside detected bubbles")
        )
        self.let_autolayout_checker.setChecked(pcfg.let_autolayout_flag)
        self.let_autolayout_checker.stateChanged.connect(
            self.on_let_autolayout_changed
        )
        ts_layout.addWidget(
            ConfigFormRow(
                "",
                self.let_autolayout_checker,
                note=self.tr("<p>After a run, refit text in blocks detected by Koharu so the lines follow the bubble outline and the font size shrinks until it fits. Blocks without a bubble outline keep the rectangular behavior.</p>"),
            )
        )

        margin_label = self.tr("Auto layout bubble margin")
        self.bubble_margin_spin = NoArrowsDoubleSpinBox(self)
        self.bubble_margin_spin.setObjectName("BubbleMarginSpin")
        self.bubble_margin_spin.setAccessibleName(margin_label)
        self.bubble_margin_spin.setToolTip(self.tr(
            "Set the space between text and the bubble edge as a fraction of character size (0 to 1). The minimum margin is 4 pixels, even at 0."
        ))
        self.bubble_margin_spin.setRange(0, 1)
        self.bubble_margin_spin.setSingleStep(0.05)
        self.bubble_margin_spin.setKeyboardTracking(False)
        self.bubble_margin_spin.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.bubble_margin_spin.setValue(pcfg.bubble_margin_ratio)
        self.bubble_margin_spin.valueChanged.connect(
            self.on_bubble_margin_changed
        )
        self.bubble_margin_row = ConfigFormRow(
            margin_label,
            self.bubble_margin_spin,
            note=self.tr(
                "<p>Space kept between text ink and the bubble outline, as a fraction of the character size. It also applies to manual bubble wrapping and never drops below 4 pixels.</p>"
            ),
        )
        self.bubble_margin_row.setVisible(
            self.let_autolayout_checker.isChecked()
        )
        self.let_autolayout_checker.toggled.connect(
            self.bubble_margin_row.setVisible
        )
        ts_layout.addWidget(self.bubble_margin_row)

        self.consistent_dialogue_checker = ConfigCheckBox(
            self.tr("Consistent dialogue size")
        )
        self.consistent_dialogue_checker.setChecked(pcfg.consistent_dialogue_size)
        self.consistent_dialogue_checker.stateChanged.connect(
            self.on_consistent_dialogue_changed
        )
        self.consistent_dialogue_row = ConfigFormRow(
            "",
            self.consistent_dialogue_checker,
            note=self.tr(
                "<p>Automatic font sizing balances dialogue around the page or selection median. Short text can grow in roomy bubbles. Similar text in a shared bubble uses one common size.</p>"
            ),
        )
        self.consistent_dialogue_row.setVisible(
            self.let_autolayout_checker.isChecked()
        )
        self.let_autolayout_checker.toggled.connect(
            self.consistent_dialogue_row.setVisible
        )
        ts_layout.addWidget(self.consistent_dialogue_row)

        self.stroke_auto_follow_checker = ConfigCheckBox(
            self.tr("Stroke color follows text color on creation")
        )
        self.stroke_auto_follow_checker.stateChanged.connect(
            self.on_stroke_auto_follow_changed
        )
        ts_layout.addWidget(
            ConfigFormRow(
                "",
                self.stroke_auto_follow_checker,
                note=self.tr("<p>When you add a stroke to a text block, its color starts as the <b>inverse</b> of the block's font color (black text gets a white stroke, white text gets a black stroke). After that the stroke color is a manual value and no longer follows later font-color changes. Disable to start new strokes with the default black.</p>"),
            )
        )

        # Text Format Presets section — values offered in the font format panel dropdowns
        ts_layout = _section_body(ts_root, self.tr("Text Format Presets"))

        preset_hint = ConfigTextLabel(
            self.tr("Comma-separated values — used in font format panel dropdowns."),
            CONFIG_FONTSIZE_CONTENT - 3,
        )
        preset_hint.setContentsMargins(16, 0, 16, 4)
        ts_layout.addWidget(preset_hint)

        _make_preset_row(self.tr("Font Size:"), "font_size_presets", ts_layout)
        _make_preset_row(
            self.tr("Line Spacing:"), "line_spacing_presets", ts_layout
        )
        _make_preset_row(
            self.tr("Letter Spacing:"), "letter_spacing_presets", ts_layout
        )
        _make_preset_row(self.tr("Opacity:"), "opacity_presets", ts_layout)

        # Quick Symbol palette — its own section: the character list has
        # nothing to do with the dropdown presets above.
        ts_layout = _section_body(ts_root, self.tr("Quick Symbol Palette"))

        self.quick_insert_characters_edit = ConfigLineEdit()
        self.quick_insert_characters_edit.setText(pcfg.quick_insert_characters)
        self.quick_insert_characters_edit.setFixedWidth(CONFIG_COMBOBOX_LONG)
        self.quick_insert_characters_edit.textChanged.connect(
            self.on_quick_insert_characters_changed
        )
        ts_layout.addWidget(
            ConfigFormRow(
                self.tr("Quick insert characters"),
                self.quick_insert_characters_edit,
                note=self.tr("<p>Characters offered in the <b>Quick Symbol</b> palette's custom section. Insert them with the quick-symbol shortcut while editing text.</p>"),
            )
        )

        # Soft keyboard trigger scope — source-only by default (OCR review
        # missing-char fixes happen on the source side)
        self.symbol_kb_source_only_checker = ConfigCheckBox(
            self.tr("Source box only")
        )
        self.symbol_kb_source_only_checker.setChecked(
            pcfg.symbol_keyboard_source_only
        )
        self.symbol_kb_source_only_checker.toggled.connect(
            self.on_symbol_kb_source_only_changed
        )
        ts_layout.addWidget(
            ConfigFormRow(
                self.tr("Soft keyboard trigger scope"),
                self.symbol_kb_source_only_checker,
                note=self.tr("<p>When <b>Soft Keyboard</b> is enabled (text panel rail), it pops up on focusing a text box. Checked = source box only; unchecked = both source and translation boxes.</p>"),
            )
        )

        # Vertical Text section — vertical-only typography controls
        ts_layout = _section_body(ts_root, self.tr("Vertical Text"))

        # Punctuation Position
        self.punctuation_position_combo = ConfigComboBox(fix_size=False)
        self.punctuation_position_combo.addItems(
            [self.tr("Centered (Traditional Chinese / Japanese)"), self.tr("Edge-aligned (Simplified Chinese)")]
        )
        self.punctuation_position_combo.setCurrentIndex(pcfg.punctuation_position)
        self.punctuation_position_combo.setFixedWidth(CONFIG_COMBOBOX_LONG)
        self.punctuation_position_combo.currentIndexChanged.connect(
            self.on_punctuation_position_changed
        )
        ts_layout.addWidget(
            ConfigFormRow(
                self.tr("Punctuation Position"),
                self.punctuation_position_combo,
                note=self.tr("<p>Choose punctuation alignment:</p><p><b>Centered</b> — traditional CJK style (Traditional Chinese / Japanese)<br/><b>Edge-aligned</b> — modern style (Simplified Chinese)</p>"),
                anim="punctuation_position",
            )
        )

        # Compact punctuation spacing in vertical text
        self.compact_punctuation_checker = ConfigCheckBox(
            self.tr("Compact punctuation spacing")
        )
        self.compact_punctuation_checker.setChecked(
            pcfg.compact_vertical_punctuation_spacing
        )
        self.compact_punctuation_checker.toggled.connect(
            self.on_compact_punctuation_changed
        )
        ts_layout.addWidget(
            ConfigFormRow(
                "",
                self.compact_punctuation_checker,
                note=self.tr("<p>Remove extra spacing around punctuation in <b>vertical</b> text.</p>"),
                anim="punct_spacing",
            )
        )

        # Half-width Japanese corner brackets (「」『』) in vertical mode
        self.halfwidth_corner_bracket_checker = ConfigCheckBox(
            self.tr("Compact 「」『』 in vertical text (half-width style)")
        )
        self.halfwidth_corner_bracket_checker.setChecked(
            pcfg.halfwidth_jp_corner_brackets
        )
        self.halfwidth_corner_bracket_checker.stateChanged.connect(
            self.on_halfwidth_corner_bracket_changed
        )
        ts_layout.addWidget(
            ConfigFormRow(
                "",
                self.halfwidth_corner_bracket_checker,
                note=self.tr("<p>When enabled, 「」『』 <b>corner brackets</b> in <b>vertical</b> text use half-width compact layout, matching narrow half-width punctuation width instead of full-width CJK character width. Use the sub-option below to also apply the effect to <b>horizontal</b> text.</p>"),
                anim="bracket_halfwidth",
            )
        )

        # Sub-option: also apply in horizontal text
        self.halfwidth_horizontal_checker = ConfigCheckBox(
            self.tr("Also apply in horizontal text")
        )
        self.halfwidth_horizontal_checker.setChecked(
            pcfg.halfwidth_jp_corner_brackets_horizontal
        )
        self.halfwidth_horizontal_checker.setEnabled(
            pcfg.halfwidth_jp_corner_brackets
        )
        self.halfwidth_horizontal_checker.setVisible(
            pcfg.halfwidth_jp_corner_brackets
        )
        self.halfwidth_horizontal_checker.stateChanged.connect(
            self.on_halfwidth_corner_bracket_horizontal_changed
        )
        # Child row: 24px hierarchy indent on top of ConfigFormRow's control
        # column (16 margin + 110 label + 8 spacing = 134), so the checkbox
        # lines up with the parent's control. Same idiom as the Interface
        # page's "also fit when switching pages" sub-option.
        self._halfwidth_horizontal_sublock = ConfigFormRow(
            "", self.halfwidth_horizontal_checker
        )
        self._halfwidth_horizontal_sublock.setVisible(
            pcfg.halfwidth_jp_corner_brackets
        )
        halfwidth_horizontal_wrapper = ConfigFlatContainer()
        hw_layout = QVBoxLayout(halfwidth_horizontal_wrapper)
        hw_layout.setContentsMargins(24, 0, 0, 0)
        hw_layout.addWidget(self._halfwidth_horizontal_sublock)
        self._halfwidth_horizontal_sublock_wrapper = halfwidth_horizontal_wrapper
        halfwidth_horizontal_wrapper.setVisible(
            pcfg.halfwidth_jp_corner_brackets
        )
        ts_layout.addWidget(halfwidth_horizontal_wrapper)

        # Automatic Tate-chu-yoko (pipeline formatting pass)
        self.auto_tate_chu_yoko_checker = ConfigCheckBox(
            self.tr("Automatic Tate-chu-yoko")
        )
        self.auto_tate_chu_yoko_checker.setChecked(
            pcfg.auto_tate_chu_yoko.enabled
        )
        self.auto_tate_chu_yoko_checker.toggled.connect(
            self.on_auto_tate_chu_yoko_changed
        )
        self.auto_tate_chu_yoko_apply_btn = QPushButton(
            self.tr("Apply"), parent=self
        )
        self.auto_tate_chu_yoko_apply_btn.setObjectName("ConfigButton")
        self.auto_tate_chu_yoko_apply_btn.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.auto_tate_chu_yoko_apply_btn.clicked.connect(
            self.on_apply_auto_tate_chu_yoko_clicked
        )
        auto_tcy_row = ConfigFlatContainer()
        auto_tcy_row_layout = QHBoxLayout(auto_tcy_row)
        auto_tcy_row_layout.setContentsMargins(0, 0, 0, 0)
        auto_tcy_row_layout.setSpacing(8)
        auto_tcy_row_layout.addWidget(self.auto_tate_chu_yoko_checker)
        auto_tcy_row_layout.addWidget(self.auto_tate_chu_yoko_apply_btn)
        auto_tcy_row_layout.addStretch()
        ts_layout.addWidget(
            ConfigFormRow(
                "",
                auto_tcy_row,
                note=self.tr("<p>Automatically combine matching character runs into one upright horizontal unit in <b>vertical</b> text. Applied to translated results after each run, or to the whole project via <b>Apply</b>.</p>"),
                anim="tcy",
            )
        )

        # Sub-options: what may participate in an automatic run
        self.auto_tate_chu_yoko_max_length = NoArrowsSpinBox()
        self.auto_tate_chu_yoko_max_length.setRange(1, 99)
        self.auto_tate_chu_yoko_max_length.setValue(
            pcfg.auto_tate_chu_yoko.max_length
        )
        self.auto_tate_chu_yoko_max_length.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.auto_tate_chu_yoko_max_length.valueChanged.connect(
            self.on_auto_tate_chu_yoko_max_length_changed
        )
        self.auto_tate_chu_yoko_numbers = ConfigCheckBox(
            self.tr("Numbers")
        )
        self.auto_tate_chu_yoko_numbers.setChecked(
            pcfg.auto_tate_chu_yoko.include_numbers
        )
        self.auto_tate_chu_yoko_numbers.toggled.connect(
            self.on_auto_tate_chu_yoko_numbers_changed
        )
        self.auto_tate_chu_yoko_letters = ConfigCheckBox(
            self.tr("Letters")
        )
        self.auto_tate_chu_yoko_letters.setChecked(
            pcfg.auto_tate_chu_yoko.include_letters
        )
        self.auto_tate_chu_yoko_letters.toggled.connect(
            self.on_auto_tate_chu_yoko_letters_changed
        )
        self.auto_tate_chu_yoko_additional_chars = ConfigLineEdit()
        self.auto_tate_chu_yoko_additional_chars.setText(
            pcfg.auto_tate_chu_yoko.additional_chars
        )
        self.auto_tate_chu_yoko_additional_chars.setFixedWidth(
            CONFIG_COMBOBOX_SHORT
        )
        self.auto_tate_chu_yoko_additional_chars.textChanged.connect(
            self.on_auto_tate_chu_yoko_additional_chars_changed
        )

        auto_tcy_category_row = ConfigFlatContainer()
        auto_tcy_category_layout = QHBoxLayout(auto_tcy_category_row)
        auto_tcy_category_layout.setContentsMargins(0, 0, 0, 0)
        auto_tcy_category_layout.setSpacing(16)
        auto_tcy_category_layout.addWidget(self.auto_tate_chu_yoko_numbers)
        auto_tcy_category_layout.addWidget(self.auto_tate_chu_yoko_letters)
        auto_tcy_category_layout.addStretch()

        self.auto_tcy_options_widget = ConfigFlatContainer()
        auto_tcy_options_layout = QVBoxLayout(self.auto_tcy_options_widget)
        auto_tcy_options_layout.setContentsMargins(24, 0, 0, 0)
        auto_tcy_options_layout.setSpacing(4)
        auto_tcy_options_layout.addWidget(
            ConfigFormRow(
                self.tr("Maximum Run Length"),
                self.auto_tate_chu_yoko_max_length,
            )
        )
        auto_tcy_options_layout.addWidget(
            ConfigFormRow(
                self.tr("Character Sets"),
                auto_tcy_category_row,
            )
        )
        auto_tcy_options_layout.addWidget(
            ConfigFormRow(
                self.tr("Additional Characters"),
                self.auto_tate_chu_yoko_additional_chars,
            )
        )
        self.auto_tcy_options_widget.setVisible(
            pcfg.auto_tate_chu_yoko.enabled
        )
        self.auto_tate_chu_yoko_apply_btn.setVisible(
            pcfg.auto_tate_chu_yoko.enabled
        )
        ts_layout.addWidget(self.auto_tcy_options_widget)

        self.typesetting_block = generalConfigPanel.addGroupedBlock(
            label_typesetting, ts_widget, object_name="GroupGeneral"
        )

        # === Save controls moved into Project group above ===

        # === General: Interface (canvas behavior + appearance) ===
        interface_widget = ConfigFlatContainer()
        interface_layout = QVBoxLayout(interface_widget)
        interface_layout.setContentsMargins(0, 0, 0, 0)
        interface_layout.setSpacing(SPACE_4)
        interface_root = interface_layout

        # Appearance section — UI animation smoothness
        interface_layout = _section_body(interface_root, self.tr("Appearance"))

        self.theme_combo = ConfigComboBox(scrollWidget=self)
        self.theme_combo.setFixedWidth(CONFIG_COMBOBOX_MIDEAN)
        self.theme_combo.addItems(
            [
                self.tr("Neutral Gray (Antheia)"),
                self.tr("Classic Blue-Gray (EVA)"),
            ]
        )
        self.theme_combo.setCurrentIndex(self._theme_family_index())
        self.theme_combo.activated.connect(self._on_theme_changed)
        interface_layout.addWidget(
            ConfigFormRow(
                self.tr("UI Theme"),
                self.theme_combo,
                note=self.tr("<p>Switch the built-in light/dark color pair. Both pairs stay available and the choice is saved to <b>config.json</b>.</p>"),
            )
        )

        self.anim_combo = ConfigComboBox(scrollWidget=self)
        self.anim_combo.setFixedWidth(CONFIG_COMBOBOX_MIDEAN)
        self.anim_combo.addItems(
            [
                self.tr("Auto (match display)"),
                "60 FPS",
                "30 FPS",
                self.tr("Off (no animation)"),
            ]
        )
        self.anim_combo.activated.connect(self._on_anim_mode_changed)
        interface_layout.addWidget(
            ConfigFormRow(
                self.tr("Animation"),
                self.anim_combo,
                note=self.tr("<p>Controls UI transition smoothness:</p><p><b>Auto</b> — matches display refresh rate<br/><b>Specific FPS</b> — cap GPU usage<br/><b>Off</b> — disables all animations</p>"),
            )
        )

        # Canvas section — canvas viewing & editing behaviors
        interface_layout = _section_body(interface_root, self.tr("Canvas"))

        self.fit_window_checker = ConfigCheckBox(
            self.tr("Fit image to window when opening")
        )
        self.fit_window_checker.stateChanged.connect(self.on_fit_window_changed)
        interface_layout.addWidget(
            ConfigFormRow(
                "",
                self.fit_window_checker,
                note=self.tr("<p>Automatically scale the image to fit the window when opening a project. Avoids <b>manual zooming</b> on every file open.</p>"),
            )
        )

        # Sub-option: also fit on page switch
        self.fit_window_page_checker = ConfigCheckBox(
            self.tr("Also fit when switching pages")
        )
        self.fit_window_page_checker.stateChanged.connect(
            self.on_fit_window_page_changed
        )
        self.fit_window_page_checker.setVisible(False)
        self._fit_page_sublock = ConfigFormRow("", self.fit_window_page_checker)
        self._fit_page_sublock.setVisible(False)
        # Same 24px hierarchy indent as the half-width bracket sub-option
        fit_sublock_wrapper = ConfigFlatContainer()
        fsl_layout = QVBoxLayout(fit_sublock_wrapper)
        fsl_layout.setContentsMargins(24, 0, 0, 0)
        fsl_layout.addWidget(self._fit_page_sublock)
        self._fit_page_sublock_wrapper = fit_sublock_wrapper
        interface_layout.addWidget(fit_sublock_wrapper)

        self.seq_badge_checker = ConfigCheckBox(
            self.tr("Sequence Badge")
        )
        self.seq_badge_checker.setChecked(pcfg.show_seq_badge)
        self.seq_badge_checker.stateChanged.connect(self.on_seq_badge_changed)
        interface_layout.addWidget(
            ConfigFormRow(
                "",
                self.seq_badge_checker,
                note=self.tr("<p>Displays the block <b>sequence number</b> at the top-left corner of each text block on the canvas. Disable to avoid occlusion when working with small fonts.</p>"),
                anim="block_index",
            )
        )

        self.tag_badge_checker = ConfigCheckBox(
            self.tr("Tag Badge")
        )
        self.tag_badge_checker.setChecked(pcfg.show_tag_badge)
        self.tag_badge_checker.stateChanged.connect(self.on_tag_badge_changed)
        interface_layout.addWidget(
            ConfigFormRow(
                "",
                self.tag_badge_checker,
                note=self.tr("<p>Displays the <b>block tag</b> badge at the top-right corner of each text block on the canvas (e.g. blocks flagged with low OCR confidence).</p>"),
                anim="tag_badge",
            )
        )

        self.clip_overflow_checker = ConfigCheckBox(
            self.tr("Overflow Clip")
        )
        self.clip_overflow_checker.setChecked(pcfg.clip_text_overflow)
        self.clip_overflow_checker.stateChanged.connect(self.on_clip_overflow_changed)
        interface_layout.addWidget(
            ConfigFormRow(
                "",
                self.clip_overflow_checker,
                note=self.tr("<p>When translation text exceeds the block boundary, <b>clip it</b> instead of enlarging the block. A <b>yellow border</b> indicates clipping. Drag a corner handle to resize and un-clip.</p>"),
                anim="clip_text",
            )
        )

        self.drag_decorations_checker = ConfigCheckBox(
            self.tr("Show decorations while resizing")
        )
        self.drag_decorations_checker.setChecked(pcfg.show_decorations_during_drag)
        self.drag_decorations_checker.toggled.connect(
            self._on_decorations_during_drag_changed
        )
        interface_layout.addWidget(
            ConfigFormRow(
                "",
                self.drag_decorations_checker,
                note=self.tr("<p>When checked, <b>text stroke and shadow</b> remain visible while dragging or resizing a text block. Uncheck for maximum frame rate during resize.</p>"),
            )
        )

        # ── Undo limit ─────────────────────────────────────────
        self.undo_limit_spin = NoArrowsSpinBox()
        self.undo_limit_spin.setRange(0, 500)
        self.undo_limit_spin.setValue(pcfg.undo_steps_limit)
        self.undo_limit_spin.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.undo_limit_spin.valueChanged.connect(
            lambda v: setattr(pcfg, "undo_steps_limit", v)
        )
        interface_layout.addWidget(
            ConfigFormRow(
                self.tr("Undo Steps Limit"),
                self.undo_limit_spin,
                note=self.tr("<p>Maximum number of undo steps kept per page. <b>0</b> means unlimited. Applies to both the text and drawing histories; the oldest steps are dropped first once the limit is reached. Changing the limit applies right away if the history is empty, otherwise after the next page switch.</p>"),
            )
        )

        # ── Region re-detect (canvas drag gesture) ─────────────
        # 「区域再检测」用的检测器：与管线检测器解耦——该工具的立足点正是"换一个
        # 检测器在小裁剪里重跑"，所以不能跟着底部栏的管线选择器走。
        self.redetect_detector_combo = ConfigComboBox(scrollWidget=self)
        self.redetect_detector_combo.setFixedWidth(CONFIG_COMBOBOX_MIDEAN)
        redetect_detectors = list(GET_VALID_TEXTDETECTORS())
        self.redetect_detector_combo.addItems(redetect_detectors)
        if pcfg.region_redetect_detector in redetect_detectors:
            self.redetect_detector_combo.setCurrentText(
                pcfg.region_redetect_detector
            )
        self.redetect_detector_combo.activated.connect(
            self.on_redetect_detector_changed
        )
        interface_layout.addWidget(
            ConfigFormRow(
                self.tr("Region Re-detect Detector"),
                self.redetect_detector_combo,
                note=self.tr("<p>Detector used by the bottom-bar <b>region re-detect</b> tool: drag a box on the canvas and detection + OCR run inside it only. Its point is to run a <b>different</b> detector than the pipeline's, so it is not tied to the bottom-bar selector.</p><p><b>PP-OCRv6</b> is the recommended value: a small crop is fed at native resolution, which makes it noticeably finer at catching text a whole-page pass misses.</p>"),
            )
        )

        # Device for the re-detect detector. Default CPU: an ONNX Runtime CUDA
        # session for this one-off workload costs ~835 MB of host memory that
        # unload does not give back, while CPU costs ~90-135 MB and is only
        # ~20 ms slower per gesture (measured, see ui/region_redetect.py).
        self.redetect_device_combo = ConfigComboBox(scrollWidget=self)
        self.redetect_device_combo.setFixedWidth(CONFIG_COMBOBOX_MIDEAN)
        self.redetect_device_combo.addItems(["CPU", "GPU"])
        self.redetect_device_combo.setCurrentIndex(
            0 if str(pcfg.region_redetect_device).lower() != "cuda" else 1
        )
        self.redetect_device_combo.activated.connect(
            self.on_redetect_device_changed
        )
        interface_layout.addWidget(
            ConfigFormRow(
                self.tr("Region Re-detect Device"),
                self.redetect_device_combo,
                note=self.tr("<p>Device the region re-detect detector runs on. <b>CPU</b> is the default: this workload is one small crop at a time, and a GPU (CUDA) session costs several hundred MB of memory that cannot be reclaimed afterwards, for only ~20 ms less per gesture.</p><p>Pick <b>GPU</b> only if the CPU feels too slow.</p>"),
            )
        )

        # ── Original Compare ───────────────────────────────────
        interface_layout = _section_body(
            interface_root, self.tr("Original Compare")
        )
        self.orig_opacity_toggle_spin = NoArrowsSpinBox()
        self.orig_opacity_toggle_spin.setRange(0, 99)
        self.orig_opacity_toggle_spin.setValue(pcfg.original_transparency_preset)
        self.orig_opacity_toggle_spin.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.orig_opacity_toggle_spin.valueChanged.connect(
            lambda v: setattr(pcfg, "original_transparency_preset", v)
        )
        interface_layout.addWidget(
            ConfigFormRow(
                self.tr("Original Compare Preset"),
                self.orig_opacity_toggle_spin,
                note=self.tr("<p>Background opacity level when using the <b>Original Compare</b> shortcut. Lower values show more of the original image beneath the translation.</p>"),
            )
        )

        self.interface_block = generalConfigPanel.addGroupedBlock(
            label_interface, interface_widget, object_name="GroupGeneral"
        )

        # === General: Shortcuts ===
        # Flat page (page stack provides the scroll area), same pattern as
        # LLMProfileListWidget. Edits save and re-bind shortcuts live.
        self.shortcuts_editor = ShortcutEditor()
        self.shortcuts_editor.shortcut_changed.connect(self._on_shortcuts_edited)
        self._add_page(self.shortcuts_editor)

        # === General: Quick Menus ===
        # Multi-menu drag-config editor; edits save pcfg.pie_menus live.
        # Page will host both pie (ring) and vertical-list styles.
        from .pie_menu_editor import PieMenuEditor
        self.quick_menus_editor = PieMenuEditor()
        self._add_page(self.quick_menus_editor)

        # === App (Updates + Config Import/Export) ===
        label_app = self.tr("App")
        config_mgmt_widget = ConfigFlatContainer()
        config_mgmt_layout = QVBoxLayout(config_mgmt_widget)
        config_mgmt_layout.setContentsMargins(0, 0, 0, 0)
        config_mgmt_layout.setSpacing(SPACE_4)
        config_mgmt_root = config_mgmt_layout

        # Updates section (moved from Project)
        config_mgmt_layout = _section_body(config_mgmt_root, self.tr("Updates"))

        self.check_update_on_startup_checker = ConfigCheckBox(
            self.tr("Check update on startup")
        )
        self.check_update_on_startup_checker.stateChanged.connect(
            self.on_check_update_onstartup_changed
        )
        config_mgmt_layout.addWidget(
            ConfigFormRow(
                "",
                self.check_update_on_startup_checker,
                note=self.tr(
                    "<p>Automatically check for a newer release when the application starts. You will only be notified when a new version is available.</p>"
                ),
            )
        )

        # Update status row: Check update button + current/latest version labels
        update_status_widget = ConfigFlatContainer()
        update_status_widget.setObjectName("ConfigInlineRow")
        update_status_layout = QHBoxLayout(update_status_widget)
        update_status_layout.setContentsMargins(0, 0, 0, 0)
        update_status_layout.setSpacing(12)
        update_status_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.check_update_btn = QPushButton(self.tr("Check update"))
        self.check_update_btn.setObjectName("ConfigButton")
        self.check_update_btn.clicked.connect(self.check_update)
        update_status_layout.addWidget(self.check_update_btn)

        self.current_version_label = ConfigTextLabel(
            self.tr("Current version: ") + APP_VERSION,
            CONFIG_FONTSIZE_CONTENT,
        )
        update_status_layout.addWidget(self.current_version_label)

        self.latest_version_label = ConfigTextLabel(
            self.tr("Latest version: ") + self.tr("Not checked"),
            CONFIG_FONTSIZE_CONTENT,
        )
        update_status_layout.addWidget(self.latest_version_label)
        update_status_layout.addStretch()
        config_mgmt_layout.addWidget(
            ConfigFormRow(
                self.tr("Update status:"),
                update_status_widget,
                note=self.tr("<p>Manually trigger a version check and view the current and latest release numbers.</p>"),
            )
        )

        # Commit-based update check (developer channel) with risk notice
        self.check_commit_btn = QPushButton(self.tr("Check commit updates"))
        self.check_commit_btn.setObjectName("ConfigButton")
        self.check_commit_btn.clicked.connect(self.check_commit_update)
        # No ``?`` note here: the always-visible warning line below says the
        # same thing, and repeating it behind a tooltip only hides it.
        config_mgmt_layout.addWidget(
            ConfigFormRow(
                self.tr("Developer channel:"),
                self.check_commit_btn,
            )
        )

        commit_risk = QLabel(
            "⚠ "
            + self.tr(
                "Updates from the latest commit are unverified developer changes and are not guaranteed to work on every device."
            )
        )
        commit_risk.setWordWrap(True)
        from ui.misc import get_theme_color

        commit_risk.setStyleSheet(
            f"color: {get_theme_color(key='@warningColor').name()}; font-size: 12px;"
        )
        risk_row = ConfigFormRow("", commit_risk)
        risk_wrapper = ConfigFlatContainer()
        risk_layout = QVBoxLayout(risk_wrapper)
        risk_layout.setContentsMargins(24, 0, 0, 0)
        risk_layout.addWidget(risk_row)
        config_mgmt_layout.addWidget(risk_wrapper)

        # External editor section — the canvas inpaint tool launches this
        # executable to touch up a repair by hand.
        config_mgmt_layout = _section_body(
            config_mgmt_root, self.tr("External Editor")
        )

        self.ps_path_edit = ConfigLineEdit()
        self.ps_path_edit.setText(pcfg.drawpanel.photoshop_path)
        self.ps_path_edit.setPlaceholderText(
            self.tr("Photoshop.exe path (leave empty to auto-detect)")
        )
        self.ps_path_edit.editingFinished.connect(self.on_ps_path_changed)
        ps_browse_btn = QPushButton(self.tr("Browse…"))
        ps_browse_btn.setObjectName("ConfigButton")
        ps_browse_btn.clicked.connect(self.on_ps_browse)
        # 两行布局：标签「Photoshop 路径」超出一行式表单的固定标签宽，
        # 且完整安装路径也吃行内余量——标签行（含 ? 说明）+ 整宽输入行
        ps_block = ConfigFlatContainer()
        ps_v = QVBoxLayout(ps_block)
        ps_v.setContentsMargins(16, 4, 16, 4)
        ps_v.setSpacing(4)
        ps_head = QHBoxLayout()
        ps_head.setContentsMargins(0, 0, 0, 0)
        ps_head.setSpacing(6)
        ps_head.addWidget(QLabel(self.tr("Photoshop Path")))
        ps_head.addStretch()
        ps_head.addWidget(_make_note_btn(self.tr("<p>Path to <b>Photoshop.exe</b> for editing inpainted images externally. If empty, the application will attempt to locate Photoshop via the Windows Registry automatically.</p>")))
        ps_v.addLayout(ps_head)
        ps_edit_row = QHBoxLayout()
        ps_edit_row.setContentsMargins(0, 0, 0, 0)
        ps_edit_row.setSpacing(6)
        ps_edit_row.addWidget(self.ps_path_edit, 1)
        ps_edit_row.addWidget(ps_browse_btn)
        ps_v.addLayout(ps_edit_row)
        config_mgmt_layout.addWidget(ps_block)

        # Workbench prompts section — the glossary/story workbench runs on AI,
        # so its costly actions can ask for confirmation first. (The workbench
        # page next door in the nav holds its batch-task parameters instead;
        # this card is titled "Prompts" so the two do not read as duplicates.)
        config_mgmt_layout = _section_body(
            config_mgmt_root, self.tr("Workbench Prompts")
        )

        self.confirm_costly_checker = ConfigCheckBox(
            self.tr("Confirm Costly Workbench Actions")
        )
        self.confirm_costly_checker.setToolTip(
            self.tr(
                "Ask for confirmation before workbench actions that call the AI (e.g. Prepare for translation)."
            )
        )
        self.confirm_costly_checker.setChecked(bool(pcfg.workbench_confirm_costly))
        self.confirm_costly_checker.toggled.connect(
            lambda checked: setattr(pcfg, "workbench_confirm_costly", checked)
        )
        config_mgmt_layout.addWidget(ConfigFormRow("", self.confirm_costly_checker))

        # Import / Export section — one card: both directions of the same
        # thing (a .json copy of the settings), and the export-only exclusion
        # toggle only makes sense next to them.
        config_mgmt_layout = _section_body(
            config_mgmt_root, self.tr("Import / Export")
        )

        self.export_exclude_keys = ConfigCheckBox(
            self.tr("Exclude API keys when exporting")
        )
        self.export_exclude_keys.setChecked(True)
        config_mgmt_layout.addWidget(
            ConfigFormRow(
                "",
                self.export_exclude_keys,
                note=self.tr(
                    "<p>API profiles will be exported without <b>api_key</b> and <b>proxy</b> fields. Structure and all other settings remain intact. Uncheck to include credentials (not recommended for sharing).</p>"
                ),
            )
        )

        export_btn = QPushButton(self.tr("Export Config..."))
        export_btn.setObjectName("ConfigButton")
        export_btn.clicked.connect(self.on_export_config)
        config_mgmt_layout.addWidget(
            ConfigFormRow(
                self.tr("Export file:"),
                export_btn,
                note=self.tr(
                    "<p>Save current settings to a <b>.json</b> file. Useful for backups or transferring configurations between machines.</p>"
                ),
            )
        )

        import_btn = QPushButton(self.tr("Import Config..."))
        import_btn.setObjectName("ConfigButton")
        import_btn.clicked.connect(self.on_import_config)
        config_mgmt_layout.addWidget(
            ConfigFormRow(
                self.tr("Import file:"),
                import_btn,
                note=self.tr(
                    "<p>Load settings from a previously exported <b>.json</b> file. A compatibility summary will be shown before applying.</p>"
                ),
            )
        )

        # Note animations section — regenerate the ? popup demo WebPs
        # (scripts/gen_help_anim.py) on this machine. Rendering runs in a
        # QProcess child: Qt forbids touching QWidget from a worker thread.
        # 双轨：仓库跟踪的 config/help_anims/ 是固化默认，按钮产物写本机
        # 覆盖层 config/help_anims_local/（_help_anim_path 展示优先），清除
        # 按钮删覆盖层即回退默认。
        config_mgmt_layout = _section_body(
            config_mgmt_root, self.tr("Note Animations")
        )

        anim_row_widget = ConfigFlatContainer()
        anim_row_widget.setObjectName("ConfigInlineRow")
        anim_row_layout = QHBoxLayout(anim_row_widget)
        anim_row_layout.setContentsMargins(0, 0, 0, 0)
        anim_row_layout.setSpacing(12)
        anim_row_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.regen_help_anim_btn = QPushButton(
            self.tr("Regenerate demo animations")
        )
        self.regen_help_anim_btn.setObjectName("ConfigButton")
        self.regen_help_anim_btn.clicked.connect(self.on_regen_help_anim)
        anim_row_layout.addWidget(self.regen_help_anim_btn)

        self.restore_help_anim_btn = QPushButton(
            self.tr("Restore default animations")
        )
        self.restore_help_anim_btn.setObjectName("ConfigButton")
        self.restore_help_anim_btn.clicked.connect(self.on_restore_help_anim)
        anim_row_layout.addWidget(self.restore_help_anim_btn)

        self.regen_help_anim_status = ConfigTextLabel("", CONFIG_FONTSIZE_CONTENT)
        anim_row_layout.addWidget(self.regen_help_anim_status)
        anim_row_layout.addStretch()

        config_mgmt_layout.addWidget(
            ConfigFormRow(
                self.tr("Note animations:"),
                anim_row_widget,
                note=self.tr(
                    "<p>The popup demo animations are rendered with the screen scaling and system fonts of the machine that generated them. The repository ships default animations for distribution; regenerating writes a local override that takes priority for display, and the restore button deletes the override to fall back to the defaults.</p>"
                ),
            )
        )
        self._refresh_help_anim_status()

        self.config_mgmt_block = generalConfigPanel.addGroupedBlock(
            label_app, config_mgmt_widget, object_name="GroupGeneral"
        )

        # === Workbench settings page ===
        # 工作台的批量任务参数（目前只剩批量合并的误聚阈值）。2026-09-18 建时
        # 为"临时页"，原打算排版定案后并入既有页面；2026-09-21 用户拍板不当
        # 临时页、直接作为正式页「工作台」保留（导航 key 仍是 workbench_temp）。
        # 2026-09-26：批量框扩张退役，其「默认扩张量」数值项随之删除。
        self.workbench_settings_group = PanelGroupBox(self.tr("Workbench"))
        self.workbench_settings_group.setProperty("cfgPage", True)
        self.workbench_settings_group.setObjectName("GroupWorkbenchSettings")
        workbench_vlayout = self.workbench_settings_group.contentLayout()
        workbench_vlayout.setContentsMargins(*GROUPBOX_CONTENT_MARGINS)
        workbench_vlayout.setSpacing(8)
        workbench_root = workbench_vlayout

        workbench_vlayout = _section_body(workbench_root, self.tr("Batch Tasks"))

        self.merge_oversize_spin = NoArrowsSpinBox()
        self.merge_oversize_spin.setRange(10, 100)
        self.merge_oversize_spin.setSuffix("%")
        self.merge_oversize_spin.setValue(
            int(round(pcfg.workbench_merge_oversize_ratio * 100))
        )
        self.merge_oversize_spin.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.merge_oversize_spin.valueChanged.connect(
            lambda v: setattr(pcfg, "workbench_merge_oversize_ratio", v / 100.0)
        )
        workbench_vlayout.addWidget(
            ConfigFormRow(
                self.tr("False grouping threshold"),
                self.merge_oversize_spin,
                note=self.tr("<p>Groups covering more than this share of the page start unchecked in <b>Merge adjacent blocks</b>.</p>"),
            )
        )

        self._add_page(self.workbench_settings_group)

        # === Navigation rail (card style; was an upstream-style tree) ===
        self.configNav = ConfigNavRail()
        self.configNav.section_pressed.connect(self._on_nav_section_pressed)

        # Build the two group cards with their items
        module_header = self.configNav.addHeader(self.tr("Modules"))
        # Label matches the page's own group title (``PanelGroupBox``), so the
        # nav entry and the heading the user lands on say the same thing.
        self.configNav.addSection(module_header, self.tr("Models"), "models", self.models_group)
        self.configNav.addSection(module_header, self.tr("Pipeline"), "pipeline", self.pipeline_page)
        self.configNav.addSection(module_header, self.tr("LLM Profile"), "llm_profile", self.llm_profiles_panel)

        general_header = self.configNav.addHeader(self.tr("General"))
        self.configNav.addSection(general_header, label_project, "project", self.project_block.section_widget)
        self.configNav.addSection(general_header, label_typesetting, "typesetting", self.typesetting_block.section_widget)
        self.configNav.addSection(general_header, label_interface, "interface", self.interface_block.section_widget)
        self.configNav.addSection(general_header, label_shortcuts, "shortcuts", self.shortcuts_editor)
        label_quick_menus = self.tr("Quick Menus")
        self.configNav.addSection(
            general_header, label_quick_menus, "quick_menus", self.quick_menus_editor
        )
        self.configNav.addSection(
            general_header, label_app, "config_mgmt",
            self.config_mgmt_block.section_widget,
        )
        # 正式页（2026-09-21 去「临时」字样）：工作台的批量任务参数
        self.configNav.addSection(
            general_header, self.tr("Workbench"), "workbench_temp",
            self.workbench_settings_group,
        )

        # Map: section_key -> widget for page switching
        self._nav_section_to_widget = {
            "models": self.models_group,
            "pipeline": self.pipeline_page,
            "llm_profile": self.llm_profiles_panel,
            "project": self.project_block.section_widget,
            "typesetting": self.typesetting_block.section_widget,
            "interface": self.interface_block.section_widget,
            "shortcuts": self.shortcuts_editor,
            "quick_menus": self.quick_menus_editor,
            "config_mgmt": self.config_mgmt_block.section_widget,
            "workbench_temp": self.workbench_settings_group,
        }

        # Select first section by default
        self.configNav.setCurrentSection("models")

        # Layout: fixed horizontal layout with nav rail | page stack
        main_layout = QHBoxLayout(self)
        main_layout.setSpacing(2)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(self.configNav)
        main_layout.addWidget(self.pageStack, 1)

        # Esc closes the settings window
        esc_shortcut = QShortcut(Qt.Key.Key_Escape, self)
        esc_shortcut.activated.connect(self._close_via_esc)

    def on_load_model_changed(self):
        pcfg.module.load_model_on_demand = self.load_model_checker.isChecked()

    def on_runcache_changed(self):
        pcfg.module.empty_runcache = self.empty_runcache_checker.isChecked()

    def on_fit_window_changed(self):
        checked = self.fit_window_checker.isChecked()
        pcfg.open_image_fit_window = checked
        self.fit_window_page_checker.setVisible(checked)
        self.fit_window_page_checker.setEnabled(checked)
        self._fit_page_sublock.setVisible(checked)
        self._fit_page_sublock_wrapper.setVisible(checked)

    def on_fit_window_page_changed(self):
        pcfg.fit_window_on_page_switch = self.fit_window_page_checker.isChecked()

    def on_seq_badge_changed(self):
        pcfg.show_seq_badge = self.seq_badge_checker.isChecked()
        self.seq_badge_changed.emit()

    def on_tag_badge_changed(self):
        pcfg.show_tag_badge = self.tag_badge_checker.isChecked()
        self.tag_badge_changed.emit()

    def on_clip_overflow_changed(self):
        pcfg.clip_text_overflow = self.clip_overflow_checker.isChecked()
        self.clip_overflow_changed.emit()

    def on_ps_path_changed(self):
        pcfg.drawpanel.photoshop_path = self.ps_path_edit.text()

    def on_ps_browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Select Photoshop Executable"),
            self.ps_path_edit.text() or "",
            self.tr("Executables (*.exe);;All Files (*)"),
        )
        if path:
            self.ps_path_edit.setText(path)
            pcfg.drawpanel.photoshop_path = path

    def on_export_config(self):
        """Export current configuration to a JSON file."""
        from pathlib import Path

        exclude_keys = self.export_exclude_keys.isChecked()
        ddir = osp.dirname(pcfg.text_styles_path)
        savep = QFileDialog.getSaveFileName(
            self, self.tr("Export Config"), ddir, None, "(.json)"
        )
        if not isinstance(savep, str):
            savep = savep[0]
        if savep == "":
            return
        suffix = Path(savep).suffix
        if suffix != ".json":
            if suffix == "":
                savep = savep + ".json"
            else:
                savep = savep.replace(suffix, ".json")

        if export_config(savep, exclude_api_keys=exclude_keys):
            create_info_dialog(
                self.tr("Configuration exported to ") + savep, parent=self
            )
        else:
            # create_error_dialog 的第一个参数是**异常对象**（error_msg 缺省时才用它做正文），
            # 接受不了 parent（错误对话框是全局通道，见 utils/mainwindow 的 on_create_errdialog）。
            # 旧写法传的是字符串 + parent= ，两个参数都不对 → 槽里抛 TypeError，PyQt6 会让整个应用退出。
            create_error_dialog(RuntimeError(self.tr("Failed to export configuration")))

    def on_import_config(self):
        """Import configuration from a JSON file and merge into pcfg."""
        ddir = osp.dirname(pcfg.text_styles_path)
        p = QFileDialog.getOpenFileName(
            self, self.tr("Import Config"), ddir, None, "(.json)"
        )
        if not isinstance(p, str):
            p = p[0]
        if p == "":
            return

        result = import_config(p)
        if not result["success"]:
            # 同上：create_error_dialog 收异常对象、不收 parent
            create_error_dialog(RuntimeError(self.tr("Failed to import configuration")))
            return

        # Build summary message
        lines = []
        meta = result.get("export_meta", {})
        if meta.get("app_version"):
            lines.append(
                self.tr("Source version: {ver}").format(ver=meta["app_version"])
            )
        unknown = result.get("unknown_keys", [])
        missing = result.get("missing_keys", [])

        lines.append("")

        if not unknown and not missing:
            lines.append(
                self.tr("All settings imported successfully.")
            )
        else:
            lines.append(
                self.tr("Configuration imported ({n} items checked):")
                .format(n=len(unknown) + len(missing))
            )

        if unknown:
            lines.append(
                self.tr("⚠ {n} unknown setting(s) — from a newer version, will be skipped:")
                .format(n=len(unknown))
            )
            for k in unknown[:5]:
                lines.append(f"  \u2022 {k}")
            if len(unknown) > 5:
                lines.append(self.tr("  \u2026 and {n} more").format(n=len(unknown) - 5))

        if missing:
            lines.append(
                self.tr("\u2139 {n} setting(s) not in file \u2014 current values kept:")
                .format(n=len(missing))
            )
            for k in missing[:5]:
                lines.append(f"  \u2022 {k}")
            if len(missing) > 5:
                lines.append(self.tr("  \u2026 and {n} more").format(n=len(missing) - 5))

        lines.append("")
        lines.append(
            self.tr("Please close and reopen Settings to refresh the UI.")
        )

        create_info_dialog("\n".join(lines), parent=self)

    # ── 备注演示动画重生成（QProcess 子进程渲染）────────────────────
    # Qt 不允许非 GUI 线程碰 QWidget，渲染必须整个交给子进程
    # scripts/gen_help_anim.py --all；本侧只解析其 stdout 汇报进度。

    def _help_anim_local_count(self) -> int:
        """本机覆盖层里现存的 webp 数（＝状态条「本机适配 n/7」的 n）。"""
        if not osp.isdir(HELP_ANIM_LOCAL_DIR):
            return 0
        return sum(
            1
            for name in os.listdir(HELP_ANIM_LOCAL_DIR)
            if name.lower().endswith(".webp")
        )

    def _refresh_help_anim_status(self):
        """空闲态状态条：显示当前是「本机适配 n/7」还是「仓库默认」，并据此
        钉清除按钮的可用性（覆盖层为空时置灰）。"""
        count = self._help_anim_local_count()
        if count > 0:
            self._set_help_anim_status(
                self.tr("Local overrides") + f" {count}/{self._help_anim_total}"
            )
        else:
            self._set_help_anim_status(self.tr("Repository default"))
        self.restore_help_anim_btn.setEnabled(
            count > 0 and self._help_anim_proc is None
        )

    def on_regen_help_anim(self):
        proc = self._help_anim_proc
        if proc is not None and proc.state() != QProcess.ProcessState.NotRunning:
            return  # 防重复：已在生成中（按钮同时置灰）
        count = _get_help_anim_scene_count()
        # 确认窗（D27 告知范式，同 ui/workbench_batch_view.py::_confirm）
        box = QMessageBox(self)
        box.setWindowTitle(self.tr("Regenerate demo animations"))
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(
            self.tr("Regenerate the {count} note demo animations now?").format(
                count=count
            )
        )
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setInformativeText(
            self.tr(
                "<p>The {count} animations will be re-rendered in the background using this machine's screen scaling and system fonts and written to the local override folder, which takes priority for display. It takes a few dozen seconds and progress is printed to the terminal; note popups opened afterwards use the new animations.</p>"
            ).format(count=count)
        )
        box.addButton(QMessageBox.StandardButton.Ok).setText(self.tr("Run"))
        box.addButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return

        proc = QProcess(self)
        proc.setWorkingDirectory(PROGRAM_PATH)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        proc.readyReadStandardOutput.connect(self._on_help_anim_stdout)
        proc.readyReadStandardError.connect(self._on_help_anim_stderr)
        proc.finished.connect(self._on_help_anim_finished)
        self._help_anim_proc = proc
        self._help_anim_done = 0
        self._help_anim_total = count  # 已在上面获取
        self._help_anim_stderr = ""
        self.regen_help_anim_btn.setEnabled(False)
        self.restore_help_anim_btn.setEnabled(False)
        self._set_help_anim_status(
            self.tr("Generating...") + f" 0/{self._help_anim_total}"
        )
        proc.start(
            sys.executable,
            [
                osp.join(PROGRAM_PATH, "scripts", "gen_help_anim.py"),
                "--all",
                "--out-dir",
                HELP_ANIM_LOCAL_DIR,
            ],
        )

    def on_restore_help_anim(self):
        """清除本机适配：删除本机覆盖层里全部 webp，回退仓库默认动画。"""
        if self._help_anim_proc is not None:
            return
        if self._help_anim_local_count() <= 0:
            return  # 无覆盖层（按钮平时已置灰，此处兜底）
        box = QMessageBox(self)
        box.setWindowTitle(self.tr("Restore default animations"))
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(self.tr("Delete the locally generated demo animations?"))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setInformativeText(
            self.tr(
                "<p>All animation files in the local override folder will be deleted and note popups fall back to the repository default animations. The repository defaults themselves are not touched.</p>"
            )
        )
        box.addButton(QMessageBox.StandardButton.Ok).setText(self.tr("Delete"))
        box.addButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return
        for name in os.listdir(HELP_ANIM_LOCAL_DIR):
            if not name.lower().endswith(".webp"):
                continue
            try:
                os.remove(osp.join(HELP_ANIM_LOCAL_DIR, name))
            except OSError:
                pass
        self._refresh_help_anim_status()

    def _set_help_anim_status(self, text: str):
        self.regen_help_anim_status.setText(text)

    def _on_help_anim_stdout(self):
        proc = self.sender()
        text = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
        print(text, end="")  # 子进程进度照抄到终端
        for line in text.splitlines():
            if line.startswith("TOTAL "):
                try:
                    self._help_anim_total = max(1, int(line[6:].strip()))
                except ValueError:
                    pass
            elif line.startswith("OK "):
                self._help_anim_done += 1
                self._set_help_anim_status(
                    self.tr("Generating...")
                    + f" {self._help_anim_done}/{self._help_anim_total}"
                )

    def _on_help_anim_stderr(self):
        proc = self.sender()
        text = bytes(proc.readAllStandardError()).decode("utf-8", "replace")
        self._help_anim_stderr = (self._help_anim_stderr + text)[-2000:]

    def _on_help_anim_finished(self, code, _status):
        proc = self._help_anim_proc
        self._help_anim_proc = None
        if proc is not None:
            proc.deleteLater()
        self.regen_help_anim_btn.setEnabled(True)
        if code == 0 and self._help_anim_done >= self._help_anim_total:
            stamp = QTime.currentTime().toString("HH:mm")
            self._set_help_anim_status(
                self.tr("Local overrides")
                + f" {self._help_anim_total}/{self._help_anim_total} · {stamp}"
            )
        else:
            self._set_help_anim_status(self.tr("Failed"))
            # 非阻塞警告：show() 不 exec()，不拦界面
            warn = QMessageBox(self)
            warn.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            warn.setWindowTitle(self.tr("Regenerate demo animations"))
            warn.setIcon(QMessageBox.Icon.Warning)
            warn.setText(self.tr("Demo animation generation failed."))
            tail = self._help_anim_stderr.strip().splitlines()[-6:]
            warn.setInformativeText(
                "<pre>" + html.escape("\n".join(tail)) + "</pre>"
                if tail
                else self.tr("No error output was captured; check the terminal.")
            )
            warn.show()
        self.restore_help_anim_btn.setEnabled(self._help_anim_local_count() > 0)

    def _wrap_page(self, content: QWidget, margins=None, recessed=True) -> QScrollArea:
        """Wrap a section widget into a scrollable page container.

        ``recessed`` paints the page body with the sunken "work surface"
        token so the section cards float above it (see ``_section_body``).
        The pipeline tabs pass ``False``: their content is a module parameter
        form, kept on the plain panel tone as before.
        """
        if margins is None:
            margins = CONFIGBLOCK_CONTENT_MARGINS
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setContentsMargins(0, 0, 0, 0)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setVerticalScrollBar(ConfigScrollBar(area))
        page = Widget() if recessed else QWidget()
        if recessed:
            # Widget 基类保证 WA_StyledBackground；样式见 stylesheet 的 #ConfigPageBody
            page.setObjectName("ConfigPageBody")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(*margins)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay.addWidget(content)
        # Keep the content at its natural height instead of letting the
        # scroll area stretch a single short group to the full page height.
        content.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        area.setWidget(page)
        return area

    def _add_page(self, content: QWidget) -> int:
        """Register a bare widget (e.g. the Models group) as a page."""
        area = self._wrap_page(content)
        idx = self.pageStack.addWidget(area)
        self._page_index[id(content)] = idx
        return idx

    def _build_pipeline_page(self) -> QWidget:
        """Build the merged pipeline page: one tab per stage.

        Each tab hosts the stage's ``ModuleConfigParseWidget`` with its module
        selector; picking an engine here switches it everywhere (the
        ``ModuleManager.set*`` slots mirror the change into the bottom bar).
        The stage panels keep their identity and signals so the bottom bar,
        the module manager and the canvas inpaint tool panel are unaffected.

        The page is a sunken work surface — the same ``Widget#ConfigPageBody``
        the carded pages use — and each stage's parameter table is a section
        card inside it (``ui/module_parse_widgets.py``). The outer page is NOT
        put in a scroll area, so the tab bar stays pinned while a tab scrolls.
        """
        page = Widget()
        page.setObjectName("ConfigPageBody")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(
            CONFIGBLOCK_CONTENT_MARGINS[0],
            CONFIGBLOCK_CONTENT_MARGINS[1],
            CONFIGBLOCK_CONTENT_MARGINS[2],
            0,
        )
        layout.setSpacing(8)

        self.pipeline_tab_bar = QTabBar()
        self.pipeline_tab_bar.setObjectName("PipelineTabBar")
        self.pipeline_tab_bar.setExpanding(False)
        self.pipeline_tab_bar.setDrawBase(True)
        layout.addWidget(self.pipeline_tab_bar)

        self.pipeline_stack = QStackedWidget()
        layout.addWidget(self.pipeline_stack)

        stages = (
            (
                self.detect_config_panel,
                self.tr("Text Detection"),
                self.tr("<p>Parameters of the active <b>text detection engine</b>. Switch the engine via the dropdown above; some engines may require additional model downloads on first use.</p>"),
            ),
            (
                self.ocr_config_panel,
                self.tr("OCR"),
                self.tr("<p>Parameters of the active <b>OCR</b> (Optical Character Recognition) engine. This stage extracts text from detected text regions in the image.</p>"),
            ),
            (
                self.inpaint_config_panel,
                self.tr("Inpaint"),
                self.tr("<p>Parameters of the active <b>image inpainting engine</b>. After erasing text regions, the inpainter fills the background. Quality varies by image complexity and engine capability.</p>"),
            ),
            (
                self.trans_config_panel,
                self.tr("Translator"),
                self.tr("<p>Parameters of the active <b>translation engine</b>. Online translators require an API profile with credentials configured under <b>LLM Profile</b>.</p>"),
            ),
        )
        for panel, title, note in stages:
            # Anchored to the module combobox rather than a fixed index: the
            # stage panels insert their own widgets into this row.
            panel.p_layout.insertWidget(
                panel.p_layout.indexOf(panel.module_combobox) + 1,
                _make_note_btn(note),
            )
            self.pipeline_tab_bar.addTab(title)
            self.pipeline_stack.addWidget(
                self._wrap_page(
                    panel,
                    margins=(0, 12, 0, CONFIGBLOCK_CONTENT_MARGINS[3]),
                )
            )

        self.pipeline_tab_bar.currentChanged.connect(
            self.pipeline_stack.setCurrentIndex
        )
        return page

    def _add_grouped_page(
        self, group_title, widget, object_name=None, name=None, description=None, note=None
    ) -> ConfigSubBlock:
        """Build a PanelGroupBox ``group`` whose section_widget becomes a page."""
        group = PanelGroupBox(group_title)
        if object_name:
            group.setObjectName(object_name)
        group.setProperty("cfgPage", True)

        if note is not None:
            # Group title gets a ? note button. ConfigSubBlock would drop the
            # note silently when name is None, so place it beside the title.
            title_row = QWidget(group)
            title_row_layout = QHBoxLayout(title_row)
            title_row_layout.setContentsMargins(0, 0, 0, 0)
            title_row_layout.setSpacing(6)
            title_row_layout.addWidget(group.title_label)
            title_row_layout.addWidget(_make_note_btn(note))
            title_row_layout.addStretch()
            group.layout().insertWidget(0, title_row)

        group_vlayout = group.contentLayout()
        group_vlayout.setContentsMargins(*GROUPBOX_CONTENT_MARGINS)
        group_vlayout.setSpacing(0)

        # 横向内边距 0：分节卡自己就是容器，卡片的左缘只要页边距（与模型管理页
        # 对齐到同一条竖线）；行的 16px 内边距仍在行自己身上。**必须**同时把
        # ConfigSubBlock 的布局边距清零——它建布局时没设过，留着 Qt 的样式默认值
        # （实测 9px），不清的话 content_margins 白填、卡片比模型管理页右移 9px。
        sublock = ConfigSubBlock(
            widget,
            name=name,
            description=description,
            note=note,
            content_margins=(0, 6, 0, 6),
        )
        sublock.layout().setContentsMargins(0, 0, 0, 0)
        group_vlayout.addWidget(sublock)

        # Hide the panel-internal module_label — PanelGroupBox title already
        # provides the same heading, avoiding visual redundancy.
        if hasattr(widget, 'module_label') and widget.module_label is not None:
            widget.module_label.hide()

        self._add_page(group)  # registers page in stack
        sublock.section_widget = group
        self.subblock_list = getattr(self, "subblock_list", [])
        # keep a reference list of sublocks for parity with legacy blocks
        if not hasattr(self, "_all_subblocks"):
            self._all_subblocks = []
        self._all_subblocks.append(sublock)
        return sublock

    def _build_grouped_widget(
        self, group_title, widget, object_name=None, name=None, description=None, note=None
    ):
        """Build a PanelGroupBox + ConfigSubBlock without registering as a
        separate page. Returns (group_box, subblock) for use in combined pages."""
        group = PanelGroupBox(group_title)
        if object_name:
            group.setObjectName(object_name)
        group.setProperty("cfgPage", True)
        group_vlayout = group.contentLayout()
        group_vlayout.setContentsMargins(*GROUPBOX_CONTENT_MARGINS)
        group_vlayout.setSpacing(0)
        sublock = ConfigSubBlock(widget, name=name, description=description, note=note)
        group_vlayout.addWidget(sublock)
        sublock.section_widget = group
        if not hasattr(self, "_all_subblocks"):
            self._all_subblocks = []
        self._all_subblocks.append(sublock)
        return group, sublock

    def on_open_onstartup_changed(self):
        pcfg.open_recent_on_startup = self.open_on_startup_checker.isChecked()

    def on_redetect_detector_changed(self):
        """区域再检测换检测器：只写配置——旧实例由
        ``ui/region_redetect.py::RegionRedetect`` 在下次触发时卸干净重建。"""
        pcfg.region_redetect_detector = (
            self.redetect_detector_combo.currentText()
        )

    def on_redetect_device_changed(self):
        """区域再检测换设备（CPU／GPU）：只写配置，下次触发时生效。"""
        pcfg.region_redetect_device = (
            "cuda" if self.redetect_device_combo.currentIndex() == 1 else "cpu"
        )

    def on_auto_clean_temp_changed(self):
        pcfg.auto_clean_temp_projects = self.temp_clean_checker.isChecked()

    def on_check_update_onstartup_changed(self):
        pcfg.check_update_on_startup = (
            self.check_update_on_startup_checker.isChecked()
        )

    def setLatestVersion(self, version: str):
        self.latest_version_label.setText(self.tr("Latest version: ") + version)

    def setUpdateChecking(self, checking: bool):
        self.check_update_btn.setEnabled(not checking)

    def on_fntsize_flag_changed(self):
        pcfg.let_fntsize_flag = self.let_fntsize_combox.currentIndex()

    def on_fntstroke_flag_changed(self):
        pcfg.let_fntstroke_flag = self.let_fntstroke_combox.currentIndex()

    def on_uppercase_changed(self):
        pcfg.let_uppercase_flag = self.let_uppercase_checker.isChecked()

    def on_auto_squeeze_changed(self):
        pcfg.auto_squeeze_after_run = self.auto_squeeze_checker.isChecked()

    def on_let_autolayout_changed(self):
        pcfg.let_autolayout_flag = self.let_autolayout_checker.isChecked()

    def on_bubble_margin_changed(self, value: float):
        if pcfg.bubble_margin_ratio != value:
            pcfg.bubble_margin_ratio = value
            from utils.config import save_config

            save_config()
            self.bubble_margin_changed.emit()

    def on_consistent_dialogue_changed(self):
        enabled = self.consistent_dialogue_checker.isChecked()
        if pcfg.consistent_dialogue_size != enabled:
            pcfg.consistent_dialogue_size = enabled
            from utils.config import save_config

            save_config()

    def on_stroke_auto_follow_changed(self):
        pcfg.stroke_auto_follow = self.stroke_auto_follow_checker.isChecked()

    def on_exclude_fonts_clicked(self):
        dialog = FontExcludeDialog(self)
        if self._run_modal_dialog(dialog) == QDialog.DialogCode.Accepted:
            excluded = dialog.get_excluded_fonts()
            pcfg.excluded_fonts = excluded
            pcfg.simplified_font_map = dialog.get_simplify_map()
            self.font_exclusion_changed.emit()
            from utils.config import save_config

            save_config()

    def _set_quality_visual_state(self, enabled: bool):
        """Toggle quality subblock + show "—" placeholder when disabled.

        Label dimming is handled automatically by ``ConfigSubBlock.changeEvent``.
        """
        self.rst_quality_sublock.setEnabled(enabled)
        self.rst_imgquality_edit.blockSignals(True)
        if enabled:
            self.rst_imgquality_edit.setText(str(pcfg.imgsave_quality))
        else:
            self.rst_imgquality_edit.setText("—")
        self.rst_imgquality_edit.blockSignals(False)

    def on_rst_imgformat_changed(self):
        pcfg.imgsave_ext = "." + self.rst_imgformat_combobox.currentText().lower()
        # PNG is lossless — quality setting is irrelevant
        is_png = self.rst_imgformat_combobox.currentText() == "PNG"
        self._set_quality_visual_state(not is_png)

    def on_autoformat_changed(self):
        pcfg.imgsave_auto_format = self.rst_autoformat_checker.isChecked()
        self.rst_imgsave_sublock.setEnabled(not pcfg.imgsave_auto_format)
        # When auto-format is on the actual format depends on the source,
        # which may be lossy — keep quality editable so its value can be seen.
        if pcfg.imgsave_auto_format:
            self._set_quality_visual_state(True)

    def on_max_font_size_changed(self, value: int):
        pcfg.max_font_size = value

    def on_punctuation_position_changed(self, index: int):
        pcfg.punctuation_position = index
        self._apply_punctuation_settings()

    def _apply_punctuation_settings(self):
        """Apply punctuation_position to ALL existing text items."""
        from .shared_widget import canvas as sw_canvas
        from .textitem import TextBlkItem

        if sw_canvas is None:
            return
        for item in sw_canvas.items():
            if isinstance(item, TextBlkItem):
                layout = item.layout
                if layout is not None and hasattr(layout, "setPunctuationPosition"):
                    layout.setPunctuationPosition(pcfg.punctuation_position)
                item.repaint_background()
                item.update()

    def on_compact_punctuation_changed(self, enabled: bool):
        pcfg.compact_vertical_punctuation_spacing = enabled
        self._apply_compact_punctuation_settings()

    def _apply_compact_punctuation_settings(self):
        """Apply compact_vertical_punctuation_spacing to ALL existing items."""
        from .shared_widget import canvas as sw_canvas
        from .textitem import TextBlkItem

        if sw_canvas is None:
            return
        for item in sw_canvas.items():
            if isinstance(item, TextBlkItem):
                # The engine layout reads the pcfg key per layoutBlock pass.
                layout = item.layout
                if layout is not None and hasattr(layout, "reLayout"):
                    layout.reLayout()
                item.repaint_background()
                item.update()

    def on_auto_tate_chu_yoko_changed(self, enabled: bool):
        pcfg.auto_tate_chu_yoko.enabled = enabled
        self.auto_tcy_options_widget.setVisible(enabled)
        self.auto_tate_chu_yoko_apply_btn.setVisible(enabled)

    def on_apply_auto_tate_chu_yoko_clicked(self):
        self.apply_auto_tate_chu_yoko_requested.emit()

    def on_auto_tate_chu_yoko_max_length_changed(self, value: int):
        pcfg.auto_tate_chu_yoko.max_length = value

    def on_auto_tate_chu_yoko_numbers_changed(self, checked: bool):
        pcfg.auto_tate_chu_yoko.include_numbers = checked

    def on_auto_tate_chu_yoko_letters_changed(self, checked: bool):
        pcfg.auto_tate_chu_yoko.include_letters = checked

    def on_auto_tate_chu_yoko_additional_chars_changed(self, text: str):
        pcfg.auto_tate_chu_yoko.additional_chars = text

    def on_quick_insert_characters_changed(self, text: str):
        pcfg.quick_insert_characters = text

    def on_symbol_kb_source_only_changed(self, checked: bool):
        pcfg.symbol_keyboard_source_only = bool(checked)

    def on_halfwidth_corner_bracket_changed(self, state: int):
        pcfg.halfwidth_jp_corner_brackets = bool(state)
        # Hide and disable the horizontal sub-option when the parent is off
        self.halfwidth_horizontal_checker.setEnabled(bool(state))
        self.halfwidth_horizontal_checker.setVisible(bool(state))
        self._halfwidth_horizontal_sublock.setVisible(bool(state))
        self._halfwidth_horizontal_sublock_wrapper.setVisible(bool(state))
        self._apply_halfwidth_corner_bracket_settings()

    def on_halfwidth_corner_bracket_horizontal_changed(self, state: int):
        pcfg.halfwidth_jp_corner_brackets_horizontal = bool(state)
        self._apply_halfwidth_corner_bracket_settings()

    def _apply_halfwidth_corner_bracket_settings(self):
        """Apply halfwidth_jp_corner_brackets to ALL existing text items."""
        from .shared_widget import canvas as sw_canvas
        from .textitem import TextBlkItem

        if sw_canvas is None:
            return
        for item in sw_canvas.items():
            if isinstance(item, TextBlkItem):
                layout = item.layout
                if layout is not None and hasattr(layout, "halfwidth_jp_corner_brackets"):
                    layout.halfwidth_jp_corner_brackets = pcfg.halfwidth_jp_corner_brackets
                    layout.reLayout()
                # Horizontal half-width: apply/restore text substitution in document
                if pcfg.halfwidth_jp_corner_brackets and pcfg.halfwidth_jp_corner_brackets_horizontal:
                    item.apply_horizontal_halfwidth_corner_brackets()
                else:
                    item.restore_horizontal_halfwidth_corner_brackets()
                item.repaint_background()
                item.update()

    def _on_preset_edited(self, config_key: str, editor: QLineEdit):
        raw = editor.text()
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        values = []
        for p in parts:
            try:
                values.append(float(p))
            except ValueError:
                pass
        if values:
            setattr(pcfg, config_key, values)
            from utils.config import save_config

            save_config()
            self.presets_changed.emit()
        else:
            editor.setText(", ".join(str(v) for v in getattr(pcfg, config_key)))

    def on_intermediate_imgformat_changed(self):
        pcfg.intermediate_imgsave_ext = (
            "." + self.intermediate_imgformat_combobox.currentText().lower()
        )

    def on_edit_quality_changed(self, value: str):
        pcfg.imgsave_quality = int(value)

    def on_alignment_flag_changed(self):
        pcfg.let_alignment_flag = self.let_alignment_combox.currentIndex()

    def on_writing_mode_flag_changed(self):
        pcfg.let_writing_mode_flag = self.let_writing_mode_combox.currentIndex()

    def on_family_flag_changed(self):
        pcfg.let_family_flag = self.let_family_combox.currentIndex()

    def on_fntcolor_flag_changed(self):
        pcfg.let_fntcolor_flag = self.let_fntcolor_combox.currentIndex()

    def _on_nav_section_pressed(self, section_key: str):
        """Switch page stack to the section for the selected nav item."""
        widget = self._nav_section_to_widget.get(section_key)
        if widget is None:
            return
        idx = self._page_index.get(id(widget))
        if idx is not None:
            self.pageStack.setCurrentIndex(idx)

    def _nav_select(self, section_key: str):
        """Select the nav-tree section by key."""
        self.configNav.setCurrentSection(section_key)

    def _focus_pipeline_stage(self, stage: int):
        """Open the merged pipeline page on the given stage tab."""
        self._nav_select("pipeline")
        self.pipeline_tab_bar.setCurrentIndex(stage)

    def focusOnTranslator(self):
        self._focus_pipeline_stage(self.PIPELINE_STAGE_TRANSLATOR)

    def focusOnInpaint(self):
        self._focus_pipeline_stage(self.PIPELINE_STAGE_INPAINT)

    def focusOnDetect(self):
        self._focus_pipeline_stage(self.PIPELINE_STAGE_DETECT)

    def focusOnOCR(self):
        self._focus_pipeline_stage(self.PIPELINE_STAGE_OCR)

    def focusOnLLMProfile(self, profile_id: str = ""):
        """Navigate to the LLM Profile page; focus a card when a name is given."""
        self._nav_select("llm_profile")
        if profile_id:
            self.llm_profiles_panel.focus_profile(profile_id)

    def _run_modal_dialog(self, dialog) -> int:
        """Run a child QDialog while disabling the backdrop's click-to-close
        so the config modal isn't dismissed by stray scrim clicks."""
        if self._modal_ref is not None:
            self._modal_ref.set_backdrop_closable(False)
        result = dialog.exec()
        if self._modal_ref is not None:
            self._modal_ref.set_backdrop_closable(True)
        return result

    def _open_network_settings(self):
        from ui.network_settings_dialog import NetworkSettingsDialog

        dialog = NetworkSettingsDialog(self)
        self._run_modal_dialog(dialog)

    def _on_shortcuts_edited(self):
        """A shortcut row changed: persist and re-bind shortcuts live
        (previously only refreshed when the dialog closed)."""
        from utils.config import save_config

        save_config()
        self.shortcuts_changed.emit()

    def _theme_family_index(self) -> int:
        """0 = Antheia neutral gray, 1 = classic EVA blue-gray."""
        name = pcfg.dark_theme if pcfg.darkmode else pcfg.light_theme
        return 1 if name.startswith("eva") else 0

    def _on_theme_changed(self, idx: int) -> None:
        if idx == 1:
            pcfg.light_theme, pcfg.dark_theme = "eva-light", "eva-dark"
        else:
            pcfg.light_theme, pcfg.dark_theme = "antheia-light", "antheia-dark"
        self.theme_changed.emit()

    def _on_anim_mode_changed(self):
        idx = self.anim_combo.currentIndex()
        mapping = {0: 0, 1: 60, 2: 30, 3: -1}
        pcfg.animation_fps = mapping.get(idx, 0)

    def _on_decorations_during_drag_changed(self, checked: bool):
        pcfg.show_decorations_during_drag = checked

    def _close_via_esc(self) -> None:
        """Esc → delegate to modal hide."""
        if self._modal_ref is not None:
            self._modal_ref.hide()

    def closeEvent(self, e) -> None:
        """Window close (Alt+F4 / system menu) → delegate to modal hide."""
        if self._modal_ref is not None:
            self._modal_ref.hide()
        e.accept()

    def hideEvent(self, e) -> None:
        self._removeOutsideClickFilter()
        self.save_config.emit()
        return super().hideEvent(e)

    # ── Outside-click auto-hide (via global eventFilter) ──────────────────

    def _installOutsideClickFilter(self) -> None:
        """Install a global event filter to intercept clicks outside the panel."""
        if self._outside_click_filter_installed:
            return
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self._outside_click_filter_installed = True

    def _removeOutsideClickFilter(self) -> None:
        """Remove the global click-outside filter."""
        if not self._outside_click_filter_installed:
            return
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self._outside_click_filter_installed = False

    def eventFilter(self, watched, event) -> bool:
        """Catch MouseButtonPress outside the panel to auto-hide."""
        if not self.isVisible() or not isinstance(watched, QWidget):
            return super().eventFilter(watched, event)
        if event.type() == QEvent.Type.MouseButtonPress:
            if (
                QApplication.activePopupWidget() is None
                and not self._widgetInsidePanel(watched)
                and not self._activeWidgetInWhitelist()
            ):
                if self._modal_ref is not None:
                    self._modal_ref.hide()
        return super().eventFilter(watched, event)

    def _widgetInsidePanel(self, widget) -> bool:
        """True if *widget* is the config panel itself or a descendant."""
        while widget is not None:
            if widget is self:
                return True
            widget = widget.parentWidget()
        return False

    def _activeWidgetInWhitelist(self) -> bool:
        """Check whether any currently-active widget is whitelisted."""
        return any(
            self._widgetInWhitelist(w)
            for w in (
                QApplication.activeWindow(),
                QApplication.activeModalWidget(),
                QApplication.focusWidget(),
            )
        )

    def _widgetInWhitelist(self, widget) -> bool:
        """Walk parent chain of *widget* looking for a whitelisted type."""
        while widget is not None:
            if self._isWhitelistedWidget(widget):
                return True
            window = widget.window()
            if window is not widget and self._isWhitelistedWidget(window):
                return True
            widget = widget.parentWidget()
        return False

    @staticmethod
    def _isWhitelistedWidget(widget) -> bool:
        return (
            isinstance(widget, QDialog)
            or widget.__class__.__name__
            in ConfigPanel.PRESERVE_ACTIVE_WIDGET_CLASS_NAMES
        )

    def setupConfig(self):
        self.blockSignals(True)

        if pcfg.open_recent_on_startup:
            self.open_on_startup_checker.setChecked(True)

        if pcfg.auto_clean_temp_projects:
            self.temp_clean_checker.setChecked(True)

        if pcfg.check_update_on_startup:
            self.check_update_on_startup_checker.setChecked(True)

        self.let_fntsize_combox.setCurrentIndex(pcfg.let_fntsize_flag)
        self.let_fntstroke_combox.setCurrentIndex(pcfg.let_fntstroke_flag)
        self.let_alignment_combox.setCurrentIndex(pcfg.let_alignment_flag)
        self.let_family_combox.setCurrentIndex(pcfg.let_family_flag)
        self.let_fntcolor_combox.setCurrentIndex(pcfg.let_fntcolor_flag)
        self.let_writing_mode_combox.setCurrentIndex(pcfg.let_writing_mode_flag)
        self.let_uppercase_checker.setChecked(pcfg.let_uppercase_flag)
        self.auto_squeeze_checker.setChecked(pcfg.auto_squeeze_after_run)
        self.let_autolayout_checker.setChecked(pcfg.let_autolayout_flag)
        self.bubble_margin_spin.setValue(pcfg.bubble_margin_ratio)
        self.consistent_dialogue_checker.setChecked(
            pcfg.consistent_dialogue_size
        )
        self.stroke_auto_follow_checker.setChecked(pcfg.stroke_auto_follow)
        self.rst_imgformat_combobox.setCurrentText(
            pcfg.imgsave_ext.replace(".", "").upper()
        )
        self.rst_autoformat_checker.setChecked(pcfg.imgsave_auto_format)
        self.rst_imgsave_sublock.setEnabled(not pcfg.imgsave_auto_format)
        self.intermediate_imgformat_combobox.setCurrentText(
            pcfg.intermediate_imgsave_ext.replace(".", "").upper()
        )
        # When auto-format is on, quality may apply if source is lossy
        if pcfg.imgsave_auto_format:
            self._set_quality_visual_state(True)
        else:
            # PNG is lossless — disable quality with "—" placeholder
            is_png = self.rst_imgformat_combobox.currentText() == "PNG"
            self._set_quality_visual_state(not is_png)
        self.load_model_checker.setChecked(pcfg.module.load_model_on_demand)
        self.empty_runcache_checker.setChecked(pcfg.module.empty_runcache)
        self.max_font_size_edit.setValue(pcfg.max_font_size)
        self.punctuation_position_combo.setCurrentIndex(pcfg.punctuation_position)
        self.compact_punctuation_checker.setChecked(
            pcfg.compact_vertical_punctuation_spacing
        )
        self.auto_tate_chu_yoko_checker.setChecked(
            pcfg.auto_tate_chu_yoko.enabled
        )
        self.auto_tate_chu_yoko_max_length.setValue(
            pcfg.auto_tate_chu_yoko.max_length
        )
        self.auto_tate_chu_yoko_numbers.setChecked(
            pcfg.auto_tate_chu_yoko.include_numbers
        )
        self.auto_tate_chu_yoko_letters.setChecked(
            pcfg.auto_tate_chu_yoko.include_letters
        )
        self.auto_tate_chu_yoko_additional_chars.setText(
            pcfg.auto_tate_chu_yoko.additional_chars
        )
        self.auto_tcy_options_widget.setVisible(
            pcfg.auto_tate_chu_yoko.enabled
        )
        self.auto_tate_chu_yoko_apply_btn.setVisible(
            pcfg.auto_tate_chu_yoko.enabled
        )
        self.quick_insert_characters_edit.setText(pcfg.quick_insert_characters)
        self.symbol_kb_source_only_checker.setChecked(
            pcfg.symbol_keyboard_source_only
        )
        self.halfwidth_corner_bracket_checker.setChecked(
            pcfg.halfwidth_jp_corner_brackets
        )
        self.halfwidth_horizontal_checker.setChecked(
            pcfg.halfwidth_jp_corner_brackets_horizontal
        )
        self.halfwidth_horizontal_checker.setEnabled(
            pcfg.halfwidth_jp_corner_brackets
        )

        self.fit_window_checker.setChecked(pcfg.open_image_fit_window)
        self.fit_window_page_checker.setVisible(pcfg.open_image_fit_window)
        self.fit_window_page_checker.setChecked(pcfg.fit_window_on_page_switch)

        anim_idx = {0: 0, 60: 1, 30: 2, -1: 3}.get(pcfg.animation_fps, 0)
        self.anim_combo.setCurrentIndex(anim_idx)

        self.blockSignals(False)
