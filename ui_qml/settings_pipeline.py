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
    QTimer,
    Qt,
    Signal,
    Slot,
)

from utils.config import pcfg

from .module_action_bridge import ModuleActionBridge, local_flush_options
from .settings_common import (
    BaseSettingsController,
    StringListModel,
    local_path,
    module_dependency_notes,
    module_option_groups,
    module_registry,
    module_separator_index,
    signal_has_receivers,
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


def _load_intros() -> dict[str, tuple[str, str]]:
    """Read ``ui/model_intros.py`` via AST so we reuse the text/translations
    without importing the legacy qtpy-only UI module.

    Store ``(context, source)`` pairs only: translating at import time misses
    the translator installed later by the QML app (this module is imported
    before ``create_qml_app`` / ``create_main_window_context`` runs).
    """
    path = _ROOT / "ui" / "model_intros.py"
    result: dict[str, tuple[str, str]] = {}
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
            context, source = "", ""
            if isinstance(value_node, ast.Call) and len(value_node.args) >= 2:
                try:
                    context = str(ast.literal_eval(value_node.args[0]))
                    source = str(ast.literal_eval(value_node.args[1]))
                except Exception:
                    context, source = "", ""
            elif isinstance(value_node, ast.Constant) and isinstance(
                value_node.value, str
            ):
                source = value_node.value
            if source:
                result[key] = (context, source)
    return result


INTRO_SOURCES = _load_intros()

# Module param ``display_name`` values are plain data (translated at render
# time through the ``ParamWidget`` context).  Listing the literals here keeps
# the i18n extractor aware of them and gives the QML page the same Chinese
# labels the legacy ParamWidget shows.
_PARAM_LABEL_TR: dict[str, str] | None = None


def _param_label_tr(display_name: str) -> str:
    """Translate a param display name at runtime (after the QML app installed
    its translator; module import happens earlier)."""
    global _PARAM_LABEL_TR
    if _PARAM_LABEL_TR is None:
        _PARAM_LABEL_TR = {
            "Bubble padding": translate("ParamWidget", "Bubble padding"),
            "CTD Detect Size": translate("ParamWidget", "CTD Detect Size"),
            "CTD Max Split Batch Size": translate("ParamWidget", "CTD Max Split Batch Size"),
            "Confidence Threshold": translate("ParamWidget", "Confidence Threshold"),
            "Detect size": translate("ParamWidget", "Detect size"),
            "Detection Size": translate("ParamWidget", "Detection Size"),
            "Extract Colors": translate("ParamWidget", "Extract Colors"),
            "Extract colors": translate("ParamWidget", "Extract colors"),
            "Font Size Multiplier": translate("ParamWidget", "Font Size Multiplier"),
            "Font size multiplier": translate("ParamWidget", "Font size multiplier"),
            "GPU blocks": translate("ParamWidget", "GPU blocks"),
            "IoU Threshold": translate("ParamWidget", "IoU Threshold"),
            "Label": translate("ParamWidget", "Label"),
            "Line IoU": translate("ParamWidget", "Line IoU"),
            "Line confidence": translate("ParamWidget", "Line confidence"),
            "Line detect size": translate("ParamWidget", "Line detect size"),
            "Line detector": translate("ParamWidget", "Line detector"),
            "Line merge text lines": translate("ParamWidget", "Line merge text lines"),
            "Low VRAM Mode": translate("ParamWidget", "Low VRAM Mode"),
            "Mask Expansion Size": translate("ParamWidget", "Mask Expansion Size"),
            "Mask expansion size": translate("ParamWidget", "Mask expansion size"),
            "Mask dilation": translate("ParamWidget", "Mask dilation"),
            "Max Font Size": translate("ParamWidget", "Max Font Size"),
            "Merge Text Lines": translate("ParamWidget", "Merge Text Lines"),
            "Min Font Size": translate("ParamWidget", "Min Font Size"),
            "Model Path": translate("ParamWidget", "Model Path"),
            "Model path": translate("ParamWidget", "Model path"),
            "SFX threshold": translate("ParamWidget", "SFX threshold"),
            "Text threshold": translate("ParamWidget", "Text threshold"),
            "Types": translate("ParamWidget", "Types"),
            "Vertical Text": translate("ParamWidget", "Vertical Text"),
            "Wide Color Correction": translate("ParamWidget", "Wide Color Correction"),
        }
    return _PARAM_LABEL_TR.get(
        display_name, translate("ParamWidget", display_name)
    )


def _intro_for(stage: str, module: str) -> str:
    pair = INTRO_SOURCES.get(f"{stage}:{module}")
    if not pair:
        return ""
    context, source = pair
    return translate(context, source) if context else source


def _param_entry_value(entry: Any) -> Any:
    if isinstance(entry, dict) and "value" in entry:
        return entry["value"]
    return entry


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return bool(value)


def _convert_value(current: Any, entry: Any, content: Any) -> Any:
    if isinstance(current, bool):
        return _as_bool(content)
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
    if isinstance(current, dict):
        return copy.deepcopy(content) if isinstance(content, dict) else copy.deepcopy(current)
    if isinstance(current, list):
        return list(content) if isinstance(content, (list, tuple)) else list(current)
    if current is None:
        return content
    if content is None:
        return ""
    return str(content)


def _coerce_entry_value(entry: Any, content: Any) -> Any:
    """Validate one parameter edit against its module-declared spec."""
    current = _param_entry_value(entry)
    value = _convert_value(current, entry, content)
    if isinstance(entry, dict):
        ptype = entry.get("type", "line_editor")
        if ptype == "int_slider":
            try:
                low = int(entry.get("minimum", 0))
                high = int(entry.get("maximum", 100))
                value = max(low, min(high, int(value)))
            except (TypeError, ValueError):
                value = current
        elif ptype == "checkbox":
            value = _as_bool(value)
        elif ptype == "check_group":
            base = current if isinstance(current, dict) else {}
            if isinstance(content, dict):
                merged = dict(base)
                for gkey in merged:
                    if gkey in content:
                        merged[gkey] = _as_bool(content[gkey])
                value = merged
            elif isinstance(value, dict):
                value = {k: _as_bool(v) for k, v in value.items()}
            else:
                value = base
        elif ptype == "selector":
            options = entry.get("options") or []
            if options and not entry.get("editable", False):
                if value not in options:
                    # Try type-coercing against the declared option type.
                    coerced = None
                    for option in options:
                        if str(option) == str(value):
                            coerced = option
                            break
                    value = coerced if coerced is not None else current
    return value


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
            new_value = (
                old.get("value")
                if isinstance(old, dict) and "value" in old
                else old
            )
            if isinstance(entry, dict):
                entry["value"] = _coerce_entry_value(entry, new_value)
            else:
                entry = _convert_value(entry, entry, new_value)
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
        self.module_tooltips: list[str] = []
        self.module_separator_index = -1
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
    actionStateChanged = Signal()
    actionRunningChanged = Signal()
    # action ("flush" | "pushbtn"), stage, param key, success, message
    actionFinished = Signal(str, str, str, bool, str)
    # Host boundary: actions that need the running pipeline module instance.
    # stage, param key, active module key.
    moduleActionRequested = Signal(str, str, str)
    moduleFlushRequested = Signal(str, str, str)

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)
        self._stages = {
            stage: _StageState(stage)
            for stage in ("textdetector", "ocr", "inpainter", "translator")
        }
        self._help_notes: dict[str, dict[str, str]] = {}
        self._param_status = ""
        self._pending_action: dict[str, Any] | None = None
        self._action_error = ""
        self._action_kind = ""
        self._action_stage = ""
        self._action_key = ""
        self._host_action_timeout_ms = 15000
        self._host_action_timer = QTimer(self)
        self._host_action_timer.setSingleShot(True)
        self._host_action_timer.timeout.connect(self._on_host_action_timeout)
        self._action_bridge = ModuleActionBridge(self)
        self._action_bridge.finished.connect(self._on_bridge_finished)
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
        notes = module_dependency_notes(registry)
        skip, normal, dep = module_option_groups(valid, notes)
        state.keys = skip + normal + dep
        state.key_model.set_values(state.keys)
        state.module_tooltips = [
            str(notes.get(key) or "") for key in state.keys
        ]
        state.module_separator_index = module_separator_index(state.keys, notes)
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
        state.intro = _intro_for(state.stage, state.module)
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
                if entry.get("display_name"):
                    label = _param_label_tr(str(entry["display_name"]))
                elif key == "device":
                    label = translate("ParamWidget", "Device")
                elif key == "max_new_tokens":
                    label = translate("ParamWidget", "Maximum output length")
                else:
                    label = key
                description = translate(
                    "ParamWidget", str(entry.get("description", "") or "")
                )
            else:
                raw_value = entry
                ptype = "checkbox" if isinstance(raw_value, bool) else "line_editor"
                if key == "device":
                    label = translate("ParamWidget", "Device")
                elif key == "max_new_tokens":
                    label = translate("ParamWidget", "Maximum output length")
                else:
                    label = key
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
                row["boolValue"] = _as_bool(raw_value)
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
                    if option_strings:
                        model = StringListModel(option_strings, state.params_model)
                        state._option_models.append(model)
                        row["optionsModel"] = model
                        text_value = str(raw_value)
                        row["optionIndex"] = (
                            option_strings.index(text_value)
                            if text_value in option_strings
                            else 0
                        )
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
                    {"key": gkey, "label": str(gkey), "checked": _as_bool(gval)}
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

    @Property(bool, notify=actionStateChanged)
    def actionRunning(self) -> bool:
        return self._pending_action is not None

    @Property(str, notify=actionStateChanged)
    def actionError(self) -> str:
        return self._action_error

    @Property(str, notify=actionStateChanged)
    def actionKind(self) -> str:
        return self._action_kind

    @Property(str, notify=actionStateChanged)
    def actionStage(self) -> str:
        return self._action_stage

    @Property(str, notify=actionStateChanged)
    def actionKey(self) -> str:
        return self._action_key

    def _set_param_status(self, text: str) -> None:
        text = str(text or "")
        if text == self._param_status:
            return
        self._param_status = text
        self.paramStatusChanged.emit()

    def _emit_action_state(self) -> None:
        self.actionRunningChanged.emit()
        self.actionStateChanged.emit()

    @Slot(int)
    def setHostActionTimeoutMs(self, timeout_ms: int) -> None:
        self._host_action_timeout_ms = max(1, int(timeout_ms))

    def setActionBridge(self, bridge) -> None:
        """Swap the action bridge (tests / hosts); keeps ``finished`` wired."""
        old = getattr(self, "_action_bridge", None)
        if old is bridge:
            return
        if old is not None:
            try:
                old.finished.disconnect(self._on_bridge_finished)
            except Exception:
                pass
        self._action_bridge = bridge
        try:
            bridge.finished.connect(self._on_bridge_finished)
        except Exception:
            pass

    def _begin_action(self, kind: str, stage: str, key: str, module: str) -> None:
        self._action_error = ""
        self._action_kind = str(kind)
        self._action_stage = str(stage)
        self._action_key = str(key)
        self._pending_action = {
            "action": str(kind),
            "stage": str(stage),
            "key": str(key),
            "module": str(module),
            "host_contacted": False,
            "host_failed": False,
            "builtin_started": False,
        }
        self._host_action_timer.stop()
        self._emit_action_state()

    def _finish_action(
        self, success: bool, message: str, *, status: str | None = None
    ) -> None:
        pending = self._pending_action
        if pending is None:
            return
        self._pending_action = None
        self._host_action_timer.stop()
        action = str(pending.get("action", ""))
        stage = str(pending.get("stage", ""))
        key = str(pending.get("key", ""))
        self._action_error = "" if success else str(message or "")
        if status is not None:
            self._set_param_status(status)
        self._emit_action_state()
        self.actionFinished.emit(action, stage, key, bool(success), str(message or ""))

    def _module_action_context(self) -> dict[str, Any]:
        return {
            "source": str(getattr(pcfg.module, "translate_source", "") or ""),
            "target": str(getattr(pcfg.module, "translate_target", "") or ""),
        }

    def _start_host_timer(self) -> None:
        if self._pending_action is not None:
            self._host_action_timer.start(int(self._host_action_timeout_ms))

    def _on_host_action_timeout(self) -> None:
        pending = self._pending_action
        if pending is None or pending.get("builtin_started"):
            return
        if not pending.get("host_contacted") or pending.get("host_failed"):
            return
        message = translate("ModuleConfigParseWidget", "Module action timed out waiting for the main window.")
        pending["host_failed"] = True
        self._maybe_run_builtin(host_message=message)
        if self._pending_action is not None and not pending.get("builtin_started"):
            self._finish_action(False, message, status=message)

    def _maybe_run_builtin(self, host_message: str = "") -> None:
        pending = self._pending_action
        if pending is None or pending.get("builtin_started"):
            return
        action = str(pending.get("action", ""))
        stage = str(pending.get("stage", ""))
        key = str(pending.get("key", ""))
        state = self._state(stage)
        if action == "flush":
            local = local_flush_options(stage, state.module, key)
            if local is not None:
                pending["builtin_started"] = True
                self._host_action_timer.stop()
                if not local or not self._apply_flushed_options(stage, key, local):
                    message = translate("ModuleConfigParseWidget", "Refresh failed")
                    self._finish_action(False, message, status=message)
                    return
                message = translate("ModuleConfigParseWidget", "Options refreshed.")
                self._finish_action(True, message, status=message)
                return
            registry = self._registry(stage)
            if registry is None or registry.get(state.module) is None:
                if pending.get("host_contacted") and not host_message:
                    return
                message = host_message or translate("ModuleConfigParseWidget", "Refresh failed")
                self._finish_action(False, message, status=message)
                return
            pending["builtin_started"] = True
            self._host_action_timer.stop()
            self._set_param_status(translate("ModuleConfigParseWidget", "Refreshing options…"))
            if not self._action_bridge.run_flush(
                stage,
                state.module,
                key,
                extra=self._module_action_context(),
            ):
                message = self._action_bridge.last_error or translate("ModuleConfigParseWidget", "Refresh failed")
                self._finish_action(False, message, status=message)
            return

        entry = state.params.get(key)
        is_push = isinstance(entry, dict) and str(entry.get("type") or "") == "pushbtn"
        if not is_push:
            if pending.get("host_contacted") and not host_message:
                return
            message = host_message or translate(
                "ModuleConfigParseWidget",
                "This action requires the running pipeline module; open it from the main window.",
            )
            self._finish_action(False, message, status=message)
            return
        registry = self._registry(stage)
        if registry is None or registry.get(state.module) is None:
            message = host_message or translate(
                "ModuleConfigParseWidget",
                "The module is not registered, so the action cannot run.",
            )
            self._finish_action(False, message, status=message)
            return
        pending["builtin_started"] = True
        self._host_action_timer.stop()
        self._set_param_status(translate("ModuleConfigParseWidget", "Running module action…"))
        params_payload = copy.deepcopy(state.params)
        if not self._action_bridge.run_pushbtn(
            stage,
            state.module,
            key,
            content="",
            params=params_payload,
            extra=self._module_action_context(),
        ):
            message = self._action_bridge.last_error or translate("ModuleConfigParseWidget", "Action failed.")
            self._finish_action(False, message, status=message)

    @Slot(str, str)
    def triggerParamButton(self, stage: str, key: str) -> None:
        state = self._state(stage)
        if key not in state.params:
            return
        if self._pending_action is not None:
            self._set_param_status(
                translate("ModuleConfigParseWidget", "Another module action is still running. Please wait.")
            )
            return
        self._begin_action("pushbtn", stage, key, state.module)
        pending = self._pending_action
        host_connected = signal_has_receivers(self, "moduleActionRequested")
        pending["host_contacted"] = host_connected
        if host_connected:
            self._set_param_status(
                translate("ModuleConfigParseWidget", "Action requested from the main window: %1").replace(
                    "%1", str(key)
                )
            )
            self._start_host_timer()
            self.moduleActionRequested.emit(str(stage), str(key), state.module)
        if self._pending_action is not None and not host_connected:
            self._maybe_run_builtin()

    @Slot(str, str)
    def flushParam(self, stage: str, key: str) -> None:
        state = self._state(stage)
        if key not in state.params:
            return
        if self._pending_action is not None:
            self._set_param_status(
                translate("ModuleConfigParseWidget", "Another module action is still running. Please wait.")
            )
            return
        self._begin_action("flush", stage, key, state.module)
        pending = self._pending_action
        host_connected = signal_has_receivers(self, "moduleFlushRequested")
        pending["host_contacted"] = host_connected
        if host_connected:
            self._set_param_status(
                translate("ModuleConfigParseWidget", "Option refresh requested from the main window: %1").replace(
                    "%1", str(key)
                )
            )
            self._start_host_timer()
            self.moduleFlushRequested.emit(str(stage), str(key), state.module)
        if self._pending_action is not None:
            self._maybe_run_builtin()

    @Slot(str, str, bool, str)
    def reportParamActionResult(
        self, stage: str, key: str, success: bool, message: str = ""
    ) -> None:
        """Host callback to report the result of a requested module action."""
        text = str(message or "")
        if not text:
            if success:
                text = translate("ModuleConfigParseWidget", "Action completed.")
            else:
                text = translate("ModuleConfigParseWidget", "Action failed.")
        pending = self._pending_action
        if (
            pending is not None
            and pending.get("stage") == str(stage)
            and pending.get("key") == str(key)
        ):
            if success:
                self._set_param_status(text)
                self._finish_action(True, text)
                return
            pending["host_failed"] = True
            if pending.get("builtin_started"):
                return
            self._set_param_status(text)
            self._maybe_run_builtin(host_message=text)
            if self._pending_action is not None and not pending.get("builtin_started"):
                self._finish_action(False, text, status=text)
            return
        self._set_param_status(text)

    def _apply_flushed_options(self, stage: str, key: str, options) -> bool:
        state = self._state(stage)
        if key not in state.params:
            return False
        entry = state.params[key]
        if not isinstance(entry, dict):
            return False
        values = [str(option) for option in (options or []) if option is not None]
        if not values:
            return False
        entry["options"] = values
        current = entry.get("value")
        editable = bool(entry.get("editable", False) or entry.get("path_selector", False))
        if not editable and str(current) not in values:
            entry["value"] = values[0]
        self._write_params(state)
        self._rebuild_stage(state)
        return True

    @Slot(str, str, "QVariantList")
    def applyFlushedOptions(
        self, stage: str, key: str, options
    ) -> None:
        """Host callback with the refreshed option list for a flushed param."""
        if not self._apply_flushed_options(stage, key, options):
            self._set_param_status(translate("ModuleConfigParseWidget", "Refresh failed"))
            return
        message = translate("ModuleConfigParseWidget", "Options refreshed.")
        self._set_param_status(message)
        pending = self._pending_action
        if (
            pending is not None
            and pending.get("action") == "flush"
            and pending.get("stage") == str(stage)
            and pending.get("key") == str(key)
            and not pending.get("builtin_started")
        ):
            self._finish_action(True, message)

    @Slot(str, str, str, bool, object, str)
    def _on_bridge_finished(
        self,
        action: str,
        stage: str,
        key: str,
        ok: bool,
        result,
        error: str,
    ) -> None:
        pending = self._pending_action
        if (
            pending is None
            or pending.get("action") != action
            or pending.get("stage") != stage
            or pending.get("key") != key
        ):
            return
        if action == "flush":
            if not ok:
                message = str(error or "") or translate("ModuleConfigParseWidget", "Refresh failed")
                self._finish_action(False, message, status=message)
                return
            options = result
            if isinstance(result, dict):
                options = result.get("options") or []
            if not isinstance(options, (list, tuple)):
                options = []
            values = [str(item) for item in options if item is not None]
            if not values:
                message = translate("ModuleConfigParseWidget", "Refresh failed")
                self._finish_action(False, message, status=message)
                return
            if not self._apply_flushed_options(stage, key, values):
                message = translate("ModuleConfigParseWidget", "Refresh failed")
                self._finish_action(False, message, status=message)
                return
            message = translate("ModuleConfigParseWidget", "Options refreshed.")
            self._finish_action(True, message, status=message)
            return
        if ok:
            message = translate("ModuleConfigParseWidget", "Action completed.")
            self._finish_action(True, message, status=message)
        else:
            message = str(error or "") or translate("ModuleConfigParseWidget", "Action failed.")
            self._finish_action(False, message, status=message)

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

    @Property(str, notify=detectIntroChanged)
    def detectHelpNote(self) -> str:
        return self._stages["textdetector"].help_note

    @Property(str, notify=ocrIntroChanged)
    def ocrHelpNote(self) -> str:
        return self._stages["ocr"].help_note

    @Property(str, notify=inpaintIntroChanged)
    def inpaintHelpNote(self) -> str:
        return self._stages["inpainter"].help_note

    @Property(str, notify=translatorIntroChanged)
    def translatorHelpNote(self) -> str:
        return self._stages["translator"].help_note

    @Property("QVariantList", notify=detectIntroChanged)
    def detectModuleTooltips(self) -> list[str]:
        return list(self._stages["textdetector"].module_tooltips)

    @Property("QVariantList", notify=ocrIntroChanged)
    def ocrModuleTooltips(self) -> list[str]:
        return list(self._stages["ocr"].module_tooltips)

    @Property("QVariantList", notify=inpaintIntroChanged)
    def inpaintModuleTooltips(self) -> list[str]:
        return list(self._stages["inpainter"].module_tooltips)

    @Property("QVariantList", notify=translatorIntroChanged)
    def translatorModuleTooltips(self) -> list[str]:
        return list(self._stages["translator"].module_tooltips)

    @Property(int, notify=detectIntroChanged)
    def detectModuleSeparatorIndex(self) -> int:
        return self._stages["textdetector"].module_separator_index

    @Property(int, notify=ocrIntroChanged)
    def ocrModuleSeparatorIndex(self) -> int:
        return self._stages["ocr"].module_separator_index

    @Property(int, notify=inpaintIntroChanged)
    def inpaintModuleSeparatorIndex(self) -> int:
        return self._stages["inpainter"].module_separator_index

    @Property(int, notify=translatorIntroChanged)
    def translatorModuleSeparatorIndex(self) -> int:
        return self._stages["translator"].module_separator_index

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
        if str(content or "").startswith("file:"):
            content = local_path(content)
        entry = state.params[key]
        old_value = copy.deepcopy(_param_entry_value(entry))
        new_value = _coerce_entry_value(entry, content)
        if new_value == old_value:
            # notify so a rejected/invalid edit snaps back
            self._rebuild_stage(state)
            return
        if isinstance(entry, dict):
            entry["value"] = new_value
        else:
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
        if not options or not (0 <= int(index) < len(options)):
            self._rebuild_stage(state)
            return
        value = options[int(index)]
        if entry.get("value") == value:
            self._rebuild_stage(state)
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
            self._rebuild_stage(state)
            return
        if isinstance(entry, dict):
            try:
                low = int(entry.get("minimum", 0))
                high = int(entry.get("maximum", 100))
            except (TypeError, ValueError):
                low, high = 0, 100
            value = max(low, min(high, value))
            old_value = entry.get("value")
            if old_value == value:
                self._rebuild_stage(state)
                return
            entry["value"] = value
        else:
            old_value = entry
            if old_value == value:
                self._rebuild_stage(state)
                return
            state.params[key] = value
        self._write_params(state)
        self._rebuild_stage(state)
