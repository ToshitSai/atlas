"""QLoRA DPO (Direct Preference Optimization) trainer for Atlas Phase 5 alignment.

Runs ONLY inside ``training_env/`` on CUDA (torch/transformers/peft/trl
imported lazily inside ``train_dpo``). ``validate_preference_pairs`` is pure
Python and safe to run anywhere for dataset quality gates.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DpoTrainingFailure(RuntimeError):
    """Raised when DPO training cannot proceed honestly (no CUDA, invalid pairs)."""


@dataclass
class DpoConfig:
    base_model: str = "Qwen/Qwen3-1.7B"
    sft_adapter_dir: Optional[str] = None
    preference_dataset_path: str = os.path.join(_REPO_ROOT, "data", "gen4_4", "dpo", "approved.jsonl")
    val_preference_dataset_path: Optional[str] = None
    output_dir: str = os.path.join(_REPO_ROOT, "training_artifacts", "atlas-qwen3-1.7b-gen4_4-dpo")
    beta: float = 0.1
    epochs: float = 1.0
    learning_rate: float = 5e-5
    lr_scheduler_type: str = "cosine"
    warmup_ratio: float = 0.05
    per_device_batch_size: int = 1
    gradient_accumulation_steps: int = 8
    max_length: int = 1536
    max_prompt_length: int = 768
    lora_r: int = 16
    lora_alpha: int = 32
    lora_dropout: float = 0.05
    load_in_4bit: bool = True
    gradient_checkpointing: bool = True
    eval_strategy: str = "no"
    load_best_model_at_end: bool = False
    require_human_reviewed: bool = True
    resume_from_checkpoint: Optional[str] = None
    seed: int = 42
    max_steps: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


def validate_preference_pairs(rows: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Validate and deduplicate (prompt, chosen, rejected) preference pairs."""
    seen = set()
    cleaned: List[Dict[str, str]] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            raise DpoTrainingFailure(f"Row {idx} must be a dict")
        prompt = str(row.get("prompt") or "").strip()
        chosen = str(row.get("chosen") or "").strip()
        rejected = str(row.get("rejected") or "").strip()
        if not prompt or not chosen or not rejected:
            raise DpoTrainingFailure(f"Row {idx} missing non-empty prompt/chosen/rejected")
        if chosen == rejected:
            raise DpoTrainingFailure(f"Row {idx} has identical chosen and rejected responses")
        key = (prompt, chosen, rejected)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({"prompt": prompt, "chosen": chosen, "rejected": rejected})
    if not cleaned:
        raise DpoTrainingFailure("No valid preference pairs remain after validation")
    return cleaned


def load_preference_jsonl(path: str, require_human_reviewed: bool = False) -> List[Dict[str, str]]:
    if not os.path.isfile(path):
        raise DpoTrainingFailure(f"Preference dataset not found: {path}")
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    if require_human_reviewed:
        unreviewed = [
            r.get("id") for r in rows
            if not (r.get("review_status") == "approved" and (r.get("metadata") or {}).get("review_status") == "human_reviewed")
        ]
        if unreviewed:
            raise DpoTrainingFailure(
                f"Refusing DPO training on unreviewed pairs: {unreviewed[:10]}"
            )
    return validate_preference_pairs(rows)


def train_dpo(cfg: DpoConfig) -> Dict[str, Any]:
    """Run QLoRA DPO alignment on CUDA. Refuses to fake CPU training."""
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is not available — refusing DPO training on CPU.")

    import sys
    orig_sys_path = list(sys.path)
    try:
        sys.path = [p for p in orig_sys_path if os.path.abspath(p or ".") != os.path.abspath(_REPO_ROOT)]
        from datasets import Dataset
        from trl import DPOTrainer, DPOConfig as TrlDPOConfig
    finally:
        sys.path = orig_sys_path
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from peft import LoraConfig, PeftModel, prepare_model_for_kbit_training

    pairs = load_preference_jsonl(cfg.preference_dataset_path, require_human_reviewed=cfg.require_human_reviewed)
    eval_pairs = (
        load_preference_jsonl(cfg.val_preference_dataset_path, require_human_reviewed=cfg.require_human_reviewed)
        if cfg.val_preference_dataset_path
        else None
    )
    os.makedirs(cfg.output_dir, exist_ok=True)
    torch.manual_seed(cfg.seed)

    quant_cfg = None
    if cfg.load_in_4bit:
        quant_cfg = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
            bnb_4bit_use_double_quant=True,
        )

    tok = AutoTokenizer.from_pretrained(cfg.base_model, trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        cfg.base_model,
        quantization_config=quant_cfg,
        device_map="auto",
        trust_remote_code=True,
    )
    model = prepare_model_for_kbit_training(model)

    if cfg.sft_adapter_dir and os.path.isdir(cfg.sft_adapter_dir):
        model = PeftModel.from_pretrained(model, cfg.sft_adapter_dir, is_trainable=True)
        peft_cfg = None
    else:
        peft_cfg = LoraConfig(
            r=cfg.lora_r,
            lora_alpha=cfg.lora_alpha,
            lora_dropout=cfg.lora_dropout,
            bias="none",
            task_type="CAUSAL_LM",
            target_modules="all-linear",
        )

    import inspect
    trl_kwargs: Dict[str, Any] = {
        "output_dir": cfg.output_dir,
        "beta": cfg.beta,
        "num_train_epochs": cfg.epochs,
        "learning_rate": cfg.learning_rate,
        "lr_scheduler_type": cfg.lr_scheduler_type,
        "warmup_ratio": cfg.warmup_ratio,
        "per_device_train_batch_size": cfg.per_device_batch_size,
        "gradient_accumulation_steps": cfg.gradient_accumulation_steps,
        "max_length": cfg.max_length,
        "max_prompt_length": cfg.max_prompt_length,
        "gradient_checkpointing": cfg.gradient_checkpointing,
        "eval_strategy": cfg.eval_strategy if eval_pairs is not None else "no",
        "load_best_model_at_end": bool(cfg.load_best_model_at_end and eval_pairs is not None),
        "logging_steps": 5,
        "save_strategy": "epoch",
        "seed": cfg.seed,
        "bf16": torch.cuda.is_bf16_supported(),
        "fp16": not torch.cuda.is_bf16_supported(),
        "report_to": [],
        "max_steps": cfg.max_steps if cfg.max_steps is not None else -1,
    }
    valid_params = set(inspect.signature(TrlDPOConfig.__init__).parameters.keys())
    trl_args = TrlDPOConfig(**{k: v for k, v in trl_kwargs.items() if k in valid_params})

    ds = Dataset.from_list(pairs)
    eval_ds = Dataset.from_list(eval_pairs) if eval_pairs is not None else None
    trainer = DPOTrainer(
        model=model,
        ref_model=None,
        args=trl_args,
        train_dataset=ds,
        eval_dataset=eval_ds,
        processing_class=tok,
        peft_config=peft_cfg,
    )
    train_out = trainer.train(resume_from_checkpoint=cfg.resume_from_checkpoint)
    trainer.save_model(cfg.output_dir)
    tok.save_pretrained(cfg.output_dir)

    metrics = {
        "stage": "dpo_alignment",
        "base_model": cfg.base_model,
        "sft_adapter_dir": cfg.sft_adapter_dir,
        "pairs_trained": len(pairs),
        "train_loss": float(getattr(train_out, "training_loss", 0.0)),
        "output_dir": cfg.output_dir,
    }
    with open(os.path.join(cfg.output_dir, "dpo_metrics.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)
    return metrics
