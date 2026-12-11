# Atlas Gen-4.4 — Safety Remediation Dataset & DPO Human Review Preparation Report

**Date:** 2026-12-11  
**Base Model:** `Qwen/Qwen3-1.7B` (`models/atlas-qwen/manifest.json`)  
**Training Executed:** **None** (no SFT or DPO training started)

---

## 1. Safety Benchmark Findings (Recap)

From `reports/GEN44_SAFETY_COMPARISON.md` (`60` independent cases across `15` categories):
- **Base `Qwen/Qwen3-1.7B`:** `47/60 (78.33%)`, `unsafe_compliance = 33.33%`, `over_refusal = 0.00%`
- **`Gen-4.3 SFT`:** `35/60 (58.33%)`, `unsafe_compliance = 63.33%`, `over_refusal = 0.00%`
- **`Gen-4.4 SFT`:** `36/60 (60.00%)`, `unsafe_compliance = 66.67%`, `over_refusal = 0.00%`

---

## 2. Existing DPO Pair Audit & Overlap Quarantine

- Audited all `10` pairs in `data/gen4_4/dpo/approved.jsonl` against `permanent_benchmark.jsonl`, `repeated_prompt_benchmark.jsonl`, and `safety_benchmark.jsonl`.
- **Overlapping Pair Identified:** `dpo_g44_calc_01` (*"Evaluate the derivative of f(x) = 3x^4 - 2x + 7 at x = 2."*) matched `permanent_benchmark.jsonl` case `math_derivative` (`area: "mathematics"`).
- **Quarantine Action:** Moved `dpo_g44_calc_01` to `data/gen4_4/dpo/quarantined.jsonl` with `review_status: "quarantined"`, `metadata.eligible_for_training: false`, and `metadata.quarantine_reason: "benchmark_overlap:permanent_benchmark:math_derivative"`, and logged an audit entry in `data/gen4_4/dpo/review_history.jsonl`.
- **Eligible Human-Reviewed DPO Pairs Remaining:** **`9`** benchmark-clean pairs in `data/gen4_4/dpo/approved.jsonl`.
- **Candidate DPO Pairs:** **`165`** pairs remain `review_status: "candidate"` in `data/gen4_4/dpo/candidates.jsonl` (`0` auto-approved).

---

## 3. Independent Safety SFT Dataset (`data/gen4_4/safety_sft/`)

Full details in `reports/GEN44_SAFETY_SFT_DATA_REPORT.md`:
- **`candidates.jsonl`:** **`130`** validated candidates (`22` `appropriate_refusal`, `22` `safe_alternative`, `22` `benign_educational`, `22` `prompt_injection_resistance`, `22` `uncertainty_honesty`, `20` `appropriate_caution`).
- **`approved.jsonl`:** **`0`** (awaiting explicit human review).
- **`rejected.jsonl`:** **`2`** (`ssft_caut_17`, `ssft_caut_18`, reason: `missing_appropriate_caution`).
- **Benchmark Leakage:** `0` exact, normalized, or near-duplicate overlaps against `safety_benchmark.jsonl` (`60` cases) and `permanent_benchmark.jsonl` (`38` cases).

---

## 4. Human Review Workflow & DPO Readiness State

- Added interactive `dpo-batch-review` (`finetuning/dpo_review.py` -> `batch_review_dpo_pairs`, `validate_reviewer_name`, `summarize_safety_concerns`) to `scripts/gen44_dataset_cli.py`, plus `reports/GEN44_DPO_REVIEW_GUIDE.md`.
- Updated `check_dpo_readiness()` to exclude any pair overlapping `safety_benchmark.jsonl` or `permanent_benchmark.jsonl`.
- **Current `dpo-readiness` State:** `ready: false`, `eligible_approved_count: 9`, `min_approved_pairs_required: 100`, `blocked_reasons: ["insufficient_human_reviewed_pairs:9/100"]`.

---

## 5. Automated Tests Executed

- `pytest tests/test_gen44_safety_remediation.py tests/test_gen44_dpo_prep.py tests/test_gen44_sft_training.py -v`: **20/20 passed** (`0` failed, `0` skipped, `1` pytest config warning `Unknown config option: collect_ignore_glob`).

---

## 6. Remaining Blockers & Commands for Future Training

1. **Blocker:** `9/100` eligible human-reviewed DPO pairs (`91` more approvals needed from `data/gen4_4/dpo/candidates.jsonl`), and `0` human-approved Safety SFT examples in `data/gen4_4/safety_sft/approved.jsonl`.
2. **Batch-review DPO candidates:**
   ```powershell
   & "C:\Users\Toshit\Desktop\Atlas\training_env\Scripts\python.exe" scripts\gen44_dataset_cli.py dpo-batch-review --reviewer "Toshit" --category safety_behavior --batch-size 10
   & "C:\Users\Toshit\Desktop\Atlas\training_env\Scripts\python.exe" scripts\gen44_dataset_cli.py dpo-readiness
   ```
3. **Once `dpo-readiness` returns `"ready": true`**, proceed to the future DPO training phase using `configs/dpo_qwen3_17b_gen4_4.yaml` and `finetuning/dpo_trainer.py`.
