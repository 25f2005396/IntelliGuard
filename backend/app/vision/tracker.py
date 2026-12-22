"""ByteTrack: links detections of one camera into tracks.

Follows Zhang et al., "ByteTrack: Multi-Object Tracking by Associating Every Detection Box" (2022).
Confident detections are matched first. Weak ones, often people who are partly hidden, may then
continue an existing track but never start one.

Differences from the reference code: time is measured in seconds, because cameras here run at
different and varying frame rates. Numbers are counted per camera instead of globally. A new track
may move further before its second match (cost 0.8, not 0.7), which 5 to 10 pictures a second need.

A track number is a temporary label for one continuous observation. It says nothing about who it is.
"""

import itertools
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

from app.vision.classes import GROUP_OF

LOW_CONFIDENCE = 0.1
LOST_AFTER_SECONDS = 2.0
# The reference noise values are per frame at 30 frames per second.
_TICKS_PER_SECOND = 30.0
_POSITION_NOISE = 1 / 20
_VELOCITY_NOISE = 1 / 160
_IMPOSSIBLE = 1e6


class _Motion:
    """A constant-velocity Kalman filter for centre x, centre y, width and height, separately."""

    def __init__(self, box: np.ndarray) -> None:
        self.position = _to_centre(box)
        self.velocity = np.zeros(4)
        height = self.position[3]
        self._pp = np.full(4, (2 * _POSITION_NOISE * height) ** 2)
        self._pv = np.zeros(4)
        self._vv = np.full(4, (10 * _VELOCITY_NOISE * height) ** 2)

    def predict(self, seconds: float) -> None:
        ticks = seconds * _TICKS_PER_SECOND
        height = max(self.position[3], 1.0)
        self.position = self.position + self.velocity * ticks
        # A shrinking size must never turn negative while a track is hidden.
        self.position[2:] = np.maximum(self.position[2:], 1.0)
        noise = (_POSITION_NOISE * height) ** 2 * ticks
        self._pp += 2 * ticks * self._pv + ticks**2 * self._vv + noise
        self._pv += ticks * self._vv
        self._vv += (_VELOCITY_NOISE * height) ** 2 * ticks

    def correct(self, box: np.ndarray) -> None:
        measured = _to_centre(box)
        total = self._pp + (_POSITION_NOISE * max(self.position[3], 1.0)) ** 2
        gain_position, gain_velocity = self._pp / total, self._pv / total
        error = measured - self.position
        self.position = self.position + gain_position * error
        self.velocity = self.velocity + gain_velocity * error
        self._vv -= gain_velocity * self._pv
        self._pv *= 1 - gain_position
        self._pp *= 1 - gain_position

    @property
    def box(self) -> np.ndarray:
        x, y, w, h = self.position
        return np.array([x - w / 2, y - h / 2, x + w / 2, y + h / 2])


@dataclass
class Track:
    number: int
    group: str
    motion: _Motion
    first_seen: float
    last_seen: float
    confidence: float
    confirmed: bool = False
    lost: bool = False
    # 17 joints as x, y in pixels and confidence, from the newest picture. None if not estimated.
    keypoints: np.ndarray | None = None
    _votes: Counter[str] = field(default_factory=Counter)

    @property
    def class_name(self) -> str:
        """The class with most support, so one odd frame does not turn a car into a truck."""
        return self._votes.most_common(1)[0][0]

    @property
    def box(self) -> np.ndarray:
        return self.motion.box

    def saw(self, found: Detection, now: float) -> None:
        self.motion.correct(found.box)
        self.last_seen, self.confidence, self.lost = now, found.confidence, False
        self.keypoints = found.keypoints
        self._votes[found.class_name] += found.confidence  # type: ignore[assignment]


@dataclass(frozen=True)
class Detection:
    box: np.ndarray  # x1, y1, x2, y2 in pixels
    confidence: float
    class_name: str
    keypoints: np.ndarray | None = None


class ByteTracker:
    def __init__(self, confidence: float, numbers: Iterator[int] | None = None) -> None:
        self._confidence = confidence
        self._numbers = numbers or itertools.count(1)
        self._tracks: list[Track] = []
        self._now: float | None = None

    def update(self, detections: list[Detection], now: float) -> list[Track]:
        """Confirmed tracks after this picture, including ones that are hidden for the moment."""
        if self._now is not None:
            elapsed = min(max(now - self._now, 0.0), LOST_AFTER_SECONDS)
            for track in self._tracks:
                track.motion.predict(elapsed)
        self._now = now

        strong = [d for d in detections if d.confidence >= self._confidence]
        weak = [d for d in detections if LOW_CONFIDENCE <= d.confidence < self._confidence]
        confirmed = [t for t in self._tracks if t.confirmed]
        tentative = [t for t in self._tracks if not t.confirmed]

        rest, strong = self._match(confirmed, strong, now, max_cost=0.8, use_confidence=True)
        visible = [t for t in rest if not t.lost]
        self._match(visible, weak, now, max_cost=0.5)
        unmatched, strong = self._match(tentative, strong, now, max_cost=0.8, use_confidence=True)

        for track in self._tracks:
            if track.last_seen == now:
                track.confirmed = True  # Seen twice, so it is not a one-off mistake.
            else:
                track.lost = True
        dropped = {id(t) for t in unmatched}
        self._tracks = [
            t
            for t in self._tracks
            if id(t) not in dropped and now - t.last_seen <= LOST_AFTER_SECONDS
        ]
        for detection in strong:
            track = Track(
                number=0,
                group=GROUP_OF[detection.class_name],
                motion=_Motion(detection.box),
                first_seen=now,
                last_seen=now,
                confidence=detection.confidence,
            )
            track._votes[detection.class_name] += detection.confidence  # type: ignore[assignment]
            self._tracks.append(track)
        result = [t for t in self._tracks if t.confirmed]
        for track in result:
            if not track.number:  # Numbered only once confirmed, so there are no gaps.
                track.number = next(self._numbers)
        return result

    @staticmethod
    def _match(
        tracks: list[Track],
        detections: list[Detection],
        now: float,
        *,
        max_cost: float,
        use_confidence: bool = False,
    ) -> tuple[list[Track], list[Detection]]:
        """Pair them up and return what is left of each."""
        if not tracks or not detections:
            return tracks, detections
        overlap = iou(np.stack([t.box for t in tracks]), np.stack([d.box for d in detections]))
        if use_confidence:
            overlap = overlap * np.array([d.confidence for d in detections])
        cost = 1 - overlap
        groups = np.array([GROUP_OF[d.class_name] for d in detections])
        for row, track in enumerate(tracks):
            cost[row, groups != track.group] = _IMPOSSIBLE
        cost[cost > max_cost] = _IMPOSSIBLE
        used_tracks, used_detections = set(), set()
        for row, column in zip(*linear_sum_assignment(cost), strict=True):
            if cost[row, column] < _IMPOSSIBLE:
                tracks[row].saw(detections[column], now)
                used_tracks.add(row)
                used_detections.add(column)
        return (
            [t for i, t in enumerate(tracks) if i not in used_tracks],
            [d for i, d in enumerate(detections) if i not in used_detections],
        )


def iou(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Intersection over union of every box in a with every box in b."""
    top_left = np.maximum(a[:, None, :2], b[None, :, :2])
    bottom_right = np.minimum(a[:, None, 2:], b[None, :, 2:])
    shared = np.clip(bottom_right - top_left, 0, None).prod(axis=2)
    areas = [np.clip(x[:, 2:] - x[:, :2], 0, None).prod(axis=1) for x in (a, b)]
    return shared / np.maximum(areas[0][:, None] + areas[1][None, :] - shared, 1e-9)


def _to_centre(box: np.ndarray) -> np.ndarray:
    x1, y1, x2, y2 = (float(v) for v in box)
    return np.array([(x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1])
