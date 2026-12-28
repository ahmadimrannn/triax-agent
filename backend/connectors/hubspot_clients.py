"""HubSpot clients keep lookup separate from the only permitted write."""
import aiohttp
import re
from connectors.commerce_clients import _json


class HubSpotReadClient:
    def __init__(self, access_token: str):
        self._token = access_token

    async def contact_properties(self):
        # HubSpot returns the whole property schema in one response, rather than
        # paginating it; normal portals can exceed the general 50 KiB cap.
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.get("https://api.hubapi.com/crm/v3/properties/contacts",
                                   headers={"Authorization": "Bearer " + self._token}, allow_redirects=False) as response:
                return await _json(response, max_bytes=2 * 1024 * 1024)

    async def search_by_email(self, email: str, properties: list[str]):
        body = {"filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}],
                "properties": properties, "limit": 2}
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.post("https://api.hubapi.com/crm/v3/objects/contacts/search", json=body,
                                    headers={"Authorization": "Bearer " + self._token}, allow_redirects=False) as response:
                result = await _json(response)
        return result


    async def _get(self, path: str):
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.get("https://api.hubapi.com" + path,
                                   headers={"Authorization": "Bearer " + self._token}, allow_redirects=False) as response:
                return await _json(response)

    async def primary_company(self, contact_id: str):
        if not re.fullmatch(r"[0-9]+", contact_id):
            raise ValueError("Invalid contact")
        links = await self._get(f"/crm/v4/objects/contacts/{contact_id}/associations/companies?limit=100")
        primary = [x for x in links.get("results", []) if any(t.get("typeId") == 1 for t in x.get("associationTypes", []))]
        if len(primary) != 1 or links.get("paging"):
            return None
        company_id = str(primary[0].get("toObjectId", ""))
        if not re.fullmatch(r"[0-9]+", company_id):
            raise ValueError("Invalid company")
        return await self._get(f"/crm/v3/objects/companies/{company_id}?properties=name")

    async def owner(self, owner_id: str):
        if not re.fullmatch(r"[0-9]+", owner_id):
            raise ValueError("Invalid owner")
        return await self._get(f"/crm/v3/owners/{owner_id}")

    async def deals(self, contact_id: str, *, closed_won: bool):
        if not re.fullmatch(r"[0-9]+", contact_id):
            raise ValueError("Invalid contact")
        filters = [{"propertyName": "associations.contact", "operator": "EQ", "value": contact_id}]
        filters.append({"propertyName": "hs_is_closed_won" if closed_won else "hs_is_closed", "operator": "EQ", "value": "true" if closed_won else "false"})
        body = {"filterGroups": [{"filters": filters}], "properties": ["dealname", "amount", "dealstage", "createdate", "deal_currency_code"],
                "sorts": [{"propertyName": "createdate", "direction": "DESCENDING"}], "limit": 100 if closed_won else 5}
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.post("https://api.hubapi.com/crm/v3/objects/deals/search", json=body,
                                    headers={"Authorization": "Bearer " + self._token}, allow_redirects=False) as response:
                return await _json(response)


class HubSpotNoteClient:
    def __init__(self, access_token: str):
        self._token = access_token

    async def create_note(self, contact_id: str, note: str, timestamp: str):
        body = {"properties": {"hs_note_body": note, "hs_timestamp": timestamp},
                "associations": [{"to": {"id": contact_id}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 202}]}]}
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.post("https://api.hubapi.com/crm/v3/objects/notes", json=body,
                                    headers={"Authorization": "Bearer " + self._token}, allow_redirects=False) as response:
                return await _json(response)
