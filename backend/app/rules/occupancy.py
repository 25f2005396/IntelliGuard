"""Turns tracks into totals per part of the picture, which no longer show who went where."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from app.rules.geometry import Point

COLUMNS, ROWS = 32, 18
CELLS = COLUMNS * ROWS


@dataclass
class ZoneTotals:
    seconds: int = 0
    visits: int = 0
    peak: int = 0


@dataclass
class Totals:
    """Everything is counted once a second."""

    dwell: np.ndarray = field(default_factory=lambda: np.zeros(CELLS, dtype=np.int64))
    # How many tracks came through each cell.
    visits: np.ndarray = field(default_factory=lambda: np.zeros(CELLS, dtype=np.int64))
    tracks: int = 0
    seconds: int = 0
    peak: int = 0
    zones: dict[str, ZoneTotals] = field(default_factory=dict)


def summarise(
    tracks: Iterable[tuple[float, Sequence[Sequence[float]]]],
    start: float,
    length: int,
    zones: Mapping[str, Sequence[Point]],
) -> Totals:
    """`tracks` are (first seen, path) with the path in seconds since then. Times are in seconds."""
    result = Totals(zones={key: ZoneTotals() for key in zones})
    present = np.zeros(length, dtype=np.int64)
    inside_now = {key: np.zeros(length, dtype=np.int64) for key in zones}
    for first_seen, path in tracks:
        if not path:
            continue
        points = np.asarray(path, dtype=float)
        times = points[:, 0] + first_seen - start
        # Tracks that end between two ticks still count at the nearest one.
        first = int(np.ceil(times[0]))
        last = max(first, int(np.floor(times[-1])))
        # One tick earlier, to know what was entered before this period.
        ticks = np.arange(max(first, -1), min(last, length - 1) + 1)
        if not len(ticks) or ticks[-1] < 0:
            continue
        x = np.interp(ticks, times, points[:, 1])
        y = np.interp(ticks, times, points[:, 2])
        now = ticks >= 0
        columns = np.clip((x * COLUMNS).astype(int), 0, COLUMNS - 1)
        rows = np.clip((y * ROWS).astype(int), 0, ROWS - 1)
        cells = (rows * COLUMNS + columns)[now]
        np.add.at(result.dwell, cells, 1)
        result.visits[np.unique(cells)] += 1
        np.add.at(present, ticks[now], 1)
        result.tracks += int(first >= 0)  # Counted where it began, so sums stay right.
        for key, polygon in zones.items():
            inside = contains_all(polygon, x, y)
            before = np.concatenate(([False], inside[:-1]))
            entered = inside & ~before & now
            result.zones[key].visits += int(entered.sum())
            inside_now[key][ticks[now]] += inside[now]
    result.seconds, result.peak = int(present.sum()), int(present.max(initial=0))
    for key, counts in inside_now.items():
        result.zones[key].seconds = int(counts.sum())
        result.zones[key].peak = int(counts.max(initial=0))
    return result


def contains_all(polygon: Sequence[Point], x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Ray casting for many points at once."""
    inside = np.zeros(len(x), dtype=bool)
    x1, y1 = polygon[-1]
    for x2, y2 in polygon:
        if y1 != y2:
            crosses = (y1 > y) != (y2 > y)
            inside ^= crosses & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
        x1, y1 = x2, y2
    return inside
