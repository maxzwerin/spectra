from datetime import timedelta
import logging


class InkyDisplay:
    def __init__(self):
        from inky.auto import auto

        self.inky = auto()  # detects the panel from its EEPROM

    @property
    def supports_partial_refresh(self) -> bool:
        return all(
            callable(getattr(self.inky, name, None))
            for name in ("set_region", "reset_region")
        ) and all(hasattr(self.inky, name) for name in ("NORMAL", "MEDIUM"))

    def show(self, panel, regions=None):
        self.inky.set_image(panel)

        if regions and self.supports_partial_refresh:
            try:
                self.inky.speed = self.inky.MEDIUM
                for region in regions:
                    self.inky.set_region(*region)
                    self.inky.show()
            finally:
                # The region is sticky in the Inky driver. Always clear it so
                # a later full update cannot accidentally remain partial.
                try:
                    self.inky.reset_region()
                finally:
                    self.inky.speed = self.inky.NORMAL
            return

        if regions and not self.supports_partial_refresh:
            logging.warning("Partial refresh requested but unsupported by this Inky driver; using full refresh")

        if callable(getattr(self.inky, "reset_region", None)):
            self.inky.reset_region()
        if hasattr(self.inky, "NORMAL"):
            self.inky.speed = self.inky.NORMAL
        self.inky.show()  # takes 10-30 seconds


class RefreshButton:
    GPIO = 5

    def __init__(self):
        import gpiod
        import gpiodevice
        from gpiod.line import Bias, Direction, Edge

        chip = gpiodevice.find_chip_by_platform()
        offset = chip.line_offset_from_id(self.GPIO)
        settings = gpiod.LineSettings(
            direction=Direction.INPUT, bias=Bias.PULL_UP, edge_detection=Edge.FALLING,
            debounce_period=timedelta(milliseconds=50),
        )
        self.lines = chip.request_lines(consumer="calendar-dashboard", config={offset: settings})

    def wait(self, seconds: float) -> bool:
        pressed = self.lines.wait_edge_events(timedelta(seconds=seconds))
        if pressed:
            self.lines.read_edge_events()  # clear the event so it isn't reported again next time
        return bool(pressed)
