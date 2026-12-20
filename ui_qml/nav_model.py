"""Navigation rail model for the QML settings window (QAbstractListModel).

Lists are exposed incrementally so the view never receives a whole Python list
property and never rebuilds all delegates on selection changes.
"""

from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QCoreApplication, QModelIndex, Qt, Slot


class NavItemModel(QAbstractListModel):
    KeyRole = int(Qt.ItemDataRole.UserRole) + 1
    TitleRole = int(Qt.ItemDataRole.UserRole) + 2
    KindRole = int(Qt.ItemDataRole.UserRole) + 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = [
            {"kind": "header", "key": "", "title": QCoreApplication.translate("ConfigPanel", "Modules")},
            {"kind": "item", "key": "models", "title": QCoreApplication.translate("ConfigPanel", "Models")},
            {"kind": "item", "key": "pipeline", "title": QCoreApplication.translate("ConfigPanel", "Pipeline")},
            {"kind": "item", "key": "llm_profile", "title": QCoreApplication.translate("ConfigPanel", "LLM Profile")},
            {"kind": "header", "key": "", "title": QCoreApplication.translate("ConfigPanel", "General")},
            {"kind": "item", "key": "project", "title": QCoreApplication.translate("ConfigPanel", "Project")},
            {"kind": "item", "key": "typesetting", "title": QCoreApplication.translate("ConfigPanel", "Typesetting")},
            {"kind": "item", "key": "interface", "title": QCoreApplication.translate("ConfigPanel", "Interface")},
            {"kind": "item", "key": "shortcuts", "title": QCoreApplication.translate("ConfigPanel", "Shortcuts")},
            {"kind": "item", "key": "quick_menus", "title": QCoreApplication.translate("ConfigPanel", "Quick Menus")},
            {"kind": "item", "key": "config_mgmt", "title": QCoreApplication.translate("ConfigPanel", "App")},
            {"kind": "item", "key": "workbench_temp", "title": QCoreApplication.translate("ConfigPanel", "Workbench")},
        ]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {
            self.KeyRole: b"key",
            self.TitleRole: b"title",
            self.KindRole: b"kind",
        }

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, self.TitleRole):
            return row["title"]
        if role == self.KeyRole:
            return row["key"]
        if role == self.KindRole:
            return row["kind"]
        return None

    @Slot(str, result=str)
    def titleFor(self, key: str) -> str:
        for row in self._rows:
            if row["key"] == key:
                return row["title"]
        return ""
