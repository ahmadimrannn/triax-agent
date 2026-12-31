"""Encrypt tenant keys and connector secrets without storing plaintext."""

import base64
import binascii
import os
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class VaultConfigurationError(RuntimeError):
    """The vault cannot safely start with its current key."""


def _master_key() -> bytes:
    value = os.environ.get("TRIAX_VAULT_MASTER_KEY", "")
    try:
        key = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise VaultConfigurationError("Vault master key must be base64 encoded") from exc
    if len(key) != 32:
        raise VaultConfigurationError("Vault master key must contain 32 bytes")
    return key


def _aad(tenant_id: UUID, purpose: str) -> bytes:
    return f"triax-vault:v1:{tenant_id}:{purpose}".encode("utf-8")


def _seal(key: bytes, value: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, value, aad)


def _open(key: bytes, value: bytes, aad: bytes) -> bytes:
    if len(value) < 28:
        raise ValueError("Invalid vault ciphertext")
    return AESGCM(key).decrypt(value[:12], value[12:], aad)


def create_tenant_key(tenant_id: UUID) -> tuple[bytes, bytes]:
    """Return a new data key and its encrypted form for storage."""
    master = _master_key()
    key = AESGCM.generate_key(bit_length=256)
    return key, _seal(master, key, _aad(tenant_id, "tenant-key"))


def unwrap_tenant_key(tenant_id: UUID, encrypted_key: bytes) -> bytes:
    """Open a tenant key only for the tenant it belongs to."""
    return _open(_master_key(), encrypted_key, _aad(tenant_id, "tenant-key"))


def encrypt_secret(tenant_id: UUID, connector_id: UUID, key: bytes, secret: bytes) -> bytes:
    """Bind a secret to its tenant and connector."""
    return _seal(key, secret, _aad(tenant_id, f"secret:{connector_id}"))


def decrypt_secret(tenant_id: UUID, connector_id: UUID, key: bytes, ciphertext: bytes) -> bytes:
    """Open a secret only for its tenant and connector."""
    return _open(key, ciphertext, _aad(tenant_id, f"secret:{connector_id}"))


def encrypt_write_secret(tenant_id: UUID, connector_id: UUID, key: bytes, secret: bytes, *, scope: str = "default") -> bytes:
    """Bind a write credential separately from the connector's read credential."""
    if scope not in {"default", "invoice"}:
        raise ValueError("Invalid write credential scope")
    return _seal(key, secret, _aad(tenant_id, f"write-secret:{scope}:{connector_id}"))


def decrypt_write_secret(tenant_id: UUID, connector_id: UUID, key: bytes, ciphertext: bytes, *, scope: str = "default") -> bytes:
    if scope not in {"default", "invoice"}:
        raise ValueError("Invalid write credential scope")
    return _open(key, ciphertext, _aad(tenant_id, f"write-secret:{scope}:{connector_id}"))


def rotate_secrets(
    tenant_id: UUID, encrypted_key: bytes, secrets: dict[UUID, bytes]
) -> tuple[bytes, dict[UUID, bytes]]:
    """Reencrypt all secrets under a new tenant key as one storage operation."""
    old_key = unwrap_tenant_key(tenant_id, encrypted_key)
    plaintext = {
        connector_id: decrypt_secret(tenant_id, connector_id, old_key, ciphertext)
        for connector_id, ciphertext in secrets.items()
    }
    new_key, wrapped = create_tenant_key(tenant_id)
    return wrapped, {
        connector_id: encrypt_secret(tenant_id, connector_id, new_key, secret)
        for connector_id, secret in plaintext.items()
    }
