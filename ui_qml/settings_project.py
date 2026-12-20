"""QML controller for Settings -> Project."""

from __future__ import annotations

from PySide6.QtCore import Property, Signal, Slot

from utils.config import pcfg

from .settings_common import BaseSettingsController

_FORMATS = ("PNG", "JPG", "WEBP", "JXL")
_INTERMEDIATE_FORMATS = ("PNG", "JXL")


def _format_index(ext: str, choices: tuple[str, ...]) -> int:
    name = str(ext or "").lstrip(".").upper()
    try:
        return choices.index(name)
    except ValueError:
        return 0


class ProjectController(BaseSettingsController):
    openRecentOnStartupChanged = Signal()
    imgsaveFormatChanged = Signal()
    imgsaveAutoFormatChanged = Signal()
    imgsaveQualityChanged = Signal()
    qualityEditableChanged = Signal()
    intermediateFormatChanged = Signal()
    batchBackupVersionsChanged = Signal()
    autoCleanTempProjectsChanged = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)

    # ── Startup ──────────────────────────────────────────────

    @Property(bool, notify=openRecentOnStartupChanged)
    def openRecentOnStartup(self) -> bool:
        return bool(pcfg.open_recent_on_startup)

    @Slot(bool)
    def setOpenRecentOnStartup(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.open_recent_on_startup):
            return
        pcfg.open_recent_on_startup = enabled
        self.openRecentOnStartupChanged.emit()
        self._save()

    # ── Output ───────────────────────────────────────────────

    @Property(int, notify=imgsaveFormatChanged)
    def imgsaveFormat(self) -> int:
        return _format_index(pcfg.imgsave_ext, _FORMATS)

    @Slot(int)
    def setImgsaveFormat(self, index: int) -> None:
        index = max(0, min(int(index), len(_FORMATS) - 1))
        ext = "." + _FORMATS[index].lower()
        if ext == str(pcfg.imgsave_ext).lower():
            return
        pcfg.imgsave_ext = ext
        self.imgsaveFormatChanged.emit()
        self.qualityEditableChanged.emit()
        self._save()

    @Property(bool, notify=imgsaveAutoFormatChanged)
    def imgsaveAutoFormat(self) -> bool:
        return bool(pcfg.imgsave_auto_format)

    @Slot(bool)
    def setImgsaveAutoFormat(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.imgsave_auto_format):
            return
        pcfg.imgsave_auto_format = enabled
        self.imgsaveAutoFormatChanged.emit()
        self.qualityEditableChanged.emit()
        self._save()

    @Property(bool, notify=qualityEditableChanged)
    def qualityEditable(self) -> bool:
        # Legacy behavior: auto-format may match a lossy source, so quality
        # stays editable; otherwise PNG disables it.
        if bool(pcfg.imgsave_auto_format):
            return True
        return _format_index(pcfg.imgsave_ext, _FORMATS) != 0

    @Property(int, notify=imgsaveQualityChanged)
    def imgsaveQuality(self) -> int:
        try:
            return int(pcfg.imgsave_quality)
        except (TypeError, ValueError):
            return 100

    @Slot(int)
    def setImgsaveQuality(self, value: int) -> None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            return
        value = max(0, min(100, value))
        if value == int(pcfg.imgsave_quality):
            return
        pcfg.imgsave_quality = value
        self.imgsaveQualityChanged.emit()
        self._save()

    @Property(int, notify=intermediateFormatChanged)
    def intermediateFormat(self) -> int:
        return _format_index(pcfg.intermediate_imgsave_ext, _INTERMEDIATE_FORMATS)

    @Slot(int)
    def setIntermediateFormat(self, index: int) -> None:
        index = max(0, min(int(index), len(_INTERMEDIATE_FORMATS) - 1))
        ext = "." + _INTERMEDIATE_FORMATS[index].lower()
        if ext == str(pcfg.intermediate_imgsave_ext).lower():
            return
        pcfg.intermediate_imgsave_ext = ext
        self.intermediateFormatChanged.emit()
        self._save()

    # ── Backup ───────────────────────────────────────────────

    @Property(int, notify=batchBackupVersionsChanged)
    def batchBackupVersions(self) -> int:
        return int(getattr(pcfg, "batch_backup_versions", 1))

    @Slot(int)
    def setBatchBackupVersions(self, value: int) -> None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            return
        value = max(1, min(5, value))
        if value == int(pcfg.batch_backup_versions):
            return
        pcfg.batch_backup_versions = value
        self.batchBackupVersionsChanged.emit()
        self._save()

    # ── Temporary Projects ───────────────────────────────────

    @Property(bool, notify=autoCleanTempProjectsChanged)
    def autoCleanTempProjects(self) -> bool:
        return bool(pcfg.auto_clean_temp_projects)

    @Slot(bool)
    def setAutoCleanTempProjects(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.auto_clean_temp_projects):
            return
        pcfg.auto_clean_temp_projects = enabled
        self.autoCleanTempProjectsChanged.emit()
        self._save()
