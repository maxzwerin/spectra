"""Choose the smallest safe partial-refresh region for a calendar update."""

from dataclasses import dataclass

from PIL import Image, ImageChops

from render import EventPlacement

Box = tuple[int, int, int, int]  # left, top, right, bottom


@dataclass(frozen=True)
class RefreshPlan:
    mode: str  # "none", "partial", or "full"
    regions: tuple[Box, ...] = ()
    reason: str = ""


def _has_difference(diff: Image.Image, box: Box) -> bool:
    return diff.crop(box).getbbox() is not None


def _union(boxes: list[Box]) -> Box:
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


def _contains(outer: Box, inner: Box, padding: int = 3) -> bool:
    """Allow a few output pixels for frame-fit resampling at event edges."""

    return (
        inner[0] >= outer[0] - padding
        and inner[1] >= outer[1] - padding
        and inner[2] <= outer[2] + padding
        and inner[3] <= outer[3] + padding
    )


def plan_refresh(
    previous: Image.Image,
    current: Image.Image,
    content_bounds: Box,
    column_bounds: tuple[Box, ...],
    previous_placements: dict[str, EventPlacement] | None = None,
    current_placements: dict[str, EventPlacement] | None = None,
) -> RefreshPlan:
    """Return event-only, one-day, or full-screen refresh instructions.

    A single event can be refreshed alone only when exactly one visible event
    placement changed, all changed pixels remain within that event's old/new
    bounds, and the update is confined to one day. Any other localized change
    refreshes that whole day. Changes spanning days or leaving the event area
    require a full-screen refresh.
    """

    if previous.size != current.size:
        return RefreshPlan("full", reason="frame dimensions changed")

    width, height = current.size
    x0, y0, x1, y1 = content_bounds
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        return RefreshPlan("full", reason="invalid content bounds")

    if previous_placements is None or current_placements is None:
        return RefreshPlan("full", reason="event placement metadata unavailable")

    diff = ImageChops.difference(previous.convert("RGB"), current.convert("RGB"))
    changed_bbox = diff.getbbox()
    if changed_bbox is None:
        return RefreshPlan("none", reason="no pixel changes")

    # Headers, margins, and other changes outside the event columns stay full-screen.
    outside_content = (
        (0, 0, width, y0),
        (0, y1, width, height),
        (0, y0, x0, y1),
        (x1, y0, width, y1),
    )
    if any(_has_difference(diff, box) for box in outside_content):
        return RefreshPlan("full", reason="change outside event area")

    affected_days = [
        index for index, bounds in enumerate(column_bounds)
        if _has_difference(diff, bounds)
    ]
    if len(affected_days) != 1:
        return RefreshPlan("full", reason="changes span multiple or no day columns")

    day_index = affected_days[0]
    old = previous_placements
    new = current_placements
    changed_keys = {
        key for key in old.keys() | new.keys()
        if old.get(key) != new.get(key)
    }

    changed_day_indices = set()
    for key in changed_keys:
        before = old.get(key)
        after = new.get(key)
        if before is not None:
            changed_day_indices.update(before.day_indices)
        if after is not None:
            changed_day_indices.update(after.day_indices)

    if changed_day_indices and changed_day_indices != {day_index}:
        return RefreshPlan("full", reason="changed event placements span multiple days")

    day_region = column_bounds[day_index]

    # One changed visible event, with every changed pixel contained by that
    # event's old/new box: refresh only the changed event region.
    if len(changed_keys) == 1:
        key = next(iter(changed_keys))
        before = old.get(key)
        after = new.get(key)
        placement = after or before
        if placement is not None and placement.is_event:
            event_region = _union([p.bounds for p in (before, after) if p is not None])
            if _contains(event_region, changed_bbox):
                return RefreshPlan("partial", (changed_bbox,), "single event changed without moving others")

    # Multiple events changed, an event was displaced, the overflow label
    # changed, or pixels changed outside a single event: refresh this day only.
    return RefreshPlan("partial", (day_region,), "multiple changes within one day")
