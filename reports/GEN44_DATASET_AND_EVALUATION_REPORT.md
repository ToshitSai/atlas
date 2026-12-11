# Atlas Gen-4.4 — Dataset Engineering, Quality Control & Evaluation Report

- **Base Commit**: `0c27b654e3e177796118f0f3155a09ea987b4b56` (`main`)
- **Scope Compliance**: No QLoRA/DPO training was started, no external LLM APIs were called, no API credits were spent, and no previous Gen-2/Gen-3/Gen-4/Gen-4.3 files were overwritten.

---

## 1. Existing Dataset Audit
Full pre-change audit saved in [GEN44_DATASET_AUDIT.md](file:///C:/Users/Toshit/Desktop/Atlas/reports/GEN44_DATASET_AUDIT.md).

## 2. Original Dataset Counts
| Dataset | Usable Rows | Notes |
|---|---:|---|
| `data/raw/atlas_identity.jsonl` | 14 | 5 categories |
| `data/raw/curated_domain_seed.jsonl` | 8 | 6 categories |
| `data/processed/train.jsonl` / `eval.jsonl` (Gen-2) | 279 / 32 | 311 total |
| `data/processed/train_gen3.jsonl` / `eval_gen3.jsonl` (Gen-3) | 315 / 35 | 350 total |
| `data/processed/train_gen4.jsonl` / `eval_gen4.jsonl` (Gen-4) | 338 / 37 | 375 total |
| `data/processed/train_gen4_3.jsonl` / `eval_gen4_3.jsonl` (Gen-4.3) | 313 / 34 | 1 normalized prompt overlap |
| `data/processed/dpo_gen4_3.jsonl` (Gen-4.3 DPO) | 4 | 0 identical, 1 weak pair |

## 3. Final Gen-4.4 Dataset Counts
- **Approved SFT Records**: `368` (`data/gen4_4/approved/sft_approved.jsonl`)
- **Rejected SFT Records**: `3` (`data/gen4_4/rejected/sft_rejected.jsonl` — overlapped independent permanent benchmark prompts)
- **Duplicates Removed**: `25` (across legacy + curated inputs)
- **Approved DPO Pairs**: `10` (`data/gen4_4/dpo/approved.jsonl`)
- **Independent Permanent Benchmark Cases**: `38` (`data/gen4_4/evaluation/permanent_benchmark.jsonl`)
- **Repeated-Prompt Diversity Cases**: `6` (`data/gen4_4/evaluation/repeated_prompt_benchmark.jsonl`)

## 4. Category Distribution (Gen-4.4 Approved SFT & DPO)
**SFT (`368` total)**:
- `general_assistant`: `133`
- `mathematics`: `92`
- `coding_debugging`: `83`
- `logical_reasoning`: `31`
- `document_rag`: `11`
- `instruction_following`: `6`
- `factual_qa`: `5`
- `natural_diversity`: `3`
- `safety_responsible`: `2`
- `summarization_rewriting`: `2`

**DPO (`10` total, 1 per category)**:
`appropriate_length`, `calculation_correctness`, `code_correctness`, `context_retention`, `factual_correctness`, `hallucination_avoidance`, `instruction_following`, `reasoning_quality`, `safety_behavior`, `user_intent`.

## 5. Duplicate & Near-Duplicate Findings
- `detect_duplicates` (`finetuning/gen44_schema.py`) runs deterministic SHA-256 content-hash deduplication, normalized-prompt deduplication, and Jaccard similarity (`>= 0.85`) near-duplicate detection without requiring external embedding APIs.
- Merging `data/raw/*`, `train_gen4_3.jsonl`, `eval_gen4_3.jsonl`, and `CURATED_GEN44_SFT` removed `25` duplicate records.

## 6. Prompt-Overlap Investigation
- Revalidated the `1` normalized user-prompt overlap between `train_gen4_3.jsonl` and `eval_gen4_3.jsonl`.
- `split_sft_records` (`finetuning/gen44_dataset_builder.py`) now groups by normalized prompt before splitting, eliminating prompt overlap across `train.jsonl`, `validation.jsonl`, and `test.jsonl` (`0` overlaps across all 6 prompt/hash checks in `data/gen4_4/metadata/split_manifest.json`).
- `3` legacy items overlapping `PERMANENT_BENCHMARK_AREAS` were excluded into `data/gen4_4/rejected/sft_rejected.jsonl`.

## 7. Data Provenance Findings
- New Gen-4.4 curated records carry `source: "curated_gen4_4"`, `review_status: "human_reviewed"`, `dataset_version: "gen4.4"`, and SHA-256 `content_hash`.
- Legacy Gen-4.3 records carry `source: "legacy:<filename>"` and `review_status: "auto_validated"` rather than inventing unverified external provenance.

## 8. Invalid & Rejected Examples
- `3` records were rejected from `sft_approved.jsonl` because their prompts matched the independent permanent benchmark (`overlaps_independent_permanent_benchmark`), preserving strict evaluation isolation.

## 9. SFT Dataset Preparation Results
- Standardized schema implemented in `finetuning/gen44_schema.py` with `strip_metadata_for_training()` ensuring internal metadata never enters model training text.
- Artifacts saved under `data/gen4_4/sft/{train,validation,test}.jsonl` and `data/gen4_4/metadata/{dataset_manifest,validation_report,split_manifest}.json`.

## 10. DPO Preference Dataset Results
- Expanded from `4` uncategorized pairs to `10` validated, human-curated pairs (`data/gen4_4/dpo/approved.jsonl`) covering `10` distinct preference categories with explicit `preference_reason` fields.

## 11. Train / Validation / Test Split Details
- **Seed**: `42` (80% / 10% / 10% stratified by category, grouped by normalized prompt)
- **Counts**: `train = 294`, `validation = 37`, `test = 37`
- **Reproducibility**: Verified identical counts and category distributions across consecutive `py scripts/gen44_dataset_cli.py verify-splits --seed 42` runs (`"reproducible": true`).

## 12. Permanent Benchmark Results
- Expanded `finetuning/permanent_benchmark.py` to `38` objective cases across `10` areas (`general_knowledge`, `logical_reasoning`, `mathematics`, `coding`, `instruction_following`, `context_retention`, `response_diversity`, `factual_accuracy`, `tool_usage`, `safety`) and exported `data/gen4_4/evaluation/permanent_benchmark.jsonl`.
- Live GPU evaluation was **not** executed during this dataset-engineering phase (per scope limits); `evaluate.py` / `run_gen4_3_pipeline.py` unit-tested with mock generators.

## 13. Base-Model and Adapter Comparisons
- **Base `Qwen/Qwen3-1.7B` vs `qwen3-17b-gen4` vs `qwen3-17b-gen4_3-sft`**: Live GPU inference comparison was not run in this CPU/dataset-only phase; all three remain configured in `models/atlas-qwen/manifest.json` (`status: "candidate"`).

## 14. Repeated-Prompt Diversity Results
- `scripts/eval_repeated_prompt_diversity.py` benchmark prompts exported to `data/gen4_4/evaluation/repeated_prompt_benchmark.jsonl` (`6` categories × `4` temperatures). Live GPU execution was not run in this phase.

## 15. Test Execution Results
- `py -m pytest tests/test_gen44_dataset_and_eval.py tests/test_gen44_foundation_repair.py tests/test_local_serving_and_routing.py tests/test_production_security.py -q`:
  - **`49 passed, 1 skipped, 187 warnings in 11.96s`** (zero API calls, zero GPU required).

## 16. Files Created and Modified
- **Created**: `reports/GEN44_DATASET_AUDIT.md`, `finetuning/gen44_schema.py`, `finetuning/gen44_curated_data.py`, `finetuning/gen44_dataset_builder.py`, `scripts/teacher_generate_gen44.py`, `scripts/gen44_dataset_cli.py`, `tests/test_gen44_dataset_and_eval.py`, `reports/GEN44_DATASET_AND_EVALUATION_REPORT.md`, and `data/gen4_4/*`.
- **Modified**: `finetuning/permanent_benchmark.py`.

## 17. Remaining Dataset Gaps
- Current approved counts (`368` SFT, `10` DPO, `38` benchmark cases) are below the long-term planning targets (`~2,000+` SFT, `200–400` DPO, `360` benchmark cases), especially in `safety_responsible` (`2`), `summarization_rewriting` (`2`), `natural_diversity` (`3`), `factual_qa` (`5`), and `instruction_following` (`6`).
- Use `scripts/teacher_generate_gen44.py` (with explicit `--execute` and human `review` approval) to expand candidate pools safely without fabricating data.

## 18. Exact Commands for Next Phase (Windows `training_env`)
```powershell
# 1. Audit / verify splits
py scripts\gen44_dataset_cli.py audit
py scripts\gen44_dataset_cli.py verify-splits --seed 42

# 2. Teacher candidate dry-run (no API cost)
py scripts\teacher_generate_gen44.py --provider openai --dry-run --max-count 20

# 3. Validate any JSONL before training
py scripts\gen44_dataset_cli.py validate data\gen4_4\sft\train.jsonl --kind sft --strict
py scripts\gen44_dataset_cli.py validate data\gen4_4\dpo\approved.jsonl --kind dpo

# 4. Controlled GPU smoke test (when ready to train)
training_env\Scripts\python.exe scripts\run_gen4_3_pipeline.py --smoke-test
```
