"""Learns what is usual for a camera, once a person asks for it, and reports what is not."""

import logging
import threading
import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, defer

from app.core.errors import Conflict, NotFound
from app.database.session import new_session
from app.models import (
    AnomalyBaseline,
    AnomalySettings,
    Camera,
    DetectionEvent,
    OperatorFeedback,
    TrackedObject,
)
from app.rules import anomaly
from app.rules.engine import Finding, Rule
from app.schemas.intelligence import AnomalyCameraOut, AnomalySettingsIn
from app.services import audit_service, settings_service
from app.services.context import Actor
from app.services.security_monitor import SecurityMonitor
from app.services.workers import Worker
from app.vision.classes import GROUP_OF, ITEM_GROUPS

logger = logging.getLogger("intelliguard.anomalies")
INTERVAL = 4.0
NOT_JUDGED = -1.0
WHOLE_DAY = timedelta(hours=24)
GROUPS = sorted(set(GROUP_OF.values()) - ITEM_GROUPS)


class AnomalyMonitor:
    """Judges each track after it has ended, on its own thread."""

    def __init__(self, security: SecurityMonitor) -> None:
        self._security = security
        self._models: dict[tuple[uuid.UUID, float], dict[str, anomaly.Baseline]] = {}
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._run, name="anomalies", daemon=True)
        self._thread.start()

    @property
    def worker(self) -> Worker:
        return Worker("anomalies", self._thread)

    def close(self) -> None:
        self._closing.set()
        self._thread.join(10)

    def _run(self) -> None:
        while not self._closing.wait(INTERVAL):
            try:
                self.check()
            except Exception:
                logger.exception("movement could not be compared with the baseline")

    def check(self) -> int:
        """Judge everything that ended since the last time. Returns how much was unusual."""
        findings: list[tuple[uuid.UUID, Finding, str]] = []
        with new_session() as db:
            zone = ZoneInfo(settings_service.get_all(db).timezone)
            used = set()
            for settings in db.scalars(select(AnomalySettings).where(AnomalySettings.is_enabled)):
                baseline = _newest(db, settings.camera_id)
                if baseline is None:
                    continue
                key = (baseline.id, settings.allowed_rate)
                used.add(key)
                if key not in self._models:
                    self._models[key] = build(
                        baseline.samples,
                        settings.allowed_rate,
                        baseline.covers_until - baseline.covers_from,
                    )
                findings += self._judge(db, settings, baseline, self._models[key], zone)
            self._models = {k: v for k, v in self._models.items() if k in used}
            db.commit()
        for camera_id, finding, model in findings:
            self._security.report(str(camera_id), finding, model)
        return len(findings)

    @staticmethod
    def _judge(
        db: Session,
        settings: AnomalySettings,
        baseline: AnomalyBaseline,
        models: dict[str, anomaly.Baseline],
        zone: ZoneInfo,
    ) -> list[tuple[uuid.UUID, Finding, str]]:
        found = []
        tracks = db.scalars(
            select(TrackedObject)
            .where(
                TrackedObject.camera_id == settings.camera_id,
                TrackedObject.status == "ended",
                TrackedObject.anomaly_score.is_(None),
                TrackedObject.first_seen_at >= baseline.created_at,
            )
            .order_by(TrackedObject.first_seen_at)
            .limit(500)
        ).all()
        for track in tracks:
            model = models.get(GROUP_OF.get(track.class_name, ""))
            company = db.scalar(
                select(func.count(TrackedObject.id)).where(
                    TrackedObject.camera_id == track.camera_id,
                    TrackedObject.first_seen_at <= track.last_seen_at,
                    TrackedObject.last_seen_at >= track.first_seen_at,
                    TrackedObject.id != track.id,
                )
            )
            local = track.first_seen_at.astimezone(zone)
            sample = anomaly.describe(track.path, company or 0, local) if model else None
            if model is None or sample is None:
                track.anomaly_score = NOT_JUDGED
                continue
            result = model.judge(sample)
            track.anomaly_score = result.score
            if result.is_unusual:
                finding = _finding(track, settings, baseline, result, local, model.flagged)
                found.append((settings.camera_id, finding, "nearest-neighbours"))
        return found


def _finding(
    track: TrackedObject,
    settings: AnomalySettings,
    baseline: AnomalyBaseline,
    result: anomaly.Result,
    local: datetime,
    flagged: float,
) -> Finding:
    left = track.last_seen_at.timestamp()
    end = track.path[-1][0]
    for reason in result.reasons:
        if reason["label"] == anomaly.FEATURES["hour_x"]:
            reason["value"] = f"{local:%H:%M}"
    return Finding(
        id=uuid.uuid4(),
        type="anomaly",
        rule=Rule(baseline.id, "Usual movement", frozenset(), settings.severity),
        session_id=str(track.session_id),
        track_number=track.track_number,
        class_name=track.class_name,
        confidence=track.mean_confidence,
        occurred_at=left,
        detected_at=left,
        details={
            "score": result.score,
            "reasons": result.reasons,
            "flagged_rate": round(flagged, 4),
            "allowed_rate": settings.allowed_rate,
            "baseline": {
                "created_at": baseline.created_at.isoformat(),
                "samples": baseline.sample_count,
            },
            "shape": [],
            "schedule": None,
            "box": None,
            "point": track.path[-1][1:],
            "path": [[round(end - t, 1), x, y] for t, x, y in track.path],
        },
    )


def build(
    samples: dict[str, Any], allowed: float, covers: timedelta
) -> dict[str, anomaly.Baseline]:
    """The time of day counts only once the baseline has seen a whole day."""
    return {
        group: anomaly.Baseline(np.array(rows, float), allowed, timed=covers >= WHOLE_DAY)
        for group, rows in samples.items()
        if len(rows) >= anomaly.MIN_SAMPLES
    }


def _newest(db: Session, camera_id: uuid.UUID) -> AnomalyBaseline | None:
    return db.scalar(
        select(AnomalyBaseline)
        .where(AnomalyBaseline.camera_id == camera_id)
        .order_by(AnomalyBaseline.created_at.desc())
        .limit(1)
    )


def _normal_tracks(db: Session, camera_id: uuid.UUID, since: datetime | None) -> list[Any]:
    """Finished tracks that led to no event, oldest first."""
    reported = (
        select(DetectionEvent.id)
        .where(
            DetectionEvent.session_id == TrackedObject.session_id,
            DetectionEvent.track_number == TrackedObject.track_number,
            DetectionEvent.severity != "informational",
        )
        .exists()
    )
    conditions = [
        TrackedObject.camera_id == camera_id,
        TrackedObject.status == "ended",
        TrackedObject.class_name.in_([c for c, g in GROUP_OF.items() if g in GROUPS]),
        ~reported,
    ]
    if since:
        conditions.append(TrackedObject.first_seen_at >= since)
    rows = db.execute(
        select(
            TrackedObject.class_name,
            TrackedObject.first_seen_at,
            TrackedObject.last_seen_at,
            TrackedObject.path,
        )
        .where(*conditions)
        .order_by(TrackedObject.first_seen_at.desc())
        .limit(anomaly.MAX_SAMPLES)
    ).all()
    return list(rows)[::-1]


def _samples(rows: list[Any], zone: ZoneInfo) -> dict[str, list[list[float]]]:
    starts = np.sort([r.first_seen_at.timestamp() for r in rows])
    ends = np.sort([r.last_seen_at.timestamp() for r in rows])
    samples: dict[str, list[list[float]]] = {}
    for row in rows:
        began = np.searchsorted(starts, row.last_seen_at.timestamp(), "right")
        over = np.searchsorted(ends, row.first_seen_at.timestamp(), "left")
        company = int(began - over) - 1
        sample = anomaly.describe(row.path, company, row.first_seen_at.astimezone(zone))
        if sample:
            group = GROUP_OF[row.class_name]
            samples.setdefault(group, []).append([round(v, 4) for v in sample])
    return samples


def calibrate(
    db: Session, actor: Actor, camera_id: uuid.UUID, since: datetime | None = None
) -> AnomalyCameraOut:
    """Declare the recorded movement normal. Only a person starts this, so nothing drifts unseen."""
    camera = _camera(db, camera_id)
    rows = _normal_tracks(db, camera_id, since)
    zone = ZoneInfo(settings_service.get_all(db).timezone)
    samples = {
        group: values
        for group, values in _samples(rows, zone).items()
        if len(values) >= anomaly.MIN_SAMPLES
    }
    if not samples:
        raise Conflict(
            f"At least {anomaly.MIN_SAMPLES} finished tracks of one kind are needed.",
            code="not_enough_samples",
        )
    settings = db.get(AnomalySettings, camera_id) or AnomalySettings(
        camera_id=camera_id, is_enabled=True, allowed_rate=0.01, severity="low"
    )
    db.add(settings)
    covers = rows[-1].last_seen_at - rows[0].first_seen_at
    models = build(samples, settings.allowed_rate, covers)
    count = sum(len(v) for v in samples.values())
    rate = sum(models[g].flagged * len(v) for g, v in samples.items()) / count
    baseline = AnomalyBaseline(
        camera_id=camera_id,
        created_by=actor.user.full_name,
        covers_from=rows[0].first_seen_at,
        covers_until=rows[-1].last_seen_at,
        samples=samples,
        sample_count=count,
        flagged_rate=round(rate, 4),
    )
    db.execute(
        update(AnomalyBaseline).where(AnomalyBaseline.camera_id == camera_id).values(samples={})
    )
    db.add(baseline)
    db.flush()
    audit_service.record_by(
        db, actor, "anomalies.calibrate", ("camera", camera_id, camera.name), samples=count
    )
    db.commit()
    return status_of(db, camera)


def save_settings(
    db: Session, actor: Actor, camera_id: uuid.UUID, data: AnomalySettingsIn
) -> AnomalyCameraOut:
    camera = _camera(db, camera_id)
    settings = db.get(AnomalySettings, camera_id) or AnomalySettings(camera_id=camera_id)
    before = {k: getattr(settings, k) for k in AnomalySettingsIn.model_fields}
    for key, value in data.model_dump().items():
        setattr(settings, key, value)
    db.add(settings)
    changes = {
        k: {"from": before[k], "to": v} for k, v in data.model_dump().items() if before[k] != v
    }
    target = ("camera", camera_id, camera.name)
    audit_service.record_by(db, actor, "anomalies.settings", target, **changes)
    db.commit()
    return status_of(db, camera)


def list_cameras(db: Session) -> list[AnomalyCameraOut]:
    return [status_of(db, c) for c in db.scalars(select(Camera).order_by(Camera.name))]


def status_of(db: Session, camera: Camera) -> AnomalyCameraOut:
    settings = db.get(AnomalySettings, camera.id)
    baseline = db.scalar(
        select(AnomalyBaseline)
        .options(defer(AnomalyBaseline.samples))
        .where(AnomalyBaseline.camera_id == camera.id)
        .order_by(AnomalyBaseline.created_at.desc())
        .limit(1)
    )
    ended = (TrackedObject.camera_id == camera.id, TrackedObject.status == "ended")
    collected = db.scalar(select(func.count(TrackedObject.id)).where(*ended)) or 0
    judged = reported = 0
    if baseline:
        judged = (
            db.scalar(
                select(func.count(TrackedObject.id)).where(
                    *ended,
                    TrackedObject.first_seen_at >= baseline.created_at,
                    TrackedObject.anomaly_score >= 0,
                )
            )
            or 0
        )
    unusual = (DetectionEvent.camera_id == camera.id, DetectionEvent.type == "anomaly")
    if baseline:
        reported = (
            db.scalar(
                select(func.count(DetectionEvent.id)).where(
                    *unusual, DetectionEvent.occurred_at >= baseline.created_at
                )
            )
            or 0
        )
    verdicts = dict(
        db.execute(
            select(OperatorFeedback.verdict, func.count(OperatorFeedback.id))
            .join(DetectionEvent, DetectionEvent.id == OperatorFeedback.event_id)
            .where(*unusual)
            .group_by(OperatorFeedback.verdict)
        ).all()
    )
    if baseline is None:
        state = "calibrating"
    else:
        state = "active" if settings and settings.is_enabled else "off"
    return AnomalyCameraOut(
        camera_id=camera.id,
        camera_name=camera.name,
        state=state,  # type: ignore[arg-type]
        is_enabled=settings.is_enabled if settings else True,
        allowed_rate=settings.allowed_rate if settings else 0.01,
        severity=settings.severity if settings else "low",  # type: ignore[arg-type]
        collected=collected,
        needed=anomaly.MIN_SAMPLES,
        calibrated_at=baseline.created_at if baseline else None,
        calibrated_by=baseline.created_by if baseline else None,
        covers_from=baseline.covers_from if baseline else None,
        covers_until=baseline.covers_until if baseline else None,
        sample_count=baseline.sample_count if baseline else None,
        flagged_rate=baseline.flagged_rate if baseline else None,
        judged=judged,
        reported=reported,
        reviewed_valid=verdicts.get("valid", 0),
        reviewed_false=verdicts.get("false_positive", 0),
    )


def _camera(db: Session, camera_id: uuid.UUID) -> Camera:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise NotFound("This camera no longer exists.")
    return camera
