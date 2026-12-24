"""QProcess bridge from the PySide6/QML process to the headless pipeline worker.

The QML process runs on **PySide6 only**; the legacy pipeline (``ui/
pipeline_runner.py``, modules, torch, model files) needs PyQt6 / QtWidgets and
must stay out of this process.  ``PipelineBridge`` therefore spawns a separate
Python subprocess and exchanges newline-delimited JSON events over stdout:

    worker stdout:  BT_PIPE_EVENT {"type": "phase", ...}
                    plain log lines (forwarded through ``logMessage``)

The command is::

    <worker-python> -u ui_qml/qml_pipeline_worker.py --job <work_dir>/job.json

* **Worker interpreter**: bundled project Python
  (``ballontrans_pylibs_win/python.exe``) by default, overridable with the
  ``BT_QML_PIPELINE_PYTHON`` environment variable or ``python_executable=``.
* **Config isolation**: the job's program config is written to
  ``<work_dir>/config.json`` (a fresh temp directory); the real
  ``config/config.json`` is never touched.
* **Project isolation**: pass ``PipelineJob(copy_project=True)`` to run against
  a temporary copy of the project directory.
* **Environment**: the worker gets a cleaned environment (no QML
  ``PYTHONPATH`` / Qt plugin variables, ``QT_QPA_PLATFORM=offscreen``); its
  logs, cache and text styles stay in ``<work_dir>``.
* **Cancel**: the bridge creates ``cancel.flag`` for a cooperative stop and
  kills the process after ``cancel_grace_ms`` if it is still alive.  A process
  that exits without a ``done`` event is reported as a failure, never as
  success.

``DryRunPipelineBridge`` implements the same signal contract for the
standalone demo / state-machine smoke tests without launching a subprocess or
touching the filesystem.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from PySide6.QtCore import (
    QObject,
    QProcess,
    QProcessEnvironment,
    QTimer,
    Signal,
    Slot,
)

EVENT_PREFIX = "BT_PIPE_EVENT "
PROTOCOL_VERSION = 1
TASK_MODES = ("recognize", "translate", "inpaint", "render", "block")

# Environment keys owned by the PySide6/QML process that must not leak into
# the bundled PyQt6 worker (mixing Qt plugin trees or Python paths).
_ENV_DROP_KEYS = (
    "PYTHONPATH",
    "PYTHONHOME",
    "QT_PLUGIN_PATH",
    "QT_QPA_PLATFORM_PLUGIN_PATH",
    "QML2_IMPORT_PATH",
    "QT_QUICK_CONTROLS_STYLE",
    "QT_QUICK_BACKEND",
)


class PipelineStartError(RuntimeError):
    """The job could not be prepared or the worker could not be launched."""


@dataclass
class PipelineJob:
    """Everything the worker needs, independent of the QML controller state."""

    project_dir: str
    config_data: dict[str, Any] | None = None
    config_path: str | None = None
    project_json: str | None = None
    pages: list[str] | None = None
    task_mode: str = "recognize"
    overwrite: bool = False
    render_after_pipeline: bool = False
    copy_project: bool = False
    cpu: bool = False
    keep_work_dir: bool = False
    extra_env: dict[str, str] = field(default_factory=dict)
    payload: dict[str, Any] | None = None

    def normalized(self) -> "PipelineJob":
        mode = str(self.task_mode or "recognize")
        if mode not in TASK_MODES:
            raise PipelineStartError(f"Unsupported task mode: {mode}")
        pages = None if self.pages is None else [str(page) for page in self.pages]
        return PipelineJob(
            project_dir=str(self.project_dir or ""),
            config_data=self.config_data,
            config_path=self.config_path,
            project_json=self.project_json,
            pages=pages,
            task_mode=mode,
            overwrite=bool(self.overwrite),
            render_after_pipeline=bool(self.render_after_pipeline),
            copy_project=bool(self.copy_project),
            cpu=bool(self.cpu),
            keep_work_dir=bool(self.keep_work_dir),
            extra_env=dict(self.extra_env or {}),
            payload=dict(self.payload) if isinstance(self.payload, dict) else None,
        )


def _job_from_any(job: "PipelineJob | dict[str, Any]") -> PipelineJob:
    if isinstance(job, PipelineJob):
        return job.normalized()
    if isinstance(job, dict):
        known = {name for name in PipelineJob.__dataclass_fields__}
        payload = {key: value for key, value in job.items() if key in known}
        if "project_dir" not in payload:
            raise PipelineStartError("Pipeline job is missing 'project_dir'.")
        return PipelineJob(**payload).normalized()
    raise PipelineStartError("PipelineBridge.start expects a PipelineJob or dict.")


class PipelineBridge(QObject):
    """Manage one pipeline worker subprocess at a time."""

    started = Signal()
    progress = Signal(object)
    logMessage = Signal(str)
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    runningChanged = Signal(bool)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        repo_root: str | os.PathLike[str] | None = None,
        python_executable: str | os.PathLike[str] | None = None,
        worker_script: str | os.PathLike[str] | None = None,
        cancel_grace_ms: int = 1000,
        max_log_lines: int = 200,
        command_override: Callable[[Path, dict[str, Any]], tuple[list[str], dict[str, str]]] | None = None,
    ):
        super().__init__(parent)
        self._repo_root = Path(repo_root).resolve() if repo_root else Path(__file__).resolve().parent.parent
        self._python_executable = python_executable
        self._worker_script = worker_script
        self._cancel_grace_ms = max(0, int(cancel_grace_ms))
        self._command_override = command_override
        self._process: QProcess | None = None
        self._work_dir: Path | None = None
        self._work_dir_display = ""
        self._cancel_flag: Path | None = None
        self._cancel_requested = False
        self._terminal_emitted = False
        self._pending_done: dict[str, Any] | None = None
        self._last_error = ""
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._log_lines: deque[str] = deque(maxlen=max(1, int(max_log_lines)))
        self._cancel_timer = QTimer(self)
        self._cancel_timer.setSingleShot(True)
        self._cancel_timer.timeout.connect(self._force_terminate)
        self._done_kill_timer = QTimer(self)
        self._done_kill_timer.setSingleShot(True)
        self._done_kill_timer.timeout.connect(self._force_terminate)
        self._started_payload: dict[str, Any] = {}

    # ── introspection ────────────────────────────────────────

    def is_running(self) -> bool:
        return self._process is not None

    @property
    def running(self) -> bool:
        return self.is_running()

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def work_dir(self) -> str:
        return self._work_dir_display

    @property
    def started_payload(self) -> dict[str, Any]:
        return dict(self._started_payload)

    def log_tail(self, max_lines: int = 20) -> list[str]:
        lines = list(self._log_lines)
        return lines[-max(1, int(max_lines)):]

    # ── worker discovery ─────────────────────────────────────

    def resolve_python(self) -> str:
        if self._python_executable:
            return str(self._python_executable)
        env_override = os.environ.get("BT_QML_PIPELINE_PYTHON", "").strip()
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
        for candidate in (
            self._repo_root / "ui_qml" / "qml_pipeline_worker.py",
            self._repo_root / "scripts" / "qml_pipeline_worker.py",
        ):
            if candidate.is_file():
                return str(candidate)
        return str(self._repo_root / "ui_qml" / "qml_pipeline_worker.py")

    # ── start / cancel ───────────────────────────────────────

    def start(self, job: PipelineJob | dict[str, Any]) -> bool:
        """Prepare an isolated job and launch the worker process.

        Raises ``PipelineStartError`` on immediate validation/setup errors.
        The process failing to start is reported asynchronously through
        ``failed(str)``.
        """
        if self.is_running():
            raise PipelineStartError("A pipeline worker is already running.")
        spec_job = _job_from_any(job)
        if not spec_job.project_dir or not os.path.exists(spec_job.project_dir):
            raise PipelineStartError(f"Project not found: {spec_job.project_dir}")
        if spec_job.config_data is None and not spec_job.config_path:
            raise PipelineStartError("Pipeline job has neither config_data nor config_path.")
        if spec_job.config_path and not os.path.isfile(spec_job.config_path):
            raise PipelineStartError(f"Config file not found: {spec_job.config_path}")

        work_dir = Path(tempfile.mkdtemp(prefix="btl_qml_pipeline_")).resolve()
        try:
            job_spec, program, args, env = self._materialize_job(spec_job, work_dir)
        except Exception:
            if not spec_job.keep_work_dir:
                shutil.rmtree(work_dir, ignore_errors=True)
            raise

        self._work_dir = work_dir
        self._work_dir_display = str(work_dir)
        self._current_keep_work_dir = bool(spec_job.keep_work_dir)
        self._cancel_flag = Path(job_spec["cancel_flag"])
        self._cancel_requested = False
        self._terminal_emitted = False
        self._pending_done = None
        self._last_error = ""
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._log_lines.clear()
        self._started_payload = {}

        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        process.setWorkingDirectory(str(self._repo_root))
        process.setProcessEnvironment(env)
        process.readyReadStandardOutput.connect(self._on_ready_stdout)
        process.readyReadStandardError.connect(self._on_ready_stderr)
        process.finished.connect(self._on_process_finished)
        process.errorOccurred.connect(self._on_process_error)
        process.started.connect(self._on_process_started)
        self._process = process
        self.runningChanged.emit(True)
        process.start(program, args)
        return True

    def cancel(self) -> None:
        """Request cancellation: cancel flag first, kill after the grace period."""
        if self._process is None:
            return
        if self._cancel_requested:
            return
        self._cancel_requested = True
        if self._cancel_flag is not None:
            try:
                self._cancel_flag.write_text("cancel\n", encoding="utf-8")
            except OSError:
                pass
        if self._cancel_grace_ms <= 0:
            self._force_terminate()
        else:
            self._cancel_timer.start(self._cancel_grace_ms)

    def wait_for_finished(self, timeout_ms: int = 5000) -> bool:
        """Block (processing no events) until the worker exits; tests/teardown helper."""
        if self._process is None:
            return True
        try:
            return bool(self._process.waitForFinished(int(timeout_ms)))
        except Exception:
            return False

    # ── job materialization ──────────────────────────────────

    def _materialize_job(
        self, job: PipelineJob, work_dir: Path
    ) -> tuple[dict[str, Any], str, list[str], QProcessEnvironment]:
        project_source = Path(job.project_dir).resolve()
        project_json = job.project_json
        if project_source.is_file():
            if project_source.suffix.lower() == ".json":
                project_json = project_source.name
                project_source = project_source.parent
            else:
                raise PipelineStartError(
                    f"Project path must be a directory or project JSON: {job.project_dir}"
                )
        if not project_source.is_dir():
            raise PipelineStartError(f"Project directory not found: {job.project_dir}")

        project_dir = str(project_source)
        if job.copy_project:
            # Keep the directory basename: ProjImgTrans names its JSON
            # ``imgtrans_<basename>.json``, so a renamed copy would silently
            # open as a brand-new project without page blocks.
            copy_root = work_dir / "project" / project_source.name
            copy_root.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(project_source, copy_root)
            project_dir = str(copy_root)

        config_target = work_dir / "config.json"
        if job.config_data is not None:
            try:
                text = json.dumps(job.config_data, ensure_ascii=False, indent=2)
            except TypeError as exc:
                raise PipelineStartError(f"Config snapshot is not JSON serializable: {exc}") from exc
            config_target.write_text(text, encoding="utf-8")
        else:
            shutil.copyfile(str(job.config_path), str(config_target))

        cancel_flag = work_dir / "cancel.flag"
        job_path = work_dir / "job.json"
        job_spec: dict[str, Any] = {
            "protocol_version": PROTOCOL_VERSION,
            "config_path": str(config_target),
            "project_dir": project_dir,
            "project_json": project_json,
            "pages": job.pages,
            "task_mode": job.task_mode,
            "overwrite": job.overwrite,
            "render_after_pipeline": job.render_after_pipeline,
            "work_dir": str(work_dir),
            "cancel_flag": str(cancel_flag),
            "payload": job.payload if isinstance(job.payload, dict) else None,
        }
        job_path.write_text(json.dumps(job_spec, ensure_ascii=False, indent=2), encoding="utf-8")

        env = self._build_environment(job)
        if self._command_override is not None:
            command, extra_env = self._command_override(job_path, job_spec)
            for key, value in (extra_env or {}).items():
                env.insert(str(key), str(value))
            if not command:
                raise PipelineStartError("command_override returned an empty command.")
            return job_spec, str(command[0]), [str(part) for part in command[1:]], env

        python_exe = self.resolve_python()
        worker_script = self.resolve_worker_script()
        if not os.path.isfile(python_exe):
            raise PipelineStartError(f"Worker Python interpreter not found: {python_exe}")
        if not os.path.isfile(worker_script):
            raise PipelineStartError(f"Pipeline worker script not found: {worker_script}")
        return job_spec, python_exe, ["-u", worker_script, "--job", str(job_path)], env

    def _build_environment(self, job: PipelineJob) -> QProcessEnvironment:
        values = dict(os.environ)
        for key in _ENV_DROP_KEYS:
            values.pop(key, None)
        values.update(
            {
                "QT_QPA_PLATFORM": "offscreen",
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUNBUFFERED": "1",
                "PYTHONNOUSERSITE": "1",
                "BALLOONTRANS_QML_WORKER": "1",
            }
        )
        if job.cpu:
            values["BALLOONTRANS_CPU_ONLY"] = "1"
        values.update({str(k): str(v) for k, v in job.extra_env.items()})
        env = QProcessEnvironment()
        for key, value in values.items():
            env.insert(key, value)
        return env

    # ── QProcess slots ───────────────────────────────────────

    @Slot()
    def _on_process_started(self) -> None:
        self.started.emit()

    @Slot()
    def _on_ready_stdout(self) -> None:
        process = self._process
        if process is None:
            return
        text = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._stdout_buffer += text.replace("\r\n", "\n").replace("\r", "\n")
        while "\n" in self._stdout_buffer:
            line, self._stdout_buffer = self._stdout_buffer.split("\n", 1)
            self._consume_stdout_line(line)

    @Slot()
    def _on_ready_stderr(self) -> None:
        process = self._process
        if process is None:
            return
        text = bytes(process.readAllStandardError()).decode("utf-8", errors="replace")
        self._stderr_buffer += text.replace("\r\n", "\n").replace("\r", "\n")
        while "\n" in self._stderr_buffer:
            line, self._stderr_buffer = self._stderr_buffer.split("\n", 1)
            self._consume_stderr_line(line)

    def _consume_stdout_line(self, line: str) -> None:
        stripped = line.strip()
        if not stripped:
            return
        if stripped.startswith(EVENT_PREFIX):
            payload = stripped[len(EVENT_PREFIX):].strip()
            try:
                event = json.loads(payload)
            except json.JSONDecodeError:
                self._push_log(stripped)
                return
            if isinstance(event, dict):
                self._handle_event(event)
            return
        self._push_log(line.rstrip())

    def _consume_stderr_line(self, line: str) -> None:
        stripped = line.rstrip()
        if stripped:
            self._push_log(stripped)

    def _push_log(self, line: str) -> None:
        if not line:
            return
        self._log_lines.append(line)
        self.logMessage.emit(line)

    def _handle_event(self, event: dict[str, Any]) -> None:
        kind = str(event.get("type") or "")
        if kind == "log":
            message = str(event.get("message") or "")
            if message:
                self._push_log(message)
            return
        if kind == "done":
            self._handle_done(event)
            return
        if kind == "started":
            self._started_payload = dict(event)
        if kind in ("started", "phase", "page"):
            self.progress.emit(event)

    def _handle_done(self, event: dict[str, Any]) -> None:
        """Remember the terminal event; emit after the process really exits."""
        if self._pending_done is not None or self._terminal_emitted:
            return
        self._pending_done = dict(event)
        # Safety net: if the worker prints done but hangs on teardown, kill it.
        self._done_kill_timer.start(2000)

    @Slot(int, QProcess.ExitStatus)
    def _on_process_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        process = self._process
        self._cancel_timer.stop()
        self._done_kill_timer.stop()
        if process is not None:
            self._drain_process_output(process)
            process.deleteLater()
        self._process = None
        old_work_dir = self._work_dir
        old_keep = bool(self._current_keep_work_dir)
        self._work_dir = None
        if self._pending_done is not None:
            self._emit_pending_done()
        self._emit_terminal_if_needed(exit_code, exit_status)
        if old_work_dir is not None and not old_keep:
            shutil.rmtree(old_work_dir, ignore_errors=True)
        if self._process is None:
            self.runningChanged.emit(False)

    def _emit_pending_done(self) -> None:
        event = self._pending_done
        self._pending_done = None
        if event is None or self._terminal_emitted:
            return
        self._terminal_emitted = True
        status = str(event.get("status") or "failed")
        message = str(event.get("message") or "")
        summary = event.get("summary") or {}
        if not isinstance(summary, dict):
            summary = {"value": summary}
        if status == "succeeded":
            self.finished.emit(summary)
        elif status == "cancelled":
            self.cancelled.emit()
        else:
            self._last_error = message or "Pipeline failed."
            self.failed.emit(self._last_error)

    def _drain_process_output(self, process: QProcess) -> None:
        try:
            remaining = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
            if remaining:
                self._stdout_buffer += remaining.replace("\r\n", "\n").replace("\r", "\n")
            while "\n" in self._stdout_buffer:
                line, self._stdout_buffer = self._stdout_buffer.split("\n", 1)
                self._consume_stdout_line(line)
            if self._stdout_buffer.strip():
                self._consume_stdout_line(self._stdout_buffer)
            self._stdout_buffer = ""
        except Exception:
            pass
        try:
            remaining = bytes(process.readAllStandardError()).decode("utf-8", errors="replace")
            if remaining:
                self._stderr_buffer += remaining.replace("\r\n", "\n").replace("\r", "\n")
            while "\n" in self._stderr_buffer:
                line, self._stderr_buffer = self._stderr_buffer.split("\n", 1)
                self._consume_stderr_line(line)
            if self._stderr_buffer.strip():
                self._consume_stderr_line(self._stderr_buffer)
            self._stderr_buffer = ""
        except Exception:
            pass

    def _emit_terminal_if_needed(
        self, exit_code: int, exit_status: QProcess.ExitStatus
    ) -> None:
        if self._terminal_emitted:
            return
        self._terminal_emitted = True
        if self._cancel_requested:
            self.cancelled.emit()
            return
        tail = self.log_tail(8)
        details = f"Worker process exited with code {exit_code}"
        if exit_status != QProcess.ExitStatus.NormalExit:
            details += " (crashed)"
        if tail:
            details += ":\n" + "\n".join(tail)
        self._last_error = details
        self.failed.emit(details)

    @Slot(QProcess.ProcessError)
    def _on_process_error(self, error: QProcess.ProcessError) -> None:
        if error != QProcess.ProcessError.FailedToStart:
            return
        process = self._process
        message = ""
        if process is not None:
            message = process.errorString()
            process.deleteLater()
        self._process = None
        self._cancel_timer.stop()
        self._done_kill_timer.stop()
        old_work_dir = self._work_dir
        old_keep = bool(self._current_keep_work_dir)
        self._work_dir = None
        if not self._terminal_emitted:
            self._terminal_emitted = True
            self._last_error = f"Failed to start pipeline worker: {message or 'unknown error'}"
            self.failed.emit(self._last_error)
        if old_work_dir is not None and not old_keep:
            shutil.rmtree(old_work_dir, ignore_errors=True)
        if self._process is None:
            self.runningChanged.emit(False)

    def _force_terminate(self) -> None:
        process = self._process
        if process is not None:
            try:
                process.kill()
            except Exception:
                pass

    # track keep_work_dir of the active job for cleanup decisions
    _current_keep_work_dir: bool = False


class DryRunPipelineBridge(QObject):
    """In-process fake bridge used by the standalone demo and state-machine tests.

    It never launches a process or touches files.  ``progress`` / ``finished``
    / ``failed`` / ``cancelled`` follow the same payload shape as
    ``PipelineBridge`` so ``RunPipelineController`` exercises the real state
    machine.  Tests can inject ``fail_message`` or ``hold_ms`` to cover failure
    and cancellation.
    """

    started = Signal()
    progress = Signal(object)
    logMessage = Signal(str)
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    runningChanged = Signal(bool)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        step_ms: int = 20,
        fail_message: str = "",
        hold_ms: int = 0,
        pages_override: Iterable[str] | None = None,
    ):
        super().__init__(parent)
        self._step_ms = max(0, int(step_ms))
        self._fail_message = str(fail_message or "")
        self._hold_ms = max(0, int(hold_ms))
        self._pages_override = None if pages_override is None else [str(p) for p in pages_override]
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)
        self._running = False
        self._cancel_requested = False
        self._pages: list[str] = []
        self._task_mode = "recognize"
        self._project_dir = ""
        self._index = 0
        self._phase = "hold"
        self._completed: list[str] = []
        self._started_once = False

    def is_running(self) -> bool:
        return self._running

    @property
    def running(self) -> bool:
        return self._running

    def start(self, job: PipelineJob | dict[str, Any]) -> bool:
        if self._running:
            raise PipelineStartError("A pipeline worker is already running.")
        payload = job if isinstance(job, dict) else job.__dict__
        project_dir = str(payload.get("project_dir") or "")
        if not project_dir:
            raise PipelineStartError("Dry run job is missing 'project_dir'.")
        self._project_dir = project_dir
        self._task_mode = str(payload.get("task_mode") or "recognize")
        raw_pages = payload.get("pages")
        pages = self._pages_override if self._pages_override is not None else raw_pages
        if pages is None:
            pages = ["page_001.png"]
        self._pages = [str(page) for page in pages]
        if not self._pages:
            raise PipelineStartError("No pages selected.")
        self._running = True
        self._cancel_requested = False
        self._index = 0
        self._completed = []
        self._started_once = False
        self._phase = "hold" if self._hold_ms > 0 or self._fail_message else "work"
        self.runningChanged.emit(True)
        if self._hold_ms > 0 or self._fail_message:
            self._timer.start(self._hold_ms or 1)
        else:
            self._timer.start(self._step_ms)
        return True

    def cancel(self) -> None:
        if not self._running:
            return
        self._cancel_requested = True
        if self._timer.isActive():
            self._timer.stop()
        self._timer.start(min(self._step_ms, 10))

    def wait_for_finished(self, timeout_ms: int = 5000) -> bool:
        return not self._running

    def log_tail(self, max_lines: int = 20) -> list[str]:
        return []

    def _finish_progress(self, fraction: float, page: str = "", state: str = "") -> None:
        self.progress.emit(
            {
                "type": "page",
                "page": page,
                "pageIndex": self._index,
                "pageCount": len(self._pages),
                "state": state,
                "completed": len(self._completed),
                "fraction": fraction,
                "dryRun": True,
            }
        )

    def _tick(self) -> None:
        if not self._running:
            return
        if self._cancel_requested:
            self._running = False
            self.runningChanged.emit(False)
            self.cancelled.emit()
            return
        if not self._started_once:
            self._started_once = True
            self.started.emit()
            self.progress.emit(
                {
                    "type": "started",
                    "taskMode": self._task_mode,
                    "pages": list(self._pages),
                    "pageCount": len(self._pages),
                    "projectDir": self._project_dir,
                    "dryRun": True,
                }
            )
            self.progress.emit(
                {
                    "type": "phase",
                    "phase": "prepare",
                    "state": "running",
                    "page": "",
                    "pageIndex": 0,
                    "pageCount": len(self._pages),
                    "completed": 0,
                    "fraction": 0.0,
                    "dryRun": True,
                }
            )
            if self._fail_message:
                self._running = False
                self.runningChanged.emit(False)
                self.failed.emit(self._fail_message)
                return
            self._timer.start(self._step_ms)
            return
        if self._index >= len(self._pages):
            self._running = False
            self.runningChanged.emit(False)
            summary = {
                "taskMode": self._task_mode,
                "projectDir": self._project_dir,
                "resultDir": os.path.join(self._project_dir, "result"),
                "pages": list(self._pages),
                "pageCount": len(self._pages),
                "completed": list(self._completed),
                "skipped": [],
                "failed": {},
                "errors": [],
                "applied": len(self._completed),
                "blocks": 0,
                "rendered": [],
                "cancelled": False,
                "elapsed": 0.0,
                "dryRun": True,
            }
            self.finished.emit(summary)
            return
        page = self._pages[self._index]
        total = len(self._pages)
        self._index += 1
        fraction = (self._index - 1) / total if total else 0.0
        self.logMessage.emit(f"[dry-run] {self._task_mode}: page {self._index}/{total} ({page})")
        self._finish_progress(fraction, page, "running")
        self._completed.append(page)
        self._finish_progress(self._index / total if total else 1.0, page, "done")
        self._timer.start(self._step_ms)
