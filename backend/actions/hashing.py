"""Canonical action proposal hashing and stable idempotency keys."""

import hashlib
import json
from uuid import UUID
from actions.registry import REGISTRY


def proposal_hash(tenant_id, ticket_id, connector: str, action_type: str, params: dict) -> str:
    definition = REGISTRY.get(action_type)
    if not definition or definition.connector != connector or not isinstance(params, dict):
        raise ValueError("Invalid action type or connector")
    definition.inputs.model_validate(params)
    payload = {"tenant_id": str(tenant_id), "ticket_id": str(ticket_id), "connector": connector,
               "action_type": action_type, "params": params}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def idempotency_key(proposal_id: UUID) -> str:
    return "triax-action-" + str(proposal_id)
