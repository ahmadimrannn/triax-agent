"""HubSpot clients keep lookup separate from the only permitted write."""
import aiohttp
from connectors.commerce_clients import _json


class HubSpotReadClient:
    def __init__(self, access_token: str):
        self._token = access_token

    async def contact_by_email(self, email: str, properties: list[str]):
        body = {"filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}],
                "properties": properties, "limit": 2}
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.post("https://api.hubapi.com/crm/v3/objects/contacts/search", json=body,
                                    headers={"Authorization": "Bearer " + self._token}, allow_redirects=False) as response:
                result = await _json(response)
        contacts = result.get("results", [])
        if len(contacts) != 1 or result.get("total", len(contacts)) != 1:
            return None
        return contacts[0]


class HubSpotNoteClient:
    def __init__(self, access_token: str):
        self._token = access_token

    async def create_note(self, contact_id: str, note: str, timestamp: str):
        body = {"properties": {"hs_note_body": note, "hs_timestamp": timestamp},
                "associations": [{"to": {"id": contact_id}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 202}]}]}
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.post("https://api.hubapi.com/crm/v3/objects/notes", json=body,
                                    headers={"Authorization": "Bearer " + self._token}, allow_redirects=False) as response:
                return await _json(response)
