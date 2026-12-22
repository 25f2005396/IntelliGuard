"""Suggested movements between cameras, and enrolled people."""

import os
import time
import uuid
from datetime import timedelta
from importlib.util import find_spec
from pathlib import Path

import cv2
import numpy as np
import pytest
from sqlalchemy import select, text, update

from app.core.config import get_settings
from app.database.base import utcnow
from app.database.session import new_session
from app.models import AuthorizedIdentity, FaceEmbedding, TrackAssociation
from app.services import association_service, identity_service
from app.vision.appearance import LENGTH, describe, similarity
from app.vision.models import FACE_DETECTOR, FACE_RECOGNIZER
from tests.conftest import error_code
from tests.test_cameras import add_camera, network

MODELS_DIR = Path(get_settings().models_dir)
JPEG = cv2.imencode(".jpg", np.full((60, 30, 3), 90, np.uint8))[1].tobytes()


def clothes(upper, lower):
    picture = np.full((200, 80, 3), 128, np.uint8)
    picture[30:100], picture[100:] = upper, lower
    return picture


RED_BLUE = clothes((30, 30, 200), (180, 60, 20))
GREEN_GREY = clothes((40, 170, 40), (90, 90, 90))


def test_colours_compare_by_place():
    numbers = describe(RED_BLUE)
    assert numbers.shape == (LENGTH,) and numbers.sum() == pytest.approx(1)
    darker = describe((RED_BLUE * 0.8).astype(np.uint8))
    assert similarity(numbers, darker) > 0.8
    assert similarity(numbers, describe(GREEN_GREY)) < 0.3
    swapped = describe(clothes((180, 60, 20), (30, 30, 200)))
    assert similarity(numbers, swapped) < 0.5


@pytest.fixture
def cameras(admin):
    return [add_camera(admin, network(f"rtsp://10.0.0.{i}/live"), name=f"C{i}") for i in range(3)]


def link(admin, a, b, **fields):
    body = {"from_camera_id": a["id"], "to_camera_id": b["id"], "max_seconds": 60} | fields
    return admin("POST", "/camera-links", json=body)


class Walker:
    """Someone seen by one camera after another."""

    def __init__(self, app, clothing=RED_BLUE):
        self.people = app.state.runtime.associations
        self.colours = describe(clothing).tolist()

    def visit(self, camera, start, number=1, seconds=5):
        session, matches = str(uuid.uuid4()), []
        base = {"camera_id": camera["id"], "session_id": session}
        for second in range(seconds):
            at = start + second
            look = {"number": number, "at": at, "colours": self.colours, "size": 100 + second}
            matches += self.people.look(base | look, JPEG)
            self.people.observe(
                base | {"captured_at": at, "tracks": [{"number": number, "lost": False}]}
            )
        self.people.observe(base | {"captured_at": start + seconds, "tracks": []})
        return matches


def test_a_similar_person_within_the_time_is_suggested_and_reviewed(app, admin, cameras, make_user):
    a, b, c = cameras
    assert link(admin, a, b).status_code == link(admin, b, c).status_code == 201
    now, walker = time.time() - 200, Walker(app)
    assert walker.visit(a, now) == []
    assert Walker(app, GREEN_GREY).visit(b, now + 10, number=7) == []
    (match,) = walker.visit(b, now + 20, number=2)
    assert (match.from_number, match.to_number, match.status) == (1, 2, "possible")
    walker.visit(c, now + 60, number=3)
    page = admin("GET", "/associations").json()
    assert page["total"] == 2
    first = page["items"][1]
    assert (first["from_camera"], first["to_camera"]) == ("C0", "C1")
    way = admin("GET", f"/associations/{match.id}/sequence").json()
    assert [w["to_camera"] for w in way] == ["C1", "C2"]
    path = f"/associations/{match.id}"
    assert admin("GET", f"{path}/pictures/from").content == JPEG
    operator = make_user("security_operator", "olga")
    done = operator("PUT", f"{path}/review", json={"status": "rejected"}).json()
    assert (done["status"], done["reviewed_by"]) == ("rejected", "Olga")
    assert len(admin("GET", f"/associations/{page['items'][0]['id']}/sequence").json()) == 1
    audit = admin("GET", "/audit-logs", params={"action": "associations.review"}).json()
    assert audit["items"][0]["details"] == {"status": {"from": "possible", "to": "rejected"}}


def test_nobody_is_suggested_without_a_link_too_late_or_against_its_direction(app, admin, cameras):
    a, b, c = cameras
    link(admin, a, b, max_seconds=20, both_ways=False)
    now, walker = time.time() - 500, Walker(app)
    walker.visit(a, now)
    assert walker.visit(c, now + 10) == []
    assert walker.visit(b, now + 40) == []
    assert walker.visit(a, now + 50) == []


def test_links_are_checked(admin, cameras):
    a, b, _ = cameras
    made = link(admin, a, b).json()
    assert link(admin, b, a).status_code == 409
    assert link(admin, a, a).status_code == 422
    assert link(admin, a, b, min_seconds=60, max_seconds=60).status_code == 422
    assert admin("DELETE", f"/camera-links/{made['id']}").status_code == 204
    link(admin, a, b)
    admin("DELETE", f"/cameras/{b['id']}")
    assert admin("GET", "/camera-links").json() == []


def test_old_matches_and_their_pictures_are_removed(app, admin, cameras):
    a, b, _ = cameras
    link(admin, a, b)
    walker, now = Walker(app), time.time() - 100
    walker.visit(a, now)
    (match,) = walker.visit(b, now + 20)
    folder = get_settings().storage_dir / "associations"
    assert len(list(folder.iterdir())) == 2
    with new_session() as db:
        db.execute(update(TrackAssociation).values(appeared_at=utcnow() - timedelta(days=400)))
        db.commit()
        for path in folder.iterdir():
            os.utime(path, (1, 1))
        association_service.purge(db)
        assert db.get(TrackAssociation, match.id) is None
    assert list(folder.iterdir()) == []


# Enrolled people

FACE = np.eye(128, dtype=np.float32)[0]


def consent(**fields):
    now = utcnow()
    body = {
        "name": "Ada Example",
        "consent_given": True,
        "consent_note": "Signed form in folder 12",
        "consent_at": now.isoformat(),
        "expires_at": (now + timedelta(days=90)).isoformat(),
    }
    return body | fields


@pytest.fixture
def faces_on(admin, monkeypatch):
    monkeypatch.setattr("app.services.detection_service.require_face_models", lambda: None)
    assert admin("PATCH", "/settings", json={"face_recognition": True}).status_code == 200


@pytest.fixture
def ada(app, admin, monkeypatch, faces_on):
    monkeypatch.setattr(
        app.state.runtime.supervisor, "enrol", lambda *_: {"ok": True, "face": FACE.tolist()}
    )
    person = admin("POST", "/identities", json=consent()).json()
    done = admin("POST", f"/identities/{person['id']}/portraits", content=JPEG)
    assert done.status_code == 201 and done.json()["portraits"] == 1
    return done.json()


def look(app, camera, face, number=1, session=None):
    data = {"camera_id": camera["id"], "session_id": session or str(uuid.uuid4())}
    app.state.runtime.identities.look(
        data | {"number": number, "at": time.time(), "face": list(map(float, face))}
    )
    return data["session_id"]


def test_face_recognition_is_off_and_needs_its_models(admin, tmp_path, monkeypatch):
    assert admin("GET", "/settings").json()["face_recognition"] is False
    monkeypatch.setattr(get_settings(), "models_dir", tmp_path)
    assert admin("PATCH", "/settings", json={"face_recognition": True}).status_code == 409


def test_consent_is_required_and_must_be_valid(admin):
    past = (utcnow() - timedelta(days=1)).isoformat()
    for wrong in ({"consent_given": False}, {"consent_note": ""}, {"expires_at": past}):
        assert admin("POST", "/identities", json=consent(**wrong)).status_code == 422


def test_only_enrolled_faces_leave_a_trace(app, admin, cameras, ada):
    stranger = np.eye(128)[5]
    look(app, cameras[0], stranger)
    assert admin("GET", "/identity-sightings").json()["total"] == 0
    alike = 0.8 * FACE + 0.6 * np.eye(128)[1]
    session = look(app, cameras[0], alike, number=4)
    look(app, cameras[0], 0.6 * FACE + 0.8 * np.eye(128)[1], number=4, session=session)
    (seen,) = admin("GET", "/identity-sightings").json()["items"]
    assert (seen["identity_name"], seen["track_number"], seen["similarity"]) == (
        "Ada Example",
        4,
        0.8,
    )
    assert app.state.runtime.identities.names(session) == {4: ("Ada Example", pytest.approx(0.8))}
    path = f"/identity-sightings/{seen['id']}/review"
    assert admin("PUT", path, json={"status": "confirmed"}).json()["reviewed_by"] == "Root Admin"
    # Recognition raises nothing by itself.
    assert admin("GET", "/events").json()["total"] == 0


def test_face_data_is_encrypted_and_never_returned(app, admin, ada):
    with new_session() as db:
        stored = db.scalar(select(FaceEmbedding.encrypted_numbers))
    assert "numbers" not in stored and stored.startswith("gAAAA")
    assert "numbers" not in admin("GET", "/identities").text
    files = [p for p in get_settings().storage_dir.rglob("*") if p.is_file()]
    assert files == []
    labels = [a["target_label"] for a in admin("GET", "/audit-logs").json()["items"]]
    assert not any("Ada" in (label or "") for label in labels)


def test_removing_someone_removes_everything(app, admin, cameras, ada):
    look(app, cameras[0], FACE)
    assert admin("DELETE", f"/identities/{ada['id']}").status_code == 204
    session = look(app, cameras[0], FACE)
    assert app.state.runtime.identities.names(session) == {}
    with new_session() as db:
        for table in ("authorized_identities", "face_embeddings", "identity_sightings"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_faces_are_forgotten_when_consent_runs_out(app, admin, cameras, ada):
    with new_session() as db:
        db.execute(update(AuthorizedIdentity).values(expires_at=utcnow() - timedelta(seconds=1)))
        db.commit()
        assert identity_service.purge(db) is True
        assert db.scalar(select(FaceEmbedding.id)) is None
    app.state.runtime.identities.reload()
    look(app, cameras[0], FACE)
    assert admin("GET", "/identity-sightings").json()["total"] == 0


def test_switching_recognition_off_stops_it_at_once(app, admin, cameras, ada):
    session = look(app, cameras[0], FACE)
    admin("PATCH", "/settings", json={"face_recognition": False})
    assert app.state.runtime.identities.names(session) == {}
    look(app, cameras[0], FACE)
    assert admin("GET", "/identity-sightings").json()["total"] == 1


needs_faces = pytest.mark.skipif(
    not all((MODELS_DIR / m.filename).is_file() for m in (FACE_DETECTOR, FACE_RECOGNIZER)),
    reason="the face models are not installed: python -m app.cli download-model",
)


@pytest.mark.xdist_group("model")
@needs_faces
def test_a_real_portrait_is_enrolled_through_the_vision_process(app, admin, faces_on):
    folder = Path(find_spec("ultralytics").submodule_search_locations[0])
    photo = cv2.imread(str(folder / "assets" / "zidane.jpg"))
    person = admin("POST", "/identities", json=consent()).json()
    path = f"/identities/{person['id']}/portraits"

    def send(picture):
        return admin("POST", path, content=cv2.imencode(".jpg", picture)[1].tobytes())

    both = send(photo)
    assert error_code(both) == "invalid" and "several" in both.text
    assert "No clear face" in send(np.full((300, 300, 3), 90, np.uint8)).text
    assert "not a picture" in admin("POST", path, content=b"hello").text
    one = send(photo[:, 640:])
    assert one.status_code == 201 and one.json()["portraits"] == 1
