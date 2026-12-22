"""Statistics, reports, health of the system and errors."""

import csv
import io
import logging
import re
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.telemetry import Timings, quantile, telemetry
from app.database.base import utcnow
from app.database.session import new_session
from app.models import Alert, CameraHealth, DetectionEvent, Incident, SystemSample
from app.services import monitor_service, system_service
from app.services.analytics_service import _starts
from app.services.workers import Worker
from tests.conftest import error_code, use_database
from tests.test_cameras import add_camera, network, wait_for
from tests.test_security import Scene, add_zone, at, camera  # noqa: F401

DAY = timedelta(days=1)


def iso(value):
    return value.isoformat()


def add_events(camera, *when, severity="high", rule="Lab", kind="zone_entry"):
    with new_session() as db:
        for moment in when:
            db.add(
                DetectionEvent(
                    type=kind,
                    severity=severity,
                    camera_id=uuid.UUID(camera["id"]),
                    camera_name=camera["name"],
                    rule_name=rule,
                    occurred_at=moment,
                    summary="=A test",
                    details={},
                    evidence_status="none",
                )
            )
        db.commit()


# Statistics


def test_the_overview_counts_what_is_there(app, admin, camera):
    add_zone(admin, camera)
    scene = Scene(app, camera)
    scene.enter()
    result = admin("GET", "/analytics/overview").json()
    assert "cameras" in result, result
    assert result["cameras"] == {"total": 1, "enabled": 0, "online": 0, "not_connected": 0}
    assert result["people"] == {}
    assert result["incidents"]["open"] == 1 and result["incidents"]["by_priority"]["high"] == 1
    assert result["events"]["today"] == 1 and result["events"]["hours"][-1] == 1
    assert result["availability"] is None  # Never watched, so nothing is claimed.


def test_the_day_begins_at_midnight_where_the_site_is(admin, camera, monkeypatch):
    admin("PATCH", "/settings", json={"timezone": "Asia/Kolkata"})
    now = datetime(2026, 5, 4, 20, 0, tzinfo=UTC)  # 01:30 on the 5th in India.
    monkeypatch.setattr("app.services.analytics_service.utcnow", lambda: now)
    add_events(
        camera,
        now - timedelta(hours=1),  # Today, 00:30.
        now - timedelta(hours=2),  # Yesterday, 23:30, later than the time it is now.
        now - timedelta(hours=25),  # Yesterday, 00:30.
        now - timedelta(hours=26),  # The day before.
    )
    found = admin("GET", "/analytics/overview").json()["events"]
    assert (found["today"], found["yesterday"]) == (1, 1)
    assert sum(found["hours"]) == 2 and found["hours"][-2:] == [1, 0]


def test_numbers_about_events_need_the_permission(admin, make_user):
    viewer = make_user("viewer", "vic")
    roles = {r["key"]: r for r in admin("GET", "/roles").json()}
    kept = ["cameras.view", "analytics.view"]
    admin("PUT", f"/roles/{roles['viewer']['id']}/permissions", json={"permissions": kept})
    result = viewer("GET", "/analytics/overview").json()
    assert result["incidents"] is None and result["events"] is None
    period = {"since": iso(utcnow() - DAY), "until": iso(utcnow())}
    assert viewer("GET", "/analytics/events", params=period).status_code == 403
    assert viewer("GET", "/reports/summary", params=period).status_code == 403
    assert viewer("GET", "/analytics/cameras", params=period).status_code == 200


def test_events_are_compared_with_the_time_before(admin, camera):
    until = datetime(2026, 5, 8, 12, tzinfo=UTC)
    since = until - 7 * DAY
    add_events(camera, since, until - DAY, until - DAY)
    add_events(camera, until - 2 * DAY, severity="low", rule="Door", kind="boundary_crossing")
    add_events(camera, since - DAY, rule="Door")
    add_events(camera, until)  # Just outside.
    params = {"since": iso(since), "until": iso(until)}
    result = admin("GET", "/analytics/events", params=params).json()
    assert (result["total"], result["before"], result["bucket"]) == (4, 1, "day")
    assert result["by_severity"]["high"] == 3 and result["by_type"]["zone_entry"] == 3
    assert result["by_rule"] == [
        {"name": "Lab", "count": 3, "before": 0},
        {"name": "Door", "count": 1, "before": 1},
    ]
    assert sum(sum(p["by_severity"].values()) for p in result["points"]) == 4
    assert len(result["points"]) == 8 and result["by_hour"][12] == 4
    other = admin("GET", "/analytics/events", params=params | {"camera_id": str(uuid.uuid4())})
    assert other.json()["total"] == 0


@pytest.mark.parametrize("days", [0, -1, 400])
def test_impossible_periods_are_refused(admin, days):
    now = utcnow()
    params = {"since": iso(now - days * DAY), "until": iso(now)}
    response = admin("GET", "/analytics/events", params=params)
    assert error_code(response) == "invalid"


def test_days_follow_the_clock_of_the_site():
    from zoneinfo import ZoneInfo

    # Clocks go forward on 29 March 2026 in Berlin, so that day has 23 hours.
    since, until = datetime(2026, 3, 28, 12, tzinfo=UTC), datetime(2026, 3, 31, tzinfo=UTC)
    starts = _starts(since, until, ZoneInfo("Europe/Berlin"), hourly=False)
    assert [s.strftime("%d %H") for s in starts] == ["28 12", "28 23", "29 22", "30 22"]


def test_incident_times(admin, camera):
    start = datetime(2026, 5, 4, 8, tzinfo=UTC)
    with new_session() as db:
        for number, (wait, close, status) in enumerate(
            [(2, 10, "resolved"), (4, 30, "false_positive"), (None, None, "new")], 1
        ):
            incident = Incident(
                number=number,
                title="x",
                status=status,
                priority="high",
                priority_reason="",
                camera_name="x",
                first_event_at=start,
                last_event_at=start,
                created_at=start,
                closed_at=start + timedelta(minutes=close) if close else None,
            )
            event = DetectionEvent(
                type="zone_entry",
                severity="high",
                camera_name="x",
                rule_name="x",
                occurred_at=start,
                summary="",
                details={},
                evidence_status="none",
            )
            db.add_all([incident, event])
            db.flush()
            db.add(
                Alert(
                    incident_id=incident.id,
                    event_id=event.id,
                    severity="high",
                    message="",
                    created_at=start,
                    acknowledged_at=start + timedelta(minutes=wait) if wait else None,
                )
            )
        db.commit()
    params = {"since": iso(start), "until": iso(start + DAY)}
    result = admin("GET", "/analytics/events", params=params).json()["incidents"]
    assert result == {
        "opened": 3,
        "closed": 2,
        "false_positive": 1,
        "still_open": 1,
        "minutes_to_acknowledge": 3,
        "minutes_to_close": 20,
    }


def test_availability_counts_only_what_is_known(admin, camera):
    start = utcnow() - timedelta(hours=2)

    def reading(minute, status, changed=False):
        return CameraHealth(
            camera_id=uuid.UUID(camera["id"]),
            observed_at=start + timedelta(minutes=minute),
            status=status,
            is_transition=changed,
            processed_fps=10 if status == "online" else None,
        )

    with new_session() as db:
        db.add(reading(0, "connecting", True))  # Starting up is no outage.
        db.add_all(reading(n, "online") for n in range(1, 10))
        db.add(reading(10, "reconnecting", True))
        db.add(reading(11, "connecting", True))
        db.add(reading(12, "online", True))
        # Then the server was off for an hour: known for 2.5 minutes only.
        db.add(reading(80, "stopped", True))
        db.commit()
    params = {"since": iso(start - DAY), "until": iso(utcnow())}
    (result,) = admin("GET", "/analytics/cameras", params=params).json()["cameras"]
    assert result["outages"] == 1 and result["longest_outage_seconds"] == 120
    assert result["watched_seconds"] == pytest.approx(9 * 60 + 150)
    assert result["availability"] == pytest.approx(690 / 810)
    assert result["average_fps"] == 10


def test_a_report_and_its_tables(app, admin, camera):
    add_zone(admin, camera)
    Scene(app, camera).enter()
    add_events(camera, utcnow())
    params = {"since": iso(utcnow() - DAY), "until": iso(utcnow() + DAY)}
    report = admin("GET", "/reports/summary", params=params).json()
    assert report["events"]["total"] == 2 and report["cameras"]["cameras"][0]["events"] == 2
    for table, count in (("events", 2), ("incidents", 1), ("cameras", 1)):
        response = admin("GET", "/reports/export", params=params | {"table": table})
        assert f'filename="{table}.csv"' in response.headers["content-disposition"]
        rows = list(csv.DictReader(io.StringIO(response.text)))
        assert len(rows) == count, table
    rows = admin("GET", "/reports/export", params=params | {"table": "events"}).text
    assert "'=A test" in rows  # Not a formula.
    assert "10.0.0.5" not in rows
    log = admin("GET", "/audit-logs", params={"action": "reports.export"}).json()
    assert log["total"] == 4 and log["items"][0]["details"]["table"] == "events"


# Health of the system


def test_timings_forget_old_values(monkeypatch):
    timings = Timings()
    for value in (3, 1, 2):
        timings.add(value)
    assert timings.recent() == [1, 2, 3] and quantile(timings.recent(), 0.5) == 2
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now + 400)
    assert timings.recent() == [] and quantile([], 0.5) is None
    assert (timings.count, timings.sum) == (3, 6)


def test_alerts_are_timed_from_the_picture(app, admin, camera):
    add_zone(admin, camera)
    before = telemetry.alerts.count
    Scene(app, camera).enter()
    assert telemetry.alerts.count == before + 1
    result = admin("GET", "/system/status").json()
    assert result["alerts"]["count"] >= 1 and result["alerts"]["p95_ms"] >= 0
    assert result["requests"]["count"] > 0
    names = {w["name"] for w in result["workers"]}
    assert names == {"health", "tracks", "security", "anomalies", "people", "research", "monitor"}
    assert all(w["alive"] for w in result["workers"])


def test_people_are_counted_live(app, camera):
    runtime, sent = app.state.runtime, []
    runtime.messages.publish = lambda item, _: sent.append(item)
    scene = Scene(app, camera)

    def show(*tracks):
        base = {"camera_id": camera["id"], "session_id": scene.session, "size": [1280, 720]}
        runtime._tracks_arrived(base | {"captured_at": time.time(), "tracks": list(tracks)})

    seen = {"first_seen": time.time(), "last_seen": time.time()}
    show(at(0.5, 0.5, 1) | seen, at(0.6, 0.5, 2) | seen)
    show(at(0.5, 0.5, 1) | seen)  # Within the same second, so it is not sent.
    counts = [m["data"]["people"] for m in sent if m["channel"] == "camera.people"]
    assert counts == [2] and runtime.people() == {camera["id"]: 2}
    runtime._count_people(camera["id"], None)
    assert sent[-1]["data"]["people"] is None and runtime.people() == {}


def test_errors_are_grouped_without_their_values(app, admin, caplog):
    logger = logging.getLogger("intelliguard.test")
    telemetry.take_errors()
    for secret in ("rtsp://user:pw@cam", "other"):
        try:
            raise ValueError(secret)
        except ValueError:
            logger.exception("could not open %s", secret)
    logger.warning("not an error")
    monitor_service.save_errors()
    logger.error("could not open %s", "x")
    monitor_service.save_errors()
    page = admin("GET", "/system/errors")
    assert "rtsp" not in page.text and "pw" not in page.text
    items = {(i["exception"], i["count"]) for i in page.json()["items"]}
    assert items == {("ValueError", 2), (None, 1)}
    assert admin("DELETE", "/system/errors").status_code == 204
    assert admin("GET", "/system/errors").json()["total"] == 0


def test_a_failing_request_becomes_an_error(app, admin, monkeypatch):
    telemetry.take_errors()
    failed = telemetry.failed_requests
    monkeypatch.setattr(system_service, "get_status", lambda *_: 1 / 0)
    assert admin("GET", "/system/status").status_code == 500
    assert telemetry.failed_requests == failed + 1
    (group,) = telemetry.take_errors()
    assert group.exception == "ZeroDivisionError" and "test_operations.py" in group.location


def test_history_has_gaps_where_nothing_was_measured(app, admin):
    app.state.runtime.monitor.sample()
    with new_session() as db:
        now = utcnow()
        first = db.query(SystemSample).one()
        assert 0 <= first.cpu_percent <= 100 and first.cameras_enabled == 0
        values = {
            c.key: getattr(first, c.key)
            for c in SystemSample.__table__.columns
            if c.key not in ("id", "observed_at")
        }
        for minutes, errors in ((600, 1), (601, 2)):
            old = values | {"errors": errors, "cpu_percent": 10.0 * errors}
            db.add(SystemSample(observed_at=now - timedelta(minutes=minutes), **old))
        db.add(SystemSample(observed_at=now - timedelta(days=40), **values))
        db.commit()
    points = admin("GET", "/system/history", params={"hours": 24}).json()
    known = [p for p in points if p["cpu_percent"] is not None]
    assert len(points) == 180 and 2 <= len(known) <= 3
    assert sum(p["errors"] for p in known) == 3 + values["errors"]
    monitor_service.purge()
    with new_session() as db:
        assert db.query(SystemSample).count() == 3


def test_a_dead_task_makes_the_server_unready(app, client, admin, monkeypatch):
    assert client.get("/health/ready").status_code == 200
    dead = Worker("tracks", threading.Thread())
    monkeypatch.setattr(app.state.runtime, "workers", lambda: [dead])
    response = client.get("/health/ready")
    assert response.status_code == 503 and response.json() == {"status": "failed"}
    problems = admin("GET", "/system/status").json()["problems"]
    assert problems[0]["severity"] == "critical" and "tracks" in problems[0]["text"]


def test_cameras_without_pictures_are_a_problem(app, admin, network_down):
    problems = admin("GET", "/system/status").json()["problems"]
    assert any("1 of 1 switched-on cameras" in p["text"] for p in problems)


@pytest.fixture
def network_down(admin):
    made = add_camera(admin, network("rtsp://127.0.0.1:9/live"))
    admin("POST", f"/cameras/{made['id']}/connect")
    wait_for(lambda: admin("GET", "/system/status").json()["cameras_enabled"] == 1)


# For Prometheus


def test_metrics_do_not_exist_without_a_token(client):
    assert client.get("/metrics").status_code == 404


def test_metrics_are_protected_and_readable(template_db, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.setenv("IG_METRICS_TOKEN", "metrics-token-for-tests")
    use_database(monkeypatch, tmp_path / "m.db")
    import shutil

    shutil.copy(template_db, tmp_path / "m.db")
    with TestClient(create_app()) as client:
        assert client.get("/metrics").status_code == 401
        wrong = {"Authorization": "Bearer metrics-token-for-testz"}
        assert client.get("/metrics", headers=wrong).status_code == 401
        right = {"Authorization": "Bearer metrics-token-for-tests"}
        response = client.get("/metrics", headers=right)
    assert response.status_code == 200
    lines = response.text.splitlines()
    pattern = r'^(# (HELP|TYPE) .+|intelliguard_\w+(\{\w+="[^"]*"\})? -?[\d.e+-]+)$'
    assert all(re.match(pattern, line) for line in lines), response.text
    assert 'intelliguard_worker_up{worker="security"} 1' in lines
    assert 'intelliguard_cameras{state="online"} 0' in lines
