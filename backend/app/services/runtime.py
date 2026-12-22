"""The long-lived parts of the API: vision supervisor, live hubs and history writers."""

import asyncio
from typing import Any

from app.schemas.camera import CameraStatus, DetectorStatus
from app.services.health_service import HealthRecorder
from app.services.realtime import FrameHub, MessageHub, message
from app.services.tracking_service import TrackRecorder
from app.services.vision_supervisor import VisionSupervisor


class Runtime:
    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.recorder = HealthRecorder()
        self.tracks = TrackRecorder()
        self.messages = MessageHub(loop)
        self.supervisor = VisionSupervisor(
            self._status_changed,
            self._frame_arrived,
            on_tracks=self._tracks_arrived,
            on_detector=self._detector_changed,
        )
        self.frames = FrameHub(loop, self.supervisor.watch)

    def _status_changed(self, status: CameraStatus, changed: bool) -> None:
        self.messages.publish(message("camera.status", "update", status.model_dump()))
        self.recorder.record(status, changed)
        if status.status != "online":
            self.tracks.end_camera(status.camera_id)

    def _frame_arrived(self, header: dict[str, Any], jpeg: bytes) -> None:
        self.frames.publish(header, jpeg)

    def _tracks_arrived(self, data: dict[str, Any]) -> None:
        self.tracks.observe(data, self.supervisor.detector.model or "unknown")
        shown = {
            "camera_id": data["camera_id"],
            "session_id": data["session_id"],
            "captured_at": data["captured_at"],
            # Hidden objects are left out: their position would only be a guess.
            "tracks": [
                {key: t[key] for key in ("number", "class_name", "confidence", "box", "first_seen")}
                for t in data["tracks"]
                if not t["lost"]
            ],
        }
        self.messages.publish_tracks(data["camera_id"], message("camera.tracks", "update", shown))

    def _detector_changed(self, status: DetectorStatus) -> None:
        self.messages.publish(message("detector.status", "update", status.model_dump()))

    def close(self) -> None:
        self.supervisor.close()
        self.recorder.close()
        self.tracks.close()
