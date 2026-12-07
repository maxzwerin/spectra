import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from devices import InkyDisplay


class FakePartialInky:
    NORMAL = 8
    MEDIUM = 4

    def __init__(self):
        self.set_image = Mock()
        self.set_region = Mock()
        self.reset_region = Mock()
        self.show = Mock()
        self.speed = self.NORMAL


class FakeFullOnlyInky:
    def __init__(self):
        self.set_image = Mock()
        self.show = Mock()


class InkyDisplayTests(unittest.TestCase):
    def test_partial_refresh_uses_medium_speed_and_resets_region(self):
        driver = FakePartialInky()
        display = InkyDisplay.__new__(InkyDisplay)
        display.inky = driver

        display.show("panel", regions=((10, 20, 30, 40), (50, 60, 70, 80)))

        driver.set_image.assert_called_once_with("panel")
        self.assertEqual(driver.set_region.call_args_list, [
            unittest.mock.call(10, 20, 30, 40),
            unittest.mock.call(50, 60, 70, 80),
        ])
        self.assertEqual(driver.show.call_count, 2)
        driver.reset_region.assert_called_once_with()
        self.assertEqual(driver.speed, driver.NORMAL)

    def test_partial_failure_still_resets_region_and_speed(self):
        driver = FakePartialInky()
        driver.show.side_effect = RuntimeError("display failure")
        display = InkyDisplay.__new__(InkyDisplay)
        display.inky = driver

        with self.assertRaisesRegex(RuntimeError, "display failure"):
            display.show("panel", regions=((10, 20, 30, 40),))

        driver.reset_region.assert_called_once_with()
        self.assertEqual(driver.speed, driver.NORMAL)

    def test_unsupported_driver_falls_back_to_full_refresh(self):
        driver = FakeFullOnlyInky()
        display = InkyDisplay.__new__(InkyDisplay)
        display.inky = driver

        display.show("panel", regions=((10, 20, 30, 40),))

        driver.set_image.assert_called_once_with("panel")
        driver.show.assert_called_once_with()

    def test_normal_update_resets_region_and_uses_normal_speed(self):
        driver = FakePartialInky()
        display = InkyDisplay.__new__(InkyDisplay)
        display.inky = driver

        display.show("panel")

        driver.reset_region.assert_called_once_with()
        self.assertEqual(driver.speed, driver.NORMAL)
        driver.show.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
