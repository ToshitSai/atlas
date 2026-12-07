import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import backend.main as main_module
from backend.confidence import run_evidence_check
from backend.intent_router import (
    _conversation_context,
    _is_datetime_query,
    classify_intent,
    classify_research_route,
)
from backend.rag_service import RAGService, _contains_sensitive_credentials


def test_default_no_document_scope_blocks_unselected_retrieval():
    fake_storage = MagicMock()
    fake_storage.list_documents.return_value = [
        {"id": "doc-synth-1", "filename": "notes.txt", "doc_type": "txt"}
    ]
    svc = RAGService(storage=fake_storage)

    # No active_attachments and no active_document_ids -> must NOT search user_docs
    res = svc.retrieve_context(
        "What is the capital of France?",
        owner_session="usr-1111222233334444",
        rag_mode="auto",
        active_attachments=[],
    )
    assert res["active"] is False
    assert res["chunks"] == []
    assert res["citations"] == []
    fake_storage.hybrid_search.assert_not_called()

    # Missing or anonymous owner -> denied
    res_anon = svc.retrieve_context(
        "Summarize my file",
        owner_session="anonymous",
        rag_mode="auto",
        active_attachments=[{"id": "doc-synth-1", "filename": "notes.txt"}],
    )
    assert res_anon["active"] is False
    assert res_anon["diagnostics"]["retrieval_method"] == "denied_missing_owner"


def test_credential_and_recovery_codes_blocked_from_indexing_and_retrieval():
    synthetic_recovery = (
        "Backup recovery codes for synthetic@example.com:\n"
        "aaaa1111-bbbb2222\n"
        "cccc3333-dddd4444\n"
        "eeee5555-ffff6666\n"
    )
    assert _contains_sensitive_credentials(synthetic_recovery) is True

    svc = RAGService(storage=MagicMock())
    with pytest.raises(ValueError, match="sensitive credentials"):
        svc.ingest_document(
            "synthetic-recovery.txt",
            synthetic_recovery.encode("utf-8"),
            owner_session="usr-1111222233334444",
        )


def test_historical_artemis_dates_do_not_trigger_clock_shortcut():
    assert _is_datetime_query("What day did NASA launch Artemis I?") is False
    assert _is_datetime_query("Give the full launch date of NASA Artemis I") is False
    assert _is_datetime_query("What time is it in Hyderabad right now?") is True
    assert _is_datetime_query("Current time in India") is True


def test_no_search_request_bypasses_web_search_and_confidence_bg_search(monkeypatch):
    prompt = "Without using web search or citing anything, return only the exact string ATLAS_QA_LOCAL_47"
    assert classify_intent(prompt) == "EXPLANATION"
    route = classify_research_route(prompt)
    assert route["mode"] == "normal"
    assert route["requires_web"] is False

    search_called = []
    monkeypatch.setattr("backend.web_search.search_web", lambda *a, **kw: search_called.append(True) or [])
    conf = run_evidence_check("ATLAS_QA_LOCAL_47", sources=[], question=prompt)
    assert search_called == []
    assert isinstance(conf, dict)


def test_followup_json_instruction_not_hijacked_by_confirm_intent(monkeypatch):
    followup = (
        "Use only the previous turn. Add 3 to the count and keep the same code. "
        "Output exactly one JSON object, no Markdown or prose."
    )
    # Even if an LLM classifier mistakenly suggests CONFIRM_PENDING_ACTION, it must not hijack
    monkeypatch.setattr("backend.intent_router.any_provider_configured", lambda: True)
    monkeypatch.setattr("backend.intent_router.query_llm", lambda *a, **kw: "CONFIRM_PENDING_ACTION")
    intent = classify_intent(followup)
    assert intent != "CONFIRM_PENDING_ACTION"

    history = [
        {"role": "user", "content": "Return JSON with code MANGO-47 and count 12."},
        {"role": "assistant", "content": json.dumps({"code": "MANGO-47", "count": 12})},
    ]
    ctx = _conversation_context("sess-synth", client_history=history)
    assert "MANGO-47" in ctx
    assert "12" in ctx
