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
import zipfile
from typing import Callable, Optional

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
from utils.logger import logger as LOGGER
from utils.mirror import maybe_mirror_url, patch_hf_env

from .settings_common import (
    BaseSettingsController,
    ensure_lazy_registry,
    signal_has_receivers,
    translate,
)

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


def _strictly_within(path: str, root: str) -> bool:
    """True when ``path`` is inside ``root`` (never ``root`` itself)."""
    try:
        candidate = osp.normcase(osp.abspath(path))
        base = osp.normcase(osp.abspath(root))
        return candidate != base and osp.commonpath([candidate, base]) == base
    except (ValueError, OSError):
        return False


def _missing_packages(pkgs) -> list[str]:
    """Return declared PEP 508 requirements that are not satisfied locally.

    Mirrors ``modules/__init__.py::GET_MISSING_PACKAGES`` without importing
    live module code (or torch / Qt bindings): only distribution metadata and
    an import-spec probe are used.
    """
    missing: list[str] = []
    try:
        from packaging.requirements import Requirement
        from packaging.utils import canonicalize_name
    except ImportError:
        # Packaging is a hard project dependency; keep a conservative fallback
        # so the Models page still renders if metadata is unavailable.
        for req_str in pkgs or []:
            match = re.match(r"\s*([A-Za-z0-9_.\-]+)", str(req_str))
            if not match:
                continue
            try:
                importlib_metadata.distribution(match.group(1))
            except importlib_metadata.PackageNotFoundError:
                missing.append(str(req_str))
        return missing

    for req_str in pkgs or []:
        raw = str(req_str)
        try:
            req = Requirement(raw)
        except Exception:
            missing.append(raw)
            continue
        if req.marker and not req.marker.evaluate():
            continue
        name = canonicalize_name(req.name)
        try:
            dist = importlib_metadata.distribution(name)
            if not req.specifier.contains(dist.version, prereleases=True):
                missing.append(raw)
            continue
        except importlib_metadata.PackageNotFoundError:
            pass
        # GPU ONNX Runtime shares the onnxruntime import name, but its
        # distribution version must still satisfy the declared spec.
        if name == "onnxruntime":
            try:
                gpu_dist = importlib_metadata.distribution("onnxruntime-gpu")
                if not req.specifier.contains(gpu_dist.version, prereleases=True):
                    missing.append(raw)
                continue
            except importlib_metadata.PackageNotFoundError:
                pass
        if req.specifier or req.extras:
            missing.append(raw)
            continue
        # No version specifier: probe whether the module is importable without
        # actually importing it (importing torch / Qt bindings here is exactly
        # what the lazy registry avoids).
        candidates = {req.name, req.name.replace("-", "_")}
        found = False
        for candidate in candidates:
            try:
                if importlib.util.find_spec(candidate) is not None:
                    found = True
                    break
            except (ImportError, ModuleNotFoundError, ValueError):
                continue
        if not found:
            missing.append(raw)
    return missing


def _install_package(requirement: str):
    """Install one missing pip requirement via the real package installer.

    Kept as a module-level seam so tests can inject a fake installer without
    running pip or touching the network.
    """
    from packaging.requirements import Requirement
    from utils.package_installer import NO_DEPS_PACKAGES, install

    name = Requirement(requirement).name.lower()
    extra_args = "--no-deps" if name in NO_DEPS_PACKAGES else ""
    return install(
        requirements=[requirement],
        extra_args=extra_args,
        verify_imports=True,
    )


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
        self.error = ""

    def _log_status(self, text: str) -> None:
        self.status.emit(
            self.info["module_type"], self.info["key"], text
        )

    def _set_error(self, text: str) -> None:
        self.error = str(text or "")

    # ── pip dependencies ─────────────────────

    def _install_packages(self, packages: list[str]) -> bool:
        if not packages:
            return True
        self._log_status(
            translate("model_downloads", "Installing required packages…")
        )
        for package in packages:
            if self.cancel_event.is_set():
                return False
            self._log_status(
                translate("model_downloads", "Installing %1…").replace(
                    "%1", str(package)
                )
            )
            try:
                result = _install_package(package)
            except Exception as exc:  # noqa: BLE001 - forwarded to the GUI
                self._set_error(f"{package}: {exc}")
                LOGGER.warning(
                    "QML model dependency install failed for %s: %s",
                    package,
                    exc,
                )
                self._log_status(
                    translate(
                        "model_downloads",
                        'Failed to install Python package "%1".',
                    ).replace("%1", str(package))
                )
                return False
            if not getattr(result, "ok", False):
                detail = str(
                    getattr(result, "error", "")
                    or getattr(result, "stderr", "")
                    or ""
                ).strip()
                self._set_error(
                    f"{package}: {detail}" if detail else f"{package}: install failed"
                )
                LOGGER.error(
                    "QML model dependency install failed for %s: %s",
                    package,
                    detail or "unknown error",
                )
                self._log_status(
                    translate(
                        "model_downloads",
                        'Failed to install Python package "%1".',
                    ).replace("%1", str(package))
                )
                return False
        return True

    # ── weight files ────────────────────────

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
        except ImportError as exc:
            self._set_error(f"requests unavailable: {exc}")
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
        except Exception as exc:  # noqa: BLE001 - forwarded to the GUI
            if not self.cancel_event.is_set():
                self._set_error(f"{url}: {exc}")
                LOGGER.warning("QML model file download failed: %s (%s)", url, exc)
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
        self.error = ""
        try:
            missing_packages = list(self.info.get("missing_packages") or [])
            if missing_packages:
                success = self._install_packages(missing_packages)
                if not success:
                    cancelled = self.cancel_event.is_set()
            if success:
                if total:
                    self.progress.emit(
                        self.info["module_type"], self.info["key"], 0, total
                    )
                for index, entry in enumerate(entries, start=1):
                    if self.cancel_event.is_set():
                        cancelled = True
                        success = False
                        break
                    files, save_files, hashes = _entry_lists(entry)
                    url = str(entry.get("url", ""))
                    concat = int(entry.get("concatenate_url_filename", 0) or 0)
                    self._log_status(
                        translate(
                            "model_downloads",
                            "Downloading model files (%1/%2)…",
                        )
                        .replace("%1", str(index))
                        .replace("%2", str(total))
                    )
                    archived = entry.get("archived_files")
                    if archived:
                        if not self._handle_archive(
                            url,
                            concat,
                            archived,
                            files,
                            save_files,
                            hashes,
                            entry.get("archive_sha256_pre_calculated"),
                        ):
                            success = False
                            cancelled = self.cancel_event.is_set()
                            break
                    else:
                        for i, (file, savep) in enumerate(
                            zip(files, save_files)
                        ):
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
                                cancelled = self.cancel_event.is_set()
                                break
                        if not success:
                            break
                    self.progress.emit(
                        self.info["module_type"], self.info["key"], index, total
                    )
        except Exception as exc:  # noqa: BLE001 - never let run() go silent
            success = False
            self._set_error(str(exc))
            LOGGER.error("QML model download task crashed: %s", exc)
        finally:
            self.done.emit(
                self.info["module_type"], self.info["key"], success, cancelled
            )

    def _extract_zip_members(self, archive_path, files, save_files, hashes) -> None:
        with zipfile.ZipFile(archive_path) as zf:
            names = zf.namelist()
            for i, (file, savep) in enumerate(zip(files, save_files)):
                if self.cancel_event.is_set():
                    return
                member = file if file in names else None
                if member is None:
                    base = osp.basename(file)
                    member = next(
                        (n for n in names if osp.basename(n) == base),
                        None,
                    )
                if member is None:
                    raise RuntimeError(f"archive member missing: {file}")
                target = _abs_path(savep)
                os.makedirs(osp.dirname(target), exist_ok=True)
                with zf.open(member) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                sha = hashes[i] if i < len(hashes) else None
                if sha and _sha256(target) != str(sha).lower():
                    raise RuntimeError(f"sha256 mismatch: {file}")

    @staticmethod
    def _safe_archive_parts(member: str) -> list[str]:
        normalized = str(member).replace("\\", "/")
        parts = [part for part in normalized.split("/") if part not in ("", ".")]
        if not parts or normalized.startswith("/") or ".." in parts:
            raise RuntimeError(f"unsafe archive member: {member}")
        if ":" in parts[0]:
            raise RuntimeError(f"unsafe archive member: {member}")
        return parts

    def _extract_7z_members(self, archive_path, files, save_files, hashes) -> None:
        py7zr = _import_py7zr()
        with tempfile.TemporaryDirectory(prefix="btl_qml_7z_") as extract_dir:
            with py7zr.SevenZipFile(archive_path, mode="r") as zf:
                names = zf.getnames()
                resolved: list[tuple[str, list[str]]] = []
                for file, _savep in zip(files, save_files):
                    member = file if file in names else None
                    if member is None:
                        base = osp.basename(file)
                        member = next(
                            (n for n in names if osp.basename(n) == base),
                            None,
                        )
                    if member is None:
                        raise RuntimeError(f"archive member missing: {file}")
                    resolved.append((member, self._safe_archive_parts(member)))
                zf.extractall(path=extract_dir)
            for i, ((_member, parts), file, savep) in enumerate(
                zip(resolved, files, save_files)
            ):
                if self.cancel_event.is_set():
                    return
                source = osp.join(extract_dir, *parts)
                if not osp.isfile(source):
                    base = parts[-1]
                    found = next(
                        (
                            osp.join(root, name)
                            for root, _dirs, names in os.walk(extract_dir)
                            for name in names
                            if name == base
                        ),
                        None,
                    )
                    if found is None:
                        raise RuntimeError(f"archive member missing after extract: {file}")
                    source = found
                target = _abs_path(savep)
                os.makedirs(osp.dirname(target), exist_ok=True)
                shutil.copyfile(source, target)
                sha = hashes[i] if i < len(hashes) else None
                if sha and _sha256(target) != str(sha).lower():
                    raise RuntimeError(f"sha256 mismatch: {file}")

    def _handle_archive(
        self, url, concat, archived, files, save_files, hashes, archive_sha
    ) -> bool:
        if isinstance(archived, str):
            archived = [archived]
        if not archived:
            self._set_error("archive entry has no archived_files")
            return False
        archive_name = str(archived[0])
        if concat == 1:
            archive_url = url + archive_name
        elif concat == 2:
            archive_url = url + osp.basename(archive_name)
        else:
            archive_url = url
        with tempfile.TemporaryDirectory(prefix="btl_qml_dl_") as tmpdir:
            archive_path = osp.join(
                tmpdir, osp.basename(archive_name) or "archive.bin"
            )
            if not self._download_one(archive_url, archive_path, archive_sha):
                return False
            try:
                if archive_path.lower().endswith(".7z"):
                    try:
                        _import_py7zr()
                    except ImportError:
                        self._set_error(
                            translate(
                                "ModelFilesSection",
                                "7z archive extraction requires the py7zr package. Install py7zr and try again.",
                            )
                        )
                        return False
                    self._extract_7z_members(archive_path, files, save_files, hashes)
                else:
                    self._extract_zip_members(archive_path, files, save_files, hashes)
            except Exception as exc:  # noqa: BLE001 - corrupt archive
                self._set_error(f"archive extraction failed: {exc}")
                LOGGER.warning("QML model archive extraction failed: %s", exc)
                return False
        return True


def _import_py7zr():
    """Seam for the optional 7z backend (tests can simulate it missing)."""
    import py7zr

    return py7zr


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
    # Host boundary for actions that need the main window / live modules.
    unloadModelsRequested = Signal()
    unloadStageRequested = Signal(str)
    modelFilesChanged = Signal()

    # Network dialog state
    networkGithubPresetChanged = Signal()
    networkPipPresetChanged = Signal()
    networkGithubCustomChanged = Signal()
    networkPipCustomChanged = Signal()
    networkPipExtraChanged = Signal()
    networkHfEndpointChanged = Signal()
    networkAdvancedChanged = Signal()

    def __init__(
        self,
        persist: bool = True,
        parent=None,
        *,
        url_opener: Optional[Callable] = None,
        release_fn: Optional[Callable] = None,
        unload_callback: Optional[Callable] = None,
    ) -> None:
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
        # Injectable seams (host hook / tests): the defaults call the real
        # QDesktopServices and utils.memory_release implementations.
        self._url_opener = url_opener or QDesktopServices.openUrl
        self._release_fn = release_fn
        self._unload_callback = unload_callback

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

    def setUnloadCallback(self, callback: Optional[Callable]) -> None:
        """Optional synchronous hook used by the host to unload live models.

        The signal ``unloadModelsRequested`` is asynchronous; release-memory
        needs to unload *before* returning the working set, so a host that
        embeds this controller can supply callable here as well.
        """
        self._unload_callback = callback

    @Slot()
    def unloadAllModels(self) -> None:
        if signal_has_receivers(self, "unloadModelsRequested"):
            self._set_status(
                translate(
                    "ConfigPanel",
                    "Unload request sent to the main window.",
                )
            )
            self.unloadModelsRequested.emit()
            return
        # No host: do not pretend models were unloaded.
        self._set_status(
            translate(
                "ConfigPanel",
                "No pipeline modules are loaded in the standalone settings window.",
            )
        )

    @Slot(bool, str)
    def reportUnloadResult(self, success: bool, message: str = "") -> None:
        message = str(message or "")
        if message:
            self._set_status(message)
            return
        self._set_status(
            translate(
                "ConfigPanel",
                "Models were unloaded." if success else "Models could not be unloaded.",
            )
        )

    @Slot()
    def releaseMemory(self) -> None:
        from utils import memory_release

        release = self._release_fn or memory_release.release_memory
        unload = self._unload_callback
        report = release(unload)
        before = str(int(round(report.before_mb)))
        after = str(int(round(report.after_mb)))
        if report.unloaded is False:
            text = translate(
                "MainWindow",
                "Models could not be unloaded. Working set: %1 MB → %2 MB",
            ).replace("%1", before).replace("%2", after)
        elif report.working_set_returned:
            text = translate(
                "MainWindow",
                "Memory released: working set %1 MB → %2 MB",
            ).replace("%1", before).replace("%2", after)
        elif report.unloaded is True:
            text = translate(
                "MainWindow",
                "Models were unloaded, but the working set could not be returned (%1 MB → %2 MB).",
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
        # Explicit Save button: commit immediately instead of waiting for debounce.
        self._save(deferred=False)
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

    def _has_pending_selection(self) -> bool:
        return any(
            self._ident(info) in self._checked
            and (info["missing"] or info["missing_packages"])
            for info in self._packages
        )

    def _has_on_disk_selection(self) -> bool:
        return any(
            self._ident(info) in self._checked
            and bool(self._files_on_disk(info))
            for info in self._packages
        )

    @Property(str, notify=actionsChanged)
    def downloadTip(self) -> str:
        if self._has_pending_selection():
            return translate(
                "ModelFilesSection",
                "Downloads the ticked models in the background; progress is printed in the terminal.",
            )
        return translate(
            "ModelFilesSection", "Tick a model that is not installed yet."
        )

    @Property(str, notify=actionsChanged)
    def cancelTip(self) -> str:
        return translate(
            "ModelFilesSection",
            "Stops the download. Files already fetched are kept.",
        )

    @Property(str, notify=actionsChanged)
    def deleteTip(self) -> str:
        if self._has_on_disk_selection():
            return translate(
                "ModelFilesSection",
                "Moves the ticked models' files to the recycle bin.",
            )
        return translate(
            "ModelFilesSection", "Tick a model that has files on disk."
        )

    @Property(str, notify=actionsChanged)
    def openFolderTip(self) -> str:
        if self.canOpenFolder:
            return translate(
                "ModelFilesSection", "Open the folder of the ticked model."
            )
        return translate(
            "ModelFilesSection", "Tick exactly one model to open its folder."
        )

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
        model_root = osp.join(program_path, model_files.MODEL_ROOT_REL)
        allowed_roots = [model_root]
        package_dir = info.get("package_dir")
        if isinstance(package_dir, str) and package_dir.strip():
            package_dir = package_dir.strip()
            allowed_roots.append(
                package_dir
                if osp.isabs(package_dir)
                else osp.join(program_path, package_dir)
            )
        tracked = {
            osp.normcase(osp.abspath(osp.join(program_path, rel)))
            for rel in model_files.GIT_TRACKED_MODEL_FILES
        }
        for path in info["files"]:
            full = path if osp.isabs(path) else osp.join(program_path, path)
            full_abs = osp.abspath(full)
            if not osp.exists(full_abs) or osp.isdir(full_abs):
                continue
            if osp.normcase(full_abs) in tracked:
                continue
            if not any(_strictly_within(full_abs, root) for root in allowed_roots):
                continue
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
        missing_packages = list(info.get("missing_packages") or [])
        if missing_packages:
            lines.append(
                translate("ModelFilesSection", "Missing packages: ")
                + ", ".join(str(p) for p in missing_packages)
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
        error_text = str(getattr(worker, "error", "") or "")
        if worker is not None:
            try:
                worker.wait(2000)
            except RuntimeError:
                pass
            worker.deleteLater()
        if cancelled:
            self._set_status(
                translate(
                    "ModelFilesSection", "Download cancelled for %1."
                ).replace("%1", key)
            )
        elif not success:
            text = translate(
                "ModelFilesSection",
                "Model download failed for %1. Check the terminal log.",
            ).replace("%1", key)
            if error_text:
                text += "\n" + error_text
            self._set_status(text)
        else:
            self._set_status("")
        self.refreshFiles()
        self.modelFilesChanged.emit()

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
        try:
            self._url_opener(QUrl.fromLocalFile(target))
        except Exception as exc:  # noqa: BLE001 - keep the settings page alive
            self._set_status(
                translate("ModelFilesSection", "Failed to open the folder:\n%1")
                .replace("%1", str(exc))
            )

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
        if not self._delete_targets:
            return
        targets: list[tuple[dict, list[str]]] = []
        for info, _files in self._delete_targets:
            safe = self._files_on_disk(info)
            if safe:
                targets.append((info, safe))
        if not targets:
            self._clear_delete()
            self._set_status(
                translate(
                    "ModelFilesSection",
                    "No declared model files are eligible for deletion.",
                )
            )
            return
        seen_stages: set[str] = set()
        for info, _files in targets:
            event = self._task_cancel.get(self._ident(info))
            if event is not None:
                event.set()
            stage = str(info.get("module_type", ""))
            if stage and stage not in seen_stages:
                seen_stages.add(stage)
                # Live models hold file handles on Windows; give the host a
                # chance to unload them before the files disappear.
                self.unloadStageRequested.emit(stage)
        all_files = [path for _info, files in targets for path in files]
        result = model_files.delete_paths(
            all_files,
            use_trash=model_files.trash_available(),
            protect=model_files.GIT_TRACKED_MODEL_FILES,
        )
        if result.failed:
            self._set_status(
                translate(
                    "ModelFilesSection",
                    "Some files could not be deleted:\n%1",
                ).replace("%1", "\n".join(result.failed))
            )
        elif result.removed:
            self._set_status(
                translate(
                    "ModelFilesSection", "Removed %1 file(s)."
                ).replace("%1", str(len(result.removed)))
            )
        self._clear_delete()
        self.refreshFiles()
        self.modelFilesChanged.emit()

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
