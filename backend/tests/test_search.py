"""Searching stored records in plain language, and the analysis of an incident."""

import re
import uuid

import pytest

from app.database.base import utcnow
from app.database.session import new_session
from app.models import DetectionEvent
from tests.test_cameras import add_camera, network
from tests.test_rules import at
from tests.test_security import Scene, add_zone, camera, items, the_incident  # noqa: F401


def ask(api, text, **more):
    response = api("POST", "/intelligence/search", json={"text": text} | more)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def filled(app, admin, camera):
    """Two cameras with an entry each, one of them a day earlier."""
    hall = add_camera(
        admin, network("rtsp://10.0.0.6/live"), name="Hall", detection={"enabled": True}
    )
    add_zone(admin, camera, dwell_seconds=3)
    add_zone(admin, hall, "Archive", severity="critical")
    scene = Scene(app, camera)
    scene.enter()
    scene.show(at(0.6, 0.6), seconds=4)
    earlier = Scene(app, hall)
    earlier.now -= 86_400
    earlier.enter(7)
    return camera, hall


def test_questions_find_only_matching_records(admin, filled):
    first, _ = filled
    found = ask(admin, "Show people entering the laboratory")
    assert [u["field"] for u in found["understood"]] == ["rule_names", "event_types", "objects"]
    assert [e["rule_name"] for e in found["events"]] == ["Lab"]
    assert ask(admin, "restricted zone entries")["total"] == 2
    found = ask(admin, "Show cameras that recorded loitering events")
    assert [(c["camera_name"], c["events"]) for c in found["cameras"]] == [(first["name"], 1)]
    found = ask(admin, "Find critical incidents")
    assert [i["camera_name"] for i in found["incidents"]] == ["Hall"]
    assert found["incidents"][0]["event_count"] == 1
    assert ask(admin, "person 7")["total"] == 1
    assert ask(admin, "false alarms")["total"] == 0
    assert ask(admin, "events with available video evidence")["total"] == 0
    assert ask(admin, "events without evidence")["total"] == 3
    recent = ask(admin, "restricted zone entries in the last 2 hours")
    assert recent["total"] == 1
    assert ask(admin, "events before 1 January 2020")["total"] == 0


def test_an_unknown_place_gives_no_results_but_an_explanation(admin, filled):
    found = ask(admin, "incidents at camera 9")
    assert found["total"] == 0 and "No camera is called “9”" in found["problems"][0]


def test_filters_can_be_changed_and_sent_back(admin, filled):
    found = ask(admin, "people entering the laboratory", page_size=1)
    filters = found["filters"] | {"rule_names": []}
    again = admin(
        "POST", "/intelligence/search", json={"filters": filters, "page": 2, "page_size": 1}
    ).json()
    assert (again["total"], again["page"], len(again["events"])) == (2, 2, 1)
    for wrong in ({}, {"text": ""}, {"filters": {"sql": "1"}}, {"filters": {"target": "users"}}):
        assert admin("POST", "/intelligence/search", json=wrong).status_code == 422


def test_times_of_day_follow_the_configured_timezone(app, admin, camera):
    add_zone(admin, camera)
    Scene(app, camera).enter()
    with new_session() as db:
        db.query(DetectionEvent).one().occurred_at = utcnow().replace(hour=17, minute=0)
        db.commit()
    assert ask(admin, "events after 10 pm")["total"] == 0
    admin("PATCH", "/settings", json={"timezone": "Asia/Kolkata"})  # 22:30 there.
    assert ask(admin, "events after 10 pm")["total"] == 1


def test_descriptions_are_searched_and_ranked(admin):
    for title, text in (
        ("Broken lock", "The back door did not close"),
        ("Delivery", "A driver was unloading boxes at the dock"),
        ("Lost child", "Found near the entrance"),
    ):
        body = {"title": title, "description": text, "priority": "low"}
        admin("POST", "/incidents", json=body | {"occurred_at": utcnow().isoformat()})
    found = ask(admin, "incidents about someone who unloads a box")
    assert found["incidents"][0]["title"] == "Delivery"
    assert "Lost child" not in [i["title"] for i in found["incidents"]]
    assert ask(admin, "incidents about helicopters")["total"] == 0


def test_words_cannot_change_the_query(admin, filled):
    before = ask(admin, "incidents")["total"]
    for text in ("incidents' OR 1=1 --", "events %", "events _____", "'; DROP TABLE incidents; --"):
        assert ask(admin, text)["total"] <= 3
    assert ask(admin, "incidents")["total"] == before


# The investigator


def analyse(api, incident_id):
    response = api("GET", f"/intelligence/incidents/{incident_id}/analysis")
    assert response.status_code == 200, response.text
    return response.json()


def test_the_analysis_uses_only_records(app, admin, camera):
    add_zone(admin, camera, dwell_seconds=3)
    scene = Scene(app, camera)
    scene.enter()
    scene.show(at(0.6, 0.6, confidence=0.4), seconds=4)
    scene.show(at(0.2, 0.6))
    incident = the_incident(admin)
    note = {"text": "Called the guard"}
    admin("POST", f"/incidents/{incident['id']}/notes", json=note)
    result = analyse(admin, incident["id"])
    known = {e["id"] for e in incident["events"]} | {incident["id"]}
    known |= {a["id"] for a in the_incident(admin)["activity"]}
    parts = ("summary", "observations", "rules", "confidence", "interpretations", "review_steps")
    statements = [s for part in parts for s in result[part]]
    assert all(s["sources"] for s in statements)
    assert {source["id"] for s in statements for source in s["sources"]} <= known
    assert {t["source"]["id"] for t in result["timeline"]} <= known
    assert "2 events were recorded" in result["summary"][0]["text"]
    assert "No person has confirmed it" in result["summary"][-1]["text"]
    assert [t["kind"] for t in result["timeline"]].count("end") == 2
    assert any("Called the guard" in t["text"] for t in result["timeline"])
    assert all(s["basis"] == "fact" for s in result["summary"] + result["rules"])
    assert all(s["basis"] == "interpretation" for s in result["interpretations"])
    steps = " ".join(s["text"] for s in result["review_steps"])
    assert "Acknowledge" in steps and "detector was not sure" in steps and "Assign" in steps
    everything = str(result).lower()
    assert not re.search(r"\b(criminal|burglar|thief|malicious|suspicious|intends)\b", everything)


def test_the_steps_follow_the_state(app, admin, camera):
    add_zone(admin, camera)
    Scene(app, camera).enter()
    incident = the_incident(admin)
    path = f"/incidents/{incident['id']}"
    admin(
        "PUT",
        f"{path}/assignee",
        json={"assignee_id": admin("GET", "/auth/me").json()["user"]["id"]},
    )
    admin("POST", f"{path}/confirm")
    steps = " ".join(s["text"] for s in analyse(admin, incident["id"])["review_steps"])
    assert "Acknowledge" not in steps and "Assign" not in steps and "Exempt the evidence" in steps


def test_incidents_nearby_are_related(app, admin, camera):
    add_zone(admin, camera)
    scene = Scene(app, camera)
    scene.enter()
    scene.now += 600
    scene.enter(2)
    scene.now += 100_000
    scene.enter(3)
    first = min(items(admin, "/incidents"), key=lambda i: i["number"])
    assert [r["number"] for r in analyse(admin, first["id"])["related"]] == [2]


def test_an_incident_opened_by_hand_can_be_analysed(admin):
    body = {"title": "Lost key", "priority": "low", "occurred_at": utcnow().isoformat()}
    incident = admin("POST", "/incidents", json=body | {"description": "At the desk"}).json()
    result = analyse(admin, incident["id"])
    assert "opened this incident by hand" in result["summary"][0]["text"]
    assert result["evidence"] == [] and result["confidence"] == []
    unknown = admin("GET", f"/intelligence/incidents/{uuid.uuid4()}/analysis")
    assert unknown.status_code == 404


def test_viewers_get_no_evidence(app, admin, client, make_user, camera):
    add_zone(admin, camera)
    Scene(app, camera).enter()
    viewer = make_user("viewer", "vera")
    result = analyse(viewer, the_incident(admin)["id"])
    assert result["evidence"] is None
    assert any("cannot view evidence" in text for text in result["limitations"])
