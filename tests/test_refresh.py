import unittest

from PIL import Image, ImageDraw

from refresh import plan_refresh


SIZE = (40, 20)
CONTENT = (2, 2, 38, 18)
COLUMNS = (
    (2, 2, 11, 18),
    (11, 2, 20, 18),
    (20, 2, 29, 18),
    (29, 2, 38, 18),
)


def frame_with_rectangles(*boxes):
    image = Image.new("RGB", SIZE, "white")
    draw = ImageDraw.Draw(image)
    for box in boxes:
        draw.rectangle(box, fill="black")
    return image


class PlanRefreshTests(unittest.TestCase):
    def setUp(self):
        self.blank = frame_with_rectangles()

    def test_identical_frames_need_no_refresh(self):
        plan = plan_refresh(self.blank, self.blank.copy(), CONTENT, COLUMNS)
        self.assertEqual(plan.mode, "none")
        self.assertEqual(plan.regions, ())

    def test_single_day_change_is_partial(self):
        current = frame_with_rectangles((4, 5, 8, 8))
        plan = plan_refresh(self.blank, current, CONTENT, COLUMNS)
        self.assertEqual(plan.mode, "partial")
        self.assertEqual(plan.regions, ((2, 2, 9, 16),))

    def test_adjacent_days_are_merged(self):
        current = frame_with_rectangles((4, 5, 8, 8), (13, 5, 17, 8))
        plan = plan_refresh(self.blank, current, CONTENT, COLUMNS)
        self.assertEqual(plan.mode, "partial")
        self.assertEqual(plan.regions, ((2, 2, 18, 16),))

    def test_non_adjacent_days_remain_separate_regions(self):
        current = frame_with_rectangles((4, 5, 8, 8), (31, 5, 35, 8))
        plan = plan_refresh(self.blank, current, CONTENT, COLUMNS)
        self.assertEqual(plan.mode, "partial")
        self.assertEqual(plan.regions, ((2, 2, 9, 16), (29, 2, 9, 16)))

    def test_three_changed_days_require_full_refresh(self):
        current = frame_with_rectangles((4, 5, 8, 8), (13, 5, 17, 8), (22, 5, 26, 8))
        plan = plan_refresh(self.blank, current, CONTENT, COLUMNS)
        self.assertEqual(plan.mode, "full")

    def test_header_change_requires_full_refresh(self):
        current = frame_with_rectangles((4, 0, 8, 1))
        plan = plan_refresh(self.blank, current, CONTENT, COLUMNS)
        self.assertEqual(plan.mode, "full")

    def test_outer_margin_change_requires_full_refresh(self):
        current = frame_with_rectangles((0, 5, 1, 8))
        plan = plan_refresh(self.blank, current, CONTENT, COLUMNS)
        self.assertEqual(plan.mode, "full")

    def test_dimension_change_requires_full_refresh(self):
        current = Image.new("RGB", (41, 20), "white")
        plan = plan_refresh(self.blank, current, CONTENT, COLUMNS)
        self.assertEqual(plan.mode, "full")

    def test_change_inside_content_without_column_mapping_is_full(self):
        # This point falls into a deliberate gap in the supplied column map.
        columns_with_gap = (COLUMNS[0], COLUMNS[2], COLUMNS[3])
        current = frame_with_rectangles((13, 5, 17, 8))
        plan = plan_refresh(self.blank, current, CONTENT, columns_with_gap)
        self.assertEqual(plan.mode, "full")


if __name__ == "__main__":
    unittest.main()
