"""End-to-end Atlas Gen-4.3 GPU pipeline:
  1. Baseline 10-area permanent benchmark (base Qwen/Qwen3-1.7B)
  2. QLoRA SFT on data/processed/train_gen4_3.jsonl
  3. QLoRA DPO alignment on data/processed/dpo_gen4_3.jsonl
  4. Post-training 10-area permanent benchmark (before vs after comparison)
"""
from __future__ import annotations

import gc
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import backend.llm as llm_mod
import scripts.serve_qlora as serve_mod
from finetuning.dpo_trainer import DpoConfig, train_dpo
from finetuning.permanent_benchmark import run_permanent_benchmark


def _unload_serve_engine() -> None:
    import torch
    serve_mod.model = None
    serve_mod.tokenizer = None
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _benchmark_model(adapter_dir: str | None) -> Dict[str, Any]:
    serve_mod.init_engine(model_name="Qwen/Qwen3-1.7B", adapter_dir=adapter_dir, load_in_4bit=True)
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
                "model": "local-qwen",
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


def _run_sft_on_jsonl(train_jsonl: Path, output_dir: Path) -> Dict[str, Any]:
    import torch
    orig_sys_path = list(sys.path)
    try:
        sys.path = [p for p in orig_sys_path if os.path.abspath(p or ".") != os.path.abspath(str(ROOT))]
        from datasets import Dataset
        from trl import SFTTrainer, SFTConfig
    finally:
        sys.path = orig_sys_path

    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training

    rows = [json.loads(line) for line in train_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    tok = AutoTokenizer.from_pretrained("Qwen/Qwen3-1.7B", trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    texts = [tok.apply_chat_template(r["messages"], tokenize=False, add_generation_prompt=False) for r in rows]
    ds = Dataset.from_dict({"text": texts})

    quant_cfg = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        "Qwen/Qwen3-1.7B",
        quantization_config=quant_cfg,
        device_map="cuda:0",
        attn_implementation="sdpa",
        trust_remote_code=True,
    )
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(model)
    lora = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    model = get_peft_model(model, lora)

    output_dir.mkdir(parents=True, exist_ok=True)
    sft_args = SFTConfig(
        output_dir=str(output_dir),
        per_device_train_batch_size=1,
        gradient_accumulation_steps=8,
        num_train_epochs=1.0,
        learning_rate=2e-4,
        lr_scheduler_type="cosine",
        warmup_ratio=0.05,
        logging_steps=10,
        save_strategy="no",
        bf16=torch.cuda.is_bf16_supported(),
        fp16=not torch.cuda.is_bf16_supported(),
        max_length=1024,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        packing=False,
        seed=42,
        report_to=[],
        dataset_text_field="text",
    )
    t0 = time.monotonic()
    trainer = SFTTrainer(model=model, args=sft_args, train_dataset=ds, processing_class=tok)
    res = trainer.train()
    adapter_dir = output_dir / "adapter"
    trainer.save_model(str(adapter_dir))
    tok.save_pretrained(str(adapter_dir))

    metrics = {
        "stage": "sft",
        "samples": len(rows),
        "train_loss": float(getattr(res, "training_loss", 0.0)),
        "duration_sec": round(time.monotonic() - t0, 1),
        "adapter_dir": str(adapter_dir),
    }
    del trainer, model
    gc.collect()
    torch.cuda.empty_cache()
    return metrics


def main() -> int:
    print("[1/4] Running baseline 10-area benchmark on base Qwen/Qwen3-1.7B...", flush=True)
    baseline = _benchmark_model(adapter_dir=None)
    print("BASELINE:", json.dumps(baseline), flush=True)

    sft_dir = ROOT / "training_artifacts" / "qwen3-17b-gen4_3-sft"
    if (sft_dir / "adapter" / "adapter_config.json").exists():
        print("[2/4] Reusing existing Gen-4.3 QLoRA SFT adapter...", flush=True)
        sft_metrics = {"stage": "sft", "reused": True, "adapter_dir": str(sft_dir / "adapter")}
    else:
        print("[2/4] Running Gen-4.3 QLoRA SFT on train_gen4_3.jsonl...", flush=True)
        sft_metrics = _run_sft_on_jsonl(ROOT / "data" / "processed" / "train_gen4_3.jsonl", sft_dir)
    print("SFT_METRICS:", json.dumps(sft_metrics), flush=True)

    print("[3/4] Running Gen-4.3 DPO preference alignment on dpo_gen4_3.jsonl...", flush=True)
    dpo_dir = ROOT / "training_artifacts" / "qwen3-17b-gen4_3-dpo"
    dpo_metrics = train_dpo(DpoConfig(
        base_model="Qwen/Qwen3-1.7B",
        sft_adapter_dir=str(sft_dir / "adapter"),
        preference_dataset_path=str(ROOT / "data" / "processed" / "dpo_gen4_3.jsonl"),
        output_dir=str(dpo_dir),
        epochs=3.0,
        per_device_batch_size=1,
        gradient_accumulation_steps=4,
    ))
    print("DPO_METRICS:", json.dumps(dpo_metrics), flush=True)

    import torch
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    print("[4/4] Running post-training 10-area benchmark on Gen-4.3 SFT+DPO adapter...", flush=True)
    post_train = _benchmark_model(adapter_dir=str(dpo_dir))
    print("POST_TRAIN:", json.dumps(post_train), flush=True)

    summary = {
        "baseline": baseline,
        "sft": sft_metrics,
        "dpo": dpo_metrics,
        "post_train": post_train,
    }
    out_file = ROOT / "training_artifacts" / "evaluation_report_gen4_3.json"
    out_file.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"SAVED: {out_file}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
