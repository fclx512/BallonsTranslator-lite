"""Shared helpers for the QML settings controllers.

Pure-Python helpers only (no QtWidgets / qtpy).  Controllers wrap the real
``utils.config.pcfg`` so QML and the legacy panel keep a single source of
truth; every mutating slot writes ``pcfg`` and persists through the shared
coalescing saver unless the controller was constructed with ``persist=False``
(smoke / tests).  Screens flush pending writes on close/save points.
"""

from __future__ import annotations

from typing import Iterable

from PySide6.QtCore import (
    QAbstractListModel,
    QCoreApplication,
    QMetaMethod,
    QModelIndex,
    QObject,
    QUrl,
    Qt,
    Slot,
)

from utils.config import pcfg, save_config
from utils.logger import logger as LOGGER

from .config_persistence import (
    flush_config_save,
    save_config_now,
    schedule_config_save,
)


def translate(context: str, text: str) -> str:
    return QCoreApplication.translate(context, text)


def local_path(value: object) -> str:
    """Normalise a QML file dialog URL (or plain path) into a local path."""
    text = str(value or "")
    if text.startswith("file:"):
        return QUrl(text).toLocalFile()
    if text.startswith("qrc:"):
        return ""
    return text


def signal_has_receivers(obj: QObject, signal_name: str) -> bool:
    """Return whether a signal on ``obj`` currently has any receiver.

    Used by the settings controllers as a small, testable host boundary:
    actions that need the main window (running pipeline module, open project,
    unload live models) emit a request signal when a host is connected and
    otherwise report a clear status instead of pretending to succeed.
    """
    meta = obj.metaObject()
    # Scan from 0: PySide6 can report a bogus ``methodOffset()`` for Python
    # subclasses with many signals/slots (it pointed at only the last method
    # on PipelineController), which made every host boundary look standalone.
    for index in range(meta.methodCount()):
        method = meta.method(index)
        if method.methodType() != QMetaMethod.MethodType.Signal:
            continue
        signature = bytes(method.methodSignature()).decode("utf-8", "replace")
        if signature.split("(", 1)[0] == signal_name:
            return bool(obj.isSignalConnected(method))
    return False


class BaseSettingsController(QObject):
    """Common save/persist plumbing shared by the page controllers."""

    def __init__(self, persist: bool = True, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._persist = bool(persist)

    def _save(self, deferred: bool = True) -> None:
        """Persist settings; deferred coalesces slider/field repeats.

        Continuous edits (held stepper keys, repeated writes from the same
        gesture) are coalesced by the shared timer.  Pass ``deferred=False``
        at an explicit commit point that must hit disk first.
        """
        if not self._persist:
            return
        try:
            if deferred:
                schedule_config_save()
            else:
                save_config_now()
        except Exception as exc:  # keep QML responsive; log the failure
            LOGGER.error(f"QML settings save failed: {exc}")

    @Slot(result=bool)
    def flushPendingConfigSave(self) -> bool:
        """Write any coalesced settings immediately (window close/save)."""
        return flush_config_save()


class StringListModel(QAbstractListModel):
    """Read-only string option list with a ``modelData`` role.

    Used for dynamically generated option lists (detectors, profiles, sizes)
    so QML never receives a whole Python list property as ``model``.
    """

    ValueRole = int(Qt.ItemDataRole.UserRole) + 1

    def __init__(self, values: Iterable[str] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._values: list[str] = []
        if values:
            self._values = [str(v) for v in values]

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._values)

    def roleNames(self):
        return {self.ValueRole: b"modelData"}

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._values)):
            return None
        if role in (Qt.ItemDataRole.DisplayRole, self.ValueRole):
            return self._values[index.row()]
        return None

    def values(self) -> list[str]:
        return list(self._values)

    def set_values(self, values: Iterable[str]) -> None:
        new_values = [str(v) for v in values]
        if new_values == self._values:
            return
        self.beginResetModel()
        self._values = new_values
        self.endResetModel()

    def index_of(self, value: str) -> int:
        try:
            return self._values.index(str(value))
        except ValueError:
            return 0

    @Slot(int, result=str)
    def textAt(self, index: int) -> str:
        if 0 <= index < len(self._values):
            return self._values[index]
        return ""


__all__ = [
    "BaseSettingsController",
    "StringListModel",
    "flush_config_save",
    "local_path",
    "pcfg",
    "save_config",
    "save_config_now",
    "schedule_config_save",
    "signal_has_receivers",
    "translate",
]

_LAZY_REGISTRY_READY = False


def ensure_lazy_registry() -> None:
    """Populate module registries from AST metadata (no heavy imports)."""
    global _LAZY_REGISTRY_READY
    if _LAZY_REGISTRY_READY:
        return
    _LAZY_REGISTRY_READY = True
    try:
        from utils.lazy_registry import init_lazy_module_registries

        init_lazy_module_registries()
        _register_base_module_specs()
    except Exception as exc:  # keep UI usable with empty option lists
        LOGGER.warning(f"Lazy module registry scan failed: {exc}")


def _register_base_module_specs() -> None:
    """Add the two modules registered inside ``base.py`` files.

    ``utils.lazy_registry`` only scans ``trans_*.py`` / ``inpaint_*.py`` etc.;
    ``TransNone`` and ``lama_large_512px`` live in the package base modules
    (which import torch/PyQt at runtime, so they are represented by a lazy
    ``ModuleSpec`` here).  Without them the Pipeline dropdown would silently
    drop the default ``None`` translator and ``lama_large_512px`` inpainter.
    """
    from utils.registries import INPAINTERS, TRANSLATORS
    from utils.registry import ModuleSpec

    if "None" not in TRANSLATORS.module_dict:
        TRANSLATORS.register_lazy_module(
            ModuleSpec(
                key="None",
                import_path="modules.translators.base",
                class_name="TransNone",
                module_type="translator",
                params={"description": "Return existing translation"},
            )
        )
    if "lama_large_512px" not in INPAINTERS.module_dict:
        INPAINTERS.register_lazy_module(
            ModuleSpec(
                key="lama_large_512px",
                import_path="modules.inpaint.base",
                class_name="LamaLarge",
                module_type="inpainter",
                params={
                    "inpaint_size": {
                        "type": "selector",
                        "options": [512, 768, 1024, 1536, 2048],
                        "value": 1536,
                        "description": "Maximum image dimension for inpainting (larger images are resized)",
                    },
                    "device": {
                        "type": "selector",
                        "options": ["cpu"],
                        "value": "cpu",
                    },
                    "precision": {
                        "type": "selector",
                        "options": ["fp32", "bf16"],
                        "value": "fp32",
                        "description": "Model precision (bf16 is faster on supported GPUs, fp32 is more compatible)",
                    },
                },
                download_file_list=[
                    {
                        "url": "https://huggingface.co/dreMaz/AnimeMangaInpainting/resolve/main/lama_large_512px.ckpt",
                        "sha256_pre_calculated": "11d30fbb3000fb2eceae318b75d9ced9229d99ae990a7f8b3ac35c8d31f2c935",
                        "files": "data/models/lama_large_512px.ckpt",
                    }
                ],
                requires_packages=["torch"],
            )
        )


def module_registry(stage: str):
    ensure_lazy_registry()
    from utils.registries import MODULETYPE_TO_REGISTRIES

    return MODULETYPE_TO_REGISTRIES.get(stage)


def module_dependency_notes(registry) -> dict[str, str | None]:
    """Mirror legacy ui/module_manager.py::_build_dep_notes for combo grouping."""
    notes: dict[str, str | None] = {}
    if registry is None:
        return notes
    for name in registry.module_dict:
        spec = registry.get(name)
        parts: list[str] = []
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
                pkg_name = (
                    str(pkg)
                    .split(">")[0]
                    .split("<")[0]
                    .split("=")[0]
                    .split("[")[0]
                    .strip()
                )
                if pkg_name:
                    parts.append(pkg_name)
        n_models = 0
        for entry in getattr(spec, "download_file_list", None) or []:
            raw = entry.get("files") or []
            if isinstance(raw, str):
                raw = [raw]
            n_models += len(raw)
        if n_models:
            parts.append(f"{n_models} model file" + ("s" if n_models > 1 else ""))
        notes[name] = ", ".join(parts) if parts else None
    return notes


def module_option_groups(keys, notes: dict[str, str | None]):
    """Split keys into legacy skip / normal / needs-deps groups."""
    keys = [str(key) for key in keys]
    skip = [key for key in keys if key.lower().startswith("none")]
    rest = [key for key in keys if key not in skip]
    normal = [key for key in rest if not notes.get(key)]
    dep = [key for key in rest if notes.get(key)]
    return skip, normal, dep


def module_separator_index(keys, notes: dict[str, str | None]) -> int:
    """Index of the first post-separator item (-1 when there is no remainder)."""
    keys = [str(key) for key in keys]
    skip, normal, dep = module_option_groups(keys, notes)
    if not (normal or dep):
        return -1
    return len(skip)
