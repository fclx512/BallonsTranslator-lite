import os
import os.path as osp
from math import log

import cv2
import numpy as np
from qtpy.QtCore import (
    QLineF,
    QPointF,
    QProcess,
    QRectF,
    QSignalBlocker,
    QSizeF,
    Qt,
    Signal,
)
from qtpy.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFontMetrics,
    QPainter,
    QPen,
    QPixmap,
)
from qtpy.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFrame,
    QGraphicsEllipseItem,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from modules.inpaint import is_promptable_inpainter
from utils.config import DrawPanelConfig, pcfg, save_config
from utils.design_tokens import SPACE_1, SPACE_2, SPACE_3
from utils.imgproc_utils import (
    QwenPadding,
    enlarge_window,
    inpaint_crop,
    qwen_inpaint_window,
)
from utils.io_utils import imread, imwrite
from utils.logger import logger
from utils.logger import logger as LOGGER
from utils.message import create_info_dialog
from utils.shared import CONFIG_COMBOBOX_HEIGHT, CONFIG_COMBOBOX_SHORT

from .canvas import Canvas
from .configpanel import InpaintConfigPanel
from .crop_rect_item import CropRectItem
from .custom_widget import (
    ComboBox,
    ConfigCheckBox,
    ConfigComboBox,
    NoArrowsDoubleSpinBox,
    NoArrowsSpinBox,
    PaintQSlider,
    SeparatorWidget,
    Widget,
)
from .custom_widget.notification import notification
from .drawing_commands import InpaintUndoCommand
from .funcmaps import get_maskseg_method
from .image_edit import ImageEditMode, PenShape, PixmapItem, StrokeImgItem
from .misc import ndarray2pixmap
from .module_manager import ModuleManager

INPAINT_BRUSH_COLOR = QColor(127, 0, 127, 127)
MAX_PEN_SIZE = 1000
MIN_PEN_SIZE = 1
TOOLNAME_POINT_SIZE = 13
# Width of the fixed label column shared by every repair-panel field, so all
# controls (engine dropdown, sliders, combos) left-align on the same x.
TOOL_LABEL_WIDTH = 110

# Masking sub-tool selection for the "AI 修图" canvas tool (persisted in
# ``DrawPanelConfig.ai_mask_mode``): the single conflict toggle picks which of
# brush / box-select is used to mark masks into the LLM crop.
AI_MASK_BRUSH = 0
AI_MASK_BOX = 1
QWEN_INPAINTER_KEY = "qwen-image-2-1-turbo"
_RECT_PADDING = QwenPadding(minimum=0)


class _BrushThicknessSlider(PaintQSlider):
    """像素值保持精确，只在轨道上按对数间距排布——小笔头不再挤在左端。

    上游 5acc4f4 / 2ecd5f7：数值仍是真实像素，映射只影响滑块位置。
    """

    def _value_to_position_ratio(self) -> float:
        minimum = self.minimum()
        maximum = self.maximum()
        if minimum < 1 or maximum <= minimum:
            return super()._value_to_position_ratio()
        return log(self.value() / minimum) / log(maximum / minimum)

    def _position_ratio_to_value(self, ratio: float) -> int:
        minimum = self.minimum()
        maximum = self.maximum()
        if minimum < 1 or maximum <= minimum:
            return super()._position_ratio_to_value(ratio)
        ratio = min(max(ratio, 0.0), 1.0)
        return round(minimum * (maximum / minimum) ** ratio)


# Aspect ratios offered for the online-LLM inpaint crop tool. These are the
# union of ratios Meshy's image-to-image endpoint supports across its models.
RATIO_OPTIONS = [
    ("1:1", 1.0),
    ("16:9", 16.0 / 9.0),
    ("9:16", 9.0 / 16.0),
    ("4:3", 4.0 / 3.0),
    ("3:4", 3.0 / 4.0),
    ("3:2", 3.0 / 2.0),
    ("2:3", 2.0 / 3.0),
]


def ratio_from_label(label: str) -> float:
    for lab, ratio in RATIO_OPTIONS:
        if lab == label:
            return ratio
    return 16.0 / 9.0


class DrawToolCheckBox(QCheckBox):
    checked = Signal()

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.stateChanged.connect(self.on_state_changed)

    def mousePressEvent(self, event) -> None:
        if self.isChecked():
            return
        return super().mousePressEvent(event)

    def on_state_changed(self, state: int) -> None:
        if self.isChecked():
            self.checked.emit()


class ToolNameLabel(QLabel):
    """Fixed-width field label for the repair panels.

    Keeps a constant label column so every control in a panel starts at the
    same x.  The font is never shrunk (that made long labels unreadably small);
    the column width is fixed and generous enough for the localised labels.
    """

    def __init__(self, fix_width=None, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        font = self.font()
        font.setPointSizeF(TOOLNAME_POINT_SIZE)
        self.setFont(font)
        if fix_width is not None:
            self.setFixedWidth(fix_width)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)


class _ElidedToolNameLabel(ToolNameLabel):
    """字段标签：列宽不足时右侧省略并挂 tooltip（中文标签通常用不到）。"""

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(None, text, parent)
        self._full_text = text or ""
        self.setToolTip(self._full_text)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self) -> None:
        fm = QFontMetrics(self.font())
        width = self.width()
        if width > 0 and fm.horizontalAdvance(self._full_text) > width:
            super().setText(
                fm.elidedText(
                    self._full_text, Qt.TextElideMode.ElideRight, width
                )
            )
        else:
            super().setText(self._full_text)


# 精确像素输入框宽度：够显示最长的 4 位数值（1000），不再从滑条那里多拿空间。
THICKNESS_SPIN_WIDTH = 56


def _shrinkable_combo(combo):
    """让下拉框能在窄面板里收缩，并统一高度。

    QComboBox 默认把最长条目的宽度算进 minimumSizeHint——右栏只有 360px，
    长 profile / 模型名会把整块面板顶宽而被裁掉。改按最小内容长度取尺寸后
    最小宽只剩箭头区，实际宽度仍由布局拉伸决定。
    高度锁到 ``CONFIG_COMBOBOX_HEIGHT``：不锁的话默认高度（29）比同栏其它
    下拉框（26）高一截，同一列控件高度参差。
    """
    combo.setSizeAdjustPolicy(
        QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
    )
    combo.setMinimumContentsLength(0)
    combo.setFixedHeight(CONFIG_COMBOBOX_HEIGHT)
    return combo


def _create_thickness_control(parent, label_text: str):
    """滑块 + 精确像素输入框（双向同步）。

    数值框放在标签列右端（标签放不下时省略），滑块独占其余宽度——这样加了
    精确输入后滑条长度与之前一致，且滑条起点仍与下方控件对齐。
    数值框不带单位后缀：右栏里 "20 px" 会被裁成 "20 p"，单位在标签里已隐含。
    返回 ``(slider, spinbox, row_layout)``。
    """
    slider = _BrushThicknessSlider(parent=parent)
    slider.setRange(MIN_PEN_SIZE, MAX_PEN_SIZE)
    slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    spinbox = NoArrowsSpinBox(parent)
    spinbox.setRange(MIN_PEN_SIZE, MAX_PEN_SIZE)
    spinbox.setValue(slider.value())
    spinbox.setAlignment(Qt.AlignmentFlag.AlignCenter)
    spinbox.setKeyboardTracking(False)
    spinbox.setFixedSize(THICKNESS_SPIN_WIDTH, 22)

    label_cell = QWidget(parent)
    label_cell.setFixedWidth(TOOL_LABEL_WIDTH)
    cell_layout = QHBoxLayout(label_cell)
    cell_layout.setContentsMargins(0, 0, 0, 0)
    cell_layout.setSpacing(SPACE_1)
    cell_layout.addWidget(_ElidedToolNameLabel(label_text, label_cell), 1)
    cell_layout.addWidget(spinbox)

    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    # 间距不自设，沿用父布局的 12px（SPACE_3）——否则滑条起点会比同栏下拉框左移几像素。
    row.addWidget(label_cell)
    row.addWidget(slider, 1)
    return slider, spinbox, row


class QwenPaddingPanel(Widget):
    """Qwen 修复的上下文面积倍率与单边像素上下限（画笔与矩形修复共用）。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_3)

        ratio_label = ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Area ratio"))
        self.ratio_slider = PaintQSlider(parent=self)
        self.ratio_slider.setRange(10, round(QwenPadding.MAX_RATIO * 10))
        self.ratio_slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.ratio_slider.show_hover_value = False
        self.ratio = NoArrowsDoubleSpinBox(self)
        self.ratio.setDecimals(1)
        self.ratio.setRange(1, QwenPadding.MAX_RATIO)
        self.ratio.setSingleStep(0.1)
        self.ratio.setFixedWidth(72)
        ratio_row = QHBoxLayout()
        ratio_row.setContentsMargins(0, 0, 0, 0)
        ratio_row.addWidget(ratio_label)
        ratio_row.addWidget(self.ratio_slider, 1)
        ratio_row.addWidget(self.ratio)
        layout.addLayout(ratio_row)

        limits_row = QHBoxLayout()
        limits_row.setContentsMargins(0, 0, 0, 0)
        limits_row.addWidget(ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Padding")))
        self.minimum = NoArrowsSpinBox(self)
        self.maximum = NoArrowsSpinBox(self)
        for editor, name in (
            (self.minimum, self.tr("Minimum padding")),
            (self.maximum, self.tr("Maximum padding")),
        ):
            editor.setAccessibleName(name)
            editor.setToolTip(name)
            editor.setFixedWidth(72)
        limits_row.addWidget(self.minimum)
        limits_row.addWidget(QLabel("–", self))
        limits_row.addWidget(self.maximum)
        limits_row.addStretch()
        layout.addLayout(limits_row)

        self.setToolTip(
            self.tr(
                "Target crop area relative to the edit area for all Qwen inpainting, including batch runs. Each margin is capped at half the edit width or height, then limited to the padding range and clipped at image edges."
            )
        )
        self.set_padding(pcfg.drawpanel.qwen_padding)
        self.ratio_slider.valueChanged.connect(self._slider_changed)
        self.ratio.valueChanged.connect(self._update_padding)
        self.minimum.valueChanged.connect(self._update_padding)
        self.maximum.valueChanged.connect(self._update_padding)

    def set_padding(self, padding: QwenPadding) -> None:
        with QSignalBlocker(self.ratio), QSignalBlocker(self.minimum), QSignalBlocker(self.maximum):
            self.ratio.setValue(padding.ratio)
            self.ratio_slider.setValue(round(padding.ratio * 10))
            self.maximum.setRange(padding.minimum, QwenPadding.MAX_PIXELS)
            self.minimum.setRange(0, padding.maximum)
            self.minimum.setValue(padding.minimum)
            self.maximum.setValue(padding.maximum)

    def _slider_changed(self, value: int) -> None:
        self.ratio.setValue(value / 10)

    def _update_padding(self) -> None:
        padding = QwenPadding(
            self.ratio.value(), self.minimum.value(), self.maximum.value()
        )
        pcfg.drawpanel.qwen_padding = padding
        editor = self.sender()
        if editor is self.minimum:
            self.maximum.setMinimum(padding.minimum)
        elif editor is self.maximum:
            self.minimum.setMaximum(padding.maximum)
        else:
            self.ratio_slider.setValue(round(padding.ratio * 10))
        save_config()


class CropControls(Widget):
    """Ratio-crop control row shared by the brush and box-select panels.

    Bundles the aspect-ratio combo, the crop-mode toggle and the ``Inpaint``
    button that dispatches the cropped region to an online LLM inpainter.  A
    single canonical crop state lives in ``DrawingPanel``; both panel instances
    are kept in sync so switching tools never loses the user's crop.
    """

    cropRatioChanged = Signal(str)
    cropModeChanged = Signal(bool)
    inpaintClicked = Signal()
    clearMaskClicked = Signal()

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.llm_active = False

        self.ratio_combo = _shrinkable_combo(ComboBox(self))
        for label, _ratio in RATIO_OPTIONS:
            self.ratio_combo.addItem(label)
        self.ratio_combo.currentTextChanged.connect(self._on_ratio_changed)
        self.mode_check = ConfigCheckBox(self.tr("Crop mode"))
        self.mode_check.toggled.connect(self._on_mode_changed)
        self.inpaint_btn = QPushButton(self.tr("Inpaint"))
        self.inpaint_btn.clicked.connect(self.inpaintClicked.emit)
        self.clear_mask_btn = QPushButton(self.tr("Clear mask"))
        self.clear_mask_btn.setToolTip(
            self.tr("Erase every mask you have drawn inside the crop.")
        )
        self.clear_mask_btn.clicked.connect(self.clearMaskClicked.emit)

        row = QHBoxLayout()
        row.addWidget(ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Crop Ratio")))
        row.addWidget(self.ratio_combo, 1)

        mode_row = QHBoxLayout()
        mode_row.addWidget(self.mode_check)
        mode_row.addStretch()

        button_row = QHBoxLayout()
        button_row.addWidget(self.inpaint_btn)
        button_row.addWidget(self.clear_mask_btn)
        button_row.addStretch()

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        # 内嵌体不缩进：默认布局边距会让这一组比上方字段整体右移 9px。
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addLayout(mode_row)
        layout.addLayout(button_row)
        # Per-model aspect-ratio support reference, shown alongside the crop
        # controls for the online image models the ratio-crop tool talks to.
        # 紧凑表格代替整句说明：窄面板（360px 右栏）里长句换行会被裁掉。
        layout.addWidget(self._build_aspect_table())
        layout.setSpacing(SPACE_3)

        self._update_btn_visibility()

    def _build_aspect_table(self) -> QWidget:
        table = QFrame(self)
        table.setObjectName("InpaintAspectTable")
        table_layout = QVBoxLayout(table)
        table_layout.setContentsMargins(
            SPACE_2, SPACE_2, SPACE_2, SPACE_2
        )
        table_layout.setSpacing(SPACE_1)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(SPACE_2)
        grid.setVerticalSpacing(SPACE_1)
        grid.addWidget(self._aspect_cell(self.tr("Model"), header=True), 0, 0)
        grid.addWidget(
            self._aspect_cell(self.tr("Ratios"), header=True), 0, 1
        )
        for i, (model, ratios) in enumerate(
            (
                ("gpt-image-2", "1:1 · 3:2 · 2:3"),
                ("Nano Banana", "1:1 · 16:9 · 9:16 · 4:3 · 3:4"),
            ),
            start=1,
        ):
            grid.addWidget(self._aspect_cell(model), i, 0)
            grid.addWidget(self._aspect_cell(ratios, wrap=True), i, 1)
        grid.setColumnStretch(1, 1)
        table_layout.addLayout(grid)
        footnote = QLabel(
            self.tr("Other models follow the Nano Banana set."), table
        )
        footnote.setObjectName("InpaintAspectTableNote")
        footnote.setWordWrap(True)
        table_layout.addWidget(footnote)
        return table

    @staticmethod
    def _aspect_cell(
        text: str, header: bool = False, wrap: bool = False
    ) -> QLabel:
        label = QLabel(text)
        label.setObjectName(
            "InpaintAspectTableHeader" if header else "InpaintAspectTableCell"
        )
        if wrap:
            # 换行而不是撑宽面板：窄右栏里长比例串会绕到第二行。
            label.setWordWrap(True)
            label.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
        return label

    # ── public API ──

    def ratio(self) -> str:
        return self.ratio_combo.currentText()

    def mode(self) -> bool:
        return self.mode_check.isChecked()

    def set_ratio(self, label: str):
        idx = self.ratio_combo.findText(label)
        if idx >= 0:
            self.ratio_combo.blockSignals(True)
            self.ratio_combo.setCurrentIndex(idx)
            self.ratio_combo.blockSignals(False)

    def set_mode(self, checked: bool):
        self.mode_check.blockSignals(True)
        self.mode_check.setChecked(bool(checked))
        self.mode_check.blockSignals(False)
        self._update_btn_visibility()

    def set_llm_active(self, active: bool):
        self.llm_active = bool(active)
        self.setVisible(self.llm_active)
        self._update_btn_visibility()

    # ── internal ──

    def _on_ratio_changed(self, label: str):
        self.cropRatioChanged.emit(label)

    def _on_mode_changed(self, checked: bool):
        self._update_btn_visibility()
        self.cropModeChanged.emit(bool(checked))

    def _update_btn_visibility(self):
        self.inpaint_btn.setVisible(self.llm_active)
        self.clear_mask_btn.setVisible(self.llm_active)


class InpaintPanel(Widget):
    thicknessChanged = Signal(int)

    def __init__(self, inpainter_panel: InpaintConfigPanel, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)

        (
            self.thicknessSlider,
            self.thicknessSpinBox,
            thickness_layout,
        ) = _create_thickness_control(self, self.tr("Thickness"))
        self.thicknessSlider.valueChanged.connect(self.on_thickness_changed)
        self.thicknessSpinBox.valueChanged.connect(self.on_thickness_changed)

        shape_label = ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Shape"))
        self.shapeCombobox = _shrinkable_combo(ComboBox(self))
        self.shapeCombobox.addItems(
            [
                self.tr("Circle"),
                self.tr("Rectangle"),
            ]
        )
        self.shapeChanged = self.shapeCombobox.currentIndexChanged
        shape_layout = QHBoxLayout()
        shape_layout.addWidget(shape_label)
        shape_layout.addWidget(self.shapeCombobox)

        self.inpaint_layout = inpaint_layout = QHBoxLayout()
        inpaint_layout.addWidget(ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Inpainter")))
        self.inpainter_panel = inpainter_panel
        # Canvas-local mirror of the settings selector — the real combobox
        # stays in the settings page, so the tool panel cannot share it.
        self.engine_combo = inpainter_panel.create_mirror_selector()
        inpaint_layout.addWidget(self.engine_combo)

        # Brush-specific body (thickness / shape).
        self.brush_widget = Widget()
        brush_layout = QVBoxLayout(self.brush_widget)
        brush_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        brush_layout.setContentsMargins(0, 0, 0, 0)
        brush_layout.addLayout(thickness_layout)
        brush_layout.addLayout(shape_layout)
        brush_layout.setSpacing(SPACE_3)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addLayout(inpaint_layout)
        layout.addWidget(SeparatorWidget())
        layout.addWidget(self.brush_widget)
        layout.setSpacing(SPACE_3)

    # ── brush state ──

    def on_thickness_changed(self, value: int) -> None:
        if self.sender() is self.thicknessSpinBox:
            self.thicknessSlider.setValue(value)
            self.thicknessChanged.emit(value)
            return
        # 滑块（含程序化 setValue）同步输入框；只有用户手势 / 滑块持有焦点才发信号。
        with QSignalBlocker(self.thicknessSpinBox):
            self.thicknessSpinBox.setValue(value)
        if self.thicknessSlider.hasFocus():
            self.thicknessChanged.emit(value)

    def showEvent(self, e) -> None:
        self.engine_combo.sync_items()
        super().showEvent(e)

    @property
    def shape(self):
        return self.shapeCombobox.currentIndex()


class RectPanel(Widget):
    dilate_ksize_changed = Signal()
    method_changed = Signal(int)
    delete_btn_clicked = Signal()
    inpaint_btn_clicked = Signal()

    def __init__(self, inpainter_panel: InpaintConfigPanel, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)

        self.dilate_label = ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Dilate"))
        self.dilate_slider = PaintQSlider()
        self.dilate_slider.setRange(0, 100)
        self.dilate_slider.valueChanged.connect(self.dilate_ksize_changed)
        self.methodComboBox = ComboBox()
        self.methodComboBox.setFixedHeight(CONFIG_COMBOBOX_HEIGHT)
        self.methodComboBox.setFixedWidth(CONFIG_COMBOBOX_SHORT)
        self.methodComboBox.addItems(
            [self.tr("method 1"), self.tr("method 2"), self.tr("Use Existing Mask")]
        )
        self.methodComboBox.activated.connect(self.on_inpaint_seg_method_changed)
        self.autoChecker = ConfigCheckBox(self.tr("Auto"))
        self.autoChecker.setToolTip(self.tr("run inpainting automatically."))
        self.autoChecker.stateChanged.connect(self.on_auto_changed)
        self.inpaint_btn = QPushButton(self.tr("Inpaint"))
        self.inpaint_btn.setToolTip(self.tr("Space"))
        self.inpaint_btn.clicked.connect(self.inpaint_btn_clicked)
        self.delete_btn = QPushButton(self.tr("Delete"))
        self.delete_btn.setToolTip(self.tr("Ctrl+D"))
        self.delete_btn.clicked.connect(self.delete_btn_clicked)
        self.btnlayout = QHBoxLayout()
        self.btnlayout.addWidget(self.inpaint_btn)
        self.btnlayout.addWidget(self.delete_btn)

        self.inpaint_layout = inpaint_layout = QHBoxLayout()
        inpaint_layout.addWidget(ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Inpainter")))
        self.inpainter_panel = inpainter_panel
        # Canvas-local mirror of the settings selector — the real combobox
        # stays in the settings page, so the tool panel cannot share it.
        self.engine_combo = inpainter_panel.create_mirror_selector()
        inpaint_layout.addWidget(self.engine_combo)

        glayout = QGridLayout()
        glayout.addWidget(self.dilate_label, 0, 0)
        glayout.addWidget(self.dilate_slider, 0, 1)
        glayout.addWidget(self.autoChecker, 1, 0)
        glayout.addWidget(self.methodComboBox, 1, 1)

        # Box-select body (mask controls + Inpaint/Delete).
        self.box_select_widget = Widget()
        box_layout = QVBoxLayout(self.box_select_widget)
        box_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        box_layout.setContentsMargins(0, 0, 0, 0)
        box_layout.addLayout(glayout)
        box_layout.addLayout(self.btnlayout)
        # 与画笔 / AI 面板保持同一竖向节奏（原来 8，切工具时行距会突然变紧）。
        box_layout.setSpacing(SPACE_3)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addLayout(inpaint_layout)
        layout.addWidget(SeparatorWidget())
        layout.addWidget(self.box_select_widget)
        layout.setSpacing(SPACE_3)

    def showEvent(self, e) -> None:
        self.engine_combo.sync_items()
        super().showEvent(e)

    def on_inpaint_seg_method_changed(self):
        pcfg.drawpanel.rectool_method = self.methodComboBox.currentIndex()

    def on_auto_changed(self):
        if self.autoChecker.isChecked():
            self.inpaint_btn.hide()
            self.delete_btn.hide()
            pcfg.drawpanel.rectool_auto = True
        else:
            pcfg.drawpanel.rectool_auto = False
            self.inpaint_btn.show()
            self.delete_btn.show()

    def auto(self) -> bool:
        return self.autoChecker.isChecked()

    def post_process_mask(self, mask: np.ndarray) -> np.ndarray:
        if mask is None:
            return None
        ksize = self.dilate_slider.value()
        if ksize == 0:
            return mask
        element = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (2 * ksize + 1, 2 * ksize + 1), (ksize, ksize)
        )
        return cv2.dilate(mask, element)


class AIConfigPanel(Widget):
    """Configuration for the dedicated "AI 修图" canvas tool.

    The online-LLM inpainter is no longer a per-tool engine choice in the
    brush / box dropdown; it is exposed here as its own canvas tool.  Activating
    it reuses the brush and box-select to *only* mark a mask into the LLM crop,
    with a single "Mask" conflict toggle (Brush | Box) switching between the two
    masking modes, each carrying its own settings.
    """

    cropRatioChanged = Signal(str)
    cropModeChanged = Signal(bool)
    inpaintClicked = Signal()
    clearMaskClicked = Signal()
    maskModeChanged = Signal(int)
    thicknessChanged = Signal(int)
    dilateChanged = Signal(int)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)

        # ── LLM profile selector ──
        profile_label = ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Profile"))
        self.profile_combo = _shrinkable_combo(ComboBox(self))
        self.profile_combo.currentTextChanged.connect(self._on_profile_changed)
        profile_layout = QHBoxLayout()
        profile_layout.addWidget(profile_label)
        profile_layout.addWidget(self.profile_combo, 1)

        # ── Image model (editable: 中转站的模型可用性检查常误报，需手填) ──
        model_label = ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Image Model"))
        self.image_model_combo = _shrinkable_combo(
            ConfigComboBox(stretch=True)
        )
        self.image_model_combo.setEditable(True)
        self.image_model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.image_model_combo.lineEdit().setPlaceholderText(self.tr("Model name"))
        self.image_model_combo.activated.connect(self._on_image_model_picked)
        self.image_model_combo.lineEdit().editingFinished.connect(
            self._commit_image_model
        )
        self._syncing_image_model = False
        model_layout = QHBoxLayout()
        model_layout.addWidget(model_label)
        model_layout.addWidget(self.image_model_combo, 1)

        # ── Brush | Box conflict toggle ──
        mask_label = ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Mask"))
        self.mask_combo = _shrinkable_combo(ComboBox(self))
        self.mask_combo.addItems([self.tr("Brush"), self.tr("Box")])
        self.mask_combo.currentIndexChanged.connect(self._on_mask_mode_changed)
        mask_layout = QHBoxLayout()
        mask_layout.addWidget(mask_label)
        mask_layout.addWidget(self.mask_combo, 1)

        # ── Brush settings ──
        (
            self.thicknessSlider,
            self.thicknessSpinBox,
            thickness_layout,
        ) = _create_thickness_control(self, self.tr("Thickness"))
        self.thicknessSlider.valueChanged.connect(self.on_thickness_changed)
        self.thicknessSpinBox.valueChanged.connect(self.on_thickness_changed)

        shape_label = ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Shape"))
        self.shapeCombobox = _shrinkable_combo(ComboBox(self))
        self.shapeCombobox.addItems([self.tr("Circle"), self.tr("Rectangle")])
        self.shapeChanged = self.shapeCombobox.currentIndexChanged
        shape_layout = QHBoxLayout()
        shape_layout.addWidget(shape_label)
        shape_layout.addWidget(self.shapeCombobox)

        self.brush_widget = Widget()
        brush_layout = QVBoxLayout(self.brush_widget)
        brush_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        brush_layout.setContentsMargins(0, 0, 0, 0)
        brush_layout.addLayout(thickness_layout)
        brush_layout.addLayout(shape_layout)
        brush_layout.setSpacing(SPACE_3)

        # ── Box settings ──
        dilate_label = ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Dilate"))
        self.dilate_slider = PaintQSlider()
        self.dilate_slider.setRange(0, 100)
        self.dilate_slider.valueChanged.connect(self.dilateChanged.emit)
        dilate_layout = QHBoxLayout()
        dilate_layout.addWidget(dilate_label)
        dilate_layout.addWidget(self.dilate_slider)

        self.box_widget = Widget()
        box_layout = QVBoxLayout(self.box_widget)
        box_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        box_layout.setContentsMargins(0, 0, 0, 0)
        box_layout.addLayout(dilate_layout)
        box_layout.setSpacing(SPACE_3)

        # ── Ratio-crop controls (shared with the brush / box panels) ──
        self.crop_controls = CropControls()
        self.crop_controls.cropRatioChanged.connect(self.cropRatioChanged.emit)
        self.crop_controls.cropModeChanged.connect(self.cropModeChanged.emit)
        self.crop_controls.inpaintClicked.connect(self.inpaintClicked.emit)
        self.crop_controls.clearMaskClicked.connect(self.clearMaskClicked.emit)

        self._crop_mode_active = False

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addLayout(profile_layout)
        layout.addLayout(model_layout)
        layout.addLayout(mask_layout)
        layout.addWidget(self.brush_widget)
        layout.addWidget(self.box_widget)
        layout.addWidget(SeparatorWidget())
        layout.addWidget(self.crop_controls)
        layout.setSpacing(SPACE_3)

        self._update_mask_body()

    # ── public API ──

    @property
    def mask_mode(self) -> int:
        return self.mask_combo.currentIndex()

    def set_mask_mode(self, mode: int):
        idx = AI_MASK_BOX if mode == AI_MASK_BOX else AI_MASK_BRUSH
        pcfg.drawpanel.ai_mask_mode = idx
        self.mask_combo.blockSignals(True)
        self.mask_combo.setCurrentIndex(idx)
        self.mask_combo.blockSignals(False)
        self._update_mask_body()

    def profile(self) -> str:
        return self.profile_combo.currentText()

    def set_profile(self, name: str):
        idx = self.profile_combo.findText(name)
        if idx >= 0:
            self.profile_combo.blockSignals(True)
            self.profile_combo.setCurrentIndex(idx)
            self.profile_combo.blockSignals(False)

    def refresh_profile_options(self):
        """Populate the profile dropdown from the image-capable profiles."""
        from utils.profile_manager import get_image_profile_names

        names = get_image_profile_names()
        current = self.profile()
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItems(names)
        if current and current in names:
            self.profile_combo.setCurrentText(current)
        self.profile_combo.blockSignals(False)
        self._refresh_image_model_options()

    def _refresh_image_model_options(self):
        """把所选 profile 的生图模型清单灌进可编辑下拉（当前值一定在列）。"""
        from utils.profile_manager import find_profile

        profile = find_profile(self.profile()) or {}
        options = [
            str(option)
            for option in (profile.get("image_model_options") or [])
            if str(option)
        ]
        current = str(profile.get("image_model") or "")
        if current and current not in options:
            options.append(current)
        self._syncing_image_model = True
        try:
            self.image_model_combo.blockSignals(True)
            self.image_model_combo.clear()
            self.image_model_combo.addItems(options)
            self.image_model_combo.setCurrentText(current)
            self.image_model_combo.blockSignals(False)
        finally:
            self._syncing_image_model = False

    def _on_image_model_picked(self, _index: int):
        self._commit_image_model()

    def _commit_image_model(self):
        """写回所选 profile 的 image_model（手填的模型同时记进清单）。"""
        if self._syncing_image_model:
            return
        name = self.profile()
        text = self.image_model_combo.currentText().strip()
        if not name:
            return
        from utils.profile_manager import (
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
        save_all_profiles(profiles)

    def set_brush_config(self, width: int, shape: int):
        self.thicknessSlider.setValue(int(width))
        self.shapeCombobox.setCurrentIndex(int(shape))

    def set_box_config(self, dilate: int):
        self.dilate_slider.setValue(int(dilate))

    def set_crop_mode_active(self, active: bool):
        """Hide the brush / box body while the ratio-crop is being positioned."""
        self._crop_mode_active = bool(active)
        self._update_mask_body()

    # ── crop state passthrough ──

    def crop_ratio(self) -> str:
        return self.crop_controls.ratio()

    def crop_mode(self) -> bool:
        return self.crop_controls.mode()

    def set_crop_state(self, ratio_label: str, crop_mode: bool):
        self.crop_controls.set_ratio(ratio_label)
        self.crop_controls.set_mode(bool(crop_mode))

    # ── internal ──

    def _on_profile_changed(self, name: str):
        llm = pcfg.module.inpainter_params.get("LLMInpaint")
        if isinstance(llm, dict) and isinstance(llm.get("profile"), dict):
            llm["profile"]["value"] = name
            save_config()
        self._refresh_image_model_options()

    def _on_mask_mode_changed(self, idx: int):
        pcfg.drawpanel.ai_mask_mode = AI_MASK_BOX if idx == AI_MASK_BOX else AI_MASK_BRUSH
        self._update_mask_body()
        self.maskModeChanged.emit(pcfg.drawpanel.ai_mask_mode)

    def on_thickness_changed(self, value: int) -> None:
        if self.sender() is self.thicknessSpinBox:
            self.thicknessSlider.setValue(value)
            self.thicknessChanged.emit(value)
            return
        # 滑块（含程序化 setValue）同步输入框；只有用户手势 / 滑块持有焦点才发信号。
        with QSignalBlocker(self.thicknessSpinBox):
            self.thicknessSpinBox.setValue(value)
        if self.thicknessSlider.hasFocus():
            self.thicknessChanged.emit(value)

    def _update_mask_body(self):
        body_visible = not self._crop_mode_active
        self.brush_widget.setVisible(
            body_visible and self.mask_combo.currentIndex() == AI_MASK_BRUSH
        )
        self.box_widget.setVisible(
            body_visible and self.mask_combo.currentIndex() == AI_MASK_BOX
        )

    @property
    def shape(self):
        return self.shapeCombobox.currentIndex()


class DrawingPanel(Widget):
    scale_tool_pos: QPointF = None

    def __init__(
        self, canvas: Canvas, inpainter_panel: InpaintConfigPanel, *args, **kwargs
    ) -> None:
        super().__init__(*args, **kwargs)
        self.module_manager: ModuleManager = None
        self.canvas = canvas
        self.inpaint_stroke: StrokeImgItem = None
        self.rect_inpaint_dict: dict = None
        self.inpaint_mask_array: np.ndarray = None
        self.extracted_imask_array: np.ndarray = None

        border_pen = QPen(INPAINT_BRUSH_COLOR, 3, Qt.PenStyle.DashLine)
        self.inpaint_mask_item: PixmapItem = PixmapItem(border_pen)
        self.scale_circle = QGraphicsEllipseItem()

        canvas.finish_painting.connect(self.on_finish_painting)
        canvas.finish_erasing.connect(self.on_finish_erasing)
        canvas.ctrl_relesed.connect(self.on_canvasctrl_released)
        canvas.begin_scale_tool.connect(self.on_begin_scale_tool)
        canvas.scale_tool.connect(self.on_scale_tool)
        canvas.end_scale_tool.connect(self.on_end_scale_tool)
        canvas.scalefactor_changed.connect(self.on_canvas_scalefactor_changed)
        canvas.end_create_rect.connect(self.on_end_create_rect)

        self.currentTool: DrawToolCheckBox = None
        self.handTool = DrawToolCheckBox()
        self.handTool.setObjectName("DrawHandTool")
        self.handTool.checked.connect(self.on_use_handtool)
        self.handTool.stateChanged.connect(self.on_handchecker_changed)
        self.inpaintTool = DrawToolCheckBox()
        self.inpaintTool.setObjectName("DrawInpaintTool")
        self.inpaintTool.checked.connect(self.on_use_inpainttool)
        self.inpaintConfigPanel = InpaintPanel(inpainter_panel)
        self.inpaintConfigPanel.thicknessChanged.connect(self.setInpaintToolWidth)
        self.inpaintConfigPanel.shapeChanged.connect(self.setInpaintShape)
        self.crop_rect_item = CropRectItem(parent=self.canvas.baseLayer)
        self.crop_rect_item.setVisible(False)
        self.crop_rect_item.on_released = self._on_crop_rect_released
        self._crop_ratio = 16.0 / 9.0
        self._crop_ratio_label = "16:9"
        self._crop_mode = False
        self._crop_active = False
        # Whether a crop has been established (so the rect stays visible as the
        # generation range even after crop mode is closed) — set on first LLM
        # use and cleared when the inpainter is not LLM or the page changes.
        self._crop_setup = False
        # Accumulated user mask (full-image uint8 0/255) built from brush strokes
        # and box-selects, clipped to the crop. Consumed by the one-shot crop
        # inpaint; reset after dispatch / page change / Delete.
        self._crop_mask_array: np.ndarray = None

        self.rectTool = DrawToolCheckBox()
        self.rectTool.setObjectName("DrawRectTool")
        self.rectTool.checked.connect(self.on_use_recttool)
        self.rectTool.stateChanged.connect(self.on_rectchecker_changed)
        self.rectPanel = RectPanel(inpainter_panel)
        self.rectPanel.inpaint_btn_clicked.connect(self.on_rect_inpaintbtn_clicked)
        self.rectPanel.delete_btn_clicked.connect(self.on_rect_deletebtn_clicked)
        self.rectPanel.dilate_ksize_changed.connect(self.on_rectool_ksize_changed)

        self.aiTool = DrawToolCheckBox()
        self.aiTool.setObjectName("DrawAiTool")
        self.aiTool.checked.connect(self.on_use_aitool)
        self.aiConfigPanel = AIConfigPanel()
        self.aiConfigPanel.cropRatioChanged.connect(self._on_crop_ratio_changed)
        self.aiConfigPanel.cropModeChanged.connect(self._on_crop_mode_changed)
        self.aiConfigPanel.inpaintClicked.connect(self.runInpaint)
        self.aiConfigPanel.clearMaskClicked.connect(self._on_clear_crop_mask)
        self.aiConfigPanel.maskModeChanged.connect(self.on_ai_mask_mode_changed)
        self.aiConfigPanel.thicknessChanged.connect(self.on_ai_thickness_changed)
        self.aiConfigPanel.dilateChanged.connect(self.on_ai_dilate_changed)
        self.aiConfigPanel.shapeChanged.connect(self.on_ai_shape_changed)

        toolboxlayout = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        toolboxlayout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        toolboxlayout.addWidget(self.handTool)
        toolboxlayout.addWidget(self.inpaintTool)
        toolboxlayout.addWidget(self.rectTool)
        toolboxlayout.addWidget(self.aiTool)

        self.canvas.painting_pen = QPen(
            Qt.GlobalColor.black,
            1,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        self.canvas.erasing_pen = QPen(
            Qt.GlobalColor.black,
            1,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        self.inpaint_pen = QPen(
            INPAINT_BRUSH_COLOR,
            1,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )

        self.toolConfigStackwidget = QStackedWidget()
        self.toolConfigStackwidget.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Minimum
        )
        self.toolConfigStackwidget.addWidget(self.inpaintConfigPanel)
        self.toolConfigStackwidget.addWidget(self.rectPanel)
        self.toolConfigStackwidget.addWidget(self.aiConfigPanel)
        self.qwenPaddingPanel = QwenPaddingPanel(self)
        self.qwenPaddingPanel.setVisible(False)
        inpainter_panel.module_changed.connect(self._on_inpainter_changed)

        self.maskTransperancySlider = PaintQSlider()
        self.maskTransperancySlider.valueChanged.connect(
            self.canvas.setMaskTransparencyBySlider
        )
        masklayout = QHBoxLayout()
        masklayout.addWidget(ToolNameLabel(TOOL_LABEL_WIDTH, self.tr("Mask Opacity")))
        masklayout.addWidget(self.maskTransperancySlider)

        # 左缘窄栏（功能图标，浮层面板锚定其左侧画布区，同文本区
        # scenetext_manager 的 format_row 模式）：修复历史入口不占
        # 工具行的激活态，与四个编辑工具平行
        from ui.panel_rail import PanelRail

        body = QWidget(self)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(SPACE_1, SPACE_1, SPACE_1, SPACE_1)
        layout.setSpacing(SPACE_2)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.rail = PanelRail(self)
        outer.addWidget(self.rail)
        outer.addWidget(body, 1)
        self.install_history_launcher()

        layout.addLayout(toolboxlayout)
        layout.addWidget(SeparatorWidget())
        layout.addWidget(self.toolConfigStackwidget)
        layout.addWidget(self.qwenPaddingPanel)
        layout.addWidget(SeparatorWidget())
        layout.addLayout(masklayout)
        layout.addWidget(SeparatorWidget())
        ps_layout = QHBoxLayout()
        self.psEditBtn = QPushButton(self.tr("Edit in Photoshop"))
        self.psEditBtn.clicked.connect(self.on_edit_in_photoshop)
        self.psRefreshBtn = QPushButton(self.tr("Refresh from Photoshop"))
        self.psRefreshBtn.clicked.connect(self.on_refresh_from_photoshop)
        ps_layout.addWidget(self.psEditBtn)
        ps_layout.addWidget(self.psRefreshBtn)
        layout.addLayout(ps_layout)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self._sync_crop_controls()
        self._update_qwen_padding_visibility()
        self._update_crop_active()

    def _on_inpainter_changed(self, *args):
        self._update_qwen_padding_visibility()

    def _qwen_selected(self) -> bool:
        selected = self.inpaintConfigPanel.inpainter_panel.module_combobox.currentText()
        if not selected:
            selected = pcfg.module.inpainter
        return selected == QWEN_INPAINTER_KEY

    def _qwen_active(self) -> bool:
        return pcfg.module.inpainter == QWEN_INPAINTER_KEY

    def _update_qwen_padding_visibility(self) -> None:
        visible = (
            self._qwen_selected()
            and self.currentTool in (self.inpaintTool, self.rectTool)
        )
        self.qwenPaddingPanel.setVisible(visible)

    def setCurrentToolByName(self, tool_name: str):
        try:
            set_method = f"on_use_{tool_name}tool"
            set_method = getattr(self, set_method)
            set_method()
            if self.currentTool is not None:
                self.currentTool.setChecked(True)
        except Exception:
            LOGGER.error(f"{set_method} not found in drawing panel")

    def shortcutSetCurrentToolByName(self, tool_name: str):
        if self.isVisible():
            self.setCurrentToolByName(tool_name)

    def setShortcutTip(self, tool_name: str, shortcut: str):
        try:
            tool = f"{tool_name}Tool"
            tool: QStackedWidget = getattr(self, tool)
            tool.setToolTip(f"{shortcut}")
        except Exception:
            LOGGER.error(f"{tool} not found in drawing panel")

    def initDLModule(self, module_manager: ModuleManager):
        self.module_manager = module_manager
        module_manager.canvas_inpaint_finished.connect(self.on_inpaint_finished)
        module_manager.canvas_inpaint_failed.connect(self.on_inpaint_failed)
        module_manager.ai_inpaint_progress.connect(self.on_ai_inpaint_progress)
        module_manager.inpaint_thread.inpaint_failed.connect(self.on_inpaint_failed)

    def setInpaintToolWidth(self, width):
        self.inpaint_pen.setWidthF(width)
        pcfg.drawpanel.inpainter_width = width
        if self.isVisible():
            self.setInpaintCursor()

    def setInpaintShape(self, shape: int):
        self.setInpaintCursor()
        pcfg.drawpanel.inpainter_shape = shape
        self.canvas.painting_shape = shape

    def on_use_handtool(self) -> None:
        if self.currentTool is not None and self.currentTool != self.handTool:
            self.currentTool.setChecked(False)
        self.currentTool = self.handTool
        pcfg.drawpanel.current_tool = ImageEditMode.HandTool
        self.canvas.clear_canvas_cursor()
        self.canvas.gv.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self._update_crop_active()

    def on_use_inpainttool(self) -> None:
        if self.currentTool is not None and self.currentTool != self.inpaintTool:
            self.currentTool.setChecked(False)
        self.currentTool = self.inpaintTool
        pcfg.drawpanel.current_tool = ImageEditMode.InpaintTool
        self.canvas.painting_pen = self.inpaint_pen
        self.canvas.erasing_pen = self.inpaint_pen
        self.canvas.painting_shape = self.inpaintConfigPanel.shape
        self.toolConfigStackwidget.setCurrentWidget(self.inpaintConfigPanel)
        if self.isVisible():
            self.canvas.gv.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.setInpaintCursor()
        self._update_crop_active()

    def on_use_recttool(self) -> None:
        if self.currentTool is not None and self.currentTool != self.rectTool:
            self.currentTool.setChecked(False)
        self.currentTool = self.rectTool
        pcfg.drawpanel.current_tool = ImageEditMode.RectTool
        self.toolConfigStackwidget.setCurrentWidget(self.rectPanel)
        self.canvas.gv.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setCrossCursor()
        self._update_crop_active()

    def on_use_aitool(self) -> None:
        if self.currentTool is not None and self.currentTool != self.aiTool:
            self.currentTool.setChecked(False)
        self.currentTool = self.aiTool
        pcfg.drawpanel.current_tool = ImageEditMode.AITool
        self.canvas.painting_pen = self.inpaint_pen
        self.canvas.erasing_pen = self.inpaint_pen
        self.canvas.painting_shape = self.aiConfigPanel.shape
        self.aiConfigPanel.refresh_profile_options()
        self.aiConfigPanel.set_brush_config(
            pcfg.drawpanel.inpainter_width, pcfg.drawpanel.inpainter_shape
        )
        self.aiConfigPanel.set_box_config(pcfg.drawpanel.recttool_dilate_ksize)
        self.toolConfigStackwidget.setCurrentWidget(self.aiConfigPanel)
        if self.isVisible():
            self.canvas.gv.setDragMode(QGraphicsView.DragMode.NoDrag)
            self._update_ai_cursor()
        self._update_crop_active()

    def _update_ai_cursor(self):
        """Apply the cursor matching the AI tool's current mask mode."""
        if self._ai_mask_brush():
            self.setInpaintCursor()
        else:
            self.setCrossCursor()

    def on_ai_mask_mode_changed(self, mode: int):
        if self.currentTool == self.aiTool:
            self._update_ai_cursor()
            self._update_crop_active()

    def on_ai_thickness_changed(self, width):
        self.setInpaintToolWidth(width)
        if self.currentTool == self.aiTool and self.isVisible():
            self.setInpaintCursor()

    def on_ai_shape_changed(self, shape):
        self.canvas.painting_shape = shape
        pcfg.drawpanel.inpainter_shape = shape
        if self.currentTool == self.aiTool and self.isVisible():
            self.setInpaintCursor()

    def on_ai_dilate_changed(self, ksize):
        pcfg.drawpanel.recttool_dilate_ksize = ksize
        # The AI box-select post-processes its mask through the shared
        # RectPanel.post_process_mask, which reads RectPanel's own slider — mirror
        # the value so AI-box masking honours the same dilate setting.
        self.rectPanel.dilate_slider.setValue(ksize)

    def set_config(self, config: DrawPanelConfig):
        self.setInpaintToolWidth(config.inpainter_width)
        self.inpaintConfigPanel.thicknessSlider.setValue(int(config.inpainter_width))
        self.inpaintConfigPanel.shapeCombobox.setCurrentIndex(config.inpainter_shape)
        self._set_crop_config(config.inpaint_crop_ratio, config.inpaint_crop_mode)

        self.rectPanel.dilate_slider.setValue(config.recttool_dilate_ksize)
        self.rectPanel.autoChecker.setChecked(config.rectool_auto)
        self.rectPanel.methodComboBox.setCurrentIndex(config.rectool_method)
        self.qwenPaddingPanel.set_padding(config.qwen_padding)
        self._update_qwen_padding_visibility()

        # AI tool configuration
        self.aiConfigPanel.set_mask_mode(config.ai_mask_mode)
        ai_profile = self._ai_profile_value()
        if ai_profile:
            self.aiConfigPanel.set_profile(ai_profile)

        if config.current_tool == ImageEditMode.HandTool:
            self.handTool.setChecked(True)
        elif config.current_tool == ImageEditMode.InpaintTool:
            self.inpaintTool.setChecked(True)
        elif config.current_tool == ImageEditMode.RectTool:
            self.rectTool.setChecked(True)
        elif config.current_tool == ImageEditMode.AITool:
            self.aiTool.setChecked(True)

    def _ai_profile_value(self) -> str:
        llm = pcfg.module.inpainter_params.get("LLMInpaint")
        if isinstance(llm, dict) and isinstance(llm.get("profile"), dict):
            return llm["profile"].get("value", "")
        return ""

    def get_pen_cursor(
        self,
        pen_color: QColor = None,
        pen_size=None,
        draw_shape=True,
        shape=PenShape.Circle,
    ) -> QCursor:
        cross_size = 31
        cross_len = cross_size // 4
        thickness = 3
        if pen_color is None:
            pen_color = self.inpaint_pen.color()
        if pen_size is None:
            pen_size = self.inpaint_pen.width()
        pen_size *= self.canvas.scale_factor
        map_size = max(cross_size + 7, pen_size)
        cursor_center = map_size // 2
        pen_radius = pen_size // 2
        pen_color.setAlpha(127)
        pen = QPen(
            pen_color,
            thickness,
            Qt.PenStyle.DotLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        pen.setDashPattern([3, 6])
        if pen_size < 20:
            pen.setStyle(Qt.PenStyle.SolidLine)

        cur_pixmap = QPixmap(QSizeF(map_size, map_size).toSize())
        cur_pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(cur_pixmap)
        painter.setPen(pen)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if draw_shape:
            shape_rect = QRectF(
                cursor_center - pen_radius + thickness,
                cursor_center - pen_radius + thickness,
                pen_size - 2 * thickness,
                pen_size - 2 * thickness,
            )
            if shape == PenShape.Circle:
                painter.drawEllipse(shape_rect)
            elif shape == PenShape.Rectangle:
                painter.drawRect(shape_rect)
            else:
                raise NotImplementedError
            # elif shape == PenShape.Triangle:
            # painter.drawPolygon
        cross_left = (map_size - 1 - cross_size) // 2
        cross_right = map_size - cross_left

        pen = QPen(Qt.GlobalColor.white, 5, Qt.PenStyle.SolidLine)
        painter.setPen(pen)
        cross_hline0 = QLineF(
            cross_left, cursor_center, cross_left + cross_len, cursor_center
        )
        cross_hline1 = QLineF(
            cross_right - cross_len, cursor_center, cross_right, cursor_center
        )
        cross_vline0 = QLineF(
            cursor_center, cross_left, cursor_center, cross_left + cross_len
        )
        cross_vline1 = QLineF(
            cursor_center, cross_right - cross_len, cursor_center, cross_right
        )
        painter.drawLines([cross_hline0, cross_hline1, cross_vline0, cross_vline1])
        pen.setWidth(3)
        pen.setColor(Qt.GlobalColor.black)
        painter.setPen(pen)
        painter.drawLines([cross_hline0, cross_hline1, cross_vline0, cross_vline1])
        painter.end()
        return QCursor(cur_pixmap)

    def on_incre_pensize(self):
        self.scalePen(1.1)

    def on_decre_pensize(self):
        self.scalePen(0.9)
        pass

    def scalePen(self, scale_factor):
        if self._brush_active():
            val = self.inpaint_pen.widthF()
            new_val = round(int(val * scale_factor))
            if scale_factor > 1:
                new_val = max(val + 1, new_val)
            else:
                new_val = min(val - 1, new_val)
            if self.currentTool == self.aiTool:
                self.aiConfigPanel.thicknessSlider.setValue(int(new_val))
            else:
                self.inpaintConfigPanel.thicknessSlider.setValue(int(new_val))
            self.setInpaintToolWidth(new_val)

    def showEvent(self, event) -> None:
        if self.currentTool is not None:
            self.currentTool.setChecked(False)
            self.currentTool.setChecked(True)
        # 切回绘制模式按开合记忆恢复修复历史浮层（同文本区
        # on_textpanel_visibility 语义：至多恢复一个，这里仅一个）
        if self.history_launcher is not None and (
            self.history_launcher.isChecked() or pcfg.inpaint_history_dock_open
        ):
            self._ensure_history_dock().open_panel()
        return super().showEvent(event)

    def on_finish_painting(self, stroke_item: StrokeImgItem):
        stroke_item.finishPainting()
        if not self.canvas.imgtrans_proj.img_valid:
            self.canvas.removeItem(stroke_item)
            return
        if self._brush_active():
            self.inpaint_stroke = stroke_item
            if self._is_crop_masking():
                # In LLM crop-mask mode a brush stroke only marks the region to
                # be replaced — accumulate the mask and do NOT dispatch a
                # per-stroke repair (the crop "Inpaint" sends them all at once).
                self._accumulate_stroke_mask(stroke_item)
                return
            if self.canvas.gv.ctrl_pressed:
                return
            else:
                self.runInpaint()

    def on_finish_erasing(self, stroke_item: StrokeImgItem):
        stroke_item.finishPainting()
        # inpainted-erasing logic is essentially the same as inpainting
        if self._brush_active():
            if self._is_crop_masking():
                # In LLM crop-mask mode a right-drag erases part of the mask
                # (the inverse of marking) instead of editing the image.
                rect, mask, _ = stroke_item.clip(mask_only=True)
                self.canvas.removeItem(stroke_item)
                self.inpaint_stroke = None
                if mask is not None:
                    self._erase_crop_mask(rect, mask)
                    self._update_crop_mask_preview()
                return
            rect, mask, _ = stroke_item.clip(mask_only=True)
            if mask is None:
                self.canvas.removeItem(stroke_item)
                return
            mask = 255 - mask
            mask_h, mask_w = mask.shape[:2]
            mask_x, mask_y = rect[0], rect[1]
            inpaint_rect = [mask_x, mask_y, mask_w + mask_x, mask_h + mask_y]
            origin = self.canvas.imgtrans_proj.img_array
            origin = origin[
                inpaint_rect[1] : inpaint_rect[3], inpaint_rect[0] : inpaint_rect[2]
            ]
            inpainted = self.canvas.imgtrans_proj.inpainted_array
            inpainted = inpainted[
                inpaint_rect[1] : inpaint_rect[3], inpaint_rect[0] : inpaint_rect[2]
            ]
            inpaint_mask = self.canvas.imgtrans_proj.mask_array[
                inpaint_rect[1] : inpaint_rect[3], inpaint_rect[0] : inpaint_rect[2]
            ]
            # no inpainted need to be erased
            if inpaint_mask.sum() == 0:
                self.canvas.removeItem(stroke_item)
                return
            mask = cv2.bitwise_and(mask, inpaint_mask)
            inpaint_mask = np.zeros_like(inpainted)
            inpaint_mask[mask > 0] = 1
            erased_img = inpaint_mask * inpainted + (1 - inpaint_mask) * origin
            self.canvas.push_undo_command(
                InpaintUndoCommand(self.canvas, erased_img, mask, inpaint_rect)
            )
            self.canvas.removeItem(stroke_item)

    # ── Online-LLM crop tool ──

    def _ai_active(self) -> bool:
        """Whether the dedicated "AI 修图" tool is the current tool."""
        return self.currentTool == self.aiTool

    def _ai_mask_brush(self) -> bool:
        """AI mode is masking with the brush (vs. box-select)."""
        return pcfg.drawpanel.ai_mask_mode == AI_MASK_BRUSH

    def _brush_active(self) -> bool:
        """The inpaint brush is the active masking tool (normal or AI)."""
        return self.currentTool == self.inpaintTool or (
            self.currentTool == self.aiTool and self._ai_mask_brush()
        )

    def _rect_active(self) -> bool:
        """The box-select is the active masking tool (normal or AI)."""
        return self.currentTool == self.rectTool or (
            self.currentTool == self.aiTool and not self._ai_mask_brush()
        )

    def _inpainter_is_llm(self) -> bool:
        # The online-LLM inpainter is reached only through the AI tool (it is
        # filtered from the local-engine dropdown), so "LLM active" == "AI tool
        # active".  Kept alongside the old name for callers that still gate the
        # busy overlay / crop visibility on the engine.
        return self._ai_active()

    def _crop_tool_active(self) -> bool:
        """Whether the current tool (or the pre-activation state) hosts a crop."""
        return self.currentTool is None or self.currentTool in (
            self.inpaintTool,
            self.rectTool,
            self.aiTool,
        )

    def _is_crop_masking(self) -> bool:
        """LLM crop-mask mode: a crop exists, so brush/box-select only mark masks."""
        return (
            self._inpainter_is_llm()
            and self._crop_setup
            and self._crop_tool_active()
        )

    def _on_crop_ratio_changed(self, label: str):
        self._crop_ratio_label = label
        self._crop_ratio = ratio_from_label(label)
        self.crop_rect_item.setRatio(self._crop_ratio)
        pcfg.drawpanel.inpaint_crop_ratio = label
        self._sync_crop_controls()

    def _on_crop_mode_changed(self, checked: bool):
        self._crop_mode = bool(checked)
        pcfg.drawpanel.inpaint_crop_mode = self._crop_mode
        if checked:
            # Enabling crop mode establishes the crop; keep it visible as the
            # generation range after it is turned off.
            self._crop_setup = True
        self._sync_crop_controls()
        self._update_crop_active()

    def _set_crop_config(self, ratio_label: str, crop_mode: bool):
        self._crop_ratio_label = ratio_label or "16:9"
        self._crop_ratio = ratio_from_label(self._crop_ratio_label)
        self._crop_mode = bool(crop_mode)
        self.crop_rect_item.setRatio(self._crop_ratio)
        self._sync_crop_controls()
        self._update_crop_active()

    def _sync_crop_controls(self):
        # The online-LLM crop lives only on the AI tool's panel now (it is
        # filtered out of the brush / box engine dropdown), so a single
        # authoritative copy on AIConfigPanel mirrors the DrawingPanel state.
        if not hasattr(self, "aiConfigPanel"):
            return
        is_llm = self._inpainter_is_llm()
        self.aiConfigPanel.crop_controls.set_llm_active(is_llm)
        self.aiConfigPanel.crop_controls.set_ratio(self._crop_ratio_label)
        self.aiConfigPanel.crop_controls.set_mode(self._crop_mode)

    def _tool_natural_mode(self) -> int:
        if self.currentTool is self.aiTool:
            # AI mode reuses the brush / box-select to mark masks only.
            return (
                ImageEditMode.InpaintTool
                if self._ai_mask_brush()
                else ImageEditMode.RectTool
            )
        if self.currentTool is self.inpaintTool:
            return ImageEditMode.InpaintTool
        if self.currentTool is self.rectTool:
            return ImageEditMode.RectTool
        if self.currentTool is self.handTool:
            return ImageEditMode.HandTool
        return ImageEditMode.NONE

    def _tool_supports_crop(self) -> bool:
        return self.currentTool in (self.inpaintTool, self.rectTool, self.aiTool)

    def _apply_canvas_mode(self):
        # The tool's canvas mode must not leak onto the text-edit page (or the
        # startup sequence before the panel is first shown): while the panel is
        # hidden the canvas parks at NONE. showEvent re-checks the current
        # tool, which lands back here and re-applies the real mode.
        if not self.isVisible():
            self.canvas.image_edit_mode = ImageEditMode.NONE
        elif self._crop_active:
            self.canvas.image_edit_mode = ImageEditMode.CropMode
        else:
            self.canvas.image_edit_mode = self._tool_natural_mode()

    def _update_crop_active(self):
        # Only drop crop mode when a concrete tool is active but cannot host a
        # crop (hand). During config load the tool is activated afterwards,
        # so currentTool is still None here — never reset the persisted state.
        if (
            self.currentTool is not None
            and self._crop_mode
            and not self._tool_supports_crop()
        ):
            self._crop_mode = False
            pcfg.drawpanel.inpaint_crop_mode = False
            self._sync_crop_controls()
        is_llm = self._inpainter_is_llm()
        is_crop_tool = self._crop_tool_active()
        # "crop active" = the rect is being POSITIONED (editable, painting off,
        # tool body hidden). Once crop mode is closed the rect freezes but stays
        # visible as the generation range.  In LLM mode a crop always exists.
        self._crop_active = self._crop_mode and is_llm and is_crop_tool
        if is_llm and not self._crop_setup:
            self._crop_setup = True
        if not is_llm:
            self._crop_setup = False
            self._reset_crop_mask()
        self.crop_rect_item.set_editable(self._crop_active)
        # Re-assert the AI panel's crop-control visibility AND body visibility
        # from the CURRENT llm state on every call (the module combobox can be
        # set during config load with blockSignals, so module_changed may never
        # fire — see 2026-08-24).
        if hasattr(self, "aiConfigPanel"):
            self.aiConfigPanel.crop_controls.set_llm_active(is_llm)
            self.aiConfigPanel.set_crop_mode_active(self._crop_active)
        self._apply_canvas_mode()
        self._update_crop_visibility()
        self._update_qwen_padding_visibility()

    def _update_crop_visibility(self):
        is_crop_tool = self._crop_tool_active()
        # The crop frame belongs to the online-LLM repair tool; it must only
        # render while that tool's panel is on screen (draw-board mode). When
        # the panel is hidden (text-edit / text-block modes) the current tool
        # stays aiTool so the rect would otherwise linger as a stray overlay on
        # the canvas — gate it on the panel being visible too.
        show = (
            self.isVisible()
            and self._inpainter_is_llm()
            and self._crop_setup
            and is_crop_tool
        )
        self.crop_rect_item.setVisible(show)
        if show and self.crop_rect_item.rect().width() <= 2:
            self._place_crop_default()
        if show and self.isVisible():
            # Crop editing is its own non-painting state; park the canvas on a
            # plain arrow cursor so no brush cursor can leak through the dashed
            # crop border.  While frozen (masking) keep the tool's own cursor.
            self.canvas.gv.setDragMode(QGraphicsView.DragMode.NoDrag)
            if self._crop_active:
                self.canvas.gv.setCursor(Qt.CursorShape.ArrowCursor)

    def _place_crop_default(self):
        pr = self.canvas.baseLayer.rect()
        width, height = pr.width(), pr.height()
        if width <= 2 or height <= 2:
            return
        ratio = self._crop_ratio
        w = min(width, height * ratio)
        h = w / ratio
        self.crop_rect_item.set_pixel_rect(
            (width - w) / 2, (height - h) / 2, (width + w) / 2, (height + h) / 2
        )

    def _crop_inpaint_dict(self) -> dict:
        x0, y0, x1, y1 = self.crop_rect_item.pixel_rect()
        if x1 - x0 <= 2 or y1 - y0 <= 2:
            return None
        img_arr = self.canvas.imgtrans_proj.inpainted_array
        img = np.array(img_arr[y0:y1, x0:x1], copy=True)
        # Use the accumulated user mask clipped to the crop.  Only the marked
        # pixels get the regenerated content merged back; the rest of the crop
        # is preserved.  If nothing was marked, fall back to the full crop so a
        # bare "Inpaint" still regenerates the whole rectangle.
        mask = None
        if self._crop_mask_array is not None:
            m = self._crop_mask_array[y0:y1, x0:x1]
            if m.sum() > 0:
                mask = np.array(m, copy=True)
        if mask is None:
            mask = np.full((y1 - y0, x1 - x0), 255, np.uint8)
        return {"img": img, "mask": mask, "inpaint_rect": [x0, y0, x1, y1]}

    def _accumulate_stroke_mask(self, stroke_item: StrokeImgItem):
        """Merge a finished brush stroke's mask into the crop composite."""
        rect, mask, _ = stroke_item.clip(mask_only=True)
        self.canvas.removeItem(stroke_item)
        self.inpaint_stroke = None
        if mask is None:
            return
        self._merge_crop_mask(rect, mask)
        self._update_crop_mask_preview()

    def _merge_crop_mask(self, rect, mask):
        """OR a region-local mask (``rect=[x, y, w, h]``) into the crop composite.

        The composite lives in full-image coordinates and every region is
        clipped to the crop rectangle, since anything outside the crop was not
        sent to the API and cannot be repaired (2026-08-24).
        """
        proj = self.canvas.imgtrans_proj
        if not proj.img_valid:
            return
        if self._crop_mask_array is None:
            self._crop_mask_array = np.zeros(
                proj.inpainted_array.shape[:2], np.uint8
            )
        x, y, w, h = rect
        x0, y0, x1, y1 = self.crop_rect_item.pixel_rect()
        sx0, sy0 = max(x, x0), max(y, y0)
        sx1, sy1 = min(x + w, x1), min(y + h, y1)
        if sx1 <= sx0 or sy1 <= sy0:
            return  # entirely outside the crop — nothing to keep
        sub = np.asarray(mask[sy0 - y : sy1 - y, sx0 - x : sx1 - x])
        region = self._crop_mask_array[sy0:sy1, sx0:sx1]
        np.maximum(region, sub, out=region)

    def _update_crop_mask_preview(self):
        """Show the crop-local composite mask as a pink overlay on the canvas."""
        if self._crop_mask_array is None:
            if (
                self.inpaint_mask_item is not None
                and self.inpaint_mask_item.scene() == self.canvas
            ):
                self.canvas.removeItem(self.inpaint_mask_item)
            return
        x0, y0, x1, y1 = self.crop_rect_item.pixel_rect()
        if x1 - x0 <= 2 or y1 - y0 <= 2:
            return
        m = self._crop_mask_array[y0:y1, x0:x1]
        if m.sum() == 0:
            if (
                self.inpaint_mask_item is not None
                and self.inpaint_mask_item.scene() == self.canvas
            ):
                self.canvas.removeItem(self.inpaint_mask_item)
            return
        preview = np.zeros((y1 - y0, x1 - x0, 4), dtype=np.uint8)
        preview[:, :, [0, 2, 3]] = (m[:, :, np.newaxis] // 2).astype(np.uint8)
        self.inpaint_mask_item.setPixmap(ndarray2pixmap(preview))
        self.inpaint_mask_item.setParentItem(self.canvas.baseLayer)
        self.inpaint_mask_item.setPos(x0, y0)
        if self.inpaint_mask_item.scene() != self.canvas:
            self.canvas.addItem(self.inpaint_mask_item)
        self.inpaint_mask_item.show()

    def _reset_crop_mask(self):
        """Clear the accumulated crop mask and its canvas preview."""
        self._crop_mask_array = None
        if (
            self.inpaint_mask_item is not None
            and self.inpaint_mask_item.scene() == self.canvas
        ):
            self.canvas.removeItem(self.inpaint_mask_item)

    def _on_crop_rect_released(self):
        # The crop was just moved/resized; re-clip the composite preview to it.
        self._update_crop_mask_preview()

    # ── Mask erase / clear ─────────────────────────────────────────────

    def _erase_crop_mask(self, rect, mask):
        """Subtract a region-local erase stroke (``rect=[x, y, w, h]``) from the
        crop composite, clipped to the crop rectangle."""
        if self._crop_mask_array is None:
            return
        x, y, w, h = rect
        x0, y0, x1, y1 = self.crop_rect_item.pixel_rect()
        sx0, sy0 = max(x, x0), max(y, y0)
        sx1, sy1 = min(x + w, x1), min(y + h, y1)
        if sx1 <= sx0 or sy1 <= sy0:
            return
        sub = np.asarray(mask[sy0 - y : sy1 - y, sx0 - x : sx1 - x])
        region = self._crop_mask_array[sy0:sy1, sx0:sx1]
        region[sub > 0] = 0

    def _on_clear_crop_mask(self):
        """Wipe the whole accumulated crop mask (Clear mask button)."""
        self._reset_crop_mask()

    # ── Busy / finished indicator over the canvas ──────────────────────

    def _show_busy_overlay(self):
        if not self._inpainter_is_llm():
            return
        notification.activity("llm-inpaint", True, self.tr("Inpainting..."))

    def on_ai_inpaint_progress(self, info: dict):
        """Refresh the LLM-inpaint busy badge with elapsed time + server status.

        Runs on the GUI thread (Qt bridges the worker-thread signal). ``info``
        carries optional ``elapsed``/``progress``/``preceding`` from the poll, so
        only the fields the server actually returned are shown.
        """
        suffix_parts = []
        elapsed = info.get("elapsed")
        if isinstance(elapsed, (int, float)):
            suffix_parts.append(f"{int(elapsed)}s")
        progress = info.get("progress")
        if progress is not None:
            suffix_parts.append(self.tr("{0}%").format(int(progress)))
        preceding = info.get("preceding")
        if isinstance(preceding, int) and preceding > 0:
            suffix_parts.append(f"{self.tr('queued')} {int(preceding)}")
        suffix = " · ".join(suffix_parts)
        label = self.tr("Inpainting...")
        if suffix:
            label = f"{label} {suffix}"
        notification.activity("llm-inpaint", True, label)

    def _hide_busy_overlay(self, done: bool = False):
        notification.activity("llm-inpaint", False)
        if done:
            notification.toast(self.tr("Inpainting finished"), kind="success")

    def _notify_inpaint_busy(self):
        """A repair is already running — briefly explain why the click was ignored."""
        if notification.is_active("llm-inpaint") or not self._inpainter_is_llm():
            return
        notification.toast(
            self.tr("A repair is still in progress. Please wait."), kind="warning"
        )

    def _qwen_padded_request(self, inpaint_dict: dict) -> dict:
        """按 Qwen 上下文边距把局部修复请求扩成带参考画面的裁剪窗。"""
        page = self.canvas.imgtrans_proj.inpainted_array
        rect = list(inpaint_dict["inpaint_rect"])
        x1, y1, x2, y2 = rect
        alpha_bounds = None
        if page.shape[2:] == (4,):
            h, w = page.shape[:2]
            alpha_bounds = (
                qwen_inpaint_window(rect, w, h, QwenPadding(minimum=0))
                if self.currentTool is self.rectTool
                else enlarge_window(rect, w, h)
            )
        img, mask, bounds, alpha_region = inpaint_crop(
            page,
            inpaint_dict["mask"],
            rect,
            pcfg.drawpanel.qwen_padding,
            alpha_bounds=alpha_bounds,
        )
        request = dict(inpaint_dict)
        request["img"] = img
        request["mask"] = mask
        request["inpaint_rect"] = bounds
        request["edit_rect"] = rect
        if alpha_region is not None:
            request["alpha_region"] = alpha_region
        return request

    def _rect_context_request(self, inpaint_dict: dict) -> dict:
        """Give local rectangle inpainters surrounding context; commit the selection only."""
        page = self.canvas.imgtrans_proj.inpainted_array
        rect = list(inpaint_dict["inpaint_rect"])
        alpha_bounds = rect if page.shape[2:] == (4,) else None
        img, mask, bounds, alpha_region = inpaint_crop(
            page,
            inpaint_dict["mask"],
            rect,
            _RECT_PADDING,
            alpha_bounds=alpha_bounds,
        )
        request = dict(inpaint_dict)
        request["img"] = img
        request["mask"] = mask
        request["inpaint_rect"] = bounds
        request["edit_rect"] = rect
        if alpha_region is not None:
            request["alpha_region"] = alpha_region
        return request

    def runInpaint(self, inpaint_dict=None):

        if inpaint_dict is None and self._is_crop_masking():
            crop = self._crop_inpaint_dict()
            if crop is None:
                return
            # Only drop the accumulated mask once the request is actually handed
            # to the thread; if the thread is busy we keep the mask so the user
            # can retry, and tell them why.
            if not self.module_manager.canvas_inpaint(crop, inpainter="LLMInpaint"):
                self._notify_inpaint_busy()
                return
            self.clearInpaintItems()
            self._reset_crop_mask()
            self._apply_canvas_mode()
            self._show_busy_overlay()
            return

        if inpaint_dict is None:
            if self.inpaint_stroke is None:
                return
            elif self.inpaint_stroke.parentItem() is None:
                logger.warning("inpainting goes wrong")
                self.clearInpaintItems()
                return

            rect, mask, _ = self.inpaint_stroke.clip(mask_only=True)
            if mask is None:
                self.clearInpaintItems()
                return
            # we need to enlarge the mask window a bit to get better results
            mask_h, mask_w = mask.shape[:2]
            mask_x, mask_y = rect[0], rect[1]
            img = self.canvas.imgtrans_proj.inpainted_array
            inpaint_rect = [mask_x, mask_y, mask_w + mask_x, mask_h + mask_y]
            if self._qwen_active():
                inpaint_dict = self._qwen_padded_request(
                    {"img": img, "mask": mask, "inpaint_rect": inpaint_rect}
                )
            else:
                rect_enlarged = enlarge_window(inpaint_rect, img.shape[1], img.shape[0])
                top = mask_y - rect_enlarged[1]
                bottom = rect_enlarged[3] - inpaint_rect[3]
                left = mask_x - rect_enlarged[0]
                right = rect_enlarged[2] - inpaint_rect[2]

                mask = cv2.copyMakeBorder(
                    mask, top, bottom, left, right, cv2.BORDER_CONSTANT, value=0
                )
                inpaint_rect = rect_enlarged
                img = img[
                    inpaint_rect[1] : inpaint_rect[3], inpaint_rect[0] : inpaint_rect[2]
                ]
                inpaint_dict = {"img": img, "mask": mask, "inpaint_rect": inpaint_rect}
        elif self._qwen_active():
            inpaint_dict = self._qwen_padded_request(inpaint_dict)

        self.canvas.image_edit_mode = ImageEditMode.NONE
        if not self.module_manager.canvas_inpaint(inpaint_dict):
            self._notify_inpaint_busy()
            return
        self._show_busy_overlay()

    def on_inpaint_finished(self, inpaint_dict):
        inpainted = inpaint_dict["inpainted"]
        inpaint_rect = inpaint_dict["inpaint_rect"]
        mask_array = self.canvas.imgtrans_proj.mask_array
        new_mask = inpaint_dict["mask"]
        mask = cv2.bitwise_or(
            new_mask,
            mask_array[
                inpaint_rect[1] : inpaint_rect[3], inpaint_rect[0] : inpaint_rect[2]
            ],
        )
        # The online-LLM inpainter regenerates the WHOLE crop, so the returned
        # image differs everywhere.  Merge back only where the user marked
        # (new_mask); everywhere else keep the crop's current pixels so the
        # unmarked part of the generation is discarded.  Local inpainters already
        # preserve unmarked pixels, so this is a no-op for them.
        src = inpaint_dict.get("img")
        if src is not None and new_mask is not None:
            try:
                if new_mask.shape[:2] == inpainted.shape[:2] == src.shape[:2]:
                    mask3 = new_mask[..., None]
                    inpainted = np.where(mask3 > 0, inpainted, src).astype(
                        inpainted.dtype
                    )
            except Exception:
                pass
        self.canvas.push_undo_command(
            InpaintUndoCommand(self.canvas, inpainted, mask, inpaint_rect)
        )
        self.clearInpaintItems()
        self._hide_busy_overlay(done=True)

    def on_inpaint_failed(self):
        if self._brush_active() and self.inpaint_stroke is not None:
            self.clearInpaintItems()
        self._hide_busy_overlay(done=False)

    def on_canvasctrl_released(self):
        # Ctrl+release finalizes a brush stroke's mask into an inpaint. In LLM
        # crop-mask mode a stroke only accumulates (no per-stroke dispatch) and
        # the crop is sent via its Inpaint button, so ignore the shortcut here
        # to avoid a stray crop dispatch.
        if (
            self.isVisible()
            and self._brush_active()
            and not self._is_crop_masking()
        ):
            self.runInpaint()

    def on_begin_scale_tool(self, pos: QPointF):

        if self._brush_active():
            circle_pen = QPen(self.inpaint_pen)
        else:
            return
        pen_radius = circle_pen.widthF() / 2 * self.canvas.scale_factor

        r, g, b, a = circle_pen.color().getRgb()

        circle_pen.setWidth(3)
        circle_pen.setStyle(Qt.PenStyle.DashLine)
        circle_pen.setDashPattern([3, 6])
        self.scale_circle.setPen(circle_pen)
        self.scale_circle.setBrush(QBrush(QColor(r, g, b, 127)))
        self.scale_circle.setPos(pos - QPointF(pen_radius, pen_radius))
        pen_size = 2 * pen_radius
        self.scale_circle.setRect(0, 0, pen_size, pen_size)
        self.scale_tool_pos = pos - QPointF(pen_size, pen_size)
        self.canvas.addItem(self.scale_circle)
        self.scale_circle.setCursor(self.get_pen_cursor(draw_shape=False))

    def setCrossCursor(self) -> None:
        if not self.isVisible() or not self._rect_active():
            return
        self.canvas.set_canvas_cursor(self.get_pen_cursor(draw_shape=False))

    def on_scale_tool(self, pos: QPointF):
        if self.scale_tool_pos is None:
            return
        radius = pos.x() - self.scale_tool_pos.x()
        radius = max(
            min(radius, MAX_PEN_SIZE * self.canvas.scale_factor),
            MIN_PEN_SIZE * self.canvas.scale_factor,
        )
        self.scale_circle.setRect(0, 0, radius, radius)

    def on_end_scale_tool(self):
        if self.scale_tool_pos is None:
            return
        circle_size = int(self.scale_circle.rect().width() / self.canvas.scale_factor)
        self.scale_tool_pos = None
        self.canvas.removeItem(self.scale_circle)

        if self._brush_active():
            self.setInpaintToolWidth(circle_size)
            if self.currentTool == self.aiTool:
                self.aiConfigPanel.thicknessSlider.setValue(circle_size)
                self.aiConfigPanel.shapeCombobox.setCurrentIndex(
                    self.aiConfigPanel.shape
                )
            else:
                self.inpaintConfigPanel.thicknessSlider.setValue(circle_size)
            self.setInpaintCursor()

    def on_canvas_scalefactor_changed(self):
        if not self.isVisible():
            return
        if self._brush_active():
            self.setInpaintCursor()

    def setInpaintCursor(self) -> None:
        if not self.isVisible() or not self._brush_active():
            return
        cur_shape = (
            self.aiConfigPanel.shape
            if self.currentTool == self.aiTool
            else self.inpaintConfigPanel.shape
        )
        self.canvas.set_canvas_cursor(
            self.get_pen_cursor(
                INPAINT_BRUSH_COLOR,
                self.inpaint_pen.width(),
                shape=cur_shape,
            )
        )

    def on_handchecker_changed(self):
        if self.handTool.isChecked():
            self.toolConfigStackwidget.hide()
        else:
            self.toolConfigStackwidget.show()

    def on_end_create_rect(self, rect: QRectF, mode: int):
        if self._rect_active():
            self.canvas.image_edit_mode = ImageEditMode.NONE
            img = self.canvas.imgtrans_proj.inpainted_array
            im_h, im_w = img.shape[:2]

            xyxy = [
                rect.x(),
                rect.y(),
                rect.x() + rect.width(),
                rect.y() + rect.height(),
            ]
            xyxy = np.array(xyxy)
            xyxy[[0, 2]] = np.clip(xyxy[[0, 2]], 0, im_w - 1)
            xyxy[[1, 3]] = np.clip(xyxy[[1, 3]], 0, im_h - 1)
            x1, y1, x2, y2 = xyxy.astype(np.int64)
            if y2 - y1 < 2 or x2 - x1 < 2:
                self.canvas.image_edit_mode = ImageEditMode.RectTool
                return
            if mode == 0:
                im = np.copy(img[y1:y2, x1:x2])
                maskseg_method = get_maskseg_method()
                inpaint_mask_array, ballon_mask, bub_dict = maskseg_method(
                    im, mask=self.canvas.imgtrans_proj.mask_array[y1:y2, x1:x2]
                )
                mask = self.rectPanel.post_process_mask(inpaint_mask_array)

                if self._is_crop_masking():
                    # In LLM crop-mask mode a box-select marks the region to be
                    # replaced — accumulate its segmented mask into the crop
                    # composite and do NOT dispatch a per-box repair.  Restore
                    # RectTool so the user can keep boxing more masks.
                    self.canvas.image_edit_mode = ImageEditMode.RectTool
                    self._merge_crop_mask([x1, y1, x2 - x1, y2 - y1], mask)
                    self._update_crop_mask_preview()
                    self.setCrossCursor()
                    return

                bground_rgb = bub_dict["bground_rgb"]
                need_inpaint = bub_dict["need_inpaint"]

                inpaint_dict = {
                    "img": im,
                    "mask": mask,
                    "inpaint_rect": [x1, y1, x2, y2],
                }
                inpaint_dict["need_inpaint"] = need_inpaint
                inpaint_dict["bground_rgb"] = bground_rgb
                inpaint_dict["ballon_mask"] = ballon_mask
                user_preview_mask = np.zeros(
                    (mask.shape[0], mask.shape[1], 4), dtype=np.uint8
                )
                user_preview_mask[:, :, [0, 2, 3]] = (
                    mask[:, :, np.newaxis] / 2
                ).astype(np.uint8)
                self.inpaint_mask_item.setPixmap(ndarray2pixmap(user_preview_mask))
                self.inpaint_mask_item.setParentItem(self.canvas.baseLayer)
                self.inpaint_mask_item.setPos(x1, y1)
                if self.rectPanel.auto():
                    self.inpaintRect(inpaint_dict, immediate=True)
                    return
                else:
                    self.inpaint_mask_array = inpaint_mask_array
                    self.rect_inpaint_dict = inpaint_dict
            else:  # erasing
                if self._is_crop_masking():
                    # Box erase in LLM crop-mask mode clears the mask over the
                    # box region rather than undoing image pixels.
                    self._erase_crop_mask(
                        [x1, y1, x2 - x1, y2 - y1],
                        np.full((y2 - y1, x2 - x1), 255, np.uint8),
                    )
                    self._update_crop_mask_preview()
                    self.canvas.image_edit_mode = ImageEditMode.RectTool
                    self.setCrossCursor()
                    return
                mask = np.zeros((y2 - y1, x2 - x1), dtype=np.uint8)
                erased = self.canvas.imgtrans_proj.img_array[y1:y2, x1:x2]
                self.canvas.push_undo_command(
                    InpaintUndoCommand(self.canvas, erased, mask, [x1, y1, x2, y2])
                )
                self.canvas.image_edit_mode = ImageEditMode.RectTool
            self.setCrossCursor()

    def inpaintRect(self, inpaint_dict: dict, *, immediate: bool = False) -> None:
        # Consume the selection before dispatch. Space can repeat while the
        # preview is still visible, including during module preparation.
        self.rect_inpaint_dict = None
        self.inpaint_mask_array = None
        img = inpaint_dict["img"]
        mask = inpaint_dict["mask"]
        need_inpaint = inpaint_dict.get("need_inpaint", True)
        bground_rgb = inpaint_dict.get("bground_rgb", [255, 255, 255])
        inpainter = pcfg.module.inpainter
        if not immediate:
            page = self.canvas.imgtrans_proj.inpainted_array
            x1, y1, x2, y2 = inpaint_dict["inpaint_rect"]
            if not np.array_equal(img, page[y1:y2, x1:x2]):
                LOGGER.info(
                    "Draw inpaint result discarded: source image changed, rectangle=%s",
                    inpaint_dict["inpaint_rect"],
                )
                self.clearInpaintItems()
                return
        if (
            not need_inpaint
            and pcfg.module.check_need_inpaint
            and not is_promptable_inpainter(inpainter)
        ):
            bg_pixel_value = [bground_rgb[ii] for ii in range(3)]
            # 只覆盖修复掩膜内的像素（#1364）：inpaint_dict 里的 ballon_mask
            # 是气泡轮廓，通常大于掩膜，按轮廓填会把半透明气泡整只涂平。
            fill_areas = np.where(mask > 127)
            if len(img.shape) == 3 and img.shape[2] == 4:
                avg_alpha = np.mean(img[fill_areas][..., 3])
                avg_alpha = 0 if avg_alpha < 127 else avg_alpha
                bg_pixel_value.append(avg_alpha)
            bg_pixel_value = np.array(np.round(bg_pixel_value), dtype=np.uint8)
            img[fill_areas] = bg_pixel_value
            self.canvas.push_undo_command(
                InpaintUndoCommand(
                    self.canvas,
                    img,
                    mask,
                    inpaint_dict["inpaint_rect"],
                    merge_existing_mask=True,
                )
            )
            self.clearInpaintItems()
        else:
            if inpainter == QWEN_INPAINTER_KEY:
                request = inpaint_dict
            elif inpainter == "LLMInpaint":
                request = inpaint_dict
            else:
                request = self._rect_context_request(inpaint_dict)
            self.runInpaint(inpaint_dict=request)

    def on_rect_inpaintbtn_clicked(self):
        # In LLM crop-mask mode the box-select's Inpaint button (and Space)
        # dispatches the one-shot crop repair — the box body has no per-box
        # dispatch here.  Otherwise it drives the box-select inpaint as usual.
        if self._is_crop_masking():
            self.runInpaint()
            return
        if self.rect_inpaint_dict is not None:
            self.inpaintRect(self.rect_inpaint_dict)

    def on_rect_deletebtn_clicked(self):
        if self._is_crop_masking():
            self._reset_crop_mask()
            return
        self.clearInpaintItems()

    def on_rectool_ksize_changed(self):
        pcfg.drawpanel.recttool_dilate_ksize = self.rectPanel.dilate_slider.value()
        if (
            self.currentTool != self.rectTool
            or self.inpaint_mask_array is None
            or self.inpaint_mask_item is None
        ):
            return
        mask = self.rectPanel.post_process_mask(self.inpaint_mask_array)
        self.rect_inpaint_dict["mask"] = mask
        user_preview_mask = np.zeros((mask.shape[0], mask.shape[1], 4), dtype=np.uint8)
        user_preview_mask[:, :, [0, 2, 3]] = (mask[:, :, np.newaxis] / 2).astype(
            np.uint8
        )
        self.inpaint_mask_item.setPixmap(ndarray2pixmap(user_preview_mask))

    def on_rectchecker_changed(self):
        if not self.rectTool.isChecked():
            self.clearInpaintItems()

    def hideEvent(self, e) -> None:
        self.clearInpaintItems()
        # 修复历史浮层随面板隐藏（保留开合记忆与图标勾选，切回恢复）
        if self.history_dock is not None and not self.history_dock.isHidden():
            self.history_dock.hide_keep_state()
        # The crop frame lives on the canvas scene; hiding the panel leaves the
        # current tool as aiTool so without this the rect would stay visible in
        # text-edit / text-block modes. Re-evaluate it on hide.
        self._update_crop_visibility()
        return super().hideEvent(e)

    def clearInpaintItems(self):

        self.rect_inpaint_dict = None
        self.inpaint_mask_array = None
        if self._is_crop_masking():
            # In LLM crop-mask mode the accumulated composite is consumed by the
            # one-shot crop inpaint (which resets it), not by tool switches — so
            # keep it (and its preview) across tool changes.
            self._update_crop_mask_preview()
        elif self.inpaint_mask_item is not None:
            if self.inpaint_mask_item.scene() == self.canvas:
                self.canvas.removeItem(self.inpaint_mask_item)

        if self.inpaint_stroke is not None:
            if self.inpaint_stroke.scene() == self.canvas:
                self.canvas.removeItem(self.inpaint_stroke)
            self.inpaint_stroke = None

        # Restore whichever mode is active for the current tool — including a
        # live crop mode (CropMode), which must survive a crop "Inpaint" run.
        self._apply_canvas_mode()

    def handle_page_changed(self):
        self.clearInpaintItems()
        # The crop is preserved across pages (same ratio), but the accumulated
        # mask only applies to the page it was drawn on — drop it.
        self._reset_crop_mask()
        # Re-place the crop centered if the page's image size changed (e.g. it
        # was tiny before the image loaded).
        self._update_crop_visibility()
        # 修复历史过滤视图按当前页过滤，切页即空、回页恢复（3b）
        if self._history_panel is not None:
            self._history_panel.model.rebuild()

    def install_history_launcher(self):
        """修复历史入口（阶段4-3b）：左缘窄栏图标 + 硬连接浮层（RailDockPanel），
        与文本区各 dock 同款；内容 = 全局栈的当前页过滤视图，非第二份栈；
        涂鸦栈历史仍无入口（页级、切页即丢，维持拍板）。dock 惰性创建——
        构造期控件树未挂进主窗口，宿主/锚点解析不可靠。"""
        from ui.panel_rail import RailLauncherButton

        self._history_panel = None
        self.history_dock = None
        self.history_launcher = RailLauncherButton("rail_history")
        self.history_launcher.setToolTip(self.tr("Inpaint History"))
        self.history_launcher.toggled.connect(self._on_history_launcher_toggled)
        self.rail.add_launcher(self.history_launcher)

    def _ensure_history_dock(self):
        if self.history_dock is None:
            from ui.custom_widget import RailDockPanel
            from ui.history_panel import HistoryPanel

            self._history_panel = HistoryPanel(image_filter=True)
            self.history_dock = RailDockPanel(
                self.tr("Inpaint History"),
                self._history_panel,
                rail=self.rail,
                config_open="inpaint_history_dock_open",
            )
            self.history_dock.closed.connect(self._on_history_dock_closed)
        return self.history_dock

    def _on_history_launcher_toggled(self, checked: bool):
        if checked:
            self._ensure_history_dock().open_panel()
        elif self.history_dock is not None:
            self.history_dock.close_panel()

    def _on_history_dock_closed(self):
        from qtpy.QtCore import QSignalBlocker

        if self.history_launcher.isChecked():
            with QSignalBlocker(self.history_launcher):
                self.history_launcher.setChecked(False)

    # ── Photoshop external editing ──────────────────────────────────────

    @staticmethod
    def _find_photoshop_path_registry():
        """Locate Photoshop.exe via Windows Registry.

        Returns the full path string, or ``None`` if not found.
        """
        try:
            import winreg
        except ImportError:
            return None

        # 1) App Paths — most reliable when set by the installer
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Photoshop.exe",
            ) as key:
                path = winreg.QueryValue(key, None)
                if path and osp.exists(path):
                    return osp.normpath(path)
        except OSError:
            pass

        # 2) Adobe Photoshop versioned key — iterate to find the latest
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Adobe\Photoshop",
            ) as key:
                versions = []
                i = 0
                while True:
                    try:
                        versions.append(winreg.EnumKey(key, i))
                        i += 1
                    except OSError:
                        break
                versions.sort(reverse=True)
                for ver in versions:
                    try:
                        with winreg.OpenKey(key, f"{ver}\\ApplicationPath") as vkey:
                            path = winreg.QueryValue(vkey, None)
                            if path and osp.exists(path):
                                return osp.normpath(path)
                    except OSError:
                        continue
        except OSError:
            pass

        return None

    def on_edit_in_photoshop(self):
        """Save the current inpainted image as PNG and open it in Photoshop."""
        proj = self.canvas.imgtrans_proj
        if not proj.img_valid or proj.current_img is None:
            create_info_dialog(
                self.tr("No project or image is open. Open a project first.")
            )
            return

        # Resolve Photoshop path
        ps_path = pcfg.drawpanel.photoshop_path
        if not ps_path or not osp.exists(ps_path):
            found = self._find_photoshop_path_registry()
            if found:
                ps_path = found
                pcfg.drawpanel.photoshop_path = found
            else:
                create_info_dialog(
                    self.tr("Photoshop was not found.\n\nPlease set the path in:\nSettings → App → Photoshop Path")
                )
                return

        # Write the current inpainted image as PNG
        inpainted_dir = proj.inpainted_dir()
        os.makedirs(inpainted_dir, exist_ok=True)
        basename = osp.splitext(proj.current_img)[0]
        png_path = osp.join(inpainted_dir, f"{basename}.png")

        imwrite(png_path, proj.inpainted_array, ext=".png")

        # Launch Photoshop (detached — we don't wait for it)
        if not QProcess.startDetached(ps_path, [png_path]):
            create_info_dialog(
                self.tr("Failed to launch Photoshop. Please check the path in Settings.")
            )

    def on_refresh_from_photoshop(self):
        """Reload the PNG that Photoshop saved back into the project."""
        proj = self.canvas.imgtrans_proj
        if not proj.img_valid or proj.current_img is None:
            return

        basename = osp.splitext(proj.current_img)[0]
        png_path = osp.join(proj.inpainted_dir(), f"{basename}.png")

        if not osp.exists(png_path):
            create_info_dialog(
                self.tr("No edited image found. Please save your changes in Photoshop first.")
            )
            return

        edited = imread(png_path)
        if edited is None:
            create_info_dialog(
                self.tr("Failed to read the edited image file.")
            )
            return

        # Photoshop may save PNG with an alpha channel (RGBA).
        # Drop it to match project's 3-channel inpainted_array.
        if edited.ndim == 3 and edited.shape[-1] == 4:
            edited = np.ascontiguousarray(edited[..., :3])

        h, w = proj.img_array.shape[:2]
        eh, ew = edited.shape[:2]
        if eh != h or ew != w:
            create_info_dialog(
                self.tr("Image dimensions changed. Please undo in Photoshop and save again with the original dimensions.")
            )
            return

        # Create an undo command for the full image so the user can revert
        full_rect = [0, 0, w, h]
        full_mask = np.ones((h, w), dtype=np.uint8)
        undo_cmd = InpaintUndoCommand(
            self.canvas, edited, full_mask, full_rect
        )
        self.canvas.push_undo_command(undo_cmd)

        # Persist to the configured intermediate format too
        proj.save_inpainted(proj.current_img, proj.inpainted_array)

        # Note: canvas.updateLayers() is already called inside
        # InpaintUndoCommand.redo() pushed above, so the display is fresh.
