"""Isolated, time-bounded customer context sections.

This module only coordinates fetches. Callers are responsible for tenant and
identity authorization and for filtering provider data before using it in prompts.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Literal

SectionStatus = Literal["ok", "not_found", "unhealthy", "not_connected", "timeout"]


@dataclass(frozen=True)
class ContextSection:
    status: SectionStatus
    fetched_at: datetime
    data: Any = None


@dataclass(frozen=True)
class CustomerContext:
    identity: ContextSection
    orders: ContextSection
    crm: ContextSection


def connector_failure_reason(name: str, error: BaseException) -> str:
    kind = "timeout" if isinstance(error, asyncio.TimeoutError) else "error"
    return f"connector_{kind}:{name}"


async def _fetch_section(fetch: Callable[[], Awaitable[ContextSection]] | None,
                         timeout_seconds: float) -> ContextSection:
    if fetch is None:
        return ContextSection("not_connected", datetime.now(timezone.utc))
    try:
        section = await asyncio.wait_for(fetch(), timeout=timeout_seconds)
        if not isinstance(section, ContextSection) or section.status not in {
            "ok", "not_found", "unhealthy", "not_connected"
        }:
            raise ValueError("Invalid customer context section")
        return section
    except asyncio.TimeoutError:
        return ContextSection("timeout", datetime.now(timezone.utc))
    except Exception:
        return ContextSection("unhealthy", datetime.now(timezone.utc))


async def fetch_customer_context(
    identity: Callable[[], Awaitable[ContextSection]] | None,
    orders: Callable[[], Awaitable[ContextSection]] | None,
    crm: Callable[[], Awaitable[ContextSection]] | None,
    *, timeout_seconds: float = 4.0,
) -> CustomerContext:
    """Fetch each independent section concurrently, failing each one closed."""
    sections = await asyncio.gather(*(
        _fetch_section(fetch, timeout_seconds) for fetch in (identity, orders, crm)
    ))
    return CustomerContext(*sections)
