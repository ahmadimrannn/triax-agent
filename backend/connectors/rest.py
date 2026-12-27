"""Call configured REST endpoints with checked hosts and safe substitutions."""

import asyncio
import base64
import json
import re
import time
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp
from pydantic import BaseModel, create_model
from yarl import URL

from connectors.base import Connector, ConnectorResponseTooLarge
from connectors.network import CheckedResolver, check_url

_PLACEHOLDER = re.compile(r"{{\s*customer\.([a-z_]+)\s*}}")
_ANY_PLACEHOLDER = re.compile(r"{{.*?}}")
_IDENTITY_FIELDS = {"email", "phone", "slack_id", "external_id"}
_TYPES = {"string": str, "integer": int, "number": float, "boolean": bool}


def validate_template(value: Any) -> None:
    """Allow only known customer placeholders in strings and JSON values."""
    if isinstance(value, str):
        for placeholder in _ANY_PLACEHOLDER.findall(value):
            match = _PLACEHOLDER.fullmatch(placeholder)
            if not match or match.group(1) not in _IDENTITY_FIELDS:
                raise ValueError("Unknown identity placeholder")
        if "{{" in _ANY_PLACEHOLDER.sub("", value) or "}}" in _ANY_PLACEHOLDER.sub("", value):
            raise ValueError("Malformed identity placeholder")
    elif isinstance(value, list):
        for item in value:
            validate_template(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or "{{" in key or "}}" in key:
                raise ValueError("Placeholders cannot change JSON keys")
            validate_template(item)


def render_template(value: Any, identity: dict[str, str], *, url: bool = False) -> Any:
    """Insert identity values without changing URL or JSON structure."""
    if isinstance(value, str):
        def replace(match):
            result = identity.get(match.group(1))
            if not isinstance(result, str) or not result:
                raise ValueError("Required identity field is missing")
            return quote(result, safe="").replace(".", "%2E") if url else result
        return _PLACEHOLDER.sub(replace, value)
    if isinstance(value, list):
        return [render_template(item, identity, url=url) for item in value]
    if isinstance(value, dict):
        return {key: render_template(item, identity, url=url) for key, item in value.items()}
    return value


def _path_value(data: Any, path: str) -> Any:
    if not re.fullmatch(r"\$(?:\.[A-Za-z_][A-Za-z0-9_]*|\[\d+\])*", path):
        raise ValueError("Invalid JSON path")
    for key, index in re.findall(r"\.([A-Za-z_][A-Za-z0-9_]*)|\[(\d+)\]", path):
        data = data[key] if key else data[int(index)]
    return data


class RestConnector(Connector):
    """Execute one named read endpoint with a typed response mapping."""

    name = "rest"
    auth_type = "configured"
    scope = "read"
    output_schema = BaseModel

    def __init__(self, config: dict, credentials: dict, *, max_bytes: int = 51200):
        self.config, self.credentials, self.max_bytes = config, credentials, max_bytes
        self._token = None
        self._token_expiry = 0.0
        self._token_lock = asyncio.Lock()
        base = urlsplit(config["base_url"])
        check_url(config["base_url"])
        if base.query or base.fragment or base.path not in {"", "/"}:
            raise ValueError("Base URL must be an origin")
        endpoint = config["endpoint"]
        if endpoint.get("method", "GET").upper() != "GET":
            raise ValueError("Only GET is allowed until write actions have an executor")
        path = endpoint["path"]
        if not path.startswith("/") or path.startswith("//") or "#" in path:
            raise ValueError("Endpoint path must be relative to the origin")
        validate_template(path)
        validate_template(endpoint.get("body"))
        fields = {}
        for name, mapping in config["mapping"].items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or mapping.get("type") not in _TYPES:
                raise ValueError("Invalid mapped field")
            if not re.fullmatch(r"\$(?:\.[A-Za-z_][A-Za-z0-9_]*|\[\d+\])*", mapping.get("path", "")):
                raise ValueError("Invalid JSON path")
            fields[name] = (_TYPES[mapping["type"]], ...)
        self.output_schema = create_model("RestOutput", **fields)
        templates = json.dumps([path, endpoint.get("body")])
        self.required_identity_fields = tuple(sorted(set(_PLACEHOLDER.findall(templates))))

    async def _request(self, url: str, method: str, headers: dict, body: Any = None) -> Any:
        check_url(url)
        connector = aiohttp.TCPConnector(resolver=CheckedResolver(), use_dns_cache=False)
        async with aiohttp.ClientSession(connector=connector, trust_env=False) as session:
            async with session.request(method, URL(url, encoded=True), headers=headers, json=body, allow_redirects=False) as response:
                if 300 <= response.status < 400:
                    raise ValueError("Connector redirects are disabled")
                response.raise_for_status()
                data = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    data.extend(chunk)
                    if len(data) > self.max_bytes:
                        raise ConnectorResponseTooLarge("Connector response too large")
                return json.loads(data)

    async def _headers(self) -> dict[str, str]:
        auth = self.config.get("auth", {})
        kind = auth.get("type", "none")
        if kind == "none":
            return {}
        if kind == "bearer":
            return {"Authorization": "Bearer " + self.credentials["token"]}
        if kind == "api_key":
            name = auth["header"]
            if not re.fullmatch(r"[A-Za-z0-9-]+", name):
                raise ValueError("Invalid API key header")
            return {name: self.credentials["api_key"]}
        if kind == "basic":
            raw = f"{self.credentials['username']}:{self.credentials['password']}".encode()
            return {"Authorization": "Basic " + base64.b64encode(raw).decode()}
        if kind == "oauth_client_credentials":
            async with self._token_lock:
                if not self._token or time.monotonic() >= self._token_expiry:
                    # OAuth token endpoints normally require form encoding, so use a dedicated request.
                    url = auth["token_url"]
                    check_url(url)
                    connector = aiohttp.TCPConnector(resolver=CheckedResolver(), use_dns_cache=False)
                    async with aiohttp.ClientSession(connector=connector, trust_env=False) as session:
                        async with session.post(url, data={"grant_type": "client_credentials", "client_id": self.credentials["client_id"], "client_secret": self.credentials["client_secret"]}, allow_redirects=False) as response:
                            if 300 <= response.status < 400:
                                raise ValueError("Connector redirects are disabled")
                            response.raise_for_status()
                            raw = await response.content.read(self.max_bytes + 1)
                            if len(raw) > self.max_bytes:
                                raise ValueError("Token response too large")
                            token = json.loads(raw)
                    self._token = token["access_token"]
                    self._token_expiry = time.monotonic() + max(0, min(int(token.get("expires_in", 0)) - 30, 86400))
                return {"Authorization": "Bearer " + self._token}
        raise ValueError("Unknown authentication type")

    async def execute(self, identity: dict[str, str]) -> dict:
        endpoint = self.config["endpoint"]
        path = render_template(endpoint["path"], identity, url=True)
        body = render_template(endpoint.get("body"), identity)
        response = await self._request(self.config["base_url"].rstrip("/") + path,
                                       endpoint.get("method", "GET").upper(), await self._headers(), body)
        return {name: _path_value(response, mapping["path"]) for name, mapping in self.config["mapping"].items()}
