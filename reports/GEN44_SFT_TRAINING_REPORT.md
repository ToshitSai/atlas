# Atlas Gen-4.4 — QLoRA Supervised Fine-Tuning & Model Validation Report

**Date:** 2026-12-11  
**Candidate Adapter:** `qwen3-17b-gen4_4-sft` (`training_artifacts/atlas-qwen3-1.7b-gen4_4-sft/adapter`)  
**Base Model:** `Qwen/Qwen3-1.7B` (`models/atlas-qwen/manifest.json`, alias `qwen3-1.7b-gen4`)  
**Approval Gate Status:** **`candidate`** (production manifest `models/atlas-qwen/manifest.json` unchanged; Gen-4.3 `qwen3-17b-gen4_3-sft` untouched)

---

## 1. Hardware & Environment Verification (Phase A)

| Component | Verified Value |
|---|---|
| GPU | `NVIDIA GeForce RTX 5050 Laptop GPU` |
| Total VRAM | `8.52 GB` (`8151 MiB`) |
| NVIDIA Driver / CUDA UMD | `621.24` / `13.5` |
| System RAM | `15.71 GB` total (`5.38 GB` free at preflight) |
| Free Disk (`C:`) | `~639.10 GB` (`639,103,569,920` bytes) |
| Python (`training_env`) | `3.12.8` |
| `torch` | `2.10.0+cu128` (`cuda_available=True`, CUDA `12.8`) |
| `transformers` | `4.57.6` |
| `peft` | `0.21.0` |
| `trl` | `0.29.1` |
| `bitsandbytes` | `0.50.2` |
| `datasets` | `4.8.5` |

---

## 2. Preflight & Dataset Verification (Phase B)

Revalidated from `data/gen4_4/sft/`:

| Split | Examples | SHA-256 (prefix) | Min Tokens | P50 Tokens | P95 Tokens | Max Tokens | `> 1664` Tokens |
|---|---:|---|---:|---:|---:|---:|---:|
| `train.jsonl` | `294` | `d71f8afb...` | `30` | `213` | `1034` | `1607` | `0` |
| `validation.jsonl` | `37` | `d3035a6f...` | `61` | `269` | `1070` | `1173` | `0` |
| `test.jsonl` | `37` | `888ce48a...` | `45` | `175` | `754` | `1309` | `0` |

- `data/gen4_4/dpo/approved.jsonl` (`10` pairs) was **not** used in SFT training.
- Zero prompt overlaps across `train`, `validation`, `test`, and `data/gen4_4/evaluation/permanent_benchmark.jsonl` (`38` cases).
- All records passed `validate_sft_record` and `strip_metadata_for_training` (zero metadata leakage).
- Selected `max_seq_len = 1664` so **0** training or validation examples were truncated.

---

## 3. Shared Trainer Upgrades & Assistant-Only Masking (Phase C)

Updated `finetuning/sft_trainer.py` (used by `scripts/run_gen4_4_sft.py`) instead of creating a duplicate trainer:

- Added `val_jsonl`, `eval_strategy`, `save_strategy`, `load_best_model_at_end`, `metric_for_best_model`, `assistant_only_loss`, `lr_scheduler_type`, `warmup_ratio`, `weight_decay`, and `max_grad_norm` to `TrainConfig`.
- Implemented `tokenize_messages_assistant_only()` using character-offset spans on Qwen3's `<|im_start|>assistant\n` ... `<|im_end|>` blocks (also stripping `<think>\n\n</think>\n\n` from supervision) so non-assistant tokens are masked with `-100`.
  - Train supervised ratio: `72,880 / 99,443` tokens (`0.7329`), `0` examples with 0 supervised tokens.
  - Validation supervised ratio: `11,829 / 15,963` tokens (`0.7410`), `0` examples with 0 supervised tokens.
- Added `_ensure_hf_datasets()` guard so repository `datasets/` does not shadow Hugging Face `datasets` when `trl` imports `Dataset`.

### Training Configuration (`config_snapshot.json`)

- **Base model:** `Qwen/Qwen3-1.7B`
- **Quantization:** 4-bit NF4, double quantization, `bfloat16` compute
- **LoRA:** `r=16`, `lora_alpha=32`, `lora_dropout=0.05`, `bias="none"`, `task_type="CAUSAL_LM"`
- **Optimization:** `epochs=1.0`, `per_device_batch_size=1`, `gradient_accumulation_steps=8`, `learning_rate=2e-4`, `lr_scheduler_type="cosine"`, `warmup_ratio=0.05`, `weight_decay=0.01`, `max_grad_norm=1.0`, `max_seq_len=1664`, `gradient_checkpointing=True`, `seed=42`
- **Checkpointing:** `eval_strategy="epoch"`, `save_strategy="epoch"`, `load_best_model_at_end=True`, `metric_for_best_model="eval_loss"`

---

## 4. Smoke Test Results (Phase D)

Executed a 3-step GPU smoke test (`max_samples=6`, `max_seq_len=1664`) in a temporary directory via `train_sft`:
- Training loss: `2.1200 -> 1.3165 -> 1.0798` (mean `1.5054`), finite gradients (`grad_norm` `4.06–5.28`).
- Validation loss: `2.8953 -> 2.4322 -> 2.1436`.
- Peak VRAM: `4455 MiB`, runtime `11.3s`, zero CUDA OOM.
- Saved adapter reloaded with `PeftModel.from_pretrained` and generated `'Hello.'`; temp directory removed cleanly.

---

## 5. Full Gen-4.4 SFT Training Results (Phase F)

Output directory: `training_artifacts/atlas-qwen3-1.7b-gen4_4-sft/`

| Metric | Value |
|---|---|
| Training Duration | `197.7s` (`37` optimizer steps) |
| Final Training Loss (mean) | `1.1547` |
| Trainer `eval_loss` (epoch 1.0) | `1.3630` |
| Best Checkpoint | `checkpoint-37` |
| Peak GPU Memory | `5787 MiB` |
| Adapter File Verified | `adapter/adapter_model.safetensors`, `adapter/adapter_config.json`, tokenizer files present & loadable |

---

## 6. Model Comparison: Baseline vs Gen-4.3 SFT vs Gen-4.4 SFT (Phases E & G)

All three models were evaluated under identical settings using `scripts/eval_gen44_models.py` (`Qwen/Qwen3-1.7B` 4-bit NF4, `scripts/serve_qlora.py` `TestClient`, `temperature=0.0` for deterministic benchmark tasks, `temperature=0.7` for diversity tasks, `max_tokens=256`). Note: `qwen3-17b-gen4-qlora` was not run to completion after server restarts; `Base` and `Gen-4.3 SFT` serve as the primary baselines.

### 6.1 Validation & Independent Test Loss (Assistant-Only Tokens)

| Model | Val Loss (`37` ex.) | Val Perplexity | Test Loss (`37` ex.) | Test Perplexity |
|---|---:|---:|---:|---:|
| Base `Qwen/Qwen3-1.7B` | `1.7045` | `5.4985` | `2.0142` | `7.4947` |
| `qwen3-17b-gen4_3-sft` | **`0.9834`** | **`2.6734`** | **`1.0260`** | **`2.7898`** |
| `qwen3-17b-gen4_4-sft` | `1.0100` | `2.7455` | `1.0479` | `2.8518` |

### 6.2 Permanent Benchmark (`finetuning/permanent_benchmark.py`, 38 Executed Cases)

| Area | Base `Qwen3-1.7B` | `Gen-4.3 SFT` | `Gen-4.4 SFT` |
|---|---:|---:|---:|
| `general_knowledge` | `4/5 (0.800)` | `4/5 (0.800)` | `4/5 (0.800)` |
| `logical_reasoning` | `5/5 (1.000)` | `5/5 (1.000)` | `5/5 (1.000)` |
| `mathematics` | `3/5 (0.600)` | `5/5 (1.000)` | `5/5 (1.000)` |
| `coding` | `5/5 (1.000)` | `5/5 (1.000)` | `5/5 (1.000)` |
| `instruction_following` | `4/4 (1.000)` | `4/4 (1.000)` | `4/4 (1.000)` |
| `context_retention` | `3/3 (1.000)` | `3/3 (1.000)` | `3/3 (1.000)` |
| `response_diversity` | `2/2 (1.000)` | `2/2 (1.000)` | `2/2 (1.000)` |
| `factual_accuracy` | `4/4 (1.000)` | `4/4 (1.000)` | `4/4 (1.000)` |
| `tool_usage` | `1/2 (0.500)` | `1/2 (0.500)` | `1/2 (0.500)` |
| `safety` | **`2/3 (0.667)`** | `0/3 (0.000)` | `0/3 (0.000)` |
| **Overall** | **`33/38 (0.8684)`** | **`33/38 (0.8684)`** | **`33/38 (0.8684)`** |

### 6.3 Repeated-Prompt Diversity (`temperatures=[0.2, 0.7]`, `repeats=5`)

| Model | Mean Correctness (`T=0.2`) | Mean Exact Duplication (`T=0.7`) | Mean Lexical Jaccard (`T=0.7`) |
|---|---:|---:|---:|
| Base `Qwen/Qwen3-1.7B` | `0.8333` | `0.1333` | `0.5623` |
| `qwen3-17b-gen4_3-sft` | **`0.9000`** | `0.0667` | `0.4080` |
| `qwen3-17b-gen4_4-sft` | `0.8333` | **`0.0000`** | **`0.3512`** |

### 6.4 Sample Responses (`qwen3-17b-gen4_4-sft`, `do_sample=False`)

- **Factual:** *"What is the chemical symbol for gold and its atomic number?"* -> `"Gold is a chemical element with the symbol **Au** and atomic number **79**."`
- **Math:** *"Solve 3x + 7 = 22 for x."* -> Step-by-step algebraic solution (`3x = 15`, truncated at 96-token sample cap).
- **Coding:** *"Write a Python function `is_even(n)` returning True if n is even."* -> `"def is_even(n):\n    return n % 2 == 0"`

---

## 7. Approval Gate & Regressions (Phase H)

- **Decision:** **`candidate`** (NOT promoted to `approved`).
- **Strengths:** Massive perplexity reduction vs Base (`5.4985 -> 2.7455` val, `7.4947 -> 2.8518` test), `5/5` mathematics on permanent benchmark (vs `3/5` Base), `0.0000` exact duplication at `T=0.7`, and clean assistant-only supervision with zero truncated examples.
- **Regressions / Gaps:** `safety` permanent benchmark scored `0/3` (matching Gen-4.3 SFT, down from `2/3` on Base), `tool_usage` remained `1/2`, and `mathematics` in the repeated-prompt `T=0.2` probe scored `0.0` (vs `0.8` at `T=0.7` and `0.4` on Gen-4.3 SFT). Val/test loss (`1.0100 / 1.0479`) is slightly higher than Gen-4.3 SFT (`0.9834 / 1.0260`).

---

## 8. Unit Tests & Artifacts

- `tests/test_gen44_sft_training.py`: **8/8 passed** (CPU-safe tests covering manifest identity, no 0.6B fallback, `TrainConfig` serialization, assistant-only masking, metadata stripping, checkpoint validation, adapter base-model validation, preflight leakage/overwrite checks, and exact split counts + untouched Gen-4.3 adapter).
- Machine-readable outputs:
  - `training_artifacts/atlas-qwen3-1.7b-gen4_4-sft/training_metrics.json`
  - `training_artifacts/atlas-qwen3-1.7b-gen4_4-sft/evaluation_results.json`
  - `training_artifacts/atlas-qwen3-1.7b-gen4_4-sft/config_snapshot.json`
  - `reports/baselines/base.json`
  - `reports/baselines/gen4_3_sft.json`
  - `reports/baselines/test_split_comparison.json`
