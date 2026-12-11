import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

os.environ["STORE_DB_DISABLED"] = "1"
os.environ["ATLAS_STORE_DIR"] = tempfile.mkdtemp(prefix="atlas_ux_test_")

from backend import main as backend_main


def test_rename_conversation_and_owner_isolation():
    client_a = TestClient(backend_main.app)
    client_b = TestClient(backend_main.app)

    sa = client_a.post(
        "/api/auth/signup",
        json={"email": "ux_a@example.com", "password": "TestPassword123!", "displayName": "UX A"},
    )
    assert sa.status_code == 200
    uid_a = sa.json()["user"]["id"]

    sb = client_b.post(
        "/api/auth/signup",
        json={"email": "ux_b@example.com", "password": "TestPassword123!", "displayName": "UX B"},
    )
    assert sb.status_code == 200

    backend_main.store.record_message(f"{uid_a}:conv-rename-1", "user", "Initial question")
    res = client_a.patch("/api/conversations/conv-rename-1", json={"title": "Renamed Quantum Chat"})
    assert res.status_code == 200
    assert res.json()["title"] == "Renamed Quantum Chat"

    convs = client_a.get("/api/conversations").json()
    assert any(c["id"] == "conv-rename-1" and c["title"] == "Renamed Quantum Chat" for c in convs)

    # User B cannot rename or delete User A's conversation
    res_b = client_b.patch("/api/conversations/conv-rename-1", json={"title": "Hijacked"})
    assert res_b.status_code == 404
    del_b = client_b.delete("/api/conversations/conv-rename-1")
    assert del_b.status_code == 404


def test_chunked_rag_upload_10mb_and_oversize_rejection():
    client = TestClient(backend_main.app)
    s = client.post(
        "/api/auth/signup",
        json={"email": "chunk_u@example.com", "password": "TestPassword123!", "displayName": "Chunk U"},
    )
    assert s.status_code == 200

    # Two 3 MB chunks = 6 MB (> 4 MB old limit, <= 10 MB new limit)
    chunk_a = b"A" * (3 * 1024 * 1024)
    chunk_b = b"B" * (3 * 1024 * 1024)

    r1 = client.post(
        "/api/files/chunk",
        data={"upload_id": "upl_6mb", "chunk_index": "0"},
        files={"chunk": ("big.txt", chunk_a, "text/plain")},
    )
    assert r1.status_code == 200

    r2 = client.post(
        "/api/files/chunk",
        data={"upload_id": "upl_6mb", "chunk_index": "1"},
        files={"chunk": ("big.txt", chunk_b, "text/plain")},
    )
    assert r2.status_code == 200

    with patch("backend.rag_service.service.ingest_document") as mock_ingest:
        mock_ingest.return_value = {
            "id": "doc-6mb-1",
            "filename": "big.txt",
            "status": "ready",
            "chunks_count": 4,
            "doc_type": "txt",
            "is_image": False,
            "workflow": "chat_attachment",
            "storage": "memory",
            "durability": "durable",
            "persistent": True,
        }
        done = client.post(
            "/api/files/chunk/complete",
            json={"upload_id": "upl_6mb", "filename": "big.txt", "total_chunks": 2, "workflow": "chat_attachment"},
        )
        assert done.status_code == 200
        assert done.json()["id"] == "doc-6mb-1"
        assert len(mock_ingest.call_args.args[1]) == 6 * 1024 * 1024

    # > 10 MB total across chunks must be rejected with HTTP 413
    oversize_chunk = b"C" * (3 * 1024 * 1024)
    for idx in range(4):  # 12 MB total
        r = client.post(
            "/api/files/chunk",
            data={"upload_id": "upl_12mb", "chunk_index": str(idx)},
            files={"chunk": ("too_big.txt", oversize_chunk, "text/plain")},
        )
        assert r.status_code == 200

    fail = client.post(
        "/api/files/chunk/complete",
        json={"upload_id": "upl_12mb", "filename": "too_big.txt", "total_chunks": 4, "workflow": "chat_attachment"},
    )
    assert fail.status_code == 413
