"""Temporary agent run-quality monitor contract."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))
sys.path.insert(0, str(APP_ROOT / "tools"))
os.chdir(APP_ROOT)

from ui_qml import agent_monitor  # noqa: E402


class AgentMonitorTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.work = Path(self._tmp.name) / "work"
        self.work.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_invocation_events_build_deterministic_report(self) -> None:
        agent_monitor.record_invocation(
            "package",
            {"work": str(self.work)},
            result={"work": str(self.work), "pages": 2, "blocks": 5,
                    "translated_blocks": 4, "source_region_count": 1},
            elapsed_ms=120,
        )
        agent_monitor.record_invocation(
            "edit",
            {"work": str(self.work), "dry_run": False},
            result={"ok": True, "changed_blocks": [{"id": 0}],
                    "override_blocks": 1},
            elapsed_ms=30,
        )
        qa = agent_monitor.record_invocation(
            "qa",
            {"work": str(self.work)},
            result={
                "ok": True,
                "verdict": "pass",
                "summary": {"hard_fail_count": 0, "warning_count": 1,
                            "pass_rate_pct": 100.0},
                "issues": [{"code": "heavy_stroke", "severity": "warning"}],
            },
            elapsed_ms=80,
        )
        self.assertEqual(qa["verdict"], "incomplete")
        self.assertEqual(qa["metrics"]["pages"], 2)
        self.assertEqual(qa["metrics"]["blocks"], 5)
        self.assertEqual(qa["metrics"]["edit_calls"], 1)
        self.assertEqual(qa["metrics"]["qa"]["warning_count"], 1)
        self.assertEqual(
            qa["metrics"]["qa"]["issue_codes"]["warning"]["heavy_stroke"], 1
        )
        self.assertTrue((self.work / "monitor" / "events.jsonl").is_file())
        self.assertTrue((self.work / "run_quality.json").is_file())
        self.assertTrue((self.work / "run_quality.md").is_file())

    def test_edit_after_qa_is_reported_stale(self) -> None:
        args = {"work": str(self.work)}
        agent_monitor.record_invocation(
            "package", args,
            result={"work": str(self.work), "pages": 1, "blocks": 1},
        )
        agent_monitor.record_invocation(
            "qa", args,
            result={"ok": True, "verdict": "pass",
                    "summary": {"hard_fail_count": 0, "warning_count": 0},
                    "issues": []},
        )
        agent_monitor.record_invocation(
            "edit", args,
            result={"ok": True, "changed_blocks": [{"id": 0}],
                    "override_blocks": 1},
        )
        report = agent_monitor.write_report(self.work)
        self.assertIn("qa_after_edits", report["metrics"]["stale"])

    def test_apply_clean_and_agent_summary(self) -> None:
        args = {"work": str(self.work)}
        agent_monitor.record_invocation(
            "package", args,
            result={"work": str(self.work), "pages": 1, "blocks": 1,
                    "translated_blocks": 1},
        )
        agent_monitor.record_invocation(
            "qa", args,
            result={"ok": True, "verdict": "pass",
                    "summary": {"hard_fail_count": 0, "warning_count": 0,
                                "pass_rate_pct": 100.0},
                    "issues": []},
        )
        agent_monitor.record_invocation(
            "inspect", args,
            result={"ok": True, "pages": 1, "attention_count": 0,
                    "attention": []},
        )
        agent_monitor.record_invocation(
            "review", args,
            result={"ok": True, "pages_reviewed": 1, "finding_count": 0,
                    "needs_human": [], "accepted": [], "fixed": []},
        )
        agent_monitor.record_invocation(
            "propose", args,
            result={"ok": True, "status": "ready_for_review",
                    "changed_blocks": 1, "hard_fail_count": 0,
                    "warning_count": 0, "review_findings": 0,
                    "needs_human": 0},
        )
        agent_monitor.record_invocation(
            "apply", args,
            result={"ok": True, "applied_changes": 1, "applied_fields": 2,
                    "dest": str(Path(self._tmp.name) / "review")},
        )
        report = agent_monitor.save_agent_summary(
            self.work, summary="glossary was clear; one retry", rating="mixed"
        )
        self.assertEqual(report["verdict"], "clean")
        self.assertEqual(report["metrics"]["apply"]["applied_changes"], 1)
        self.assertEqual(report["agent_review"]["rating"], "mixed")
        self.assertIn("glossary was clear", report["agent_review"]["summary"])
        markdown = (self.work / "run_quality.md").read_text(encoding="utf-8")
        self.assertIn("glossary was clear", markdown)

    def test_apply_resolves_work_dir_from_proposal(self) -> None:
        proposal = self.work / "proposal.json"
        proposal.write_text(
            json.dumps({"type": "typeset_proposal",
                        "work_dir": str(self.work)}),
            encoding="utf-8",
        )
        agent_monitor.record_invocation(
            "apply",
            {"proposal": str(proposal), "dest": "D:/review"},
            result={"ok": True, "applied_changes": 1},
        )
        report = json.loads(
            (self.work / "run_quality.json").read_text(encoding="utf-8")
        )
        self.assertEqual(report["metrics"]["invocations"], 1)

    def test_failed_invocation_and_disable_switch(self) -> None:
        self.assertIsNone(
            agent_monitor.record_invocation(
                "edit",
                {"work": str(self.work)},
                error="Invalid edit patch",
                elapsed_ms=10,
                env={"BT_AGENT_MONITOR": "0"},
            )
        )
        self.assertFalse((self.work / "monitor").exists())
        report = agent_monitor.record_invocation(
            "edit", {"work": str(self.work)}, error="Invalid edit patch"
        )
        self.assertEqual(report["metrics"]["invocations"], 1)
        self.assertEqual(report["metrics"]["failed_invocations"], 1)
        self.assertEqual(report["metrics"]["unrecovered_failures"], 1)

    def test_cli_monitor_command_returns_report(self) -> None:
        import agent_typeset as cli

        self.assertEqual(cli.main(["monitor", "-w", str(self.work)]), 0)
        self.assertTrue((self.work / "run_quality.json").is_file())

    def test_cli_failure_is_recorded_automatically(self) -> None:
        import agent_typeset as cli

        self.assertEqual(cli.main(["crop", "-w", str(self.work)]), 1)
        report = json.loads(
            (self.work / "run_quality.json").read_text(encoding="utf-8")
        )
        self.assertEqual(report["metrics"]["failed_invocations"], 1)
        self.assertEqual(report["failures"][-1]["command"], "crop")

    def test_response_bytes_and_transport_are_recorded(self) -> None:
        report = agent_monitor.record_invocation(
            "edit",
            {"work": str(self.work)},
            result={"ok": True, "changed_blocks": [{"id": 0}]},
            elapsed_ms=15,
            response_bytes=2048,
            env={"BT_AGENT_TRANSPORT": "mcp"},
        )
        self.assertEqual(report["metrics"]["response_bytes_total"], 2048)
        self.assertEqual(report["metrics"]["transport"], "mcp")
        self.assertEqual(
            report["metrics"]["response_bytes_by_command"]["edit"]["max"], 2048
        )

    def test_cli_compact_result_caps_large_lists(self) -> None:
        import argparse

        import agent_typeset as cli

        args = argparse.Namespace(
            command="show", full_output=False, pages=None, ids=None
        )
        full = {"ok": True, "blocks": [{"id": i} for i in range(50)]}
        compact = cli._compact_result(args, full)
        self.assertEqual(len(compact["blocks"]), 20)
        self.assertEqual(compact["blocks_total"], 50)
        self.assertTrue(compact["blocks_truncated"])
        args.full_output = True
        self.assertEqual(cli._compact_result(args, full), full)

        qa_args = argparse.Namespace(command="qa", full_output=False)
        issues = [
            {"severity": "warning", "code": "overlap"} for _ in range(50)
        ]
        qa = cli._compact_result(
            qa_args,
            {"ok": True, "issues": issues, "summary": {"warning_count": 50}},
        )
        self.assertEqual(len(qa["issues"]), 30)
        self.assertEqual(qa["issues_total"], 50)
        self.assertEqual(qa["issue_codes"]["warning"]["overlap"], 50)

        edit_args = argparse.Namespace(command="edit", full_output=False)
        changed = [
            {"ref": f"0:{i}", "applied": {"translation": "x" * 100}, "block": {"id": i}}
            for i in range(100)
        ]
        edited = cli._compact_result(
            edit_args, {"ok": True, "changed_blocks": changed}
        )
        self.assertEqual(len(edited["changed_blocks"]), 60)
        self.assertEqual(edited["changed_total"], 100)
        self.assertNotIn("block", edited["changed_blocks"][0])
        self.assertTrue(edited["changed_blocks"][0]["applied"]["translation"].endswith("(+40)"))

        fit_args = argparse.Namespace(command="fit", full_output=False)
        same_box = [0, 0, 1, 1]
        rows = [
            {
                "ref": "0:0", "eligible": True, "changed": True, "lines": 1,
                "fitted_px": 37,
                "before": {"font_size": 40.0, "xyxy": same_box},
                "after": {"font_size": 36.5, "xyxy": same_box},
            },
            {
                "ref": "0:1", "eligible": True, "changed": True, "lines": 1,
                "fitted_px": 40,
                "before": {"font_size": 40.0, "xyxy": same_box},
                "after": {"font_size": 40.0, "xyxy": same_box},
            },
        ]
        fitted = cli._compact_result(fit_args, {"ok": True, "results": rows})
        self.assertEqual([row["ref"] for row in fitted["results"]], ["0:0"])
        self.assertEqual(fitted["results"][0]["font_size"], [40.0, 36.5])
        self.assertEqual(fitted["unchanged_rows"], 1)

        parser = cli._build_parser()
        parsed = parser.parse_args(["guide", "--topic", "typesetting_norms"])
        self.assertEqual(parsed.topic, "typesetting_norms")
        parsed_full = parser.parse_args(["show", "-w", "W", "--full"])
        self.assertTrue(parsed_full.full_output)


if __name__ == "__main__":
    unittest.main()
