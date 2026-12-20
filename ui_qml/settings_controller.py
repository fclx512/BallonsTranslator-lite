"""Thin QML-facing controller around the existing ``pcfg`` program config.

This is the Phase-1 spike boundary: QML only reads properties and calls slots;
all persistence and theme resolution stay in Python.  The controller wraps the
real ``utils.config.pcfg`` fields (no parallel state) so the same values drive
both the legacy widgets and the QML windows during the migration period.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot

from utils.config import pcfg, save_config
from utils.logger import logger as LOGGER

_ANIMATION_INDEX_TO_FPS = {0: 0, 1: 60, 2: 30, 3: -1}
_ANIMATION_FPS_TO_INDEX = {0: 0, 60: 1, 30: 2, -1: 3}


class SettingsController(QObject):
    themeFamilyChanged = Signal()
    darkModeChanged = Signal()
    animationModeChanged = Signal()
    fitWindowChanged = Signal()
    fitWindowOnPageSwitchChanged = Signal()
    showSeqBadgeChanged = Signal()
    showTagBadgeChanged = Signal()
    clipTextOverflowChanged = Signal()
    showDecorationsDuringDragChanged = Signal()

    def __init__(self, theme, persist: bool = True, parent: QObject | None = None):
        super().__init__(parent)
        self._theme = theme
        self._persist = bool(persist)
        self._theme.apply_theme(self.themeFamily, bool(pcfg.darkmode))
        self._theme.set_animation_enabled(int(getattr(pcfg, "animation_fps", 0)) >= 0)

    # ── helpers ───────────────────────────────────────────────

    def _save(self) -> None:
        if not self._persist:
            return
        try:
            save_config()
        except Exception as exc:  # keep QML responsive; log the failure
            LOGGER.error(f"QML settings save failed: {exc}")

    def _apply_theme(self) -> None:
        self._theme.apply_theme(self.themeFamily, bool(pcfg.darkmode))

    # ── theme ─────────────────────────────────────────────────

    @Property(int, notify=themeFamilyChanged)
    def themeFamily(self) -> int:
        name = pcfg.dark_theme if pcfg.darkmode else pcfg.light_theme
        return 1 if str(name).startswith("eva") else 0

    @Slot(int)
    def setThemeFamily(self, value: int) -> None:
        value = 1 if int(value) == 1 else 0
        if value == self.themeFamily:
            return
        if value == 1:
            pcfg.light_theme, pcfg.dark_theme = "eva-light", "eva-dark"
        else:
            pcfg.light_theme, pcfg.dark_theme = "antheia-light", "antheia-dark"
        self._apply_theme()
        self.themeFamilyChanged.emit()
        self._save()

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
