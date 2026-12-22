"""Compares how something moved with what is usual for its camera.

Unusual means statistically rare here. It does not mean wrong, dangerous or intended.
"""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np

# A movement is as unusual as its distance to the most similar movements of the baseline.
NEIGHBOURS = 5
# The newest part of the baseline is held back, to measure how often normal movement is flagged.
HELD_BACK = 0.25
MIN_SAMPLES = 100
MAX_SAMPLES = 5000
# Shorter tracks say too little about movement.
MIN_SECONDS = 1.0
FEATURES = {
    "duration": "Time in view",
    "speed": "Mean speed",
    "top_speed": "Highest speed",
    "distance": "Distance covered",
    "directness": "Directness of the way",
    "turns": "Changes of direction",
    "start_x": "Where it appeared, left to right",
    "start_y": "Where it appeared, top to bottom",
    "end_x": "Where it left, left to right",
    "end_y": "Where it left, top to bottom",
    "company": "Others in view",
    "hour_x": "Time of day",
    "hour_y": "Time of day",
}
NAMES = tuple(FEATURES)


def describe(path: list[Any], company: int, local: datetime) -> list[float] | None:
    """Numbers about one track. The path is [[seconds, x, y], ...] in fractions of the picture."""
    if len(path) < 2 or path[-1][0] - path[0][0] < MIN_SECONDS:
        return None
    points = np.array(path, float)
    steps = np.diff(points, axis=0)
    seconds = np.maximum(steps[:, 0], 0.05)
    lengths = np.hypot(steps[:, 1], steps[:, 2])
    duration, distance = points[-1, 0] - points[0, 0], float(lengths.sum())
    straight = math.dist(points[0, 1:], points[-1, 1:])
    # Small steps are wobble of the box, not turns.
    moves = steps[lengths > 0.01, 1:]
    angles = np.unwrap(np.arctan2(moves[:, 1], moves[:, 0])) if len(moves) > 1 else np.zeros(1)
    hour = (local.hour + local.minute / 60) / 24 * 2 * math.pi
    return [
        math.log1p(duration),
        distance / duration,
        float((lengths / seconds).max()),
        distance,
        straight / distance if distance > 0.02 else 1.0,
        float((np.abs(np.diff(angles)) > math.pi / 4).sum()),
        *points[0, 1:].tolist(),
        *points[-1, 1:].tolist(),
        math.log1p(company),
        math.cos(hour),
        math.sin(hour),
    ]


@dataclass(frozen=True)
class Result:
    # 0 to 100: the share of the baseline that was less unusual.
    score: float
    is_unusual: bool
    # What differed most: name, value, usual low, usual high.
    reasons: list[dict[str, Any]]


class Baseline:
    """Normal movement to compare with. The same samples always give the same answers."""

    def __init__(self, samples: np.ndarray, allowed: float, *, timed: bool = True) -> None:
        # Imported here, because it takes a second and new installations have no baseline yet.
        from sklearn.neighbors import NearestNeighbors

        held = max(round(len(samples) * HELD_BACK), 1)
        learned, self._held = samples[:-held], samples[-held:]
        self._low, self._middle, self._high = np.quantile(learned, [0.05, 0.5, 0.95], axis=0)
        # As wide as the standard deviation of a bell curve with these ends.
        self._spread = np.maximum((self._high - self._low) / 3.3, 0.02)
        if not timed:  # Otherwise the next hour would look unusual just for being later.
            self._spread[-2:] = np.inf
        self._index = NearestNeighbors(n_neighbors=NEIGHBOURS + 1).fit(self._scaled(learned))
        # Each sample is its own nearest neighbour, which must not count.
        own, _ = self._index.kneighbors(self._scaled(learned))
        self._usual = np.sort(own[:, 1:].mean(axis=1))
        self.limit = float(np.quantile(self._usual, 1 - allowed))

    def _scaled(self, samples: np.ndarray) -> np.ndarray:
        return (samples - self._middle) / self._spread

    def _distances(self, samples: np.ndarray) -> np.ndarray:
        found, _ = self._index.kneighbors(self._scaled(samples), NEIGHBOURS)
        return found.mean(axis=1)

    @property
    def flagged(self) -> float:
        """Share of held-back normal movement that would be reported as unusual."""
        return float((self._distances(self._held) > self.limit).mean())

    def judge(self, sample: list[float]) -> Result:
        return self.judge_all(np.array([sample]))[0]

    def judge_all(self, samples: np.ndarray) -> list[Result]:
        distances = self._distances(samples)
        shares = np.searchsorted(self._usual, distances) / len(self._usual) * 100
        return [
            Result(round(float(share), 1), bool(distance > self.limit), self._reasons(sample))
            for share, distance, sample in zip(shares, distances, samples, strict=True)
        ]

    def _reasons(self, sample: np.ndarray) -> list[dict[str, Any]]:
        distance = np.abs(sample - self._middle) / self._spread
        reasons, told = [], set()
        for i in np.argsort(-distance):
            label = FEATURES[NAMES[i]]
            if distance[i] < 1.5 or label in told or len(reasons) == 3:
                continue
            told.add(label)
            values = (sample[i], self._low[i], self._high[i])
            value, low, high = (_readable(NAMES[i], float(v)) for v in values)
            reasons.append(
                {"feature": NAMES[i], "label": label, "value": value, "low": low, "high": high}
            )
        return reasons


def _readable(name: str, value: float) -> float | None:
    if name in ("duration", "company"):
        return round(math.expm1(value), 1)
    if name.startswith("hour"):
        return None  # Shown as a time by the caller.
    return round(value, 3)
