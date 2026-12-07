import io
import json
from fastapi.testclient import TestClient

import backend.main as main_module
from backend.embedding_registry import EmbeddingProviderUnavailableError
from backend.rag_service import service as rag_svc


def _build_minimal_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offs = [0]
    for obj in objs:
        offs.append(len(out))
        out.extend(obj)
    xp = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offs[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xp}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def _parse_final_sse(raw_sse: str) -> dict:
    for frame in raw_sse.replace("\r\n", "\n").split("\n\n"):
        if "event: final" in frame:
            for line in frame.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[5:].strip())
    raise AssertionError("No final SSE frame found")


def test_streaming_pdf_cedar_txt_birch_strict_id_and_degraded_diagnostics(monkeypatch):
    monkeypatch.setattr("backend.llm.any_provider_configured", lambda: False)

    def raise_emb(*args, **kwargs):
        raise EmbeddingProviderUnavailableError("Embedding key unavailable in test")

    monkeypatch.setattr("backend.rag_service.registry.generate_embeddings", raise_emb)

    client_a = TestClient(main_module.app)
    client_b = TestClient(main_module.app)

    # 1. Upload synthetic PDF ("Project Cedar has 37 test units.")
    pdf_bytes = _build_minimal_pdf("Project Cedar has 37 test units.")
    r_pdf = client_a.post(
        "/api/files",
        files={"file": ("project_cedar.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        data={"workflow": "chat_attachment"},
    )
    assert r_pdf.status_code == 200
    cedar_doc = r_pdf.json()
    assert cedar_doc["status"] == "ready"

    # 2. Stream query over /api/chat/stream -> must return 37 + PDF name + Page 1 + degraded diagnostics
    r_stream = client_a.post(
        "/api/chat/stream",
        json={
            "message": "How many test units does Project Cedar have?",
            "conversationId": "conv-cedar-1",
            "attachments": [{"id": cedar_doc["id"], "document_id": cedar_doc["id"], "filename": "project_cedar.pdf"}],
        },
    )
    assert r_stream.status_code == 200
    final_pdf = _parse_final_sse(r_stream.text)
    assert "37" in final_pdf["response"]
    assert any("project_cedar.pdf" in s.get("title", "") and s.get("page") == 1 for s in final_pdf["sources"])
    assert final_pdf["retrievalDiagnostics"]["retrievalMode"] == "degraded_lexical"
    assert final_pdf["retrievalDiagnostics"]["degradedReason"] == "EmbeddingProviderUnavailableError"

    # 2b. Post-reload follow-up in the same conversationId with empty conversationHistory and no new attachments
    r_reload_followup = client_a.post(
        "/api/chat/stream",
        json={
            "message": "Summarize the test units count again.",
            "conversationId": "conv-cedar-1",
            "conversationHistory": [],
            "attachments": [],
        },
    )
    assert r_reload_followup.status_code == 200
    final_reload = _parse_final_sse(r_reload_followup.text)
    assert "37" in final_reload["response"]
    assert any("project_cedar.pdf" in s.get("title", "") for s in final_reload["sources"])

    # 3. Upload second synthetic TXT ("Project Birch uses 12 solar panels.")
    r_txt = client_a.post(
        "/api/files",
        files={"file": ("project_birch.txt", io.BytesIO(b"Project Birch uses 12 solar panels."), "text/plain")},
        data={"workflow": "chat_attachment"},
    )
    assert r_txt.status_code == 200
    birch_doc = r_txt.json()

    r_birch = client_a.post(
        "/api/chat/stream",
        json={
            "message": "How many solar panels does Project Birch use?",
            "attachments": [{"id": birch_doc["id"], "document_id": birch_doc["id"], "filename": "project_birch.txt"}],
        },
    )
    assert r_birch.status_code == 200
    final_birch = _parse_final_sse(r_birch.text)
    assert "12" in final_birch["response"]
    assert any("project_birch.txt" in s.get("title", "") for s in final_birch["sources"])

    # 4. Strict document ID check: wrong document_id must NOT substitute project_cedar.pdf by filename
    r_wrong_id = client_a.post(
        "/api/chat/stream",
        json={
            "message": "How many test units does Project Cedar have?",
            "attachments": [{"id": "nonexistent-doc-id-999", "document_id": "nonexistent-doc-id-999", "filename": "project_cedar.pdf"}],
        },
    )
    assert r_wrong_id.status_code == 200
    final_wrong = _parse_final_sse(r_wrong_id.text)
    assert "not indexed or readable" in final_wrong["response"].lower()
    assert final_wrong.get("sources", []) == []

    # 5. Fresh chat with no attachment -> must NOT retrieve either file
    r_fresh = client_a.post(
        "/api/chat/stream",
        json={"message": "What is 2 + 2?", "conversationHistory": []},
    )
    assert r_fresh.status_code == 200
    assert _parse_final_sse(r_fresh.text).get("sources", []) == []

    # 6. Cross-account boundary: client_b cannot access or retrieve client_a's PDF
    assert client_b.get(f"/api/files/{cedar_doc['id']}/download").status_code == 403
    r_b_chat = client_b.post(
        "/api/chat/stream",
        json={
            "message": "How many test units does Project Cedar have?",
            "attachments": [{"id": cedar_doc["id"], "document_id": cedar_doc["id"], "filename": "project_cedar.pdf"}],
        },
    )
    assert r_b_chat.status_code == 200
    assert _parse_final_sse(r_b_chat.text).get("sources", []) == []


def test_explicit_knowledge_base_opt_in_vs_default_auto(monkeypatch):
    monkeypatch.setattr("backend.rag_service.registry.generate_embeddings", lambda *a, **kw: None)
    monkeypatch.setenv("ATLAS_DISABLE_KB_AUTOPROBE", "false")

    fake_owner = "usr-kb-optin-test"
    # Default auto without attachments -> must NOT retrieve
    res_auto = rag_svc.retrieve_context("cedar units", owner_session=fake_owner, rag_mode="auto")
    assert res_auto["active"] is False
    assert res_auto["chunks"] == []


def test_semantic_retrieval_paraphrased_query_separate_from_fallback(monkeypatch):
    """Verify real semantic vector retrieval works on a paraphrased query separately from keyword fallback."""
    monkeypatch.setattr("backend.llm.any_provider_configured", lambda: False)

    def compat_embeddings(texts, *args, **kwargs):
        # Return deterministic 4-dim unit vectors: Cedar/hardware/evaluation -> [1, 0, 0, 0], Birch/solar -> [0, 1, 0, 0]
        vecs = []
        for t in texts:
            tl = (t or "").lower()
            if any(w in tl for w in ("cedar", "evaluation", "hardware", "prototypes", "units")):
                vecs.append([1.0, 0.0, 0.0, 0.0])
            elif any(w in tl for w in ("birch", "solar", "panels")):
                vecs.append([0.0, 1.0, 0.0, 0.0])
            else:
                vecs.append([0.0, 0.0, 1.0, 0.0])
        return vecs

    monkeypatch.setattr("backend.rag_service.registry.generate_embeddings", compat_embeddings)

    owner = "usr-semantic-paraphrase-test"
    txt_bytes = (
        b"Project Cedar has 37 test units.\n\n"
        b"---\n\n"
        b"Project Birch uses 12 solar panels.\n"
    )
    doc = rag_svc.ingest_document("multi_project.txt", txt_bytes, owner_session=owner, workflow="chat_attachment")
    assert doc["status"] == "ready"

    # Paraphrased query sharing no lexical keywords with "37 test units" except semantic topic
    res = rag_svc.retrieve_context(
        "What is the total count of evaluation hardware prototypes?",
        active_attachments=[{"id": doc["id"], "document_id": doc["id"], "filename": "multi_project.txt"}],
        owner_session=owner,
    )
    assert res["active"] is True
    assert res["diagnostics"]["retrievalMode"] == "hybrid_semantic"
    assert res["diagnostics"]["degradedReason"] is None
    assert res["diagnostics"]["embeddingProfile"]
    assert isinstance(res["diagnostics"]["embeddingDimensions"], int) and res["diagnostics"]["embeddingDimensions"] > 0
    assert any("37" in c.get("content", "") for c in res["chunks"])

