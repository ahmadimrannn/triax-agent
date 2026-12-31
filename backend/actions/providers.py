"""Single-attempt provider adapters for already-authorized action claims.

These functions do not authorize, approve, claim, retry, or send customer
replies. The caller must check the claim, identity, caps and kill switches
immediately before calling them. The procedure runtime does not call them yet.
"""

import asyncio
import re
from urllib.parse import quote
from uuid import UUID

import aiohttp

from connectors.commerce_clients import validate_shop_domain


class ProviderError(ValueError):
    pass


async def _request(method, url, *, headers=None, data=None, json_body=None, auth=None):
    try:
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.request(method, url, headers=headers, data=data, json=json_body,
                                       auth=auth, allow_redirects=False) as response:
                raw = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    raw.extend(chunk)
                    if len(raw) > 51200:
                        return {"outcome": "needs_check", "reason": "response_too_large"}
                if response.status in {408, 409, 425, 429} or response.status >= 500 or 300 <= response.status < 400:
                    return {"outcome": "needs_check", "reason": "provider_outcome_uncertain"}
                if response.status >= 400:
                    return {"outcome": "failed", "reason": "provider_rejected"}
                try:
                    import json
                    body = json.loads(raw)
                except (ValueError, UnicodeError):
                    return {"outcome": "needs_check", "reason": "invalid_provider_response"}
                if not isinstance(body, dict):
                    return {"outcome": "needs_check", "reason": "invalid_provider_response"}
                return {"outcome": "received", "body": body,
                        "request_id": response.headers.get("Request-Id") or response.headers.get("X-Request-Id")}
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return {"outcome": "needs_check", "reason": "provider_outcome_uncertain"}


def _stripe_key(credential):
    value = credential.decode("utf-8") if isinstance(credential, bytes) else str(credential)
    if not value.startswith(("rk_test_", "rk_live_")):
        raise ProviderError("A Stripe restricted key is required")
    return value


def _shopify(config, credential):
    shop = validate_shop_domain(str(config.get("shop") or ""))
    token = credential.decode("utf-8") if isinstance(credential, bytes) else str(credential)
    if not token or len(token) > 4096:
        raise ProviderError("Shopify write credential is unavailable")
    return f"https://{shop}/admin/api/2026-10/graphql.json", {"X-Shopify-Access-Token": token}


def _gid(order_id):
    if not re.fullmatch(r"gid://shopify/Order/[0-9]+", order_id):
        raise ProviderError("A verified Shopify order ID is required")
    return order_id


async def execute_action(action_type, params, *, credential, config, proposal_id, idempotency_key):
    """Send one provider request. Results still require provider verification."""
    from actions.registry import REGISTRY
    definition = REGISTRY.get(action_type)
    if not definition:
        raise ProviderError("Unknown action type")
    typed = definition.inputs.model_validate(params)
    try:
        canonical_proposal = str(UUID(str(proposal_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProviderError("Invalid proposal identity") from exc
    if idempotency_key != "triax-action-" + canonical_proposal:
        raise ProviderError("Proposal identity and idempotency key are required")
    from actions.precall import authorize_provider_call
    if action_type == "refund_order":
        key = _stripe_key(credential)
        if not re.fullmatch(r"(?:pi|ch)_[A-Za-z0-9]+", typed.payment_id):
            raise ProviderError("Invalid Stripe payment identifier")
        await authorize_provider_call(action_type, params, credential=credential, config=config,
                                      proposal_id=proposal_id, idempotency_key=idempotency_key)
        field = "payment_intent" if typed.payment_id.startswith("pi_") else "charge"
        result = await _request("POST", "https://api.stripe.com/v1/refunds", auth=aiohttp.BasicAuth(key, ""),
                                headers={"Idempotency-Key": idempotency_key},
                                data={field: typed.payment_id, "amount": str(typed.amount_cents),
                                      "metadata[triax_proposal_id]": str(proposal_id)})
        if result["outcome"] == "received":
            body = result.get("body") or {}
            result = {"outcome": "needs_check", "outside_id": body.get("id"),
                      "reason": "verification_required", "request_id": result.get("request_id")}
        return result
    if action_type == "resend_invoice":
        key = _stripe_key(credential)
        if not re.fullmatch(r"in_[A-Za-z0-9]+", typed.invoice_id):
            raise ProviderError("Invalid Stripe invoice identifier")
        await authorize_provider_call(action_type, params, credential=credential, config=config,
                                      proposal_id=proposal_id, idempotency_key=idempotency_key)
        result = await _request("POST", f"https://api.stripe.com/v1/invoices/{quote(typed.invoice_id, safe='')}/send",
                                auth=aiohttp.BasicAuth(key, ""), headers={"Idempotency-Key": idempotency_key})
        if result["outcome"] == "received":
            return {"outcome": "needs_check", "outside_id": typed.invoice_id,
                    "reason": "delivery_verification_required", "request_id": result.get("request_id")}
        return result
    url, headers = _shopify(config, credential)
    proof = await authorize_provider_call(action_type, params, credential=credential, config=config,
                                          proposal_id=proposal_id, idempotency_key=idempotency_key)
    order_id = _gid(proof.get("order_gid") or "")
    if action_type == "cancel_order":
        query = """mutation($id: ID!) { orderCancel(orderId: $id, refundMethod: {originalPaymentMethodsRefund: false},
            restock: true, reason: CUSTOMER, notifyCustomer: false) { job { id done } orderCancelUserErrors { message } } }"""
        variables = {"id": order_id}
        field = "orderCancel"
    else:
        pieces = typed.name.split(maxsplit=1)
        address = {"firstName": pieces[0], "lastName": pieces[1] if len(pieces) > 1 else "",
                   "address1": typed.address1, "address2": typed.address2, "city": typed.city,
                   "province": typed.province, "zip": typed.postal_code, "countryCode": typed.country_code}
        query = """mutation($input: OrderInput!) { orderUpdate(input: $input) { order { id } userErrors { message } } }"""
        variables, field = {"input": {"id": order_id, "shippingAddress": address}}, "orderUpdate"
    result = await _request("POST", url, headers=headers, json_body={"query": query, "variables": variables})
    if result["outcome"] != "received":
        return result
    body = result.get("body") or {}
    payload = (body.get("data") or {}).get(field) or {}
    if body.get("errors"):
        return {"outcome": "needs_check", "reason": "provider_graphql_error"}
    if payload.get("userErrors") or payload.get("orderCancelUserErrors"):
        return {"outcome": "failed", "reason": "provider_rejected"}
    return {"outcome": "needs_check", "outside_id": order_id,
            "reason": "verification_required", "request_id": result.get("request_id")}


async def verify_action(action_type, params, *, credential, config, proposal_id, outside_id):
    """Re-read an external result. Unknown or mismatched outcomes stay uncertain."""
    from actions.registry import REGISTRY
    definition = REGISTRY.get(action_type)
    if not definition:
        raise ProviderError("Unknown action type")
    typed = definition.inputs.model_validate(params)
    if action_type == "refund_order":
        if not isinstance(outside_id, str) or not re.fullmatch(r"re_[A-Za-z0-9]+", outside_id):
            return {"outcome": "needs_check", "reason": "refund_identifier_unavailable"}
        result = await _request("GET", f"https://api.stripe.com/v1/refunds/{quote(outside_id, safe='')}",
                                auth=aiohttp.BasicAuth(_stripe_key(credential), ""))
        if result["outcome"] != "received":
            return {"outcome": "needs_check", "reason": "refund_read_unavailable"}
        body = result.get("body") or {}
        field = "payment_intent" if typed.payment_id.startswith("pi_") else "charge"
        matches = (body.get("id") == outside_id and body.get("status") == "succeeded"
                   and body.get("amount") == typed.amount_cents
                   and str(body.get("currency") or "").upper() == typed.currency
                   and body.get(field) == typed.payment_id
                   and (body.get("metadata") or {}).get("triax_proposal_id") == str(proposal_id))
        return {"outcome": "succeeded" if matches else "needs_check", "outside_id": outside_id}
    if action_type == "resend_invoice":
        if not re.fullmatch(r"in_[A-Za-z0-9]+", typed.invoice_id):
            raise ProviderError("Invalid Stripe invoice identifier")
        result = await _request("GET", f"https://api.stripe.com/v1/invoices/{quote(typed.invoice_id, safe='')}",
                                auth=aiohttp.BasicAuth(_stripe_key(credential), ""))
        if result["outcome"] != "received" or (result.get("body") or {}).get("id") != typed.invoice_id:
            return {"outcome": "needs_check", "reason": "invoice_read_unavailable"}
        return {"outcome": "needs_check", "reason": "invoice_delivery_not_verifiable_by_invoice_read"}
    url, headers = _shopify(config, credential)
    order_id = _gid(str(outside_id or ""))
    from actions.ownership import ticket_context, verify_action_ownership
    from tools import db_pool
    proposal = await db_pool.fetch_one("""SELECT tenant_id, ticket_id, action_type, params_json
        FROM action_proposals WHERE id = %s""", (proposal_id,))
    if not proposal or proposal["action_type"] != action_type or proposal["params_json"] != params:
        return {"outcome": "needs_check", "reason": "proposal_unavailable"}
    try:
        state = await ticket_context(proposal["tenant_id"], proposal["ticket_id"])
        ownership = await verify_action_ownership(state, action_type, params)
    except Exception:
        return {"outcome": "needs_check", "reason": "order_ownership_unavailable"}
    if ownership.get("order_gid") != order_id:
        return {"outcome": "needs_check", "reason": "order_ownership_mismatch"}
    query = """query($id: ID!) { order(id: $id) { id cancelledAt shippingAddress {
        firstName lastName address1 address2 city province zip countryCodeV2 } } }"""
    result = await _request("POST", url, headers=headers, json_body={"query": query, "variables": {"id": order_id}})
    if result["outcome"] != "received" or (result.get("body") or {}).get("errors"):
        return {"outcome": "needs_check", "reason": "order_read_unavailable"}
    order = ((result.get("body") or {}).get("data") or {}).get("order") or {}
    if action_type == "cancel_order":
        matches = order.get("id") == order_id and bool(order.get("cancelledAt"))
    else:
        address = order.get("shippingAddress") or {}
        name = " ".join(filter(None, [address.get("firstName"), address.get("lastName")]))
        matches = (order.get("id") == order_id and name == typed.name and address.get("address1") == typed.address1
                   and (address.get("address2") or "") == typed.address2 and address.get("city") == typed.city
                   and (address.get("province") or "") == typed.province and address.get("zip") == typed.postal_code
                   and address.get("countryCodeV2") == typed.country_code)
    return {"outcome": "succeeded" if matches else "needs_check", "outside_id": order_id}
