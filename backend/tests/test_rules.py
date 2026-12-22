"""Rules are pure functions, so these tests need no camera, model or database."""

import uuid
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.rules.engine import Boundary, CameraRules, Ended, Finding, Zone
from app.rules.explain import limitations, summary
from app.rules.geometry import area, contains, crosses_itself, segments_cross
from app.rules.schedule import Schedule, Window

SQUARE = ((0.4, 0.4), (0.8, 0.4), (0.8, 0.9), (0.4, 0.9))
PERSON = frozenset({"person"})
START = 1_798_000_000.0


def zone(**fields):
    base = {"id": uuid.uuid4(), "name": "Lab", "classes": PERSON, "severity": "high"}
    return Zone(**base | {"polygon": SQUARE} | fields)


def line(**fields):
    base = {"id": uuid.uuid4(), "name": "Gate", "classes": PERSON, "severity": "low"}
    return Boundary(**base | {"line": ((0.5, 0.2), (0.5, 0.8))} | fields)


def at(x, y, number=1, *, name="person", lost=False, confidence=0.9):
    box = [x - 0.03, y - 0.3, x + 0.03, y]
    return {
        "number": number,
        "class_name": name,
        "confidence": confidence,
        "box": box,
        "lost": lost,
    }


class Scene:
    """Feeds positions at a frame rate and collects what the rules say."""

    def __init__(self, *rules, fps=10):
        self.rules = CameraRules()
        self.ended = []
        self.found = []
        self.now, self.step = START, 1 / fps
        self.use(*rules)

    def use(self, *rules):
        zones = [r for r in rules if isinstance(r, Zone)]
        self.ended += self.rules.configure(zones, [r for r in rules if isinstance(r, Boundary)])

    def show(self, *tracks, seconds=1.0, session="a"):
        for _ in range(max(1, round(seconds / self.step))):
            for item in self.rules.observe(session, self.now, list(tracks)):
                (self.ended if isinstance(item, Ended) else self.found).append(item)
            self.now += self.step

    def walk(self, start, end, seconds, number=1):
        steps = max(1, round(seconds / self.step))
        for i in range(steps + 1):
            x = start[0] + (end[0] - start[0]) * i / steps
            y = start[1] + (end[1] - start[1]) * i / steps
            self.show(at(x, y, number), seconds=0)

    @property
    def types(self):
        return [f.type for f in self.found]


# Geometry


def test_points_in_polygons():
    assert contains(SQUARE, (0.5, 0.5))
    assert contains(SQUARE, (0.4, 0.6)) and contains(SQUARE, (0.6, 0.9))  # On the outline.
    assert not contains(SQUARE, (0.39, 0.5)) and not contains(SQUARE, (0.5, 0.91))
    hook = ((0, 0), (1, 0), (1, 1), (0.8, 1), (0.8, 0.2), (0.2, 0.2), (0.2, 1), (0, 1))
    assert contains(hook, (0.1, 0.8)) and contains(hook, (0.9, 0.8))
    assert not contains(hook, (0.5, 0.8))
    assert area(SQUARE) == pytest.approx(0.2)


def test_polygons_that_cross_themselves():
    assert crosses_itself(((0, 0), (1, 1), (1, 0), (0, 1)))
    assert not crosses_itself(SQUARE) and not crosses_itself(SQUARE[:3])
    assert segments_cross((0, 0), (1, 1), (0, 1), (1, 0))
    assert not segments_cross((0, 0), (0.4, 0.4), (0, 1), (1, 0))


# Zone entry


@pytest.mark.parametrize("fps", [2, 5, 10, 30])
def test_entering_is_reported_once_and_leaving_ends_it(fps):
    scene = Scene(zone(), fps=fps)
    scene.show(at(0.2, 0.6), seconds=2)
    entered = scene.now
    scene.show(at(0.6, 0.6), seconds=10)
    (found,) = scene.found
    assert found.type == "zone_entry" and found.occurred_at == pytest.approx(entered)
    assert 0.3 <= found.detected_at - found.occurred_at <= max(0.5, 1 / fps) + 0.11
    assert summary(found) == "Person 1 moved from outside to inside the restricted zone “Lab”."
    left = scene.now
    scene.show(at(0.2, 0.6), seconds=2)
    assert scene.ended == [Ended((found.id,), pytest.approx(left), "left")]
    scene.show(at(0.6, 0.6), seconds=2)
    assert scene.types == ["zone_entry"] * 2  # Coming back is a new entry.


def test_jitter_at_the_edge_is_not_an_entry():
    scene = Scene(zone())
    for _ in range(40):
        scene.show(at(0.41, 0.6), seconds=0)
        scene.show(at(0.39, 0.6), seconds=0)
    assert not scene.found
    scene.show(at(0.5, 0.6), seconds=1)
    for _ in range(40):
        scene.show(at(0.39, 0.6), seconds=0)
        scene.show(at(0.41, 0.6), seconds=0)
    assert scene.types == ["zone_entry"] and not scene.ended


def test_only_the_feet_count():
    scene = Scene(zone())
    scene.show(at(0.6, 0.95))  # The body overlaps the zone, but the person stands in front of it.
    assert not scene.found


def test_other_objects_and_hidden_ones_are_ignored():
    scene = Scene(zone())
    scene.show(at(0.6, 0.6, name="car"), at(0.6, 0.6, 2, lost=True))
    assert not scene.found


def test_starting_inside_is_said_plainly():
    scene = Scene(zone())
    scene.show(at(0.6, 0.995, confidence=0.45), at(0.6, 0.6, 2))
    (found,) = scene.found
    assert "already inside" in summary(found) and "way in was not seen" in limitations(found)[0]


def test_several_people_are_separate():
    scene = Scene(zone())
    scene.show(at(0.2, 0.6, 1), at(0.3, 0.6, 2))
    scene.show(at(0.5, 0.6, 1), at(0.7, 0.6, 2))
    assert sorted(f.track_number for f in scene.found) == [1, 2]


def test_a_monitored_zone_reports_only_loitering():
    scene = Scene(zone(restricted=False, dwell_seconds=5))
    scene.show(at(0.6, 0.6), seconds=4.5)
    assert not scene.found
    scene.show(at(0.6, 0.6), seconds=10)
    assert scene.types == ["loitering"]
    assert scene.found[0].details["dwell_seconds"] == pytest.approx(5, abs=0.2)
    assert "stayed in the zone “Lab” for 5 seconds" in summary(scene.found[0])


# Interruptions


def test_a_new_number_nearby_continues_the_stay():
    scene = Scene(zone(dwell_seconds=20))
    scene.show(at(0.2, 0.6))
    scene.show(at(0.6, 0.6), seconds=10)
    scene.show(at(0.6, 0.6, lost=True), seconds=2)
    scene.show(seconds=1)
    scene.show(at(0.62, 0.61, 2), seconds=10)
    assert scene.types == ["zone_entry", "loitering"] and not scene.ended
    loitering = scene.found[1]
    assert loitering.details["earlier_numbers"] == [1]
    assert loitering.details["dwell_seconds"] == pytest.approx(20, abs=0.3)
    assert "assumed to be the same" in " ".join(limitations(loitering))


@pytest.mark.parametrize(("x", "gap"), [(0.78, 1), (0.6, 6)])
def test_far_away_or_much_later_is_someone_else(x, gap):
    scene = Scene(zone())
    scene.show(at(0.45, 0.6), seconds=2)
    scene.show(seconds=gap)
    scene.show(at(x, 0.6, 2), seconds=6)
    assert scene.types == ["zone_entry"] * 2
    assert [e.reason for e in scene.ended] == ["lost"]


def test_someone_seen_outside_never_takes_over_a_stay():
    scene = Scene(zone())
    scene.show(at(0.42, 0.6), at(0.35, 0.6, 2), seconds=2)
    scene.show(at(0.35, 0.6, 2), seconds=0.5)
    scene.show(at(0.42, 0.6, 2), seconds=1)
    assert [f.track_number for f in scene.found] == [1, 2]


def test_stopping_the_camera_or_changing_the_zone_ends_stays():
    first = zone()
    scene = Scene(first)
    scene.show(at(0.6, 0.6))
    renamed = zone(id=first.id, name="New name", severity="low")
    scene.use(renamed)
    scene.show(at(0.6, 0.6))
    assert scene.types == ["zone_entry"] and not scene.ended  # Only the shape matters.
    scene.use(zone(id=first.id, polygon=SQUARE[:3]))
    assert [e.reason for e in scene.ended] == ["rule_changed"]
    scene.show(at(0.7, 0.5))
    assert [e.reason for e in scene.rules.stop()] == ["camera_stopped"]
    assert scene.rules.stop() == []


# Boundaries


@pytest.mark.parametrize(
    ("direction", "way", "expected"),
    [("both", 1, 1), ("both", -1, 1), ("backward", 1, 1), ("backward", -1, 0), ("forward", -1, 1)],
)
def test_crossing_direction(direction, way, expected):
    scene = Scene(line(direction=direction))
    scene.walk((0.5 - 0.2 * way, 0.5), (0.5 + 0.2 * way, 0.5), 2)
    assert len(scene.found) == expected
    if expected:
        assert scene.found[0].details["direction"] == ("backward" if way == 1 else "forward")
        assert ("prohibited direction" in summary(scene.found[0])) == (direction != "both")


def test_walking_around_the_end_is_not_a_crossing():
    scene = Scene(line())
    scene.walk((0.3, 0.9), (0.7, 0.9), 2)
    assert not scene.found
    scene.walk((0.7, 0.9), (0.7, 0.5), 1)
    scene.walk((0.7, 0.5), (0.3, 0.5), 1)
    assert scene.types == ["boundary_crossing"]


def test_standing_on_the_line_or_pacing_over_it_is_not_repeated():
    scene = Scene(line())
    for _ in range(30):
        scene.show(at(0.495, 0.5), seconds=0)
        scene.show(at(0.505, 0.5), seconds=0)
    assert not scene.found
    scene = Scene(line())
    for _ in range(4):
        scene.walk((0.4, 0.5), (0.6, 0.5), 0.5)
        scene.walk((0.6, 0.5), (0.4, 0.5), 0.5)
    assert len(scene.found) == 2  # One in each direction within the pause.


def test_a_slow_and_a_fast_walker_both_cross():
    for seconds in (0.2, 20):
        scene = Scene(line())
        scene.walk((0.3, 0.5), (0.7, 0.5), seconds)
        assert len(scene.found) == 1, seconds
        path = scene.found[0].details["path"]
        assert path[-1][0] == 0 and path[0][1] < 0.5 < path[-1][1]


# Schedules

KOLKATA = "Asia/Kolkata"
WEEKDAYS = frozenset(range(5))
NIGHT = Window(WEEKDAYS, time(22), time(6))


def stamp(day, clock, zone=KOLKATA):
    return datetime.combine(
        date.fromisoformat(day), time.fromisoformat(clock), ZoneInfo(zone)
    ).timestamp()


@pytest.mark.parametrize(
    ("day", "clock", "active"),
    [
        ("2026-12-21", "21:59", False),  # Monday
        ("2026-12-21", "22:00", True),
        ("2026-12-22", "05:59", True),
        ("2026-12-22", "06:00", False),
        ("2026-12-21", "03:00", False),  # Sunday night is not included.
        ("2026-12-26", "03:00", True),  # Friday night runs into Saturday.
        ("2026-12-26", "23:00", False),
    ],
)
def test_overnight_windows(day, clock, active):
    assert Schedule("Night", KOLKATA, (NIGHT,)).is_active(stamp(day, clock)) is active


def test_holidays_and_whole_days():
    schedule = Schedule(
        "Night", KOLKATA, (NIGHT,), ((date(2026, 12, 25), True), (date(2026, 12, 23), False))
    )
    assert schedule.is_active(stamp("2026-12-25", "12:00"))
    assert not schedule.is_active(stamp("2026-12-23", "23:00"))
    assert not schedule.is_active(stamp("2026-12-24", "02:00"))  # Would start on the 23rd.
    assert schedule.is_active(stamp("2026-12-23", "02:00"))  # Started on the 22nd.
    weekend = Schedule("Weekend", KOLKATA, (Window(frozenset({5, 6}), time(0), time(0)),))
    assert weekend.is_active(stamp("2026-12-26", "00:00"))
    assert weekend.is_active(stamp("2026-12-27", "23:59"))
    assert not weekend.is_active(stamp("2026-12-28", "00:00"))


def test_the_timezone_decides():
    noon = Window(frozenset(range(7)), time(12), time(13))
    moment = stamp("2026-07-01", "12:30", "Europe/Berlin")
    assert Schedule("Lunch", "Europe/Berlin", (noon,)).is_active(moment)
    assert not Schedule("Lunch", "UTC", (noon,)).is_active(moment)


def evening(minutes_from_start):
    begins = datetime.fromtimestamp(START + 60 * minutes_from_start, ZoneInfo("UTC")).time()
    return Schedule("Closed", "UTC", (Window(frozenset(range(7)), begins, time(0)),))


def test_rules_rest_outside_their_hours_and_catch_people_who_stay():
    scene = Scene(zone(schedule=evening(1), dwell_seconds=30), line(schedule=evening(1)))
    scene.show(at(0.2, 0.6))
    scene.walk((0.2, 0.6), (0.7, 0.6), 2)  # Crosses the line and enters while it is allowed.
    scene.show(at(0.7, 0.6), seconds=50)
    assert not scene.found
    scene.show(at(0.7, 0.6), seconds=20)
    (entry,) = scene.found
    assert entry.occurred_at == pytest.approx(START + 60, abs=1.1)
    assert summary(entry) == "Person 1 was inside the restricted zone “Lab” when “Closed” began."
    scene.show(at(0.7, 0.6), seconds=20)
    assert scene.types == ["zone_entry", "loitering"]
    assert scene.found[1].details["dwell_seconds"] == pytest.approx(30, abs=0.2)
    scene.walk((0.7, 0.6), (0.2, 0.6), 2)
    assert scene.types[-1] == "boundary_crossing"
    assert summary(scene.found[-1]).endswith("“Closed” was active.")


def test_findings_describe_themselves():
    scene = Scene(zone())
    scene.show(at(0.2, 0.6))
    scene.show(at(0.6, 0.6))
    (found,) = scene.found
    assert isinstance(found, Finding)
    assert found.details["shape"] == [list(p) for p in SQUARE]
    assert found.details["point"] == [0.6, 0.6] and found.details["schedule"] is None
    assert (found.session_id, found.class_name, found.rule.severity) == ("a", "person", "high")
