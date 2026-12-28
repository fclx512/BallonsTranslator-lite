"""QML-facing controller for the standalone "Run pipeline" dialog.

The controller is the bridge between the QML window, the existing
``utils.config`` program config and the headless pipeline worker subprocess.
It reads/writes ``pcfg.module`` fields with the same semantics as the legacy
PyQt widget dialog and never imports QtWidgets, qtpy or PyQt6 (the QML
process runs pure PySide6 only).

``start()`` commits the dialog's run-time choices, emits ``startRequested``
for legacy host hooks and launches a ``PipelineBridge`` job (a PyQt6-capable
subprocess; see ``ui_qml/pipeline_bridge.py`` and
``ui_qml/qml_pipeline_worker.py``).  Progress/state are exposed as read-only
QML properties (``runState``, ``isRunning``, ``progressFraction``,
``progressText``...) and signals (``progress``, ``finished``, ``failed``,
``cancelled``).  ``cancel()`` asks the worker to stop; when idle it only
emits ``cancelRequested`` as before.

A host can inject ``DryRunPipelineBridge`` (demo/tests) or replace the bridge
with ``set_bridge()``; the default bridge is a real QProcess worker.
"""

from __future__ import annotations

import json
import os
import os.path as osp
import sys
from collections import deque
from typing import Any, Iterable

from PySide6.QtCore import (
    QAbstractListModel,
    QCoreApplication,
    QModelIndex,
    QObject,
    Property,
    QUrl,
    Signal,
    Slot,
    Qt,
)

from utils import shared
from utils.config import (
    RunStatus,
    json_dump_program_config,
    pcfg,
)
from utils.logger import logger as LOGGER

from .config_persistence import (
    flush_config_save,
    save_config_now,
    schedule_config_save,
)
from .pipeline_bridge import (
    PipelineBridge,
    PipelineJob,
    PipelineStartError,
)

# Pipeline stage indices, matching utils.config.ModuleConfig.stage_enabled.
STAGE_DETECT = 0
STAGE_OCR = 1
STAGE_TRANSLATE = 2
STAGE_INPAINT = 3

STAGE_MODULE_TYPES = {
    STAGE_DETECT: "textdetector",
    STAGE_OCR: "ocr",
    STAGE_TRANSLATE: "translator",
    STAGE_INPAINT: "inpainter",
}

STAGE_BITS = {
    STAGE_DETECT: RunStatus.FIN_DET,
    STAGE_OCR: RunStatus.FIN_OCR,
    STAGE_TRANSLATE: RunStatus.FIN_TRANSLATE,
    STAGE_INPAINT: RunStatus.FIN_INPAINT,
}

STAGE_LABEL_SOURCES = {
    STAGE_DETECT: "Detect text",
    STAGE_OCR: "Recognize text",
    STAGE_TRANSLATE: "Translate text",
    STAGE_INPAINT: "Repair images",
}

TASK_MODES = ("recognize", "translate", "inpaint", "render")
TASK_LABEL_SOURCES = {
    "recognize": "Recognize source text",
    "translate": "Translate text",
    "inpaint": "Repair images",
    "render": "Render result images",
}

HIDDEN_INPAINTERS = frozenset({"LLMInpaint"})
_NO_DOWNLOAD_LIST_KEYS = frozenset(
    {
        "none",
        "none_ocr",
        "None",
        "llm_ocr",
        "LLMInpaint",
        "LLM_API_Translator",
        "LLM_Agent_Translator",
    }
)

# Base classes register these outside the inpaint_*.py / trans_*.py file
# patterns scanned by utils.lazy_registry, so add them in the lazy fallback.
_BASE_MODULE_FALLBACKS = {
    "translator": ("None",),
    "inpainter": ("lama_large_512px",),
}

# Mirrors modules/translators/base.py::LANGMAP_GLOBAL (demo default when no
# translator metadata has been supplied yet; the host supplies the real lists).
DEFAULT_SOURCE_LANGUAGES = (
    "Auto Detect",
    "简体中文",
    "繁體中文",
    "日本語",
    "English",
    "한국어",
    "Tiếng Việt",
    "čeština",
    "Nederlands",
    "Français",
    "Deutsch",
    "magyar nyelv",
    "Italiano",
    "Polski",
    "Português",
    "limba română",
    "русский язык",
    "Español",
    "Türk dili",
    "украї́нська мо́ва",
    "Thai",
    "Arabic",
    "Hindi",
    "Malayalam",
    "Tamil",
)
DEFAULT_TARGET_LANGUAGES = tuple(
    language for language in DEFAULT_SOURCE_LANGUAGES if language != "Auto Detect"
)


# ── module discovery / model-file status (pure Python, lazy registry) ──


def _ysg_model_present() -> bool:
    model_dir = osp.join(shared.PROGRAM_PATH, "data", "models")
    return osp.isdir(model_dir) and any(
        name.startswith(("ysgyolo", "ultralyticsyolo"))
        for name in os.listdir(model_dir)
    )


def _module_names(module_type: str) -> list[str]:
    """Names selectable for a stage, excluding hidden online-only inpainter."""
    modules_mod = sys.modules.get("modules")
    getter = {
        "textdetector": "GET_VALID_TEXTDETECTORS",
        "ocr": "GET_VALID_OCR",
        "inpainter": "GET_VALID_INPAINTERS",
        "translator": "GET_VALID_TRANSLATORS",
    }.get(module_type)
    if modules_mod is not None and getter:
        fn = getattr(modules_mod, getter, None)
        if callable(fn):
            try:
                names = list(fn())
                if names:
                    if module_type == "inpainter":
                        hidden = getattr(modules_mod, "HIDDEN_INPAINTERS", HIDDEN_INPAINTERS)
                        names = [name for name in names if name not in hidden]
                    return names
            except Exception:
                pass

    names: list[str] = []
    try:
        from utils.lazy_registry import init_lazy_module_registries
        from utils.registries import MODULETYPE_TO_REGISTRIES

        init_lazy_module_registries()
        registry = MODULETYPE_TO_REGISTRIES.get(module_type)
        if registry is not None:
            names = list(registry.module_dict.keys())
    except Exception as exc:  # keep the dialog usable even if discovery fails
        LOGGER.warning(f"QML run dialog module discovery failed: {exc}")

    for fallback in _BASE_MODULE_FALLBACKS.get(module_type, ()):
        if fallback not in names:
            names.append(fallback)
    if module_type == "inpainter":
        names = [name for name in names if name not in HIDDEN_INPAINTERS]
    return names


def _missing_model_files(module_type: str, module_name: str) -> list[str] | None:
    """Same static check as modules.GET_MISSING_MODEL_FILES, without importing modules."""
    if not module_name or module_name in _NO_DOWNLOAD_LIST_KEYS:
        return None

    modules_mod = sys.modules.get("modules")
    getter = getattr(modules_mod, "GET_MISSING_MODEL_FILES", None) if modules_mod is not None else None
    if callable(getter):
        try:
            result = getter(module_type, module_name)
            return list(result) if result else result
        except Exception:
            pass

    try:
        from utils.registries import MODULETYPE_TO_REGISTRIES

        registry = MODULETYPE_TO_REGISTRIES.get(module_type)
        spec = registry.get_spec(module_name) if registry is not None and hasattr(registry, "get_spec") else None
        if spec is None:
            # LamaLarge is registered inside modules/inpaint/base.py, which is
            # outside lazy_registry's inpaint_*.py scan pattern.
            if module_type == "inpainter" and module_name == "lama_large_512px":
                rel = "data/models/lama_large_512px.ckpt"
                return [] if osp.exists(osp.join(shared.PROGRAM_PATH, rel)) else [rel]
            return None
        if module_name == "ysgyolo":
            return [] if _ysg_model_present() else ["data/models/ysgyolo_*.pt"]
        from utils.model_files import missing_declared_files

        missing = missing_declared_files(getattr(spec, "download_file_list", None))
        if module_name == "ysg_ctd" and _ysg_model_present():
            missing = [
                path
                for path in missing
                if not osp.basename(path).startswith(("ysgyolo", "ultralyticsyolo"))
            ]
        return missing
    except Exception:
        return None


def _missing_module_packages(module_type: str, module_name: str) -> list[str]:
    """Return declared pip requirements missing for one module (no live import)."""
    if not module_name or module_name in _NO_DOWNLOAD_LIST_KEYS:
        return []
    try:
        from .settings_common import ensure_lazy_registry

        ensure_lazy_registry()
        from utils.registries import MODULETYPE_TO_REGISTRIES

        registry = MODULETYPE_TO_REGISTRIES.get(module_type)
        spec = (
            registry.get_spec(module_name)
            if registry is not None and hasattr(registry, "get_spec")
            else None
        )
        if spec is None and module_type == "inpainter" and module_name == "lama_large_512px":
            pkgs = ["torch"]
        else:
            pkgs = (
                getattr(spec, "requires_packages", None)
                or getattr(spec, "dependencies", None)
                or []
            )
        pkgs = [str(item) for item in pkgs if str(item).strip()]
        if not pkgs:
            return []
        from .settings_models import _missing_packages

        return list(_missing_packages(pkgs))
    except Exception:
        return []


def _module_choice_row(module_type: str, module_name: str) -> dict[str, Any]:
    missing = _missing_model_files(module_type, module_name)
    if missing:
        tooltip = QCoreApplication.translate(
            "misc",
            "Model files not found: {files}. Selecting this module offers to download them.",
        ).format(files=", ".join(missing))
        return {
            "name": module_name,
            "value": module_name,
            "missing": True,
            "tooltip": tooltip,
            "separatorBefore": False,
        }
    return {
        "name": module_name,
        "value": module_name,
        "missing": False,
        "tooltip": "",
        "separatorBefore": False,
    }


def _module_dep_rows(
    module_type: str, names: Iterable[str]
) -> tuple[list[str], dict[str, str | None], int]:
    """Order known modules like legacy config (skip -> separator -> normal/dep)."""
    from .settings_common import (
        module_dependency_notes,
        module_option_groups,
        module_registry,
        module_separator_index,
    )

    names = [str(name) for name in names]
    notes = module_dependency_notes(module_registry(module_type))
    skip, normal, dep = module_option_groups(names, notes)
    ordered = skip + normal + dep
    return ordered, notes, module_separator_index(ordered, notes)


def _module_rows(
    module_type: str,
    names: Iterable[str],
    *,
    notes: dict[str, str | None] | None = None,
    separator_index: int | None = None,
) -> list[dict[str, Any]]:
    from .settings_common import (
        module_dependency_notes,
        module_registry,
        module_separator_index,
    )

    names = [str(name) for name in names]
    if notes is None:
        notes = module_dependency_notes(module_registry(module_type))
    if separator_index is None:
        separator_index = module_separator_index(names, notes)
    rows = []
    for index, name in enumerate(names):
        row = _module_choice_row(module_type, name)
        dep_note = notes.get(name)
        if dep_note:
            row["tooltip"] = (
                f"{row['tooltip']}\n{dep_note}" if row["tooltip"] else str(dep_note)
            )
        row["separatorBefore"] = index == separator_index
        rows.append(row)
    return rows


def _choice_row(name: str, value: Any = None) -> dict[str, Any]:
    return {
        "name": str(name),
        "value": str(name if value is None else value),
        "missing": False,
        "tooltip": "",
        "separatorBefore": False,
    }


# ── models ───────────────────────────────────────────────────────────


class ChoiceListModel(QAbstractListModel):
    """Generic row model with ``name`` / ``value`` / ``missing`` / ``tooltip``."""

    NameRole = int(Qt.ItemDataRole.UserRole) + 1
    ValueRole = int(Qt.ItemDataRole.UserRole) + 2
    MissingRole = int(Qt.ItemDataRole.UserRole) + 3
    TooltipRole = int(Qt.ItemDataRole.UserRole) + 4
    SeparatorRole = int(Qt.ItemDataRole.UserRole) + 5

    _ROLE_KEYS = {
        NameRole: "name",
        ValueRole: "value",
        MissingRole: "missing",
        TooltipRole: "tooltip",
        SeparatorRole: "separatorBefore",
    }

    def __init__(self, rows: Iterable[dict[str, Any]] | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self._rows = [self._normalize(row) for row in (rows or ())]

    @staticmethod
    def _normalize(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": str(row.get("name", "")),
            "value": str(row.get("value", row.get("name", ""))),
            "missing": bool(row.get("missing", False)),
            "tooltip": str(row.get("tooltip", "")),
            "separatorBefore": bool(row.get("separatorBefore", False)),
        }

    def set_rows(self, rows: Iterable[dict[str, Any]]) -> None:
        self.beginResetModel()
        self._rows = [self._normalize(row) for row in rows]
        self.endResetModel()

    def append_row(self, row: dict[str, Any]) -> None:
        index = len(self._rows)
        self.beginInsertRows(QModelIndex(), index, index)
        self._rows.append(self._normalize(row))
        self.endInsertRows()

    def rows(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._rows]

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self) -> dict[int, bytes]:
        return {
            self.NameRole: b"name",
            self.ValueRole: b"value",
            self.MissingRole: b"missing",
            self.TooltipRole: b"tooltip",
            self.SeparatorRole: b"separatorBefore",
        }

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return row["name"]
        key = self._ROLE_KEYS.get(role)
        if key is None:
            return None
        return row[key]

    def index_of_value(self, value: Any) -> int:
        target = str(value if value is not None else "")
        for index, row in enumerate(self._rows):
            if row["value"] == target:
                return index
        return -1

    def value_at(self, index: int) -> str:
        if 0 <= index < len(self._rows):
            return self._rows[index]["value"]
        return ""

    def row_for_value(self, value: Any) -> dict[str, Any] | None:
        index = self.index_of_value(value)
        return dict(self._rows[index]) if index >= 0 else None


class PageListModel(QAbstractListModel):
    """Pages for the range progress bar; ``finished`` feeds the completed segments."""

    NameRole = int(Qt.ItemDataRole.UserRole) + 1
    FinishedRole = int(Qt.ItemDataRole.UserRole) + 2

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []

    def set_pages(self, names: Iterable[str], finished: Iterable[bool] | None = None) -> None:
        names = [str(name) for name in names]
        flags = [bool(value) for value in (finished or ())]
        flags = (flags + [False] * len(names))[: len(names)]
        self.beginResetModel()
        self._rows = [{"name": name, "finished": flag} for name, flag in zip(names, flags)]
        self.endResetModel()

    def set_finished(self, finished: Iterable[bool]) -> None:
        flags = [bool(value) for value in finished]
        flags = (flags + [False] * len(self._rows))[: len(self._rows)]
        changed = False
        for row, flag in zip(self._rows, flags):
            if row["finished"] != flag:
                row["finished"] = flag
                changed = True
        if changed and self._rows:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._rows) - 1, 0),
                [self.FinishedRole],
            )

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self) -> dict[int, bytes]:
        return {self.NameRole: b"name", self.FinishedRole: b"finished"}

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, self.NameRole):
            return row["name"]
        if role == self.FinishedRole:
            return row["finished"]
        return None


class StageListModel(QAbstractListModel):
    """Four pipeline stages with current visibility/toggle/module status."""

    StageRole = int(Qt.ItemDataRole.UserRole) + 1
    ModuleTypeRole = int(Qt.ItemDataRole.UserRole) + 2
    LabelRole = int(Qt.ItemDataRole.UserRole) + 3
    CheckedRole = int(Qt.ItemDataRole.UserRole) + 4
    ToggleVisibleRole = int(Qt.ItemDataRole.UserRole) + 5
    RowVisibleRole = int(Qt.ItemDataRole.UserRole) + 6
    SelectorEnabledRole = int(Qt.ItemDataRole.UserRole) + 7
    ModuleIndexRole = int(Qt.ItemDataRole.UserRole) + 8
    ModuleNameRole = int(Qt.ItemDataRole.UserRole) + 9
    MissingRole = int(Qt.ItemDataRole.UserRole) + 10
    TooltipRole = int(Qt.ItemDataRole.UserRole) + 11
    ModuleModelRole = int(Qt.ItemDataRole.UserRole) + 12

    _ROLE_KEYS = {
        StageRole: "stage",
        ModuleTypeRole: "moduleType",
        LabelRole: "label",
        CheckedRole: "isChecked",
        ToggleVisibleRole: "toggleVisible",
        RowVisibleRole: "rowVisible",
        SelectorEnabledRole: "selectorEnabled",
        ModuleIndexRole: "moduleIndex",
        ModuleNameRole: "moduleName",
        MissingRole: "missing",
        TooltipRole: "tooltip",
        ModuleModelRole: "moduleModel",
    }

    def __init__(self, rows: Iterable[dict[str, Any]] | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self._rows = [dict(row) for row in (rows or ())]

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self) -> dict[int, bytes]:
        return {
            self.StageRole: b"stage",
            self.ModuleTypeRole: b"moduleType",
            self.LabelRole: b"label",
            self.CheckedRole: b"isChecked",
            self.ToggleVisibleRole: b"toggleVisible",
            self.RowVisibleRole: b"rowVisible",
            self.SelectorEnabledRole: b"selectorEnabled",
            self.ModuleIndexRole: b"moduleIndex",
            self.ModuleNameRole: b"moduleName",
            self.MissingRole: b"missing",
            self.TooltipRole: b"tooltip",
            self.ModuleModelRole: b"moduleModel",
        }

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return row.get("label", "")
        key = self._ROLE_KEYS.get(role)
        if key is None:
            return None
        return row.get(key)

    def update_row(self, stage: int, values: dict[str, Any]) -> None:
        for row_index, row in enumerate(self._rows):
            if row.get("stage") != stage:
                continue
            row.update(values)
            idx = self.index(row_index, 0)
            self.dataChanged.emit(idx, idx, list(self._ROLE_KEYS.keys()))
            return


# ── controller ───────────────────────────────────────────────────────


class RunPipelineController(QObject):
    """Read-only properties + slots backing ``qml/pipeline/RunPipelineDialog.qml``."""

    # Broad notification so QML bindings re-evaluate after any state change.
    stateChanged = Signal()
    # Legacy-compatible boundary signals.
    stageToggled = Signal(int, bool)
    moduleSelected = Signal(str, str)
    translateSourceChanged = Signal(str)
    translateTargetChanged = Signal(str)
    materialsRequested = Signal()
    startRequested = Signal()
    cancelRequested = Signal()
    # Real execution feedback (from the pipeline worker subprocess).
    progress = Signal(object)
    logMessage = Signal(str)
    logChanged = Signal()
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        persist: bool = True,
        page_names: Iterable[str] | None = None,
        current_page: str | None = None,
        progress_codes: Iterable[int] | None = None,
        finished_pages: Iterable[bool] | None = None,
        project_directory: str = "",
        supported_src_list: Iterable[str] | None = None,
        supported_tgt_list: Iterable[str] | None = None,
        bridge: QObject | None = None,
        copy_project: bool = False,
        worker_python: str | None = None,
        worker_script: str | None = None,
        has_existing_blocks: bool = False,
    ):
        super().__init__(parent)
        self._persist = bool(persist)
        self._directory = str(project_directory or "")
        self._page_names: list[str] = [str(name) for name in (page_names or ())]
        self._current_page = str(
            current_page if current_page is not None else (self._page_names[0] if self._page_names else "")
        )
        self._progress_codes: list[int] | None = (
            [int(code) for code in progress_codes] if progress_codes is not None else None
        )
        self._base_finished: list[bool] = [bool(value) for value in (finished_pages or ())]
        self._project_key: tuple[str, tuple[str, ...]] | None = None
        self._finished_flags: list[bool] = []

        # UI-local state (not written straight to pcfg)
        self._scope = "all"
        self._range_start = 1
        self._range_end = max(1, len(self._page_names))
        self._overwrite = False
        self._advanced_expanded = False
        self._render_after = bool(pcfg.module.render_after_pipeline)
        self._glossary_enabled = bool(pcfg.module.llm_glossary_path)
        self._last_action = ""
        self._has_existing_blocks = bool(has_existing_blocks)
        self._preflight_visible = False
        self._preflight_title = ""
        self._preflight_message = ""
        self._preflight_confirm_text = ""

        # Execution state (worker subprocess)
        self._bridge: QObject | None = bridge
        self._bridge_connected = False
        self._worker_python = worker_python
        self._worker_script = worker_script
        self._copy_project = bool(copy_project)
        self._run_state = "idle"
        self._progress_fraction = 0.0
        self._progress_text = ""
        self._current_stage = ""
        self._active_page = ""
        self._completed_pages = 0
        self._total_run_pages = 0
        self._error_message = ""
        self._log_lines: deque[str] = deque(maxlen=50)
        self._last_summary: dict[str, Any] = {}
        if self._bridge is not None:
            self._bind_bridge(self._bridge)

        # Stage state
        has_recognition = bool(pcfg.module.enable_detect or pcfg.module.enable_ocr)
        self._recognition_stages = {
            STAGE_DETECT: bool(pcfg.module.enable_detect) if has_recognition else True,
            STAGE_OCR: bool(pcfg.module.enable_ocr) if has_recognition else True,
        }
        self._stage_checked = {
            STAGE_DETECT: False,
            STAGE_OCR: False,
            STAGE_TRANSLATE: False,
            STAGE_INPAINT: False,
        }
        if pcfg.module.enable_detect or pcfg.module.enable_ocr:
            initial_task = "recognize"
        elif pcfg.module.enable_translate:
            initial_task = "translate"
        else:
            initial_task = "inpaint"
        self._task_mode = initial_task

        # Models
        self._task_model = ChoiceListModel(
            [
                _choice_row(QCoreApplication.translate("PipelineRunDialog", TASK_LABEL_SOURCES[mode]), mode)
                for mode in TASK_MODES
            ],
            parent=self,
        )
        self._module_options: dict[str, ChoiceListModel] = {}
        self._stage_module_names: dict[str, str] = {}
        for module_type in ("textdetector", "ocr", "translator", "inpainter"):
            current = str(getattr(pcfg.module, module_type) or "")
            names = _module_names(module_type)
            ordered, notes, separator_index = _module_dep_rows(module_type, names)
            if current and current not in ordered:
                ordered = ordered + [current]
            self._module_options[module_type] = ChoiceListModel(
                _module_rows(
                    module_type,
                    ordered,
                    notes=notes,
                    separator_index=separator_index,
                ),
                parent=self,
            )
            self._stage_module_names[module_type] = current

        self._source_languages = ChoiceListModel(parent=self)
        self._target_languages = ChoiceListModel(parent=self)
        self._single_block_modes = ChoiceListModel(
            [
                _choice_row(QCoreApplication.translate("RunPipelineDialog", "plain"), "plain"),
                _choice_row(QCoreApplication.translate("RunPipelineDialog", "context"), "context"),
            ],
            parent=self,
        )
        self._glossary_modes = ChoiceListModel(
            [
                _choice_row(QCoreApplication.translate("RunPipelineDialog", "Matching"), "matching"),
                _choice_row(QCoreApplication.translate("RunPipelineDialog", "All"), "all"),
            ],
            parent=self,
        )
        self._pages_model = PageListModel(parent=self)
        self._stage_model = StageListModel(
            [
                {
                    "stage": stage,
                    "moduleType": STAGE_MODULE_TYPES[stage],
                    "label": QCoreApplication.translate(
                        "PipelineRunDialog", STAGE_LABEL_SOURCES[stage]
                    ),
                    "isChecked": False,
                    "toggleVisible": stage in (STAGE_DETECT, STAGE_OCR),
                    "rowVisible": False,
                    "selectorEnabled": False,
                    "moduleIndex": 0,
                    "moduleName": "",
                    "missing": False,
                    "tooltip": "",
                    "moduleModel": self._module_options[STAGE_MODULE_TYPES[stage]],
                }
                for stage in (STAGE_DETECT, STAGE_OCR, STAGE_TRANSLATE, STAGE_INPAINT)
            ],
            parent=self,
        )

        self._apply_inpaint_class_attr(bool(pcfg.module.check_need_inpaint))
        if supported_src_list is not None or supported_tgt_list is not None:
            self.set_translator_metadata(
                pcfg.module.translate_source,
                pcfg.module.translate_target,
                supported_src_list or (),
                supported_tgt_list or (),
            )

        self._set_project_model(
            self._directory,
            self._page_names,
            self._current_page,
            self._progress_codes,
            self._base_finished,
            force_reset=True,
        )
        self._apply_task_mode(initial_task, emit_toggles=False)
        self._update_all_stage_rows()
        self._refresh_finished_pages()

    # ── helpers ───────────────────────────────────────────────

    def _save(self, deferred: bool = True) -> None:
        if not self._persist:
            return
        try:
            if deferred:
                schedule_config_save()
            else:
                save_config_now()
        except Exception as exc:
            LOGGER.error(f"QML run pipeline config save failed: {exc}")

    @Slot(result=bool)
    def flushPendingConfigSave(self) -> bool:
        return flush_config_save()

    @staticmethod
    def _apply_inpaint_class_attr(enabled: bool) -> None:
        # In a QtWidgets-free process modules.inpaint.base may not be imported.
        # When it is loaded, mirror the legacy dialog's class-attribute toggle.
        module = sys.modules.get("modules.inpaint.base")
        base_cls = getattr(module, "InpainterBase", None) if module is not None else None
        if base_cls is not None:
            try:
                base_cls.check_need_inpaint = bool(enabled)
            except Exception:
                pass

    def _allowed_stages(self, mode: str | None = None) -> set[int]:
        mode = self._task_mode if mode is None else mode
        return {
            "recognize": {STAGE_DETECT, STAGE_OCR},
            "translate": {STAGE_TRANSLATE},
            "inpaint": {STAGE_INPAINT},
            "render": set(),
        }.get(mode, set())

    def _apply_task_mode(self, mode: str, *, emit_toggles: bool = True) -> None:
        if mode not in TASK_MODES:
            return
        allowed = self._allowed_stages(mode)
        self._task_mode = mode
        old_checked = dict(self._stage_checked)
        for stage in (STAGE_DETECT, STAGE_OCR, STAGE_TRANSLATE, STAGE_INPAINT):
            if mode == "recognize" and stage in (STAGE_DETECT, STAGE_OCR):
                checked = bool(self._recognition_stages.get(stage, True))
            else:
                checked = stage in allowed
            self._stage_checked[stage] = checked
        if emit_toggles:
            for stage, checked in self._stage_checked.items():
                if old_checked.get(stage) != checked:
                    self.stageToggled.emit(stage, bool(checked))

    def _update_stage_row(self, stage: int) -> None:
        module_type = STAGE_MODULE_TYPES[stage]
        name = self._stage_module_names.get(module_type, "")
        options = self._module_options[module_type]
        choice = options.row_for_value(name) or {}
        allowed = self._allowed_stages()
        checked = bool(self._stage_checked.get(stage, False))
        self._stage_model.update_row(
            stage,
            {
                "isChecked": checked,
                "rowVisible": stage in allowed,
                "toggleVisible": stage in (STAGE_DETECT, STAGE_OCR),
                "selectorEnabled": checked,
                "moduleIndex": options.index_of_value(name),
                "moduleName": name,
                "missing": bool(choice.get("missing", False)),
                "tooltip": str(choice.get("tooltip", "")),
                "moduleModel": options,
            },
        )

    def _update_all_stage_rows(self) -> None:
        for stage in (STAGE_DETECT, STAGE_OCR, STAGE_TRANSLATE, STAGE_INPAINT):
            self._update_stage_row(stage)

    def _ensure_module_option(self, module_type: str, module_name: str) -> None:
        model = self._module_options.get(module_type)
        if model is None or not module_name:
            return
        if model.index_of_value(module_name) < 0:
            model.append_row(
                _module_rows(module_type, [module_name], separator_index=-1)[0]
            )

    def _set_project_model(
        self,
        directory: str,
        page_names: Iterable[str],
        current_page: str,
        progress_codes: Iterable[int] | None,
        finished_pages: Iterable[bool] | None,
        *,
        force_reset: bool = False,
    ) -> None:
        names = [str(name) for name in page_names]
        key = (str(directory or ""), tuple(names))
        changed = force_reset or key != self._project_key
        self._directory = key[0]
        self._page_names = names
        self._current_page = str(current_page or (names[0] if names else ""))
        if progress_codes is not None:
            self._progress_codes = [int(code) for code in progress_codes]
        elif finished_pages is not None:
            # Explicit finished flags (host post-run settlement) take
            # precedence over stale per-stage progress bits.
            self._progress_codes = None
        if finished_pages is not None:
            self._base_finished = [bool(value) for value in finished_pages]
        if changed:
            if progress_codes is None:
                self._progress_codes = None
            if finished_pages is None:
                self._base_finished = []
            self._project_key = key
            total = len(names)
            self._range_start = 1
            self._range_end = max(1, total)
            self._scope = "all"
            self._pages_model.set_pages(names, [False] * total)
        self._refresh_finished_pages()

    def _refresh_finished_pages(self) -> None:
        names = self._page_names
        if self._progress_codes is not None:
            wanted = 0
            for stage, bit in STAGE_BITS.items():
                if self._stage_checked.get(stage, False):
                    wanted |= bit
            codes = (self._progress_codes + [0] * len(names))[: len(names)]
            finished = [bool(wanted) and (code & wanted) == wanted for code in codes]
        else:
            finished = (self._base_finished + [False] * len(names))[: len(names)]
        self._finished_flags = [bool(value) for value in finished]
        self._pages_model.set_finished(self._finished_flags)

    # ── project / translator metadata API (host integration) ───

    def set_project_state(
        self,
        directory: str,
        page_names: Iterable[str],
        current_page: str,
        progress_codes: Iterable[int] | None = None,
        finished_pages: Iterable[bool] | None = None,
        has_existing_blocks: bool | None = None,
    ) -> None:
        """Refresh page list/range/progress; same semantics as PipelineRunDialog.refresh_project_state."""
        if has_existing_blocks is not None:
            self._has_existing_blocks = bool(has_existing_blocks)
        self._set_project_model(
            directory,
            page_names,
            current_page,
            progress_codes,
            finished_pages,
        )
        self.stateChanged.emit()

    def set_current_page(self, current_page: str) -> None:
        value = str(current_page or "")
        if value == self._current_page:
            return
        self._current_page = value
        self.stateChanged.emit()

    def refresh_project_state(self, project) -> None:
        """Convenience adapter for ``MainWindow.imgtrans_proj``."""
        pages_obj = getattr(project, "pages", None)
        names = list(pages_obj.keys()) if isinstance(pages_obj, dict) else list(pages_obj or ())
        info = getattr(project, "_image_info", {}) or {}
        codes = []
        for name in names:
            entry = info.get(name, {}) if isinstance(info, dict) else {}
            try:
                codes.append(int(entry.get("finish_code", 0) or 0))
            except Exception:
                codes.append(0)
        self.set_project_state(
            str(getattr(project, "directory", "") or ""),
            names,
            str(getattr(project, "current_img", "") or ""),
            progress_codes=codes,
        )

    def set_translator_metadata(
        self,
        lang_source: str,
        lang_target: str,
        supported_src_list: Iterable[str],
        supported_tgt_list: Iterable[str],
    ) -> None:
        """Populate language selectors without firing change signals (legacy API)."""
        src_list = [str(value) for value in (supported_src_list or ())]
        tgt_list = [str(value) for value in (supported_tgt_list or ())]
        self._source_languages.set_rows([_choice_row(name) for name in src_list])
        self._target_languages.set_rows([_choice_row(name) for name in tgt_list])
        changed = False
        if lang_source is not None and str(lang_source) != str(pcfg.module.translate_source):
            pcfg.module.translate_source = str(lang_source)
            changed = True
        if lang_target is not None and str(lang_target) != str(pcfg.module.translate_target):
            pcfg.module.translate_target = str(lang_target)
            changed = True
        if changed:
            self._save()
        self.stateChanged.emit()

    def page_filter(self) -> list[str] | None:
        """Selected page names, or None when the scope covers all pages."""
        total = len(self._page_names)
        if self._scope == "all":
            return None
        if self._scope == "current":
            return [self._current_page] if self._current_page in self._page_names else []
        if not total:
            return None
        start, end = self._range_start, self._range_end
        if start <= 1 and end >= total:
            return None
        return self._page_names[start - 1 : end]

    # ── read-only properties ──────────────────────────────────

    @Property("QVariant", notify=stateChanged)
    def tasks(self):
        return self._task_model

    @Property(str, notify=stateChanged)
    def taskMode(self) -> str:
        return self._task_mode

    @Property(int, notify=stateChanged)
    def taskIndex(self) -> int:
        return self._task_model.index_of_value(self._task_mode)

    @Property(str, notify=stateChanged)
    def scope(self) -> str:
        return self._scope

    @Property(bool, notify=stateChanged)
    def isRenderOnly(self) -> bool:
        return self._task_mode == "render"

    @Property("QVariant", notify=stateChanged)
    def pages(self):
        return self._pages_model

    @Property(int, notify=stateChanged)
    def pageCount(self) -> int:
        return len(self._page_names)

    @Property(int, notify=stateChanged)
    def selectedPageCount(self) -> int:
        pages = self.page_filter()
        return len(self._page_names) if pages is None else len(pages)

    @Property(str, notify=stateChanged)
    def currentPage(self) -> str:
        return self._current_page

    @Property(bool, notify=stateChanged)
    def hasPages(self) -> bool:
        return bool(self._page_names)

    @Property(int, notify=stateChanged)
    def finishedCount(self) -> int:
        return sum(1 for value in self._finished_flags if value)

    @Property(int, notify=stateChanged)
    def startPage(self) -> int:
        return self._range_start

    @Property(int, notify=stateChanged)
    def endPage(self) -> int:
        return self._range_end

    @Property(bool, notify=stateChanged)
    def canStart(self) -> bool:
        if self.isRunning:
            return False
        if not self.selectedPageCount:
            return False
        if self.isRenderOnly:
            return True
        return any(self._stage_checked.values())

    @Property("QVariant", notify=stateChanged)
    def stages(self):
        return self._stage_model

    @Property("QVariant", notify=stateChanged)
    def detectModules(self):
        return self._module_options["textdetector"]

    @Property("QVariant", notify=stateChanged)
    def ocrModules(self):
        return self._module_options["ocr"]

    @Property("QVariant", notify=stateChanged)
    def translatorModules(self):
        return self._module_options["translator"]

    @Property("QVariant", notify=stateChanged)
    def inpainterModules(self):
        return self._module_options["inpainter"]

    @Property("QVariant", notify=stateChanged)
    def sourceLanguages(self):
        return self._source_languages

    @Property("QVariant", notify=stateChanged)
    def targetLanguages(self):
        return self._target_languages

    @Property("QVariant", notify=stateChanged)
    def singleBlockModes(self):
        return self._single_block_modes

    @Property("QVariant", notify=stateChanged)
    def glossaryModes(self):
        return self._glossary_modes

    @Property(bool, notify=stateChanged)
    def hasAdvancedOptions(self) -> bool:
        if self._task_mode == "render":
            return False
        if self._task_mode == "recognize":
            return bool(self._stage_checked.get(STAGE_DETECT, False))
        if self._task_mode == "translate":
            return bool(self._stage_checked.get(STAGE_TRANSLATE, False))
        if self._task_mode == "inpaint":
            return bool(self._stage_checked.get(STAGE_INPAINT, False))
        return False

    @Property(bool, notify=stateChanged)
    def showDetectOptions(self) -> bool:
        return self._task_mode == "recognize" and bool(self._stage_checked.get(STAGE_DETECT, False))

    @Property(bool, notify=stateChanged)
    def showInpaintOptions(self) -> bool:
        return self._task_mode == "inpaint" and bool(self._stage_checked.get(STAGE_INPAINT, False))

    @Property(bool, notify=stateChanged)
    def showTranslateOptions(self) -> bool:
        return self._task_mode == "translate" and bool(self._stage_checked.get(STAGE_TRANSLATE, False))

    @Property(bool, notify=stateChanged)
    def advancedExpanded(self) -> bool:
        return self._advanced_expanded

    @Property(bool, notify=stateChanged)
    def keepExistingLines(self) -> bool:
        return bool(pcfg.module.keep_exist_textlines)

    @Property(bool, notify=stateChanged)
    def checkNeedInpaint(self) -> bool:
        return bool(pcfg.module.check_need_inpaint)

    @Property(int, notify=stateChanged)
    def singleBlockModeIndex(self) -> int:
        return max(0, self._single_block_modes.index_of_value(pcfg.module.single_blk_translate_mode))

    @Property(bool, notify=stateChanged)
    def llmTranslateContext(self) -> bool:
        return bool(pcfg.module.llm_translate_context)

    @Property(bool, notify=stateChanged)
    def llmStoryContext(self) -> bool:
        return bool(pcfg.module.llm_story_context)

    @Property(int, notify=stateChanged)
    def tokenBudget(self) -> int:
        return int(pcfg.module.llm_prior_context_token_budget)

    @Property(bool, notify=stateChanged)
    def glossaryEnabled(self) -> bool:
        return self._glossary_enabled

    @Property(str, notify=stateChanged)
    def glossaryPath(self) -> str:
        return str(pcfg.module.llm_glossary_path or "")

    @Property(str, notify=stateChanged)
    def glossaryFileName(self) -> str:
        path = self.glossaryPath
        return os.path.basename(path.replace("\\", "/")) if path else ""

    @Property(int, notify=stateChanged)
    def glossaryModeIndex(self) -> int:
        return max(0, self._glossary_modes.index_of_value(pcfg.module.llm_glossary_mode))

    @Property(bool, notify=stateChanged)
    def renderAfterPipeline(self) -> bool:
        return self._render_after

    @Property(bool, notify=stateChanged)
    def overwriteExisting(self) -> bool:
        return self._overwrite

    @Property(str, notify=stateChanged)
    def sourceLanguage(self) -> str:
        return str(pcfg.module.translate_source or "")

    @Property(str, notify=stateChanged)
    def targetLanguage(self) -> str:
        return str(pcfg.module.translate_target or "")

    @Property(int, notify=stateChanged)
    def sourceLanguageIndex(self) -> int:
        return self._source_languages.index_of_value(self.sourceLanguage)

    @Property(int, notify=stateChanged)
    def targetLanguageIndex(self) -> int:
        return self._target_languages.index_of_value(self.targetLanguage)

    @Property(str, notify=stateChanged)
    def lastAction(self) -> str:
        return self._last_action

    @Property(bool, notify=stateChanged)
    def preflightVisible(self) -> bool:
        return self._preflight_visible

    @Property(str, notify=stateChanged)
    def preflightTitle(self) -> str:
        return self._preflight_title

    @Property(str, notify=stateChanged)
    def preflightMessage(self) -> str:
        return self._preflight_message

    @Property(str, notify=stateChanged)
    def preflightConfirmText(self) -> str:
        return self._preflight_confirm_text

    # ── slots: task / scope / pages / stages / modules ────────

    @Slot(int)
    def setTaskIndex(self, index: int) -> None:
        index = int(index)
        if not (0 <= index < len(TASK_MODES)):
            return
        mode = self._task_model.value_at(index)
        if mode == self._task_mode:
            return
        self._apply_task_mode(mode)
        self._update_all_stage_rows()
        self._refresh_finished_pages()
        self.stateChanged.emit()

    @Slot(str)
    def setTaskMode(self, mode: str) -> None:
        self.setTaskIndex(self._task_model.index_of_value(mode))

    @Slot(str)
    def setScope(self, scope: str) -> None:
        if scope not in ("current", "all", "range"):
            return
        if scope == self._scope:
            return
        self._scope = scope
        self.stateChanged.emit()

    @Slot(int)
    def setStartPage(self, value: int) -> None:
        total = len(self._page_names)
        if total <= 0:
            return
        value = max(1, min(int(value), total))
        if value > self._range_end:
            self._range_end = value
        self._range_start = value
        self.stateChanged.emit()

    @Slot(int)
    def setEndPage(self, value: int) -> None:
        total = len(self._page_names)
        if total <= 0:
            return
        value = max(1, min(int(value), total))
        if value < self._range_start:
            self._range_start = value
        self._range_end = value
        self.stateChanged.emit()

    @Slot(int, int)
    def setRange(self, start: int, end: int) -> None:
        total = len(self._page_names)
        if total <= 0:
            return
        start = max(1, min(int(start), total))
        end = max(start, min(int(end), total))
        if start == self._range_start and end == self._range_end:
            return
        self._range_start = start
        self._range_end = end
        self.stateChanged.emit()

    @Slot(int, bool)
    def setStageEnabled(self, stage: int, enabled: bool) -> None:
        try:
            stage = int(stage)
        except (TypeError, ValueError):
            return
        if stage not in (STAGE_DETECT, STAGE_OCR):
            return
        if self._task_mode != "recognize":
            return
        enabled = bool(enabled)
        if self._stage_checked.get(stage) == enabled and self._recognition_stages.get(stage) == enabled:
            return
        self._recognition_stages[stage] = enabled
        self._stage_checked[stage] = enabled
        self._update_stage_row(stage)
        self._refresh_finished_pages()
        self.stageToggled.emit(stage, enabled)
        self.stateChanged.emit()

    @Slot(str, int)
    def selectModuleByIndex(self, module_type: str, index: int) -> None:
        model = self._module_options.get(module_type)
        if model is None:
            return
        name = model.value_at(int(index))
        if not name:
            return
        if name == self._stage_module_names.get(module_type):
            return
        self._stage_module_names[module_type] = name
        setattr(pcfg.module, module_type, name)
        self._update_stage_row(self._stage_to_index(module_type))
        self._save()
        self.stateChanged.emit()
        self.moduleSelected.emit(module_type, name)

    @Slot(str, str)
    def setModuleSelection(self, module_type: str, module_name: str) -> None:
        if module_type not in self._module_options or not module_name:
            return
        module_name = str(module_name)
        self._ensure_module_option(module_type, module_name)
        self._stage_module_names[module_type] = module_name
        self._update_stage_row(self._stage_to_index(module_type))
        self.stateChanged.emit()

    @Slot()
    def refreshModuleSelectorStatus(self) -> None:
        for module_type, model in self._module_options.items():
            names = [row["name"] for row in model.rows()]
            model.set_rows(_module_rows(module_type, names))
        self._update_all_stage_rows()
        self.stateChanged.emit()

    @staticmethod
    def _stage_to_index(module_type: str) -> int:
        for stage, value in STAGE_MODULE_TYPES.items():
            if value == module_type:
                return stage
        return STAGE_DETECT

    @Slot(int, result=str)
    def pageNameAt(self, index: int) -> str:
        index = int(index)
        if 0 <= index < len(self._page_names):
            return self._page_names[index]
        return ""

    # ── slots: run-time options ───────────────────────────────

    @Slot(bool)
    def setKeepExistingLines(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if bool(pcfg.module.keep_exist_textlines) == enabled:
            return
        pcfg.module.keep_exist_textlines = enabled
        self._save()
        self.stateChanged.emit()

    @Slot(bool)
    def setCheckNeedInpaint(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if bool(pcfg.module.check_need_inpaint) == enabled:
            return
        pcfg.module.check_need_inpaint = enabled
        self._apply_inpaint_class_attr(enabled)
        self._save()
        self.stateChanged.emit()

    @Slot(int)
    def setSingleBlockModeIndex(self, index: int) -> None:
        value = self._single_block_modes.value_at(int(index))
        if not value or value == str(pcfg.module.single_blk_translate_mode):
            return
        pcfg.module.single_blk_translate_mode = value
        self._save()
        self.stateChanged.emit()

    @Slot(bool)
    def setLlmTranslateContext(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if bool(pcfg.module.llm_translate_context) == enabled:
            return
        pcfg.module.llm_translate_context = enabled
        self._save()
        self.stateChanged.emit()

    @Slot(bool)
    def setLlmStoryContext(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if bool(pcfg.module.llm_story_context) == enabled:
            return
        pcfg.module.llm_story_context = enabled
        self._save()
        self.stateChanged.emit()

    @Slot(int)
    def setTokenBudget(self, value: int) -> None:
        value = max(512, min(int(value), 16384))
        if int(pcfg.module.llm_prior_context_token_budget) == value:
            return
        pcfg.module.llm_prior_context_token_budget = value
        self._save()
        self.stateChanged.emit()

    @Slot(bool)
    def setGlossaryEnabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self._glossary_enabled == enabled:
            return
        self._glossary_enabled = enabled
        self.stateChanged.emit()

    @Slot(str)
    def setGlossaryPath(self, path: str) -> None:
        value = str(path or "")
        if value.startswith("file:"):
            local = QUrl(value).toLocalFile()
            if local:
                value = local
        pcfg.module.llm_glossary_path = value
        if value:
            self._glossary_enabled = True
        self._save()
        self.stateChanged.emit()

    @Slot(int)
    def setGlossaryModeIndex(self, index: int) -> None:
        value = self._glossary_modes.value_at(int(index))
        if not value or value == str(pcfg.module.llm_glossary_mode):
            return
        pcfg.module.llm_glossary_mode = value
        self._save()
        self.stateChanged.emit()

    @Slot(bool)
    def setRenderAfterPipeline(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self._render_after == enabled:
            return
        self._render_after = enabled
        self.stateChanged.emit()

    @Slot(bool)
    def setOverwriteExisting(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self._overwrite == enabled:
            return
        self._overwrite = enabled
        self.stateChanged.emit()

    @Slot(bool)
    def setAdvancedExpanded(self, expanded: bool) -> None:
        expanded = bool(expanded)
        if self._advanced_expanded == expanded:
            return
        self._advanced_expanded = expanded
        self.stateChanged.emit()

    @Slot(int)
    def setSourceLanguageIndex(self, index: int) -> None:
        value = self._source_languages.value_at(int(index))
        if not value or value == str(pcfg.module.translate_source):
            return
        pcfg.module.translate_source = value
        self._save()
        self.stateChanged.emit()
        self.translateSourceChanged.emit(value)

    @Slot(int)
    def setTargetLanguageIndex(self, index: int) -> None:
        value = self._target_languages.value_at(int(index))
        if not value or value == str(pcfg.module.translate_target):
            return
        pcfg.module.translate_target = value
        self._save()
        self.stateChanged.emit()
        self.translateTargetChanged.emit(value)

    @Slot()
    def requestMaterials(self) -> None:
        self.materialsRequested.emit()

    # ── worker bridge (real subprocess or injected dry-run) ───

    def _bind_bridge(self, bridge: QObject) -> None:
        if self._bridge is bridge and self._bridge_connected:
            return
        if self._bridge is not None and self._bridge_connected:
            for signal_name, handler in (
                ("started", self._on_bridge_started),
                ("progress", self._on_bridge_progress),
                ("logMessage", self._on_bridge_log),
                ("finished", self._on_bridge_finished),
                ("failed", self._on_bridge_failed),
                ("cancelled", self._on_bridge_cancelled),
            ):
                signal = getattr(self._bridge, signal_name, None)
                if signal is not None:
                    try:
                        signal.disconnect(handler)
                    except Exception:
                        pass
        self._bridge = bridge
        self._bridge_connected = True
        bridge.started.connect(self._on_bridge_started)
        bridge.progress.connect(self._on_bridge_progress)
        bridge.logMessage.connect(self._on_bridge_log)
        bridge.finished.connect(self._on_bridge_finished)
        bridge.failed.connect(self._on_bridge_failed)
        if hasattr(bridge, "cancelled"):
            bridge.cancelled.connect(self._on_bridge_cancelled)

    def _ensure_bridge(self) -> QObject:
        if self._bridge is None:
            self._bind_bridge(
                PipelineBridge(
                    self,
                    python_executable=self._worker_python,
                    worker_script=self._worker_script,
                )
            )
        return self._bridge

    @Slot(QObject)
    def set_bridge(self, bridge: QObject | None) -> None:
        """Replace the execution bridge (tests / demo); None restores the real one."""
        if bridge is None:
            if self._bridge is not None and self._bridge_connected:
                for signal_name, handler in (
                    ("started", self._on_bridge_started),
                    ("progress", self._on_bridge_progress),
                    ("logMessage", self._on_bridge_log),
                    ("finished", self._on_bridge_finished),
                    ("failed", self._on_bridge_failed),
                    ("cancelled", self._on_bridge_cancelled),
                ):
                    signal = getattr(self._bridge, signal_name, None)
                    if signal is not None:
                        try:
                            signal.disconnect(handler)
                        except Exception:
                            pass
            self._bridge = None
            self._bridge_connected = False
            return
        self._bind_bridge(bridge)

    def set_bridge_object(self, bridge: QObject | None) -> None:
        self.set_bridge(bridge)

    def _build_job(self) -> PipelineJob:
        # Always serialize into an isolated config file; never save_config to
        # the real config/config.json from this path.
        snapshot = json.loads(json_dump_program_config(pcfg))
        pages = self.page_filter()
        if pages == []:
            raise PipelineStartError("No pages selected.")
        render_after = (
            bool(pcfg.module.render_after_pipeline) if self._task_mode != "render" else False
        )
        return PipelineJob(
            project_dir=self._directory,
            config_data=snapshot,
            pages=pages,
            task_mode=self._task_mode,
            overwrite=bool(self._overwrite),
            render_after_pipeline=render_after,
            copy_project=bool(self._copy_project),
        )

    def _on_bridge_started(self) -> None:
        self.stateChanged.emit()

    def _on_bridge_progress(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        kind = str(payload.get("type") or "")
        if kind == "started":
            page_count = int(payload.get("pageCount") or 0)
            if page_count > 0:
                self._total_run_pages = page_count
        elif kind == "phase":
            stage = str(payload.get("phase") or "")
            state = str(payload.get("state") or "")
            self._current_stage = stage
            page = str(payload.get("page") or "")
            if page:
                self._active_page = page
            if "fraction" in payload:
                try:
                    self._progress_fraction = max(0.0, min(1.0, float(payload["fraction"])))
                except (TypeError, ValueError):
                    pass
            self._progress_text = self._format_progress_text(payload)
            if state == "failed" and payload.get("error"):
                self._log_lines.append(str(payload["error"]))
                self.logChanged.emit()
        elif kind == "page":
            state = str(payload.get("state") or "")
            page = str(payload.get("page") or "")
            if page:
                self._active_page = page
            if "fraction" in payload:
                try:
                    self._progress_fraction = max(0.0, min(1.0, float(payload["fraction"])))
                except (TypeError, ValueError):
                    pass
            if payload.get("completed") is not None:
                try:
                    self._completed_pages = int(payload["completed"])
                except (TypeError, ValueError):
                    pass
            if self._total_run_pages <= 0 and payload.get("pageCount"):
                self._total_run_pages = int(payload["pageCount"])
            self._progress_text = self._format_progress_text(payload)
        self.progress.emit(payload)
        self.stateChanged.emit()

    def _format_progress_text(self, payload: dict[str, Any]) -> str:
        kind = str(payload.get("type") or "")
        stage = str(payload.get("phase") or "") if kind == "phase" else ""
        state = str(payload.get("state") or "")
        page = str(payload.get("page") or "")
        page_index = int(payload.get("pageIndex") or 0)
        page_count = int(payload.get("pageCount") or self._total_run_pages or 0)
        if kind == "page":
            if state in ("done", "rendered"):
                return QCoreApplication.translate("PipelineRunDialog", "Saved page result: %1").replace(
                    "%1", page or str(page_index)
                )
            if state == "skipped":
                return QCoreApplication.translate("PipelineRunDialog", "Skipped: %1").replace(
                    "%1", page or str(page_index)
                )
            if state == "failed":
                return str(payload.get("message") or page)
            if state == "saving":
                return QCoreApplication.translate("PipelineRunDialog", "Saving page result...")
            if page_index and page_count:
                return "%s (%d/%d)" % (
                    QCoreApplication.translate("RunPipelineDialog", "Run"),
                    page_index,
                    page_count,
                )
            return QCoreApplication.translate("RunPipelineDialog", "Run")
        if kind == "phase":
            label_source = {
                "prepare": "Preparing",
                "detect": "Detect text",
                "ocr": "Recognize text",
                "translate": "Translate text",
                "inpaint": "Repair images",
                "render": "Render result images",
            }.get(stage, stage)
            label = QCoreApplication.translate("PipelineRunDialog", label_source)
            if page_index and page_count:
                return "%s (%d/%d)" % (label, page_index, page_count)
            return label
        if kind == "started":
            page_count = int(payload.get("pageCount") or 0)
            return "%s · %d" % (QCoreApplication.translate("RunPipelineDialog", "Run"), page_count)
        return self._progress_text

    def _on_bridge_log(self, message: str) -> None:
        text = str(message or "")
        if not text:
            return
        self._log_lines.append(text)
        self.logChanged.emit()
        self.logMessage.emit(text)

    def _on_bridge_finished(self, summary: Any) -> None:
        if not isinstance(summary, dict):
            summary = {}
        self._last_summary = dict(summary)
        self._run_state = "succeeded"
        self._progress_fraction = 1.0
        self._error_message = ""
        self._current_stage = ""
        self._progress_text = ""
        completed = summary.get("completed")
        if isinstance(completed, list):
            self._completed_pages = len(completed)
        if summary.get("pageCount"):
            try:
                self._total_run_pages = int(summary["pageCount"])
            except (TypeError, ValueError):
                pass
        self.stateChanged.emit()
        self.finished.emit(summary)

    def _on_bridge_failed(self, message: str) -> None:
        text = str(message or "Pipeline failed.")
        self._run_state = "failed"
        self._error_message = text
        self._current_stage = ""
        self._progress_text = ""
        self._log_lines.append(text)
        self.logChanged.emit()
        self.stateChanged.emit()
        self.failed.emit(text)

    def _on_bridge_cancelled(self) -> None:
        self._run_state = "cancelled"
        self._error_message = ""
        self._current_stage = ""
        self._progress_text = ""
        self.stateChanged.emit()
        self.cancelled.emit()

    # ── read-only execution properties ────────────────────────

    @Property(str, notify=stateChanged)
    def projectDirectory(self) -> str:
        return self._directory

    @Property(str, notify=stateChanged)
    def runState(self) -> str:
        return self._run_state

    @Property(bool, notify=stateChanged)
    def isRunning(self) -> bool:
        return self._run_state in ("running", "cancelling")

    @Property(bool, notify=stateChanged)
    def canCancel(self) -> bool:
        return self.isRunning

    @Property(float, notify=stateChanged)
    def progressFraction(self) -> float:
        return float(self._progress_fraction)

    @Property(str, notify=stateChanged)
    def progressText(self) -> str:
        return self._progress_text

    @Property(str, notify=stateChanged)
    def currentStage(self) -> str:
        return self._current_stage

    @Property(str, notify=stateChanged)
    def activePage(self) -> str:
        return self._active_page

    @Property(int, notify=stateChanged)
    def completedPages(self) -> int:
        return int(self._completed_pages)

    @Property(int, notify=stateChanged)
    def runTotalPages(self) -> int:
        return int(self._total_run_pages)

    @Property(str, notify=stateChanged)
    def errorMessage(self) -> str:
        return self._error_message

    @Property(str, notify=logChanged)
    def logTail(self) -> str:
        return "\n".join(list(self._log_lines)[-8:])

    @Property(bool, notify=stateChanged)
    def copyProject(self) -> bool:
        return self._copy_project

    @Slot(str)
    def set_project_dir(self, path: str) -> None:
        """Host hook: point the next run at a project directory."""
        value = str(path or "")
        if value == self._directory:
            return
        self._directory = value
        self._project_key = (value, tuple(self._page_names))
        self.stateChanged.emit()

    @Slot(bool)
    def set_copy_project(self, enabled: bool) -> None:
        """Run against an isolated project copy (tests/smoke); default in-place."""
        enabled = bool(enabled)
        if self._copy_project == enabled:
            return
        self._copy_project = enabled
        self.stateChanged.emit()

    # ── slots: lifecycle / host boundary ──────────────────────

    @Slot()
    def syncRuntimeOptions(self) -> None:
        """Re-read options changed in settings while keeping task/scope."""
        self._render_after = bool(pcfg.module.render_after_pipeline)
        self._glossary_enabled = bool(pcfg.module.llm_glossary_path)
        self._apply_inpaint_class_attr(bool(pcfg.module.check_need_inpaint))
        for module_type in ("textdetector", "ocr", "translator", "inpainter"):
            current = str(getattr(pcfg.module, module_type) or "")
            if current:
                self._ensure_module_option(module_type, current)
                self._stage_module_names[module_type] = current
        self._update_all_stage_rows()
        self.stateChanged.emit()

    def _clear_preflight(self) -> None:
        self._preflight_visible = False
        self._preflight_title = ""
        self._preflight_message = ""
        self._preflight_confirm_text = ""

    def _build_preflight_warning(self) -> dict[str, str]:
        """Mirror MainWindow's static model/package and clear-results checks."""
        if self._task_mode == "render":
            return {}
        if self._task_mode == "recognize":
            enabled_stages = (
                (STAGE_DETECT, "textdetector", "Text Detection"),
                (STAGE_OCR, "ocr", "OCR"),
            )
        elif self._task_mode == "translate":
            enabled_stages = ((STAGE_TRANSLATE, "translator", "Translation"),)
        elif self._task_mode == "inpaint":
            enabled_stages = ((STAGE_INPAINT, "inpainter", "Inpainting"),)
        else:
            enabled_stages = ()

        missing_lines: list[str] = []
        missing_pkg_lines: list[str] = []
        for stage, module_type, label_source in enabled_stages:
            if not self._stage_checked.get(stage, False):
                continue
            module_name = str(
                self._stage_module_names.get(module_type)
                or getattr(pcfg.module, module_type, "")
                or ""
            )
            missing = _missing_model_files(module_type, module_name)
            if missing:
                label = QCoreApplication.translate("MainWindow", label_source)
                missing_lines.append(
                    "{} ({}): {}".format(label, module_name, ", ".join(missing))
                )
            missing_pkgs = _missing_module_packages(module_type, module_name)
            if missing_pkgs:
                label = QCoreApplication.translate("MainWindow", label_source)
                missing_pkg_lines.append(
                    "{} ({}): {}".format(label, module_name, ", ".join(missing_pkgs))
                )

        clear_required = (
            self._task_mode == "recognize"
            and bool(self._stage_checked.get(STAGE_DETECT, False))
            and not bool(pcfg.module.keep_exist_textlines)
            and bool(self._has_existing_blocks)
        )
        has_missing = bool(missing_lines or missing_pkg_lines)
        if not has_missing and not clear_required:
            return {}

        message_parts: list[str] = []
        if has_missing:
            title = QCoreApplication.translate("MainWindow", "Missing Model Files")
            confirm = QCoreApplication.translate("MainWindow", "Run Anyway")
            message = QCoreApplication.translate(
                "MainWindow",
                "Model files were not found for the stages below. Those stages may fail. Download them in Settings → Models → Model Files — the download runs in the background, and its progress is printed in the terminal.",
            )
            if missing_lines:
                message += "\n\n" + "\n".join(missing_lines)
            if missing_pkg_lines:
                message += "\n\n" + QCoreApplication.translate(
                    "MainWindow",
                    "These stages are missing Python packages. Picking the module installs them in the background — its progress is printed in the terminal. Restart the app once the install finishes, then run again.",
                )
                message += "\n" + "\n".join(missing_pkg_lines)
            message_parts.append(message)
        else:
            title = QCoreApplication.translate("MainWindow", "Confirmation")
            confirm = QCoreApplication.translate("MainWindow", "Run")
        if clear_required:
            message_parts.append(
                QCoreApplication.translate(
                    "MainWindow", "Run will clear previous results. Continue?"
                )
            )
        return {
            "title": title,
            "message": "\n\n".join(message_parts),
            "confirm": confirm,
        }

    @Slot()
    def confirmPreflight(self) -> None:
        if not self._preflight_visible:
            return
        self._clear_preflight()
        self.stateChanged.emit()
        self._start_now()

    @Slot()
    def cancelPreflight(self) -> None:
        if not self._preflight_visible:
            return
        self._clear_preflight()
        self.stateChanged.emit()

    @Slot()
    def start(self) -> None:
        """Commit run-time choices, emit the legacy boundary and run the worker."""
        if self.isRunning or self._preflight_visible:
            return
        if not self.canStart:
            return
        warning = self._build_preflight_warning()
        if warning:
            self._preflight_visible = True
            self._preflight_title = warning.get("title", "")
            self._preflight_message = warning.get("message", "")
            self._preflight_confirm_text = warning.get("confirm", "")
            self.stateChanged.emit()
            return
        self._start_now()

    def _start_now(self) -> None:
        if self.isRunning:
            return
        if not self.canStart:
            return
        if self._task_mode != "render":
            pcfg.module.enable_detect = bool(self._stage_checked.get(STAGE_DETECT, False))
            pcfg.module.enable_ocr = bool(self._stage_checked.get(STAGE_OCR, False))
            pcfg.module.enable_translate = bool(self._stage_checked.get(STAGE_TRANSLATE, False))
            pcfg.module.enable_inpaint = bool(self._stage_checked.get(STAGE_INPAINT, False))
            pcfg.module.update_finish_code()
            pcfg.module.render_after_pipeline = bool(self._render_after)
        self._save(deferred=False)
        self._last_action = "start"
        self._run_state = "running"
        self._error_message = ""
        self._last_summary = {}
        self._progress_fraction = 0.0
        self._progress_text = ""
        self._current_stage = ""
        self._active_page = ""
        self._completed_pages = 0
        self._total_run_pages = int(self.selectedPageCount)
        self._log_lines.clear()
        self.stateChanged.emit()
        self.startRequested.emit()
        try:
            bridge = self._ensure_bridge()
            bridge.start(self._build_job())
        except Exception as exc:  # bridge validation/start errors must surface
            self._on_bridge_failed(str(exc))

    @Slot()
    def cancel(self) -> None:
        """Cancel a running worker; when idle only emit ``cancelRequested``."""
        self._last_action = "cancel"
        if self.isRunning:
            self._run_state = "cancelling"
            self._error_message = ""
            bridge = self._bridge
            if bridge is not None and hasattr(bridge, "cancel"):
                try:
                    bridge.cancel()
                except Exception as exc:
                    LOGGER.warning(f"QML run pipeline cancel failed: {exc}")
        self.stateChanged.emit()
        self.cancelRequested.emit()

    @Slot()
    def cancelRun(self) -> None:
        """Cancel the running job without closing the dialog."""
        if not self.isRunning:
            return
        self._run_state = "cancelling"
        self._error_message = ""
        bridge = self._bridge
        if bridge is not None and hasattr(bridge, "cancel"):
            try:
                bridge.cancel()
            except Exception as exc:
                LOGGER.warning(f"QML run pipeline cancel failed: {exc}")
        self.stateChanged.emit()

    # ── snake_case aliases for the legacy MainWindow call sites ───

    def sync_runtime_options(self) -> None:
        self.syncRuntimeOptions()

    def refresh_module_selector_status(self) -> None:
        self.refreshModuleSelectorStatus()

    def set_module_selection(self, module_type: str, module_name: str) -> None:
        self.setModuleSelection(module_type, module_name)

    def is_render_only(self) -> bool:
        return self.isRenderOnly

    def cancel_run(self) -> None:
        self.cancelRun()


if __name__ == "__main__":
    # Import-boundary self check: ``python -m ui_qml.run_pipeline_controller``
    # must not pull PyQt6 / qtpy / QtWidgets into the PySide6/QML process.
    _forbidden = [
        name
        for name in ("PyQt6", "PyQt5", "PySide2", "qtpy", "PySide6.QtWidgets")
        if name in sys.modules
    ]
    if _forbidden:
        print("forbidden Qt modules imported: " + ", ".join(_forbidden), file=sys.stderr)
        raise SystemExit(1)
    print("run_pipeline_controller import OK: no PyQt6/qtpy/QtWidgets")
