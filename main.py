from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import logging
import time as time_module

import config

from calendars import ICSFeeds
from devices import InkyDisplay
from PIL import Image

from render import DAYS, EventPlacement, make_layout, partial_refresh_geometry, render
from refresh import plan_refresh


logger = logging.getLogger("spectra")
MIDNIGHT_GRACE_SECONDS = 5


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
    partial_refresh_enabled: bool
    partial_refresh_speed: str
    full_refresh_every: int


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

    partial_refresh_enabled = getattr(config, "PARTIAL_REFRESH_ENABLED", True)
    if not isinstance(partial_refresh_enabled, bool):
        raise ValueError("PARTIAL_REFRESH_ENABLED must be True or False")

    partial_refresh_speed = str(getattr(config, "PARTIAL_REFRESH_SPEED", "MEDIUM")).upper()
    if partial_refresh_speed not in {"NORMAL", "MEDIUM", "FAST"}:
        raise ValueError("PARTIAL_REFRESH_SPEED must be NORMAL, MEDIUM, or FAST")

    full_refresh_every = getattr(config, "FULL_REFRESH_EVERY", 20)
    if not isinstance(full_refresh_every, int) or isinstance(full_refresh_every, bool) or full_refresh_every < 0:
        raise ValueError("FULL_REFRESH_EVERY must be a non-negative integer")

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
        partial_refresh_enabled=partial_refresh_enabled,
        partial_refresh_speed=partial_refresh_speed,
        full_refresh_every=full_refresh_every,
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


@dataclass
class DisplayState:
    image: Image.Image | None = None
    placements: dict[str, EventPlacement] | None = None
    partial_updates: int = 0


def refresh(
    source: ICSFeeds,
    display: InkyDisplay,
    state: DisplayState,
    settings: Settings,
    force: bool = False,
) -> None:
    """Fetch, render, and show the calendar only when its image has changed."""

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

    placements: dict[str, EventPlacement] = {}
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
        placements=placements,
    )

    previous = state.image
    if not force and previous is not None and panel.tobytes() == previous.tobytes():
        state.placements = placements
        logger.info("Calendar checked; display is already up to date")
        return

    # A forced update (midnight rollover, startup, or a prior error) always
    # gets a full refresh, both to show the new date cleanly and to act as
    # the periodic full refresh partial updates rely on to stay colour-true.
    due_for_full_refresh = (
        settings.full_refresh_every > 0 and state.partial_updates >= settings.full_refresh_every
    )

    if not force and previous is not None and settings.partial_refresh_enabled and not due_for_full_refresh:
        layout = make_layout(panel.width, panel.height, settings.days_to_show)
        content_bounds, column_bounds = partial_refresh_geometry(
            layout, settings.frame_size, settings.frame_orientation
        )
        plan = plan_refresh(
            previous,
            panel,
            content_bounds,
            column_bounds,
            state.placements,
            placements,
        )

        if plan.mode == "none":
            state.image = panel
            state.placements = placements
            return

        if plan.mode == "partial":
            try:
                display.show_partial(panel, list(plan.regions), speed=settings.partial_refresh_speed)
                state.image = panel
                state.placements = placements
                state.partial_updates += 1
                logger.info("Partial refresh: %s", plan.reason)
                return
            except Exception:
                logger.exception("Partial refresh failed; falling back to a full refresh")
        else:
            logger.info("Using full refresh: %s", plan.reason)

    display.show(panel)
    state.image = panel
    state.placements = placements
    state.partial_updates = 0


def run(
    source: ICSFeeds,
    display: InkyDisplay,
    settings: Settings,
) -> None:
    """Run the calendar polling loop until the service is stopped."""

    state = DisplayState()
    force = True
    last_checked_date: date | None = None

    while True:
        started_for = date.today()
        if last_checked_date != started_for:
            force = True

        try:
            refresh(source, display, state, settings, force=force)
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

        time_module.sleep(wait_seconds)


def main() -> None:
    configure_logging()

    try:
        settings = load_settings()
    except Exception:
        logger.exception("Invalid configuration")
        raise SystemExit(2)

    logger.info(
        "Starting Spectra",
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

    try:
        run(source, display, settings)
    except KeyboardInterrupt:
        logger.info("Stopping Spectra")
    finally:
        source.close()


if __name__ == "__main__":
    main()
