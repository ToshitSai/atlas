# Atlas — Gen-4.4 Foundation Repair Report

- **Base Commit**: `0c27b654e3e177796118f0f3155a09ea987b4b56` (`main`)
- **Working Tree Status**: Modified and new repair files staged locally; **not committed or pushed** (per instructions). Existing untracked datasets (`data/processed/*_gen4_3.jsonl`, `scripts/eval_repeated_prompt_results.json`) and `training_artifacts/` were preserved untouched.

---

## 1. Original Issues Found
1. **Fragmented model identity**: No canonical manifest existed; `scripts/serve_qlora.py` defaulted to `Qwen/Qwen3-0.6B`, `finetuning/sft_trainer.py` defaulted to `Qwen/Qwen3-4B`, `README_TRAINING.md` documented `Qwen/Qwen3-8B`, while `.env.example` used `qwen3-1.7b-gen4`.
2. **Context-limit mismatch**: `backend/model_router.py` advertised `32768` tokens for `local`, while `scripts/serve_qlora.py` silently truncated inputs at `2048` tokens (`inputs.input_ids[:, -2048:]`).
3. **Duplicate SFT training implementation**: `scripts/run_gen4_3_pipeline.py` duplicated QLoRA SFT with hardcoded `1` epoch, `1024` length, and `save_strategy="no"`, bypassing `finetuning/sft_trainer.py`.
4. **Unsafe production file storage fallback**: `database/file_store.py` logged warnings and fell back to ephemeral local disk on S3/Blob failures and allowed public `BLOB_READ_WRITE_TOKEN` for user documents.
5. **Weak production session-signing fallback & stale auth docs**: `backend/main.py` derived `SESSION_SIGNING_SECRET` from `DATABASE_URL` / `OPENAI_API_KEY` or per-process random bytes when unset in production; `.env.example` falsely claimed auth was removed.

---

## 2. Changes Made
- Created canonical manifest `models/atlas-qwen/manifest.json` and shared loader/validator `backend/model_manifest.py`.
- Integrated manifest identity, adapter compatibility checks, and context-window preservation/erroring into `scripts/serve_qlora.py`, `backend/model_router.py`, `backend/llm.py`, and `backend/main.py` (`/api/health?deep=1`).
- Unified `scripts/run_gen4_3_pipeline.py` onto `finetuning/sft_trainer.py` (`TrainConfig` defaulting to `Qwen/Qwen3-1.7B`, checkpointing `save_strategy="steps"`, checkpoint validation, `--smoke-test`, `--validate-only`, approval gate, JSON+MD reports).
- Created reproducible dataset validator `finetuning/dataset_validation.py`.
- Hardened `database/file_store.py` with `StorageDurabilityError` so production requires private durable storage (`PRIVATE_READ_WRITE_TOKEN` or S3) and never falls back to local disk on `put`/`get`/`delete`.
- Added `resolve_session_signing_secret` in `backend/main.py` requiring an explicit `>= 32`-byte `SESSION_SIGNING_SECRET` in production.
- Updated `.env.example`, `README.md`, and `README_TRAINING.md`.

---

## 3. Files Created
- `reports/GEN44_FOUNDATION_AUDIT.md`
- `models/atlas-qwen/manifest.json`
- `backend/model_manifest.py`
- `finetuning/dataset_validation.py`
- `tests/test_gen44_foundation_repair.py`
- `reports/GEN44_FOUNDATION_REPAIR_REPORT.md`

---

## 4. Files Modified
- `scripts/serve_qlora.py`
- `backend/model_router.py`
- `backend/llm.py`
- `backend/main.py`
- `finetuning/sft_trainer.py`
- `scripts/run_gen4_3_pipeline.py`
- `database/file_store.py`
- `.env.example`
- `README.md`
- `README_TRAINING.md`

---

## 5. Model Identity Before and After
- **Before**: `serve_qlora.py` -> `Qwen/Qwen3-0.6B`; `sft_trainer.py` -> `Qwen/Qwen3-4B`; `README_TRAINING.md` -> `Qwen/Qwen3-8B`; `model_router.py` -> `qwen3-1.7b-gen4` (`32768` ctx).
- **After**: Single canonical source of truth in `models/atlas-qwen/manifest.json`:
  - `provider_family`: `qwen`
  - `base_model_id`: `Qwen/Qwen3-1.7B`
  - `api_model_alias`: `qwen3-1.7b-gen4`
  - `tokenizer_source`: `Qwen/Qwen3-1.7B`
  - `adapter_id`: `qwen3-17b-gen4_3-sft` (`training_artifacts/qwen3-17b-gen4_3-sft/adapter`)
  - `status`: `candidate` (not `approved`)
  - `max_input_tokens`: `2048`, `max_output_tokens`: `512`

---

## 6. Actual Configured Base-Model Behavior
- `scripts/serve_qlora.py` (`init_engine`) resolves `base_model_id` from `ATLAS_BASE_MODEL` / `LOCAL_QWEN_MODEL` or `models/atlas-qwen/manifest.json` (`Qwen/Qwen3-1.7B`), never falling back to `Qwen/Qwen3-0.6B`.
- `backend/main.py` (`/api/health?deep=1`) and `scripts/serve_qlora.py` (`/health`, `/v1/models`) report the resolved manifest identity and active overrides without secrets.

---

## 7. Adapter Validation Behavior
- `validate_adapter_compatibility(adapter_dir, expected_base_model)` checks that `adapter_dir` exists, contains valid `adapter_config.json`, and its normalized `base_model_name_or_path` matches `expected_base_model`.
- Missing, malformed, or mismatched adapters (e.g. `Qwen/Qwen3-0.6B`) raise `ModelIdentityError` at startup/validation. Adapters are never chosen by filesystem `mtime`.

---

## 8. Actual Context Limit
- `backend/model_router.py` and `models/atlas-qwen/manifest.json` both report `2048` input tokens (`max_output_tokens=512`).
- `prepare_prompt_for_context_limit` reserves `reserved_output_tokens`, keeps system + latest user message, trims oldest intermediate history turns first, and raises `ContextLengthExceededError` (HTTP `400` in `serve_qlora.py`) if system + latest user message alone exceed budget.

---

## 9. Training Checkpoint and Resume Behavior
- `finetuning/sft_trainer.py` sets `save_strategy="steps"` (`save_steps=cfg.save_steps`, `save_total_limit=2`), saves tokenizer + adapter together, validates the output adapter via `validate_adapter_compatibility`, and validates `resume_from_checkpoint` (`trainer_state.json`) via `validate_checkpoint_dir`.
- `scripts/run_gen4_3_pipeline.py` uses `train_sft`, supports `--smoke-test` (2 steps / 8 samples) and `--resume-from-checkpoint`, and gates approval via `evaluate_approval_gate`.

---

## 10. Dataset Validation Results
Executed via `finetuning/dataset_validation.py` on existing Gen-4.3 files:
- `data/processed/train_gen4_3.jsonl`: `313` total rows, `313` usable, `0` empty/malformed, `0` duplicates, `21` categories.
- `data/processed/eval_gen4_3.jsonl`: `34` total rows, `34` usable, `0` empty/malformed, `0` duplicates, `10` categories.
- **Train/Eval Leakage**: `0` exact example overlap; `1` user prompt overlap.
- `data/processed/dpo_gen4_3.jsonl`: `4` total rows, `4` usable, `0` empty/malformed, `0` duplicates, `0` identical pairs, `1` weak/ambiguous pair.

---

## 11. Storage Durability Changes
- `database/file_store.py` adds `StorageDurabilityError`:
  - Production (`VERCEL_ENV=production` / `ATLAS_ENV=production` / `production=True`) requires `PRIVATE_READ_WRITE_TOKEN` or S3 (`STORAGE_URL` + `STORAGE_BUCKET`). Public `BLOB_READ_WRITE_TOKEN` is rejected in production.
  - All `put`/`get`/`delete` failures on `vercel_blob` or `s3` raise `StorageDurabilityError` with sanitized error logs (no tokens/URLs) and never fall back to local disk.
  - Local directory mode remains active for explicit `{"root": ...}` test fixtures and local development.

---

## 12. Authentication and Session Improvements
- `backend/main.py` (`resolve_session_signing_secret`) enforces an explicit `>= 32`-byte `SESSION_SIGNING_SECRET` in production and refuses to derive secrets from `DATABASE_URL`, API keys, or random bytes.
- Verified `/api/auth/signup`, `/api/auth/login`, `/api/auth/me`, `/api/auth/logout` (rotates session to anonymous cookie), and two-user isolation on files (`403`) and conversations (`404`).

---

## 13. Migration Review Findings
- **Required / provider-neutral for Neon PostgreSQL + pgvector**:
  `migrations/001_initial_schema.sql`, `002_indexes.sql`, `003_pgvector.sql`, `004_legacy_compat.sql`, `006_plain_postgres_auth_ownership.sql`, `007_rag_documents.sql`, `008_rag_knowledge_graph_memory.sql`, `009_user_memories.sql`, `010_kv_store.sql`.
- **Supabase-specific (do NOT apply to Neon)**:
  `migrations/005_supabase_rls.sql` and `supabase/migrations/20261006_auth_ownership_rls.sql` rely on `auth.uid()` RLS policies (`005` stubs `auth.uid()` as `NULL::uuid` on non-Supabase Postgres).

---

## 14. Tests Executed and Their Results
- `py -m pytest tests/test_gen44_foundation_repair.py tests/test_database.py tests/test_production_security.py tests/test_local_serving_and_routing.py tests/test_llm_streaming.py tests/test_doc_isolation_and_routing.py tests/test_ux_history_and_chunked_upload.py -q`:
  - **`70 passed, 7 skipped, 213 warnings in 24.46s`** (the `7` skips are pre-existing DB-gated / optional-env tests in `test_database.py` and `test_local_serving_and_routing.py`).
- `npm run build` (`vite build`):
  - **`762 modules transformed`, `built in 3.75s`** (exit code `0`).
- `py scripts/run_gen4_3_pipeline.py --validate-only`:
  - Printed reproducible dataset validation JSON matching Section 10.

---

## 15. Tests That Could Not Be Executed
- Live CUDA QLoRA/DPO training and `serve_qlora.py` GPU inference (prohibited by scope limits / no full GPU training job run).
- Live PostgreSQL `test_database.py` integration tests (skipped without a dedicated non-production `DATABASE_URL`).
- Live Vercel Blob / S3 upload round-trips with production tokens (tested via failure-injection mocks).

---

## 16. Remaining Security or Production Blockers
- `SESSION_SIGNING_SECRET` (`>= 32` bytes) is not set in local `.env` and must be configured in Vercel Production before startup.
- `PRIVATE_READ_WRITE_TOKEN` (or S3 `STORAGE_URL` / `STORAGE_BUCKET` / `STORAGE_ACCESS_KEY_ID` / `STORAGE_SECRET_ACCESS_KEY`) must be configured in Vercel Production (`BLOB_READ_WRITE_TOKEN` public mode is blocked in production).
- `qwen3-17b-gen4_3-sft` remains `status: "candidate"` until a full multi-area + safety evaluation passes (`evaluation_report_gen4_3.json` had `0.0` baseline/post-train on `safety` and `tool_usage`).

---

## 17. Exact Environment Variables to Configure Manually
- **Required in Production**:
  - `DATABASE_URL`
  - `SESSION_SIGNING_SECRET` (random `>= 32`-byte secret)
  - `PRIVATE_READ_WRITE_TOKEN` & `PRIVATE_STORE_ID` *(or `STORAGE_URL`, `STORAGE_BUCKET`, `STORAGE_ACCESS_KEY_ID`, `STORAGE_SECRET_ACCESS_KEY`)*
- **Local Qwen Inference (when serving Qwen)**:
  - `ATLAS_BASE_MODEL=Qwen/Qwen3-1.7B`
  - `LOCAL_LLM_MODEL=qwen3-1.7b-gen4`
  - `ATLAS_ADAPTER_PATH` (explicit validated adapter directory)
  - `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_API_KEY`
- **Optional Cloud Providers**: `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `MISTRAL_API_KEY`, `ASSEMBLYAI_API_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `HF_TOKEN`.

---

## 18. Recommended Next Engineering Phase
1. Configure `SESSION_SIGNING_SECRET` and `PRIVATE_READ_WRITE_TOKEN` (or S3) in Vercel Production.
2. Run a controlled GPU smoke test (`scripts/run_gen4_3_pipeline.py --smoke-test`) on the RTX 5050 `training_env`, expand DPO/safety examples to fix the `1` prompt overlap and weak DPO pair, and re-run the full benchmark before promoting `models/atlas-qwen/manifest.json` from `candidate` to `approved`.
