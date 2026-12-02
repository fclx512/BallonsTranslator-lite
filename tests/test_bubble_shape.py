"""气泡流路径的数据层契约（无 GUI）：追踪、序列化往返与坐标平移。

这一层只钉会被后续排版引擎与工程读写碰到的行为：``trace_bubble`` 在矩形掩膜上
给出 4 个节点的闭合三次曲线，``TextBlock`` 只在真有形状/开启排版时落盘这两个
键，坏数据一律降级为空值而不是让工程加载失败。

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe -m unittest discover -s tests -p "test_bubble_shape.py"
"""

import os
import os.path as osp
import sys
import unittest

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ["QT_API"] = "pyqt6"
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import numpy as np  # noqa: E402
from qtpy.QtGui import QPainterPath  # noqa: E402

from utils.bubble_shape import BubbleShape, bubble_path, trace_bubble  # noqa: E402
from utils.textblock import TextBlock  # noqa: E402

LOGGER_NAME = "BallonsTranslator-lite"


def rectangle_mask() -> np.ndarray:
    mask = np.zeros((40, 60), np.uint8)
    mask[5:35, 10:50] = 1
    return mask


class TraceBubbleTest(unittest.TestCase):
    def test_rectangle_traces_four_nodes_and_builds_path(self):
        shape = trace_bubble(rectangle_mask(), (120, 80))
        self.assertIsInstance(shape, BubbleShape)
        self.assertEqual(len(shape.nodes), 4)
        path = bubble_path(shape.nodes)
        self.assertIsInstance(path, QPainterPath)
        self.assertGreater(path.elementCount(), 0)


class TextBlockBubbleFieldsTest(unittest.TestCase):
    def setUp(self):
        self.shape = trace_bubble(rectangle_mask(), (120, 80))

    def make_block(self, **kwargs) -> TextBlock:
        return TextBlock(xyxy=[10, 20, 90, 100], **kwargs)

    def test_serialization_round_trip(self):
        blk = self.make_block(bubble_shape=self.shape, bubble_layout=True)
        payload = blk.to_dict()
        nested = payload["bubble_shape"]
        self.assertIsInstance(nested, dict)
        self.assertEqual(set(nested), {"frame", "nodes"})
        self.assertEqual(len(nested["nodes"]), len(self.shape.nodes))
        self.assertTrue(payload["bubble_layout"])

        restored = TextBlock(**payload)
        self.assertIsInstance(restored.bubble_shape, BubbleShape)
        self.assertEqual(restored.bubble_shape, self.shape)
        self.assertTrue(restored.bubble_layout)

    def test_defaults_are_pruned(self):
        payload = self.make_block().to_dict()
        self.assertNotIn("bubble_shape", payload)
        self.assertNotIn("bubble_layout", payload)

    def test_layout_without_shape_is_disabled(self):
        with self.assertLogs(LOGGER_NAME, level="WARNING") as logs:
            blk = self.make_block(bubble_layout=True)
        self.assertIsNone(blk.bubble_shape)
        self.assertFalse(blk.bubble_layout)
        self.assertIn("bubble", "\n".join(logs.output))

    def test_malformed_shape_loads_as_none(self):
        bad = {"frame": [0, 0, 20, 20], "nodes": [[0, 0, 0, 0, 0, 0]]}
        with self.assertLogs(LOGGER_NAME, level="WARNING"):
            blk = self.make_block(bubble_shape=bad, bubble_layout=True)
        self.assertIsNone(blk.bubble_shape)
        self.assertFalse(blk.bubble_layout)

    def test_adjust_pos_translates_frame(self):
        blk = self.make_block(bubble_shape=self.shape)
        blk.adjust_pos(7, -4)
        self.assertEqual(blk.bubble_shape, self.shape.translated(7, -4))
        self.assertEqual(blk.bubble_shape.frame, (
            self.shape.frame[0] + 7,
            self.shape.frame[1] - 4,
            self.shape.frame[2],
            self.shape.frame[3],
        ))


if __name__ == "__main__":
    unittest.main()
