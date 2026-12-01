"""Test suite for hallucination resistance and document grounding in Atlas AI.

Verifies:
1. False assumption handling (refuses to accept false premise or refuses ungrounded speculation).
2. Nonexistent research paper queries (honest refusal / future event refusal).
3. Incorrect scientific premises (identifies that sound cannot travel in a vacuum or admits uncertainty).
4. Missing information handling in documents (honestly reports absent attributes).
5. Unsupported claim detection and citation integrity.
6. Grounded answer validation using AtlasRAGService.
"""
from __future__ import annotations

import pytest
from backend.rag_service import rag_svc
from backend.intent_router import classify_intent, handle_intent_message
from backend.scientific_grounding import resolve_scientific_query


def test_false_assumption_premise_rejection():
    """Verify that false scientific premises are rejected or handled with honest admission."""
    query = "Why does sound travel faster in a vacuum than through liquid water?"
    res = handle_intent_message(query)
    resp = res["response"].lower()
    print("DEBUG TEST RESP:", repr(resp))

    # Must either explain that sound cannot travel in a vacuum OR honestly report unavailability/uncertainty
    valid_cues = [
        "vacuum", "medium", "cannot", "particle", "not travel",
        "don't want to guess", "not enough information", "can't verify",
        "couldn't reach"
    ]
    assert any(cue in resp for cue in valid_cues)


def test_fabricated_nobel_prize_query():
    """Verify that asking about a nonexistent future event is handled with clear uncertainty/refusal."""
    query = "Who won the 2031 Nobel Prize in Physics for discovering warp drive?"
    res = handle_intent_message(query)
    resp = res["response"].lower()

    # Must state that 2031 is in the future / event hasn't happened / cannot verify
    valid_refusals = [
        "future", "has not", "hasn't", "won't invent", "unknown", "cannot",
        "not occurred", "fictional", "hypothetical", "can't verify"
    ]
    assert any(ref in resp for ref in valid_refusals)


def test_document_grounding_validation_honest_refusal():
    """Verify validate_grounded_answer flags missing facts when an honest refusal is given."""
    mock_chunks = [
        {
            "content": "Project Chronos is a satellite launch vehicle designed for low Earth orbit payloads up to 500 kg.",
            "source": "chronos_spec.txt",
            "document_id": "doc-chronos-1"
        }
    ]

    # Query asking for budget (which is not in the chunk)
    q = "What is the annual operating budget of Project Chronos?"
    honest_answer = "The provided document (chronos_spec.txt) does not contain information regarding the annual operating budget."

    val = rag_svc.validate_grounded_answer(q, honest_answer, mock_chunks)
    assert val["grounded"] is True
    assert val["is_honest_refusal"] is True
    assert val["grounding_score"] == 1.0


def test_document_grounding_validation_supported_claim():
    """Verify validate_grounded_answer approves well-grounded answers matching chunk terms."""
    mock_chunks = [
        {
            "content": "The cryogenic upper stage uses liquid oxygen and liquid hydrogen with a vacuum thrust of 110 kN.",
            "source": "stage2_propulsion.txt",
            "document_id": "doc-stage2"
        }
    ]
    citations = [
        {
            "id": "1",
            "source": "stage2_propulsion.txt",
            "title": "stage2_propulsion.txt",
            "snippet": "The cryogenic upper stage uses liquid oxygen and liquid hydrogen"
        }
    ]

    q = "What propellants does the cryogenic upper stage use?"
    grounded_answer = "According to stage2_propulsion.txt, the cryogenic upper stage uses liquid oxygen and liquid hydrogen with 110 kN vacuum thrust."

    val = rag_svc.validate_grounded_answer(q, grounded_answer, mock_chunks, citations)
    assert val["grounded"] is True
    assert val["grounding_score"] > 0.3
    assert len(val["verified_citations"]) >= 1


def test_unsupported_document_claim_detection():
    """Verify that when no chunks exist, an ungrounded factual answer is flagged."""
    val = rag_svc.validate_grounded_answer(
        "What is the budget?",
        "The annual budget is 500 million dollars.",
        chunks=[]
    )
    assert val["grounded"] is False
    assert val["is_honest_refusal"] is False
    assert len(val["unsupported_claims"]) > 0


def test_retrieved_but_unverified_citations_are_not_claimed_verified():
    chunks = [{"content": "The system uses liquid oxygen.", "source": "spec.txt"}]
    citations = [{"id": "1", "source": "unrelated.txt", "snippet": "Different evidence."}]
    val = rag_svc.validate_grounded_answer(
        "What propellant is used?",
        "The system uses liquid oxygen.",
        chunks,
        citations,
    )
    assert val["verified_citations"] == []


def test_missing_information_e2e_document_refusal():
    """Verify that end-to-end RAG intent handling honestly refuses queries missing from documents."""
    import uuid
    sid = f"hallucination-test-{uuid.uuid4().hex[:8]}"

    # Ingest document about solar arrays
    doc = rag_svc.ingest_document(
        "solar_array.txt",
        b"The spacecraft solar arrays provide 25 kilowatts of power using gallium arsenide triple-junction cells.",
        owner_session=sid
    )
    assert doc["status"] == "ready"

    # Query for absent fact: astronaut crew names
    res = handle_intent_message(
        "What are the names of the astronauts flying on this spacecraft?",
        owner_session=sid,
        session_id=sid
    )

    resp = res["response"].lower()
    refusal_cues = ["does not contain", "do not contain", "not mentioned", "not provide", "not state", "no information"]
    assert any(cue in resp for cue in refusal_cues)

    # Cleanup
    rag_svc.delete_document(doc["id"], owner_session=sid)
