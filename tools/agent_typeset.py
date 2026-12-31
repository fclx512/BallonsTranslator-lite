#!/usr/bin/env python3
"""Agent-facing headless typesetting CLI for Ballon projects.

The project directory is never modified. All commands operate in a private
work directory holding the baseline package, sparse draft overrides, rendered
previews, QA reports and proposals.

Typical loop:

    python tools/agent_typeset.py guide    # full operating protocol (JSON)
    python tools/agent_typeset.py prepare <source_dir> -w <workspace>
    python tools/agent_typeset.py package <project_dir> -w <work_dir>
    python tools/agent_typeset.py inspect -w <work_dir>
    # review overviews/crops, then edit/fit the draft
    python tools/agent_typeset.py crop -w <work_dir> --items 0:0,0:1
    python tools/agent_typeset.py edit -w <work_dir> patch.json
    python tools/agent_typeset.py fit -w <work_dir>
    python tools/agent_typeset.py render -w <work_dir>
    python tools/agent_typeset.py inspect -w <work_dir>
    # fill review.json (pages reviewed + findings + attention triage)
    python tools/agent_typeset.py qa -w <work_dir>
    python tools/agent_typeset.py review -w <work_dir>
    python tools/agent_typeset.py propose -w <work_dir> --note "..."
    python tools/agent_typeset.py apply <project_dir> <work_dir>/proposal.json --dest <review_dir>
    python tools/agent_typeset.py fields [names...]   # query field contract on demand

``apply`` writes a normal Ballon project copy (originals hardlinked when
possible) with an ``AI_REVIEW.md`` handoff note and metadata in
``.ballon_ai_draft.json``; the user opens it through the regular Open Folder
or Open Project flow.

Success prints one JSON object to stdout; failures print {"ok": false, ...}
to stderr with exit code 1.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _prepare_qt_platform() -> None:
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    else:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _init_runtime(load_config: bool) -> None:
    _prepare_qt_platform()
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.instance() is None:
        QGuiApplication(sys.argv[:1])
    if load_config:
        try:
            from utils.config import load_config

            load_config()
        except Exception:
            pass


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent_typeset",
        description="Headless typesetting session for Ballon projects (agent-facing).",
        epilog=(
            "Loop: prepare -> package source previews/effect sheets -> edit or fit -> "
            "qa -> inspect overviews and targeted crops -> review -> propose -> apply. "
            "The source project is never modified; apply writes a normal project "
            "copy with AI_REVIEW.md and metadata."
        ),
    )
    parser.add_argument(
        "--no-config",
        action="store_true",
        help="Do not load the user config (uses built-in defaults).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "prepare",
        help="Create project/work layout from an image or project directory",
    )
    p.add_argument("source_dir")
    p.add_argument("-w", "--workspace", required=True, help="Job workspace directory")
    p.add_argument(
        "--name",
        default=None,
        help="Project name inside the workspace (default: source directory name)",
    )
    p.add_argument(
        "--copy-originals",
        action="store_true",
        help="Copy originals instead of hardlinking them when possible",
    )

    p = sub.add_parser("package", help="Snapshot pages, diagnostics and preview images")
    p.add_argument("project_dir")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--pages", default=None, help="Page range/index list, e.g. 0-4,7")
    p.add_argument("--sheet-size", type=int, default=6, help="Pages per contact sheet (1–6)")

    p = sub.add_parser("show", help="Show current block summaries after draft edits")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--pages", default=None)
    p.add_argument("--ids", default=None, help="Comma list of page_index:block_id refs")

    p = sub.add_parser("edit", help="Apply validated semantic edits to the draft")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("patch", help="JSON patch file: {pages: {page: [{id, field: value}]}}")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("fit", help="Deterministic auto-layout fit for eligible blocks")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--pages", default=None)
    p.add_argument("--ids", default=None)
    p.add_argument("--consistent", action="store_true",
                   help="Also balance dialogue sizes on each page")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("render", help="Render draft pages and contact sheets")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--pages", default=None)

    p = sub.add_parser("crop", help="Targeted crops or auto-grouped source regions")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--items", default=None,
                   help="Comma list of page_index:block_id refs")
    p.add_argument("--regions", action="store_true",
                   help="Auto-group text blocks spatially into numbered source regions")
    p.add_argument("--pages", default=None,
                   help="Page range/index list for --regions (e.g. 0-4,7)")
    p.add_argument("--out", default=None, help="Output file (single triple crop) or directory")
    p.add_argument("--pad", type=int, default=24, help="Context padding in pixels")
    p.add_argument("--source-sheet", action="store_true", help="Group numbered original-only crops")

    p = sub.add_parser("qa", help="Deterministic layout QA and defect crops")
    p.add_argument("-w", "--work", required=True)

    p = sub.add_parser(
        "inspect",
        help="Build page overviews, attention crops and review.json scaffold",
    )
    p.add_argument("-w", "--work", required=True)
    p.add_argument(
        "--crops",
        choices=("flagged", "all", "none"),
        default="none",
        help="Which blocks get original|base|draft crops (default: none)",
    )
    p.add_argument("--pad", type=int, default=28, help="Crop padding in pixels")

    p = sub.add_parser(
        "review",
        help="Validate review.json (pages reviewed and attention flags triaged)",
    )
    p.add_argument("-w", "--work", required=True)
    p.add_argument(
        "--file",
        dest="review_file",
        default=None,
        help="Review JSON path (default: <work>/review.json)",
    )

    p = sub.add_parser(
        "guide", help="Print the operating protocol and review contract as JSON"
    )

    p = sub.add_parser("propose", help="Emit reviewable proposal against baseline")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--out", default=None)
    p.add_argument("--note", default="")

    p = sub.add_parser("apply", help="Apply a proposal onto a project copy")
    p.add_argument("project_dir")
    p.add_argument("proposal")
    p.add_argument("--dest", required=True, help="Destination copy directory")

    p = sub.add_parser(
        "fields",
        help="Query the editable field contract on demand",
    )
    p.add_argument("names", nargs="*", help="Optional field names to filter")

    return parser


def _dispatch(args: argparse.Namespace) -> dict:
    if args.command == "fields":
        from ui_qml import agent_typeset as core

        return core.field_catalog(args.names or None)
    if args.command == "guide":
        from ui_qml import agent_typeset as core

        return core.agent_guide()
    if args.command == "prepare":
        from ui_qml import agent_typeset as core

        return core.prepare_workspace(
            args.source_dir,
            args.workspace,
            name=args.name,
            copy_originals=args.copy_originals,
        )
    _init_runtime(load_config=not args.no_config)
    from ui_qml import agent_typeset as core

    if args.command == "package":
        return core.build_package(
            args.project_dir,
            args.work,
            pages=args.pages,
            sheet_size=args.sheet_size,
        )
    if args.command == "show":
        return core.show_blocks(args.work, pages=args.pages, ids=args.ids)
    if args.command == "edit":
        patch = json.loads(Path(args.patch).read_text(encoding="utf-8"))
        return core.edit_draft(args.work, patch, dry_run=args.dry_run)
    if args.command == "fit":
        return core.fit_draft(
            args.work,
            pages=args.pages,
            ids=args.ids,
            consistent=args.consistent,
            dry_run=args.dry_run,
        )
    if args.command == "render":
        return core.render_draft(args.work, pages=args.pages)
    if args.command == "crop":
        if args.regions:
            if args.items or args.source_sheet:
                raise ValueError("--regions cannot be combined with --items or --source-sheet")
            return core.crop_regions(args.work, pages=args.pages, out=args.out, pad=args.pad)
        if not args.items:
            raise ValueError("crop requires --items or --regions")
        crop = core.crop_source_sheets if args.source_sheet else core.crop_blocks
        return crop(args.work, args.items, out=args.out, pad=args.pad)
    if args.command == "qa":
        return core.run_qa(args.work)
    if args.command == "inspect":
        return core.inspect_work(args.work, crops=args.crops, pad=args.pad)
    if args.command == "review":
        return core.validate_review(args.work, args.review_file)
    if args.command == "propose":
        return core.build_proposal(args.work, out=args.out, note=args.note)
    if args.command == "apply":
        return core.apply_proposal(args.project_dir, args.proposal, args.dest)
    raise ValueError(f"unknown command: {args.command}")


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        result = _dispatch(args)
    except Exception as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
