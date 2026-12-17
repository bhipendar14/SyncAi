import json
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import psycopg

from app import service


FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "events.jsonl"
QUESTION = {"supplier": "Kite Bearings", "question": " What are the payment terms? "}


def _replay(client, token: dict[str, str]) -> list[tuple[int, dict[str, object]]]:
    results = []
    with FIXTURE_PATH.open(encoding="utf-8") as fixture_file:
        for raw_line in fixture_file:
            record = json.loads(raw_line)
            auth_token = token[f"{record['feed'].upper()}_FEED_TOKEN"]
            response = client.post(
                "/events",
                json=record["event"],
                headers={"Authorization": f"Bearer {auth_token}"},
            )
            results.append((response.status_code, response.json()))
    return results


def _ask(client, auth_header: str, supplier: str) -> dict[str, object]:
    response = client.post(
        "/answers",
        json={"supplier": supplier, "question": "WHAT ARE THE PAYMENT TERMS?"},
        headers={"Authorization": auth_header},
    )
    assert response.status_code == 200
    return response.json()


def test_fixture_replay_and_visibility_answers(client, token):
    replay_results = _replay(client, token)
    assert [status_code for status_code, _ in replay_results] == [200] * 9 + [409]
    assert replay_results[-1][1]["detail"] == "document revision conflicts with an existing event"

    alder_ops = f"Bearer {token['ALDER_OPS_TOKEN']}"
    alder_fin = f"Bearer {token['ALDER_FIN_TOKEN']}"
    birch_ops = f"Bearer {token['BIRCH_OPS_TOKEN']}"
    birch_fin = f"Bearer {token['BIRCH_FIN_TOKEN']}"

    ops_kite = _ask(client, alder_ops, " kite bearings ")
    assert ops_kite == {
        "status": "answered",
        "net_days": 30,
        "citations": [{"document_id": "terms-02", "revision": 1, "line": "Payment terms: net 30 days."}],
    }
    finance_kite = _ask(client, alder_fin, "KITE BEARINGS")
    assert finance_kite["status"] == "conflicting_evidence"
    assert finance_kite["net_days"] is None
    assert {(item["document_id"], item["revision"], item["line"]) for item in finance_kite["citations"]} == {
        ("terms-01", 3, "Payment terms: net 45 days."),
        ("terms-02", 1, "Payment terms: net 30 days."),
    }
    assert _ask(client, alder_ops, "Finch Metals") == {
        "status": "insufficient_evidence",
        "net_days": None,
        "citations": [],
    }
    assert _ask(client, alder_fin, "Cedar Components")["status"] == "insufficient_evidence"
    assert _ask(client, alder_fin, "Wren Plastics")["net_days"] == 75
    assert _ask(client, alder_ops, "Wren Plastics")["status"] == "insufficient_evidence"
    assert _ask(client, birch_ops, "Kite Bearings")["net_days"] == 60
    assert _ask(client, birch_fin, "Finch Metals")["status"] == "insufficient_evidence"


def test_withdrawal_wins_over_stale_upsert(client, headers):
    withdrawal = {"event_id": "withdraw-2", "document_id": "doc", "revision": 2, "operation": "withdraw"}
    stale = {
        "event_id": "stale-1",
        "document_id": "doc",
        "revision": 1,
        "operation": "upsert",
        "supplier": "Supplier",
        "visibility": "operations",
        "excerpt": "Payment terms: net 30 days.",
    }
    assert client.post("/events", json=withdrawal, headers=headers()).json() == {"status": "applied"}
    assert client.post("/events", json=stale, headers=headers()).json() == {"status": "stale"}
    assert _ask(client, headers("ALDER_OPS_TOKEN")["Authorization"], "Supplier")["status"] == "insufficient_evidence"


def test_event_retry_and_revision_deduplication(client, headers):
    base = {
        "event_id": "event-1",
        "document_id": "doc",
        "revision": 1,
        "operation": "upsert",
        "supplier": "Supplier",
        "visibility": "operations",
        "excerpt": "Payment terms: net 30 days.",
    }
    assert client.post("/events", json=base, headers=headers()).json() == {"status": "applied"}
    reordered = dict(reversed(list(base.items())))
    assert client.post("/events", json=reordered, headers=headers()).json() == {"status": "retry"}

    changed_retry = {**base, "excerpt": "Payment terms: net 31 days."}
    assert client.post("/events", json=changed_retry, headers=headers()).status_code == 409
    assert client.post("/events", json={**base, "event_id": "event-2"}, headers=headers()).json() == {
        "status": "duplicate_revision"
    }
    conflict = {**base, "event_id": "event-3", "visibility": "finance"}
    assert client.post("/events", json=conflict, headers=headers()).status_code == 409
    revision_two = {**base, "event_id": "event-4", "revision": 2, "excerpt": "Payment terms: net 60 days."}
    assert client.post("/events", json=revision_two, headers=headers()).json() == {"status": "applied"}
    older_revision_conflict = {**base, "event_id": "event-5", "excerpt": "Payment terms: net 45 days."}
    assert client.post("/events", json=older_revision_conflict, headers=headers()).status_code == 409


def test_company_and_role_isolation(client, headers):
    event = {
        "event_id": "alder-event",
        "document_id": "shared-id",
        "revision": 1,
        "operation": "upsert",
        "supplier": "Shared Supplier",
        "visibility": "finance",
        "excerpt": "Payment terms: net 30 days.",
    }
    assert client.post("/events", json=event, headers=headers()).status_code == 200
    assert _ask(client, headers("BIRCH_FIN_TOKEN")["Authorization"], "Shared Supplier")["status"] == "insufficient_evidence"
    assert client.post(
        "/events", json={**event, "event_id": "reader-event"}, headers=headers("ALDER_OPS_TOKEN")
    ).status_code == 403
    assert client.post(
        "/answers",
        json=QUESTION,
        headers=headers("ALDER_FEED_TOKEN"),
    ).status_code == 403
    assert client.post("/events", json=event).status_code == 401
    assert client.post(
        "/answers",
        json=QUESTION,
        headers={"Authorization": "Bearer invalid-token"},
    ).status_code == 401


def test_validation_rejects_unknown_and_invalid_fields(client, headers):
    event = {
        "event_id": "event",
        "document_id": "doc",
        "revision": 1,
        "operation": "withdraw",
    }
    assert client.post("/events", json={**event, "unexpected": True}, headers=headers()).status_code == 422
    assert client.post("/events", json={**event, "excerpt": None}, headers=headers()).status_code == 422
    assert client.post("/events", json={**event, "revision": 0}, headers=headers()).status_code == 422
    assert client.post(
        "/answers",
        json={"supplier": "Supplier", "question": "What is the address?"},
        headers=headers("ALDER_OPS_TOKEN"),
    ).status_code == 400


def test_answer_retries_transient_database_disconnect(client, headers, monkeypatch):
    event = {
        "event_id": "answer-retry",
        "document_id": "answer-document",
        "revision": 1,
        "operation": "upsert",
        "supplier": "Retry Supplier",
        "visibility": "operations",
        "excerpt": "Payment terms: net 30 days.",
    }
    assert client.post("/events", json=event, headers=headers()).status_code == 200

    original_lookup = service._visible_supplier_documents
    attempts = 0

    def disconnect_once(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise psycopg.OperationalError("simulated SSL connection loss")
        return original_lookup(*args, **kwargs)

    monkeypatch.setattr(service, "_visible_supplier_documents", disconnect_once)
    response = client.post(
        "/answers",
        json={"supplier": "Retry Supplier", "question": "What are the payment terms?"},
        headers=headers("ALDER_OPS_TOKEN"),
    )

    assert response.status_code == 200
    assert response.json()["net_days"] == 30
    assert attempts == 2


def test_persistent_database_disconnect_returns_sanitized_503(client, headers, monkeypatch):
    def unavailable(*args, **kwargs):
        raise psycopg.OperationalError("connection closed; private evidence must not be returned")

    monkeypatch.setattr(service, "_visible_supplier_documents", unavailable)
    response = client.post(
        "/answers",
        json={"supplier": "Supplier", "question": "What are the payment terms?"},
        headers=headers("ALDER_OPS_TOKEN"),
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Database temporarily unavailable"}


def test_parallel_writes_are_serialized_and_highest_revision_wins(headers, token):
    events = [
        {
            "event_id": f"race-{revision}",
            "document_id": "racing-document",
            "revision": revision,
            "operation": "upsert",
            "supplier": "Race Supplier",
            "visibility": "operations",
            "excerpt": f"Payment terms: net {revision * 10} days.",
        }
        for revision in (1, 2, 3)
    ]
    events.extend([{**events[2]}, {**events[0]}])

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=FIXTURE_PATH.parents[1],
        env=os.environ.copy(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise AssertionError("Uvicorn exited before becoming ready")
            try:
                if httpx.get(f"{base_url}/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            raise AssertionError("Uvicorn did not become ready")

        def post(event):
            with httpx.Client(timeout=10) as request_client:
                response = request_client.post(
                    f"{base_url}/events",
                    json=event,
                    headers=headers(),
                )
                return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(post, events))

        assert [status_code for status_code, _ in results] == [200] * len(events)
        statuses = [body["status"] for _, body in results]
        assert statuses.count("retry") == 2
        assert statuses.count("applied") + statuses.count("stale") == 3
        answer = httpx.post(
            f"{base_url}/answers",
            json={"supplier": "Race Supplier", "question": "What are the payment terms?"},
            headers={"Authorization": f"Bearer {token['ALDER_OPS_TOKEN']}"},
            timeout=10,
        )
        assert answer.status_code == 200
        assert answer.json()["net_days"] == 30
        assert answer.json()["citations"] == [
            {"document_id": "racing-document", "revision": 3, "line": "Payment terms: net 30 days."}
        ]
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=10)
