# Adding a New Channel Integration

Every inbound/outbound channel in Triax Agent implements the same `ChannelAdapter` protocol so the core LangGraph pipeline (`triage`, `retrieval`, `draft`, `confidence_gate`, `auto_send`, `human_review`) never contains vendor-specific `if/else` logic.

## Checklist

1. **Implement the 4 `ChannelAdapter` methods** in `backend/integrations/<source>.py` (or `backend/integrations/<source>/adapter.py`) subclassing `ChannelAdapter` from [base.py](file:///c:/Users/user/OneDrive/Desktop/triax-agent/backend/integrations/base.py):
   - `parse_inbound(self, raw) -> NormalizedTicket` — extract `tenant_id`, `source`, `external_id`, `thread_ref`, `sender`, `subject`, `body`, and any reply-routing `metadata`.
   - `async def send_reply(self, ticket: NormalizedTicket, text: str) -> str | None` — send the customer-facing reply into the original thread and return the outbound `message_id`.
   - `async def notify(self, message: str) -> None` — send internal reviewer notifications (never customer-facing).
   - `verify_request(self, headers: dict[str, str], body: bytes) -> bool` — verify webhook/request signatures (and timestamp replay windows where applicable).

2. **Route all external calls through `@with_resilience()`** ([resilience.py](file:///c:/Users/user/OneDrive/Desktop/triax-agent/backend/utils/resilience.py)) on `send_reply`, `notify`, and any outbound HTTP/API helpers.

3. **Register the adapter** in [registry.py](file:///c:/Users/user/OneDrive/Desktop/triax-agent/backend/integrations/registry.py) by adding one entry to `ADAPTER_REGISTRY`:
   ```python
   "<source>": YourAdapter,
   ```

4. **Add encrypted credentials** in the `integrations` table via `upsert_integration(...)` ([integrations.py](file:///c:/Users/user/OneDrive/Desktop/triax-agent/backend/tools/database/integrations.py)) — never store tokens or secrets in plaintext.

5. **Document required OAuth scopes / permissions** and environment variables:
   - `gmail`: `gmail.readonly`, `gmail.send` (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `CREDENTIALS_ENCRYPTION_KEY`)
   - `slack`: `channels:history`, `groups:history`, `chat:write` (`SLACK_SIGNING_SECRET`, `SLACK_BOT_TOKEN`, `SLACK_SUPPORT_CHANNEL_ID`, `SLACK_REVIEW_CHANNEL_ID`)
   - `webhook`: HMAC-SHA256 secret (`WEBHOOK_HMAC_SECRET`)

6. **Pass the shared adapter contract test suite**:
   ```powershell
   cd backend; .\.venv\Scripts\python.exe -m pytest tests/test_adapter_contract.py -v
   ```
   Every registered adapter must pass:
   - `parse_inbound` produces a valid `NormalizedTicket`
   - `verify_request` rejects invalid signatures
   - Duplicate `(tenant_id, source, external_id)` is rejected by Postgres
   - `send_reply` is unreachable outside `auto_send_node`
