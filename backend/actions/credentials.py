"""Load a separate write credential only while all write controls allow it.

Configure the Stripe key in Stripe as a restricted key granting write access
only to refunds. The key prefix cannot prove which Stripe permissions were
selected, so an administrator must confirm that configuration. The application
only releases this credential for the refund action. Invoice writes use a
separately enabled restricted key and credential scope.
"""

import os
from actions.registry import REGISTRY
from connectors.vault import decrypt_write_secret, unwrap_tenant_key
from tools import db_pool


async def get_write_credential(tenant_id, connector_id, action_type: str) -> bytes:
    definition = REGISTRY.get(action_type)
    if not definition or os.getenv("TRIAX_ACTIONS_ENABLED", "false").lower() != "true":
        raise PermissionError("Action writes are disabled")
    invoice = action_type == "resend_invoice"
    row = await db_pool.fetch_one(
        """SELECT c.kind, CASE WHEN %s THEN c.invoice_write_secret ELSE c.write_secret END AS write_secret,
                  k.encrypted_key FROM connector_configs c
           JOIN tenants t ON t.id = c.tenant_id
           JOIN connector_tenant_keys k ON k.tenant_id = c.tenant_id
           JOIN action_policies p ON p.tenant_id = c.tenant_id AND p.action_type = %s
           WHERE c.tenant_id = %s AND c.id = %s AND c.kind = %s AND c.enabled
             AND (CASE WHEN %s THEN c.invoice_write_enabled ELSE c.write_enabled END)
             AND t.actions_enabled AND p.enabled
             AND (CASE WHEN %s THEN c.invoice_write_secret ELSE c.write_secret END) IS NOT NULL""",
        (invoice, action_type, tenant_id, connector_id, definition.connector, invoice, invoice),
    )
    if not row:
        raise PermissionError("Action write scope or policy is disabled")
    key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
    secret = decrypt_write_secret(tenant_id, connector_id, key, row["write_secret"],
                                  scope="invoice" if invoice else "default")
    if definition.connector == "stripe" and not secret.startswith((b"rk_test_", b"rk_live_")):
        raise PermissionError("Stripe requires a restricted key")
    return secret
