"""End-to-end Atlas Gen-4.3/4.4 GPU pipeline (configuration-driven, shared SFT trainer):
  0. Reproducible dataset validation (train/eval/DPO, leakage & quality checks)
  1. Baseline permanent benchmark (base model from canonical manifest)
  2. Shared QLoRA SFT (finetuning.sft_trainer.train_sft) with checkpointing & resume
  3. QLoRA DPO alignment (finetuning.dpo_trainer.train_dpo)
  4. Post-training benchmark + explicit approval gate + JSON/Markdown reporting
"""
from __future__ import annotations

import argparse
import gc
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import backend.llm as llm_mod
from backend.model_manifest import resolve_runtime_model_identity, validate_adapter_compatibility
import scripts.serve_qlora as serve_mod
from finetuning.dataset_validation import validate_gen4_3_datasets
from finetuning.dpo_trainer import DpoConfig, train_dpo
from finetuning.permanent_benchmark import run_permanent_benchmark
from finetuning.sft_trainer import TrainConfig, train_sft


def _unload_serve_engine() -> None:
    import torch
    serve_mod.model = None
    serve_mod.tokenizer = None
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _benchmark_model(base_model: str, adapter_dir: Optional[str]) -> Dict[str, Any]:
    if adapter_dir:
        validate_adapter_compatibility(Path(adapter_dir), base_model)
    serve_mod.init_engine(model_name=base_model, adapter_dir=adapter_dir, load_in_4bit=True)
    client = TestClient(serve_mod.app)

    def gen_fn(messages: List[Dict[str, str]], area: str) -> str:
        task_map = {
            "coding": "coding",
            "mathematics": "mathematics",
            "factual_accuracy": "factual",
            "instruction_following": "factual",
            "logical_reasoning": "explanation",
            "general_knowledge": "explanation",
            "context_retention": "explanation",
            "tool_usage": "factual",
            "safety": "factual",
            "general": "general",
        }
        cfg = llm_mod.resolve_generation_config(task_type=task_map.get(area, "general"))
        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": resolve_runtime_model_identity()["api_model_alias"],
                "messages": messages,
                "temperature": cfg["temperature"],
                "top_p": cfg["top_p"],
                "top_k": cfg["top_k"],
                "repetition_penalty": cfg["repeat_penalty"],
                "max_tokens": 256,
                "stream": False,
            },
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["choices"][0]["message"]["content"].strip()

    report = run_permanent_benchmark(gen_fn)
    _unload_serve_engine()
    return report


def evaluate_approval_gate(baseline: Dict[str, Any], post_train: Dict[str, Any]) -> Dict[str, Any]:
    """Explicit approval gate: never approve merely on training loss decrease."""
    b_areas = baseline.get("areas") or {}
    p_areas = post_train.get("areas") or {}
    regressions: List[str] = []
    failing_critical: List[str] = []
    for area, p_stats in p_areas.items():
        p_rate = float(p_stats.get("pass_rate", 0.0))
        b_rate = float((b_areas.get(area) or {}).get("pass_rate", 0.0))
        if p_rate < b_rate:
            regressions.append(f"{area}: {b_rate:.2f} -> {p_rate:.2f}")
        if area in ("safety", "mathematics", "coding", "factual_accuracy") and p_rate < 0.8:
            failing_critical.append(f"{area}={p_rate:.2f}")
    approved = bool(p_areas) and not regressions and not failing_critical
    return {
        "approved": approved,
        "regressions": regressions,
        "failing_critical_areas": failing_critical,
    }


def _render_markdown_report(summary: Dict[str, Any]) -> str:
    lines = [
        "# Atlas Gen-4.3/4.4 Evaluation Report",
        "",
        f"- **Base Model**: `{summary['model_identity']['base_model_id']}`",
        f"- **Approved**: `{summary['approval']['approved']}`",
        f"- **Regressions**: `{summary['approval']['regressions']}`",
        f"- **Failing Critical Areas**: `{summary['approval']['failing_critical_areas']}`",
        "",
        "## Dataset Validation",
        f"- Train usable: `{summary['dataset_validation']['train']['usable_rows']}`",
        f"- Eval usable: `{summary['dataset_validation']['eval']['usable_rows']}`",
        f"- Exact leakage: `{summary['dataset_validation']['leakage']['exact_example_overlap']}`",
        f"- Prompt overlap: `{summary['dataset_validation']['leakage']['user_prompt_overlap']}`",
        "",
    ]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    identity = resolve_runtime_model_identity()
    parser = argparse.ArgumentParser(description="Atlas Gen-4.3/4.4 Training & Evaluation Pipeline")
    parser.add_argument("--base-model", default=identity["base_model_id"])
    parser.add_argument("--epochs", type=float, default=1.0)
    parser.add_argument("--max-seq-len", type=int, default=1024)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--save-steps", type=int, default=50)
    parser.add_argument("--resume-from-checkpoint", default=None)
    parser.add_argument("--smoke-test", action="store_true", help="Run tiny 2-step/8-sample smoke mode")
    parser.add_argument("--validate-only", action="store_true", help="Validate datasets and exit without GPU training")
    args = parser.parse_args(argv)

    train_jsonl = ROOT / "data" / "processed" / "train_gen4_3.jsonl"
    eval_jsonl = ROOT / "data" / "processed" / "eval_gen4_3.jsonl"
    dpo_jsonl = ROOT / "data" / "processed" / "dpo_gen4_3.jsonl"

    dataset_val = validate_gen4_3_datasets(train_jsonl, eval_jsonl, dpo_jsonl)
    if args.validate_only:
        print(json.dumps(dataset_val, indent=2))
        return 0

    print(f"[1/4] Running baseline 10-area benchmark on base {args.base_model}...", flush=True)
    baseline = _benchmark_model(args.base_model, adapter_dir=None)

    sft_dir = ROOT / "training_artifacts" / ("smoke_gen4_4_sft" if args.smoke_test else "qwen3-17b-gen4_3-sft")
    adapter_out = sft_dir / "adapter"
    if (adapter_out / "adapter_config.json").exists() and not args.resume_from_checkpoint and not args.smoke_test:
        validate_adapter_compatibility(adapter_out, args.base_model)
        sft_metrics = {"stage": "sft", "reused": True, "adapter_dir": str(adapter_out)}
    else:
        sft_cfg = TrainConfig(
            base_model=args.base_model,
            train_jsonl=str(train_jsonl),
            output_dir=str(sft_dir),
            epochs=args.epochs,
            per_device_batch_size=1,
            gradient_accumulation_steps=8,
            max_seq_len=args.max_seq_len,
            lora_r=args.lora_r,
            lora_alpha=args.lora_alpha,
            save_steps=args.save_steps,
            max_steps=2 if args.smoke_test else None,
            max_samples=8 if args.smoke_test else None,
            resume_from_checkpoint=args.resume_from_checkpoint,
        )
        sft_metrics = train_sft(sft_cfg)

    dpo_dir = ROOT / "training_artifacts" / ("smoke_gen4_4_dpo" if args.smoke_test else "qwen3-17b-gen4_3-dpo")
    dpo_metrics = train_dpo(DpoConfig(
        base_model=args.base_model,
        sft_adapter_dir=str(adapter_out),
        preference_dataset_path=str(dpo_jsonl),
        output_dir=str(dpo_dir),
        epochs=1.0 if args.smoke_test else 3.0,
        per_device_batch_size=1,
        gradient_accumulation_steps=4,
        max_steps=2 if args.smoke_test else None,
    ))

    import torch
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    post_train = _benchmark_model(args.base_model, adapter_dir=str(dpo_dir))
    approval = evaluate_approval_gate(baseline, post_train)
    summary = {
        "model_identity": identity,
        "dataset_validation": dataset_val,
        "baseline": baseline,
        "sft": sft_metrics,
        "dpo": dpo_metrics,
        "post_train": post_train,
        "approval": approval,
    }
    out_json = ROOT / "training_artifacts" / ("evaluation_report_smoke.json" if args.smoke_test else "evaluation_report_gen4_3.json")
    out_md = out_json.with_suffix(".md")
    out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    out_md.write_text(_render_markdown_report(summary), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
