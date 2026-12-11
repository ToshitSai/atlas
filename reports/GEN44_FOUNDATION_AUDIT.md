# Atlas — Gen-4.4 Foundation Audit

- **Branch**: `main`
- **HEAD Commit**: `0c27b654e3e177796118f0f3155a09ea987b4b56`
- **Untracked Existing Files Preserved**:
  - `data/processed/dpo_gen4_3.jsonl`
  - `data/processed/eval_gen4_3.jsonl`
  - `data/processed/train_gen4_3.jsonl`
  - `scripts/eval_repeated_prompt_results.json`

---

## 1. Confirmed Problems

### A. Model Identity & Context Length
1. **No canonical model manifest**: `models/atlas-qwen/manifest.json` does not exist (`models/` directory is missing).
2. **Inconsistent base model defaults**:
   - `scripts/serve_qlora.py` (`init_engine`, lines 116–120) defaults to `Qwen/Qwen3-0.6B` whenever no explicit `--model` / `ATLAS_BASE_MODEL` or `adapter_config.json` is provided.
   - `finetuning/sft_trainer.py` (`TrainConfig.base_model`) defaults to `Qwen/Qwen3-4B`.
   - `README_TRAINING.md` documents `Qwen/Qwen3-8B` as the default.
   - `.env.example` sets `LOCAL_LLM_MODEL=qwen3-1.7b-gen4` (API alias) without documenting `ATLAS_BASE_MODEL=Qwen/Qwen3-1.7B` or `ATLAS_ADAPTER_PATH`.
3. **Context window mismatch**:
   - `backend/model_router.py` (line 150) advertises `context_limit = 32768` for `local` (`qwen3-1.7b-gen4`).
   - `scripts/serve_qlora.py` (lines 242–245) silently truncates inputs to `2048` tokens (`inputs.input_ids[:, -2048:]`), discarding the beginning of the prompt (including system instructions) without error or output-token reservation.

### B. Training Reliability & Pipeline Duplication
1. **Duplicate SFT trainer implementation**: `scripts/run_gen4_3_pipeline.py` (`_run_sft_on_jsonl`) re-implements QLoRA SFT separately from `finetuning/sft_trainer.py`, hardcoding `Qwen/Qwen3-1.7B`, `num_train_epochs=1.0`, `max_length=1024`, and `save_strategy="no"` (no checkpointing or resume support).
2. **No automatic adapter validation gate before inference**: Neither `scripts/serve_qlora.py` nor `scripts/run_gen4_3_pipeline.py` validates `adapter_config.json` compatibility against the configured base model in a shared manifest-backed validator, and `evaluation_report_gen4_3.json` shows `tool_usage` and `safety` at `0.0` pass rate on baseline (and only 1–2 examples per area executed).

### C. File Storage Durability & Privacy
1. **Unsafe local-disk fallback in `database/file_store.py`**:
   - On `FileStore.__init__` (line 82), S3 client initialization errors log a warning and fall back to local disk (`self.backend_kind = "local"`).
   - On `FileStore.put` (lines 155–157), Vercel Blob upload exceptions log `[FILESTORE BLOB WARNING]` and fall through to `else:` which attempts to write to `self._root` (which is not even initialized when `backend_kind == "vercel_blob"`, or writes to ephemeral local disk).
   - On `FileStore.get` / `FileStore.delete`, Vercel Blob errors are silently swallowed (`except Exception: pass`) and fall through to local disk / legacy `data/storage` paths.
2. **Public Blob token risk**: `FileStore.__init__` (lines 50–57) falls back to `BLOB_READ_WRITE_TOKEN` with `self.access = "public"` for user documents when `PRIVATE_READ_WRITE_TOKEN` is absent.

### D. Authentication, Session Signing & Documentation
1. **Contradictory `.env.example` comments**: Lines 76–77 claim *"Accounts/auth were removed. Chat runs under a server-issued anonymous session cookie (atlas_sid); no authentication provider variables are used by the backend."* In reality, `backend/main.py` implements `/api/auth/signup`, `/api/auth/login`, `/api/auth/logout`, `/api/auth/me`, `/api/auth/profile`, and Google OAuth (`/api/auth/google/*`).
2. **Production `SESSION_SIGNING_SECRET` fallback**: `backend/main.py` (lines 61–74) derives `SESSION_SIGNING_SECRET` from `DATABASE_URL` / `BLOB_READ_WRITE_TOKEN` / `OPENAI_API_KEY` or generates a per-process `secrets.token_bytes(32)` when `SESSION_SIGNING_SECRET` is unset — even in production (`VERCEL_ENV == "production"` or `ATLAS_ENV == "production"`).

---

## 2. Potential Problems
- **Vercel Blob `addRandomSuffix=false` & delete URL lookup**: `FileStore.delete` relies on `self._blob_urls` (in-memory per process) or `self._base_host`; if a serverless instance restarts between `put` and `delete`, `_base_host` must match the configured store ID or deletion may miss.
- **Chunked upload & `file_store.py`**: RAG ingestion stores bytes via `rag_storage.py` / `file_store.py`; `file_store.py` itself is also used for research datasets/artifacts, so production durability rules must apply uniformly across all callers.
- **Gen-4.3 dataset quality**: `data/processed/train_gen4_3.jsonl`, `eval_gen4_3.jsonl`, and `dpo_gen4_3.jsonl` have not yet been audited for duplicates, empty fields, train/eval leakage, or weak DPO pairs.

---

## 3. Items Not Verified in Phase 0
- **Live GPU QLoRA/DPO execution & VRAM KV-cache ceiling** on RTX 5050 (by design: full GPU training is prohibited in this repair task).
- **Live Neon PostgreSQL migration execution** (by design: migrations must not be executed automatically).
- **Live Vercel Blob / S3 round-trip** with production credentials (requires configured deployment tokens; unit tests will simulate Blob/S3 failures).

---

## 4. Existing Artifacts Observed on Disk
- `training_artifacts/qwen3-06b-qlora/` (`checkpoint-50`, `checkpoint-60`, `adapter_config.json`)
- `training_artifacts/qwen3-17b-qlora/`
- `training_artifacts/qwen3-17b-gen3-qlora/` (`checkpoint-200`, `checkpoint-237`)
- `training_artifacts/qwen3-17b-gen4-qlora/` (`checkpoint-250`, `checkpoint-255`, `base_model_name_or_path` points to local HF cache snapshot of `Qwen/Qwen3-1.7B`)
- `training_artifacts/qwen3-17b-gen4_3-sft/adapter/` (`base_model_name_or_path`: `Qwen/Qwen3-1.7B`)
- `training_artifacts/qwen3-17b-gen4_3-dpo/` (`checkpoint-1`, `checkpoint-2`, `checkpoint-3`, `ref/`)
- `training_artifacts/evaluation_report_gen4_3.json`
