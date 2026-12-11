"""Gen-4.4 QLoRA SFT Training Runner (Phase B Preflight + Phase F Training).

Uses the shared `finetuning.sft_trainer.train_sft` trainer and canonical
`models/atlas-qwen/manifest.json` without duplicating trainer logic or touching
previous Gen-4 / Gen-4.3 adapters.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.model_manifest import load_model_manifest, resolve_runtime_model_identity
from finetuning.gen44_schema import strip_metadata_for_training, validate_sft_record
from finetuning.sft_trainer import TrainConfig, TrainingFailure, train_sft


DEFAULT_OUTPUT_DIR = ROOT / "training_artifacts" / "atlas-qwen3-1.7b-gen4_4-sft"
DEFAULT_TRAIN_JSONL = ROOT / "data" / "gen4_4" / "sft" / "train.jsonl"
DEFAULT_VAL_JSONL = ROOT / "data" / "gen4_4" / "sft" / "validation.jsonl"
DEFAULT_TEST_JSONL = ROOT / "data" / "gen4_4" / "sft" / "test.jsonl"
DEFAULT_DATASET_MANIFEST = ROOT / "data" / "gen4_4" / "metadata" / "dataset_manifest.json"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _first_user_norm(record: Dict[str, Any]) -> str:
    for msg in record.get("messages", []):
        if msg.get("role") == "user":
            return " ".join(str(msg.get("content", "")).strip().lower().split())
    return ""


def run_preflight(
    base_model: str,
    train_jsonl: Path,
    val_jsonl: Path,
    test_jsonl: Path,
    output_dir: Path,
    max_seq_len: int,
    allow_existing_output: bool = False,
) -> Dict[str, Any]:
    """Validate manifest, splits, leakage, metadata isolation, and output dir."""
    manifest = load_model_manifest()
    identity = resolve_runtime_model_identity()
    if identity["base_model_id"] != base_model:
        raise TrainingFailure(
            f"Base model mismatch: manifest has {identity['base_model_id']} vs {base_model}"
        )

    for p in (train_jsonl, val_jsonl, test_jsonl):
        if not p.is_file():
            raise TrainingFailure(f"Missing dataset split: {p}")

    if output_dir.exists() and any(output_dir.iterdir()) and not allow_existing_output:
        raise TrainingFailure(
            f"Output directory {output_dir} already exists and is non-empty. "
            "Pass --resume-from-checkpoint or --allow-existing-output explicitly."
        )

    def _load_and_validate(path: Path) -> List[Dict[str, Any]]:
        rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        for i, row in enumerate(rows):
            ok, errs = validate_sft_record(row)
            if not ok:
                raise TrainingFailure(f"Invalid SFT record in {path.name}[{i}]: {errs}")
            stripped = strip_metadata_for_training(row)
            if set(stripped.keys()) != {"messages"}:
                raise TrainingFailure(f"Metadata leak in stripped record {path.name}[{i}]")
        return rows

    train_rows = _load_and_validate(train_jsonl)
    val_rows = _load_and_validate(val_jsonl)
    test_rows = _load_and_validate(test_jsonl)

    train_u = {_first_user_norm(r) for r in train_rows}
    val_u = {_first_user_norm(r) for r in val_rows}
    test_u = {_first_user_norm(r) for r in test_rows}

    if train_u & val_u:
        raise TrainingFailure(f"Prompt leakage between train and validation: {len(train_u & val_u)}")
    if train_u & test_u:
        raise TrainingFailure(f"Prompt leakage between train and test: {len(train_u & test_u)}")
    if val_u & test_u:
        raise TrainingFailure(f"Prompt leakage between validation and test: {len(val_u & test_u)}")

    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(base_model, trust_remote_code=True)
    lengths: Dict[str, List[int]] = {}
    for split_name, rows in (("train", train_rows), ("validation", val_rows)):
        lens = []
        for r in rows:
            clean_msgs = strip_metadata_for_training(r)["messages"]
            txt = tok.apply_chat_template(clean_msgs, tokenize=False, add_generation_prompt=False)
            lens.append(len(tok(txt, add_special_tokens=False)["input_ids"]))
        lens.sort()
        lengths[split_name] = lens

    return {
        "manifest_version": manifest.get("config_version"),
        "base_model": base_model,
        "api_model_alias": identity["api_model_alias"],
        "counts": {
            "train": len(train_rows),
            "validation": len(val_rows),
            "test": len(test_rows),
        },
        "sha256": {
            "train": _sha256_file(train_jsonl),
            "validation": _sha256_file(val_jsonl),
            "test": _sha256_file(test_jsonl),
        },
        "token_lengths": {
            k: {
                "min": v[0],
                "p50": v[len(v) // 2],
                "p95": v[int(len(v) * 0.95)],
                "max": v[-1],
                "gt_max_seq_len": sum(1 for x in v if x > max_seq_len),
            }
            for k, v in lengths.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Run Atlas Gen-4.4 QLoRA SFT training.")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--epochs", type=float, default=1.0)
    parser.add_argument("--max-seq-len", type=int, default=1664)
    parser.add_argument("--learning-rate", type=float, default=2e-4)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--lora-dropout", type=float, default=0.05)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--resume-from-checkpoint", default=None)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    manifest = load_model_manifest()
    base_model = manifest["base_model_id"]

    preflight = run_preflight(
        base_model=base_model,
        train_jsonl=DEFAULT_TRAIN_JSONL,
        val_jsonl=DEFAULT_VAL_JSONL,
        test_jsonl=DEFAULT_TEST_JSONL,
        output_dir=output_dir,
        max_seq_len=args.max_seq_len,
        allow_existing_output=bool(args.resume_from_checkpoint),
    )
    print("PREFLIGHT OK:", json.dumps(preflight, indent=2))
    if args.preflight_only:
        return

    started_at = datetime.now(timezone.utc).isoformat()
    cfg = TrainConfig(
        base_model=base_model,
        train_jsonl=str(DEFAULT_TRAIN_JSONL),
        val_jsonl=str(DEFAULT_VAL_JSONL),
        output_dir=str(output_dir),
        epochs=args.epochs,
        learning_rate=args.learning_rate,
        per_device_batch_size=1,
        gradient_accumulation_steps=args.grad_accum,
        max_seq_len=args.max_seq_len,
        lora_r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=args.lora_dropout,
        load_in_4bit=True,
        logging_steps=1,
        save_strategy="epoch",
        eval_strategy="epoch",
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        assistant_only_loss=True,
        lr_scheduler_type="cosine",
        warmup_ratio=0.05,
        weight_decay=0.01,
        max_grad_norm=1.0,
        seed=args.seed,
        resume_from_checkpoint=args.resume_from_checkpoint,
    )

    dataset_manifest = (
        json.loads(DEFAULT_DATASET_MANIFEST.read_text(encoding="utf-8"))
        if DEFAULT_DATASET_MANIFEST.is_file()
        else {}
    )
    config_snapshot = {
        "candidate_adapter_id": "qwen3-17b-gen4_4-sft",
        "started_at_utc": started_at,
        "manifest_snapshot": manifest,
        "dataset_manifest_snapshot": dataset_manifest,
        "preflight": preflight,
        "train_config": cfg.to_dict(),
        "platform": {
            "os": platform.platform(),
            "python": platform.python_version(),
        },
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "config_snapshot.json").write_text(
        json.dumps(config_snapshot, indent=2), encoding="utf-8"
    )

    metrics = train_sft(cfg)
    finished_at = datetime.now(timezone.utc).isoformat()
    metrics["candidate_adapter_id"] = "qwen3-17b-gen4_4-sft"
    metrics["started_at_utc"] = started_at
    metrics["finished_at_utc"] = finished_at
    metrics["preflight"] = preflight
    (output_dir / "training_metrics.json").write_text(
        json.dumps(metrics, indent=2), encoding="utf-8"
    )
    print(
        f"GEN-4.4 SFT COMPLETE: train_loss={metrics['train_loss_final']:.4f} "
        f"eval_loss={metrics['eval_loss']:.4f} peak_vram_mib={metrics['peak_vram_mib']} "
        f"runtime={metrics['train_runtime_sec']}s"
    )


if __name__ == "__main__":
    main()
