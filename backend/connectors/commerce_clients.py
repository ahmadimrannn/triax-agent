"""Read-only provider clients. Responses are raw and must be normalized."""
import re
from urllib.parse import quote
import aiohttp
from connectors.base import ConnectorResponseTooLarge

MAX_RESPONSE = 51200


async def _json(response, *, max_bytes=MAX_RESPONSE):
    if 300 <= response.status < 400:
        raise ValueError("Provider redirect rejected")
    response.raise_for_status()
    data = bytearray()
    async for chunk in response.content.iter_chunked(8192):
        data.extend(chunk)
        if len(data) > max_bytes:
            raise ConnectorResponseTooLarge(len(data))
    import json
    return json.loads(data)


def validate_shop_domain(shop: str) -> str:
    shop = shop.lower().strip()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.myshopify\.com", shop):
        raise ValueError("Invalid Shopify domain")
    return shop


class ShopifyReadClient:
    def __init__(self, shop: str, token: str):
        self.shop = validate_shop_domain(shop)
        self._token = token

    async def _query(self, query: str, variables: dict):
        url = f"https://{self.shop}/admin/api/2026-10/graphql.json"
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.post(url, json={"query": query, "variables": variables},
                                    headers={"X-Shopify-Access-Token": self._token}, allow_redirects=False) as response:
                result = await _json(response)
        if result.get("errors") or not result.get("data"):
            raise ValueError("Shopify query failed")
        return result["data"]

    async def health(self):
        return await self._query("query { shop { id } }", {})

    async def find_customers(self, email: str):
        if not re.fullmatch(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+", email):
            raise ValueError("Invalid customer email")
        return await self._query("query($q: String!) { customers(first: 2, query: $q) { nodes { id defaultEmailAddress { emailAddress } } } }",
                                 {"q": 'email:"' + email + '"'})

    async def orders_for_customer(self, customer_id: str):
        if not re.fullmatch(r"gid://shopify/Customer/[0-9]+", customer_id):
            raise ValueError("Invalid customer identifier")
        query = """query($id: ID!) { currentAppInstallation { accessScopes { handle } } customer(id: $id) { defaultEmailAddress { emailAddress } orders(first: 10, reverse: true) {
          pageInfo { hasNextPage } nodes { id name email createdAt disputes { id } shippingAddress { city province country } displayFinancialStatus displayFulfillmentStatus currencyCode
            promisedDelivery: metafield(namespace: "triax", key: "promised_delivery_date") { value }
            totalPriceSet { shopMoney { amount currencyCode } }
            totalDiscountsSet { shopMoney { amount currencyCode } }
            lineItems(first: 50) { nodes { name quantity originalUnitPriceSet { shopMoney { amount } } } }
            fulfillments { displayStatus estimatedDeliveryAt trackingInfo(first: 10) { number company } fulfillmentLineItems(first: 20) { nodes { quantity lineItem { name originalUnitPriceSet { shopMoney { amount } } } } } }
            transactions(first: 10) { paymentId }
          } } } }"""
        return await self._query(query, {"id": customer_id})



class StripeReadClient:
    ALLOWED_RESOURCES = frozenset({"customers", "charges", "payment_intents", "refunds", "subscriptions", "invoices"})

    def __init__(self, restricted_key: str):
        if not restricted_key.startswith("rk_"):
            raise ValueError("A Stripe restricted key is required")
        self._key = restricted_key

    async def health(self):
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.get("https://api.stripe.com/v1/balance", auth=aiohttp.BasicAuth(self._key, ""), allow_redirects=False) as response:
                return await _json(response)

    async def get(self, resource: str, identifier: str):
        if resource not in self.ALLOWED_RESOURCES or not re.fullmatch(r"[A-Za-z0-9_]+", identifier):
            raise ValueError("Invalid Stripe resource")
        url = f"https://api.stripe.com/v1/{resource}/{quote(identifier, safe='')}"
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.get(url, auth=aiohttp.BasicAuth(self._key, ""), allow_redirects=False) as response:
                return await _json(response)

    async def list_for_customer(self, resource: str, *, customer: str | None = None, email: str | None = None):
        if resource == "customers" and email and not customer:
            params = {"email": email, "limit": 10}
        elif resource == "charges" and customer and re.fullmatch(r"cus_[A-Za-z0-9]+", customer) and not email:
            params = {"customer": customer, "limit": 10}
        else:
            raise ValueError("Invalid customer lookup")
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.get(f"https://api.stripe.com/v1/{resource}", params=params,
                                   auth=aiohttp.BasicAuth(self._key, ""), allow_redirects=False) as response:
                return await _json(response)
