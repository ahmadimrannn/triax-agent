from datetime import datetime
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
    customer_id: UUID | None
    identity_level: str
    identity_source: str | None
    identity_reason: str
    connector_context: dict[str, Any]
    tool_facts: list[dict[str, Any]]
    shadow_original_drafts: list[dict[str, Any]]
    eval_connector_fixture: dict[str, Any] | None
    connector_holds: list[str]
    connector_hold_id: str | None
    crm_vip: dict[str, Any]
    customer: dict[str, Any]
    customer_context: dict[str, Any]
    commerce: dict[str, Any]
    order_prompt_allowed: bool
    provider_context_allowed: bool
    crm_contact: dict[str, Any]
    ticket_text: str
    thread_id: str
    source: str | None
    external_id: str | None
    thread_ref: str | None
    sender: str | None
    subject: str | None
    has_attachments: bool
    language: str
    language_unsure: bool
    language_safety_flags: list[str]
    ticket_meta: dict[str, Any]
    tenant_config: dict[str, Any]
    source_integration_id: UUID | None
    source_resource_id: UUID | None
    external_ticket_id: str | None
    external_thread_id: str | None
    source_meta: dict[str, Any]
    safety_context: dict[str, Any]
    conversation_delivery: bool
    message_body: str
    sender_role: str
    message_direction: str
    provider_message_id: str | None
    provider_timestamp: datetime | None
    turn_id: UUID | None
    turn_revision: int | None
    recent_messages: list[dict]
    pending_question: str | None
    required_field: str | None
    answers_pending_question: bool
    clarification_field: str | None
    intake_safety: dict[str, Any]
    intake_proceed: bool
    outbound_sent: bool
    outbound_blocked: str

    ticket_id: UUID
    tenant_name: str
    issues: list[TicketIssues]
    
    retrieved_results: dict[str, list[RetrievedChunk]]
    draft_results: list[dict]
    procedure_results: dict[str, dict]
    procedure_routing_rejections: list[str]
    procedure_question: str
    action_followup: bool

    gate_decision: dict[GateDecision]
    final_reply_text: str | None
    final_ticket_status: str | None

    auto_send_reason: str
    human_review_reason: str
