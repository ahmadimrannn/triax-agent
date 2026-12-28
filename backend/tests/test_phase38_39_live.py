"""Sandbox-only integration smoke checks, deselected by default."""
import os
import pytest
from connectors.commerce_clients import ShopifyReadClient, StripeReadClient
from connectors.hubspot_clients import HubSpotReadClient

pytestmark = [pytest.mark.live, pytest.mark.asyncio]


async def test_shopify_dev_store_smoke():
    result = await ShopifyReadClient(os.environ["LIVE_SHOPIFY_DEV_SHOP"], os.environ["LIVE_SHOPIFY_DEV_TOKEN"]).health()
    assert result.get("shop", {}).get("id")


async def test_stripe_test_mode_smoke():
    key = os.environ["LIVE_STRIPE_TEST_RESTRICTED_KEY"]
    assert key.startswith("rk_test_")
    result = await StripeReadClient(key).list_for_customer("customers", email=os.environ["LIVE_SCENARIO_EMAIL"])
    assert isinstance(result.get("data"), list)


async def test_hubspot_test_portal_smoke():
    result = await HubSpotReadClient(os.environ["LIVE_HUBSPOT_TEST_TOKEN"]).search_by_email(os.environ["LIVE_SCENARIO_EMAIL"], ["email"])
    assert isinstance(result.get("results"), list)
