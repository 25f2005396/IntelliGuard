"""The vision process. Started by the API, which sends commands on stdin and reads stdout.

It has no database access and no application secrets. When the API goes away, stdin closes and this
process ends, so it can never be left running with a camera open.
"""

import logging
import os
import signal
import sys
import threading
import time
from collections import deque
from typing import Any, BinaryIO

# Set before importing OpenCV: its messages may include stream addresses with passwords.
os.environ["OPENCV_LOG_LEVEL"] = "SILENT"
os.environ["OPENCV_FFMPEG_LOGLEVEL"] = "-8"
# RTSP over TCP: UDP loses packets on busy networks, which smears the picture.
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"

from app.core.logging import configure_logging
from app.vision import protocol
from app.vision.analyst import Analyst
from app.vision.camera import CameraConfig, CameraWorker
from app.vision.detector import DetectionService
from app.vision.recorder import Recorder
from app.vision.sources import Source, SourceError, fit_width, open_source, to_jpeg

logger = logging.getLogger("intelliguard.vision")
HEARTBEAT_INTERVAL = 1.0


class PipeOutbox:
    """Sends from one thread. Status messages queue; a new frame replaces an unsent older one."""

    def __init__(self, stream: BinaryIO) -> None:
        self._stream = stream
        self._messages: deque[bytes] = deque()
        self._frames: dict[tuple[str, str], tuple[dict[str, Any], bytes]] = {}
        self._ready = threading.Condition()

    def send(self, header: dict[str, Any], payload: bytes = b"") -> None:
        with self._ready:
            self._messages.append(protocol.encode(header, payload))
            self._ready.notify()

    def send_frame(self, header: dict[str, Any], jpeg: bytes) -> None:
        with self._ready:
            self._frames[header["camera_id"], header["variant"]] = (header, jpeg)
            self._ready.notify()

    def run(self) -> None:
        while True:
            with self._ready:
                self._ready.wait_for(lambda: self._messages or self._frames)
                batch = list(self._messages)
                self._messages.clear()
                if not batch:
                    key = next(iter(self._frames))
                    batch = [protocol.encode(*self._frames.pop(key))]
            try:
                for message in batch:
                    self._stream.write(message)
                self._stream.flush()
            except OSError:
                os._exit(0)  # The API is gone.


class VisionProcess:
    def __init__(self, outbox: PipeOutbox) -> None:
        self._outbox = outbox
        self._workers: dict[str, CameraWorker] = {}
        self._detector = DetectionService(outbox.send)
        self._recorder = Recorder(outbox.send)
        self._analyst = Analyst(outbox.send)

    def handle(self, command: dict[str, Any], payload: bytes = b"") -> None:
        match command["op"]:
            case "start":
                config = CameraConfig.from_dict(command["config"])
                previous = self._workers.get(config.camera_id)
                if previous:
                    previous.stop()
                worker = CameraWorker(
                    config,
                    self._outbox,
                    previous,
                    detector=self._detector,
                    recorder=self._recorder,
                    analyst=self._analyst,
                )
                worker.watched = frozenset(command.get("variants", ()))
                self._workers[config.camera_id] = worker
                worker.start()
            case "stop":
                if worker := self._workers.get(command["camera_id"]):
                    worker.stop()
            case "watch":
                if worker := self._workers.get(command["camera_id"]):
                    worker.watched = frozenset(command["variants"])
            case "detector":
                self._detector.configure(command["config"])
            case "buffer":
                self._recorder.configure(command["config"])
            case "capture":
                self._recorder.capture(command["request"])
            case "analyst":
                self._analyst.configure(command["config"])
            case "enrol":
                threading.Thread(target=self._enrol, args=(command, payload), daemon=True).start()
            case "probe":
                threading.Thread(target=self._probe, args=(command,), daemon=True).start()

    def _enrol(self, command: dict[str, Any], image: bytes) -> None:
        try:
            result = self._analyst.enrol(command["models_dir"], image)
        except Exception as error:
            logger.error("a portrait could not be read: %s", type(error).__name__)
            result = {"ok": False, "error": "internal_error"}
        self._outbox.send({"type": "probe", "request_id": command["request_id"], **result})

    def _probe(self, command: dict[str, Any]) -> None:
        reply: dict[str, Any] = {"type": "probe", "request_id": command["request_id"]}
        source = Source.from_dict(command["source"])
        image = b""
        try:
            frame = self._frame_in_use(source)
            if frame is None:
                capture, frame = open_source(source)
                capture.release()
            reply |= {"ok": True, "width": frame.shape[1], "height": frame.shape[0]}
            image = to_jpeg(fit_width(frame, 640), 75)
        except SourceError as error:
            reply |= {"ok": False, "error": error.code}
        except Exception as error:
            logger.error("probe failed: %s", type(error).__name__)
            reply |= {"ok": False, "error": "internal_error"}
        self._outbox.send(reply, image)

    def _frame_in_use(self, source: Source) -> Any:
        """A webcam opens only once, so a running one is tested through its worker."""
        if source.kind == "webcam":
            for worker in list(self._workers.values()):
                if worker.config.source == source and worker.latest is not None:
                    return worker.latest
        return None

    def heartbeat(self) -> None:
        while True:
            self._outbox.send({"type": "heartbeat"})
            time.sleep(HEARTBEAT_INTERVAL)

    def shut_down(self) -> None:
        for worker in self._workers.values():
            worker.stop()
        deadline = time.monotonic() + 3
        for worker in self._workers.values():
            worker.join(max(0.0, deadline - time.monotonic()))


def main() -> None:
    # The API decides when this process stops, including on Ctrl+C.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    # Keep stdout for messages only, so a stray print from a library cannot corrupt them.
    messages = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    configure_logging("INFO")

    outbox = PipeOutbox(messages)
    process = VisionProcess(outbox)
    threading.Thread(target=outbox.run, daemon=True).start()
    threading.Thread(target=process.heartbeat, daemon=True).start()
    logger.info("vision process started")
    while (message := protocol.read(sys.stdin.buffer)) is not None:
        process.handle(*message)
    process.shut_down()
    os._exit(0)


if __name__ == "__main__":
    main()
