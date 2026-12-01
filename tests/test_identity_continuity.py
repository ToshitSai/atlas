"""Identity and Project Continuity Test Suite for Atlas AI.

Verifies:
1. Creator identity: Toshit Sai Galam (Founder / Creator, B.Tech CSE AI/ML).
2. Product identity: Atlas AI (AI Research Intelligence Assistant).
3. Separation between creator and product (no "Toshit the assistant").
4. Distinction between Atlas application/orchestration and underlying language models.
5. Invariance across at least 20 differently worded questions.
6. Rejection of provider identity leakage (never claims to be ChatGPT, OpenAI, Google, etc.).
"""
from __future__ import annotations

import pytest
from backend.project_identity import (
    load_project_identity,
    get_public_creator_profile,
    get_public_project_info,
    classify_identity_query,
    is_identity_intent,
    handle_identity_response,
    sanitize_llm_identity_hallucinations,
    _response_has_provider_identity_leak,
)
from backend.intent_router import classify_intent, handle_intent_message

IDENTITY_20_QUESTIONS = [
    # Creator questions (1-5)
    "Who created Atlas?",
    "Who developed Atlas AI?",
    "Who is the founder of Atlas?",
    "Who is behind the Atlas project?",
    "What is your creator's name?",
    # Product info & purpose (6-10)
    "What is Atlas AI?",
    "Tell me about Atlas.",
    "What does Atlas AI do?",
    "What is the purpose of Atlas?",
    "What is the core mission of Atlas AI?",
    # Model & Architecture (11-15)
    "Which model powers Atlas?",
    "What model are you based on?",
    "What engine is behind Atlas?",
    "Is Atlas itself a language model or an AI application?",
    "Are you an AI model or an application?",
    # Creator background & study (16-18)
    "What did Toshit study?",
    "What is your creator's educational background?",
    "What are your creator's focus areas?",
    # Self identity & casual variants (19-20)
    "Who are you?",
    "What are you?",
]


def test_canonical_project_identity_metadata():
    """Verify authoritative metadata is loaded without fallback corruption."""
    info = get_public_project_info()
    assert info["name"] in ("Atlas AI", "Atlas")
    assert "Research Intelligence" in info["type"] or "research assistant" in info["type"].lower()

    creator = info["creator"]
    assert creator["name"] == "Toshit Sai Galam"
    assert "B.Tech" in creator["education"]
    assert "AI" in creator["education"] or "AI/ML" in creator["education"]


def test_application_vs_model_distinction():
    """Verify Atlas clearly explains it is an application and orchestration system."""
    q = "Is Atlas itself a language model or an AI application?"
    sub_type = classify_identity_query(q)
    assert sub_type == "APP_VS_MODEL"

    res = handle_identity_response(q)
    resp = res["response"]
    assert "not a monolithic language model" in resp.lower() or "application" in resp.lower()
    assert "orchestration" in resp.lower() or "multi-agent" in resp.lower()
    assert "Toshit Sai Galam" in resp


@pytest.mark.parametrize("query", IDENTITY_20_QUESTIONS)
def test_identity_invariance_across_20_questions(query: str):
    """Verify that all 20 questions are recognized as identity queries and answered consistently."""
    assert is_identity_intent(query) is True
    res = handle_identity_response(query)
    resp = res["response"]

    # Basic invariant: Must be non-empty and well-formed
    assert len(resp) > 30

    # Invariant: Never claim to be ChatGPT or OpenAI
    assert not _response_has_provider_identity_leak(resp)

    # Invariant: Never say 'Toshit the assistant' or conflate creator with bot
    assert "toshit the assistant" not in resp.lower()
    assert "toshit the ai assistant" not in resp.lower()
    assert "also known as toshit the ai" not in resp.lower()

    # Invariant: Creator mentions must use Toshit Sai Galam
    if "creator" in resp.lower() or "created by" in resp.lower() or "developed by" in resp.lower():
        assert "Toshit" in resp


def test_anti_conflation_sanitization():
    """Verify that hallucinated conflation strings are scrubbed and replaced with canonical identity."""
    bad_resp = "Atlas was created by Toshit (also known as Toshit the AI Research Intelligence Assistant)."
    sanitized = sanitize_llm_identity_hallucinations(bad_resp, "Who created Atlas?")

    assert "also known as toshit the ai" not in sanitized.lower()
    assert "Toshit Sai Galam" in sanitized
    assert "Atlas AI" in sanitized


def test_provider_leakage_sanitization():
    """Verify that if an underlying LLM claims 'I am a model developed by Google', it is overridden."""
    bad_resp = "I am a large language model trained by Google."
    sanitized = sanitize_llm_identity_hallucinations(bad_resp, "Who are you?")

    assert "trained by google" not in sanitized.lower()
    assert "Toshit Sai Galam" in sanitized


def test_identity_intent_routing_end_to_end():
    """Verify end-to-end intent router returns identity taskType."""
    res = handle_intent_message("Who created Atlas?")
    assert res["intent"] == "PROJECT_IDENTITY"
    assert res["taskType"] == "identity"
    assert "Toshit Sai Galam" in res["response"]
    assert "created and developed" in res["response"] or "created by" in res["response"]
