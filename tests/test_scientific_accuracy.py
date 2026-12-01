"""Test suite for scientific accuracy and entity disambiguation in Atlas AI.

Verifies:
1. Historical Project Orion propulsion (nuclear pulse propulsion, pusher plate, shock absorbers).
2. Distinction from electromagnetic propulsion (railguns, coilguns).
3. Nuclear thermal propulsion (NERVA, liquid hydrogen heated by reactor core).
4. Ion / Hall-effect propulsion (xenon, electrostatic acceleration, high Isp, low thrust).
5. Chemical rocket propulsion (fuel/oxidizer combustion, de Laval nozzle, high thrust, low Isp).
6. Comparison between nuclear pulse and conventional rocket propulsion.
7. Entity disambiguation between historical aerospace Orion vs user-uploaded documents.
"""
from __future__ import annotations

import pytest
from backend.scientific_grounding import (
    is_historical_orion_query,
    is_scientific_propulsion_query,
    generate_historical_orion_explanation,
    generate_propulsion_comparison,
    resolve_scientific_query,
    PROPULSION_TAXONOMY,
    HISTORICAL_PROJECT_ORION,
)
from backend.intent_router import classify_intent, handle_intent_message


def test_historical_orion_concept_and_mechanics():
    """Verify that historical Project Orion is grounded in nuclear pulse propulsion."""
    explanation = generate_historical_orion_explanation()
    exp_lower = explanation.lower()

    # Core physics must be present
    assert "nuclear pulse propulsion" in exp_lower
    assert "pusher plate" in exp_lower
    assert "shock absorber" in exp_lower
    assert "freeman dyson" in exp_lower or "stanislaw ulam" in exp_lower

    # Negative constraints: must explicitly state it is not electromagnetic or chemical
    assert "not electromagnetic propulsion" in exp_lower
    assert "not nasa's modern orion" in exp_lower


def test_scientific_propulsion_taxonomy_completeness():
    """Verify all 5 propulsion domains are accurately modeled with valid physics."""
    tax = PROPULSION_TAXONOMY
    assert "nuclear_pulse" in tax
    assert "nuclear_thermal" in tax
    assert "chemical_rocket" in tax
    assert "ion_propulsion" in tax
    assert "electromagnetic" in tax

    # Specific impulse and physics checks
    assert "2,000" in tax["nuclear_pulse"]["isp_range"]
    assert "800" in tax["nuclear_thermal"]["isp_range"]
    assert "250" in tax["chemical_rocket"]["isp_range"]
    assert "xenon" in tax["ion_propulsion"]["mechanism"].lower()
    assert "lorentz" in tax["electromagnetic"]["mechanism"].lower()


def test_propulsion_comparison_table():
    """Verify propulsion comparison clearly differentiates nuclear pulse from chemical/thermal."""
    comp = generate_propulsion_comparison("compare nuclear pulse and chemical rocket propulsion")
    comp_lower = comp.lower()

    assert "specific impulse" in comp_lower
    assert "nuclear pulse propulsion" in comp_lower
    assert "chemical rocket propulsion" in comp_lower
    assert "chemical bond energy" in comp_lower or "chemical molecular bond" in comp_lower


@pytest.mark.parametrize("query", [
    "Explain the primary propulsion technology used in Project Orion.",
    "How was Project Orion powered?",
    "What is historical Project Orion?",
    "Tell me about Project Orion propulsion.",
])
def test_historical_orion_query_classification_and_routing(query: str):
    """Verify queries about historical Project Orion are classified as SCIENTIFIC_GROUNDING."""
    assert is_historical_orion_query(query) is True
    assert is_scientific_propulsion_query(query) is True

    intent = classify_intent(query)
    assert intent == "SCIENTIFIC_GROUNDING"

    res = handle_intent_message(query)
    assert res["intent"] == "SCIENTIFIC_GROUNDING"
    assert "Nuclear Pulse Propulsion" in res["response"]
    assert "pusher plate" in res["response"].lower()


def test_entity_disambiguation_user_document_precedence():
    """Verify user-provided documents take precedence when explicitly referenced."""
    # When user says "In my document atlas_orion.txt, what thruster is used?"
    user_query = "In my document atlas_orion.txt, what thruster is used for Project Orion?"
    assert is_historical_orion_query(user_query) is False

    # Also for direct document references
    doc_ref_query = "According to my uploaded file project_orion.txt, who is leading Orion?"
    assert is_historical_orion_query(doc_ref_query) is False


def test_propulsion_queries_dispatch():
    """Verify individual propulsion queries return domain-accurate explanations."""
    q_ntp = "What is nuclear thermal propulsion?"
    res_ntp = resolve_scientific_query(q_ntp)
    assert res_ntp is not None
    assert "Nuclear Thermal Propulsion" in res_ntp["response"]
    assert "de Laval nozzle" in res_ntp["response"] or "liquid hydrogen" in res_ntp["response"].lower()

    q_ion = "Explain ion propulsion"
    res_ion = resolve_scientific_query(q_ion)
    assert res_ion is not None
    assert "Ion Propulsion" in res_ion["response"]
    assert "xenon" in res_ion["response"].lower()

    q_chem = "What is chemical rocket propulsion?"
    res_chem = resolve_scientific_query(q_chem)
    assert res_chem is not None
    assert "Chemical Rocket Propulsion" in res_chem["response"]
    assert "combustion" in res_chem["response"].lower()
