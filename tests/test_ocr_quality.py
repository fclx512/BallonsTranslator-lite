"""Deterministic OCR source-text anomaly rules and tag composition."""

import os
import sys
import unittest

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

from utils.block_tags import (  # noqa: E402
    LOW_CONF_ID,
    apply_ocr_confidence_tag,
    apply_ocr_text_anomaly_tag,
    clear_program_ocr_confidence_tag,
    merge_ocr_low_conf_tags,
    set_tag,
)
from utils.ocr_quality import (  # noqa: E402
    FULLSIZE_COMBINING_KANA,
    LEADING_LONG_VOWEL,
    LONG_VOWEL_MIDDLE_DOT,
    MIXED_ELLIPSIS,
    REPEATED_MIDDLE_DOTS,
    detect_ocr_text_anomalies,
)
from utils.textblock import TextBlock  # noqa: E402


class OcrTextAnomalyTest(unittest.TestCase):
    def test_known_misread_patterns(self):
        self.assertEqual(
            detect_ocr_text_anomalies("ーどれも"),
            [LEADING_LONG_VOWEL],
        )
        self.assertEqual(
            detect_ocr_text_anomalies("けど私にはー・"),
            [LONG_VOWEL_MIDDLE_DOT],
        )
        self.assertEqual(
            detect_ocr_text_anomalies("・・・そんと"),
            [REPEATED_MIDDLE_DOTS],
        )
        self.assertEqual(
            detect_ocr_text_anomalies("……・"),
            [MIXED_ELLIPSIS],
        )
        # Hand-lettered small ゃ read as full-size: じや for じゃ.
        self.assertEqual(
            detect_ocr_text_anomalies("これめちゃ大変じやない"),
            [FULLSIZE_COMBINING_KANA],
        )

    def test_opening_quotes_do_not_hide_leading_long_vowel(self):
        self.assertIn(
            LEADING_LONG_VOWEL,
            detect_ocr_text_anomalies("「ーどれも」"),
        )

    def test_normal_manga_text_is_clean(self):
        for text in (
            "「運命」は私が持っていくね",
            "思うままに……",
            "――私のお姉ちゃん",
            "本当に…これでいいのかしら",
            "じゃないです",
            "にやにや",
            "ひやかし",
        ):
            self.assertEqual(detect_ocr_text_anomalies(text), [], text)

    def test_empty_inputs(self):
        self.assertEqual(detect_ocr_text_anomalies(None), [])
        self.assertEqual(detect_ocr_text_anomalies(""), [])


class OcrTagCompositionTest(unittest.TestCase):
    def setUp(self):
        self.blk = TextBlock()

    def test_score_and_reasons_coexist(self):
        apply_ocr_confidence_tag(self.blk, 0.78, 0.8)
        apply_ocr_text_anomaly_tag(self.blk, [LEADING_LONG_VOWEL])
        self.assertEqual(
            self.blk.tags[LOW_CONF_ID],
            {
                "source": "program",
                "score": 0.78,
                "reasons": [LEADING_LONG_VOWEL],
            },
        )

    def test_high_score_can_still_hold_reason_only_tag(self):
        apply_ocr_confidence_tag(self.blk, 0.94, 0.8)
        apply_ocr_text_anomaly_tag(self.blk, [REPEATED_MIDDLE_DOTS])
        self.assertEqual(
            self.blk.tags[LOW_CONF_ID],
            {
                "source": "program",
                "reasons": [REPEATED_MIDDLE_DOTS],
            },
        )

    def test_empty_reasons_remove_stale_reason_only_tag(self):
        apply_ocr_text_anomaly_tag(self.blk, [LEADING_LONG_VOWEL])
        apply_ocr_text_anomaly_tag(self.blk, [])
        self.assertNotIn(LOW_CONF_ID, self.blk.tags)

    def test_clear_program_tag_keeps_manual_entry(self):
        set_tag(self.blk, LOW_CONF_ID, "manual")
        clear_program_ocr_confidence_tag(self.blk)
        self.assertEqual(self.blk.tags[LOW_CONF_ID], {"source": "manual"})

    def test_merge_keeps_lowest_score_and_reason_union(self):
        merged = merge_ocr_low_conf_tags([
            {"source": "program", "score": 0.7, "reasons": [LEADING_LONG_VOWEL]},
            {"source": "program", "score": 0.5, "reasons": [REPEATED_MIDDLE_DOTS]},
            {"source": "manual", "score": 0.1},
            {"source": "program", "reasons": [LEADING_LONG_VOWEL]},
        ])
        self.assertEqual(
            merged,
            {
                LOW_CONF_ID: {
                    "source": "program",
                    "score": 0.5,
                    "reasons": [LEADING_LONG_VOWEL, REPEATED_MIDDLE_DOTS],
                }
            },
        )


if __name__ == "__main__":
    unittest.main()
