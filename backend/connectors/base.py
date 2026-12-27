"""Define the shared contract for customer data connectors."""

from abc import ABC, abstractmethod
from typing import ClassVar, Literal

from pydantic import BaseModel


class ConnectorResponseTooLarge(Exception):
    """Report an oversized response without exposing its contents."""

    def __init__(self, response_bytes: int):
        super().__init__("Connector response too large")
        self.response_bytes = response_bytes


class Connector(ABC):
    """Describe one connector and its execution limits."""

    name: ClassVar[str]
    auth_type: ClassVar[str]
    scope: ClassVar[Literal["read", "write"]]
    required_identity_fields: ClassVar[tuple[str, ...]] = ()
    output_schema: ClassVar[type[BaseModel]]
    timeout_seconds: ClassVar[float] = 10.0
    max_attempts: ClassVar[int] = 2
    cache_seconds: ClassVar[int] = 0
    max_bytes: ClassVar[int] = 51200

    def sensitive_values(self) -> tuple[bytes, ...]:
        """Report runtime tokens that must never appear in connector output."""
        return ()

    @abstractmethod
    async def execute(self, identity: dict[str, str]) -> dict:
        """Call the remote system with a resolved identity."""

