"""QML controller for Settings -> Pipeline (four module stages)."""

from __future__ import annotations

import ast
import copy
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QCoreApplication,
    QModelIndex,
    Qt,
    Signal,
    Slot,
)

from utils.config import pcfg

from .settings_common import (
    BaseSettingsController,
    StringListModel,
    local_path,
    module_registry,
    translate,
)
from .settings_llm_data import (
    get_image_profile_names,
    get_profile_names,
    get_vision_profile_names,
    heal_profile_selector,
)

_ROOT = Path(__file__).resolve().parent.parent

_STAGE_CONFIG = {
    "textdetector": ("textdetector", "textdetector_params", "detect"),
    "ocr": ("ocr", "ocr_params", "ocr"),
    "inpainter": ("inpainter", "inpainter_params", "inpaint"),
    "translator": ("translator", "translator_params", "translator"),
}

_STAGE_EXCLUDE = {
    "inpainter": {"LLMInpaint"},
}


def _load_intros() -> dict[str, str]:
    """Read ``ui/model_intros.py`` via AST so we reuse the text/translations
    without importing the legacy qtpy-only UI module."""
    path = _ROOT / "ui" / "model_intros.py"
    result: dict[str, str] = {}
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except Exception:
        return result
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(
            isinstance(t, ast.Name) and t.id == "INTRO_TEXTS"
            for t in node.targets
        ):
            continue
        if not isinstance(node.value, ast.Dict):
            continue
        for key_node, value_node in zip(node.value.keys, node.value.values):
            try:
                key = ast.literal_eval(key_node)
            except Exception:
                continue
            if not isinstance(key, str):
                continue
            text = ""
            if isinstance(value_node, ast.Call) and len(value_node.args) >= 2:
                try:
                    context = ast.literal_eval(value_node.args[0])
                    source = ast.literal_eval(value_node.args[1])
                    text = QCoreApplication.translate(str(context), str(source))
                except Exception:
                    text = ""
            elif isinstance(value_node, ast.Constant) and isinstance(
                value_node.value, str
            ):
                text = value_node.value
            if text:
                result[key] = text
    return result


INTROS = _load_intros()


def _param_entry_value(entry: Any) -> Any:
    if isinstance(entry, dict) and "value" in entry:
        return entry["value"]
    return entry


def _convert_value(current: Any, entry: Any, content: Any) -> Any:
    if isinstance(current, bool):
        if isinstance(content, str):
            return content.strip().lower() in ("true", "1", "yes", "on")
        return bool(content)
    if isinstance(current, int):
        try:
            return int(float(str(content).strip()))
        except (TypeError, ValueError):
            return current
    if isinstance(current, float):
        try:
            return float(str(content).strip())
        except (TypeError, ValueError):
            return current
    if current is None:
        return content
    return str(content)


def _merge_params(spec_params: dict | None, saved: Any) -> dict:
    defaults = copy.deepcopy(spec_params or {})
    if not isinstance(defaults, dict):
        defaults = {}
    saved = saved if isinstance(saved, dict) else {}
    merged: dict = {}
    for key, value in defaults.items():
        if key == "description" or key.startswith("__"):
            continue
        entry = copy.deepcopy(value)
        if key in saved:
            old = saved[key]
            if isinstance(entry, dict):
                new_value = old.get("value") if isinstance(old, dict) and "value" in old else old
                if isinstance(old, dict) and "options" in old:
                    # Keep module-declared options; only adopt a saved value.
                    pass
                entry["value"] = _convert_value(
                    _param_entry_value(entry), entry, new_value
                )
            else:
                entry = _convert_value(entry, entry, old)
        merged[key] = entry
    return merged


class ParamListModel(QAbstractListModel):
    KeyRole = int(Qt.ItemDataRole.UserRole) + 1
    LabelRole = int(Qt.ItemDataRole.UserRole) + 2
    KindRole = int(Qt.ItemDataRole.UserRole) + 3
    DescriptionRole = int(Qt.ItemDataRole.UserRole) + 4
    BoolValueRole = int(Qt.ItemDataRole.UserRole) + 5
    TextValueRole = int(Qt.ItemDataRole.UserRole) + 6
    OptionsModelRole = int(Qt.ItemDataRole.UserRole) + 7
    OptionIndexRole = int(Qt.ItemDataRole.UserRole) + 8
    GroupItemsRole = int(Qt.ItemDataRole.UserRole) + 9
    MinValueRole = int(Qt.ItemDataRole.UserRole) + 10
    MaxValueRole = int(Qt.ItemDataRole.UserRole) + 11
    PathFilterRole = int(Qt.ItemDataRole.UserRole) + 12
    HasFlushButtonRole = int(Qt.ItemDataRole.UserRole) + 13

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {
            self.KeyRole: b"key",
            self.LabelRole: b"label",
            self.KindRole: b"kind",
            self.DescriptionRole: b"description",
            self.BoolValueRole: b"boolValue",
            self.TextValueRole: b"textValue",
            self.OptionsModelRole: b"optionsModel",
            self.OptionIndexRole: b"optionIndex",
            self.GroupItemsRole: b"groupItems",
            self.MinValueRole: b"minValue",
            self.MaxValueRole: b"maxValue",
            self.PathFilterRole: b"pathFilter",
            self.HasFlushButtonRole: b"hasFlushButton",
        }

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        mapping = {
            self.KeyRole: "key",
            self.LabelRole: "label",
            self.KindRole: "kind",
            self.DescriptionRole: "description",
            self.BoolValueRole: "boolValue",
            self.TextValueRole: "textValue",
            self.OptionsModelRole: "optionsModel",
            self.OptionIndexRole: "optionIndex",
            self.GroupItemsRole: "groupItems",
            self.MinValueRole: "minValue",
            self.MaxValueRole: "maxValue",
            self.PathFilterRole: "pathFilter",
            self.HasFlushButtonRole: "hasFlushButton",
        }
        key = mapping.get(role)
        if key is None:
            return None
        return row.get(key)

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def rows(self) -> list[dict]:
        return self._rows


class _StageState:
    def __init__(self, stage: str) -> None:
        self.stage = stage
        cfg_attr, params_attr, prefix = _STAGE_CONFIG[stage]
        self.cfg_attr = cfg_attr
        self.params_attr = params_attr
        self.prefix = prefix
        self.keys: list[str] = []
        self.key_model = StringListModel()
        self.params_model = ParamListModel()
        self.profile_model = StringListModel()
        self.module = ""
        self.module_index = 0
        self.intro = ""
        self.help_note = ""
        self.params: dict = {}
        self.profile_value = ""
        self.profile_index = 0
        self.has_profile = False
        self.manage_profiles = False


class PipelineController(BaseSettingsController):
    detectModuleIndexChanged = Signal()
    detectModuleChanged = Signal()
    detectIntroChanged = Signal()
    detectParamsChanged = Signal()
    ocrModuleIndexChanged = Signal()
    ocrModuleChanged = Signal()
    ocrIntroChanged = Signal()
    ocrParamsChanged = Signal()
    ocrManageProfilesChanged = Signal()
    inpaintModuleIndexChanged = Signal()
    inpaintModuleChanged = Signal()
    inpaintIntroChanged = Signal()
    inpaintParamsChanged = Signal()
    translatorModuleIndexChanged = Signal()
    translatorModuleChanged = Signal()
    translatorIntroChanged = Signal()
    translatorParamsChanged = Signal()
    translatorProfileChanged = Signal()
    paramStatusChanged = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)
        self._stages = {
            stage: _StageState(stage)
            for stage in ("textdetector", "ocr", "inpainter", "translator")
        }
        self._help_notes: dict[str, dict[str, str]] = {}
        self._param_status = ""
        for stage, state in self._stages.items():
            self._load_stage_options(state)
            self._select_module(state, initial=True)
        self.refreshProfiles()

    # ── option / state loading ──────────────────────────────

    def _registry(self, stage: str):
        return module_registry(stage)

    def _load_stage_options(self, state: _StageState) -> None:
        registry = self._registry(state.stage)
        all_keys = list(registry.module_dict.keys()) if registry is not None else []
        excluded = _STAGE_EXCLUDE.get(state.stage, set())
        valid = [k for k in all_keys if k not in excluded]
        skip = [k for k in valid if k.lower().startswith("none")]
        rest = [k for k in valid if k not in skip]
        state.keys = skip + rest
        state.key_model.set_values(state.keys)
        # dependency hints as combo tooltip fallback
        notes = {}
        if registry is not None:
            for key in state.keys:
                spec = registry.get(key)
                parts = []
                for pkg in (
                    getattr(spec, "requires_packages", None)
                    or getattr(spec, "dependencies", None)
                    or []
                ):
                    if "torch" in str(pkg).lower():
                        parts.append("PyTorch")
                    elif "paddle" in str(pkg).lower():
                        parts.append("PaddlePaddle")
                    else:
                        name = (
                            str(pkg).split(">")[0].split("<")[0].split("=")[0].split("[")[0].strip()
                        )
                        if name:
                            parts.append(name)
                n_models = 0
                for entry in getattr(spec, "download_file_list", None) or []:
                    raw = entry.get("files") or []
                    if isinstance(raw, str):
                        raw = [raw]
                    n_models += len(raw)
                if n_models:
                    parts.append(
                        f"{n_models} model file" + ("s" if n_models > 1 else "")
                    )
                notes[key] = ", ".join(parts) if parts else None
        self._help_notes[state.stage] = notes

    def _select_module(self, state: _StageState, initial: bool = False, index: int | None = None) -> None:
        if index is not None and 0 <= int(index) < len(state.keys):
            state.module = state.keys[int(index)]
            if not initial:
                setattr(pcfg.module, state.cfg_attr, state.module)
        else:
            configured = str(getattr(pcfg.module, state.cfg_attr, "") or "")
            if configured in state.keys:
                state.module = configured
            elif state.keys:
                state.module = state.keys[0]
            else:
                state.module = configured
        state.module_index = (
            state.keys.index(state.module) if state.module in state.keys else 0
        )
        self._load_module_params(state)
        if not initial:
            self._save()

    def _spec_params(self, state: _StageState) -> dict:
        registry = self._registry(state.stage)
        if registry is None:
            return {}
        spec = registry.get(state.module)
        return getattr(spec, "params", None) or {}

    def _load_module_params(self, state: _StageState) -> None:
        saved_map = getattr(pcfg.module, state.params_attr, None)
        saved = (
            saved_map.get(state.module)
            if isinstance(saved_map, dict)
            else None
        )
        params = _merge_params(self._spec_params(state), saved)

        # Profile-aware selectors (mirror module_manager profile refresh).
        if state.stage == "ocr" and state.module == "llm_ocr":
            cfg = params.get("profile")
            if isinstance(cfg, dict):
                cfg["options"] = get_vision_profile_names()
                heal_profile_selector(cfg, vision=True)
        if state.stage == "translator":
            cfg = params.get("active_profile")
            if isinstance(cfg, dict):
                cfg["options"] = get_profile_names()
                heal_profile_selector(cfg)
        if state.stage == "inpainter" and state.module == "LLMInpaint":
            cfg = params.get("profile")
            if isinstance(cfg, dict):
                cfg["options"] = get_image_profile_names()
                heal_profile_selector(cfg, image=True)

        state.params = params
        state.has_profile = state.stage == "translator" and isinstance(
            params.get("active_profile"), dict
        )
        state.manage_profiles = isinstance(params.get("profile"), dict) or state.has_profile
        state.profile_value = ""
        state.profile_index = 0
        state.profile_model.set_values([])
        if state.has_profile:
            cfg = params.get("active_profile") or {}
            options = [str(o) for o in cfg.get("options") or []]
            value = str(cfg.get("value") or "")
            state.profile_model.set_values(options)
            state.profile_value = value
            state.profile_index = options.index(value) if value in options else 0
        state.intro = INTROS.get(f"{state.stage}:{state.module}", "")
        state.help_note = self._help_notes.get(state.stage, {}).get(state.module) or ""
        state.params_model.set_rows(self._build_rows(state))

    def _build_rows(self, state: _StageState) -> list[dict]:
        for model in getattr(state, "_option_models", []):
            model.deleteLater()
        state._option_models = []
        rows: list[dict] = []
        for key, entry in state.params.items():
            if key == "description" or key.startswith("__"):
                continue
            if state.has_profile and key == "active_profile":
                continue
            if isinstance(entry, dict):
                raw_value = entry.get("value", "")
                ptype = entry.get("type", "line_editor")
                # A dict entry without an explicit type whose value is a bool
                # is a checkbox in practice (e.g. ppocrv6 "extract colors").
                if "type" not in entry and isinstance(raw_value, bool):
                    ptype = "checkbox"
                label_key = entry.get("display_name") or key
                label = (
                    translate("ParamWidget", str(label_key))
                    if entry.get("display_name")
                    else ("Device" if key == "device" else
                          "Max new tokens" if key == "max_new_tokens" else key)
                )
                description = translate(
                    "ParamWidget", str(entry.get("description", "") or "")
                )
            else:
                raw_value = entry
                ptype = "checkbox" if isinstance(raw_value, bool) else "line_editor"
                label = "Device" if key == "device" else (
                    "Max new tokens" if key == "max_new_tokens" else key
                )
                description = ""
            row: dict = {
                "key": key,
                "label": label,
                "description": description,
                "kind": "line",
                "boolValue": False,
                "textValue": "",
                "optionsModel": None,
                "optionIndex": 0,
                "groupItems": [],
                "minValue": 0,
                "maxValue": 100,
                "pathFilter": "",
                "hasFlushButton": False,
            }
            entry_dict = entry if isinstance(entry, dict) else {}
            if ptype == "checkbox" or isinstance(raw_value, bool):
                row["kind"] = "bool"
                row["boolValue"] = bool(raw_value)
            elif ptype == "selector":
                options = list(entry_dict.get("options") or [])
                editable = bool(entry_dict.get("editable", False))
                path_selector = bool(entry_dict.get("path_selector", False))
                row["hasFlushButton"] = bool(entry_dict.get("flush_btn", False))
                option_strings = [str(o) for o in options]
                if path_selector or editable:
                    row["kind"] = "path" if path_selector else "line"
                    row["textValue"] = str(raw_value if raw_value is not None else "")
                    row["pathFilter"] = str(entry_dict.get("path_filter", "") or "")
                    row["_option_values"] = options
                else:
                    row["kind"] = "selector"
                    values = options if options else [raw_value]
                    row["_option_values"] = values
                    model = StringListModel(
                        [str(v) for v in values], state.params_model
                    )
                    state._option_models.append(model)
                    row["optionsModel"] = model
                    text_value = str(raw_value)
                    row["optionIndex"] = (
                        [str(v) for v in values].index(text_value)
                        if text_value in [str(v) for v in values]
                        else 0
                    )
            elif ptype == "editor":
                row["kind"] = "editor"
                row["textValue"] = str(raw_value if raw_value is not None else "")
            elif ptype == "int_slider":
                row["kind"] = "int_slider"
                row["textValue"] = str(raw_value if raw_value is not None else 0)
                row["minValue"] = int(entry_dict.get("minimum", 0))
                row["maxValue"] = int(entry_dict.get("maximum", 100))
            elif ptype == "check_group":
                row["kind"] = "check_group"
                group = raw_value if isinstance(raw_value, dict) else {}
                row["groupItems"] = [
                    {"key": gkey, "label": str(gkey), "checked": bool(gval)}
                    for gkey, gval in group.items()
                ]
            elif ptype == "pushbtn":
                row["kind"] = "pushbtn"
            else:
                row["kind"] = "line"
                row["textValue"] = (
                    "" if raw_value is None else str(raw_value)
                )
            rows.append(row)
        return rows

    @Property(str, notify=paramStatusChanged)
    def paramStatus(self) -> str:
        return self._param_status

    def _set_param_status(self, text: str) -> None:
        text = str(text or "")
        if text == self._param_status:
            return
        self._param_status = text
        self.paramStatusChanged.emit()

    @Slot(str, str)
    def triggerParamButton(self, stage: str, key: str) -> None:
        # Legacy runs the live module's updateParam(key, "") action (e.g.
        # opening a login / test dialog).  The standalone settings window
        # does not instantiate pipeline modules, so keep the button visible
        # and report why nothing happened instead of failing silently.
        self._set_param_status(
            translate(
                "ModuleConfigParseWidget",
                "This action requires the running pipeline module; open it from the main window.",
            )
        )

    @Slot(str, str)
    def flushParam(self, stage: str, key: str) -> None:
        # Legacy calls module.flush(key) to re-fetch remote option lists.
        self._set_param_status(
            translate(
                "ModuleConfigParseWidget",
                "Refreshing options requires the running pipeline module; open it from the main window.",
            )
        )

    # ── profile refresh (from LLM page edits) ───────────────

    @Slot()
    def refreshProfiles(self) -> None:
        for state in self._stages.values():
            self._load_module_params(state)
            if state.stage == "translator":
                self.translatorProfileChanged.emit()
                self.translatorParamsChanged.emit()
            elif state.stage == "ocr":
                self.ocrParamsChanged.emit()

    # ── generic property accessors for QML ──────────────────

    def _state(self, stage: str) -> _StageState:
        if stage not in self._stages:
            # QML never passes an unknown stage; fall back safely.
            return self._stages["textdetector"]
        return self._stages[stage]

    @Property("QVariant", constant=True)
    def detectModuleOptions(self):
        return self._stages["textdetector"].key_model

    @Property("QVariant", constant=True)
    def ocrModuleOptions(self):
        return self._stages["ocr"].key_model

    @Property("QVariant", constant=True)
    def inpaintModuleOptions(self):
        return self._stages["inpainter"].key_model

    @Property("QVariant", constant=True)
    def translatorModuleOptions(self):
        return self._stages["translator"].key_model

    @Property("QVariant", constant=True)
    def detectParamsModel(self):
        return self._stages["textdetector"].params_model

    @Property("QVariant", constant=True)
    def ocrParamsModel(self):
        return self._stages["ocr"].params_model

    @Property("QVariant", constant=True)
    def inpaintParamsModel(self):
        return self._stages["inpainter"].params_model

    @Property("QVariant", constant=True)
    def translatorParamsModel(self):
        return self._stages["translator"].params_model

    @Property("QVariant", constant=True)
    def translatorProfileOptions(self):
        return self._stages["translator"].profile_model

    @Property(int, notify=detectModuleIndexChanged)
    def detectModuleIndex(self) -> int:
        return self._stages["textdetector"].module_index

    @Property(int, notify=ocrModuleIndexChanged)
    def ocrModuleIndex(self) -> int:
        return self._stages["ocr"].module_index

    @Property(int, notify=inpaintModuleIndexChanged)
    def inpaintModuleIndex(self) -> int:
        return self._stages["inpainter"].module_index

    @Property(int, notify=translatorModuleIndexChanged)
    def translatorModuleIndex(self) -> int:
        return self._stages["translator"].module_index

    @Property(str, notify=detectIntroChanged)
    def detectIntro(self) -> str:
        return self._stages["textdetector"].intro

    @Property(str, notify=ocrIntroChanged)
    def ocrIntro(self) -> str:
        return self._stages["ocr"].intro

    @Property(str, notify=inpaintIntroChanged)
    def inpaintIntro(self) -> str:
        return self._stages["inpainter"].intro

    @Property(str, notify=translatorIntroChanged)
    def translatorIntro(self) -> str:
        return self._stages["translator"].intro

    @Property(int, notify=translatorProfileChanged)
    def translatorProfileIndex(self) -> int:
        return self._stages["translator"].profile_index

    @Property(bool, notify=translatorProfileChanged)
    def translatorHasProfile(self) -> bool:
        return self._stages["translator"].has_profile

    @Property(bool, notify=ocrManageProfilesChanged)
    def ocrManageProfiles(self) -> bool:
        return self._stages["ocr"].manage_profiles

    # ── slots ────────────────────────────────────────────────

    @Slot(str, int)
    def setModule(self, stage: str, index: int) -> None:
        state = self._state(stage)
        if int(index) == state.module_index:
            return
        self._select_module(state, index=index)
        if stage == "textdetector":
            self.detectModuleIndexChanged.emit()
            self.detectIntroChanged.emit()
            self.detectParamsChanged.emit()
        elif stage == "ocr":
            self.ocrModuleIndexChanged.emit()
            self.ocrIntroChanged.emit()
            self.ocrParamsChanged.emit()
            self.ocrManageProfilesChanged.emit()
        elif stage == "inpainter":
            self.inpaintModuleIndexChanged.emit()
            self.inpaintIntroChanged.emit()
            self.inpaintParamsChanged.emit()
        elif stage == "translator":
            self.translatorModuleIndexChanged.emit()
            self.translatorIntroChanged.emit()
            self.translatorParamsChanged.emit()
            self.translatorProfileChanged.emit()

    @Slot(str, int)
    def setProfile(self, stage: str, index: int) -> None:
        state = self._state(stage)
        if stage != "translator" or not state.has_profile:
            return
        options = state.profile_model.values()
        if not (0 <= int(index) < len(options)):
            return
        value = options[int(index)]
        cfg = state.params.get("active_profile")
        if not isinstance(cfg, dict):
            return
        cfg["value"] = value
        state.profile_value = value
        state.profile_index = int(index)
        self._write_params(state)
        if stage == "translator":
            self.translatorProfileChanged.emit()

    def _write_params(self, state: _StageState) -> None:
        saved_map = getattr(pcfg.module, state.params_attr, None)
        if not isinstance(saved_map, dict):
            saved_map = {}
            setattr(pcfg.module, state.params_attr, saved_map)
        saved_map[state.module] = copy.deepcopy(state.params)
        self._save()

    def _rebuild_stage(self, state: _StageState) -> None:
        state.params_model.set_rows(self._build_rows(state))
        if state.stage == "textdetector":
            self.detectParamsChanged.emit()
        elif state.stage == "ocr":
            self.ocrParamsChanged.emit()
        elif state.stage == "inpainter":
            self.inpaintParamsChanged.emit()
        elif state.stage == "translator":
            self.translatorParamsChanged.emit()

    @Slot(str, str, str)
    def setParamText(self, stage: str, key: str, content: str) -> None:
        state = self._state(stage)
        if key not in state.params:
            return
        content = local_path(content) if str(content or "").startswith("file:") else content
        entry = state.params[key]
        old_value = _param_entry_value(entry)
        if isinstance(entry, dict):
            new_value = _convert_value(old_value, entry, content)
            if new_value == old_value:
                # notify so a rejected/invalid edit snaps back
                self._rebuild_stage(state)
                return
            entry["value"] = new_value
        else:
            new_value = _convert_value(old_value, entry, content)
            if new_value == old_value:
                self._rebuild_stage(state)
                return
            state.params[key] = new_value
        if key == "active_profile" and state.has_profile:
            state.profile_value = str(new_value)
            options = state.profile_model.values()
            state.profile_index = (
                options.index(str(new_value)) if str(new_value) in options else 0
            )
            self.translatorProfileChanged.emit()
        if key == "profile" and stage == "ocr":
            self.ocrManageProfilesChanged.emit()
        self._write_params(state)
        self._rebuild_stage(state)

    @Slot(str, str, bool)
    def setParamBool(self, stage: str, key: str, checked: bool) -> None:
        state = self._state(stage)
        if key not in state.params:
            return
        entry = state.params[key]
        if isinstance(entry, dict):
            entry["value"] = bool(checked)
        else:
            state.params[key] = bool(checked)
        self._write_params(state)
        self._rebuild_stage(state)

    @Slot(str, str, int)
    def setParamOption(self, stage: str, key: str, index: int) -> None:
        state = self._state(stage)
        if key not in state.params:
            return
        entry = state.params[key]
        if not isinstance(entry, dict):
            return
        options = list(entry.get("options") or [])
        if not options:
            return
        if not (0 <= int(index) < len(options)):
            return
        value = options[int(index)]
        if entry.get("value") == value:
            return
        entry["value"] = value
        self._write_params(state)
        self._rebuild_stage(state)

    @Slot(str, str, str, bool)
    def setParamGroup(self, stage: str, key: str, group_key: str, checked: bool) -> None:
        state = self._state(stage)
        if key not in state.params:
            return
        entry = state.params[key]
        if not isinstance(entry, dict):
            return
        value = entry.get("value")
        if not isinstance(value, dict):
            return
        value[str(group_key)] = bool(checked)
        entry["value"] = value
        self._write_params(state)
        self._rebuild_stage(state)

    @Slot(str, str, int)
    def setParamIntSlider(self, stage: str, key: str, value: int) -> None:
        state = self._state(stage)
        if key not in state.params:
            return
        entry = state.params[key]
        try:
            value = int(value)
        except (TypeError, ValueError):
            return
        if isinstance(entry, dict):
            entry["value"] = value
        else:
            state.params[key] = value
        self._write_params(state)
        self._rebuild_stage(state)
