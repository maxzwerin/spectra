"""Calendar image layout and drawing helpers.

The drawing code is intentionally procedural: tweak the constants near the top,
then follow render() -> draw_page_header()/draw_day_headers()/draw_events().
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops, ImageDraw, ImageFont

from calendars import Calendar, Event, at


DAYS = 4
BASE_SIZE = (800, 480)

# The order is deliberate. It matches the original renderer's six-colour
# palette. The Inky driver handles palette conversion for Spectra 6 variants.
INK = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
    "red": (255, 0, 0),
    "yellow": (255, 255, 0),
}
PALETTE_ORDER = ("black", "white", "green", "blue", "red", "yellow")

# Layout values are defined at 800x480 and scaled for other display sizes.
LAYOUT = {
    "margin": 14,
    "header_height": 80,
    "day_header_height": 70,
    "bottom_margin": 10,
    "event_gap": 6,
    "column_inset": 6,
    "day_number_offset": 10,
    "more_height": 22,
    "more_inset": 4,
}

FONT_SIZE = {
    "month": 64,
    "day_name": 15,
    "day_number": 42,
    "event_title": 15,
    "event_time": 14,
    "more": 14,
    "legend": 14,
}

DIVIDER = {
    "period": 8,
    "dash": 2,
}

EVENT = {
    "all_day_line_height": 19,
    "all_day_pad_x": 8,
    "all_day_pad_y": 5,
    "timed_line_height": 19,
    "timed_pad_y": 1,
    "bar_width": 5,
    "bar_top_inset": 0,
    "bar_bottom_inset": 3,
    "text_indent": 12,
}

LEGEND = {
    "swatch": 14,
    "swatch_radius": 3,
    "swatch_outline": 2,
    "swatch_text_gap": 6,
    "item_gap": 16,
    "name_max_width": 90,
    "reserved_width": 300,
    "center_y": 12,
}


@dataclass(frozen=True)
class Layout:
    width: int
    height: int
    scale: float
    margin: int
    header_height: int
    day_header_height: int
    bottom_margin: int
    event_gap: int
    column_inset: int
    day_number_offset: int
    more_height: int
    more_inset: int
    divider_period: int
    divider_dash: int
    days_count: int

    @property
    def column_width(self) -> int:
        return (self.width - 2 * self.margin) // self.days_count

    @property
    def event_width(self) -> int:
        return self.column_width - 2 * self.column_inset

    @property
    def events_top(self) -> int:
        return self.header_height + self.day_header_height

    @property
    def events_bottom(self) -> int:
        return self.height - self.bottom_margin


@dataclass(frozen=True)
class EventLayout:
    """An event's calculated size and drawing function."""

    key: tuple[str, ...]
    content_key: tuple[str, ...]
    height: int
    paint: Callable[[ImageDraw.ImageDraw, int, int], None]


@dataclass(frozen=True)
class EventPlacement:
    """The position/visibility of one event within one displayed day."""

    key: tuple[str, ...]
    content_key: tuple[str, ...]
    day_index: int
    visible: bool
    top: int | None
    bottom: int | None


@dataclass(frozen=True)
class RenderResult:
    """Rendered panel plus event geometry used to choose safe partial updates."""

    image: Image.Image
    placements: tuple[EventPlacement, ...]


def event_identity(event: Event) -> tuple[str, ...]:
    """Return a stable identity for matching an event across feed updates.

    ICS UIDs let title/end-time edits remain recognisable as the same event.
    DTSTART distinguishes separate occurrences of a recurring event. Feeds
    without UIDs fall back to all event fields, favouring safety over guessing.
    """

    if event.uid:
        return (event.calendar, event.uid, event.start.isoformat())
    return (
        event.calendar,
        event.title,
        event.start.isoformat(),
        event.end.isoformat(),
        str(event.all_day),
        event.ink,
    )


def event_content_key(event: Event) -> tuple[str, ...]:
    """Return the visible event fields, excluding its stable identity."""

    return (
        event.title,
        event.start.isoformat(),
        event.end.isoformat(),
        str(event.all_day),
        event.ink,
    )


def make_layout(width: int, height: int, days_count: int = DAYS) -> Layout:
    """Build display-specific dimensions from the 800x480 design baseline."""

    if width < 320 or height < 200:
        raise ValueError(f"Display is too small for this layout: {width}x{height}")
    if not isinstance(days_count, int) or isinstance(days_count, bool) or not 1 <= days_count <= 7:
        raise ValueError("days_count must be an integer from 1 to 7")

    scale = min(width / BASE_SIZE[0], height / BASE_SIZE[1])

    def px(value: int) -> int:
        return max(1, round(value * scale))

    return Layout(
        width=width,
        height=height,
        scale=scale,
        margin=px(LAYOUT["margin"]),
        header_height=px(LAYOUT["header_height"]),
        day_header_height=px(LAYOUT["day_header_height"]),
        bottom_margin=px(LAYOUT["bottom_margin"]),
        event_gap=px(LAYOUT["event_gap"]),
        column_inset=px(LAYOUT["column_inset"]),
        day_number_offset=px(LAYOUT["day_number_offset"]),
        more_height=px(LAYOUT["more_height"]),
        more_inset=px(LAYOUT["more_inset"]),
        divider_period=px(DIVIDER["period"]),
        divider_dash=px(DIVIDER["dash"]),
        days_count=days_count,
    )


def font_size(name: str, layout: Layout) -> int:
    return max(8, round(FONT_SIZE[name] * layout.scale))


@lru_cache(maxsize=None)
def serif(size: int) -> ImageFont.FreeTypeFont:
    import fontpkg

    return ImageFont.truetype(str(fontpkg.path("Instrument Serif")), size)


@lru_cache(maxsize=None)
def sans(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    import fontpkg

    font_dir = Path(fontpkg.path("Fira Sans")).parent
    variant = "Bold" if bold else "Regular"
    return ImageFont.truetype(str(font_dir / f"FiraSans-{variant}.ttf"), size)


def draw_text(draw: ImageDraw.ImageDraw, xy, text: str, text_font, ink: str = "black", anchor: str = "la") -> None:
    draw.text(xy, text, font=text_font, fill=INK[ink], anchor=anchor)


def split_long_word(word: str, text_font, width: int) -> list[str]:
    """Split a single unbroken word so it cannot run into the next column."""

    chunks = []
    chunk = ""
    for character in word:
        candidate = chunk + character
        if chunk and text_font.getlength(candidate) > width:
            chunks.append(chunk)
            chunk = character
        else:
            chunk = candidate
    if chunk:
        chunks.append(chunk)
    return chunks or [""]


def truncate_line(text: str, text_font, width: int, force_ellipsis: bool = False) -> str:
    """Fit one line and add an ellipsis when it must be shortened."""

    if text_font.getlength(text) <= width and not force_ellipsis:
        return text

    suffix = "…"
    while text and text_font.getlength(text + suffix) > width:
        text = text[:-1]
    return text.rstrip() + suffix


def wrap(text: str, text_font, width: int, max_lines: int) -> list[str]:
    """Wrap text by words, including words longer than the available width."""

    if width <= 0:
        return [""]
    if max_lines < 1:
        raise ValueError("max_lines must be at least one")

    words = []
    for word in text.split():
        words.extend(split_long_word(word, text_font, width))

    lines = []
    line = ""
    for word in words:
        candidate = f"{line} {word}".strip()
        if text_font.getlength(candidate) <= width:
            line = candidate
        else:
            if line:
                lines.append(line)
            line = word

    if line:
        lines.append(line)
    if not lines:
        lines = [""]

    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = truncate_line(lines[-1], text_font, width, force_ellipsis=True)

    return lines


def column_x(index: int, layout: Layout) -> int:
    return layout.margin + index * layout.column_width


def text_on(ink: str) -> str:
    return "black" if ink == "yellow" else "white"


def clock_parts(value: datetime) -> tuple[str, str]:
    minutes = f":{value.minute:02d}" if value.minute else ""
    return f"{value.hour % 12 or 12}{minutes}", ("am" if value.hour < 12 else "pm")


def clock(value: datetime, clock_24h: bool) -> str:
    if clock_24h:
        return value.strftime("%H:%M")
    number, period = clock_parts(value)
    return f"{number}{period}"


def span(event: Event, clock_24h: bool) -> str:
    if event.end <= event.start:
        return clock(event.start, clock_24h)
    if clock_24h:
        return f"{clock(event.start, True)}-{clock(event.end, True)}"

    start_number, start_period = clock_parts(event.start)
    end_number, end_period = clock_parts(event.end)
    if start_period == end_period:
        return f"{start_number}-{end_number}{end_period}"
    return f"{start_number}{start_period}-{end_number}{end_period}"


def overlaps(event: Event, day: date) -> bool:
    """Return whether an event intersects a local calendar day."""

    return event.start < at(day + timedelta(days=1)) and event.end > at(day)


def timed_on_day(events: list[Event], day: date) -> list[Event]:
    return sorted(
        (event for event in events if not event.all_day and overlaps(event, day)),
        key=lambda event: event.start,
    )


def event_item(
    event: Event,
    layout: Layout,
    max_lines: int,
    clock_24h: bool,
    columns: int = 1,
) -> EventLayout:
    title_font = sans(font_size("event_title", layout), bold=True)

    if event.all_day:
        line_height = round(EVENT["all_day_line_height"] * layout.scale)
        padding_x = round(EVENT["all_day_pad_x"] * layout.scale)
        padding_y = round(EVENT["all_day_pad_y"] * layout.scale)
        box_width = layout.event_width + (columns - 1) * layout.column_width
        lines = wrap(event.title, title_font, box_width - 2 * padding_x, max_lines)
        height = 2 * padding_y + line_height * len(lines)

        def paint(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
            draw.rectangle((x, y, x + box_width, y + height), fill=INK[event.ink])
            for index, line in enumerate(lines):
                draw_text(
                    draw,
                    (x + padding_x, y + padding_y + line_height * index),
                    line,
                    title_font,
                    text_on(event.ink),
                )

        return EventLayout(event_identity(event), event_content_key(event), height, paint)

    line_height = round(EVENT["timed_line_height"] * layout.scale)
    text_indent = round(EVENT["text_indent"] * layout.scale)
    bar_width = round(EVENT["bar_width"] * layout.scale)
    bar_bottom_inset = round(EVENT["bar_bottom_inset"] * layout.scale)
    padding_y = round(EVENT["timed_pad_y"] * layout.scale)
    lines = wrap(event.title, title_font, layout.event_width - text_indent, max_lines)
    height = line_height * (len(lines) + 1) + padding_y

    def paint(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
        draw.rectangle(
            (x, y, x + bar_width, y + height - bar_bottom_inset),
            fill=INK[event.ink],
        )
        text_x = x + text_indent
        for index, line in enumerate(lines):
            draw_text(draw, (text_x, y + line_height * index), line, title_font)
        draw_text(
            draw,
            (text_x, y + line_height * len(lines)),
            span(event, clock_24h),
            sans(font_size("event_time", layout)),
        )

    return EventLayout(event_identity(event), event_content_key(event), height, paint)


def all_day_rows(
    events: list[Event],
    days: list[date],
    layout: Layout,
    max_lines: int,
) -> list[list]:
    """Pack multi-day all-day events into non-overlapping horizontal rows."""

    spans = []
    for event in events:
        if not event.all_day:
            continue
        columns = [index for index, day in enumerate(days) if overlaps(event, day)]
        if columns:
            spans.append((columns[0], columns[-1], event))

    spans.sort(key=lambda item: (item[0], item[0] - item[1], item[2].start))
    rows: list[list] = []
    last_used: list[int] = []

    for first, last, event in spans:
        row_index = next(
            (index for index, last_column in enumerate(last_used) if last_column < first),
            None,
        )
        if row_index is None:
            row_index = len(rows)
            rows.append([])
            last_used.append(-1)

        item = event_item(
            event,
            layout,
            max_lines=max_lines,
            clock_24h=False,
            columns=last - first + 1,
        )
        rows[row_index].append((first, last, item))
        last_used[row_index] = last

    return rows


def all_day_layout(
    rows: list[list],
    row_heights: list[int],
    layout: Layout,
) -> tuple[list[int], list[int]]:
    row_ys = []
    y = layout.events_top
    for height in row_heights:
        row_ys.append(y)
        y += height + layout.event_gap

    tops = [layout.events_top] * layout.days_count
    for row, y in zip(rows, row_ys):
        for first, last, item in row:
            bottom = y + item.height + layout.event_gap
            for column in range(first, last + 1):
                tops[column] = max(tops[column], bottom)

    return row_ys, tops


def fits(items: list, gap: int, available: int) -> bool:
    if not items:
        return True
    return sum(item.height for item in items) + gap * (len(items) - 1) <= available


def record_placement(
    placements: list[EventPlacement],
    item: EventLayout,
    day_index: int,
    *,
    top: int | None = None,
    visible: bool,
) -> None:
    placements.append(
        EventPlacement(
            key=item.key,
            content_key=item.content_key,
            day_index=day_index,
            visible=visible,
            top=top if visible else None,
            bottom=top + item.height if visible and top is not None else None,
        )
    )


def stack(
    draw: ImageDraw.ImageDraw,
    x: int,
    items: list,
    top: int,
    layout: Layout,
    day_index: int,
    placements: list[EventPlacement],
    bottom: int | None = None,
) -> int:
    """Draw timed events and return how many were hidden by column overflow."""

    bottom = layout.events_bottom if bottom is None else bottom
    if fits(items, layout.event_gap, bottom - top):
        y = top
        for item in items:
            item.paint(draw, x, y)
            record_placement(placements, item, day_index, top=y, visible=True)
            y += item.height + layout.event_gap
        return 0

    # Once a column overflows, reserve a complete line for the "+N more"
    # indicator instead of allowing its text to be clipped at the screen edge.
    label_bottom = bottom - layout.more_height
    y = top
    for index, item in enumerate(items):
        if y + item.height > label_bottom:
            remaining = len(items) - index
            for hidden_item in items[index:]:
                record_placement(placements, hidden_item, day_index, visible=False)
            if top <= label_bottom:
                draw_text(
                    draw,
                    (x + layout.more_inset, y),
                    f"+{remaining} more",
                    sans(font_size("more", layout), bold=True),
                )
                return 0
            return remaining

        item.paint(draw, x, y)
        record_placement(placements, item, day_index, top=y, visible=True)
        y += item.height + layout.event_gap
    return 0


def heading_text(first: date, last: date) -> str:
    # The four-day view is headed by the month containing its first day.
    return f"{first:%B %Y}"


def draw_legend_key(
    draw: ImageDraw.ImageDraw,
    x: int,
    center_y: int,
    name: str,
    ink: str,
    layout: Layout,
) -> None:
    size = max(6, round(LEGEND["swatch"] * layout.scale))
    half = size // 2
    radius = max(1, round(LEGEND["swatch_radius"] * layout.scale))
    outline = max(1, round(LEGEND["swatch_outline"] * layout.scale))
    text_gap = round(LEGEND["swatch_text_gap"] * layout.scale)
    draw.rounded_rectangle(
        (x, center_y - half, x + size, center_y + half),
        radius,
        fill=INK[ink],
        outline=INK["black"],
        width=outline,
    )
    draw_text(
        draw,
        (x + size + text_gap, center_y),
        name,
        sans(font_size("legend", layout)),
        "black",
        "lm",
    )


def draw_legend(
    draw: ImageDraw.ImageDraw,
    calendars: list[Calendar],
    layout: Layout,
) -> None:
    font = sans(font_size("legend", layout))
    item_gap = round(LEGEND["item_gap"] * layout.scale)
    swatch = max(6, round(LEGEND["swatch"] * layout.scale))
    text_gap = round(LEGEND["swatch_text_gap"] * layout.scale)
    chrome = swatch + text_gap + item_gap
    reserved = round(LEGEND["reserved_width"] * layout.scale)
    available = layout.width - 2 * layout.margin - reserved

    items = []
    for calendar in calendars:
        name = truncate_line(
            calendar.name,
            font,
            round(LEGEND["name_max_width"] * layout.scale),
        )
        item_width = chrome + int(font.getlength(name))
        items.append((calendar, name, item_width))

    visible_count = len(items)
    omitted = 0
    while visible_count:
        omitted = len(items) - visible_count
        visible_width = sum(item[2] for item in items[:visible_count])
        suffix_width = int(font.getlength(f"+{omitted}")) + item_gap if omitted else 0
        if visible_width + suffix_width <= available:
            break
        visible_count -= 1

    omitted = len(items) - visible_count
    visible_width = sum(item[2] for item in items[:visible_count])
    suffix = f"+{omitted}" if omitted else ""
    suffix_width = int(font.getlength(suffix)) + item_gap if suffix else 0
    total_width = visible_width + suffix_width
    x = layout.width - layout.margin - total_width + item_gap
    center_y = round(LEGEND["center_y"] * layout.scale)

    for calendar, name, item_width in items[:visible_count]:
        draw_legend_key(draw, x, center_y, name, calendar.ink, layout)
        x += item_width

    if suffix:
        draw_text(draw, (x, center_y), suffix, font, "black", "lm")


def draw_page_header(
    draw: ImageDraw.ImageDraw,
    days: list[date],
    calendars: list[Calendar],
    layout: Layout,
) -> None:
    draw_text(
        draw,
        (layout.margin, 0),
        heading_text(days[0], days[-1]),
        serif(font_size("month", layout)),
    )
    if len(calendars) >= 2:
        draw_legend(draw, calendars, layout)


def draw_day_headers(
    draw: ImageDraw.ImageDraw,
    days: list[date],
    layout: Layout,
) -> None:
    number_y = layout.header_height + layout.day_number_offset
    for index, day in enumerate(days):
        center = column_x(index, layout) + layout.column_width // 2
        draw_text(
            draw,
            (center, layout.header_height),
            f"{day:%A}".upper(),
            sans(font_size("day_name", layout), bold=True),
            anchor="ma",
        )
        draw_text(
            draw,
            (center, number_y),
            str(day.day),
            serif(font_size("day_number", layout)),
            anchor="ma",
        )


def draw_event_grid(draw: ImageDraw.ImageDraw, layout: Layout) -> None:
    for index in range(1, layout.days_count):
        x = column_x(index, layout)
        for y in range(layout.events_top, layout.events_bottom, layout.divider_period):
            draw.line(
                (x, y, x, min(y + layout.divider_dash, layout.events_bottom)),
                fill=INK["black"],
            )


def draw_events(
    draw: ImageDraw.ImageDraw,
    days: list[date],
    events: list[Event],
    layout: Layout,
    clock_24h: bool,
    max_event_lines: int,
    compact_max_event_lines: int,
) -> tuple[EventPlacement, ...]:
    """Draw all-day rows first, then timed events in each day column."""

    selected_rows = None
    selected_row_ys = None
    selected_timed = None

    # Try the configured title wrapping first, then a compact one-line layout.
    line_options = [max_event_lines]
    if compact_max_event_lines != max_event_lines:
        line_options.append(compact_max_event_lines)

    for max_lines in line_options:
        rows = all_day_rows(events, days, layout, max_lines)
        row_heights = [max(item.height for _, _, item in row) for row in rows]
        row_ys, tops = all_day_layout(rows, row_heights, layout)
        timed = [
            [
                event_item(event, layout, max_lines, clock_24h)
                for event in timed_on_day(events, day)
            ]
            for day in days
        ]
        if all(
            fits(items, layout.event_gap, layout.events_bottom - top)
            for items, top in zip(timed, tops)
        ):
            selected_rows, selected_row_ys, selected_timed = rows, row_ys, timed
            break

        selected_rows, selected_row_ys, selected_timed = rows, row_ys, timed

    hidden_all_day = [0] * layout.days_count
    visible_tops = [layout.events_top] * layout.days_count
    placements: list[EventPlacement] = []

    for row, y in zip(selected_rows, selected_row_ys):
        for first, last, item in row:
            if y + item.height <= layout.events_bottom:
                item.paint(draw, column_x(first, layout) + layout.column_inset, y)
                for column in range(first, last + 1):
                    record_placement(placements, item, column, top=y, visible=True)
                    visible_tops[column] = max(
                        visible_tops[column],
                        y + item.height + layout.event_gap,
                    )
            else:
                for column in range(first, last + 1):
                    hidden_all_day[column] += 1
                    record_placement(placements, item, column, visible=False)

    for index, items in enumerate(selected_timed):
        footer_y = layout.events_bottom - layout.more_height
        bottom = footer_y if hidden_all_day[index] else layout.events_bottom
        timed_hidden = stack(
            draw,
            column_x(index, layout) + layout.column_inset,
            items,
            visible_tops[index],
            layout,
            index,
            placements,
            bottom=bottom,
        )

        if hidden_all_day[index] or timed_hidden:
            labels = []
            if hidden_all_day[index]:
                labels.append(f"{hidden_all_day[index]} all-day")
            if timed_hidden:
                labels.append(f"{timed_hidden} events")
            label = "+" + ", ".join(labels)
            left = column_x(index, layout) + layout.column_inset
            right = left + layout.event_width
            draw.rectangle((left, footer_y, right, layout.events_bottom), fill=INK["white"])
            label_font = sans(font_size("more", layout), bold=True)
            label = truncate_line(label, label_font, layout.event_width - layout.more_inset)
            draw_text(
                draw,
                (left + layout.more_inset, footer_y),
                label,
                label_font,
            )

    return tuple(placements)


def fit_to_frame(
    image: Image.Image,
    frame_size: tuple[float, float] | None,
    orientation: str,
) -> Image.Image:
    """Fit the calendar inside an optional physical frame, preserving aspect."""

    if frame_size is None:
        return image

    frame_width, frame_height = frame_size
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError("Frame dimensions must be positive")

    if orientation == "landscape":
        frame_width, frame_height = max(frame_width, frame_height), min(frame_width, frame_height)
    elif orientation == "portrait":
        frame_width, frame_height = min(frame_width, frame_height), max(frame_width, frame_height)
    else:
        raise ValueError("FRAME_ORIENTATION must be 'landscape' or 'portrait'")

    target_width, target_height = image.size
    frame_scale = min(target_width / frame_width, target_height / frame_height)
    frame_pixels = (round(frame_width * frame_scale), round(frame_height * frame_scale))
    image_scale = min(frame_pixels[0] / image.width, frame_pixels[1] / image.height)
    calendar_size = (
        max(1, round(image.width * image_scale)),
        max(1, round(image.height * image_scale)),
    )
    calendar = image.resize(calendar_size, Image.Resampling.LANCZOS)

    canvas = Image.new("RGB", image.size, INK["white"])
    x = (image.width - calendar.width) // 2
    y = (image.height - calendar.height) // 2
    canvas.paste(calendar, (x, y))
    return canvas


def make_palette() -> Image.Image:
    """Return the six-colour palette used by the renderer."""

    palette = Image.new("P", (1, 1))
    values = [channel for name in PALETTE_ORDER for channel in INK[name]]
    palette.putpalette(values + [0] * (768 - len(values)))
    return palette


def layout_regions(layout: Layout) -> list[tuple[int, int, int, int]]:
    """Partition the panel into its shared header and individual day columns."""

    regions = [(0, 0, layout.width, layout.header_height)]
    for index in range(layout.days_count):
        left = 0 if index == 0 else column_x(index, layout)
        right = layout.width if index == layout.days_count - 1 else column_x(index + 1, layout)
        regions.append((left, layout.events_top, right, layout.height))
    return regions


def _changed_bbox(
    previous: Image.Image,
    current: Image.Image,
    box: tuple[int, int, int, int],
) -> tuple[int, int, int, int] | None:
    """Return the exact pixel-difference bounds within a crop."""

    old_crop = previous.crop(box).convert("RGB")
    new_crop = current.crop(box).convert("RGB")
    bounds = ImageChops.difference(old_crop, new_crop).getbbox()
    if bounds is None:
        return None

    left, top, right, bottom = bounds
    return (
        box[0] + left,
        box[1] + top,
        box[0] + right,
        box[1] + bottom,
    )


def _day_has_reflow(
    previous: tuple[EventPlacement, ...],
    current: tuple[EventPlacement, ...],
    day_index: int,
) -> bool:
    """Check whether any event present in both frames moved or became hidden."""

    old_by_key: dict[tuple, list[tuple[tuple[str, ...], bool, int | None]]] = {}
    new_by_key: dict[tuple, list[tuple[tuple[str, ...], bool, int | None]]] = {}

    for placement in previous:
        if placement.day_index == day_index:
            old_by_key.setdefault(placement.key, []).append(
                (placement.content_key, placement.visible, placement.top)
            )

    for placement in current:
        if placement.day_index == day_index:
            new_by_key.setdefault(placement.key, []).append(
                (placement.content_key, placement.visible, placement.top)
            )

    for key in old_by_key.keys() & new_by_key.keys():
        # Sorting handles duplicate event instances without relying on their
        # order in the downloaded feed. Ignore an event whose content itself
        # changed: only an unchanged neighbouring item moving/appearing/
        # disappearing means the update has reflowed the rest of the day.
        old_items = sorted(old_by_key[key], key=repr)
        new_items = sorted(new_by_key[key], key=repr)
        if len(old_items) != len(new_items):
            return True
        for old_content, old_visible, old_top in old_items:
            match_index = next(
                (
                    index
                    for index, (new_content, _, _) in enumerate(new_items)
                    if new_content == old_content
                ),
                None,
            )
            if match_index is None:
                continue
            _, new_visible, new_top = new_items.pop(match_index)
            if (old_visible, old_top) != (new_visible, new_top):
                return True

    return False


def partial_refresh_plan(
    previous: RenderResult,
    current: RenderResult,
    days_to_show: int = DAYS,
) -> tuple[list[tuple[int, int, int, int]], str]:
    """Choose the smallest safe refresh region for a changed calendar frame.

    Rules:
    - Changes across multiple days, or a shared-header and day change, refresh
      the full screen.
    - A change to one day refreshes the entire day if any unchanged event in
      that day moved or changed visible/hidden state.
    - Otherwise, only the exact changed-pixel bounds are refreshed. This also
      handles additions and deletions when no neighbouring item reflows.
    - A header-only change refreshes only the changed header pixels.
    """

    old_image = previous.image
    new_image = current.image
    full_screen = (0, 0, new_image.width, new_image.height)

    if old_image.size != new_image.size:
        return [full_screen], "display dimensions changed"

    layout = make_layout(new_image.width, new_image.height, days_to_show)
    header_box = (0, 0, layout.width, layout.header_height)
    header_diff = _changed_bbox(old_image, new_image, header_box)

    day_boxes = layout_regions(layout)[1:]
    day_diffs = [
        (index, box, _changed_bbox(old_image, new_image, box))
        for index, box in enumerate(day_boxes)
    ]
    day_diffs = [item for item in day_diffs if item[2] is not None]

    if len(day_diffs) > 1:
        return [full_screen], "changes affect multiple days"

    if header_diff is not None and day_diffs:
        return [full_screen], "changes affect the shared header and a day"

    if header_diff is not None:
        return [header_diff], "header-only change"

    if not day_diffs:
        return [], "no visual changes"

    day_index, day_box, difference_box = day_diffs[0]
    assert difference_box is not None

    if _day_has_reflow(previous.placements, current.placements, day_index):
        return [day_box], f"day {day_index + 1} changed and other items moved"

    return [difference_box], f"localized change in day {day_index + 1}; other items stayed put"


def render_with_layout(
    today: date,
    events: list[Event],
    calendars: list[Calendar],
    *,
    width: int = BASE_SIZE[0],
    height: int = BASE_SIZE[1],
    clock_24h: bool = False,
    frame_size: tuple[float, float] | None = None,
    frame_orientation: str = "landscape",
    max_event_lines: int = 2,
    compact_max_event_lines: int = 1,
    days_to_show: int = DAYS,
) -> RenderResult:
    """Render the six-colour panel and retain event positions for safe diffs."""

    if not 1 <= days_to_show <= 7:
        raise ValueError("days_to_show must be between 1 and 7")
    if max_event_lines < 1 or compact_max_event_lines < 1:
        raise ValueError("Event line limits must be positive")

    layout = make_layout(width, height, days_to_show)
    days = [today + timedelta(days=index) for index in range(days_to_show)]
    image = Image.new("RGB", (width, height), INK["white"])
    draw = ImageDraw.Draw(image)

    draw_page_header(draw, days, calendars, layout)
    draw_day_headers(draw, days, layout)
    draw_event_grid(draw, layout)
    placements = draw_events(
        draw,
        days,
        events,
        layout,
        clock_24h,
        max_event_lines,
        compact_max_event_lines,
    )

    image = fit_to_frame(image, frame_size, frame_orientation)
    image = image.quantize(palette=make_palette(), dither=Image.Dither.NONE)
    return RenderResult(image=image, placements=placements)


def render(
    today: date,
    events: list[Event],
    calendars: list[Calendar],
    *,
    width: int = BASE_SIZE[0],
    height: int = BASE_SIZE[1],
    clock_24h: bool = False,
    frame_size: tuple[float, float] | None = None,
    frame_orientation: str = "landscape",
    max_event_lines: int = 2,
    compact_max_event_lines: int = 1,
    days_to_show: int = DAYS,
) -> Image.Image:
    """Backward-compatible image-only rendering helper."""

    return render_with_layout(
        today=today,
        events=events,
        calendars=calendars,
        width=width,
        height=height,
        clock_24h=clock_24h,
        frame_size=frame_size,
        frame_orientation=frame_orientation,
        max_event_lines=max_event_lines,
        compact_max_event_lines=compact_max_event_lines,
        days_to_show=days_to_show,
    ).image
