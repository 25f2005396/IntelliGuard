"""Length-prefixed messages: a JSON header and an optional binary payload.

Used between the API and the vision process, and for live video to the browser.
"""

import json
import struct
from typing import Any, BinaryIO

_PREFIX = struct.Struct(">II")
MAX_HEADER = 1024 * 1024
MAX_PAYLOAD = 32 * 1024 * 1024

Message = tuple[dict[str, Any], bytes]


def encode(header: dict[str, Any], payload: bytes = b"") -> bytes:
    body = json.dumps(header, separators=(",", ":")).encode()
    return _PREFIX.pack(len(body), len(payload)) + body + payload


def read(stream: BinaryIO) -> Message | None:
    """The next message, or None when the other side has closed."""
    prefix = _read_exactly(stream, _PREFIX.size)
    if prefix is None:
        return None
    header_size, payload_size = _PREFIX.unpack(prefix)
    if header_size > MAX_HEADER or payload_size > MAX_PAYLOAD:
        raise ValueError("Message is too large; the stream is out of step")
    header = _read_exactly(stream, header_size)
    payload = _read_exactly(stream, payload_size)
    if header is None or payload is None:
        return None
    return json.loads(header), payload


def _read_exactly(stream: BinaryIO, size: int) -> bytes | None:
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            return None
        data += chunk
    return bytes(data)
