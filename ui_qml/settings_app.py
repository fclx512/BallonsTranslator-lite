"""QML controller for Settings -> App."""

from __future__ import annotations

import html
import os
import os.path as osp
import sys
import time

from PySide6.QtCore import (
    Property,
    QCoreApplication,
    QProcess,
    QThread,
    QUrl,
    Signal,
    Slot,
)

from utils import shared
from utils.config import export_config, import_config, pcfg
from utils.version import APP_VERSION

from .settings_common import BaseSettingsController, local_path

HELP_ANIM_DIR = osp.join(shared.PROGRAM_PATH, "config", "help_anims")
HELP_ANIM_LOCAL_DIR = osp.join(shared.PROGRAM_PATH, "config", "help_anims_local")


class _UpdateCheckWorker(QThread):
    checked = Signal(object)
    failed = Signal(str)

    def run(self) -> None:
        try:
            from utils.updater import BallonsTranslatorUpdater

            result = BallonsTranslatorUpdater().check_latest_release()
        except Exception as exc:  # noqa: BLE001 - forward to GUI
            self.failed.emit(str(exc))
        else:
            self.checked.emit(result)


class AppController(BaseSettingsController):
    checkUpdateOnStartupChanged = Signal()
    photoshopPathChanged = Signal()
    workbenchConfirmCostlyChanged = Signal()
    exportExcludeApiKeysChanged = Signal()
    latestVersionChanged = Signal()
    updateCheckingChanged = Signal()
    statusMessageChanged = Signal()
    helpAnimStatusChanged = Signal()
    helpAnimBusyChanged = Signal()
    helpAnimErrorChanged = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)
        self._latest_version = QCoreApplication.translate("ConfigPanel", "Not checked")
        self._update_checking = False
        self._update_worker: _UpdateCheckWorker | None = None
        self._status_message = ""
        self._export_exclude_keys = True
        self._help_proc: QProcess | None = None
        self._help_done = 0
        self._help_total = self._scene_count()
        self._help_stderr = ""
        self._help_status = ""
        self._help_error = ""
        self._refresh_help_status()

    # ── Updates ──────────────────────────────────────────────

    @Property(bool, notify=checkUpdateOnStartupChanged)
    def checkUpdateOnStartup(self) -> bool:
        return bool(pcfg.check_update_on_startup)

    @Slot(bool)
    def setCheckUpdateOnStartup(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.check_update_on_startup):
            return
        pcfg.check_update_on_startup = enabled
        self.checkUpdateOnStartupChanged.emit()
        self._save()

    @Property(str, constant=True)
    def currentVersion(self) -> str:
        return APP_VERSION

    @Property(str, notify=latestVersionChanged)
    def latestVersion(self) -> str:
        return self._latest_version

    @Property(bool, notify=updateCheckingChanged)
    def updateChecking(self) -> bool:
        return self._update_checking

    @Slot()
    def checkUpdate(self) -> None:
        if self._update_checking:
            return
        self._update_checking = True
        self.updateCheckingChanged.emit()
        self._latest_version = QCoreApplication.translate("ConfigPanel", "Checking...")
        self.latestVersionChanged.emit()
        self._set_status("")
        worker = _UpdateCheckWorker(self)
        worker.checked.connect(self._on_update_checked)
        worker.failed.connect(self._on_update_failed)
        self._update_worker = worker
        worker.start()

    @Slot(object)
    def _on_update_checked(self, result) -> None:
        self._update_checking = False
        self.updateCheckingChanged.emit()
        latest = str(getattr(result, "latest_version", "") or "")
        if latest:
            self._latest_version = latest
            self.latestVersionChanged.emit()
        status = str(getattr(result, "status", "") or "")
        if status == "available":
            self._set_status(
                QCoreApplication.translate(
                    "ConfigPanel", "Update available: "
                )
                + latest
            )
        elif status == "up_to_date":
            self._set_status(
                QCoreApplication.translate("ConfigPanel", "Already up-to-date.")
            )
        else:
            self._set_status(status)

    @Slot(str)
    def _on_update_failed(self, error: str) -> None:
        self._update_checking = False
        self.updateCheckingChanged.emit()
        self._set_status(
            QCoreApplication.translate("ConfigPanel", "Failed to check for updates.")
            + (f"\n{error}" if error else "")
        )

    @Slot()
    def checkCommitUpdates(self) -> None:
        # Legacy opens CommitUpdateDialog (git fetch / compare against the
        # remote branch and optionally updates).  The standalone settings
        # window is not the main application shell, so keep the entry point
        # visible and report clearly instead of running git behind its back.
        self._set_status(
            QCoreApplication.translate(
                "ConfigPanel",
                "Developer channel checks require the main application window.",
            )
        )

    # ── status / messages ───────────────────────────────────

    @Property(str, notify=statusMessageChanged)
    def statusMessage(self) -> str:
        return self._status_message

    def _set_status(self, text: str) -> None:
        text = str(text or "")
        if text == self._status_message:
            return
        self._status_message = text
        self.statusMessageChanged.emit()

    # ── External Editor ──────────────────────────────────────

    @Property(str, notify=photoshopPathChanged)
    def photoshopPath(self) -> str:
        return str(getattr(pcfg.drawpanel, "photoshop_path", "") or "")

    @Slot(str)
    def setPhotoshopPath(self, path: str) -> None:
        path = str(path or "")
        if path == str(getattr(pcfg.drawpanel, "photoshop_path", "") or ""):
            return
        pcfg.drawpanel.photoshop_path = path
        self.photoshopPathChanged.emit()
        self._save()

    @Property(str, constant=True)
    def dialogFolderUrl(self) -> str:
        folder = osp.dirname(str(getattr(pcfg, "text_styles_path", "") or ""))
        if not folder or not osp.isdir(folder):
            folder = shared.PROGRAM_PATH
        return QUrl.fromLocalFile(folder).toString()

    # ── Workbench prompts ───────────────────────────────────

    @Property(bool, notify=workbenchConfirmCostlyChanged)
    def workbenchConfirmCostly(self) -> bool:
        return bool(pcfg.workbench_confirm_costly)

    @Slot(bool)
    def setWorkbenchConfirmCostly(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == bool(pcfg.workbench_confirm_costly):
            return
        pcfg.workbench_confirm_costly = enabled
        self.workbenchConfirmCostlyChanged.emit()
        self._save()

    # ── Import / Export ─────────────────────────────────────

    @Property(bool, notify=exportExcludeApiKeysChanged)
    def exportExcludeApiKeys(self) -> bool:
        return self._export_exclude_keys

    @Slot(bool)
    def setExportExcludeApiKeys(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._export_exclude_keys:
            return
        self._export_exclude_keys = enabled
        self.exportExcludeApiKeysChanged.emit()

    @Slot(str)
    def exportConfig(self, path_value: str) -> None:
        path = local_path(path_value)
        if not path:
            return
        suffix = os.path.splitext(path)[1]
        if suffix != ".json":
            if suffix == "":
                path += ".json"
            else:
                path = path[: -len(suffix)] + ".json"
        if export_config(path, exclude_api_keys=self._export_exclude_keys):
            self._set_status(
                QCoreApplication.translate(
                    "ConfigPanel", "Configuration exported to "
                )
                + path
            )
        else:
            self._set_status(
                QCoreApplication.translate(
                    "ConfigPanel", "Failed to export configuration"
                )
            )

    @Slot(str)
    def importConfig(self, path_value: str) -> None:
        path = local_path(path_value)
        if not path:
            return
        result = import_config(path)
        if not result.get("success"):
            self._set_status(
                QCoreApplication.translate(
                    "ConfigPanel", "Failed to import configuration"
                )
            )
            return
        lines: list[str] = []
        meta = result.get("export_meta", {}) or {}
        if meta.get("app_version"):
            lines.append(
                QCoreApplication.translate(
                    "ConfigPanel", "Source version: {ver}"
                ).format(ver=meta["app_version"])
            )
        unknown = result.get("unknown_keys", []) or []
        missing = result.get("missing_keys", []) or []
        lines.append("")
        if not unknown and not missing:
            lines.append(
                QCoreApplication.translate(
                    "ConfigPanel", "All settings imported successfully."
                )
            )
        else:
            lines.append(
                QCoreApplication.translate(
                    "ConfigPanel",
                    "Configuration imported ({n} items checked):",
                ).format(n=len(unknown) + len(missing))
            )
        if unknown:
            lines.append(
                QCoreApplication.translate(
                    "ConfigPanel",
                    "⚠ {n} unknown setting(s) — from a newer version, will be skipped:",
                ).format(n=len(unknown))
            )
            for key in unknown[:5]:
                lines.append(f"  \u2022 {key}")
            if len(unknown) > 5:
                lines.append(
                    QCoreApplication.translate(
                        "ConfigPanel", "  … and {n} more"
                    ).format(n=len(unknown) - 5)
                )
        if missing:
            lines.append(
                QCoreApplication.translate(
                    "ConfigPanel",
                    "ℹ {n} setting(s) not in file — current values kept:",
                ).format(n=len(missing))
            )
            for key in missing[:5]:
                lines.append(f"  \u2022 {key}")
            if len(missing) > 5:
                lines.append(
                    QCoreApplication.translate(
                        "ConfigPanel", "  … and {n} more"
                    ).format(n=len(missing) - 5)
                )
        lines.append("")
        lines.append(
            QCoreApplication.translate(
                "ConfigPanel",
                "Please close and reopen Settings to refresh the UI.",
            )
        )
        self._set_status("\n".join(lines))

    # ── Note animations ─────────────────────────────────────

    @staticmethod
    def _scene_count() -> int:
        try:
            count = sum(
                1
                for name in os.listdir(HELP_ANIM_DIR)
                if name.lower().endswith(".webp")
            )
            return count or 7
        except OSError:
            return 7

    def _local_count(self) -> int:
        if not osp.isdir(HELP_ANIM_LOCAL_DIR):
            return 0
        return sum(
            1
            for name in os.listdir(HELP_ANIM_LOCAL_DIR)
            if name.lower().endswith(".webp")
        )

    def _set_help_status(self, text: str) -> None:
        if text != self._help_status:
            self._help_status = text
            self.helpAnimStatusChanged.emit()

    @Property(str, notify=helpAnimStatusChanged)
    def helpAnimStatus(self) -> str:
        return self._help_status

    @Property(int, notify=helpAnimStatusChanged)
    def helpAnimTotal(self) -> int:
        return self._help_total

    @Property(bool, notify=helpAnimBusyChanged)
    def helpAnimBusy(self) -> bool:
        return self._help_proc is not None

    @Property(bool, notify=helpAnimStatusChanged)
    def helpAnimRestoreEnabled(self) -> bool:
        return self._local_count() > 0 and self._help_proc is None

    @Property(str, notify=helpAnimErrorChanged)
    def helpAnimError(self) -> str:
        return self._help_error

    def _refresh_help_status(self) -> None:
        count = self._local_count()
        if count > 0:
            self._set_help_status(
                QCoreApplication.translate("ConfigPanel", "Local overrides")
                + f" {count}/{self._help_total}"
            )
        else:
            self._set_help_status(
                QCoreApplication.translate("ConfigPanel", "Repository default")
            )

    @Slot()
    def startRegenHelpAnim(self) -> None:
        if self._help_proc is not None:
            return
        count = self._scene_count()
        self._help_total = count
        self._help_done = 0
        self._help_stderr = ""
        self._help_error = ""
        self.helpAnimErrorChanged.emit()
        proc = QProcess(self)
        proc.setWorkingDirectory(shared.PROGRAM_PATH)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        proc.readyReadStandardOutput.connect(self._on_help_stdout)
        proc.readyReadStandardError.connect(self._on_help_stderr)
        proc.finished.connect(self._on_help_finished)
        self._help_proc = proc
        self._set_help_status(
            QCoreApplication.translate("ConfigPanel", "Generating...")
            + f" 0/{self._help_total}"
        )
        self.helpAnimBusyChanged.emit()
        self.helpAnimStatusChanged.emit()
        proc.start(
            sys.executable,
            [
                osp.join(shared.PROGRAM_PATH, "scripts", "gen_help_anim.py"),
                "--all",
                "--out-dir",
                HELP_ANIM_LOCAL_DIR,
            ],
        )

    @Slot()
    def _on_help_stdout(self) -> None:
        proc = self.sender()
        if proc is None:
            return
        text = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
        for line in text.splitlines():
            if line.startswith("TOTAL "):
                try:
                    self._help_total = max(1, int(line[6:].strip()))
                except ValueError:
                    pass
            elif line.startswith("OK "):
                self._help_done += 1
                self._set_help_status(
                    QCoreApplication.translate("ConfigPanel", "Generating...")
                    + f" {self._help_done}/{self._help_total}"
                )

    @Slot()
    def _on_help_stderr(self) -> None:
        proc = self.sender()
        if proc is None:
            return
        text = bytes(proc.readAllStandardError()).decode("utf-8", "replace")
        self._help_stderr = (self._help_stderr + text)[-2000:]

    @Slot(int, "QProcess::ExitStatus")
    def _on_help_finished(self, code: int, _status) -> None:
        proc = self._help_proc
        self._help_proc = None
        if proc is not None:
            proc.deleteLater()
        if code == 0 and self._help_done >= self._help_total:
            stamp = time.strftime("%H:%M")
            self._set_help_status(
                QCoreApplication.translate("ConfigPanel", "Local overrides")
                + f" {self._help_total}/{self._help_total} · {stamp}"
            )
        else:
            self._set_help_status(
                QCoreApplication.translate("ConfigPanel", "Failed")
            )
            tail = self._help_stderr.strip().splitlines()[-6:]
            self._help_error = (
                QCoreApplication.translate(
                    "ConfigPanel", "Demo animation generation failed."
                )
                + ("\n" + html.escape("\n".join(tail)) if tail else "")
            )
            self.helpAnimErrorChanged.emit()
        self.helpAnimBusyChanged.emit()
        self.helpAnimStatusChanged.emit()

    @Slot()
    def restoreHelpAnim(self) -> None:
        if self._help_proc is not None:
            return
        if self._local_count() <= 0:
            return
        try:
            for name in os.listdir(HELP_ANIM_LOCAL_DIR):
                if not name.lower().endswith(".webp"):
                    continue
                try:
                    os.remove(osp.join(HELP_ANIM_LOCAL_DIR, name))
                except OSError:
                    pass
        except OSError:
            pass
        self._refresh_help_status()
        self.helpAnimStatusChanged.emit()
