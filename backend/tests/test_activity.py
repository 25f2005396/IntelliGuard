"""What people do and what happens to items, from positions and joints over time."""

import uuid

import pytest

from app.rules.activity import ActivityRecognizer
from app.rules.behaviour import ActivityRule, ActivityRules
from app.rules.engine import Ended, Finding
from app.rules.items import ItemTracker

SIZE = [1280, 720]
HEIGHT = 0.3  # Of the picture, so 216 pixels.


def person(x=0.5, feet=0.8, number=1, lying=False, joints=True, width=0.05, height=HEIGHT):
    """Standing upright, or lying on the floor with the head to the right."""
    if lying:
        box = [x - 0.08, feet - 0.08, x + 0.08, feet]
        shoulders, hips, knees = (x + 0.05, feet - 0.04), (x, feet - 0.04), (x - 0.04, feet - 0.04)
    else:
        box = [x - width / 2, feet - height, x + width / 2, feet]
        shoulders, hips, knees = ((x, feet - height * f) for f in (0.8, 0.5, 0.25))
    pose = [[x, feet - height / 2, 0.0] for _ in range(17)]
    for pair, point in (((5, 6), shoulders), ((11, 12), hips), ((13, 14), knees)):
        for i in pair:
            pose[i] = [*point, 0.9]
    track = {"number": number, "class_name": "person", "confidence": 0.9, "box": box}
    return track | {"lost": False} | ({"pose": pose} if joints else {})


def thing(x=0.6, feet=0.8, number=50, name="backpack"):
    box = [x - 0.02, feet - 0.06, x + 0.02, feet]
    return {"number": number, "class_name": name, "confidence": 0.8, "box": box, "lost": False}


class Scene:
    def __init__(self, *rules):
        self.recognizer, self.items = ActivityRecognizer(), ItemTracker()
        self.rules, self.now, self.results = ActivityRules(), 1000.0, []
        self.rules.configure(list(rules))
        self.last = []

    def play(self, seconds, *makers):
        """Each maker is a track, or a function from seconds to a track."""
        for step in range(round(seconds * 10)):
            made = [m(step / 10) if callable(m) else dict(m) for m in makers]
            self.last = [t for t in made if t]
            self.recognizer.annotate("s", self.now, self.last, SIZE)
            self.items.observe("s", self.now, self.last, SIZE)
            self.results += self.rules.observe("s", self.now, self.last, self.items)
            self.now += 0.1
        return self

    @property
    def doing(self):
        return self.last[0]["activity"]["name"]

    @property
    def found(self):
        return [r for r in self.results if isinstance(r, Finding)]

    @property
    def ended(self):
        return [r for r in self.results if isinstance(r, Ended)]


def rule(kind, seconds=0.0, classes=("person",), **fields):
    values = {"severity": "high", "schedule": None, "kind": kind, "seconds": seconds}
    return ActivityRule(
        **{"id": uuid.uuid4(), "name": kind, "classes": frozenset(classes)} | values | fields
    )


def moving(heights_per_second, start=0.1, **options):
    pixels = heights_per_second * HEIGHT * SIZE[1]
    return lambda t: person(start + t * pixels / SIZE[0], **options)


@pytest.mark.parametrize(
    ("track", "name"),
    [
        (person(), "standing"),
        (moving(0.7), "walking"),
        (moving(0.7, joints=False), "walking"),
        (moving(2.2), "running"),
        (person(lying=True), "lying"),
    ],
)
def test_activities_are_told_apart(track, name):
    assert Scene().play(2.5, track).doing == name


def test_one_odd_picture_changes_nothing():
    scene = Scene(rule("fall")).play(2, person())
    scene.play(0.1, person(lying=True)).play(0.1, person())
    assert scene.doing == "standing"
    assert scene.play(2, person()).found == []


def fall(t):
    """Upright, on the floor after half a second, then still."""
    return person() if t < 0.2 else person(0.55, lying=True)


@pytest.mark.parametrize("joints", [True, False])
def test_a_fall_is_reported_once_and_ends_when_the_person_gets_up(joints):
    def falling(t):
        track = fall(t)
        return track if joints else {k: v for k, v in track.items() if k != "pose"}

    scene = Scene(rule("fall")).play(2, person()).play(5, falling)
    (finding,) = scene.found
    assert finding.type == "fall" and finding.details["certainty"] > 0.5
    # The moment of the fall, not the moment it was confirmed.
    assert finding.occurred_at == pytest.approx(1002.2, abs=0.3)
    assert scene.ended == []
    scene.play(5, person())
    assert [e.reason for e in scene.ended] == ["over"]


def test_lying_down_slowly_or_from_the_start_is_no_fall():
    def slowly(t):
        share = min(t / 4, 1)
        return person(lying=True) if share == 1 else person(height=HEIGHT * (1 - 0.6 * share))

    assert Scene(rule("fall")).play(2, person()).play(8, slowly).found == []
    assert Scene(rule("fall")).play(5, person(lying=True)).found == []


def test_a_rule_can_ask_for_a_clearer_fall():
    scene = Scene(rule("fall", min_confidence=1.01)).play(2, person()).play(4, fall)
    assert scene.found == []


def test_running_must_last():
    assert Scene(rule("running", 3)).play(2.5, moving(2.2, start=0.05)).found == []
    (finding,) = Scene(rule("running", 1)).play(3, moving(2.2, start=0.05)).found
    assert finding.details["speed"] > 1.35


def test_staying_still_is_reported_after_the_time_limit():
    scene = Scene(rule("inactivity", 10)).play(9, person())
    assert scene.found == []
    assert len(scene.play(20, person()).found) == 1
    scene.play(5, moving(0.7, start=0.5))
    assert len(scene.ended) == 1


BAG = ("backpack",)


def test_an_item_left_alone_names_who_was_with_it():
    scene = Scene(rule("unattended_item", 10, BAG)).play(3, thing(), person(0.6))
    assert scene.last[0]["with_person"] == 1
    scene.play(3, thing(), moving(1, start=0.62)).play(6, thing())
    assert scene.found == []
    scene.play(5, thing())
    (finding,) = scene.found
    assert finding.track_number == 50 and finding.details["owner"] == 1
    # Someone comes back to it.
    scene.play(4, thing(), person(0.6))
    assert len(scene.ended) == 1


def test_a_new_track_number_does_not_restart_the_time():
    scene = Scene(rule("unattended_item", 10, BAG)).play(6, thing()).play(1)
    scene.play(6, thing(number=77))
    assert len(scene.found) == 1


def test_a_removed_item_is_reported_but_a_hidden_one_is_not():
    in_front = person(0.6, width=0.12)
    hidden = Scene(rule("item_removed", 3, BAG)).play(8, thing()).play(10, in_front)
    assert hidden.play(3, thing()).found == []
    scene = Scene(rule("item_removed", 3, BAG)).play(8, thing()).play(1, in_front)
    scene.play(6, moving(1, start=0.62))
    (finding,) = scene.found
    assert finding.type == "item_removed"


def test_rules_apply_only_to_their_own_items():
    scene = Scene(rule("unattended_item", 5, ("laptop",))).play(10, thing())
    assert scene.found == []


def test_changing_or_stopping_rules_ends_what_is_open():
    first = rule("inactivity", 2)
    scene = Scene(first).play(5, person())
    assert scene.rules.configure([first]) == []
    (ended,) = scene.rules.configure([])
    assert ended.reason == "rule_changed"
    scene = Scene(first).play(5, person())
    assert [e.reason for e in scene.rules.stop()] == ["camera_stopped"]
