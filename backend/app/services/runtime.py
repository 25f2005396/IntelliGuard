"""The long-lived parts of the API: vision supervisor, live hubs and health history."""

import asyncio

from app.schemas.camera import CameraStatus
from app.services.health_service import HealthRecorder
from app.services.realtime import FrameHub, MessageHub, message
from app.services.vision_supervisor import VisionSupervisor


class Runtime:
    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.recorder = HealthRecorder()
        self.messages = MessageHub(loop)
        self.supervisor = VisionSupervisor(self._status_changed, self._frame_arrived)
        self.frames = FrameHub(loop, self.supervisor.watch)

    def _status_changed(self, status: CameraStatus, changed: bool) -> None:
        self.messages.publish(message("camera.status", "update", status.model_dump()))
        self.recorder.record(status, changed)

    def _frame_arrived(self, header: dict, jpeg: bytes) -> None:
        self.frames.publish(header, jpeg)

    def close(self) -> None:
        self.supervisor.close()
        self.recorder.close()
