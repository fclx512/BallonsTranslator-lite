"""Subprocess bridge for legacy module parameter actions (flush / pushbtn).

The QML process must stay on PySide6 only: live module classes import torch
and the legacy stack, so ``PipelineController`` delegates actions that need a
real module instance to :class:`ModuleActionBridge`.  It spawns the bundled
Python interpreter with :mod:`ui_qml.qml_module_worker` and exchanges one JSON
``done`` event over stdout.

Flush for the ysgyolo detector family has a pure-Python fast path in
:func:`local_flush_options` (it only scans ``data/models``); everything else
goes through the worker, which calls the legacy module's ``flush()`` or
``updateParam()``.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from collections import deque
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import (
    QCoreApplication,
    QObject,
    QProcess,
    QProcessEnvironment,
    QTimer,
    Signal,
    Slot,
)

from utils import shared

EVENT_PREFIX = "BT_MODULE_EVENT "

# Mirrors modules/textdetector/detector_ysg.py so the fast path stays pure
# Python (no torch / legacy imports in the QML process).
_YSGYOLO_PREFIXES = ("ysgyolo", "ultralyticsyolo")
_YSGYOLO_DEFAULT_CKPTS = (
    "ysgyolo_yolo26_2.0.pt",
    "ysgyolo_yolo26OBB_2.0.pt",
)
_YSGYOLO_MODULES = frozenset({"ysgyolo", "ysg_ctd"})

# Environment keys owned by the PySide6/QML process that must not leak into
# the bundled PyQt6 worker.
_ENV_DROP_KEYS = (
    "PYTHONPATH",
    "PYTHONHOME",
    "QT_PLUGIN_PATH",
    "QT_QPA_PLATFORM_PLUGIN_PATH",
    "QML2_IMPORT_PATH",
    "QT_QUICK_CONTROLS_STYLE",
    "QT_QUICK_BACKEND",
)


def find_ysgyolo_model_paths(model_dir: str) -> list[str]:
    """Return ysgyolo checkpoint names in ``model_dir`` (defaults first).

    Bare filenames relative to ``data/models``, matching
    ``modules/textdetector/detector_ysg.py::find_model_paths``.
    """
    ordered = list(_YSGYOLO_DEFAULT_CKPTS)
    try:
        names = sorted(os.listdir(model_dir))
    except OSError:
        return ordered
    for name in names:
        if name.startswith(_YSGYOLO_PREFIXES) and name not in ordered:
            ordered.append(name)
    return ordered


def local_flush_options(
    stage: str,
    module: str,
    param_key: str,
    *,
    program_path: str | None = None,
) -> list[str] | None:
    """Pure-Python refresh for known model-path selectors.

    Returns ``None`` when the request is not covered by the local fast path
    (caller should use the subprocess worker instead).
    """
    if stage != "textdetector" or param_key != "model path":
        return None
    if module not in _YSGYOLO_MODULES:
        return None
    root = program_path or shared.PROGRAM_PATH
    return find_ysgyolo_model_paths(os.path.join(root, "data", "models"))


class ModuleActionBridge(QObject):
    """Run one flush/pushbtn action at a time in a bundled-Python subprocess."""

    started = Signal(str, str, str)  # action, stage, key
    finished = Signal(str, str, str, bool, object, str)
    # action, stage, key, ok, result, error
    runningChanged = Signal(bool)
    logMessage = Signal(str)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        repo_root: str | os.PathLike[str] | None = None,
        python_executable: str | os.PathLike[str] | None = None,
        worker_script: str | os.PathLike[str] | None = None,
        timeout_ms: int = 60000,
        command_override: Callable[[str, dict[str, Any]], tuple[list[str], dict[str, str] | None]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._repo_root = (
            Path(repo_root).resolve()
            if repo_root
            else Path(__file__).resolve().parent.parent
        )
        self._python_executable = python_executable
        self._worker_script = worker_script
        self._timeout_ms = max(1, int(timeout_ms))
        self._command_override = command_override
        self._process: QProcess | None = None
        self._request_dir: str = ""
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._stderr_tail: deque[str] = deque(maxlen=30)
        self._done_event: dict[str, Any] | None = None
        self._action = ""
        self._stage = ""
        self._key = ""
        self._timed_out = False
        self._launch_error = ""
        self._terminal = False
        self._last_error = ""
        self._timeout_timer = QTimer(self)
        self._timeout_timer.setSingleShot(True)
        self._timeout_timer.timeout.connect(self._on_timeout)
        self._force_timer = QTimer(self)
        self._force_timer.setSingleShot(True)
        self._force_timer.timeout.connect(self._on_force_timeout)

    # ── introspection ───────────────────────────────────────

    def is_running(self) -> bool:
        return self._process is not None

    @property
    def running(self) -> bool:
        return self.is_running()

    @property
    def last_error(self) -> str:
        return self._last_error

    def stderr_tail(self, max_lines: int = 10) -> list[str]:
        return list(self._stderr_tail)[-max(1, int(max_lines)):]

    # ── configuration seams ────────────────────────────────

    def set_timeout_ms(self, timeout_ms: int) -> None:
        self._timeout_ms = max(1, int(timeout_ms))

    def resolve_python(self) -> str:
        if self._python_executable:
            return str(self._python_executable)
        env_override = os.environ.get("BT_QML_MODULE_PYTHON", "").strip()
        if env_override:
            return env_override
        bundled = self._repo_root / "ballontrans_pylibs_win" / (
            "python.exe" if os.name == "nt" else "python"
        )
        if bundled.is_file():
            return str(bundled)
        return sys.executable

    def resolve_worker_script(self) -> str:
        if self._worker_script:
            return str(self._worker_script)
        return str(self._repo_root / "ui_qml" / "qml_module_worker.py")

    def _worker_env(self) -> dict[str, str]:
        env = os.environ.copy()
        for key in _ENV_DROP_KEYS:
            env.pop(key, None)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["PYTHONIOENCODING"] = "utf-8"
        env["BT_QML_MODULE_WORKER"] = "1"
        return env

    # ── public actions ─────────────────────────────────────

    def run_flush(
        self,
        stage: str,
        module: str,
        param_key: str,
        *,
        extra: dict[str, Any] | None = None,
    ) -> bool:
        request = dict(extra or {})
        request.update(
            {
                "action": "flush",
                "stage": str(stage),
                "module": str(module),
                "param_key": str(param_key),
            }
        )
        return self._start("flush", stage, param_key, request)

    def run_pushbtn(
        self,
        stage: str,
        module: str,
        param_key: str,
        *,
        content: Any = "",
        params: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> bool:
        request = dict(extra or {})
        request.update(
            {
                "action": "pushbtn",
                "stage": str(stage),
                "module": str(module),
                "param_key": str(param_key),
                "content": content,
                "params": params or {},
            }
        )
        return self._start("pushbtn", stage, param_key, request)

    def cancel(self) -> None:
        if self._process is None:
            return
        self._timed_out = False
        self._process.kill()

    # ── start / lifecycle ────────────────────

    def _start(
        self, action: str, stage: str, key: str, request: dict[str, Any]
    ) -> bool:
        if self._process is not None:
            self._last_error = QCoreApplication.translate("ModuleConfigParseWidget", "Another module action is already running.")
            return False
        self._last_error = ""
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._stderr_tail.clear()
        self._done_event = None
        self._timed_out = False
        self._launch_error = ""
        self._terminal = False
        self._action = str(action)
        self._stage = str(stage)
        self._key = str(key)

        request_dir = tempfile.mkdtemp(prefix="btl_qml_mod_")
        self._request_dir = request_dir
        request_path = os.path.join(request_dir, "request.json")
        try:
            with open(request_path, "w", encoding="utf-8") as handle:
                json.dump(request, handle, ensure_ascii=False, default=str)
        except Exception as exc:  # noqa: BLE001
            self._cleanup_request_dir()
            self._last_error = str(exc)
            return False

        if self._command_override is not None:
            try:
                program, env = self._command_override(request_path, request)
                command = [str(part) for part in program]
            except Exception as exc:  # noqa: BLE001
                self._cleanup_request_dir()
                self._last_error = str(exc)
                return False
        else:
            python = self.resolve_python()
            worker = self.resolve_worker_script()
            if not os.path.isfile(python):
                self._cleanup_request_dir()
                self._last_error = QCoreApplication.translate(
                    "ModuleConfigParseWidget",
                    "The module worker Python interpreter was not found.",
                )
                return False
            if not os.path.isfile(worker):
                self._cleanup_request_dir()
                self._last_error = QCoreApplication.translate("ModuleConfigParseWidget", "The module worker script was not found.")
                return False
            command = [python, "-u", worker, "--request", request_path]
            env = self._worker_env()

        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        process.setWorkingDirectory(str(self._repo_root))
        process_env = QProcessEnvironment()
        for name, value in (env or self._worker_env()).items():
            process_env.insert(str(name), str(value))
        process.setProcessEnvironment(process_env)
        process.readyReadStandardOutput.connect(self._on_stdout_ready)
        process.readyReadStandardError.connect(self._on_stderr_ready)
        process.finished.connect(self._on_process_finished)
        process.errorOccurred.connect(self._on_process_error)
        self._process = process
        self.runningChanged.emit(True)
        self.started.emit(self._action, self._stage, self._key)
        self._timeout_timer.start(self._timeout_ms)
        try:
            process.start(command[0], command[1:])
        except Exception as exc:  # noqa: BLE001
            self._launch_error = str(exc)
            self._finalize(False, None, self._launch_error)
            return False
        return True

    # ── process signals ────────────────────────────────────

    @Slot()
    def _on_stdout_ready(self) -> None:
        process = self._process
        if process is None:
            return
        text = bytes(process.readAllStandardOutput()).decode("utf-8", "replace")
        if not text:
            return
        self._stdout_buffer += text
        while "\n" in self._stdout_buffer:
            line, self._stdout_buffer = self._stdout_buffer.split("\n", 1)
            line = line.rstrip("\r")
            if not line.strip():
                continue
            if line.startswith(EVENT_PREFIX):
                try:
                    payload = json.loads(line[len(EVENT_PREFIX):])
                except Exception:
                    self.logMessage.emit(line)
                    continue
                kind = str(payload.get("type", ""))
                if kind == "done":
                    self._done_event = payload
                elif kind == "log":
                    self.logMessage.emit(str(payload.get("message", "")))
                continue
            self.logMessage.emit(line)

    @Slot()
    def _on_stderr_ready(self) -> None:
        process = self._process
        if process is None:
            return
        text = bytes(process.readAllStandardError()).decode("utf-8", "replace")
        if not text:
            return
        self._stderr_buffer += text
        while "\n" in self._stderr_buffer:
            line, self._stderr_buffer = self._stderr_buffer.split("\n", 1)
            line = line.rstrip("\r")
            if line.strip():
                self._stderr_tail.append(line)

    @Slot(int, object)
    def _on_process_finished(self, exit_code: int, _exit_status) -> None:
        if self._terminal:
            return
        self._drain_pipes()
        done = self._done_event
        if done is not None:
            ok = bool(done.get("ok"))
            result = done.get("result")
            error = str(done.get("error", "") or "")
            self._finalize(ok, result, error)
            return
        if self._timed_out:
            self._finalize(False, None, QCoreApplication.translate("ModuleConfigParseWidget", "Module action timed out."))
            return
        if self._launch_error:
            self._finalize(False, None, self._launch_error)
            return
        detail = self.stderr_tail(3)
        message = QCoreApplication.translate("ModuleConfigParseWidget", "The module worker exited unexpectedly.")
        if detail:
            message += "\n" + "\n".join(detail)
        elif exit_code:
            message += f" (exit code {exit_code})"
        self._finalize(False, None, message)

    @Slot(object)
    def _on_process_error(self, error) -> None:
        if self._terminal:
            return
        if error == QProcess.ProcessError.FailedToStart:
            self._launch_error = QCoreApplication.translate("ModuleConfigParseWidget", "The module worker failed to start.")
            if self._process is not None:
                self._finalize(False, None, self._launch_error)
            return
        self._stderr_tail.append(str(error))

    def _drain_pipes(self) -> None:
        process = self._process
        if process is None:
            return
        self._on_stdout_ready()
        self._on_stderr_ready()

    @Slot()
    def _on_timeout(self) -> None:
        if self._process is None or self._terminal:
            return
        self._timed_out = True
        try:
            self._process.kill()
        except Exception:
            pass
        self._force_timer.start(500)

    @Slot()
    def _on_force_timeout(self) -> None:
        if self._process is None or self._terminal:
            return
        self._finalize(False, None, QCoreApplication.translate("ModuleConfigParseWidget", "Module action timed out."))

    # ── finish / cleanup ───────────────────────────────────

    def _finalize(self, ok: bool, result: Any, error: str) -> None:
        if self._terminal:
            return
        self._terminal = True
        self._timeout_timer.stop()
        self._force_timer.stop()
        if ok:
            self._last_error = ""
        else:
            self._last_error = str(error or "")
        action, stage, key = self._action, self._stage, self._key
        process = self._process
        self._process = None
        if process is not None:
            try:
                if process.state() != QProcess.ProcessState.NotRunning:
                    process.kill()
                    process.waitForFinished(300)
            except Exception:
                pass
            try:
                process.deleteLater()
            except Exception:
                pass
        self._cleanup_request_dir()
        self.runningChanged.emit(False)
        self.finished.emit(action, stage, key, bool(ok), result, str(error or ""))

    def _cleanup_request_dir(self) -> None:
        directory = self._request_dir
        self._request_dir = ""
        if not directory:
            return
        try:
            shutil.rmtree(directory, ignore_errors=True)
        except Exception:
            pass
