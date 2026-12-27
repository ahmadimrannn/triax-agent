"""Slack Web API client: the only module that talks to Slack and decrypts Slack tokens."""

import logging
from typing import Any
from uuid import UUID

import httpx
from psycopg.types.json import Json

from config.slack_config import get_slack_token_fernet
from tools import db_pool

logger = logging.getLogger(__name__)

SLACK_API_BASE = "https://slack.com/api"
DEFAULT_TIMEOUT = 5.0
OPEN_MODAL_TIMEOUT = 2.0

REAUTH_ERRORS = {"invalid_auth", "token_revoked", "account_inactive", "not_authed"}
CHANNEL_ERRORS = {"not_in_channel", "channel_not_found"}

CHANNEL_ERROR_MESSAGES = {
    "not_in_channel": "Triax is not in that channel. Invite the bot with /invite @Triax and try again.",
    "channel_not_found": "The Slack channel was not found. Check the channel id and try again.",
}


class SlackApiError(Exception):
    """Base error for a Slack Web API call that returned ok=false or an HTTP error."""

    def __init__(self, error: str, message: str | None = None):
        self.error = error
        super().__init__(message or error)


class SlackRateLimited(SlackApiError):
    """Slack returned HTTP 429; retry_after is seconds from the Retry-After header."""

    def __init__(self, retry_after: int):
        self.retry_after = max(1, int(retry_after))
        super().__init__("ratelimited", f"Slack rate limited; retry after {self.retry_after}s")


class SlackNeedsReauth(SlackApiError):
    """The bot token is invalid/revoked and the integration was marked needs_reauth."""


class SlackChannelError(SlackApiError):
    """The bot cannot post in the configured channel (not_in_channel / channel_not_found)."""


def encrypt_slack_token(token: str) -> str:
    """Encrypt a Slack bot token using SLACK_TOKEN_ENCRYPTION_KEY (Fernet)."""
    return get_slack_token_fernet().encrypt(token.encode("utf-8")).decode("ascii")


def decrypt_slack_token(encrypted_token: str) -> str:
    """Decrypt a Slack bot token. Only this module calls it."""
    return get_slack_token_fernet().decrypt(encrypted_token.encode("ascii")).decode("utf-8")


class SlackClient:
    """Async Slack Web API wrapper. Tests inject an httpx.MockTransport."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, base_url: str = SLACK_API_BASE):
        self._transport = transport
        self._base_url = base_url.rstrip("/")

    def _http(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self._transport, timeout=timeout)

    async def _load_token(self, integration_id: UUID) -> tuple[str, UUID]:
        row = await db_pool.fetch_one(
            """
            SELECT tenant_id, status, access_token_encrypted
            FROM integrations
            WHERE id = %s AND provider = 'slack'
            """,
            (integration_id,),
        )
        if not row or not row.get("access_token_encrypted"):
            raise SlackApiError("integration_not_connected", "Slack integration is not connected or has no token.")
        return decrypt_slack_token(row["access_token_encrypted"]), row["tenant_id"]

    async def _mark_needs_reauth(self, integration_id: UUID, tenant_id: UUID, error: str) -> None:
        await db_pool.execute(
            """
            UPDATE integrations
            SET status = 'needs_reauth',
                last_error = %s,
                updated_at = now()
            WHERE id = %s AND tenant_id = %s AND provider = 'slack'
            """,
            (f"Slack token error: {error}", integration_id, tenant_id),
        )

    async def _mark_channel_error(self, integration_id: UUID, tenant_id: UUID, error: str) -> None:
        await db_pool.execute(
            """
            UPDATE integrations
            SET last_error = %s,
                updated_at = now()
            WHERE id = %s AND tenant_id = %s AND provider = 'slack'
            """,
            (CHANNEL_ERROR_MESSAGES.get(error, error), integration_id, tenant_id),
        )

    async def _request(
        self,
        api_method: str,
        *,
        token: str | None = None,
        integration_id: UUID | None = None,
        tenant_id: UUID | None = None,
        json_body: dict[str, Any] | None = None,
        form_data: dict[str, Any] | None = None,
        query_params: dict[str, Any] | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> dict[str, Any]:
        headers: dict[str, str] = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        url = f"{self._base_url}/{api_method}"

        async with self._http(timeout) as client:
            if query_params is not None:
                resp = await client.get(url, headers=headers, params=query_params)
            elif form_data is not None:
                resp = await client.post(url, headers=headers, data=form_data)
            else:
                resp = await client.post(url, headers=headers, json=json_body or {})

        if resp.status_code == 429:
            raw_retry = resp.headers.get("Retry-After", "1")
            try:
                retry_after = int(float(raw_retry))
            except (TypeError, ValueError):
                retry_after = 1
            raise SlackRateLimited(retry_after)

        if resp.status_code >= 500:
            raise SlackApiError(f"http_{resp.status_code}", f"Slack API HTTP {resp.status_code}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise SlackApiError("invalid_json", "Slack API returned a non-JSON response.") from exc

        if not data.get("ok"):
            error = str(data.get("error") or "unknown_error")
            if error in REAUTH_ERRORS and integration_id and tenant_id:
                await self._mark_needs_reauth(integration_id, tenant_id, error)
                raise SlackNeedsReauth(error)
            if error in CHANNEL_ERRORS and integration_id and tenant_id:
                await self._mark_channel_error(integration_id, tenant_id, error)
                raise SlackChannelError(error, CHANNEL_ERROR_MESSAGES.get(error, error))
            raise SlackApiError(error)
        return data

    async def oauth_exchange(
        self,
        code: str,
        redirect_uri: str,
        client_id: str,
        client_secret: str,
    ) -> dict[str, Any]:
        """Exchange an OAuth authorization code for a bot token."""
        return await self._request(
            "oauth.v2.access",
            form_data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": redirect_uri,
            },
        )

    async def apps_connections_open(self, app_token: str) -> str:
        """Open a Socket Mode WebSocket URL using the app-level token (xapp-...)."""
        data = await self._request(
            "apps.connections.open",
            token=app_token,
            form_data={},
            timeout=DEFAULT_TIMEOUT,
        )
        url = str(data.get("url") or "")
        if not url:
            raise SlackApiError("no_socket_url", "Slack did not return a Socket Mode WebSocket URL.")
        return url

    async def post_response_url(self, response_url: str, payload: dict[str, Any]) -> None:
        """Send an interaction response (e.g. an ephemeral refusal) to Slack's response_url."""
        async with self._http(DEFAULT_TIMEOUT) as client:
            resp = await client.post(response_url, json=payload)
            if resp.status_code >= 400:
                raise SlackApiError(
                    f"http_{resp.status_code}",
                    f"Slack response_url HTTP {resp.status_code}",
                )

    async def _clear_last_error(self, integration_id: UUID, tenant_id: UUID) -> None:
        await db_pool.execute(
            """
            UPDATE integrations
            SET last_error = NULL,
                updated_at = now()
            WHERE id = %s AND tenant_id = %s AND provider = 'slack' AND last_error IS NOT NULL
            """,
            (integration_id, tenant_id),
        )

    async def _token_call(
        self,
        api_method: str,
        integration_id: UUID,
        *,
        json_body: dict[str, Any] | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> dict[str, Any]:
        token, tenant_id = await self._load_token(integration_id)
        data = await self._request(
            api_method,
            token=token,
            integration_id=integration_id,
            tenant_id=tenant_id,
            json_body=json_body,
            timeout=timeout,
        )
        if api_method != "auth.revoke":
            await self._clear_last_error(integration_id, tenant_id)
        return data

    async def granted_scopes(self, integration_id: UUID) -> list[str] | None:
        """Read the token's current scopes from Slack."""
        token, _ = await self._load_token(integration_id)
        async with self._http(DEFAULT_TIMEOUT) as client:
            response = await client.post(f"{self._base_url}/auth.test", headers={"Authorization": f"Bearer {token}"})
        response.raise_for_status()
        data = response.json()
        if not data.get("ok"):
            raise SlackApiError(str(data.get("error") or "unknown_error"))
        raw = response.headers.get("x-oauth-scopes")
        if raw is None:
            return None
        return sorted({scope.strip() for scope in raw.split(",") if scope.strip()})

    async def post_message(
        self,
        integration_id: UUID,
        channel: str,
        text: str,
        blocks: list[dict[str, Any]] | None = None,
        thread_ts: str | None = None,
    ) -> str:
        payload: dict[str, Any] = {"channel": channel, "text": text}
        if blocks is not None:
            payload["blocks"] = blocks
        if thread_ts:
            payload["thread_ts"] = thread_ts
        data = await self._token_call("chat.postMessage", integration_id, json_body=payload)
        return str(data.get("ts") or "")

    async def thread_replies(self, integration_id: UUID, channel: str, thread_ts: str, oldest: str, latest=None):
        token, tenant_id = await self._load_token(integration_id)
        params = {"channel": channel, "ts": thread_ts, "oldest": oldest, "limit": 15, "inclusive": "true"}
        if latest:
            params["latest"] = latest
        return await self._request(
            "conversations.replies", token=token, integration_id=integration_id,
            tenant_id=tenant_id, query_params=params,
        )

    async def update_message(
        self,
        integration_id: UUID,
        channel: str,
        message_ts: str,
        text: str,
        blocks: list[dict[str, Any]] | None = None,
    ) -> None:
        payload: dict[str, Any] = {"channel": channel, "ts": message_ts, "text": text}
        if blocks is not None:
            payload["blocks"] = blocks
        await self._token_call("chat.update", integration_id, json_body=payload)

    async def open_modal(self, integration_id: UUID, trigger_id: str, view: dict[str, Any]) -> None:
        await self._token_call(
            "views.open",
            integration_id,
            json_body={"trigger_id": trigger_id, "view": view},
            timeout=OPEN_MODAL_TIMEOUT,
        )

    async def auth_revoke(self, integration_id: UUID) -> None:
        await self._token_call("auth.revoke", integration_id)

    async def users_info(self, integration_id: UUID, user_id: str) -> dict[str, Any]:
        token, tenant_id = await self._load_token(integration_id)
        data = await self._request(
            "users.info",
            token=token,
            integration_id=integration_id,
            tenant_id=tenant_id,
            form_data={"user": user_id},
            timeout=DEFAULT_TIMEOUT,
        )
        return data.get("user") or {}

    async def conversations_info(self, integration_id: UUID, channel_id: str) -> dict[str, Any]:
        token, tenant_id = await self._load_token(integration_id)
        data = await self._request(
            "conversations.info",
            token=token,
            integration_id=integration_id,
            tenant_id=tenant_id,
            form_data={"channel": channel_id},
            timeout=DEFAULT_TIMEOUT,
        )
        return data.get("channel") or {}


_default_client = SlackClient()


def get_slack_client() -> SlackClient:
    """Return the shared Slack client. Tests monkeypatch this to return a client with a fake transport."""
    return _default_client
