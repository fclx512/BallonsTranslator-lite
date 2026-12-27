"""Prototype-only bridge for coalesced drag previews on the QML typing workspace.

The prototype reuses ``MainWindowController`` for project loading, block state,
real text rendering and the existing undo stack.  This bridge only adds the
coalesced drag session used by the prototype's format drag labels (live
preview without a history entry per mouse move, one undo command on release,
Esc restores the snapshot).
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Property, Signal, Slot
from PySide6.QtGui import QFontDatabase

from .main_window_controller import (
    MainWindowController,
    _TextCommand,
    _restore_block_snapshot,
    _snapshot_block,
)


class TypingPrototypeBridge(QObject):
    """QML-facing helper kept outside the production controller."""

    effectStateChanged = Signal()
    adjustStateChanged = Signal()

    def __init__(self, controller: MainWindowController, parent: QObject | None = None):
        super().__init__(parent)
        self._controller = controller
        self._snapshots: list[tuple[str, int, dict, object]] | None = None
        controller.textPanelChanged.connect(self.effectStateChanged)
        controller.undoStateChanged.connect(self.effectStateChanged)
        controller.blocksChanged.connect(self.effectStateChanged)
        controller.currentPageIndexChanged.connect(self.effectStateChanged)
        controller.selectionChanged.connect(self.effectStateChanged)

    @Property(bool, notify=adjustStateChanged)
    def isAdjusting(self) -> bool:
        return self._snapshots is not None or self._controller.interactiveEditActive

    @Slot(str)
    def beginAdjust(self, label: str) -> None:
        self._controller.beginInteractiveEdit(label)
        self.adjustStateChanged.emit()

    @Slot()
    def commitAdjust(self) -> None:
        self._controller.commitInteractiveEdit()
        self.adjustStateChanged.emit()

    @Slot()
    def cancelAdjust(self) -> None:
        if self._snapshots is not None:
            self.cancelEffectAdjust()
        self._controller.cancelInteractiveEdit()
        self.adjustStateChanged.emit()

    @Slot(result="QVariantList")
    def scalableFontFamilies(self) -> list[str]:
        return [
            family
            for family in QFontDatabase.families()
            if not family.startswith("@") and QFontDatabase.isScalable(family)
        ]

    def _family_style_weights(self, family: str) -> list[tuple[str, int]]:
        result: list[tuple[str, int]] = []
        for style in QFontDatabase.styles(family):
            weight = int(QFontDatabase.weight(family, style))
            if weight > 0:
                result.append((str(style), weight))
        return result

    @Slot(result="QVariantList")
    def fontWeightOptions(self) -> list[dict]:
        family = self._controller.selectedFontFamily
        options: list[dict] = []
        seen: set[int] = set()
        if QFontDatabase.isScalable(family):
            for style, weight in self._family_style_weights(family):
                if weight in seen:
                    continue
                seen.add(weight)
                options.append({"weight": weight, "style": style})
        options.sort(key=lambda entry: entry["weight"])
        current = self._selected_font_weight(family)
        if current not in seen:
            options.append({"weight": current, "style": ""})
            options.sort(key=lambda entry: entry["weight"])
        return options

    def _selected_font_weight(self, family: str) -> int:
        fmt = self._controller._active_format_target()
        value = getattr(fmt, "font_weight", None) if fmt is not None else None
        if isinstance(value, int) and value > 0:
            return value
        face = str(getattr(fmt, "_style_name", "") or "") if fmt is not None else ""
        if face and QFontDatabase.isScalable(family):
            for style, weight in self._family_style_weights(family):
                if style == face:
                    return weight
        return 400

    @Slot()
    def beginEffectAdjust(self) -> None:
        if self._snapshots is not None:
            return
        self._controller.commitTextEdit()
        blocks = self._controller._selected_blocks()
        page_name = self._controller._current_page_name()
        self._snapshots = [
            (page_name, blk.bid, _snapshot_block(blk), blk) for blk in blocks
        ]
        self.adjustStateChanged.emit()

    @Slot(str, "QVariant")
    def previewEffect(self, kind: str, value) -> None:
        if self._snapshots is None:
            return
        snapshots = self._snapshots
        key = str(kind)
        changed = []
        for _page_name, _bid, _before, blk in snapshots:
            if key == "fontSize":
                try:
                    target = max(1.0, min(1000.0, float(value)))
                except (TypeError, ValueError):
                    continue
                if abs(blk.font_size - target) >= 1e-6:
                    blk.font_size = target
                    changed.append(blk)
            elif key == "letterSpacing":
                try:
                    target = max(0.1, float(value))
                except (TypeError, ValueError):
                    continue
                if abs(blk.letter_spacing - target) >= 1e-6:
                    blk.letter_spacing = target
                    changed.append(blk)
            elif key == "lineSpacing":
                try:
                    target = max(0.1, float(value))
                except (TypeError, ValueError):
                    continue
                if abs(blk.line_spacing - target) >= 1e-6:
                    blk.line_spacing = target
                    changed.append(blk)
        if changed:
            self._controller._after_blocks_edited(changed)

    @Slot()
    def commitEffectAdjust(self) -> None:
        snapshots = self._snapshots
        self._snapshots = None
        if snapshots:
            entries = []
            for page_name, bid, before, blk in snapshots:
                after = _snapshot_block(blk)
                if before != after:
                    entries.append((page_name, bid, before, after))
            if entries:
                self._controller._push_undo_command(_TextCommand("text", entries))
        self.adjustStateChanged.emit()

    @Slot()
    def cancelEffectAdjust(self) -> None:
        snapshots = self._snapshots
        self._snapshots = None
        changed = []
        if snapshots:
            for _page_name, _bid, before, blk in snapshots:
                if _snapshot_block(blk) == before:
                    continue
                _restore_block_snapshot(blk, before)
                changed.append(blk)
        if changed:
            self._controller._after_blocks_edited(changed)
        self.adjustStateChanged.emit()
