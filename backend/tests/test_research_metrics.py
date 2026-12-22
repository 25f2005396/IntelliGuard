"""Measures of quality, against results worked out by hand."""

import numpy as np
import pytest

from app.research.metrics import Boxes, Video, binary, detection, tracking

A, B, FAR = [0, 0, 10, 10], [20, 0, 30, 10], [80, 80, 90, 90]


def found(*boxes_and_scores):
    boxes, scores = zip(*boxes_and_scores, strict=True)
    return {"person": Boxes(np.array(boxes, float), np.array(scores, float))}


def truth(*boxes):
    return {"person": np.array(boxes, float)}


def test_perfect_detection():
    totals, rows, _ = detection([(truth(A, B), found((A, 0.9), (B, 0.8)))], ["person"], 0.5)
    assert totals["precision"] == totals["recall"] == totals["f1"] == 1
    assert totals["map50"] == totals["map50_95"] == pytest.approx(1)
    assert rows[0]["objects"] == 2


def test_a_wrong_box_between_two_right_ones():
    # Right, wrong, right: precision is 1 up to recall 0.5 and 2/3 after it.
    totals, _, _ = detection(
        [(truth(A, B), found((A, 0.9), (FAR, 0.8), (B, 0.7)))], ["person"], 0.75
    )
    assert totals["map50"] == pytest.approx((51 * 1 + 50 * 2 / 3) / 101)
    assert (totals["true_positives"], totals["false_positives"]) == (1, 1)
    assert totals["false_negatives"] == 1 and totals["f1"] == 0.5


def test_a_second_box_on_the_same_object_is_wrong():
    totals, _, _ = detection([(truth(A), found((A, 0.9), (A, 0.8)))], ["person"], 0.5)
    assert totals["precision"] == 0.5 and totals["map50"] == pytest.approx(1)


def test_loose_boxes_count_only_at_low_limits():
    loose = [0, 0, 10, 7]  # Covers 70%.
    totals, _, _ = detection([(truth(A), found((loose, 0.9)))], ["person"], 0.5)
    assert totals["map50"] == pytest.approx(1)
    assert totals["map50_95"] == pytest.approx(0.5)  # 0.50 to 0.70 fit, 0.75 to 0.95 do not.


def test_nothing_found_and_boxes_in_empty_pictures():
    totals, _, _ = detection([(truth(A), {}), ({}, found((A, 0.9)))], ["person"], 0.5)
    assert totals["recall"] == 0 and totals["precision"] == 0 and totals["map50"] == 0
    totals, rows, curve = detection([({}, found((A, 0.9)))], ["person"], 0.5)
    assert totals["map50"] is None and rows == [] and curve == []


def video(*pictures):
    """Each picture: true {id: box}, found {id: box}."""
    empty = np.zeros((0, 4))

    def split(boxes):
        return list(boxes), np.array(list(boxes.values()), float) if boxes else empty

    return Video("v", [(*split(t), *split(f)) for t, f in pictures])


def test_perfect_tracking():
    totals, _ = tracking([video(*[({1: A, 2: B}, {5: A, 6: B})] * 4)])
    for name in ("mota", "idf1", "hota", "deta", "assa"):
        assert totals[name] == pytest.approx(1), name
    assert totals["id_switches"] == 0


def test_a_switched_identity():
    # One object for 4 pictures, called 5 at first and 6 later.
    totals, _ = tracking([video(*[({1: A}, {5: A})] * 2, *[({1: A}, {6: A})] * 2)])
    assert totals["id_switches"] == 1 and totals["mota"] == 0.75
    assert totals["idf1"] == 0.5  # Only half can belong to one identity.
    assert totals["deta"] == pytest.approx(1)
    assert totals["assa"] == pytest.approx(0.5)  # 2 of 4 together, for each part.
    assert totals["hota"] == pytest.approx(0.5**0.5)


def test_missed_and_false_boxes():
    totals, _ = tracking([video(({1: A}, {}), ({1: A}, {5: A, 6: FAR}), ({}, {}))])
    assert (totals["false_negatives"], totals["false_positives"]) == (1, 1)
    assert totals["mota"] == 0 and totals["recall"] == 0.5
    assert totals["idf1"] == pytest.approx(2 * 1 / (2 + 2))


def test_a_pair_stays_together_while_it_still_fits():
    near = [1, 0, 11, 10]
    totals, _ = tracking([video(({1: A}, {5: A}), ({1: A}, {5: near, 6: A}))])
    assert totals["id_switches"] == 0 and totals["false_positives"] == 1


def test_videos_are_weighted_by_their_size():
    good, bad = video(*[({1: A}, {5: A})] * 9), video(({1: A}, {}))
    totals, rows = tracking([good, bad])
    assert totals["mota"] == pytest.approx(0.9)
    assert [r["mota"] for r in rows] == [1, 0]


def test_yes_or_no():
    labels, scores = np.array([0, 0, 0, 1, 1]), np.array([0.1, 0.2, 0.8, 0.7, 0.9])
    totals, curve = binary(labels, scores, scores > 0.5)
    assert totals["precision"] == pytest.approx(2 / 3) and totals["recall"] == 1
    assert totals["false_positive_rate"] == pytest.approx(1 / 3)
    assert totals["auroc"] == pytest.approx(5 / 6)
    assert curve[0] == {"false_positive_rate": 0, "recall": 0}
    totals, curve = binary(np.zeros(3), np.ones(3), np.ones(3, bool))
    assert totals["auroc"] is None and totals["recall"] is None and curve == []
