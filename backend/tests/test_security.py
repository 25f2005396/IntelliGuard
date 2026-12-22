"""From a track to an event, an incident, an alert and its evidence."""

import hashlib
import sys
import threading
import time
import uuid
from datetime import timedelta
from email import message_from_bytes
from itertools import count

import cv2
import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.database.base import utcnow
from app.database.session import new_session
from app.models import DetectionEvent, Evidence, Incident
from app.services import evidence_service, security_monitor
from app.vision.recorder import ENCODERS, Encoder, Recorder, write_clip
from app.vision.sources import to_jpeg
from tests.conftest import error_code, role_id
from tests.media import picture
from tests.test_cameras import (
    add_camera,
    network,
    video_camera,  # noqa: F401
    wait_for,
    wait_for_status,
)
from tests.test_detection import square
from tests.test_rules import SQUARE, at

DETECT = {"detection": {"enabled": True}}


@pytest.fixture
def camera(admin):
    return add_camera(admin, network("rtsp://10.0.0.5/live"), **DETECT)


def add_zone(admin, camera, name="Lab", **fields):
    body = {"camera_id": camera["id"], "name": name, "polygon": SQUARE, "severity": "high"}
    response = admin("POST", "/zones", json=body | fields)
    assert response.status_code == 201, response.text
    return response.json()


class Scene:
    """Delivers tracks as the vision process would."""

    def __init__(self, app, camera, session=None):
        self.runtime, self.camera = app.state.runtime, camera
        self.session = session or str(uuid.uuid4())
        self.now = time.time()

    def show(self, *tracks, seconds=1.0):
        for _ in range(round(seconds * 10)):
            data = {"camera_id": self.camera["id"], "session_id": self.session}
            self.runtime.security.observe(
                data
                | {
                    "captured_at": self.now,
                    "size": [1280, 720],
                    # Copies, because observing adds to them.
                    "tracks": [dict(t) for t in tracks],
                },
                "yolo-test",
            )
            self.now += 0.1
        self.runtime.security.flush()

    def enter(self, number=1):
        self.show(at(0.2, 0.6, number))
        self.show(at(0.6, 0.6, number))


def items(api, path, **params):
    response = api("GET", path, params=params)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def the_incident(api):
    (incident,) = items(api, "/incidents")
    return api("GET", f"/incidents/{incident['id']}").json()


# Rules


@pytest.mark.parametrize(
    ("fields", "part"),
    [
        ({"polygon": [[0, 0], [1, 1], [1, 0], [0, 1]]}, "cross itself"),
        ({"polygon": [[0.1, 0.1], [0.11, 0.1], [0.11, 0.11]]}, "too small"),
        ({"polygon": [[0, 0], [1.2, 0], [1, 1]]}, "less than or equal to 1"),
        ({"polygon": [[0, 0], [1, 0]]}, "at least 3"),
        ({"kind": "monitored"}, "time limit"),
        ({"schedule_mode": "own"}, "Choose a schedule"),
        ({"classes": ["ghost"]}, ""),
        ({"classes": []}, ""),
        ({"name": " "}, ""),
    ],
)
def test_impossible_zones_are_refused(admin, camera, fields, part):
    body = {"camera_id": camera["id"], "name": "Lab", "polygon": SQUARE}
    response = admin("POST", "/zones", json=body | fields)
    assert response.status_code == 422 and part in response.text


def test_zone_life_cycle(admin, camera, video_camera):
    zone = add_zone(admin, camera, classes=["car", "person", "car"])
    assert zone["classes"] == ["person", "car"]
    body = {"camera_id": camera["id"], "name": "Lab", "polygon": SQUARE}
    assert error_code(admin("POST", "/zones", json=body)) == "conflict"
    other = video_camera()
    add_zone(admin, other)  # The same name is fine on another camera.
    path = f"/zones/{zone['id']}"
    assert admin("PUT", path, json=body | {"camera_id": other["id"]}).status_code == 422
    changed = admin("PUT", path, json=body | {"name": "Server room", "is_enabled": False}).json()
    assert (changed["name"], changed["is_enabled"], changed["severity"]) == (
        "Server room",
        False,
        "medium",
    )
    assert [z["name"] for z in admin("GET", f"/zones?camera_id={camera['id']}").json()] == [
        "Server room"
    ]
    assert admin("DELETE", path).status_code == 204
    assert admin("DELETE", path).status_code == 404
    actions = [a["action"] for a in items(admin, "/audit-logs")]
    assert {"zones.create", "zones.update", "zones.delete"} <= set(actions)
    # Zones belong to their camera.
    admin("DELETE", f"/cameras/{other['id']}")
    assert admin("GET", "/zones").json() == []


def test_boundary_and_schedule_life_cycle(admin, camera):
    window = {"days": [0, 1], "start": "22:00", "end": "06:00"}
    holiday = {"date": "2026-12-25", "name": "Christmas", "active": True}
    night = {"name": "Night", "windows": [window], "exceptions": [holiday]}
    schedule = admin("POST", "/schedules", json=night).json()
    assert schedule == night | {"id": schedule["id"]}
    line = {"camera_id": camera["id"], "name": "Gate", "line": [[0.1, 0.5], [0.9, 0.5]]}
    own = {"schedule_mode": "own", "schedule_id": schedule["id"], "direction": "forward"}
    boundary = admin("POST", "/boundaries", json=line | own)
    assert boundary.status_code == 201 and boundary.json()["direction"] == "forward"
    refused = admin("DELETE", f"/schedules/{schedule['id']}")
    assert refused.status_code == 409 and "Gate" in refused.text
    path = f"/boundaries/{boundary.json()['id']}"
    assert admin("PUT", path, json=line).status_code == 200
    assert admin("DELETE", f"/schedules/{schedule['id']}").status_code == 204
    short = line | {"line": [[0.5, 0.5], [0.51, 0.5]]}
    assert admin("PUT", path, json=short).status_code == 422
    for bad in (
        {"windows": [], "exceptions": []},
        {"windows": [window | {"start": "24:00"}]},
        {"windows": [window | {"days": [7]}]},
        {"exceptions": [holiday, holiday]},
    ):
        assert admin("POST", "/schedules", json=night | bad).status_code == 422, bad
    actions = {a["action"] for a in items(admin, "/audit-logs")}
    assert {"boundaries.create", "boundaries.update", "schedules.delete"} <= actions


def test_the_camera_schedule_applies_unless_the_rule_has_its_own(app, admin, camera):
    never = {"name": "Never", "windows": []}
    never["exceptions"] = [{"date": "2001-01-01", "active": True}]
    schedule = admin("POST", "/schedules", json=never).json()
    body = {"name": "Gate", "source": None, **DETECT, "schedule_id": schedule["id"]}
    assert admin("PUT", f"/cameras/{camera['id']}", json=body).status_code == 200
    add_zone(admin, camera, "Usual")
    add_zone(admin, camera, "Vault", schedule_mode="always")
    Scene(app, camera).enter()
    assert [e["rule_name"] for e in items(admin, "/events")] == ["Vault"]
    body["schedule_id"] = str(uuid.uuid4())
    assert admin("PUT", f"/cameras/{camera['id']}", json=body).status_code == 422


# Events, incidents and alerts


def test_an_entry_becomes_an_event_an_incident_and_an_alert(app, admin, camera):
    zone = add_zone(admin, camera)
    scene = Scene(app, camera)
    scene.enter()
    incident = the_incident(admin)
    assert (incident["number"], incident["status"], incident["priority"]) == (1, "new", "high")
    assert incident["title"] == "Restricted zone entry: Lab"
    assert incident["confirmed_at"] is None  # Only a person can confirm it.
    assert "“Lab” is set to high" in incident["priority_reason"]
    (event,) = incident["events"]
    assert (event["zone_id"], event["track_number"], event["model"]) == (zone["id"], 1, "yolo-test")
    assert (event["grouped_by"], event["ended_at"], event["evidence_status"]) == (
        "opened",
        None,
        "pending",
    )
    assert event["details"]["shape"] == [list(p) for p in SQUARE] and event["confidence"] == 0.9
    assert event == admin("GET", f"/events/{event['id']}").json()
    (alert,) = incident["alerts"]
    assert (alert["severity"], alert["status"], alert["message"]) == (
        "high",
        "new",
        event["summary"],
    )
    scene.show(at(0.2, 0.6))
    (ended,) = items(admin, "/events")
    assert ended["end_reason"] == "left" and ended["ended_at"] > ended["occurred_at"]


def test_related_events_share_an_incident_and_only_worse_ones_alert(app, admin, camera):
    add_zone(admin, camera, severity="medium", dwell_seconds=5)
    worse = [[0.4, 0.1], [0.8, 0.1], [0.8, 0.35], [0.4, 0.35]]
    add_zone(admin, camera, "Vault", severity="critical", polygon=worse)
    scene = Scene(app, camera)
    scene.enter()
    scene.show(at(0.6, 0.6), seconds=6)
    scene.show(at(0.2, 0.6, 2))
    scene.show(at(0.6, 0.6, 2))
    incident = the_incident(admin)
    assert [(e["type"], e["grouped_by"]) for e in incident["events"]] == [
        ("zone_entry", "opened"),
        ("loitering", "same_object"),
        ("zone_entry", "same_camera"),
    ]
    assert incident["event_count"] == 3 and len(incident["alerts"]) == 1
    admin("PATCH", f"/incidents/{incident['id']}/status", json={"status": "investigating"})
    scene.show(at(0.6, 0.3, 3))
    incident = the_incident(admin)
    assert (incident["priority"], incident["status"]) == ("critical", "investigating")
    assert [a["status"] for a in incident["alerts"]] == ["new", "acknowledged"]
    assert incident["alerts"][0]["message"].startswith("Now critical.")
    admin("POST", f"/alerts/{incident['alerts'][0]['id']}/acknowledge")
    incident = the_incident(admin)
    assert incident["status"] == "investigating"
    assert {a["status"] for a in incident["alerts"]} == {"acknowledged"}


def test_later_events_and_closed_incidents_start_a_new_one(app, admin, camera):
    add_zone(admin, camera)
    scene = Scene(app, camera)
    scene.enter()
    scene.now += 130
    scene.enter(2)
    first, second = sorted(items(admin, "/incidents"), key=lambda i: i["number"])
    assert (first["number"], second["number"]) == (1, 2)
    admin("PATCH", f"/incidents/{second['id']}/status", json={"status": "false_positive"})
    scene.enter(3)
    assert {i["number"] for i in items(admin, "/incidents")} == {1, 2, 3}
    assert {i["number"] for i in items(admin, "/incidents", status="open")} == {1, 3}


def test_informational_events_are_only_recorded(app, admin, camera):
    add_zone(admin, camera, severity="informational")
    Scene(app, camera).enter()
    (event,) = items(admin, "/events")
    assert event["incident_id"] is None
    assert items(admin, "/incidents") == [] and items(admin, "/alerts") == []


def test_rule_changes_apply_at_once(app, admin, camera):
    zone = add_zone(admin, camera)
    scene = Scene(app, camera)
    admin("DELETE", f"/zones/{zone['id']}")
    scene.enter()
    assert items(admin, "/events") == []
    add_zone(admin, camera)
    scene.show(at(0.6, 0.6))
    (event,) = items(admin, "/events")
    admin("DELETE", f"/cameras/{camera['id']}")
    app.state.runtime.security.flush()
    kept = admin("GET", f"/events/{event['id']}").json()
    assert (kept["camera_id"], kept["zone_id"], kept["camera_name"]) == (None, None, "Gate")
    assert kept["end_reason"] == "rule_changed"


def test_handling_an_incident(app, admin, make_user, camera):
    operator, viewer = make_user("security_operator", "olga"), make_user("viewer", "vera")
    add_zone(admin, camera)
    Scene(app, camera).enter()
    incident = the_incident(operator)
    path = f"/incidents/{incident['id']}"
    summary = viewer("GET", "/alerts/summary").json()
    assert (summary["unacknowledged"], summary["open_incidents"]) == (1, 1)

    done = operator("POST", f"/alerts/{summary['newest'][0]['id']}/acknowledge").json()
    assert (done["status"], done["acknowledged_by"]) == ("acknowledged", "Olga")
    assert operator("GET", "/alerts/summary").json()["unacknowledged"] == 0
    people = {p["username"] for p in operator("GET", "/incidents/assignees").json()}
    assert people == {"root", "olga"}
    assert operator("PUT", f"{path}/assignee", json={"assignee_id": viewer.id}).status_code == 422
    assigned = operator("PUT", f"{path}/assignee", json={"assignee_id": operator.id}).json()
    assert assigned["assignee"]["username"] == "olga"
    assert [i["number"] for i in items(operator, "/incidents", mine=True)] == [1]
    assert items(admin, "/incidents", mine=True) == []
    assert operator("POST", f"{path}/notes", json={"text": "Looks odd"}).status_code == 201
    assert operator("POST", f"{path}/notes", json={"text": "  "}).status_code == 422
    confirmed = operator("POST", f"{path}/confirm").json()
    assert confirmed["confirmed_by"]["username"] == "olga"
    change = {"status": "resolved", "note": "Cleaner, now informed"}
    resolved = operator("PATCH", f"{path}/status", json=change).json()
    assert resolved["closed_at"] and resolved["alerts"][0]["status"] == "resolved"
    assert [(a["kind"], a["author_label"]) for a in resolved["activity"]] == [
        ("status", "Olga"),
        ("assignment", "Olga"),
        ("note", "Olga"),
        ("confirmation", "Olga"),
        ("status", "Olga"),
        ("note", "Olga"),
    ]
    back = operator("PATCH", f"{path}/status", json={"status": "acknowledged"})
    assert back.status_code == 409
    reopened = operator("PATCH", f"{path}/status", json={"status": "investigating"}).json()
    assert reopened["closed_at"] is None
    wrong = operator("PATCH", f"{path}/status", json={"status": "false_positive"}).json()
    assert wrong["confirmed_at"] is None
    assert operator("POST", f"{path}/confirm").status_code == 409

    entries = [a for a in items(admin, "/audit-logs") if a["action"].startswith("incidents.")]
    assert len(entries) == 7 and all(a["actor_label"] == "olga" for a in entries)
    assert "Looks odd" not in str(entries)


def test_filters(app, admin, camera, video_camera):
    add_zone(admin, camera)
    lobby = video_camera(**DETECT)
    add_zone(admin, lobby, "100% secret", severity="low")
    Scene(app, camera).enter()
    Scene(app, lobby).enter()
    now = utcnow()
    hour = timedelta(hours=1)
    for filters, expected in (
        ({"search": "secret"}, {"Lobby"}),
        ({"search": "100%"}, {"Lobby"}),
        ({"search": "%"}, {"Lobby"}),
        ({"search": "gate"}, {"Gate"}),
        ({"search": "#1"}, {"Gate"}),
        ({"priority": "low"}, {"Lobby"}),
        ({"camera_id": camera["id"]}, {"Gate"}),
        ({"since": (now - hour).isoformat()}, {"Gate", "Lobby"}),
        ({"until": (now - hour).isoformat()}, set()),
        ({"status": "resolved"}, set()),
    ):
        found = {i["camera_name"] for i in items(admin, "/incidents", **filters)}
        assert found == expected, filters
    assert len(items(admin, "/events", severity="low", type="zone_entry")) == 1
    assert len(items(admin, "/events", camera_id=lobby["id"])) == 1
    assert len(items(admin, "/alerts", severity="high", status="new")) == 1
    assert admin("GET", "/events?since=2026-01-01T00:00:00").status_code == 422


# Live messages


def test_only_people_who_may_see_incidents_hear_about_them(client, app, admin, make_user, camera):
    add_zone(admin, camera)
    roles = {
        "viewer": (["cameras.view"], "vera"),
        "security_operator": (["incidents.view"], "olga"),
    }
    sockets = []
    for role, (permissions, name) in roles.items():
        api = make_user(role, name)
        path = f"/roles/{role_id(admin, role)}/permissions"
        admin("PUT", path, json={"permissions": permissions})
        sockets.append(client.websocket_connect("/api/v1/ws"))
        socket = sockets[-1].__enter__()
        socket.send_json({"token": api.http.headers["Authorization"].removeprefix("Bearer ")})
        assert socket.receive_json()["data"] == []
    cameras_only, incidents_only = sockets
    assert cameras_only.receive_json()["channel"] == "detector.status"
    Scene(app, camera).enter()
    event = incidents_only.receive_json()
    assert (event["channel"], event["type"]) == ("events", "new")
    alert = incidents_only.receive_json()
    assert (alert["channel"], alert["data"]["severity"]) == ("alerts", "high")
    assert admin("GET", f"/incidents/{alert['data']['incident_id']}").status_code == 200
    admin("POST", f"/alerts/{alert['data']['id']}/acknowledge")
    channel = "events"
    while channel == "events":
        channel = incidents_only.receive_json()["channel"]
    assert channel == "incidents"
    # The other one has heard nothing until something about a camera happens.
    admin("POST", f"/cameras/{camera['id']}/connect")
    assert cameras_only.receive_json()["channel"] == "camera.status"
    for socket in sockets:
        socket.__exit__(None, None, None)


# Evidence, with the real vision process


@pytest.fixture
def recorded(app, admin, video_camera):
    """An entry on a running camera, with its finished evidence."""
    settings = {"evidence_before_seconds": 2, "evidence_after_seconds": 1}
    assert admin("PATCH", "/settings", json=settings).status_code == 200
    camera = video_camera(**DETECT)
    add_zone(admin, camera)
    admin("POST", f"/cameras/{camera['id']}/connect")
    wait_for_status(admin, camera, "online")
    time.sleep(2.5)
    scene = Scene(app, camera)
    scene.now -= 1.5
    scene.enter()

    def ready():
        (event,) = [e for e in items(admin, "/events") if e["model"] == "yolo-test"]
        return event if event["evidence_status"] != "pending" else None

    return wait_for(ready, 20)


def test_evidence_is_recorded_protected_and_removed(app, admin, make_user, recorded, tmp_path):
    assert (recorded["evidence_status"], recorded["evidence_error"]) == ("ready", None)
    snapshot, clip = recorded["evidence"]
    assert (snapshot["kind"], clip["kind"]) == ("snapshot", "clip")
    assert (snapshot["width"], snapshot["height"]) == (320, 240)
    operator, viewer = make_user("security_operator", "olga"), make_user("viewer", "vera")
    assert viewer("GET", f"/events/{recorded['id']}").json()["evidence"] == []

    for item, suffix in ((snapshot, ".jpg"), (clip, (".mp4", ".webm"))):
        path = f"/evidence/{item['id']}"
        shown = operator("GET", f"{path}/content")
        assert shown.headers["content-type"] == item["media_type"]
        assert shown.headers["cache-control"] == "no-store"
        assert hashlib.sha256(shown.content).hexdigest() == item["sha256"]
        assert operator("GET", f"{path}/download").status_code == 403
        download = admin("GET", f"{path}/download")
        name = download.headers["content-disposition"].split('"')[1]
        assert name.endswith(suffix)
        operator("GET", f"{path}/content")
        part = operator("GET", f"{path}/content", headers={"Range": "bytes=0-99"})
        assert part.status_code == 206 and len(part.content) == 100  # Lets players seek.
        assert client_without_login(app, f"{path}/content") == 401

    file = tmp_path / "clip.webm"
    file.write_bytes(admin("GET", f"/evidence/{clip['id']}/content").content)
    video = cv2.VideoCapture(str(file))
    frames = sum(1 for _ in iter(lambda: video.read()[0], False))
    fps = video.get(cv2.CAP_PROP_FPS)
    video.release()
    assert 2.4 <= frames / fps <= 3.2 and 7 <= fps <= 10

    listed = items(operator, "/evidence", kind="clip")
    assert clip["id"] in [e["id"] for e in listed]
    log = [(a["action"], a["actor_label"]) for a in items(admin, "/audit-logs", page_size=100)]
    assert log.count(("evidence.view", "olga")) == 2  # Once for each item, not each request.
    assert log.count(("evidence.download", "root")) == 2

    # Retention: kept while an incident asks for it, removed afterwards.
    incident = f"/incidents/{recorded['incident_id']}/keep-evidence"
    assert operator("PUT", incident, json={"keep": True}).status_code == 403
    assert admin("PUT", incident, json={"keep": True}).json()["keep_evidence"]
    admin("POST", "/surveillance/stop")
    with new_session() as db:
        month = utcnow() - timedelta(days=31)
        db.execute(update(Evidence).values(created_at=month))
        db.commit()
        evidence_service.purge(db)
    assert admin("GET", f"/evidence/{clip['id']}/content").status_code == 200
    admin("PUT", incident, json={"keep": False})
    with new_session() as db:
        evidence_service.purge(db)
    assert admin("GET", f"/evidence/{clip['id']}/content").status_code == 404
    after = admin("GET", f"/events/{recorded['id']}").json()
    assert (after["evidence_status"], after["evidence"]) == ("expired", [])
    assert not [p for p in (get_settings().storage_dir / "evidence").rglob("*") if p.is_file()]


@pytest.mark.parametrize("encoder", ENCODERS, ids=lambda e: e.codec)
def test_clips_run_in_real_time_with_uneven_pictures(tmp_path, encoder):
    """Pictures come at 10 per second, then stop for 2 seconds. The size is odd."""
    if encoder.backend == cv2.CAP_MSMF and sys.platform != "win32":
        pytest.skip("part of Windows")
    times = [i / 10 for i in range(20)] + [4 + i / 10 for i in range(20)]
    pictures = [(1000 + t, to_jpeg(picture(i, 321, 241), 90)) for i, t in enumerate(times)]
    facts = write_clip(pictures, tmp_path / "clip", (encoder,))
    assert (facts["width"], facts["height"], facts["starts_at"]) == (320, 240, 1000)
    assert [p.name for p in tmp_path.iterdir()] == [f"clip{encoder.suffix}"]
    video = cv2.VideoCapture(str(tmp_path / facts["name"]))
    frames = [f for ok, f in iter(video.read, (False, None)) if ok]
    rate = video.get(cv2.CAP_PROP_FPS)
    video.release()
    assert len(frames) / rate == pytest.approx(5.9, abs=0.3)
    # During the gap the last picture stays, and then the next one follows.
    where = [square(frames[round(t * rate)]).box[0] for t in (1.95, 3.5, 5.0)]
    assert where == pytest.approx([19 * 8 % 281, 19 * 8 % 281, 30 * 8 % 281], abs=9)


def test_a_clip_is_finished_even_if_its_zone_is_removed_meanwhile(tmp_path):
    reports = []
    recorder = Recorder(reports.append)
    recorder.configure({"seconds": 4, "cameras": ["a"]})
    start = time.time()

    def play(until):
        while (now := time.time()) < start + until:
            recorder.add("a", picture(round((now - start) * 10)), now)
            time.sleep(0.05)

    play(1)
    request = {"event_id": "e", "camera_id": "a", "at": start + 1, "before": 1, "after": 1}
    recorder.capture(request | {"path": str(tmp_path / "e")})
    play(1.2)
    recorder.configure({"seconds": 4, "cameras": []})
    play(3)
    wait_for(lambda: len(reports) == 2)
    snapshot, clip = reports
    assert snapshot["kind"] == "snapshot" and "file" in snapshot
    assert clip["file"]["ends_at"] - clip["file"]["starts_at"] == pytest.approx(2, abs=0.3)
    assert recorder._pictures == {}  # Nothing is kept longer than needed.


def test_no_encoder_is_reported(tmp_path):
    pictures = [(t, to_jpeg(picture(t), 90)) for t in range(3)]
    with pytest.raises(ValueError, match="encoder_missing"):
        write_clip(pictures, tmp_path / "clip", (Encoder(cv2.CAP_FFMPEG, "????", ".x", "x"),))


def client_without_login(app, path):
    from fastapi.testclient import TestClient

    return TestClient(app).get(f"/api/v1{path}").status_code


def test_missing_pictures_are_reported(app, admin, camera, monkeypatch):
    settings = {"evidence_before_seconds": 0, "evidence_after_seconds": 1}
    admin("PATCH", "/settings", json=settings)
    add_zone(admin, camera)
    monkeypatch.setattr(security_monitor, "EVIDENCE_TIMEOUT", 0.0)
    Scene(app, camera).enter()  # The camera never delivered a picture, nor is a process running.
    with new_session() as db:
        time.sleep(0.05)
        evidence_service.fail_unfinished(db, utcnow())
    (event,) = items(admin, "/events")
    assert (event["evidence_status"], event["evidence_error"]) == ("failed", "interrupted")


def test_start_up_closes_what_a_crash_left(app, admin, camera):
    add_zone(admin, camera)
    Scene(app, camera).enter()
    stray = get_settings().storage_dir / "evidence/2026/01/01/stray.part.webm"
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b"x")
    with new_session() as db:
        evidence_service.clean_up(db)
    (event,) = items(admin, "/events")
    assert (event["end_reason"], event["evidence_status"]) == ("unknown", "failed")
    assert not stray.exists()


def test_old_events_and_their_incidents_are_removed(app, admin, camera):
    add_zone(admin, camera)
    scene = Scene(app, camera)
    scene.enter()
    scene.now += 200
    scene.enter(2)
    old = utcnow() - timedelta(days=200)
    with new_session() as db:
        first = db.scalar(select(Incident).where(Incident.number == 1))
        first.last_event_at = first.first_event_at = old
        db.execute(
            update(DetectionEvent)
            .where(DetectionEvent.incident_id == first.id)
            .values(occurred_at=old)
        )
        db.commit()
        evidence_service.purge(db)
    assert [i["number"] for i in items(admin, "/incidents")] == [2]
    assert len(items(admin, "/events")) == len(items(admin, "/alerts")) == 1


def test_a_failing_write_does_not_stop_later_ones(app, admin, camera, monkeypatch):
    add_zone(admin, camera)
    calls = count()
    original = security_monitor.summary

    def fail_once(finding):
        if next(calls) == 0:
            raise RuntimeError("disk trouble")
        return original(finding)

    monkeypatch.setattr(security_monitor, "summary", fail_once)
    scene = Scene(app, camera)
    scene.enter()
    scene.enter(2)
    assert [e["track_number"] for e in items(admin, "/events")] == [2]


# Email


class MailServer:
    """Accepts mail like an SMTP server on this computer."""

    def __init__(self):
        import socket

        self.mails, self._socket = [], socket.create_server(("127.0.0.1", 0))
        self.port = self._socket.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                connection, _ = self._socket.accept()
            except OSError:
                return
            with connection, connection.makefile("rb") as lines:
                connection.sendall(b"220 test\r\n")
                for line in lines:
                    word = line[:4].upper()
                    if word == b"DATA":
                        connection.sendall(b"354 go\r\n")
                        body = b"".join(iter(lines.readline, b".\r\n"))
                        self.mails.append(message_from_bytes(body))
                    connection.sendall(b"221 bye\r\n" if word == b"QUIT" else b"250 ok\r\n")
                    if word == b"QUIT":
                        break


@pytest.fixture
def mail_server(monkeypatch):
    server = MailServer()
    monkeypatch.setenv("IG_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("IG_SMTP_PORT", str(server.port))
    monkeypatch.setenv("IG_SMTP_SECURITY", "none")
    monkeypatch.setenv("IG_PUBLIC_URL", "https://guard.example/")
    get_settings.cache_clear()
    yield server
    server._socket.close()


def test_emails_go_to_those_who_asked(mail_server, app, admin, make_user, camera):
    make_user("security_operator", "olga")
    vera = make_user("viewer", "vera")
    assert admin("PUT", "/auth/preferences", json={"email_alerts_from": "high"}).status_code == 204
    assert vera("PUT", "/auth/preferences", json={"email_alerts_from": "critical"}).status_code
    me = admin("GET", "/auth/me").json()
    assert (me["email_alerts_from"], me["email_available"]) == ("high", True)
    add_zone(admin, camera)
    Scene(app, camera).enter()
    app.state.runtime.security.mailer.flush()
    (mail,) = mail_server.mails
    assert mail["To"] == "root@example.com"
    assert "[High] Restricted zone entry: Lab, Gate" in mail["Subject"]
    text = mail.get_payload(decode=True).decode()
    assert f"https://guard.example/incidents/{the_incident(admin)['id']}" in text
    assert "A person has not checked it yet." in text


def test_a_dead_mail_server_changes_nothing(monkeypatch, mail_server, app, admin, camera, caplog):
    from app.services import email_service

    monkeypatch.setattr(email_service, "RETRY_SECONDS", 0.01)
    mail_server._socket.close()
    admin("PUT", "/auth/preferences", json={"email_alerts_from": "low"})
    add_zone(admin, camera)
    Scene(app, camera).enter()
    app.state.runtime.security.mailer.flush()
    assert len(items(admin, "/alerts")) == 1
    assert "sending an email failed" in caplog.text and "root@" not in caplog.text


def test_email_is_off_by_default(admin):
    me = admin("GET", "/auth/me").json()
    assert (me["email_alerts_from"], me["email_available"]) == (None, False)


def test_migrating_keeps_every_row(tmp_path, monkeypatch):
    """SQLite rebuilds tables to change them, which must not delete what refers to them."""
    from alembic import command

    from tests.conftest import use_database
    from tests.test_system import ALEMBIC

    use_database(monkeypatch, tmp_path / "old.db")
    command.upgrade(ALEMBIC, "0003")
    now = "2026-01-01 00:00:00"
    role, user, session = (uuid.uuid4().hex for _ in range(3))
    from app.database.session import get_engine

    with get_engine().begin() as db:
        db.exec_driver_sql(
            "INSERT INTO roles (id, key, name, description, is_system, created_at, updated_at) "
            f"VALUES ('{role}', 'r', 'R', '', 1, '{now}', '{now}')"
        )
        db.exec_driver_sql(
            "INSERT INTO users (id, email, username, full_name, role_id, is_active, "
            f"failed_login_count, created_at, updated_at) VALUES ('{user}', 'e', 'u', 'U', "
            f"'{role}', 1, 0, '{now}', '{now}')"
        )
        db.exec_driver_sql(
            "INSERT INTO user_sessions (id, user_id, token_hash, expires_at, created_at, "
            f"updated_at) VALUES ('{session}', '{user}', 'x', '{now}', '{now}', '{now}')"
        )
    for step, revision in ((command.upgrade, "head"), (command.downgrade, "0003")):
        step(ALEMBIC, revision)
        with get_engine().connect() as db:
            assert db.exec_driver_sql("SELECT count(*) FROM user_sessions").scalar() == 1
            assert db.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
