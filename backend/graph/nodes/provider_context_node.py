"""Load commerce and CRM data for one verified customer after triage."""
import re
import asyncio
import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parseaddr

from psycopg.types.json import Jsonb
from connectors.commerce_clients import ShopifyReadClient, StripeReadClient
from connectors.customer_context import ContextSection, connector_failure_reason, fetch_customer_context
from connectors.crm_rules import is_vip
from connectors.hubspot_clients import HubSpotReadClient
from connectors.orders import map_shopify_graphql, map_stripe
from connectors.provider_read import audited_read
from connectors.provider_tokens import access_token, restricted_stripe_key, ship24_api_key
from connectors.commerce_rules import is_late, classify_order_status_request, render_order_facts
from connectors.tracking_cache import shipment_tracking
from graph.nodes.context_node import runner
from tools import db_pool

_ORDER_WORDS = re.compile(r"\b(order|orders|parcel|package|packages|shipping|shipment|tracking|delivery|deliver|delivered|refund|payment|invoice)\b", re.I)
_EMAIL = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
_DETAILS = re.compile(r"\b(track|tracking|shipment|shipping|delivery|deliver|status|refund|payment|details|more|all)\b", re.I)


def _now():
    return datetime.now(timezone.utc)


def _section(status, data=None):
    return ContextSection(status, _now(), data)


def _email(value):
    return parseaddr(value or "")[1].strip().lower()


def _bounded(value, length=200):
    return str(value or "unknown")[:length]


def _complete_shopify_history(configured, connection, all_nodes, matched_nodes, scopes):
    return (bool(configured) and "read_all_orders" in scopes and (connection.get("pageInfo") or {}).get("hasNextPage") is False
            and len(matched_nodes) == len(all_nodes))


def _complete_stripe_charges(result, email):
    if result.get("has_more") is not False:
        raise RuntimeError("Stripe charge history is incomplete")
    charges = result.get("data")
    if not isinstance(charges, list) or any(
            _email((charge.get("billing_details") or {}).get("email") or charge.get("receipt_email")) != email
            for charge in charges):
        raise RuntimeError("Stripe charge identity is ambiguous")
    return charges


def _merge_order_payments(orders, payment_ids, charges, *, has_shopify):
    """Attach payments only by provider ID; never turn an unlinked charge into a Shopify order."""
    consumed = set()
    ambiguous = False
    for index, order in enumerate(orders):
        matches = [(i, charge) for i, charge in enumerate(charges)
                   if {str(charge.get("id") or ""), str(charge.get("payment_intent") or "")} & payment_ids[index]]
        if len(matches) == 1:
            i, charge = matches[0]
            if i in consumed:
                ambiguous = True
                continue
            consumed.add(i)
            payment = map_stripe(charge)
            order.payment_ids = payment.payment_ids
            order.payment_status = "disputed" if charge.get("disputed") else payment.payment_status
            order.refund_status = payment.refund_status
            dispute_states = {order.dispute_status, payment.dispute_status}
            order.dispute_status = "disputed" if "disputed" in dispute_states else "none" if dispute_states == {"none"} else "unknown"
            order.source.update(payment_status="stripe", refund_status="stripe", dispute_status="stripe")
        elif len(matches) > 1:
            ambiguous = True
    unmatched = [charge for i, charge in enumerate(charges) if i not in consumed]
    if not has_shopify:
        orders.extend(map_stripe(charge) for charge in unmatched)
    return orders, bool(has_shopify and (unmatched or ambiguous))


def _prompt_order(order, details):
    result = {"date": _bounded(order.placed_at, 40), "total": _bounded(order.totals, 40),
              "currency": _bounded(order.currency, 8),
              "items": [{"name": _bounded(item.name, 120), "unit_price": _bounded(item.unit_price, 40)} for item in order.items[:50]] if isinstance(order.items, list) else "unknown"}
    if details:
        result.update(order_id=_bounded(order.order_id, 80), payment_status=_bounded(order.payment_status, 40),
                      fulfilment_status=order.fulfilment_status, refund_status=_bounded(order.refund_status, 40),
                      shipments=[{"tracking_number": _bounded(s.tracking_number, 120), "carrier": _bounded(s.carrier, 80),
                                  "status": _bounded(s.status, 60), "estimated_arrival": _bounded(s.estimated_arrival, 40),
                                  "tracking_age_seconds": s.tracking_age_seconds, "tracking_stale": s.tracking_stale, "late": s.late} for s in order.shipments[:20]])
    return result


async def _provider_context_node(state):
    tenant_id, ticket_id = state.get("tenant_id"), state.get("ticket_id")
    if not tenant_id or not ticket_id:
        return {}
    configs = await db_pool.fetch_all("""SELECT id, kind, config, health, health_generation, has_full_history FROM connector_configs
        WHERE tenant_id = %s AND enabled AND kind IN ('shopify', 'stripe', 'hubspot', 'ship24') ORDER BY id""", (tenant_id,))
    if configs and state.get("provider_context_allowed") is False:
        # A connection was enabled after this traced graph started. Hold rather
        # than export its customer data into the existing trace.
        return {"commerce": {}, "tool_facts": [], "order_prompt_allowed": False, "crm_contact": {}, "customer": {},
                "connector_holds": [*(state.get("connector_holds") or []), "provider_context_requires_retry"],
                "crm_vip": {"connected": True, "status": "unknown", "reasons": []}}
    tenant_settings = state.get("tenant_config") or {}
    mapping = tenant_settings.get("intent_connector_map", {"order_status": ["shopify", "shipping", "stripe"], "billing": ["stripe"]})
    categories = {str(i.get("category") or "") for i in state.get("issues", [])}
    text_for_intent = str(state.get("message_body") or state.get("ticket_text") or "")
    if classify_order_status_request(text_for_intent):
        categories.add("order_status")
    requested = {name for category in categories for name in mapping.get(category, [])}
    order_configs = [c for c in configs if c["kind"] == "shopify" and ("shopify" in requested or str(c["id"]) in requested)]
    stripe_configs = [c for c in configs if c["kind"] == "stripe" and ("stripe" in requested or str(c["id"]) in requested)]
    crm_configs = [c for c in configs if c["kind"] == "hubspot"]
    tracking_configs = [c for c in configs if c["kind"] == "ship24" and ("shipping" in requested or str(c["id"]) in requested)]
    text = str(state.get("message_body") or state.get("ticket_text") or "")
    issue_text = " ".join(str(issue.get("category") or "") + " " + str(issue.get("summary") or "")
                          for issue in state.get("issues", []) if issue.get("intent", "real_issue") == "real_issue")
    needs_orders = not state.get("manual_crm_only") and bool(_ORDER_WORDS.search(text + " " + issue_text))
    ticket = await db_pool.fetch_one("""SELECT t.customer_id, t.identity_level, t.identity_source, t.source, t.active_turn_id, v.revision AS active_revision
        FROM tickets t LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
        WHERE t.tenant_id = %s AND t.id = %s""", (tenant_id, ticket_id))
    allowed_proofs = {"slack": {"slack_signed"}, "gmail": {"gmail_dmarc_pass", "gmail_spf_dkim_pass"}}
    verified = bool(ticket and ticket["identity_level"] == "verified" and ticket.get("source") == state.get("source")
                    and ticket.get("identity_source") in allowed_proofs.get(state.get("source"), set())
                    and state.get("identity_source") == ticket.get("identity_source")
                    and state.get("identity_level") == "verified" and str(ticket["customer_id"]) == str(state.get("customer_id"))
                    and (not state.get("turn_id") or (str(ticket["active_turn_id"]) == str(state["turn_id"]) and ticket["active_revision"] == state.get("turn_revision"))))
    if ticket and (not state.get("turn_id") or (str(ticket["active_turn_id"]) == str(state["turn_id"]) and ticket["active_revision"] == state.get("turn_revision"))):
        await db_pool.execute("""UPDATE tickets t SET crm_context = NULL, order_snapshot = NULL, tool_facts = '[]'::jsonb, tool_facts_turn_id = NULL, tool_facts_turn_revision = NULL,
            needs_human_decision = false, human_decision_reason = NULL
            WHERE t.tenant_id = %s AND t.id = %s AND ((%s::uuid IS NULL AND t.active_turn_id IS NULL)
              OR (t.active_turn_id = %s AND EXISTS (SELECT 1 FROM conversation_turns v WHERE v.id = t.active_turn_id AND v.revision = %s)))""",
            (tenant_id, ticket_id, state.get("turn_id"), state.get("turn_id"), state.get("turn_revision")))
    if not configs:
        return {"commerce": {}, "tool_facts": [], "order_prompt_allowed": False, "crm_contact": {}, "customer": {},
                "crm_vip": {"connected": False, "status": "unknown", "reasons": []}, "customer_context": {}}
    email = ""
    if verified:
        identifiers = await db_pool.fetch_all("""SELECT value FROM customer_identifiers WHERE tenant_id = %s
             AND customer_id = %s AND type = 'email'""", (tenant_id, ticket["customer_id"]))
        emails = {_email(item["value"]) for item in identifiers} - {""}
        if len(emails) == 1:
            email = next(iter(emails))
    typed = {_email(v) for v in _EMAIL.findall(text)}
    mismatch = bool(typed and (not email or typed != {email}))

    async def identity_fetch():
        return _section("ok" if email else "not_found", {"verified": bool(email)})

    async def orders_fetch():
        started = asyncio.get_running_loop().time()
        if not needs_orders or not (order_configs or stripe_configs):
            return _section("not_connected")
        if len(order_configs) > 1 or len(stripe_configs) > 1:
            return _section("not_found", {"reason": "multiple_order_connectors", "has_full_history": False})
        if not email or mismatch:
            return _section("not_found")

        async def shopify_orders():
            if not order_configs:
                return [], [], True
            cfg = order_configs[0]
            if cfg["health"] == "unhealthy":
                raise RuntimeError("Shopify unhealthy")
            token = await access_token(tenant_id, cfg["id"], "shopify")
            client = ShopifyReadClient(cfg["config"]["shop"], token)
            result = await audited_read(runner, state, cfg["id"], email, lambda: client.find_customers(email), (token,), expected_generation=cfg["health_generation"])
            candidates = [c for c in ((result.get("customers") or {}).get("nodes") or []) if _email((c.get("defaultEmailAddress") or {}).get("emailAddress")) == email]
            if len(candidates) > 1:
                raise RuntimeError("Multiple Shopify customers")
            if not candidates:
                return [], [], bool(cfg["has_full_history"])
            customer_id = candidates[0].get("id", "")
            raw = await audited_read(runner, state, cfg["id"], email, lambda: client.orders_for_customer(customer_id), (token,), expected_generation=cfg["health_generation"])
            customer = raw.get("customer") or {}
            if _email((customer.get("defaultEmailAddress") or {}).get("emailAddress")) != email:
                raise RuntimeError("Customer email changed")
            connection = customer.get("orders") or {}
            all_nodes = connection.get("nodes") or []
            nodes = [n for n in all_nodes if _email(n.get("email")) == email]
            ids = [{str(t.get("paymentId")) for t in n.get("transactions") or [] if t.get("paymentId")} for n in nodes]
            scopes = {item.get("handle") for item in (raw.get("currentAppInstallation") or {}).get("accessScopes") or []}
            complete = _complete_shopify_history(cfg["has_full_history"], connection, all_nodes, nodes, scopes)
            return [map_shopify_graphql(n) for n in nodes], ids, complete

        async def stripe_orders():
            if not stripe_configs:
                return []
            cfg = stripe_configs[0]
            if cfg["health"] == "unhealthy":
                raise RuntimeError("Stripe unhealthy")
            key = await restricted_stripe_key(tenant_id, cfg["id"])
            client = StripeReadClient(key)
            result = await audited_read(runner, state, cfg["id"], email,
                lambda: client.list_for_customer("customers", email=email), (key,), expected_generation=cfg["health_generation"])
            customers = [c for c in result.get("data", []) if _email(c.get("email")) == email]
            if len(customers) > 1 or result.get("has_more") is not False:
                raise RuntimeError("Multiple Stripe customers")
            if not customers:
                return []
            result = await audited_read(runner, state, cfg["id"], email,
                lambda: client.list_for_customer("charges", customer=customers[0]["id"]), (key,), expected_generation=cfg["health_generation"])
            return _complete_stripe_charges(result, email)

        timeout = float(tenant_settings.get("connector_timeout_seconds", 4.0))
        shop, stripe = await asyncio.gather(asyncio.wait_for(shopify_orders(), timeout),
                                            asyncio.wait_for(stripe_orders(), timeout), return_exceptions=True)
        if isinstance(shop, BaseException) or isinstance(stripe, BaseException):
            failed = (order_configs if isinstance(shop, BaseException) else stripe_configs)
            exc = shop if isinstance(shop, BaseException) else stripe
            return _section("unhealthy", {"connector_id": str(failed[0]["id"]) if failed else None,
                                        "reason": connector_failure_reason(failed[0]["kind"] if failed else "unknown", exc)})
        orders, payment_ids, full_history = shop
        orders, unmatched_payments = _merge_order_payments(orders, payment_ids, stripe, has_shopify=bool(order_configs))
        tracking_requested = bool(re.search(r"\b(track|tracking|shipping|shipment|parcel|package|deliver|delivery|late)\b", text, re.I))
        if tracking_requested and tracking_configs:
            if len(tracking_configs) != 1:
                return _section("unhealthy")
            cfg = tracking_configs[0]
            try:
                tracking_key = await ship24_api_key(tenant_id, cfg["id"])
            except Exception:
                tracking_key = ""
            jobs = [(o, shipment) for o in orders for shipment in o.shipments
                    if shipment.tracking_number != "unknown" and shipment.status.lower() != "delivered"]
            remaining = max(0.0, min(1.5, started + 3.6 - asyncio.get_running_loop().time()))
            results = await asyncio.gather(*(shipment_tracking(runner, state, cfg, email, tracking_key, o.order_id, shipment,
                                                                timeout_seconds=remaining)
                                             for o, shipment in jobs), return_exceptions=True)
            for (order, shipment), result in zip(jobs, results):
                if isinstance(result, BaseException):
                    return _section("unhealthy", {"connector_id": str(cfg["id"]), "reason": connector_failure_reason("shipping", result)})
                status, arrival, age, stale = result
                from connectors.orders import canonical_status
                shipment.status = canonical_status(status)
                shipment.tracking_age_seconds = age
                shipment.tracking_stale = stale
                shipment.estimated_arrival = arrival
                shipment.estimate_source = "ship24" if arrival not in (None, "", "unknown") else "unknown"
                order.source["shipments"] = "ship24_cached" if stale else "ship24"
        for order in orders:
            for shipment in order.shipments:
                try:
                    estimated = date.fromisoformat(shipment.estimated_arrival[:10]) if shipment.estimate_source in {"ship24", "carrier"} else None
                except ValueError:
                    estimated = None
                late = is_late(shipment.status, estimated, datetime.now(timezone.utc).date(),
                               int((state.get("tenant_config") or {}).get("late_after_days", 3)))
                shipment.late = late if late is not None else "unknown"
        return _section("ok" if orders else "not_found", {"orders": [o.model_dump(mode="json") for o in orders],
                         "unmatched_payments": unmatched_payments, "has_full_history": bool(order_configs) and full_history})

    async def crm_fetch():
        if not crm_configs:
            return _section("not_connected")
        if len(crm_configs) != 1:
            return _section("unhealthy")
        cfg = crm_configs[0]
        if cfg["health"] == "unhealthy":
            return _section("unhealthy")
        if not email or mismatch:
            return _section("not_found")
        mapping = cfg["config"].get("property_mapping") or {}
        fields = ["email", "lifecyclestage", "hubspot_owner_id", "hs_lastactivitydate", *mapping.values()]
        token = await access_token(tenant_id, cfg["id"], "hubspot")
        client = HubSpotReadClient(token)
        raw = await audited_read(runner, state, cfg["id"], email, lambda: client.search_by_email(email, fields), (token,), expected_generation=cfg["health_generation"])
        contacts = raw.get("results") or []
        if raw.get("total", len(contacts)) != 1 or len(contacts) != 1:
            return _section("not_found", {"reason": "multiple_crm_matches" if raw.get("total", len(contacts)) > 1 else "not_in_crm"})
        contact = contacts[0]
        props = contact.get("properties") or {}
        if _email(props.get("email")) != email:
            return _section("not_found")
        vip_value = props.get(mapping.get("vip", ""))
        vip = True if str(vip_value).lower() == "true" else False if str(vip_value).lower() == "false" else None
        contact_id = _bounded(contact.get("id"), 100)
        if not contact_id.isdigit():
            return _section("not_found")
        owner_id = str(props.get("hubspot_owner_id") or "")
        async def read(request):
            return await audited_read(runner, state, cfg["id"], email, request, (token,), expected_generation=cfg["health_generation"])
        async def owner_request():
            return await read(lambda: client.owner(owner_id)) if owner_id.isdigit() else None
        company, owner, open_deals, won_deals = await asyncio.gather(
            read(lambda: client.primary_company(contact_id)), owner_request(),
            read(lambda: client.deals(contact_id, closed_won=False)), read(lambda: client.deals(contact_id, closed_won=True)),
            return_exceptions=True)
        company_name = _bounded((company.get("properties") or {}).get("name"), 120) if isinstance(company, dict) else "unknown"
        owner_name = _bounded(" ".join(str(owner.get(k) or "") for k in ("firstName", "lastName")).strip(), 120) if isinstance(owner, dict) else "unknown"
        deals = []
        if isinstance(open_deals, dict):
            for deal in open_deals.get("results", [])[:5]:
                d = deal.get("properties") or {}
                deals.append({"name": _bounded(d.get("dealname"), 120), "amount": _bounded(d.get("amount"), 40), "stage": _bounded(d.get("dealstage"), 80)})
        total = "unknown"
        rules = cfg["config"].get("vip_rules") or {}
        if isinstance(won_deals, dict) and not won_deals.get("paging"):
            try:
                rows = won_deals.get("results") or []
                currencies = {(d.get("properties") or {}).get("deal_currency_code") for d in rows}
                if rows and (len(currencies) != 1 or None in currencies or (rules.get("currency") and currencies != {rules["currency"]})):
                    raise ValueError("Unclear deal currency")
                amounts = [Decimal(str((d.get("properties") or {})["amount"])) for d in rows]
                if any(not n.is_finite() for n in amounts):
                    raise ValueError("Invalid deal amount")
                total = str(sum(amounts, Decimal(0)))
            except (KeyError, InvalidOperation, ValueError):
                total = "unknown"
        data = {"contact_id": contact_id, "lifecycle": _bounded(props.get("lifecyclestage"), 80),
                "plan": _bounded(props.get(mapping.get("plan", "")), 80), "vip": vip,
                "company": company_name, "owner": owner_name, "open_deals": deals, "closed_won_total": total,
                "last_activity": _bounded(props.get("hs_lastactivitydate"), 80)}
        return _section("ok", data)

    context = await fetch_customer_context(identity_fetch, orders_fetch, crm_fetch,
        timeout_seconds=float(tenant_settings.get("connector_total_timeout_seconds", 8.0)))
    sections = {name: {"status": getattr(context, name).status, "fetched_at": getattr(context, name).fetched_at.isoformat()}
                for name in ("identity", "orders", "crm")}
    holds = list(state.get("connector_holds") or [])
    prompt_context = dict(state.get("connector_context") or {})
    snapshot = []
    tool_facts = []
    commerce = {}
    order_prompt_allowed = False
    failed_connector_id = (context.orders.data or {}).get("connector_id")
    if needs_orders:
        if mismatch:
            holds.append("order_email_mismatch")
        elif not email:
            holds.append("order_identity_unverified")
        elif context.orders.status in {"unhealthy", "timeout"}:
            holds.append((context.orders.data or {}).get("reason") or ("connector_timeout:orders" if context.orders.status == "timeout" else "connector_error:orders"))
            if not failed_connector_id and (order_configs or stripe_configs or tracking_configs):
                cfg = (order_configs + stripe_configs + tracking_configs)[0]
                failed_connector_id = str(cfg["id"])
                await db_pool.execute("""UPDATE connector_configs SET health = 'degraded', health_checked_at = now()
                    WHERE tenant_id = %s AND id = %s AND health = 'healthy' AND health_generation = %s""",
                    (tenant_id, cfg["id"], cfg["health_generation"]))
                from connectors.provider_health import queue_health_probe
                await queue_health_probe(tenant_id, cfg["id"])
            holds.append("held_connector: Commerce connector unavailable, no order data")
        elif context.orders.status == "not_connected":
            holds.append("order_connector_not_connected")
        elif context.orders.status == "not_found":
            data = context.orders.data or {}
            holds.append("connector_selection_requires_review" if data.get("reason") == "multiple_order_connectors" else
                         "no_orders_found")
        elif context.orders.status == "ok":
            if (context.orders.data or {}).get("unmatched_payments"):
                holds.append("unmatched_payment_requires_review")
            from connectors.orders import Order
            from connectors.tool_facts import redacted_order_snapshot, select_order
            all_orders = [Order.model_validate(o) for o in context.orders.data["orders"]]
            selected = select_order(all_orders, text, history_complete=(context.orders.data or {}).get("has_full_history") is True)
            asks_more = bool(re.search(r"\b(?:more|all)\s+orders\b", text, re.I))
            ordered = sorted(all_orders, key=lambda o: o.placed_at, reverse=True)
            snapshot_orders = [selected] if selected else ordered[:10 if asks_more else 5]
            snapshot = [redacted_order_snapshot(o) for o in snapshot_orders]
            recipient_matches = state.get("source") == "gmail" and _email(state.get("sender")) == email
            if recipient_matches:
                order_prompt_allowed = True
                from connectors.tool_facts import facts_for_order, redacted_tool_fact
                tool_facts = [redacted_tool_fact(f) for o in snapshot_orders for f in facts_for_order(o, str(ticket["customer_id"]), context.orders.fetched_at)]
            else:
                snapshot = []
                holds.append("order_recipient_mismatch")
            if selected is None:
                holds.append("needs_clarification")
            elif not mismatch and recipient_matches:
                intent = classify_order_status_request(text)
                facts = render_order_facts(selected, intent) if intent else None
                if facts:
                    commerce = {"intent": intent,
                                "connector_ids": [str(c["id"]) for c in order_configs + stripe_configs + (tracking_configs if any(o.source.get("shipments", "").startswith("ship24") for o in all_orders) else [])],
                                "connector_generations": {str(c["id"]): c["health_generation"] for c in order_configs + stripe_configs + (tracking_configs if any(o.source.get("shipments", "").startswith("ship24") for o in all_orders) else [])},
                                "recipient_verified": state.get("source") == "gmail" and _email(state.get("sender")) == email}
    crm_data = context.crm.data or {}
    vip_rules = (crm_configs[0]["config"].get("vip_rules") or {}) if len(crm_configs) == 1 else {}
    vip_mapping = (crm_configs[0]["config"].get("property_mapping") or {}) if len(crm_configs) == 1 else {}
    rules_hash = hashlib.sha256(json.dumps({"rules": vip_rules, "mapping": vip_mapping}, sort_keys=True).encode()).hexdigest()
    vip_status, vip_reasons = is_vip(crm_data, vip_rules)
    if len(crm_configs) == 1 and state.get("customer_id") and email:
        if context.crm.status == "ok" and vip_status in {"yes", "no"}:
            await db_pool.execute("""INSERT INTO crm_vip_cache (tenant_id, customer_id, connector_id, vip, rules_hash, reasons, fetched_at)
                VALUES (%s, %s, %s, %s, %s, %s, now()) ON CONFLICT (tenant_id, customer_id, connector_id)
                DO UPDATE SET vip = EXCLUDED.vip, rules_hash = EXCLUDED.rules_hash, reasons = EXCLUDED.reasons, fetched_at = EXCLUDED.fetched_at""",
                (tenant_id, state["customer_id"], crm_configs[0]["id"], vip_status == "yes", rules_hash, Jsonb(vip_reasons)))
        elif vip_status == "unknown" and crm_data.get("reason") != "multiple_crm_matches":
            cached = await db_pool.fetch_one("""SELECT vip, reasons FROM crm_vip_cache WHERE tenant_id = %s
                AND customer_id = %s AND connector_id = %s AND rules_hash = %s AND fetched_at > now() - interval '24 hours'""",
                (tenant_id, state["customer_id"], crm_configs[0]["id"], rules_hash))
            if cached:
                vip_status, vip_reasons = ("yes" if cached["vip"] else "no"), cached["reasons"]
    if vip_status == "yes":
        await db_pool.execute("""UPDATE tickets SET urgency = CASE WHEN urgency IN ('low', 'medium') THEN 'high' ELSE urgency END
            WHERE tenant_id = %s AND id = %s AND ((%s::uuid IS NULL AND active_turn_id IS NULL) OR
                (active_turn_id = %s AND EXISTS (SELECT 1 FROM conversation_turns v WHERE v.id = active_turn_id AND v.revision = %s)))""",
            (tenant_id, ticket_id, state.get("turn_id"), state.get("turn_id"), state.get("turn_revision")))
        await db_pool.execute("""UPDATE ticket_issues SET urgency = 'high' WHERE ticket_id = %s
            AND urgency IN ('low', 'medium') AND EXISTS (SELECT 1 FROM tickets t WHERE t.id = ticket_issues.ticket_id AND t.tenant_id = %s
            AND ((%s::uuid IS NULL AND t.active_turn_id IS NULL) OR (t.active_turn_id = %s AND ticket_issues.turn_id = t.active_turn_id AND ticket_issues.turn_revision = %s)))""",
            (ticket_id, tenant_id, state.get("turn_id"), state.get("turn_id"), state.get("turn_revision")))
    if context.crm.status == "ok":
        prompt_context["crm"] = {key: crm_data[key] for key in ("lifecycle", "plan", "vip", "owner", "last_activity")}
    if len(crm_configs) == 1:
        if context.crm.status == "ok":
            crm_snapshot = {key: crm_data[key] for key in ("contact_id", "lifecycle", "plan", "vip", "company", "owner", "open_deals", "last_activity")}
            crm_snapshot["connector_id"] = str(crm_configs[0]["id"])
            crm_snapshot["connector_generation"] = crm_configs[0]["health_generation"]
        else:
            crm_snapshot = {"status": crm_data.get("reason") or context.crm.status}
        crm_snapshot["vip_status"] = vip_status
        crm_snapshot["vip_reasons"] = vip_reasons
        await db_pool.execute("UPDATE tickets SET crm_context = %s WHERE tenant_id = %s AND id = %s AND ((%s::uuid IS NULL AND active_turn_id IS NULL) OR (active_turn_id = %s AND EXISTS (SELECT 1 FROM conversation_turns v WHERE v.id = active_turn_id AND v.revision = %s)))",
                              (Jsonb(crm_snapshot), tenant_id, ticket_id, state.get("turn_id"), state.get("turn_id"), state.get("turn_revision")))
    if snapshot:
        late = any(s.get("late") is True for o in snapshot for s in o.get("shipments", []))
        if late:
            holds.append("parcel_late")
        await db_pool.execute("UPDATE tickets SET order_snapshot = %s, tool_facts = %s, tool_facts_turn_id = %s, tool_facts_turn_revision = %s, needs_human_decision = %s, human_decision_reason = %s WHERE tenant_id = %s AND id = %s AND ((%s::uuid IS NULL AND active_turn_id IS NULL) OR (active_turn_id = %s AND EXISTS (SELECT 1 FROM conversation_turns v WHERE v.id = active_turn_id AND v.revision = %s)))",
                              (Jsonb(snapshot), Jsonb(tool_facts), state.get("turn_id"), state.get("turn_revision"), late, "parcel_late" if late else None, tenant_id, ticket_id, state.get("turn_id"), state.get("turn_id"), state.get("turn_revision")))
    issues = [{**issue, "urgency": "high" if vip_status == "yes" and issue.get("urgency") in {"low", "medium"} else issue.get("urgency")} for issue in state.get("issues", [])]
    return {"issues": issues, "commerce": commerce, "tool_facts": tool_facts, "order_prompt_allowed": order_prompt_allowed, "customer_context": sections, "connector_context": prompt_context, "connector_holds": list(dict.fromkeys(holds)),
            "crm_vip": {"connected": bool(crm_configs), "status": vip_status, "reasons": vip_reasons},
            "customer": {"vip": vip_status, "vip_reasons": vip_reasons},
            "connector_hold_id": failed_connector_id if any(h.startswith("held_connector:") for h in holds) else None,
            "crm_contact": {"connector_id": str(crm_configs[0]["id"]), "connector_generation": crm_configs[0]["health_generation"], "contact_id": crm_data.get("contact_id")} if len(crm_configs) == 1 and crm_data.get("contact_id") else {}}


async def provider_context_node(state):
    """Keep provider failures from breaking unrelated pipeline processing."""
    try:
        return await _provider_context_node(state)
    except Exception:
        return {"commerce": {}, "tool_facts": [], "order_prompt_allowed": False, "crm_contact": {}, "customer": {},
                "connector_holds": [*(state.get("connector_holds") or []), "provider_context_unavailable"],
                "crm_vip": {"connected": True, "status": "unknown", "reasons": []}}


async def manual_crm_context_node(state):
    """Resolve CRM metadata for an already-held intake without resuming triage."""
    result = await provider_context_node({**state, "manual_crm_only": True})
    return {key: value for key, value in result.items() if key in {"customer_context", "crm_vip", "crm_contact", "customer"}}
