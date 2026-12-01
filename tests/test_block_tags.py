"""块级低置信度标签（utils/block_tags.py）与 TextBlock.tags 持久化测试。

当前口径：只有 ``ocr_low_conf`` 一个程序标签；人工/误识别标签已退役，
旧工程里的历史条目读取时忽略、原样保留。

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe tests/test_block_tags.py
"""

import os
import os.path as osp
import sys
import unittest

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

from utils.block_tags import (  # noqa: E402
    LOW_CONF_ID,
    TAG_DEFS,
    apply_ocr_confidence_tag,
    clear_program_tags,
    program_tag_ids,
    prune_program_tags_after_source_edit,
    set_tag,
    sorted_tag_ids,
)
from utils.textblock import TextBlock  # noqa: E402


class TestTagRegistry(unittest.TestCase):
    def test_only_low_confidence_is_declared(self):
        self.assertEqual([t.id for t in TAG_DEFS], [LOW_CONF_ID])

    def test_name_translated_at_definition(self):
        self.assertTrue(TAG_DEFS[0].name)
        self.assertNotEqual(TAG_DEFS[0].name, LOW_CONF_ID)


class TestConfidenceTag(unittest.TestCase):
    def setUp(self):
        self.blk = TextBlock()

    def test_default_empty(self):
        self.assertEqual(self.blk.tags, {})
        self.assertEqual(sorted_tag_ids(self.blk), [])

    def test_low_score_tags_with_score(self):
        apply_ocr_confidence_tag(self.blk, 0.42, 0.6)
        self.assertEqual(
            self.blk.tags[LOW_CONF_ID],
            {"source": "program", "score": 0.42},
        )
        self.assertEqual(sorted_tag_ids(self.blk), [LOW_CONF_ID])

    def test_good_score_removes_program_tag(self):
        apply_ocr_confidence_tag(self.blk, 0.4, 0.6)
        apply_ocr_confidence_tag(self.blk, 0.9, 0.6)
        self.assertNotIn(LOW_CONF_ID, self.blk.tags)

    def test_none_score_removes_previous_tag(self):
        apply_ocr_confidence_tag(self.blk, 0.4, 0.6)
        apply_ocr_confidence_tag(self.blk, None, 0.6)
        self.assertNotIn(LOW_CONF_ID, self.blk.tags)

    def test_legacy_manual_entry_not_overwritten(self):
        set_tag(self.blk, LOW_CONF_ID, "manual")
        apply_ocr_confidence_tag(self.blk, 0.2, 0.6)
        self.assertEqual(self.blk.tags[LOW_CONF_ID], {"source": "manual"})

    def test_rerun_refreshes_program_score(self):
        apply_ocr_confidence_tag(self.blk, 0.5, 0.6)
        apply_ocr_confidence_tag(self.blk, 0.3, 0.6)
        self.assertEqual(self.blk.tags[LOW_CONF_ID]["score"], 0.3)


class TestProgramTagCleanup(unittest.TestCase):
    def setUp(self):
        self.blk = TextBlock(text=["原文"], translation="x")

    def test_program_tag_ids_ignores_broken_entries(self):
        set_tag(self.blk, LOW_CONF_ID, "program", score=0.4)
        set_tag(self.blk, "ocr_misread", "program", subtypes=["numeric"])
        self.blk.tags["handwritten"] = "not-a-dict"
        self.assertEqual(
            sorted(program_tag_ids(self.blk)),
            ["ocr_low_conf", "ocr_misread"],
        )

    def test_clear_removes_all_program_entries_only(self):
        set_tag(self.blk, LOW_CONF_ID, "program", score=0.4)
        set_tag(self.blk, "handwritten", "manual")
        self.assertEqual(clear_program_tags(self.blk), 1)
        self.assertEqual(list(self.blk.tags), ["handwritten"])

    def test_panel_text_differs_clears_program_tags(self):
        set_tag(self.blk, LOW_CONF_ID, "program", score=0.4)
        self.assertEqual(
            prune_program_tags_after_source_edit(self.blk, "改过的原文"), 1
        )
        self.assertEqual(self.blk.tags, {})

    def test_in_sync_panel_write_keeps_tags(self):
        set_tag(self.blk, LOW_CONF_ID, "program", score=0.4)
        # 数据层原文是 text 列表拼接结果；一致＝程序性回写，不清
        self.assertEqual(
            prune_program_tags_after_source_edit(self.blk, self.blk.get_text()),
            0,
        )
        self.assertIn(LOW_CONF_ID, self.blk.tags)


class TestPersistence(unittest.TestCase):
    def test_to_dict_roundtrip(self):
        blk = TextBlock(text=["a"])
        set_tag(blk, LOW_CONF_ID, "program", score=0.4)
        data = blk.to_dict()
        self.assertEqual(data["tags"], blk.tags)
        blk2 = TextBlock(**{k: v for k, v in data.items() if k != "text"})
        self.assertEqual(blk2.tags, blk.tags)

    def test_old_project_without_tags_loads(self):
        blk = TextBlock()
        self.assertEqual(blk.tags, {})

    def test_retired_ids_are_invisible_but_preserved(self):
        blk = TextBlock()
        set_tag(blk, "ocr_review_pending", "manual")
        set_tag(blk, "ocr_misread", "program", subtypes=["numeric"])
        self.assertEqual(sorted_tag_ids(blk), [])
        self.assertIn("ocr_review_pending", blk.tags)
        self.assertIn("ocr_misread", blk.tags)
        self.assertEqual(sorted(program_tag_ids(blk)), ["ocr_misread"])


if __name__ == "__main__":
    unittest.main()
