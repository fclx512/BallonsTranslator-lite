from typing import Callable

from qtpy.QtCore import QCoreApplication, QLocale, QSignalBlocker, Qt, Signal
from qtpy.QtGui import QDoubleValidator
from qtpy.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from modules import (
    DEFAULT_DEVICE,
    GET_VALID_INPAINTERS,
    GET_VALID_OCR,
    GET_VALID_TEXTDETECTORS,
    GET_VALID_TRANSLATORS,
    GPUINTENSIVE_SET,
    BaseTranslator,
)
from utils.design_tokens import SPACE_1, SPACE_2, SPACE_3, SPACE_4
from utils.logger import logger as LOGGER
from utils.shared import (
    CONFIG_COMBOBOX_HEIGHT,
    CONFIG_COMBOBOX_LONG,
    size2width,
)

from .custom_widget import (
    ConfigComboBox,
    ConfigLineEdit,
    ConfigTextEdit,
    NoArrowsSpinBox,
    PaintQSlider,
    ParamComboBox,
    ParamNameLabel,
)
from .custom_widget.view_panel import add_section_card
from .model_intros import intro_for


class ParamCheckGroup(QWidget):
    paramwidget_edited = Signal(str, dict)

    def __init__(self, param_key, check_group: dict, parent=None) -> None:
        super().__init__(parent=parent)
        self.param_key = param_key
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.label2widget = {}
        ncols = 3
        for ii, (k, v) in enumerate(check_group.items()):
            checker = QCheckBox(text=k, parent=self)
            checker.setObjectName('ParamCheckBox')
            checker.setChecked(v)
            layout.addWidget(checker, ii // ncols, ii % ncols)
            self.label2widget[k] = checker
            checker.clicked.connect(self.on_checker_clicked)

    def on_checker_clicked(self):
        new_state_dict = {}
        w = QCheckBox()
        for k, w in self.label2widget.items():
            new_state_dict[k] = w.isChecked()
        self.paramwidget_edited.emit(self.param_key, new_state_dict)


class ParamLineEditor(ConfigLineEdit):
    paramwidget_edited = Signal(str, str)

    def __init__(
        self, param_key: str, force_digital, size="short", *args, **kwargs
    ) -> None:
        super().__init__(*args, **kwargs)
        self.param_key = param_key
        self.setFixedWidth(size2width(size))
        self.setFixedHeight(CONFIG_COMBOBOX_HEIGHT)
        self.textChanged.connect(self.on_text_changed)

        if force_digital:
            validator = QDoubleValidator()
            # 小数点始终按 C locale 解析，避免非英文 locale 下把 "0.5" 判非法
            # （上游 73741cf）。
            validator.setLocale(QLocale.c())
            notation = getattr(
                QDoubleValidator, "Notation", QDoubleValidator
            )
            validator.setNotation(notation.StandardNotation)
            self.setValidator(validator)

    def on_text_changed(self):
        self.paramwidget_edited.emit(self.param_key, self.text())


class ParamEditor(ConfigTextEdit):
    paramwidget_edited = Signal(str, str)

    def __init__(self, param_key: str, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.param_key = param_key

        if param_key == "chat sample":
            self.setFixedWidth(int(CONFIG_COMBOBOX_LONG * 1.2))
            self.setFixedHeight(200)
        else:
            self.setFixedWidth(CONFIG_COMBOBOX_LONG)
            self.setFixedHeight(100)
        # self.setFixedHeight(CONFIG_COMBOBOX_HEIGHT)
        self.textChanged.connect(self.on_text_changed)

    def on_text_changed(self):
        self.paramwidget_edited.emit(self.param_key, self.text())

    def setText(self, text: str):
        self.setPlainText(text)

    def text(self):
        return self.toPlainText()


class ParamCheckerBox(QWidget):
    checker_changed = Signal(bool)
    paramwidget_edited = Signal(str, str)

    def __init__(self, param_key: str, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.param_key = param_key
        self.checker = QCheckBox()
        self.checker.setObjectName('ParamCheckBox')
        name_label = ParamNameLabel(param_key)
        hlayout = QHBoxLayout(self)
        hlayout.addWidget(name_label)
        hlayout.addWidget(self.checker)
        hlayout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.checker.stateChanged.connect(self.on_checker_changed)

    def on_checker_changed(self):
        is_checked = self.checker.isChecked()
        self.checker_changed.emit(is_checked)
        checked = "true" if is_checked else "false"
        self.paramwidget_edited.emit(self.param_key, checked)


class ParamCheckBox(QCheckBox):
    paramwidget_edited = Signal(str, bool)

    def __init__(self, param_key: str, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setObjectName('ParamCheckBox')
        self.param_key = param_key
        self.stateChanged.connect(self.on_checker_changed)

    def on_checker_changed(self):
        self.paramwidget_edited.emit(self.param_key, self.isChecked())


class _DefaultLastSpinBox(NoArrowsSpinBox):
    """Step through 1..maximum, then the saved default (0), like the slider."""

    def stepBy(self, steps: int) -> None:
        self.interpretText()
        end = self.maximum() + 1
        position = (self.value() or end) + steps * self.singleStep()
        position = min(end, max(1, position))
        self.setValue(0 if position == end else position)

    def stepEnabled(self):
        flags = QAbstractSpinBox.StepEnabledFlag
        enabled = flags.StepNone
        if not self.isReadOnly():
            if self.value() != 1:
                enabled |= flags.StepDownEnabled
            if self.value() != 0:
                enabled |= flags.StepUpEnabled
        return enabled


class ParamIntSlider(QWidget):
    """Bounded integer param edited by a slider or an exact number field.

    An optional ``zero_is_default`` makes 0 sit at the right end of the
    slider and display as "Default".
    """

    paramwidget_edited = Signal(str, int)

    def __init__(self, param_key: str, spec: dict, label: str) -> None:
        super().__init__()
        self.param_key = param_key
        self.zero_is_default = bool(spec.get("zero_is_default", False))
        self.slider = PaintQSlider(parent=self)
        self.editor = (
            _DefaultLastSpinBox(self) if self.zero_is_default else NoArrowsSpinBox(self)
        )
        self.slider.setAccessibleName(label)
        self.editor.setAccessibleName(label)
        self.setFixedWidth(size2width("short"))
        self.slider.show_hover_value = False
        self.slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.editor.setRange(spec["minimum"], spec["maximum"])
        if self.zero_is_default:
            self.editor.setSpecialValueText(self.tr("Default"))
            self.slider.setRange(1, spec["maximum"] + 1)
        else:
            self.slider.setRange(spec["minimum"], spec["maximum"])
        value = int(spec["value"])
        self.editor.setValue(value)
        self.slider.setValue(
            self.slider.maximum() if self.zero_is_default and value == 0 else value
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_2)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.editor)
        self.slider.valueChanged.connect(self._on_slider_changed)
        self.editor.valueChanged.connect(self._on_editor_changed)

    def _on_slider_changed(self, value: int) -> None:
        self.editor.setValue(
            0 if self.zero_is_default and value == self.slider.maximum() else value
        )

    def _on_editor_changed(self, value: int) -> None:
        self.slider.setValue(
            self.slider.maximum() if self.zero_is_default and value == 0 else value
        )
        self.paramwidget_edited.emit(self.param_key, value)


def get_param_display_name(param_key: str, param_dict: dict = None):
    if param_dict is not None and isinstance(param_dict, dict):
        if "display_name" in param_dict:
            return param_dict["display_name"]
    if param_key == "device":
        return QCoreApplication.translate("ParamWidget", "Device")
    if param_key == "max_new_tokens":
        return QCoreApplication.translate("ParamWidget", "Maximum output length")
    return param_key


class ParamPushButton(QPushButton):
    paramwidget_edited = Signal(str, str)

    def __init__(self, param_key: str, param_dict: dict = None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.param_key = param_key
        self.setText(get_param_display_name(param_key, param_dict))
        self.clicked.connect(self.on_clicked)

    def on_clicked(self):
        self.paramwidget_edited.emit(self.param_key, "")


class ParamWidget(QWidget):
    paramwidget_edited = Signal(str, dict)

    def __init__(self, params, scrollWidget: QWidget = None, exclude_keys=None, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self._exclude_keys = set(exclude_keys or [])
        layout = QHBoxLayout(self)
        self.param_layout = param_layout = QGridLayout()
        param_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        param_layout.setContentsMargins(0, 0, 0, 0)
        param_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        # Give the label column a uniform minimum width so controls in the
        # second column line up across different parameter names.
        param_layout.setColumnMinimumWidth(0, 160)
        param_layout.setColumnStretch(1, 1)
        layout.addLayout(param_layout)
        layout.addStretch(-1)

        if "description" in params:
            self.setToolTip(self.tr(params["description"]))

        for ii, param_key in enumerate(params):
            if param_key == "description" or param_key.startswith("_") or param_key in self._exclude_keys:
                continue
            display_param_name = param_key
            param_dict = None

            require_label = True
            is_str = isinstance(params[param_key], str)
            is_digital = isinstance(params[param_key], float) or isinstance(
                params[param_key], int
            )
            param_widget = None

            if isinstance(params[param_key], bool):
                param_widget = ParamCheckBox(param_key)
                val = params[param_key]
                param_widget.setChecked(val)
                param_widget.paramwidget_edited.connect(self.on_paramwidget_edited)

            elif is_str or is_digital:
                param_widget = ParamLineEditor(param_key, force_digital=is_digital)
                val = params[param_key]
                if is_digital:
                    val = str(val)
                param_widget.setText(val)
                param_widget.paramwidget_edited.connect(self.on_paramwidget_edited)

            elif isinstance(params[param_key], dict):
                param_dict = params[param_key]
                display_param_name = get_param_display_name(param_key, param_dict)
                if "display_name" in param_dict:
                    display_param_name = self.tr(display_param_name)
                value = params[param_key]["value"]
                param_widget = None  # Ensure initialization
                param_type = (
                    param_dict["type"] if "type" in param_dict else "line_editor"
                )
                flush_btn = param_dict.get("flush_btn", False)
                path_selector = param_dict.get("path_selector", False)
                param_size = param_dict.get("size", "short")
                if param_type == "selector":
                    if "url" in param_key:
                        size = size2width("median")
                    else:
                        size = size2width(param_size)

                    param_widget = ParamComboBox(
                        param_key,
                        param_dict["options"],
                        size=size,
                        scrollWidget=scrollWidget,
                        flush_btn=flush_btn,
                        path_selector=path_selector,
                    )

                    if param_key == "device" and DEFAULT_DEVICE == "cpu":
                        param_dict["value"] = "cpu"
                        d_idx = 0
                        for device in param_dict["options"]:
                            if device in GPUINTENSIVE_SET:
                                model = param_widget.model()
                                item = model.item(d_idx, 0)
                                item.setEnabled(False)
                            d_idx += 1
                    param_widget.setCurrentText(str(value))
                    param_widget.setEditable(param_dict.get("editable", False))

                elif param_type == "editor":
                    param_widget = ParamEditor(param_key)
                    param_widget.setText(value)

                elif param_type == "int_slider":
                    param_widget = ParamIntSlider(param_key, param_dict, display_param_name)

                elif param_type == "checkbox":
                    param_widget = ParamCheckBox(param_key)
                    if isinstance(value, str):
                        value = value.lower().strip() == "true"
                        params[param_key]["value"] = value
                    param_widget.setChecked(value)

                elif param_type == "pushbtn":
                    param_widget = ParamPushButton(param_key, param_dict)
                    require_label = False

                elif param_type == "line_editor":
                    param_widget = ParamLineEditor(param_key, force_digital=is_digital)
                    param_widget.setText(str(value))

                elif param_type == "check_group":
                    param_widget = ParamCheckGroup(param_key, check_group=value)

                if param_widget is not None:
                    param_widget.paramwidget_edited.connect(self.on_paramwidget_edited)

            if (
                param_widget is not None
                and param_dict is not None
                and "description" in param_dict
            ):
                param_widget.setToolTip(self.tr(param_dict["description"]))

            widget_idx = 0
            if require_label:
                param_label = ParamNameLabel(display_param_name)
                param_label.setWordWrap(True)
                if param_dict is not None and "description" in param_dict:
                    param_label.setToolTip(self.tr(param_dict["description"]))

                # label_above: place label above widget spanning full grid width.
                # Used for long-form editors (chat sample, prompts, etc.).
                if (
                    param_dict is not None
                    and param_dict.get("label_above", False)
                    and param_widget is not None
                ):
                    row_widget = QWidget()
                    row_widget.setObjectName("ParamLabelAboveRow")
                    row_layout = QVBoxLayout(row_widget)
                    row_layout.setContentsMargins(0, 0, 0, 0)
                    row_layout.setSpacing(SPACE_1)
                    row_layout.addWidget(param_label)
                    row_layout.addWidget(param_widget)
                    param_layout.addWidget(row_widget, ii, 0, 1, 2)
                    continue

                param_layout.addWidget(param_label, ii, 0)
                widget_idx = 1
            if param_widget is not None:
                pw_lo = None
                if hasattr(param_widget, "flush_btn") or hasattr(
                    param_widget, "path_select_btn"
                ):
                    pw_lo = QHBoxLayout()
                    pw_lo.addWidget(param_widget)
                if hasattr(param_widget, "flush_btn"):
                    pw_lo.addWidget(param_widget.flush_btn)
                    param_widget.flushbtn_clicked.connect(self.on_flushbtn_clicked)
                if hasattr(param_widget, "path_select_btn"):
                    pw_lo.addWidget(param_widget.path_select_btn)
                    param_widget.pathbtn_clicked.connect(self.on_pathbtn_clicked)
                if pw_lo is None:
                    param_layout.addWidget(param_widget, ii, widget_idx)
                else:
                    param_layout.addLayout(pw_lo, ii, widget_idx)
            else:
                v = params[param_key]
                raise ValueError(
                    f"Failed to initialize widget for key-value pair: {param_key}-{v}"
                )

    def on_flushbtn_clicked(self):
        paramw: ParamComboBox = self.sender()
        content_dict = {"content": "", "widget": paramw, "flush": True}
        self.paramwidget_edited.emit(paramw.param_key, content_dict)

    def on_pathbtn_clicked(self):
        paramw: ParamComboBox = self.sender()
        content_dict = {"content": "", "widget": paramw, "select_path": True}
        self.paramwidget_edited.emit(paramw.param_key, content_dict)

    def on_paramwidget_edited(self, param_key, param_content):
        content_dict = {"content": param_content}
        self.paramwidget_edited.emit(param_key, content_dict)


class ModuleParseWidgets(QWidget):
    def addModulesParamWidgets(self, ocr_instance):
        self.params = ocr_instance.get_params()
        self.on_module_changed()

    def on_module_changed(self):
        self.updateModuleParamWidget()

    def updateModuleParamWidget(self):
        widget = ParamWidget(self.params, scrollWidget=self)
        layout = QVBoxLayout()
        layout.addWidget(widget)
        self.setLayout(layout)


class ModuleConfigParseWidget(QWidget):
    """一个管线阶段的引擎选择行 + 参数表（设置页「管线」页的标签内容）。

    **必须保持裸 ``QWidget``**：面板自己不画底色，页体的凹陷面（``Widget#ConfigPageBody``）
    才透得上来，参数卡才有"浮起"的观感。换成 ``ui/custom_widget/widget.py::Widget``
    （WA_StyledBackground）就会把全局 ``QWidget`` 底色刷满一页、填平卡片之间的
    凹陷槽——``tests/test_config_card_painting.py::test_pipeline_stage_panel_paints_no_background``
    钉着这条。
    """

    module_changed = Signal(str)
    paramwidget_edited = Signal(str, dict)

    # 使用说明的草稿键前缀（"textdetector"/"ocr"/"inpainter"/"translator"）；
    # 子类各自声明，见 utils/model_intros.py。
    stage_key = ""

    def __init__(
        self,
        module_name: str,
        get_valid_module_keys: Callable,
        scrollWidget: QWidget,
        add_from: int = 1,
        *args,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.get_valid_module_keys = get_valid_module_keys
        self.module_combobox = ConfigComboBox(scrollWidget=scrollWidget)
        self.params_layout = QHBoxLayout()
        self.params_layout.setContentsMargins(0, 0, 0, 0)

        p_layout = QHBoxLayout()
        p_layout.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.module_label = ParamNameLabel(module_name)
        p_layout.addWidget(self.module_label)
        p_layout.addWidget(self.module_combobox)
        p_layout.addStretch(-1)
        # 16px 横向内边距：与卡内行（ConfigFormRow 同一口径）对齐
        p_layout.setContentsMargins(SPACE_4, SPACE_1, SPACE_4, SPACE_1)
        self.p_layout = p_layout

        layout = QVBoxLayout(self)
        # 左右 8px 显式写死：给布局留边距时 Qt 会填样式默认值（实测 9px），
        # 卡片左缘就会比模型管理页那张右移 1px（同一个坑见
        # ui/configpanel.py::_add_grouped_page 的 sublock 清零）。8 与页框容器的
        # GROUPBOX_CONTENT_MARGINS 同值，卡片才落在其它页同一条竖线上。
        layout.setContentsMargins(8, 0, 8, 0)
        self.param_widget_map = {}
        layout.addLayout(p_layout)
        # 使用说明：文案表在 ui/model_intros.py，随引擎下拉切换（静态文本，
        # 不可编辑；新增引擎时到表中补一行）。
        self.intro_card = add_section_card(
            layout,
            QCoreApplication.translate("ModuleConfigParseWidget", "Usage"),
        )
        self.intro_label = QLabel(self)
        self.intro_label.setWordWrap(True)
        self.intro_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        intro_row = QHBoxLayout()
        intro_row.setContentsMargins(SPACE_4, SPACE_2, SPACE_4, SPACE_2)
        intro_row.addWidget(self.intro_label)
        self.intro_card.contentLayout().addLayout(intro_row)
        # 参数表 = 一张分节卡：管线标签页与其余设置页共用同一套分节样式
        # （页体凹陷由 Widget#ConfigPageBody 画，本面板自己不画底色）
        # 上下文写死：self.tr 在子类实例上按 **子类名** 查表（TextDetectConfigPanel
        # …），ts 里的 ModuleConfigParseWidget 条目永远命中不了，"参数" 会被翻成
        # 英文原文。字面量处显式标上下文，见 AGENTS.md「i18n 翻译」。
        self.params_card = add_section_card(
            layout, QCoreApplication.translate("ModuleConfigParseWidget", "Parameters")
        )
        self.params_layout.setContentsMargins(SPACE_4, SPACE_1, SPACE_4, SPACE_1)
        self.params_card.contentLayout().addLayout(self.params_layout)
        layout.setSpacing(SPACE_4)
        self.vlayout = layout

        self.visibleWidget: QWidget = None
        self.module_dict: dict = {}
        # Module keys to hide from the combobox / param registration. Used to
        # pull an engine (e.g. the online ``LLMInpaint``) out of the general
        # selection without unregistering it — its params stay in module_dict so
        # a dedicated tool panel can still render them.
        self.exclude_modules: set = set()

    def addModulesParamWidgets(
        self, module_dict: dict, dep_notes: dict[str, str] = None
    ):
        """Populate the module combobox.

        ``dep_notes`` is an optional ``{module_name: description_or_None}`` dict.
        Modules with a non-None description are grouped under a "needs deps"
        separator and get a tooltip showing what dependencies they require.
        """
        invalid_module_keys = []
        valid_modulekeys = self.get_valid_module_keys()

        num_widgets_before = len(self.param_widget_map)

        # Categorise: skip → normal → needs-deps
        skip_keys: list[str] = []
        normal_keys: list[str] = []
        dep_keys: list[str] = []
        for module in module_dict:
            if module not in valid_modulekeys:
                invalid_module_keys.append(module)
                continue
            if module in self.exclude_modules:
                # Hidden from the dropdown but kept in module_dict for direct
                # programmatic access (e.g. a dedicated tool panel).
                continue
            if module in self.param_widget_map:
                LOGGER.warning(f"duplicated module key: {module}")
                continue
            if module.startswith("none") or module.startswith("None"):
                skip_keys.append(module)
            elif dep_notes and module in dep_notes and dep_notes[module]:
                dep_keys.append(module)
            else:
                normal_keys.append(module)

        # Build combobox: skip → separator → normal + needs-deps (merged)
        for module in skip_keys:
            self.module_combobox.addItem(module)

        remaining = normal_keys + dep_keys
        if remaining:
            self.module_combobox.insertSeparator(self.module_combobox.count())
            for module in remaining:
                self.module_combobox.addItem(module)
                if module in dep_keys:
                    hint = dep_notes.get(module, "")
                    if hint:
                        idx = self.module_combobox.count() - 1
                        self.module_combobox.setItemData(
                            idx, hint, Qt.ItemDataRole.ToolTipRole
                        )

        # Register param slots for all modules (keyed by module name)
        ordered_module_keys = skip_keys + normal_keys + dep_keys
        for module in ordered_module_keys:
            params = module_dict[module]
            if params is not None:
                self.param_widget_map[module] = None

        if len(invalid_module_keys) > 0:
            LOGGER.warning(f"Invalid module keys: {invalid_module_keys}")
            for ik in invalid_module_keys:
                module_dict.pop(ik)

        self.module_dict = module_dict

        num_widgets_after = len(self.param_widget_map)
        if num_widgets_before == 0 and num_widgets_after > 0:
            self.on_module_changed()
            self.module_combobox.currentTextChanged.connect(self.on_module_changed)

    def setModule(self, module: str):
        self.blockSignals(True)
        self.module_combobox.setCurrentText(module)
        self.updateModuleParamWidget()
        self.blockSignals(False)

    def create_mirror_selector(self) -> ConfigComboBox:
        """Independent dropdown mirroring ``module_combobox`` for hosts that
        need their own widget tree (canvas tool panels): reparenting the real
        combobox there would blank the settings page's selector row.

        The real combobox stays the truth source — the mirror re-reads the
        item list on show (call ``sync_items``) and follows its current text;
        user picks flow back through ``activated`` and trigger the normal
        switch chain.
        """
        source = self.module_combobox
        mirror = ConfigComboBox()
        mirror.setFixedHeight(CONFIG_COMBOBOX_HEIGHT)

        def sync_items():
            mirror.blockSignals(True)
            mirror.clear()
            for i in range(source.count()):
                text = source.itemText(i)
                if not text:  # separator rows
                    continue
                mirror.addItem(text)
                tip = source.itemData(i, Qt.ItemDataRole.ToolTipRole)
                if tip:
                    mirror.setItemData(
                        mirror.count() - 1, tip, Qt.ItemDataRole.ToolTipRole
                    )
            mirror.setCurrentText(source.currentText())
            mirror.blockSignals(False)

        def follow_source(text: str):
            with QSignalBlocker(mirror):
                mirror.setCurrentText(text)

        source.currentTextChanged.connect(follow_source)
        mirror.activated.connect(
            lambda index: source.setCurrentText(mirror.itemText(index))
        )
        mirror.sync_items = sync_items
        return mirror

    @staticmethod
    def _widget_is_deleted(w: QWidget) -> bool:
        """Return True when *w* is a Python wrapper around a destroyed C++ object.

        ``visibleWidget`` / ``param_widget_map`` can hold references to widgets
        that Qt has already deleted (e.g. a module panel rebuilt on a later
        profile change).  Calling a method on such a wrapper raises
        ``RuntimeError: wrapped C/C++ object ... has been deleted`` and crashes
        on a tool switch (2026-08-24), so every hide/show must probe first.
        """
        if w is None:
            return True
        try:
            w.isHidden()
        except RuntimeError:
            return True
        return False

    def updateModuleParamWidget(self):
        module = self.module_combobox.currentText()
        if self.visibleWidget is not None:
            if self._widget_is_deleted(self.visibleWidget):
                self.visibleWidget = None
            else:
                self.visibleWidget.hide()
        if module in self.param_widget_map:
            widget: QWidget = self.param_widget_map[module]
            if widget is not None and self._widget_is_deleted(widget):
                # cached widget was destroyed — rebuild it lazily
                self.param_widget_map[module] = None
                widget = None
            if widget is None:
                # lazy load widgets
                params = self.module_dict[module]
                widget = ParamWidget(params, scrollWidget=self)
                widget.paramwidget_edited.connect(self.paramwidget_edited)
                self.param_widget_map[module] = widget
                self.params_layout.addWidget(widget)
            else:
                widget.show()
            self.visibleWidget = widget
        self._refresh_module_intro()

    def on_module_changed(self):
        self.updateModuleParamWidget()
        self.module_changed.emit(self.module_combobox.currentText())

    # ── 使用说明 ────────────────────────────────────────────────
    def _refresh_module_intro(self):
        module = self.module_combobox.currentText()
        self.intro_label.setText(intro_for(self.stage_key, module))


class TranslatorConfigPanel(ModuleConfigParseWidget):
    """Translator configuration panel.

    Extends the base module panel with:
    - Source / target language selectors.
    - Dedicated ``active_profile`` section (extracted from ParamWidget for
      visual prominence) when the selected translator supports it.
    """

    navigate_to_llm_profile = Signal()

    stage_key = "translator"

    def __init__(
        self, module_name, scrollWidget: QWidget = None, *args, **kwargs
    ) -> None:
        super().__init__(
            module_name,
            GET_VALID_TRANSLATORS,
            scrollWidget=scrollWidget,
            *args,
            **kwargs,
        )
        self.translator_changed = self.module_changed

        # Source / target languages moved to the run dialog (they are a
        # per-run choice); the bottom bar keeps its own language submenu.

        # ── Active Profile section ───────────────────────────────
        # 排在参数卡之前：先选好用哪个账号，再看这张账号下的参数表
        self._profile_section = add_section_card(self.vlayout, self.tr("API Profile"))
        self.vlayout.insertWidget(
            self.vlayout.indexOf(self.params_card), self._profile_section
        )
        ps_layout = self._profile_section.contentLayout()

        # Combo + button row
        profile_row = QHBoxLayout()
        profile_row.setSpacing(SPACE_2)
        profile_row.setContentsMargins(SPACE_4, SPACE_1, SPACE_4, SPACE_1)

        self._profile_combo = ConfigComboBox(scrollWidget=scrollWidget)
        self._profile_combo.setFixedWidth(CONFIG_COMBOBOX_LONG)
        self._profile_combo.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )

        manage_btn = QPushButton(self.tr("Manage…"))
        manage_btn.setObjectName("ConfigButton")
        manage_btn.clicked.connect(self._on_manage_profiles)

        profile_row.addWidget(self._profile_combo)
        profile_row.addWidget(manage_btn)
        profile_row.addStretch()

        ps_layout.addLayout(profile_row)

        self._profile_section.setVisible(False)

        self._profile_combo.currentTextChanged.connect(self._on_profile_changed)

        # Single-block translation mode moved to the run dialog (agent-only
        # run-time strategy); the workbench confirm toggle moved to
        # Settings → Misc.

    # ── Public ───────────────────────────────────────────────────

    def finishSetTranslator(self, translator: BaseTranslator):
        self.module_combobox.blockSignals(True)
        self.module_combobox.setCurrentText(translator.name)
        self.updateModuleParamWidget()
        self.module_combobox.blockSignals(False)

    # ── Overrides ────────────────────────────────────────────────

    def updateModuleParamWidget(self):
        """Filter out ``active_profile`` — handled by dedicated section."""
        module = self.module_combobox.currentText()
        if self.visibleWidget is not None:
            if self._widget_is_deleted(self.visibleWidget):
                self.visibleWidget = None
            else:
                self.visibleWidget.hide()

        self._refresh_profile_section()

        if module in self.param_widget_map:
            widget = self.param_widget_map[module]
            if widget is not None and self._widget_is_deleted(widget):
                self.param_widget_map[module] = None
                widget = None
            if widget is None:
                params = self.module_dict[module]
                filtered = {
                    k: v for k, v in params.items() if k != "active_profile"
                }
                widget = ParamWidget(
                    filtered, scrollWidget=self, exclude_keys={"active_profile"}
                )
                widget.paramwidget_edited.connect(self.paramwidget_edited)
                self.param_widget_map[module] = widget
                self.params_layout.addWidget(widget)
            else:
                widget.show()
            self.visibleWidget = widget
        self._refresh_module_intro()

    # ── Profile section ──────────────────────────────────────────

    def _refresh_profile_section(self):
        """Show/hide and populate the profile combo for the current translator."""
        module = self.module_combobox.currentText()
        params = self.module_dict.get(module)
        has_profile = bool(params and "active_profile" in params)
        self._profile_section.setVisible(has_profile)
        if not has_profile:
            return

        active_cfg = params["active_profile"]
        options = active_cfg.get("options", [])
        value = active_cfg.get("value", "")
        self._profile_combo.blockSignals(True)
        self._profile_combo.clear()
        self._profile_combo.addItems(options)
        self._profile_combo.setCurrentText(value)
        self._profile_combo.blockSignals(False)

    def _on_profile_changed(self, profile_name: str):
        """Emit param change through the standard path so module_manager
        persists it and updates the translator instance."""
        if profile_name:
            self.paramwidget_edited.emit(
                "active_profile", {"content": profile_name}
            )

    def _on_manage_profiles(self):
        self.navigate_to_llm_profile.emit()


class InpaintConfigPanel(ModuleConfigParseWidget):
    navigate_to_llm_profile = Signal()

    stage_key = "inpainter"

    def __init__(
        self, module_name: str, scrollWidget: QWidget = None, *args, **kwargs
    ) -> None:
        super().__init__(
            module_name,
            GET_VALID_INPAINTERS,
            scrollWidget=scrollWidget,
            *args,
            **kwargs,
        )
        # The online LLM inpainter is no longer a per-tool engine choice — it
        # lives behind the dedicated "AI 修图" canvas tool.  Hide it from the
        # brush/box/settings dropdown (it stays registered for that tool).
        # patchmatch 不在这里：它是非模型基础能力（原生库缺失会按需下载），
        # 得能选到（见 modules/inpaint/inpaint_patchmatch.py 的模块说明）。
        self.exclude_modules = {"LLMInpaint"}
        self.inpainter_changed = self.module_changed
        self.setInpainter = self.setModule
        # "Skip simple cases" moved to the run dialog; its initial state is
        # pushed into ``InpainterBase`` by ``ui/module_manager.py``.
        # The external-editor (Photoshop) path moved to Settings → Misc.


class TextDetectConfigPanel(ModuleConfigParseWidget):
    stage_key = "textdetector"

    def __init__(
        self, module_name: str, scrollWidget: QWidget = None, *args, **kwargs
    ) -> None:
        super().__init__(
            module_name,
            GET_VALID_TEXTDETECTORS,
            scrollWidget=scrollWidget,
            *args,
            **kwargs,
        )
        self.detector_changed = self.module_changed
        self.setDetector = self.setModule
        # "Keep Existing Lines" moved to the run dialog.


class OCRConfigPanel(ModuleConfigParseWidget):
    navigate_to_llm_profile = Signal()

    stage_key = "ocr"

    def __init__(
        self, module_name: str, scrollWidget: QWidget = None, *args, **kwargs
    ) -> None:
        super().__init__(
            module_name, GET_VALID_OCR, scrollWidget=scrollWidget, *args, **kwargs
        )
        self.ocr_changed = self.module_changed
        self.setOCR = self.setModule

        # llm_ocr 模块参数里有 profile 选择器；在它旁边放一个「Manage…」
        # 入口，跳到 LLM Profile 卡片页（与翻译面板同一约定）。
        self._manage_btn = QPushButton(self.tr("Manage…"))
        self._manage_btn.setObjectName("ConfigButton")
        self._manage_btn.clicked.connect(self.navigate_to_llm_profile.emit)
        self._manage_btn.setVisible(False)
        # 放到模块下拉那一行的右侧
        self.p_layout.insertWidget(self.p_layout.indexOf(self.module_combobox) + 1, self._manage_btn)

    def updateModuleParamWidget(self):
        super().updateModuleParamWidget()
        params = self.module_dict.get(self.module_combobox.currentText())
        self._manage_btn.setVisible(bool(params and "profile" in params))
