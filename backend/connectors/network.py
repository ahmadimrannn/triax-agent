"""Resolve outbound connector hosts and reject unsafe network addresses."""

import asyncio
import ipaddress
import os
import re
import socket
from urllib.parse import urlsplit

from aiohttp.abc import AbstractResolver


def _private_hosts_allowed() -> bool:
    enabled = os.getenv("TRIAX_ALLOW_PRIVATE_CONNECTOR_HOSTS", "").lower() in {"1", "true", "yes"}
    environment = (os.getenv("ENVIRONMENT") or os.getenv("ENV") or os.getenv("APP_ENV") or "").strip().lower()
    if enabled and environment in {"prod", "production"}:
        raise RuntimeError("Private connector hosts cannot be enabled in production")
    return enabled


def allow_insecure_sql() -> bool:
    """Allow local demo SQL without TLS only when explicitly enabled."""
    enabled = os.getenv("TRIAX_ALLOW_INSECURE_CONNECTOR_SQL", "").lower() in {"1", "true", "yes"}
    environment = (os.getenv("ENVIRONMENT") or os.getenv("ENV") or os.getenv("APP_ENV") or "").strip().lower()
    if enabled and environment in {"prod", "production"}:
        raise RuntimeError("Insecure connector SQL cannot be enabled in production")
    return enabled


def check_address(value: str) -> None:
    """Reject nonpublic addresses, including mapped IPv6 and shared space."""
    address = ipaddress.ip_address(value.split("%", 1)[0])
    if getattr(address, "ipv4_mapped", None):
        raise ValueError("Mapped IPv6 addresses are not allowed")
    if not _private_hosts_allowed() and (not address.is_global or address in ipaddress.ip_network("100.64.0.0/10")):
        raise ValueError("Nonpublic connector address")
    if address.is_unspecified or address.is_multicast:
        raise ValueError("Invalid connector address")


def check_url(url: str) -> tuple[str, int]:
    """Reject unsafe schemes, credentials, and ambiguous host names."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None or parts.password is not None:
        raise ValueError("Invalid connector URL")
    host = parts.hostname.lower().rstrip(".")
    if host in {"metadata.google.internal", "metadata", "instance-data", "instance-data.ec2.internal"}:
        raise ValueError("Metadata host is not allowed")
    if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", host):
        try:
            address = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError("Ambiguous numeric host") from exc
        check_address(str(address))
    else:
        try:
            check_address(str(ipaddress.ip_address(host)))
        except ValueError as exc:
            try:
                ipaddress.ip_address(host)
            except ValueError:
                if ":" in host or "%" in host:
                    raise ValueError("Invalid host") from exc
            else:
                raise
    return host, parts.port or (443 if parts.scheme == "https" else 80)


class CheckedResolver(AbstractResolver):
    """Return only checked addresses to the actual HTTP connection."""

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_UNSPEC) -> list[dict]:
        records = await asyncio.get_running_loop().getaddrinfo(host, port, family=family, type=socket.SOCK_STREAM)
        if not records:
            raise ValueError("Connector host has no addresses")
        answers = []
        for resolved_family, _, proto, _, sockaddr in records:
            check_address(sockaddr[0])
            answers.append({"hostname": host, "host": sockaddr[0], "port": port,
                            "family": resolved_family, "proto": proto, "flags": 0})
        return answers

    async def close(self) -> None:
        """Release resolver resources."""
