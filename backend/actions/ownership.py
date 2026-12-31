"""Fresh, tenant-scoped provider reads for action ownership and refund limits."""

from email.utils import parseaddr
import re

from actions.registry import REGISTRY
from connectors.commerce_clients import StripeReadClient
from connectors.provider_read import audited_read
from connectors.provider_tokens import restricted_stripe_key
from graph.nodes.context_node import runner
from procedures.connector_reads import read_operation, verified_identity
from tools import db_pool


def _email(value):
    return parseaddr(value or "")[1].strip().lower()


async def ticket_context(tenant_id, ticket_id):
    row = await db_pool.fetch_one("""SELECT t.id, t.customer_id, t.identity_level, t.identity_source,
        t.source, t.sender, t.thread_id, t.active_turn_id, t.safety_source_scope, v.revision
        FROM tickets t LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
        WHERE t.tenant_id = %s AND t.id = %s""", (tenant_id, ticket_id))
    if not row or not row["customer_id"] or row["identity_level"] != "verified":
        raise ValueError("Verified customer identity is required")
    return {"tenant_id": tenant_id, "ticket_id": ticket_id, "customer_id": row["customer_id"],
            "identity_level": row["identity_level"], "identity_source": row["identity_source"],
            "source": row["source"], "sender": row["sender"], "thread_id": row["thread_id"],
            "turn_id": row["active_turn_id"], "turn_revision": row["revision"],
            "safety_context": {"account": row["safety_source_scope"]} if row["source"] == "gmail" else {}}


async def verify_action_ownership(state: dict, action_type: str, params: dict) -> dict:
    """Verify the active customer and re-read the exact provider object.

    For refunds, independently match the Shopify order to one Stripe charge
    for the verified email and enforce paid minus already refunded.
    """
    definition = REGISTRY.get(action_type)
    if not definition:
        raise ValueError("Unknown action type")
    typed = definition.inputs.model_validate(params)
    identity = await verified_identity(state, allow_gmail=True)
    email = _email(identity.get("email"))
    if not email:
        raise ValueError("A unique verified email is required")
    order_gid = None
    if action_type in {"refund_order", "cancel_order", "update_shipping_address"}:
        order = await read_operation(state, "shopify", "order", {"order_number": typed.order_id})
        if not order or str(order.get("order_id") or "").lstrip("#").casefold() != typed.order_id.lstrip("#").casefold():
            raise ValueError("Verified order not found")
        order_gid = str(order.get("order_gid") or "")
        if not re.fullmatch(r"gid://shopify/Order/[0-9]+", order_gid):
            raise ValueError("Verified provider order ID is unavailable")
        if action_type == "refund_order" and order.get("payment_id") != typed.payment_id:
            raise ValueError("Payment is not bound to the verified order")
    if action_type in {"refund_order", "resend_invoice"}:
        configs = await db_pool.fetch_all("""SELECT id, health, health_generation FROM connector_configs
            WHERE tenant_id = %s AND kind = 'stripe' AND enabled""", (state["tenant_id"],))
        if len(configs) != 1 or configs[0]["health"] == "unhealthy":
            raise ValueError("Stripe connection is unavailable or ambiguous")
        config = configs[0]
        key = await restricted_stripe_key(state["tenant_id"], config["id"])
        client = StripeReadClient(key)

        async def read(request):
            return await audited_read(runner, state, config["id"], email, request, (key,),
                                      expected_generation=config["health_generation"])

        customers = await read(lambda: client.list_for_customer("customers", email=email))
        matches = [item for item in customers.get("data", []) if _email(item.get("email")) == email]
        if customers.get("has_more") is not False or len(matches) != 1 or not matches[0].get("id"):
            raise ValueError("Stripe customer identity is unavailable or ambiguous")
        customer_id = matches[0]["id"]
        if action_type == "resend_invoice":
            invoice = await read(lambda: client.get("invoices", typed.invoice_id))
            if invoice.get("id") != typed.invoice_id or invoice.get("customer") != customer_id:
                raise ValueError("Invoice does not belong to the verified customer")
        else:
            charges = await read(lambda: client.list_for_customer("charges", customer=customer_id))
            if charges.get("has_more") is not False or not isinstance(charges.get("data"), list):
                raise ValueError("Stripe charge history is incomplete")
            found = [charge for charge in charges["data"]
                     if typed.payment_id in {str(charge.get("id") or ""), str(charge.get("payment_intent") or "")}]
            if len(found) != 1:
                raise ValueError("Payment is unavailable or ambiguous")
            charge = found[0]
            paid, refunded = charge.get("amount_captured"), charge.get("amount_refunded")
            if (charge.get("customer") != customer_id or charge.get("status") != "succeeded"
                    or charge.get("paid") is not True or charge.get("captured") is not True
                    or charge.get("disputed") is not False
                    or _email((charge.get("billing_details") or {}).get("email") or charge.get("receipt_email")) != email
                    or str(charge.get("currency") or "").upper() != typed.currency
                    or type(paid) is not int or type(refunded) is not int or refunded < 0
                    or paid < refunded or typed.amount_cents > paid - refunded):
                raise ValueError("Refund exceeds the current verified refundable balance")
    if await verified_identity(state, allow_gmail=True) != identity:
        raise ValueError("Customer identity changed during verification")
    return {"customer_id": str(state["customer_id"]), "turn_id": str(state.get("turn_id") or ""),
            "turn_revision": state.get("turn_revision"), "order_gid": order_gid}
