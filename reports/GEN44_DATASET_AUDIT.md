# Atlas Gen-4.4 — Existing Dataset Audit

Audited without modifying or overwriting any original Gen-2, Gen-3, Gen-4, or Gen-4.3 datasets.

---

## 1. Existing Dataset Inventory & Counts

| File | Format | Total Rows | Usable Rows | Empty / Malformed | Exact Duplicates | Categories |
|---|---|---:|---:|---:|---:|---:|
| `data/raw/atlas_identity.jsonl` | SFT JSONL | 14 | 14 | 0 | 0 | 5 |
| `data/raw/curated_domain_seed.jsonl` | SFT JSONL | 8 | 8 | 0 | 0 | 6 |
| `data/processed/train.jsonl` (Gen-2) | SFT JSONL | 279 | 279 | 0 | 0 | 13 |
| `data/processed/eval.jsonl` (Gen-2) | SFT JSONL | 32 | 32 | 0 | 0 | 9 |
| `data/processed/train_gen3.jsonl` (Gen-3) | SFT JSONL | 315 | 315 | 0 | 0 | 14 |
| `data/processed/eval_gen3.jsonl` (Gen-3) | SFT JSONL | 35 | 35 | 0 | 0 | 7 |
| `data/processed/train_gen4.jsonl` (Gen-4) | SFT JSONL | 338 | 338 | 0 | 0 | 18 |
| `data/processed/eval_gen4.jsonl` (Gen-4) | SFT JSONL | 37 | 37 | 0 | 0 | 10 |
| `data/processed/train_gen4_3.jsonl` (Gen-4.3) | SFT JSONL | 313 | 313 | 0 | 0 | 21 |
| `data/processed/eval_gen4_3.jsonl` (Gen-4.3) | SFT JSONL | 34 | 34 | 0 | 0 | 10 |
| `data/processed/dpo_gen4_3.jsonl` (Gen-4.3) | DPO JSONL | 4 | 4 | 0 | 0 | 1 (`uncategorized`) |

---

## 2. Leakage, Duplicate & Quality Findings
- **Gen-4.3 Train/Eval Leakage**: `0` exact message-fingerprint overlaps; **`1` normalized user-prompt overlap** between `train_gen4_3.jsonl` and `eval_gen4_3.jsonl` (revalidated).
- **Gen-4.3 DPO Preference Quality**: `4` pairs total; `0` identical chosen/rejected pairs; **`1` weak/ambiguous pair** flagged by token-overlap/length check; all `4` lack explicit `category` and `preference_reason` metadata.
- **Cross-Generation Overlap**: `train_gen3.jsonl`, `train_gen4.jsonl`, and `train_gen4_3.jsonl` are cumulative extensions of `train.jsonl` (`data/raw/atlas_identity.jsonl`, `data/raw/curated_domain_seed.jsonl`, and curated exemplars from `scripts/curate_training_mixture*.py`). Merging generations without prompt-level deduplication would introduce duplicates.
- **Provenance & Licensing**:
  - `data/raw/atlas_identity.jsonl`, `data/raw/curated_domain_seed.jsonl`, and `scripts/curate_training_mixture*.py` exemplars are project-curated.
  - External Hugging Face mixture components in `finetuning/config.py` (`TULU3_COMPONENT_LICENSES` and `DATASET_LICENSE_PROFILES`) carry documented per-component licenses (`apache-2.0`, `cc-by-4.0`, `mit`, `odc-by`, plus `non_commercial` / `gated` / `unclear` blockers).
  - Older `train.jsonl` / `train_gen4.jsonl` records lack per-row `id`, `source`, `quality_status`, and `metadata.review_status` fields; provenance for records without explicit `source` fields is marked `unknown` rather than invented.
- **Key Limitations**:
  - Small evaluation sets (`32`–`37` rows) and tiny DPO pilot (`4` pairs).
  - Missing standardized schema fields (`id`, `source`, `quality_status`, `metadata`) in pre-Gen-4.4 files.
  - Safety, RAG/document grounding, summarization, and general multi-turn coverage are underrepresented relative to Gen-4.4 targets.
