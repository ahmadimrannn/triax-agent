from abc import ABC, abstractmethod
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class IdentityNotVerified(PermissionError):
    """Customer data requires a verified identity."""


def require_verified(state: dict[str, Any]) -> tuple[UUID, str]:
    """Reject missing identity before calling a provider."""
    if state.get("identity_level") != "verified" or not state.get("customer_id"):
        raise IdentityNotVerified("Customer identity is not verified")
    try:
        return UUID(str(state["tenant_id"])), str(UUID(str(state["customer_id"])))
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise IdentityNotVerified("Customer identity is not verified") from exc


class ProposedAction(BaseModel):
    """Any write action proposed by an ActionTool always requires human approval."""

    tool_name: str
    summary: str
    params: dict[str, Any] = Field(default_factory=dict)
    requires_human_approval: bool = True


class CustomerContextProvider(ABC):
    """Read-only interface for enriching tickets with customer plan, order, or history."""

    def __init_subclass__(cls, **kwargs):
        """Keep every provider on the shared entry point."""
        super().__init_subclass__(**kwargs)
        if "get_context" in cls.__dict__:
            raise TypeError("Providers must use the shared identity check")

    async def get_context(self, state: dict[str, Any]) -> dict[str, Any]:
        """Check identity before reading customer context."""
        tenant_id, customer_id = require_verified(state)
        return await self._get_context(tenant_id, customer_id)

    @abstractmethod
    async def _get_context(self, tenant_id: UUID, customer_id: str) -> dict[str, Any]:
        """Return context for the tenant and verified customer."""


class ActionTool(ABC):
    """Interface for write actions (refund, cancel, resend invoice). Never auto-executes."""

    @abstractmethod
    async def propose(
        self,
        tenant_id: UUID,
        ticket_id: UUID,
        params: dict[str, Any],
    ) -> ProposedAction:
        """Create a ProposedAction that must be approved by a human before execution."""


class MockCustomerContextProvider(CustomerContextProvider):
    async def _get_context(self, tenant_id: UUID, customer_id: str) -> dict[str, Any]:
        """Return sample context for a customer."""
        return {
            "tenant_id": str(tenant_id),
            "customer_id": customer_id,
            "plan": "Growth",
            "status": "active",
            "monthly_unit_limit": 50000,
        }


_CONTEXT_PROVIDERS: dict[str, CustomerContextProvider] = {"mock": MockCustomerContextProvider()}


def register_context_provider(name: str, provider: CustomerContextProvider) -> None:
    """Register a provider that uses the shared identity check."""
    if not name or not isinstance(provider, CustomerContextProvider):
        raise ValueError("A named customer context provider is required")
    if name in _CONTEXT_PROVIDERS:
        raise ValueError("Customer context provider already registered")
    _CONTEXT_PROVIDERS[name] = provider


async def read_customer_context(name: str, state: dict[str, Any]) -> dict[str, Any]:
    """Read customer context through a registered provider."""
    return await _CONTEXT_PROVIDERS[name].get_context(state)


class MockRefundActionTool(ActionTool):
    async def propose(
        self,
        tenant_id: UUID,
        ticket_id: UUID,
        params: dict[str, Any],
    ) -> ProposedAction:
        amount = params.get("amount_usd", 0)
        return ProposedAction(
            tool_name="refund_charge",
            summary=f"Issue ${amount} refund for ticket {ticket_id}",
            params={"tenant_id": str(tenant_id), "ticket_id": str(ticket_id), **params},
            requires_human_approval=True,
        )
