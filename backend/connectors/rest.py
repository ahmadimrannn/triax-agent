"""Call configured REST endpoints with checked hosts and safe substitutions."""

import asyncio
import base64
import hashlib
import json
import re
import time
import weakref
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
_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
_TOKEN_LOCKS = weakref.WeakKeyDictionary()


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

    def __init__(self, config: dict, credentials: dict, *, max_bytes: int = 51200, cache_namespace: str = ""):
        self.config, self.credentials = config, credentials
        self.max_bytes = int(config.get("max_bytes", max_bytes))
        if not 1 <= self.max_bytes <= 51200:
            raise ValueError("Invalid response size limit")
        self.cache_seconds = int(config.get("cache_seconds", 0))
        if not 0 <= self.cache_seconds <= 300:
            raise ValueError("Invalid cache lifetime")
        self.cache_namespace = cache_namespace
        self._token = None
        self._token_expiry = 0.0
        self._token_lock = asyncio.Lock()
        if "{{" in config["base_url"] or "}}" in config["base_url"]:
            raise ValueError("Placeholders are not allowed in the base URL")
        base = urlsplit(config["base_url"])
        self._registered_origin = (base.scheme.lower(), base.hostname, base.port or (443 if base.scheme.lower() == "https" else 80))
        check_url(config["base_url"])
        if base.query or base.fragment or base.path not in {"", "/"}:
            raise ValueError("Base URL must be an origin")
        auth = config.get("auth", {})
        if auth.get("type", "none") not in {"none", "bearer", "api_key", "basic", "oauth_client_credentials"}:
            raise ValueError("Unknown authentication type")
        if auth.get("type") == "api_key" and not re.fullmatch(r"[A-Za-z0-9-]+", auth.get("header", "")):
            raise ValueError("Invalid API key header")
        if auth.get("type") == "oauth_client_credentials":
            token_url = auth.get("token_url", "")
            if "{{" in token_url or "}}" in token_url:
                raise ValueError("Placeholders are not allowed in the token URL")
            check_url(token_url)
        endpoint = config["endpoint"]
        method = endpoint.get("method", "GET").upper()
        if method not in {"GET", "POST"}:
            raise ValueError("Unsupported endpoint method")
        self.scope = "write" if method == "POST" else "read"
        if self.scope == "write":
            self.max_attempts = 1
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

    def sensitive_values(self) -> tuple[bytes, ...]:
        """Keep cached OAuth tokens out of connector output."""
        return (self._token.encode(),) if self._token else ()

    async def _request(self, url: str, method: str, headers: dict, body: Any = None) -> Any:
        check_url(url)
        parts = urlsplit(url)
        if (parts.scheme.lower(), parts.hostname, parts.port or (443 if parts.scheme.lower() == "https" else 80)) != self._registered_origin:
            raise ValueError("Connector host is not registered")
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
                        raise ConnectorResponseTooLarge(len(data))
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
            cache_key = ""
            if self.cache_namespace:
                material = json.dumps([self.cache_namespace, auth.get("token_url"), self.credentials.get("client_id"), self.credentials.get("client_secret")], separators=(",", ":"))
                cache_key = hashlib.sha256(material.encode()).hexdigest()
            loop = asyncio.get_running_loop()
            lock = _TOKEN_LOCKS.setdefault(loop, asyncio.Lock()) if cache_key else self._token_lock
            async with lock:
                if cache_key and cache_key in _TOKEN_CACHE:
                    self._token, self._token_expiry = _TOKEN_CACHE[cache_key]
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
                            raw = bytearray()
                            async for chunk in response.content.iter_chunked(8192):
                                raw.extend(chunk)
                                if len(raw) > self.max_bytes:
                                    raise ValueError("Token response too large")
                            token = json.loads(raw)
                    self._token = token["access_token"]
                    if not isinstance(self._token, str) or not self._token:
                        raise ValueError("Invalid token response")
                    self._token_expiry = time.monotonic() + max(0, min(int(token.get("expires_in", 0)) - 30, 86400))
                    if cache_key and self._token_expiry > time.monotonic():
                        if len(_TOKEN_CACHE) >= 1000:
                            _TOKEN_CACHE.clear()
                        _TOKEN_CACHE[cache_key] = (self._token, self._token_expiry)
                return {"Authorization": "Bearer " + self._token}
        raise ValueError("Unknown authentication type")

    async def execute(self, identity: dict[str, str]) -> dict:
        endpoint = self.config["endpoint"]
        path = render_template(endpoint["path"], identity, url=True)
        body = render_template(endpoint.get("body"), identity)
        response = await self._request(self.config["base_url"].rstrip("/") + path,
                                       endpoint.get("method", "GET").upper(), await self._headers(), body)
        return {name: _path_value(response, mapping["path"]) for name, mapping in self.config["mapping"].items()}
