"""Thin QML-facing controller around the existing ``pcfg`` program config.

This is the Phase-1 spike boundary: QML only reads properties and calls slots;
all persistence and theme resolution stay in Python.  The controller wraps the
real ``utils.config.pcfg`` fields (no parallel state) so the same values drive
both the legacy widgets and the QML windows during the migration period.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot

from utils.config import pcfg

from .settings_common import BaseSettingsController, StringListModel, module_registry

_ANIMATION_INDEX_TO_FPS = {0: 0, 1: 60, 2: 30, 3: -1}
_ANIMATION_FPS_TO_INDEX = {0: 0, 60: 1, 30: 2, -1: 3}


class SettingsController(BaseSettingsController):
    darkModeChanged = Signal()
    animationModeChanged = Signal()
    fitWindowChanged = Signal()
    fitWindowOnPageSwitchChanged = Signal()
    showSeqBadgeChanged = Signal()
    showTagBadgeChanged = Signal()
    clipTextOverflowChanged = Signal()
    contextMenuHoverApplyChanged = Signal()
    showDecorationsDuringDragChanged = Signal()
    undoStepsLimitChanged = Signal()
    redetectDetectorChanged = Signal()
    redetectDeviceChanged = Signal()
    originalTransparencyPresetChanged = Signal()
    settingsTargetChanged = Signal()

    def __init__(self, theme, persist: bool = True, parent: QObject | None = None):
        super().__init__(persist, parent)
        self._theme = theme
        self._settings_target_page = ""
        self._settings_pipeline_tab = -1
        self._theme.apply_theme(bool(pcfg.darkmode))
        self._theme.set_animation_enabled(int(getattr(pcfg, "animation_fps", 0)) >= 0)
        self._detector_model = StringListModel(self._detector_keys())
        self._device_model = StringListModel(["CPU", "GPU"])

    def _detector_keys(self) -> list[str]:
        registry = module_registry("textdetector")
        if registry is None:
            return ["ppocrv6_onnx"]
        return list(registry.module_dict.keys())

    # ── helpers ───────────────────────────────────────────────

    def _apply_theme(self) -> None:
        self._theme.apply_theme(bool(pcfg.darkmode))

    # ── theme ─────────────────────────────────────────────────

    @Property(bool, notify=darkModeChanged)
    def darkMode(self) -> bool:
        return bool(pcfg.darkmode)

    @Slot(bool)
    def setDarkMode(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.darkmode):
            return
        pcfg.darkmode = enabled
        self._apply_theme()
        self.darkModeChanged.emit()
        self._save()

    # ── interface / canvas behavior ───────────────────────────

    @Property(int, notify=animationModeChanged)
    def animationMode(self) -> int:
        return _ANIMATION_FPS_TO_INDEX.get(int(getattr(pcfg, "animation_fps", 0)), 0)

    @Slot(int)
    def setAnimationMode(self, index: int) -> None:
        fps = _ANIMATION_INDEX_TO_FPS.get(int(index), 0)
        if int(getattr(pcfg, "animation_fps", 0)) == fps:
            return
        pcfg.animation_fps = fps
        self._theme.set_animation_enabled(fps >= 0)
        self.animationModeChanged.emit()
        self._save()

    @Property(bool, notify=fitWindowChanged)
    def fitWindow(self) -> bool:
        return bool(pcfg.open_image_fit_window)

    @Slot(bool)
    def setFitWindow(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.open_image_fit_window):
            return
        pcfg.open_image_fit_window = enabled
        self.fitWindowChanged.emit()
        self._save()

    @Property(bool, notify=fitWindowOnPageSwitchChanged)
    def fitWindowOnPageSwitch(self) -> bool:
        return bool(pcfg.fit_window_on_page_switch)

    @Slot(bool)
    def setFitWindowOnPageSwitch(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.fit_window_on_page_switch):
            return
        pcfg.fit_window_on_page_switch = enabled
        self.fitWindowOnPageSwitchChanged.emit()
        self._save()

    @Property(str, notify=settingsTargetChanged)
    def settingsTargetPage(self) -> str:
        return self._settings_target_page

    @Property(int, notify=settingsTargetChanged)
    def settingsPipelineTab(self) -> int:
        return self._settings_pipeline_tab

    @Slot(str, int)
    def setSettingsTarget(self, page: str, pipeline_tab: int) -> None:
        page = str(page or "")
        tab = int(pipeline_tab)
        if page == self._settings_target_page and tab == self._settings_pipeline_tab:
            return
        self._settings_target_page = page
        self._settings_pipeline_tab = tab
        self.settingsTargetChanged.emit()

    @Slot()
    def clearSettingsTarget(self) -> None:
        if not self._settings_target_page and self._settings_pipeline_tab < 0:
            return
        self._settings_target_page = ""
        self._settings_pipeline_tab = -1
        self.settingsTargetChanged.emit()

    @Property(bool, notify=showSeqBadgeChanged)
    def showSeqBadge(self) -> bool:
        return bool(pcfg.show_seq_badge)

    @Slot(bool)
    def setShowSeqBadge(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.show_seq_badge):
            return
        pcfg.show_seq_badge = enabled
        self.showSeqBadgeChanged.emit()
        self._save()

    @Property(bool, notify=showTagBadgeChanged)
    def showTagBadge(self) -> bool:
        return bool(pcfg.show_tag_badge)

    @Slot(bool)
    def setShowTagBadge(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.show_tag_badge):
            return
        pcfg.show_tag_badge = enabled
        self.showTagBadgeChanged.emit()
        self._save()

    @Property(bool, notify=clipTextOverflowChanged)
    def clipTextOverflow(self) -> bool:
        return bool(pcfg.clip_text_overflow)

    @Slot(bool)
    def setClipTextOverflow(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.clip_text_overflow):
            return
        pcfg.clip_text_overflow = enabled
        self.clipTextOverflowChanged.emit()
        self._save()

    @Property(bool, notify=contextMenuHoverApplyChanged)
    def contextMenuHoverApply(self) -> bool:
        return bool(getattr(pcfg, "context_menu_hover_apply", False))

    @Slot(bool)
    def setContextMenuHoverApply(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(getattr(pcfg, "context_menu_hover_apply", False)):
            return
        pcfg.context_menu_hover_apply = enabled
        self.contextMenuHoverApplyChanged.emit()
        self._save()

    @Property(bool, notify=showDecorationsDuringDragChanged)
    def showDecorationsDuringDrag(self) -> bool:
        return bool(pcfg.show_decorations_during_drag)

    @Slot(bool)
    def setShowDecorationsDuringDrag(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.show_decorations_during_drag):
            return
        pcfg.show_decorations_during_drag = enabled
        self.showDecorationsDuringDragChanged.emit()
        self._save()

    # ── placeholder / remaining canvas fields (Interface page) ──

    @Property("QVariant", constant=True)
    def redetectDetectorsModel(self):
        return self._detector_model

    @Property("QVariant", constant=True)
    def redetectDevicesModel(self):
        return self._device_model

    @Property(int, notify=undoStepsLimitChanged)
    def undoStepsLimit(self) -> int:
        return int(getattr(pcfg, "undo_steps_limit", 0))

    @Slot(int)
    def setUndoStepsLimit(self, value: int) -> None:
        try:
            value = max(0, min(500, int(value)))
        except (TypeError, ValueError):
            return
        if value == int(getattr(pcfg, "undo_steps_limit", 0)):
            return
        pcfg.undo_steps_limit = value
        self.undoStepsLimitChanged.emit()
        self._save()

    @Property(int, notify=redetectDetectorChanged)
    def redetectDetector(self) -> int:
        return self._detector_model.index_of(
            str(getattr(pcfg, "region_redetect_detector", ""))
        )

    @Slot(int)
    def setRedetectDetector(self, index: int) -> None:
        keys = self._detector_model.values()
        if not (0 <= int(index) < len(keys)):
            return
        key = keys[int(index)]
        if key == str(getattr(pcfg, "region_redetect_detector", "")):
            return
        pcfg.region_redetect_detector = key
        self.redetectDetectorChanged.emit()
        self._save()

    @Property(int, notify=redetectDeviceChanged)
    def redetectDevice(self) -> int:
        return 1 if str(getattr(pcfg, "region_redetect_device", "cpu")).lower() == "cuda" else 0

    @Slot(int)
    def setRedetectDevice(self, index: int) -> None:
        value = "cuda" if int(index) == 1 else "cpu"
        if value == str(getattr(pcfg, "region_redetect_device", "cpu")).lower():
            return
        pcfg.region_redetect_device = value
        self.redetectDeviceChanged.emit()
        self._save()

    @Property(int, notify=originalTransparencyPresetChanged)
    def originalTransparencyPreset(self) -> int:
        return int(getattr(pcfg, "original_transparency_preset", 20))

    @Slot(int)
    def setOriginalTransparencyPreset(self, value: int) -> None:
        try:
            value = max(0, min(99, int(value)))
        except (TypeError, ValueError):
            return
        if value == int(getattr(pcfg, "original_transparency_preset", 20)):
            return
        pcfg.original_transparency_preset = value
        self.originalTransparencyPresetChanged.emit()
        self._save()
