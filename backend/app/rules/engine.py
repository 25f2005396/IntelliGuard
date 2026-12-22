"""Turns the tracks of one camera into findings: zone entry, loitering and boundary crossing.

An object is where it touches the ground, which is the middle of the lower edge of its box. All
times are capture times, never frame counts, so results do not depend on the frame rate.
"""

import itertools
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from app.rules.geometry import Point, contains, distance_to_line, segments_cross, side_of
from app.rules.schedule import Schedule
from app.vision.classes import GROUP_OF

# A box wobbles, so a change counts only once it was seen twice and lasted this long.
CONFIRM_SECONDS = 0.3
# Someone who is hidden this long and appears again nearby continues the same stay.
INTERRUPTION_SECONDS = 5.0
# How far past a line, as a fraction of the picture, before a side counts.
LINE_MARGIN = 0.01
# The same object crossing the same line again within this time adds nothing new.
CROSSING_COOLDOWN = 10.0
PATH_SECONDS = 5.0

Key = tuple[str, int]  # tracking session and track number


@dataclass(frozen=True)
class Rule:
    id: uuid.UUID
    name: str
    classes: frozenset[str]
    severity: str
    schedule: Schedule | None = None

    def is_active(self, at: float) -> bool:
        return self.schedule is None or self.schedule.is_active(at)


@dataclass(frozen=True)
class Zone(Rule):
    polygon: tuple[Point, ...] = ()
    restricted: bool = True
    dwell_seconds: int | None = None


@dataclass(frozen=True)
class Boundary(Rule):
    line: tuple[Point, Point] = ((0, 0), (0, 0))
    # "forward" goes from the side where side_of() is negative to where it is positive.
    direction: str = "both"


@dataclass(frozen=True)
class Finding:
    id: uuid.UUID
    type: str  # zone_entry, loitering or boundary_crossing
    rule: Rule
    session_id: str
    track_number: int
    class_name: str
    confidence: float
    occurred_at: float
    detected_at: float
    details: dict[str, Any]


@dataclass(frozen=True)
class Ended:
    """The object that caused these findings has left."""

    finding_ids: tuple[uuid.UUID, ...]
    at: float
    reason: str  # left, lost, camera_stopped or rule_changed


@dataclass(frozen=True)
class _Seen:
    key: Key
    class_name: str
    confidence: float
    box: tuple[float, float, float, float]

    @property
    def point(self) -> Point:
        return (self.box[0] + self.box[2]) / 2, self.box[3]


@dataclass
class _Stay:
    """One object inside one zone."""

    entered_at: float
    appeared: bool
    group: str
    seen: _Seen | None = None
    last_seen: float = 0.0
    active_since: float | None = None
    checked: bool = False
    entry_reported: bool = False
    dwell_reported: bool = False
    outside_since: float | None = None
    outside_count: int = 0
    earlier_numbers: list[int] = field(default_factory=list)
    hidden_seconds: float = 0.0
    findings: list[uuid.UUID] = field(default_factory=list)


@dataclass
class _ZoneState:
    approaching: dict[Key, tuple[float, int]] = field(default_factory=dict)
    stays: dict[Key, _Stay] = field(default_factory=dict)
    waiting: list[tuple[Key, _Stay]] = field(default_factory=list)
    seen_outside: set[Key] = field(default_factory=set)


@dataclass
class _LineState:
    side: bool
    path: list[Point]
    reported: dict[str, float] = field(default_factory=dict)


class CameraRules:
    """The rules of one camera and what is currently going on."""

    def __init__(self) -> None:
        self._zones: tuple[Zone, ...] = ()
        self._boundaries: tuple[Boundary, ...] = ()
        self._zone_states: dict[Any, _ZoneState] = {}
        self._line_states: dict[Any, dict[Key, _LineState]] = {}
        self._paths: dict[Key, deque[tuple[float, float, float]]] = {}

    def configure(self, zones: list[Zone], boundaries: list[Boundary]) -> list[Ended]:
        """Stays go on through a change, except in zones that were removed or have a new shape."""
        self._zones, self._boundaries = tuple(zones), tuple(boundaries)
        kept = {(z.id, z.polygon): self._zone_states.pop((z.id, z.polygon), None) for z in zones}
        ended = self._end_all("rule_changed")
        self._zone_states = {key: state or _ZoneState() for key, state in kept.items()}
        self._line_states = {
            (b.id, b.line): self._line_states.get((b.id, b.line), {}) for b in boundaries
        }
        return ended

    def stop(self) -> list[Ended]:
        """The camera went away, so nobody can be followed any longer."""
        ended = self._end_all("camera_stopped")
        self._zone_states = {(z.id, z.polygon): _ZoneState() for z in self._zones}
        self._line_states = {(b.id, b.line): {} for b in self._boundaries}
        self._paths.clear()
        return ended

    def _end_all(self, reason: str) -> list[Ended]:
        stays = [
            stay
            for state in self._zone_states.values()
            for stay in (*state.stays.values(), *(s for _, s in state.waiting))
        ]
        return [Ended(tuple(s.findings), s.last_seen, reason) for s in stays if s.findings]

    def observe(
        self, session_id: str, at: float, tracks: list[dict[str, Any]]
    ) -> list[Finding | Ended]:
        if not self._zones and not self._boundaries:
            return []
        # Hidden objects are present, but their position is only a prediction.
        present = {(session_id, t["number"]) for t in tracks}
        visible = [
            _Seen((session_id, t["number"]), t["class_name"], t["confidence"], tuple(t["box"]))
            for t in tracks
            if not t["lost"]
        ]
        for seen in visible:
            path = self._paths.setdefault(seen.key, deque())
            path.append((at, *seen.point))
            while path[0][0] < at - PATH_SECONDS:
                path.popleft()
        for key in self._paths.keys() - present:
            del self._paths[key]

        results: list[Finding | Ended] = []
        for zone in self._zones:
            state = self._zone_states[zone.id, zone.polygon]
            wanted = [s for s in visible if s.class_name in zone.classes]
            results += self._check_zone(zone, state, at, wanted, present)
        for boundary in self._boundaries:
            states = self._line_states[boundary.id, boundary.line]
            for key in states.keys() - present:
                del states[key]
            for seen in visible:
                if seen.class_name in boundary.classes:
                    results += self._check_boundary(boundary, states, at, seen)
        return results

    # Zones

    def _check_zone(
        self, zone: Zone, state: _ZoneState, at: float, visible: list[_Seen], present: set[Key]
    ) -> list[Finding | Ended]:
        results: list[Finding | Ended] = []
        for key in state.stays.keys() - present:
            state.waiting.append((key, state.stays.pop(key)))
        for key in state.approaching.keys() - present:
            del state.approaching[key]
        state.seen_outside &= present

        for seen in visible:
            inside = contains(zone.polygon, seen.point)
            stay = state.stays.get(seen.key)
            if stay is None:
                if not inside:
                    state.approaching.pop(seen.key, None)
                    state.seen_outside.add(seen.key)
                    continue
                since, count = state.approaching.get(seen.key, (at, 0))
                state.approaching[seen.key] = (since, count + 1)
                if count < 1 or at - since < CONFIRM_SECONDS:
                    continue
                del state.approaching[seen.key]
                stay = None
                if seen.key not in state.seen_outside:
                    stay = self._resume(state, seen, since)
                if stay is None:
                    stay = _Stay(
                        since, seen.key not in state.seen_outside, GROUP_OF[seen.class_name]
                    )
                state.stays[seen.key] = stay
            elif not inside:
                stay.outside_since = stay.outside_since or at
                stay.outside_count += 1
                if stay.outside_count >= 2 and at - stay.outside_since >= CONFIRM_SECONDS:
                    del state.stays[seen.key]
                    state.seen_outside.add(seen.key)
                    if stay.findings:
                        results.append(Ended(tuple(stay.findings), stay.outside_since, "left"))
                continue
            stay.outside_since, stay.outside_count = None, 0
            stay.seen, stay.last_seen = seen, at
            results += self._judge_stay(zone, stay, seen, at)

        still_waiting = []
        for key, stay in state.waiting:
            if at - stay.last_seen <= INTERRUPTION_SECONDS:
                still_waiting.append((key, stay))
            elif stay.findings:
                results.append(Ended(tuple(stay.findings), stay.last_seen, "lost"))
        state.waiting = still_waiting
        return results

    @staticmethod
    def _resume(state: _ZoneState, seen: _Seen, since: float) -> _Stay | None:
        """Find a stay that was interrupted close to where this new track began."""
        width, height = seen.box[2] - seen.box[0], seen.box[3] - seen.box[1]
        best: tuple[float, int] | None = None
        for index, (_, stay) in enumerate(state.waiting):
            gap = since - stay.last_seen
            if stay.seen is None or stay.group != GROUP_OF[seen.class_name]:
                continue
            if not 0 <= gap <= INTERRUPTION_SECONDS:
                continue
            across = abs(seen.point[0] - stay.seen.point[0]) / max(width, 1e-6)
            along = abs(seen.point[1] - stay.seen.point[1]) / max(height, 1e-6)
            near = across <= 1.5 * (1 + gap) and along <= 0.5 * (1 + gap)
            if near and (best is None or across + along < best[0]):
                best = (across + along, index)
        if best is None:
            return None
        (_, number), stay = state.waiting.pop(best[1])
        stay.earlier_numbers.append(number)
        stay.hidden_seconds += since - stay.last_seen
        return stay

    def _judge_stay(self, zone: Zone, stay: _Stay, seen: _Seen, at: float) -> list[Finding]:
        was_checked, stay.checked = stay.checked, True
        if not zone.is_active(at):
            # Counts anew the next time the schedule becomes active.
            stay.active_since, stay.entry_reported, stay.dwell_reported = None, False, False
            return []
        if stay.active_since is None:
            stay.active_since = at if was_checked else stay.entered_at
        started = max(stay.entered_at, stay.active_since)
        findings = []
        facts = {
            "appeared": stay.appeared,
            "inside_since": round(stay.entered_at, 3),
            "earlier_numbers": list(stay.earlier_numbers),
            "hidden_seconds": round(stay.hidden_seconds, 1),
        }
        if zone.restricted and not stay.entry_reported:
            stay.entry_reported = True
            began = started > stay.entered_at
            findings.append(
                self._finding("zone_entry", zone, seen, started, at, **facts, schedule_began=began)
            )
        if zone.dwell_seconds and not stay.dwell_reported and at - started >= zone.dwell_seconds:
            stay.dwell_reported = True
            findings.append(
                self._finding(
                    "loitering",
                    zone,
                    seen,
                    at,
                    at,
                    **facts,
                    dwell_seconds=round(at - started, 1),
                    dwell_limit=zone.dwell_seconds,
                )
            )
        stay.findings += [f.id for f in findings]
        return findings

    # Boundaries

    def _check_boundary(
        self, boundary: Boundary, states: dict[Key, _LineState], at: float, seen: _Seen
    ) -> list[Finding]:
        start, end = boundary.line
        point = seen.point
        state = states.get(seen.key)
        clear = distance_to_line(start, end, point) >= LINE_MARGIN
        side = side_of(start, end, point) > 0
        if state is None:
            if clear:
                states[seen.key] = _LineState(side, [point])
            return []
        state.path.append(point)
        if not clear:
            return []
        path, state.path = state.path, [point]
        if side == state.side:
            return []
        state.side = side
        # The line has ends: walking around one of them is not a crossing.
        if not any(segments_cross(a, b, start, end) for a, b in itertools.pairwise(path)):
            return []
        direction = "forward" if side else "backward"
        if boundary.direction not in ("both", direction) or not boundary.is_active(at):
            return []
        if at - state.reported.get(direction, float("-inf")) < CROSSING_COOLDOWN:
            return []
        state.reported[direction] = at
        return [
            self._finding(
                "boundary_crossing",
                boundary,
                seen,
                at,
                at,
                direction=direction,
                prohibited=boundary.direction,
            )
        ]

    def _finding(
        self,
        kind: str,
        rule: Rule,
        seen: _Seen,
        occurred_at: float,
        detected_at: float,
        **details: Any,
    ) -> Finding:
        shape = rule.polygon if isinstance(rule, Zone) else rule.line  # type: ignore[attr-defined]
        return Finding(
            id=uuid.uuid4(),
            type=kind,
            rule=rule,
            session_id=seen.key[0],
            track_number=seen.key[1],
            class_name=seen.class_name,
            confidence=seen.confidence,
            occurred_at=occurred_at,
            detected_at=detected_at,
            details={
                **details,
                # Kept with the finding, because the rule may change or disappear later.
                "shape": [list(p) for p in shape],
                "schedule": rule.schedule.name if rule.schedule else None,
                "box": list(seen.box),
                "point": [round(v, 4) for v in seen.point],
                "path": [
                    [round(t - detected_at, 2), round(x, 4), round(y, 4)]
                    for t, x, y in list(self._paths[seen.key])[-60:]
                ],
            },
        )
