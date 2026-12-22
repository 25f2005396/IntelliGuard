"""Applies the rules to live tracks, then records events, incidents, alerts and evidence.

Rules are checked at once on the thread that delivers tracks. Everything that touches the database
happens in order on one writer thread. A record is always saved before anyone is told about it.
"""

import logging
import queue
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.permissions import Perm
from app.core.telemetry import telemetry
from app.database.base import utcnow
from app.database.session import new_session
from app.models import ActivityRule, Boundary, Camera, DetectionEvent, Zone
from app.rules.activity import ActivityRecognizer
from app.rules.behaviour import ActivityRules
from app.rules.engine import CameraRules, Ended, Finding
from app.rules.explain import limitations, summary
from app.rules.items import ItemTracker
from app.schemas.camera import CameraStatus
from app.schemas.security import AlertOut
from app.schemas.system import SettingsOut
from app.services import (
    correlation_service,
    detection_service,
    evidence_service,
    incident_service,
    rule_service,
    settings_service,
)
from app.services.email_service import Mailer
from app.services.realtime import MessageHub, message
from app.services.vision_supervisor import VisionSupervisor
from app.services.workers import Worker

logger = logging.getLogger("intelliguard.security")
SWEEP_INTERVAL = 5.0
PURGE_INTERVAL = 3600.0
# Encoding a clip takes seconds, and several may be waiting.
EVIDENCE_TIMEOUT = 300.0
# Kept beyond the clip itself, to allow for the time detection takes.
BUFFER_MARGIN = 5.0
# These have no duration, so nothing ends later.
MOMENTS = {"boundary_crossing", "sudden_movement", "item_removed", "anomaly"}


class _Scene:
    """What is known about one camera at the moment."""

    def __init__(self) -> None:
        self.rules = CameraRules()
        self.activities = ActivityRules()
        self.recognizer = ActivityRecognizer()
        self.items = ItemTracker()

    def stop(self) -> list[Ended]:
        self.recognizer, self.items = ActivityRecognizer(), ItemTracker()
        return [*self.rules.stop(), *self.activities.stop()]


class SecurityMonitor:
    def __init__(self, messages: MessageHub, supervisor: VisionSupervisor) -> None:
        self._messages = messages
        self._supervisor = supervisor
        self.mailer = Mailer()
        self._scenes: dict[str, _Scene] = {}
        self._lock = threading.Lock()
        self._reloading = threading.Lock()
        self._before = self._after = 0
        self._settings = settings_service.DEFAULTS
        # Cameras that dropped out by themselves: since when, why, and the event once reported.
        self._offline: dict[str, tuple[float, str | None, uuid.UUID | None]] = {}
        self._queue: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._purged_at = -PURGE_INTERVAL
        self._thread = threading.Thread(target=self._run, name="security", daemon=True)
        self._thread.start()

    # Rules

    def reload(self) -> None:
        """Call after zones, boundaries, schedules, cameras or settings have changed."""
        with self._reloading:
            with new_session() as db:
                rules = rule_service.active_rules(db)
                settings = settings_service.get_all(db)
                analyst = detection_service.analyst_config(db)
            with self._lock:
                self._before = settings.evidence_before_seconds
                self._after = settings.evidence_after_seconds
                self._settings = settings
                for camera_id in self._scenes.keys() | rules.keys():
                    scene = self._scenes.setdefault(camera_id, _Scene())
                    zones, boundaries, activities = rules.get(camera_id, ([], [], []))
                    self._handle_ended(scene.rules.configure(zones, boundaries))
                    self._handle_ended(scene.activities.configure(activities))
            # Outside the lock: tracks arrive while the supervisor holds its own.
            self._supervisor.set_buffer(
                {
                    "seconds": self._before + self._after + BUFFER_MARGIN,
                    "cameras": sorted(rules),
                }
            )
            self._supervisor.set_analyst(analyst)

    def observe(self, data: dict[str, Any], model: str) -> None:
        """Also adds to each track what the person is doing and who is with an item."""
        camera_id, session_id, at = data["camera_id"], data["session_id"], data["captured_at"]
        tracks, size = data["tracks"], data["size"]
        with self._lock:
            scene = self._scenes.setdefault(camera_id, _Scene())
            scene.recognizer.annotate(session_id, at, tracks, size)
            scene.items.observe(session_id, at, tracks, size)
            results = [
                *scene.rules.observe(session_id, at, tracks),
                *scene.activities.observe(session_id, at, tracks, scene.items),
            ]
            findings = [r for r in results if isinstance(r, Finding)]
            for finding in findings:
                self._queue.put(lambda f=finding: self._save_finding(camera_id, f, model))
            self._handle_ended([r for r in results if isinstance(r, Ended)])
        for finding in findings:
            occurred = datetime.fromtimestamp(finding.occurred_at, UTC)
            base = evidence_service.folder_for(finding.id, occurred)
            self._supervisor.capture(
                {
                    "event_id": str(finding.id),
                    "camera_id": camera_id,
                    # The moment that the box and the position belong to.
                    "at": finding.detected_at,
                    "before": self._before,
                    "after": self._after,
                    "path": str(get_settings().storage_dir / base),
                }
            )

    def camera_stopped(self, camera_id: str) -> None:
        with self._lock:
            if scene := self._scenes.get(camera_id):
                self._handle_ended(scene.stop())

    def camera_status(self, status: CameraStatus) -> None:
        """Remember since when a camera is unreachable. Stopping it on purpose is no event."""
        camera_id, now = status.camera_id, time.time()
        with self._lock:
            known = self._offline.get(camera_id)
            if status.status == "reconnecting":
                if known is None:
                    self._offline[camera_id] = (now, status.error, None)
            elif status.status != "connecting" and known:
                del self._offline[camera_id]
                if known[2]:
                    reason = "back_online" if status.status == "online" else "camera_stopped"
                    self._handle_ended([Ended((known[2],), now, reason)])

    def check_cameras(self) -> None:
        """Report cameras that did not come back in time. Runs on the writer thread."""
        now = time.time()
        with self._lock:
            limit, severity = self._settings.offline_after_seconds, self._settings.offline_severity
            due = [
                (camera_id, since, error, uuid.uuid4())
                for camera_id, (since, error, event_id) in self._offline.items()
                if event_id is None and now - since >= limit
            ]
            for camera_id, since, error, event_id in due:
                self._offline[camera_id] = (since, error, event_id)
        for camera_id, since, error, event_id in due:
            self._save_offline(camera_id, since, error, event_id, severity)

    def report(self, camera_id: str, finding: Finding, model: str) -> None:
        """Save something that was found later, when its video is already gone."""
        self._queue.put(lambda: self._save_finding(camera_id, finding, model, "none"))

    def evidence_arrived(self, data: dict[str, Any]) -> None:
        self._queue.put(lambda: self._save_evidence(data))

    def _handle_ended(self, ended: list[Ended]) -> None:
        for item in ended:
            if item.finding_ids:
                self._queue.put(lambda e=item: self._save_end(e))

    # Writer thread

    @property
    def worker(self) -> Worker:
        return Worker("security", self._thread, self._queue)

    def flush(self) -> None:
        self._queue.join()

    def close(self) -> None:
        with self._lock:
            for scene in self._scenes.values():
                self._handle_ended(scene.stop())
        self._queue.put(None)
        self._thread.join(10)
        self.mailer.close()

    def _run(self) -> None:
        swept_at = time.monotonic()
        while True:
            try:
                work = self._queue.get(timeout=SWEEP_INTERVAL)
            except queue.Empty:
                pass
            else:
                if work is None:
                    self._queue.task_done()
                    return
                self._attempt(work)
                self._queue.task_done()
            if time.monotonic() - swept_at >= SWEEP_INTERVAL:
                swept_at = time.monotonic()
                self._attempt(self.check_cameras)
                self._attempt(self._sweep)

    @staticmethod
    def _attempt(work: Callable[[], None]) -> None:
        try:
            work()
        except Exception:  # One bad record must not stop the ones after it.
            logger.exception("a security record could not be saved")

    def _save_offline(
        self, camera_id: str, since: float, error: str | None, event_id: uuid.UUID, severity: str
    ) -> None:
        with new_session() as db:
            camera = db.get(Camera, uuid.UUID(camera_id))
            if camera is None:
                return
            event = DetectionEvent(
                id=event_id,
                type="camera_offline",
                severity=severity,
                camera_id=camera.id,
                camera_name=camera.name,
                rule_name="Connection",
                occurred_at=datetime.fromtimestamp(since, UTC),
                summary=f"{camera.name} could not be reached. Nothing was recorded since.",
                details={
                    "detected_at": time.time(),
                    "error": error,
                    "schedule": None,
                    "limitations": [
                        "Networks, power and maintenance are common causes. The software cannot "
                        "tell why it happened."
                    ],
                },
                evidence_status="none",
            )
            self._store(db, event)

    def _save_finding(
        self, camera_id: str, finding: Finding, model: str, evidence: str = "pending"
    ) -> None:
        with new_session() as db:
            camera = db.get(Camera, uuid.UUID(camera_id))
            rule = finding.rule
            activity_id = db.scalar(select(ActivityRule.id).where(ActivityRule.id == rule.id))
            # All may have been removed in the last moments. What was seen still counts.
            zone_id = db.scalar(select(Zone.id).where(Zone.id == rule.id))
            boundary_id = db.scalar(select(Boundary.id).where(Boundary.id == rule.id))
            event = DetectionEvent(
                id=finding.id,
                type=finding.type,
                severity=rule.severity,
                camera_id=camera.id if camera else None,
                camera_name=camera.name if camera else "Removed camera",
                zone_id=zone_id,
                boundary_id=boundary_id,
                activity_rule_id=activity_id,
                rule_name=rule.name,
                session_id=uuid.UUID(finding.session_id),
                track_number=finding.track_number,
                class_name=finding.class_name,
                confidence=finding.confidence,
                model=model,
                occurred_at=datetime.fromtimestamp(finding.occurred_at, UTC),
                summary=summary(finding),
                details={
                    **finding.details,
                    "detected_at": finding.detected_at,
                    "limitations": limitations(finding),
                },
                evidence_status=evidence,
            )
            if finding.type in MOMENTS:
                event.ended_at = event.occurred_at
            self._store(db, event)

    def _store(self, db: Session, event: DetectionEvent) -> None:
        settings: SettingsOut = self._settings
        alert = correlation_service.group(db, event, settings)
        db.add(event)
        if alert:
            db.add(alert)
        db.commit()
        sent = incident_service.alert_out(alert) if alert else None
        self._announce_event(event, "new")
        if sent:
            self._announce_alert(sent)
            if event.evidence_status == "pending":  # Seen live, not found out later.
                telemetry.alerts.add(max(0.0, time.time() - event.details["detected_at"]))

    def _save_end(self, ended: Ended) -> None:
        with new_session() as db:
            events = db.scalars(
                select(DetectionEvent).where(
                    DetectionEvent.id.in_(ended.finding_ids), DetectionEvent.ended_at.is_(None)
                )
            ).all()
            for event in events:
                at = datetime.fromtimestamp(ended.at, UTC)
                event.ended_at, event.end_reason = max(at, event.occurred_at), ended.reason
            db.commit()
        for event in events:
            self._announce_event(event, "update")

    def _save_evidence(self, data: dict[str, Any]) -> None:
        with new_session() as db:
            event = db.get(DetectionEvent, uuid.UUID(data["event_id"]))
            if event is None:
                return  # Its file is removed at the next start.
            if "file" in data:
                evidence_service.record(db, event, data["kind"], data["file"])
            else:
                event.evidence_error = data["error"]
            db.flush()
            db.refresh(event, ["evidence"])
            if data["kind"] == "clip":  # Always comes last.
                kinds = {e.kind for e in event.evidence}
                event.evidence_status = (
                    "ready" if len(kinds) == 2 else "partial" if kinds else "failed"
                )
            db.commit()
        self._announce_event(event, "update")

    def _sweep(self) -> None:
        with new_session() as db:
            limit = utcnow() - timedelta(seconds=EVIDENCE_TIMEOUT)
            for event in evidence_service.fail_unfinished(db, limit):
                self._announce_event(event, "update")
            if time.monotonic() - self._purged_at >= PURGE_INTERVAL:
                self._purged_at = time.monotonic()
                evidence_service.purge(db)

    # Telling browsers. Only short hints: details are fetched with the usual permission checks.

    def _announce_event(self, event: DetectionEvent, kind: str) -> None:
        data = {
            "event_id": str(event.id),
            "incident_id": str(event.incident_id) if event.incident_id else None,
            "camera_id": str(event.camera_id) if event.camera_id else None,
            "type": event.type,
            "severity": event.severity,
        }
        self._messages.publish(message("events", kind, data), Perm.INCIDENTS_VIEW)

    def _announce_alert(self, alert: AlertOut) -> None:
        data = alert.model_dump(mode="json")
        self._messages.publish(message("alerts", "new", data), Perm.INCIDENTS_VIEW)
        self.mailer.alert(alert)

    def event_changed(self, event_id: uuid.UUID) -> None:
        with new_session() as db:
            if event := db.get(DetectionEvent, event_id):
                self._announce_event(event, "update")

    def incident_changed(self, incident_id: uuid.UUID) -> None:
        """Someone acted on an incident, so everyone else's screen should follow."""
        self._messages.publish(
            message("incidents", "update", {"incident_id": str(incident_id)}), Perm.INCIDENTS_VIEW
        )
