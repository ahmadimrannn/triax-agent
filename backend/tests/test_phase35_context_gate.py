import ast
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from integrations.context_and_actions import CustomerContextProvider, IdentityNotVerified, MockCustomerContextProvider, read_customer_context


@pytest.mark.asyncio
async def test_unverified_context_never_calls_provider():
    """Stop unknown customers before the provider runs."""
    provider = MockCustomerContextProvider()
    provider._get_context = AsyncMock()
    with pytest.raises(IdentityNotVerified):
        await provider.get_context({"tenant_id": uuid4(), "customer_id": uuid4(), "identity_level": "unverified"})
    provider._get_context.assert_not_awaited()


@pytest.mark.asyncio
async def test_verified_context_uses_scoped_customer():
    """Pass the verified customer and tenant to the provider."""
    tenant_id, customer_id = uuid4(), uuid4()
    result = await MockCustomerContextProvider().get_context({
        "tenant_id": tenant_id, "customer_id": customer_id, "identity_level": "verified"
    })
    assert result["tenant_id"] == str(tenant_id)
    assert result["customer_id"] == str(customer_id)
    assert (await read_customer_context("mock", {"tenant_id": tenant_id, "customer_id": customer_id, "identity_level": "verified"}))["customer_id"] == str(customer_id)


def test_provider_cannot_override_checked_entry_point():
    """Reject providers that try to replace the shared gate."""
    with pytest.raises(TypeError):
        class UnsafeProvider(CustomerContextProvider):
            async def get_context(self, state):
                return {}

            async def _get_context(self, tenant_id, customer_id):
                return {}


def test_provider_implementation_only_called_by_gate():
    """Keep provider calls behind the shared entry point."""
    backend = Path(__file__).resolve().parents[1]
    calls = []
    for path in backend.rglob("*.py"):
        if "tests" in path.parts or ".venv" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "_get_context":
                calls.append(path.relative_to(backend).as_posix())
    assert calls == ["integrations/context_and_actions.py"]
