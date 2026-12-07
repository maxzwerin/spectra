import importlib
import sys
import types
import unittest
from datetime import date
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw


class FakeDate(date):
    current = date(2026, 12, 7)

    @classmethod
    def today(cls):
        return cls.current


class MainRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_modules = {
            name: sys.modules.get(name)
            for name in ("config", "calendars", "devices", "render", "main")
        }
        config = types.ModuleType("config")
        config.ICS_FEEDS = []
        config.CHECK_MINUTES = 15
        config.FULL_REFRESH_EVERY = 20

        calendars = types.ModuleType("calendars")
        calendars.ICSFeeds = type("ICSFeeds", (), {})

        devices = types.ModuleType("devices")
        devices.InkyDisplay = type("InkyDisplay", (), {})
        devices.RefreshButton = type("RefreshButton", (), {})

        render = types.ModuleType("render")
        render.DAYS = 4
        render.partial_refresh_geometry = lambda: (
            (2, 2, 38, 18),
            ((2, 2, 11, 18), (11, 2, 20, 18), (20, 2, 29, 18), (29, 2, 38, 18)),
        )
        render.render = Mock()

        with patch.dict(sys.modules, {
            "config": config,
            "calendars": calendars,
            "devices": devices,
            "render": render,
        }):
            sys.modules.pop("main", None)
            cls.main = importlib.import_module("main")

        cls.config = config
        cls.render = render

    @classmethod
    def tearDownClass(cls):
        sys.modules.pop("main", None)
        for name, original in cls.original_modules.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original

    def setUp(self):
        FakeDate.current = date(2026, 12, 7)
        self.date_patcher = patch.object(self.main, "date", FakeDate)
        self.date_patcher.start()
        self.addCleanup(self.date_patcher.stop)
        self.source = Mock()
        self.source.events.return_value = ([], [])
        self.display = Mock()
        self.display.supports_partial_refresh = True
        self.render = self.render_module()
        self.render.reset_mock(return_value=True, side_effect=True)
        self.config.FULL_REFRESH_EVERY = 20

    @classmethod
    def render_module(cls):
        return cls.render.render

    @staticmethod
    def panel(*rectangles):
        image = Image.new("RGB", (40, 20), "white")
        draw = ImageDraw.Draw(image)
        for rectangle in rectangles:
            draw.rectangle(rectangle, fill="black")
        return image

    def test_first_render_is_full(self):
        panel = self.panel()
        self.render.return_value = panel

        state = self.main.refresh(self.source, self.display, None)

        self.display.show.assert_called_once_with(panel)
        self.assertEqual(state.partial_updates, 0)
        self.assertEqual(state.day, FakeDate.current)

    def test_one_day_column_change_is_partial(self):
        previous = self.panel()
        current = self.panel((13, 5, 17, 8))
        self.render.side_effect = [previous, current]

        shown = self.main.refresh(self.source, self.display, None)
        self.display.show.reset_mock()
        updated = self.main.refresh(self.source, self.display, shown)

        self.display.show.assert_called_once_with(current, regions=((11, 2, 9, 16),))
        self.assertEqual(updated.partial_updates, 1)

    def test_date_rollover_is_full_even_if_change_is_local(self):
        previous = self.panel()
        current = self.panel((13, 5, 17, 8))
        self.render.side_effect = [previous, current]
        shown = self.main.refresh(self.source, self.display, None)
        self.display.show.reset_mock()
        FakeDate.current = date(2026, 12, 8)

        updated = self.main.refresh(self.source, self.display, shown)

        self.display.show.assert_called_once_with(current)
        self.assertEqual(updated.partial_updates, 0)

    def test_manual_refresh_is_full_even_when_image_is_identical(self):
        panel = self.panel()
        self.render.return_value = panel
        shown = self.main.refresh(self.source, self.display, None)
        self.display.show.reset_mock()

        updated = self.main.refresh(self.source, self.display, shown, force=True)

        self.display.show.assert_called_once_with(panel)
        self.assertEqual(updated.partial_updates, 0)

    def test_identical_frame_is_not_refreshed(self):
        panel = self.panel()
        self.render.return_value = panel
        shown = self.main.refresh(self.source, self.display, None)
        self.display.show.reset_mock()

        updated = self.main.refresh(self.source, self.display, shown)

        self.display.show.assert_not_called()
        self.assertIs(updated, shown)

    def test_periodic_full_refresh_occurs_at_configured_limit(self):
        previous = self.panel()
        current = self.panel((13, 5, 17, 8))
        self.render.side_effect = [current]
        shown = self.main.DisplayState(FakeDate.current, previous, partial_updates=20)
        self.config.FULL_REFRESH_EVERY = 20

        updated = self.main.refresh(self.source, self.display, shown)

        self.display.show.assert_called_once_with(current)
        self.assertEqual(updated.partial_updates, 0)

    def test_twentieth_partial_region_is_allowed_before_periodic_full(self):
        previous = self.panel()
        current = self.panel((13, 5, 17, 8))
        self.render.return_value = current
        shown = self.main.DisplayState(FakeDate.current, previous, partial_updates=19)
        self.config.FULL_REFRESH_EVERY = 20

        updated = self.main.refresh(self.source, self.display, shown)

        self.display.show.assert_called_once_with(current, regions=((11, 2, 9, 16),))
        self.assertEqual(updated.partial_updates, 20)

    def test_driver_without_partial_support_uses_full_refresh(self):
        previous = self.panel()
        current = self.panel((13, 5, 17, 8))
        self.render.side_effect = [current]
        shown = self.main.DisplayState(FakeDate.current, previous, partial_updates=0)
        self.display.supports_partial_refresh = False

        updated = self.main.refresh(self.source, self.display, shown)

        self.display.show.assert_called_once_with(current)
        self.assertEqual(updated.partial_updates, 0)


if __name__ == "__main__":
    unittest.main()
