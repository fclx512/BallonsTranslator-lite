"""QProcess bridge from the PySide6/QML process to the review-translation worker.

Mirrors ``ui_qml/inpaint_bridge.py``: the QML process stays pure PySide6 while
the LLM profile/openai client runs in the root bundled Python subprocess.

Protocol (stdout lines prefixed ``BT_REVIEW_TRANSLATE_EVENT ``)::

    started -> batch (zero or more) -> done

``batch`` events arrive progressively so the Translate Page floating column can
fill rows while later batches are still being generated.  A process without a
``done`` event is never treated as success.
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

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal, Slot

EVENT_PREFIX = "BT_REVIEW_TRANSLATE_EVENT "
PROTOCOL_VERSION = 1

_ENV_DROP_KEYS = (
    "PYTHONPATH",
    "PYTHONHOME",
    "QT_PLUGIN_PATH",
    "QT_QPA_PLATFORM_PLUGIN_PATH",
    "QML2_IMPORT_PATH",
    "QT_QUICK_CONTROLS_STYLE",
    "QT_QUICK_BACKEND",
)


class ReviewTranslateBridge(QObject):
    """Run one review-translation job at a time in a bundled-Python subprocess."""

    started = Signal(object)  # {"request_id", "page_name", ...}
    batch = Signal(object)  # {"request_id", "page_name", "blocks": {id: [cand]}, ...}
    finished = Signal(object)  # {"ok", "result", "error", "cancelled", "request_id"}
    runningChanged = Signal(bool)
    logMessage = Signal(str)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        repo_root: str | os.PathLike[str] | None = None,
        python_executable: str | os.PathLike[str] | None = None,
        worker_script: str | os.PathLike[str] | None = None,
        timeout_ms: int = 300000,
        command_override: Callable[
            [Path, dict[str, Any]], tuple[list[str], dict[str, str]]
        ]
        | None = None,
    ) -> None:
        super().__init__(parent)
        self._repo_root = (
            Path(repo_root).resolve()
            if repo_root
            else Path(__file__).resolve().parent.parent
        )
        self._python_executable = python_executable
        self._worker_script = worker_script
        self._timeout_ms = max(1000, int(timeout_ms))
        self._command_override = command_override
        self._process: QProcess | None = None
        self._work_dir: Path | None = None
        self._stdout_buffer = ""
        self._stderr_lines: deque[str] = deque(maxlen=40)
        self._done_event: dict[str, Any] | None = None
        self._launch_error = ""
        self._timed_out = False
        self._terminal_emitted = False
        self._last_error = ""
        self._timeout_timer = QTimer(self)
        self._timeout_timer.setSingleShot(True)
        self._timeout_timer.timeout.connect(self._on_timeout)
        self._cancel_requested = False

    def is_running(self) -> bool:
        return self._process is not None

    @property
    def running(self) -> bool:
        return self.is_running()

    @property
    def last_error(self) -> str:
        return self._last_error

    def stderr_tail(self, max_lines: int = 10) -> list[str]:
        return list(self._stderr_lines)[-max(1, int(max_lines)):]

    def resolve_python(self) -> str:
        if self._python_executable:
            return str(self._python_executable)
        override = os.environ.get("BT_QML_REVIEW_TRANSLATE_PYTHON", "").strip()
        if override:
            return override
        bundled = self._repo_root / "ballontrans_pylibs_win" / (
            "python.exe" if os.name == "nt" else "python"
        )
        if bundled.is_file():
            return str(bundled)
        return sys.executable

    def resolve_worker_script(self) -> str:
        if self._worker_script:
            return str(self._worker_script)
        return str(self._repo_root / "ui_qml" / "review_translate_worker.py")

    def _worker_env(self) -> dict[str, str]:
        env = os.environ.copy()
        for key in _ENV_DROP_KEYS:
            env.pop(key, None)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONNOUSERSITE"] = "1"
        env["BT_QML_REVIEW_TRANSLATE_WORKER"] = "1"
        return env

    def run(self, job: dict[str, Any]) -> bool:
        """Start one job; returns False when a job is already running."""
        if self._process is not None:
            self._last_error = "already-running"
            return False
        payload = dict(job or {})
        try:
            work_dir = Path(tempfile.mkdtemp(prefix="bt_review_translate_"))
        except Exception as exc:
            self._last_error = str(exc)
            self._emit_terminal(False, {}, f"Failed to create work dir: {exc}")
            return False
        payload["work_dir"] = str(work_dir)
        payload.setdefault("protocol_version", PROTOCOL_VERSION)
        config_data = payload.pop("config_data", None)
        if config_data is not None:
            try:
                (work_dir / "config.json").write_text(
                    json.dumps(config_data, ensure_ascii=False, default=str),
                    encoding="utf-8",
                )
            except Exception as exc:
                shutil.rmtree(work_dir, ignore_errors=True)
                self._last_error = str(exc)
                self._emit_terminal(False, {}, f"Failed to write config: {exc}")
                return False
            payload.setdefault("config_path", str(work_dir / "config.json"))
        self._work_dir = work_dir
        job_path = work_dir / "job.json"
        try:
            job_path.write_text(
                json.dumps(payload, ensure_ascii=False, default=str),
                encoding="utf-8",
            )
        except Exception as exc:
            self._cleanup_work_dir()
            self._last_error = str(exc)
            self._emit_terminal(False, {}, f"Failed to write job: {exc}")
            return False

        command = [
            self.resolve_python(),
            "-u",
            self.resolve_worker_script(),
            "--job",
            str(job_path),
        ]
        env = self._worker_env()
        if self._command_override is not None:
            try:
                command, env = self._command_override(work_dir, payload)
            except Exception as exc:
                self._cleanup_work_dir()
                self._emit_terminal(False, {}, f"Command override failed: {exc}")
                return False

        process = QProcess(self)
        self._process = process
        self._stdout_buffer = ""
        self._stderr_lines.clear()
        self._done_event = None
        self._launch_error = ""
        self._timed_out = False
        self._terminal_emitted = False
        self._cancel_requested = False

        process.readyReadStandardOutput.connect(self._on_stdout)
        process.readyReadStandardError.connect(self._on_stderr)
        process.finished.connect(self._on_process_finished)
        process.errorOccurred.connect(self._on_process_error)
        process.setWorkingDirectory(str(self._repo_root))
        process_env = QProcessEnvironment()
        for key, value in env.items():
            process_env.insert(str(key), str(value))
        process.setProcessEnvironment(process_env)
        self._timeout_timer.start(self._timeout_ms)
        process.start(command[0], command[1:])
        self.runningChanged.emit(True)
        self.started.emit(
            {
                "request_id": payload.get("request_id"),
                "page_name": payload.get("page_name") or "",
            }
        )
        return True

    # ── process slots ──────────────────────────────────────

    @Slot()
    def _on_stdout(self) -> None:
        process = self._process
        if process is None:
            return
        text = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._stdout_buffer += text
        while "\n" in self._stdout_buffer:
            line, self._stdout_buffer = self._stdout_buffer.split("\n", 1)
            self._handle_line(line.rstrip("\r"))

    @Slot()
    def _on_stderr(self) -> None:
        process = self._process
        if process is None:
            return
        text = bytes(process.readAllStandardError()).decode("utf-8", errors="replace")
        for line in text.splitlines():
            self._stderr_lines.append(line)
            self.logMessage.emit(line)

    def _handle_line(self, line: str) -> None:
        if not line:
            return
        if line.startswith(EVENT_PREFIX):
            try:
                event = json.loads(line[len(EVENT_PREFIX):])
            except Exception as exc:
                self.logMessage.emit(f"invalid worker event: {exc}")
                return
            if not isinstance(event, dict):
                return
            kind = event.get("type")
            if kind == "done":
                self._done_event = event
            elif kind == "batch":
                self.batch.emit(event)
            elif kind == "started":
                pass
            elif kind == "log":
                self.logMessage.emit(str(event.get("message") or ""))
        else:
            self.logMessage.emit(line)

    def cancel(self) -> bool:
        process = self._process
        if process is None or self._terminal_emitted:
            return False
        self._cancel_requested = True
        self._timeout_timer.stop()
        try:
            process.kill()
        except Exception as exc:
            self._last_error = str(exc)
        return True

    @Slot()
    def _on_process_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._launch_error = "Failed to start review translation worker"

    @Slot(int, QProcess.ExitStatus)
    def _on_process_finished(self, _exit_code: int, _status) -> None:
        if self._process is not None:
            self._on_stdout()
            self._on_stderr()
        if self._stdout_buffer:
            self._handle_line(self._stdout_buffer.rstrip("\r"))
            self._stdout_buffer = ""
        if self._terminal_emitted:
            return
        self._timeout_timer.stop()
        if self._cancel_requested:
            self._cancel_requested = False
            self._emit_terminal(False, {}, "", cancelled=True)
            return
        if self._timed_out:
            self._emit_terminal(False, {}, "Review translation timed out")
            return
        if self._launch_error:
            self._emit_terminal(False, {}, self._launch_error)
            return
        event = self._done_event
        if event is None:
            detail = "\n".join(self.stderr_tail(5))
            message = "Review translation worker exited without a done event"
            if detail:
                message += f": {detail}"
            self._emit_terminal(False, {}, message)
            return
        if event.get("ok"):
            result = event.get("result")
            result_dict = result if isinstance(result, dict) else {}
            result_dict["request_id"] = event.get("request_id")
            self._emit_terminal(True, result_dict, "")
        else:
            self._emit_terminal(
                False,
                {"request_id": event.get("request_id")},
                str(event.get("error") or "Review translation failed"),
            )

    @Slot()
    def _on_timeout(self) -> None:
        process = self._process
        if process is None or self._terminal_emitted:
            return
        self._timed_out = True
        self._last_error = "Review translation timed out"
        process.kill()
        QTimer.singleShot(
            1500, lambda: self._emit_terminal(False, {}, self._last_error)
        )

    def _emit_terminal(
        self, ok: bool, result: dict, error: str, *, cancelled: bool = False
    ) -> None:
        if self._terminal_emitted:
            return
        self._terminal_emitted = True
        self._timeout_timer.stop()
        self._last_error = "" if (ok or cancelled) else str(error or "Review translation failed")
        process, self._process = self._process, None
        if process is not None:
            try:
                process.deleteLater()
            except Exception:
                pass
        self._cleanup_work_dir()
        self.runningChanged.emit(False)
        self.finished.emit(
            {
                "ok": bool(ok),
                "result": dict(result or {}),
                "error": "" if ok else self._last_error,
                "cancelled": bool(cancelled),
            }
        )

    def _cleanup_work_dir(self) -> None:
        work_dir, self._work_dir = self._work_dir, None
        if work_dir is not None:
            try:
                shutil.rmtree(work_dir, ignore_errors=True)
            except Exception:
                pass


__all__ = ["EVENT_PREFIX", "ReviewTranslateBridge"]
