"""Temporary run-quality monitor for the external Agent CLI.

Every successful or failed CLI/MCP invocation that can be associated with a
work directory appends a compact event under ``<work>/monitor/events.jsonl``
and refreshes ``<work>/run_quality.json`` + ``<work>/run_quality.md``.  The
report is deterministic and derived only from real command results; the host
agent may add a qualitative summary through ``monitor --summary/--rating``.

This module uses the standard library only and never modifies a project.
Set ``BT_AGENT_MONITOR=0`` to disable automatic collection (temporary switch).
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

SCHEMA = "ballon.agent.quality/1"
MONITOR_DIRNAME = "monitor"
EVENTS_FILENAME = "events.jsonl"
REPORT_JSON_FILENAME = "run_quality.json"
REPORT_MD_FILENAME = "run_quality.md"
AGENT_SUMMARY_FILENAME = "agent_summary.json"
ENV_DISABLE = "BT_AGENT_MONITOR"

_MAX_ERROR_CHARS = 600
_RATINGS = ("good", "mixed", "poor")


def monitor_enabled(env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    value = str(source.get(ENV_DISABLE, "") or "").strip().lower()
    return value not in ("0", "false", "off", "no")


def _now_iso(ts: float | None = None) -> str:
    stamp = time.time() if ts is None else ts
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M:%S")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def _write_json_atomic(path: Path, payload: Any) -> None:
    _write_text_atomic(
        path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    )


def _arg_value(args: Any, key: str, default: Any = None) -> Any:
    if isinstance(args, Mapping):
        return args.get(key, default)
    return getattr(args, key, default)


def resolve_work_dir(
    command: str, args: Any, result: Mapping[str, Any] | None = None
) -> Path | None:
    """Best-effort work directory for one invocation; None when not applicable."""
    candidate: Any = None
    if isinstance(result, Mapping):
        candidate = result.get("work_dir") or result.get("work")
    if not candidate:
        candidate = _arg_value(args, "work")
    if not candidate and command == "apply":
        proposal = _arg_value(args, "proposal")
        if proposal:
            proposal_path = Path(str(proposal)).expanduser()
            payload = _read_json(proposal_path)
            if isinstance(payload, Mapping):
                candidate = payload.get("work_dir")
            if not candidate:
                parent = proposal_path.parent
                if (parent / "package.json").is_file() or (
                    parent / MONITOR_DIRNAME / EVENTS_FILENAME
                ).is_file():
                    candidate = parent
    if not candidate:
        return None
    try:
        work = Path(str(candidate)).expanduser().resolve()
    except Exception:
        return None
    return work if work.is_dir() else None


def _issue_code_counts(issues: Any) -> dict[str, dict[str, int]]:
    result = {"hard": {}, "warning": {}}
    if not isinstance(issues, list):
        return result
    for issue in issues:
        if not isinstance(issue, Mapping):
            continue
        severity = str(issue.get("severity") or "")
        if severity not in result:
            continue
        code = str(issue.get("code") or "unknown")
        result[severity][code] = result[severity].get(code, 0) + 1
    return result


def _attention_code_counts(items: Any) -> dict[str, int]:
    counts: Counter[str] = Counter()
    if isinstance(items, list):
        for item in items:
            if isinstance(item, Mapping):
                counts[str(item.get("code") or "unknown")] += 1
    return dict(sorted(counts.items()))


def extract_metrics(command: str, result: Any) -> dict[str, Any]:
    """Select compact, JSON-safe quality metrics from one command result."""
    if not isinstance(result, Mapping):
        return {}
    metrics: dict[str, Any] = {}

    def take(*keys: str) -> None:
        for key in keys:
            if key in result:
                metrics[key] = result[key]

    if command == "prepare":
        take(
            "images", "blocks", "source_kind", "originals_linked",
            "originals_copied",
        )
        gate = result.get("workflow_gate")
        if isinstance(gate, Mapping):
            metrics["workflow_gate"] = {
                "required": bool(gate.get("required")),
                "ready": bool(gate.get("ready")),
            }
    elif command == "preprocess":
        take(
            "pages", "selected_page_count", "blocks", "elapsed",
        )
        stages = result.get("stages")
        if isinstance(stages, list):
            metrics["stages"] = [
                {
                    key: entry.get(key)
                    for key in (
                        "stage", "status", "elapsed", "completed", "skipped",
                        "failed",
                    )
                    if key in entry
                }
                for entry in stages
                if isinstance(entry, Mapping)
            ]
    elif command == "package":
        take(
            "pages", "blocks", "translated_blocks", "source_region_count",
            "small_effect_blocks", "source_outline_hints",
        )
    elif command == "edit":
        if isinstance(result.get("changed_total"), int):
            metrics["changed_block_count"] = int(result["changed_total"])
        else:
            metrics["changed_block_count"] = len(result.get("changed_blocks") or [])
        take("dry_run", "override_blocks")
    elif command == "fit":
        results = result.get("results")
        results = results if isinstance(results, list) else []
        if isinstance(result.get("results_total"), int):
            metrics["eligible_blocks"] = int(result["results_total"])
        else:
            metrics["eligible_blocks"] = len(results)
        if isinstance(result.get("changed_blocks"), int):
            metrics["fitted_blocks"] = int(result["changed_blocks"])
        else:
            metrics["fitted_blocks"] = sum(
                1 for entry in results
                if isinstance(entry, Mapping) and entry.get("changed")
            )
        if isinstance(result.get("summary"), Mapping):
            metrics["fit_summary"] = dict(result["summary"])
        take("dry_run", "auto_size", "consistent")
    elif command == "render":
        pages = result.get("pages")
        if isinstance(pages, list):
            metrics["rendered_pages"] = len(pages)
        sheets = result.get("sheets")
        if isinstance(sheets, list):
            metrics["sheets"] = len(sheets)
    elif command == "qa":
        summary = result.get("summary")
        metrics["verdict"] = result.get("verdict")
        if isinstance(summary, Mapping):
            metrics["summary"] = dict(summary)
        issues = result.get("issues")
        if isinstance(result.get("issues_total"), int):
            metrics["issue_count"] = result["issues_total"]
        else:
            metrics["issue_count"] = len(issues) if isinstance(issues, list) else 0
        metrics["ack_required_count"] = sum(
            1
            for issue in (issues or [])
            if isinstance(issue, Mapping) and issue.get("ack_required")
        ) if isinstance(issues, list) else 0
        metrics["issue_codes"] = (
            result.get("issue_codes") or _issue_code_counts(issues)
        )
    elif command == "inspect":
        take("pages", "overviews", "crops", "attention_count")
        metrics["attention_codes"] = (
            result.get("attention_codes")
            or _attention_code_counts(result.get("attention"))
        )
    elif command == "review":
        take("pages_reviewed", "finding_count", "open_attention")
        for key, source in (
            ("needs_human", "needs_human"),
            ("accepted", "accepted"),
            ("fixed", "fixed"),
        ):
            value = result.get(source)
            metrics[key] = len(value) if isinstance(value, list) else 0
    elif command == "propose":
        metrics["proposal_status"] = result.get("status")
        take(
            "changed_blocks", "hard_fail_count", "warning_count",
            "review_findings",
        )
        needs_human = result.get("needs_human")
        if isinstance(needs_human, int):
            metrics["needs_human"] = needs_human
        elif isinstance(needs_human, list):
            metrics["needs_human"] = len(needs_human)
    elif command == "apply":
        take("applied_changes", "applied_fields", "originals_linked",
             "originals_copied")
        metrics["dest"] = result.get("dest")
    elif command == "show":
        blocks = result.get("blocks")
        if isinstance(blocks, list):
            metrics["blocks"] = len(blocks)
        if isinstance(result.get("blocks_total"), int):
            metrics["blocks_total"] = result["blocks_total"]
    elif command == "crop":
        for key in ("crops", "sheets", "images", "regions"):
            value = result.get(key)
            if isinstance(value, list):
                metrics[f"crop_{key}"] = len(value)
                break
    return metrics


def _option_snapshot(command: str, args: Any) -> dict[str, Any]:
    ignored = {
        "command", "source_dir", "workspace", "project_dir", "work", "proposal",
        "dest", "patch", "out", "review_file", "config", "detector", "ocr",
        "inpainter", "translator", "source_lang", "target_lang", "no_config",
        "summary", "rating", "summary_file",
    }
    source = dict(args) if isinstance(args, Mapping) else vars(args)
    snapshot: dict[str, Any] = {}
    for key, value in source.items():
        if key in ignored or value in (None, False, "", [], ()):
            continue
        if isinstance(value, (str, int, float, bool)):
            snapshot[key] = value
    return snapshot


def events_path(work_dir: Path) -> Path:
    return work_dir / MONITOR_DIRNAME / EVENTS_FILENAME


def report_json_path(work_dir: Path) -> Path:
    return work_dir / REPORT_JSON_FILENAME


def report_md_path(work_dir: Path) -> Path:
    return work_dir / REPORT_MD_FILENAME


def _load_events(work_dir: Path) -> list[dict[str, Any]]:
    path = events_path(work_dir)
    if not path.is_file():
        return []
    events: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except Exception:
            continue
        if isinstance(entry, dict):
            events.append(entry)
    return events


def _record_event(work_dir: Path, event: dict[str, Any]) -> Path:
    path = events_path(work_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
    return path


def _agent_summary(work_dir: Path) -> dict[str, Any] | None:
    payload = _read_json(work_dir / MONITOR_DIRNAME / AGENT_SUMMARY_FILENAME)
    return payload if isinstance(payload, dict) and payload else None


def _build_report(
    work_dir: Path, events: list[dict[str, Any]]
) -> dict[str, Any]:
    command_stats: dict[str, dict[str, Any]] = {}
    failures: list[dict[str, Any]] = []
    for index, event in enumerate(events):
        command = str(event.get("command") or "unknown")
        ok = bool(event.get("ok", False))
        duration = int(event.get("duration_ms") or 0)
        stat = command_stats.setdefault(
            command,
            {
                "calls": 0,
                "failed": 0,
                "total_ms": 0,
                "max_ms": 0,
                "last_ok": None,
                "last_ts": None,
            },
        )
        stat["calls"] += 1
        stat["failed"] += 0 if ok else 1
        stat["total_ms"] += duration
        stat["max_ms"] = max(int(stat["max_ms"]), duration)
        stat["last_ok"] = ok
        stat["last_ts"] = event.get("ts")
        if not ok:
            failures.append(
                {
                    "index": index,
                    "ts": event.get("ts"),
                    "command": command,
                    "error": event.get("error") or "",
                }
            )
    for stat in command_stats.values():
        calls = max(1, int(stat["calls"]))
        stat["avg_ms"] = int(round(int(stat["total_ms"]) / calls))

    # The latest successful package starts the current draft cycle; earlier
    # qa/review results were cleared by package and must not leak into it.
    cycle_start = 0
    for index, event in enumerate(events):
        if event.get("command") == "package" and event.get("ok"):
            cycle_start = index
    cycle = [
        (cycle_start + offset, event)
        for offset, event in enumerate(events[cycle_start:])
    ]

    latest: dict[str, tuple[int, dict[str, Any]]] = {}
    mutation_index = -1
    edit_calls = 0
    fit_calls = 0
    render_calls = 0
    mutation_blocks = 0
    for index, event in cycle:
        command = str(event.get("command") or "")
        if not event.get("ok"):
            continue
        metrics = event.get("metrics") or {}
        if command in ("prepare", "preprocess", "package", "qa", "inspect",
                       "review", "propose", "apply", "render"):
            latest[command] = (index, metrics)
        elif command == "edit" and not metrics.get("dry_run"):
            edit_calls += 1
            mutation_index = index
            mutation_blocks += int(metrics.get("changed_block_count") or 0)
        elif command == "fit" and not metrics.get("dry_run"):
            fit_calls += 1
            mutation_index = index
            mutation_blocks += int(metrics.get("changed_blocks") or 0)
        if command == "render":
            render_calls += 1

    package = latest.get("package", (None, {}))[1]
    preprocess = latest.get("preprocess", (None, {}))[1]
    qa_index, qa = latest.get("qa", (None, {}))
    inspect_index, inspect = latest.get("inspect", (None, {}))
    review_index, review = latest.get("review", (None, {}))
    propose_index, propose = latest.get("propose", (None, {}))
    apply_metrics = latest.get("apply", (None, {}))[1]

    stale: list[str] = []
    if qa_index is not None and mutation_index > qa_index:
        stale.append("qa_after_edits")
    if review_index is not None and mutation_index > review_index:
        stale.append("review_after_edits")
    if propose_index is not None and mutation_index > propose_index:
        stale.append("proposal_after_edits")
    if qa_index is None and mutation_index >= 0:
        stale.append("no_qa_for_edits")

    gaps: list[str] = []
    if package and package.get("blocks"):
        if "qa" not in latest:
            gaps.append("qa_not_run")
        if "inspect" not in latest:
            gaps.append("inspect_not_run")
        if "propose" not in latest:
            gaps.append("propose_not_run")
        if "apply" not in latest:
            gaps.append("apply_not_run")
    elif "prepare" in latest and not package:
        gaps.append("package_not_run")

    qa_summary = qa.get("summary") if isinstance(qa, Mapping) else None
    if isinstance(qa_summary, Mapping) and "hard_fail_count" in qa_summary:
        hard_fail_count = int(qa_summary.get("hard_fail_count") or 0)
    else:
        hard_fail_count = int(propose.get("hard_fail_count") or 0)
    if isinstance(qa_summary, Mapping) and "warning_count" in qa_summary:
        warning_count = int(qa_summary.get("warning_count") or 0)
    else:
        warning_count = int(propose.get("warning_count") or 0)
    needs_human = int(
        review["needs_human"]
        if "needs_human" in review
        else propose.get("needs_human") or 0
    )
    applied_changes = int(apply_metrics.get("applied_changes") or 0)
    summary_payload = _agent_summary(work_dir)

    unrecovered = [
        failure
        for failure in failures
        if not any(
            later.get("command") == failure["command"] and later.get("ok")
            for later in events[int(failure["index"]) + 1 :]
        )
    ]

    verdict_reasons: list[str] = []
    if hard_fail_count > 0 or propose.get("proposal_status") == "needs_fix":
        verdict = "needs_fix"
        verdict_reasons.append("QA 硬失败或提案状态为 needs_fix")
    elif "apply" not in latest or applied_changes <= 0:
        verdict = "incomplete"
        verdict_reasons.append("尚未 apply 到审阅副本")
    else:
        if warning_count > 0:
            verdict_reasons.append(f"QA 警告 {warning_count} 条")
        if needs_human > 0:
            verdict_reasons.append(f"needs_human {needs_human} 条")
        if stale:
            verdict_reasons.append("编辑后未重跑 QA/检查/审阅")
        if unrecovered:
            verdict_reasons.append(f"{len(unrecovered)} 次失败调用未重试")
        if (summary_payload or {}).get("rating") == "poor":
            verdict_reasons.append("Agent 自评 poor")
        verdict = "attention" if verdict_reasons else "clean"

    total_ms = sum(int(event.get("duration_ms") or 0) for event in events)
    response_totals: dict[str, dict[str, int]] = {}
    total_response_bytes = 0
    for event in events:
        size = event.get("response_bytes")
        if size is None:
            continue
        total_response_bytes += int(size)
        command = str(event.get("command") or "unknown")
        bucket = response_totals.setdefault(command, {"total": 0, "max": 0})
        bucket["total"] += int(size)
        bucket["max"] = max(bucket["max"], int(size))
    parsed_blocks = int(
        package.get("blocks")
        or preprocess.get("blocks")
        or 0
    )
    result: dict[str, Any] = {
        "ok": True,
        "schema": SCHEMA,
        "type": "agent_run_quality",
        "updated": int(time.time()),
        "updated_text": _now_iso(),
        "work_dir": str(work_dir),
        "verdict": verdict,
        "verdict_reasons": verdict_reasons,
        "metrics": {
            "invocations": len(events),
            "failed_invocations": len(failures),
            "unrecovered_failures": len(unrecovered),
            "total_elapsed_seconds": round(total_ms / 1000.0, 3),
            "response_bytes_total": total_response_bytes,
            "response_bytes_by_command": response_totals,
            "transport": events[-1].get("transport") if events else None,
            "pages": int(package.get("pages") or preprocess.get("pages") or 0),
            "blocks": parsed_blocks,
            # package ran before any edit, so QA's block count is the live figure
            "translated_blocks": int(
                (qa_summary or {}).get("translated_blocks")
                or package.get("translated_blocks")
                or 0
            ),
            "edit_calls": edit_calls,
            "fit_calls": fit_calls,
            "mutation_changed_blocks": mutation_blocks,
            "render_calls": render_calls,
            "qa": {
                "ran": qa_index is not None,
                "verdict": qa.get("verdict"),
                "hard_fail_count": hard_fail_count,
                "warning_count": warning_count,
                "pass_rate_pct": (qa_summary or {}).get("pass_rate_pct"),
                "issue_codes": qa.get("issue_codes") or {},
            },
            "inspect": {
                "ran": inspect_index is not None,
                "attention_count": inspect.get("attention_count"),
                "attention_codes": inspect.get("attention_codes") or {},
            },
            "review": {
                "ran": review_index is not None or propose_index is not None,
                "pages_reviewed": review.get("pages_reviewed"),
                "finding_count": review.get("finding_count"),
                "needs_human": needs_human,
                "accepted": review.get("accepted"),
                "fixed": review.get("fixed"),
            },
            "proposal": {
                "ran": propose_index is not None,
                "status": propose.get("proposal_status"),
                "changed_blocks": propose.get("changed_blocks"),
            },
            "apply": {
                "ran": "apply" in latest,
                "applied_changes": applied_changes,
            },
            "stale": stale,
            "workflow_gaps": gaps,
        },
        "commands": dict(sorted(command_stats.items())),
        "failures": failures[-30:],
        "latest_events": [
            {
                "ts": event.get("ts"),
                "command": event.get("command"),
                "ok": event.get("ok"),
                "duration_ms": event.get("duration_ms"),
                **({"error": event.get("error")} if event.get("error") else {}),
            }
            for event in events[-20:]
        ],
        "agent_review": summary_payload,
    }
    return result


def _render_markdown(report: Mapping[str, Any]) -> str:
    metrics = report.get("metrics") or {}
    qa = metrics.get("qa") or {}
    review = metrics.get("review") or {}
    inspect = metrics.get("inspect") or {}
    proposal = metrics.get("proposal") or {}
    apply_metrics = metrics.get("apply") or {}
    lines = [
        "# Agent 运行质量报告（临时监测）",
        "",
        f"- 工作目录：`{report.get('work_dir', '')}`",
        f"- 更新时间：{report.get('updated_text', '')}",
        f"- 自动结论：`{report.get('verdict', '')}`"
        + (
            "（" + "；".join(report.get("verdict_reasons") or []) + "）"
            if report.get("verdict_reasons")
            else ""
        ),
        f"- 调用统计：{metrics.get('invocations', 0)} 次，失败 "
        f"{metrics.get('failed_invocations', 0)} 次，累计 "
        f"{metrics.get('total_elapsed_seconds', 0)} 秒，工具返回累计 "
        f"{metrics.get('response_bytes_total', 0)} 字节",
        "",
        "## 核心指标",
        "",
        "| 指标 | 值 |",
        "|---|---|",
        f"| 页数 | {metrics.get('pages', 0)} |",
        f"| 总块数 | {metrics.get('blocks', 0)} |",
        f"| 已有译文块 | {metrics.get('translated_blocks', 0)} |",
        f"| 编辑/拟合调用 | {metrics.get('edit_calls', 0)} / "
        f"{metrics.get('fit_calls', 0)} |",
        f"| 渲染调用 | {metrics.get('render_calls', 0)} |",
        f"| 最新 QA | {qa.get('verdict') or '未运行'}（硬失败 "
        f"{qa.get('hard_fail_count', 0)}，警告 {qa.get('warning_count', 0)}，"
        f"通过率 {qa.get('pass_rate_pct', '—')}%） |",
        f"| 检查 attention | {inspect.get('attention_count', '—')} |",
        f"| 审校记录 | 已审页 {review.get('pages_reviewed', '—')}，问题 "
        f"{review.get('finding_count', '—')}，待人工 "
        f"{review.get('needs_human', 0)} |",
        f"| 提案状态 | {proposal.get('status') or '未生成'} |",
        f"| 已应用变更 | {apply_metrics.get('applied_changes', 0)} |",
        "",
    ]
    stale = metrics.get("stale") or []
    gaps = metrics.get("workflow_gaps") or []
    lines += ["## 流程提示", ""]
    if stale:
        lines.append("- 过期检查：" + ", ".join(f"`{item}`" for item in stale))
    if gaps:
        lines.append("- 未完成阶段：" + ", ".join(f"`{item}`" for item in gaps))
    if not stale and not gaps:
        lines.append("- 未发现过期检查或流程缺口。")
    lines.append("")

    issue_codes = qa.get("issue_codes") or {}
    if issue_codes:
        lines += ["## QA 问题分布", "", "| 级别 | code | 数量 |", "|---|---|---|"]
        for severity in ("hard", "warning"):
            for code, count in sorted((issue_codes.get(severity) or {}).items()):
                lines.append(f"| {severity} | `{code}` | {count} |")
        lines.append("")

    commands = report.get("commands") or {}
    if commands:
        lines += [
            "## 命令统计",
            "",
            "| 命令 | 调用 | 失败 | 总耗时(s) | 平均(ms) | 最大(ms) |",
            "|---|---|---|---|---|---|",
        ]
        for command, stat in commands.items():
            lines.append(
                f"| `{command}` | {stat.get('calls', 0)} | "
                f"{stat.get('failed', 0)} | "
                f"{round(int(stat.get('total_ms') or 0) / 1000.0, 2)} | "
                f"{stat.get('avg_ms', 0)} | {stat.get('max_ms', 0)} |"
            )
        lines.append("")

    failures = report.get("failures") or []
    if failures:
        lines += ["## 失败调用", ""]
        for failure in failures[-10:]:
            lines.append(
                f"- `{failure.get('command', '')}`："
                f"{_md_inline(failure.get('error', ''), 180)}"
            )
        lines.append("")

    agent_review = report.get("agent_review")
    lines += ["## 运行时 Agent 总结", ""]
    if isinstance(agent_review, Mapping):
        if agent_review.get("rating"):
            lines.append(f"- 自评：`{agent_review.get('rating')}`")
        if agent_review.get("summary"):
            lines.append(f"- 总结：{_md_inline(agent_review.get('summary'), 800)}")
        if agent_review.get("updated_text"):
            lines.append(f"- 记录时间：{agent_review.get('updated_text')}")
    else:
        lines.append(
            "- 尚未填写；Agent 收尾时可运行 "
            "`monitor -w <work> --summary \"...\" --rating good|mixed|poor`。"
        )
    lines += [
        "",
        "## 数据说明",
        "",
        "- 本报告由确定性命令事件自动生成，原始事件在 "
        "`monitor/events.jsonl`，可用 `monitor -w <work>` 重新汇总。",
        "- 临时监测开关：环境变量 `BT_AGENT_MONITOR=0` 可关闭自动记录；"
        "报告只作改进参考，不是流程闸门。",
        "",
    ]
    return "\n".join(lines)


def _md_inline(value: Any, limit: int) -> str:
    text = str(value or "").replace("\r", " ").replace("\n", " ").strip()
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text or "—"


def write_report(
    work_dir: str | Path, *, events: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    work = Path(work_dir).expanduser().resolve()
    event_list = _load_events(work) if events is None else events
    report = _build_report(work, event_list)
    _write_json_atomic(report_json_path(work), report)
    _write_text_atomic(report_md_path(work), _render_markdown(report))
    report["events_path"] = str(events_path(work))
    report["report_json"] = str(report_json_path(work))
    report["report_markdown"] = str(report_md_path(work))
    return report


def record_invocation(
    command: str,
    args: Any,
    *,
    result: Any = None,
    error: str | None = None,
    elapsed_ms: float = 0.0,
    response_bytes: int | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    """Append one invocation event and refresh the work-directory report."""
    if not monitor_enabled(env) or command == "monitor":
        return None
    work = resolve_work_dir(
        command, args, result if isinstance(result, Mapping) else None
    )
    if work is None:
        return None
    ts = time.time()
    source_env = os.environ if env is None else env
    transport = str(source_env.get("BT_AGENT_TRANSPORT") or "cli")
    event = {
        "ts": ts,
        "command": command,
        "ok": error is None,
        "duration_ms": max(0, int(round(float(elapsed_ms or 0.0)))),
        "transport": transport,
        "response_bytes": (
            None if response_bytes is None else max(0, int(response_bytes))
        ),
        "options": _option_snapshot(command, args),
        "error": (
            str(error)[: _MAX_ERROR_CHARS] if error is not None else None
        ),
        "metrics": extract_metrics(command, result),
    }
    _record_event(work, event)
    return write_report(work)


def save_agent_summary(
    work_dir: str | Path,
    *,
    summary: str | None = None,
    rating: str | None = None,
    summary_file: str | None = None,
) -> dict[str, Any]:
    work = Path(work_dir).expanduser().resolve()
    if not work.is_dir():
        raise ValueError(f"Work directory not found: {work}")
    if rating is not None and rating not in _RATINGS:
        raise ValueError(
            f"rating must be one of: {', '.join(_RATINGS)}"
        )
    existing = _agent_summary(work) or {}
    payload = dict(existing)
    if summary_file:
        path = Path(summary_file).expanduser().resolve()
        if not path.is_file():
            raise ValueError(f"Summary file not found: {path}")
        summary = path.read_text(encoding="utf-8")
    if summary is not None:
        text = str(summary).strip()
        if not text:
            raise ValueError("summary must not be empty")
        payload["summary"] = text
    if rating is not None:
        payload["rating"] = rating
    if payload:
        payload["updated"] = int(time.time())
        payload["updated_text"] = _now_iso()
        _write_json_atomic(
            work / MONITOR_DIRNAME / AGENT_SUMMARY_FILENAME, payload
        )
    return write_report(work)


def monitor_work(
    work_dir: str | Path,
    *,
    summary: str | None = None,
    rating: str | None = None,
    summary_file: str | None = None,
) -> dict[str, Any]:
    if summary is not None or rating is not None or summary_file is not None:
        return save_agent_summary(
            work_dir, summary=summary, rating=rating, summary_file=summary_file
        )
    work = Path(work_dir).expanduser().resolve()
    if not work.is_dir():
        raise ValueError(f"Work directory not found: {work}")
    return write_report(work)


__all__ = [
    "ENV_DISABLE",
    "SCHEMA",
    "extract_metrics",
    "monitor_enabled",
    "monitor_work",
    "record_invocation",
    "resolve_work_dir",
    "save_agent_summary",
    "write_report",
]
