from abc import ABC, abstractmethod
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class ProposedAction(BaseModel):
    """Any write action proposed by an ActionTool always requires human approval."""

    tool_name: str
    summary: str
    params: dict[str, Any] = Field(default_factory=dict)
    requires_human_approval: bool = True


class CustomerContextProvider(ABC):
    """Read-only interface for enriching tickets with customer plan, order, or history."""

    @abstractmethod
    async def get_context(self, tenant_id: UUID, sender: str) -> dict[str, Any]:
        """Return read-only customer metadata for (tenant_id, sender)."""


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
    async def get_context(self, tenant_id: UUID, sender: str) -> dict[str, Any]:
        return {
            "tenant_id": str(tenant_id),
            "sender": sender,
            "plan": "Growth",
            "status": "active",
            "monthly_unit_limit": 50000,
        }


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
