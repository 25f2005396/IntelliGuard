"""Datasets, experiments and quality. Nothing here changes how cameras are watched."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime

from app.api.deps import AppRuntime, Db, Paging, requires
from app.core.permissions import Perm
from app.schemas.common import Page
from app.schemas.research import (
    DatasetChange,
    DatasetIn,
    DatasetOut,
    ExperimentDetailOut,
    ExperimentIn,
    ExperimentOut,
    FeedbackQualityOut,
    FolderOut,
    Kind,
    ModelsOut,
)
from app.services import research_service
from app.services.context import Actor

router = APIRouter(tags=["research"])
Viewer = Annotated[Actor, Depends(requires(Perm.RESEARCH_VIEW))]
Manager = Annotated[Actor, Depends(requires(Perm.RESEARCH_MANAGE))]
Status = Literal["queued", "running", "done", "failed", "cancelled"]


@router.get("/datasets")
def list_datasets(_: Viewer, db: Db, runtime: AppRuntime) -> list[DatasetOut]:
    return research_service.list_datasets(db, runtime.research)


@router.get("/datasets/folders")
def list_folders(_: Manager) -> list[FolderOut]:
    """Folders in storage/datasets on the server, with the format found in them."""
    return research_service.list_folders()


@router.post("/datasets", status_code=201)
def register(data: DatasetIn, actor: Manager, db: Db, runtime: AppRuntime) -> DatasetOut:
    """Checking the files goes on in the background."""
    dataset = research_service.register(db, actor, data)
    runtime.research.wake()
    return research_service.dataset_out(dataset, runtime.research)


@router.patch("/datasets/{dataset_id}")
def change_dataset(
    dataset_id: uuid.UUID, data: DatasetChange, actor: Manager, db: Db, runtime: AppRuntime
) -> DatasetOut:
    dataset = research_service.change_dataset(db, actor, dataset_id, data)
    return research_service.dataset_out(dataset, runtime.research)


@router.delete("/datasets/{dataset_id}", status_code=204)
def remove_dataset(dataset_id: uuid.UUID, actor: Manager, db: Db) -> None:
    research_service.remove_dataset(db, actor, dataset_id)


@router.get("/experiments")
def list_experiments(
    _: Viewer,
    db: Db,
    paging: Paging,
    runtime: AppRuntime,
    kind: Kind | None = None,
    dataset_id: uuid.UUID | None = None,
    status: Status | None = None,
) -> Page[ExperimentOut]:
    rows, total = research_service.list_experiments(
        db, paging, kind=kind, dataset_id=dataset_id, status=status
    )
    items = [research_service.experiment_out(e, runtime.research) for e in rows]
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.post("/experiments", status_code=201)
def start(data: ExperimentIn, actor: Manager, db: Db, runtime: AppRuntime) -> ExperimentOut:
    experiment = research_service.start(db, actor, data)
    runtime.research.wake()
    return research_service.experiment_out(experiment, runtime.research)


@router.get("/experiments/export")
def export(
    _: Viewer,
    db: Db,
    format: Literal["csv", "json"] = "csv",
    ids: Annotated[list[uuid.UUID], Query(max_length=100)] = [],  # noqa: B006
) -> Response:
    return _file(research_service.export(db, ids, format == "csv"), f"experiments.{format}")


@router.get("/experiments/{experiment_id}")
def get_experiment(
    experiment_id: uuid.UUID, _: Viewer, db: Db, runtime: AppRuntime
) -> ExperimentDetailOut:
    experiment = research_service.get_experiment(db, experiment_id)
    return research_service.detail_out(db, experiment, runtime.research)


@router.post("/experiments/{experiment_id}/repeat", status_code=201)
def repeat(experiment_id: uuid.UUID, actor: Manager, db: Db, runtime: AppRuntime) -> ExperimentOut:
    experiment = research_service.repeat(db, actor, experiment_id)
    runtime.research.wake()
    return research_service.experiment_out(experiment, runtime.research)


@router.post("/experiments/{experiment_id}/cancel")
def cancel(experiment_id: uuid.UUID, actor: Manager, db: Db, runtime: AppRuntime) -> ExperimentOut:
    experiment = research_service.cancel(db, actor, runtime.research, experiment_id)
    return research_service.experiment_out(experiment, runtime.research)


@router.delete("/experiments/{experiment_id}", status_code=204)
def remove(experiment_id: uuid.UUID, actor: Manager, db: Db) -> None:
    research_service.remove(db, actor, experiment_id)


@router.get("/research/models")
def list_models(_: Viewer, db: Db) -> ModelsOut:
    """Known models with their checksums, and when the ones in use were changed."""
    return research_service.list_models(db)


@router.get("/research/feedback")
def quality(_: Viewer, db: Db, since: AwareDatetime | None = None) -> FeedbackQualityOut:
    return research_service.quality(db, since)


@router.get("/research/feedback/export")
def export_judged(_: Manager, db: Db) -> Response:
    return _file(research_service.export_judged(db), "judged-events.csv")


def _file(content: str, name: str) -> Response:
    return Response(
        content,
        media_type="application/json" if name.endswith("json") else "text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "private, no-store",
        },
    )
