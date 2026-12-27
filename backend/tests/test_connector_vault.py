"""Check that connector secrets are encrypted and bound to their owners."""

import base64
import os
from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag

from connectors.vault import (
    VaultConfigurationError,
    create_tenant_key,
    decrypt_secret,
    encrypt_secret,
    rotate_secrets,
    unwrap_tenant_key,
)


def test_vault_fails_closed_without_master_key(monkeypatch):
    monkeypatch.delenv("TRIAX_VAULT_MASTER_KEY", raising=False)
    with pytest.raises(VaultConfigurationError):
        create_tenant_key(uuid4())


def test_vault_binds_ciphertext_to_tenant_and_connector(monkeypatch):
    monkeypatch.setenv("TRIAX_VAULT_MASTER_KEY", base64.b64encode(os.urandom(32)).decode())
    tenant, connector = uuid4(), uuid4()
    key, wrapped = create_tenant_key(tenant)
    secret = b"example secret"
    ciphertext = encrypt_secret(tenant, connector, key, secret)
    assert secret not in ciphertext and key not in wrapped
    assert unwrap_tenant_key(tenant, wrapped) == key
    assert decrypt_secret(tenant, connector, key, ciphertext) == secret
    with pytest.raises(InvalidTag):
        unwrap_tenant_key(uuid4(), wrapped)
    with pytest.raises(InvalidTag):
        decrypt_secret(tenant, uuid4(), key, ciphertext)


def test_rotate_reencrypts_secret(monkeypatch):
    monkeypatch.setenv("TRIAX_VAULT_MASTER_KEY", base64.b64encode(os.urandom(32)).decode())
    tenant, connector = uuid4(), uuid4()
    old_key, wrapped = create_tenant_key(tenant)
    old_ciphertext = encrypt_secret(tenant, connector, old_key, b"secret")
    new_wrapped, secrets = rotate_secrets(tenant, wrapped, {connector: old_ciphertext})
    new_key = unwrap_tenant_key(tenant, new_wrapped)
    assert new_key != old_key and secrets[connector] != old_ciphertext
    assert decrypt_secret(tenant, connector, new_key, secrets[connector]) == b"secret"
    with pytest.raises(InvalidTag):
        decrypt_secret(tenant, connector, old_key, secrets[connector])
