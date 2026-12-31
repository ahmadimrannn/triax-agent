"""Read one verified customer's data through the existing connector runner."""

import json
from typing import Any

from connectors.configuration import expand_operations
from connectors.rest import RestConnector
from connectors.sql import SqlConnector
from connectors.vault import decrypt_secret, unwrap_tenant_key
from graph.nodes.context_node import runner
from tools import db_pool


class ProcedureReadError(Exception):
    """The selected read could not be completed safely."""


async def read_catalog(tenant_id: Any) -> dict[str, set[str]]:
    """Return enabled read operations, never REST POST operations."""
    rows = await db_pool.fetch_all(
        """SELECT name, kind, config FROM connector_configs
           WHERE tenant_id = %s AND enabled AND kind IN ('rest', 'sql')""", (tenant_id,),
    )
    catalog = {"identity": {"verify"}}
    shopify = await db_pool.fetch_all(
        "SELECT id FROM connector_configs WHERE tenant_id = %s AND enabled AND kind = 'shopify'",
        (tenant_id,),
    )
    if len(shopify) == 1:
        catalog["shopify"] = {"orders", "order"}
    ship24 = await db_pool.fetch_all(
        "SELECT id FROM connector_configs WHERE tenant_id = %s AND enabled AND kind = 'ship24'",
        (tenant_id,),
    )
    if len(ship24) == 1:
        catalog["ship24"] = {"tracking"}
    for row in rows:
        try:
            operations = expand_operations(row["kind"], row["config"])
        except (KeyError, TypeError, ValueError):
            continue
        for name, config in operations:
            if row["kind"] == "rest" and str(config.get("endpoint", {}).get("method", "GET")).upper() != "GET":
                continue
            catalog.setdefault(row["name"], set()).add(name or "default")
    return catalog


async def verified_identity(state: dict, *, allow_gmail: bool = False) -> dict[str, str]:
    """Load identity from the active ticket, not from a procedure variable."""
    tenant_id, ticket_id = state.get("tenant_id"), state.get("ticket_id")
    if not tenant_id or not ticket_id or state.get("identity_level") != "verified":
        raise ProcedureReadError("Verified identity is required")
    ticket = await db_pool.fetch_one(
        """SELECT t.customer_id, t.identity_level, t.identity_source, t.source, t.active_turn_id,
                  v.revision AS active_revision
           FROM tickets t LEFT JOIN conversation_turns v
             ON v.id = t.active_turn_id AND v.ticket_id = t.id
           WHERE t.tenant_id = %s AND t.id = %s""", (tenant_id, ticket_id),
    )
    permitted = {"slack": {"slack_signed"}}
    if allow_gmail and (state.get("safety_context") or {}).get("account"):
        permitted["gmail"] = {"gmail_dmarc_pass", "gmail_spf_dkim_pass"}
    if (not ticket or ticket["identity_level"] != "verified"
            or ticket["source"] != state.get("source")
            or ticket["identity_source"] not in permitted.get(state.get("source"), set())
            or state.get("identity_source") != ticket["identity_source"]
            or not ticket["customer_id"] or str(ticket["customer_id"]) != str(state.get("customer_id"))):
        raise ProcedureReadError("Verified identity is required")
    if ticket["active_turn_id"] and (not state.get("turn_id")
                                      or str(ticket["active_turn_id"]) != str(state["turn_id"])
                                      or ticket["active_revision"] != state.get("turn_revision")):
        raise ProcedureReadError("The ticket turn is no longer current")
    identifiers = await db_pool.fetch_all(
        """SELECT type, system, value FROM customer_identifiers
           WHERE tenant_id = %s AND customer_id = %s""", (tenant_id, ticket["customer_id"]),
    )
    candidates: dict[str, set[str]] = {}
    for item in identifiers:
        if item["type"] != "external_id":
            candidates.setdefault(item["type"], set()).add(item["value"])
    return {key: next(iter(values)) for key, values in candidates.items() if len(values) == 1}


async def read_operation(state: dict, connector_name: str, operation: str,
                         inputs: dict[str, Any]) -> dict | None:
    """Execute exactly one configured read operation for the verified customer."""
    provider_identity = ((connector_name == "shopify" and operation in {"orders", "order"})
                         or (connector_name == "ship24" and operation == "tracking"))
    identity = await verified_identity(state, allow_gmail=provider_identity or connector_name == "identity")
    if connector_name == "identity" and operation == "verify":
        return {"verified": True, "email": identity.get("email")}
    if connector_name == "shopify" and operation in {"orders", "order"}:
        return await _shopify_order_read(state, identity, operation, inputs)
    if connector_name == "ship24" and operation == "tracking":
        return await _tracking_read(state, identity, inputs)
    tenant_id = state["tenant_id"]
    row = await db_pool.fetch_one(
        """SELECT c.id, c.kind, c.config, c.encrypted_secret, c.allowed_fields, k.encrypted_key
           FROM connector_configs c LEFT JOIN connector_tenant_keys k ON k.tenant_id = c.tenant_id
           WHERE c.tenant_id = %s AND c.name = %s AND c.enabled AND c.kind IN ('rest', 'sql')""",
        (tenant_id, connector_name),
    )
    if not row:
        raise ProcedureReadError("Read connector is unavailable")
    try:
        operations = dict(expand_operations(row["kind"], row["config"]))
        name = "" if operation == "default" else operation
        config = operations[name]
        if row["kind"] == "rest" and str(config.get("endpoint", {}).get("method", "GET")).upper() != "GET":
            raise ProcedureReadError("Write operations are not permitted")
        if any(key not in identity or str(value).casefold() != identity[key].casefold()
               for key, value in inputs.items()):
            raise ProcedureReadError("Input does not match verified identity")
        credentials = {}
        if row["encrypted_secret"]:
            key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
            credentials = json.loads(decrypt_secret(tenant_id, row["id"], key, row["encrypted_secret"]))
        connector = (RestConnector(config, credentials, cache_namespace=f"{tenant_id}:{row['id']}")
                     if row["kind"] == "rest" else SqlConnector(config, credentials))
        if connector.scope != "read":
            raise ProcedureReadError("Write operations are not permitted")
        # The procedure executor owns the three-attempt retry budget.
        connector.max_attempts = 1
        prefix = name + "." if name else ""
        fields = {field[len(prefix):] for field in row["allowed_fields"] if field.startswith(prefix)}
        sensitive = tuple(value.encode() for value in credentials.values() if isinstance(value, str) and value)
        result = await runner.run(connector, state, row["id"], identity, fields,
                                  max_bytes=connector.max_bytes, sensitive_values=sensitive)
        if result.status != "success":
            raise ProcedureReadError("Connector read failed")
        if await verified_identity(state) != identity:
            raise ProcedureReadError("Verified identity changed during connector read")
        return result.data or None
    except ProcedureReadError:
        raise
    except Exception as exc:
        raise ProcedureReadError("Connector read failed") from exc


async def _shopify_order_read(state: dict, identity: dict[str, str], operation: str,
                              inputs: dict[str, Any]) -> dict | None:
    """Select orders only after matching a unique verified customer email."""
    from connectors.commerce_clients import ShopifyReadClient
    from connectors.orders import map_shopify_graphql
    from connectors.provider_read import audited_read
    from connectors.provider_tokens import access_token
    from email.utils import parseaddr
    from decimal import Decimal, InvalidOperation
    import re

    def email(value: str) -> str:
        return parseaddr(value or "")[1].strip().lower()

    address = email(identity.get("email") or "")
    if not address:
        raise ProcedureReadError("A verified email is required")
    if state.get("source") == "gmail" and email(state.get("sender") or "") != address:
        raise ProcedureReadError("Sender does not match verified email")
    if ((operation == "orders" and inputs)
            or (operation == "order" and (set(inputs) != {"order_number"}
                                          or not isinstance(inputs.get("order_number"), str)))):
        raise ProcedureReadError("Invalid order lookup inputs")
    tenant_id = state["tenant_id"]
    configs = await db_pool.fetch_all(
        """SELECT id, config, health, health_generation FROM connector_configs
           WHERE tenant_id = %s AND kind = 'shopify' AND enabled""", (tenant_id,),
    )
    if len(configs) != 1 or configs[0]["health"] == "unhealthy":
        raise ProcedureReadError("Shopify connector is unavailable or ambiguous")
    cfg = configs[0]
    try:
        token = await access_token(tenant_id, cfg["id"], "shopify")
        client = ShopifyReadClient(cfg["config"]["shop"], token)
        found = await audited_read(runner, state, cfg["id"], address,
                                   lambda: client.find_customers(address), (token,),
                                   expected_generation=cfg["health_generation"])
        candidates = [item for item in ((found.get("customers") or {}).get("nodes") or [])
                      if email((item.get("defaultEmailAddress") or {}).get("emailAddress")) == address]
        if len(candidates) > 1:
            raise ProcedureReadError("Shopify customer is ambiguous")
        if not candidates:
            return None
        customer_id = candidates[0].get("id", "")
        raw = await audited_read(runner, state, cfg["id"], address,
                                 lambda: client.orders_for_customer(customer_id), (token,),
                                 expected_generation=cfg["health_generation"])
        customer = raw.get("customer") or {}
        if email((customer.get("defaultEmailAddress") or {}).get("emailAddress")) != address:
            raise ProcedureReadError("Shopify customer identity changed")
        connection = customer.get("orders") or {}
        if not isinstance((connection.get("pageInfo") or {}).get("hasNextPage"), bool):
            raise ProcedureReadError("Order history completeness is unknown")
        has_more = connection["pageInfo"]["hasNextPage"]
        nodes = connection.get("nodes") or []
        if any(email(node.get("email")) != address for node in nodes):
            raise ProcedureReadError("Order identity is ambiguous")
        orders = [map_shopify_graphql(node) for node in nodes]
        promises = {str(node.get("name") or ""): (node.get("promisedDelivery") or {}).get("value") for node in nodes}
        order_gids = {str(node.get("name") or ""): str(node.get("id") or "") for node in nodes}
        payment_ids = {}
        for node in nodes:
            transactions = node.get("transactions") or []
            if isinstance(transactions, list):
                ids = {str(item.get("paymentId") or "") for item in transactions if isinstance(item, dict)}
                if (len(ids) == 1 and len(transactions) == 1
                        and all(re.fullmatch(r"(?:(?:pi|ch)_[A-Za-z0-9]+|[A-Za-z0-9]{24})", item) for item in ids)):
                    payment_ids[str(node.get("name") or "")] = next(iter(ids))

        def order_cents(item):
            if item.currency.upper() not in {"USD", "EUR", "GBP", "CAD", "AUD", "NZD", "CHF"}:
                return None
            try:
                cents = Decimal(item.totals) * 100
                return int(cents) if cents == cents.to_integral_value() and 0 < cents <= 10**12 else None
            except (InvalidOperation, ValueError, OverflowError):
                return None
        if await verified_identity(state, allow_gmail=True) != identity:
            raise ProcedureReadError("Verified identity changed during connector read")
        if operation == "order":
            wanted = inputs["order_number"].strip().lstrip("#").casefold()
            orders = [item for item in orders if item.order_id.lstrip("#").casefold() == wanted]
            if len(orders) > 1:
                raise ProcedureReadError("Order number is ambiguous")
            if not orders:
                if has_more:
                    raise ProcedureReadError("Order history is incomplete")
                return None
        from procedures.tracking_capability import issue
        output = [{"order_id": item.order_id, "placed_at": item.placed_at, "currency": item.currency,
                   "order_gid": order_gids.get(item.order_id),
                   "promised_delivery_date": promises.get(item.order_id),
                   "payment_id": payment_ids.get(item.order_id), "amount_cents": order_cents(item),
                   "payment_status": item.payment_status, "fulfilment_status": item.fulfilment_status,
                   "shipments": [{"tracking_number": shipment.tracking_number, "carrier": shipment.carrier,
                                  "status": shipment.status, "estimated_arrival": shipment.estimated_arrival,
                                  "estimate_source": shipment.estimate_source,
                                  "tracking_capability": issue(state, item.order_id, shipment.tracking_number)
                                  if shipment.tracking_number not in ("", "unknown") else None}
                                 for shipment in item.shipments]} for item in orders]
        return (output[0] if output else None) if operation == "order" else ({"orders": output, "has_more": has_more} if output else None)
    except ProcedureReadError:
        raise
    except Exception as exc:
        raise ProcedureReadError("Shopify order read failed") from exc


async def _tracking_read(state: dict, identity: dict[str, str], inputs: dict) -> dict:
    from connectors.orders import Shipment
    from connectors.provider_tokens import ship24_api_key
    from connectors.tracking_cache import shipment_tracking
    from procedures.tracking_capability import verify

    if set(inputs) != {"capability"}:
        raise ProcedureReadError("Tracking capability is required")
    try:
        capability = verify(state, inputs["capability"])
        configs = await db_pool.fetch_all(
            """SELECT id, health, health_generation FROM connector_configs
               WHERE tenant_id = %s AND kind = 'ship24' AND enabled""", (state["tenant_id"],))
        if len(configs) != 1 or configs[0]["health"] == "unhealthy":
            raise ProcedureReadError("Tracking connector is unavailable or ambiguous")
        email = identity.get("email")
        if not email:
            raise ProcedureReadError("A verified email is required")
        config = configs[0]
        key = await ship24_api_key(state["tenant_id"], config["id"])
        shipment = Shipment(tracking_number=capability["tracking"])
        status, arrival, age, stale = await shipment_tracking(
            runner, state, config, email, key, capability["order"], shipment)
        if await verified_identity(state, allow_gmail=True) != identity:
            raise ProcedureReadError("Verified identity changed during tracking read")
        return {"status": status, "estimated_arrival": arrival, "age_seconds": age, "stale": stale}
    except ProcedureReadError:
        raise
    except Exception as exc:
        raise ProcedureReadError("Tracking read failed") from exc
