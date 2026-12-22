"""Possible movements between cameras, and the optional recognition of enrolled people."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from app.api.deps import AppRuntime, Db, Paging, requires
from app.core.errors import Invalid
from app.core.permissions import Perm
from app.database.session import new_session
from app.models import AuthorizedIdentity
from app.schemas.common import Page
from app.schemas.people import (
    AssociationOut,
    CameraLinkIn,
    CameraLinkOut,
    IdentityIn,
    IdentityOut,
    Review,
    ReviewIn,
    SightingOut,
)
from app.services import association_service, identity_service
from app.services.context import Actor

router = APIRouter(tags=["people"])
MAX_PORTRAIT = 8 * 1024 * 1024
PRIVATE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
CameraViewer = Annotated[Actor, Depends(requires(Perm.CAMERAS_VIEW))]
CameraManager = Annotated[Actor, Depends(requires(Perm.CAMERAS_MANAGE))]
EvidenceViewer = Annotated[Actor, Depends(requires(Perm.EVIDENCE_VIEW))]
Handler = Annotated[Actor, Depends(requires(Perm.INCIDENTS_MANAGE))]
IdentityViewer = Annotated[Actor, Depends(requires(Perm.IDENTITIES_VIEW))]
IdentityManager = Annotated[Actor, Depends(requires(Perm.IDENTITIES_MANAGE))]


@router.get("/camera-links")
def list_links(_: CameraViewer, db: Db) -> list[CameraLinkOut]:
    return [CameraLinkOut.model_validate(x) for x in association_service.list_links(db)]


@router.post("/camera-links", status_code=201)
def create_link(
    data: CameraLinkIn, actor: CameraManager, db: Db, runtime: AppRuntime
) -> CameraLinkOut:
    link = association_service.save_link(db, actor, data)
    runtime.reload()
    return CameraLinkOut.model_validate(link)


@router.put("/camera-links/{link_id}")
def update_link(
    link_id: uuid.UUID, data: CameraLinkIn, actor: CameraManager, db: Db, runtime: AppRuntime
) -> CameraLinkOut:
    link = association_service.save_link(db, actor, data, link_id)
    runtime.reload()
    return CameraLinkOut.model_validate(link)


@router.delete("/camera-links/{link_id}", status_code=204)
def delete_link(link_id: uuid.UUID, actor: CameraManager, db: Db, runtime: AppRuntime) -> None:
    association_service.delete_link(db, actor, link_id)
    runtime.reload()


@router.get("/associations")
def list_associations(
    _: EvidenceViewer,
    db: Db,
    paging: Paging,
    camera_id: uuid.UUID | None = None,
    status: Review | None = None,
) -> Page[AssociationOut]:
    """People who may have walked from one camera to another. Suggestions, not facts."""
    rows, total = association_service.list_matches(db, paging, camera_id=camera_id, status=status)
    return Page(items=rows, total=total, page=paging.page, page_size=paging.page_size)


@router.get("/associations/{match_id}/sequence")
def association_sequence(match_id: uuid.UUID, _: EvidenceViewer, db: Db) -> list[AssociationOut]:
    return association_service.sequence(db, match_id)


@router.get("/associations/{match_id}/pictures/{side}", response_class=FileResponse)
def association_picture(
    match_id: uuid.UUID, side: Literal["from", "to"], _: EvidenceViewer, db: Db
) -> FileResponse:
    path = association_service.picture_path(db, match_id, side)
    return FileResponse(path, media_type="image/jpeg", headers=PRIVATE)


@router.put("/associations/{match_id}/review")
def review_association(
    match_id: uuid.UUID, data: ReviewIn, actor: Handler, _: EvidenceViewer, db: Db
) -> AssociationOut:
    match = association_service.review(db, actor, match_id, data.status)
    return association_service.with_names(db, [match])[0]


def _identity(identity: AuthorizedIdentity) -> IdentityOut:
    out = IdentityOut.model_validate(identity)
    return out.model_copy(update={"portraits": len(identity.embeddings)})


@router.get("/identities")
def list_identities(_: IdentityViewer, db: Db) -> list[IdentityOut]:
    return [_identity(i) for i in identity_service.list_identities(db)]


@router.post("/identities", status_code=201)
def create_identity(data: IdentityIn, actor: IdentityManager, db: Db) -> IdentityOut:
    return _identity(identity_service.save(db, actor, data))


@router.put("/identities/{identity_id}")
def update_identity(
    identity_id: uuid.UUID, data: IdentityIn, actor: IdentityManager, db: Db, runtime: AppRuntime
) -> IdentityOut:
    identity = identity_service.save(db, actor, data, identity_id)
    runtime.identities.reload()
    return _identity(identity)


@router.delete("/identities/{identity_id}", status_code=204)
def delete_identity(
    identity_id: uuid.UUID, actor: IdentityManager, db: Db, runtime: AppRuntime
) -> None:
    identity_service.remove(db, actor, identity_id)
    runtime.identities.reload()


@router.post("/identities/{identity_id}/portraits", status_code=201)
async def add_portrait(
    identity_id: uuid.UUID, request: Request, actor: IdentityManager, runtime: AppRuntime
) -> IdentityOut:
    """The request body is a JPEG or PNG of one person. It is read and then discarded."""
    image = bytearray()
    async for chunk in request.stream():
        image += chunk
        if len(image) > MAX_PORTRAIT:
            raise Invalid("Use a picture of at most 8 MB.", details={"field": "portrait"})

    def enrol() -> IdentityOut:
        with new_session() as db:
            identity = identity_service.enrol(
                db, actor, runtime.supervisor, identity_id, bytes(image)
            )
            runtime.identities.reload()
            return _identity(identity)

    return await run_in_threadpool(enrol)


@router.delete("/identities/{identity_id}/portraits")
def forget_faces(
    identity_id: uuid.UUID, actor: IdentityManager, db: Db, runtime: AppRuntime
) -> IdentityOut:
    identity = identity_service.forget_faces(db, actor, identity_id)
    runtime.identities.reload()
    return _identity(identity)


@router.get("/identity-sightings")
def list_sightings(
    _: IdentityViewer,
    db: Db,
    paging: Paging,
    identity_id: uuid.UUID | None = None,
    status: Review | None = None,
) -> Page[SightingOut]:
    rows, total = identity_service.list_sightings(
        db, paging, identity_id=identity_id, status=status
    )
    return Page(items=rows, total=total, page=paging.page, page_size=paging.page_size)


@router.put("/identity-sightings/{sighting_id}/review")
def review_sighting(
    sighting_id: uuid.UUID, data: ReviewIn, actor: IdentityViewer, db: Db
) -> SightingOut:
    return identity_service.review_sighting(db, actor, sighting_id, data.status)
