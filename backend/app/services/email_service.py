"""Optional emails: alerts, without pictures or names of people, and links to reset a password."""

import logging
import queue
import smtplib
import ssl
import threading
from collections.abc import Callable
from email.message import EmailMessage

from sqlalchemy import select

from app.core.config import get_settings
from app.core.permissions import Perm
from app.database.session import new_session
from app.models import User
from app.models.security import SEVERITIES
from app.schemas.security import AlertOut
from app.services import auth_service
from app.services.context import RequestInfo
from app.services.workers import Worker

logger = logging.getLogger("intelliguard.email")
ATTEMPTS = 3
RETRY_SECONDS = 10.0


class Mailer:
    """Sends on its own thread, so a slow mail server never delays anything else."""

    def __init__(self) -> None:
        self.enabled = bool(get_settings().smtp_host)
        self._queue: queue.Queue[Callable[[], None] | None] = queue.Queue(1000)
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._run, name="mail", daemon=True)
        if self.enabled:
            self._thread.start()

    @property
    def worker(self) -> Worker:
        return Worker("mail", self._thread, self._queue)

    def alert(self, alert: AlertOut) -> None:
        self._add(lambda: self._send_alert(alert))

    def reset_password(self, identifier: str, request: RequestInfo) -> None:
        self._add(lambda: self._send_reset(identifier, request))

    def _send_alert(self, alert: AlertOut) -> None:
        for address in recipients(alert.severity):
            self._deliver(compose(alert, address))

    def _send_reset(self, identifier: str, request: RequestInfo) -> None:
        with new_session() as db:
            if (found := auth_service.request_reset(db, identifier, request)) is None:
                return
            user, token = found
            message = compose_reset(user.email, token)
        self._deliver(message)

    def _add(self, task: Callable[[], None]) -> None:
        if not self.enabled:
            return
        try:
            self._queue.put_nowait(task)
        except queue.Full:
            logger.error("too many emails are waiting; one was dropped")

    def flush(self) -> None:
        self._queue.join()

    def close(self) -> None:
        self._closing.set()
        if self.enabled:
            self._queue.put(None)
            self._thread.join(5)

    def _run(self) -> None:
        while (task := self._queue.get()) is not None:
            try:
                task()
            except Exception:
                logger.exception("an email could not be sent")
            finally:
                self._queue.task_done()
        self._queue.task_done()

    def _deliver(self, message: EmailMessage) -> None:
        for attempt in range(ATTEMPTS):
            try:
                send(message)
                return
            except (OSError, smtplib.SMTPException) as error:
                # Only the type: server replies can contain addresses and login details.
                logger.warning("sending an email failed: %s", type(error).__name__)
                if attempt == ATTEMPTS - 1 or self._closing.wait(RETRY_SECONDS):
                    return


def recipients(severity: str) -> list[str]:
    wanted = SEVERITIES[: SEVERITIES.index(severity) + 1]
    with new_session() as db:
        users = db.scalars(
            select(User).where(User.is_active, User.email_alerts_from.in_(wanted))
        ).all()
        return [u.email for u in users if Perm.INCIDENTS_VIEW in u.role.permission_keys]


def compose(alert: AlertOut, address: str) -> EmailMessage:
    settings = get_settings()
    message = EmailMessage()
    message["Subject"] = f"[{alert.severity.capitalize()}] {alert.title}, {alert.camera_name}"
    message["From"] = settings.smtp_from
    message["To"] = address
    message.set_content(
        f"{alert.message}\n\n"
        f"Camera: {alert.camera_name}\n"
        f"Incident: #{alert.incident_number}\n"
        f"Reported: {alert.created_at:%Y-%m-%d %H:%M:%S} UTC\n\n"
        f"{settings.public_url.rstrip('/')}/incidents/{alert.incident_id}\n\n"
        "This is an automatic observation. A person has not checked it yet.\n"
    )
    return message


def compose_reset(address: str, token: str) -> EmailMessage:
    settings = get_settings()
    message = EmailMessage()
    message["Subject"] = "Set a new password for IntelliGuard X"
    message["From"] = settings.smtp_from
    message["To"] = address
    message.set_content(
        "Someone asked for a new password for your account. The link works once, for one hour:\n\n"
        f"{settings.public_url.rstrip('/')}/set-password#token={token}\n\n"
        "If it was not you, ignore this message. Your password stays as it is.\n"
    )
    return message


def send(message: EmailMessage) -> None:
    settings = get_settings()
    context = ssl.create_default_context()
    if settings.smtp_security == "tls":
        server = smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, timeout=15, context=context
        )
    else:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
    with server:
        if settings.smtp_security == "starttls":
            server.starttls(context=context)
        if settings.smtp_username and settings.smtp_password:
            server.login(settings.smtp_username, settings.smtp_password.get_secret_value())
        server.send_message(message)
