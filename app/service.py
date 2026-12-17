import re
from typing import Any

from fastapi import HTTPException
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from psycopg.types.json import Jsonb

from app.db import retry_connection_operation, transaction
from app.models import AnswerRequest, EventRequest


PAYMENT_TERMS_QUESTION = "what are the payment terms?"
PAYMENT_TERMS_PATTERN = re.compile(r"^Payment terms: net ([1-9]\d*) days\.$")


def ingest_event(pool: ConnectionPool, company_id: str, event: EventRequest) -> dict[str, str]:
    payload = event.canonical_payload()
    return retry_connection_operation(lambda: _ingest_event_once(pool, company_id, event, payload))


def _ingest_event_once(
    pool: ConnectionPool,
    company_id: str,
    event: EventRequest,
    payload: dict[str, object],
) -> dict[str, str]:
    with transaction(pool) as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            lock_key = f"{company_id}:{event.document_id}"
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (lock_key,))
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (f"{company_id}:event:{event.event_id}",),
            )

            cursor.execute(
                """
                SELECT payload_json
                FROM document_events
                WHERE company_id = %s AND event_id = %s
                """,
                (company_id, event.event_id),
            )
            previous_event = cursor.fetchone()
            if previous_event is not None:
                if previous_event["payload_json"] == payload:
                    return {"status": "retry"}
                raise HTTPException(status_code=409, detail="event_id already used with a different payload")

            cursor.execute(
                """
                SELECT operation, supplier, visibility, excerpt
                FROM document_events
                WHERE company_id = %s AND document_id = %s AND revision = %s
                LIMIT 1
                """,
                (company_id, event.document_id, event.revision),
            )
            same_revision = cursor.fetchone()
            business_fields = (event.operation, event.supplier, event.visibility, event.excerpt)
            if same_revision is not None:
                existing_business_fields = (
                    same_revision["operation"],
                    same_revision["supplier"],
                    same_revision["visibility"],
                    same_revision["excerpt"],
                )
                if business_fields != existing_business_fields:
                    raise HTTPException(status_code=409, detail="document revision conflicts with an existing event")
                _record_event(cursor, company_id, event, payload, "duplicate_revision")
                return {"status": "duplicate_revision"}

            cursor.execute(
                """
                SELECT current_revision
                FROM documents
                WHERE company_id = %s AND document_id = %s
                """,
                (company_id, event.document_id),
            )
            current_document = cursor.fetchone()
            if current_document is None or event.revision > current_document["current_revision"]:
                cursor.execute(
                    """
                    INSERT INTO documents (
                        company_id, document_id, current_revision, operation,
                        supplier, visibility, excerpt, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, now())
                    ON CONFLICT (company_id, document_id) DO UPDATE SET
                        current_revision = EXCLUDED.current_revision,
                        operation = EXCLUDED.operation,
                        supplier = EXCLUDED.supplier,
                        visibility = EXCLUDED.visibility,
                        excerpt = EXCLUDED.excerpt,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        company_id,
                        event.document_id,
                        event.revision,
                        event.operation,
                        event.supplier,
                        event.visibility,
                        event.excerpt,
                    ),
                )
                outcome = "applied"
            elif event.revision < current_document["current_revision"]:
                outcome = "stale"
            else:
                raise HTTPException(
                    status_code=409,
                    detail="document revision exists without a corresponding audit event",
                )

            _record_event(cursor, company_id, event, payload, outcome)
            return {"status": outcome}


def _record_event(
    cursor: Any,
    company_id: str,
    event: EventRequest,
    payload: dict[str, object],
    outcome: str,
) -> None:
    cursor.execute(
        """
        INSERT INTO document_events (
            company_id, event_id, document_id, revision, operation,
            supplier, visibility, excerpt, payload_json, outcome, created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
        """,
        (
            company_id,
            event.event_id,
            event.document_id,
            event.revision,
            event.operation,
            event.supplier,
            event.visibility,
            event.excerpt,
            Jsonb(payload),
            outcome,
        ),
    )


def answer_question(
    pool: ConnectionPool,
    company_id: str,
    role: str,
    request: AnswerRequest,
) -> dict[str, object]:
    if request.question.strip().casefold() != PAYMENT_TERMS_QUESTION:
        raise HTTPException(status_code=400, detail="Unsupported question")

    visibility_clause = (
        "visibility IN ('operations', 'finance')"
        if role == "finance"
        else "visibility = 'operations'"
    )
    rows = retry_connection_operation(
        lambda: _load_visible_supplier_documents(pool, company_id, request.supplier, visibility_clause)
    )

    citations: list[dict[str, object]] = []
    matching_days: set[int] = set()
    for row in rows:
        for line in row["excerpt"].splitlines():
            match = PAYMENT_TERMS_PATTERN.fullmatch(line)
            if match is None:
                continue
            matching_days.add(int(match.group(1)))
            citations.append(
                {
                    "document_id": row["document_id"],
                    "revision": row["current_revision"],
                    "line": line,
                }
            )

    if not matching_days:
        return {"status": "insufficient_evidence", "net_days": None, "citations": []}
    if len(matching_days) > 1:
        return {"status": "conflicting_evidence", "net_days": None, "citations": citations}
    return {"status": "answered", "net_days": next(iter(matching_days)), "citations": citations}


def _load_visible_supplier_documents(
    pool: ConnectionPool,
    company_id: str,
    supplier: str,
    visibility_clause: str,
) -> list[dict[str, object]]:
    with pool.connection() as connection:
        return _visible_supplier_documents(connection, company_id, supplier, visibility_clause)


def _visible_supplier_documents(
    connection: Connection,
    company_id: str,
    supplier: str,
    visibility_clause: str,
) -> list[dict[str, object]]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"""
            SELECT document_id, current_revision, excerpt
            FROM documents
            WHERE company_id = %s
              AND operation = 'upsert'
              AND lower(btrim(supplier)) = lower(btrim(%s))
              AND {visibility_clause}
            ORDER BY document_id, current_revision
            """,
            (company_id, supplier),
        )
        return cursor.fetchall()
