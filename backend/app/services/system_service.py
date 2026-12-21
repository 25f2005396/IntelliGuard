"""Live measurements of this host. A sensor that is missing is omitted, never guessed."""

import logging
import shutil
import threading
import time
from datetime import datetime

import psutil
import pynvml
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import __version__
from app.core.config import get_settings
from app.database.base import utcnow
from app.models import User, UserSession
from app.schemas.system import GpuOut, SystemStatusOut

logger = logging.getLogger("intelliguard.system")
_process = psutil.Process()
_started_at: datetime = utcnow()


class CpuSampler:
    """CPU use since the previous sample. Readings under a second apart would be noise."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        psutil.cpu_percent()  # The first call only sets the baseline.
        self._taken_at = time.monotonic()
        self._value: float | None = None

    def read(self) -> float:
        with self._lock:
            age = time.monotonic() - self._taken_at
            if self._value is None and age < 1:
                time.sleep(1 - age)
            if self._value is None or age >= 1:
                self._value = psutil.cpu_percent()
                self._taken_at = time.monotonic()
            return self._value


_cpu = CpuSampler()


def database_latency_ms(db: Session) -> float:
    started = time.perf_counter()
    db.execute(text("SELECT 1"))
    return round((time.perf_counter() - started) * 1000, 2)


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


def get_status(db: Session) -> SystemStatusOut:
    settings = get_settings()
    now = utcnow()
    memory = psutil.virtual_memory()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(settings.storage_dir)
    return SystemStatusOut(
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
        gpus=read_gpus(),
        active_users=db.scalar(select(func.count(User.id)).where(User.is_active)) or 0,
        active_sessions=db.scalar(
            select(func.count(UserSession.id)).where(
                UserSession.revoked_at.is_(None), UserSession.expires_at > now
            )
        )
        or 0,
    )
