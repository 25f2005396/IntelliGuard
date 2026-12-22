"""The long-lived parts of the API: vision supervisor, live hubs and history writers."""

import asyncio
import contextlib
import logging
import queue
import threading
import time
from typing import Any

from app.core.permissions import Perm
from app.database.session import new_session
from app.models import TrackAssociation
from app.schemas.camera import CameraStatus, DetectorStatus
from app.services import association_service, identity_service
from app.services.anomaly_service import AnomalyMonitor
from app.services.association_service import Associator
from app.services.health_service import HealthRecorder
from app.services.identity_service import IdentityMatcher
from app.services.monitor_service import SystemMonitor
from app.services.realtime import FrameHub, MessageHub, message
from app.services.research_service import ResearchRunner
from app.services.security_monitor import SecurityMonitor
from app.services.tracking_service import TrackRecorder
from app.services.vision_supervisor import VisionSupervisor
from app.services.workers import Worker

logger = logging.getLogger("intelliguard.runtime")
PURGE_INTERVAL = 3600.0
# Added to live tracks when present.
EXTRAS = ("pose", "with_person")
# How often a changed number of people is sent.
COUNT_INTERVAL = 1.0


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
            on_evidence=self._evidence_arrived,
            on_person=self._person_seen,
        )
        self.security = SecurityMonitor(self.messages, self.supervisor)
        self.anomalies = AnomalyMonitor(self.security)
        self.frames = FrameHub(loop, self.supervisor.watch)
        self.associations = Associator()
        self.identities = IdentityMatcher()
        self.research = ResearchRunner()
        # Looks at people wait here, because comparing them may write to the database.
        self._looks: queue.Queue[tuple[dict[str, Any], bytes] | None] = queue.Queue(maxsize=200)
        self._people = threading.Thread(target=self._compare_people, name="people", daemon=True)
        self._people.start()
        # Camera -> how many people are in the picture, and when that was sent.
        self._counts: dict[str, tuple[int, float]] = {}
        self.monitor: SystemMonitor | None = None

    def workers(self) -> list[Worker]:
        found = [
            self.recorder.worker,
            self.tracks.worker,
            self.security.worker,
            self.anomalies.worker,
            Worker("people", self._people, self._looks),
            self.research.worker,
        ]
        if self.security.mailer.enabled:
            found.append(self.security.mailer.worker)
        if self.monitor:
            found.append(self.monitor.worker)
        return found

    def people(self) -> dict[str, int]:
        """People in the picture of each running camera, as last sent."""
        return {camera_id: number for camera_id, (number, _) in dict(self._counts).items()}

    def _count_people(self, camera_id: str, number: int | None) -> None:
        now = time.monotonic()
        known, sent_at = self._counts.get(camera_id, (None, 0.0))
        if number == known or (number is not None and now - sent_at < COUNT_INTERVAL):
            return
        if number is None:
            self._counts.pop(camera_id, None)
        else:
            self._counts[camera_id] = (number, now)
        data = {"camera_id": camera_id, "people": number}
        self.messages.publish(message("camera.people", "update", data), Perm.CAMERAS_VIEW)

    def reload(self) -> None:
        """Call after cameras, rules, links or settings have changed."""
        self.security.reload()
        self.associations.reload()
        self.identities.reload()

    def _status_changed(self, status: CameraStatus, changed: bool) -> None:
        self.messages.publish(
            message("camera.status", "update", status.model_dump()), Perm.CAMERAS_VIEW
        )
        self.recorder.record(status, changed)
        self.security.camera_status(status)
        if status.status != "online":
            self.tracks.end_camera(status.camera_id)
            self.security.camera_stopped(status.camera_id)
            self.associations.camera_stopped(status.camera_id)
            self._count_people(status.camera_id, None)

    def _frame_arrived(self, header: dict[str, Any], jpeg: bytes) -> None:
        self.frames.publish(header, jpeg)

    def _tracks_arrived(self, data: dict[str, Any]) -> None:
        model = self.supervisor.detector.model or "unknown"
        self.security.observe(data, model)
        self.tracks.observe(data, model)
        self.associations.observe(data)
        seen = [t for t in data["tracks"] if t["class_name"] == "person" and not t["lost"]]
        self._count_people(data["camera_id"], len(seen))
        shown = {
            "camera_id": data["camera_id"],
            "session_id": data["session_id"],
            "captured_at": data["captured_at"],
            # Hidden objects are left out: their position would only be a guess.
            "tracks": [
                {key: t[key] for key in ("number", "class_name", "confidence", "box", "first_seen")}
                | {key: t[key] for key in EXTRAS if t.get(key) is not None}
                | ({"activity": t["activity"]["name"]} if t.get("activity") else {})
                for t in data["tracks"]
                if not t["lost"]
            ],
        }
        self.messages.publish_tracks(
            data["camera_id"],
            message("camera.tracks", "update", shown),
            self.identities.names(data["session_id"]),
        )

    def _person_seen(self, data: dict[str, Any], picture: bytes) -> None:
        # When full, the next look at the same person follows within a second.
        with contextlib.suppress(queue.Full):
            self._looks.put_nowait((data, picture))

    def _compare_people(self) -> None:
        purged_at = -PURGE_INTERVAL
        while True:
            try:
                item = self._looks.get(timeout=60)
            except queue.Empty:
                item = ({}, b"")
            if item is None:
                return
            data, picture = item
            try:
                if data.get("kind") == "appearance":
                    self._matched(self.associations.look(data, picture))
                elif data.get("kind") == "face":
                    self.identities.look(data)
                if time.monotonic() - purged_at >= PURGE_INTERVAL:
                    purged_at = time.monotonic()
                    with new_session() as db:
                        association_service.purge(db)
                        expired = identity_service.purge(db)
                    if expired:
                        self.identities.reload()
            except Exception:
                logger.exception("people could not be compared")

    def _matched(self, matches: list[TrackAssociation]) -> None:
        for match in matches:
            data = {"association_id": str(match.id)}
            self.messages.publish(message("associations", "new", data), Perm.EVIDENCE_VIEW)

    def _evidence_arrived(self, data: dict[str, Any]) -> None:
        self.security.evidence_arrived(data)

    def _detector_changed(self, status: DetectorStatus) -> None:
        self.messages.publish(
            message("detector.status", "update", status.model_dump()), Perm.CAMERAS_VIEW
        )

    def close(self) -> None:
        if self.monitor:
            self.monitor.close()
        self.research.close()
        self.supervisor.close()
        self._looks.put(None)
        self._people.join(5)
        self.recorder.close()
        self.tracks.close()
        self.anomalies.close()
        self.security.close()
