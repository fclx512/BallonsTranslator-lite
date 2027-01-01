#!/usr/bin/env python3
"""Agent-facing headless typesetting CLI for Ballon projects.

The original source project is never modified. All commands operate in a
private work directory holding the baseline package, sparse draft overrides,
rendered previews, QA reports and proposals; `repair` and `blocks` write only
the prepared workspace project copy.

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
    python tools/agent_typeset.py monitor -w <work_dir> [--summary "..."] [--rating good|mixed|poor]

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
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

try:
    from . import agent_runtime
except ImportError:  # pragma: no cover - direct script execution
    import agent_runtime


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


class AgentArgumentError(ValueError):
    """Raised for CLI syntax errors so main() can keep the JSON error contract."""


class _JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # pragma: no cover - parse_args path
        raise AgentArgumentError(f"{self.prog}: {message}")


def _build_parser() -> argparse.ArgumentParser:
    parser = _JsonArgumentParser(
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

    p = sub.add_parser(
        "preprocess",
        help="Run detect/OCR/inpaint/optional translation on a prepared project",
        description=(
            "Run the headless pipeline worker on a prepared project to add text "
            "blocks (detect/OCR), inpaint the base image and optionally translate. "
            "Uses the repository-root pipeline environment and an isolated config."
        ),
    )
    p.add_argument("project_dir")
    p.add_argument("-w", "--work", required=True, help="Agent work directory")
    p.add_argument(
        "--stages",
        default=None,
        help="Comma list of stages: recognize,inpaint,translate (default: recognize,inpaint)",
    )
    p.add_argument("--translate", action="store_true", help="Add the translate stage")
    p.add_argument("--pages", default=None, help="Page range/index list, e.g. 0-4,7")
    p.add_argument("--config", default=None,
                   help="Base config JSON (default: repository config/config.json)")
    p.add_argument("--detector", default=None, help="Override text detector module")
    p.add_argument("--ocr", default=None, help="Override OCR module")
    p.add_argument("--inpainter", default=None, help="Override inpainter module")
    p.add_argument("--translator", default=None, help="Override translator module")
    p.add_argument("--source-lang", dest="source_lang", default=None)
    p.add_argument("--target-lang", dest="target_lang", default=None)
    p.add_argument("--cpu", action="store_true", help="Force CPU execution")
    p.add_argument("--overwrite", action="store_true",
                   help="Overwrite existing translations/text lines where supported")
    p.add_argument("--render", action="store_true",
                   help="Also render result images after each stage")

    p = sub.add_parser("package", help="Snapshot pages, diagnostics and preview images")
    p.add_argument("project_dir")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--pages", default=None, help="Page range/index list, e.g. 0-4,7")
    p.add_argument("--sheet-size", type=int, default=6, help="Pages per contact sheet (1–6)")
    p.add_argument("--full", dest="full_output", action="store_true",
                   help="Return the complete unfiltered JSON payload")

    p = sub.add_parser("show", help="Show current block summaries after draft edits")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--pages", default=None)
    p.add_argument("--ids", default=None, help="Comma list of page_index:block_id refs")
    p.add_argument("--brief", action="store_true",
                   help="One compact row per block (ref, source, translation, "
                        "size, box, attention codes); not truncated")
    p.add_argument("--full", dest="full_output", action="store_true",
                   help="Return all blocks even without --pages/--ids")

    p = sub.add_parser("edit", help="Apply validated semantic edits to the draft")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("patch", help="JSON patch file: {pages: {page: [{id, field: value}]}}")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--full", dest="full_output", action="store_true",
                   help="Include the complete block summary for every changed block")

    p = sub.add_parser("fit", help="Deterministic auto-layout fit for eligible blocks")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--pages", default=None)
    p.add_argument("--ids", default=None)
    p.add_argument("--consistent", action="store_true",
                   help="Also balance dialogue sizes on each page")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--full", dest="full_output", action="store_true",
                   help="List every fitted block, including alignment-only changes")

    p = sub.add_parser("render", help="Render draft pages and contact sheets")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--pages", default=None)

    p = sub.add_parser(
        "repair",
        help="Re-inpaint the source-text area of selected blocks on the project "
             "copy (base-image residue); re-run package afterwards",
    )
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--items", required=True,
                   help="Comma list of page_index:block_id refs")
    p.add_argument("--inpainter", default=None,
                   help="Inpainter module (default lg_inpaint; qwen-image-2-1-turbo requires CUDA)")
    p.add_argument("--cpu", action="store_true", help="Force CPU execution")

    p = sub.add_parser(
        "blocks",
        help="Add missing text blocks or delete false/duplicate blocks in the "
             "workspace project copy and re-package",
    )
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--delete", default=None,
                   help="Comma list of page_index:block_id refs to delete")
    p.add_argument("--add", default=None,
                   help="JSON file or inline JSON: block spec or list of specs "
                        "{page?, xyxy, source?, translation?, vertical?, lines?, label?}")
    p.add_argument("--page", default=None,
                   help="Default page (filename or page index) for --add specs without 'page'")
    p.add_argument("--full", dest="full_output", action="store_true",
                   help="Print the complete JSON result")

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
    p.add_argument("--full", dest="full_output", action="store_true",
                   help="Return all region entries instead of the capped summary")

    p = sub.add_parser("qa", help="Deterministic layout QA and defect crops")
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--full", dest="full_output", action="store_true",
                   help="Return all issues instead of the capped summary")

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
    p.add_argument("--full", dest="full_output", action="store_true",
                   help="Return all attention entries instead of the capped summary")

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
    p.add_argument("--full", dest="full_output", action="store_true",
                   help="Return all findings instead of the capped summary")

    p = sub.add_parser(
        "guide", help="Print the operating protocol and review contract as JSON"
    )
    p.add_argument("--topic", default=None,
                   help="Return one guide section on demand (e.g. typesetting_norms)")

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
    # Accepted for symmetry with the work-directory commands; ignored.
    p.add_argument("-w", "--work", default=None, help=argparse.SUPPRESS)
    p.add_argument("names", nargs="*", help="Optional field names to filter")

    p = sub.add_parser(
        "monitor",
        help="Temporary run-quality report for this work directory",
    )
    p.add_argument("-w", "--work", required=True)
    p.add_argument("--summary", default=None,
                   help="Optional runtime-agent qualitative summary")
    p.add_argument("--summary-file", dest="summary_file", default=None,
                   help="Read the qualitative summary from a Markdown/text file")
    p.add_argument("--rating", choices=("good", "mixed", "poor"), default=None,
                   help="Optional runtime-agent self-rating")

    return parser


_SHOW_LIMIT = 20
_SHOW_BRIEF_LIMIT = 600
_EDIT_CHANGE_LIMIT = 60
_FIT_ROW_LIMIT = 60
_QA_ISSUE_LIMIT = 30
_INSPECT_ATTENTION_LIMIT = 40
_PACKAGE_REGION_LIMIT = 40
_REVIEW_FINDING_LIMIT = 40
_SHOW_BRIEF_KEYS = (
    "ref", "source", "translation", "rich_text", "vertical", "font_size", "xyxy",
)


def _short_value(value):
    """Applied field value small enough to echo per block."""
    if isinstance(value, str) and len(value) > 60:
        return value[:60] + f"…(+{len(value) - 60})"
    if (
        isinstance(value, list)
        and len(value) == 4
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
    ):
        return [round(float(v), 1) for v in value]
    return value


def _issue_code_summary(issues: list) -> dict:
    result = {"hard": {}, "warning": {}}
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        severity = str(issue.get("severity") or "")
        if severity not in result:
            continue
        code = str(issue.get("code") or "unknown")
        result[severity][code] = result[severity].get(code, 0) + 1
    return result


def _compact_result(args: argparse.Namespace, result: dict) -> dict:
    """Keep CLI/MCP stdout bounded; full payloads stay in work files or --full."""
    if not isinstance(result, dict) or getattr(args, "full_output", False):
        return result
    command = getattr(args, "command", "")
    out = dict(result)
    if command == "show" and getattr(args, "brief", False):
        blocks = out.get("blocks")
        if isinstance(blocks, list):
            rows = []
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                row = {key: block[key] for key in _SHOW_BRIEF_KEYS if key in block}
                row["rich_text"] = bool(str(row.get("rich_text") or "").strip())
                row["attention"] = [
                    str(flag.get("code") or "")
                    for flag in (block.get("attention") or [])
                    if isinstance(flag, dict)
                ]
                rows.append(row)
            out["blocks_total"] = len(rows)
            out["blocks"] = rows[:_SHOW_BRIEF_LIMIT]
            out["blocks_truncated"] = len(rows) > _SHOW_BRIEF_LIMIT
            out["hint"] = "brief rows; show --ids <refs> --full returns complete block state"
    elif command == "show":
        blocks = out.get("blocks")
        if isinstance(blocks, list) and len(blocks) > _SHOW_LIMIT and not (
            getattr(args, "pages", None) or getattr(args, "ids", None)
        ):
            out["blocks_total"] = len(blocks)
            out["blocks"] = blocks[:_SHOW_LIMIT]
            out["blocks_truncated"] = True
            out["hint"] = (
                "returned first 20 blocks; use --pages/--ids or --full for more"
            )
    elif command == "qa":
        issues = out.get("issues")
        if isinstance(issues, list):
            out["issue_codes"] = _issue_code_summary(issues)
            if len(issues) > _QA_ISSUE_LIMIT:
                out["issues_total"] = len(issues)
                out["issues"] = issues[:_QA_ISSUE_LIMIT]
                out["issues_truncated"] = True
                out["hint"] = (
                    "full issue list is in qa_path; use qa --full to print all"
                )
    elif command == "inspect":
        attention = out.get("attention")
        if isinstance(attention, list):
            codes: dict = {}
            for item in attention:
                if not isinstance(item, dict):
                    continue
                code = str(item.get("code") or "unknown")
                codes[code] = codes.get(code, 0) + 1
            out["attention_codes"] = codes
            if len(attention) > _INSPECT_ATTENTION_LIMIT:
                out["attention_total"] = len(attention)
                out["attention"] = attention[:_INSPECT_ATTENTION_LIMIT]
                out["attention_truncated"] = True
                out["hint"] = (
                    "full attention list is in manifest; use inspect --full to print all"
                )
    elif command == "package":
        regions = out.get("source_regions")
        if isinstance(regions, list) and len(regions) > _PACKAGE_REGION_LIMIT:
            out["source_regions_total"] = len(regions)
            out["source_regions"] = regions[:_PACKAGE_REGION_LIMIT]
            out["source_regions_truncated"] = True
            out["hint"] = (
                "full region paths are in package.json; use package --full to print all"
            )
    elif command == "crop":
        regions = out.get("regions")
        if isinstance(regions, list) and len(regions) > _PACKAGE_REGION_LIMIT:
            out["regions_total"] = len(regions)
            out["regions"] = regions[:_PACKAGE_REGION_LIMIT]
            out["regions_truncated"] = True
            out["hint"] = "use crop --full to print all region entries"
    elif command == "review":
        findings = out.get("findings")
        if isinstance(findings, list) and len(findings) > _REVIEW_FINDING_LIMIT:
            out["findings_total"] = len(findings)
            out["findings"] = findings[:_REVIEW_FINDING_LIMIT]
            out["findings_truncated"] = True
            out["hint"] = "use review --full to print all findings"
    elif command == "edit":
        changed = out.get("changed_blocks")
        if isinstance(changed, list):
            rows = []
            for item in changed:
                if not isinstance(item, dict):
                    continue
                applied = item.get("applied")
                row = {
                    "ref": item.get("ref"),
                    "applied": {
                        key: _short_value(value)
                        for key, value in (applied or {}).items()
                    },
                }
                if item.get("normalized"):
                    row["normalized"] = item["normalized"]
                rows.append(row)
            out["changed_total"] = len(rows)
            out["changed_blocks"] = rows[:_EDIT_CHANGE_LIMIT]
            out["changed_blocks_truncated"] = len(rows) > _EDIT_CHANGE_LIMIT
            out["hint"] = (
                "applied values only; show --ids <refs> --full returns the "
                "complete block state, edit --full echoes block summaries"
            )
    elif command == "fit":
        results = out.get("results")
        if isinstance(results, list):
            rows = []
            alignment_only = 0
            for item in results:
                if not isinstance(item, dict):
                    continue
                if not item.get("eligible", True):
                    rows.append(
                        {
                            "ref": item.get("ref"),
                            "eligible": False,
                            "skipped_reason": item.get("skipped_reason"),
                        }
                    )
                    continue
                before = item.get("before") or {}
                after = item.get("after") or {}
                try:
                    size_changed = (
                        abs(float(after.get("font_size")) - float(before.get("font_size")))
                        > 0.05
                    )
                except (TypeError, ValueError):
                    size_changed = False
                box_changed = before.get("xyxy") != after.get("xyxy")
                if item.get("changed") and not size_changed and not box_changed:
                    alignment_only += 1
                    continue
                row = {
                    "ref": item.get("ref"),
                    "font_size": [before.get("font_size"), after.get("font_size")],
                    "lines": item.get("lines"),
                    "fitted": bool(item.get("fitted_px")),
                }
                if box_changed:
                    row["xyxy"] = _short_value(after.get("xyxy"))
                rows.append(row)
            out["results_total"] = len(results)
            out["unchanged_rows"] = alignment_only
            out["results"] = rows[:_FIT_ROW_LIMIT]
            out["results_truncated"] = len(rows) > _FIT_ROW_LIMIT
            out["hint"] = (
                "rows limited to size/box changes (alignment-only changes are "
                "counted); fit --full lists every block"
            )
    return out


def _record_monitor(
    args: argparse.Namespace,
    result: dict | None,
    error: str | None,
    started: float,
    response_bytes: int | None = None,
) -> None:
    if getattr(args, "command", None) == "monitor":
        return
    try:
        from ui_qml import agent_monitor

        agent_monitor.record_invocation(
            str(args.command),
            args,
            result=result,
            error=error,
            elapsed_ms=(time.monotonic() - started) * 1000.0,
            response_bytes=response_bytes,
        )
    except Exception:
        # Monitoring is diagnostic only and must never break the CLI contract.
        pass


def _dispatch(args: argparse.Namespace) -> dict:
    if args.command == "fields":
        from ui_qml import agent_typeset as core

        return core.field_catalog(args.names or None)
    if args.command == "guide":
        from ui_qml import agent_typeset as core

        return core.agent_guide(args.topic)
    if args.command == "monitor":
        from ui_qml import agent_monitor

        return agent_monitor.monitor_work(
            args.work,
            summary=args.summary,
            rating=args.rating,
            summary_file=args.summary_file,
        )
    if args.command == "prepare":
        from ui_qml import agent_typeset as core

        return core.prepare_workspace(
            args.source_dir,
            args.workspace,
            name=args.name,
            copy_originals=args.copy_originals,
        )
    if args.command == "preprocess":
        from ui_qml import agent_preprocess as preprocess_core

        return preprocess_core.run_preprocess(
            args.project_dir,
            args.work,
            stages=args.stages,
            translate=args.translate,
            pages=args.pages,
            config_path=args.config,
            detector=args.detector,
            ocr=args.ocr,
            inpainter=args.inpainter,
            translator=args.translator,
            source_lang=args.source_lang,
            target_lang=args.target_lang,
            cpu=args.cpu,
            overwrite=args.overwrite,
            render=args.render,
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
        patch_path = Path(args.patch).expanduser().resolve()
        if not patch_path.is_file():
            raise ValueError(
                f"Edit patch file not found: {patch_path}; pass a JSON file "
                "or use MCP typeset_edit with an inline patch object"
            )
        try:
            patch = json.loads(patch_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(f"Edit patch is not valid JSON: {patch_path}: {exc}") from exc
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
    if args.command == "repair":
        return core.repair_blocks(
            args.work, args.items, inpainter=args.inpainter, cpu=args.cpu
        )
    if args.command == "blocks":
        specs = None
        if args.add:
            raw_add = args.add.strip()
            if raw_add.startswith("[") or raw_add.startswith("{"):
                specs = json.loads(raw_add)
            else:
                specs = json.loads(
                    Path(raw_add).expanduser().read_text(encoding="utf-8")
                )
        return core.mutate_blocks(
            args.work, delete=args.delete, add=specs, default_page=args.page
        )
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
    try:
        args = parser.parse_args(argv)
    except AgentArgumentError as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 1
    started = time.monotonic()
    try:
        result = _compact_result(args, _dispatch(args))
    except Exception as exc:
        text = json.dumps(
            {"ok": False, "error": str(exc)},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        _record_monitor(
            args, None, str(exc), started,
            response_bytes=len(text.encode("utf-8")),
        )
        print(text, file=sys.stderr)
        return 1
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    _record_monitor(
        args, result, None, started,
        response_bytes=len(text.encode("utf-8")),
    )
    print(text)
    return 0


if __name__ == "__main__":
    try:
        agent_runtime.ensure_cli_runtime(__file__, sys.argv[1:])
    except agent_runtime.AgentRuntimeError as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        raise SystemExit(1)
    raise SystemExit(main())
