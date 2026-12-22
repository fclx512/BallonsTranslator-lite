"""QML controller for Settings -> App."""

from __future__ import annotations

import html
import os
import os.path as osp
import subprocess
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

from .settings_common import (
    BaseSettingsController,
    local_path,
    signal_has_receivers,
)

HELP_ANIM_DIR = osp.join(shared.PROGRAM_PATH, "config", "help_anims")
HELP_ANIM_LOCAL_DIR = osp.join(shared.PROGRAM_PATH, "config", "help_anims_local")
_COMMIT_DEFAULT_BRANCH = "main"


def run_git_command(
    git_path: str, repo_path: str, args: list[str], timeout: int = 60
) -> tuple[int, str, str]:
    """Run one git command for the developer-channel checker.

    Mirrors ``ui/update_checker.py::UpdateThread._run`` without importing the
    qtpy-based legacy module.  Kept as a module-level function so tests can
    inject a fake runner and assert the arguments/paths/thread boundary
    without touching git or the network.
    """
    env = os.environ.copy()
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    try:
        proc = subprocess.run(
            [str(git_path), *[str(a) for a in args]],
            cwd=str(repo_path or None),
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        return (
            proc.returncode,
            (proc.stdout or "").strip(),
            (proc.stderr or "").strip(),
        )
    except FileNotFoundError:
        return -1, "", ""
    except subprocess.TimeoutExpired:
        return -1, "", QCoreApplication.translate("UpdateThread", "Command timed out")
    except (UnicodeDecodeError, ValueError):
        return -1, "", QCoreApplication.translate("UpdateThread", "Encoding error")


class _UpdateCheckWorker(QThread):
    checked = Signal(object)
    failed = Signal(str)

    def __init__(self, runner=None, parent=None) -> None:
        super().__init__(parent)
        self._runner = runner

    def run(self) -> None:
        try:
            if self._runner is not None:
                result = self._runner()
            else:
                from utils.updater import BallonsTranslatorUpdater

                result = BallonsTranslatorUpdater().check_latest_release()
        except Exception as exc:  # noqa: BLE001 - forward to GUI
            self.failed.emit(str(exc))
        else:
            self.checked.emit(result)


class _CommitUpdateWorker(QThread):
    """Background git fetch/compare or reset for the developer channel."""

    completed = Signal(str, dict)  # action, result

    def __init__(
        self,
        action: str,
        runner,
        branch: str,
        frozen: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._action = action
        self._runner = runner
        self._branch = branch
        self._frozen = bool(frozen)

    @staticmethod
    def _tr(source: str) -> str:
        return QCoreApplication.translate("UpdateThread", source)

    def _run(self, args: list[str], timeout: int = 60) -> tuple[int, str, str]:
        try:
            return self._runner(args, timeout)
        except Exception as exc:  # noqa: BLE001 - report as a command error
            return -1, "", str(exc)

    def _do_check(self) -> dict:
        rc, _, _ = self._run(["--version"], timeout=10)
        if rc != 0:
            return {
                "status": "error",
                "error_msg": self._tr(
                    "Git is not available.\nPlease install Git from https://git-scm.com/downloads"
                ),
            }
        if self._frozen:
            return {
                "status": "error",
                "error_msg": self._tr(
                    "Update is not available in portable/exe builds.\nPlease download the latest version from GitHub."
                ),
            }
        rc, _, stderr = self._run(["fetch", "origin", self._branch], timeout=60)
        if rc != 0:
            return {
                "status": "error",
                "error_msg": self._tr("Failed to contact GitHub.\n{err}").replace(
                    "{err}", stderr or ""
                ),
            }
        rc, current_full, _ = self._run(["rev-parse", "HEAD"])
        current_short = current_full[:8] if rc == 0 else "?"
        rc, latest_full, _ = self._run(["rev-parse", f"origin/{self._branch}"])
        if rc != 0:
            return {
                "status": "error",
                "error_msg": self._tr("Failed to check remote status."),
            }
        latest_short = latest_full[:8]
        if current_full == latest_full:
            return {
                "status": "up_to_date",
                "current_commit": current_short,
                "latest_commit": latest_short,
                "latest_commit_full": latest_full,
            }
        rc, log, _ = self._run(
            [
                "log",
                f"HEAD..origin/{self._branch}",
                "--oneline",
                "--no-merges",
                "-20",
            ],
            timeout=30,
        )
        return {
            "status": "update_available",
            "current_commit": current_short,
            "latest_commit": latest_short,
            "latest_commit_full": latest_full,
            "changelog": log if rc == 0 else "",
        }

    def _do_update(self) -> dict:
        rc, _, stderr = self._run(["fetch", "origin", self._branch], timeout=60)
        if rc != 0:
            return {
                "status": "error",
                "error_msg": self._tr("Failed to fetch.\n{err}").replace(
                    "{err}", stderr or ""
                ),
            }
        rc, _, stderr = self._run(
            ["reset", "--hard", f"origin/{self._branch}"], timeout=30
        )
        if rc != 0:
            return {
                "status": "error",
                "error_msg": self._tr("Failed to apply update.\n{err}").replace(
                    "{err}", stderr or ""
                ),
            }
        rc, new_head, _ = self._run(["rev-parse", "HEAD"])
        return {
            "status": "success",
            "commit": new_head.strip() if rc == 0 else "",
        }

    def run(self) -> None:
        try:
            if self._action == "check":
                result = self._do_check()
            elif self._action == "update":
                result = self._do_update()
            else:
                result = {"status": "error", "error_msg": f"unknown action: {self._action}"}
        except Exception as exc:  # noqa: BLE001 - never let run() go silent
            result = {"status": "error", "error_msg": str(exc)}
        self.completed.emit(self._action, result)


class AppController(BaseSettingsController):
    checkUpdateOnStartupChanged = Signal()
    photoshopPathChanged = Signal()
    workbenchConfirmCostlyChanged = Signal()
    exportExcludeApiKeysChanged = Signal()
    latestVersionChanged = Signal()
    updateCheckingChanged = Signal()
    updateAvailableChanged = Signal()
    statusMessageChanged = Signal()
    helpAnimStatusChanged = Signal()
    helpAnimBusyChanged = Signal()
    helpAnimErrorChanged = Signal()
    commitStateChanged = Signal()
    restartRequested = Signal()

    def __init__(self, persist: bool = True, parent=None) -> None:
        super().__init__(persist, parent)
        self._latest_version = QCoreApplication.translate("ConfigPanel", "Not checked")
        self._update_checking = False
        self._update_available = False
        self._update_worker: _UpdateCheckWorker | None = None
        # Injectable update seam (tests); default uses the real updater.
        self._update_runner = None
        self._status_message = ""
        self._export_exclude_keys = True
        # Developer-channel git settings / seam.
        self._commit_git_path = os.environ.get("GIT", "git")
        self._commit_repo_path = shared.PROGRAM_PATH
        self._commit_branch = _COMMIT_DEFAULT_BRANCH
        self._git_runner = run_git_command
        self._commit_worker: _CommitUpdateWorker | None = None
        self._commit_checking = False
        self._commit_status = ""
        self._commit_update_available = False
        self._commit_current = ""
        self._commit_latest = ""
        self._commit_changelog = ""
        self._commit_restart_required = False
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

    @Property(bool, notify=updateAvailableChanged)
    def updateAvailable(self) -> bool:
        return self._update_available

    def _cleanup_update_worker(self) -> None:
        worker = self._update_worker
        self._update_worker = None
        if worker is not None:
            try:
                if worker.isRunning():
                    worker.wait(2000)
            except RuntimeError:
                pass
            worker.deleteLater()

    @Slot()
    def checkUpdate(self) -> None:
        if self._update_checking:
            return
        self._update_checking = True
        self.updateCheckingChanged.emit()
        self._latest_version = QCoreApplication.translate("MainWindow", "Checking...")
        self.latestVersionChanged.emit()
        self._set_status("")
        old_available = self._update_available
        self._update_available = False
        if old_available:
            self.updateAvailableChanged.emit()
        worker = _UpdateCheckWorker(self._update_runner, self)
        worker.checked.connect(self._on_update_checked)
        worker.failed.connect(self._on_update_failed)
        self._update_worker = worker
        worker.start()

    @Slot(object)
    def _on_update_checked(self, result) -> None:
        self._cleanup_update_worker()
        self._update_checking = False
        self.updateCheckingChanged.emit()
        latest = str(getattr(result, "latest_version", "") or "")
        if latest:
            self._latest_version = latest
            self.latestVersionChanged.emit()
        status = str(getattr(result, "status", "") or "")
        available = status == "available"
        if available != self._update_available:
            self._update_available = available
            self.updateAvailableChanged.emit()
        if status == "available":
            self._set_status(
                QCoreApplication.translate(
                    "ConfigPanel", "Update available: "
                )
                + latest
            )
        elif status == "up_to_date":
            self._set_status(
                QCoreApplication.translate("MainWindow", "Already up-to-date.")
            )
        else:
            self._set_status(status)

    @Slot(str)
    def _on_update_failed(self, error: str) -> None:
        self._cleanup_update_worker()
        self._update_checking = False
        self.updateCheckingChanged.emit()
        if self._update_available:
            self._update_available = False
            self.updateAvailableChanged.emit()
        self._set_status(
            QCoreApplication.translate("MainWindow", "Failed to check for updates.")
            + (f"\n{error}" if error else "")
        )

    # ── Developer channel (commit updates) ──────────────────

    @Slot(str, str, str)
    def configureCommitUpdate(
        self, git_path: str, branch: str, repo_path: str
    ) -> None:
        if git_path:
            self._commit_git_path = str(git_path)
        if branch:
            self._commit_branch = str(branch)
        if repo_path:
            self._commit_repo_path = str(repo_path)

    @Property(bool, notify=commitStateChanged)
    def commitChecking(self) -> bool:
        return self._commit_checking

    @Property(str, notify=commitStateChanged)
    def commitStatus(self) -> str:
        return self._commit_status

    @Property(bool, notify=commitStateChanged)
    def commitUpdateAvailable(self) -> bool:
        return self._commit_update_available

    @Property(str, notify=commitStateChanged)
    def commitCurrentCommit(self) -> str:
        return self._commit_current

    @Property(str, notify=commitStateChanged)
    def commitLatestCommit(self) -> str:
        return self._commit_latest

    @Property(str, notify=commitStateChanged)
    def commitChangelog(self) -> str:
        return self._commit_changelog

    @Property(bool, notify=commitStateChanged)
    def commitRestartRequired(self) -> bool:
        return self._commit_restart_required

    def _run_git_command(self, args, timeout: int = 60):
        return self._git_runner(
            self._commit_git_path,
            self._commit_repo_path,
            list(args),
            timeout,
        )

    def _start_commit_worker(self, action: str) -> None:
        worker = _CommitUpdateWorker(
            action,
            self._run_git_command,
            self._commit_branch,
            frozen=bool(getattr(sys, "frozen", False)),
            parent=self,
        )
        worker.completed.connect(self._on_commit_completed)
        self._commit_worker = worker
        worker.start()

    @Slot()
    def checkCommitUpdates(self) -> None:
        if self._commit_checking:
            return
        self._commit_checking = True
        self._commit_update_available = False
        self._commit_restart_required = False
        self._commit_changelog = ""
        self._commit_current = ""
        self._commit_latest = ""
        self._commit_status = QCoreApplication.translate(
            "CommitUpdateDialog", "Checking for updates..."
        )
        self.commitStateChanged.emit()
        self._start_commit_worker("check")

    @Slot()
    def applyCommitUpdate(self) -> None:
        if self._commit_checking or not self._commit_update_available:
            return
        self._commit_checking = True
        self._commit_restart_required = False
        self._commit_status = QCoreApplication.translate(
            "CommitUpdateDialog", "Updating..."
        )
        self.commitStateChanged.emit()
        self._start_commit_worker("update")

    @Slot(str, dict)
    def _on_commit_completed(self, action: str, result: dict) -> None:
        worker = self._commit_worker
        self._commit_worker = None
        if worker is not None:
            try:
                if worker.isRunning():
                    worker.wait(2000)
            except RuntimeError:
                pass
            worker.deleteLater()
        self._commit_checking = False
        result = result or {}
        status = str(result.get("status", "") or "")
        if action == "check":
            current = str(result.get("current_commit", "") or "")
            latest = str(result.get("latest_commit", "") or "")
            if current:
                self._commit_current = current
            if latest:
                self._commit_latest = latest
            if status == "up_to_date":
                self._commit_update_available = False
                self._commit_changelog = ""
                self._commit_status = QCoreApplication.translate(
                    "CommitUpdateDialog",
                    "You are running the latest version.",
                )
            elif status == "update_available":
                self._commit_update_available = True
                self._commit_changelog = str(
                    result.get("changelog", "") or ""
                )
                self._commit_status = QCoreApplication.translate(
                    "CommitUpdateDialog", "A new version is available!"
                ) + (f" ({latest})" if latest else "")
            else:
                self._commit_update_available = False
                self._commit_changelog = ""
                error = str(result.get("error_msg", "") or "")
                self._commit_status = QCoreApplication.translate(
                    "CommitUpdateDialog", "Update check failed"
                ) + (f"\n{error}" if error else "")
        else:
            if status == "success":
                commit = str(result.get("commit", "") or "")
                short = commit[:8] if commit else self._commit_latest
                if short:
                    self._commit_current = short
                    self._commit_latest = short
                self._commit_update_available = False
                self._commit_restart_required = True
                self._commit_status = (
                    QCoreApplication.translate(
                        "CommitUpdateDialog", "Update complete!"
                    )
                    + "\n"
                    + QCoreApplication.translate(
                        "CommitUpdateDialog", "Restart to apply changes?"
                    )
                )
            else:
                self._commit_restart_required = False
                error = str(result.get("error_msg", "") or "")
                self._commit_status = QCoreApplication.translate(
                    "CommitUpdateDialog", "Update check failed"
                ) + (f"\n{error}" if error else "")
        self.commitStateChanged.emit()

    @Slot()
    def requestRestart(self) -> None:
        if signal_has_receivers(self, "restartRequested"):
            self.restartRequested.emit()
            return
        self._commit_status = QCoreApplication.translate(
            "CommitUpdateDialog",
            "Restart the application manually to apply changes.",
        )
        self.commitStateChanged.emit()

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
        path = local_path(path)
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

    def _import_config(self, path: str) -> dict:
        if self._persist:
            return import_config(path)
        # ``persist=False`` means tests must never touch config/config.json.
        # utils.config.import_config always calls save_config(), so suppress
        # only that write while still applying the merge to in-memory pcfg.
        import utils.config as config_module

        original_save = config_module.save_config
        config_module.save_config = lambda: True
        try:
            return config_module.import_config(path)
        finally:
            config_module.save_config = original_save

    @Slot(str)
    def importConfig(self, path_value: str) -> None:
        path = local_path(path_value)
        if not path:
            return
        result = self._import_config(path)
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
