"""Says what a tracked person is doing, from how the body moved over the last seconds.

Never from a single picture. Positions come from pose estimation where that is on. All distances
are measured in body heights, so results depend little on how far away someone is.

This is a set of measured thresholds, not a trained model. It cannot tell a fall from lying down
quickly on purpose, and it does not try to recognise fighting, because simple movement measures
cannot do that reliably.
"""

import itertools
import math
from collections import deque
from dataclasses import dataclass, field, replace
from statistics import median
from typing import Any

ACTIVITIES = ("standing", "walking", "running", "sitting", "lying")
WINDOW = 1.0  # Seconds over which movement is measured.
MEMORY = 8.0  # Seconds that a person's upright height is remembered.
SMOOTHING = 0.8  # An activity must lead for this long before it is shown.
# Body heights per second. Walking at 1.4 m/s is about 0.8, jogging starts near 1.4.
WALKING, RUNNING = 0.25, 1.35
# Angle of the trunk from vertical, in degrees.
LYING_ANGLE = 55
# Joints are often not found on the floor. Then a box this low, in upright heights, counts too.
LOW_BOX = 0.6
# A fall: from upright to lying, with the hips dropping fast.
FALL_WINDOW = 1.6
FALL_DROP = 0.18  # body heights
FALL_SPEED = 0.45  # body heights per second, at the fastest moment
FALL_CONFIRM = 1.0  # Seconds of lying that must follow.
# Joints that move this fast, relative to the body, after a calm second.
SUDDEN_SPEED = 2.2
STILL_DISTANCE = 0.06  # body heights
MIN_JOINT = 0.35

_SHOULDERS, _HIPS, _KNEES = (5, 6), (11, 12), (13, 14)
_LIMBS = (7, 8, 9, 10, 13, 14, 15, 16)  # elbows, wrists, knees, ankles


@dataclass(frozen=True)
class _Moment:
    at: float
    middle: tuple[float, float]  # Hips, or the middle of the box, in pixels.
    height: float  # Of the box.
    width: float
    trunk: float | None  # Angle from vertical.
    trunk_length: float | None
    sitting: bool | None
    limbs: dict[int, tuple[float, float]]
    upright_box: bool
    cut_off: bool
    lying: bool | None = None


@dataclass
class _Person:
    moments: deque[_Moment] = field(default_factory=deque)
    heights: deque[tuple[float, float]] = field(default_factory=deque)
    shown: str | None = None
    candidate: str | None = None
    candidate_since: float = 0.0
    since: float = 0.0
    fall: dict[str, Any] | None = None
    drop: dict[str, Any] | None = None
    anchor: tuple[float, float] | None = None
    still_since: float = 0.0
    sudden: dict[str, Any] | None = None
    seen: float = 0.0


class ActivityRecognizer:
    """For the people of one camera."""

    def __init__(self) -> None:
        self._people: dict[tuple[str, int], _Person] = {}

    def annotate(
        self, session_id: str, at: float, tracks: list[dict[str, Any]], size: list[int]
    ) -> None:
        """Adds `activity` to each visible person, for rules and for the live view."""
        for track in tracks:
            if track["class_name"] != "person" or track["lost"]:
                continue
            person = self._people.setdefault((session_id, track["number"]), _Person())
            if person.seen and at - person.seen > 2.0:
                person.moments.clear()
            person.seen = at
            track["activity"] = self._judge(person, _measure(track, at, size), size[0])
        if len(self._people) > 200:
            self._people = {k: p for k, p in self._people.items() if at - p.seen < 10}

    def _judge(self, person: _Person, now: _Moment, track_width: int) -> dict[str, Any]:
        moments = person.moments
        moments.append(now)
        while moments[0].at < now.at - max(FALL_WINDOW, WINDOW) - FALL_CONFIRM - 0.5:
            moments.popleft()
        if now.upright_box and not now.cut_off:
            person.heights.append((now.at, now.height))
        while person.heights and person.heights[0][0] < now.at - MEMORY:
            person.heights.popleft()
        height = median(h for _, h in person.heights) if person.heights else now.height
        height = max(height, 1.0)
        now = moments[-1] = replace(now, lying=_is_lying(now, height))

        speed = _speed(moments, now.at, height, track_width)
        found = _classify(moments, now, speed)
        if found != person.candidate:
            person.candidate, person.candidate_since = found, now.at
        if found != person.shown and now.at - person.candidate_since >= SMOOTHING:
            person.shown, person.since = found, person.candidate_since

        self._watch_still(person, now, height)
        self._watch_fall(person, now, height)
        self._watch_sudden(person, now, height)
        return {
            "name": person.shown,
            "since": round(person.since, 3),
            "speed": round(speed, 2) if speed is not None else None,
            "still_since": round(person.still_since, 3),
            "fall": person.fall,
            "sudden": person.sudden,
            "pose": now.trunk is not None,
        }

    @staticmethod
    def _watch_still(person: _Person, now: _Moment, height: float) -> None:
        if person.anchor is None or math.dist(person.anchor, now.middle) > STILL_DISTANCE * height:
            person.anchor, person.still_since = now.middle, now.at

    @staticmethod
    def _watch_fall(person: _Person, now: _Moment, height: float) -> None:
        lying = now.lying
        if person.fall:
            if lying is False and person.shown != "lying":
                person.fall = None  # Up again.
            return
        if not lying:
            if person.drop and lying is False:
                person.drop = None
            return
        if person.drop is None:
            before = [m for m in person.moments if now.at - FALL_WINDOW <= m.at < now.at]
            upright = [m for m in before if m.lying is False]
            if not upright:
                return
            highest = min(upright, key=lambda m: m.middle[1])
            drop = (now.middle[1] - highest.middle[1]) / height
            fastest = _fastest_drop([*before, now], height)
            person.drop = {"at": now.at, "began": highest.at, "drop": drop, "speed": fastest}
        drop = person.drop
        # The body keeps sinking for a moment after it first counts as lying.
        if now.at - drop["at"] <= 0.5:
            start = next((m for m in person.moments if m.at >= drop["began"]), now)
            drop["drop"] = max(drop["drop"], (now.middle[1] - start.middle[1]) / height)
            recent = [m for m in person.moments if m.at >= drop["began"]]
            drop["speed"] = max(drop["speed"], _fastest_drop(recent, height))
        enough = drop["drop"] >= FALL_DROP and drop["speed"] >= FALL_SPEED
        if enough and now.at - drop["at"] >= FALL_CONFIRM:
            certainty = min(drop["drop"] / (2 * FALL_DROP), 1) * 0.5
            certainty += min(drop["speed"] / (2 * FALL_SPEED), 1) * 0.5
            person.fall = {
                "at": round(drop["at"], 3),
                "began": round(drop["began"], 3),
                "drop": round(drop["drop"], 2),
                "speed": round(drop["speed"], 2),
                "confidence": round(certainty, 2),
            }

    @staticmethod
    def _watch_sudden(person: _Person, now: _Moment, height: float) -> None:
        quick = _limb_speed(person.moments, now.at - 0.4, now.at, height)
        calm = _limb_speed(person.moments, now.at - 1.4, now.at - 0.4, height)
        if quick is None or calm is None:
            person.sudden = None
        elif quick >= SUDDEN_SPEED and calm < SUDDEN_SPEED / 3:
            person.sudden = {"at": round(now.at, 3), "speed": round(quick, 2)}
        elif person.sudden and now.at - person.sudden["at"] > 1.0:
            person.sudden = None


def _measure(track: dict[str, Any], at: float, size: list[int]) -> _Moment:
    width, height = size
    x1, y1, x2, y2 = (v * s for v, s in zip(track["box"], (width, height) * 2, strict=True))
    joints = track.get("pose") or []
    points = {i: (j[0] * width, j[1] * height) for i, j in enumerate(joints) if j[2] >= MIN_JOINT}
    middle, trunk, sitting = ((x1 + x2) / 2, (y1 + y2) / 2), None, None
    length = None
    shoulders, hips, knees = (_middle(points, pair) for pair in (_SHOULDERS, _HIPS, _KNEES))
    if hips:
        middle = hips
    if shoulders and hips:
        dx, dy = shoulders[0] - hips[0], hips[1] - shoulders[1]
        length = math.hypot(dx, dy)
        if length > 0.1 * max(y2 - y1, x2 - x1):  # Shorter when seen from directly in front.
            trunk = math.degrees(math.atan2(abs(dx), dy))
            if knees:
                # Seen from any side, the thighs of someone who sits look short from top to bottom.
                sitting = trunk < LYING_ANGLE and (knees[1] - hips[1]) < 0.45 * length
    ratio = (y2 - y1) / max(x2 - x1, 1.0)
    return _Moment(
        at,
        middle,
        y2 - y1,
        x2 - x1,
        trunk,
        length,
        sitting,
        {i: points[i] for i in _LIMBS if i in points},
        ratio > 1.4,
        y2 >= 0.99 * height or y1 <= 0.01 * height,
    )


def _middle(
    points: dict[int, tuple[float, float]], pair: tuple[int, int]
) -> tuple[float, float] | None:
    found = [points[i] for i in pair if i in points]
    if not found:
        return None
    return sum(p[0] for p in found) / len(found), sum(p[1] for p in found) / len(found)


def _is_lying(moment: _Moment, height: float) -> bool | None:
    if moment.height <= LOW_BOX * height and moment.width >= 1.1 * moment.height:
        return True
    if moment.trunk is not None:
        return moment.trunk >= LYING_ANGLE
    return False if moment.upright_box else None


def _speed(moments: deque[_Moment], now: float, height: float, width: int) -> float | None:
    """Between the first and the last third of the window, so that wobbling evens out."""
    recent = [m for m in moments if m.at >= now - WINDOW]
    if len(recent) < 3 or recent[-1].at - recent[0].at < WINDOW * 0.6:
        return None
    third = max(len(recent) // 3, 1)
    first, last = recent[:third], recent[-third:]
    ends = [
        (median(m.middle[0] for m in part), median(m.middle[1] for m in part))
        for part in (first, last)
    ]
    seconds = median(m.at for m in last) - median(m.at for m in first)
    across = math.dist(*ends) / height
    # Someone who comes closer hardly moves in the picture, but grows. How much that means depends
    # on the lens; this assumes a common one, with about 60 degrees from left to right.
    towards = 0.0
    if all(m.upright_box and not m.cut_off and not m.sitting for m in (*first, *last)):
        growth = [abs(math.log(_median(last, "height") / _median(first, "height")))]
        if all(m.trunk_length for m in (*first, *last)):
            # Bending the knees makes someone lower, but leaves the trunk as long as it was.
            trunks = _median(last, "trunk_length") / _median(first, "trunk_length")
            growth.append(abs(math.log(trunks)))
        towards = 0.87 * width / height * min(growth)
    return math.hypot(across, towards) / max(seconds, 1e-6)


def _median(moments: list[_Moment], name: str) -> float:
    return median(getattr(m, name) for m in moments)


def _classify(moments: deque[_Moment], now: _Moment, speed: float | None) -> str | None:
    if speed is None:
        return None
    recent = [m for m in moments if m.at >= now.at - WINDOW]
    lying = [v for m in recent if (v := m.lying) is not None]
    if lying and sum(lying) * 2 > len(lying):
        return "lying"
    if speed >= RUNNING:
        return "running"
    if speed >= WALKING:
        return "walking"
    seated = [m.sitting for m in recent if m.sitting is not None]
    if seated and sum(seated) * 2 > len(seated):
        return "sitting"
    # Without joints, someone who sits cannot be told from someone who stands.
    return "standing" if seated else None


def _fastest_drop(moments: list[_Moment], height: float) -> float:
    """The fastest downward movement of the hips over about a third of a second."""
    best = 0.0
    for i, start in enumerate(moments):
        for end in moments[i + 1 :]:
            seconds = end.at - start.at
            if seconds >= 0.25:
                best = max(best, (end.middle[1] - start.middle[1]) / height / seconds)
                break
    return best


def _limb_speed(moments: deque[_Moment], start: float, end: float, height: float) -> float | None:
    """How fast the fastest limbs moved relative to the body. None when they were not seen."""
    part = [m for m in moments if start - 1e-6 <= m.at <= end + 1e-6]
    if len(part) < 3:
        return None
    speeds = []
    for joint in _LIMBS:
        seen = [m for m in part if joint in m.limbs]
        if len(seen) < 3:
            continue
        places = [(m.limbs[joint][0] - m.middle[0], m.limbs[joint][1] - m.middle[1]) for m in seen]
        way = sum(math.dist(a, b) for a, b in itertools.pairwise(places))
        speeds.append(way / height / max(seen[-1].at - seen[0].at, 1e-6))
    if len(speeds) < 3:
        return None
    # The third fastest, so one badly placed joint does not count as movement.
    return sorted(speeds)[-3]
