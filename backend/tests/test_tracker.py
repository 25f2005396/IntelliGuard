"""ByteTrack on scenes with a known answer."""

from types import SimpleNamespace

import numpy as np
import pytest

from app.vision.tracker import LOST_AFTER_SECONDS, ByteTracker, Detection, iou


def person(x, y=100, confidence=0.9, name="person", size=(40, 100)):
    w, h = size
    return Detection(np.array([x, y, x + w, y + h], float), confidence, name)


def play(tracker, scene, fps=10):
    """Feed one list of detections per picture. Returns {number: track} for every picture."""
    fields = ("box", "lost", "confidence", "class_name", "first_seen", "last_seen")
    # Copied, because the tracker goes on changing its own objects.
    return [
        {
            t.number: SimpleNamespace(**{name: getattr(t, name) for name in fields})
            for t in tracker.update(found, i / fps)
        }
        for i, found in enumerate(scene)
    ]


def test_iou():
    a = np.array([[0, 0, 10, 10]], float)
    b = np.array([[0, 0, 10, 10], [5, 0, 15, 10], [20, 20, 30, 30], [3, 3, 3, 3]], float)
    assert iou(a, b)[0] == pytest.approx([1, 1 / 3, 0, 0])


@pytest.mark.parametrize("fps", [5, 10, 30])
def test_a_walking_person_keeps_one_number(fps):
    # 120 pixels a second, for three seconds.
    pictures = play(ByteTracker(0.5), [[person(i * 120 / fps)] for i in range(3 * fps)], fps)
    assert pictures[0] == {}  # Seen once is not enough.
    assert all(set(p) == {1} for p in pictures[1:])
    last = pictures[-1][1]
    assert last.first_seen == 0 and last.last_seen == pytest.approx(3 - 1 / fps)
    assert last.box[0] == pytest.approx((3 * fps - 1) * 120 / fps, abs=6)


def test_one_false_detection_makes_no_track_and_uses_no_number():
    scene = [[person(0)], [], [], [person(300)], [person(302)]]
    pictures = play(ByteTracker(0.5), scene)
    assert [set(p) for p in pictures] == [set(), set(), set(), set(), {1}]


def test_people_who_cross_keep_their_numbers():
    left = [person(i * 15, 100) for i in range(41)]
    right = [person(600 - i * 15, 130) for i in range(41)]
    pictures = play(ByteTracker(0.5), [[a, b] for a, b in zip(left, right, strict=True)])
    start, end = pictures[1], pictures[-1]
    assert set(start) == set(end) == {1, 2}
    for number in (1, 2):
        # Whoever moved right at the start is on the right at the end.
        assert (start[number].box[0] < 300) == (end[number].box[0] > 300)


def test_a_hidden_person_is_found_again():
    # Out of sight for 0.8 seconds while walking on.
    scene = [[person(i * 10)] if not 15 <= i < 23 else [] for i in range(40)]
    pictures = play(ByteTracker(0.5), scene)
    assert pictures[18][1].lost and not pictures[-1][1].lost
    assert set(pictures[-1]) == {1}


def test_a_track_expires_and_a_later_person_is_new():
    gap = int(LOST_AFTER_SECONDS * 10) + 2
    scene = [[person(50)]] * 5 + [[]] * gap + [[person(50)]] * 3
    pictures = play(ByteTracker(0.5), scene)
    assert pictures[4 + gap] == {}
    assert set(pictures[-1]) == {2}


def test_weak_detections_continue_tracks_but_never_start_them():
    tracker = ByteTracker(0.5)
    scene = [[person(i * 5, confidence=0.9 if i < 5 else 0.2)] for i in range(15)]
    pictures = play(tracker, scene)
    assert not pictures[-1][1].lost and pictures[-1][1].confidence == 0.2
    assert play(ByteTracker(0.5), [[person(i, confidence=0.3)] for i in range(10)])[-1] == {}


def test_classes_flicker_within_a_group_but_never_across():
    names = ["car", "car", "truck", "car", "truck", "car"]
    scene = [[person(i * 4, name=n, size=(120, 60))] for i, n in enumerate(names)]
    pictures = play(ByteTracker(0.5), scene)
    assert {n: t.class_name for n, t in pictures[-1].items()} == {1: "car"}
    # A bag at the place of a person is another thing.
    both = play(ByteTracker(0.5), [[person(0)]] * 3 + [[person(0, name="backpack")]] * 3)[-1]
    assert {t.class_name: t.lost for t in both.values()} == {"person": True, "backpack": False}


def test_a_crowd_with_noise_and_missed_detections():
    """Eight walkers in lanes, with 3 pixels of noise and one in ten detections missing."""
    noise = np.random.default_rng(3)
    scene = []
    for i in range(100):
        found = []
        for lane in range(8):
            if noise.random() > 0.1:
                x = lane * 30 + i * (3 + lane) + noise.normal(0, 3)
                found.append(person(x, lane * 110 + noise.normal(0, 3)))
        scene.append(found)
    pictures = play(ByteTracker(0.5), scene)
    assert max(n for p in pictures for n in p) == 8  # Not one extra number in ten seconds.
    owners = {n: round(t.box[1] / 110) for n, t in pictures[5].items()}
    for picture in pictures[5:]:
        for number, track in picture.items():
            assert owners.setdefault(number, round(track.box[1] / 110)) == round(track.box[1] / 110)


def test_time_that_stands_still_or_jumps_is_harmless():
    tracker = ByteTracker(0.5)
    for now in (0, 0, 0.1, 0.05, 1e6, 1e6 + 0.1):
        for track in tracker.update([person(10)], now):
            assert np.isfinite(track.box).all()
