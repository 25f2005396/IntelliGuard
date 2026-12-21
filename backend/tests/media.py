"""Test footage, and a small RTSP camera that streams it over TCP."""

import base64
import contextlib
import re
import socket
import struct
import threading
import time

import cv2
import numpy as np


def picture(step, width=320, height=240):
    """A grey scene with a bright square that moves with each step."""
    frame = np.full((height, width, 3), 60, np.uint8)
    left = step * 8 % (width - 40)
    frame[100:140, left : left + 40] = (40, 200, 240)
    return frame


def write_video(path, frames=20, fps=20, size=(320, 240)):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), fps, size)
    for step in range(frames):
        writer.write(picture(step, *size))
    writer.release()
    return path


class RtspCamera:
    """Implements just enough RTSP (RFC 2326) and RTP/JPEG (RFC 2435) for FFmpeg to play it."""

    def __init__(self, username="", password="", port=0):
        self.login = base64.b64encode(f"{username}:{password}".encode()).decode()
        self.protected = bool(username)
        self.clients = []
        self.listener = socket.create_server(("127.0.0.1", port))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self):
        self.listener.close()
        for client in self.clients:
            with contextlib.suppress(OSError):
                client.shutdown(socket.SHUT_RDWR)
            client.close()

    def _accept(self):
        while True:
            try:
                client, _ = self.listener.accept()
            except OSError:
                return
            self.clients.append(client)
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client):
        data = b""
        try:
            while chunk := client.recv(4096):
                data += chunk
                while b"\r\n\r\n" in data:
                    request, _, data = data.partition(b"\r\n\r\n")
                    self._answer(client, request.decode("latin-1"))
        except OSError:
            return

    def _answer(self, client, request):
        method = request.split(" ", 1)[0]
        sequence = re.search(r"CSeq: *(\d+)", request, re.I).group(1)
        head, body, status = "", "", "200 OK"
        if self.protected and method != "OPTIONS" and f"Basic {self.login}" not in request:
            status, head = "401 Unauthorized", 'WWW-Authenticate: Basic realm="test"\r\n'
        elif method == "OPTIONS":
            head = "Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN\r\n"
        elif method == "DESCRIBE":
            body = (
                "v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=test\r\nc=IN IP4 0.0.0.0\r\nt=0 0\r\n"
                "m=video 0 RTP/AVP 26\r\na=control:track\r\na=framerate:20\r\n"
            )
            head = "Content-Type: application/sdp\r\n"
        elif method == "SETUP":
            head = "Session: 1\r\nTransport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n"
        elif method == "PLAY":
            head = "Session: 1\r\n"
        client.sendall(
            f"RTSP/1.0 {status}\r\nCSeq: {sequence}\r\n{head}"
            f"Content-Length: {len(body)}\r\n\r\n{body}".encode()
        )
        if method == "PLAY" and status == "200 OK":
            threading.Thread(target=self._play, args=(client,), daemon=True).start()

    def _play(self, client):
        number = 0
        try:
            for step in range(100_000):
                jpeg = cv2.imencode(".jpg", picture(step))[1].tobytes()
                tables, scan = self._split(jpeg)
                offset = 0
                while offset < len(scan):
                    part = scan[offset : offset + 1300]
                    last = offset + len(part) >= len(scan)
                    payload = struct.pack(">I", offset) + bytes([1, 255, 320 // 8, 240 // 8])
                    if offset == 0:
                        payload += struct.pack(">HH", 0, len(tables)) + tables
                    payload += part
                    marker = 0x80 if last else 0
                    rtp = struct.pack(">BBHII", 0x80, 26 | marker, number & 0xFFFF, step * 4500, 1)
                    client.sendall(b"$\0" + struct.pack(">H", len(rtp + payload)) + rtp + payload)
                    offset += len(part)
                    number += 1
                time.sleep(0.05)
        except OSError:
            return

    @staticmethod
    def _split(jpeg):
        """Return the quantisation tables and the compressed picture data."""
        tables, position = b"", 2
        while True:
            marker, length = struct.unpack(">HH", jpeg[position : position + 4])
            segment = jpeg[position + 4 : position + 2 + length]
            position += 2 + length
            if marker == 0xFFDB:
                while segment:
                    tables += segment[1:65]
                    segment = segment[65:]
            elif marker == 0xFFDA:
                return tables, jpeg[position:-2]
