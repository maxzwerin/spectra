"""Small hardware wrappers for the Inky display and refresh button."""

from __future__ import annotations

from datetime import timedelta
import logging
import time

logger = logging.getLogger(__name__)

REFRESH_SPEEDS = {"NORMAL", "MEDIUM", "FAST"}


class PartialRefreshUnsupported(RuntimeError):
    """Raised by show_partial() when the driver/display can't do one.

    This is a normal, expected condition on an older ``inky`` library or a
    non-Spectra6 display, not a bug: callers are expected to catch it (or
    the broader ``Exception`` it's a subclass of) and fall back to show().
    """


class InkyDisplay:
    """Initialise Inky using EEPROM auto-detection, as in Pimoroni's examples."""

    def __init__(self, refresh_speed: str = "NORMAL"):
        from inky.auto import auto

        # Do not enable ask_user here: this program normally runs under systemd
        # without an interactive terminal. EEPROM detection is still automatic.
        self.inky = auto(verbose=True)
        self.width = int(self.inky.width)
        self.height = int(self.inky.height)

        if self.width <= 0 or self.height <= 0:
            raise RuntimeError(f"Invalid Inky display dimensions: {self.width}x{self.height}")

        # Needs inky >= 2.7.0 and a Spectra 6 panel; older drivers or other
        # displays simply don't have these methods, and partial refreshes
        # fall back to full ones via PartialRefreshUnsupported below.
        self._supports_partial = hasattr(self.inky, "set_region") and hasattr(self.inky, "reset_region")

        self._full_speed_value = self._set_refresh_speed(refresh_speed)
        logger.info("Detected Inky display: %dx%d", self.width, self.height)
        if not self._supports_partial:
            logger.info(
                "This Inky driver/display has no partial-refresh support "
                "(needs inky >= 2.7.0 on a Spectra 6 display); partial "
                "refreshes will fall back to full ones"
            )

    def _resolve_speed(self, speed_name: str):
        """Validate a NORMAL/MEDIUM/FAST name and return the driver's
        matching constant, or None if this driver has no speed controls."""

        speed_name = speed_name.upper()
        if speed_name not in REFRESH_SPEEDS:
            raise ValueError("Refresh speed must be NORMAL, MEDIUM, or FAST")

        if not hasattr(self.inky, "speed"):
            return None
        return getattr(self.inky, speed_name, None)

    def _set_refresh_speed(self, speed_name: str):
        """Apply a refresh speed immediately and return its resolved value
        (or None if this driver doesn't expose speed controls)."""

        speed_value = self._resolve_speed(speed_name)
        if speed_value is None:
            logger.info("This Inky driver does not expose refresh speed controls; using its default")
            return None

        self.inky.speed = speed_value
        logger.info("Inky refresh speed: %s", speed_name.upper())
        return speed_value

    def show(self, panel) -> float:
        """Send a complete image to Inky and return the refresh duration."""

        if panel.size != (self.width, self.height):
            raise ValueError(
                f"Panel image is {panel.width}x{panel.height}; "
                f"display expects {self.width}x{self.height}"
            )

        # A region may still be set from an earlier partial refresh, and the
        # panel speed may still be the partial one; put both back before a
        # full refresh.
        if self._supports_partial:
            self.inky.reset_region()
        if self._full_speed_value is not None:
            self.inky.speed = self._full_speed_value

        start = time.monotonic()
        self.inky.set_image(panel)
        self.inky.show()
        elapsed = time.monotonic() - start
        logger.info("Full display refresh took %.1fs", elapsed)
        return elapsed

    def show_partial(
        self,
        panel,
        regions: list[tuple[int, int, int, int]],
        speed: str = "FAST",
    ) -> float:
        """Refresh only the given (left, top, right, bottom) boxes.

        Follows Pimoroni's own example (examples/spectra6/month_calendar.py):
        set_image() once with the full panel, then set_region() + show() for
        each box in turn, at the given speed. The region and the full-refresh
        speed are both restored afterwards (even on failure) so a later,
        plain show() isn't left pointed at a stale region or speed.

        Raises PartialRefreshUnsupported if this driver/display doesn't
        support set_region()/reset_region() at all; callers should treat
        that the same as any other failure and fall back to show().
        """

        if not self._supports_partial:
            raise PartialRefreshUnsupported(
                "This Inky driver/display does not support set_region()/reset_region()"
            )
        if panel.size != (self.width, self.height):
            raise ValueError(
                f"Panel image is {panel.width}x{panel.height}; "
                f"display expects {self.width}x{self.height}"
            )
        if not regions:
            raise ValueError("show_partial() needs at least one region")

        speed_value = self._resolve_speed(speed)

        start = time.monotonic()
        try:
            self.inky.set_image(panel)
            for left, top, right, bottom in regions:
                self.inky.set_region(left, top, right - left, bottom - top)
                if speed_value is not None:
                    self.inky.speed = speed_value
                self.inky.show()
        finally:
            # Always leave the panel ready for a plain, full-panel show()
            # again, even if a region partway through failed.
            self.inky.reset_region()
            if self._full_speed_value is not None:
                self.inky.speed = self._full_speed_value

        elapsed = time.monotonic() - start
        logger.info("Partial refresh of %d region(s) took %.1fs", len(regions), elapsed)
        return elapsed


class RefreshButton:
    """Wait for the Inky refresh button using libgpiod edge events."""

    def __init__(self, gpio: int = 5, debounce_ms: int = 50):
        import gpiodevice
        from gpiod.line import Bias, Direction, Edge
        import gpiod

        if not isinstance(gpio, int) or isinstance(gpio, bool) or gpio < 0:
            raise ValueError("Refresh button GPIO must be a non-negative BCM GPIO number")
        if debounce_ms < 0:
            raise ValueError("GPIO_DEBOUNCE_MS cannot be negative")

        chip = gpiodevice.find_chip_by_platform()
        offset = chip.line_offset_from_id(gpio)
        settings = gpiod.LineSettings(
            direction=Direction.INPUT,
            bias=Bias.PULL_UP,
            edge_detection=Edge.FALLING,
            debounce_period=timedelta(milliseconds=debounce_ms),
        )
        self.request = chip.request_lines(
            consumer="spectra-calendar",
            config={offset: settings},
        )
        self.gpio = gpio
        logger.info("Refresh button listening on BCM GPIO %d", gpio)

    def wait(self, seconds: float) -> bool:
        """Block until a button press or timeout; return True on a press."""

        timeout = timedelta(seconds=max(0.0, seconds))
        if not self.request.wait_edge_events(timeout):
            return False

        events = self.request.read_edge_events()
        return bool(events)

    def close(self) -> None:
        """Release the GPIO line request."""

        if self.request is not None:
            self.request.release()
            self.request = None


class TimerWait:
    """Fallback wait when the optional physical refresh button is disabled."""

    @staticmethod
    def wait(seconds: float) -> bool:
        time.sleep(max(0.0, seconds))
        return False

    @staticmethod
    def close() -> None:
        return None
