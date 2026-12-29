"""Agent typesetting session contract (package → edit/fit → QA → proposal → apply)."""

from __future__ import annotations

import json
import os
import os.path as osp
import sys
import tempfile
import unittest
from pathlib import Path

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "windows" if os.name == "nt" else "offscreen")

HAS_QML = True
try:
    from PySide6.QtGui import QColor, QGuiApplication, QImage
except Exception:  # pragma: no cover - legacy env has no PySide6
    HAS_QML = False

if HAS_QML:
    from ui_qml import agent_typeset as core
    from ui_qml.ai_draft import (
        AI_DRAFT_MARKER_NAME,
        read_ai_draft_marker,
        resolve_ai_draft_project,
    )

    _APP = QGuiApplication.instance() or QGuiApplication([])


def _make_project(root: Path) -> Path:
    project = root / "proj"
    project.mkdir(parents=True)
    image = QImage(320, 260, QImage.Format.Format_RGB32)
    image.fill(QColor(255, 255, 255))
    image.save(str(project / "p1.png"), "PNG")
    payload = {
        "directory": str(project),
        "current_img": "p1.png",
        "pages": {
            "p1.png": [
                {
                    "xyxy": [30, 30, 290, 230],
                    "lines": [[[30, 30], [290, 30], [290, 230], [30, 230]]],
                    "text": ["テスト"],
                    "translation": "这是一段很长很长的测试译文用来触发自动排版缩放",
                    "_source_font_size": 30,
                    "det_model": "koharu",
                    "fontformat": {
                        "font_family": "Microsoft YaHei UI",
                        "font_size": 60.0,
                        "alignment": 0,
                        "vertical": False,
                        "line_spacing": 1.2,
                        "letter_spacing": 1.0,
                        "text_effects": {
                            "overall_opacity": 1.0,
                            "effects": [],
                        },
                    },
                }
            ]
        },
    }
    (project / "imgtrans_proj.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    return project


@unittest.skipUnless(HAS_QML, "PySide6 environment required")
class AgentTypesetSessionTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.project = _make_project(self.root)
        self.work = self.root / "work"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_package_edit_fit_propose_apply_roundtrip(self) -> None:
        result = core.build_package(self.project, self.work)
        self.assertTrue(result["ok"])
        package = json.loads((self.work / "package.json").read_text(encoding="utf-8"))
        page = package["pages"][0]
        self.assertEqual(page["name"], "p1.png")
        block = page["blocks"][0]
        self.assertEqual(block["source"], "テスト")
        self.assertIn("fits", block["checks"])
        self.assertTrue((self.work / page["sheet"]).is_file())

        with self.assertRaises(ValueError):
            core.edit_draft(
                self.work,
                {"pages": {"p1.png": [{"id": 0, "font_size": 99999}]}},
            )
        with self.assertRaises(ValueError):
            core.edit_draft(
                self.work,
                {"pages": {"p1.png": [{"id": 0, "unknown_field": 1}]}},
            )

        fit = core.fit_draft(self.work)
        fitted = fit["results"][0]
        self.assertTrue(fitted["eligible"])
        self.assertLess(fitted["after"]["font_size"], fitted["before"]["font_size"])
        self.assertEqual(fitted["after"]["alignment"], 1)
        self.assertEqual(core.run_qa(self.work)["verdict"], "pass")

        edit = core.edit_draft(
            self.work,
            {"pages": {"p1.png": [{"id": 0, "line_spacing": 1.1, "stroke_width": 0.12}]}},
        )
        self.assertTrue(edit["ok"])
        summary = core.show_blocks(self.work)["blocks"][0]
        self.assertAlmostEqual(summary["line_spacing"], 1.1)
        self.assertAlmostEqual(summary["stroke_width"], 0.12)

        proposal = core.build_proposal(self.work, note="test")
        self.assertEqual(proposal["status"], "ready_for_review")
        self.assertTrue(proposal["requires_human_review"])
        proposal_data = json.loads(
            (self.work / "proposal.json").read_text(encoding="utf-8")
        )
        self.assertTrue(proposal_data["requires_human_review"])
        fields = proposal_data["changes"][0]["after"]
        self.assertIn("font_size", fields)
        self.assertIn("line_spacing", fields)

        dest = self.root / "review"
        applied = core.apply_proposal(
            self.project, self.work / "proposal.json", dest
        )
        self.assertTrue(applied["ok"])
        self.assertTrue(applied["requires_human_review"])
        source_payload = json.loads(
            (self.project / "imgtrans_proj.json").read_text(encoding="utf-8")
        )
        self.assertAlmostEqual(
            source_payload["pages"]["p1.png"][0]["fontformat"]["font_size"], 60.0
        )
        dest_payload = json.loads(
            (dest / "imgtrans_review.json").read_text(encoding="utf-8")
        )
        dest_block = dest_payload["pages"]["p1.png"][0]
        self.assertAlmostEqual(
            dest_block["fontformat"]["font_size"], fields["font_size"]
        )
        self.assertAlmostEqual(dest_block["fontformat"]["line_spacing"], 1.1)
        self.assertEqual(dest_payload["directory"], str(dest.resolve()))
        marker = read_ai_draft_marker(dest)
        self.assertIsNotNone(marker)
        self.assertEqual(marker["type"], "ballon_ai_draft")
        self.assertEqual(marker["project_json"], "imgtrans_review.json")
        self.assertTrue((dest / AI_DRAFT_MARKER_NAME).is_file())
        self.assertEqual(
            resolve_ai_draft_project(dest),
            (dest / "imgtrans_review.json").resolve(),
        )
        self.assertIsNone(resolve_ai_draft_project(self.project))

    def test_controller_opens_marked_ai_draft(self) -> None:
        core.build_package(self.project, self.work)
        core.fit_draft(self.work)
        proposal = core.build_proposal(self.work)
        self.assertEqual(proposal["status"], "ready_for_review")
        dest = self.root / "review_open"
        core.apply_proposal(self.project, self.work / "proposal.json", dest)

        from ui_qml.main_window_controller import MainWindowController

        controller = MainWindowController(persist=False)
        self.assertTrue(controller.openAiDraft(str(dest)))
        self.assertEqual(len(controller._pages), 1)
        self.assertFalse(controller.openAiDraft(str(self.project)))

    def test_stale_project_is_rejected(self) -> None:
        core.build_package(self.project, self.work)
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        payload["pages"]["p1.png"][0]["translation"] = "改过的译文"
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        with self.assertRaises(ValueError):
            core.show_blocks(self.work)


if __name__ == "__main__":
    unittest.main()
