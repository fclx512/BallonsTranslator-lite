"""Project-local batch version snapshots for the PySide6/QML shell.

Pure-Python counterpart of ``utils/batch_versions.py`` for the QML
controller's project-JSON model.  It keeps the same on-disk layout
(``<project>/.bt_batch_backup/vNNNNN/proj.json`` + ``meta.json``), rotation
limit and LIFO "restore consumes the version" semantics, so a batch replace
can be rolled back without touching the per-block undo stack.

Only standard-library modules are imported: this helper is shared by the QML
process, which must not pull in PyQt6/QtWidgets.  Snapshots are complete
project payloads (built by the controller from the raw project JSON), so
unknown fields survive a rollback unchanged.
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

BACKUP_DIR_NAME = ".bt_batch_backup"
META_NAME = "meta.json"
PROJ_NAME = "proj.json"

MIN_VERSIONS = 1
MAX_VERSIONS = 5
DEFAULT_VERSIONS = 1


class BatchVersionError(Exception):
    """Raised when a snapshot cannot be read, validated or restored."""


@dataclass
class VersionMeta:
    """One batch version's metadata (``meta.json`` carrier)."""

    seq: int
    label: str
    created: float
    dirty_pages: list[str] = field(default_factory=list)
    pixels: dict = field(default_factory=dict)
    dir: str = ""

    @property
    def pixel_pages(self) -> list[str]:
        return list(self.pixels.keys())

    def to_dict(self) -> dict:
        return {
            "version": 2,
            "seq": self.seq,
            "label": self.label,
            "created": self.created,
            "dirty_pages": list(self.dirty_pages),
            "pixels": self.pixels,
        }

    @classmethod
    def from_dict(cls, data: dict, vdir: str) -> "VersionMeta":
        return cls(
            seq=int(data.get("seq", 0)),
            label=str(data.get("label", "")),
            created=float(data.get("created", 0.0)),
            dirty_pages=list(data.get("dirty_pages") or []),
            pixels=dict(data.get("pixels") or {}),
            dir=vdir,
        )


def clamp_version_limit(value) -> int:
    try:
        limit = int(value)
    except (TypeError, ValueError):
        limit = DEFAULT_VERSIONS
    return max(MIN_VERSIONS, min(MAX_VERSIONS, limit))


class BatchVersionStore:
    """Write/read/rotate batch snapshots inside a project directory."""

    def __init__(self, project_dir: str | Path | None, *, version_limit: int = DEFAULT_VERSIONS):
        self.project_dir = str(project_dir) if project_dir else ""
        self.version_limit = clamp_version_limit(version_limit)

    # ── locations ────────────────────────────────────────────

    def root_dir(self) -> Optional[Path]:
        if not self.project_dir:
            return None
        try:
            project = Path(self.project_dir).resolve()
            root = (project / BACKUP_DIR_NAME).resolve()
        except OSError:
            return None
        if root.parent != project:
            return None
        return root

    def _version_dir(self, root: Path, seq: int) -> Path:
        return root / f"v{int(seq):05d}"

    def _usable(self) -> bool:
        if not self.project_dir:
            return False
        try:
            return Path(self.project_dir).is_dir()
        except OSError:
            return False

    @staticmethod
    def _inside(child: Path, parent: Path) -> bool:
        try:
            child.resolve().relative_to(parent.resolve())
            return True
        except (OSError, ValueError):
            return False

    # ── queries ──────────────────────────────────────────────

    def list_versions(self) -> list[VersionMeta]:
        root = self.root_dir()
        if root is None or not root.is_dir():
            return []
        out: list[VersionMeta] = []
        try:
            names = sorted(root.iterdir(), key=lambda p: p.name)
        except OSError:
            return []
        for vdir in names:
            if not vdir.is_dir():
                continue
            meta_path = vdir / META_NAME
            if not meta_path.is_file():
                continue
            if not self._inside(vdir, root) or not self._inside(meta_path, vdir):
                continue
            try:
                with meta_path.open("r", encoding="utf8") as handle:
                    out.append(VersionMeta.from_dict(json.load(handle), str(vdir)))
            except Exception:
                continue
        out.sort(key=lambda meta: meta.seq)
        return out

    def available_steps(self) -> int:
        return len(self.list_versions())

    def latest(self) -> Optional[VersionMeta]:
        versions = self.list_versions()
        return versions[-1] if versions else None

    # ── writing ──────────────────────────────────────────────

    def begin(
        self,
        snapshot: dict,
        label: str,
        *,
        dirty_pages: Sequence[str] | None = None,
    ) -> Optional[VersionMeta]:
        """Write *snapshot* as a new pre-operation version.

        Returns ``None`` when the project directory is unusable or writing
        fails; the caller then performs the operation without a rollback
        entry (matching legacy ``BatchVersionStore.begin``).
        """
        if not self._usable() or not isinstance(snapshot, dict):
            return None
        root = self.root_dir()
        if root is None:
            return None
        versions = self.list_versions()
        seq = versions[-1].seq + 1 if versions else 1
        vdir = self._version_dir(root, seq)
        while vdir.exists():
            seq += 1
            vdir = self._version_dir(root, seq)
        try:
            vdir.mkdir(parents=True)
        except OSError:
            return None
        try:
            with (vdir / PROJ_NAME).open("w", encoding="utf8") as handle:
                json.dump(snapshot, handle, ensure_ascii=False)
            meta = VersionMeta(
                seq=seq,
                label=str(label),
                created=time.time(),
                dirty_pages=list(dirty_pages or []),
                pixels={},
                dir=str(vdir),
            )
            # meta.json is written last: its presence marks a complete version.
            with (vdir / META_NAME).open("w", encoding="utf8") as handle:
                json.dump(meta.to_dict(), handle, ensure_ascii=False)
        except Exception:
            shutil.rmtree(vdir, ignore_errors=True)
            return None
        self._rotate(root)
        return meta

    def _rotate(self, root: Path) -> None:
        versions = self.list_versions()
        for meta in versions[: -self.version_limit]:
            shutil.rmtree(meta.dir, ignore_errors=True)

    # ── rollback ─────────────────────────────────────────────

    def read_latest(self, expect_seq: Optional[int] = None) -> tuple[VersionMeta, dict]:
        """Load the latest snapshot without consuming it.

        Raises :class:`BatchVersionError` when no version exists, the latest
        sequence differs from *expect_seq*, or the snapshot is invalid.
        """
        meta = self.latest()
        if meta is None:
            raise BatchVersionError("No batch version available")
        if expect_seq is not None and meta.seq != int(expect_seq):
            raise BatchVersionError(
                f"Latest batch version is v{meta.seq}, expected v{expect_seq}"
            )
        root = self.root_dir()
        snap = Path(meta.dir) / PROJ_NAME
        if root is None or not self._inside(snap, root) or not snap.is_file():
            raise BatchVersionError("Batch version snapshot is missing")
        try:
            with snap.open("r", encoding="utf8") as handle:
                payload = json.load(handle)
        except Exception as exc:
            raise BatchVersionError(str(exc)) from exc
        if not isinstance(payload, dict):
            raise BatchVersionError("Batch version snapshot is not a project object")
        return meta, payload

    def consume(self, meta: VersionMeta | None) -> bool:
        """Delete a restored version (LIFO: one rollback per version)."""
        if meta is None:
            return False
        root = self.root_dir()
        if root is None:
            return False
        vdir = Path(meta.dir)
        if not self._inside(vdir, root) or not vdir.is_dir():
            return False
        shutil.rmtree(vdir, ignore_errors=True)
        return True

    def discard_latest(self, expect_seq: Optional[int] = None) -> bool:
        """Drop the latest version without restoring data (no-op replace)."""
        meta = self.latest()
        if meta is None:
            return False
        if expect_seq is not None and meta.seq != int(expect_seq):
            return False
        return self.consume(meta)

    def clear(self) -> None:
        root = self.root_dir()
        if root is not None and root.is_dir():
            shutil.rmtree(root, ignore_errors=True)
