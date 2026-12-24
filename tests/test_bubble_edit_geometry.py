"""Pure geometry contract for QML bubble anchor / tangent editing.

No Qt bindings and no mocks: run with the bundled Python or the QML env:

    ./ballontrans_pylibs_win/python.exe -m unittest tests.test_bubble_edit_geometry -v
"""

import math
import os
import os.path as osp
import sys
import unittest

APP_ROOT = osp.dirname(osp.dirname(osp.abspath(__file__)))
sys.path.insert(0, APP_ROOT)
os.chdir(APP_ROOT)

from ui_qml import bubble_edit_geometry as geom  # noqa: E402


RECTANGLE = [
    [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    [1.0, 0.0, 1.0, 0.0, 1.0, 0.0],
    [1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
    [0.0, 1.0, 0.0, 1.0, 0.0, 1.0],
]

ELLIPSE = [
    [0.5, 0.0, 0.5 - 0.276, 0.0, 0.5 + 0.276, 0.0],
    [1.0, 0.5, 1.0, 0.5 - 0.276, 1.0, 0.5 + 0.276],
    [0.5, 1.0, 0.5 + 0.276, 1.0, 0.5 - 0.276, 1.0],
    [0.0, 0.5, 0.0, 0.5 + 0.276, 0.0, 0.5 - 0.276],
]


def sample_polygon(nodes, samples=32):
    count = len(nodes)
    points = []
    for index in range(count):
        current = nodes[index]
        following = nodes[(index + 1) % count]
        for step in range(samples):
            points.append(geom.cubic_point(current, following, step / samples))
    return points


class CoordinateMappingTest(unittest.TestCase):
    def test_page_local_round_trip_with_rotation(self):
        rect = (120.0, 80.0, 300.0, 200.0)
        angle = 37.5
        local_x, local_y = 45.0, 130.0
        page_x, page_y = geom.local_to_page(rect, angle, local_x, local_y)
        back_x, back_y = geom.page_to_local(rect, angle, page_x, page_y)
        self.assertAlmostEqual(back_x, local_x, places=6)
        self.assertAlmostEqual(back_y, local_y, places=6)
        center_page = geom.local_to_page(rect, angle, 150.0, 100.0)
        self.assertAlmostEqual(center_page[0], 270.0, places=6)
        self.assertAlmostEqual(center_page[1], 180.0, places=6)

    def test_expand_nodes_scales_axes_independently(self):
        nodes = geom.expand_nodes(RECTANGLE, 200.0, 100.0)
        self.assertEqual(nodes[0][:2], [0.0, 0.0])
        self.assertEqual(nodes[2][:2], [200.0, 100.0])


class BoundsTest(unittest.TestCase):
    def test_cubic_bounds_use_curve_extrema_not_control_points(self):
        nodes = [
            [0.0, 0.0, 0.0, 0.0, 100.0, -100.0],
            [0.0, 50.0, -100.0, 100.0, 0.0, 50.0],
            [0.0, 25.0, 0.0, 25.0, 0.0, 25.0],
        ]
        left, top, width, height = geom.cubic_bounds(nodes)
        self.assertGreater(left, -40.0)
        self.assertGreater(top, -40.0)
        self.assertLess(left + width, 40.0)
        self.assertLess(top + height, 60.0)

    def test_top_center_base_returns_outline_top(self):
        nodes = geom.expand_nodes(ELLIPSE, 300.0, 200.0)
        base_x, base_y = geom.top_center_base(nodes)
        self.assertAlmostEqual(base_x, 150.0, places=2)
        self.assertAlmostEqual(base_y, 0.0, places=1)


class SplitInsertTest(unittest.TestCase):
    def test_split_segment_preserves_curve_and_inserts_anchor(self):
        before = sample_polygon(ELLIPSE, samples=48)
        split = geom.split_segment(ELLIPSE, 0, 0.5)
        self.assertEqual(len(split), 5)
        after = sample_polygon(split, samples=48)
        for point in before:
            nearest = min(
                math.hypot(point[0] - other[0], point[1] - other[1])
                for other in after
            )
            self.assertLess(nearest, 0.01)
        self.assertEqual(len(split[1]), 6)

    def test_split_segment_closing_segment(self):
        expected = geom.cubic_point(ELLIPSE[-1], ELLIPSE[0], 0.5)
        split = geom.split_segment(ELLIPSE, len(ELLIPSE) - 1, 0.5)
        self.assertEqual(len(split), 5)
        self.assertAlmostEqual(split[-1][0], expected[0], places=6)
        self.assertAlmostEqual(split[-1][1], expected[1], places=6)
        before = sample_polygon(ELLIPSE, samples=48)
        after = sample_polygon(split, samples=48)
        shared = min(
            math.hypot(point[0] - expected[0], point[1] - expected[1])
            for point in after
        )
        self.assertLess(shared, 0.01)

    def test_split_segment_rejects_bad_parameters(self):
        with self.assertRaises(ValueError):
            geom.split_segment(ELLIPSE, 0, 0.0)
        with self.assertRaises(ValueError):
            geom.split_segment(ELLIPSE, 4, 0.5)
        with self.assertRaises(ValueError):
            geom.split_segment(ELLIPSE * 16, 0, 0.5)

    def test_insert_anchor_params_finds_segment_and_parameter(self):
        nodes = geom.expand_nodes(ELLIPSE, 200.0, 100.0)
        expected = geom.cubic_point(nodes[1], nodes[2], 0.3)
        index, t, distance_sq = geom.insert_anchor_params(nodes, expected)
        self.assertEqual(index, 1)
        self.assertAlmostEqual(t, 0.3, places=3)
        self.assertLess(distance_sq, 0.01)
        self.assertLess(math.sqrt(distance_sq), 1.0)


class StateNormalizationTest(unittest.TestCase):
    def test_state_from_nodes_refits_frame_and_normalizes(self):
        rect = (100.0, 80.0, 200.0, 100.0)
        nodes = geom.expand_nodes(RECTANGLE, 200.0, 100.0)
        nodes[1][0] += 40.0
        nodes[1][2] += 40.0
        nodes[1][4] += 40.0
        result = geom.state_from_nodes(nodes, rect, 0.0)
        self.assertIsNotNone(result)
        frame, normalized = result
        self.assertAlmostEqual(frame[0], 100.0, places=6)
        self.assertAlmostEqual(frame[1], 80.0, places=6)
        self.assertAlmostEqual(frame[2], 240.0, places=6)
        self.assertAlmostEqual(frame[3], 100.0, places=6)
        self.assertAlmostEqual(normalized[1][0], 1.0, places=6)
        self.assertAlmostEqual(normalized[0][0], 0.0, places=6)

    def test_state_from_nodes_rotates_center_delta(self):
        rect = (100.0, 100.0, 100.0, 100.0)
        nodes = geom.expand_nodes(RECTANGLE, 100.0, 100.0)
        # Stretch the shape by moving the right anchors outward; the frame
        # center delta is +50px horizontally in local space.  A 90° block
        # rotation maps that local delta downward on the page.
        for index in (1, 2):
            nodes[index][0] += 100.0
            nodes[index][2] += 100.0
            nodes[index][4] += 100.0
        frame, _ = geom.state_from_nodes(nodes, rect, 90.0)
        self.assertAlmostEqual(frame[0] + frame[2] / 2.0, 150.0, places=6)
        self.assertAlmostEqual(frame[1] + frame[3] / 2.0, 200.0, places=6)

    def test_state_from_nodes_rejects_degenerate_and_out_of_range(self):
        rect = (0.0, 0.0, 100.0, 100.0)
        collapsed = [
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
        ]
        self.assertIsNone(geom.state_from_nodes(collapsed, rect, 0.0))
        self.assertIsNone(geom.state_from_nodes(RECTANGLE[:2], rect, 0.0))
        too_many = [RECTANGLE[0]] * 65
        self.assertIsNone(geom.state_from_nodes(too_many, rect, 0.0))


class NodeEditingTest(unittest.TestCase):
    def test_drag_anchors_moves_multi_selection_and_shift_constrains(self):
        nodes = geom.expand_nodes(ELLIPSE, 100.0, 100.0)
        moved = geom.drag_anchors(nodes, {0, 2}, (12.0, 5.0), False)
        self.assertEqual(moved[0][0], nodes[0][0] + 12.0)
        self.assertEqual(moved[0][1], nodes[0][1] + 5.0)
        self.assertEqual(moved[2][4], nodes[2][4] + 12.0)
        self.assertEqual(moved[1][0], nodes[1][0])
        constrained = geom.drag_anchors(nodes, {0}, (12.0, 5.0), True)
        self.assertEqual(constrained[0][0], nodes[0][0] + 12.0)
        self.assertEqual(constrained[0][1], nodes[0][1])
        vertical = geom.drag_anchors(nodes, {0}, (3.0, 9.0), True)
        self.assertEqual(vertical[0][0], nodes[0][0])
        self.assertEqual(vertical[0][1], nodes[0][1] + 9.0)

    def test_drag_handle_smooth_mirrors_opposite_handle(self):
        nodes = geom.expand_nodes(ELLIPSE, 100.0, 100.0)
        node = nodes[0]
        before_anchor = node[:2]
        moved = geom.drag_handle(
            nodes,
            0,
            2,
            (10.0, 0.0),
            shift=False,
            pull_handles=False,
            smooth=True,
            alt=False,
        )
        current = moved[0]
        out_x, out_y = current[4] - before_anchor[0], current[5] - before_anchor[1]
        in_x, in_y = current[2] - before_anchor[0], current[3] - before_anchor[1]
        self.assertGreater(out_x, 0.0)
        self.assertLess(in_x, 0.0)
        self.assertAlmostEqual(
            in_y / in_x, out_y / out_x, places=6
        )

    def test_drag_handle_alt_moves_independently(self):
        nodes = geom.expand_nodes(ELLIPSE, 100.0, 100.0)
        before_in = list(nodes[0][2:4])
        moved = geom.drag_handle(
            nodes,
            0,
            2,
            (0.0, 20.0),
            shift=False,
            pull_handles=False,
            smooth=True,
            alt=True,
        )
        self.assertEqual(moved[0][2:4], before_in)
        self.assertAlmostEqual(moved[0][5], nodes[0][5] + 20.0, places=6)

    def test_drag_handle_shift_snaps_to_45_degrees(self):
        nodes = geom.expand_nodes(ELLIPSE, 100.0, 100.0)
        anchor = nodes[1][:2]
        moved = geom.drag_handle(
            nodes,
            1,
            2,
            (10.0, 3.0),
            shift=True,
            pull_handles=False,
            smooth=False,
            alt=False,
        )
        vx = moved[1][4] - anchor[0]
        vy = moved[1][5] - anchor[1]
        self.assertAlmostEqual(vx, 0.0, places=5)
        self.assertAlmostEqual(vy, math.hypot(vx, vy), places=5)

    def test_alt_anchor_drag_pulls_symmetric_handles(self):
        nodes = geom.expand_nodes(RECTANGLE, 100.0, 100.0)
        moved = geom.drag_handle(
            nodes,
            0,
            0,
            (15.0, 0.0),
            shift=False,
            pull_handles=True,
            smooth=False,
            alt=True,
        )
        self.assertAlmostEqual(moved[0][4], 15.0, places=6)
        self.assertAlmostEqual(moved[0][2], -15.0, places=6)

    def test_convert_nodes_corner_and_smooth(self):
        nodes = geom.expand_nodes(ELLIPSE, 100.0, 100.0)
        self.assertTrue(geom.is_smooth(nodes[0]))
        corner = geom.convert_nodes(nodes, {0}, False)
        self.assertEqual(corner[0][2:6], corner[0][:2] * 2)
        self.assertFalse(geom.is_smooth(corner[0]))
        smooth = geom.convert_nodes(corner, {0}, True)
        self.assertTrue(geom.is_smooth(smooth[0]))
        self.assertNotEqual(smooth[0][2:4], smooth[0][:2])

    def test_convert_collapsed_corner_uses_neighbor_third(self):
        nodes = geom.expand_nodes(RECTANGLE, 100.0, 100.0)
        smooth = geom.convert_nodes(nodes, {0}, True)
        self.assertTrue(geom.is_smooth(smooth[0]))
        distance = math.hypot(
            smooth[0][2] - smooth[0][0], smooth[0][3] - smooth[0][1]
        )
        neighbor_distance = math.hypot(
            smooth[0][0] - smooth[-1][0], smooth[0][1] - smooth[-1][1]
        )
        self.assertAlmostEqual(distance, neighbor_distance / 3.0, places=5)

    def test_delete_nodes_preserves_order_and_closing_join(self):
        nodes = geom.expand_nodes(ELLIPSE, 100.0, 100.0)
        remaining = geom.delete_nodes(nodes, {1})
        self.assertEqual(len(remaining), 3)
        self.assertEqual(remaining[0][:2], nodes[0][:2])
        self.assertEqual(remaining[1][:2], nodes[2][:2])
        self.assertEqual(remaining[2][:2], nodes[3][:2])


class RotationMathTest(unittest.TestCase):
    def test_rotation_preview_angle_wraps_shortest_path(self):
        preview = geom.rotation_preview_angle(0.0, -90.0, 0.0, 0.0)
        self.assertAlmostEqual(preview, 90.0, places=6)
        wrapped = geom.rotation_preview_angle(350.0, 0.0, 20.0, 350.0)
        self.assertAlmostEqual(wrapped, 370.0, places=6)
        back = geom.rotation_preview_angle(350.0, 0.0, -20.0, 350.0)
        self.assertAlmostEqual(back, 330.0, places=6)

    def test_pointer_angle_degrees(self):
        self.assertAlmostEqual(
            geom.pointer_angle_degrees((0.0, 0.0), (0.0, -10.0)), -90.0
        )
        self.assertAlmostEqual(
            geom.pointer_angle_degrees((50.0, 50.0), (60.0, 50.0)), 0.0
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
