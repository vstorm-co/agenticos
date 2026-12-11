"""Boxes on a page, in points: `(x0, y0, x1, y1)` with y growing down the page.

The PDF readers' shared measure of where things sit. A box is closed: edges that
touch meet, and a point on an edge is held, unless a name says otherwise.
"""

from collections.abc import Sequence

Box = tuple[float, float, float, float]
Point = tuple[float, float]


def as_box(rect: Sequence[float]) -> Box:
    """The first four numbers of a rectangle a parser gave, as a box."""
    return float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])


def box_area(box: Box) -> float:
    """The box's area; an inverted box has none."""
    return max(box[2] - box[0], 0.0) * max(box[3] - box[1], 0.0)


def union_box(boxes: Sequence[Sequence[float]]) -> Box:
    """The smallest box holding every one of `boxes`, of which there is at least one."""
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def grown(box: Box, by: float) -> Box:
    """The box with every edge moved `by` outwards (inwards when negative)."""
    return (box[0] - by, box[1] - by, box[2] + by, box[3] + by)


def meets(a: Box, b: Box) -> bool:
    """The boxes overlap or touch; a rule's box of no height still meets."""
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def overlaps(a: Box, b: Box) -> bool:
    """The boxes share an area; touching edges do not count."""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def inside(inner: Box, outer: Box, tolerance: float = 0.0) -> bool:
    """`inner` lies within `outer`, each edge allowed `tolerance` past it."""
    return (
        inner[0] >= outer[0] - tolerance
        and inner[1] >= outer[1] - tolerance
        and inner[2] <= outer[2] + tolerance
        and inner[3] <= outer[3] + tolerance
    )


def centre(box: Box) -> Point:
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def holds(box: Box, point: Point, reach: float = 0.0) -> bool:
    """`point` lies within `box` grown by `reach`."""
    return (
        box[0] - reach <= point[0] <= box[2] + reach
        and box[1] - reach <= point[1] <= box[3] + reach
    )


def holds_centre(outer: Box, inner: Box) -> bool:
    """The centre of `inner` lies within `outer`."""
    return holds(outer, centre(inner))
