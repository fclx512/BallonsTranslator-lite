"""Review-time translation helpers and QML-controller flow contract."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))
os.chdir(APP_ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "windows" if os.name == "nt" else "offscreen")

HAS_QML = True
try:
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtGui import QColor, QGuiApplication, QImage
except Exception:  # pragma: no cover - legacy env has no PySide6
    HAS_QML = False

from ui_qml import review_translate as rt  # noqa: E402

if HAS_QML:
    from ui_qml.main_window_controller import MainWindowController
    from ui_qml.theme_bridge import ThemeBridge

    _APP = QGuiApplication.instance() or QGuiApplication([])


def _make_project(root: Path, blocks: list[dict] | None = None) -> Path:
    project = root / "proj"
    project.mkdir(parents=True)
    if HAS_QML:
        image = QImage(320, 220, QImage.Format.Format_RGB32)
        image.fill(QColor(255, 255, 255))
        image.save(str(project / "p1.png"), "PNG")
        image2 = QImage(320, 220, QImage.Format.Format_RGB32)
        image2.fill(QColor(250, 250, 250))
        image2.save(str(project / "p2.png"), "PNG")
    else:
        (project / "p1.png").write_bytes(b"")
        (project / "p2.png").write_bytes(b"")
    if blocks is None:
        blocks = [
            {
                "id": 0,
                "xyxy": [20, 20, 240, 120],
                "text": ["テスト"],
                "translation": "旧译文",
                "rich_text": "<p>旧译文</p>",
                "lines": [[[20, 20], [240, 20], [240, 120], [20, 120]]],
                "src_is_vertical": False,
                "fontformat": {"font_family": "Microsoft YaHei UI", "font_size": 24.0},
            },
            {
                "id": 1,
                "xyxy": [20, 130, 240, 200],
                "text": [""],
                "translation": "",
                "lines": [[[20, 130], [240, 130], [240, 200], [20, 200]]],
                "src_is_vertical": False,
                "fontformat": {"font_family": "Microsoft YaHei UI", "font_size": 24.0},
            },
            {
                "id": 2,
                "xyxy": [250, 20, 310, 120],
                "text": ["二つ目"],
                "translation": "",
                "rich_text": "",
                "lines": [[[250, 20], [310, 20], [310, 120], [250, 120]]],
                "src_is_vertical": True,
                "fontformat": {"font_family": "Microsoft YaHei UI", "font_size": 24.0},
            },
        ]
    payload = {
        "directory": str(project),
        "current_img": "p1.png",
        "pages": {
            "p1.png": blocks,
            "p2.png": [
                {
                    "id": 0,
                    "xyxy": [20, 20, 240, 120],
                    "text": ["前页"],
                    "translation": "",
                    "lines": [[[20, 20], [240, 20], [240, 120], [20, 120]]],
                    "fontformat": {"font_family": "Microsoft YaHei UI", "font_size": 24.0},
                }
            ],
        },
    }
    (project / f"imgtrans_{project.name}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    return project


class ReviewTranslateCoreTest(unittest.TestCase):
    def test_workdir_docs_and_glossary_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = _make_project(root)
            work = root / "proj_ai_work"
            work.mkdir()
            (work / "glossary.md").write_text(
                "| 原文 | 译名 | 备注 |\n|---|---|---|\n| 勇者 | Hero | 主角 |\n"
                "| 魔法 | Magic |  |\n",
                encoding="utf-8",
            )
            (work / "synopsis.md").write_text("主角前往王都。", encoding="utf-8")
            (work / "brief.md").write_text("目标语言：简体中文", encoding="utf-8")
            (project / ".ballon_ai_draft.json").write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "type": "ballon_ai_draft",
                        "project_json": f"imgtrans_{project.name}.json",
                        "work_dir": str(work),
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            docs = rt.read_workdir_docs(project)
            self.assertEqual(docs["work_dir"], str(work.resolve()))
            self.assertIn("主角前往王都", docs["docs"]["synopsis"])
            self.assertEqual(
                [item["source"] for item in docs["glossary_entries"]],
                ["勇者", "魔法"],
            )
            messages = rt.build_candidate_messages(
                target_ids=[0],
                page_blocks=[
                    {"id": 0, "source": "テスト", "translation": "旧译文"},
                    {"id": 1, "source": "", "translation": ""},
                ],
                docs=docs["docs"],
                glossary_entries=docs["glossary_entries"],
                neighbor_context="[p2.png] #0: 前页",
                source_lang="日本語",
                target_lang="简体中文",
                reason_language=rt.reason_language_name("zh_CN"),
                page_name="p1.png",
            )
            self.assertEqual([m["role"] for m in messages], ["system", "user"])
            self.assertIn("Simplified Chinese", messages[0]["content"])
            self.assertIn("勇者 => Hero", messages[1]["content"])
            self.assertIn("主角前往王都", messages[1]["content"])
            self.assertIn("前页", messages[1]["content"])

    def test_normalize_candidates_shapes_and_limits(self) -> None:
        payload = {
            "blocks": [
                {
                    "id": 0,
                    "candidates": [
                        {"text": "甲", "reason": "短"},
                        "甲",
                        {"text": "乙", "reason": "准"},
                        {"text": "丙", "reason": ""},
                        {"text": "丁", "reason": ""},
                        {"text": "戊", "reason": ""},
                    ],
                }
            ]
        }
        normalized, warnings = rt.normalize_candidates(payload, [0, 2])
        self.assertEqual([c["text"] for c in normalized[0]], ["甲", "乙", "丙", "丁"])
        self.assertEqual(warnings, ["block 2: no candidates returned"])
        mapping, _ = rt.normalize_candidates({"0": [{"text": "X", "reason": "r"}]}, [0])
        self.assertEqual(mapping[0][0]["text"], "X")

    def test_batching_and_neighbor_summary(self) -> None:
        blocks = {
            0: {"source": "a" * 10, "translation": ""},
            1: {"source": "b" * 10, "translation": ""},
            2: {"source": "c" * 10, "translation": ""},
        }
        self.assertEqual(
            rt.batch_target_ids([0, 1, 2], blocks, max_blocks=2),
            [[0, 1], [2]],
        )
        summary = rt.summarize_neighbor_blocks(
            "p0.png",
            [
                {"id": 0, "source": "前文", "translation": "译文"},
                {"id": 1, "source": "", "translation": "x"},
            ],
            max_chars=80,
        )
        self.assertIn("前文 => 译文", summary)
        self.assertNotIn("#1", summary)


if HAS_QML:
    @unittest.skipUnless(HAS_QML, "PySide6 environment required")
    class _FakeReviewBridge(QObject):
        batch = Signal(object)
        finished = Signal(object)
        logMessage = Signal(str)
        runningChanged = Signal(bool)

        def __init__(self, parent=None) -> None:
            super().__init__(parent)
            self.runs: list[dict] = []
            self.cancelled = False
            self.running = False
            self.last_error = ""

        def is_running(self) -> bool:
            return self.running

        def run(self, job: dict) -> bool:
            self.runs.append(json.loads(json.dumps(job, ensure_ascii=False)))
            self.running = True
            return True

        def cancel(self) -> bool:
            self.cancelled = True
            self.running = False
            return True

        def emit_batch(self, payload: dict) -> None:
            self.batch.emit(payload)

        def emit_finished(self, payload: dict) -> None:
            self.running = False
            self.finished.emit(payload)



@unittest.skipUnless(HAS_QML, "PySide6 environment required")
class ReviewTranslateControllerTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.project = _make_project(self.root)
        self.controller = MainWindowController(ThemeBridge(), persist=False)
        self.bridge = _FakeReviewBridge()
        self.controller.setReviewTranslateBridge(self.bridge)
        self.assertTrue(self.controller.loadProject(str(self.project)))
        self.controller.setTextEditMode(True)
        self.controller.selectPage(0)

    def tearDown(self) -> None:
        try:
            self.controller.closeTranslatePage()
            self.controller.closeSentenceTranslate()
        except Exception:
            pass
        self._tmp.cleanup()

    def test_sentence_flow_applies_candidate_with_undo(self) -> None:
        controller = self.controller
        controller.selectBlockOnly(0)
        self.assertTrue(controller.translateSentenceEnabled)
        self.assertTrue(controller.startTranslateSentence())
        self.assertEqual(len(self.bridge.runs), 1)
        job = self.bridge.runs[0]
        self.assertEqual(job["mode"], "sentence")
        self.assertEqual(job["target_ids"], [0])
        self.assertEqual([b["id"] for b in job["blocks"]], [0, 1, 2])
        self.assertEqual(job["blocks"][0]["source"], "テスト")
        self.assertIn("config_data", job)
        self.assertTrue(controller.sentenceTranslateVisible)
        self.assertTrue(controller.sentenceTranslateBusy)

        request_id = job["request_id"]
        controller._on_review_translate_batch(
            {
                "request_id": request_id,
                "page_name": "p1.png",
                "blocks": {
                    "0": [
                        {"text": "测试", "reason": "准确"},
                        {"text": "试试", "reason": "更口语"},
                    ]
                },
            }
        )
        controller._on_review_translate_finished(
            {
                "ok": True,
                "result": {"request_id": request_id, "blocks": {}},
            }
        )
        self.assertFalse(controller.reviewTranslateBusy)
        self.assertFalse(controller.sentenceTranslateBusy)
        candidates = controller.sentenceTranslateCandidates
        self.assertEqual([c["text"] for c in candidates], ["测试", "试试"])

        blk = controller.current_blocks()[0]
        old_translation = blk.translation
        old_rich = blk.rich_text
        self.assertTrue(controller.applySentenceCandidate(1))
        self.assertEqual(blk.translation, "试试")
        self.assertTrue(controller.canUndo)
        self.assertFalse(controller.sentenceTranslateVisible)
        controller.undo()
        self.assertEqual(controller.current_blocks()[0].translation, old_translation)
        self.assertEqual(controller.current_blocks()[0].rich_text, old_rich)
        controller.redo()
        self.assertEqual(controller.current_blocks()[0].translation, "试试")

    def test_sentence_stale_result_and_selection_close(self) -> None:
        controller = self.controller
        controller.selectBlockOnly(0)
        self.assertTrue(controller.startTranslateSentence())
        request_id = self.bridge.runs[0]["request_id"]
        controller.setBlockTranslationText(0, "编辑后的译文")
        controller._on_review_translate_batch(
            {
                "request_id": request_id,
                "page_name": "p1.png",
                "blocks": {"0": [{"text": "测试", "reason": "准确"}]},
            }
        )
        self.assertEqual(controller.sentenceTranslateCandidates, [])
        self.assertIn("Content changed", controller.sentenceTranslateError)
        controller._on_review_translate_finished(
            {"ok": True, "result": {"request_id": request_id, "blocks": {}}}
        )
        self.assertIn("Content changed", controller.sentenceTranslateError)

        controller.closeSentenceTranslate()
        controller.setBlockTranslationText(0, "旧译文")
        controller.selectBlockOnly(0)
        self.assertTrue(controller.startTranslateSentence())
        controller.selectBlockOnly(2)
        self.assertFalse(controller.sentenceTranslateVisible)
        self.assertTrue(self.bridge.cancelled)

    def test_page_flow_stages_applies_and_cancels(self) -> None:
        controller = self.controller
        self.assertTrue(controller.translatePageEnabled)
        self.assertTrue(controller.startTranslatePage())
        job = self.bridge.runs[0]
        self.assertEqual(job["mode"], "page")
        self.assertEqual(job["target_ids"], [0, 2])
        self.assertTrue(controller.pageTranslateVisible)
        self.assertTrue(controller.pageTranslateBusy)
        rows = controller.pageTranslateRows
        self.assertEqual([row["id"] for row in rows], [0, 2])
        self.assertTrue(all(row["state"] == "loading" for row in rows))

        request_id = job["request_id"]
        controller._on_review_translate_batch(
            {
                "request_id": request_id,
                "page_name": "p1.png",
                "blocks": {
                    "0": [{"text": "测试", "reason": "准确"}],
                    "2": [{"text": "第二个", "reason": "简洁"}],
                },
            }
        )
        controller._on_review_translate_finished(
            {"ok": True, "result": {"request_id": request_id, "blocks": {}}}
        )
        self.assertFalse(controller.pageTranslateBusy)
        self.assertEqual(controller.pageTranslateProgressText, "2 / 2")
        self.assertEqual(controller.pageTranslatePendingCount, 0)
        controller.selectPageCandidate(0, 0)
        controller.selectPageCandidate(2, 0)
        self.assertEqual(controller.pageTranslatePendingCount, 2)
        self.assertTrue(controller.applyPageCandidates())
        self.assertFalse(controller.pageTranslateVisible)
        self.assertEqual(controller.current_blocks()[0].translation, "测试")
        self.assertEqual(controller.current_blocks()[2].translation, "第二个")
        self.assertTrue(controller.canUndo)
        controller.undo()
        self.assertEqual(controller.current_blocks()[0].translation, "旧译文")
        self.assertEqual(controller.current_blocks()[2].translation, "")
        controller.redo()

        # Restart then close discards staged selections without touching blocks.
        controller.setBlockTranslationText(0, "旧译文")
        controller.setBlockTranslationText(2, "")
        self.assertTrue(controller.startTranslatePage())
        job2 = self.bridge.runs[-1]
        controller._on_review_translate_batch(
            {
                "request_id": job2["request_id"],
                "page_name": "p1.png",
                "blocks": {
                    "0": [{"text": "测试", "reason": ""}],
                    "2": [{"text": "第二个", "reason": ""}],
                },
            }
        )
        controller._on_review_translate_finished(
            {"ok": True, "result": {"request_id": job2["request_id"], "blocks": {}}}
        )
        controller.selectPageCandidate(0, 0)
        self.assertEqual(controller.pageTranslatePendingCount, 1)
        controller.closeTranslatePage()
        self.assertFalse(controller.pageTranslateVisible)
        self.assertEqual(controller.current_blocks()[0].translation, "旧译文")

        # Cancel keeps the overlay with error rows; retry one row works.
        self.assertTrue(controller.startTranslatePage())
        controller.cancelTranslatePage()
        self.assertTrue(self.bridge.cancelled)
        self.assertTrue(controller.pageTranslateVisible)
        self.assertFalse(controller.pageTranslateBusy)
        self.assertTrue(all(row["state"] == "error" for row in controller.pageTranslateRows))
        self.assertTrue(controller.retryTranslatePageRow(2))
        retry_job = self.bridge.runs[-1]
        self.assertEqual(retry_job["target_ids"], [2])
        controller._on_review_translate_batch(
            {
                "request_id": retry_job["request_id"],
                "page_name": "p1.png",
                "blocks": {"2": [{"text": "第二个", "reason": ""}]},
            }
        )
        controller._on_review_translate_finished(
            {"ok": True, "result": {"request_id": retry_job["request_id"], "blocks": {}}}
        )
        rows = {row["id"]: row for row in controller.pageTranslateRows}
        self.assertEqual(rows[2]["state"], "ready")
        self.assertEqual(rows[0]["state"], "error")

    def test_context_menu_migrates_translate_commands(self) -> None:
        from utils.config import pcfg

        old = list(getattr(pcfg, "context_menu_order", []) or [])
        try:
            pcfg.context_menu_order = ["merge", "translate", "copy"]
            order = self.controller.contextMenuOrder()
            self.assertIn("translate_sentence", order)
            self.assertIn("translate_page", order)
            self.assertNotIn("translate", order)
            self.assertIn("ocr", order)
            self.assertIn("inpaint", order)
        finally:
            pcfg.context_menu_order = old

    def test_context_menu_default_group_follows_selection(self) -> None:
        controller = self.controller
        groups = ["edit", "layout", "arrange", "align", "pipeline"]
        controller.clearBlockSelection()
        self.assertEqual(controller.contextMenuDefaultGroup(groups), "edit")
        controller.selectBlockOnly(0)
        self.assertEqual(controller.contextMenuDefaultGroup(groups), "pipeline")
        controller.selectBlockOnly(1)
        self.assertEqual(controller.contextMenuDefaultGroup(groups), "edit")
        controller.selectBlockOnly(0)
        controller.clickBlock(2, True)
        self.assertEqual(controller.contextMenuDefaultGroup(groups), "align")
        self.assertEqual(
            controller.contextMenuDefaultGroup(["edit", "pipeline"]),
            "pipeline",
        )


class WorkerFakeProtocolTest(unittest.TestCase):
    def test_worker_fake_result_emits_batch_and_done(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = {
                "work_dir": str(root),
                "request_id": 7,
                "project_dir": str(root),
                "page_name": "p1.png",
                "page_index": 0,
                "total_pages": 1,
                "blocks": [
                    {"id": 0, "source": "テスト", "translation": "旧"},
                    {"id": 1, "source": "二つ目", "translation": ""},
                ],
                "target_ids": [0, 1],
                "fake_result": {
                    "0": [{"text": "测试", "reason": "准确"}],
                    "1": [{"text": "第二个", "reason": "简洁"}],
                },
            }
            job_path = root / "job.json"
            job_path.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(APP_ROOT / "ui_qml" / "review_translate_worker.py"),
                 "--job", str(job_path)],
                cwd=str(APP_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            events = []
            for line in proc.stdout.splitlines():
                if line.startswith("BT_REVIEW_TRANSLATE_EVENT "):
                    events.append(json.loads(line[len("BT_REVIEW_TRANSLATE_EVENT "):]))
            kinds = [event["type"] for event in events]
            self.assertEqual(kinds, ["started", "batch", "done"])
            self.assertEqual(events[1]["blocks"]["0"][0]["text"], "测试")
            self.assertTrue(events[2]["ok"])
            self.assertEqual(events[2]["request_id"], 7)


if __name__ == "__main__":
    unittest.main()
