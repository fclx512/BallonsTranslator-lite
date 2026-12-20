"""QML controller for Settings -> Workbench."""

from __future__ import annotations

from PySide6.QtCore import Property, Signal, Slot

from utils.config import pcfg

from .settings_common import BaseSettingsController


class WorkbenchController(BaseSettingsController):
    mergeOversizeRatioChanged = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)

    @Property(int, notify=mergeOversizeRatioChanged)
    def mergeOversizePercent(self) -> int:
        ratio = float(getattr(pcfg, "workbench_merge_oversize_ratio", 0.85))
        return max(10, min(100, int(round(ratio * 100))))

    @Slot(int)
    def setMergeOversizePercent(self, value: int) -> None:
        try:
            value = max(10, min(100, int(value)))
        except (TypeError, ValueError):
            return
        ratio = value / 100.0
        if abs(ratio - float(pcfg.workbench_merge_oversize_ratio)) < 1e-9:
            return
        pcfg.workbench_merge_oversize_ratio = ratio
        self.mergeOversizeRatioChanged.emit()
        self._save()
