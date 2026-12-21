"""Encryption of camera credentials at rest."""

import base64
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings


def _cipher() -> Fernet:
    settings = get_settings()
    secret = (settings.credential_key or settings.secret_key).get_secret_value()
    key = HKDF(SHA256(), length=32, salt=None, info=b"intelliguard camera credentials v1")
    return Fernet(base64.urlsafe_b64encode(key.derive(secret.encode())))


def encrypt(data: dict[str, Any]) -> str:
    return _cipher().encrypt(json.dumps(data).encode()).decode()


def decrypt(token: str) -> dict[str, Any] | None:
    """None when the key has changed since the data was encrypted."""
    try:
        return json.loads(_cipher().decrypt(token.encode()))
    except InvalidToken:
        return None
