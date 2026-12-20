"""QML controller for Settings -> Models (loading, memory, network, files)."""

from __future__ import annotations

import hashlib
import importlib.metadata as importlib_metadata
import importlib.util
import os
import os.path as osp
import re
import shutil
import tempfile
import threading
import time
import zipfile
from typing import Optional

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QCoreApplication,
    QModelIndex,
    QThread,
    QUrl,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import QDesktopServices

from utils import model_files
from utils.config import pcfg
from utils.mirror import maybe_mirror_url, patch_hf_env

from .settings_common import BaseSettingsController, ensure_lazy_registry, translate

_NET_PRESETS_UPDATES = ("", "https://gitclone.com")
_NET_PRESETS_PACKAGES = (
    "",
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://mirrors.aliyun.com/pypi/simple/",
    "https://pypi.mirrors.ustc.edu.cn/simple/",
)

_STAGE_LABELS = {
    "textdetector": "Text Detection",
    "ocr": "OCR",
    "translator": "Translation",
    "inpainter": "Inpainting",
}

_NO_DOWNLOAD_LIST_KEYS = frozenset(
    {"none", "none_ocr", "None", "llm_ocr", "LLMInpaint",
     "LLM_API_Translator", "LLM_Agent_Translator"}
)
_PACKAGE_STAGE_ORDER = ("textdetector", "ocr", "translator", "inpainter")


def _entry_lists(entry: dict):
    files = entry.get("files") or []
    if isinstance(files, str):
        files = [files]
    save_files = entry.get("save_files") or files
    if isinstance(save_files, str):
        save_files = [save_files]
    sha = entry.get("sha256_pre_calculated")
    if sha is None:
        sha = [None] * len(files)
    elif isinstance(sha, str):
        sha = [sha]
    return list(files), list(save_files), list(sha)


def _abs_path(path: str) -> str:
    if osp.isabs(path):
        return osp.normpath(path)
    return osp.normpath(osp.join(model_files.shared.PROGRAM_PATH, path))


def _missing_packages(pkgs) -> list[str]:
    missing = []
    for req_str in pkgs or []:
        match = re.match(r"\s*([A-Za-z0-9_.\-]+)", str(req_str))
        if not match:
            continue
        name = match.group(1)
        try:
            importlib_metadata.distribution(name)
            continue
        except importlib_metadata.PackageNotFoundError:
            pass
        if name.lower() == "onnxruntime":
            try:
                importlib_metadata.distribution("onnxruntime-gpu")
                continue
            except importlib_metadata.PackageNotFoundError:
                pass
        missing.append(str(req_str))
    return missing


def _accelerator_available() -> bool:
    # Conservative probe for the standalone QML venv (no torch import here):
    # treat torch being absent as CPU-only.
    try:
        return importlib.util.find_spec("torch") is not None
    except Exception:
        return False


def _module_info(stage: str, key: str, spec) -> Optional[dict]:
    if key in _NO_DOWNLOAD_LIST_KEYS:
        return None
    dfl = getattr(spec, "download_file_list", None) or []
    if not dfl:
        return None
    model_package = getattr(spec, "model_package", None)
    display_name = key
    size_hint = None
    if isinstance(model_package, dict):
        display_name = model_package.get("name") or key
        size_hint = model_package.get("size_hint")
    missing = model_files.missing_declared_files(dfl)
    # Mirror modules/__init__.py special cases for wildcard ysgyolo weights.
    if key in ("ysgyolo", "ysg_ctd"):
        model_dir = osp.join(model_files.shared.PROGRAM_PATH, "data", "models")
        present = osp.isdir(model_dir) and any(
            name.startswith(("ysgyolo", "ultralyticsyolo"))
            for name in os.listdir(model_dir)
        )
        if key == "ysgyolo":
            missing = [] if present else ["data/models/ysgyolo_*.pt"]
        elif present:
            missing = [
                p for p in missing
                if not osp.basename(p).startswith(
                    ("ysgyolo", "ultralyticsyolo")
                )
            ]
    return {
        "module_type": stage,
        "key": key,
        "display_name": display_name,
        "package_dir": model_files.package_dir_of(model_package, dfl),
        "size_hint": size_hint,
        "size_bytes": model_files.package_size_bytes(model_package, dfl),
        "missing": missing,
        "files": model_files.declared_save_files(dfl),
        "missing_packages": _missing_packages(
            getattr(spec, "requires_packages", None)
            or getattr(spec, "dependencies", None)
            or []
        ),
        "requires_gpu": bool(getattr(spec, "requires_gpu", False)),
        "download_file_list": dfl,
    }


def _collect_packages() -> list[dict]:
    ensure_lazy_registry()
    from utils.registries import MODULETYPE_TO_REGISTRIES

    packages: list[dict] = []
    for stage in _PACKAGE_STAGE_ORDER:
        registry = MODULETYPE_TO_REGISTRIES.get(stage)
        if registry is None:
            continue
        for key, spec in registry.module_dict.items():
            info = _module_info(stage, key, spec)
            if info is not None:
                packages.append(info)
    return packages


class ModelFilesModel(QAbstractListModel):
    KeyRole = int(Qt.ItemDataRole.UserRole) + 1
    StageRole = int(Qt.ItemDataRole.UserRole) + 2
    DisplayNameRole = int(Qt.ItemDataRole.UserRole) + 3
    MetaRole = int(Qt.ItemDataRole.UserRole) + 4
    BadgeRole = int(Qt.ItemDataRole.UserRole) + 5
    ToneRole = int(Qt.ItemDataRole.UserRole) + 6
    CheckedRole = int(Qt.ItemDataRole.UserRole) + 7
    TooltipRole = int(Qt.ItemDataRole.UserRole) + 8

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {
            self.KeyRole: b"key",
            self.StageRole: b"stage",
            self.DisplayNameRole: b"displayName",
            self.MetaRole: b"meta",
            self.BadgeRole: b"badge",
            self.ToneRole: b"tone",
            self.CheckedRole: b"checked",
            self.TooltipRole: b"tooltip",
        }

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        return row.get(self._role_key(role))

    def _role_key(self, role):
        return {
            self.KeyRole: "key",
            self.StageRole: "stage",
            self.DisplayNameRole: "displayName",
            self.MetaRole: "meta",
            self.BadgeRole: "badge",
            self.ToneRole: "tone",
            self.CheckedRole: "checked",
            self.TooltipRole: "tooltip",
        }.get(role)

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = [dict(r) for r in rows]
        self.endResetModel()

    def update_row(self, row_index: int, values: dict) -> None:
        if not (0 <= row_index < len(self._rows)):
            return
        self._rows[row_index].update(values)
        idx = self.index(row_index, 0)
        self.dataChanged.emit(idx, idx, [])

    def row_values(self, row_index: int) -> dict:
        return dict(self._rows[row_index]) if 0 <= row_index < len(self._rows) else {}


class _ModelDownloadWorker(QThread):
    status = Signal(str, str, str)
    progress = Signal(str, str, int, int)
    done = Signal(str, str, bool, bool)  # stage, key, success, cancelled

    def __init__(
        self,
        info: dict,
        cancel_event: threading.Event,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.info = dict(info)
        self.cancel_event = cancel_event

    def _log_status(self, text: str) -> None:
        self.status.emit(
            self.info["module_type"], self.info["key"], text
        )

    def _download_one(self, url: str, save_path: str, sha: Optional[str]) -> bool:
        if self.cancel_event.is_set():
            return False
        save_path = _abs_path(save_path)
        os.makedirs(osp.dirname(save_path), exist_ok=True)
        if osp.exists(save_path):
            if not sha or _sha256(save_path) == str(sha).lower():
                return True
        try:
            import requests
        except ImportError:
            return False
        mirror_url = maybe_mirror_url(
            url,
            hf_endpoint=str(getattr(pcfg.mirror, "hf_endpoint", "") or ""),
            github_mirror=str(getattr(pcfg.mirror, "github_mirror", "") or ""),
        )
        tmp = save_path + ".part"
        try:
            with requests.get(mirror_url, stream=True, timeout=30) as resp:
                resp.raise_for_status()
                with open(tmp, "wb") as handle:
                    for chunk in resp.iter_content(chunk_size=128 * 1024):
                        if self.cancel_event.is_set():
                            raise RuntimeError("cancelled")
                        if chunk:
                            handle.write(chunk)
            if sha and _sha256(tmp) != str(sha).lower():
                raise RuntimeError("sha256 mismatch")
            os.replace(tmp, save_path)
            return True
        except Exception:
            try:
                if osp.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            return False

    def run(self) -> None:
        entries = list(self.info.get("download_file_list") or [])
        total = len(entries)
        cancelled = False
        success = True
        try:
            for index, entry in enumerate(entries, start=1):
                if self.cancel_event.is_set():
                    cancelled = True
                    success = False
                    break
                files, save_files, hashes = _entry_lists(entry)
                url = str(entry.get("url", ""))
                concat = int(entry.get("concatenate_url_filename", 0) or 0)
                self._log_status(
                    translate("model_downloads", "Downloading model files (%1/%2)…")
                    .replace("%1", str(index))
                    .replace("%2", str(total))
                )
                archived = entry.get("archived_files")
                if archived:
                    if not self._handle_archive(
                        url, concat, archived, files, save_files, hashes,
                        entry.get("archive_sha256_pre_calculated"),
                    ):
                        success = False
                        break
                else:
                    for i, (file, savep) in enumerate(zip(files, save_files)):
                        if self.cancel_event.is_set():
                            cancelled = True
                            success = False
                            break
                        if concat == 1:
                            download_url = url + file
                        elif concat == 2:
                            download_url = url + osp.basename(file)
                        else:
                            download_url = url
                        sha = hashes[i] if i < len(hashes) else None
                        if not self._download_one(
                            download_url, savep, sha
                        ):
                            success = False
                            break
                    if not success:
                        break
                self.progress.emit(
                    self.info["module_type"], self.info["key"], index, total
                )
        finally:
            self.done.emit(
                self.info["module_type"], self.info["key"], success, cancelled
            )

    def _handle_archive(
        self, url, concat, archived, files, save_files, hashes, archive_sha
    ) -> bool:
        if isinstance(archived, str):
            archived = [archived]
        if not archived:
            return False
        archive_name = str(archived[0])
        if concat == 1:
            archive_url = url + archive_name
        elif concat == 2:
            archive_url = url + osp.basename(archive_name)
        else:
            archive_url = url
        with tempfile.TemporaryDirectory(prefix="btl_qml_dl_") as tmpdir:
            archive_path = osp.join(tmpdir, archive_name)
            if not self._download_one(archive_url, archive_path, archive_sha):
                return False
            try:
                with zipfile.ZipFile(archive_path) as zf:
                    names = zf.namelist()
                    for i, (file, savep) in enumerate(zip(files, save_files)):
                        member = file if file in names else None
                        if member is None:
                            base = osp.basename(file)
                            member = next(
                                (n for n in names if osp.basename(n) == base),
                                None,
                            )
                        if member is None:
                            return False
                        target = _abs_path(savep)
                        os.makedirs(osp.dirname(target), exist_ok=True)
                        with zf.open(member) as src, open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        sha = hashes[i] if i < len(hashes) else None
                        if sha and _sha256(target) != str(sha).lower():
                            return False
            except Exception:
                return False
        return True


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


class ModelsController(BaseSettingsController):
    loadModelOnDemandChanged = Signal()
    emptyRuncacheChanged = Signal()
    operationStatusChanged = Signal()
    filesChanged = Signal()
    actionsChanged = Signal()

    # Network dialog state
    networkGithubPresetChanged = Signal()
    networkPipPresetChanged = Signal()
    networkGithubCustomChanged = Signal()
    networkPipCustomChanged = Signal()
    networkPipExtraChanged = Signal()
    networkHfEndpointChanged = Signal()
    networkAdvancedChanged = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)
        self._operation_status = ""
        self._files_model = ModelFilesModel(self)
        self._packages: list[dict] = []
        self._checked: set[tuple[str, str]] = set()
        self._tasks: dict[tuple[str, str], _ModelDownloadWorker] = {}
        self._task_cancel: dict[tuple[str, str], threading.Event] = {}
        self._delete_targets: list[tuple[dict, list[str]]] = []
        self._delete_files: list[str] = []
        self._delete_text = ""

        self._net_github_preset = 0
        self._net_pip_preset = 0
        self._net_github_custom = ""
        self._net_pip_custom = ""
        self._net_extra = ""
        self._net_hf = ""
        self._net_advanced = False
        self.refreshFiles()

    # ── Model Loading ───────────────────────────────────────

    @Property(bool, notify=loadModelOnDemandChanged)
    def loadModelOnDemand(self) -> bool:
        return bool(pcfg.module.load_model_on_demand)

    @Slot(bool)
    def setLoadModelOnDemand(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.module.load_model_on_demand):
            return
        pcfg.module.load_model_on_demand = enabled
        self.loadModelOnDemandChanged.emit()
        self._save()

    @Property(bool, notify=emptyRuncacheChanged)
    def emptyRuncache(self) -> bool:
        return bool(pcfg.module.empty_runcache)

    @Slot(bool)
    def setEmptyRuncache(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.module.empty_runcache):
            return
        pcfg.module.empty_runcache = enabled
        self.emptyRuncacheChanged.emit()
        self._save()

    # ── Management ──────────────────────────────────────────

    @Property(str, notify=operationStatusChanged)
    def operationStatus(self) -> str:
        return self._operation_status

    def _set_status(self, text: str) -> None:
        text = str(text or "")
        if text == self._operation_status:
            return
        self._operation_status = text
        self.operationStatusChanged.emit()

    @Slot()
    def unloadAllModels(self) -> None:
        # Legacy emits unload_models to MainWindow / ModuleManager.  The
        # standalone Settings window owns no pipeline modules.
        self._set_status(
            translate(
                "ConfigPanel",
                "No pipeline modules are loaded in the standalone settings window.",
            )
        )

    @Slot()
    def releaseMemory(self) -> None:
        from utils import memory_release

        report = memory_release.release_memory(None)
        before = str(int(round(report.before_mb)))
        after = str(int(round(report.after_mb)))
        if report.working_set_returned:
            text = translate(
                "ConfigPanel", "Working set returned to the system (%1 MB → %2 MB)."
            ).replace("%1", before).replace("%2", after)
        else:
            text = translate(
                "ConfigPanel",
                "The working set could not be returned (%1 MB → %2 MB).",
            ).replace("%1", before).replace("%2", after)
        self._set_status(text)

    # ── Network & Mirror Settings ───────────────────────────

    @Property(int, notify=networkGithubPresetChanged)
    def networkGithubPreset(self) -> int:
        return self._net_github_preset

    @Slot(int)
    def setNetworkGithubPreset(self, index: int) -> None:
        index = max(0, min(2, int(index)))
        if index == self._net_github_preset:
            return
        self._net_github_preset = index
        self.networkGithubPresetChanged.emit()

    @Property(int, notify=networkPipPresetChanged)
    def networkPipPreset(self) -> int:
        return self._net_pip_preset

    @Slot(int)
    def setNetworkPipPreset(self, index: int) -> None:
        index = max(0, min(4, int(index)))
        if index == self._net_pip_preset:
            return
        self._net_pip_preset = index
        self.networkPipPresetChanged.emit()

    @Property(str, notify=networkGithubCustomChanged)
    def networkGithubCustom(self) -> str:
        return self._net_github_custom

    @Slot(str)
    def setNetworkGithubCustom(self, text: str) -> None:
        text = str(text or "")
        if text == self._net_github_custom:
            return
        self._net_github_custom = text
        self.networkGithubCustomChanged.emit()

    @Property(str, notify=networkPipCustomChanged)
    def networkPipCustom(self) -> str:
        return self._net_pip_custom

    @Slot(str)
    def setNetworkPipCustom(self, text: str) -> None:
        text = str(text or "")
        if text == self._net_pip_custom:
            return
        self._net_pip_custom = text
        self.networkPipCustomChanged.emit()

    @Property(str, notify=networkPipExtraChanged)
    def networkPipExtra(self) -> str:
        return self._net_extra

    @Slot(str)
    def setNetworkPipExtra(self, text: str) -> None:
        text = str(text or "")
        if text == self._net_extra:
            return
        self._net_extra = text
        self.networkPipExtraChanged.emit()

    @Property(str, notify=networkHfEndpointChanged)
    def networkHfEndpoint(self) -> str:
        return self._net_hf

    @Slot(str)
    def setNetworkHfEndpoint(self, text: str) -> None:
        text = str(text or "")
        if text == self._net_hf:
            return
        self._net_hf = text
        self.networkHfEndpointChanged.emit()

    @Property(bool, notify=networkAdvancedChanged)
    def networkAdvanced(self) -> bool:
        return self._net_advanced

    @Slot(bool)
    def setNetworkAdvanced(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._net_advanced:
            return
        self._net_advanced = enabled
        self.networkAdvancedChanged.emit()

    def _set_source_row(self, url: str, presets: tuple[str, ...], custom_attr, preset_attr, custom_sig, preset_sig) -> None:
        if url in presets:
            setattr(self, preset_attr, presets.index(url))
            setattr(self, custom_attr, "")
            preset_sig.emit()
            custom_sig.emit()
        else:
            setattr(self, preset_attr, len(presets))
            setattr(self, custom_attr, url)
            preset_sig.emit()
            custom_sig.emit()

    @Slot()
    def prepareNetworkDialog(self) -> None:
        mirror = pcfg.mirror
        self._set_source_row(
            str(mirror.github_mirror or ""),
            _NET_PRESETS_UPDATES,
            "_net_github_custom",
            "_net_github_preset",
            self.networkGithubCustomChanged,
            self.networkGithubPresetChanged,
        )
        self._set_source_row(
            str(mirror.pip_index_url or ""),
            _NET_PRESETS_PACKAGES,
            "_net_pip_custom",
            "_net_pip_preset",
            self.networkPipCustomChanged,
            self.networkPipPresetChanged,
        )
        self._net_extra = str(mirror.pip_extra_index_url or "")
        self._net_hf = str(mirror.hf_endpoint or "")
        self._net_advanced = bool(self._net_extra or self._net_hf)
        self.networkPipExtraChanged.emit()
        self.networkHfEndpointChanged.emit()
        self.networkAdvancedChanged.emit()

    def _github_value(self) -> str:
        if self._net_github_preset < len(_NET_PRESETS_UPDATES):
            return _NET_PRESETS_UPDATES[self._net_github_preset]
        return self._net_github_custom.strip()

    def _pip_value(self) -> str:
        if self._net_pip_preset < len(_NET_PRESETS_PACKAGES):
            return _NET_PRESETS_PACKAGES[self._net_pip_preset]
        return self._net_pip_custom.strip()

    @Slot()
    def resetNetworkDefaults(self) -> None:
        self._net_github_preset = 0
        self._net_pip_preset = 0
        self._net_github_custom = ""
        self._net_pip_custom = ""
        self._net_extra = ""
        self._net_hf = ""
        self._net_advanced = False
        for sig in (
            self.networkGithubPresetChanged,
            self.networkPipPresetChanged,
            self.networkGithubCustomChanged,
            self.networkPipCustomChanged,
            self.networkPipExtraChanged,
            self.networkHfEndpointChanged,
            self.networkAdvancedChanged,
        ):
            sig.emit()

    @Slot()
    def quickSetupChina(self) -> None:
        self._net_github_preset = 1
        self._net_pip_preset = 1
        self._net_github_custom = ""
        self._net_pip_custom = ""
        self._net_extra = ""
        self._net_hf = "https://hf-mirror.com"
        self._net_advanced = True
        for sig in (
            self.networkGithubPresetChanged,
            self.networkPipPresetChanged,
            self.networkGithubCustomChanged,
            self.networkPipCustomChanged,
            self.networkPipExtraChanged,
            self.networkHfEndpointChanged,
            self.networkAdvancedChanged,
        ):
            sig.emit()

    @Slot()
    def saveNetworkSettings(self) -> None:
        mirror = pcfg.mirror
        mirror.github_mirror = self._github_value()
        mirror.pip_index_url = self._pip_value()
        mirror.pip_extra_index_url = (
            self._net_extra.strip() if self._net_advanced else ""
        )
        mirror.hf_endpoint = self._net_hf.strip() if self._net_advanced else ""
        if mirror.pip_index_url:
            os.environ["INDEX_URL"] = mirror.pip_index_url
        else:
            os.environ.pop("INDEX_URL", None)
        if mirror.pip_extra_index_url:
            os.environ["UV_EXTRA_INDEX_URL"] = mirror.pip_extra_index_url
        else:
            os.environ.pop("UV_EXTRA_INDEX_URL", None)
        if mirror.github_mirror:
            os.environ["GITHUB_MIRROR"] = mirror.github_mirror
        else:
            os.environ.pop("GITHUB_MIRROR", None)
        patch_hf_env(mirror.hf_endpoint)
        self._save()
        self._set_status(
            translate("ConfigPanel", "Network settings saved.")
        )

    # ── Model Files ─────────────────────────────────────────

    @Property("QVariant", constant=True)
    def filesModel(self):
        return self._files_model

    @Property(str, notify=filesChanged)
    def filesStatus(self) -> str:
        total = sum(int(info.get("size_bytes", 0)) for info in self._packages)
        selected = len(self._checked)
        text = translate(
            "ModelFilesSection", "%1 model(s) · %2 selected · %3 on disk"
        )
        return (
            text.replace("%1", str(len(self._packages)))
            .replace("%2", str(selected))
            .replace("%3", model_files.format_size(total))
        )

    @Property(bool, notify=actionsChanged)
    def canDownload(self) -> bool:
        return any(
            self._ident(info) in self._checked
            and (
                info["missing"]
                or info["missing_packages"]
            )
            and not self._is_running(info)
            for info in self._packages
        )

    @Property(bool, notify=actionsChanged)
    def canCancel(self) -> bool:
        return any(
            self._is_running(info)
            for info in self._packages
            if self._ident(info) in self._checked
        )

    @Property(bool, notify=actionsChanged)
    def canDelete(self) -> bool:
        return any(
            self._ident(info) in self._checked
            and self._files_on_disk(info)
            for info in self._packages
        )

    @Property(bool, notify=actionsChanged)
    def canOpenFolder(self) -> bool:
        return self._selected_infos().__len__() == 1

    @Property(str, notify=filesChanged)
    def deleteConfirmTitle(self) -> str:
        return translate("ModelFilesSection", "Delete model files")

    @Property(str, notify=filesChanged)
    def deleteConfirmText(self) -> str:
        return self._delete_text

    @staticmethod
    def _ident(info: dict) -> tuple[str, str]:
        return (info["module_type"], info["key"])

    def _selected_infos(self) -> list[dict]:
        return [info for info in self._packages if self._ident(info) in self._checked]

    def _files_on_disk(self, info: dict) -> list[str]:
        found = []
        program_path = model_files.shared.PROGRAM_PATH
        for path in info["files"]:
            full = path if osp.isabs(path) else osp.join(program_path, path)
            if osp.exists(full):
                found.append(path)
        return found

    def _is_running(self, info: dict) -> bool:
        return self._ident(info) in self._tasks

    def _gpu_blocked(self, info: dict) -> bool:
        return bool(info.get("requires_gpu")) and not _accelerator_available()

    def _row_dict(self, info: dict) -> dict:
        ident = self._ident(info)
        if self._is_running(info):
            badge = translate("ModelFilesSection", "Downloading…")
            tone = "accent"
        elif self._gpu_blocked(info):
            badge = translate("ModelFilesSection", "Needs GPU")
            tone = "warning"
        elif info["missing"]:
            badge = translate(
                "ModelFilesSection", "Missing %1"
            ).replace("%1", str(len(info["missing"])))
            tone = "warning"
        elif info["missing_packages"]:
            badge = translate("ModelFilesSection", "Missing package")
            tone = "warning"
        else:
            badge = translate("ModelFilesSection", "Ready")
            tone = "muted"
        meta = " · ".join(
            [
                translate("ModelFilesSection", _STAGE_LABELS.get(info["module_type"], info["module_type"])),
                info["key"],
                translate("ModelFilesSection", "%1 files").replace(
                    "%1", str(len(info["files"]))
                ),
                self._size_text(info),
            ]
        )
        return {
            "key": info["key"],
            "stage": info["module_type"],
            "displayName": info["display_name"],
            "meta": meta,
            "badge": badge,
            "tone": tone,
            "checked": ident in self._checked,
            "tooltip": self._tooltip_of(info),
        }

    def _size_text(self, info: dict) -> str:
        if info["size_bytes"] > 0:
            return model_files.format_size(info["size_bytes"])
        if info["size_hint"]:
            return translate("ModelFilesSection", "about %1").replace(
                "%1", str(info["size_hint"])
            )
        return "—"

    def _tooltip_of(self, info: dict) -> str:
        lines = [
            translate("ModelFilesSection", "Registered module: %1").replace(
                "%1", info["key"]
            )
        ]
        if info.get("package_dir"):
            lines.append(info["package_dir"])
        shown = list(info["files"])[:8]
        lines.extend(shown)
        if len(info["files"]) > len(shown):
            lines.append(
                translate(
                    "ModelFilesSection", "… and %1 more files"
                ).replace("%1", str(len(info["files"]) - len(shown)))
            )
        return "\n".join(lines)

    @Slot()
    def refreshFiles(self) -> None:
        self._packages = _collect_packages()
        self._files_model.set_rows(
            [self._row_dict(info) for info in self._packages]
        )
        self.filesChanged.emit()
        self.actionsChanged.emit()

    @Slot(str, str, bool)
    def setFileChecked(self, stage: str, key: str, checked: bool) -> None:
        ident = (str(stage), str(key))
        if checked:
            self._checked.add(ident)
        else:
            self._checked.discard(ident)
        for i, info in enumerate(self._packages):
            if self._ident(info) == ident:
                self._files_model.update_row(
                    i, self._row_dict(info)
                )
                break
        self.filesChanged.emit()
        self.actionsChanged.emit()

    @Slot()
    def downloadSelected(self) -> None:
        blocked = []
        for info in self._selected_infos():
            if self._gpu_blocked(info):
                blocked.append(info["display_name"])
                continue
            if self._is_running(info):
                continue
            if not info["missing"] and not info["missing_packages"]:
                continue
            self._start_download(info)
        if blocked:
            self._set_status(
                translate(
                    "ModelFilesSection",
                    "Download refused: a GPU is required for %1.",
                ).replace("%1", ", ".join(blocked))
            )
        self._refresh_row_badges()
        self.actionsChanged.emit()

    def _start_download(self, info: dict) -> None:
        ident = self._ident(info)
        cancel_event = threading.Event()
        worker = _ModelDownloadWorker(info, cancel_event, self)
        worker.status.connect(self._on_task_status)
        worker.progress.connect(self._on_task_progress)
        worker.done.connect(self._on_task_done)
        self._tasks[ident] = worker
        self._task_cancel[ident] = cancel_event
        self._refresh_row_badges()
        worker.start()

    @Slot(str, str, str)
    def _on_task_status(self, stage: str, key: str, text: str) -> None:
        self._set_status(f"{key}: {text}")

    @Slot(str, str, int, int)
    def _on_task_progress(self, stage: str, key: str, done: int, total: int) -> None:
        ident = (stage, key)
        for i, info in enumerate(self._packages):
            if self._ident(info) == ident:
                percent = int(done * 100 / total) if total else 0
                self._files_model.update_row(
                    i, {"badge": f"{percent}%", "tone": "accent"}
                )
                break

    @Slot(str, str, bool, bool)
    def _on_task_done(
        self, stage: str, key: str, success: bool, cancelled: bool
    ) -> None:
        ident = (stage, key)
        worker = self._tasks.pop(ident, None)
        self._task_cancel.pop(ident, None)
        if worker is not None:
            worker.deleteLater()
        if not success and not cancelled:
            self._set_status(
                translate(
                    "ModelFilesSection",
                    "Model download failed for %1. Check the terminal log.",
                ).replace("%1", key)
            )
        self.refreshFiles()

    @Slot()
    def cancelSelected(self) -> None:
        for info in self._selected_infos():
            ident = self._ident(info)
            event = self._task_cancel.get(ident)
            if event is not None:
                event.set()
        self.actionsChanged.emit()

    def _folder_for(self, info: dict) -> Optional[str]:
        program_path = model_files.shared.PROGRAM_PATH
        if info.get("package_dir"):
            return osp.join(program_path, info["package_dir"])
        for path in info["files"]:
            full = path if osp.isabs(path) else osp.join(program_path, path)
            return osp.dirname(full)
        return None

    @Slot()
    def openSelectedFolder(self) -> None:
        selected = self._selected_infos()
        if len(selected) != 1:
            return
        target = self._folder_for(selected[0])
        if target is None:
            return
        try:
            os.makedirs(target, exist_ok=True)
        except OSError as exc:
            self._set_status(
                translate("ModelFilesSection", "Failed to open the folder:\n%1")
                .replace("%1", str(exc))
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(target))

    @Slot()
    def deleteSelected(self) -> None:
        targets = [
            (info, self._files_on_disk(info))
            for info in self._selected_infos()
        ]
        targets = [(info, files) for info, files in targets if files]
        if not targets:
            return
        program_path = model_files.shared.PROGRAM_PATH
        all_files = [path for _info, files in targets for path in files]
        total = 0
        for rel in all_files:
            full = rel if osp.isabs(rel) else osp.join(program_path, rel)
            try:
                total += osp.getsize(full)
            except OSError:
                pass
        permanent = not model_files.trash_available()
        shown = all_files[:20]
        lines = [
            translate(
                "ModelFilesSection",
                "About to delete %1 file(s) of %2 model(s) (%3):",
            )
            .replace("%1", str(len(all_files)))
            .replace("%2", str(len(targets)))
            .replace("%3", model_files.format_size(total)),
            "",
            "\n".join(shown),
        ]
        if len(all_files) > len(shown):
            lines.append(
                translate(
                    "ModelFilesSection", "… and %1 more files"
                ).replace("%1", str(len(all_files) - len(shown)))
            )
        lines += [
            "",
            translate(
                "ModelFilesSection",
                "These files are no longer recoverable in the recycle bin.",
            )
            if permanent
            else translate(
                "ModelFilesSection",
                "They are moved to the recycle bin and can be restored.",
            ),
            translate(
                "ModelFilesSection",
                "The next run of this module will need to download them again.",
            ),
        ]
        self._delete_targets = targets
        self._delete_files = all_files
        self._delete_text = "\n".join(lines)
        self.filesChanged.emit()

    @Slot()
    def confirmDeleteSelected(self) -> None:
        if not self._delete_files:
            return
        for info, _files in self._delete_targets:
            event = self._task_cancel.get(self._ident(info))
            if event is not None:
                event.set()
        result = model_files.delete_paths(
            self._delete_files, use_trash=model_files.trash_available()
        )
        if result.failed:
            self._set_status(
                translate(
                    "ModelFilesSection",
                    "Some files could not be deleted:\n%1",
                ).replace("%1", "\n".join(result.failed))
            )
        self._clear_delete()
        self.refreshFiles()

    @Slot()
    def cancelDeleteSelected(self) -> None:
        self._clear_delete()

    def _clear_delete(self) -> None:
        self._delete_targets = []
        self._delete_files = []
        self._delete_text = ""
        self.filesChanged.emit()

    def _refresh_row_badges(self) -> None:
        for i, info in enumerate(self._packages):
            self._files_model.update_row(i, self._row_dict(info))
