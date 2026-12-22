"""Floor plans, and movement added up into totals."""

import io
import uuid
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from PIL import Image

from app.core.config import get_settings
from app.database.base import utcnow
from app.database.session import new_session
from app.models import MovementTotal, TrackedObject, TrackingSession
from app.rules.occupancy import COLUMNS, contains_all, summarise
from app.services import movement_service
from tests.conftest import error_code
from tests.test_cameras import add_camera, network
from tests.test_security import Scene, add_zone, camera, the_incident  # noqa: F401

SQUARE = [[0.5, 0.0], [1.0, 0.0], [1.0, 1.0], [0.5, 1.0]]


def picture(size=(600, 400), kind="PNG", color=(200, 30, 30)):
    data = io.BytesIO()
    Image.new("RGB", size, color).save(data, kind)
    return data.getvalue()


# Adding up


def test_time_is_counted_where_it_was_spent():
    walk = (1000.0, [[0, 0.1, 0.5], [10, 0.1, 0.5], [20, 0.9, 0.5]])
    result = summarise([walk], 1000, 1800, {"z": SQUARE})
    assert result.seconds == result.dwell.sum() == 21
    assert (result.tracks, result.peak) == (1, 1)
    start = 9 * COLUMNS + 3
    assert result.dwell[start] >= 11 and result.visits[start] == 1
    assert result.zones["z"].visits == 1 and result.zones["z"].seconds == 6


def test_periods_share_a_long_track_without_counting_it_twice():
    long = (1000.0, [[0, 0.7, 0.5], [3000, 0.7, 0.5]])
    first = summarise([long], 1000, 1800, {"z": SQUARE})
    second = summarise([long], 2800, 1800, {"z": SQUARE})
    assert (first.tracks, second.tracks) == (1, 0)
    assert first.seconds + second.seconds == 3001
    assert (first.zones["z"].visits, second.zones["z"].visits) == (1, 0)


def test_the_peak_needs_people_at_the_same_time():
    def stay(start, end):
        return (start, [[0, 0.7, 0.5], [end - start, 0.7, 0.5]])

    result = summarise([stay(0, 10), stay(5, 15), stay(20, 30)], 0, 1800, {"z": SQUARE})
    assert result.peak == 2 and result.zones["z"].peak == 2 and result.tracks == 3


def test_short_and_empty_tracks():
    result = summarise([(10.2, [[0, 0.5, 1.0]]), (11.0, [])], 0, 1800, {})
    assert result.tracks == 1 and result.seconds == 1
    assert summarise([(5000.0, [[0, 0.5, 0.5]])], 0, 1800, {}).seconds == 0


def test_many_points_agree_with_one_by_one():
    from app.rules.geometry import contains

    shape = ((0.1, 0.2), (0.8, 0.1), (0.5, 0.5), (0.9, 0.9), (0.2, 0.8))
    x, y = np.random.default_rng(1).random((2, 500))
    one_by_one = [contains(shape, p) for p in zip(x, y, strict=True)]
    assert contains_all(shape, x, y).tolist() == one_by_one


# Heatmaps


def walks(camera_id, start, count=8, minutes=30, class_name="person", session=True):
    """People who each stay ten seconds, and a camera that watches the whole time."""
    with new_session() as db:
        own = uuid.uuid4()
        end = start + timedelta(minutes=minutes)
        db.add(
            TrackingSession(
                id=own, camera_id=uuid.UUID(camera_id), model="m", started_at=start, ended_at=end
            )
        )
        db.flush()
        for n in range(count):
            seen = start + timedelta(seconds=60 * n)
            db.add(
                TrackedObject(
                    session_id=own,
                    camera_id=uuid.UUID(camera_id),
                    track_number=n + 1,
                    class_name=class_name,
                    status="ended",
                    first_seen_at=seen,
                    last_seen_at=seen + timedelta(seconds=9),
                    best_confidence=0.9,
                    mean_confidence=0.9,
                    path=[[0, 0.7, 0.5], [9, 0.7, 0.5]],
                )
            )
        db.commit()


def heatmap(api, camera_id, since, until, **more):
    query = {"camera_id": camera_id, "since": since.isoformat(), "until": until.isoformat()}
    return api("GET", "/analytics/heatmaps", params=query | more)


@pytest.fixture
def yesterday():
    return utcnow().replace(hour=10, minute=0, second=0, microsecond=0) - timedelta(days=1)


def test_stored_totals_say_the_same_as_the_tracks(admin, camera, yesterday):
    add_zone(admin, camera, polygon=SQUARE)
    walks(camera["id"], yesterday)
    ask = (admin, camera["id"], yesterday, yesterday + timedelta(hours=2))
    before = heatmap(*ask).json()["current"]
    assert before["tracks"] == 8 and before["observed_seconds"] == 1800 and before["peak"] == 1
    assert before["average"] == pytest.approx(80 / 1800, abs=0.001)
    assert sum(before["dwell"]) == 80 and sum(before["visits"]) == 8
    (zone,) = before["zones"]
    assert (zone["name"], zone["visits"], zone["seconds_per_visit"]) == ("Lab", 8, 10)
    with new_session() as db:
        assert movement_service.store_finished(db) == 1
        assert movement_service.store_finished(db) == 0  # Only once.
        db.query(TrackedObject).delete()
        db.query(TrackingSession).delete()
        db.commit()
    assert heatmap(*ask).json()["current"] == before


def test_what_is_going_on_now_is_included(admin, camera):
    now = utcnow().replace(microsecond=0)
    walks(camera["id"], now - timedelta(minutes=9), count=6, minutes=9)
    with new_session() as db:
        movement_service.store_finished(db)
    found = heatmap(admin, camera["id"], now - timedelta(hours=1), now).json()["current"]
    assert found["tracks"] == 6


def test_few_tracks_are_not_drawn(admin, camera, yesterday):
    walks(camera["id"], yesterday, count=4)
    found = heatmap(admin, camera["id"], yesterday, yesterday + timedelta(hours=1)).json()
    assert found["current"]["too_few"] and found["current"]["dwell"] == []
    assert found["current"]["tracks"] == 4 and found["min_tracks"] == 5


def test_periods_are_compared_and_subjects_kept_apart(admin, camera, yesterday):
    walks(camera["id"], yesterday, count=9)
    walks(camera["id"], yesterday - timedelta(days=1), count=6)
    walks(camera["id"], yesterday + timedelta(hours=1), count=7, class_name="car")
    ask = (admin, camera["id"], yesterday, yesterday + timedelta(hours=3))
    found = heatmap(*ask, compare=True).json()
    assert (found["current"]["tracks"], found["previous"]["tracks"]) == (9, 6)
    assert found["current"]["observed_seconds"] == 3600
    assert heatmap(*ask, subject="vehicle").json()["current"]["tracks"] == 7


def test_hours_are_local_even_with_half_hour_offsets(admin, camera):
    admin("PATCH", "/settings", json={"timezone": "Asia/Kolkata"})
    start = datetime(2026, 1, 1, 4, 30, tzinfo=UTC)  # 10:00 there.
    with new_session() as db:
        for number in range(2):
            db.add(
                MovementTotal(
                    camera_id=uuid.UUID(camera["id"]),
                    starts_at=start + timedelta(minutes=30 * number),
                    minutes=30,
                    subject="person",
                    observed_seconds=1800,
                    tracks=5,
                    seconds=900,
                    peak=2,
                    cells=[[5], [900], [5]],
                    zones={},
                )
            )
        db.commit()
    found = heatmap(admin, camera["id"], start, start + timedelta(hours=2)).json()["current"]
    busy = [h for h in found["hours"] if h["average"] is not None]
    assert [(h["hour"], h["average"], h["observed_seconds"]) for h in busy] == [(10, 0.5, 3600)]


def test_old_totals_are_removed_and_wrong_questions_refused(admin, camera, yesterday):
    walks(camera["id"], yesterday)
    with new_session() as db:
        movement_service.store_finished(db)
        old = yesterday - timedelta(days=get_settings().analytics_retention_days)
        db.query(MovementTotal).filter_by(subject="person").one().starts_at = old
        db.commit()
        movement_service.store_finished(db)
        assert db.query(MovementTotal).filter(MovementTotal.starts_at <= old).count() == 0
    now = utcnow()
    assert heatmap(admin, camera["id"], now, now).status_code == 422
    assert heatmap(admin, camera["id"], now - timedelta(days=200), now).status_code == 422
    assert heatmap(admin, uuid.uuid4(), yesterday, now).status_code == 404


# Floor plans


@pytest.fixture
def plan(admin):
    response = admin("POST", "/floor-plans", json={"name": "Ground floor", "level": 0})
    assert response.status_code == 201, response.text
    return response.json()


def place(camera_id, **more):
    return {"camera_id": camera_id, "x": 0.2, "y": 0.3} | more


def test_a_plan_keeps_only_the_pixels_of_its_picture(admin, plan):
    path = f"/floor-plans/{plan['id']}/picture"
    assert admin("GET", path).status_code == 404
    data = io.BytesIO()
    exif = Image.Exif()
    exif[0x010E] = "secret note"
    Image.new("RGB", (4000, 1000), "white").save(data, "JPEG", exif=exif)
    saved = admin("PUT", path, content=data.getvalue())
    assert saved.status_code == 200, saved.text
    assert (saved.json()["width"], saved.json()["height"]) == (3000, 750)
    response = admin("GET", path)
    assert response.headers["content-type"] == "image/png"
    assert b"secret note" not in response.content
    folder = get_settings().storage_dir / "floor-plans"
    admin("PUT", path, content=picture())
    assert len(list(folder.iterdir())) == 1
    admin("DELETE", f"/floor-plans/{plan['id']}")
    assert not list(folder.iterdir())


@pytest.mark.parametrize(
    "data", [b"", b"no picture", b"<svg xmlns='http://www.w3.org/2000/svg'/>", picture()[:200]]
)
def test_other_files_are_refused(admin, plan, data):
    response = admin("PUT", f"/floor-plans/{plan['id']}/picture", content=data)
    assert response.status_code == 422, response.text


def test_huge_pictures_are_refused_before_unpacking(admin, plan):
    huge = Image.new("1", (20_000, 20_000))
    data = io.BytesIO()
    huge.save(data, "PNG")
    path = f"/floor-plans/{plan['id']}/picture"
    assert admin("PUT", path, content=data.getvalue()).status_code == 422
    assert admin("PUT", path, content=b"x" * (8 * 1024 * 1024 + 1)).status_code == 422


def test_the_layout_is_replaced_as_a_whole(admin, plan, camera):
    path = f"/floor-plans/{plan['id']}/layout"
    area = {"name": "Vault", "kind": "restricted", "polygon": SQUARE}
    layout = {"placements": [place(camera["id"], direction=45)], "areas": [area]}
    saved = admin("PUT", path, json=layout).json()
    assert saved["placements"][0]["direction"] == 45 and saved["areas"][0]["name"] == "Vault"
    saved = admin("PUT", path, json=layout | {"areas": []}).json()
    assert len(saved["placements"]) == 1 and saved["areas"] == []
    twice = {"placements": [place(camera["id"])] * 2, "areas": []}
    assert admin("PUT", path, json=twice).status_code == 422
    gone = {"placements": [place(str(uuid.uuid4()))], "areas": []}
    assert admin("PUT", path, json=gone).status_code == 422
    crossed = area | {"polygon": [[0, 0], [1, 1], [1, 0], [0, 1]]}
    assert admin("PUT", path, json={"placements": [], "areas": [crossed]}).status_code == 422
    other = admin("POST", "/floor-plans", json={"name": "Roof", "level": 1}).json()
    response = admin("PUT", f"/floor-plans/{other['id']}/layout", json=layout)
    assert response.status_code == 409 and "Ground floor" in response.json()["error"]["message"]
    response = admin("POST", "/floor-plans", json={"name": "Roof"})
    assert error_code(response) == "conflict"
    admin("DELETE", f"/cameras/{camera['id']}")
    assert admin("GET", "/floor-plans").json()[0]["placements"] == []


def test_incidents_appear_at_the_area_of_their_zone(app, admin, plan, camera):
    zone = add_zone(admin, camera)
    hall = add_camera(admin, network("rtsp://10.0.0.6/live"), name="Hall")
    area = {"name": "Lab", "kind": "restricted", "polygon": SQUARE, "zone_id": zone["id"]}
    layout = {"placements": [place(camera["id"]), place(hall["id"], x=0.8)], "areas": [area]}
    saved = admin("PUT", f"/floor-plans/{plan['id']}/layout", json=layout).json()
    Scene(app, camera).enter()
    path = f"/floor-plans/{plan['id']}/state"
    state = admin("GET", path).json()
    (incident,), (event,) = state["incidents"], state["events"]
    assert incident["area_id"] == event["area_id"] == saved["areas"][0]["id"]
    assert incident["camera_id"] == camera["id"]
    body = {"status": "resolved", "note": "Checked"}
    admin("PATCH", f"/incidents/{the_incident(admin)['id']}/status", json=body)
    state = admin("GET", path).json()
    assert state["incidents"] == [] and len(state["events"]) == 1
