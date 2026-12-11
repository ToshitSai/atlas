"""REAL QLoRA SFT trainer for the local training pipeline (§11).

Runs ONLY inside ``training_env/`` (torch/transformers/peft/trl imported
lazily). Refuses clearly instead of faking:

- no CUDA        -> RuntimeError (never silently trains on CPU, §13)
- OOM            -> raised as TrainingFailure with the allocation detail
- every run produces real, saveable artifacts + metrics

The stub ``finetuning.trainer.run_finetune`` (license gate +
NotImplementedError) is untouched; call ``train_sft`` here after the license
gate passes.
"""
from __future__ import annotations

import json
import os
import platform
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TrainingFailure(RuntimeError):
    """Raised when training cannot proceed honestly (OOM, no CUDA, bad data)."""


def _default_base_model() -> str:
    try:
        from backend.model_manifest import resolve_runtime_model_identity
        return str(resolve_runtime_model_identity()["base_model_id"])
    except Exception:
        return "Qwen/Qwen3-1.7B"


@dataclass
class TrainConfig:
    base_model: str = field(default_factory=_default_base_model)
    dataset_dir: str = ""
    train_jsonl: Optional[str] = None
    val_jsonl: Optional[str] = None
    output_dir: str = os.path.join(_REPO_ROOT, "training_artifacts", "run")
    epochs: float = 1.0
    learning_rate: float = 2e-4
    per_device_batch_size: int = 1
    gradient_accumulation_steps: int = 16
    max_seq_len: int = 1024
    lora_r: int = 16
    lora_alpha: int = 32
    lora_dropout: float = 0.05
    load_in_4bit: bool = True
    logging_steps: int = 5
    save_steps: int = 50
    save_strategy: str = "steps"
    eval_strategy: Optional[str] = None
    load_best_model_at_end: bool = False
    metric_for_best_model: str = "eval_loss"
    assistant_only_loss: bool = True
    lr_scheduler_type: str = "cosine"
    warmup_ratio: float = 0.03
    weight_decay: float = 0.01
    max_grad_norm: float = 1.0
    seed: int = 42
    max_steps: Optional[int] = None          # smoke tests: small positive int
    max_samples: Optional[int] = None        # smoke tests: tiny subsets
    resume_from_checkpoint: Optional[str] = None

    def to_dict(self) -> Dict:
        return {k: (v if not isinstance(v, tuple) else list(v))
                for k, v in self.__dict__.items()}


def _require_cuda() -> None:
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError(
            "CUDA is not available — refusing to train on CPU (§13). Use the "
            "training_env venv on the RTX 5050 machine.")


def _pick_targets(model) -> List[str]:
    """All Linear module names present in the model, minus head/embed norms."""
    import torch.nn as nn
    names = set()
    for name, mod in model.named_modules():
        if isinstance(mod, nn.Linear):
            names.add(name.split(".")[-1])
    for banned in ("lm_head", "embed_tokens"):
        names.discard(banned)
    if not names:
        raise TrainingFailure("no Linear modules found for LoRA targets")
    return sorted(names)


def validate_checkpoint_dir(checkpoint_dir: str) -> str:
    """Validate that a checkpoint directory exists and contains trainer_state.json."""
    if not os.path.isdir(checkpoint_dir):
        raise TrainingFailure(f"Checkpoint directory does not exist: {checkpoint_dir}")
    state_file = os.path.join(checkpoint_dir, "trainer_state.json")
    if not os.path.isfile(state_file):
        raise TrainingFailure(f"Invalid checkpoint (missing trainer_state.json): {checkpoint_dir}")
    return checkpoint_dir


def tokenize_messages_assistant_only(
    messages: List[Dict[str, str]],
    tokenizer,
    max_seq_len: int = 1024,
    assistant_only_loss: bool = True,
) -> Dict:
    """Format chat messages, tokenize, and mask non-assistant tokens with -100."""
    from finetuning.gen44_schema import strip_metadata_for_training

    clean_msgs = strip_metadata_for_training({"messages": messages})["messages"]
    text = tokenizer.apply_chat_template(
        clean_msgs, tokenize=False, add_generation_prompt=False
    )
    raw_ids = tokenizer(text, add_special_tokens=False)["input_ids"]
    truncated = len(raw_ids) > max_seq_len

    enc = tokenizer(
        text,
        return_offsets_mapping=True,
        add_special_tokens=False,
        truncation=True,
        max_length=max_seq_len,
    )
    input_ids = list(enc["input_ids"])
    offsets = enc["offset_mapping"]

    if not assistant_only_loss:
        return {
            "input_ids": input_ids,
            "labels": list(input_ids),
            "assistant_masks": [1] * len(input_ids),
            "truncated": truncated,
        }

    spans = []
    marker = "<|im_start|>assistant\n"
    think_prefix = "<think>\n\n</think>\n\n"
    end_marker = "<|im_end|>"
    pos = 0
    while True:
        idx = text.find(marker, pos)
        if idx == -1:
            break
        start = idx + len(marker)
        if text.startswith(think_prefix, start):
            start += len(think_prefix)
        end = text.find(end_marker, start)
        if end == -1:
            end = len(text)
        else:
            end += len(end_marker)
        spans.append((start, end))
        pos = end

    labels = [-100] * len(input_ids)
    assistant_masks = [0] * len(input_ids)
    for i, (tok_start, tok_end) in enumerate(offsets):
        if tok_end <= tok_start:
            continue
        if any(tok_end > s and tok_start < e for s, e in spans):
            labels[i] = input_ids[i]
            assistant_masks[i] = 1

    return {
        "input_ids": input_ids,
        "labels": labels,
        "assistant_masks": assistant_masks,
        "truncated": truncated,
    }


def _ensure_hf_datasets():
    """Import Hugging Face `datasets` without being shadowed by repo `datasets/`."""
    import sys
    existing = sys.modules.get("datasets")
    if existing is not None and hasattr(existing, "Dataset"):
        return existing
    if "datasets" in sys.modules:
        del sys.modules["datasets"]
    orig_path = list(sys.path)
    repo_norm = os.path.normcase(os.path.abspath(_REPO_ROOT))
    sys.path = [
        p for p in orig_path
        if p not in ("", ".") and os.path.normcase(os.path.abspath(p)) != repo_norm
    ]
    try:
        import datasets as hf_datasets
        return hf_datasets
    finally:
        for p in orig_path:
            if p not in sys.path:
                sys.path.append(p)


def _build_tokenized_dataset(
    rows: List[Dict],
    tokenizer,
    max_seq_len: int,
    assistant_only_loss: bool,
):
    Dataset = _ensure_hf_datasets().Dataset

    input_ids_list = []
    labels_list = []
    masks_list = []
    truncated_count = 0
    total_tokens = 0
    supervised_tokens = 0

    for row in rows:
        item = tokenize_messages_assistant_only(
            row["messages"],
            tokenizer,
            max_seq_len=max_seq_len,
            assistant_only_loss=assistant_only_loss,
        )
        if sum(1 for x in item["labels"] if x != -100) == 0:
            raise TrainingFailure(
                "Example has 0 supervised assistant tokens after masking/truncation."
            )
        input_ids_list.append(item["input_ids"])
        labels_list.append(item["labels"])
        masks_list.append(item["assistant_masks"])
        if item["truncated"]:
            truncated_count += 1
        total_tokens += len(item["input_ids"])
        supervised_tokens += sum(item["assistant_masks"])

    ds = Dataset.from_dict(
        {
            "input_ids": input_ids_list,
            "labels": labels_list,
            "assistant_masks": masks_list,
        }
    )
    stats = {
        "examples": len(rows),
        "truncated_examples": truncated_count,
        "total_tokens": total_tokens,
        "supervised_tokens": supervised_tokens,
        "supervised_ratio": round(supervised_tokens / max(1, total_tokens), 4),
    }
    return ds, stats


def train_sft(cfg: TrainConfig) -> Dict:
    """Run QLoRA SFT. Returns a metrics dict; writes artifacts + manifest."""
    _require_cuda()
    if cfg.resume_from_checkpoint:
        validate_checkpoint_dir(cfg.resume_from_checkpoint)
    if cfg.train_jsonl:
        if not os.path.isfile(cfg.train_jsonl):
            raise TrainingFailure(f"train_jsonl does not exist: {cfg.train_jsonl}")
    elif not os.path.isdir(cfg.dataset_dir):
        raise TrainingFailure(f"dataset_dir does not exist: {cfg.dataset_dir} "
                              "(build it first with finetuning.dataset_pipeline)")
    if cfg.val_jsonl and not os.path.isfile(cfg.val_jsonl):
        raise TrainingFailure(f"val_jsonl does not exist: {cfg.val_jsonl}")

    _ensure_hf_datasets()
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from trl import SFTTrainer, SFTConfig

    os.makedirs(cfg.output_dir, exist_ok=True)
    torch.manual_seed(cfg.seed)
    quant_cfg = None
    if cfg.load_in_4bit:
        from transformers import BitsAndBytesConfig
        quant_cfg = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16,
            bnb_4bit_use_double_quant=True)

    tok = AutoTokenizer.from_pretrained(cfg.base_model, trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        cfg.base_model, quantization_config=quant_cfg,
        torch_dtype=torch.bfloat16 if not cfg.load_in_4bit else None,
        device_map="cuda:0", attn_implementation="sdpa", trust_remote_code=True)
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(model)
    lora = LoraConfig(
        r=cfg.lora_r, lora_alpha=cfg.lora_alpha, lora_dropout=cfg.lora_dropout,
        bias="none", task_type="CAUSAL_LM", target_modules=_pick_targets(model))
    model = get_peft_model(model, lora)

    eval_ds = None
    val_stats = None
    if cfg.train_jsonl:
        rows = [json.loads(line) for line in open(cfg.train_jsonl, "r", encoding="utf-8") if line.strip()]
        if cfg.max_samples:
            rows = rows[:cfg.max_samples]
        ds, train_stats = _build_tokenized_dataset(
            rows, tok, max_seq_len=cfg.max_seq_len, assistant_only_loss=cfg.assistant_only_loss
        )
        if cfg.val_jsonl:
            val_rows = [json.loads(line) for line in open(cfg.val_jsonl, "r", encoding="utf-8") if line.strip()]
            if cfg.max_samples:
                val_rows = val_rows[:cfg.max_samples]
            eval_ds, val_stats = _build_tokenized_dataset(
                val_rows, tok, max_seq_len=cfg.max_seq_len, assistant_only_loss=cfg.assistant_only_loss
            )
    else:
        from finetuning.dataset_pipeline import load_split
        raw_ds = load_split(cfg.dataset_dir, "train")
        if cfg.max_samples:
            raw_ds = raw_ds.select(range(min(cfg.max_samples, len(raw_ds))))
        rows = [{"messages": raw_ds[i]["messages"]} for i in range(len(raw_ds))]
        ds, train_stats = _build_tokenized_dataset(
            rows, tok, max_seq_len=cfg.max_seq_len, assistant_only_loss=cfg.assistant_only_loss
        )

    eval_strategy = cfg.eval_strategy if cfg.eval_strategy is not None else ("epoch" if eval_ds is not None else "no")
    save_strategy = cfg.save_strategy
    load_best = bool(cfg.load_best_model_at_end and eval_ds is not None and eval_strategy != "no")
    if load_best and save_strategy != eval_strategy:
        save_strategy = eval_strategy

    sft_args = SFTConfig(
        output_dir=cfg.output_dir,
        per_device_train_batch_size=cfg.per_device_batch_size,
        per_device_eval_batch_size=cfg.per_device_batch_size,
        gradient_accumulation_steps=cfg.gradient_accumulation_steps,
        num_train_epochs=cfg.epochs,
        max_steps=cfg.max_steps if cfg.max_steps else -1,
        learning_rate=cfg.learning_rate,
        lr_scheduler_type=cfg.lr_scheduler_type,
        warmup_ratio=cfg.warmup_ratio,
        weight_decay=cfg.weight_decay,
        max_grad_norm=cfg.max_grad_norm,
        logging_steps=cfg.logging_steps,
        eval_strategy=eval_strategy,
        save_strategy=save_strategy,
        save_steps=cfg.save_steps,
        save_total_limit=2,
        load_best_model_at_end=load_best,
        metric_for_best_model=cfg.metric_for_best_model if load_best else None,
        greater_is_better=False if load_best else None,
        bf16=True,
        max_length=cfg.max_seq_len,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        packing=False,
        seed=cfg.seed,
        report_to=[],
    )

    t0 = time.time()
    trainer = SFTTrainer(
        model=model,
        args=sft_args,
        train_dataset=ds,
        eval_dataset=eval_ds,
        processing_class=tok,
    )
    try:
        train_result = trainer.train(resume_from_checkpoint=cfg.resume_from_checkpoint)
    except torch.cuda.OutOfMemoryError as e:
        raise TrainingFailure(f"CUDA OOM during training: {e}. Reduce max_seq_len, "
                              "LoRA rank, or switch to a smaller base model.") from e
    duration = time.time() - t0
    eval_metrics = trainer.evaluate() if eval_ds is not None else {}
    # torch.cuda.max_memory_allocated() is cumulative peak — one read suffices (§13)
    peak_vram_mib = torch.cuda.max_memory_allocated() // 2**20

    adapter_dir = os.path.join(cfg.output_dir, "adapter")
    trainer.save_model(adapter_dir)
    tok.save_pretrained(adapter_dir)

    from pathlib import Path as _Path
    from backend.model_manifest import validate_adapter_compatibility
    validate_adapter_compatibility(_Path(adapter_dir), cfg.base_model)

    metrics = {
        "base_model": cfg.base_model,
        "dataset_source": cfg.train_jsonl or cfg.dataset_dir,
        "val_dataset_source": cfg.val_jsonl,
        "adapter_dir": adapter_dir,
        "train_runtime_sec": round(duration, 1),
        "train_samples": len(ds),
        "val_samples": len(eval_ds) if eval_ds is not None else 0,
        "train_loss_final": float(train_result.metrics.get("train_loss", float("nan"))),
        "eval_loss": float(eval_metrics["eval_loss"]) if "eval_loss" in eval_metrics else None,
        "best_model_checkpoint": getattr(trainer.state, "best_model_checkpoint", None),
        "best_metric": getattr(trainer.state, "best_metric", None),
        "log_history": list(getattr(trainer.state, "log_history", [])),
        "train_token_stats": train_stats,
        "val_token_stats": val_stats,
        "peak_vram_mib": peak_vram_mib,
        "gpu": torch.cuda.get_device_name(0),
        "torch": torch.__version__,
        "python": platform.python_version(),
        "lora_config": {k: v for k, v in lora.to_dict().items() if k != "target_modules"},
        "lora_target_modules": _pick_targets(model),
        "train_config": cfg.to_dict(),
    }
    with open(os.path.join(cfg.output_dir, "train_metrics.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)
    return metrics
