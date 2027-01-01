"""Locate the repository runtime environment for Agent-facing CLI/MCP tools.

The project ships/expects its dependencies in ``<repo>/ballontrans_pylibs_win``.
Agent entry points therefore refuse to rely on whatever system Python happened
to start them: they verify the repository environment exists and has PySide6,
and re-exec / launch commands with that interpreter.  When the environment is
absent or incomplete they print an actionable download prompt instead of a
cryptic import error.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ROOT_ENV_DIR = "ballontrans_pylibs_win"


class AgentRuntimeError(RuntimeError):
    """The repository runtime environment is missing or incomplete."""


def _creationflags() -> int:
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def clean_env(base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env["PYTHONNOUSERSITE"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def root_environment_python(repo_root: str | Path | None = None) -> Path:
    repo = Path(repo_root or REPO_ROOT).expanduser().resolve()
    env_dir = repo / ROOT_ENV_DIR
    if os.name == "nt":
        return env_dir / "python.exe"
    return env_dir / "bin" / "python"


def missing_environment_message(path: Path) -> str:
    return (
        f"未找到运行环境：缺少 {path}。\n"
        f"请先下载并解压与当前程序版本匹配的完整运行环境包到项目根目录"
        f"（{ROOT_ENV_DIR}/），然后再运行 Agent 工具。\n"
        f"Missing runtime environment: {path}. Download and extract the matching "
        f"complete environment package into the project root ({ROOT_ENV_DIR}/) first."
    )


def incomplete_environment_message(path: Path) -> str:
    return (
        f"运行环境不完整：{path} 无法导入 PySide6（QML 依赖）。\n"
        f"请先下载并解压最新完整运行环境包到项目根目录（{ROOT_ENV_DIR}/），"
        f"替换旧环境后再运行 Agent 工具。\n"
        f"Runtime environment is incomplete: {path} cannot import PySide6 (QML). "
        f"Download and extract the latest matching complete package into the "
        f"project root ({ROOT_ENV_DIR}/) first."
    )


def _has_pyside6(python: Path, repo_root: Path) -> bool:
    if not python.is_file():
        return False
    try:
        result = subprocess.run(
            [str(python), "-c", "import PySide6"],
            cwd=str(repo_root),
            env=clean_env(),
            capture_output=True,
            timeout=20,
            creationflags=_creationflags(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _current_has_pyside6() -> bool:
    try:
        from importlib.util import find_spec

        return find_spec("PySide6") is not None
    except Exception:
        return False


def _dev_fallback_candidates(repo: Path) -> list[Path]:
    """Development-worktree QML venvs (never required for released installs)."""
    parent_env = repo.parent / "BallonsTranslator-lite-qml-env" / "Scripts" / "python.exe"
    local_env = repo / ".venv" / "Scripts" / "python.exe"
    return [parent_env, local_env]


def resolve_runtime_python(
    repo_root: str | Path | None = None,
    *,
    env: dict[str, str] | None = None,
) -> Path:
    """Return an interpreter that can run the QML/Agent tools.

    Raises :class:`AgentRuntimeError` with a user-facing download prompt when
    the repository root environment is missing or cannot import PySide6.
    """
    repo = Path(repo_root or REPO_ROOT).expanduser().resolve()
    runtime_env = os.environ if env is None else env
    override = str(runtime_env.get("BALLONTRANS_AGENT_PYTHON") or "").strip()
    if override:
        candidate = Path(override).expanduser().resolve()
        if not candidate.is_file():
            raise AgentRuntimeError(
                f"BALLONTRANS_AGENT_PYTHON 指向不存在的解释器：{candidate}"
            )
        return candidate

    root_python = root_environment_python(repo)
    if not root_python.is_file():
        raise AgentRuntimeError(missing_environment_message(root_python))
    if _has_pyside6(root_python, repo):
        return root_python
    for candidate in _dev_fallback_candidates(repo):
        if candidate.is_file() and _has_pyside6(candidate, repo):
            return candidate
    raise AgentRuntimeError(incomplete_environment_message(root_python))


def ensure_cli_runtime(
    script_path: str | Path,
    argv: list[str] | None = None,
    repo_root: str | Path | None = None,
) -> None:
    """Re-exec a CLI script under the resolved QML runtime when necessary.

    The repository root environment must exist even if the current interpreter
    happens to have PySide6: released installs are expected to be self-contained.
    """
    repo = Path(repo_root or REPO_ROOT).expanduser().resolve()
    root_python = root_environment_python(repo)
    if not root_python.is_file():
        raise AgentRuntimeError(missing_environment_message(root_python))
    if _current_has_pyside6():
        return
    runtime = resolve_runtime_python(repo)
    if Path(sys.executable).resolve() == runtime.resolve():
        return
    # Preserve the caller working directory so relative path arguments behave
    # the same whether the CLI ran directly or re-executed under the runtime.
    result = subprocess.run(
        [str(runtime), str(Path(script_path).resolve()), *list(argv or [])],
        cwd=os.getcwd(),
        env=clean_env(),
    )
    raise SystemExit(result.returncode)
