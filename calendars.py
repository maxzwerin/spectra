"""iCalendar feed loading and conversion into local calendar events."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import logging
import re
from typing import Any

import emoji

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Calendar:
    """A calendar shown in the display legend."""

    id: str
    name: str
    ink: str


@dataclass(frozen=True)
class Event:
    """A calendar event with local, timezone-aware start and end times."""

    title: str
    start: datetime
    end: datetime
    all_day: bool
    calendar: str
    ink: str
    uid: str = ""


@dataclass(frozen=True)
class FeedSnapshot:
    """Combined feed data and diagnostics for one polling cycle."""

    events: list[Event]
    calendars: list[Calendar]
    errors: list[str]
    usable_feeds: int


DEFAULT_INKS = ("blue", "green", "red", "yellow")
VALID_INKS = {"black", "green", "blue", "red", "yellow"}


def at(day: date, hour: int = 0, minute: int = 0) -> datetime:
    """Return a local, timezone-aware datetime."""

    return datetime.combine(day, time(hour, minute)).astimezone()


def clean(text: str) -> str:
    """Remove emoji and collapse whitespace for predictable display text."""

    text = emoji.replace_emoji(text, replace="")
    return re.sub(r"\s{2,}", " ", text).strip()


def ics_when(value: Any) -> tuple[datetime, bool]:
    """Convert an iCalendar DATE or DATE-TIME into local time.

    ``icalendar`` exposes DATE values as ``datetime.date`` and DATE-TIME
    values as ``datetime.datetime``. Floating datetimes are interpreted in
    the Pi's local timezone, matching the rest of the display.
    """

    if isinstance(value, datetime):
        return value.astimezone(), False

    if isinstance(value, date):
        return at(value), True

    raise TypeError(f"Unsupported iCalendar date value: {type(value).__name__}")


def event_end(item: Any, start: datetime, all_day: bool) -> datetime:
    """Resolve VEVENT end time according to DTEND/DURATION/default rules."""

    end_property = item.get("DTEND")
    if end_property is not None:
        end, end_is_all_day = ics_when(end_property.dt)
        if end_is_all_day != all_day:
            raise ValueError("DTSTART and DTEND must both be DATE or both be DATE-TIME")
        return end

    duration_property = item.get("DURATION")
    if duration_property is not None:
        duration = duration_property.dt
        if not isinstance(duration, timedelta):
            raise TypeError("VEVENT DURATION did not resolve to a timedelta")
        return start + duration

    # RFC 5545: a DATE DTSTART without DTEND/DURATION lasts one day; a
    # DATE-TIME DTSTART without either has zero duration.
    return start + (timedelta(days=1) if all_day else timedelta(0))


def _event_from_component(item: Any, calendar: Calendar) -> Event:
    start_property = item.get("DTSTART")
    if start_property is None:
        raise ValueError("VEVENT is missing DTSTART")

    start, all_day = ics_when(start_property.dt)
    end = event_end(item, start, all_day)
    title = clean(str(item.get("SUMMARY", "") or "")) or "(No title)"

    return Event(
        title=title,
        start=start,
        end=end,
        all_day=all_day,
        calendar=calendar.id,
        ink=calendar.ink,
        uid=str(item.get("UID", "") or "").strip(),
    )


class ICSFeeds:
    """Load configured feeds and retain the last valid copy of each feed.

    A single unavailable feed does not discard data from other calendars. If
    a feed fails after a successful download, its last known iCalendar payload
    is expanded again for the current date range instead of reusing a stale
    list of already-expanded events.
    """

    def __init__(self, feeds: list[dict[str, Any]], timeout: float = 30):
        self.feeds = feeds
        self.timeout = timeout
        self._last_good_content: dict[str, bytes] = {}
        self._etags: dict[str, str] = {}
        self._last_modified: dict[str, str] = {}
        self._session = None

    def _get_session(self):
        if self._session is None:
            import requests

            self._session = requests.Session()
            self._session.headers.update({"User-Agent": "Spectra-Calendar/1.0"})
        return self._session

    @staticmethod
    def _parse_content(content: bytes, first: date, end: date, calendar: Calendar) -> list[Event]:
        import recurring_ical_events
        from icalendar import Calendar as ICalendar

        parsed = ICalendar.from_ical(content)
        expanded = recurring_ical_events.of(parsed).between(first, end)
        found = []

        for item in expanded:
            status = str(item.get("STATUS", "")).upper()
            if status == "CANCELLED":
                continue

            try:
                found.append(_event_from_component(item, calendar))
            except Exception:
                logger.exception("Ignoring an invalid event in calendar '%s'", calendar.name)

        return found

    def events(self, first: date, end: date) -> FeedSnapshot:
        """Return events and calendar metadata for the requested date range."""

        found: list[Event] = []
        calendars: list[Calendar] = []
        errors: list[str] = []
        usable_feeds = 0
        session = self._get_session()

        for index, feed in enumerate(self.feeds):
            url = str(feed["url"]).strip()
            name = clean(str(feed.get("name") or f"Calendar {index + 1}")) or f"Calendar {index + 1}"
            requested_ink = str(feed.get("color") or "").strip().lower()
            ink = requested_ink if requested_ink in VALID_INKS else DEFAULT_INKS[index % len(DEFAULT_INKS)]
            calendar = Calendar(id=url, name=name, ink=ink)
            calendars.append(calendar)

            conditional_headers = {}
            etag = self._etags.get(url)
            last_modified = self._last_modified.get(url)
            if etag:
                conditional_headers["If-None-Match"] = etag
            elif last_modified:
                conditional_headers["If-Modified-Since"] = last_modified

            try:
                response = session.get(url, timeout=self.timeout, headers=conditional_headers)
                response.raise_for_status()

                if response.status_code == 304:
                    # Server confirmed nothing changed since our last ETag/
                    # Last-Modified; re-expand the cached payload for today's
                    # date window instead of re-downloading it.
                    content = self._last_good_content.get(url)
                    if content is None:
                        raise RuntimeError("Received 304 Not Modified with no cached content to reuse")
                    logger.info("Calendar '%s' unchanged since last check", name)
                else:
                    content = response.content
                    self._last_good_content[url] = content
                    if response.headers.get("ETag"):
                        self._etags[url] = response.headers["ETag"]
                    else:
                        self._etags.pop(url, None)
                    if response.headers.get("Last-Modified"):
                        self._last_modified[url] = response.headers["Last-Modified"]
                    else:
                        self._last_modified.pop(url, None)

                feed_events = self._parse_content(content, first, end, calendar)
                usable_feeds += 1
            except Exception as error:
                errors.append(name)
                safe_message = str(error).replace(url, "<redacted calendar URL>")
                logger.error("Calendar feed '%s' failed (%s): %s", name, type(error).__name__, safe_message)
                # A conditional request can fail on a server that doesn't
                # recognise our now-stale validators; drop them so the next
                # attempt falls back to a plain, unconditional GET.
                self._etags.pop(url, None)
                self._last_modified.pop(url, None)
                cached_content = self._last_good_content.get(url)

                if cached_content is None:
                    logger.error("Calendar '%s' has no cached data; omitting it for this update", name)
                    continue

                try:
                    feed_events = self._parse_content(cached_content, first, end, calendar)
                    usable_feeds += 1
                    logger.warning("Using the last successful data for calendar '%s'", name)
                except Exception:
                    logger.exception("Cached data for calendar '%s' could not be parsed", name)
                    continue

            found.extend(feed_events)

        return FeedSnapshot(
            events=found,
            calendars=calendars,
            errors=errors,
            usable_feeds=usable_feeds,
        )

    def close(self) -> None:
        """Close the HTTP session during application shutdown."""

        if self._session is not None:
            self._session.close()
            self._session = None
