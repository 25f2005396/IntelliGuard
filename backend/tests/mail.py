"""A mail server on this computer that keeps what it gets."""

import socket
import threading
from email import message_from_bytes, policy

import pytest

from app.core.config import get_settings


class MailServer:
    def __init__(self, copy=None):
        self.mails, self._socket = [], socket.create_server(("127.0.0.1", 0))
        self._copy = copy
        if copy:
            copy.unlink(missing_ok=True)
        self.port = self._socket.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                connection, _ = self._socket.accept()
            except OSError:
                return
            with connection, connection.makefile("rb") as lines:
                connection.sendall(b"220 test\r\n")
                for line in lines:
                    word = line[:4].upper()
                    if word == b"DATA":
                        connection.sendall(b"354 go\r\n")
                        body = b"".join(iter(lines.readline, b".\r\n"))
                        self.mails.append(message_from_bytes(body, policy=policy.default))
                        if self._copy:
                            mail = self.mails[-1]
                            text = f"To: {mail['To']}\n\n{mail.get_content()}"
                            self._copy.write_text(text, "utf-8")
                    connection.sendall(b"221 bye\r\n" if word == b"QUIT" else b"250 ok\r\n")
                    if word == b"QUIT":
                        break


@pytest.fixture
def mail_server(monkeypatch):
    server = MailServer()
    monkeypatch.setenv("IG_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("IG_SMTP_PORT", str(server.port))
    monkeypatch.setenv("IG_SMTP_SECURITY", "none")
    monkeypatch.setenv("IG_PUBLIC_URL", "https://guard.example/")
    get_settings.cache_clear()
    yield server
    server._socket.close()
