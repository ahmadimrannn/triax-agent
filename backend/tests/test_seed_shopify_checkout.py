"""Offline checks for the operator-assisted, genuine test-gateway decline."""
import importlib.util
from pathlib import Path

import pytest


spec = importlib.util.spec_from_file_location("seed_commerce_dev", Path(__file__).parents[1] / "scripts" / "seed_commerce_dev.py")
seed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seed)


def setup_seed(monkeypatch, answers, *, ledger=None):
    ledger = {} if ledger is None else ledger
    calls = []

    def graphql(shop, token, query, variables):
        calls.append((query, variables))
        if query == seed.DRAFT_CREATE:
            return {"draftOrderCreate": {"draftOrder": {"id": "gid://shopify/DraftOrder/1", "invoiceUrl": "https://example.test/private"}, "userErrors": []}}
        assert query == seed.DRAFT_GET
        return {"draftOrder": {"id": variables["id"], "invoiceUrl": "https://example.test/private", "status": "OPEN"}}

    monkeypatch.setattr(seed, "graphql", graphql)
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))

    def begin(key):
        if ledger.get(key, {}).get("state") == "pending":
            raise RuntimeError("uncertain")
        ledger[key] = {"state": "pending"}

    def complete(key, identifier):
        ledger[key] = {"state": "done", "id": identifier}

    def run():
        seed.failed_checkout("dev.myshopify.com", "token", "triax-seed-05", "scenario05@example.test",
                             {"line_items": [{"name": "Item", "quantity": 1, "price": "24.00"}]},
                             ledger, begin, complete)
    return ledger, calls, run


def test_decline_requires_operator_evidence_and_rerun_reuses_draft(monkeypatch):
    ledger, calls, run = setup_seed(monkeypatch, iter(["not yet", "DECLINED"]))
    with pytest.raises(RuntimeError, match="Decline not verified"):
        run()
    assert not any(key.startswith("shopify-decline-verified:") for key in ledger)
    run()
    assert [call[0] for call in calls] == [seed.DRAFT_CREATE, seed.DRAFT_GET]
    assert calls[0][1]["input"]["lineItems"][0]["originalUnitPriceWithCurrency"]["amount"] == "24.00"
    assert ledger["shopify-decline-verified:dev.myshopify.com:triax-seed-05"]["state"] == "done"
    run()
    assert len(calls) == 2


def test_uncertain_draft_is_not_created_again(monkeypatch):
    ledger = {"shopify-draft:dev.myshopify.com:triax-seed-05": {"state": "pending"}}
    _, calls, run = setup_seed(monkeypatch, iter([]), ledger=ledger)
    with pytest.raises(RuntimeError, match="uncertain"):
        run()
    assert calls == []


def test_missing_checkout_url_cannot_be_verified(monkeypatch):
    ledger, calls, run = setup_seed(monkeypatch, iter([]))
    monkeypatch.setattr(seed, "graphql", lambda *args: {"draftOrderCreate": {"draftOrder": {"id": "draft", "invoiceUrl": None}, "userErrors": []}})
    with pytest.raises(RuntimeError, match="no checkout URL"):
        run()
    assert not any(key.startswith("shopify-decline-verified:") for key in ledger)


def test_preflight_explains_missing_location_scope(monkeypatch):
    monkeypatch.setattr(seed, "request", lambda *args, **kwargs: {"errors": [{
        "path": ["locations"], "extensions": {"code": "ACCESS_DENIED"}}]})
    with pytest.raises(RuntimeError, match="grant read_locations"):
        seed.graphql("dev.myshopify.com", "token", seed.SHOP_QUERY)


def test_protected_data_denial_is_actionable_without_disclosing_response(monkeypatch):
    monkeypatch.setattr(seed, "request", lambda *args, **kwargs: {"errors": [{
        "message": "This app is not approved to access the Order object.",
        "extensions": {"code": "ACCESS_DENIED"}}]})
    with pytest.raises(RuntimeError, match="lacks protected customer data access"):
        seed.graphql("dev.myshopify.com", "token", seed.SEARCH)


def test_deferred_checkout_does_not_record_verification(monkeypatch):
    ledger, calls, _ = setup_seed(monkeypatch, iter([]))
    def begin(key):
        ledger[key] = {"state": "pending"}
    def complete(key, identifier):
        ledger[key] = {"state": "done", "id": identifier}
    result = seed.failed_checkout("dev.myshopify.com", "token", "triax-seed-05", "test@example.com",
                                  {"line_items": [{"name": "Item", "quantity": 1, "price": "24.00"}]},
                                  ledger, begin, complete, defer=True)
    assert result is False
    assert calls[0][0] == seed.DRAFT_CREATE
    assert not any(key.startswith("shopify-decline-verified:") for key in ledger)


@pytest.mark.parametrize("test_flag,expected", [(True, True), (False, False)])
def test_completed_draft_requires_real_bogus_test_failure(monkeypatch, test_flag, expected):
    ledger = {"shopify-draft:dev.myshopify.com:triax-seed-05": {"state": "done", "id": "draft"}}
    monkeypatch.setattr(seed, "graphql", lambda *args: {"draftOrder": {"id": "draft", "status": "COMPLETED",
        "order": {"email": "test@example.com", "transactions": [
            {"kind": "SALE", "status": "FAILURE", "gateway": "bogus", "test": test_flag}]}}})
    def complete(key, identifier):
        ledger[key] = {"state": "done", "id": identifier}
    def run():
        return seed.failed_checkout("dev.myshopify.com", "token", "triax-seed-05", "test@example.com",
                                    {"line_items": []}, ledger, lambda key: None, complete)
    if expected:
        assert run() is True
        assert ledger["shopify-decline-verified:dev.myshopify.com:triax-seed-05"]["state"] == "done"
    else:
        with pytest.raises(RuntimeError, match="no longer open"):
            run()


@pytest.mark.parametrize("event,expected", [
    ({"__typename": "BasicEvent", "action": "payment_failure", "message": "Payment using a Bogus ending in 2 failed"}, True),
    ({"__typename": "BasicEvent", "action": "payment_failure", "message": "Payment using another gateway failed"}, False),
    ({"__typename": "CommentEvent", "action": "payment_failure", "message": "Bogus failed"}, False),
])
def test_open_draft_reconciles_only_bogus_payment_failure(monkeypatch, event, expected):
    ledger = {"shopify-draft:dev.myshopify.com:triax-seed-05": {"state": "done", "id": "draft"}}
    monkeypatch.setattr(seed, "graphql", lambda *args: {"draftOrder": {"id": "draft", "status": "OPEN",
        "email": "test@example.com", "invoiceUrl": "https://example.test/private", "events": {"nodes": [event]}}})
    def complete(key, identifier):
        ledger[key] = {"state": "done", "id": identifier}
    result = seed.failed_checkout("dev.myshopify.com", "token", "triax-seed-05", "test@example.com",
                                  {"line_items": []}, ledger, lambda key: None, complete, defer=True)
    assert result is expected
    assert ("shopify-decline-verified:dev.myshopify.com:triax-seed-05" in ledger) is expected


def test_supplemental_order_keeps_failed_draft_separate_and_is_idempotent(monkeypatch):
    shop = "dev.myshopify.com"
    ledger = {f"shopify:{shop}:triax-seed-{i:02d}": {"state": "done", "id": str(i)}
              for i in range(1, 21) if i not in (5, 15)}
    ledger[f"shopify-draft:{shop}:triax-seed-05"] = {"state": "done", "id": "completed"}
    ledger[f"shopify-draft:{shop}:triax-seed-15"] = {"state": "done", "id": "open"}
    fixture_dir = Path(__file__).parent / "fixtures" / "commerce"
    truth = [{"fixture": "shopify_01.json", "price": "48.00"}]
    created = []
    def graphql(shop, token, query, variables):
        if query == seed.DRAFT_GET:
            return {"draftOrder": {"status": "COMPLETED", "order": {"id": "completed-order"}} if variables["id"] == "completed" else {"status": "OPEN"}}
        if query == seed.ORDERS_GET:
            return {"nodes": [{"id": value} for value in variables["ids"]]}
        if query == seed.SEARCH:
            return {"orders": {"nodes": []}}
        if query == seed.ORDER_GET:
            return {"order": {"id": variables["id"]}}
        assert query == seed.CREATE
        created.append(variables["order"])
        return {"orderCreate": {"order": {"id": "supplement"}, "userErrors": []}}
    def begin(key):
        ledger[key] = {"state": "pending"}
    def complete(key, identifier):
        ledger[key] = {"state": "done", "id": identifier}
    monkeypatch.setattr(seed, "graphql", graphql)
    monkeypatch.setattr(seed.time, "sleep", lambda _: None)
    for _ in range(2):
        seed.ensure_twenty_shopify_orders(shop, "token", truth, fixture_dir, ledger, begin, complete)
    assert len(created) == 1
    assert "triax_seed_supplemental" in created[0]["tags"]
    assert created[0]["transactions"][0]["gateway"] == "Triax imported fixture"
    assert ledger[f"shopify-draft:{shop}:triax-seed-15"]["id"] == "open"


def test_uncertain_supplemental_order_requires_reconciliation(monkeypatch):
    shop = "dev.myshopify.com"
    ledger = {f"shopify:{shop}:triax-seed-21": {"state": "pending"}}
    monkeypatch.setattr(seed, "graphql", lambda shop, token, query, variables: {"orders": {"nodes": []}})
    with pytest.raises(RuntimeError, match="uncertain outcome"):
        seed.ensure_twenty_shopify_orders(shop, "token", [], Path('.'), ledger, lambda key: None, lambda key, value: None)


def test_missing_provider_order_is_not_counted_from_ledger(monkeypatch):
    shop = "dev.myshopify.com"
    ledger = {f"shopify:{shop}:triax-seed-01": {"state": "done", "id": "deleted"}}
    monkeypatch.setattr(seed, "graphql", lambda shop, token, query, variables: {"nodes": [None]})
    with pytest.raises(RuntimeError, match="seed order is missing"):
        seed.ensure_twenty_shopify_orders(shop, "token", [], Path('.'), ledger, lambda key: None, lambda key, value: None)


def test_completed_draft_cannot_double_count_an_existing_order(monkeypatch):
    shop = "dev.myshopify.com"
    ledger = {f"shopify:{shop}:triax-seed-01": {"state": "done", "id": "same"},
              f"shopify-draft:{shop}:triax-seed-05": {"state": "done", "id": "draft"}}
    def graphql(shop, token, query, variables):
        if query == seed.ORDERS_GET:
            return {"nodes": [{"id": "same"}]}
        return {"draftOrder": {"status": "COMPLETED", "order": {"id": "same"}}}
    monkeypatch.setattr(seed, "graphql", graphql)
    with pytest.raises(RuntimeError, match="Duplicate order IDs"):
        seed.ensure_twenty_shopify_orders(shop, "token", [], Path('.'), ledger, lambda key: None, lambda key, value: None)
