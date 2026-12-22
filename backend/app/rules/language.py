"""Turns a question in English into search filters. Everything here is a fixed rule, so the same
question always gives the same filters, and whatever was not understood is said.
"""

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from difflib import SequenceMatcher
from os.path import commonprefix
from typing import Any

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
TYPES: list[tuple[str, str]] = [
    (r"restricted[\s-]*(?:zone|area)s?(?:\s+entr(?:y|ies))?|trespass\w*|intru\w+",
     "zone_entry"),
    (r"(?:zone\s+)?entr(?:y|ies)|enter(?:s|ed|ing)?|went\s+into|go(?:es|ing)?\s+into",
     "zone_entry"),
    (r"loiter\w*|(?:stay\w*|stood|remain\w*)\s+(?:too\s+long|longer)|long\s+stays?", "loitering"),
    (r"(?:boundary|line)?\s*cross(?:es|ed|ings?)?(?:\s+(?:a|the)\s+(?:line|boundary))?",
     "boundary_crossing"),
    (r"(?:possible\s+)?fall(?:s|en|ing)?|fell(?:\s+down)?", "fall"),
    (r"running|runs?|ran", "running"),
    (r"sudden\s+movements?", "sudden_movement"),
    (r"no\s+movements?|inactiv\w+|not\s+moving|did\s+not\s+move|motionless", "inactivity"),
    (r"unattended(?:\s+(?:items?|objects?))?|left\s+behind|abandoned", "unattended_item"),
    (r"(?:items?|objects?)\s+(?:removed|taken|missing)|removed\s+(?:items?|objects?)",
     "item_removed"),
    (r"unusual(?:\s+movements?)?|anomal\w+|abnormal(?:\s+movements?)?", "anomaly"),
    (r"(?:went\s+|go\s+|was\s+|were\s+)?(?:offline|disconnected|unreachable)", "camera_offline"),
]  # fmt: skip
STATUSES: list[tuple[str, tuple[str, ...]]] = [
    (r"unresolved|open|unsolved", ("new", "acknowledged", "investigating")),
    (r"under\s+investigation|investigat(?:ed|ing)", ("investigating",)),
    (r"acknowledged", ("acknowledged",)),
    (r"false\s+(?:positives?|alarms?)", ("false_positive",)),
    (r"resolved|closed", ("resolved",)),
    (r"new(?=\s+(?:incidents?|alerts?))", ("new",)),
]
OBJECTS: list[tuple[str, tuple[str, ...]]] = [
    (r"persons?|people|humans?|pedestrians?", ("person",)),
    (r"vehicles?", ("bicycle", "car", "motorcycle", "bus", "truck")),
    (r"bags?|luggage", ("backpack", "handbag", "suitcase")),
    (r"bikes?|bicycles?", ("bicycle",)),
    (r"motor(?:cycles?|bikes?)", ("motorcycle",)),
    *[(rf"{name}(?:e?s)?", (name,)) for name in (
        "car", "bus", "truck", "backpack", "handbag", "suitcase", "laptop", "phone")],
]  # fmt: skip
SEVERITY = r"(critical|high|medium|low|informational)"
LEVEL_WORDS = r"(?:severity|priority|incidents?|events?|alerts?|level)"
STOP = frozenset(
    """a about again all also an and any are as associated at available be been by camera cameras
    captured case cases contain containing did display do does each event events every find
    for from anybody anyone somebody someone get give had happen happened has have her him
    his i in incident incidents inside into involving is it its list me much near of off on
    or our please record recorded recording recordings related report reported saw see seen
    search show some something that the their them then there these they this those through
    time times to took was were what when where which who with within you alert alerts zone
    zones area areas evidence video videos footage entire day days ever how many moved move
    moving went go goes got""".split()  # noqa: SIM905
)
CLOCK = r"(?:(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.|o'?clock)?|(noon|midnight))"


@dataclass
class Vocabulary:
    cameras: dict[str, uuid.UUID]
    rules: list[str]


@dataclass
class Parsed:
    filters: dict[str, Any] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


class _Reader:
    """The question, from which each understood part is taken away."""

    def __init__(self, text: str) -> None:
        self.rest = " " + re.sub(r"[?!,;“”\"]|\.(?=\s|$)", " ", text) + " "

    def take(self, pattern: str) -> re.Match[str] | None:
        match = re.search(rf"(?<![\w-])(?:{pattern})(?![\w-])", self.rest, re.IGNORECASE)
        if match:
            self.rest = f"{self.rest[: match.start()]} \u00a6 {self.rest[match.end() :]}"
        return match


def parse(text: str, now: datetime, known: Vocabulary) -> Parsed:
    """`now` is local time with its timezone."""
    reader, result = _Reader(text), Parsed()
    filters = result.filters
    if re.search(r"\bincidents?\b|\bcases?\b", text, re.IGNORECASE):
        filters["target"] = "incidents"
    elif re.search(r"\b(?:which|show|list|find|what|all)\s+(?:the\s+)?cameras\b", text, re.I):
        filters["target"] = "cameras"
    _names(reader, known, result)
    _times(reader, now, filters)
    for pattern, kind in TYPES:
        if reader.take(pattern):
            _add(filters, "event_types", kind)
    for pattern, statuses in STATUSES:
        if reader.take(pattern):
            _add(filters, "statuses", *statuses)
            if filters.get("target", "events") == "events":
                filters["target"] = "incidents"  # Only incidents have a status.
    while match := reader.take(
        rf"{SEVERITY}(?=[\s-]+{LEVEL_WORDS})(?:[\s-]+(?:severity|priority))?"
    ):
        _add(filters, "severities", match[1].lower())
    if reader.take("critical"):
        _add(filters, "severities", "critical")
    _evidence(reader, filters)
    if match := reader.take(r"(?:person|object|track|number)\s+(?:number\s+)?(\d{1,9})"):
        filters["track_number"] = int(match[1])
        if match[0].lower().startswith("person"):
            _add(filters, "objects", "person")
    for pattern, classes in OBJECTS:
        if reader.take(pattern):
            _add(filters, "objects", *classes)
    _places(reader, known, result)
    words = [w for w in re.findall(r"[^\W_][\w'-]*", reader.rest) if w.lower() not in STOP]
    if words:
        filters["words"] = [w.lower() for w in dict.fromkeys(words)][:10]
    return result


def _add(filters: dict[str, Any], key: str, *values: Any) -> None:
    current = filters.setdefault(key, [])
    current += [v for v in values if v not in current]


def _names(reader: _Reader, known: Vocabulary, result: Parsed) -> None:
    """Full names of cameras and rules, longest first."""
    names = [(n, "camera") for n in known.cameras] + [(n, "rule") for n in known.rules]
    for name, kind in sorted(names, key=lambda n: (-len(n[0]), n[1], n[0])):
        if name.lower() in STOP or name.isdigit():
            continue
        pattern = r"\s+".join(re.escape(part) for part in name.split())
        # "camera" before the name of a camera belongs to it.
        lead = r"(?:cameras?\s+)?" if kind == "camera" else r"(?:(?:zone|area|boundary)\s+)?"
        if reader.take(lead + pattern):
            if kind == "camera":
                _add(result.filters, "camera_ids", known.cameras[name])
            else:
                _add(result.filters, "rule_names", name)
    if match := reader.take(r"camera\s+((?:number\s+)?\d+|[A-Z][\w-]*)"):
        # Case matters here: "camera Gate" names one, "camera with" does not.
        if match[1][0].isdigit() or match[1][0].isupper():
            result.problems.append(_unknown("camera", match[1], list(known.cameras)))
        else:
            reader.rest += f" {match[1]} "


def _unknown(kind: str, name: str, names: list[str]) -> str:
    text = f"No {kind} is called “{name}”."
    if names:
        shown = ", ".join(sorted(names)[:8])
        text += f" Known: {shown}{' and more' if len(names) > 8 else ''}."
    return text


def _places(reader: _Reader, known: Vocabulary, result: Parsed) -> None:
    """Similar names after words like "in", such as "laboratory" for a zone called Lab."""
    pattern = r"(?:in|into|inside|at|near|from|the|of|through)\s+(?:the\s+)?([^\W\d_][\w'-]+)"
    named = result.filters.get("rule_names") or result.filters.get("camera_ids")
    for match in list(re.finditer(pattern, reader.rest.replace("\u00a6", " "), re.IGNORECASE)):
        word = match[1]
        if word.lower() in STOP:
            continue
        rules = [n for n in known.rules if _alike(word, n)]
        cameras = [n for n in known.cameras if _alike(word, n)]
        if rules:
            _add(result.filters, "rule_names", *rules)
        elif cameras:
            _add(result.filters, "camera_ids", *(known.cameras[n] for n in cameras))
        elif named or result.filters.get("target") == "incidents":
            continue  # Stays as a word, because a description may mention it.
        else:
            result.problems.append(_unknown("zone or camera", word, [*known.rules, *known.cameras]))
        reader.take(re.escape(word))


def _alike(word: str, name: str) -> bool:
    word = word.lower()
    parts = [p for p in re.findall(r"\w+", name.lower()) if p not in STOP and len(p) > 2]
    return any(
        word == p
        or (min(len(word), len(p)) >= 3 and (word.startswith(p) or p.startswith(word)))
        # Irregular forms, such as shelf and shelves.
        or len(commonprefix([word, p])) >= max(4, 0.75 * min(len(word), len(p)))  # noqa: RUF071
        or SequenceMatcher(None, word, p).ratio() >= 0.85
        for p in parts
    )


def _evidence(reader: _Reader, filters: dict[str, Any]) -> None:
    lead = r"(?:available|recorded|existing|any)?\s*"
    if reader.take(r"(?:without|no|missing)\s+(?:any\s+)?(?:video\s+)?(?:evidence|clips?|videos?)"):
        filters["evidence"] = "missing"
    elif reader.take(
        rf"(?:with|have|has|having)\s+{lead}(?:video(?:\s+evidence|s)?|clips?|footage)"
    ):
        filters["evidence"] = "clip"
    elif reader.take(rf"(?:with|have|has|having)\s+{lead}(?:snapshots?|pictures?|images?|photos?)"):
        filters["evidence"] = "snapshot"
    elif reader.take(rf"(?:with|have|has|having)\s+{lead}evidence"):
        filters["evidence"] = "any"


# Dates and times


def _midnight(day: datetime) -> datetime:
    return day.replace(hour=0, minute=0, second=0, microsecond=0)


def _times(reader: _Reader, now: datetime, filters: dict[str, Any]) -> None:
    today = _midnight(now)
    if match := reader.take(
        r"(?:in\s+|within\s+|during\s+|over\s+)?(?:the\s+)?(?:last|past)\s+(\d{1,4}\s+)?"
        r"(minute|hour|day|week|month)s?"
    ):
        _last(match, now, filters)
        return _hours(reader, filters, None)
    day = _day(reader, today)
    if reader.take(r"last\s+night|overnight"):
        filters["since"] = _at(today - timedelta(days=1), time(20))
        filters["until"] = min(_at(today, time(8)), now)
        return None
    if day is None and reader.take(r"tonight"):
        filters["since"] = _at(today, time(18))
        filters["until"] = _at(today + timedelta(days=1), time(6))
        return None
    if day is None:
        if reader.take(r"this\s+week"):
            filters["since"] = today - timedelta(days=now.weekday())
        elif reader.take(r"this\s+month"):
            filters["since"] = today.replace(day=1)
        elif reader.take(r"(?:(?:on|at)\s+)?(?:the\s+)?weekends?"):
            filters["weekdays"] = [5, 6]
        elif match := reader.take(rf"(?:on\s+)?({'|'.join(DAYS)})s"):
            filters["weekdays"] = [DAYS.index(match[1].lower())]
    elif day[1] == "since":
        filters["since"] = day[0]
    elif day[1] == "before":
        filters["until"] = day[0]
    return _hours(reader, filters, day[0] if day and day[1] == "on" else None)


def _last(match: re.Match[str], now: datetime, filters: dict[str, Any]) -> None:
    unit = match[2].lower()
    if match[1] is None and unit in ("week", "month"):  # The whole week or month before this one.
        if unit == "week":
            until = _midnight(now) - timedelta(days=now.weekday())
            filters["since"], filters["until"] = until - timedelta(days=7), until
        else:
            until = _midnight(now).replace(day=1)
            filters["since"], filters["until"] = (until - timedelta(days=1)).replace(day=1), until
        return
    number = int(match[1] or 1)
    size = {"minute": 1, "hour": 60, "day": 1440, "week": 10_080, "month": 43_200}[unit]
    filters["since"] = now - timedelta(minutes=min(number * size, 5_256_000))


def _day(reader: _Reader, today: datetime) -> tuple[datetime, str] | None:
    lead = r"(?:(on|since|before|after|from|until)\s+)?"
    months = "|".join(rf"{m}|{m[:3]}" for m in MONTHS)
    forms = (
        r"(today|yesterday)",
        rf"(?:last\s+)?({'|'.join(DAYS)})",
        r"(\d{4}-\d{1,2}-\d{1,2})",
        r"(\d{1,2}[./]\d{1,2}[./]\d{4})",
        rf"((?:the\s+)?\d{{1,2}}(?:st|nd|rd|th)?(?:\s+of)?\s+(?:{months})(?:\s+\d{{4}})?)",
        rf"((?:{months})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:\s+\d{{4}})?)",
    )
    for form in forms:
        before = reader.rest
        match = reader.take(lead + form)
        if match is None:
            continue
        found = _date(match[2].lower(), today)
        if found is None:
            reader.rest = before
            continue
        word = (match[1] or "on").lower()
        if word == "after":
            return found + timedelta(days=1), "since"
        return found, {"from": "since", "until": "before"}.get(word, word)
    return None


def _date(text: str, today: datetime) -> datetime | None:
    if text == "today":
        return today
    if text == "yesterday":
        return _midnight(today - timedelta(days=1))
    if text in DAYS:
        back = (today.weekday() - DAYS.index(text)) % 7 or 7
        return _midnight(today - timedelta(days=back))
    numbers = [int(n) for n in re.findall(r"\d+", text)]
    month = next((i for i, m in enumerate(MONTHS, 1) if re.search(rf"\b{m[:3]}", text)), None)
    try:
        if month:
            year = numbers[1] if len(numbers) > 1 else today.year
            found = today.replace(year=year, month=month, day=numbers[0])
            # Without a year, the last one that is not in the future.
            return found if len(numbers) > 1 or found <= today else found.replace(year=year - 1)
        if "-" in text:
            return today.replace(year=numbers[0], month=numbers[1], day=numbers[2])
        return today.replace(year=numbers[2], month=numbers[1], day=numbers[0])
    except ValueError:
        return None


def _clock(groups: tuple[str | None, ...], *, bare: bool = False) -> time | None:
    hour, minute, half, word = groups
    if word:
        return time(12 if word.lower() == "noon" else 0)
    if hour is None or not (bare or minute or half):
        return None
    value, half = int(hour), (half or "").lower().replace(".", "")
    if half in ("am", "pm"):
        if not 1 <= value <= 12:
            return None
        value = value % 12 + (12 if half == "pm" else 0)
    return time(value, int(minute or 0)) if value < 24 and int(minute or 0) < 60 else None


def _hours(reader: _Reader, filters: dict[str, Any], day: datetime | None) -> None:
    start = end = None
    before = reader.rest
    if match := reader.take(rf"(?:between|from)\s+{CLOCK}\s+(?:and|to|until|till)\s+{CLOCK}"):
        start, end = _clock(match.groups()[:4], bare=True), _clock(match.groups()[4:], bare=True)
    elif match := reader.take(rf"(?:after|since|from|later\s+than)\s+{CLOCK}"):
        start = _clock(match.groups())
        # "After 10 PM" means the night, not just the two hours until midnight.
        end = (time(6) if start.hour >= 18 else time(0)) if start else None
    elif match := reader.take(rf"(?:before|until|till|earlier\s+than)\s+{CLOCK}"):
        start, end = time(0), _clock(match.groups())
    elif reader.take(r"(?:in\s+the\s+|this\s+)?mornings?"):
        start, end = time(6), time(12)
    elif reader.take(r"(?:in\s+the\s+|this\s+)?afternoons?"):
        start, end = time(12), time(18)
    elif reader.take(r"(?:in\s+the\s+|this\s+)?evenings?"):
        start, end = time(18), time(22)
    elif reader.take(r"(?:at\s+|during\s+the\s+|in\s+the\s+)?nights?"):
        start, end = time(22), time(6)
    if start is None or end is None or start == end:
        reader.rest = before if start is None or end is None else reader.rest
        if day is not None:
            filters["since"], filters["until"] = day, _midnight(day + timedelta(days=1))
        return
    if day is None:
        filters["hours"] = (f"{start:%H:%M}", f"{end:%H:%M}")
        return
    later = day if end > start else _midnight(day + timedelta(days=1))
    filters["since"], filters["until"] = _at(day, start), _at(later, end)


def _at(day: datetime, clock: time) -> datetime:
    return day.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
