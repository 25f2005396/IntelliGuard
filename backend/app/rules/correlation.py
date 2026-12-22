"""Decides which events belong together. The same events always give the same answer."""

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class Seen:
    """What correlation needs to know about an event."""

    id: uuid.UUID
    type: str
    at: float
    camera: str | None
    # Session and number of the tracks that the event is about. Empty for camera events.
    objects: frozenset[tuple[str, int]]


@dataclass(frozen=True)
class Combination:
    """An operator's rule: these events together mean more than each of them alone."""

    id: uuid.UUID
    name: str
    types: tuple[str, ...]
    scope: str  # same_object, same_camera or linked_cameras
    within: float
    in_order: bool
    # The incident gets at least this priority. None only relates the events.
    severity: str | None


def matches(rule: Combination, new: Seen, earlier: list[Seen]) -> tuple[Seen, ...] | None:
    """The events that complete the rule together with the new one, by time. None if incomplete."""
    if new.type not in rule.types:
        return None
    usable = [e for e in earlier if new.at - rule.within <= e.at <= new.at and _fits(rule, new, e)]
    if rule.in_order:
        if new.type != rule.types[-1]:
            return None
        chain, before = [new], new.at
        for kind in reversed(rule.types[:-1]):
            options = [e for e in usable if e.type == kind and e.at <= before and e not in chain]
            if not options:
                return None
            chain.append(max(options, key=lambda e: (e.at, str(e.id))))
            before = chain[-1].at
        return tuple(reversed(chain))
    chosen = [new]
    for kind in rule.types:
        if kind == new.type:
            continue
        options = [e for e in usable if e.type == kind]
        if not options:
            return None
        chosen.append(max(options, key=lambda e: (e.at, str(e.id))))
    return tuple(sorted(chosen, key=lambda e: (e.at, str(e.id))))


def _fits(rule: Combination, new: Seen, other: Seen) -> bool:
    if rule.scope == "same_object":
        return bool(new.objects & other.objects)
    if rule.scope == "same_camera":
        return new.camera is not None and new.camera == other.camera
    return True  # The caller offers only events of linked cameras.


def is_repeat(new: Seen, other: Seen, same_rule: bool, within: float) -> bool:
    """The same thing again: same rule, same object, shortly after."""
    return same_rule and bool(new.objects & other.objects) and 0 <= new.at - other.at <= within
