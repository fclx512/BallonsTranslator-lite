"""Hybrid Koharu detector: region proposals refined into line-level blocks."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modules.textdetector import detector_koharu
from modules.textdetector.base import TEXTDETECTORS, TextBlock
from modules.textdetector.detector_koharu import (
    KoharuDetector,
    _mask_typography,
    _suppress_duplicates,
)

torch = None
try:  # The detector itself imports torch lazily, but the synthetic RF-DETR
    import torch  # noqa: F401  output needs real tensors.
except ImportError:  # pragma: no cover - bundled interpreter always has torch
    torch = None


def _prediction(labels, boxes, masks):
    """Build an RF-DETR style output dict.

    ``labels`` is a list of ``(class_id, score)``; ``boxes`` is a list of
    normalized ``cxcywh`` boxes; ``masks`` is a boolean ``(N, H, W)`` array on
    the native mask grid. Five class slots mirror the real config
    (text / onomatopoeia / bubble / panel / background).
    """
    logits = torch.full((1, 300, 5), -20.0)
    for index, (label, score) in enumerate(labels):
        logits[0, index, label] = torch.logit(torch.tensor(float(score)))
    boxes = torch.tensor([boxes], dtype=torch.float32)
    masks = np.asarray(masks, dtype=np.uint8)
    masks = torch.from_numpy(np.where(masks[None] > 0, 2.0, -2.0)).float()
    return {"pred_logits": logits, "pred_boxes": boxes, "pred_masks": masks}


class _StubLineDetector:
    """Minimal ``detect(crop)`` stub; records crop shapes for assertions."""

    def __init__(self, factory):
        self.factory = factory
        self.crop_shapes = []

    def detect(self, img, proj=None):
        self.crop_shapes.append(img.shape)
        return np.zeros(img.shape[:2], np.uint8), self.factory(img)

    def unload_model(self, empty_cache=False):
        pass


def _line_block(points):
    return TextBlock(lines=[points])


def _one_line(crop):
    return [_line_block([[10, 5], [50, 5], [50, 20], [10, 20]])]


@unittest.skipIf(torch is None, "torch is required for synthetic RF-DETR output")
class TestKoharuHybrid(unittest.TestCase):
    def setUp(self):
        # BaseModule patches the class-level params template in place.
        original = KoharuDetector.params
        KoharuDetector.params = deepcopy(original)
        self.addCleanup(setattr, KoharuDetector, "params", original)
        self.detector = KoharuDetector(
            device="cpu", **{"detect size": 768}
        )
        self.detector.set_param_value("mask dilate size", 0)
        self.detector.set_param_value("bubble padding", 8)
        self.img = np.zeros((100, 120, 3), np.uint8)

    def _run(self, labels, boxes, masks, stub):
        self.detector.num_select = len(labels)
        self.detector.model = mock.Mock(
            return_value=_prediction(labels, boxes, masks)
        )
        self.detector.line_detector = stub
        return self.detector._detect(self.img, None)

    def test_bubble_proposal_offsets_lines_and_attaches_bubble_shape(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[40:60, 45:75] = True
        bubble_mask = np.zeros_like(text_mask)
        bubble_mask[25:75, 30:90] = True
        stub = _StubLineDetector(_one_line)
        sentinel = object()

        with mock.patch.object(
            self.detector, "_trace_bubble", return_value=sentinel
        ):
            _, blocks = self._run(
                [(0, 0.9), (2, 0.99)],
                [
                    [0.5, 0.5, 0.25, 0.2],
                    [0.5, 0.5, 0.5, 0.5],
                ],
                np.stack([text_mask, bubble_mask]),
                stub,
            )

        self.assertEqual(len(blocks), 1)
        block = blocks[0]
        # Bubble box is (30, 25)-(90, 75); padding 8 makes the crop start at
        # (22, 17), so local (10, 5) becomes page (32, 22).
        self.assertEqual(stub.crop_shapes, [(66, 76, 3)])
        self.assertEqual(
            block.lines, [[[32, 22], [72, 22], [72, 37], [32, 37]]]
        )
        self.assertEqual(block.xyxy, [32, 22, 72, 37])
        self.assertEqual(block.label, "text")
        self.assertIs(block.bubble_shape, sentinel)
        self.assertTrue(block.bubble_layout)
        self.assertAlmostEqual(block._source_font_size, 20.0, delta=1.0)

    def test_bubble_with_only_sfx_members_is_labelled_onomatopoeia(self):
        sfx_mask = np.zeros((100, 120), bool)
        sfx_mask[30:70, 30:90] = True
        bubble_mask = np.zeros_like(sfx_mask)
        bubble_mask[10:90, 10:110] = True
        stub = _StubLineDetector(_one_line)

        with mock.patch.object(
            self.detector, "_trace_bubble", return_value=object()
        ):
            _, blocks = self._run(
                [(1, 0.9), (2, 0.99)],
                [[0.5, 0.5, 0.5, 0.4], [0.5, 0.5, 100 / 120, 0.8]],
                np.stack([sfx_mask, bubble_mask]),
                stub,
            )

        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].label, "onomatopoeia")
        self.assertIsNone(blocks[0]._source_font_size)

    def test_unassigned_text_region_is_rectangular_without_bubble_shape(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[30:70, 30:90] = True
        stub = _StubLineDetector(_one_line)

        _, blocks = self._run(
            [(0, 0.9)],
            [[0.5, 0.5, 0.5, 0.4]],
            np.stack([text_mask]),
            stub,
        )

        self.assertEqual(len(blocks), 1)
        block = blocks[0]
        # Mask bbox is (30, 30)-(90, 70); padding 8 -> crop origin (22, 22).
        self.assertEqual(stub.crop_shapes, [(56, 76, 3)])
        self.assertEqual(
            block.lines, [[[32, 27], [72, 27], [72, 42], [32, 42]]]
        )
        self.assertIsNone(block.bubble_shape)
        self.assertFalse(block.bubble_layout)
        self.assertEqual(block.label, "text")
        self.assertAlmostEqual(block._source_font_size, 40.0, delta=1.0)

    def test_cleanup_mask_follows_instance_mask_instead_of_line_boxes(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[30:42, 30:45] = text_mask[30:42, 60:78] = True
        text_mask[55:70, 45:70] = True
        # Lines span one rectangle covering the whole region, including the
        # gaps between glyphs and the empty border of the region box.
        rectangle = [[5, 5], [75, 5], [75, 65], [5, 65]]
        stub = _StubLineDetector(lambda crop: [_line_block(rectangle)])

        mask, blocks = self._run(
            [(0, 0.9)],
            [[0.5, 0.5, 0.5, 0.4]],
            np.stack([text_mask]),
            stub,
        )

        self.assertEqual(len(blocks), 1)
        np.testing.assert_array_equal(mask > 0, text_mask)
        self.assertEqual(int(mask[31, 50]), 0)
        self.assertEqual(int(mask[50, 55]), 0)

    def test_bubble_cleanup_mask_uses_text_mask_not_bubble_mask(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[38:42, 40:60] = text_mask[50:54, 40:60] = True
        bubble_mask = np.zeros_like(text_mask)
        bubble_mask[25:75, 30:90] = True
        rectangle = [[2, 2], [72, 2], [72, 58], [2, 58]]
        stub = _StubLineDetector(lambda crop: [_line_block(rectangle)])

        with mock.patch.object(
            self.detector, "_trace_bubble", return_value=object()
        ):
            mask, blocks = self._run(
                [(0, 0.9), (2, 0.99)],
                [[0.5, 0.5, 0.25, 0.2], [0.5, 0.5, 0.5, 0.5]],
                np.stack([text_mask, bubble_mask]),
                stub,
            )

        self.assertEqual(len(blocks), 1)
        np.testing.assert_array_equal(mask > 0, text_mask)
        self.assertEqual(int(mask[30, 35]), 0)

    def test_line_detector_none_falls_back_to_the_region_block(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[30:70, 30:90] = True
        self.detector.set_param_value("line detector", "none")

        _, blocks = self._run(
            [(0, 0.9)],
            [[0.5, 0.5, 0.5, 0.4]],
            np.stack([text_mask]),
            _StubLineDetector(_one_line),
        )

        self.assertEqual(len(blocks), 1)
        block = blocks[0]
        self.assertEqual(
            block.lines, [[[30, 30], [90, 30], [90, 70], [30, 70]]]
        )
        self.assertEqual(block.xyxy, [30, 30, 90, 70])
        self.assertEqual(block._detected_font_size, -1)
        self.assertIsNone(block.bubble_shape)
        self.assertFalse(block.bubble_layout)

    def test_empty_line_result_falls_back_to_the_region_block(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[30:70, 30:90] = True
        stub = _StubLineDetector(lambda crop: [])

        _, blocks = self._run(
            [(0, 0.9)],
            [[0.5, 0.5, 0.5, 0.4]],
            np.stack([text_mask]),
            stub,
        )

        self.assertEqual(len(stub.crop_shapes), 1)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].xyxy, [30, 30, 90, 70])
        self.assertEqual(blocks[0]._detected_font_size, -1)

    def test_merged_block_keeps_the_vertical_flag_on_both_fields(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[30:70, 30:90] = True

        def vertical_line(crop):
            return [
                TextBlock(
                    lines=[[[10, 5], [25, 5], [25, 40], [10, 40]]],
                    src_is_vertical=True,
                )
            ]

        _, blocks = self._run(
            [(0, 0.9)],
            [[0.5, 0.5, 0.5, 0.4]],
            np.stack([text_mask]),
            _StubLineDetector(vertical_line),
        )

        self.assertEqual(len(blocks), 1)
        self.assertTrue(blocks[0].src_is_vertical)
        self.assertTrue(blocks[0].vertical)

    def test_line_detector_failure_falls_back_to_the_region_block(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[30:70, 30:90] = True

        class BrokenLineDetector:
            def detect(self, img, proj=None):
                raise RuntimeError("boom")

            def unload_model(self, empty_cache=False):
                pass

        with mock.patch.object(self.detector.logger, "warning") as warning:
            _, blocks = self._run(
                [(0, 0.9)],
                [[0.5, 0.5, 0.5, 0.4]],
                np.stack([text_mask]),
                BrokenLineDetector(),
            )

        self.assertTrue(warning.called)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].xyxy, [30, 30, 90, 70])

    def test_failed_bubble_trace_keeps_the_block_without_a_shape(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[40:60, 45:75] = True
        bubble_mask = np.zeros_like(text_mask)
        bubble_mask[25:75, 30:90] = True

        with mock.patch.object(self.detector, "_trace_bubble", return_value=None):
            _, blocks = self._run(
                [(0, 0.9), (2, 0.99)],
                [[0.5, 0.5, 0.25, 0.2], [0.5, 0.5, 0.5, 0.5]],
                np.stack([text_mask, bubble_mask]),
                _StubLineDetector(_one_line),
            )

        self.assertEqual(len(blocks), 1)
        self.assertIsNone(blocks[0].bubble_shape)
        self.assertFalse(blocks[0].bubble_layout)

    def test_panel_and_below_threshold_detections_are_ignored(self):
        panel_mask = np.zeros((100, 120), bool)
        panel_mask[5:25, 5:35] = True
        weak_mask = np.zeros_like(panel_mask)
        weak_mask[80:95, 80:115] = True
        text_mask = np.zeros_like(panel_mask)
        text_mask[40:60, 40:80] = True
        stub = _StubLineDetector(_one_line)

        _, blocks = self._run(
            [(3, 0.99), (0, 0.2), (0, 0.9)],
            [
                [0.16, 0.15, 0.25, 0.2],
                [0.8, 0.87, 0.29, 0.15],
                [0.5, 0.5, 0.33, 0.2],
            ],
            np.stack([panel_mask, weak_mask, text_mask]),
            stub,
        )

        self.assertEqual(len(blocks), 1)
        self.assertTrue(all(block.label == "text" for block in blocks))
        # Only the accepted text region reached the line detector.
        self.assertEqual(stub.crop_shapes, [(36, 56, 3)])

    def test_shared_bubble_is_partitioned_into_one_block_per_member(self):
        try:
            from utils.bubble_shape import partition_bubble  # noqa: F401
        except Exception:
            self.skipTest("bubble shape module is not available")

        left_mask = np.zeros((100, 180), bool)
        left_mask[40:60, 35:55] = True
        right_mask = np.zeros_like(left_mask)
        right_mask[40:60, 125:145] = True
        bubble = np.zeros((100, 180), np.uint8)
        cv2.ellipse(bubble, (45, 50), (40, 45), 0, 0, 360, 1, -1)
        cv2.ellipse(bubble, (135, 50), (40, 45), 0, 0, 360, 1, -1)
        bubble[45:55, 70:110] = 1
        # The synthetic mask grid above is 180 px wide, so the page must match.
        self.img = np.zeros((100, 180, 3), np.uint8)

        stub = _StubLineDetector(_one_line)
        mask, blocks = self._run(
            [(0, 0.9), (0, 0.9), (2, 0.99)],
            [
                [0.25, 0.5, 0.12, 0.2],
                [0.75, 0.5, 0.12, 0.2],
                [0.5, 0.5, 0.98, 0.96],
            ],
            np.stack([left_mask, right_mask, bubble.astype(bool)]),
            stub,
        )

        np.testing.assert_array_equal(mask > 0, left_mask | right_mask)
        self.assertEqual(len(blocks), 2)
        self.assertEqual(len(stub.crop_shapes), 2)
        self.assertTrue(all(block.bubble_layout for block in blocks))
        self.assertTrue(all(block.bubble_shape is not None for block in blocks))
        groups = {block.bubble_group for block in blocks}
        self.assertEqual(len(groups), 1)
        self.assertIsNotNone(next(iter(groups)))
        self.assertRegex(next(iter(groups)), r'^[0-9a-f]{32}$')
        centres = sorted(block.center()[0] for block in blocks)
        self.assertLess(centres[0], 90)
        self.assertGreater(centres[1], 90)

    def test_duplicate_text_detections_are_suppressed_before_proposals(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[30:70, 30:90] = True
        stub = _StubLineDetector(_one_line)
        _, blocks = self._run(
            [(0, 0.9), (0, 0.8)],
            [[0.5, 0.5, 0.5, 0.4], [0.5, 0.5, 0.5, 0.4]],
            np.stack([text_mask, text_mask]),
            stub,
        )
        self.assertEqual(len(blocks), 1)
        self.assertEqual(len(stub.crop_shapes), 1)

    def test_disabled_labels_skip_inference_entirely(self):
        self.detector.set_param_value(
            "label", {"text": False, "onomatopoeia": False}
        )
        self.detector.model = mock.Mock()

        mask, blocks = self.detector._detect(self.img, None)

        self.detector.model.assert_not_called()
        self.assertEqual(blocks, [])
        self.assertEqual(mask.shape, (100, 120))

    def test_param_updates_reload_only_their_models(self):
        stub = _StubLineDetector(_one_line)
        self.detector.model = mock.Mock()
        self.detector.line_detector = stub

        self.detector.updateParam("model path", "custom/model.safetensors")
        self.assertIsNone(self.detector.model)
        self.assertIs(self.detector.line_detector, stub)

        self.detector.updateParam("line confidence", "0.4")
        self.assertIsNone(self.detector.line_detector)
        self.assertEqual(self.detector.get_param_value("line confidence"), 0.4)

        self.detector.line_detector = stub
        self.detector.updateParam("device", "cpu")
        self.assertIsNone(self.detector.model)
        self.assertIsNone(self.detector.line_detector)

    def _detect_text_mask(self, text_mask):
        return self._run(
            [(0, 0.9)],
            [[0.5, 0.5, 0.5, 0.4]],
            np.stack([text_mask]),
            _StubLineDetector(_one_line),
        )

    def test_extra_mask_dilation_defaults_to_zero_and_expands_final_mask(self):
        self.assertEqual(self.detector.get_param_value("extra mask dilation"), 0)
        text_mask = np.zeros((100, 120), bool)
        text_mask[40:60, 45:75] = True

        original, blocks = self._detect_text_mask(text_mask)
        self.detector.updateParam("extra mask dilation", 2)
        expanded, updated = self._detect_text_mask(text_mask)

        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        np.testing.assert_array_equal(expanded, cv2.dilate(original, kernel))
        self.assertGreater(np.count_nonzero(expanded), np.count_nonzero(original))
        self.assertEqual([b.xyxy for b in updated], [b.xyxy for b in blocks])

        self.detector.updateParam("extra mask dilation", 0)
        restored, _ = self._detect_text_mask(text_mask)
        np.testing.assert_array_equal(restored, original)

    def test_extra_mask_dilation_is_independent_of_legacy_dilate_size(self):
        text_mask = np.zeros((100, 120), bool)
        text_mask[40:60, 45:75] = True
        self.detector.updateParam("mask dilate size", 0)
        base_mask, _ = self._detect_text_mask(text_mask)

        self.detector.updateParam("mask dilate size", 4)
        self.assertEqual(self.detector.get_param_value("extra mask dilation"), 0)
        legacy_mask, _ = self._detect_text_mask(text_mask)
        legacy_kernel = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (9, 9), (4, 4)
        )
        np.testing.assert_array_equal(
            legacy_mask, cv2.dilate(base_mask, legacy_kernel)
        )

        self.detector.updateParam("extra mask dilation", 2)
        both_mask, _ = self._detect_text_mask(text_mask)
        extra_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        np.testing.assert_array_equal(
            both_mask, cv2.dilate(legacy_mask, extra_kernel)
        )

    def test_invalid_extra_mask_dilation_is_rejected(self):
        for value in (-1, 101, 1.5, True, "2", None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.detector.updateParam("extra mask dilation", value)
        self.assertEqual(self.detector.get_param_value("extra mask dilation"), 0)
        self.detector.updateParam("extra mask dilation", 100)
        self.assertEqual(self.detector.get_param_value("extra mask dilation"), 100)

    def test_saved_extra_mask_dilation_is_sanitized_before_load(self):
        for value, expected in (
            (101, 0),
            (-1, 0),
            (True, 0),
            (2.5, 0),
            (3, 3),
            ({"value": 5}, 5),
        ):
            with self.subTest(value=value):
                detector = KoharuDetector(
                    device="cpu", **{"extra mask dilation": value}
                )
                self.assertEqual(
                    detector.get_param_value("extra mask dilation"), expected
                )


class TestKoharuTypography(unittest.TestCase):
    def test_mask_typography_measures_ink_size_and_direction(self):
        mask = np.zeros((100, 200), bool)
        # Disconnected glyph parts in two lines, with narrow readings and
        # sparse noise between the lines.
        mask[12:16, 15:155] = mask[51:55, 15:155] = True
        mask[20:40, 10:190:2] = mask[60:80, 10:190:2] = True
        mask[40:60, 99] = True
        for vertical, ink in ((False, mask), (True, mask.T)):
            with self.subTest(vertical=vertical):
                angle, direction, size = _mask_typography(
                    ink, np.array([0, 0, *ink.shape[::-1]])
                )
                self.assertEqual(angle, 0.0)
                self.assertEqual(direction, vertical)
                self.assertAlmostEqual(size, 20, delta=1)

    def test_empty_mask_has_no_source_size(self):
        mask = np.zeros((80, 80), bool)
        self.assertEqual(
            _mask_typography(mask, np.array([10, 20, 50, 60]), measure_size=False),
            (0.0, False, None),
        )
        self.assertEqual(detector_koharu._source_breadth(np.zeros(10)), None)


class TestKoharuDuplicateSuppression(unittest.TestCase):
    def test_one_label_per_query_prefers_text(self):
        boxes = np.array([[0, 0, 20, 20], [0, 0, 20, 20]])
        kept = _suppress_duplicates(
            np.array([4, 4]), np.array([1, 0]), boxes, (32, 32)
        )
        self.assertEqual(kept.tolist(), [1])

    def test_class_aware_nms_keeps_nested_bubbles_and_suppresses_duplicate_text(self):
        boxes = np.array([
            [0, 0, 30, 30], [1, 1, 29, 29],   # duplicate text, second nested
            [0, 0, 30, 30], [0, 0, 30, 30],   # duplicate bubbles
            [10, 10, 20, 20],                  # nested text inside first bubble
        ])
        labels = np.array([0, 0, 2, 2, 1])
        kept = _suppress_duplicates(
            np.arange(5), labels, boxes, (32, 32)
        ).tolist()
        self.assertEqual(kept, [0, 2, 4])

    def test_off_page_boxes_do_not_suppress_visible_text(self):
        boxes = np.array([[100, 100, 120, 120], [0, 0, 20, 20]])
        labels = np.array([0, 0])
        kept = _suppress_duplicates(
            np.array([1, 2]), labels, boxes, (32, 32)
        ).tolist()
        self.assertEqual(kept, [1])


class TestKoharuMetadata(unittest.TestCase):
    def test_registered_under_koharu(self):
        self.assertIn("koharu", TEXTDETECTORS.module_dict)

    def test_download_metadata_covers_all_three_stages(self):
        entries = KoharuDetector.download_file_list
        self.assertEqual(len(entries), 3)
        koharu = entries[0]
        self.assertEqual(
            koharu["save_files"],
            [
                "data/models/koharu-layout-highres/model.safetensors",
                "data/models/koharu-layout-highres/config.json",
            ],
        )
        self.assertNotIn("save_dir", koharu)
        self.assertEqual(
            KoharuDetector.model_package["dir"],
            "data/models/koharu-layout-highres",
        )
        for requirement in (
            "rfdetr==1.7.0",
            "transformers>=5.1,<6",
            "safetensors",
            "ultralytics>=8.4.0",
        ):
            self.assertIn(requirement, KoharuDetector.requires_packages)

    def test_copied_line_detector_entries_stay_in_sync(self):
        from modules.textdetector import detector_paddlev6, detector_ysg

        self.assertEqual(
            KoharuDetector.download_file_list[1],
            detector_ysg._YSGYOLO_DOWNLOAD_FILE_LIST[0],
        )
        self.assertEqual(
            KoharuDetector.download_file_list[2],
            detector_paddlev6.PPOCRv6Detector.download_file_list[0],
        )


if __name__ == "__main__":
    unittest.main()
