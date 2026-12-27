"""Keep connector implementations in one registry."""

from connectors.base import Connector

CONNECTORS: dict[str, type[Connector]] = {}


def register_connector(connector: type[Connector]) -> None:
    """Register a named connector once."""
    if not issubclass(connector, Connector) or not connector.name:
        raise ValueError("A named connector is required")
    if connector.name in CONNECTORS:
        raise ValueError("Connector already registered")
    CONNECTORS[connector.name] = connector


def get_connector(name: str) -> type[Connector]:
    """Find a connector by its registered name."""
    return CONNECTORS[name]
