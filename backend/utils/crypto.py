import json
import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

load_dotenv()


def _get_fernet() -> Fernet:
    """Return a Fernet instance configured from CREDENTIALS_ENCRYPTION_KEY."""
    key = os.getenv("CREDENTIALS_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError(
            "CREDENTIALS_ENCRYPTION_KEY is not configured. "
            "Generate one with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )
    return Fernet(key.encode("utf-8"))


def encrypt_credentials(data: dict[str, Any]) -> str:
    """Encrypt a credentials dictionary to a UTF-8 Fernet token string."""
    payload = json.dumps(data).encode("utf-8")
    return _get_fernet().encrypt(payload).decode("utf-8")


def decrypt_credentials(token: str) -> dict[str, Any]:
    """Decrypt a Fernet token string back into a credentials dictionary."""
    try:
        raw = _get_fernet().decrypt(token.encode("utf-8"))
    except InvalidToken as exc:
        raise ValueError("Failed to decrypt integration credentials: invalid token or key.") from exc
    return json.loads(raw.decode("utf-8"))
