from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from config.settings import MAX_DISTANCE, TOP_K
from tools.database.tenants import get_tenant

DEFAULT_CATEGORIES = [
    "order_status",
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


class LanguageStyle(BaseModel):
    greeting: str = Field(min_length=1)
    greeting_no_name: str = Field(min_length=1)
    sign_off: str = Field(min_length=1)
    sign_off_no_name: str = Field(min_length=1)
    required_lines: list[str]

    @field_validator("greeting", "greeting_no_name", "sign_off", "sign_off_no_name")
    @classmethod
    def require_visible_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Greeting and sign-off text cannot be blank")
        return value


class TenantConfig(BaseModel):
    intent_connector_map: dict[str, list[str]] = Field(
        default_factory=lambda: {"order_status": ["shopify", "shipping", "stripe"], "billing": ["stripe"]})
    connector_timeout_seconds: float = Field(default=4.0, gt=0, le=30)
    connector_total_timeout_seconds: float = Field(default=8.0, gt=0, le=60)
    order_context_token_budget: int = Field(default=1500, ge=100, le=10000)
    late_after_days: int = Field(default=3, ge=0, le=30)
    procedure_wait_days: int = Field(default=3, ge=1, le=365)
    action_holding_message_enabled: bool = True
    category_autonomy: dict[str, Literal["shadow", "suggest", "auto"]] = Field(default_factory=dict)
    unverified_identity_reply: str = Field(default="Please write to us from your registered email address so we can help you.", min_length=1, max_length=1000)
    enabled_languages: list[Literal["en", "es", "hi", "ur", "roman_ur"]] = Field(default_factory=lambda: ["en"])
    auto_send_non_english: bool = False
    kb_language: Literal["en", "es", "hi", "ur", "roman_ur"] = "en"
    formality: Literal["casual", "neutral", "formal"] = "neutral"
    language_styles: dict[str, LanguageStyle] = Field(default_factory=lambda: {
        "en": LanguageStyle(greeting="Hi {name},", greeting_no_name="Hi there,",
                            sign_off="Best regards,\nSupport Team", sign_off_no_name="Best regards,\nSupport Team",
                            required_lines=[])
    })
    max_reply_words: int = Field(default=250, ge=1, le=5000)
    banned_words: list[str] = Field(default_factory=list)
    emoji_allowed: bool = False
    style_samples: list[str] = Field(default_factory=list, max_length=5)
    language_template_overrides: dict[str, dict[str, str]] = Field(default_factory=dict)
    mode: Literal["shadow", "assist", "auto"] = "auto"
    auto_send_max_distance: float = 0.50
    never_auto_send_categories: list[str] = Field(default_factory=lambda: ["billing", "security"])
    categories: list[str] = Field(default_factory=lambda: list(DEFAULT_CATEGORIES))
    late_parcel_grace_days: int = Field(default=2, ge=0, le=30)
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

    @model_validator(mode="after")
    def validate_language_styles(self):
        for language in self.enabled_languages:
            if language not in self.language_styles:
                raise ValueError(f"Missing greeting, sign-off, and required lines for {language}")
        return self


async def get_tenant_config(tenant_id: UUID) -> TenantConfig:
    """Load per-tenant settings from tenants.config JSONB, falling back to defaults."""
    tenant = await get_tenant(tenant_id)
    raw = (tenant or {}).get("config") or {}
    return TenantConfig(**raw)
