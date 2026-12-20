#!/usr/bin/env python3
"""Spectra: a four-day calendar dashboard for Pimoroni Inky."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import logging
import time as time_module

from PIL import Image

import config

from calendars import ICSFeeds
from devices import InkyDisplay, RefreshButton, TimerWait
from render import DAYS, changed_regions, render


logger = logging.getLogger("spectra")
MIDNIGHT_GRACE_SECONDS = 5

# A partial refresh costs the same display time as a full one, regardless of
# region size (see config.example.py), so redrawing more than a couple of
# separate regions this way is no longer a win over one plain full refresh.
MAX_PARTIAL_REGIONS = 2


class DateChangedDuringUpdate(Exception):
    """Raised when a feed request crosses local midnight."""


@dataclass(frozen=True)
class Settings:
    feeds: list[dict]
    check_interval_seconds: int
    retry_interval_seconds: int
    request_timeout_seconds: int
    days_to_show: int
    clock_24h: bool
    frame_size: tuple[float, float] | None
    frame_orientation: str
    refresh_speed: str
    event_max_lines: int
    event_compact_max_lines: int
    button_enabled: bool
    button_gpio: int
    gpio_debounce_ms: int
    partial_refresh_enabled: bool
    partial_refresh_speed: str


def configure_logging() -> None:
    """Send timestamped logs to stdout so systemd captures them in the journal."""

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def load_settings() -> Settings:
    """Read and validate config.py once at startup."""

    # Keep compatibility with existing config.py files that still use
    # CHECK_MINUTES from the original version.
    check_minutes = getattr(
        config,
        "CHECK_INTERVAL_MINUTES",
        getattr(config, "CHECK_MINUTES", 15),
    )
    retry_seconds = getattr(config, "RETRY_INTERVAL_SECONDS", 60)
    timeout_seconds = getattr(config, "REQUEST_TIMEOUT_SECONDS", 30)
    days_to_show = getattr(config, "DAYS_TO_SHOW", DAYS)
    feeds = getattr(config, "ICS_FEEDS", None)

    for name, value in (
        ("CHECK_INTERVAL_MINUTES", check_minutes),
        ("RETRY_INTERVAL_SECONDS", retry_seconds),
        ("REQUEST_TIMEOUT_SECONDS", timeout_seconds),
        ("DAYS_TO_SHOW", days_to_show),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"{name} must be a positive integer; got {value!r}")

    if not isinstance(feeds, list) or not feeds:
        raise ValueError("ICS_FEEDS must contain at least one calendar feed")

    valid_feeds = []
    for index, feed in enumerate(feeds, start=1):
        if not isinstance(feed, dict):
            raise ValueError(f"ICS_FEEDS entry {index} must be a dictionary")
        url = str(feed.get("url") or "").strip()
        if not url.startswith(("https://", "http://")):
            raise ValueError(
                f"ICS_FEEDS entry {index} needs a non-empty http:// or https:// URL"
            )
        color = str(feed.get("color") or "").strip().lower()
        if color and color not in {"black", "green", "blue", "red", "yellow"}:
            logger.warning("Unknown colour %r in ICS_FEEDS entry %d; a default colour will be used", color, index)
        valid_feeds.append({
            "name": str(feed.get("name") or f"Calendar {index}").strip() or f"Calendar {index}",
            "url": url,
            "color": color,
        })

    if days_to_show > 7:
        raise ValueError("DAYS_TO_SHOW must be between 1 and 7")

    frame_size = getattr(config, "FRAME_SIZE", None)
    if frame_size is not None:
        if (
            not isinstance(frame_size, (tuple, list))
            or len(frame_size) != 2
            or any(
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or value <= 0
                for value in frame_size
            )
        ):
            raise ValueError("FRAME_SIZE must be None or a pair of positive numbers")
        frame_size = (float(frame_size[0]), float(frame_size[1]))

    frame_orientation = str(getattr(config, "FRAME_ORIENTATION", "landscape")).lower()
    if frame_orientation not in {"landscape", "portrait"}:
        raise ValueError("FRAME_ORIENTATION must be 'landscape' or 'portrait'")

    refresh_speed = str(getattr(config, "INKY_REFRESH_SPEED", "NORMAL")).upper()
    if refresh_speed not in {"NORMAL", "MEDIUM", "FAST"}:
        raise ValueError("INKY_REFRESH_SPEED must be NORMAL, MEDIUM, or FAST")

    if not isinstance(getattr(config, "CLOCK_24H", False), bool):
        raise ValueError("CLOCK_24H must be True or False")

    event_max_lines = getattr(config, "EVENT_MAX_LINES", 2)
    compact_max_lines = getattr(config, "EVENT_COMPACT_MAX_LINES", 1)
    for name, value in (
        ("EVENT_MAX_LINES", event_max_lines),
        ("EVENT_COMPACT_MAX_LINES", compact_max_lines),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ValueError(f"{name} must be a positive integer")

    button_enabled = getattr(config, "REFRESH_BUTTON_ENABLED", True)
    if not isinstance(button_enabled, bool):
        raise ValueError("REFRESH_BUTTON_ENABLED must be True or False")
    button_gpio = getattr(config, "REFRESH_BUTTON_GPIO", 5)
    debounce_ms = getattr(config, "GPIO_DEBOUNCE_MS", 50)
    if not isinstance(button_gpio, int) or isinstance(button_gpio, bool) or button_gpio < 0:
        raise ValueError("REFRESH_BUTTON_GPIO must be a non-negative BCM GPIO number")
    if not isinstance(debounce_ms, int) or isinstance(debounce_ms, bool) or debounce_ms < 0:
        raise ValueError("GPIO_DEBOUNCE_MS must be a non-negative integer")

    partial_refresh_enabled = getattr(config, "PARTIAL_REFRESH_ENABLED", True)
    if not isinstance(partial_refresh_enabled, bool):
        raise ValueError("PARTIAL_REFRESH_ENABLED must be True or False")

    partial_refresh_speed = str(getattr(config, "PARTIAL_REFRESH_SPEED", "FAST")).upper()
    if partial_refresh_speed not in {"NORMAL", "MEDIUM", "FAST"}:
        raise ValueError("PARTIAL_REFRESH_SPEED must be NORMAL, MEDIUM, or FAST")

    return Settings(
        feeds=valid_feeds,
        check_interval_seconds=check_minutes * 60,
        retry_interval_seconds=retry_seconds,
        request_timeout_seconds=timeout_seconds,
        days_to_show=days_to_show,
        clock_24h=getattr(config, "CLOCK_24H", False),
        frame_size=frame_size,
        frame_orientation=frame_orientation,
        refresh_speed=refresh_speed,
        event_max_lines=event_max_lines,
        event_compact_max_lines=compact_max_lines,
        button_enabled=button_enabled,
        button_gpio=button_gpio,
        gpio_debounce_ms=debounce_ms,
        partial_refresh_enabled=partial_refresh_enabled,
        partial_refresh_speed=partial_refresh_speed,
    )


def seconds_until_next_check(
    interval_seconds: int,
    now: datetime | None = None,
) -> float:
    """Return the next polling delay, capped at shortly after local midnight."""

    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be positive")

    now = now or datetime.now().astimezone()
    next_day = now.date() + timedelta(days=1)
    midnight = datetime.combine(next_day, time.min).astimezone()
    until_midnight = (midnight - now).total_seconds() + MIDNIGHT_GRACE_SECONDS
    return max(1.0, min(float(interval_seconds), until_midnight))


def refresh(
    source: ICSFeeds,
    display: InkyDisplay,
    previous: Image.Image | None,
    settings: Settings,
    force: bool = False,
) -> Image.Image:
    """Fetch, render, and show the calendar only when its image has changed.

    Returns the image now shown, which becomes ``previous`` on the next call
    so later updates can be diffed against it.
    """

    today = date.today()
    snapshot = source.events(today, today + timedelta(days=settings.days_to_show))

    if date.today() != today:
        raise DateChangedDuringUpdate

    if snapshot.errors:
        logger.warning(
            "Calendar update completed with %d feed error(s): %s",
            len(snapshot.errors),
            ", ".join(snapshot.errors),
        )

    if snapshot.usable_feeds == 0:
        raise RuntimeError("No calendar feeds are currently available; keeping the existing display")

    panel = render(
        today=today,
        events=snapshot.events,
        calendars=snapshot.calendars,
        width=display.width,
        height=display.height,
        clock_24h=settings.clock_24h,
        frame_size=settings.frame_size,
        frame_orientation=settings.frame_orientation,
        max_event_lines=settings.event_max_lines,
        compact_max_event_lines=settings.event_compact_max_lines,
        days_to_show=settings.days_to_show,
    )

    if not force and previous is not None and panel.tobytes() == previous.tobytes():
        logger.info("Calendar checked; display is already up to date")
        return previous

    # A forced update (midnight rollover, startup, or a prior error) always
    # gets a full refresh, both to show the new date cleanly and to act as
    # the periodic full refresh partial updates rely on to stay colour-true.
    if not force and previous is not None and settings.partial_refresh_enabled:
        regions = changed_regions(previous, panel, settings.days_to_show)
        if regions and len(regions) <= MAX_PARTIAL_REGIONS:
            # Expects InkyDisplay.show_partial(panel, regions, speed) where
            # regions are (left, top, right, bottom) boxes and speed is one
            # of "NORMAL"/"MEDIUM"/"FAST". Any failure (including an older
            # inky or a non-Spectra6 display that doesn't support this) just
            # falls back to a full refresh below.
            try:
                display.show_partial(panel, regions, speed=settings.partial_refresh_speed)
                logger.info("Partial refresh of %d region(s)", len(regions))
                return panel
            except Exception:
                logger.exception("Partial refresh failed; falling back to a full refresh")

    display.show(panel)
    return panel


def run(
    source: ICSFeeds,
    display: InkyDisplay,
    button,
    settings: Settings,
) -> None:
    """Run the calendar polling loop until the service is stopped."""

    previous: Image.Image | None = None
    force = True
    last_checked_date: date | None = None

    while True:
        started_for = date.today()
        if last_checked_date != started_for:
            force = True

        try:
            previous = refresh(source, display, previous, settings, force=force)
            force = False
            last_checked_date = started_for
            wait_seconds = seconds_until_next_check(settings.check_interval_seconds)
        except DateChangedDuringUpdate:
            logger.info("Local date changed during feed download; updating the new day")
            force = True
            continue
        except Exception:
            logger.exception("Calendar update failed; retrying in %d seconds", settings.retry_interval_seconds)
            wait_seconds = settings.retry_interval_seconds

        # A network request or full e-ink refresh can cross midnight. Do not
        # sleep for a complete polling interval before drawing the new date.
        if date.today() != started_for:
            force = True
            continue

        try:
            force = button.wait(wait_seconds)
        except Exception:
            logger.exception("Refresh-button wait failed; disabling the button and continuing with timed polling")
            try:
                button.close()
            except Exception:
                logger.exception("Could not release the failed refresh button GPIO request")
            button = TimerWait()
            force = False
            time_module.sleep(min(wait_seconds, settings.retry_interval_seconds))


def main() -> None:
    configure_logging()

    try:
        settings = load_settings()
    except Exception:
        logger.exception("Invalid configuration")
        raise SystemExit(2)

    logger.info(
        "Starting Spectra: checking every %d minutes; showing %d days",
        settings.check_interval_seconds // 60,
        settings.days_to_show,
    )

    source = ICSFeeds(settings.feeds, timeout=settings.request_timeout_seconds)
    try:
        display = InkyDisplay(refresh_speed=settings.refresh_speed)
    except Exception:
        source.close()
        logger.exception("Could not initialise the Inky display")
        raise

    if settings.button_enabled:
        try:
            button = RefreshButton(
                gpio=settings.button_gpio,
                debounce_ms=settings.gpio_debounce_ms,
            )
        except Exception:
            logger.exception("Could not initialise the refresh button; timed updates will continue")
            button = TimerWait()
    else:
        button = TimerWait()
        logger.info("Physical refresh button disabled")

    try:
        run(source, display, button, settings)
    except KeyboardInterrupt:
        logger.info("Stopping Spectra")
    finally:
        try:
            button.close()
        except Exception:
            logger.exception("Could not release the refresh button GPIO request")
        finally:
            source.close()


if __name__ == "__main__":
    main()
