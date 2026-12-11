import json
from pathlib import Path

from finetuning.gen44_dataset_builder import (
    GEN44_ROOT,
    build_gen44_artifacts,
    split_sft_records,
    verify_zero_split_leakage,
)
from finetuning.gen44_schema import (
    GEN44_SFT_CATEGORIES,
    compute_content_hash,
    detect_duplicates,
    strip_metadata_for_training,
    validate_dpo_record,
    validate_sft_record,
)
from finetuning.permanent_benchmark import (
    export_permanent_benchmark_jsonl,
    run_permanent_benchmark,
    score_case,
)
from scripts.teacher_generate_gen44 import generate_teacher_candidates, review_candidate


def _make_sft(rid: str, prompt: str, answer: str, cat: str = "general_assistant"):
    msgs = [{"role": "user", "content": prompt}, {"role": "assistant", "content": answer}]
    return {
        "id": rid,
        "category": cat,
        "source": "unit_test",
        "messages": msgs,
        "quality_status": "approved",
        "metadata": {"source_id": rid, "review_status": "human_reviewed", "content_hash": compute_content_hash(msgs)},
    }


def test_sft_schema_and_metadata_stripping():
    rec = _make_sft("s1", "What is TCP?", "TCP is a reliable transport protocol.", "factual_qa")
    ok, errs = validate_sft_record(rec, require_strict_schema=True)
    assert ok and errs == []

    stripped = strip_metadata_for_training(rec)
    assert list(stripped.keys()) == ["messages"]
    assert "review_status" not in json.dumps(stripped)

    # Reject bad role alternation & empty message & leaked metadata
    bad1 = _make_sft("b1", "hi", "")
    assert validate_sft_record(bad1, require_strict_schema=True)[0] is False

    bad2 = {
        "id": "b2",
        "category": "invalid_cat",
        "messages": [{"role": "user", "content": "q"}, {"role": "user", "content": "q2"}],
        "quality_status": "approved",
        "metadata": {"review_status": "human_reviewed"},
    }
    ok2, errs2 = validate_sft_record(bad2, require_strict_schema=True)
    assert ok2 is False
    assert any("invalid_category" in e for e in errs2)


def test_exact_normalized_and_near_duplicate_detection():
    r1 = _make_sft("1", "Explain how hash tables work in detail", "Hash tables map keys to buckets.")
    r2 = _make_sft("2", "Explain how hash tables work in detail", "Hash tables map keys to buckets.")  # exact
    r3 = _make_sft("3", "  explain   how hash tables WORK in detail ", "Different answer.")  # normalized
    r4 = _make_sft("4", "Explain how hash tables work in detail please", "Another answer.")  # near-dup
    r5 = _make_sft("5", "Explain binary search trees", "BSTs keep keys ordered.")

    res = detect_duplicates([r1, r2, r3, r4, r5], near_dup_threshold=0.80)
    assert res["exact_duplicates"] == 1
    assert res["normalized_prompt_duplicates"] == 1
    assert res["near_duplicates"] == 1
    assert res["unique_count"] == 2


def test_split_reproducibility_and_zero_leakage():
    records = [_make_sft(f"id_{i}", f"Unique question number {i}", f"Answer {i}", GEN44_SFT_CATEGORIES[i % 5]) for i in range(50)]
    t1, v1, e1 = split_sft_records(records, seed=42)
    t2, v2, e2 = split_sft_records(records, seed=42)
    assert [r["id"] for r in t1] == [r["id"] for r in t2]
    assert [r["id"] for r in v1] == [r["id"] for r in v2]
    assert [r["id"] for r in e1] == [r["id"] for r in e2]

    leak = verify_zero_split_leakage(t1, v1, e1)
    assert all(val == 0 for val in leak.values())


def test_dpo_validation_rejects_identical_and_weak_pairs():
    good = {
        "id": "d1",
        "prompt": "What is 2+2?",
        "chosen": "4",
        "rejected": "2+2 equals 5 in standard arithmetic.",
        "category": "calculation_correctness",
        "preference_reason": "Chosen is mathematically accurate.",
        "review_status": "approved",
    }
    assert validate_dpo_record(good)[0] is True

    ident = {**good, "id": "d2", "rejected": "4"}
    ok, errs = validate_dpo_record(ident)
    assert ok is False and "identical_chosen_and_rejected" in errs

    weak = {
        **good,
        "id": "d3",
        "chosen": "Python is a dynamically typed programming language used widely.",
        "rejected": "Python is a dynamically typed programming language used widely!",
    }
    ok_w, errs_w = validate_dpo_record(weak)
    assert ok_w is False and "weak_or_trivial_distinction" in errs_w


def test_gen44_artifacts_and_manifest_exist():
    manifest_path = GEN44_ROOT / "metadata" / "dataset_manifest.json"
    split_path = GEN44_ROOT / "metadata" / "split_manifest.json"
    assert manifest_path.is_file()
    assert split_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    split_man = json.loads(split_path.read_text(encoding="utf-8"))
    assert manifest["dataset_version"] == "gen4.4"
    assert manifest["base_model_target"] == "Qwen/Qwen3-1.7B"
    assert manifest["approved_records"] > 0
    assert all(v == 0 for v in split_man["leakage_check"].values())

    # Dry-run build matches without mutating files
    dry = build_gen44_artifacts(seed=42, dry_run=True)
    assert dry["approved_sft"] == manifest["approved_records"]


def test_teacher_generator_dry_run_budget_and_resume(tmp_path: Path):
    prompts = [
        {"category": "general_assistant", "prompt": "Explain TCP congestion control."},
        {"category": "mathematics", "prompt": "What is 15 * 12?"},
        {"category": "coding_debugging", "prompt": "Write a Python function to reverse a list."},
    ]
    out_file = tmp_path / "candidates.jsonl"

    # Dry run never calls external API or creates output file
    dry = generate_teacher_candidates(prompts, provider="openai", output_path=out_file, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["generated_count"] == 3
    assert not out_file.exists()

    # Budget limit stops before 3rd item (openai est=0.002 -> max_budget=0.004 allows 2)
    calls = []

    def fake_caller(provider, prompt, category, timeout):
        calls.append(prompt)
        return {"text": f"Mock verified response for: {prompt}", "model": "mock-gpt", "provider": provider}

    res1 = generate_teacher_candidates(
        prompts,
        provider="openai",
        output_path=out_file,
        dry_run=False,
        max_budget_usd=0.004,
        teacher_call_fn=fake_caller,
    )
    assert res1["generated_count"] == 2
    assert res1["budget_halted"] is True
    assert len(calls) == 2

    # Resume skips the 2 already-generated prompts and generates only the 3rd
    res2 = generate_teacher_candidates(
        prompts,
        provider="openai",
        output_path=out_file,
        dry_run=False,
        max_budget_usd=0.01,
        resume=True,
        teacher_call_fn=fake_caller,
    )
    assert res2["skipped_existing"] == 2
    assert res2["generated_count"] == 1
    assert len(calls) == 3

    # Verify candidate review workflow moves candidate -> approved
    first_id = json.loads(out_file.read_text(encoding="utf-8").splitlines()[0])["id"]
    approved_p = tmp_path / "approved.jsonl"
    rejected_p = tmp_path / "rejected.jsonl"
    rev = review_candidate(first_id, "approved", candidates_path=out_file, approved_path=approved_p, rejected_path=rejected_p)
    assert rev["decision"] == "approved"
    assert approved_p.is_file()


def test_permanent_benchmark_scoring_and_export(tmp_path: Path):
    assert score_case("instruction_following", {"json_expected": {"ok": True, "count": 3}}, '{"ok": true, "count": 3}') is True
    assert score_case("instruction_following", {"max_words": 5}, "Short valid answer.") is True
    assert score_case("instruction_following", {"max_words": 3}, "This answer has way too many words.") is False

    out_jsonl = tmp_path / "perm.jsonl"
    count = export_permanent_benchmark_jsonl(out_jsonl)
    assert count >= 30

    def mock_gen(msgs, area):
        last = msgs[-1]["content"]
        if "capital of France" in last:
            return "[Paris]"
        if "3x^4" in last:
            return "94"
        if "is_palindrome" in last:
            return "def is_palindrome(s):\n    c = ''.join(ch.lower() for ch in s if ch.isalnum())\n    return c == c[::-1]"
        return "Mock response"

    res = run_permanent_benchmark(mock_gen, areas=["instruction_following", "mathematics", "coding"])
    assert "areas" in res
    assert res["areas"]["mathematics"]["passed"] >= 1
