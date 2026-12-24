"""QML controller for Settings -> Quick Menus (pie/ring menu editor)."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QCoreApplication,
    QModelIndex,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import QKeySequence

from utils import config as config_module
from utils.config import DEFAULT_PIE_MENUS, pcfg
from utils.shortcut_conflicts import find_conflict_keys

from .settings_common import BaseSettingsController, StringListModel, translate
from .settings_shortcuts import (
    _DEFAULT_SHORTCUTS,
    _MODIFIER_KEYS,
    default_keys_for,
    sequence_from_key_event,
)

SECTOR_MAX_CARDS = 3
LIST_PANELS = 5
LIST_PANEL_MAX_ITEMS = 3
PIE_MENU_MAX = 4
SECTOR_CHOICES = (4, 6, 8)
SEPARATOR_SENTINEL = "---"
PIE_MENU_TR_CONTEXT = "PieMenu"

_CATEGORY_LABEL_SOURCES = {
    "basic": ("Basic Editing", "accentDetect"),
    "text": ("Text Operations", "accentOCR"),
    "pipeline": ("Pipeline", "accentTranslate"),
    "view": ("View", "accentInpaint"),
    "toggle": ("Canvas Options", "danger"),
}

_CATALOG = {
    # id: (label source, context, category, is_toggle)
    "copy": ("Copy", "Canvas", "basic", False),
    "paste": ("Paste", "Canvas", "basic", False),
    "delete": ("Delete", "Canvas", "basic", False),
    "delete_mask": ("Delete mask", "Canvas", "basic", False),
    "copy_src": ("Copy source text", "Canvas", "basic", False),
    "paste_src": ("Paste source text", "Canvas", "basic", False),
    "reset_angle": ("Reset Angle", "Canvas", "text", False),
    "squeeze": ("Squeeze", "Canvas", "text", False),
    "auto_layout": ("Auto layout", "Canvas", "text", False),
    "align": ("Align", "Canvas", "", False),
    "align_left": ("Align Left Edges", "Canvas", "text", False),
    "align_right": ("Align Right Edges", "Canvas", "text", False),
    "align_top": ("Align Top Edges", "Canvas", "text", False),
    "align_bottom": ("Align Bottom Edges", "Canvas", "text", False),
    "align_hcenter": ("Align Horizontal Centers", "Canvas", "text", False),
    "align_vcenter": ("Align Vertical Centers", "Canvas", "text", False),
    "merge": ("Merge", "Canvas", "text", False),
    "behavior": ("Snap Alignment", "Canvas", "", False),
    "translate": ("translate", "Canvas", "pipeline", False),
    "ocr": ("OCR", "Canvas", "pipeline", False),
    "ocr_translate": ("OCR and translate", "Canvas", "pipeline", False),
    "ocr_translate_inpaint": ("OCR, translate and inpaint", "Canvas", "pipeline", False),
    "inpaint": ("Inpaint only", "Canvas", "pipeline", False),
    "undo": ("Undo", "Canvas", "", False),
    "redo": ("Redo", "Canvas", "", False),
    "fit_window": ("Fit to Window", "Canvas", "", False),
    "zoom_in": ("Zoom In", "Canvas", "", False),
    "zoom_out": ("Zoom Out", "Canvas", "", False),
    "prev_page": ("Previous Page", "Canvas", "", False),
    "next_page": ("Next Page", "Canvas", "", False),
    "snap_alignment": ("Snap Alignment", "Canvas", "toggle", True),
    "seq_badge": ("Sequence Badge", "Canvas", "toggle", True),
    "tag_badge": ("Tag Badge", "Canvas", "toggle", True),
    "clip_overflow": ("Overflow Clip", "Canvas", "toggle", True),
    "overflow_mode": ("Overflow Mode", "Canvas", "toggle", True),
    "drag_decorations": ("Show decorations while resizing", "Canvas", "toggle", True),
    "act_ocr_fix": ("Vision OCR Fix", "BlockActions", "tags", False),
    "act_retranslate": ("Contextual Retranslate", "BlockActions", "tags", False),
}


def _normalize_menu(menu) -> dict:
    if not isinstance(menu, dict):
        menu = {}
    sectors = menu.get("sectors", 8)
    if sectors not in (4, 6, 8):
        sectors = 8
    slots = menu.get("slots", [])
    if not isinstance(slots, list):
        slots = []
    slots = slots[:sectors] + [[] for _ in range(sectors - len(slots[:sectors]))]
    slots = [
        [cid for cid in lst[:SECTOR_MAX_CARDS] if isinstance(cid, str)]
        for lst in slots
    ]
    layout = menu.get("layout", "ring")
    if layout not in ("ring", "list"):
        layout = "ring"
    direction = menu.get("direction", "right")
    if direction not in ("left", "right"):
        direction = "right"
    panels = menu.get("panels", [])
    if not isinstance(panels, list):
        panels = []
    if not panels:
        legacy = menu.get("items", [])
        if isinstance(legacy, list) and legacy:
            panels = [
                legacy[i:i + LIST_PANEL_MAX_ITEMS]
                for i in range(0, len(legacy), LIST_PANEL_MAX_ITEMS)
            ]
    panels = (panels + [[] for _ in range(LIST_PANELS)])[:LIST_PANELS]
    panels = [
        [
            cid for cid in lst[:LIST_PANEL_MAX_ITEMS]
            if isinstance(cid, str) and cid and cid != SEPARATOR_SENTINEL
        ]
        if isinstance(lst, list)
        else []
        for lst in panels
    ]
    return {
        "id": menu.get("id", ""),
        "name": menu.get("name", ""),
        "trigger": menu.get("trigger", ""),
        "sectors": sectors,
        "layout": layout,
        "slots": slots,
        "direction": direction,
        "panels": panels,
    }


def _display_name(menu: dict) -> str:
    name = menu.get("name", "") if isinstance(menu, dict) else ""
    if not name:
        return ""
    return QCoreApplication.translate(PIE_MENU_TR_CONTEXT, name)


class _PaletteModel(QAbstractListModel):
    CmdIdRole = int(Qt.ItemDataRole.UserRole) + 1
    LabelRole = int(Qt.ItemDataRole.UserRole) + 2
    CategoryLabelRole = int(Qt.ItemDataRole.UserRole) + 3
    CategoryKeyRole = int(Qt.ItemDataRole.UserRole) + 4
    UsedRole = int(Qt.ItemDataRole.UserRole) + 5

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {
            self.CmdIdRole: b"cmdId",
            self.LabelRole: b"label",
            self.CategoryLabelRole: b"categoryLabel",
            self.CategoryKeyRole: b"categoryKey",
            self.UsedRole: b"used",
        }

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        return {
            self.CmdIdRole: "cmdId",
            self.LabelRole: "label",
            self.CategoryLabelRole: "categoryLabel",
            self.CategoryKeyRole: "categoryKey",
            self.UsedRole: "used",
        }.get(role) and row.get(
            {
                self.CmdIdRole: "cmdId",
                self.LabelRole: "label",
                self.CategoryLabelRole: "categoryLabel",
                self.CategoryKeyRole: "categoryKey",
                self.UsedRole: "used",
            }[role]
        )

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def set_used(self, used: set[str]) -> None:
        changed = False
        for row in self._rows:
            value = row["cmdId"] in used
            if row.get("used") != value:
                row["used"] = value
                changed = True
        if changed and self._rows:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._rows) - 1, 0),
                [self.UsedRole],
            )


class SlotGroupModel(QAbstractListModel):
    IndexRole = int(Qt.ItemDataRole.UserRole) + 1
    CommandsRole = int(Qt.ItemDataRole.UserRole) + 2
    CountRole = int(Qt.ItemDataRole.UserRole) + 3

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {
            self.IndexRole: b"slotIndex",
            self.CommandsRole: b"commands",
            self.CountRole: b"slotCount",
        }

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role in (self.IndexRole, Qt.ItemDataRole.DisplayRole):
            return row["slotIndex"]
        if role == self.CommandsRole:
            return row["commands"]
        if role == self.CountRole:
            return row["slotCount"]
        return None

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()


class QuickMenusController(BaseSettingsController):
    menusChanged = Signal()
    currentChanged = Signal()
    previewChanged = Signal()
    paletteChanged = Signal()
    conflictChanged = Signal()
    statusMessageChanged = Signal()
    hintChanged = Signal()
    triggerRecordingChanged = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)
        self._menus = [
            _normalize_menu(m) for m in (pcfg.pie_menus or [])
        ]
        if not self._menus:
            self._menus = [_normalize_menu({})]
        self._current = 0
        self._tab_model = StringListModel()
        self._slot_model = SlotGroupModel(self)
        self._command_model = _PaletteModel(self)
        self._toggle_model = _PaletteModel(self)
        self._status_message = ""
        self._conflict = False
        self._conflict_text = ""
        self._recording_trigger = False
        self._labels: dict[str, str] = {}
        self._categories: dict[str, str] = {}
        for cid, (source, context, _cat, _toggle) in _CATALOG.items():
            self._labels[cid] = QCoreApplication.translate(context, source)
        for key, (source, _token) in _CATEGORY_LABEL_SOURCES.items():
            self._categories[key] = QCoreApplication.translate(
                "PieMenuEditor", source
            )
        self._build_palettes()
        self._reload()

    # ── models / properties ─────────────────────────────────

    @Property("QVariant", constant=True)
    def tabsModel(self):
        return self._tab_model

    @Property("QVariant", constant=True)
    def previewModel(self):
        return self._slot_model

    @Property("QVariant", constant=True)
    def commandsModel(self):
        return self._command_model

    @Property("QVariant", constant=True)
    def togglesModel(self):
        return self._toggle_model

    @Property(int, notify=menusChanged)
    def menuCount(self) -> int:
        return len(self._menus)

    @Property(int, notify=previewChanged)
    def previewSlotCount(self) -> int:
        menu = self._current_menu() or {}
        key = "panels" if menu.get("layout", "ring") == "list" else "slots"
        return len(menu.get(key, []) or [])

    @Property(int, notify=currentChanged)
    def currentIndex(self) -> int:
        return self._current

    @Property(bool, notify=currentChanged)
    def currentHasMenu(self) -> bool:
        return 0 <= self._current < len(self._menus)

    @Property(str, notify=currentChanged)
    def currentName(self) -> str:
        menu = self._current_menu()
        return menu.get("name", "") if menu else ""

    @Property(str, notify=currentChanged)
    def currentDisplayName(self) -> str:
        menu = self._current_menu()
        return _display_name(menu) if menu else ""

    @Property(str, constant=True)
    def triggerPlaceholder(self) -> str:
        return translate("PieMenuEditor", "Press shortcut")

    @Property(str, notify=currentChanged)
    def currentTriggerDisplay(self) -> str:
        menu = self._current_menu()
        trigger = menu.get("trigger", "") if menu else ""
        if not trigger:
            return ""
        try:
            return QKeySequence(trigger).toString(
                QKeySequence.SequenceFormat.NativeText
            )
        except Exception:
            return trigger

    @Property(int, notify=currentChanged)
    def currentStyleIndex(self) -> int:
        menu = self._current_menu()
        if not menu:
            return 0
        return 1 if menu.get("layout", "ring") == "list" else 0

    @Property(bool, notify=currentChanged)
    def currentIsList(self) -> bool:
        menu = self._current_menu()
        return bool(menu) and menu.get("layout", "ring") == "list"

    @Property(int, notify=currentChanged)
    def currentSectorsIndex(self) -> int:
        menu = self._current_menu()
        sectors = menu.get("sectors", 8) if menu else 8
        return SECTOR_CHOICES.index(sectors) if sectors in SECTOR_CHOICES else 2

    @Property(int, notify=currentChanged)
    def currentDirectionIndex(self) -> int:
        menu = self._current_menu()
        if not menu:
            return 0
        return 1 if menu.get("direction", "right") == "left" else 0

    @Property(bool, notify=currentChanged)
    def currentHasTrigger(self) -> bool:
        menu = self._current_menu()
        return bool(menu and menu.get("trigger", ""))

    @Property(bool, notify=conflictChanged)
    def conflictVisible(self) -> bool:
        return self._conflict

    @Property(str, notify=conflictChanged)
    def conflictText(self) -> str:
        return self._conflict_text

    @Property(str, notify=hintChanged)
    def paletteHint(self) -> str:
        menu = self._current_menu() or {}
        if menu.get("layout") == "list":
            return translate(
                "PieMenuEditor",
                "Commands (drag onto the list; drag cards to reorder, right-click a card to remove):",
            )
        return translate(
            "PieMenuEditor",
            "Commands (drag onto the menu; max %1 per sector, right-click a card to remove):",
        ).replace("%1", str(SECTOR_MAX_CARDS))

    @Property(str, constant=True)
    def toggleHint(self) -> str:
        return translate(
            "PieMenuEditor",
            "Canvas Options (checkbox commands — click a card in the menu to switch it on/off):",
        )

    @Property(str, notify=statusMessageChanged)
    def statusMessage(self) -> str:
        return self._status_message

    @Property(bool, notify=triggerRecordingChanged)
    def triggerRecording(self) -> bool:
        return self._recording_trigger

    def _set_status(self, text: str) -> None:
        text = str(text or "")
        if text == self._status_message:
            return
        self._status_message = text
        self.statusMessageChanged.emit()

    def _current_menu(self):
        if not self._menus or not (0 <= self._current < len(self._menus)):
            return None
        return self._menus[self._current]

    # ── build helpers ───────────────────────────────────────

    def _build_palettes(self) -> None:
        commands = []
        toggles = []
        for cid, (_source, _ctx, cat, is_toggle) in _CATALOG.items():
            if not cat or cat == "tags":
                continue
            category_label = self._categories.get(cat, cat)
            category_key = _CATEGORY_LABEL_SOURCES.get(cat, ("", "accent"))[1]
            item = {
                "cmdId": cid,
                "label": self._labels.get(cid, cid),
                "categoryLabel": category_label,
                "categoryKey": category_key,
                "used": False,
            }
            if cat == "toggle":
                toggles.append(item)
            elif cat in ("basic", "text", "pipeline", "view"):
                commands.append(item)
        commands.sort(key=lambda r: r["label"].lower())
        toggles.sort(key=lambda r: r["label"].lower())
        self._command_model.set_rows(commands)
        self._toggle_model.set_rows(toggles)
        self.paletteChanged.emit()

    def _cmd_info(self, cmd_id: str) -> dict:
        _source, _ctx, cat, is_toggle = _CATALOG.get(
            cmd_id, (cmd_id, "Canvas", "", False)
        )
        return {
            "cmdId": cmd_id,
            "label": self._labels.get(cmd_id, cmd_id),
            "isToggle": bool(is_toggle),
            "categoryKey": _CATEGORY_LABEL_SOURCES.get(cat, ("", "accent"))[1],
        }

    def _refresh_preview(self) -> None:
        menu = self._current_menu() or {}
        layout = menu.get("layout", "ring")
        groups = menu.get("panels" if layout == "list" else "slots", [])
        rows = []
        for idx, cmds in enumerate(groups):
            rows.append(
                {
                    "slotIndex": idx,
                    "commands": [self._cmd_info(cid) for cid in cmds],
                    "slotCount": len(groups),
                }
            )
        self._slot_model.set_rows(rows)
        used = {cid for group in groups for cid in group}
        self._command_model.set_used(used)
        self._toggle_model.set_used(used)
        self.previewChanged.emit()
        self.hintChanged.emit()

    def _refresh_tabs(self) -> None:
        titles = [_display_name(m) for m in self._menus]
        self._tab_model.set_values(titles)
        self.menusChanged.emit()

    def _refresh_conflicts(self) -> None:
        mapping: dict[str, list[str]] = {}
        for i, menu in enumerate(self._menus):
            trigger = menu.get("trigger", "")
            if trigger:
                mapping[f"pie_menu_{i}"] = [trigger]
        for aid in _DEFAULT_SHORTCUTS:
            keys = (pcfg.shortcuts or {}).get(aid) or default_keys_for(aid) or []
            mapping[aid] = [k for k in keys if k]
        conflicts = find_conflict_keys(mapping)
        menu = self._current_menu()
        trigger = menu.get("trigger", "") if menu else ""
        visible = bool(trigger and trigger in conflicts)
        text = (
            translate("PieMenuEditor", "Conflict: already in use")
            if visible
            else ""
        )
        if visible != self._conflict or text != self._conflict_text:
            self._conflict = visible
            self._conflict_text = text
            self.conflictChanged.emit()

    def _reload(self) -> None:
        self._refresh_tabs()
        self._refresh_preview()
        self._refresh_conflicts()
        self.currentChanged.emit()

    def _save(self) -> None:
        pcfg.pie_menus = copy.deepcopy(self._menus)
        self._save_config()

    def _save_config(self) -> None:
        BaseSettingsController._save(self)

    # ── slots: menu management ──────────────────────────────

    @Slot(int)
    def setCurrentIndex(self, index: int) -> None:
        index = int(index)
        if not (0 <= index < len(self._menus)):
            return
        if index == self._current:
            return
        self._current = index
        self._recording_trigger = False
        self.triggerRecordingChanged.emit()
        self._refresh_preview()
        self._refresh_conflicts()
        self.currentChanged.emit()

    @Slot(str)
    def setName(self, text: str) -> None:
        menu = self._current_menu()
        if menu is None:
            return
        menu["name"] = str(text or "")
        self._refresh_tabs()
        self._save()
        self.currentChanged.emit()

    @Slot()
    def startTriggerRecording(self) -> None:
        if self._current_menu() is None:
            return
        self._recording_trigger = True
        self.triggerRecordingChanged.emit()

    @Slot()
    def cancelTriggerRecording(self) -> None:
        if not self._recording_trigger:
            return
        self._recording_trigger = False
        self.triggerRecordingChanged.emit()

    @Slot(int, int)
    def commitTriggerRecording(self, key: int, modifiers: int) -> None:
        if not self._recording_trigger:
            return
        try:
            key_value = int(getattr(key, "value", key))
        except Exception:
            return
        # Keep recording while the user is only holding a modifier.
        if key_value in _MODIFIER_KEYS:
            return
        menu = self._current_menu()
        self._recording_trigger = False
        self.triggerRecordingChanged.emit()
        if menu is None:
            return
        seq = sequence_from_key_event(key, modifiers)
        menu["trigger"] = seq
        self._refresh_conflicts()
        self.currentChanged.emit()
        self._save()

    @Slot()
    def clearTrigger(self) -> None:
        menu = self._current_menu()
        if menu is None:
            return
        menu["trigger"] = ""
        self._refresh_conflicts()
        self.currentChanged.emit()
        self._save()

    @Slot(int)
    def setStyleIndex(self, index: int) -> None:
        menu = self._current_menu()
        if menu is None:
            return
        new_layout = "list" if int(index) == 1 else "ring"
        if new_layout == menu.get("layout", "ring"):
            return
        menu["layout"] = new_layout
        self._refresh_preview()
        self._refresh_conflicts()
        self.currentChanged.emit()
        self._save()

    @Slot(int)
    def setSectorsIndex(self, index: int) -> None:
        menu = self._current_menu()
        if menu is None:
            return
        idx = int(index)
        if not (0 <= idx < len(SECTOR_CHOICES)):
            return
        n = SECTOR_CHOICES[idx]
        menu["sectors"] = n
        slots = menu["slots"]
        slots = slots[:n] + [[] for _ in range(n - len(slots[:n]))]
        menu["slots"] = slots
        self._refresh_preview()
        self.currentChanged.emit()
        self._save()

    @Slot(int)
    def setDirectionIndex(self, index: int) -> None:
        menu = self._current_menu()
        if menu is None:
            return
        new_dir = "left" if int(index) == 1 else "right"
        if new_dir == menu.get("direction", "right"):
            return
        menu["direction"] = new_dir
        self._refresh_preview()
        self.currentChanged.emit()
        self._save()

    @Slot()
    def newMenu(self) -> None:
        if len(self._menus) >= PIE_MENU_MAX:
            self._set_status(
                translate(
                    "PieMenuEditor", "At most %1 quick menus are supported."
                ).replace("%1", str(PIE_MENU_MAX))
            )
            return
        n = len(self._menus) + 1
        self._menus.append(
            _normalize_menu(
                {
                    "id": f"menu{n}",
                    "name": translate("PieMenuEditor", "New Menu"),
                    "trigger": "",
                    "sectors": 8,
                    "layout": "ring",
                    "slots": [[] for _ in range(8)],
                }
            )
        )
        self._current = len(self._menus) - 1
        self._reload()
        self._save()

    @Slot(int)
    def deleteMenu(self, index: int) -> None:
        index = int(index)
        if not (0 <= index < len(self._menus)):
            return
        self._menus.pop(index)
        if self._current > index:
            self._current -= 1
        self._current = min(self._current, max(0, len(self._menus) - 1))
        self._reload()
        self._save()

    @Slot()
    def resetDefaults(self) -> None:
        self._menus = [_normalize_menu(m) for m in DEFAULT_PIE_MENUS]
        self._current = 0
        self._reload()
        self._save()
        self._set_status("")

    @Slot()
    def saveAsDefault(self) -> None:
        def _fmt(v, depth):
            pad = "    " * depth
            if isinstance(v, dict):
                items = ",\n".join(
                    f"{pad}    {json.dumps(k, ensure_ascii=False)}: "
                    f"{_fmt(x, depth + 1)}"
                    for k, x in v.items()
                )
                return "{\n" + items + "\n" + pad + "}"
            if isinstance(v, list):
                if not v:
                    return "[]"
                if all(isinstance(x, str) for x in v):
                    return "[" + ", ".join(
                        json.dumps(x, ensure_ascii=False) for x in v
                    ) + "]"
                items = ",\n".join(
                    f"{pad}    " + _fmt(x, depth + 1) for x in v
                )
                return "[\n" + items + "\n" + pad + "]"
            return json.dumps(v, ensure_ascii=False)

        try:
            cfg_path = (
                Path(__file__).resolve().parent.parent / "utils" / "config.py"
            )
            text = cfg_path.read_text(encoding="utf-8")
            block = "DEFAULT_PIE_MENUS = " + _fmt(self._menus, 0)
            new_text, n = re.subn(
                r"DEFAULT_PIE_MENUS = \[.*?\n\]",
                block,
                text,
                count=1,
                flags=re.S,
            )
            if n == 0:
                raise RuntimeError("DEFAULT_PIE_MENUS block not found")
            cfg_path.write_text(new_text, encoding="utf-8")
            config_module.DEFAULT_PIE_MENUS = copy.deepcopy(self._menus)
            self._set_status(
                translate(
                    "PieMenuEditor",
                    "Default menu layout saved to utils/config.py.",
                )
            )
        except Exception as exc:
            self._set_status(
                translate(
                    "PieMenuEditor", "Failed to save default layout: %1"
                ).replace("%1", str(exc))
            )

    # ── slots: palette / preview editing ────────────────────

    def _groups_key(self, menu: dict) -> str:
        return "panels" if menu.get("layout", "ring") == "list" else "slots"

    @Slot(int, int, str, int, int)
    def addCommand(
        self, sector: int, idx: int, cmd_id: str, src_sector: int, src_idx: int
    ) -> None:
        menu = self._current_menu()
        if menu is None:
            return
        key = self._groups_key(menu)
        groups = menu[key]
        if src_sector < 0 and any(cmd_id in g for g in groups):
            return
        max_items = (
            LIST_PANEL_MAX_ITEMS
            if key == "panels"
            else SECTOR_MAX_CARDS
        )
        if src_sector >= 0:
            if not (
                0 <= src_sector < len(groups)
                and 0 <= src_idx < len(groups[src_sector])
            ):
                return
            target = max(0, min(int(sector), len(groups) - 1))
            if src_sector != target:
                if len(groups[target]) >= max_items:
                    return
                if key == "panels" and any(
                    cmd_id in g
                    for index, g in enumerate(groups)
                    if index != src_sector
                ):
                    return
            groups[src_sector].pop(src_idx)
        if not groups:
            return
        sector = max(0, min(int(sector), len(groups) - 1))
        if src_sector < 0 and len(groups[sector]) >= max_items:
            return
        idx = max(0, min(int(idx), len(groups[sector])))
        groups[sector].insert(idx, str(cmd_id))
        self._refresh_preview()
        self._save()

    @Slot(int, int)
    def removeCommand(self, sector: int, idx: int) -> None:
        menu = self._current_menu()
        if menu is None:
            return
        key = self._groups_key(menu)
        groups = menu[key]
        if (
            0 <= int(sector) < len(groups)
            and 0 <= int(idx) < len(groups[int(sector)])
        ):
            groups[int(sector)].pop(int(idx))
        self._refresh_preview()
        self._save()
