"""Headless preprocessing runner for Agent work directories.

Pure stdlib orchestration used by ``tools/agent_typeset.py preprocess``:

1. build an isolated config file in ``<work>/preprocess/config.json``
   (never touches the user's ``config/config.json``);
2. for each requested stage (default ``recognize,inpaint``), write a job JSON
   and invoke ``ui_qml/qml_pipeline_worker.py`` with the repository-root
   pipeline interpreter (``ballontrans_pylibs_win/python.exe``, which owns
   PyQt6 + model modules), matching the QML ``PipelineBridge`` worker protocol;
3. aggregate worker ``done`` summaries into ``<work>/preprocess.json``.

The project directory is a normal Ballon project (usually the skeleton made by
``prepare`` from a pure-image directory); the worker performs detect / OCR /
inpaint / optional translation in place on that project copy.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent.parent
ROOT_ENV_DIR = "ballontrans_pylibs_win"
EVENT_PREFIX = "BT_PIPE_EVENT "
STAGE_ORDER = ("recognize", "inpaint", "translate")
DEFAULT_STAGES = ("recognize", "inpaint")
# Huge diffusion inpainters: CUDA-only and never run in parallel with another
# heavy GPU job (they peak around 9.4 GB VRAM on a 12 GB card).
HEAVY_GPU_INPAINTERS = frozenset({"qwen-image-2-1-turbo"})
_IMG_EXTS = frozenset({".bmp", ".jpg", ".jpeg", ".png", ".webp", ".jxl"})
_ENV_DROP_KEYS = (
    "PYTHONPATH",
    "PYTHONHOME",
    "QT_PLUGIN_PATH",
    "QT_QPA_PLATFORM_PLUGIN_PATH",
    "QML2_IMPORT_PATH",
    "QT_QUICK_CONTROLS_STYLE",
    "QT_QUICK_BACKEND",
    # The PySide6 CLI process exports QT_API=pyside6 once ui_qml is imported;
    # the pipeline environment only ships PyQt6, so qtpy must re-detect there.
    "QT_API",
    "FORCE_QT_API",
)
_CONFIG_OVERRIDE_KEYS = {
    "detector": "textdetector",
    "ocr": "ocr",
    "inpainter": "inpainter",
    "translator": "translator",
    "source_lang": "translate_source",
    "target_lang": "translate_target",
}


class PreprocessError(ValueError):
    """User/configuration-facing preprocessing failure."""


def root_pipeline_python(repo_root: str | Path | None = None) -> Path:
    repo = Path(repo_root or ROOT).expanduser().resolve()
    if os.name == "nt":
        candidate = repo / ROOT_ENV_DIR / "python.exe"
    else:
        candidate = repo / ROOT_ENV_DIR / "bin" / "python"
    if not candidate.is_file():
        raise PreprocessError(
            f"未找到运行环境：缺少 {candidate}。\n"
            f"请先下载并解压与当前程序版本匹配的完整运行环境包到项目根目录"
            f"（{ROOT_ENV_DIR}/），然后再运行预处理。\n"
            f"Missing runtime environment: {candidate}. Download and extract the "
            f"matching complete environment package into the project root "
            f"({ROOT_ENV_DIR}/) first."
        )
    return candidate


def _clean_env(cpu: bool = False) -> dict[str, str]:
    env = dict(os.environ)
    for key in _ENV_DROP_KEYS:
        env.pop(key, None)
    env.update(
        {
            "QT_QPA_PLATFORM": "offscreen",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
            "PYTHONNOUSERSITE": "1",
            "BALLOONTRANS_QML_WORKER": "1",
        }
    )
    if cpu:
        env["BALLOONTRANS_CPU_ONLY"] = "1"
    else:
        env.pop("BALLOONTRANS_CPU_ONLY", None)
    return env


@lru_cache(maxsize=8)
def _cuda_available(python: str, repo: str) -> bool:
    script = (
        "import sys\n"
        "try:\n"
        "    import torch\n"
        "except Exception:\n"
        "    sys.exit(2)\n"
        "sys.exit(0 if torch.cuda.is_available() else 1)\n"
    )
    try:
        proc = subprocess.run(
            [python, "-c", script],
            cwd=repo,
            env=_clean_env(),
            capture_output=True,
            timeout=60,
        )
    except Exception:
        return False
    return proc.returncode == 0


def ensure_inpainter_usable(
    inpainter: str | None,
    *,
    cpu: bool = False,
    repo_root: str | Path | None = None,
    pipeline_python: str | Path | None = None,
) -> None:
    """Refuse huge CUDA-only inpainters on CPU / non-CUDA environments."""
    name = str(inpainter or "").strip()
    if name not in HEAVY_GPU_INPAINTERS:
        return
    repo = Path(repo_root or ROOT).expanduser().resolve()
    python = (
        Path(pipeline_python).expanduser().resolve()
        if pipeline_python
        else root_pipeline_python(repo)
    )
    if cpu or not _cuda_available(str(python), str(repo)):
        raise PreprocessError(
            f"{name} is only available on CUDA: CPU mode or a machine without a "
            "usable CUDA device cannot run it. Use lg_inpaint / lama_large_512px "
            "/ patchmatch instead, and run heavy models one at a time on the GPU. "
            f"({name} 仅在 CUDA 环境提供，CPU 环境拒绝使用，且禁止并行运行)"
        )


def _natural_key(value: str) -> list[Any]:
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", str(value))
    ]


def _project_pages(project_dir: Path) -> list[str]:
    return sorted(
        (
            item.name
            for item in project_dir.iterdir()
            if item.is_file() and item.suffix.lower() in _IMG_EXTS
        ),
        key=_natural_key,
    )


def _find_project_json(project_dir: Path) -> Path:
    candidates = sorted(
        (
            item
            for item in project_dir.iterdir()
            if item.is_file()
            and item.suffix.lower() == ".json"
            and item.name.startswith("imgtrans_")
        ),
        key=lambda path: path.name,
    )
    if not candidates:
        raise PreprocessError(
            f"No project JSON found in {project_dir}; expected imgtrans_*.json"
        )
    return candidates[0]


def _parse_pages(spec: str | None, total: int) -> list[int] | None:
    if spec is None or not str(spec).strip():
        return None
    indices: set[int] = set()
    for raw in str(spec).split(","):
        token = raw.strip()
        if not token:
            continue
        if "-" in token:
            start_s, end_s = token.split("-", 1)
            try:
                start, end = int(start_s), int(end_s)
            except ValueError as exc:
                raise PreprocessError(f"Invalid page range: {token!r}") from exc
            if start > end:
                raise PreprocessError(f"Invalid page range: {token!r}")
            if start < 0 or end >= total:
                raise PreprocessError(
                    f"Page range {token!r} out of bounds (0..{total - 1})"
                )
            indices.update(range(start, end + 1))
        else:
            try:
                index = int(token)
            except ValueError as exc:
                raise PreprocessError(f"Invalid page index: {token!r}") from exc
            if index < 0 or index >= total:
                raise PreprocessError(
                    f"Page index {index} out of bounds (0..{total - 1})"
                )
            indices.add(index)
    return sorted(indices)


def parse_stages(stages: str | None, translate: bool = False) -> list[str]:
    tokens: list[str] = []
    if stages:
        for raw in str(stages).split(","):
            token = raw.strip().lower()
            if not token:
                continue
            if token in ("detect", "ocr", "recognition"):
                token = "recognize"
            if token == "repair":
                token = "inpaint"
            if token not in STAGE_ORDER:
                raise PreprocessError(
                    f"Unknown preprocess stage {raw.strip()!r}; "
                    f"choose from {', '.join(STAGE_ORDER)}"
                )
            tokens.append(token)
    else:
        tokens = list(DEFAULT_STAGES)
    if translate and "translate" not in tokens:
        tokens.append("translate")
    missing = [stage for stage in tokens if stage not in STAGE_ORDER]
    if missing:
        raise PreprocessError(f"Unknown preprocess stage(s): {', '.join(missing)}")
    ordered = [stage for stage in STAGE_ORDER if stage in tokens]
    if not ordered:
        raise PreprocessError("No preprocess stages selected")
    return ordered


def _default_config_json(repo_root: Path, pipeline_python: Path) -> str:
    script = (
        "import json, os, sys\n"
        "sys.path.insert(0, os.getcwd())\n"
        "from utils.config import ProgramConfig, json_dump_program_config\n"
        "sys.stdout.write(json_dump_program_config(ProgramConfig()))\n"
    )
    try:
        proc = subprocess.run(
            [str(pipeline_python), "-c", script],
            cwd=str(repo_root),
            env=_clean_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PreprocessError(f"Failed to create default config: {exc}") from exc
    if proc.returncode != 0 or not proc.stdout.strip():
        detail = (proc.stderr or proc.stdout or "").strip()[-500:]
        raise PreprocessError(
            "Failed to create default config via bundled Python: " + detail
        )
    try:
        return proc.stdout
    except Exception as exc:  # pragma: no cover - stdout is a str
        raise PreprocessError(f"Invalid default config output: {exc}") from exc


def build_preprocess_config(
    repo_root: str | Path | None = None,
    *,
    config_path: str | Path | None = None,
    stages: Sequence[str] = DEFAULT_STAGES,
    detector: str | None = None,
    ocr: str | None = None,
    inpainter: str | None = None,
    translator: str | None = None,
    source_lang: str | None = None,
    target_lang: str | None = None,
    pipeline_python: str | Path | None = None,
) -> dict[str, Any]:
    """Return an isolated ProgramConfig dict with stage/module overrides."""
    repo = Path(repo_root or ROOT).expanduser().resolve()
    python = (
        Path(pipeline_python).expanduser().resolve()
        if pipeline_python
        else root_pipeline_python(repo)
    )
    if config_path is not None:
        source = Path(config_path).expanduser().resolve()
        if not source.is_file():
            raise PreprocessError(f"Config file not found: {source}")
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except Exception as exc:
            raise PreprocessError(f"Config file is not valid JSON: {source}: {exc}") from exc
    else:
        repo_config = repo / "config" / "config.json"
        if repo_config.is_file():
            try:
                payload = json.loads(repo_config.read_text(encoding="utf-8"))
            except Exception as exc:
                raise PreprocessError(
                    f"Config file is not valid JSON: {repo_config}: {exc}"
                ) from exc
        else:
            text = _default_config_json(repo, python)
            payload = json.loads(text)
    if not isinstance(payload, dict):
        raise PreprocessError("Program config must be a JSON object")
    module = payload.get("module")
    if not isinstance(module, dict):
        module = {}
        payload["module"] = module

    overrides = {
        "detector": detector,
        "ocr": ocr,
        "inpainter": inpainter,
        "translator": translator,
        "source_lang": source_lang,
        "target_lang": target_lang,
    }
    for arg_name, field_name in _CONFIG_OVERRIDE_KEYS.items():
        value = overrides.get(arg_name)
        if value is not None and str(value).strip() != "":
            module[field_name] = str(value)

    stage_set = set(stages)
    if "recognize" in stage_set:
        module["enable_detect"] = True
        module["enable_ocr"] = True
    if "inpaint" in stage_set:
        module["enable_inpaint"] = True
    if "translate" in stage_set:
        module["enable_translate"] = True
        translator_name = str(module.get("translator") or "").strip()
        if not translator_name or translator_name.lower() == "none":
            raise PreprocessError(
                "translate stage requested but the configured translator is 'None'; "
                "pass --translator <module> (with an LLM profile in config) or remove "
                "translate from --stages."
            )
    module["render_after_pipeline"] = False
    return payload


def _write_json(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path


def _parse_worker_output(stdout: str, stderr: str, returncode: int) -> dict[str, Any]:
    done: dict[str, Any] | None = None
    logs: list[str] = []
    for line in (stdout or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(EVENT_PREFIX):
            raw = stripped[len(EVENT_PREFIX):].strip()
            try:
                event = json.loads(raw)
            except Exception:
                logs.append(stripped)
                continue
            if isinstance(event, dict):
                if event.get("type") == "log":
                    message = str(event.get("message") or "")
                    if message:
                        logs.append(message)
                elif event.get("type") == "done":
                    done = event
            continue
        logs.append(stripped)
    stderr_lines = [line.rstrip() for line in (stderr or "").splitlines() if line.strip()]
    if done is None:
        tail = " | ".join((stderr_lines + logs)[-8:])
        raise PreprocessError(
            f"Pipeline worker exited with code {returncode} without a done event"
            + (f": {tail}" if tail else "")
        )
    summary = done.get("summary")
    if not isinstance(summary, dict):
        summary = {}
    return {
        "status": str(done.get("status") or "failed"),
        "message": str(done.get("message") or ""),
        "summary": summary,
        "logs_tail": logs[-20:],
        "stderr_tail": stderr_lines[-20:],
        "returncode": int(returncode),
    }


def _project_block_count(project_json: Path, pages: Sequence[str]) -> int:
    try:
        payload = json.loads(project_json.read_text(encoding="utf-8"))
    except Exception:
        return 0
    pages_json = payload.get("pages") if isinstance(payload, dict) else None
    if not isinstance(pages_json, dict):
        return 0
    total = 0
    for page in pages:
        blocks = pages_json.get(page)
        if isinstance(blocks, list):
            total += len(blocks)
    return total


def run_preprocess(
    project_dir: str | Path,
    work_dir: str | Path,
    *,
    stages: str | None = None,
    translate: bool = False,
    pages: str | None = None,
    config_path: str | Path | None = None,
    detector: str | None = None,
    ocr: str | None = None,
    inpainter: str | None = None,
    translator: str | None = None,
    source_lang: str | None = None,
    target_lang: str | None = None,
    cpu: bool = False,
    overwrite: bool = False,
    render: bool = False,
    repo_root: str | Path | None = None,
    pipeline_python: str | Path | None = None,
    worker_script: str | Path | None = None,
) -> dict[str, Any]:
    """Run requested pipeline stages in-process isolation on *project_dir*."""
    repo = Path(repo_root or ROOT).expanduser().resolve()
    project = Path(project_dir).expanduser().resolve()
    if not project.is_dir():
        raise PreprocessError(f"Project directory not found: {project}")
    work = Path(work_dir).expanduser().resolve()
    if work == project or project in work.parents:
        raise PreprocessError("work directory must be outside the source project directory")
    stage_list = parse_stages(stages, translate=translate)
    all_pages = _project_pages(project)
    if not all_pages:
        raise PreprocessError(f"No page images found in project directory: {project}")
    project_json = _find_project_json(project)
    selected_indices = _parse_pages(pages, len(all_pages))
    selected_pages = (
        [all_pages[index] for index in selected_indices]
        if selected_indices is not None
        else list(all_pages)
    )
    if not selected_pages:
        raise PreprocessError("No pages selected")

    python = (
        Path(pipeline_python).expanduser().resolve()
        if pipeline_python
        else root_pipeline_python(repo)
    )
    if not python.is_file():
        raise PreprocessError(f"Pipeline interpreter not found: {python}")
    worker = (
        Path(worker_script).expanduser().resolve()
        if worker_script
        else repo / "ui_qml" / "qml_pipeline_worker.py"
    )
    if not worker.is_file():
        raise PreprocessError(f"Pipeline worker not found: {worker}")

    config_payload = build_preprocess_config(
        repo,
        config_path=config_path,
        stages=stage_list,
        detector=detector,
        ocr=ocr,
        inpainter=inpainter,
        translator=translator,
        source_lang=source_lang,
        target_lang=target_lang,
        pipeline_python=python,
    )
    if "inpaint" in stage_list:
        module_cfg = config_payload.get("module") if isinstance(config_payload, dict) else None
        effective_inpainter = (
            module_cfg.get("inpainter") if isinstance(module_cfg, dict) else None
        )
        ensure_inpainter_usable(
            effective_inpainter,
            cpu=cpu,
            repo_root=repo,
            pipeline_python=python,
        )
    preprocess_dir = work / "preprocess"
    preprocess_dir.mkdir(parents=True, exist_ok=True)
    config_target = _write_json(preprocess_dir / "config.json", config_payload)
    cancel_flag = preprocess_dir / "cancel.flag"
    try:
        cancel_flag.unlink()
    except OSError:
        pass

    stage_reports: list[dict[str, Any]] = []
    report_path = work / "preprocess.json"
    env = _clean_env(cpu=cpu)
    started_all = time.monotonic()
    for stage in stage_list:
        job = {
            "protocol_version": 1,
            "config_path": str(config_target),
            "project_dir": str(project),
            "project_json": project_json.name,
            "pages": selected_pages if selected_indices is not None else None,
            "task_mode": stage,
            "overwrite": bool(overwrite),
            "render_after_pipeline": bool(render),
            "work_dir": str(preprocess_dir),
            "cancel_flag": str(cancel_flag),
        }
        job_path = _write_json(preprocess_dir / f"job_{stage}.json", job)
        started = time.monotonic()
        try:
            proc = subprocess.run(
                [str(python), "-u", str(worker), "--job", str(job_path)],
                cwd=str(repo),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as exc:
            raise PreprocessError(f"Failed to start pipeline worker: {exc}") from exc
        parsed = _parse_worker_output(proc.stdout, proc.stderr, proc.returncode)
        stage_entry = {
            "stage": stage,
            "status": parsed["status"],
            "message": parsed["message"],
            "elapsed": round(time.monotonic() - started, 3),
            "summary": parsed["summary"],
        }
        if parsed["logs_tail"]:
            stage_entry["logs_tail"] = parsed["logs_tail"]
        if parsed["summary"].get("errors"):
            stage_entry["errors"] = parsed["summary"]["errors"]
        stage_reports.append(stage_entry)
        if parsed["status"] != "succeeded":
            error_detail = parsed["message"]
            errors = parsed["summary"].get("errors")
            if errors:
                error_detail = f"{error_detail} ({'; '.join(str(e) for e in errors[:3])})"
            stage_error = f"preprocess stage '{stage}' {parsed['status']}: {error_detail}"
            _write_json(
                report_path,
                {
                    "schema": 1,
                    "type": "preprocess_report",
                    "ok": False,
                    "project_dir": str(project),
                    "project_json": str(project_json),
                    "work_dir": str(work),
                    "stages": stage_reports,
                    "error": stage_error,
                    "created": int(time.time()),
                },
            )
            raise PreprocessError(stage_error)

    blocks = _project_block_count(project_json, all_pages)
    report = {
        "schema": 1,
        "type": "preprocess_report",
        "ok": True,
        "project_dir": str(project),
        "project_json": str(project_json),
        "work_dir": str(work),
        "config": str(config_target),
        "pages": len(all_pages),
        "selected_pages": selected_pages,
        "blocks": blocks,
        "stages": stage_reports,
        "elapsed": round(time.monotonic() - started_all, 3),
        "created": int(time.time()),
    }
    _write_json(report_path, report)
    result: dict[str, Any] = {
        "ok": True,
        "project_dir": str(project),
        "project_json": str(project_json),
        "work_dir": str(work),
        "config": str(config_target),
        "report": str(report_path),
        "pages": len(all_pages),
        "selected_page_count": len(selected_pages),
        "blocks": blocks,
        "stages": [
            {
                "stage": entry["stage"],
                "status": entry["status"],
                "elapsed": entry["elapsed"],
                "completed": len(entry["summary"].get("completed") or []),
                "skipped": len(entry["summary"].get("skipped") or []),
                "failed": len(entry["summary"].get("failed") or {}),
            }
            for entry in stage_reports
        ],
        "elapsed": report["elapsed"],
    }
    if blocks == 0:
        result["note"] = (
            "Preprocessing finished but the project has no text blocks. The selected "
            "pages may genuinely have no text (cover/blank page); otherwise check "
            "stage failures/logs or the selected detector/OCR modules. Run package "
            "and read source_ocr.md for the block list."
        )
    result["next"] = [
        f"package {project} -w {work}  # also writes work/source_ocr.md",
        "edit/fit -> qa -> inspect -> review -> propose -> apply",
    ]
    return result
