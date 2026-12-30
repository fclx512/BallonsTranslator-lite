"""Metadata marker written into the review copy produced by the agent CLI.

The review copy is a normal Ballon project opened with the regular
Open Folder / Open Project flow; this marker only records provenance
(source project, work directory, report name) for tools and scripts.
It carries no undo state and grants no special editing mode.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

AI_DRAFT_MARKER_NAME = ".ballon_ai_draft.json"
AI_DRAFT_MARKER_TYPE = "ballon_ai_draft"
AI_DRAFT_SCHEMA = 1


def write_ai_draft_marker(
    project_dir: str | Path,
    project_json: str | Path,
    *,
    source_project: str = "",
    base_hash: str = "",
    applied_changes: int = 0,
    note: str = "",
    work_dir: str = "",
    review_report: str = "",
) -> Path:
    directory = Path(project_dir).expanduser().resolve()
    name = str(project_json)
    candidate = (directory / name).resolve()
    if candidate.parent != directory or not candidate.is_file():
        raise ValueError(f"project_json must be a file directly inside {directory}")
    marker: dict[str, Any] = {
        "schema": AI_DRAFT_SCHEMA,
        "type": AI_DRAFT_MARKER_TYPE,
        "project_json": candidate.name,
        "requires_human_review": True,
        "created_at": int(time.time()),
    }
    if source_project:
        marker["source_project"] = str(source_project)
    if base_hash:
        marker["base_hash"] = str(base_hash)
    if applied_changes:
        marker["applied_changes"] = int(applied_changes)
    if note:
        marker["note"] = str(note)
    if work_dir:
        marker["work_dir"] = str(work_dir)
    if review_report:
        marker["review_report"] = str(review_report)
    path = directory / AI_DRAFT_MARKER_NAME
    path.write_text(
        json.dumps(marker, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path


def read_ai_draft_marker(project_dir: str | Path) -> dict[str, Any] | None:
    path = Path(project_dir) / AI_DRAFT_MARKER_NAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or data.get("type") != AI_DRAFT_MARKER_TYPE:
        return None
    return data


def resolve_ai_draft_project(project_dir: str | Path) -> Path | None:
    """Return the marked project JSON path inside *project_dir*, or None."""
    directory = Path(project_dir).expanduser().resolve()
    marker = read_ai_draft_marker(directory)
    if marker is None:
        return None
    name = marker.get("project_json")
    if not isinstance(name, str) or not name.strip():
        return None
    candidate = (directory / name).resolve()
    if candidate.parent != directory or not candidate.is_file():
        return None
    return candidate
