"""Agent typesetting session contract (package → edit/fit → QA → proposal → apply)."""

from __future__ import annotations

import copy
import json
import os
import os.path as osp
import shutil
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
    from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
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

    def _write_review(self, findings: list[dict] | None = None) -> dict:
        review = json.loads(
            (self.work / "review.json").read_text(encoding="utf-8")
        )
        for entry in review["pages"]:
            entry["reviewed"] = True
        review["findings"] = list(findings or [])
        (self.work / "review.json").write_text(
            json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return review

    def test_package_edit_fit_propose_apply_roundtrip(self) -> None:
        with self.assertRaises(ValueError):
            core.build_package(self.project, self.project / "work")
        result = core.build_package(self.project, self.work)
        self.assertTrue(result["ok"])
        self.assertEqual(result["translated_blocks"], 1)
        self.assertEqual(result["text_blocks"], 1)
        source_ocr = Path(result["source_ocr"])
        self.assertTrue(source_ocr.is_file())
        self.assertIn("`0:0`", source_ocr.read_text(encoding="utf-8"))
        package = json.loads((self.work / "package.json").read_text(encoding="utf-8"))
        page = package["pages"][0]
        self.assertEqual(page["name"], "p1.png")
        self.assertEqual(page["translated_block_count"], 1)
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
        # Horizontal box blocks keep their authored alignment.
        self.assertEqual(fitted["after"]["alignment"], 0)
        qa_now = core.run_qa(self.work)
        self.assertTrue(qa_now["ok"])
        self.assertEqual(qa_now["verdict"], "pass")

        edit = core.edit_draft(
            self.work,
            {"pages": {"p1.png": [{"id": 0, "line_spacing": 1.1, "stroke_width": 0.12,
                                   "source": "テスト改"}]}},
        )
        self.assertTrue(edit["ok"])
        summary = core.show_blocks(self.work)["blocks"][0]
        self.assertAlmostEqual(summary["line_spacing"], 1.1)
        self.assertAlmostEqual(summary["stroke_width"], 0.12)
        self.assertEqual(summary["source"], "テスト改")

        with self.assertRaises(ValueError):
            core.build_proposal(self.work)
        inspected = core.inspect_work(self.work)
        self.assertTrue(inspected["ok"])
        self.assertEqual(inspected["attention_count"], 0)
        self.assertEqual(inspected["crops"], 0)
        self.assertTrue(Path(inspected["manifest"]).is_file())
        self.assertTrue(
            (self.work / "inspect" / "overviews" / "00.jpg").is_file()
        )
        self._write_review()
        self.assertTrue(core.validate_review(self.work)["ok"])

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

        with self.assertRaises(ValueError):
            core.apply_proposal(
                self.project, self.work / "proposal.json", self.project / "review"
            )
        dest = self.root / "review"
        applied = core.apply_proposal(
            self.project, self.work / "proposal.json", dest
        )
        self.assertTrue(applied["ok"])
        self.assertTrue(applied["requires_human_review"])
        self.assertEqual(
            applied["originals_linked"] + applied["originals_copied"], 1
        )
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
        self.assertEqual(dest_block["text"], ["テスト改"])
        self.assertEqual(dest_payload["directory"], str(dest.resolve()))
        marker = read_ai_draft_marker(dest)
        self.assertIsNotNone(marker)
        self.assertEqual(marker["type"], "ballon_ai_draft")
        self.assertEqual(marker["project_json"], "imgtrans_review.json")
        self.assertEqual(marker["review_report"], "AI_REVIEW.md")
        self.assertEqual(marker["work_dir"], str(self.work.resolve()))
        self.assertTrue((dest / AI_DRAFT_MARKER_NAME).is_file())
        report = (dest / "AI_REVIEW.md").read_text(encoding="utf-8")
        self.assertIn("来源工程", report)
        self.assertIn("人工接手", report)
        self.assertEqual(
            resolve_ai_draft_project(dest),
            (dest / "imgtrans_review.json").resolve(),
        )
        self.assertIsNone(resolve_ai_draft_project(self.project))

    def test_package_bounds_previews_and_groups_only_small_effects(self) -> None:
        project_json = self.project / "imgtrans_proj.json"
        payload = json.loads(project_json.read_text(encoding="utf-8"))
        small = {"xyxy": [10, 10, 75, 85], "label": "onomatopoeia", "text": ["ド"]}
        payload["pages"] = {
            "p1.png": [small] * 9 + [
                {**small, "label": "text", "xyxy": [500, 500, 565, 575]},
                {**small, "xyxy": [500, 500, 565, 575]},
                {**small, "xyxy": [50, 50, 350, 150]},
                {**small, "translation": "砰"},
                {**small, "xyxy": [2500, 10, 2565, 85]},
            ],
            "p2.png": [small] * 8,
        }
        for name, size in {"p1.png": (2400, 1200), "p2.png": (1200, 2400)}.items():
            image = QImage(*size, QImage.Format.Format_RGB32)
            image.fill(QColor("white"))
            self.assertTrue(image.save(str(self.project / name)))
        project_json.write_text(json.dumps(payload), encoding="utf-8")
        original = project_json.read_bytes()

        result = core.build_package(self.project, self.work)
        package = json.loads((self.work / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(result["small_effect_blocks"], 17)
        sheets = package["small_effect_sheets"]
        self.assertEqual([s["refs"] for s in sheets], [
            [f"0:{i}" for i in range(9)] + [f"1:{i}" for i in range(7)], ["1:7"],
        ])
        self.assertEqual(sum(len(p["blocks"]) for p in package["pages"]), 22)
        for page, expected in zip(package["pages"], [(1080, 540), (540, 1080)]):
            for key in ("source_preview", "preview"):
                preview = QImage(str(self.work / page[key]))
                self.assertEqual((preview.width(), preview.height()), expected)
        rendered = core.render_draft(self.work)
        inspected = core.inspect_work(self.work, crops="none")
        manifest = json.loads(Path(inspected["manifest"]).read_text(encoding="utf-8"))
        for path in [*rendered["sheets"], *result["sheets"], *result["small_effect_sheets"],
                     *(p["overview"] for p in manifest["pages"])]:
            image = QImage(str(self.work / path))
            self.assertTrue(0 < max(image.width(), image.height()) <= 1080, path)
        full = QImage(str(self.work / rendered["pages"][0]))
        self.assertEqual((full.width(), full.height()), (2400, 1200))
        source = core.crop_source_sheets(self.work, "1:7,0:13,0:11,0:1,1:0,0:9", out=None, pad=24)
        self.assertEqual(source["empty_regions"], ["0:13"])
        self.assertEqual([s["refs"] for s in source["sheets"]], [
            ["0:1", "0:9", "0:11", "1:0"], ["1:7"],
        ])
        for sheet in source["sheets"]:
            image = QImage(sheet["path"])
            self.assertTrue(0 < max(image.width(), image.height()) <= 1080)
        core.edit_draft(self.work, {"pages": {"p1.png": [{"id": 13, "translation": "越界"}]}})
        qa = core.run_qa(self.work)
        self.assertIn(("0:13", "out_of_bounds"), {(i["ref"], i["code"]) for i in qa["issues"]})
        self.assertEqual(project_json.read_bytes(), original)

    def test_package_builds_source_regions_and_crop_refreshes(self) -> None:
        project_json = self.project / "imgtrans_proj.json"
        payload = json.loads(project_json.read_text(encoding="utf-8"))
        base = payload["pages"]["p1.png"][0]

        def block(xyxy: list[int], *, label: str = "text", translation: str = "译文") -> dict:
            return {**copy.deepcopy(base), "xyxy": xyxy, "label": label,
                    "translation": translation}

        payload["pages"] = {
            "p1.png": [
                block([80, 90, 280, 240]), block([300, 100, 500, 230]),
                block([50, 1000, 220, 1230]), block([800, 1000, 940, 1150],
                                                    label="onomatopoeia", translation=""),
                block([2000, 2000, 2100, 2100], translation=""),
            ],
            "p2.png": [block([100, 100, 400, 300]), block([450, 110, 700, 280])],
        }
        for name, size in {"p1.png": (1200, 1600), "p2.png": (1000, 1200)}.items():
            image = QImage(*size, QImage.Format.Format_RGB32)
            image.fill(QColor("white"))
            self.assertTrue(image.save(str(self.project / name)))
        project_json.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        original = project_json.read_bytes()

        result = core.build_package(self.project, self.work)
        package = json.loads((self.work / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(result["source_region_count"], 3)
        self.assertEqual(len(result["source_regions"]), 3)
        self.assertEqual(package["skipped_region_blocks"], ["0:4"])
        self.assertEqual(len(package["source_regions"]), 3)
        by_ref = {ref: region for region in package["source_regions"] for ref in region["refs"]}
        self.assertEqual(set(by_ref), {"0:0", "0:1", "0:2", "1:0", "1:1"})
        self.assertEqual(by_ref["0:0"]["path"], by_ref["0:1"]["path"])
        self.assertNotEqual(by_ref["0:0"]["path"], by_ref["0:2"]["path"])
        self.assertEqual(by_ref["1:0"]["path"], by_ref["1:1"]["path"])
        first = by_ref["0:0"]
        self.assertLessEqual(first["region"][0], 80)
        self.assertGreaterEqual(first["region"][2], 500)
        self.assertLessEqual(first["size"][0], 1080)
        self.assertLessEqual(first["size"][1], 1080)
        self.assertTrue((self.work / first["path"]).is_file())
        self.assertNotIn("0:3", by_ref)
        self.assertEqual(project_json.read_bytes(), original)

        core.edit_draft(self.work, {"pages": {"p1.png": [{"id": 0, "xyxy": [1000, 200, 1100, 300]}]}})
        custom = self.root / "region_out"
        refreshed = core.crop_regions(self.work, pages="0", out=custom)
        self.assertEqual(refreshed["pages"], ["p1.png"])
        self.assertEqual(refreshed["skipped"], ["0:4"])
        moved = {ref: entry for entry in refreshed["regions"] for ref in entry["refs"]}
        self.assertEqual(set(moved), {"0:0", "0:1", "0:2"})
        self.assertNotEqual(moved["0:0"]["path"], moved["0:1"]["path"])
        self.assertTrue(Path(moved["0:0"]["path"]).is_file())

    def test_edit_normalizes_translation_punctuation_only(self) -> None:
        core.build_package(self.project, self.work)
        patch = {"pages": {"p1.png": [{
            "id": 0, "source": "原文！？……", "translation": "什么！？……⋯\n真的！！.... 1.2",
        }]}}
        expected = "什么⁉…\n真的‼… 1.2"
        applied = core.edit_draft(self.work, patch)["changed_blocks"][0]["applied"]
        self.assertEqual(applied, {"source": "原文！？……", "translation": expected})
        self.assertEqual(core.show_blocks(self.work)["blocks"][0]["translation"], expected)
        self.assertTrue(core.fit_draft(self.work)["results"][0]["eligible"])
        self.assertEqual(core.show_blocks(self.work)["blocks"][0]["translation"], expected)

    def test_fit_constraint_policy_and_line_break_preservation(self) -> None:
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        first = payload["pages"]["p1.png"][0]
        first.update(
            {
                "xyxy": [80, 80, 200, 180],
                "translation": "第一行\n第二行",
                "rich_text": "",
                "bubble_layout": True,
                "src_is_vertical": True,
                "_source_font_size": 18.0,
                "_detected_font_size": 40.0,
                "bubble_shape": {
                    "frame": [20, 20, 280, 210],
                    "nodes": [
                        [0, 0, 0, 0, 0, 0],
                        [1, 0, 1, 0, 1, 0],
                        [1, 1, 1, 1, 1, 1],
                        [0, 1, 0, 1, 0, 1],
                    ],
                },
            }
        )
        first["fontformat"]["vertical"] = True
        first["fontformat"]["alignment"] = 0
        legacy = copy.deepcopy(first)
        legacy.pop("bubble_layout", None)
        legacy.pop("bubble_shape", None)
        legacy.update(
            {
                "det_model": "ppocrv6_onnx",
                "translation": "短句",
                "fontformat": dict(
                    first["fontformat"], font_size=12.0
                ),
            }
        )
        legacy.pop("_source_font_size", None)
        legacy["_detected_font_size"] = -1.0
        payload["pages"]["p1.png"] = [first, legacy]
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

        core.build_package(self.project, self.work)
        fitted = core.fit_draft(self.work)
        by_id = {row["id"]: row for row in fitted["results"]}
        self.assertEqual(by_id[0]["constraint"], "bubble")
        self.assertEqual(by_id[1]["constraint"], "box")
        self.assertEqual(by_id[1]["after"]["font_size"], 12.0)
        self.assertGreaterEqual(by_id[0]["after"]["font_size"], 30.0)
        self.assertEqual(by_id[0]["after"]["vertical_alignment"], 0)
        blocks = core.show_blocks(self.work)["blocks"]
        self.assertEqual(blocks[0]["translation"], "第一行\n第二行")
        self.assertEqual(blocks[0]["layout_constraint"], "bubble")
        self.assertEqual(blocks[0]["vertical_alignment"], 0)
        self.assertEqual(
            blocks[0]["xyxy"], [20.0, 20.0, 300.0, 230.0]
        )
        self.assertEqual(blocks[1]["translation"], "短句")

    def test_vertical_bubble_fit_measures_centered_alignment(self) -> None:
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        block = payload["pages"]["p1.png"][0]
        block.update(
            {
                "xyxy": [33.629, 601.992, 234.533, 913.744],
                "translation": "艾露！\n再累也要\n把臂摆好！",
                "rich_text": "",
                "bubble_layout": True,
                "src_is_vertical": True,
                "_source_font_size": 25.0833,
                "_detected_font_size": 32.0,
                "bubble_shape": {
                    "frame": [33.629, 601.992, 200.904, 311.752],
                    "nodes": [
                        [0.90427, 0.63663, 1.0, 0.40216, 0.80855, 0.8711],
                        [0.32667, 0.92454, 0.54995, 1.0, 0.1034, 0.84908],
                        [0.09573, 0.36337, 0.0, 0.59784, 0.19145, 0.1289],
                        [0.67333, 0.07546, 0.45005, 0.0, 0.8966, 0.15092],
                    ],
                },
            }
        )
        block["fontformat"].update(
            {
                "font_family": "Noto Serif SC",
                "font_size": 32.0,
                "font_weight": 700,
                "alignment": 1,
                "vertical_alignment": 0,
                "vertical": True,
                "line_spacing": 1.2,
                "letter_spacing": 1.1,
            }
        )
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        canvas = QImage(360, 1000, QImage.Format.Format_RGB32)
        canvas.fill(QColor(255, 255, 255))
        canvas.save(str(self.project / "p1.png"), "PNG")

        core.build_package(self.project, self.work)
        fitted = core.fit_draft(self.work)
        row = fitted["results"][0]
        self.assertEqual(row["constraint"], "bubble")
        self.assertEqual(row["after"]["vertical_alignment"], 0)
        self.assertLessEqual(row["after"]["font_size"], 32.0)
        qa = core.run_qa(self.work)
        self.assertEqual(qa["summary"]["hard_fail_count"], 0)

    def test_fit_shrinks_before_adding_wrapped_lines(self) -> None:
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        block = payload["pages"]["p1.png"][0]
        block.update(
            {
                "xyxy": [30, 30, 190, 230],
                "translation": "第一行译文非常非常长\n短",
                "rich_text": "",
                "bubble_layout": False,
                "_source_font_size": 30.0,
                "_detected_font_size": -1.0,
            }
        )
        block["fontformat"].update(
            {
                "font_family": "Noto Serif SC",
                "font_size": 30.0,
                "vertical": True,
                "alignment": 1,
                "vertical_alignment": 0,
                "line_spacing": 1.2,
                "letter_spacing": 1.1,
            }
        )
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

        core.build_package(self.project, self.work)
        fitted = core.fit_draft(self.work)
        row = fitted["results"][0]
        self.assertEqual(row["constraint"], "box")
        # At 30px the block fits only by wrapping the explicit first line
        # into extra columns; preserving the authored 2 columns shrinks it.
        self.assertLess(row["after"]["font_size"], 30.0)
        self.assertEqual(core.run_qa(self.work)["summary"]["hard_fail_count"], 0)

    def test_inspect_attention_and_review_gate(self) -> None:
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        first = copy.deepcopy(payload["pages"]["p1.png"][0])
        first["translation"] = "测试"
        broken = copy.deepcopy(first)
        broken["xyxy"] = [20, 140, 180, 250]
        broken["translation"] = "这是一行非常非常长的测试译文需要被重新折行\n！"
        broken["fontformat"]["font_size"] = 20.0
        broken["_source_font_size"] = 20
        broken["rich_text"] = ""
        broken["det_model"] = None
        broken["bubble_layout"] = False
        broken["tags"] = {"ocr_low_conf": {"score": 0.2}}
        missing = copy.deepcopy(first)
        missing["xyxy"] = [190, 140, 300, 250]
        missing["translation"] = ""
        missing["rich_text"] = ""
        missing["fontformat"]["font_size"] = 20.0
        missing["_source_font_size"] = 20
        missing["det_model"] = None
        missing["bubble_layout"] = False
        payload["pages"]["p1.png"] = [first, broken, missing]
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

        core.build_package(self.project, self.work)
        core.edit_draft(
            self.work, {"pages": {"p1.png": [{"id": 0, "font_size": 31.0}]}}
        )
        inspected = core.inspect_work(self.work)
        self.assertEqual(inspected["crops"], 0)
        self.assertEqual(inspected["attention"], [
            {**item, "crop": None}
            for item in core.inspect_work(self.work, crops="flagged")["attention"]
        ])
        codes_by_ref: dict[str, set[str]] = {}
        for item in inspected["attention"]:
            codes_by_ref.setdefault(item["ref"], set()).add(item["code"])
        self.assertIn("line_rewrap", codes_by_ref["0:1"])
        self.assertIn("orphan_line", codes_by_ref["0:1"])
        self.assertIn("ocr_low_conf", codes_by_ref["0:1"])
        self.assertIn("missing_translation", codes_by_ref["0:2"])
        self.assertTrue(
            (self.work / "inspect" / "crops" / "0_1.png").is_file()
        )
        qa = core.run_qa(self.work)
        ack_codes = {
            issue["code"] for issue in qa["issues"] if issue.get("ack_required")
        }
        self.assertIn("line_rewrap", ack_codes)
        self.assertIn("missing_translation", ack_codes)

        self._write_review(
            [
                {
                    "ref": "0:1",
                    "code": "line_rewrap",
                    "category": "line_break",
                    "severity": "obvious",
                    "issue": "第一行超框会被二次折行",
                    "action": "fixed",
                }
            ]
        )
        with self.assertRaisesRegex(ValueError, "marked fixed but still present"):
            core.validate_review(self.work)

        self._write_review(
            [
                {
                    "ref": "0:1",
                    "code": "line_rewrap",
                    "category": "line_break",
                    "severity": "obvious",
                    "issue": "第一行超框会被二次折行，需人工决定断句",
                    "action": "needs_human",
                },
                {
                    "ref": "0:1",
                    "code": "orphan_line",
                    "category": "line_break",
                    "severity": "minor",
                    "issue": "行尾单独标点",
                    "action": "accepted",
                },
                {
                    "ref": "0:1",
                    "code": "ocr_low_conf",
                    "category": "ocr",
                    "severity": "minor",
                    "issue": "OCR 低置信，已核对原图",
                    "action": "accepted",
                },
                {
                    "ref": "0:2",
                    "code": "missing_translation",
                    "category": "translation",
                    "severity": "obvious",
                    "issue": "缺译文",
                    "action": "needs_human",
                },
            ]
        )
        validated = core.validate_review(self.work)
        self.assertTrue(validated["ok"])
        self.assertEqual(len(validated["needs_human"]), 2)

        proposal = core.build_proposal(self.work)
        self.assertEqual(proposal["status"], "ready_for_review")
        self.assertEqual(proposal["needs_human"], 2)
        dest = self.root / "review_attention"
        core.apply_proposal(self.project, self.work / "proposal.json", dest)
        report = (dest / "AI_REVIEW.md").read_text(encoding="utf-8")
        self.assertIn("待人工处理", report)
        self.assertIn("需人工决定断句", report)

    def test_controller_opens_marked_ai_draft(self) -> None:
        core.build_package(self.project, self.work)
        core.fit_draft(self.work)
        core.inspect_work(self.work)
        self._write_review()
        proposal = core.build_proposal(self.work)
        self.assertEqual(proposal["status"], "ready_for_review")
        dest = self.root / "review_open"
        core.apply_proposal(self.project, self.work / "proposal.json", dest)

        from ui_qml.main_window_controller import MainWindowController

        controller = MainWindowController(persist=False)
        self.assertTrue(controller.loadProject(str(dest)))
        self.assertEqual(len(controller._pages), 1)
        self.assertTrue((dest / AI_DRAFT_MARKER_NAME).is_file())

    def test_prepare_workspace_layout_and_link(self) -> None:
        images = self.root / "images"
        images.mkdir()
        shutil.copy2(self.project / "p1.png", images / "p1.png")
        workspace = self.root / "workspace"
        with self.assertRaises(ValueError):
            core.prepare_workspace(self.project, self.project / "workspace")
        prepared = core.prepare_workspace(images, workspace, name="demo")
        self.assertTrue(prepared["ok"])
        self.assertEqual(prepared["source_kind"], "images")
        self.assertEqual(prepared["images"], 1)
        self.assertEqual(prepared["blocks"], 0)
        project_out = Path(prepared["project_dir"])
        work_out = Path(prepared["work_dir"])
        review_out = Path(prepared["review_dir"])
        self.assertTrue(project_out.is_dir())
        self.assertTrue((project_out / "p1.png").is_file())
        self.assertTrue((project_out / "imgtrans_demo.json").is_file())
        self.assertTrue(work_out.is_dir())
        for doc_name in (
            "brief.md", "synopsis.md", "glossary.md", "questions.md", "decisions.md"
        ):
            self.assertTrue((work_out / doc_name).is_file(), doc_name)
        self.assertIn("workflow_gate", prepared)
        self.assertFalse(prepared["workflow_gate"]["required"])
        self.assertFalse(review_out.exists())
        self.assertEqual(
            core.build_package(project_out, work_out)["pages"], 1
        )
        from ui_qml.main_window_controller import MainWindowController

        controller = MainWindowController(persist=False)
        self.assertTrue(controller.loadProject(str(project_out)))
        self.assertEqual(len(controller._pages), 1)
        with self.assertRaises(ValueError):
            core.prepare_workspace(images, workspace, name="demo")
        existing_ws = self.root / "workspace_project"
        prepared_project = core.prepare_workspace(
            self.project, existing_ws, name="from_proj"
        )
        self.assertEqual(prepared_project["source_kind"], "project")
        self.assertEqual(prepared_project["blocks"], 1)
        source_json = json.loads(
            (Path(prepared_project["project_dir"]) / "imgtrans_from_proj.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertIn("p1.png", source_json["pages"])
        self.assertEqual(
            source_json["directory"], str(Path(prepared_project["project_dir"]).resolve())
        )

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

    def test_large_book_gate_requires_docs_and_confirmation(self) -> None:
        for name in ("p2.png", "p3.png", "p4.png"):
            shutil.copy2(self.project / "p1.png", self.project / name)
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        for name in ("p2.png", "p3.png", "p4.png"):
            payload["pages"][name] = []
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        core.build_package(self.project, self.work)
        core.edit_draft(
            self.work,
            {"pages": {"p1.png": [{"id": 0, "translation": "短译", "font_size": 22}]}},
        )
        with self.assertRaisesRegex(ValueError, "Large-book confirmation gate"):
            core.build_proposal(self.work)

        core._write_workdir_doc_templates(self.work)
        pending = core.workdir_gate_state(self.work, 4, 1)
        self.assertTrue(pending["required"])
        self.assertFalse(pending["ready"])
        self.assertEqual(sorted(pending["unfilled_docs"]), sorted(core._WORKDIR_DOC_NAMES))
        self.assertFalse(pending["confirmation_recorded"])

        nl = chr(10)
        docs = {
            "brief.md": nl.join(["# 任务说明", "", "- 目标语言：简体中文", "- 确认状态：已确认", ""]),
            "synopsis.md": nl.join(["# 梗概", "", "测试梗概。", ""]),
            "glossary.md": nl.join(["# 术语表", "", "| 原文 | 译名 | 备注 |", "|---|---|---|", "| テスト | 测试 | |", ""]),
            "questions.md": nl.join(["# 待确认问题", "", "无", ""]),
            "decisions.md": nl.join(["# 用户确认记录", "", "- 状态：已确认", "- 用户确认按建议继续。", ""]),
        }
        for name, text in docs.items():
            (self.work / name).write_text(text, encoding="utf-8")
        ready = core.workdir_gate_state(self.work, 4, 1)
        self.assertTrue(ready["ready"])
        self.assertTrue(ready["confirmation_recorded"])

        core.inspect_work(self.work)
        self._write_review()
        proposal = core.build_proposal(self.work, note="gate passed")
        self.assertEqual(proposal["status"], "ready_for_review")

    def test_source_outline_hint_is_advisory_only(self) -> None:
        image = QImage(320, 260, QImage.Format.Format_RGB32)
        image.fill(QColor(128, 128, 128))
        painter = QPainter(image)
        try:
            painter.fillRect(60, 50, 200, 160, QColor(255, 255, 255))
            painter.fillRect(95, 80, 130, 100, QColor(0, 0, 0))
        finally:
            painter.end()
        self.assertTrue(image.save(str(self.project / "p1.png"), "PNG"))

        result = core.build_package(self.project, self.work)
        self.assertGreaterEqual(result["source_outline_hints"], 1)
        package = json.loads((self.work / "package.json").read_text(encoding="utf-8"))
        hint = package["pages"][0]["blocks"][0].get("source_outline_hint")
        self.assertIsNotNone(hint)
        self.assertEqual(hint["light_rgb"], [255, 255, 255])
        self.assertEqual(hint["dark_rgb"], [0, 0, 0])
        source_ocr = Path(result["source_ocr"]).read_text(encoding="utf-8")
        self.assertIn("source_outline_hint(advisory)", source_ocr)

        qa = core.run_qa(self.work)
        hints = [
            issue for issue in qa["issues"]
            if issue["code"] == "source_outline_hint"
        ]
        self.assertEqual(len(hints), 1)
        self.assertFalse(hints[0].get("ack_required", False))
        payload = json.loads(
            (self.project / "imgtrans_proj.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            float(payload["pages"]["p1.png"][0]["fontformat"].get("stroke_width", 0.0)),
            0.0,
        )

    def test_qa_contrast_counts_stroke_on_dark_background(self) -> None:
        image = QImage(320, 260, QImage.Format.Format_RGB32)
        image.fill(QColor(0, 0, 0))
        image.save(str(self.project / "p1.png"), "PNG")
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        block = payload["pages"]["p1.png"][0]
        block["translation"] = "短译"
        block["fontformat"]["frgb"] = [0, 0, 0]
        block["fontformat"]["font_size"] = 22.0
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        core.build_package(self.project, self.work)
        without_stroke = core.run_qa(self.work)
        self.assertIn(
            "low_contrast", {issue["code"] for issue in without_stroke["issues"]}
        )
        core.edit_draft(
            self.work, {"pages": {"p1.png": [{"id": 0, "stroke_width": 0.15}]}}
        )
        with_stroke = core.run_qa(self.work)
        self.assertNotIn(
            "low_contrast", {issue["code"] for issue in with_stroke["issues"]}
        )

    def _vertical_legacy_block(self, **updates) -> None:
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        block = payload["pages"]["p1.png"][0]
        block.pop("_source_font_size", None)
        block.update(
            {
                "rich_text": "",
                "bubble_layout": False,
                "src_is_vertical": True,
                "_detected_font_size": -1.0,
            }
        )
        block["fontformat"].update(
            {
                "font_size": 40.0,
                "vertical": True,
                "alignment": 1,
                "vertical_alignment": 0,
                "line_spacing": 1.2,
                "letter_spacing": 1.1,
            }
        )
        block.update(updates)
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        return payload_path

    def test_fit_grows_back_after_translation_shortens(self) -> None:
        self._vertical_legacy_block(
            xyxy=[30, 30, 150, 250], translation="这是一段很长很长的测试译文"
        )
        core.build_package(self.project, self.work)
        shrunk = core.fit_draft(self.work)["results"][0]
        self.assertLess(shrunk["after"]["font_size"], 40.0)
        core.edit_draft(
            self.work, {"pages": {"p1.png": [{"id": 0, "translation": "短句"}]}}
        )
        regrown = core.fit_draft(self.work)["results"][0]
        self.assertEqual(regrown["after"]["font_size"], 40.0)
        # An explicitly authored smaller size stays the cap.
        core.edit_draft(
            self.work, {"pages": {"p1.png": [{"id": 0, "font_size": 20}]}}
        )
        explicit = core.fit_draft(self.work)["results"][0]
        self.assertEqual(explicit["after"]["font_size"], 20.0)

    def test_fit_falls_back_to_page_style_for_implausible_size(self) -> None:
        payload_path = self._vertical_legacy_block(
            xyxy=[30, 30, 150, 250], translation="短句"
        )
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        first = payload["pages"]["p1.png"][0]
        second = copy.deepcopy(first)
        second["xyxy"] = [170, 30, 290, 250]
        first["fontformat"]["font_size"] = 1.0
        payload["pages"]["p1.png"] = [first, second]
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        core.build_package(self.project, self.work)
        package = json.loads((self.work / "package.json").read_text(encoding="utf-8"))
        attention = {
            flag["code"] for flag in package["pages"][0]["blocks"][0]["attention"]
        }
        self.assertIn("abnormal_font_size", attention)
        rows = {row["id"]: row for row in core.fit_draft(self.work)["results"]}
        self.assertEqual(rows[0]["after"]["font_size"], 40.0)

    def test_fit_keeps_short_vertical_translation_in_one_column(self) -> None:
        self._vertical_legacy_block(
            xyxy=[30, 30, 150, 220], translation="回头再逗他"
        )
        core.build_package(self.project, self.work)
        row = core.fit_draft(self.work)["results"][0]
        self.assertEqual(row["lines"], 1)
        self.assertTrue(row["single_column"])
        self.assertLess(row["after"]["font_size"], 40.0)
        self.assertGreaterEqual(row["after"]["font_size"], 0.7 * 40.0)
        # A long translation wraps naturally instead of shrinking too far.
        core.edit_draft(
            self.work,
            {
                "pages": {
                    "p1.png": [
                        {"id": 0, "translation": "这是一段很长很长的测试译文需要自然分列"}
                    ]
                }
            },
        )
        wrapped = core.fit_draft(self.work)["results"][0]
        self.assertFalse(wrapped["single_column"])
        self.assertGreaterEqual(wrapped["lines"], 2)

    def test_qa_contrast_samples_under_glyphs_not_the_block_box(self) -> None:
        # Dark artwork fills the block rectangle on both sides of a white
        # bubble: the old whole-rectangle sample saw it as a dark backdrop.
        image = QImage(320, 260, QImage.Format.Format_RGB32)
        image.fill(QColor(255, 255, 255))
        painter = QPainter(image)
        try:
            painter.fillRect(30, 30, 40, 200, QColor(0, 0, 0))
            painter.fillRect(250, 30, 40, 200, QColor(0, 0, 0))
        finally:
            painter.end()
        self.assertTrue(image.save(str(self.project / "p1.png"), "PNG"))
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        block = payload["pages"]["p1.png"][0]
        block["translation"] = "短译"
        block["fontformat"]["frgb"] = [0, 0, 0]
        block["fontformat"]["font_size"] = 22.0
        block["fontformat"]["alignment"] = 1
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        core.build_package(self.project, self.work)
        qa = core.run_qa(self.work)
        self.assertNotIn("low_contrast", {issue["code"] for issue in qa["issues"]})

    def test_package_flags_text_rule_anomalies_on_imported_projects(self) -> None:
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        block = payload["pages"]["p1.png"][0]
        block["text"] = ["これめちゃ大変じやない！？"]
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        result = core.build_package(self.project, self.work)
        package = json.loads((self.work / "package.json").read_text(encoding="utf-8"))
        attention = {
            flag["code"]: flag for flag in package["pages"][0]["blocks"][0]["attention"]
        }
        self.assertEqual(
            attention["ocr_low_conf"]["detail"]["reasons"], ["fullsize_combining_kana"]
        )
        source_ocr = Path(result["source_ocr"]).read_text(encoding="utf-8")
        self.assertIn("fullsize_combining_kana", source_ocr)
        self.assertIn("| H | [30, 30, 290, 230] |", source_ocr)

    def _residue_pair(self, keep):
        """Source page with three columns of dark strokes; keep(c, y) picks the strokes left in the base."""

        def draw(predicate):
            image = QImage(160, 220, QImage.Format.Format_RGB32)
            image.fill(QColor(255, 255, 255))
            painter = QPainter(image)
            try:
                for column, x in enumerate((45, 70, 95)):
                    for y in range(30, 190, 16):
                        if predicate(column, y):
                            painter.fillRect(x, y, 10, 10, QColor(0, 0, 0))
            finally:
                painter.end()
            return image

        raw = [{"xyxy": [30, 20, 130, 200], "lines": [[[30, 20], [130, 20], [130, 200], [30, 200]]]}]

        def run(base):
            summaries = [{"id": 0, "source": "あの…なんかへンかな"}]
            count = core._attach_base_residue(summaries, raw, draw(lambda c, y: True), base)
            return count, summaries[0].get("base_residue")

        return draw, run

    def test_base_residue_flags_untouched_text_but_not_outline_or_clean_base(self) -> None:
        draw, run = self._residue_pair(None)
        count, detail = run(draw(lambda c, y: True))
        self.assertEqual(count, 1)
        self.assertEqual(detail["unchanged_lettering_ratio"], 1.0)
        self.assertEqual(run(draw(lambda c, y: False))[0], 0)
        # An untouched bubble outline alone is line art, not lettering.
        outline = QImage(160, 220, QImage.Format.Format_RGB32)
        outline.fill(QColor(255, 255, 255))
        painter = QPainter(outline)
        try:
            painter.setPen(QColor(0, 0, 0))
            painter.setBrush(QColor(255, 255, 255))
            painter.drawRect(30, 20, 100, 180)
        finally:
            painter.end()
        self.assertEqual(run(outline)[0], 0)

    def test_base_residue_partial_clean_still_flags_leftover_column(self) -> None:
        draw, run = self._residue_pair(None)
        # One of three columns plus half of the next survives: the ratio drops
        # below the main threshold while a big chunk of ink is still there.
        base = draw(lambda c, y: c == 0 or (c == 1 and y < 100))
        count, detail = run(base)
        self.assertEqual(count, 1)
        self.assertLess(detail["unchanged_lettering_ratio"], 0.55)
        self.assertGreaterEqual(detail["leftover_pixels"], 400)

    def test_package_builds_low_conf_sheet(self) -> None:
        payload_path = self.project / "imgtrans_proj.json"
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        payload["pages"]["p1.png"][0]["text"] = ["これめちゃ大変じやない！？"]
        payload_path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        result = core.build_package(self.project, self.work)
        self.assertEqual(result["low_conf_blocks"], 1)
        self.assertEqual(len(result["low_conf_sheets"]), 1)
        self.assertTrue((self.work / result["low_conf_sheets"][0]).is_file())
        package = json.loads((self.work / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(package["low_conf_sheets"][0]["refs"], ["0:0"])

    def test_blocks_add_delete_repackages_and_remaps_draft(self) -> None:
        core.build_package(self.project, self.work)
        added = core.mutate_blocks(
            self.work,
            add={
                "page": 0,
                "xyxy": [20, 20, 90, 200],
                "source": "追加",
                "vertical": True,
            },
        )
        self.assertTrue(added["ok"])
        self.assertEqual(added["blocks"], 2)
        self.assertEqual(added["added_count"], 1)
        self.assertEqual(added["added"][0]["ref"], "0:1")
        core.edit_draft(
            self.work,
            {
                "pages": {
                    "p1.png": [
                        {"id": 1, "translation": "追记"},
                        {
                            "id": 1,
                            "xyxy": [20, 20, 100, 200],
                            "lines": [[[20, 20], [100, 20], [100, 200], [20, 200]]],
                        },
                    ]
                }
            },
        )
        deleted = core.mutate_blocks(self.work, delete="0:0")
        self.assertEqual(deleted["blocks"], 1)
        self.assertEqual(deleted["deleted"], ["0:0"])
        blocks = core.show_blocks(self.work)["blocks"]
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["ref"], "0:0")
        self.assertEqual(blocks[0]["source"], "追加")
        self.assertEqual(blocks[0]["translation"], "追记")
        self.assertEqual(blocks[0]["xyxy"], [20.0, 20.0, 100.0, 200.0])
        self.assertTrue(blocks[0]["vertical"])
        with self.assertRaises(ValueError):
            core.mutate_blocks(self.work)
        with self.assertRaises(ValueError):
            core.mutate_blocks(self.work, add={"page": 0, "xyxy": [1, 1, 999, 999]})

    def test_repair_blocks_runs_block_task_with_apply_flag(self) -> None:
        core.build_package(self.project, self.work)
        fake = self.root / "fake_worker.py"
        fake.write_text(
            "import json, sys\n"
            "job = json.loads(open(sys.argv[2], encoding='utf-8').read())\n"
            "assert job['task_mode'] == 'block' and job['apply_inpaint_patches'] is True\n"
            "assert job['payload']['mode'] == 3 and job['payload']['selected_ids'] == [0]\n"
            "assert job['payload']['blocks'][0]['block']['xyxy'] == [30, 30, 290, 230]\n"
            "print('BT_PIPE_EVENT ' + json.dumps({'type': 'done', 'status': 'succeeded',\n"
            "  'message': 'ok', 'summary': {'applied_patches': [0], 'errors': []}}))\n",
            encoding="utf-8",
        )
        result = core.repair_blocks(
            self.work, "0:0", worker_script=fake, pipeline_python=sys.executable
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["repaired_blocks"], 1)
        self.assertEqual(result["pages"][0]["repaired"], [0])
        self.assertEqual(result["inpainter"], "lg_inpaint")
        with self.assertRaises(ValueError):
            core.repair_blocks(
                self.work, "9:0", worker_script=fake, pipeline_python=sys.executable
            )

    def test_worker_applies_only_masked_patch_pixels(self) -> None:
        import numpy as np

        from ui_qml import qml_pipeline_worker as worker

        class FakeProject:
            def __init__(self) -> None:
                self.current_img = "p1.png"
                self.img_array = np.full((20, 20, 3), 100, np.uint8)
                self.inpainted_array = np.full((20, 20, 3), 100, np.uint8)
                self.mask_array = np.zeros((20, 20), np.uint8)
                self.saved: dict = {}

            def save_inpainted(self, name, img):
                self.saved["inpainted"] = img

            def save_mask(self, name, mask):
                self.saved["mask"] = mask

            def update_page_progress(self, name, bits):
                self.saved["bits"] = bits

            def save(self):
                self.saved["saved"] = True

        patch = np.full((10, 10, 3), 255, np.uint8)
        patch_mask = np.zeros((10, 10), np.uint8)
        patch_mask[2:5, 2:5] = 255
        project = FakeProject()
        applied, errors = worker._apply_inpaint_patches(
            project,
            "p1.png",
            [
                {
                    "id": 3,
                    "rect": [5, 5, 15, 15],
                    "image_png_b64": worker._encode_png(patch),
                    "mask_png_b64": worker._encode_png(patch_mask),
                }
            ],
        )
        self.assertEqual(applied, [3])
        self.assertEqual(errors, [])
        out = project.saved["inpainted"]
        self.assertTrue((out[7:10, 7:10] == 255).all())
        self.assertTrue((out[5:7, 5:15] == 100).all())
        self.assertEqual(int(project.saved["mask"].sum()), 255 * 9)
        # The project JSON stays untouched so the Agent package hash survives.
        self.assertNotIn("saved", project.saved)
        self.assertNotIn("bits", project.saved)

    def test_agent_guide_exposes_workflow_contract(self) -> None:
        guide = core.agent_guide()
        self.assertTrue(guide["ok"])
        self.assertIn("<project_dir>", guide["loop"][1])
        workflow = guide["workflow"]
        self.assertTrue(workflow["phases"])
        self.assertTrue(workflow["human_checkpoints"])
        self.assertIn("blocks=0", workflow["phases"][1])
        self.assertIn("pages >= 4 or total blocks >= 20", workflow["phases"][2])
        self.assertIn("glossary.md", guide["workdir_docs"]["glossary"])
        self.assertIn("run_quality.json", guide["monitoring"]["automatic"])
        self.assertTrue(guide["access"]["surfaces"].startswith("CLI and MCP only"))
        topic = core.agent_guide("typesetting_norms")
        self.assertEqual(topic["type"], "agent_typeset_guide_topic")
        self.assertIn("line_breaks", topic["data"])
        with self.assertRaises(ValueError):
            core.agent_guide("no_such_topic")


if __name__ == "__main__":
    unittest.main()
