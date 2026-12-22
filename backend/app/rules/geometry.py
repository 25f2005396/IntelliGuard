"""Points are (x, y) as fractions of the picture, with y growing downwards."""

Point = tuple[float, float]


def contains(polygon: tuple[Point, ...], point: Point) -> bool:
    """Ray casting: a ray from a point inside crosses the outline an odd number of times."""
    x, y = point
    inside = False
    previous = polygon[-1]
    for current in polygon:
        (x1, y1), (x2, y2) = previous, current
        if side_of(previous, current, point) == 0 and _within(previous, current, point):
            return True  # On the outline.
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
        previous = current
    return inside


def side_of(start: Point, end: Point, point: Point) -> float:
    """Above zero on one side of the line, below zero on the other, and zero on it."""
    return (end[0] - start[0]) * (point[1] - start[1]) - (end[1] - start[1]) * (point[0] - start[0])


def distance_to_line(start: Point, end: Point, point: Point) -> float:
    """To the endless line through both points."""
    length = ((end[0] - start[0]) ** 2 + (end[1] - start[1]) ** 2) ** 0.5
    return abs(side_of(start, end, point)) / max(length, 1e-9)


def segments_cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    """Whether a-b and c-d touch."""
    d1, d2 = side_of(c, d, a), side_of(c, d, b)
    d3, d4 = side_of(a, b, c), side_of(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4):
        return True
    return (
        (d1 == 0 and _within(c, d, a))
        or (d2 == 0 and _within(c, d, b))
        or (d3 == 0 and _within(a, b, c))
        or (d4 == 0 and _within(a, b, d))
    )


def area(polygon: tuple[Point, ...]) -> float:
    total = 0.0
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1], strict=True):
        total += x1 * y2 - x2 * y1
    return abs(total) / 2


def crosses_itself(polygon: tuple[Point, ...]) -> bool:
    count = len(polygon)
    sides = [(polygon[i], polygon[(i + 1) % count]) for i in range(count)]
    for i in range(count):
        for j in range(i + 1, count):
            neighbours = j == i + 1 or (i == 0 and j == count - 1)
            if not neighbours and segments_cross(*sides[i], *sides[j]):
                return True
    return False


def _within(a: Point, b: Point, p: Point) -> bool:
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])
