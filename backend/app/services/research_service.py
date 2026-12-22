"""Datasets and experiments. Measurements run one at a time in their own process."""

import csv
import hashlib
import io
import json
import logging
import os
import subprocess
import sys
import threading
import uuid
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import BACKEND_DIR, REPO_DIR, get_settings
from app.core.errors import Conflict, Invalid, NotFound
from app.database.base import utcnow
from app.database.session import new_session
from app.models import (
    AuditLog,
    Camera,
    Dataset,
    DetectionEvent,
    Experiment,
    OperatorFeedback,
)
from app.research.datasets import format_of
from app.schemas.common import PageParams
from app.schemas.research import (
    CalibrationOut,
    DatasetChange,
    DatasetIn,
    DatasetOut,
    DeploymentOut,
    ExperimentDetailOut,
    ExperimentIn,
    ExperimentOut,
    FeedbackQualityOut,
    FolderOut,
    ModelsOut,
    ModelUseOut,
    QualityOut,
)
from app.services import audit_service, detection_service, settings_service
from app.services.context import Actor
from app.services.workers import Worker
from app.vision.models import ALL_MODELS

logger = logging.getLogger("intelliguard.research")
MAX_SECONDS = 2 * 3600.0
MAX_WAITING = 20
CONFIDENCES = tuple(round(0.05 * n, 2) for n in range(6, 20))
# These depend on the moment. Everything else must be the same when repeated.
VARIES = {
    "fps",
    "latency_ms",
    "latency_p95_ms",
    "cpu_percent",
    "gpu_percent",
    "memory_mb",
    "gpu_memory_mb",
}


def datasets_dir() -> Path:
    return get_settings().storage_dir / "datasets"


class ResearchRunner:
    """Takes waiting work from the database, so nothing is lost when the server restarts."""

    def __init__(self) -> None:
        self._wake = threading.Event()
        self._closing = False
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._current: uuid.UUID | None = None
        self._progress = 0.0
        self._cancelled = False
        self._thread = threading.Thread(target=self._run, name="research", daemon=True)
        self._thread.start()

    @property
    def worker(self) -> Worker:
        return Worker("research", self._thread)

    def wake(self) -> None:
        self._wake.set()

    def progress_of(self, key: uuid.UUID) -> float | None:
        return self._progress if self._current == key else None

    def cancel(self, key: uuid.UUID) -> None:
        with self._lock:
            if self._current == key:
                self._cancelled = True
                if self._process:
                    self._process.kill()

    def close(self) -> None:
        self._closing = True
        with self._lock:
            if self._process:
                self._process.kill()
        self._wake.set()
        self._thread.join(10)

    def _run(self) -> None:
        while not self._closing:
            try:
                while not self._closing and self._next():
                    pass
            except Exception:
                logger.exception("research work failed")
            self._wake.wait(30)
            self._wake.clear()

    def _next(self) -> bool:
        with new_session() as db:
            dataset = db.scalar(
                select(Dataset).where(Dataset.status == "checking").order_by(Dataset.created_at)
            )
            if dataset:
                self._check(db, dataset)
                return True
            experiment = db.scalar(
                select(Experiment)
                .where(Experiment.status == "queued")
                .order_by(Experiment.created_at)
            )
            if experiment:
                self._measure(db, experiment)
                return True
        return False

    def _check(self, db: Session, dataset: Dataset) -> None:
        key, job = dataset.id, {"op": "inspect", "folder": str(datasets_dir() / dataset.folder)}
        db.rollback()  # No open transaction during the work.
        answer = self._work(key, job)
        if self._closing:
            return  # Checked again after the restart.
        changes: dict[str, Any] = {"status": "failed", "error": answer.get("error")}
        if result := answer.get("result"):
            changes = {
                **result,
                "error": None,
                "status": "invalid" if result["errors"] else "ready",
            }
        db.execute(update(Dataset).where(Dataset.id == key).values(**changes))
        db.commit()

    def _measure(self, db: Session, experiment: Experiment) -> None:
        settings, key = get_settings(), experiment.id
        job = {
            "op": "measure",
            "kind": experiment.kind,
            "folder": str(datasets_dir() / experiment.dataset.folder),
            "checksum": experiment.dataset.checksum,
            "config": {**experiment.config, "models_dir": str(settings.models_dir)},
        }
        experiment.status, experiment.started_at = "running", utcnow()
        db.commit()
        cameras = db.scalar(select(func.count(Camera.id)).where(Camera.is_enabled)) or 0
        db.rollback()
        answer = self._work(key, job)
        changes: dict[str, Any] = {"finished_at": utcnow()}
        if self._cancelled:
            changes |= {"status": "cancelled"}
        elif result := answer.get("result"):
            environment = result.pop("environment")
            # Speed suffers when cameras use the same GPU at that time.
            environment |= {"code": code_version(), "running_cameras": cameras}
            changes |= {"status": "done", "environment": environment, **result}
        else:
            stopped = "The server stopped." if self._closing else answer.get("error")
            changes |= {"status": "failed", "error": stopped}
        db.execute(update(Experiment).where(Experiment.id == key).values(**changes))
        db.commit()

    def _work(self, key: uuid.UUID, job: dict[str, Any]) -> dict[str, Any]:
        """Runs one job and returns its answer."""
        # Like the vision process, it gets none of the application's secrets.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("IG_")}
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        with self._lock:
            if self._closing:
                return {}
            process = subprocess.Popen(
                [sys.executable, "-m", "app.research.worker"],
                cwd=BACKEND_DIR,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                creationflags=flags,
            )
            self._process, self._current = process, key
            self._progress, self._cancelled = 0.0, False
        timer = threading.Timer(MAX_SECONDS, process.kill)
        timer.start()
        answer: dict[str, Any] = {}
        try:
            assert process.stdin and process.stdout  # noqa: S101
            process.stdin.write(json.dumps(job) + "\n")
            process.stdin.close()
            for line in process.stdout:
                message = json.loads(line)
                if "progress" in message:
                    self._progress = message["progress"]
                else:
                    answer = message
        except OSError, ValueError:
            logger.warning("the research process ended early")
        finally:
            timer.cancel()
            process.wait()
            with self._lock:
                self._process = self._current = None
        return answer or {"error": "It ended without a result, or took longer than two hours."}


@lru_cache
def code_version() -> str:
    """The commit if there is one, and a checksum of the code that really runs."""
    total = hashlib.sha256()
    for path in sorted((BACKEND_DIR / "app").rglob("*.py")):
        total.update(path.relative_to(BACKEND_DIR).as_posix().encode() + path.read_bytes())
    commit = ""
    try:
        head = (REPO_DIR / ".git" / "HEAD").read_text().strip()
        if head.startswith("ref: "):
            head = (REPO_DIR / ".git" / head[5:]).read_text().strip()
        commit = f"{head[:10]} "
    except OSError:
        pass  # Installed without Git.
    return f"{commit}code {total.hexdigest()[:12]}"


def recover(db: Session) -> None:
    """A measurement that a stopped server left behind is not finished by itself."""
    db.execute(
        update(Experiment)
        .where(Experiment.status == "running")
        .values(status="failed", error="The server stopped.", finished_at=utcnow())
    )
    db.commit()


# Datasets


def list_folders() -> list[FolderOut]:
    root = datasets_dir()
    if not root.is_dir():
        return []
    return [
        FolderOut(name=p.name, kind=format_of(p))  # type: ignore[arg-type]
        for p in sorted(root.iterdir())
        if p.is_dir()
    ]


def list_datasets(db: Session, runner: ResearchRunner) -> list[DatasetOut]:
    rows = db.scalars(select(Dataset).order_by(Dataset.name, Dataset.version.desc()))
    return [dataset_out(d, runner) for d in rows]


def dataset_out(dataset: Dataset, runner: ResearchRunner) -> DatasetOut:
    out = DatasetOut.model_validate(dataset)
    return out.model_copy(update={"progress": runner.progress_of(dataset.id)})


def get_dataset(db: Session, dataset_id: uuid.UUID) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise NotFound("This dataset no longer exists.")
    return dataset


def register(db: Session, actor: Actor, data: DatasetIn) -> Dataset:
    """A new name gives version 1, a known one the next version."""
    root = datasets_dir().resolve()
    folder = (root / data.folder).resolve()
    if folder.parent != root or not folder.is_dir():
        raise Invalid(
            "There is no such folder in storage/datasets on the server.",
            details={"field": "folder"},
        )
    newest = db.scalar(select(func.max(Dataset.version)).where(Dataset.name == data.name)) or 0
    dataset = Dataset(**data.model_dump(), version=newest + 1, author_label=actor.user.full_name)
    db.add(dataset)
    db.flush()
    _record(db, actor, "datasets.register", dataset, version=dataset.version)
    db.commit()
    return dataset


def change_dataset(
    db: Session, actor: Actor, dataset_id: uuid.UUID, data: DatasetChange
) -> Dataset:
    dataset = get_dataset(db, dataset_id)
    for key, value in data.model_dump().items():
        setattr(dataset, key, value)
    _record(db, actor, "datasets.update", dataset, version=dataset.version)
    db.commit()
    return dataset


def remove_dataset(db: Session, actor: Actor, dataset_id: uuid.UUID) -> None:
    """Forgets the version. The files stay."""
    dataset = get_dataset(db, dataset_id)
    if db.scalar(select(Experiment.id).where(Experiment.dataset_id == dataset_id).limit(1)):
        raise Conflict("Experiments used this version, so it is kept with them.")
    if dataset.status == "checking":
        raise Conflict("Wait until the check is finished.")
    _record(db, actor, "datasets.delete", dataset, version=dataset.version)
    db.delete(dataset)
    db.commit()


# Experiments


def list_experiments(
    db: Session,
    params: PageParams,
    *,
    kind: str | None = None,
    dataset_id: uuid.UUID | None = None,
    status: str | None = None,
) -> tuple[list[Experiment], int]:
    conditions = []
    if kind:
        conditions.append(Experiment.kind == kind)
    if dataset_id:
        conditions.append(Experiment.dataset_id == dataset_id)
    if status:
        conditions.append(Experiment.status == status)
    total = db.scalar(select(func.count(Experiment.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(Experiment)
        .where(*conditions)
        .order_by(Experiment.created_at.desc(), Experiment.id)
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total


def get_experiment(db: Session, experiment_id: uuid.UUID) -> Experiment:
    experiment = db.get(Experiment, experiment_id)
    if experiment is None:
        raise NotFound("This experiment no longer exists.")
    return experiment


def experiment_out(experiment: Experiment, runner: ResearchRunner) -> ExperimentOut:
    return ExperimentOut.model_validate(_fields(experiment, runner))


def detail_out(db: Session, experiment: Experiment, runner: ResearchRunner) -> ExperimentDetailOut:
    differs = None
    first = db.get(Experiment, experiment.repeat_of) if experiment.repeat_of else None
    if first and first.status == experiment.status == "done":
        differs = sorted(
            key
            for key in (first.metrics.keys() | experiment.metrics.keys()) - VARIES
            if first.metrics.get(key) != experiment.metrics.get(key)
        )
    return ExperimentDetailOut.model_validate(
        {
            **_fields(experiment, runner),
            "dataset_checksum": experiment.dataset.checksum,
            "rows": experiment.rows,
            "curve": experiment.curve,
            "environment": experiment.environment,
            "differs": differs,
        }
    )


def _fields(experiment: Experiment, runner: ResearchRunner) -> dict[str, Any]:
    names = ExperimentOut.model_fields.keys() - {"dataset_name", "dataset_version", "progress"}
    return {
        **{name: getattr(experiment, name) for name in names},
        "dataset_name": experiment.dataset.name,
        "dataset_version": experiment.dataset.version,
        "progress": runner.progress_of(experiment.id),
    }


def start(db: Session, actor: Actor, data: ExperimentIn) -> Experiment:
    dataset = get_dataset(db, data.dataset_id)
    if dataset.status != "ready" or dataset.kind is None:
        raise Conflict("This dataset is not ready. Check its problems first.")
    if not dataset.statistics["splits"].get(data.split, {}).get("items"):
        raise Invalid("This dataset has no such split.", details={"field": "split"})
    if dataset.kind == "movement":
        config = data.model_dump(include={"split", "approach", "allowed_rate", "limit", "seed"})
    else:
        if data.model is None:
            raise Invalid("Choose a model.", details={"field": "model"})
        detection_service.require_installed(data.model, "model")
        config = data.model_dump(
            include={"split", "model", "confidence", "device", "limit", "seed"}
        )
        if dataset.kind == "tracking":
            config["frame_step"] = data.frame_step
    return _queue(db, actor, data.name, dataset, config)


def repeat(db: Session, actor: Actor, experiment_id: uuid.UUID) -> Experiment:
    """The same settings and data again, to see whether the result is the same."""
    first = get_experiment(db, experiment_id)
    return _queue(db, actor, first.name, first.dataset, first.config, first.repeat_of or first.id)


def _queue(
    db: Session,
    actor: Actor,
    name: str,
    dataset: Dataset,
    config: dict[str, Any],
    repeat_of: uuid.UUID | None = None,
) -> Experiment:
    waiting = db.scalar(
        select(func.count(Experiment.id)).where(Experiment.status.in_(("queued", "running")))
    )
    if (waiting or 0) >= MAX_WAITING:
        raise Conflict(f"{MAX_WAITING} experiments are waiting already.")
    experiment = Experiment(
        name=name,
        kind=dataset.kind or "",
        dataset=dataset,
        config=config,
        repeat_of=repeat_of,
        author_label=actor.user.full_name,
    )
    db.add(experiment)
    db.flush()
    _record(db, actor, "experiments.start", experiment, dataset=f"{dataset.name} {dataset.version}")
    db.commit()
    return experiment


def cancel(
    db: Session, actor: Actor, runner: ResearchRunner, experiment_id: uuid.UUID
) -> Experiment:
    experiment = get_experiment(db, experiment_id)
    if experiment.status not in ("queued", "running"):
        raise Conflict("This experiment has ended already.")
    _record(db, actor, "experiments.cancel", experiment)
    db.execute(
        update(Experiment)
        .where(Experiment.id == experiment_id, Experiment.status == "queued")
        .values(status="cancelled", finished_at=utcnow())
    )
    db.commit()
    runner.cancel(experiment_id)  # The runner writes the end of a running one.
    db.refresh(experiment)
    return experiment


def remove(db: Session, actor: Actor, experiment_id: uuid.UUID) -> None:
    experiment = get_experiment(db, experiment_id)
    if experiment.status in ("queued", "running"):
        raise Conflict("Cancel the experiment first.")
    _record(db, actor, "experiments.delete", experiment)
    db.delete(experiment)
    db.commit()


def export(db: Session, ids: Sequence[uuid.UUID], as_csv: bool) -> str:
    """Settings, results and environment of finished experiments."""
    query = select(Experiment).where(Experiment.status == "done").order_by(Experiment.created_at)
    rows = db.scalars(query.where(Experiment.id.in_(ids)) if ids else query).unique().all()
    records = [
        {
            "id": str(e.id),
            "name": e.name,
            "kind": e.kind,
            "dataset": e.dataset.name,
            "dataset_version": e.dataset.version,
            "dataset_checksum": e.dataset.checksum,
            "dataset_license": e.dataset.license,
            "finished_at": e.finished_at.isoformat() if e.finished_at else None,
            "config": e.config,
            "metrics": e.metrics,
            "environment": e.environment,
            "rows": e.rows,
            "curve": e.curve,
        }
        for e in rows
    ]
    if not as_csv:
        return json.dumps(records, indent=2)
    flat = [
        {
            **{k: v for k, v in r.items() if not isinstance(v, dict | list)},
            **{
                f"{part}.{key}": value
                for part in ("config", "metrics", "environment")
                for key, value in r[part].items()
            },
        }
        for r in records
    ]
    return to_csv(flat)


def to_csv(rows: Sequence[dict[str, Any]]) -> str:
    columns = list(dict.fromkeys(key for row in rows for key in row))
    out = io.StringIO()
    writer = csv.DictWriter(out, columns, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows({k: _plain(v) for k, v in row.items()} for row in rows)
    return out.getvalue()


def _plain(value: Any) -> Any:
    """Spreadsheets run cells that start with these signs as formulas."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{value}"
    return value


# Models in use, and what people said about results


def list_models(db: Session) -> ModelsOut:
    chosen = settings_service.get_all(db)
    used = {chosen.detection_model, chosen.pose_model}
    counts = Counter(
        config.get("model")
        for config in db.scalars(select(Experiment.config).where(Experiment.status == "done"))
    )
    deployments = []
    changes = db.execute(
        select(AuditLog.created_at, AuditLog.actor_label, AuditLog.details)
        .where(AuditLog.action == "settings.update", AuditLog.outcome == "success")
        .order_by(AuditLog.created_at.desc())
        .limit(1000)
    )
    for at, who, details in changes:
        for key, task in (("detection_model", "detection"), ("pose_model", "pose")):
            if change := (details or {}).get(key):
                deployments.append(
                    DeploymentOut(
                        at=at,
                        by=who or "",
                        task=task,  # type: ignore[arg-type]
                        before=change["from"],
                        after=change["to"],
                    )
                )
    return ModelsOut(
        models=[
            ModelUseOut(
                name=m.name,
                task=m.task,
                description=m.description,
                license=m.license,
                sha256=ALL_MODELS[m.name].sha256,
                installed=m.installed,
                in_use=m.name in used or (m.task == "faces" and chosen.face_recognition),
                experiments=counts[m.name],
            )
            for m in detection_service.list_models()
        ],
        deployments=deployments,
    )


def quality(db: Session, since: datetime | None) -> FeedbackQualityOut:
    """What judgements say about results. It suggests nothing and changes nothing by itself."""
    reported = select(DetectionEvent.type, func.count()).group_by(DetectionEvent.type)
    judged = select(OperatorFeedback.event_type, OperatorFeedback.verdict, func.count()).group_by(
        OperatorFeedback.event_type, OperatorFeedback.verdict
    )
    sure = (
        select(DetectionEvent.confidence, OperatorFeedback.verdict)
        .join(OperatorFeedback, OperatorFeedback.event_id == DetectionEvent.id)
        .where(
            DetectionEvent.confidence.is_not(None),
            OperatorFeedback.verdict.in_(("valid", "false_positive")),
        )
    )
    if since:
        reported = reported.where(DetectionEvent.occurred_at >= since)
        judged = judged.where(OperatorFeedback.occurred_at >= since)
        sure = sure.where(DetectionEvent.occurred_at >= since)
    totals: dict[str, int] = {t: n for t, n in db.execute(reported)}
    verdicts: Counter[tuple[str, str]] = Counter()
    for kind, verdict, number in db.execute(judged):
        verdicts[kind, verdict] = number
    pairs = db.execute(sure).all()
    types = []
    for kind in sorted(totals.keys() | {k for k, _ in verdicts}):
        valid, false = verdicts[kind, "valid"], verdicts[kind, "false_positive"]
        types.append(
            QualityOut(
                event_type=kind,  # type: ignore[arg-type]
                reported=totals.get(kind, 0),
                valid=valid,
                false_positive=false,
                needs_review=verdicts[kind, "needs_review"],
                missed=verdicts[kind, "missed"],
                precision=valid / (valid + false) if valid + false else None,
            )
        )
    return FeedbackQualityOut(
        types=types,
        calibration=[
            CalibrationOut(
                confidence=limit,
                valid_kept=sum(c >= limit and v == "valid" for c, v in pairs),
                false_kept=sum(c >= limit and v == "false_positive" for c, v in pairs),
            )
            for limit in CONFIDENCES
        ]
        if pairs
        else [],
        current_confidences=sorted(set(db.scalars(select(Camera.detection_confidence)))),
    )


def export_judged(db: Session) -> str:
    """Judged events for error analysis and for choosing data to label. No pictures."""
    rows = db.execute(
        select(OperatorFeedback, DetectionEvent)
        .outerjoin(DetectionEvent, DetectionEvent.id == OperatorFeedback.event_id)
        .order_by(OperatorFeedback.occurred_at)
    )
    return to_csv(
        [
            {
                "event_id": str(f.event_id or ""),
                "type": f.event_type,
                "occurred_at": f.occurred_at.isoformat(),
                "verdict": f.verdict,
                "note": f.note or "",
                "camera": e.camera_name if e else "",
                "rule": e.rule_name if e else "",
                "object": (e.class_name or "") if e else "",
                "confidence": e.confidence if e else None,
                "model": (e.model or "") if e else "",
                "evidence": " ".join(i.storage_key for i in e.evidence) if e else "",
            }
            for f, e in rows
        ]
    )


def _record(
    db: Session, actor: Actor, action: str, target: Dataset | Experiment, **details: Any
) -> None:
    kind = "dataset" if isinstance(target, Dataset) else "experiment"
    audit_service.record_by(db, actor, action, (kind, target.id, target.name), **details)
