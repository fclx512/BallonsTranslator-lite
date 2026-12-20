"""气泡形状引导排版的几何/断行契约（无 GUI 场景，只需离屏 QImage 光栅）。

这一层只钉会被后续排版引擎与字号搜索碰到的行为：

- ``BubbleProfile.band`` 在椭圆/矩形上给出合理且单调收敛的宽度；
- 带尾巴/凸起的凹形轮廓只取最宽连续区间，不被尾巴把带宽拉大；
- ``balanced_flow_breaks`` 的均衡断行、放不下时返回 ``None``、段落强制断行；
- ``_flow_break_penalty`` 的句末/逗号/连接词/冠词优先级。

``measure_flow_units`` / ``fit_text_in_shape`` 需要真实 Qt 文本布局与 item，
留给集成轮验证；这里只桩验证 Ruby 短路。

Run from the repo root:
    ./ballontrans_pylibs_win/python.exe -m unittest discover -s tests -p "test_bubble_layout.py"
"""

import dataclasses
import os
import os.path as osp
import sys
import unittest

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)
os.environ["QT_API"] = "pyqt6"
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from qtpy.QtWidgets import QApplication  # noqa: E402

from utils.bubble_shape import BubbleShape  # noqa: E402
from ui.text_engine.bubble_layout import (  # noqa: E402
    BubbleProfile,
    FitResult,
    FlowUnit,
    _flow_break_penalty,
    balanced_flow_breaks,
    measure_flow_units,
)

KAPPA = 0.5522847498307936


def ellipse_shape() -> BubbleShape:
    """归一化椭圆：中心 (0.5, 0.5)，半径 0.4 x 0.3，四段三次曲线。"""
    cx, cy, rx, ry = 0.5, 0.5, 0.4, 0.3
    kx, ky = rx * KAPPA, ry * KAPPA
    nodes = (
        (cx, cy - ry, cx - kx, cy - ry, cx + kx, cy - ry),
        (cx + rx, cy, cx + rx, cy - ky, cx + rx, cy + ky),
        (cx, cy + ry, cx + kx, cy + ry, cx - kx, cy + ry),
        (cx - rx, cy, cx - rx, cy + ky, cx - rx, cy - ky),
    )
    return BubbleShape((0., 0., 100., 100.), nodes)


def body_with_tab_shape() -> BubbleShape:
    """矩形身体 + 窄颈 + 右侧凸起（模拟尾巴）。

    扫描线 y∈(0.52, 0.6) 上同时命中身体 x∈[0.1, 0.7] 与凸起 x∈[0.8, 0.95]，
    两者之间是空隙；最宽连续区间应始终是身体。
    """
    points = (
        (0.1, 0.2), (0.7, 0.2), (0.7, 0.48), (0.8, 0.48),
        (0.8, 0.4), (0.95, 0.4), (0.95, 0.6), (0.8, 0.6),
        (0.8, 0.52), (0.7, 0.52), (0.7, 0.8), (0.1, 0.8),
    )
    # 角点用收拢手柄（in == out == anchor）连成直线。
    return BubbleShape((0., 0., 100., 100.), tuple((x, y, x, y, x, y) for x, y in points))


class BandTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_rectangle_band_spans_the_whole_ink_area(self):
        profile = BubbleProfile(BubbleShape.rectangle((0., 0., 100., 80.)))
        for vertical in (False, True):
            left, right = profile.band(0.2, 0.8, vertical=vertical)
            self.assertLess(left, 0.02)
            self.assertGreater(right, 0.98)
            self.assertGreater(right - left, 0.95)

    def test_ellipse_band_is_wide_at_centre_and_narrows_outward(self):
        profile = BubbleProfile(ellipse_shape())
        inner = profile.band(0.45, 0.55)
        outer = profile.band(0.70, 0.76)
        # 中心带接近全长轴；两边空带不越界。
        self.assertLess(inner[0], 0.13)
        self.assertGreater(inner[1], 0.87)
        self.assertGreater(inner[1] - inner[0], 0.74)
        # 越靠上/下，可用横向区间只会变窄。
        self.assertGreater(outer[0], inner[0] + 0.05)
        self.assertLess(outer[1], inner[1] - 0.05)
        self.assertLess(outer[1] - outer[0], inner[1] - inner[0])

    def test_ellipse_vertical_index_narrows_outward_too(self):
        profile = BubbleProfile(ellipse_shape())
        inner = profile.band(0.45, 0.55, vertical=True)
        outer = profile.band(0.70, 0.76, vertical=True)
        self.assertLess(inner[0], 0.23)
        self.assertGreater(inner[1], 0.77)
        self.assertGreater(outer[0], inner[0] + 0.05)
        self.assertLess(outer[1], inner[1] - 0.05)
        self.assertLess(outer[1] - outer[0], inner[1] - inner[0])

    def test_band_takes_widest_continuous_run_not_the_tail(self):
        profile = BubbleProfile(body_with_tab_shape())
        # 同一条扫描线上有身体与右侧凸起两段，凸起不得把右边界推到 0.95。
        left, right = profile.band(0.53, 0.57)
        self.assertLess(left, 0.15)
        self.assertGreater(left, 0.05)
        self.assertGreater(right, 0.65)
        self.assertLess(right, 0.75)
        # 纵索引下，凸起自身只覆盖 y∈[0.4, 0.6] 的窄带。
        tab_left, tab_right = profile.band(0.85, 0.90, vertical=True)
        self.assertGreater(tab_left, 0.35)
        self.assertLess(tab_left, 0.45)
        self.assertGreater(tab_right, 0.55)
        self.assertLess(tab_right, 0.65)

    def test_band_rejects_inverted_or_out_of_range_bands(self):
        profile = BubbleProfile(ellipse_shape())
        for start, end in ((0.5, 0.5), (0.6, 0.4), (-0.1, 0.5), (0.5, 1.2)):
            self.assertEqual(profile.band(start, end), (0.5, 0.5))


class FlowBreakPenaltyTest(unittest.TestCase):
    def test_sentence_end_beats_comma_beats_conjunction_beats_default(self):
        sentence = _flow_break_penalty('Stop! ', 'Now')
        comma = _flow_break_penalty('Stop, ', 'now')
        conjunction = _flow_break_penalty('stop ', 'and then')
        default = _flow_break_penalty('walked ', 'home')
        self.assertEqual(sentence, 0.)
        self.assertEqual(comma, 20.)
        self.assertEqual(conjunction, 40.)
        self.assertEqual(default, 100.)
        self.assertLess(sentence, comma)
        self.assertLess(comma, conjunction)
        self.assertLess(conjunction, default)

    def test_short_function_words_stay_attached(self):
        for before in ('a ', 'an ', 'the ', 'to ', 'of ', 'for ', 'in ', 'on ', 'at ', 'with ', 'from '):
            self.assertEqual(_flow_break_penalty(before, 'book'), 300., before)
        # 更长的词不误伤，即使以冠词字母开头。
        self.assertEqual(_flow_break_penalty('theory ', 'book'), 100.)
        self.assertEqual(_flow_break_penalty('anthem ', 'book'), 100.)

    def test_surrounding_whitespace_is_ignored(self):
        self.assertEqual(_flow_break_penalty('the', 'book'), 300.)
        self.assertEqual(_flow_break_penalty('Stop!', '  Now'), 0.)
        # CJK 句末标点同样按句末处理。
        self.assertEqual(_flow_break_penalty('停。', '然后'), 0.)


class BalancedFlowBreaksTest(unittest.TestCase):
    @staticmethod
    def units(advances, *, mandatory=(), breakable=None, trailing=0.):
        count = len(advances)
        if breakable is None:
            breakable = [True] * count
        return [
            FlowUnit(i + 1, advance, trailing, breakable[i], i in mandatory, 0.)
            for i, advance in enumerate(advances)
        ]

    def test_docstring_example_splits_evenly(self):
        units = [FlowUnit(i + 1, 10., 0., True, i == 5, 0.) for i in range(6)]
        self.assertEqual(balanced_flow_breaks(units, [40., 40.]).ends, [3, 6])

    def test_returns_none_when_the_text_cannot_fill_the_plan(self):
        units = self.units([10.] * 6)
        self.assertIsNone(balanced_flow_breaks(units, [20., 20.]))
        # 行数多于单元数、宽度非法、空计划一律退回 Qt。
        self.assertIsNone(balanced_flow_breaks(self.units([10., 10.]), [20., 20., 20.]))
        self.assertIsNone(balanced_flow_breaks(self.units([10., 10.]), [0.5, 39.5]))
        self.assertIsNone(balanced_flow_breaks(self.units([10., 10.]), [1.]))

    def test_mandatory_unit_forces_the_paragraph_break(self):
        units = self.units([10.] * 4, mandatory={1})
        # 第 2 个单元必须断行，均衡器只能把第一行正好收在它后面。
        self.assertEqual(balanced_flow_breaks(units, [40., 40.]).ends, [2, 4])

    def test_unbreakable_units_cannot_end_a_line(self):
        units = self.units([10.] * 3, breakable=[False, False, True], mandatory={2})
        self.assertIsNone(balanced_flow_breaks(units, [42., 42.]))

    def test_trailing_gap_does_not_count_against_the_line_width(self):
        units = [FlowUnit(1, 12., 4., True, True, 0.)]
        self.assertEqual(balanced_flow_breaks(units, [9.]).ends, [1])


class FlowUnitResultTest(unittest.TestCase):
    def test_fit_result_and_flow_unit_are_immutable_records(self):
        result = FitResult(8., True, False)
        self.assertEqual((result.font_size, result.overflow), (8., True))
        self.assertFalse(result.below_readability_floor)
        unit = FlowUnit(3, 12., 0., True, False, 0.)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            unit.advance = 1.

    def test_ruby_layout_short_circuits_measurement(self):
        class StubLayout:
            _ruby_metrics = [object()]

        self.assertEqual(measure_flow_units(StubLayout(), False), [])


if __name__ == '__main__':
    unittest.main()


class BubbleFlowContractsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_flow_breaks_report_used_advances(self):
        units = [FlowUnit(i + 1, 10., 0., True, i == 5, 0.) for i in range(6)]
        breaks = balanced_flow_breaks(units, [40., 40.])
        self.assertEqual(breaks.ends, [3, 6])
        self.assertEqual(breaks.used, [30., 30.])
        self.assertGreaterEqual(breaks.cost, 0.)

    def test_flow_anchor_centers_or_clamps_alignment(self):
        from qtpy.QtCore import QRectF
        from ui.text_engine.bubble_layout import flow_anchor
        from utils.fontformat import TextAlignment

        slots = [QRectF(10., 0., 60., 20.), QRectF(40., 30., 30., 20.)]
        self.assertEqual(
            flow_anchor(slots, 50., [20., 10.], False, TextAlignment.Center),
            (50., False),
        )
        # Left wraps from the shared edge, but the widest line can still move
        # inward to stay inside its own band margin.
        anchor, overflow = flow_anchor(slots, 50., [20., 10.], False, TextAlignment.Left)
        self.assertFalse(overflow)
        self.assertGreaterEqual(anchor, 10.)
        anchor, overflow = flow_anchor(slots, 50., [100.], False, TextAlignment.Right)
        self.assertTrue(overflow)

    def test_bubble_flow_bands_use_configured_margin(self):
        from unittest.mock import patch
        from qtpy.QtCore import QRectF
        from ui.text_engine.bubble_layout import BubbleProfile
        from utils import config as C
        from utils.fontformat import FontFormat, TextAlignment

        class LayoutStub:
            flow_profile = BubbleProfile(BubbleShape.rectangle((0., 0., 100., 200.)))
            flow_vertical = False
            flow_step = 10.
            available_width = 200.
            available_height = 100.
            fontformat = FontFormat(alignment=int(TextAlignment.Center))

        from ui.text_engine.bubble_layout import BubbleFlow

        with patch.object(C.pcfg, 'bubble_margin_ratio', 0.25):
            flow = BubbleFlow(LayoutStub(), 20.)
            slots, _axis = flow.bands(1)
        narrow_left, narrow_right = slots[0].left(), slots[0].right()
        self.assertAlmostEqual(narrow_left, 5.0, delta=1.0)
        self.assertAlmostEqual(narrow_right, 195.0, delta=1.0)
        with patch.object(C.pcfg, 'bubble_margin_ratio', 0.75):
            flow = BubbleFlow(LayoutStub(), 20.)
            slots, _axis = flow.bands(1)
        self.assertAlmostEqual(slots[0].left() - narrow_left, 10.0, delta=0.1)
        self.assertAlmostEqual(narrow_right - slots[0].right(), 10.0, delta=0.1)
