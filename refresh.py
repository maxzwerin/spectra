"""Plan safe partial refreshes from two rendered calendar frames.

Ported from the simpler, frame-geometry-aware approach used in the "known
good" build of this project, in place of an earlier per-event reflow
tracker. That tracker computed its boxes from pre-frame-fit layout
coordinates but cropped them out of the post-frame-fit image, so whenever
FRAME_SIZE was configured, its regions silently drifted out of alignment
with where content actually ended up -- clipping part of a real change out
of the refreshed area. This plan instead always diffs the two complete
frames directly and only ever uses boxes from render.partial_refresh_geometry(),
which is already mapped into the same coordinate space as the final image.
"""

from dataclasses import dataclass

from PIL import Image, ImageChops

Box = tuple[int, int, int, int]  # left, top, right, bottom


@dataclass(frozen=True)
class RefreshPlan:
    mode: str  # "none", "partial", or "full"
    regions: tuple[Box, ...] = ()
    reason: str = ""


def _has_difference(diff: Image.Image, box: Box) -> bool:
    return diff.crop(box).getbbox() is not None


def plan_refresh(
    previous: Image.Image,
    current: Image.Image,
    content_bounds: Box,
    column_bounds: tuple[Box, ...],
    max_partial_columns: int = 2,
) -> RefreshPlan:
    """Return a conservative refresh plan for two complete rendered frames.

    A partial refresh is allowed only when every changed pixel is inside
    ``content_bounds`` and the changes affect at most ``max_partial_columns``
    of ``column_bounds``. Adjacent affected columns are combined into a
    single display region, since each region costs a full display refresh
    regardless of its size, so merging adjacent ones is never a loss.
    """

    if previous.size != current.size:
        return RefreshPlan("full", reason="frame dimensions changed")

    width, height = current.size
    x0, y0, x1, y1 = content_bounds
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        return RefreshPlan("full", reason="invalid content bounds")

    diff = ImageChops.difference(previous.convert("RGB"), current.convert("RGB"))
    if diff.getbbox() is None:
        return RefreshPlan("none", reason="no pixel changes")

    # Changes to the title, legend, day headers, margins, or bottom edge imply
    # a broader layout/date change and are deliberately handled as full updates.
    outside_content = (
        (0, 0, width, y0),
        (0, y1, width, height),
        (0, y0, x0, y1),
        (x1, y0, width, y1),
    )
    if any(_has_difference(diff, box) for box in outside_content):
        return RefreshPlan("full", reason="change outside event columns")

    affected = [
        index
        for index, bounds in enumerate(column_bounds)
        if _has_difference(diff, bounds)
    ]
    if not affected:
        return RefreshPlan("full", reason="changed pixels do not map to a day column")

    if len(affected) > max_partial_columns:
        return RefreshPlan("full", reason="changes span too many day columns")

    # Merge contiguous columns so two adjacent changed days become one
    # region instead of two separately-timed partial refreshes.
    groups: list[list[int]] = []
    for index in affected:
        if not groups or index != groups[-1][-1] + 1:
            groups.append([index])
        else:
            groups[-1].append(index)

    regions = []
    for group in groups:
        left = min(column_bounds[index][0] for index in group)
        top = min(column_bounds[index][1] for index in group)
        right = max(column_bounds[index][2] for index in group)
        bottom = max(column_bounds[index][3] for index in group)
        regions.append((left, top, right, bottom))

    return RefreshPlan("partial", tuple(regions), "localized event change")
