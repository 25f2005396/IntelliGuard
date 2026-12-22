"""Activity rules of one camera: falls, running, sudden movement, no movement and items."""

import uuid
from dataclasses import dataclass, field
from typing import Any

from app.rules.engine import Ended, Finding, Key, Rule
from app.rules.items import Item, ItemTracker

# What needs body joints, and so pose estimation.
NEEDS_POSE = frozenset({"fall", "sudden_movement"})
NEEDS_ITEMS = frozenset({"unattended_item", "item_removed"})
# How long an item must have stayed in place before its absence means anything.
SETTLED_SECONDS = 5.0
# A finding ends when its reason has been gone for this long.
OVER_AFTER = 2.0


@dataclass(frozen=True)
class ActivityRule(Rule):
    kind: str = "fall"
    # Running, no movement, an item alone or an item missing for this long.
    seconds: float = 0.0
    min_confidence: float = 0.0


@dataclass
class _Open:
    """Something reported that is still going on."""

    finding: uuid.UUID
    last_true: float


@dataclass
class _RuleState:
    open: dict[Any, _Open] = field(default_factory=dict)
    running_since: dict[Key, float] = field(default_factory=dict)
    done: set[Any] = field(default_factory=set)


class ActivityRules:
    """Expects tracks that the activity recogniser has annotated."""

    def __init__(self) -> None:
        self._rules: tuple[ActivityRule, ...] = ()
        self._states: dict[uuid.UUID, _RuleState] = {}

    def configure(self, rules: list[ActivityRule]) -> list[Ended]:
        kept = {(r.id, r.kind) for r in rules}
        ended = [
            Ended((o.finding,), o.last_true, "rule_changed")
            for r in self._rules
            if (r.id, r.kind) not in kept
            for o in self._states[r.id].open.values()
        ]
        before = {(r.id, r.kind) for r in self._rules}
        self._states = {
            r.id: self._states[r.id] if (r.id, r.kind) in before else _RuleState() for r in rules
        }
        self._rules = tuple(rules)
        return ended

    def stop(self) -> list[Ended]:
        ended = [
            Ended((o.finding,), o.last_true, "camera_stopped")
            for s in self._states.values()
            for o in s.open.values()
        ]
        self._states = {r.id: _RuleState() for r in self._rules}
        return ended

    def observe(
        self, session_id: str, at: float, tracks: list[dict[str, Any]], items: ItemTracker
    ) -> list[Finding | Ended]:
        results: list[Finding | Ended] = []
        for rule in self._rules:
            state = self._states[rule.id]
            if rule.kind in NEEDS_ITEMS:
                found = self._items(rule, session_id, at, items)
            else:
                found = self._people(rule, state, session_id, at, tracks)
            for key, finding in found:
                if key in state.open:
                    state.open[key].last_true = at
                elif (
                    key not in state.done
                    and rule.is_active(at)
                    and finding.certainty >= rule.min_confidence
                ):
                    state.open[key] = _Open(finding.finding.id, at)
                    results.append(finding.finding)
            for key, item in list(state.open.items()):
                if at - item.last_true > OVER_AFTER:
                    del state.open[key]
                    results.append(Ended((item.finding,), item.last_true, "over"))
                    if rule.kind in NEEDS_ITEMS:
                        state.done.add(key)
        return results

    def _people(
        self,
        rule: ActivityRule,
        state: _RuleState,
        session_id: str,
        at: float,
        tracks: list[dict[str, Any]],
    ) -> list[tuple[Any, _Candidate]]:
        found = []
        for track in tracks:
            activity = track.get("activity")
            if not activity:
                continue
            key = (session_id, track["number"])
            facts: dict[str, Any] | None = None
            began, certainty = at, 1.0
            if rule.kind == "fall" and (fall := activity["fall"]):
                began, certainty = fall["at"], fall["confidence"]
                facts = {"drop": fall["drop"], "drop_speed": fall["speed"], "certainty": certainty}
            elif rule.kind == "sudden_movement" and (sudden := activity["sudden"]):
                began, facts = sudden["at"], {"limb_speed": sudden["speed"]}
            elif rule.kind == "running":
                if activity["name"] != "running":
                    state.running_since.pop(key, None)
                    continue
                since = state.running_since.setdefault(key, activity["since"])
                if at - since >= rule.seconds:
                    began, facts = since, {"speed": activity["speed"], "seconds": at - since}
            elif rule.kind == "inactivity":
                since = activity["still_since"]
                if at - since >= rule.seconds:
                    began = since
                    facts = {"seconds": at - since, "activity": activity["name"]}
            if facts is not None:
                facts |= {"pose": activity["pose"], "limit": rule.seconds or None}
                finding = _finding(rule, session_id, track, began, at, facts)
                found.append((key, _Candidate(finding, certainty)))
        present = {(session_id, t["number"]) for t in tracks}
        state.running_since = {k: v for k, v in state.running_since.items() if k in present}
        return found

    @staticmethod
    def _items(
        rule: ActivityRule, session_id: str, at: float, items: ItemTracker
    ) -> list[tuple[Any, _Candidate]]:
        found = []
        for item in items.items:
            if item.class_name not in rule.classes or item.seen < 3:
                continue
            facts: dict[str, Any] = {"owner": item.owner, "limit": rule.seconds}
            if rule.kind == "unattended_item":
                since = max(item.still_since, item.alone_since or at)
                gone = item.missing_since is not None and at - item.missing_since > OVER_AFTER
                if item.alone_since is None or gone or at - since < rule.seconds:
                    continue
                facts |= {"seconds": at - since, "in_place_since": item.still_since}
            else:
                settled = item.last_seen - item.still_since >= SETTLED_SECONDS
                if not settled or item.missing_since is None:
                    continue
                if at - item.missing_since < rule.seconds:
                    continue
                since = item.last_seen
                facts |= {"last_near": item.last_near, "seconds": at - item.last_seen}
            # A place, not a track: it stays the same item when its number changes.
            finding = _finding(rule, session_id, _as_track(item), since, at, facts)
            found.append((item.id, _Candidate(finding, 1.0)))
        return found


@dataclass(frozen=True)
class _Candidate:
    finding: Finding
    certainty: float


def _as_track(item: Item) -> dict[str, Any]:
    return {
        "number": item.number,
        "class_name": item.class_name,
        "confidence": item.confidence,
        "box": list(item.box),
    }


def _finding(
    rule: ActivityRule,
    session_id: str,
    track: dict[str, Any],
    occurred_at: float,
    detected_at: float,
    facts: dict[str, Any],
) -> Finding:
    x1, _, x2, y2 = track["box"]
    if "seconds" in facts:
        facts["seconds"] = round(facts["seconds"], 1)
    return Finding(
        id=uuid.uuid4(),
        type=rule.kind,
        rule=rule,
        session_id=session_id,
        track_number=track["number"],
        class_name=track["class_name"],
        confidence=track["confidence"],
        occurred_at=occurred_at,
        detected_at=detected_at,
        details={
            **facts,
            "shape": [],
            "schedule": rule.schedule.name if rule.schedule else None,
            "box": track["box"],
            "point": [round((x1 + x2) / 2, 4), round(y2, 4)],
            "path": [],
            "skeleton": track.get("pose"),
        },
    )
