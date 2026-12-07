import importlib
import sys
import types
import unittest
from unittest.mock import patch

from PIL import Image


class RenderGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_modules = {
            name: sys.modules.get(name)
            for name in ("config", "calendars", "fontpkg", "render")
        }
        config = types.ModuleType("config")
        config.FRAME_SIZE = (5, 7)
        config.FRAME_ORIENTATION = "landscape"
        config.CLOCK_24H = False

        calendars = types.ModuleType("calendars")
        calendars.Calendar = type("Calendar", (), {})
        calendars.Event = type("Event", (), {})
        calendars.at = lambda *args: None

        fontpkg = types.ModuleType("fontpkg")
        fontpkg.path = lambda name: "/tmp/not-loaded-font.ttf"

        with patch.dict(sys.modules, {
            "config": config,
            "calendars": calendars,
            "fontpkg": fontpkg,
        }):
            sys.modules.pop("render", None)
            cls.render = importlib.import_module("render")

        cls.config = config

    @classmethod
    def tearDownClass(cls):
        sys.modules.pop("render", None)
        for name, original in cls.original_modules.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original

    def test_five_by_seven_landscape_regions_are_contiguous_and_inside_panel(self):
        content, columns = self.render.partial_refresh_geometry()

        self.assertEqual(content, (75, 160, 724, 436))
        self.assertEqual(len(columns), self.render.DAYS)
        self.assertEqual(columns[0][0], content[0])
        self.assertEqual(columns[-1][2], content[2])
        for left, right in zip(columns, columns[1:]):
            self.assertEqual(left[2], right[0])
        for box in (content, *columns):
            left, top, right, bottom = box
            self.assertGreaterEqual(left, 0)
            self.assertGreaterEqual(top, 0)
            self.assertLessEqual(right, 800)
            self.assertLessEqual(bottom, 480)

    def test_fit_to_frame_stays_at_native_display_dimensions(self):
        image = Image.new("RGB", self.render.SIZE, "white")
        fitted = self.render.fit_to_frame(image)
        self.assertEqual(fitted.size, (800, 480))

    def test_no_frame_uses_native_coordinates(self):
        self.config.FRAME_SIZE = None
        content, columns = self.render.partial_refresh_geometry()
        self.assertEqual(content, (14, 147, 786, 473))
        self.assertEqual(columns[0], (14, 147, 207, 473))
        self.assertEqual(columns[-1], (593, 147, 786, 473))


if __name__ == "__main__":
    unittest.main()
