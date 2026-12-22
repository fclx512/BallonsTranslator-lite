"""QML controller for Settings -> Shortcuts."""

from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QModelIndex,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import QKeySequence

from utils.config import pcfg
from utils.shortcut_conflicts import find_conflict_keys

from .settings_common import BaseSettingsController, translate

_DEFAULT_SHORTCUTS = {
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

_ACTION_NAME_SOURCES = {
    "prev_page": "Page Up",
    "next_page": "Page Down",
    "prev_page_alt": "Page Up (alt)",
    "next_page_alt": "Page Down (alt)",
    "textedit_mode": "Text Editor",
    "textblock_mode": "Text Block",
    "drawboard_mode": "Draw Board",
    "zoom_in": "Zoom In",
    "zoom_out": "Zoom Out",
    "delete_blks": "Delete",
    "delete_blks_alt": "Delete (alt)",
    "select_all": "Select All",
    "strike": "Strike-through",
    "italic": "Italic",
    "underline": "Underline",
    "undo": "Undo",
    "redo": "Redo",
    "page_search": "Page Search",
    "global_search": "Global Search",
    "escape": "Escape",
    "space_inpaint": "Inpaint",
    "hand_tool": "Hand Tool",
    "rect_tool": "Rect Tool",
    "inpaint_tool": "Inpaint Tool",
    "ai_tool": "AI Inpaint",
    "quick_symbol": "Soft Keyboard",
    "advanced_align": "Whole-book Alignment",
    "merge_blks": "Merge Text Blocks",
    "toggle_original_opacity": "Toggle Original Compare",
    "path_reorder": "Path Reorder",
    "move_up": "Move Up",
    "move_down": "Move Down",
    "move_top": "Move to Top",
    "move_bottom": "Move to Bottom",
}

_GROUPS = [
    ("Navigation", ["prev_page", "next_page", "prev_page_alt", "next_page_alt"]),
    ("View", ["zoom_in", "zoom_out", "toggle_original_opacity"]),
    (
        "Edit",
        [
            "textedit_mode", "textblock_mode", "drawboard_mode",
            "delete_blks", "delete_blks_alt", "select_all",
            "strike", "italic", "underline", "undo", "redo", "merge_blks",
        ],
    ),
    (
        "Tools",
        [
            "hand_tool", "rect_tool", "inpaint_tool", "ai_tool",
            "path_reorder", "space_inpaint", "quick_symbol", "advanced_align",
        ],
    ),
    ("Reorder", ["move_up", "move_down", "move_top", "move_bottom"]),
    ("Search", ["page_search", "global_search"]),
    ("General", ["escape"]),
]


def default_keys_for(action_id: str) -> list[str]:
    std = _STANDARD_DEFAULT_KEYS.get(action_id)
    if std is not None:
        return [
            QKeySequence(std).toString(QKeySequence.SequenceFormat.PortableText)
        ]
    return list(_DEFAULT_SHORTCUTS.get(action_id, []))


def native_key_display(seq: str) -> str:
    try:
        return QKeySequence(seq).toString(QKeySequence.SequenceFormat.NativeText)
    except Exception:
        return seq


_MODIFIER_KEYS = frozenset(
    int(key.value)
    for key in (
        Qt.Key.Key_Control,
        Qt.Key.Key_Shift,
        Qt.Key.Key_Alt,
        Qt.Key.Key_Meta,
        Qt.Key.Key_AltGr,
    )
)


def sequence_from_key_event(key, modifiers) -> str:
    """Build a PortableText sequence from a QML KeyEvent key/modifiers pair.

    PySide6 exposes ``Qt.Key`` / ``Qt.KeyboardModifier`` as Python enums that
    reject ``int(...)``; read ``.value`` (falling back to plain ints) so the
    recording path works on both PySide6 and plain Qt values.
    """
    key_value = int(getattr(key, "value", key))
    mods_value = int(getattr(modifiers, "value", modifiers))
    try:
        return QKeySequence(key_value | mods_value).toString(
            QKeySequence.SequenceFormat.PortableText
        )
    except Exception:
        return ""


class ShortcutGroupModel(QAbstractListModel):
    TitleRole = int(Qt.ItemDataRole.UserRole) + 1
    ActionsRole = int(Qt.ItemDataRole.UserRole) + 2

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {
            self.TitleRole: b"groupTitle",
            self.ActionsRole: b"actions",
        }

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, self.TitleRole):
            return row["title"]
        if role == self.ActionsRole:
            return row["actions"]
        return None

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()


class ShortcutsController(BaseSettingsController):
    modelChanged = Signal()
    recordingActionChanged = Signal()
    shortcutsEdited = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)
        self._model = ShortcutGroupModel(self)
        self._recording_action = ""
        self._action_names = {
            aid: translate("_ShortcutRow", src)
            for aid, src in _ACTION_NAME_SOURCES.items()
        }
        self._rebuild()

    @Property("QVariant", constant=True)
    def groupsModel(self):
        return self._model

    @Property(str, notify=recordingActionChanged)
    def recordingAction(self) -> str:
        return self._recording_action

    @Property(str, notify=modelChanged)
    def noneText(self) -> str:
        return translate("_ShortcutRow", "— None —")

    @Property(str, notify=modelChanged)
    def clearText(self) -> str:
        return translate("_ShortcutRow", "Del")

    @Property(str, notify=modelChanged)
    def resetText(self) -> str:
        return translate("_ShortcutRow", "Rst")

    def _get_keys(self, action_id: str) -> list[str]:
        shortcuts = pcfg.shortcuts if isinstance(pcfg.shortcuts, dict) else {}
        if action_id in shortcuts:
            keys = shortcuts[action_id]
            if not isinstance(keys, list):
                keys = [keys] if keys else []
            return [k for k in keys if isinstance(k, str) and k]
        return default_keys_for(action_id)

    def _effective_map(self) -> dict[str, list[str]]:
        mapping: dict[str, list[str]] = {}
        for _title, action_ids in _GROUPS:
            for aid in action_ids:
                mapping[aid] = self._get_keys(aid)
        return mapping

    def _rebuild(self) -> None:
        mapping = self._effective_map()
        conflicts = find_conflict_keys(mapping)
        rows = []
        for title_src, action_ids in _GROUPS:
            actions = []
            for aid in action_ids:
                keys = [
                    {
                        "seq": seq,
                        "display": native_key_display(seq),
                        "conflict": seq in conflicts,
                    }
                    for seq in mapping[aid]
                ]
                actions.append(
                    {
                        "actionId": aid,
                        "name": self._action_names.get(aid, aid),
                        "keys": keys,
                    }
                )
            rows.append(
                {
                    "title": translate("ShortcutEditor", title_src),
                    "actions": actions,
                }
            )
        self._model.set_rows(rows)
        self.modelChanged.emit()

    def _commit(self) -> None:
        self._save()
        self._rebuild()
        self.shortcutsEdited.emit()

    @Slot(str)
    def startRecording(self, action_id: str) -> None:
        action_id = str(action_id)
        if action_id == self._recording_action:
            return
        self._recording_action = action_id
        self.recordingActionChanged.emit()

    @Slot()
    def cancelRecording(self) -> None:
        if not self._recording_action:
            return
        self._recording_action = ""
        self.recordingActionChanged.emit()

    @Slot(int, int)
    def commitRecording(self, key: int, modifiers: int) -> None:
        try:
            key_value = int(getattr(key, "value", key))
        except Exception:
            return
        # Ignore bare modifier presses; keep waiting for the real key so
        # Ctrl+Shift+I style shortcuts can be recorded.
        if key_value in _MODIFIER_KEYS:
            return
        action_id = self._recording_action
        self._recording_action = ""
        self.recordingActionChanged.emit()
        if not action_id:
            return
        seq = sequence_from_key_event(key, modifiers)
        if not seq:
            return
        if not isinstance(pcfg.shortcuts, dict):
            pcfg.shortcuts = {}
        keys = self._get_keys(action_id)
        if seq not in keys:
            keys.append(seq)
            pcfg.shortcuts[action_id] = keys
        self._commit()

    @Slot(str, str)
    def removeKey(self, action_id: str, key_seq: str) -> None:
        if not isinstance(pcfg.shortcuts, dict):
            pcfg.shortcuts = {}
        keys = self._get_keys(action_id)
        if key_seq in keys:
            keys.remove(key_seq)
            pcfg.shortcuts[action_id] = keys
        self._commit()

    @Slot(str)
    def clearAction(self, action_id: str) -> None:
        if not isinstance(pcfg.shortcuts, dict):
            pcfg.shortcuts = {}
        pcfg.shortcuts[action_id] = []
        self._commit()

    @Slot(str)
    def resetAction(self, action_id: str) -> None:
        if not isinstance(pcfg.shortcuts, dict):
            pcfg.shortcuts = {}
        defaults = default_keys_for(action_id)
        if defaults:
            pcfg.shortcuts[action_id] = list(defaults)
        elif action_id in pcfg.shortcuts:
            del pcfg.shortcuts[action_id]
        self._commit()
