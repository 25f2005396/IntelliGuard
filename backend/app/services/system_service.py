"""Live measurements of this host. A sensor that is missing is omitted, never guessed."""

import logging
import shutil
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any

import psutil
import pynvml
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import __version__
from app.core.config import get_settings
from app.core.telemetry import Timings, telemetry
from app.database.base import utcnow
from app.models import Camera, Evidence, SystemSample, User, UserSession
from app.schemas.system import (
    GpuOut,
    ProblemOut,
    SystemStatusOut,
    TimingOut,
    VisionOut,
    WorkerOut,
)
from app.services.monitor_service import in_milliseconds
from app.services.runtime import Runtime

logger = logging.getLogger("intelliguard.system")
_process = psutil.Process()
_started_at: datetime = utcnow()
_last_errors = [0]
LOW_SPACE = 10 * 1024**3
CRITICAL_SPACE = 1024**3
SLOW_DATABASE_MS = 100.0
SLOW_ALERT_MS = 3000.0


class CpuSampler:
    """CPU use since the previous sample. Readings under a second apart would be noise.

    psutil.cpu_percent() is not used, because it keeps a separate baseline for each thread and
    returns 0 on the first call from each of the API's worker threads.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._times = psutil.cpu_times()
        self._taken_at = time.monotonic()
        self._value: float | None = None

    def read(self) -> float:
        with self._lock:
            age = time.monotonic() - self._taken_at
            if self._value is None and age < 1:
                time.sleep(1 - age)
            if self._value is None or age >= 1:
                now = psutil.cpu_times()
                total = sum(now) - sum(self._times)
                idle = now.idle - self._times.idle
                self._value = round(100 * (1 - idle / total), 1) if total > 0 else 0.0
                self._times, self._taken_at = now, time.monotonic()
            return self._value


_cpu = CpuSampler()


def database_latency_ms(db: Session) -> float:
    started = time.perf_counter()
    db.execute(text("SELECT 1"))
    return round((time.perf_counter() - started) * 1000, 2)


class Recent[T]:
    """Keeps a slow reading for a second, so that many viewers cost no more than one."""

    def __init__(self, read: Callable[[], T]) -> None:
        self._read, self._lock = read, threading.Lock()
        self._value: tuple[float, T] | None = None

    def get(self) -> T:
        with self._lock:
            if self._value is None or time.monotonic() - self._value[0] >= 1:
                self._value = (time.monotonic(), self._read())
            return self._value[1]

    def forget(self) -> None:
        self._value = None


def read_gpus() -> list[GpuOut]:
    try:
        pynvml.nvmlInit()
    except pynvml.NVMLError:
        return []
    try:
        gpus = []
        for index in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(index)
            memory = pynvml.nvmlDeviceGetMemoryInfo(handle)
            name = pynvml.nvmlDeviceGetName(handle)
            gpus.append(
                GpuOut(
                    name=name.decode() if isinstance(name, bytes) else name,
                    utilization_percent=pynvml.nvmlDeviceGetUtilizationRates(handle).gpu,
                    memory_used_bytes=memory.used,
                    memory_total_bytes=memory.total,
                    temperature_c=pynvml.nvmlDeviceGetTemperature(
                        handle, pynvml.NVML_TEMPERATURE_GPU
                    ),
                )
            )
        return gpus
    except pynvml.NVMLError as error:
        logger.warning("GPU reading failed: %s", error)
        return []
    finally:
        pynvml.nvmlShutdown()


_gpus = Recent(read_gpus)


def read_vision(runtime: Runtime) -> VisionOut:
    supervisor = runtime.supervisor
    memory = _memory_of(supervisor.pid, int(time.monotonic() / 5)) if supervisor.pid else None
    return VisionOut(
        state=supervisor.state,
        restarts=supervisor.restarts,
        memory_bytes=memory,
        active_cameras=supervisor.active_count,
        detector=supervisor.detector,
        video_viewers=runtime.frames.viewer_count,
        live_connections=runtime.messages.client_count,
    )


@lru_cache(maxsize=4)
def _memory_of(pid: int, _period: int) -> int | None:
    """Looks through all processes of the computer, so only once in 5 seconds."""
    try:
        # On Windows the virtual environment starts Python through a small launcher process.
        process = psutil.Process(pid)
        return sum(p.memory_info().rss for p in (process, *process.children(recursive=True)))
    except psutil.Error:
        return None


def get_status(db: Session, runtime: Runtime) -> SystemStatusOut:
    settings = get_settings()
    now = utcnow()
    memory = psutil.virtual_memory()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(settings.storage_dir)
    enabled = {str(i) for i in db.scalars(select(Camera.id).where(Camera.is_enabled))}
    online = sum(
        s.status == "online" and s.camera_id in enabled for s in runtime.supervisor.statuses()
    )
    result = SystemStatusOut(
        version=__version__,
        environment=settings.environment,
        started_at=_started_at,
        checked_at=now,
        database_engine=db.get_bind().dialect.name,
        database_latency_ms=database_latency_ms(db),
        cpu_percent=_cpu.read(),
        cpu_count=psutil.cpu_count() or 1,
        memory_used_bytes=memory.total - memory.available,
        memory_total_bytes=memory.total,
        process_memory_bytes=_process.memory_info().rss,
        storage_used_bytes=disk.used,
        storage_total_bytes=disk.total,
        gpus=_gpus.get(),
        vision=read_vision(runtime),
        active_users=db.scalar(select(func.count(User.id)).where(User.is_active)) or 0,
        active_sessions=db.scalar(
            select(func.count(UserSession.id)).where(
                UserSession.revoked_at.is_(None), UserSession.expires_at > now
            )
        )
        or 0,
        cameras_enabled=len(enabled),
        cameras_online=online,
        workers=[
            WorkerOut(name=w.name, alive=w.is_alive, queued=w.queued, capacity=w.capacity)
            for w in runtime.workers()
        ],
        requests=_timing(telemetry.requests),
        failed_requests=telemetry.failed_requests,
        alerts=_timing(telemetry.alerts),
        evidence_bytes=db.scalar(select(func.sum(Evidence.size_bytes))) or 0,
        problems=[],
    )
    result.problems = find_problems(result, _skipped_before(db, now))
    return result


def _timing(timings: Timings) -> TimingOut:
    values = timings.recent()
    return TimingOut(
        count=len(values),
        p50_ms=in_milliseconds(values, 0.5),
        p95_ms=in_milliseconds(values, 0.95),
    )


def _skipped_before(db: Session, now: datetime) -> bool:
    """Whether the last saved reading had the detector behind too. A starting camera is not."""
    last = db.execute(
        select(SystemSample.skipped_fps, SystemSample.analysed_fps)
        .where(SystemSample.observed_at > now - timedelta(minutes=3))
        .order_by(SystemSample.observed_at.desc())
        .limit(1)
    ).first()
    return last is not None and (last[0] or 0) > (last[1] or 0)


def find_problems(s: SystemStatusOut, skipped_before: bool = False) -> list[ProblemOut]:
    """What a person should look at, the most urgent first."""
    found = []

    def add(severity: Any, text: str) -> None:
        found.append(ProblemOut(severity=severity, text=text))

    for worker in s.workers:
        if not worker.alive:
            add("critical", f"The background task “{worker.name}” has stopped. Restart the server.")
        elif worker.queued is not None and worker.queued > (worker.capacity or 1000) / 2:
            add("warning", f"{worker.queued} entries wait for the task “{worker.name}”.")
    free = s.storage_total_bytes - s.storage_used_bytes
    if free < CRITICAL_SPACE:
        add("critical", "Almost no storage is left. New clips are not saved below 1 GB.")
    elif free < LOW_SPACE:
        add("warning", f"Only {free / 1024**3:.1f} GB of storage are left.")
    if s.vision.state == "restarting":
        add("critical", "The vision process stopped and is being restarted.")
    if s.vision.detector.state == "failed":
        add("critical", "The detector does not work, so nothing is recognised.")
    if missing := s.cameras_enabled - s.cameras_online:
        add("warning", f"{missing} of {s.cameras_enabled} switched-on cameras deliver no pictures.")
    detector = s.vision.detector
    if skipped_before and (detector.skipped_per_second or 0) > (detector.frames_per_second or 0):
        add("warning", "The detector skips more pictures than it analyses. Use fewer cameras.")
    if s.memory_used_bytes > 0.95 * s.memory_total_bytes:
        add("warning", "Memory is almost full.")
    if s.database_latency_ms > SLOW_DATABASE_MS:
        add("warning", f"The database needs {s.database_latency_ms:.0f} ms for the simplest query.")
    if s.alerts.p95_ms and s.alerts.p95_ms > SLOW_ALERT_MS:
        add("warning", f"Alerts take up to {s.alerts.p95_ms / 1000:.1f} seconds.")
    return sorted(found, key=lambda p: p.severity != "critical")


def read_sample(db: Session, runtime: Runtime) -> SystemSample:
    s = get_status(db, runtime)
    gpu, detector = s.gpus[0] if s.gpus else None, s.vision.detector
    errors = telemetry.errors
    since_last, _last_errors[0] = errors - _last_errors[0], errors
    return SystemSample(
        cpu_percent=s.cpu_percent,
        memory_percent=round(100 * s.memory_used_bytes / s.memory_total_bytes, 1),
        storage_percent=round(100 * s.storage_used_bytes / s.storage_total_bytes, 1),
        gpu_percent=gpu.utilization_percent if gpu else None,
        gpu_memory_percent=(
            round(100 * gpu.memory_used_bytes / gpu.memory_total_bytes, 1) if gpu else None
        ),
        database_ms=s.database_latency_ms,
        cameras_enabled=s.cameras_enabled,
        cameras_online=s.cameras_online,
        analysed_fps=detector.frames_per_second,
        skipped_fps=detector.skipped_per_second,
        inference_ms=detector.inference_ms,
        queued=sum(w.queued or 0 for w in s.workers),
        connections=s.vision.live_connections,
        request_p95_ms=s.requests.p95_ms,
        alert_p95_ms=s.alerts.p95_ms,
        errors=since_last,
        process_bytes=s.process_memory_bytes,
    )
