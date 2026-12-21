"""Uploaded video files."""

import logging
import shutil
import uuid
from datetime import timedelta
from pathlib import Path, PurePath

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, Conflict, Invalid, NotFound
from app.database.base import utcnow
from app.models import Camera, Video
from app.services import audit_service
from app.services.context import Actor
from app.services.vision_supervisor import VisionSupervisor

logger = logging.getLogger("intelliguard.videos")
FREE_SPACE_RESERVE = 1024**3
ABANDONED_AFTER = timedelta(hours=24)


class TooLarge(AppError):
    status_code = 413
    code = "too_large"


def detect_extension(head: bytes) -> str | None:
    """Judge by content, not by name.

    FFmpeg would also open playlists, which can point at other files or addresses, so only real
    video containers are accepted.
    """
    if head[4:8] == b"ftyp":
        return ".mp4"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return ".avi"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ".mkv"
    return None


def path_of(video: Video) -> Path:
    return get_settings().storage_dir / video.storage_key


def begin_upload() -> uuid.UUID:
    folder = get_settings().storage_dir / "videos"
    folder.mkdir(parents=True, exist_ok=True)
    upload_id = uuid.uuid4()
    _part_path(upload_id).touch(exist_ok=False)
    return upload_id


def append(upload_id: uuid.UUID, offset: int, piece: bytes) -> int:
    """Add the next piece and return the new size.

    Videos arrive in pieces because proxies, Next.js among them, limit the size of a request.
    """
    path = _part_path(upload_id)
    if not path.exists():
        raise NotFound("This upload no longer exists. Start again.")
    size = path.stat().st_size
    if offset != size:
        raise Conflict("The pieces arrived out of order.", details={"expected_offset": size})
    size += len(piece)
    if size > get_settings().max_video_mb * 1024 * 1024:
        path.unlink()
        raise TooLarge(f"Videos can be at most {get_settings().max_video_mb} MB.")
    if shutil.disk_usage(path.parent).free - len(piece) < FREE_SPACE_RESERVE:
        path.unlink()
        raise AppError("The server is running out of disk space.", code="storage_full")
    with path.open("ab") as file:
        file.write(piece)
    return size


def finish_upload(
    db: Session, actor: Actor, supervisor: VisionSupervisor, upload_id: uuid.UUID, filename: str
) -> Video:
    part = _part_path(upload_id)
    if not part.exists():
        raise NotFound("This upload no longer exists. Start again.")
    path = part
    try:
        with part.open("rb") as file:
            extension = detect_extension(file.read(16))
        if extension is None:
            raise Invalid("Upload an MP4, MOV, AVI, MKV or WebM video.", code="unsupported_video")
        # Opened in the vision process, so a file that crashes the decoder cannot stop the API.
        result, _ = supervisor.probe({"kind": "video", "path": str(part)})
        if not result["ok"]:
            raise Invalid("This video could not be read.", code="unreadable_video")
        path = part.rename(part.with_suffix(extension))
        video = Video(
            original_name=PurePath(filename.replace("\\", "/")).name[:200] or "video",
            storage_key=f"videos/{path.name}",
            size_bytes=path.stat().st_size,
            width=result["width"],
            height=result["height"],
            uploaded_by=actor.user.id,
        )
        db.add(video)
        db.flush()
        audit_service.record_by(
            db, actor, "videos.upload", ("video", video.id, video.original_name)
        )
        db.commit()
    except Exception:
        _unlink(path)
        raise
    return video


def _part_path(upload_id: uuid.UUID) -> Path:
    return get_settings().storage_dir / "videos" / f"{upload_id}.part"


def remove_unused(db: Session, video_id: uuid.UUID) -> None:
    """Delete a video that no camera uses any more."""
    video = db.get(Video, video_id)
    if video is None or db.scalar(select(Camera.id).where(Camera.video_id == video_id)):
        return
    path = path_of(video)
    db.delete(video)
    db.commit()
    _unlink(path)


def clean_up(db: Session) -> None:
    """Remove uploads that were interrupted or never attached to a camera. Run at start-up."""
    known = set(db.scalars(select(Video.storage_key)))
    for path in (get_settings().storage_dir / "videos").glob("*"):
        if f"videos/{path.name}" not in known:
            _unlink(path)
    abandoned = db.scalars(
        select(Video.id)
        .outerjoin(Camera, Camera.video_id == Video.id)
        .where(Camera.id.is_(None), Video.created_at < utcnow() - ABANDONED_AFTER)
    ).all()
    for video_id in abandoned:
        remove_unused(db, video_id)


def _unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as error:  # Windows refuses while the file is still open.
        logger.warning("could not delete %s: %s", path.name, type(error).__name__)
