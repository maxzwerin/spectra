from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging

from PIL import Image

import config
from calendars import ICSFeeds
from devices import InkyDisplay, RefreshButton
from refresh import plan_refresh
from render import DAYS, partial_refresh_geometry, render


@dataclass(frozen=True)
class DisplayState:
    day: date
    panel: Image.Image
    partial_updates: int = 0


def get_feed():
    if config.ICS_FEEDS:
        return ICSFeeds()
    raise SystemExit("No calendar(s) found. Add a calendar to ICS_FEEDS in config.py")


def seconds_until_next_check() -> float:
    now = datetime.now()
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return min(config.CHECK_MINUTES * 60, (midnight - now).total_seconds() + 5)


def refresh(source, display, shown: DisplayState | None, force: bool = False) -> DisplayState:
    today = date.today()
    events, calendars = source.events(today, today + timedelta(days=DAYS))
    panel = render(today, events, calendars)

    if shown is not None and not force and today == shown.day and panel.tobytes() == shown.panel.tobytes():
        return shown

    if shown is None:
        full_reason = "initial display update"
    elif force:
        full_reason = "manual refresh"
    elif today != shown.day:
        full_reason = "calendar date window advanced"
    else:
        full_reason = None

    if full_reason is None and shown is not None:
        content_bounds, column_bounds = partial_refresh_geometry()
        plan = plan_refresh(shown.panel, panel, content_bounds, column_bounds)

        if plan.mode == "none":
            return shown

        if plan.mode == "full":
            full_reason = plan.reason
        elif not getattr(display, "supports_partial_refresh", False):
            full_reason = "display driver does not support partial refresh"
        else:
            interval = max(0, int(getattr(config, "FULL_REFRESH_EVERY", 20)))
            if interval and shown.partial_updates + len(plan.regions) > interval:
                full_reason = f"periodic full refresh after {shown.partial_updates} partial regions"
            else:
                display.show(panel, regions=plan.regions)
                logging.info("Partial refresh: %s (%d region(s))", plan.reason, len(plan.regions))
                return DisplayState(today, panel, shown.partial_updates + len(plan.regions))

    display.show(panel)
    logging.info("Full refresh: %s", full_reason or "conservative fallback")
    return DisplayState(today, panel, 0)


def run(source, display, button):
    shown, force = None, False
    while True:
        try:
            shown = refresh(source, display, shown, force)
            wait = seconds_until_next_check()
        except Exception:
            logging.exception("Calendar refresh failed")
            wait = 60
        force = button.wait(wait)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    source = get_feed()

    try:
        run(source, InkyDisplay(), RefreshButton())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
