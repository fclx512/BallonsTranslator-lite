"""Run dialog — enable the pipeline stages and set their run-time options.

Split out of ``ui/mainwindow.py`` and reworked after upstream's
``ballontranslator/ui/run_pipeline_dialog.py``:

* the four stages are an "Activate Modules" grid — one icon toggle plus one
  module selector each, in pipeline order (detect → OCR → inpaint → translate);
* every stage owns a collapsible options section holding the run-time switches
  that used to live in the settings panel.

Deliberate deviations from upstream, each because the fork lacks a piece or the
upstream behaviour would be worse here:

* **native window chrome** — upstream's frameless shell and
  ``DialogCloseButton`` are not ported; the dialog keeps a normal title bar.
* **no per-module config gear** — the run dialog is modal, so it cannot raise
  the settings overlay above itself.  The bottom bar's per-stage gears already
  open the matching settings tab.  The grid therefore matches the reference
  design: icon plus selector only.
* **fork page-range row** — ``PageRangeProgressWidget`` (fork port of upstream's
  ``ui/page_range_progress.py``): start/end page boxes plus a completion track.
  Upstream's widget is now the reference implementation, so no *All Pages*
  toggle is needed — the full range *is* all pages.
* **themed stage accents** — ``@accentDetect`` / ``@accentOCR`` /
  ``@accentInpaint`` / ``@accentTranslate`` from ``config/themes.json`` instead
  of upstream's hardcoded modality palette, so the stage icons match the LLM
  profile badges.

The dialog owns no manager state: it reads ``pcfg`` directly and reports
toggles, module picks and language picks back through signals.
"""

import os.path as osp

from qtpy.QtCore import QCoreApplication, QEvent, QSize, Qt, Signal
from qtpy.QtGui import QIcon
from qtpy.QtWidgets import (
    QAbstractButton,
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from modules import (
    GET_VALID_INPAINTERS,
    GET_VALID_OCR,
    GET_VALID_TEXTDETECTORS,
    GET_VALID_TRANSLATORS,
    HIDDEN_INPAINTERS,
)
from utils.config import SingleBlkTranslateMode, pcfg
from utils.design_tokens import SPACE_1, SPACE_2, SPACE_3, SPACE_4, SPACE_HALF

from .custom_widget import (
    ConfigCheckBox,
    ConfigComboBox,
    ExpandingToolButton,
    NoArrowsSpinBox,
    PageRangeProgressWidget,
)
from .icon_rendering import render_svg_pixmap
from .misc import (
    get_theme_color,
    mark_module_selector_status,
    themed_icon_path,
)

#: Pipeline stage indices, matching ``ModuleConfig.stage_enabled``.
STAGE_DETECT = 0
STAGE_OCR = 1
STAGE_TRANSLATE = 2
STAGE_INPAINT = 3

#: Inpainters hidden from the run-time selector (single source of truth in
#: ``modules/__init__.py::HIDDEN_INPAINTERS``; the bottom bar and the settings
#: page hide the same set).  Only the online ``LLMInpaint`` is hidden now —
#: ``patchmatch`` is a non-model capability shipped with the minimal package
#: and must stay selectable here (``modules/inpaint/inpaint_patchmatch.py``).

SETTINGS_BODY_INDENT = 18
MODULE_SELECTOR_WIDTH = 150


class PipelineModuleButton(QAbstractButton):
    """Checkable stage icon: colored badge when on, muted glyph when off."""

    def __init__(
        self,
        text: str,
        accent_key: str,
        active_icon: str,
        inactive_icon: str,
        parent: QWidget = None,
    ) -> None:
        super().__init__(parent)
        self._accent_key = accent_key
        self._active_icon = active_icon
        self._inactive_icon = inactive_icon
        self.setObjectName("RunPipelineModuleButton")
        self.setCheckable(True)
        self.setChecked(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)
        self.setToolTip(text)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE_HALF, 0, SPACE_HALF, 0)
        layout.setSpacing(0)
        self.icon_label = QLabel(self)
        self.icon_label.setObjectName("RunPipelineModuleIcon")
        self.icon_label.setFixedSize(20, 20)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.icon_label)

        self.toggled.connect(self._refresh_visuals)
        self._refresh_visuals(self.isChecked())

    def _refresh_visuals(self, active: bool) -> None:
        accent = get_theme_color(key=self._accent_key)
        if active:
            kwargs = {
                "override_fill": accent.name(),
                "inset": 2,
                "background_rgba": get_theme_color(
                    alpha=45, key=self._accent_key
                ).getRgb(),
                "background_radius": 5,
            }
        else:
            kwargs = {
                "override_fill": get_theme_color(
                    key="@disabledForegroundColor"
                ).name()
            }
        self.icon_label.setPixmap(
            render_svg_pixmap(
                themed_icon_path(self._active_icon if active else self._inactive_icon),
                self.icon_label.width(),
                self.icon_label.height(),
                self.icon_label.devicePixelRatioF(),
                **kwargs,
            )
        )

    def paintEvent(self, event) -> None:
        option = QStyleOptionButton()
        option.initFrom(self)
        if self.isDown():
            option.state |= QStyle.StateFlag.State_Sunken
        if self.isChecked():
            option.state |= QStyle.StateFlag.State_On
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)

    def changeEvent(self, event) -> None:
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self._refresh_visuals(self.isChecked())
        return super().changeEvent(event)


class PipelineModuleActivator(QWidget):
    """One pipeline stage: icon toggle plus its always-visible module selector.

    Clicking anywhere on an inactive row turns the stage back on, so a
    deactivated stage can be revived without hunting for the small icon.
    """

    module_selected = Signal(str, str)

    def __init__(
        self,
        module_type: str,
        module_name: str,
        options,
        text: str,
        accent_key: str,
        active_icon: str,
        inactive_icon: str,
        parent: QWidget = None,
    ) -> None:
        super().__init__(parent)
        self.module_type = module_type
        self.setObjectName("RunPipelineModuleActivator")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.button = PipelineModuleButton(
            text, accent_key, active_icon, inactive_icon, self
        )
        layout.addWidget(self.button)

        self.selector = ConfigComboBox(
            fix_size=False, options=list(options)
        )
        self.selector.setObjectName("RunPipelineModuleSelector")
        self.selector.setFixedWidth(MODULE_SELECTOR_WIDTH)
        self.selector.setCurrentText(module_name)
        self.selector.setToolTip(module_name)
        mark_module_selector_status(self.selector, module_type)
        self.selector.currentTextChanged.connect(self._on_module_selected)
        layout.addWidget(self.selector)
        layout.addStretch(1)

        self.button.toggled.connect(self._refresh_active_state)
        self._refresh_active_state(self.button.isChecked())

    def _refresh_active_state(self, active: bool) -> None:
        for widget in (self, self.selector):
            widget.setProperty("moduleActive", active)
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            widget.update()

    def mousePressEvent(self, event) -> None:
        if (
            not self.button.isChecked()
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self.button.setChecked(True)
            event.accept()
            return
        super().mousePressEvent(event)

    def _on_module_selected(self, module_name: str) -> None:
        self.selector.setToolTip(module_name)
        self.module_selected.emit(self.module_type, module_name)

    def set_module(self, module_name: str) -> None:
        if self.selector.currentText() == module_name:
            return
        self.selector.blockSignals(True)
        self.selector.setCurrentText(module_name)
        self.selector.blockSignals(False)
        self.selector.setToolTip(module_name)


class RunPipelineDialog(QDialog):
    """Choose the pipeline stages to run and set their run-time options."""

    stage_toggled = Signal(int, bool)
    module_selected = Signal(str, str)
    translate_source_changed = Signal(str)
    translate_target_changed = Signal(str)

    #: Collapsed/expanded memory, kept for the process lifetime so reopening
    #: the dialog does not fold everything back up.
    _sections_expanded = {}

    #: Last page range ``(start, end)`` of the session, 1-based inclusive.
    _page_range = (1, None)

    def __init__(
        self,
        parent: QWidget = None,
        *,
        page_names=None,
        finished_pages=None,
        progress_codes=None,
        translator=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Run"))
        self.setSizeGripEnabled(False)

        self._page_names = list(page_names or [])
        self._finished_pages = list(finished_pages or [])
        self._progress_codes = progress_codes
        self._stage_activators = {}
        self._stage_sections = {}
        self._stage_headers = {}
        self._stage_bodies = {}

        root = QVBoxLayout(self)
        root.setSpacing(SPACE_2)

        self.tab_bar = QTabBar()
        self.tab_bar.addTab(self.tr("Pipeline"))
        self.tab_bar.addTab(self.tr("Render Only"))
        self.tab_bar.setExpanding(False)
        self.tab_bar.setDrawBase(True)
        root.addWidget(self.tab_bar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_pipeline_page())
        self.stack.addWidget(self._build_render_page())
        self.tab_bar.currentChanged.connect(self.stack.setCurrentIndex)
        root.addWidget(self.stack)

        root.addLayout(self._build_button_row())

        # The glossary path is committed straight to ``pcfg`` while browsing,
        # so it survives a Cancel — matching the old dialog's behaviour.
        self._refresh_stage_sections()
        self.task_combo.currentIndexChanged.connect(self.activate_task_mode)
        self.tab_bar.currentChanged.connect(self._refresh_run_button)
        self.activate_task_mode()
        self._resize_to_fit()

    # ── Pipeline page ────────────────────────────────────────────────

    def _build_pipeline_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("RunPipelinePipelinePage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_2)

        self.task_combo = ConfigComboBox()
        self.task_combo.addItem(self.tr("Recognize source (Detection / OCR)"), "recognize")
        self.task_combo.addItem(self.tr("Translate reviewed source"), "translate")
        self.task_combo.addItem(self.tr("Repair images"), "inpaint")
        layout.addWidget(self.task_combo)
        self.task_hint = QLabel(self.tr("Review source and prepare context in the workbench before translating."))
        self.task_hint.setWordWrap(True)
        layout.addWidget(self.task_hint)
        layout.addWidget(self._build_stage_grid())

        self.range_frame = self._build_page_range()
        layout.addWidget(self.range_frame)

        for builder in (
            self._build_detect_options,
            self._build_ocr_options,
            self._build_inpaint_options,
            self._build_translate_options,
        ):
            builder(layout)

        self.wo_update_cb = ConfigCheckBox(self.tr("Run without update textstyle"))
        self.wo_update_cb.hide()
        self.overwrite_cb = ConfigCheckBox(self.tr("Replace existing translations"))
        layout.addWidget(self.overwrite_cb)
        self.render_after_cb = ConfigCheckBox(self.tr("Render modified pages after processing"))
        self.render_after_cb.setChecked(pcfg.module.render_after_pipeline)
        self.render_after_cb.setToolTip(self.tr("Turn off to save project data only; result images will refresh when opened."))
        layout.addWidget(self.render_after_cb)
        layout.addStretch(1)
        return page

    def task_mode(self):
        return self.task_combo.currentData()

    def activate_task_mode(self, *_):
        allowed = {"recognize": {STAGE_DETECT, STAGE_OCR},
                   "translate": {STAGE_TRANSLATE}, "inpaint": {STAGE_INPAINT}}[self.task_mode()]
        for stage, activator in self._stage_activators.items():
            activator.setVisible(stage in allowed)
            activator.button.setChecked(stage in allowed)
            self.stage_toggled.emit(stage, stage in allowed)
        self.overwrite_cb.setVisible(self.task_mode() == "translate")
        self._refresh_stage_sections()
        self._refresh_run_button()

    def _refresh_run_button(self, *_):
        self.run_btn.setEnabled(self.is_render_only() or any(a.button.isChecked() for a in self._stage_activators.values()))
        if self._progress_codes is not None:
            from utils.config import RunStatus
            bits = {STAGE_DETECT: RunStatus.FIN_DET, STAGE_OCR: RunStatus.FIN_OCR,
                    STAGE_TRANSLATE: RunStatus.FIN_TRANSLATE, STAGE_INPAINT: RunStatus.FIN_INPAINT}
            wanted = 0
            for stage, activator in self._stage_activators.items():
                if activator.button.isChecked():
                    wanted |= bits[stage]
            self.page_range.set_finished_pages([bool(wanted) and code & wanted == wanted for code in self._progress_codes])

    def _build_stage_grid(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("RunPipelineStages")
        grid = QGridLayout(frame)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(8)

        # Display order follows the pipeline; ``stage`` is the config index.
        specs = (
            (
                STAGE_DETECT, "textdetector", self.tr("Text Detection"),
                "@accentDetect", "textdetect_activate.svg", "textdetect.svg",
            ),
            (
                STAGE_OCR, "ocr", self.tr("OCR"),
                "@accentOCR", "eye.svg", "eye_disabled.svg",
            ),
            (
                STAGE_INPAINT, "inpainter", self.tr("Inpainting"),
                "@accentInpaint", "image.svg", "image_disabled.svg",
            ),
            (
                STAGE_TRANSLATE, "translator", self.tr("Translation"),
                "@accentTranslate", "text.svg", "text_disabled.svg",
            ),
        )
        for display_index, (
            stage, module_type, label, accent_key, active_icon, inactive_icon,
        ) in enumerate(specs):
            module_name = pcfg.module[module_type]
            options = self._module_options(module_type)
            if module_name and module_name not in options:
                # Keep the current engine selectable even when it is filtered
                # out of the list (the online inpainter, for instance).
                options = list(options) + [module_name]
            activator = PipelineModuleActivator(
                module_type,
                module_name,
                options,
                label,
                accent_key,
                active_icon,
                inactive_icon,
                frame,
            )
            activator.button.setChecked(bool(pcfg.module.stage_enabled(stage)))
            activator.button.toggled.connect(
                lambda checked, s=stage: self._on_stage_toggled(s, checked)
            )
            activator.module_selected.connect(self.module_selected.emit)
            grid.addWidget(activator, display_index // 2, display_index % 2)
            self._stage_activators[stage] = activator

        return frame

    @staticmethod
    def _module_options(module_type: str):
        if module_type == "textdetector":
            return GET_VALID_TEXTDETECTORS()
        if module_type == "ocr":
            return GET_VALID_OCR()
        if module_type == "inpainter":
            return [m for m in GET_VALID_INPAINTERS() if m not in HIDDEN_INPAINTERS]
        return GET_VALID_TRANSLATORS()

    def _build_page_range(self) -> QWidget:
        frame = QFrame()
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(frame)
        start, end = type(self)._page_range
        self.page_range = PageRangeProgressWidget(
            self._page_names,
            start=start,
            end=end,
            parent=frame,
        )
        self.page_range.set_finished_pages(self._finished_pages)
        self.page_range.range_changed.connect(self._on_page_range_changed)
        layout.addWidget(self.page_range)
        return frame

    def _on_page_range_changed(self, start: int, end: int) -> None:
        # Remembered for the process lifetime, like the section folds above.
        type(self)._page_range = (start, end)

    # ── Collapsible stage sections ───────────────────────────────────

    def _section_divider(self, title: str) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_1)
        label = QLabel(title)
        label.setObjectName("RunPipelineSectionTitle")
        layout.addWidget(label)
        line = QFrame()
        line.setObjectName("RunPipelineSectionLine")
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line)
        return holder

    def _add_settings_section(self, layout: QVBoxLayout, stage: int, title: str):
        section = QWidget()
        section.setObjectName("RunPipelineSettingsSection")
        section.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 0)
        section_layout.setSpacing(SPACE_2)

        expanded = type(self)._sections_expanded.get(stage, False)
        header = ExpandingToolButton(section)
        header.setObjectName("RunPipelineModuleSettingsHeader")
        header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        header.setText("\u2009" + title)
        header.setCheckable(True)
        header.setChecked(expanded)
        header.setIconSize(QSize(12, 12))
        header.setIcon(QIcon(self._chevron_pixmap(expanded)))
        section_layout.addWidget(header)

        body = QWidget(section)
        body.setObjectName("RunPipelineModuleSettingsBody")
        body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(SETTINGS_BODY_INDENT, 0, 0, 0)
        body_layout.setSpacing(SPACE_2)
        section_layout.addWidget(body)
        body.setVisible(expanded)

        header.toggled.connect(
            lambda checked, s=stage: self._set_section_expanded(s, checked)
        )
        self._stage_sections[stage] = section
        self._stage_headers[stage] = header
        self._stage_bodies[stage] = body
        layout.addWidget(section)
        return body_layout

    @staticmethod
    def _chevron_pixmap(expanded: bool):
        name = "chevron-down.svg" if expanded else "chevron-right.svg"
        return render_svg_pixmap(themed_icon_path(name), 12, 12, 1.0)

    def _set_section_expanded(self, stage: int, expanded: bool) -> None:
        type(self)._sections_expanded[stage] = expanded
        header = self._stage_headers.get(stage)
        if header is not None:
            header.setIcon(QIcon(self._chevron_pixmap(expanded)))
        body = self._stage_bodies.get(stage)
        if body is not None:
            body.setVisible(expanded)
        self._resize_to_fit()

    def _refresh_stage_sections(self) -> None:
        for stage, section in self._stage_sections.items():
            section.setVisible(self._stage_activators[stage].button.isChecked())
        self._resize_to_fit()

    def _on_stage_toggled(self, stage: int, checked: bool) -> None:
        self.stage_toggled.emit(stage, checked)
        self._refresh_stage_sections()
        self._refresh_run_button()

    # ── Stage options ────────────────────────────────────────────────

    def _add_checkbox(self, layout: QVBoxLayout, text: str, checked: bool, on_toggle):
        box = ConfigCheckBox(text)
        box.setChecked(bool(checked))
        box.toggled.connect(on_toggle)
        layout.addWidget(box)
        return box

    def _build_detect_options(self, layout: QVBoxLayout) -> None:
        body = self._add_settings_section(layout, STAGE_DETECT, self.tr("Text Detection"))

        def on_toggle(checked: bool):
            pcfg.module.keep_exist_textlines = checked

        self.keep_lines_cb = self._add_checkbox(
            body,
            self.tr("Keep Existing Lines"),
            pcfg.module.keep_exist_textlines,
            on_toggle,
        )

    def _build_ocr_options(self, layout: QVBoxLayout) -> None:
        body = self._add_settings_section(layout, STAGE_OCR, self.tr("OCR"))
        hint = QLabel(self.tr("No run-time options for this stage."))
        hint.setObjectName("RunPipelineSettingLabel")
        body.addWidget(hint)

    def _build_inpaint_options(self, layout: QVBoxLayout) -> None:
        body = self._add_settings_section(
            layout, STAGE_INPAINT, self.tr("Inpainting")
        )

        def on_toggle(checked: bool):
            pcfg.module.check_need_inpaint = checked
            from modules.inpaint.base import InpainterBase

            InpainterBase.check_need_inpaint = checked

        self.skip_simple_cb = self._add_checkbox(
            body,
            self.tr("Skip simple cases"),
            pcfg.module.check_need_inpaint,
            on_toggle,
        )
        on_toggle(self.skip_simple_cb.isChecked())

    def _build_translate_options(self, layout: QVBoxLayout) -> None:
        body = self._add_settings_section(
            layout, STAGE_TRANSLATE, self.tr("Translation")
        )

        lang_row = QWidget()
        lang_layout = QHBoxLayout(lang_row)
        lang_layout.setContentsMargins(0, 0, 0, 0)
        lang_layout.setSpacing(SPACE_2)
        lang_layout.addWidget(self._setting_label(self.tr("Source")))
        self.source_combobox = ConfigComboBox(fix_size=False)
        self.source_combobox.setFixedWidth(MODULE_SELECTOR_WIDTH)
        self.source_combobox.currentTextChanged.connect(
            self.translate_source_changed.emit
        )
        lang_layout.addWidget(self.source_combobox)
        lang_layout.addSpacing(12)
        lang_layout.addWidget(self._setting_label(self.tr("Target")))
        self.target_combobox = ConfigComboBox(fix_size=False)
        self.target_combobox.setFixedWidth(MODULE_SELECTOR_WIDTH)
        self.target_combobox.currentTextChanged.connect(
            self.translate_target_changed.emit
        )
        lang_layout.addWidget(self.target_combobox)
        lang_layout.addStretch(1)
        body.addWidget(lang_row)

        mode_row = QWidget()
        mode_layout = QHBoxLayout(mode_row)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.setSpacing(SPACE_2)
        mode_layout.addWidget(self._setting_label(self.tr("Single-Block Translation")))
        self.single_blk_combo = ConfigComboBox()
        self.single_blk_combo.setFixedWidth(MODULE_SELECTOR_WIDTH)
        self.single_blk_combo.addItem(self.tr("plain"), SingleBlkTranslateMode.Plain)
        self.single_blk_combo.addItem(self.tr("context"), SingleBlkTranslateMode.Context)
        index = self.single_blk_combo.findData(pcfg.module.single_blk_translate_mode)
        self.single_blk_combo.setCurrentIndex(max(index, 0))
        self.single_blk_combo.currentIndexChanged.connect(
            lambda: setattr(
                pcfg.module,
                "single_blk_translate_mode",
                self.single_blk_combo.currentData(),
            )
        )
        mode_layout.addWidget(self.single_blk_combo)
        mode_layout.addStretch(1)
        body.addWidget(mode_row)

        self._build_llm_context(body)

    def _setting_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("RunPipelineSettingLabel")
        return label

    def _build_llm_context(self, layout: QVBoxLayout) -> None:
        """LLM context injection + glossary, as in the old inline dialog."""
        header = QLabel(self.tr("Context"))
        header.setObjectName("RunPipelineSubsectionHeader")
        layout.addWidget(header)

        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(8)

        self.history_cb = ConfigCheckBox(self.tr("Inject Prior-Page History"))
        self.history_cb.setChecked(bool(pcfg.module.llm_translate_context))
        self.history_cb.toggled.connect(
            lambda checked: setattr(pcfg.module, "llm_translate_context", checked)
        )
        row_layout.addWidget(self.history_cb)
        self.story_cb = ConfigCheckBox(self.tr("Inject Story Context"))
        self.story_cb.setChecked(bool(pcfg.module.llm_story_context))
        self.story_cb.toggled.connect(
            lambda checked: setattr(pcfg.module, "llm_story_context", checked)
        )
        row_layout.addWidget(self.story_cb)
        row_layout.addStretch(1)

        self.token_label = self._setting_label(self.tr("Token Budget"))
        row_layout.addWidget(self.token_label)
        self.token_spin = NoArrowsSpinBox()
        self.token_spin.setRange(512, 16384)
        self.token_spin.setSingleStep(512)
        self.token_spin.setValue(pcfg.module.llm_prior_context_token_budget)
        self.token_spin.valueChanged.connect(
            lambda value: setattr(
                pcfg.module, "llm_prior_context_token_budget", value
            )
        )
        self.token_spin.setFixedWidth(80)
        row_layout.addWidget(self.token_spin)
        layout.addWidget(row)

        self.glossary_cb = ConfigCheckBox(
            self.tr("Enforce Term Consistency (Glossary)")
        )
        self.glossary_cb.setChecked(bool(pcfg.module.llm_glossary_path))
        layout.addWidget(self.glossary_cb)

        path_row = QWidget()
        path_layout = QHBoxLayout(path_row)
        path_layout.setContentsMargins(0, 0, 0, 0)
        path_layout.setSpacing(SPACE_2)
        path_layout.addWidget(self._setting_label(self.tr("Glossary")))
        self.glossary_status = QLabel()
        path_layout.addWidget(self.glossary_status)
        browse_btn = QPushButton(self.tr("Browse..."))
        browse_btn.setFixedWidth(110)
        browse_btn.setFixedHeight(27)
        browse_btn.clicked.connect(self._browse_glossary)
        path_layout.addWidget(browse_btn)
        path_layout.addStretch(1)
        layout.addWidget(path_row)

        mode_row = QWidget()
        mode_layout = QHBoxLayout(mode_row)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.setSpacing(SPACE_2)
        mode_layout.addWidget(self._setting_label(self.tr("Mode")))
        mode_layout.addStretch(1)
        self.glossary_mode_combo = ConfigComboBox()
        self.glossary_mode_combo.addItem(self.tr("Matching"), "matching")
        self.glossary_mode_combo.addItem(self.tr("All"), "all")
        index = self.glossary_mode_combo.findData(pcfg.module.llm_glossary_mode)
        if index >= 0:
            self.glossary_mode_combo.setCurrentIndex(index)
        self.glossary_mode_combo.currentIndexChanged.connect(
            lambda: setattr(
                pcfg.module,
                "llm_glossary_mode",
                self.glossary_mode_combo.currentData(),
            )
        )
        self.glossary_mode_combo.setFixedWidth(140)
        mode_layout.addWidget(self.glossary_mode_combo)
        layout.addWidget(mode_row)

        self._refresh_glossary()
        self.glossary_cb.toggled.connect(self._refresh_glossary)
        self._refresh_token_visibility(self.history_cb.isChecked())
        self.history_cb.toggled.connect(self._refresh_token_visibility)

    def _refresh_glossary(self, *_args) -> None:
        enabled = self.glossary_cb.isChecked()
        for widget in (
            self.glossary_status.parentWidget(),
            self.glossary_mode_combo.parentWidget(),
        ):
            widget.setVisible(enabled)
        path = pcfg.module.llm_glossary_path
        if path:
            self.glossary_status.setText("\u2713 " + osp.basename(path))
            self.glossary_status.setStyleSheet(
                f"color: {get_theme_color(key='@successColor').name()};"
            )
        else:
            self.glossary_status.setText("\u25cb")
            self.glossary_status.setStyleSheet(
                f"color: {get_theme_color(key='@disabledForegroundColor').name()};"
            )
        self._resize_to_fit()

    def _refresh_token_visibility(self, enabled: bool) -> None:
        self.token_label.setVisible(enabled)
        self.token_spin.setVisible(enabled)
        self._resize_to_fit()

    def _browse_glossary(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Select Glossary File"),
            pcfg.module.llm_glossary_path or "",
            self.tr("Glossary files (*.json *.txt *.tsv);;All files (*)"),
        )
        if path:
            pcfg.module.llm_glossary_path = path
            self.glossary_cb.setChecked(True)
            self._refresh_glossary()

    # ── Render-only page ─────────────────────────────────────────────

    def _build_render_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("RunPipelineRenderingPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel(
            self.tr("Render all result images from current project data.\nNo pipeline stages will be executed.")
        )
        label.setWordWrap(True)
        layout.addWidget(label)
        layout.addStretch(1)
        return page

    def _build_button_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addStretch(1)
        self.run_btn = QPushButton(self.tr("Run"))
        self.run_btn.setFixedWidth(90)
        self.run_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton(self.tr("Cancel"))
        cancel_btn.setFixedWidth(90)
        cancel_btn.clicked.connect(self.reject)
        row.addWidget(self.run_btn)
        row.addWidget(cancel_btn)
        self.run_btn.setEnabled(not pcfg.module.all_stages_disabled())
        return row

    # ── Public API ───────────────────────────────────────────────────

    def set_module_selection(self, module_type: str, module_name: str) -> None:
        """Mirror an externally changed module into the matching selector."""
        for activator in self._stage_activators.values():
            if activator.module_type == module_type:
                activator.set_module(module_name)
                return

    def refresh_module_selector_status(self) -> None:
        """重刷各阶段模块下拉的缺文件警示色。

        构造时已标记过一次；设置页「模型文件」节下载完成／删除权重后，
        主窗会再调一次——这期间磁盘状态可能已经变了。
        """
        for activator in self._stage_activators.values():
            mark_module_selector_status(activator.selector, activator.module_type)

    def set_translator_metadata(
        self, lang_source, lang_target, supported_src_list, supported_tgt_list
    ) -> None:
        """Populate the language selectors once a translator has loaded."""
        for combo, values, current in (
            (self.source_combobox, supported_src_list, lang_source),
            (self.target_combobox, supported_tgt_list, lang_target),
        ):
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(list(values or []))
            combo.setCurrentText(current)
            combo.blockSignals(False)

    def is_render_only(self) -> bool:
        return self.tab_bar.currentIndex() == 1

    def run_without_textstyle_update(self) -> bool:
        return self.wo_update_cb.isChecked()

    def page_filter(self):
        """Page names in the selected range, or None when it spans everything."""
        total = len(self._page_names)
        if not total:
            return None
        start, end = self.page_range.range_values()
        if start <= 1 and end >= total:
            return None
        return self._page_names[start - 1:end]

    # ── Layout ───────────────────────────────────────────────────────

    def _resize_to_fit(self) -> None:
        """Recompute the fixed size after a section folds or unfolds."""
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        self.adjustSize()
        screen = QApplication.primaryScreen()
        max_height = self.height()
        if screen is not None:
            max_height = min(
                max_height, int(screen.availableGeometry().height() * 0.9)
            )
        self.setFixedSize(self.width(), max_height)


class WorkbenchStage(QWidget):
    """紧凑运行表单中的阶段开关与引擎选择。"""

    module_selected = Signal(str, str)

    def __init__(self, module_type, label, parent=None):
        super().__init__(parent)
        self.module_type = module_type
        self.setObjectName("PipelineRunDialogStage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, SPACE_1, 0, SPACE_1)
        self.button = ConfigCheckBox(label, self)
        layout.addWidget(self.button, 1)
        options = list(RunPipelineDialog._module_options(module_type))
        current = pcfg.module[module_type]
        if current and current not in options:
            options.append(current)
        self.selector = ConfigComboBox(fix_size=False, options=options)
        self.selector.setMinimumWidth(0)
        self.selector.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.selector.setFixedWidth(160)
        self.set_module(current)
        mark_module_selector_status(self.selector, module_type)
        self.selector.currentTextChanged.connect(
            lambda name: self.module_selected.emit(module_type, name)
        )
        self.button.toggled.connect(self._refresh_active_state)
        layout.addWidget(self.selector)

    def set_module(self, name):
        self.selector.blockSignals(True)
        if name and self.selector.findText(name) < 0:
            self.selector.addItem(name)
        self.selector.setCurrentText(name)
        self.selector.setToolTip(name)
        self.selector.blockSignals(False)

    def _refresh_active_state(self, active):
        self.selector.setEnabled(active)


class PipelineRunDialog(RunPipelineDialog):
    """底部运行入口的持久配置窗口；确认后由主窗口预检并启动任务。

    复用各阶段参数表单，保留任务、范围与折叠状态；不承载翻译准备草稿。
    """
    materials_requested = Signal()

    def tr(self, source, disambiguation=None, n=-1):
        # 共用表单仍使用基类的翻译；桌面运行配置的文案独立登记。
        text = QCoreApplication.translate("PipelineRunDialog", source, disambiguation, n)
        if text == source:
            text = QCoreApplication.translate("RunPipelineDialog", source, disambiguation, n)
        return text

    def __init__(self, project, parent=None):
        self._project = project
        self._scope = "all"
        self._project_key = None
        self._current_page = None
        has_recognition = pcfg.module.enable_detect or pcfg.module.enable_ocr
        self._recognition_stages = {
            STAGE_DETECT: bool(pcfg.module.enable_detect) if has_recognition else True,
            STAGE_OCR: bool(pcfg.module.enable_ocr) if has_recognition else True,
        }
        self._changing_task = False
        super().__init__(parent)
        self.setObjectName("PipelineRunDialog")
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.tab_bar.hide()
        self.layout().setContentsMargins(SPACE_4, SPACE_4, SPACE_4, SPACE_4)
        self.layout().setSpacing(SPACE_3)
        self.layout().setStretch(1, 1)
        self.setMinimumSize(380, 420)
        screen = self.screen()
        height = min(580, int(screen.availableGeometry().height() * 0.9)) if screen else 580
        self.resize(480, height)
        self.refresh_project_state()

    def _build_pipeline_page(self):
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        title = QLabel(self.tr("Translation pipeline"), page)
        title.setObjectName("PipelineRunDialogTitle")
        layout.addWidget(title)
        self.empty_hint = QLabel(self.tr("Open a project to configure a task."), page)
        self.empty_hint.setWordWrap(True)
        layout.addWidget(self.empty_hint)

        self._scroll = QScrollArea(page)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setObjectName("PipelineRunDialogScroll")
        layout.addWidget(self._scroll, 1)
        self._form = QWidget()
        form = QVBoxLayout(self._form)
        form.setContentsMargins(0, SPACE_2, 0, 0)
        form.setSpacing(SPACE_3)
        self._scroll.setWidget(self._form)
        form.addWidget(self._setting_label(self.tr("Task")))
        self.task_combo = ConfigComboBox(fix_size=False, stretch=True)
        for label, mode in ((self.tr("Recognize source text"), "recognize"),
                            (self.tr("Translate text"), "translate"),
                            (self.tr("Repair images"), "inpaint"),
                            (self.tr("Render result images"), "render")):
            self.task_combo.addItem(label, mode)
        mode = ("recognize" if pcfg.module.enable_detect or pcfg.module.enable_ocr
                else "translate" if pcfg.module.enable_translate else "inpaint")
        self.task_combo.setCurrentIndex(self.task_combo.findData(mode))
        form.addWidget(self.task_combo)

        form.addWidget(self._setting_label(self.tr("Pages")))
        scope_row = QHBoxLayout()
        scope_row.setSpacing(SPACE_1)
        self.scope_group = QButtonGroup(self)
        self.scope_buttons = {}
        for key, label in (("current", self.tr("Current page")),
                           ("all", self.tr("All pages")),
                           ("range", self.tr("Page range"))):
            button = QPushButton(label, page)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked, value=key: self.set_scope(value))
            self.scope_group.addButton(button)
            self.scope_buttons[key] = button
            scope_row.addWidget(button, 1)
        self.scope_buttons["all"].setChecked(True)
        form.addLayout(scope_row)
        self.range_frame = QWidget(page)
        range_layout = QVBoxLayout(self.range_frame)
        range_layout.setContentsMargins(0, 0, 0, 0)
        self.page_range = PageRangeProgressWidget([], parent=self.range_frame)
        self.page_range.range_changed.connect(self._on_page_range_changed)
        range_layout.addWidget(self.page_range)
        self.range_frame.hide()
        form.addWidget(self.range_frame)

        self.stages_label = self._setting_label(self.tr("Stages"))
        form.addWidget(self.stages_label)
        form.addWidget(self._build_stage_grid())
        # 参数区沿用原运行表单，收在一个可滚动的高级选项区。
        self.more_btn = ExpandingToolButton(page)
        self.more_btn.setText(self.tr("More options"))
        self.more_btn.setCheckable(True)
        self.more_btn.setObjectName("PipelineRunDialogMore")
        self.more_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more_btn.setIcon(QIcon(self._chevron_pixmap(False)))
        self.more_btn.toggled.connect(
            lambda expanded: self.more_btn.setIcon(QIcon(self._chevron_pixmap(expanded)))
        )
        self.advanced = QWidget(page)
        advanced_layout = QVBoxLayout(self.advanced)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        for builder in (self._build_detect_options, self._build_ocr_options,
                        self._build_inpaint_options, self._build_translate_options):
            builder(advanced_layout)

        # 语言是翻译任务的常用设置，放在折叠区之外。
        language_row = self.source_combobox.parentWidget()
        language_layout = language_row.layout()
        while language_layout.count():
            item = language_layout.takeAt(0)
            if item.widget() not in (None, self.source_combobox, self.target_combobox):
                item.widget().hide()
        for combo in (self.source_combobox, self.target_combobox):
            combo.setMinimumWidth(0)
            combo.setMaximumWidth(16777215)
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        language_layout.setSpacing(SPACE_1)
        language_layout.addWidget(self.source_combobox, 1)
        language_layout.addWidget(QLabel("→", language_row))
        language_layout.addWidget(self.target_combobox, 1)
        self._stage_bodies[STAGE_TRANSLATE].layout().removeWidget(language_row)
        self.language_row = language_row
        form.addWidget(language_row)

        # 长路径与低频选项保持纵向，较小屏幕也能滚动到全部控件。
        for control in (self.single_blk_combo, self.history_cb,
                        self.glossary_status, self.glossary_mode_combo):
            row_layout = control.parentWidget().layout()
            if isinstance(row_layout, QBoxLayout):
                row_layout.setDirection(QBoxLayout.Direction.TopToBottom)
        self.glossary_status.setWordWrap(True)
        self.wo_update_cb = ConfigCheckBox(self.tr("Run without update textstyle"), page)
        self.wo_update_cb.hide()
        self.overwrite_cb = ConfigCheckBox(self.tr("Replace existing translations"), page)
        self.overwrite_cb.toggled.connect(self._refresh_run_button)
        self.render_after_cb = ConfigCheckBox(self.tr("Render result images after processing"), page)
        self.render_after_cb.setChecked(pcfg.module.render_after_pipeline)
        self.render_after_cb.toggled.connect(self._refresh_run_button)
        form.addWidget(self.overwrite_cb)
        form.addWidget(self.render_after_cb)
        form.addWidget(self.more_btn)
        self.materials_btn = QPushButton(self.tr("Manage translation materials…"), self.advanced)
        self.materials_btn.clicked.connect(self.materials_requested.emit)
        advanced_layout.addWidget(self.materials_btn)
        self.more_btn.toggled.connect(self.advanced.setVisible)
        self.advanced.hide()
        form.addWidget(self.advanced)
        form.addStretch(1)
        return page

    def _add_settings_section(self, layout, stage, title):
        """桌面运行表单只用外层“更多选项”，阶段正文不再嵌套折叠。"""
        body = QWidget(self)
        body.setObjectName("RunPipelineSettingsSection")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(8)
        self._stage_sections[stage] = body
        self._stage_bodies[stage] = body
        layout.addWidget(body)
        return body_layout

    def _build_ocr_options(self, layout):
        # OCR 没有本次运行参数，不占一段空说明。
        pass

    def _on_stage_toggled(self, stage, checked):
        if not self._changing_task and stage in self._recognition_stages:
            self._recognition_stages[stage] = checked
        super()._on_stage_toggled(stage, checked)

    def _refresh_stage_sections(self):
        super()._refresh_stage_sections()
        if hasattr(self, "advanced"):
            has_options = any(section.isVisibleTo(self.advanced)
                              for section in self._stage_sections.values())
            self.more_btn.setVisible(has_options)
            self.advanced.setVisible(has_options and self.more_btn.isChecked())

    def _build_stage_grid(self):
        frame = QWidget(self)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_1)
        for stage, module_type, label in (
            (STAGE_DETECT, "textdetector", self.tr("Detect text")),
            (STAGE_OCR, "ocr", self.tr("Recognize text")),
            (STAGE_TRANSLATE, "translator", self.tr("Translate text")),
            (STAGE_INPAINT, "inpainter", self.tr("Repair images")),
        ):
            row = WorkbenchStage(module_type, label, frame)
            if stage not in {STAGE_DETECT, STAGE_OCR}:
                row.button.hide()
                row.layout().insertWidget(1, QLabel(self.tr("Engine"), row), 1)
            row.button.toggled.connect(lambda checked, s=stage: self._on_stage_toggled(s, checked))
            row.module_selected.connect(self.module_selected.emit)
            self._stage_activators[stage] = row
            layout.addWidget(row)
        return frame

    def _build_button_row(self):
        layout = QVBoxLayout()
        self.run_summary = QLabel(self)
        self.run_summary.setObjectName("PipelineRunDialogSummary")
        self.run_summary.setWordWrap(True)
        layout.addWidget(self.run_summary)
        self.run_btn = QPushButton(self.tr("Start task"), self)
        self.run_btn.setObjectName("PipelineRunDialogRun")
        self.run_btn.setMinimumHeight(34)
        self.run_btn.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        close = QPushButton(self.tr("Close"), self)
        close.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(self.run_btn)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        return layout

    def activate_task_mode(self, *_):
        allowed = {"recognize": {STAGE_DETECT, STAGE_OCR},
                   "translate": {STAGE_TRANSLATE}, "inpaint": {STAGE_INPAINT},
                   "render": set()}[self.task_mode()]
        self._changing_task = True
        for stage, row in self._stage_activators.items():
            row.setVisible(stage in allowed)
            checked = stage in allowed and self._recognition_stages.get(stage, True)
            row.button.setEnabled(stage in {STAGE_DETECT, STAGE_OCR})
            row.button.setChecked(checked)
            row._refresh_active_state(checked)
        self._changing_task = False
        self.stages_label.setVisible(self.task_mode() == "recognize")
        self.overwrite_cb.setVisible(self.task_mode() == "translate")
        self.language_row.setVisible(self.task_mode() == "translate")
        self.materials_btn.setVisible(self.task_mode() == "translate")
        self.render_after_cb.setVisible(not self.is_render_only())
        self.more_btn.setVisible(not self.is_render_only())
        self.advanced.setVisible(not self.is_render_only() and self.more_btn.isChecked())
        self._refresh_stage_sections()
        self._refresh_run_button()

    def _refresh_run_button(self, *_):
        super()._refresh_run_button()
        pages = self.page_filter()
        count = len(self._page_names if pages is None else pages)
        self.run_btn.setEnabled(bool(count) and self.run_btn.isEnabled())
        labels = {"recognize": self.tr("Start recognition"), "translate": self.tr("Start translation"),
                  "inpaint": self.tr("Start repair"), "render": self.tr("Generate images")}
        self.run_btn.setText(labels[self.task_mode()])
        self.run_summary.setText(self.tr("%1 · %2 page(s)").replace(
            "%1", self.task_combo.currentText()).replace("%2", str(count)))
        if self._scope == "current":
            scope = self.tr("Current page: %1").replace("%1", self._project.current_img or "—")
        elif self._scope == "range":
            start, end = self.page_range.range_values()
            scope = self.tr("Page range: %1–%2").replace("%1", str(start)).replace("%2", str(end))
        else:
            scope = self.tr("All pages")
        self.run_summary.setText(self.run_summary.text() + " · " + scope)
        if self.task_mode() == "translate":
            policy = self.tr("Replace existing translations") if self.overwrite_cb.isChecked() else self.tr("Only empty translations")
            self.run_summary.setText(self.run_summary.text() + " · " + policy)
        if not self.is_render_only():
            policy = self.tr("Render result images after processing") if self.render_after_cb.isChecked() else self.tr("Save project data only")
            self.run_summary.setText(self.run_summary.text() + "\n" + policy)

    def _on_page_range_changed(self, start, end):
        super()._on_page_range_changed(start, end)
        self._refresh_run_button()

    def set_scope(self, scope):
        if scope not in self.scope_buttons:
            return
        self._scope = scope
        self.scope_buttons[scope].setChecked(True)
        self.range_frame.setVisible(scope == "range")
        self._refresh_run_button()

    def is_render_only(self):
        return self.task_mode() == "render"

    def page_filter(self):
        if self._scope == "current":
            current = self._project.current_img
            return [current] if current in self._page_names else []
        if self._scope == "all":
            return None
        return super().page_filter()

    def refresh_project_state(self):
        names = list(self._project.pages)
        key = (self._project.directory, tuple(names))
        if key != self._project_key:
            self._project_key = key
            old = self.page_range
            old.range_changed.disconnect()
            self._page_names = names
            self.page_range = PageRangeProgressWidget(names, parent=self.range_frame)
            row = self.page_range.range_start.parentWidget()
            row.findChildren(QLabel)[0].hide()
            row.layout().removeWidget(self.page_range.progress_label)
            self.page_range.layout().addWidget(self.page_range.progress_label)
            self.range_frame.layout().replaceWidget(old, self.page_range)
            old.hide()
            old.deleteLater()
            self.page_range.range_changed.connect(self._on_page_range_changed)
            self.set_scope("all")
        self._progress_codes = [self._project._image_info.get(name, {}).get("finish_code", 0)
                                for name in names]
        self.empty_hint.setVisible(not names)
        self._scroll.setVisible(bool(names))
        self._refresh_run_button()

    def set_translator_metadata(self, *args):
        super().set_translator_metadata(*args)
        for combo in (self.source_combobox, self.target_combobox):
            combo.setMinimumWidth(0)
            combo.setMaximumWidth(16777215)

    def sync_runtime_options(self):
        """打开窗口时静默回显设置页改过的配置，保留本次任务与范围。"""
        for control, value in ((self.keep_lines_cb, pcfg.module.keep_exist_textlines),
                               (self.skip_simple_cb, pcfg.module.check_need_inpaint),
                               (self.history_cb, pcfg.module.llm_translate_context),
                               (self.story_cb, pcfg.module.llm_story_context),
                               (self.glossary_cb, bool(pcfg.module.llm_glossary_path)),
                               (self.render_after_cb, pcfg.module.render_after_pipeline)):
            control.blockSignals(True)
            control.setChecked(bool(value))
            control.blockSignals(False)
        self.token_spin.blockSignals(True)
        self.token_spin.setValue(pcfg.module.llm_prior_context_token_budget)
        self.token_spin.blockSignals(False)
        for combo, value in ((self.single_blk_combo, pcfg.module.single_blk_translate_mode),
                              (self.glossary_mode_combo, pcfg.module.llm_glossary_mode)):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            combo.blockSignals(False)
        self._refresh_token_visibility(self.history_cb.isChecked())
        self._refresh_glossary()

    def _resize_to_fit(self):
        # 保留用户调整的窗口尺寸；高级参数过长时在内容区滚动。
        self.updateGeometry()
