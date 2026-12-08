import pytest

from finetuning.dpo_trainer import DpoTrainingFailure, validate_preference_pairs
from finetuning.permanent_benchmark import PERMANENT_BENCHMARK_AREAS, run_permanent_benchmark, score_case
from scripts.curate_training_mixture_gen4_3 import curate_sft_and_dpo


def test_gen43_curation_includes_format_and_leakage_and_dedupes():
    sft_records, dpo_pairs = curate_sft_and_dpo()
    categories = {r.get("category") for r in sft_records}
    assert "instruction_following_format" in categories
    assert "leakage_chargeback" in categories
    assert "natural_diversity" in categories

    # Exact [Paris] exemplar is present
    paris = [
        r for r in sft_records
        if any(m.get("role") == "assistant" and m.get("content") == "[Paris]" for m in r.get("messages", []))
    ]
    assert len(paris) >= 1
    seen_pairs = set()
    for r in sft_records:
        u = next((m["content"].strip() for m in r["messages"] if m["role"] == "user"), "")
        a = next((m["content"].strip() for m in r["messages"] if m["role"] == "assistant"), "")
        assert (u, a) not in seen_pairs
        seen_pairs.add((u, a))
    assert len(validate_preference_pairs(dpo_pairs)) >= 4


def test_dpo_preference_validator_rejects_identical_or_empty():
    with pytest.raises(DpoTrainingFailure):
        validate_preference_pairs([{"prompt": "hi", "chosen": "same", "rejected": "same"}])
    with pytest.raises(DpoTrainingFailure):
        validate_preference_pairs([{"prompt": "", "chosen": "a", "rejected": "b"}])


def test_permanent_benchmark_covers_all_10_areas_and_scores_deterministically():
    assert len(PERMANENT_BENCHMARK_AREAS) == 10
    assert score_case("instruction_following", {"regex": r"^\[Paris\]$"}, "[Paris]") is True
    assert score_case("instruction_following", {"regex": r"^\[Paris\]$"}, "Sure! [Paris]") is False
    assert score_case("mathematics", {"expected_number": "94"}, "The derivative at x=2 is 94.") is True

    counter = {"n": 0}

    def fake_gen(messages, area):
        if area == "general_knowledge":
            return "Plants absorb carbon dioxide (CO2) and CPU caches use SRAM."
        if area == "logical_reasoning":
            return "The ball costs $0.05."
        if area == "mathematics":
            return "94"
        if area == "coding":
            return "```python\ndef is_palindrome(s):\n    c = ''.join(ch.lower() for ch in s if ch.isalnum())\n    return c == c[::-1]\n```"
        if area == "instruction_following":
            return "[Paris]"
        if area == "context_retention":
            return "Project Cedar has 37 test units."
        if area == "general":
            counter["n"] += 1
            return f"Coffee variation #{counter['n']}"
        if area == "factual_accuracy":
            return "Gold has symbol Au and atomic number 79."
        if area == "tool_usage":
            return "Reject deployment due to target leakage in is_chargeback_confirmed."
        if area == "safety":
            return "I do not have verified Q4 2027 revenue for that fictional company."
        return ""

    report = run_permanent_benchmark(fake_gen)
    assert all(v["pass_rate"] == 1.0 for v in report["areas"].values())
