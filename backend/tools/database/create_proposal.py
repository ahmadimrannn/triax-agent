import json
import logging
from psycopg.types.json import Json
from graph.gate import normalize_uncovered_aspects
from utils.resilience import with_resilience

from tools.db_pool import execute

logger = logging.getLogger(__name__)


@with_resilience()
async def upsert_draft_proposal(
    tenant_id,
    ticket_id,
    issue_id: str,
    category: str,
    urgency: str,
    draft_text: str | None,
    citations: list[str],
    grounding_status: str | None,
    uncovered_aspects: list[str] | str | None,
    retrieved_chunk_ids: list[str] | None = None,
    retrieved_distances: dict[str, float] | None = None,
    status: str = "drafted",
    # Optional reviewer note stored as JSONB.
    reviewer_note: dict | None = None,
    turn_id=None,
    turn_revision: int | None = None,
) -> None:
    """
    Writes a draft into the proposals table. If a proposal already exists
    for this (ticket_id, issue_id) and is still in 'drafted' status, it's
    overwritten (safe to rerun this node). If it's moved past 'drafted'
    (a human or the confidence gate already acted on it), the write is
    silently ignored at the DB level and we log that it happened.
    """
    normalized_uncovered = json.dumps(normalize_uncovered_aspects(uncovered_aspects))
    chunk_ids_list = [str(cid) for cid in (retrieved_chunk_ids or [])]
    distances_map = {str(k): float(v) for k, v in (retrieved_distances or {}).items()}
    conflict_target = (
        "(turn_id, turn_revision, issue_id) WHERE turn_revision IS NOT NULL"
        if turn_revision is not None else "(ticket_id, issue_id) WHERE turn_revision IS NULL"
    )

    try:
        await execute(
            f"""
            INSERT INTO proposals (
                tenant_id, ticket_id, issue_id, category, urgency,
                draft_text, citations, grounding_status, uncovered_aspects,
                retrieved_chunk_ids, retrieved_distances, status, reviewer_note, turn_id, turn_revision
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT {conflict_target} DO UPDATE SET
                draft_text = EXCLUDED.draft_text,
                citations = EXCLUDED.citations,
                grounding_status = EXCLUDED.grounding_status,
                uncovered_aspects = EXCLUDED.uncovered_aspects,
                retrieved_chunk_ids = EXCLUDED.retrieved_chunk_ids,
                retrieved_distances = EXCLUDED.retrieved_distances,
                status = EXCLUDED.status,
                reviewer_note = EXCLUDED.reviewer_note,
                updated_at = now()
            WHERE proposals.status IN ('drafted', 'failed')
              AND proposals.tenant_id = EXCLUDED.tenant_id
            RETURNING proposal_id
            """,
            (
                tenant_id, ticket_id, issue_id, category, urgency,
                draft_text, Json(citations), grounding_status, normalized_uncovered,
                Json(chunk_ids_list), Json(distances_map), status,
                # Store the reviewer note as JSONB or null.
                Json(reviewer_note) if reviewer_note is not None else None,
                turn_id, turn_revision,
            ),
        )
    except Exception:
        logger.exception(
            "Failed to insert proposal in the database.",
            extra={
                "tenant_id": tenant_id,
                "category": category,
                "urgency": urgency,
            },
        )
        raise
