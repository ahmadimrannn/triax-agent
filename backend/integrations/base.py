from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class NormalizedTicket(BaseModel):
    """
    Canonical inbound ticket shape passed into the Triax pipeline.
    The pipeline only ever sees this model, never raw channel payloads.
    """

    tenant_id: UUID
    source: str = Field(..., min_length=1, description="Channel identifier, e.g. 'gmail', 'slack', 'webhook'.")
    external_id: str = Field(..., min_length=1, description="Unique message/event ID in the source channel.")
    thread_ref: str | None = Field(default=None, description="Thread or conversation ID in the source channel.")
    sender: str = Field(..., min_length=1, description="Sender email, handle, or user identifier.")
    subject: str = Field(default="", description="Subject or title of the inbound message.")
    body: str = Field(..., min_length=1, description="Cleaned plain-text body for triage and retrieval.")
    has_attachments: bool = Field(default=False, description="True if the inbound message included files or images.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Adapter-specific reply routing metadata.")
    source_integration_id: UUID | None = Field(default=None, description="Integration row this ticket came from.")
    source_resource_id: UUID | None = Field(default=None, description="Integration resource row (e.g. Slack channel).")
    external_ticket_id: str | None = Field(default=None, description="Channel-native ticket id (Slack channel:ts).")
    external_thread_id: str | None = Field(default=None, description="Channel-native thread id (Slack root ts).")
    source_meta: dict[str, Any] = Field(default_factory=dict, description="Display metadata such as channel name.")
    safety_context: dict[str, Any] = Field(default_factory=dict, description="Signals extracted by a trusted adapter.")
    sender_role: Literal["customer", "staff", "system"] = "customer"
    message_direction: Literal["inbound", "outbound"] = "inbound"
    provider_message_id: str | None = None
    provider_timestamp: datetime | None = None


class ChannelAdapter(ABC):
    """
    Contract every external channel integration (Gmail, Slack, Webhook, etc.) implements.
    """

    @abstractmethod
    def parse_inbound(self, raw: Any) -> NormalizedTicket:
        """Convert a raw channel payload into a NormalizedTicket."""

    @abstractmethod
    async def send_reply(self, ticket: NormalizedTicket, text: str) -> str | None:
        """Send a customer-facing reply back through the channel and return the outbound message ID."""

    @abstractmethod
    async def notify(self, message: str) -> None:
        """Send an internal notification to human reviewers."""

    @abstractmethod
    def verify_request(self, headers: dict[str, str], body: bytes) -> bool:
        """Verify webhook/request signature authenticity."""
