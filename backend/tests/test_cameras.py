"""Cameras through the API, with the real vision process."""

import io
import json
import time
import uuid

import cv2
import numpy as np
import psutil
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from app.core import crypto
from app.core.config import get_settings
from app.database.session import new_session
from app.models import Camera, CameraHealth, Video
from app.schemas.camera import NetworkSource
from app.services import camera_service, video_service
from app.vision import protocol
from tests.conftest import error_code
from tests.media import RtspCamera, write_video

SECRET = "p@ss/w:rd#1"


def network(url, **login):
    return {"kind": "network", "url": url, **login}


def add_camera(admin, source, name="Gate", **fields):
    # Off unless a test is about it, because loading the model takes seconds and GPU memory.
    fields = {"detection": {"enabled": False}} | fields
    response = admin("POST", "/cameras", json={"name": name, "source": source, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def upload(admin, path, name="clip.avi"):
    upload_id = admin("POST", "/videos/uploads").json()["upload_id"]
    data = path.read_bytes()
    middle = len(data) // 2
    for offset, piece in ((0, data[:middle]), (middle, data[middle:])):
        sent = send_piece(admin, upload_id, offset, piece)
        if sent.status_code != 200:
            return sent
    return admin("POST", "/videos", json={"upload_id": upload_id, "filename": name})


def send_piece(admin, upload_id, offset, piece):
    path = f"/videos/uploads/{upload_id}"
    return admin("PUT", path, params={"offset": offset}, content=piece)


@pytest.fixture
def video_camera(admin, tmp_path):
    def make(name="Lobby", loop=True, **fields):
        path = write_video(tmp_path / f"{uuid.uuid4()}.avi")
        video = upload(admin, path).json()
        source = {"kind": "video", "video_id": video["id"], "loop": loop}
        return add_camera(admin, source, name, target_fps=20, **fields)

    return make


def wait_for(check, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.05)
    raise AssertionError("timed out")


def wait_for_status(api, camera, status, error=None):
    def check():
        live = api("GET", f"/cameras/{camera['id']}").json()["live"]
        return live if (live["status"], live["error"]) == (status, error) else None

    return wait_for(check)


def read_frames(app, api, cameras, count, variant="preview"):
    """Read the endless stream directly, because the test client waits for a response to end."""
    import asyncio

    from fastapi.security import HTTPAuthorizationCredentials

    from app.api.routes.realtime import stream

    token = api.http.headers["Authorization"].removeprefix("Bearer ")

    async def collect():
        response = await stream(
            app.state.runtime,
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
            ",".join(c["id"] for c in cameras),
            variant,
        )
        messages, body = [], response.body_iterator
        async for chunk in body:
            header, payload = protocol.read(io.BytesIO(chunk))
            if payload:
                messages.append((header, payload))
            if len(messages) >= count:
                break
        await body.aclose()
        return messages

    return asyncio.run_coroutine_threadsafe(collect(), app.state.runtime.frames._loop).result(20)


# Sources and secrets


@pytest.mark.parametrize(
    "source",
    [
        network(f"rtsp://10.0.0.5:8554/live?key={SECRET[:5]}", username="ops", password=SECRET),
        network("rtsp://ops:p%40ss%2Fw%3Ard%231@10.0.0.5:8554/live?key=p@ss/"),
    ],
)
def test_credentials_never_leave_the_server(admin, source):
    created = add_camera(admin, source)
    assert created["source_label"] == "rtsp://10.0.0.5:8554" and created["has_credentials"]
    texts = [
        json.dumps(created),
        admin("GET", "/cameras").text,
        admin("GET", "/audit-logs").text,
    ]
    with new_session() as db:
        camera = db.scalars(select(Camera)).one()
        texts.append(camera.encrypted_source)
        url = camera_service.vision_source(camera)["url"]
    assert url.startswith("rtsp://ops:p%40ss%2Fw%3Ard%231@10.0.0.5:8554/live?key=")
    for text in texts:
        assert "p@ss" not in text and "p%40ss" not in text and "/live" not in text


@pytest.mark.parametrize(
    "url",
    ["file:///c:/windows/win.ini", "concat:a|b", "rtsp://", "rtsp://host:99999/", "rtsp://a b/c"],
)
def test_unsafe_or_broken_addresses_are_refused(admin, url):
    body = {"name": "X", "source": network(url)}
    response = admin("POST", "/cameras", json=body)
    assert response.status_code == 422, url


def test_ipv6_addresses_keep_their_brackets():
    data = NetworkSource(kind="network", url="rtsp://[fe80::1]:554/s", username="a", password="b")
    secret, label, _ = camera_service.parse_network_source(data)
    assert label == "rtsp://[fe80::1]:554"
    assert camera_service.network_url(secret) == "rtsp://a:b@[fe80::1]:554/s"


def test_a_changed_key_is_reported_and_not_fatal(admin, monkeypatch):
    camera = add_camera(admin, network("rtsp://10.0.0.5/live"))
    monkeypatch.setattr(get_settings(), "credential_key", SecretStr("z" * 40))
    assert crypto.decrypt("broken") is None
    live = admin("POST", f"/cameras/{camera['id']}/connect").json()["live"]
    assert (live["status"], live["error"]) == ("stopped", "credentials_unreadable")
    response = admin("POST", "/cameras/test", json={"camera_id": camera["id"]})
    assert error_code(response) == "credentials_unreadable"


def test_only_managers_see_source_details(admin, make_user):
    camera = add_camera(admin, network("rtsp://10.0.0.5/live", username="a", password="b"))
    seen = make_user("viewer", "vera")("GET", f"/cameras/{camera['id']}").json()
    assert seen["name"] == "Gate"
    assert seen["source_label"] is None and seen["has_credentials"] is None


# Administration


def test_editing_keeps_the_source_unless_replaced(admin):
    group = admin("POST", "/camera-groups", json={"name": "Outside"}).json()
    camera = add_camera(admin, network("rtsp://10.0.0.5/live", username="a", password="b"))
    path = f"/cameras/{camera['id']}"
    body = {"name": "Main gate", "location": "North", "group_id": group["id"], "target_fps": 5}
    edited = admin("PUT", path, json=body).json()
    assert (edited["name"], edited["group"]["name"]) == ("Main gate", "Outside")
    assert edited["has_credentials"] is True
    # A new address never inherits the old password, which would send it to another host.
    replaced = admin("PUT", path, json=body | {"source": network("rtsp://evil.example/x")}).json()
    assert replaced["has_credentials"] is False


def test_names_and_devices_are_unique(admin):
    add_camera(admin, {"kind": "webcam", "index": 3}, "One")
    for body, field in (
        ({"name": "One", "source": {"kind": "webcam", "index": 4}}, "name"),
        ({"name": "Two", "source": {"kind": "webcam", "index": 3}}, "index"),
    ):
        response = admin("POST", "/cameras", json=body)
        assert response.status_code == 409
        assert response.json()["error"]["details"] == {"field": field}


def test_groups_filter_cameras_and_can_be_deleted(admin):
    group = admin("POST", "/camera-groups", json={"name": "Outside"}).json()
    assert admin("POST", "/camera-groups", json={"name": "Outside"}).status_code == 409
    add_camera(admin, {"kind": "webcam", "index": 3}, "One", group_id=group["id"])
    add_camera(admin, {"kind": "webcam", "index": 4}, "Two")
    found = admin("GET", "/cameras", params={"group_id": group["id"]}).json()
    assert [c["name"] for c in found["items"]] == ["One"]
    path = f"/camera-groups/{group['id']}"
    assert admin("PUT", path, json={"name": "Yard"}).json()["name"] == "Yard"
    assert admin("DELETE", path).status_code == 204
    assert admin("GET", "/cameras").json()["items"][0]["group"] is None


# Uploads


def test_uploads_are_checked_by_content(admin, tmp_path):
    playlist = tmp_path / "x.mp4"
    playlist.write_text("#EXTM3U\n#EXTINF:1,\nfile:///c:/windows/win.ini\n")
    assert error_code(upload(admin, playlist, "x.mp4")) == "unsupported_video"
    fake = tmp_path / "y.mp4"
    fake.write_bytes(b"\0\0\0\x18ftypmp42" + b"\0" * 500)
    assert error_code(upload(admin, fake, "y.mp4")) == "unreadable_video"
    assert list((get_settings().storage_dir / "videos").iterdir()) == []


def test_oversized_uploads_stop_and_leave_nothing(admin, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_video_mb", 0)
    response = upload(admin, write_video(tmp_path / "v.avi"))
    assert response.status_code == 413
    assert list((get_settings().storage_dir / "videos").iterdir()) == []


def test_pieces_must_fit_together(admin):
    upload_id = admin("POST", "/videos/uploads").json()["upload_id"]
    assert send_piece(admin, upload_id, 0, b"abc").json()["size"] == 3
    # A piece that is repeated after a lost reply must not be written twice.
    repeated = send_piece(admin, upload_id, 0, b"abc")
    assert repeated.status_code == 409
    assert repeated.json()["error"]["details"] == {"expected_offset": 3}
    assert send_piece(admin, upload_id, 3, b"x" * (8 * 1024 * 1024 + 1)).status_code == 413
    assert send_piece(admin, uuid.uuid4(), 0, b"abc").status_code == 404


def test_file_names_cannot_choose_a_path(admin, tmp_path):
    video = upload(admin, write_video(tmp_path / "v.avi"), "..\\..\\evil/../clip.avi").json()
    assert video["original_name"] == "clip.avi"
    assert (video["width"], video["height"]) == (320, 240)
    with new_session() as db:
        path = video_service.path_of(db.scalars(select(Video)).one())
    assert path.parent == get_settings().storage_dir / "videos" and path.exists()


def test_start_up_removes_abandoned_files(admin, tmp_path):
    kept = upload(admin, write_video(tmp_path / "v.avi")).json()
    folder = get_settings().storage_dir / "videos"
    (folder / "interrupted.part").write_bytes(b"x")
    (folder / "orphan.mp4").write_bytes(b"x")
    with new_session() as db:
        video_service.clean_up(db)
        assert [p.name for p in folder.iterdir()] == [
            video_service.path_of(db.get(Video, uuid.UUID(kept["id"]))).name
        ]


def test_deleting_a_running_video_camera_removes_the_file(admin, video_camera):
    camera = video_camera()
    admin("POST", f"/cameras/{camera['id']}/connect")
    wait_for_status(admin, camera, "online")
    assert admin("DELETE", f"/cameras/{camera['id']}").status_code == 204
    assert admin("GET", f"/cameras/{camera['id']}").status_code == 404
    assert list((get_settings().storage_dir / "videos").iterdir()) == []


# Live operation


def test_a_camera_connects_streams_and_records_history(app, admin, video_camera):
    first, second = video_camera("A"), video_camera("B")
    for camera in (first, second):
        assert admin("POST", f"/cameras/{camera['id']}/connect").status_code == 200
        wait_for_status(admin, camera, "online")

    messages = read_frames(app, admin, [first, second], 12)
    assert {h["camera_id"] for h, _ in messages} == {first["id"], second["id"]}
    image = cv2.imdecode(np.frombuffer(messages[0][1], np.uint8), cv2.IMREAD_COLOR)
    assert image.shape == (240, 320, 3)
    assert abs(time.time() - messages[-1][0]["captured_at"]) < 3
    # Encoding stops when the last viewer leaves.
    assert app.state.runtime.supervisor._variants == {}

    summary = admin("GET", "/surveillance/status").json()
    assert (summary["total"], summary["enabled"], summary["online"]) == (2, 2, 2)
    assert admin("POST", f"/cameras/{first['id']}/disconnect").json()["live"]["status"] == "stopped"
    app.state.runtime.recorder.flush()
    history = admin("GET", f"/cameras/{first['id']}/history").json()["items"]
    assert [h["status"] for h in history] == ["stopped", "online", "connecting"]
    assert admin("GET", f"/cameras/{first['id']}").json()["last_connected_at"]


def test_rtsp_with_a_password_reconnects_after_an_outage(app, admin, capfd):
    server = RtspCamera("ops", SECRET)
    url = f"rtsp://127.0.0.1:{server.port}/live"
    wrong = {"source": network(url, username="ops", password="wrong-secret")}
    assert admin("POST", "/cameras/test", json=wrong).json()["error"] == "stream_refused"
    good = network(url, username="ops", password=SECRET)
    result = admin("POST", "/cameras/test", json={"source": good}).json()
    assert result["ok"] and (result["width"], result["height"]) == (320, 240)
    assert result["image"].startswith("data:image/jpeg;base64,")

    camera = add_camera(admin, good)
    admin("POST", f"/cameras/{camera['id']}/connect")
    wait_for_status(admin, camera, "online")
    assert len(read_frames(app, admin, [camera], 5)) == 5

    server.close()
    wait_for(lambda: app.state.runtime.supervisor.status_of(camera["id"]).status == "reconnecting")
    server = RtspCamera("ops", SECRET, port=server.port)
    wait_for_status(admin, camera, "online")
    server.close()
    app.state.runtime.close()
    output = "".join(capfd.readouterr())
    assert "p@ss" not in output and "p%40ss" not in output and "wrong-secret" not in output


def test_the_vision_process_is_restarted_after_a_crash(app, admin, video_camera):
    camera = video_camera()
    admin("POST", f"/cameras/{camera['id']}/connect")
    wait_for_status(admin, camera, "online")
    supervisor = app.state.runtime.supervisor
    process = psutil.Process(supervisor.pid)
    for child in process.children(recursive=True):
        child.kill()
    process.kill()
    wait_for(lambda: supervisor.restarts == 1 and supervisor.state == "running")
    wait_for_status(admin, camera, "online")
    assert len(read_frames(app, admin, [camera], 3)) == 3
    assert admin("GET", "/system/status").json()["vision"]["restarts"] == 1


def test_a_frozen_vision_process_is_replaced(monkeypatch):
    import sys

    from app.services import vision_supervisor

    monkeypatch.setattr(vision_supervisor, "HEARTBEAT_TIMEOUT", 0.5)
    seen = []
    supervisor = vision_supervisor.VisionSupervisor(
        lambda status, changed: seen.append((status.status, status.error)),
        lambda header, jpeg: None,
        command=[sys.executable, "-c", "import time; time.sleep(60)"],
        first_backoff=0.05,
    )
    supervisor.start_camera("x", {"kind": "webcam", "index": 15}, max_width=640, target_fps=5)
    wait_for(lambda: supervisor.restarts >= 2)
    assert ("reconnecting", "vision_unavailable") in seen
    supervisor.close()
    assert supervisor.pid is None


def test_the_vision_process_ends_with_the_api(app, admin, video_camera):
    camera = video_camera()
    admin("POST", f"/cameras/{camera['id']}/connect")
    wait_for_status(admin, camera, "online")
    process = psutil.Process(app.state.runtime.supervisor.pid)
    family = [process, *process.children(recursive=True)]
    # What happens when the API is killed: its end of the pipe closes.
    app.state.runtime.supervisor._closing.set()
    app.state.runtime.supervisor._process.stdin.close()
    _, alive = psutil.wait_procs(family, timeout=8)
    assert alive == []


def test_enabled_cameras_resume_after_a_restart(app, client, admin, video_camera):
    from fastapi.testclient import TestClient

    camera = video_camera()
    admin("POST", f"/cameras/{camera['id']}/connect")
    wait_for_status(admin, camera, "online")
    app.state.runtime.close()
    with TestClient(app):
        wait_for(lambda: app.state.runtime.supervisor.status_of(camera["id"]).status == "online")


def test_a_video_that_does_not_loop_ends(app, admin, video_camera):
    camera = video_camera(loop=False)
    admin("POST", f"/cameras/{camera['id']}/connect")
    wait_for_status(admin, camera, "ended")


def test_start_and_stop_all_respect_the_limit(admin, video_camera, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_active_cameras", 1)
    first, second = video_camera("A"), video_camera("B")
    assert admin("POST", "/surveillance/start").json() == {"changed": 1}
    assert admin("POST", f"/cameras/{second['id']}/connect").status_code == 409
    assert admin("POST", f"/cameras/{first['id']}/connect").status_code == 200
    assert admin("POST", "/surveillance/stop").json() == {"changed": 1}


# Real-time access


def test_websocket_sends_a_snapshot_then_changes(client, admin, video_camera):
    camera = video_camera()
    token = admin.http.headers["Authorization"].removeprefix("Bearer ")
    with client.websocket_connect("/api/v1/ws") as socket:
        socket.send_json({"token": token})
        first = socket.receive_json()
        assert (first["type"], first["data"]) == ("snapshot", [])
        detector = socket.receive_json()
        assert (detector["channel"], detector["data"]["state"]) == ("detector.status", "idle")
        admin("POST", f"/cameras/{camera['id']}/connect")
        seen = []
        while "online" not in seen:
            update = socket.receive_json()
            assert update["channel"] == "camera.status"
            seen.append(update["data"]["status"])
        assert seen[0] == "connecting"


@pytest.mark.parametrize("first", [{"token": "junk"}, {}, ["x"], "text"])
def test_websocket_refuses_strangers(client, first):
    with client.websocket_connect("/api/v1/ws") as socket:
        socket.send_json(first)
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 4401


def test_open_connections_end_when_access_is_removed(client, admin, make_user, monkeypatch):
    from app.api.routes import realtime

    monkeypatch.setattr(realtime, "RECHECK_INTERVAL", 0.0)
    viewer = make_user("viewer", "vera")
    token = viewer.http.headers["Authorization"].removeprefix("Bearer ")
    with client.websocket_connect("/api/v1/ws") as socket:
        socket.send_json({"token": token})
        for _ in range(2):  # What every new connection receives.
            socket.receive_json()
        admin("PATCH", f"/users/{viewer.id}", json={"is_active": False})
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 4401


def test_stream_requests_are_validated(admin):
    for cameras in ("", "nonsense", ",".join(str(uuid.uuid4()) for _ in range(17))):
        response = admin("GET", "/surveillance/stream", params={"cameras": cameras})
        assert response.status_code == 422


def test_old_health_records_are_purged(app, admin):
    from datetime import timedelta

    from app.database.base import utcnow
    from app.schemas.camera import CameraStatus

    camera = add_camera(admin, {"kind": "webcam", "index": 3})
    with new_session() as db:
        db.add(
            CameraHealth(
                camera_id=uuid.UUID(camera["id"]),
                observed_at=utcnow() - timedelta(days=8),
                status="online",
                is_transition=True,
            )
        )
        db.commit()
    app.state.runtime.recorder.record(CameraStatus(camera_id=camera["id"]), True)
    app.state.runtime.recorder.flush()
    history = admin("GET", f"/cameras/{camera['id']}/history").json()
    assert [h["status"] for h in history["items"]] == ["stopped"]
