import io
from fastapi.testclient import TestClient

import backend.main as main_module
from backend.rag_service import service as rag_svc


def _build_minimal_pdf(text: str) -> bytes:
    """Create a minimal valid single-page PDF containing selectable text."""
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
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def test_attachment_to_answer_pdf_txt_followup_and_isolation(monkeypatch):
    monkeypatch.setattr("backend.llm.any_provider_configured", lambda: False)
    monkeypatch.setattr("backend.rag_service.registry.generate_embeddings", lambda *a, **kw: None)
    client_a = TestClient(main_module.app)
    client_b = TestClient(main_module.app)

    # 1. Upload synthetic PDF and TXT under client_a
    pdf_bytes = _build_minimal_pdf("Synthetic PDF fact: codename PDF-ALPHA-9012, score 91.5.")
    r_pdf = client_a.post(
        "/api/files",
        files={"file": ("report_synth.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        data={"workflow": "chat_attachment"},
    )
    assert r_pdf.status_code == 200
    pdf_doc = r_pdf.json()
    assert pdf_doc["status"] == "ready"

    txt_bytes = b"Synthetic TXT fact: codename TXT-BETA-3344, latency 18ms."
    r_txt = client_a.post(
        "/api/files",
        files={"file": ("notes_synth.txt", io.BytesIO(txt_bytes), "text/plain")},
        data={"workflow": "chat_attachment"},
    )
    assert r_txt.status_code == 200
    txt_doc = r_txt.json()
    assert txt_doc["status"] == "ready"

    # 2. Ask about PDF fact -> grounded in report_synth.pdf + Page 1 citation
    r_q_pdf = client_a.post(
        "/api/chat",
        json={
            "message": "What is the codename and score in the PDF?",
            "attachments": [{"id": pdf_doc["id"], "document_id": pdf_doc["id"], "filename": "report_synth.pdf"}],
        },
    )
    assert r_q_pdf.status_code == 200
    j_pdf = r_q_pdf.json()
    assert "PDF-ALPHA-9012" in j_pdf["response"]
    assert any(s.get("document_id") == pdf_doc["id"] and "report_synth.pdf" in s.get("title", "") for s in j_pdf["sources"])

    # 3. Ask about TXT fact -> grounded in notes_synth.txt
    r_q_txt = client_a.post(
        "/api/chat",
        json={
            "message": "What is the codename and latency in the text file?",
            "attachments": [{"id": txt_doc["id"], "document_id": txt_doc["id"], "filename": "notes_synth.txt"}],
        },
    )
    assert r_q_txt.status_code == 200
    j_txt = r_q_txt.json()
    assert "TXT-BETA-3344" in j_txt["response"]
    assert any(s.get("document_id") == txt_doc["id"] and "notes_synth.txt" in s.get("title", "") for s in j_txt["sources"])

    # 4. In-chat follow-up without magic phrases -> still grounded in conversation_history attachment
    r_follow = client_a.post(
        "/api/chat",
        json={
            "message": "Confirm the latency number.",
            "conversationHistory": [
                {
                    "role": "user",
                    "content": "What is the codename and latency in the text file?",
                    "attachments": [{"id": txt_doc["id"], "document_id": txt_doc["id"], "filename": "notes_synth.txt"}],
                },
                {"role": "assistant", "content": j_txt["response"]},
            ],
        },
    )
    assert r_follow.status_code == 200
    assert "18ms" in r_follow.json()["response"]

    # 5. Fresh chat with NO attachment -> must NOT retrieve any uploaded document
    r_fresh = client_a.post(
        "/api/chat",
        json={"message": "What is 2 + 2?", "conversationHistory": []},
    )
    assert r_fresh.status_code == 200
    assert r_fresh.json().get("sources", []) == []

    # 6. Cross-account isolation: client_b cannot list, download, or delete client_a's files
    assert client_b.get("/api/files").json()["documents"] == []
    assert client_b.get(f"/api/files/{pdf_doc['id']}/download").status_code == 403
    assert client_b.delete(f"/api/files/{pdf_doc['id']}").status_code == 403

    # 7. Attachment removal by owner
    assert client_a.delete(f"/api/files/{txt_doc['id']}").status_code == 200
    res_after_del = rag_svc.retrieve_context(
        "What is TXT-BETA-3344?",
        owner_session=client_a.cookies.get(main_module.SESSION_COOKIE) or "missing",
        active_attachments=[{"id": txt_doc["id"], "filename": "notes_synth.txt"}],
    )
    assert res_after_del["chunks"] == []


def test_upload_validation_unsupported_empty_and_oversized():
    client = TestClient(main_module.app)

    r_unsup = client.post(
        "/api/files",
        files={"file": ("malware.exe", io.BytesIO(b"MZ..."), "application/octet-stream")},
    )
    assert r_unsup.status_code == 400
    assert r_unsup.json()["category"] == "unsupported_format"

    r_empty = client.post(
        "/api/files",
        files={"file": ("empty.txt", io.BytesIO(b"   \n  "), "text/plain")},
    )
    assert r_empty.status_code == 400
    assert r_empty.json()["category"] in ("empty_file", "extraction_failed")

    r_big = client.post(
        "/api/files",
        headers={"Content-Length": str(55 * 1024 * 1024)},
        files={"file": ("huge.txt", io.BytesIO(b"small"), "text/plain")},
    )
    assert r_big.status_code == 413
    assert r_big.json()["category"] == "oversized_file"
