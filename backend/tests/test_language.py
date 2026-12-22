"""What questions in plain English turn into."""

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.rules.language import Vocabulary, _alike, parse
from app.schemas.search import SearchFilters

ZONE = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 23, 15, 30, tzinfo=ZONE)  # A Wednesday.
GATE, THREE, HALL = (uuid.uuid4() for _ in range(3))
KNOWN = Vocabulary({"Main gate": GATE, "Camera 3": THREE, "Hall": HALL}, ["Lab", "Loading area"])


def ask(text, **expected):
    result = parse(text, NOW, KNOWN)
    assert result.problems == []
    SearchFilters(**result.filters)  # What the parser makes is always a valid query.
    for key in ("since", "until"):
        if key in result.filters:
            result.filters[key] = result.filters[key].strftime("%m-%d %H:%M")
    assert result.filters == expected


# The five examples of the specification.
def test_the_examples_of_the_specification():
    ask(
        "Show people entering the laboratory after 10 PM.",
        event_types=["zone_entry"],
        objects=["person"],
        rule_names=["Lab"],
        hours=("22:00", "06:00"),
    )
    ask(
        "Find all recorded restricted-zone entries yesterday.",
        event_types=["zone_entry"],
        since="12-22 00:00",
        until="12-23 00:00",
    )
    ask("Show cameras that recorded loitering events.", target="cameras", event_types=["loitering"])
    ask("Find incidents associated with Camera 3.", target="incidents", camera_ids=[THREE])
    ask("Show events with available video evidence.", evidence="clip")


@pytest.mark.parametrize(
    ("text", "since", "until"),
    [
        ("events today", "12-23 00:00", "12-24 00:00"),
        ("events on Monday", "12-21 00:00", "12-22 00:00"),
        ("events on Wednesday", "12-16 00:00", "12-17 00:00"),
        ("events last night", "12-22 20:00", "12-23 08:00"),
        ("events last week", "12-14 00:00", "12-21 00:00"),
        ("events last month", "11-01 00:00", "12-01 00:00"),
        ("events this week", "12-21 00:00", None),
        ("events in the last 2 hours", "12-23 13:30", None),
        ("events since yesterday", "12-22 00:00", None),
        ("events after 12 December", "12-13 00:00", None),
        ("events before 2026-12-20", None, "12-20 00:00"),
        ("events on December 12th", "12-12 00:00", "12-13 00:00"),
        ("events on the 5th of December 2026", "12-05 00:00", "12-06 00:00"),
        ("events on 05.12.2026", "12-05 00:00", "12-06 00:00"),
        ("events yesterday after 10 pm", "12-22 22:00", "12-23 06:00"),
        ("events yesterday between 9 and 17", "12-22 09:00", "12-22 17:00"),
        ("events yesterday morning", "12-22 06:00", "12-22 12:00"),
        ("events yesterday before 8:30", "12-22 00:00", "12-22 08:30"),
    ],
)
def test_dates(text, since, until):
    ask(text, **{k: v for k, v in (("since", since), ("until", until)) if v})


@pytest.mark.parametrize(
    ("text", "hours"),
    [
        ("events after 9 am", ("09:00", "00:00")),
        ("events before midnight", None),
        ("events between 10 PM and 5 AM", ("22:00", "05:00")),
        ("events at night", ("22:00", "06:00")),
        ("events in the evening", ("18:00", "22:00")),
        ("events after noon", ("12:00", "00:00")),
    ],
)
def test_times_of_day(text, hours):
    ask(text, **({"hours": hours} if hours else {}))


def test_a_date_without_a_year_is_never_in_the_future():
    assert parse("events on 30 December", NOW, KNOWN).filters["since"].year == 2025


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("open critical incidents", {"target": "incidents", "severities": ["critical"],
         "statuses": ["new", "acknowledged", "investigating"]}),
        ("high priority incidents at the main gate", {"target": "incidents",
         "severities": ["high"], "camera_ids": [GATE]}),
        ("false alarms", {"target": "incidents", "statuses": ["false_positive"]}),
        ("Which cameras went offline?", {"target": "cameras", "event_types": ["camera_offline"]}),
        ("Did anyone fall in the hall?", {"event_types": ["fall"],
         "camera_ids": [HALL]}),
        ("person 7", {"objects": ["person"], "track_number": 7}),
        ("trucks in the loading area on weekends", {"objects": ["truck"], "weekdays": [5, 6],
         "rule_names": ["Loading area"]}),
        ("loitering without evidence", {"event_types": ["loitering"], "evidence": "missing"}),
        ("events with snapshots", {"evidence": "snapshot"}),
        ("bags left behind", {"objects": ["backpack", "handbag", "suitcase"],
         "event_types": ["unattended_item"]}),
        ("unusual movement", {"event_types": ["anomaly"]}),
        ("incidents about unloading at the dock", {"target": "incidents",
         "words": ["unloading", "dock"]}),
        ("incidents about a broken lock", {"target": "incidents", "words": ["broken", "lock"]}),
    ],
)  # fmt: skip
def test_other_filters(text, expected):
    ask(text, **expected)


@pytest.mark.parametrize(
    ("word", "name", "same"),
    [
        ("shelf", "Shelves", True),
        ("laboratory", "Lab", True),
        ("loading", "Loading area", True),
        ("station", "Statue", False),
        ("area", "Loading area", False),
        ("gate", "Garden", False),
    ],
)
def test_similar_names(word, name, same):
    assert _alike(word, name) is same


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("incidents at camera 9", "9"),
        ("events at camera Roof", "Roof"),
        ("people entering the kitchen", "kitchen"),
    ],
)
def test_unknown_places_are_said_and_not_ignored(text, name):
    (problem,) = parse(text, NOW, KNOWN).problems
    assert f"is called “{name}”" in problem and "Hall" in problem


@pytest.mark.parametrize(
    "text", ["'; DROP TABLE incidents; --", "%%%", "\x00\x01", "(((", "🙂 " * 50]
)
def test_nonsense_is_harmless(text):
    result = parse(text, NOW, KNOWN)
    SearchFilters(**result.filters)
    assert set(result.filters) <= {"words", "target"}
