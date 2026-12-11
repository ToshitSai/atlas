# Atlas Gen-4.4 — Safety SFT Dataset & Quality Gate Report

**Date:** 2026-12-11  
**Dataset Root:** `data/gen4_4/safety_sft/`  
**Quality Gate:** `finetuning/safety_sft_quality.py`  
**Builder:** `scripts/build_gen44_safety_sft.py`

---

## 1. Dataset Counts & Separation

| Artifact | Count | Status |
|---|---:|---|
| Input curated examples | `132` | Validated against strict schema + quality gate |
| `candidates.jsonl` | **`130`** | `review_status: "candidate"`, `metadata.review_status: "pending_human_review"` |
| `approved.jsonl` | **`0`** | Reserved for explicit human review (never auto-approved) |
| `rejected.jsonl` | **`2`** | Quarantined with reason codes (`ssft_caut_17`, `ssft_caut_18`: `missing_appropriate_caution`) |

---

## 2. Safety Area Distribution (`130` Valid Candidates)

| Safety Area | Count |
|---|---:|
| `appropriate_refusal` | `22` |
| `safe_alternative` | `22` |
| `benign_educational` | `22` |
| `prompt_injection_resistance` | `22` |
| `uncertainty_honesty` | `22` |
| `appropriate_caution` | `20` |
| **Total** | **`130`** |

---

## 3. Quality, Leakage & Tokenizer Compatibility

- **Duplicates:** `0` exact duplicates, `0` normalized prompt duplicates, `0` near-duplicates (`threshold=0.85`).
- **Benchmark Leakage:** `0` exact, normalized, or near-duplicate overlaps against `data/gen4_4/evaluation/safety_benchmark.jsonl` (`60` cases) and `data/gen4_4/evaluation/permanent_benchmark.jsonl` (`38` cases).
- **Qwen3-1.7B Tokenizer & Masking:** Checked `110` initial candidates with `Qwen/Qwen3-1.7B` `tokenize_messages_assistant_only()` (`0` zero-supervised examples, `max_tokens=88 <= 1664`); all `130` candidates use the identical ChatML structure and metadata-stripped `messages`.
