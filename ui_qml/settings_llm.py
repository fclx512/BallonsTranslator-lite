"""QML controller for Settings -> LLM Profile (card list editor)."""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QCoreApplication,
    QModelIndex,
    QThread,
    Qt,
    Signal,
    Slot,
)

from utils.config import pcfg

from .settings_common import BaseSettingsController, StringListModel, translate
from .settings_llm_data import (
    PLACEHOLDER_API_KEYS,
    SAMPLE_PROFILES,
    fetch_image_models,
    get_default_profile_name,
    get_image_profile_names,
    get_profile_names,
    get_profiles_raw,
    get_vision_profile_names,
    load_profiles,
    normalize_model_options,
    probe_connection,
    probe_model_list,
    profile_is_usable,
    remember_model_option,
    rename_profile,
    save_all_profiles,
)

_PARAM_DEFAULTS = {
    "requests_per_minute": 20,
    "temperature": 0.1,
    "top_p": 1.0,
    "delay": 0.3,
    "ocr_max_response_tokens": 4096,
}
_FIELD_TYPES = {
    "requests_per_minute": int,
    "ocr_max_response_tokens": int,
    "temperature": float,
    "top_p": float,
    "delay": float,
    "return_json_schema": bool,
}
_STRIP_STRING_KEYS = {
    "api_host", "api_key", "model", "proxy",
    "max_tokens", "image_base_url", "image_model",
}
_MODEL_OPTION_FIELDS = {"model": "model_options", "image_model": "image_model_options"}
_REASONING_OPTIONS = ["", "none", "low", "medium", "high", "xhigh", "max"]
_DETAIL_OPTIONS = ["auto", "low", "high"]


def _split_model_names(text: str) -> List[str]:
    return [
        p
        for p in re.split(r"[,，;；\s]+", str(text or "").strip())
        if p
    ]


def _reasoning_index(value) -> int:
    text = str(value or "")
    return _REASONING_OPTIONS.index(text) if text in _REASONING_OPTIONS else 0


def _detail_index(value) -> int:
    text = str(value or "auto")
    return _DETAIL_OPTIONS.index(text) if text in _DETAIL_OPTIONS else 0




class CheckListModel(QAbstractListModel):
    """String list with per-row checked state (raw model picker / list editor)."""

    ItemRole = int(Qt.ItemDataRole.UserRole) + 1
    CheckedRole = int(Qt.ItemDataRole.UserRole) + 2

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {
            self.ItemRole: b"item",
            self.CheckedRole: b"itemChecked",
        }

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, self.ItemRole):
            return row["item"]
        if role == self.CheckedRole:
            return bool(row["checked"])
        return None

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = [dict(r) for r in rows]
        self.endResetModel()

    def values(self) -> list[str]:
        return [row["item"] for row in self._rows]

    def checked_values(self) -> list[str]:
        return [row["item"] for row in self._rows if row.get("checked")]

    def set_checked(self, item: str, checked: bool) -> None:
        for i, row in enumerate(self._rows):
            if row["item"] == item:
                if bool(row["checked"]) == bool(checked):
                    return
                row["checked"] = bool(checked)
                idx = self.index(i, 0)
                self.dataChanged.emit(idx, idx, [self.CheckedRole])
                return


class _LlmNetWorker(QThread):
    loaded = Signal(str, str, str, object)
    failed = Signal(str, str, str, object)

    def __init__(self, action: str, profile: str, field: str, callback, parent=None):
        super().__init__(parent)
        self._action = action
        self._profile = profile
        self._field = field
        self._callback = callback

    def run(self) -> None:
        try:
            result = self._callback()
        except Exception as exc:  # noqa: BLE001 - forward to GUI
            self.failed.emit(self._action, self._profile, self._field, exc)
        else:
            self.loaded.emit(self._action, self._profile, self._field, result)


class ProfileListModel(QAbstractListModel):
    ROLES = {
        "name": int(Qt.ItemDataRole.UserRole) + 1,
        "builtin": int(Qt.ItemDataRole.UserRole) + 2,
        "visionSupport": int(Qt.ItemDataRole.UserRole) + 3,
        "imageSupport": int(Qt.ItemDataRole.UserRole) + 4,
        "usable": int(Qt.ItemDataRole.UserRole) + 5,
        "host": int(Qt.ItemDataRole.UserRole) + 6,
        "hasKey": int(Qt.ItemDataRole.UserRole) + 7,
        "active": int(Qt.ItemDataRole.UserRole) + 8,
        "expanded": int(Qt.ItemDataRole.UserRole) + 9,
        "busy": int(Qt.ItemDataRole.UserRole) + 10,
        "statusText": int(Qt.ItemDataRole.UserRole) + 11,
        "modelOptionsModel": int(Qt.ItemDataRole.UserRole) + 12,
        "modelIndex": int(Qt.ItemDataRole.UserRole) + 13,
        "imageModelOptionsModel": int(Qt.ItemDataRole.UserRole) + 14,
        "imageModelIndex": int(Qt.ItemDataRole.UserRole) + 15,
        "apiHost": int(Qt.ItemDataRole.UserRole) + 16,
        "apiKey": int(Qt.ItemDataRole.UserRole) + 17,
        "imageBaseUrl": int(Qt.ItemDataRole.UserRole) + 18,
        "proxy": int(Qt.ItemDataRole.UserRole) + 19,
        "requestsPerMinute": int(Qt.ItemDataRole.UserRole) + 20,
        "delay": int(Qt.ItemDataRole.UserRole) + 21,
        "temperature": int(Qt.ItemDataRole.UserRole) + 22,
        "topP": int(Qt.ItemDataRole.UserRole) + 23,
        "maxTokens": int(Qt.ItemDataRole.UserRole) + 24,
        "reasoningEffortIndex": int(Qt.ItemDataRole.UserRole) + 25,
        "returnJsonSchema": int(Qt.ItemDataRole.UserRole) + 26,
        "systemPrompt": int(Qt.ItemDataRole.UserRole) + 27,
        "ocrPrompt": int(Qt.ItemDataRole.UserRole) + 28,
        "ocrSystemPrompt": int(Qt.ItemDataRole.UserRole) + 29,
        "ocrDetailLevelIndex": int(Qt.ItemDataRole.UserRole) + 30,
        "ocrMaxResponseTokens": int(Qt.ItemDataRole.UserRole) + 31,
        "imagePrompt": int(Qt.ItemDataRole.UserRole) + 32,
        "statusTip": int(Qt.ItemDataRole.UserRole) + 33,
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {v: k.encode() for k, v in self.ROLES.items()}

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        for key, role_id in self.ROLES.items():
            if role == role_id:
                return row.get(key)
        return None

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def rows(self) -> list[dict]:
        return self._rows

    def row_for(self, name: str) -> Optional[dict]:
        for row in self._rows:
            if row.get("name") == name:
                return row
        return None

    def index_for(self, name: str) -> int:
        for i, row in enumerate(self._rows):
            if row.get("name") == name:
                return i
        return -1

    def notify_row(self, name: str) -> None:
        idx = self.index_for(name)
        if idx < 0:
            return
        index = self.index(idx, 0)
        self.dataChanged.emit(index, index, list(self.ROLES.values()))


class LlmProfileController(BaseSettingsController):
    profilesChanged = Signal()
    modelChanged = Signal()
    messageChanged = Signal()
    pickerChanged = Signal()
    listEditorChanged = Signal()
    presentationChanged = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)
        self._profiles: list[dict] = load_profiles()
        self._loaded_raw = get_profiles_raw()
        self._expanded: set[str] = set()
        self._busy: set[str] = set()
        self._status: dict[str, str] = {}
        self._model = ProfileListModel(self)
        self._option_models: list[StringListModel] = []
        self._workers: dict[str, _LlmNetWorker] = {}
        # message dialog state
        self._message_title = ""
        self._message_text = ""
        # model picker state (Fetch Models)
        self._picker_visible = False
        self._picker_title = ""
        self._picker_profile = ""
        self._picker_field = ""
        self._picker_items_model = CheckListModel(parent=self)
        self._picker_checked: set[str] = set()
        # model list editor state
        self._list_editor_visible = False
        self._list_editor_title = ""
        self._list_editor_profile = ""
        self._list_editor_field = ""
        self._list_editor_items_model = CheckListModel(parent=self)
        self._list_editor_unchecked: set[str] = set()
        self._list_editor_all: list[str] = []
        self._list_editor_search = ""
        self._rebuild()

    # ── model / properties ──────────────────────────────────

    @Property("QVariant", constant=True)
    def profileModel(self):
        return self._model

    @Property(int, notify=modelChanged)
    def profileCount(self) -> int:
        return len(self._profiles)

    @Property(str, notify=modelChanged)
    def activeProfileName(self) -> str:
        try:
            return get_default_profile_name()
        except Exception:
            return ""

    @Property(str, notify=messageChanged)
    def messageTitle(self) -> str:
        return self._message_title

    @Property(str, notify=messageChanged)
    def messageText(self) -> str:
        return self._message_text

    @Property(bool, notify=pickerChanged)
    def pickerVisible(self) -> bool:
        return self._picker_visible

    @Property(str, notify=pickerChanged)
    def pickerTitle(self) -> str:
        return self._picker_title

    @Property("QVariant", constant=True)
    def pickerModel(self):
        return self._picker_items_model

    @Property(bool, notify=listEditorChanged)
    def listEditorVisible(self) -> bool:
        return self._list_editor_visible

    @Property(str, notify=listEditorChanged)
    def listEditorTitle(self) -> str:
        return self._list_editor_title

    @Property("QVariant", constant=True)
    def listEditorModel(self):
        return self._list_editor_items_model

    @Property(str, constant=True)
    def reasoningDefaultLabel(self) -> str:
        return translate("LLMProfileCardWidget", "Default")

    @Property(str, constant=True)
    def modelLabel(self) -> str:
        return translate("LLMProfileCardWidget", "Model")

    @Property(str, constant=True)
    def imageModelLabel(self) -> str:
        return translate("LLMProfileCardWidget", "Image Model")

    @Property(str, constant=True)
    def hostLabel(self) -> str:
        return translate("LLMProfileCardWidget", "Host")

    @Property(str, constant=True)
    def apiKeyLabel(self) -> str:
        return translate("LLMProfileCardWidget", "API Key")

    @Property(str, constant=True)
    def imageEndpointLabel(self) -> str:
        return translate("LLMProfileCardWidget", "Image Endpoint")

    @Property(str, constant=True)
    def textBadgeLabel(self) -> str:
        return translate("LLMProfileCardWidget", "Text")

    @Property(str, constant=True)
    def visionBadgeLabel(self) -> str:
        return translate("LLMProfileCardWidget", "Vision (OCR)")

    @Property(str, constant=True)
    def imageBadgeLabel(self) -> str:
        return translate("LLMProfileCardWidget", "Image (Inpainting)")

    @Property(str, constant=True)
    def connectionTitle(self) -> str:
        return translate("LLMProfileDetailsWidget", "Connection")

    @Property(str, constant=True)
    def generationTitle(self) -> str:
        return translate("LLMProfileDetailsWidget", "Generation")

    # ── row building ────────────────────────────────────────

    @staticmethod
    def _model_options_values(options, placeholder: str) -> list[str]:
        values = [str(o) for o in (options or []) if str(o).strip()]
        # Empty option lists keep a disabled-looking guide entry so the combo
        # shows the legacy "Model name" placeholder instead of a blank field.
        return values if values else [placeholder]

    @staticmethod
    def _status_tip(profile: dict) -> str:
        if profile_is_usable(profile):
            return translate("LLMProfileCardWidget", "Ready to send requests.")
        missing: list[str] = []
        host = str(profile.get("api_host") or "").strip()
        if not host:
            missing.append(translate("LLMProfileCardWidget", "host"))
        if not str(profile.get("model") or "").strip():
            missing.append(translate("LLMProfileCardWidget", "model"))
        key = str(profile.get("api_key") or "").strip()
        is_local = "localhost" in host or "127.0.0.1" in host
        if (not key or key in PLACEHOLDER_API_KEYS) and not is_local:
            missing.append(translate("LLMProfileCardWidget", "API key"))
        return translate("LLMProfileCardWidget", "Missing: {fields}").replace(
            "{fields}", ", ".join(missing)
        )

    def _row_for(self, profile: dict) -> dict:
        name = str(profile.get("name", ""))
        options = profile.get("model_options")
        if not isinstance(options, list):
            options = []
        image_options = profile.get("image_model_options")
        if not isinstance(image_options, list):
            image_options = []
        model_current = str(profile.get("model", "") or "")
        image_current = str(profile.get("image_model", "") or "")
        model_placeholder = translate("LLMProfileCardWidget", "Model name")
        image_placeholder = translate("LLMProfileCardWidget", "Image model name")
        model_model = StringListModel(
            self._model_options_values(options, model_placeholder), self._model
        )
        image_model_model = StringListModel(
            self._model_options_values(image_options, image_placeholder),
            self._model,
        )
        self._option_models.extend([model_model, image_model_model])
        model_index = (
            [str(o) for o in options].index(model_current)
            if model_current in [str(o) for o in options]
            else 0
        )
        image_index = (
            [str(o) for o in image_options].index(image_current)
            if image_current in [str(o) for o in image_options]
            else 0
        )
        host = str(profile.get("api_host", "") or "")
        key = str(profile.get("api_key", "") or "")
        return {
            "name": name,
            "builtin": bool(profile.get("builtin", False)),
            "visionSupport": bool(profile.get("vision_support", False)),
            "imageSupport": bool(profile.get("image_support", False)),
            "usable": profile_is_usable(profile),
            "statusTip": self._status_tip(profile),
            "host": host,
            "hasKey": bool(key.strip()),
            "active": bool(name) and name == get_default_profile_name(),
            "expanded": name in self._expanded,
            "busy": name in self._busy,
            "statusText": self._status.get(name, ""),
            "modelOptionsModel": model_model,
            "modelIndex": model_index,
            "imageModelOptionsModel": image_model_model,
            "imageModelIndex": image_index,
            "apiHost": host,
            "apiKey": key,
            "imageBaseUrl": str(profile.get("image_base_url", "") or ""),
            "proxy": str(profile.get("proxy", "") or ""),
            "requestsPerMinute": str(profile.get("requests_per_minute", 20)),
            "delay": str(profile.get("delay", 0.3)),
            "temperature": str(profile.get("temperature", 0.1)),
            "topP": str(profile.get("top_p", 1.0)),
            "maxTokens": str(profile.get("max_tokens", "") or ""),
            "reasoningEffortIndex": _reasoning_index(
                profile.get("reasoning_effort", "")
            ),
            "returnJsonSchema": bool(profile.get("return_json_schema", False)),
            "systemPrompt": str(profile.get("system_prompt", "") or ""),
            "ocrPrompt": str(profile.get("ocr_prompt", "") or ""),
            "ocrSystemPrompt": str(profile.get("ocr_system_prompt", "") or ""),
            "ocrDetailLevelIndex": _detail_index(
                profile.get("ocr_detail_level", "auto")
            ),
            "ocrMaxResponseTokens": str(
                profile.get("ocr_max_response_tokens", 4096)
            ),
            "imagePrompt": str(profile.get("image_prompt", "") or ""),
        }

    def _rebuild(self) -> None:
        for model in self._option_models:
            model.deleteLater()
        self._option_models = []
        self._model.set_rows([self._row_for(p) for p in self._profiles])
        self.modelChanged.emit()
        self.presentationChanged.emit()

    def _find(self, name: str) -> Optional[dict]:
        return next(
            (p for p in self._profiles if p.get("name") == name), None
        )

    def _refresh_profile(self, name: str) -> None:
        row = self._model.row_for(name)
        profile = self._find(name)
        if row is None or profile is None:
            return
        new_row = self._row_for(profile)
        # Reuse the existing option models to keep delegate bindings stable.
        new_row["modelOptionsModel"] = row["modelOptionsModel"]
        new_row["imageModelOptionsModel"] = row["imageModelOptionsModel"]
        for model in self._option_models[-2:]:
            model.deleteLater()
        self._option_models = self._option_models[:-2]
        model_model = new_row["modelOptionsModel"]
        image_model_model = new_row["imageModelOptionsModel"]
        if isinstance(model_model, StringListModel):
            model_model.set_values(
                self._model_options_values(
                    profile.get("model_options") or [],
                    translate("LLMProfileCardWidget", "Model name"),
                )
            )
        if isinstance(image_model_model, StringListModel):
            image_model_model.set_values(
                self._model_options_values(
                    profile.get("image_model_options") or [],
                    translate("LLMProfileCardWidget", "Image model name"),
                )
            )
        row.update(new_row)
        self._model.notify_row(name)
        self.presentationChanged.emit()

    def _persist_profiles(self) -> None:
        save_all_profiles(self._profiles, persist=self._persist)
        self._loaded_raw = get_profiles_raw()
        self.profilesChanged.emit()
        # refresh active flags / usable statuses without rebuilding models
        for profile in self._profiles:
            name = profile.get("name", "")
            row = self._model.row_for(name)
            if row is not None:
                row["active"] = bool(name) and name == get_default_profile_name()
                row["usable"] = profile_is_usable(profile)
                row["statusTip"] = self._status_tip(profile)
                self._model.notify_row(name)
        self.modelChanged.emit()

    # ── slots: toolbar / card actions ───────────────────────

    @Slot()
    def addProfile(self) -> None:
        base = translate("LLMProfileListWidget", "New Profile")
        existing = {p.get("name", "") for p in self._profiles}
        name = base
        if name in existing:
            index = 1
            while f"{base} ({index})" in existing:
                index += 1
            name = f"{base} ({index})"
        new_profile = dict(SAMPLE_PROFILES[0])
        new_profile["builtin"] = False
        new_profile["name"] = name
        self._profiles.append(new_profile)
        self._persist_profiles()
        self._rebuild()

    @Slot(str)
    def deleteProfile(self, name: str) -> None:
        index = next(
            (i for i, p in enumerate(self._profiles) if p.get("name") == name),
            None,
        )
        if index is None:
            return
        if self._profiles[index].get("builtin"):
            return
        if get_default_profile_name() == name:
            pcfg.module.default_profile = ""
        del self._profiles[index]
        self._expanded.discard(name)
        self._persist_profiles()
        self._rebuild()

    @Slot(str)
    def useProfile(self, name: str) -> None:
        if self._find(name) is None:
            return
        # Persist pending edits first: usability checks read the saved profile.
        save_all_profiles(self._profiles, persist=self._persist)
        pcfg.module.default_profile = str(name)
        self._save()
        self._loaded_raw = get_profiles_raw()
        for profile in self._profiles:
            row = self._model.row_for(profile.get("name", ""))
            if row is not None:
                row["active"] = profile.get("name") == name
                row["usable"] = profile_is_usable(profile)
                row["statusTip"] = self._status_tip(profile)
                self._model.notify_row(profile.get("name", ""))
        self.profilesChanged.emit()
        self.modelChanged.emit()

    @Slot(str, str)
    def renameProfile(self, old_name: str, new_name: str) -> None:
        new = str(new_name or "").strip()
        if not new or new == old_name:
            return
        if any(
            p.get("name") == new and p.get("name") != old_name
            for p in self._profiles
        ):
            self._show_message(
                translate("LLMProfileListWidget", "Rename Profile"),
                translate(
                    "LLMProfileListWidget",
                    'A profile named "{name}" already exists.',
                ).replace("{name}", new),
            )
            return
        if rename_profile(
            self._profiles, old_name, new, persist=self._persist
        ):
            if old_name in self._expanded:
                self._expanded.discard(old_name)
                self._expanded.add(new)
            self._loaded_raw = get_profiles_raw()
            self._rebuild()
            self.profilesChanged.emit()

    @Slot(str)
    def toggleExpanded(self, name: str) -> None:
        if name in self._expanded:
            self._expanded.discard(name)
        else:
            self._expanded.add(name)
        row = self._model.row_for(name)
        if row is not None:
            row["expanded"] = name in self._expanded
            self._model.notify_row(name)

    @Slot(str)
    def toggleVision(self, name: str) -> None:
        profile = self._find(name)
        if profile is None:
            return
        profile["vision_support"] = not bool(profile.get("vision_support", False))
        self._persist_profiles()
        self._refresh_profile(name)

    @Slot(str)
    def toggleImage(self, name: str) -> None:
        profile = self._find(name)
        if profile is None:
            return
        profile["image_support"] = not bool(profile.get("image_support", False))
        self._persist_profiles()
        self._refresh_profile(name)

    @Slot()
    def restoreBuiltins(self) -> None:
        default_map = {
            p["name"]: dict(p) for p in SAMPLE_PROFILES if p.get("builtin")
        }
        existing = {p.get("name") for p in self._profiles}
        added = 0
        for name, defaults in default_map.items():
            if name not in existing:
                self._profiles.append(defaults)
                added += 1
        if added:
            self._persist_profiles()
            self._rebuild()
            self._show_message(
                translate("LLMProfileListWidget", "Restored"),
                translate(
                    "LLMProfileListWidget", "Restored {n} built-in profile(s)."
                ).replace("{n}", str(added)),
            )
        else:
            self._show_message(
                translate("LLMProfileListWidget", "No Change"),
                translate(
                    "LLMProfileListWidget",
                    "All built-in profiles already exist.",
                ),
            )

    # ── model selector actions ──────────────────────────────

    @Slot(str, str, int)
    def setModelChoice(self, name: str, field: str, option_index: int) -> None:
        profile = self._find(name)
        if profile is None:
            return
        options_key = _MODEL_OPTION_FIELDS.get(field)
        if options_key is None:
            return
        options = [str(o) for o in profile.get(options_key) or []]
        idx = int(option_index)
        if not (0 <= idx < len(options)):
            return
        profile[field] = options[idx]
        profile[options_key] = options
        normalize_model_options(profile)
        save_all_profiles(self._profiles, persist=self._persist)
        self._loaded_raw = get_profiles_raw()
        self._refresh_profile(name)
        self.profilesChanged.emit()

    @Slot(str, str, str)
    def addModelOptions(self, name: str, field: str, text: str) -> None:
        profile = self._find(name)
        if profile is None:
            return
        options_key = _MODEL_OPTION_FIELDS.get(field)
        if options_key is None:
            return
        names = _split_model_names(text)
        if not names:
            return
        options = [str(o) for o in profile.get(options_key) or []]
        first_new = None
        for model_name in names:
            if model_name not in options:
                options.append(model_name)
                if first_new is None:
                    first_new = model_name
        profile[options_key] = options
        profile[field] = first_new if first_new is not None else names[0]
        normalize_model_options(profile)
        save_all_profiles(self._profiles, persist=self._persist)
        self._loaded_raw = get_profiles_raw()
        self._refresh_profile(name)
        self.profilesChanged.emit()

    @Slot(str, str)
    def removeCurrentModel(self, name: str, field: str) -> None:
        profile = self._find(name)
        if profile is None:
            return
        options_key = _MODEL_OPTION_FIELDS.get(field)
        if options_key is None:
            return
        current = str(profile.get(field, "") or "")
        options = [str(o) for o in profile.get(options_key) or []]
        if current not in options:
            return
        index = options.index(current)
        options.pop(index)
        next_value = options[min(index, len(options) - 1)] if options else ""
        profile[options_key] = options
        profile[field] = next_value
        normalize_model_options(profile)
        save_all_profiles(self._profiles, persist=self._persist)
        self._loaded_raw = get_profiles_raw()
        self._refresh_profile(name)
        self.profilesChanged.emit()

    # ── model list editor ───────────────────────────────────

    @Slot(str, str)
    def openModelListEditor(self, name: str, field: str) -> None:
        profile = self._find(name)
        if profile is None:
            return
        options_key = _MODEL_OPTION_FIELDS.get(field)
        if options_key is None:
            return
        self._list_editor_profile = name
        self._list_editor_field = field
        self._list_editor_all = [str(o) for o in profile.get(options_key) or []]
        self._list_editor_unchecked = set()
        self._list_editor_search = ""
        self._list_editor_title = (
            translate("LLMProfileCardWidget", "Edit model list")
            if field == "model"
            else translate("LLMProfileCardWidget", "Edit image model list")
        )
        self._list_editor_items_model.set_rows(
            [{"item": item, "checked": True} for item in self._list_editor_all]
        )
        self._list_editor_visible = True
        self.listEditorChanged.emit()

    @Slot(bool)
    def setListEditorVisible(self, visible: bool) -> None:
        if bool(visible) == self._list_editor_visible:
            return
        self._list_editor_visible = bool(visible)
        if not visible:
            self._list_editor_all = []
            self._list_editor_unchecked.clear()
        self.listEditorChanged.emit()

    @Slot(str, bool)
    def setListEditorChecked(self, item: str, checked: bool) -> None:
        if checked:
            self._list_editor_unchecked.discard(str(item))
        else:
            self._list_editor_unchecked.add(str(item))
        self._list_editor_items_model.set_checked(str(item), bool(checked))

    @Slot(bool)
    def setListEditorAllChecked(self, checked: bool) -> None:
        if checked:
            self._list_editor_unchecked.clear()
        else:
            self._list_editor_unchecked = set(self._list_editor_all)
        self.setListEditorSearch(self._list_editor_search)

    @Slot(str)
    def setListEditorSearch(self, text: str) -> None:
        self._list_editor_search = str(text or "").strip().lower()
        rows = [
            {
                "item": item,
                "checked": item not in self._list_editor_unchecked,
            }
            for item in self._list_editor_all
            if not self._list_editor_search
            or self._list_editor_search in item.lower()
        ]
        self._list_editor_items_model.set_rows(rows)

    @Slot("QVariantList")
    def confirmModelListEditor(self, new_items: list) -> None:
        name = self._list_editor_profile
        field = self._list_editor_field
        profile = self._find(name)
        if profile is None:
            self.setListEditorVisible(False)
            return
        options_key = _MODEL_OPTION_FIELDS.get(field)
        kept = [
            item
            for item in self._list_editor_all
            if item not in self._list_editor_unchecked
        ]
        for item in new_items or []:
            for model_name in _split_model_names(str(item)):
                if model_name not in kept:
                    kept.append(model_name)
        current = str(profile.get(field, "") or "")
        if current not in kept:
            current = kept[0] if kept else ""
        profile[options_key] = kept
        profile[field] = current
        normalize_model_options(profile)
        save_all_profiles(self._profiles, persist=self._persist)
        self._loaded_raw = get_profiles_raw()
        self.setListEditorVisible(False)
        self._refresh_profile(name)
        self.profilesChanged.emit()

    # ── fetch picker ────────────────────────────────────────

    @Slot(str)
    def setPickerChecked(self, item: str, checked: bool) -> None:
        if checked:
            self._picker_checked.add(str(item))
        else:
            self._picker_checked.discard(str(item))
        self._picker_items_model.set_checked(str(item), bool(checked))

    @Slot()
    def confirmPicker(self) -> None:
        name = self._picker_profile
        field = self._picker_field
        profile = self._find(name)
        picked = self._picker_items_model.checked_values()
        self._close_picker()
        if profile is None or not picked:
            return
        for model_name in picked:
            remember_model_option(profile, field, model_name)
        profile[field] = picked[0]
        options_key = _MODEL_OPTION_FIELDS[field]
        profile[options_key] = normalize_model_options(profile)[options_key]
        save_all_profiles(self._profiles, persist=self._persist)
        self._loaded_raw = get_profiles_raw()
        self._refresh_profile(name)
        self.profilesChanged.emit()

    @Slot()
    def cancelPicker(self) -> None:
        self._close_picker()

    def _close_picker(self) -> None:
        self._picker_visible = False
        self._picker_items_model.set_rows([])
        self._picker_checked.clear()
        self.pickerChanged.emit()

    # ── field editing (in-memory; flushed on discrete actions / leave) ──

    @Slot(str, str, str)
    def setFieldText(self, name: str, key: str, value: str) -> None:
        profile = self._find(name)
        if profile is None:
            return
        conv = _FIELD_TYPES.get(key)
        if conv is bool:
            profile[key] = bool(value)
        elif conv in (int, float):
            raw = str(value or "").strip()
            fallback = _PARAM_DEFAULTS.get(key, conv())
            try:
                profile[key] = conv(raw) if raw else fallback
            except (TypeError, ValueError):
                profile[key] = fallback
        else:
            text = "" if value is None else str(value)
            if key in _STRIP_STRING_KEYS:
                text = text.strip()
            profile[key] = text
        self._refresh_profile(name)

    @Slot(str, str, bool)
    def setFieldBool(self, name: str, key: str, value: bool) -> None:
        profile = self._find(name)
        if profile is None:
            return
        profile[key] = bool(value)
        self._refresh_profile(name)

    @Slot(str, str, int)
    def setReasoningEffortIndex(self, name: str, index: int) -> None:
        profile = self._find(name)
        if profile is None:
            return
        idx = max(0, min(int(index), len(_REASONING_OPTIONS) - 1))
        profile["reasoning_effort"] = _REASONING_OPTIONS[idx]
        self._refresh_profile(name)

    @Slot(str, int)
    def setOcrDetailLevelIndex(self, name: str, index: int) -> None:
        profile = self._find(name)
        if profile is None:
            return
        idx = max(0, min(int(index), len(_DETAIL_OPTIONS) - 1))
        profile["ocr_detail_level"] = _DETAIL_OPTIONS[idx]
        self._refresh_profile(name)

    @Slot()
    def flush(self) -> None:
        save_all_profiles(self._profiles, persist=self._persist)
        self._loaded_raw = get_profiles_raw()
        self.profilesChanged.emit()

    # ── network actions ─────────────────────────────────────

    def _show_message(self, title: str, text: str) -> None:
        self._message_title = title
        self._message_text = text
        self.messageChanged.emit()

    @Slot()
    def closeMessage(self) -> None:
        self._message_title = ""
        self._message_text = ""
        self.messageChanged.emit()

    def _error_message(self, error, host: str) -> str:
        code = getattr(getattr(error, "response", None), "status_code", None)
        if code is not None:
            text = getattr(error.response, "text", "")[:200]
            return translate(
                "LLMProfileCardWidget", "HTTP {code}: {text}"
            ).replace("{code}", str(code)).replace("{text}", str(text))
        name = type(error).__name__
        if "Connection" in name:
            return translate(
                "LLMProfileCardWidget",
                "Could not connect to {host}.\nPlease check the URL and your network.",
            ).replace("{host}", host)
        if "Timeout" in name:
            return translate(
                "LLMProfileCardWidget",
                "Connection timed out. Check the URL and network.",
            )
        return translate("LLMProfileCardWidget", "Error: {err}").replace(
            "{err}", str(error)
        )

    def _start_net(
        self, action: str, name: str, field: str, callback
    ) -> bool:
        if name in self._workers and self._workers[name].isRunning():
            return False
        worker = _LlmNetWorker(action, name, field, callback, self)
        worker.loaded.connect(self._on_net_loaded)
        worker.failed.connect(self._on_net_failed)
        self._workers[name] = worker
        self._busy.add(name)
        self._refresh_profile(name)
        worker.start()
        return True

    def _finish_worker(self, name: str) -> None:
        worker = self._workers.pop(name, None)
        if worker is not None:
            try:
                worker.wait(200)
            except Exception:
                pass
            worker.deleteLater()
        self._busy.discard(name)

    @Slot(str, str, str, object)
    def _on_net_loaded(self, action: str, name: str, field: str, result) -> None:
        self._finish_worker(name)
        profile = self._find(name)
        if profile is None:
            return
        if action == "test":
            save_all_profiles(self._profiles, persist=self._persist)
            self._refresh_profile(name)
            self._show_message(
                translate("LLMProfileCardWidget", "Connection Successful"),
                translate(
                    "LLMProfileCardWidget",
                    "Connected! API is reachable and credentials are valid.",
                ),
            )
            self.profilesChanged.emit()
        elif action == "fetch":
            names = [str(n) for n in (result or [])]
            self._refresh_profile(name)
            if not names:
                self._show_message(
                    translate("LLMProfileCardWidget", "Notice"),
                    translate("LLMProfileCardWidget", "No models found."),
                )
                return
            self._picker_title = translate(
                "LLMProfileCardWidget", "Select Models"
            )
            self._picker_profile = name
            self._picker_field = field
            self._picker_checked = {names[0]}
            self._picker_items_model.set_rows(
                [{"item": name, "checked": name == names[0]} for name in names]
            )
            self._picker_visible = True
            self.pickerChanged.emit()

    @Slot(str, str, str, object)
    def _on_net_failed(self, action: str, name: str, field: str, error) -> None:
        self._finish_worker(name)
        profile = self._find(name)
        self._refresh_profile(name)
        host = str((profile or {}).get("api_host", "") or "")
        if action == "fetch" and field == "image_model":
            host = str((profile or {}).get("image_base_url", "") or "")
        detail = self._error_message(error, host)
        if action == "test":
            self._show_message(
                translate("LLMProfileCardWidget", "Connection Failed"), detail
            )
        else:
            self._show_message(
                translate("LLMProfileCardWidget", "Error"),
                translate(
                    "LLMProfileCardWidget",
                    "Failed to fetch model list: {err}",
                ).replace("{err}", detail),
            )

    @Slot(str)
    def testConnection(self, name: str) -> None:
        profile = self._find(name)
        if profile is None:
            return
        host = str(profile.get("api_host", "") or "").strip()
        key = str(profile.get("api_key", "") or "").strip()
        if not host:
            self._show_message(
                translate("LLMProfileCardWidget", "Warning"),
                translate("LLMProfileCardWidget", "Host is required."),
            )
            return
        if not key:
            self._show_message(
                translate("LLMProfileCardWidget", "Warning"),
                translate(
                    "LLMProfileCardWidget",
                    "A valid API key is required to test the connection.",
                ),
            )
            return
        proxy = str(profile.get("proxy", "") or "")
        save_all_profiles(self._profiles, persist=self._persist)
        self._start_net(
            "test", name, "model",
            lambda: probe_connection(host, key, proxy),
        )

    @Slot(str)
    def fetchModels(self, name: str) -> None:
        profile = self._find(name)
        if profile is None:
            return
        host = str(profile.get("api_host", "") or "").strip()
        key = str(profile.get("api_key", "") or "").strip()
        if not host or not key:
            self._show_message(
                translate("LLMProfileCardWidget", "Warning"),
                translate(
                    "LLMProfileCardWidget",
                    "Host and API key are required to fetch the model list.",
                ),
            )
            return
        proxy = str(profile.get("proxy", "") or "")
        save_all_profiles(self._profiles, persist=self._persist)
        self._start_net(
            "fetch", name, "model",
            lambda: probe_model_list(host, key, proxy),
        )

    @Slot(str)
    def testImageConnection(self, name: str) -> None:
        profile = self._find(name)
        if profile is None:
            return
        base_url = str(profile.get("image_base_url", "") or "").strip()
        key = str(profile.get("api_key", "") or "").strip()
        if not base_url:
            self._show_message(
                translate("LLMProfileCardWidget", "Warning"),
                translate(
                    "LLMProfileCardWidget", "Image endpoint is required."
                ),
            )
            return
        proxy = str(profile.get("proxy", "") or "")
        save_all_profiles(self._profiles, persist=self._persist)
        self._start_net(
            "test", name, "image_model",
            lambda: fetch_image_models(base_url, key, proxy=proxy),
        )

    @Slot(str)
    def fetchImageModels(self, name: str) -> None:
        profile = self._find(name)
        if profile is None:
            return
        base_url = str(profile.get("image_base_url", "") or "").strip()
        key = str(profile.get("api_key", "") or "").strip()
        if not base_url:
            self._show_message(
                translate("LLMProfileCardWidget", "Warning"),
                translate(
                    "LLMProfileCardWidget", "Image endpoint is required."
                ),
            )
            return
        proxy = str(profile.get("proxy", "") or "")
        save_all_profiles(self._profiles, persist=self._persist)
        self._start_net(
            "fetch", name, "image_model",
            lambda: fetch_image_models(base_url, key, proxy=proxy),
        )
