from typing import Any, Literal, TypedDict
from uuid import UUID

class TicketIssues(TypedDict):
    category: str
    urgency: str
    summary: str

class RetrievedChunk(TypedDict):
    chunk_id: str
    chunk_text: str
    distance: float

class GateDecision(TypedDict):
    route: Literal["auto_send", "human_review"]
    reasons: list[str]
    ticket_score: float | None
    threshold: float

class AgentState(TypedDict):
    tenant_id: UUID
    ticket_text: str
    thread_id: str
    source: str | None
    external_id: str | None
    thread_ref: str | None
    sender: str | None
    subject: str | None
    has_attachments: bool
    language: str
    ticket_meta: dict[str, Any]
    tenant_config: dict[str, Any]
    source_integration_id: UUID | None
    source_resource_id: UUID | None
    external_ticket_id: str | None
    external_thread_id: str | None
    source_meta: dict[str, Any]
    safety_context: dict[str, Any]
    intake_safety: dict[str, Any]
    intake_proceed: bool
    outbound_sent: bool
    outbound_blocked: str

    ticket_id: UUID
    tenant_name: str
    issues: list[TicketIssues]
    
    retrieved_results: dict[str, list[RetrievedChunk]]
    draft_results: list[dict]

    gate_decision: dict[GateDecision]
    final_reply_text: str | None

    auto_send_reason: str
    human_review_reason: str
