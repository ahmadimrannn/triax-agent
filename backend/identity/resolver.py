"""Resolve customer identifiers from trusted channel facts."""

from dataclasses import dataclass
from email.utils import parseaddr
from uuid import UUID

from tools import db_pool


@dataclass(frozen=True)
class ChannelFacts:
    """Carry only identifiers and channel proof."""

    identifier_type: str
    value: str
    proof_source: str | None = None
    system: str = ""
    email: str = ""
    delivery_key: str = ""


@dataclass(frozen=True)
class Identity:
    """Describe the result of customer resolution."""

    customer_id: UUID | None
    level: str
    source: str | None
    reason: str


def normalize_identifier(kind: str, value: str, system: str = "") -> tuple[str, str]:
    """Normalize an identifier without changing email aliases."""
    value = value.strip()
    system = system.strip().lower()
    if kind == "email":
        value = parseaddr(value)[1].strip().lower()
        if value.count("@") != 1 or any(c.isspace() for c in value) or not all(value.split("@")):
            raise ValueError("Invalid email address")
    if kind not in {"email", "phone", "slack_id", "external_id"} or not value:
        raise ValueError("Invalid identifier")
    if (kind == "external_id") != bool(system):
        raise ValueError("Invalid identifier system")
    return value, system


async def resolve_identity(tenant_id: UUID, channel_facts: ChannelFacts) -> Identity:
    """Find or create a customer using channel facts alone."""
    try:
        value, system = normalize_identifier(channel_facts.identifier_type, channel_facts.value, channel_facts.system)
    except ValueError:
        return Identity(None, "unverified", None, "No valid channel identifier")
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{tenant_id}:{channel_facts.identifier_type}:{system}:{value}",),
                )
                await cur.execute(
                    """SELECT c.id, i.first_seen_delivery FROM customer_identifiers i
                       JOIN customers c ON c.id = i.customer_id AND c.tenant_id = i.tenant_id
                       WHERE i.tenant_id = %s AND i.type = %s AND i.system = %s AND i.value = %s
                       FOR UPDATE OF c""",
                    (tenant_id, channel_facts.identifier_type, system, value),
                )
                row = await cur.fetchone()
                if not row and channel_facts.identifier_type == "slack_id" and channel_facts.email and channel_facts.proof_source == "slack_signed":
                    try:
                        email, _ = normalize_identifier("email", channel_facts.email)
                    except ValueError:
                        email = ""
                    if email:
                        await cur.execute(
                            """SELECT c.id, i.first_seen_delivery FROM customer_identifiers i
                               JOIN customers c ON c.id = i.customer_id AND c.tenant_id = i.tenant_id
                               WHERE i.tenant_id = %s AND i.type = 'email' AND i.system = '' AND i.value = %s
                               FOR UPDATE OF c""",
                            (tenant_id, email),
                        )
                        row = await cur.fetchone()
                if row:
                    if channel_facts.delivery_key and row["first_seen_delivery"] == channel_facts.delivery_key:
                        return Identity(row["id"], "unverified", None, "New identifier requires review")
                    if channel_facts.proof_source:
                        return Identity(row["id"], "verified", channel_facts.proof_source, "Known identifier and channel proof passed")
                    return Identity(row["id"], "unverified", None, "Channel proof did not pass")
                await cur.execute("INSERT INTO customers (tenant_id) VALUES (%s) RETURNING id", (tenant_id,))
                customer_id = (await cur.fetchone())["id"]
                await cur.execute(
                    """INSERT INTO customer_identifiers (tenant_id, customer_id, type, system, value, first_seen_delivery)
                       VALUES (%s, %s, %s, %s, %s, %s)""",
                    (tenant_id, customer_id, channel_facts.identifier_type, system, value, channel_facts.delivery_key or None),
                )
                return Identity(customer_id, "unverified", None, "New identifier requires review")
