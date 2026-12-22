"""Which events belong together, how serious they are together, and what is unusual."""

import uuid
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.database.base import utcnow
from app.database.session import new_session
from app.models import AnomalyBaseline, TrackedObject, TrackingSession
from app.rules import anomaly, priority
from app.rules.correlation import Combination, Seen, matches
from app.rules.priority import Weighed
from app.schemas.camera import CameraStatus
from tests.conftest import error_code
from tests.test_cameras import add_camera, network
from tests.test_rules import at
from tests.test_security import Scene, add_zone, camera, items, the_incident  # noqa: F401

PATH = "/analytics/anomalies"


def seen(kind, when, camera="a", *numbers):
    return Seen(uuid.uuid4(), kind, when, camera, frozenset(("s", n) for n in numbers))


def rule(*types, scope="same_object", within=60.0, in_order=False, severity="critical"):
    return Combination(uuid.uuid4(), "Break-in", types, scope, within, in_order, severity)


# Correlation


def test_a_combination_needs_every_event_in_time():
    entry, stay = seen("zone_entry", 0, "a", 1), seen("loitering", 30, "a", 1)
    crossing = seen("boundary_crossing", 50, "a", 1)
    three = rule("zone_entry", "loitering", "boundary_crossing")
    assert matches(three, crossing, [stay, entry]) == (entry, stay, crossing)
    assert matches(three, crossing, [entry]) is None
    assert matches(three, seen("boundary_crossing", 61, "a", 1), [stay, entry]) is None
    assert matches(three, seen("fall", 50, "a", 1), [stay, entry]) is None


def test_the_scope_of_a_combination():
    entry, other = seen("zone_entry", 0, "a", 1), seen("running", 5, "a", 2)
    away = seen("running", 5, "b", 1)
    pair = ("zone_entry", "running")
    assert matches(rule(*pair), other, [entry]) is None
    assert matches(rule(*pair, scope="same_camera"), other, [entry]) == (entry, other)
    assert matches(rule(*pair, scope="same_camera"), away, [entry]) is None
    assert matches(rule(*pair, scope="linked_cameras"), away, [entry]) == (entry, away)


def test_the_order_counts_only_when_asked():
    late_entry, running = seen("zone_entry", 9, "a", 1), seen("running", 5, "a", 1)
    assert matches(rule("zone_entry", "running"), late_entry, [running])
    assert matches(rule("zone_entry", "running", in_order=True), late_entry, [running]) is None
    assert matches(rule("running", "zone_entry", in_order=True), late_entry, [running])


# Priority


def test_the_priority_adds_up_and_explains_itself():
    entry = Weighed("zone_entry", "Restricted zone entry", "Lab", "medium", "high")
    alone = priority.assess([entry])
    assert (alone.level, alone.score) == ("medium", 50)
    running = Weighed("running", "Running", "Hall", "low")
    result = priority.assess([running, entry], [], {"zone_entry": 5})
    assert (result.level, result.score) == ("high", 60)
    assert result.score == sum(points for _, points in result.factors)
    assert result == priority.assess([entry, running], [], {"zone_entry": 5})
    for part in ("“Lab” is set to medium (+40)", "high importance", "2 different kinds"):
        assert part in result.reason


def test_combinations_set_a_minimum_and_scores_stay_in_range():
    low = Weighed("running", "Running", "Hall", "low")
    raised = priority.assess([low], [("Break-in", "critical")])
    assert (raised.level, raised.score) == ("critical", 80) and "Break-in" in raised.reason
    top = Weighed("fall", "Possible fall", "Stairs", "critical", "high")
    result = priority.assess([top], [("Break-in", "high")], {"fall": 40})
    assert result.score == 100 == sum(p for _, p in result.factors)
    assert priority.assess([low], [], {"running": -40}).level == "informational"


def test_repeats_do_not_raise_the_priority():
    entry = Weighed("zone_entry", "Restricted zone entry", "Lab", "medium")
    assert priority.assess([entry] * 50) == priority.assess([entry])


# From tracks to one explained incident


def add_rule(admin, *types, **fields):
    body = {"name": "Break-in", "event_types": types, "severity": "critical"} | fields
    response = admin("POST", "/correlation-rules", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_one_person_one_timeline(app, admin, camera):
    """The example of the specification: enters, stays too long, crosses a boundary."""
    add_zone(admin, camera, severity="medium", dwell_seconds=5)
    line = {"camera_id": camera["id"], "name": "Exit", "line": [[0.9, 0], [0.9, 1]]}
    assert admin("POST", "/boundaries", json=line | {"severity": "low"}).status_code == 201
    kinds = ("zone_entry", "loitering", "boundary_crossing")
    add_rule(admin, *kinds, in_order=True)
    scene = Scene(app, camera)
    scene.enter()
    scene.show(at(0.6, 0.6), seconds=6)
    scene.show(at(0.95, 0.6))
    incident = the_incident(admin)
    assert tuple(e["type"] for e in incident["events"]) == kinds
    assert incident["priority"] == "critical" and "Break-in" in incident["priority_reason"]
    assert incident["priority_score"] == sum(p for _, p in incident["priority_factors"])
    relations = items(admin, "/intelligence/correlations", incident_id=incident["id"])
    assert sorted(r["kind"] for r in relations) == ["combination"] * 2 + ["same_object"] * 2
    told = next(r for r in relations if r["kind"] == "combination")
    assert "restricted zone entry then loitering then boundary crossing" in told["reason"]
    assert [a["severity"] for a in incident["alerts"]] == ["critical", "medium"]


def test_linked_cameras_share_an_incident_only_by_rule(app, admin, camera):
    second = add_camera(
        admin, network("rtsp://10.0.0.6/live"), name="Hall", detection={"enabled": True}
    )
    add_zone(admin, camera, severity="medium")
    add_zone(admin, second, severity="medium", dwell_seconds=3)
    Scene(app, camera).enter()
    Scene(app, second).enter()
    assert len(items(admin, "/incidents")) == 2
    for incident in items(admin, "/incidents"):
        admin("PATCH", f"/incidents/{incident['id']}/status", json={"status": "resolved"})
    link = {"from_camera_id": camera["id"], "to_camera_id": second["id"]}
    link |= {"min_seconds": 0, "max_seconds": 60}
    assert admin("POST", "/camera-links", json=link).status_code == 201
    add_rule(admin, "zone_entry", "loitering", scope="linked_cameras")
    Scene(app, camera).enter()
    scene = Scene(app, second)
    (zone,) = admin("GET", "/zones", params={"camera_id": second["id"]}).json()
    path = f"/zones/{zone.pop('id')}"
    assert admin("PUT", path, json=zone | {"kind": "monitored"}).status_code == 200
    scene.enter()
    scene.show(at(0.6, 0.6), seconds=4)
    (incident,) = items(admin, "/incidents", status="open")
    events = admin("GET", f"/incidents/{incident['id']}").json()["events"]
    assert {e["camera_name"] for e in events} == {camera["name"], "Hall"}
    assert events[-1]["grouped_by"] == "combination" and incident["priority"] == "critical"


def test_repeats_are_told_apart(app, admin, camera):
    add_zone(admin, camera)
    scene = Scene(app, camera)
    scene.enter()
    scene.enter()
    (relation,) = items(admin, "/intelligence/correlations")
    assert relation["kind"] == "repeat" and len(the_incident(admin)["alerts"]) == 1


def test_correlation_rules_are_checked(admin):
    made = add_rule(admin, "zone_entry", "running")
    same = {"name": "BREAK-IN", "event_types": ["fall", "running"]}
    assert error_code(admin("POST", "/correlation-rules", json=same)) == "conflict"
    for wrong in (
        {"event_types": ["fall"]},
        {"event_types": ["fall", "fall"]},
        {"event_types": ["fall", "camera_offline"]},
        {"event_types": ["fall", "war"]},
    ):
        body = {"name": "X"} | wrong
        assert admin("POST", "/correlation-rules", json=body).status_code == 422
    path = f"/correlation-rules/{made['id']}"
    changed = {k: v for k, v in made.items() if k != "id"} | {"is_enabled": False}
    assert admin("PUT", path, json=changed).json()["is_enabled"] is False
    assert admin("DELETE", path).status_code == 204
    assert admin("DELETE", path).status_code == 404


def test_weights_and_importance_change_new_incidents(app, admin, camera):
    add_zone(admin, camera, severity="medium", importance="high")
    changed = admin("PATCH", "/settings", json={"type_weights": {"zone_entry": 10}})
    assert changed.json()["type_weights"] == {"zone_entry": 10}
    Scene(app, camera).enter()
    incident = the_incident(admin)
    assert (incident["priority"], incident["priority_score"]) == ("high", 60)
    assert incident["events"][0]["severity"] == "medium"  # What the rule says stays as it was.


# Decisions of people


def test_people_open_incidents_and_set_priorities(app, admin, camera):
    body = {
        "title": "Broken lock",
        "description": "Found during the round",
        "priority": "high",
        "camera_id": camera["id"],
        "occurred_at": utcnow().isoformat(),
    }
    made = admin("POST", "/incidents", json=body)
    assert made.status_code == 201, made.text
    incident = made.json()
    assert incident["opened_by"] and incident["status"] == "acknowledged" and not incident["events"]
    path = f"/incidents/{incident['id']}/priority"
    assert error_code(admin("PUT", path, json={"priority": None})) == "conflict"
    future = body | {"occurred_at": (utcnow() + timedelta(hours=1)).isoformat()}
    assert admin("POST", "/incidents", json=future).status_code == 422


def test_a_priority_set_by_a_person_stays(app, admin, camera):
    add_zone(admin, camera, severity="medium", dwell_seconds=3)
    scene = Scene(app, camera)
    scene.enter()
    path = f"/incidents/{the_incident(admin)['id']}/priority"
    assert admin("PUT", path, json={"priority": "low"}).json()["priority_set_by"]
    scene.show(at(0.6, 0.6), seconds=5)
    incident = the_incident(admin)
    assert (incident["priority"], incident["priority_score"]) == ("low", 45)
    back = admin("PUT", path, json={"priority": None}).json()
    assert (back["priority"], back["priority_set_by"]) == ("medium", None)
    assert [a["kind"] for a in back["activity"]] == ["priority"] * 2


def test_operators_judge_events_and_report_missed_ones(app, admin, camera):
    add_zone(admin, camera)
    Scene(app, camera).enter()
    (event,) = items(admin, "/events")
    path = f"/events/{event['id']}/feedback"
    for verdict in ("needs_review", "false_positive"):  # The second replaces the first.
        assert admin("PUT", path, json={"verdict": verdict}).status_code == 200
    assert items(admin, "/events")[0]["feedback"]["verdict"] == "false_positive"
    missed = {"camera_id": camera["id"], "event_type": "fall", "occurred_at": utcnow().isoformat()}
    assert admin("POST", "/feedback/missed", json=missed).status_code == 201
    assert admin("PUT", path, json={"verdict": "missed"}).status_code == 422
    assert len(items(admin, "/feedback")) == 2
    assert len(items(admin, "/feedback", verdict="missed")) == 1


# Cameras that drop out


def report(app, camera, status, error=None):
    app.state.runtime.security.camera_status(
        CameraStatus(camera_id=camera["id"], status=status, error=error)
    )


def test_a_camera_that_stays_away_is_an_event(app, admin, camera):
    security = app.state.runtime.security
    add_zone(admin, camera)
    Scene(app, camera).enter()
    report(app, camera, "reconnecting", "unreachable")
    security.check_cameras()
    assert len(items(admin, "/events")) == 1  # A short interruption is nothing special.
    since, error, _ = security._offline[camera["id"]]
    security._offline[camera["id"]] = (since - 31, error, None)
    security.check_cameras()
    security.check_cameras()
    (event,) = items(admin, "/events", type="camera_offline")
    assert (event["track_number"], event["evidence_status"]) == (None, "none")
    assert event["grouped_by"] == "same_camera"  # It joins what happened just before.
    report(app, camera, "connecting")
    report(app, camera, "online")
    security.flush()
    (event,) = items(admin, "/events", type="camera_offline")
    assert event["end_reason"] == "back_online"


def test_stopping_a_camera_is_no_event(app, admin, camera):
    report(app, camera, "reconnecting", "unreachable")
    report(app, camera, "stopped")
    assert camera["id"] not in app.state.runtime.security._offline


# Unusual movement


def walk(rng, speed=0.1, seconds=6.0, back_and_forth=False):
    """Someone who crosses the picture from left to right."""
    y, x, points = rng.uniform(0.6, 0.7), rng.uniform(0.02, 0.08), []
    for i in range(int(seconds * 5)):
        t = i / 5
        way = speed * t if not back_and_forth else 0.15 + 0.15 * np.sin(t)
        points.append([round(t, 1), round(float(x + way), 4), round(float(y), 4)])
    return points


def normal(rng):
    return walk(rng, rng.uniform(0.08, 0.14), rng.uniform(5, 7))


NOON = datetime(2026, 5, 4, 12, 0, tzinfo=UTC)


def test_descriptions_of_tracks():
    names = anomaly.NAMES
    path = [[i / 5, 0.1 + i * 0.02, 0.6] for i in range(31)]
    values = dict(zip(names, anomaly.describe(path, 2, NOON), strict=True))
    assert values["speed"] == pytest.approx(0.1) and values["directness"] == pytest.approx(1)
    assert values["turns"] == 0 and values["duration"] == pytest.approx(np.log1p(6))
    zigzag = [[i / 5, 0.1 + 0.05 * (i % 2), 0.6] for i in range(31)]
    assert dict(zip(names, anomaly.describe(zigzag, 0, NOON), strict=True))["turns"] > 20
    assert anomaly.describe([[0, 0.5, 0.5]], 0, NOON) is None
    assert anomaly.describe([[0, 0.5, 0.5], [0.4, 0.5, 0.5]], 0, NOON) is None


def test_the_baseline_tells_usual_from_unusual():
    rng = np.random.default_rng(1)
    samples = np.array([anomaly.describe(normal(rng), 0, NOON) for _ in range(400)])
    baseline = anomaly.Baseline(samples, 0.02)
    assert baseline.flagged < 0.08
    odd = anomaly.describe(walk(rng, seconds=60, back_and_forth=True), 0, NOON)
    result = baseline.judge(odd)
    assert result.is_unusual and result.score > 98
    assert "Changes of direction" in {r["label"] for r in result.reasons}
    assert result == anomaly.Baseline(samples, 0.02).judge(odd)


def test_a_later_hour_is_unusual_only_after_a_whole_day():
    rng = np.random.default_rng(4)
    samples = np.array([anomaly.describe(normal(rng), 0, NOON) for _ in range(200)])
    night = anomaly.describe(normal(rng), 0, NOON.replace(hour=3))
    assert anomaly.Baseline(samples, 0.01).judge(night).is_unusual
    assert not anomaly.Baseline(samples, 0.01, timed=False).judge(night).is_unusual


def save_tracks(camera, paths, start):
    session = uuid.uuid4()
    with new_session() as db:
        db.add(
            TrackingSession(
                id=session, camera_id=uuid.UUID(camera["id"]), model="m", started_at=start
            )
        )
        db.flush()
        for number, path in enumerate(paths, 1):
            first = start + timedelta(seconds=number * 20)
            db.add(
                TrackedObject(
                    session_id=session,
                    camera_id=uuid.UUID(camera["id"]),
                    track_number=number,
                    class_name="person",
                    status="ended",
                    first_seen_at=first,
                    last_seen_at=first + timedelta(seconds=path[-1][0]),
                    best_confidence=0.9,
                    mean_confidence=0.8,
                    path=path,
                )
            )
        db.commit()


def test_unusual_movement_is_reported_after_calibration(app, admin, camera):
    runtime, rng = app.state.runtime, np.random.default_rng(2)
    path = f"{PATH}/{camera['id']}"
    (state,) = admin("GET", PATH).json()
    assert (state["state"], state["collected"]) == ("calibrating", 0)
    assert error_code(admin("POST", f"{path}/calibrate", json={})) == "not_enough_samples"
    save_tracks(camera, [normal(rng) for _ in range(300)], utcnow() - timedelta(hours=2))
    state = admin("POST", f"{path}/calibrate", json={}).json()
    assert (state["state"], state["sample_count"], state["judged"]) == ("active", 300, 0)
    assert state["flagged_rate"] < 0.1
    odd = walk(rng, seconds=60, back_and_forth=True)
    save_tracks(camera, [normal(rng), odd, [[0, 0.5, 0.5]]], utcnow())
    runtime.anomalies.check()
    runtime.security.flush()
    (event,) = items(admin, "/events", type="anomaly")
    assert (event["track_number"], event["evidence_status"]) == (2, "none")
    assert "rare for this camera" in event["summary"] and "usually" in event["summary"]
    assert any("Rare does not mean wrong" in text for text in event["details"]["limitations"])
    runtime.anomalies.check()  # Each track is judged once.
    runtime.security.flush()
    assert len(items(admin, "/events", type="anomaly")) == 1
    admin("PUT", f"/events/{event['id']}/feedback", json={"verdict": "false_positive"})
    (state,) = admin("GET", PATH).json()
    assert (state["judged"], state["reported"], state["reviewed_false"]) == (2, 1, 1)
    off = {"is_enabled": False, "allowed_rate": 0.01, "severity": "low"}
    assert admin("PUT", path, json=off).json()["state"] == "off"
    save_tracks(camera, [odd], utcnow())
    assert runtime.anomalies.check() == 0


def test_a_new_baseline_replaces_the_numbers_of_the_old_one(admin, camera):
    rng = np.random.default_rng(3)
    save_tracks(camera, [normal(rng) for _ in range(150)], utcnow() - timedelta(hours=2))
    for _ in range(2):
        response = admin("POST", f"{PATH}/{camera['id']}/calibrate", json={})
        assert response.status_code == 200
    with new_session() as db:
        rows = sorted(db.query(AnomalyBaseline), key=lambda b: b.created_at)
        assert [bool(r.samples) for r in rows] == [False, True]
