"""Turns the events of an incident into a priority that explains itself.

Detection confidence is deliberately not an input: how sure the detector is says nothing about how
serious something is.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

LEVELS = {"informational": 0, "low": 20, "medium": 40, "high": 60, "critical": 80}
IMPORTANCE = {"low": -10, "normal": 0, "high": 10}
# Different kinds of events together are more notable than one kind repeated.
PER_EXTRA_TYPE, MOST_FOR_TYPES = 5, 10


@dataclass(frozen=True)
class Weighed:
    type: str
    title: str
    rule_name: str
    severity: str
    importance: str = "normal"


@dataclass(frozen=True)
class Assessment:
    level: str
    score: int
    # What the score consists of: [text, points].
    factors: list[tuple[str, int]] = field(default_factory=list)

    @property
    def reason(self) -> str:
        parts = [f"{text} ({points:+d})" for text, points in self.factors]
        return f"{self.score} points: {', '.join(parts)}."


def level_of(score: int) -> str:
    return next(name for name, least in reversed(LEVELS.items()) if score >= least)


def assess(
    events: Iterable[Weighed],
    combinations: Iterable[tuple[str, str]] = (),
    type_weights: Mapping[str, int] | None = None,
) -> Assessment:
    """`combinations` are (name, least severity) of the operator's rules that applied."""
    weights = type_weights or {}
    events = list(events)

    def points(event: Weighed) -> int:
        extra = IMPORTANCE[event.importance] + weights.get(event.type, 0)
        return LEVELS[event.severity] + extra

    # Sorted first, so equal events always give the same text.
    top = max(sorted(events, key=lambda e: (e.rule_name, e.type)), key=points)
    factors = [(f"“{top.rule_name}” is set to {top.severity}", LEVELS[top.severity])]
    if IMPORTANCE[top.importance]:
        factors.append((f"{top.importance} importance of this zone", IMPORTANCE[top.importance]))
    if weights.get(top.type):
        factors.append((f"weight of “{top.title}”", weights[top.type]))
    kinds = {e.type for e in events if e.severity != "informational"}
    if len(kinds) > 1:
        extra = min((len(kinds) - 1) * PER_EXTRA_TYPE, MOST_FOR_TYPES)
        factors.append((f"{len(kinds)} different kinds of events", extra))
    score = sum(p for _, p in factors)
    for name, severity in sorted(combinations):
        if LEVELS[severity] > score:
            factors.append((f"combination “{name}” makes it {severity}", LEVELS[severity] - score))
            score = LEVELS[severity]
    limited = min(max(score, 0), 100)
    if limited != score:
        factors.append(("limited to 0 to 100", limited - score))
    return Assessment(level_of(limited), limited, factors)
