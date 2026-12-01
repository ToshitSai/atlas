"""Regression coverage for the universal chat SSE contract."""

import json

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client(isolate_store):
    with TestClient(app) as test_client:
        yield test_client


def _events(response):
    event = None
    for block in response.text.split("\n\n"):
        lines = [line for line in block.splitlines() if line]
        if not lines:
            continue
        data_line = next((line for line in lines if line.startswith("data:")), None)
        if not data_line:
            continue
        event = next((line.split(":", 1)[1].strip() for line in lines if line.startswith("event:")), event)
        yield event, json.loads(data_line.split(":", 1)[1].strip())


def test_three_standard_questions_use_incremental_sse(client):
    questions = [
        "Hello",
        "Who created Atlas?",
        "Explain how Retrieval-Augmented Generation works in detail.",
    ]

    for index, question in enumerate(questions):
        response = client.post(
            "/api/chat/stream",
            json={"message": question, "conversationId": f"stream-regression-{index}"},
        )
        assert response.status_code == 200
        frames = list(_events(response))
        deltas = [data["text"] for kind, data in frames if kind in {"token", "answer_delta"}]
        finals = [data for kind, data in frames if kind == "final"]

        assert len(deltas) >= 2, question
        assert finals and finals[-1].get("response")
        assert "".join(deltas) == finals[-1]["response"]


def test_partial_provider_failure_never_emits_final(monkeypatch):
    import backend.main as main_module

    async def fail_after_partial(payload, request, activity_callback=None, token_callback=None, **kwargs):
        if token_callback:
            token_callback("partial answer")
        raise RuntimeError("provider connection failed")

    monkeypatch.setattr(main_module, "chat_endpoint", fail_after_partial)
    response = TestClient(main_module.app).post(
        "/api/chat/stream",
        json={"message": "test", "conversationId": "partial-provider-failure"},
    )
    frames = list(_events(response))
    assert any(kind == "answer_delta" for kind, _ in frames)
    assert any(kind == "error" for kind, _ in frames)
    assert not any(kind == "final" for kind, _ in frames)

