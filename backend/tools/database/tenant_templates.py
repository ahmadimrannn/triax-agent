import logging
import re
from typing import Any
from uuid import UUID

from tools.db_pool import execute, fetch_all
from utils.resilience import with_resilience
from graph.localized_templates import templates_for

logger = logging.getLogger(__name__)


# Allowed template kinds for social and holding replies.
TEMPLATE_KINDS = (
    "greeting",
    "how_are_you",
    "thanks",
    "goodbye",
    "are_you_a_bot",
    "out_of_scope",
    "holding_reply",
)


# Default template text for every tenant.
DEFAULT_TEMPLATES = {
    # Default greeting reply.
    "greeting": "Thanks for reaching out! How can I help you today?",
    # Default how are you reply.
    "how_are_you": "I am doing well, thanks for asking. How can I help you today?",
    # Default thanks reply.
    "thanks": "You are welcome! I am glad I could help.",
    # Default goodbye reply.
    "goodbye": "Goodbye, and take care!",
    # Default bot identity reply. Must mention an AI assistant.
    "are_you_a_bot": "I am an AI assistant. A person from the team can step in whenever you need.",
    # Default out of scope reply.
    "out_of_scope": "I can only help with questions about our products and services. Please contact our team if you need something else.",
    # Default holding reply when there is no evidence.
    "holding_reply": "Thanks for your message. A team member can review this request and follow up with you directly.",
}


# Match any placeholder such as {company_name}.
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")


# Render a template and replace missing placeholders with empty text.
def render_template(
    text: str,
    *,
    customer_first_name: str | None = None,
    company_name: str | None = None,
    assistant_name: str | None = None,
) -> str:
    # Allowed placeholder values.
    values = {
        "customer_first_name": customer_first_name,
        "company_name": company_name,
        "assistant_name": assistant_name,
    }

    # Replace each placeholder.
    def _replace(match: re.Match) -> str:
        # Read the placeholder name.
        key = match.group(1)
        # Read the value.
        value = values.get(key)
        # Missing or unknown values become empty text.
        return "" if value is None else str(value)

    # Substitute placeholders and trim extra spaces at the edges.
    return _PLACEHOLDER_RE.sub(_replace, text or "").strip()


# Validate a template kind.
def validate_template_kind(kind: str) -> str:
    # Normalize the kind.
    value = (kind or "").strip().lower()
    # Reject unknown kinds.
    if value not in TEMPLATE_KINDS:
        # Raise a clear error.
        raise ValueError(f"Unknown template kind: {kind}")
    # Return the clean kind.
    return value


# Insert default templates for one tenant.
@with_resilience()
async def seed_default_templates(tenant_id: UUID, language: str = "en") -> None:
    # Build one bulk insert for all default kinds.
    localized = templates_for(language)
    rows = [(kind, localized[kind]) for kind in TEMPLATE_KINDS]
    # Build value placeholders.
    placeholders = ", ".join(["(%s, %s)"] * len(rows))
    # Flatten parameters in the same order as placeholders.
    params: list[Any] = [tenant_id, language]
    # Add each kind and text pair.
    for kind, text in rows:
        # Add one pair.
        params.extend([kind, text])
    # Run one insert and ignore duplicates.
    await execute(
        f"""
        INSERT INTO tenant_templates (tenant_id, kind, language, text)
        SELECT %s, v.kind, %s, v.text
        FROM (VALUES {placeholders}) AS v(kind, text)
        ON CONFLICT (tenant_id, kind, language) DO NOTHING
        """,
        tuple(params),
    )


# Load all templates for one tenant and language.
@with_resilience()
async def get_tenant_templates(tenant_id: UUID, language: str = "en") -> dict[str, str]:
    # Fetch tenant rows only.
    rows = await fetch_all(
        """
        SELECT kind, text
        FROM tenant_templates
        WHERE tenant_id = %s AND language = %s
        """,
        (tenant_id, language),
    )
    # Return kind to text map.
    return {str(row["kind"]): str(row["text"]) for row in rows}


# Load one template for a tenant.
@with_resilience()
async def get_tenant_template(tenant_id: UUID, kind: str, language: str = "en") -> str | None:
    # Fetch one tenant scoped row.
    rows = await fetch_all(
        """
        SELECT text
        FROM tenant_templates
        WHERE tenant_id = %s AND kind = %s AND language = %s
        LIMIT 1
        """,
        (tenant_id, validate_template_kind(kind), language),
    )
    # Return None when missing.
    if not rows:
        # No template exists.
        return None
    # Return the template body.
    return str(rows[0]["text"])


# Create or update one tenant template.
@with_resilience()
async def upsert_tenant_template(
    tenant_id: UUID,
    kind: str,
    text: str,
    language: str = "en",
) -> dict[str, Any]:
    # Validate before writing.
    clean_kind = validate_template_kind(kind)
    # Normalize language and text.
    clean_language = (language or "en").strip() or "en"
    # Store the text as provided.
    clean_text = str(text or "")
    # Upsert tenant scoped row.
    await execute(
        """
        INSERT INTO tenant_templates (tenant_id, kind, language, text)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (tenant_id, kind, language) DO UPDATE SET
            text = EXCLUDED.text,
            updated_at = now()
        """,
        (tenant_id, clean_kind, clean_language, clean_text),
    )
    # Return the saved shape.
    return {
        "tenant_id": str(tenant_id),
        "kind": clean_kind,
        "language": clean_language,
        "text": clean_text,
    }


# Replace all templates for a tenant in one call.
@with_resilience()
async def list_tenant_templates(tenant_id: UUID, language: str = "en") -> list[dict[str, Any]]:
    # Fetch tenant rows only.
    rows = await fetch_all(
        """
        SELECT tenant_id, kind, language, text, updated_at
        FROM tenant_templates
        WHERE tenant_id = %s AND language = %s
        ORDER BY kind ASC
        """,
        (tenant_id, language),
    )
    # Return serializable rows.
    return [
        {
            "tenant_id": str(row["tenant_id"]),
            "kind": row["kind"],
            "language": row["language"],
            "text": row["text"],
            "updated_at": row.get("updated_at"),
        }
        for row in rows
    ]
