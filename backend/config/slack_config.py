"""Slack configuration, validation, and token helpers (D3, section 3 of the Slack spec)."""

import os
from dataclasses import dataclass, field

from cryptography.fernet import Fernet
from dotenv import load_dotenv

load_dotenv()

# Bot scopes locked in D13, in the order Slack expects them.
SLACK_BOT_SCOPES = [
    "channels:history",
    "channels:read",
    "groups:history",
    "groups:read",
    "chat:write",
    "users:read",
    "users:read.email",
]

REQUIRED_SLACK_ENV_VARS = [
    "SLACK_CLIENT_ID",
    "SLACK_CLIENT_SECRET",
    "SLACK_SIGNING_SECRET",
    "SLACK_STATE_SECRET",
    "SLACK_TOKEN_ENCRYPTION_KEY",
    "PUBLIC_BASE_URL",
    "DASHBOARD_URL",
]


def slack_enabled() -> bool:
    """Return True when the SLACK_ENABLED flag is on."""
    return (os.getenv("SLACK_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"})


def slack_socket_mode_enabled() -> bool:
    """Return True when Socket Mode delivery is requested."""
    return (os.getenv("SLACK_SOCKET_MODE", "").strip().lower() in {"1", "true", "yes", "on"})


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


@dataclass(frozen=True)
class SlackSettings:
    enabled: bool
    socket_mode: bool
    app_token: str = field(repr=False)
    client_id: str
    client_secret: str = field(repr=False)
    signing_secret: str = field(repr=False)
    state_secret: str = field(repr=False)
    token_encryption_key: str = field(repr=False)
    public_base_url: str
    dashboard_url: str

    @property
    def redirect_uri(self) -> str:
        return f"{self.public_base_url}/integrations/slack/callback"

    @property
    def authorize_scope(self) -> str:
        return ",".join(SLACK_BOT_SCOPES)


def get_slack_settings() -> SlackSettings:
    """Read and validate all Slack settings. Raises RuntimeError with a clear message if incomplete."""
    enabled = slack_enabled()
    socket_mode = slack_socket_mode_enabled()
    values = {name: _env(name) for name in REQUIRED_SLACK_ENV_VARS}
    app_token = _env("SLACK_APP_TOKEN")
    if enabled:
        missing = [name for name, value in values.items() if not value]
        if socket_mode and not app_token:
            missing.append("SLACK_APP_TOKEN")
        if missing:
            raise RuntimeError(
                "Slack is enabled (SLACK_ENABLED=true) but missing required env vars: "
                + ", ".join(missing)
            )
        try:
            Fernet(values["SLACK_TOKEN_ENCRYPTION_KEY"].encode("utf-8"))
        except Exception as exc:
            raise RuntimeError(
                "SLACK_TOKEN_ENCRYPTION_KEY must be a valid Fernet key. "
                "Generate one with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
            ) from exc

    return SlackSettings(
        enabled=enabled,
        socket_mode=socket_mode and enabled,
        app_token=app_token,
        client_id=values["SLACK_CLIENT_ID"],
        client_secret=values["SLACK_CLIENT_SECRET"],
        signing_secret=values["SLACK_SIGNING_SECRET"],
        state_secret=values["SLACK_STATE_SECRET"],
        token_encryption_key=values["SLACK_TOKEN_ENCRYPTION_KEY"],
        public_base_url=values["PUBLIC_BASE_URL"].rstrip("/"),
        dashboard_url=values["DASHBOARD_URL"].rstrip("/"),
    )


def validate_slack_config() -> None:
    """Startup check: refuse to boot when Slack is enabled and required env vars are missing."""
    get_slack_settings()


def get_slack_token_fernet() -> Fernet:
    """Return the Fernet instance backed by SLACK_TOKEN_ENCRYPTION_KEY."""
    key = _env("SLACK_TOKEN_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("SLACK_TOKEN_ENCRYPTION_KEY is not configured.")
    try:
        return Fernet(key.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError("SLACK_TOKEN_ENCRYPTION_KEY must be a valid Fernet key.") from exc


def get_public_base_url() -> str:
    return _env("PUBLIC_BASE_URL").rstrip("/")


def get_dashboard_url() -> str:
    return _env("DASHBOARD_URL").rstrip("/")


def get_dashboard_root() -> str:
    """Accept the existing Slack dashboard URL or a frontend origin."""
    return get_dashboard_url().removesuffix("/dashboard")


def get_signing_secret() -> str:
    return _env("SLACK_SIGNING_SECRET")
