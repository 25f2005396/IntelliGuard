"""Measures of quality. Definitions follow the COCO, CLEAR MOT, identity and HOTA papers."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

from app.vision.tracker import iou

COCO_LIMITS = np.round(np.arange(0.5, 1.0, 0.05), 2)
RECALLS = np.linspace(0, 1, 101)
HOTA_LIMITS = np.round(np.arange(0.05, 1.0, 0.05), 2)
MATCH = 0.5


@dataclass(frozen=True)
class Boxes:
    """Boxes of one class in one picture. Scores only for predictions."""

    boxes: np.ndarray
    scores: np.ndarray | None = None


def _pair(truth: np.ndarray, found: np.ndarray, limits: np.ndarray) -> np.ndarray:
    """For each limit, which predictions are right. Predictions come most confident first, and each
    takes the best box that is still free."""
    right = np.zeros((len(limits), len(found)), dtype=bool)
    if not len(truth) or not len(found):
        return right
    overlap = iou(found, truth)
    for row, limit in enumerate(limits):
        free = np.ones(len(truth), dtype=bool)
        for i in range(len(found)):
            best = np.where(free, overlap[i], -1.0)
            j = int(best.argmax())
            if best[j] >= limit:
                free[j], right[row, i] = False, True
    return right


def detection(
    pictures: Sequence[tuple[dict[str, np.ndarray], dict[str, Boxes]]],
    classes: Sequence[str],
    confidence: float,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, float]]]:
    """Totals, a row for each class, and precision and recall at every confidence.

    `pictures` holds the true boxes and the predictions of each picture, by class.
    """
    rows, curve_parts = [], []
    empty = np.zeros((0, 4))
    for name in classes:
        scores, rights, count = [], [], 0
        for truth, found in pictures:
            true_boxes = truth.get(name, empty)
            count += len(true_boxes)
            own = found.get(name)
            if own is None or own.scores is None or not len(own.boxes):
                continue
            order = np.argsort(-own.scores, kind="stable")
            scores.append(own.scores[order])
            rights.append(_pair(true_boxes, own.boxes[order], COCO_LIMITS))
        score = np.concatenate(scores) if scores else np.zeros(0)
        right = np.concatenate(rights, axis=1) if rights else np.zeros((len(COCO_LIMITS), 0), bool)
        order = np.argsort(-score, kind="stable")
        score, right = score[order], right[:, order]
        if not count:
            continue  # Without a true box, neither recall nor average precision exists.
        averages = [_average_precision(r, count) for r in right]
        sure = score >= confidence
        hits, reported = int(right[0][sure].sum()), int(sure.sum())
        rows.append(
            {
                "name": name,
                "objects": count,
                **_rates(hits, reported - hits, count - hits),
                "map50": averages[0],
                "map50_95": float(np.mean(averages)),
            }
        )
        curve_parts.append((score, right[0], count))
    hits = sum(r["true_positives"] for r in rows)
    false = sum(r["false_positives"] for r in rows)
    missed = sum(r["false_negatives"] for r in rows)
    totals = {
        "objects": sum(r["objects"] for r in rows),
        **_rates(hits, false, missed),
        "map50": float(np.mean([r["map50"] for r in rows])) if rows else None,
        "map50_95": float(np.mean([r["map50_95"] for r in rows])) if rows else None,
    }
    return totals, rows, _curve(curve_parts)


def _rates(hits: int, false: int, missed: int) -> dict[str, Any]:
    precision = hits / (hits + false) if hits + false else None
    recall = hits / (hits + missed) if hits + missed else None
    both = 2 * hits + false + missed
    return {
        "precision": precision,
        "recall": recall,
        "f1": 2 * hits / both if both else None,
        "true_positives": hits,
        "false_positives": false,
        "false_negatives": missed,
    }


def _average_precision(right: np.ndarray, count: int) -> float:
    """Mean precision at 101 levels of recall, as COCO defines it."""
    if not len(right):
        return 0.0
    hits = np.cumsum(right)
    recall = hits / count
    precision = hits / np.arange(1, len(right) + 1)
    precision = np.maximum.accumulate(precision[::-1])[::-1]
    index = np.searchsorted(recall, RECALLS - 1e-12)
    return float(np.append(precision, 0.0)[np.minimum(index, len(precision))].mean())


def _curve(parts: list[tuple[np.ndarray, np.ndarray, int]]) -> list[dict[str, float]]:
    """Over all classes, at confidence limits a person could choose."""
    total = sum(count for *_, count in parts)
    points = []
    for limit in np.round(np.arange(0.05, 1.0, 0.05), 2):
        reported = sum(int((s >= limit).sum()) for s, *_ in parts)
        hits = sum(int(r[s >= limit].sum()) for s, r, _ in parts)
        if reported and total:
            points.append(
                {"at": float(limit), "precision": hits / reported, "recall": hits / total}
            )
    return points


# Tracking


@dataclass
class Video:
    """One video: for each picture the true ids with boxes, and the found ids with boxes."""

    name: str
    pictures: list[tuple[list[int], np.ndarray, list[int], np.ndarray]]


@dataclass
class _Counts:
    objects: int = 0
    found: int = 0
    hits: int = 0
    switches: int = 0
    identity_hits: int = 0
    hota_hits: Any = 0
    hota_missed: Any = 0
    hota_false: Any = 0
    hota_association: Any = 0


def tracking(sequences: Sequence[Video]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Totals over all sequences, and a row for each."""
    counted = [(s.name, _count(s)) for s in sequences]
    total = _Counts()
    for _, one in counted:
        for key, value in vars(one).items():
            setattr(total, key, getattr(total, key) + value)
    return _tracking_rates(total), [{"name": n, **_tracking_rates(c)} for n, c in counted]


def _count(sequence: Video) -> _Counts:
    result = _Counts(
        hota_hits=np.zeros(len(HOTA_LIMITS)),
        hota_missed=np.zeros(len(HOTA_LIMITS)),
        hota_false=np.zeros(len(HOTA_LIMITS)),
        hota_association=np.zeros(len(HOTA_LIMITS)),
    )
    true_index: dict[int, int] = {}
    found_index: dict[int, int] = {}
    pictures = []
    for true_ids, true_boxes, found_ids, found_boxes in sequence.pictures:
        rows = np.array([true_index.setdefault(i, len(true_index)) for i in true_ids], int)
        columns = np.array([found_index.setdefault(i, len(found_index)) for i in found_ids], int)
        overlap = (
            iou(true_boxes, found_boxes)
            if len(rows) and len(columns)
            else np.zeros((len(rows), len(columns)))
        )
        pictures.append((rows, columns, overlap))
    size = (len(true_index), len(found_index))
    true_count, found_count = np.zeros(size[0]), np.zeros(size[1])
    likely, together = np.zeros(size), np.zeros(size)
    for rows, columns, overlap in pictures:
        true_count[rows] += 1
        found_count[columns] += 1
        shared = overlap.sum(0)[None, :] + overlap.sum(1)[:, None] - overlap
        grid = np.ix_(rows, columns)
        likely[grid] += np.divide(overlap, shared, out=np.zeros_like(overlap), where=shared > 0)
        together[grid] += overlap >= MATCH
    result.objects, result.found = int(true_count.sum()), int(found_count.sum())

    # Identity: each true id belongs to at most one found id for the whole video.
    if together.size:
        result.identity_hits = int(together[linear_sum_assignment(-together)].sum())

    alignment = np.zeros(size)
    if likely.size:
        alignment = likely / np.maximum(
            true_count[:, None] + found_count[None, :] - likely, np.finfo(float).eps
        )
    matched = np.zeros((len(HOTA_LIMITS), *size))
    last: dict[int, int] = {}  # The id each object had last.
    before: dict[int, int] = {}  # Pairs of the picture before.
    for rows, columns, overlap in pictures:
        # CLEAR MOT: pairs of the picture before stay together while they still overlap.
        kept = np.array([[before.get(r) == c for c in columns] for r in rows], bool).reshape(
            overlap.shape
        )
        cost = np.where(overlap >= MATCH - 1e-9, 1000.0 * kept + overlap, 0.0)
        before = {}
        for i, j in zip(*linear_sum_assignment(-cost), strict=True):
            if cost[i, j] > 0:
                row, column = int(rows[i]), int(columns[j])
                result.hits += 1
                result.switches += int(row in last and last[row] != column)
                last[row] = before[row] = column
        # HOTA: pairs that fit over the whole video come first.
        pairs = linear_sum_assignment(-(alignment[np.ix_(rows, columns)] * overlap))
        good = overlap[pairs]
        for k, limit in enumerate(HOTA_LIMITS):
            fits = good >= limit - np.finfo(float).eps
            hits = int(fits.sum())
            result.hota_hits[k] += hits
            result.hota_missed[k] += len(rows) - hits
            result.hota_false[k] += len(columns) - hits
            matched[k][rows[pairs[0][fits]], columns[pairs[1][fits]]] += 1
    for k in range(len(HOTA_LIMITS)):
        either = np.maximum(true_count[:, None] + found_count[None, :] - matched[k], 1)
        result.hota_association[k] = (matched[k] * matched[k] / either).sum()
    return result


def _tracking_rates(c: _Counts) -> dict[str, Any]:
    missed, false = c.objects - c.hits, c.found - c.hits
    if not c.objects:
        return {"objects": 0, "mota": None, "idf1": None, "hota": None}
    accuracy = c.hota_hits / np.maximum(c.hota_hits + c.hota_missed + c.hota_false, 1)
    association = c.hota_association / np.maximum(c.hota_hits, 1)
    return {
        "objects": c.objects,
        "hota": float(np.sqrt(accuracy * association).mean()),
        "deta": float(accuracy.mean()),
        "assa": float(association.mean()),
        "mota": 1 - (missed + false + c.switches) / c.objects,
        "idf1": 2 * c.identity_hits / (c.objects + c.found),
        "id_switches": c.switches,
        "precision": c.hits / c.found if c.found else None,
        "recall": c.hits / c.objects,
        "false_positives": false,
        "false_negatives": missed,
    }


# Yes or no


def binary(
    labels: np.ndarray, scores: np.ndarray, reported: np.ndarray
) -> tuple[dict[str, Any], list[dict[str, float]]]:
    """For anomalies. The curve is the ROC curve."""
    labels = labels.astype(bool)
    hits, false = int((labels & reported).sum()), int((~labels & reported).sum())
    positives, negatives = int(labels.sum()), int((~labels).sum())
    result = {
        "objects": len(labels),
        **_rates(hits, false, positives - hits),
        "false_positive_rate": false / negatives if negatives else None,
        "auroc": None,
    }
    if not positives or not negatives:
        return result, []
    from sklearn.metrics import roc_auc_score, roc_curve

    result["auroc"] = float(roc_auc_score(labels, scores))
    x, y, _ = roc_curve(labels, scores)
    keep = np.unique(np.linspace(0, len(x) - 1, min(len(x), 100)).astype(int))
    return result, [{"false_positive_rate": float(x[i]), "recall": float(y[i])} for i in keep]
