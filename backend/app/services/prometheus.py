"""The current state in the text format of Prometheus."""

from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.core.telemetry import quantile, telemetry
from app.services import system_service
from app.services.runtime import Runtime

Value = tuple[dict[str, str], float | int | None]


def render(db: Session, runtime: Runtime) -> str:
    s = system_service.get_status(db, runtime)
    detector, gpus = s.vision.detector, list(enumerate(s.gpus))
    seconds = (telemetry.requests.recent(), telemetry.alerts.recent())
    lines: list[str] = []

    def add(name: str, kind: str, about: str, values: Iterable[Value] | float | int | None) -> None:
        rows = [({}, values)] if values is None or isinstance(values, int | float) else values
        known = [(labels, v) for labels, v in rows if v is not None]
        if not known:
            return  # Nothing was measured, which is not the same as zero.
        lines.append(f"# HELP intelliguard_{name} {about}")
        lines.append(f"# TYPE intelliguard_{name} {kind}")
        for labels, value in known:
            text = ",".join(f'{k}="{_escape(v)}"' for k, v in labels.items())
            lines.append(f"intelliguard_{name}{f'{{{text}}}' if text else ''} {value}")

    def each(label: str, pairs: Iterable[tuple[object, float | int | None]]) -> list[Value]:
        return [({label: str(key)}, value) for key, value in pairs]

    inference = detector.inference_ms / 1000 if detector.inference_ms else None
    cameras = (("enabled", s.cameras_enabled), ("online", s.cameras_online))
    free = s.storage_total_bytes - s.storage_used_bytes
    for name, about, value in (
        ("info", "Version of the API", each("version", [(s.version, 1)])),
        ("cpu_percent", "Use of all processors", s.cpu_percent),
        ("memory_used_bytes", "Memory in use on the host", s.memory_used_bytes),
        ("memory_total_bytes", "Memory of the host", s.memory_total_bytes),
        ("process_memory_bytes", "Memory of the API", s.process_memory_bytes),
        ("storage_free_bytes", "Free space where files are kept", free),
        ("storage_total_bytes", "Space where files are kept", s.storage_total_bytes),
        (
            "gpu_percent",
            "Use of the GPU",
            each("gpu", ((i, g.utilization_percent) for i, g in gpus)),
        ),
        (
            "gpu_memory_used_bytes",
            "GPU memory",
            each("gpu", ((i, g.memory_used_bytes) for i, g in gpus)),
        ),
        (
            "gpu_temperature_celsius",
            "Of the GPU",
            each("gpu", ((i, g.temperature_c) for i, g in gpus)),
        ),
        ("database_seconds", "Time of the simplest query", s.database_latency_ms / 1000),
        ("cameras", "Cameras by state", each("state", cameras)),
        ("frames_analysed_per_second", "Pictures looked at", detector.frames_per_second),
        ("frames_skipped_per_second", "Left out to stay current", detector.skipped_per_second),
        ("inference_seconds", "Time of one batch", inference),
        (
            "worker_up",
            "Whether a task runs",
            each("worker", ((w.name, int(w.alive)) for w in s.workers)),
        ),
        (
            "worker_queue_depth",
            "Work that waits",
            each("worker", ((w.name, w.queued) for w in s.workers)),
        ),
        ("live_connections", "Browsers with a live connection", s.vision.live_connections),
        ("video_viewers", "Open video streams", s.vision.video_viewers),
    ):
        add(name, "gauge", about, value)
    add("vision_restarts_total", "counter", "Restarts of the vision process", s.vision.restarts)
    add("errors_total", "counter", "Errors written to the log", telemetry.errors)
    failed = telemetry.failed_requests
    add("http_request_failures_total", "counter", "Answers with a server error", failed)
    for name, about, timings, recent in (
        ("http_request_seconds", "Time until an answer starts", telemetry.requests, seconds[0]),
        ("alert_seconds", "From the picture to the alert", telemetry.alerts, seconds[1]),
    ):
        lines.append(f"# HELP intelliguard_{name} {about}, quantiles of the last 5 minutes")
        lines.append(f"# TYPE intelliguard_{name} summary")
        for share in (0.5, 0.95):
            if (value := quantile(recent, share)) is not None:
                lines.append(f'intelliguard_{name}{{quantile="{share}"}} {value:.6f}')
        lines.append(f"intelliguard_{name}_sum {timings.sum:.6f}")
        lines.append(f"intelliguard_{name}_count {timings.count}")
    return "\n".join(lines) + "\n"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
