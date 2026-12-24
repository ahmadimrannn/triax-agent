from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from config.settings import MAX_DISTANCE, TOP_K
from tools.database.tenants import get_tenant

DEFAULT_CATEGORIES = [
    "billing",
    "account",
    "technical",
    "integration",
    "usage",
    "feature_request",
    "security",
    "performance",
    "other",
]

DEFAULT_ESCALATION_KEYWORDS = [
    "lawsuit",
    "attorney",
    "lawyer",
    "chargeback",
    "sue",
    "legal",
    "gdpr",
    "refund",
    "cancel account",
    "delete my account",
    "data deletion",
    "outage",
]


class TenantConfig(BaseModel):
    mode: Literal["shadow", "assist", "auto"] = "auto"
    auto_send_max_distance: float = 0.50
    never_auto_send_categories: list[str] = Field(default_factory=lambda: ["billing", "security"])
    categories: list[str] = Field(default_factory=lambda: list(DEFAULT_CATEGORIES))
    retrieval_top_k: int = TOP_K
    retrieval_max_distance: float = MAX_DISTANCE
    vip_senders: list[str] = Field(default_factory=list)
    escalation_keywords: list[str] = Field(default_factory=lambda: list(DEFAULT_ESCALATION_KEYWORDS))
    inbound_sender_per_minute: int = Field(default=3, ge=1, le=60)
    inbound_sender_burst: int = Field(default=3, ge=1, le=60)
    inbound_tenant_per_minute: int = Field(default=12, ge=1, le=300)
    inbound_tenant_burst: int = Field(default=12, ge=1, le=300)
    tone: str = ""
    greeting: str = "Hi there,"
    sign_off: str = ""
    rejected_issue_line: str = "We are looking into {summary} and a team member will follow up with you directly."
    banned_phrases: list[str] = Field(default_factory=list)
    # Short description of what this tenant supports. Used to judge out_of_scope.
    scope_description: str | None = None
    # Allow auto-sending tickets where every issue is smalltalk or thanks.
    smalltalk_auto_send: bool = False
    # Extra tenant business words that demote social labels.
    extra_business_words: list[str] = Field(default_factory=list)


async def get_tenant_config(tenant_id: UUID) -> TenantConfig:
    """Load per-tenant settings from tenants.config JSONB, falling back to defaults."""
    tenant = await get_tenant(tenant_id)
    raw = (tenant or {}).get("config") or {}
    return TenantConfig(**raw)
