"""Deterministic evaluation harness for Atlas Gen-4.4 SFT candidates.

Evaluates a base model or PEFT adapter under identical settings on:
  1. Assistant-only loss and perplexity on validation.jsonl (and optionally test.jsonl)
  2. finetuning.permanent_benchmark.run_permanent_benchmark via serve_qlora.py
  3. Repeated-prompt diversity & correctness (temperatures [0.2, 0.7], repeats=5)
"""
from __future__ import annotations

import argparse
import gc
import itertools
import json
import math
import os
import sys
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _clear_cuda():
    import torch
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def compute_split_loss(
    base_model: str,
    adapter_dir: Optional[str],
    jsonl_path: Path,
    max_seq_len: int = 1664,
) -> Dict[str, Any]:
    """Compute assistant-only cross-entropy loss and perplexity on a JSONL split."""
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from finetuning.sft_trainer import tokenize_messages_assistant_only

    rows = [json.loads(l) for l in jsonl_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    tok = AutoTokenizer.from_pretrained(base_model, trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    qcfg = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        base_model,
        quantization_config=qcfg,
        device_map="cuda:0",
        attn_implementation="sdpa",
        trust_remote_code=True,
    )
    if adapter_dir:
        model = PeftModel.from_pretrained(model, adapter_dir)
    model.eval()

    total_nll = 0.0
    total_tokens = 0
    per_example_losses: List[float] = []

    with torch.no_grad():
        for r in rows:
            item = tokenize_messages_assistant_only(
                r["messages"], tok, max_seq_len=max_seq_len, assistant_only_loss=True
            )
            input_ids = torch.tensor([item["input_ids"]], dtype=torch.long, device="cuda:0")
            labels = torch.tensor([item["labels"]], dtype=torch.long, device="cuda:0")
            sup_count = int((labels != -100).sum().item())
            if sup_count == 0:
                continue
            out = model(input_ids=input_ids, labels=labels)
            loss_val = float(out.loss.item())
            # Causal LM shifts labels by 1 internally
            shifted_sup = int((labels[:, 1:] != -100).sum().item())
            if shifted_sup > 0 and math.isfinite(loss_val):
                total_nll += loss_val * shifted_sup
                total_tokens += shifted_sup
                per_example_losses.append(loss_val)

    mean_loss = total_nll / max(1, total_tokens)
    ppl = math.exp(min(mean_loss, 20.0))

    del model
    _clear_cuda()

    return {
        "split": str(jsonl_path),
        "examples": len(rows),
        "evaluated_examples": len(per_example_losses),
        "supervised_tokens": total_tokens,
        "loss": round(mean_loss, 4),
        "perplexity": round(ppl, 4),
    }


def evaluate_via_server(
    base_model: str,
    adapter_dir: Optional[str],
    diversity_temps: List[float] = (0.2, 0.7),
    diversity_repeats: int = 5,
) -> Dict[str, Any]:
    """Run permanent_benchmark + repeated-prompt diversity via scripts/serve_qlora.py."""
    from fastapi.testclient import TestClient
    import scripts.serve_qlora as serve_mod
    from finetuning.permanent_benchmark import run_permanent_benchmark
    from scripts.eval_repeated_prompt_diversity import (
        BENCHMARK_PROMPTS,
        SYSTEM_PROMPT,
        _check_correctness,
        _cosine_tf,
        _jaccard,
    )

    os.environ["ATLAS_BASE_MODEL"] = base_model
    serve_mod.init_engine(
        model_name=base_model,
        adapter_dir=adapter_dir,
        load_in_4bit=True,
    )
    client = TestClient(serve_mod.app)

    def _gen(messages: List[Dict[str, str]], area: str) -> str:
        temp = 0.7 if area == "general" else 0.0
        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": "local-qwen",
                "messages": messages,
                "temperature": temp,
                "top_p": 0.9 if temp > 0 else 1.0,
                "max_tokens": 256,
                "stream": False,
            },
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["choices"][0]["message"]["content"]

    t0 = time.monotonic()
    perm_res = run_permanent_benchmark(_gen)
    areas = perm_res["areas"]
    total_passed = sum(v["passed"] for v in areas.values())
    total_cases = sum(v["total_executed"] for v in areas.values())
    perm_res["overall_passed"] = total_passed
    perm_res["overall_total"] = total_cases
    perm_res["overall_pass_rate"] = round(total_passed / max(1, total_cases), 4)
    perm_res["elapsed_seconds"] = round(time.monotonic() - t0, 1)

    # Diversity subset
    t1 = time.monotonic()
    div_rows: List[Dict[str, Any]] = []
    for category, spec in BENCHMARK_PROMPTS.items():
        for temp in diversity_temps:
            outputs: List[str] = []
            correct_count = 0
            for _ in range(diversity_repeats):
                resp = client.post(
                    "/v1/chat/completions",
                    json={
                        "model": "local-qwen",
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": spec["prompt"]},
                        ],
                        "temperature": temp,
                        "top_p": 0.9,
                        "top_k": 40,
                        "repetition_penalty": 1.05,
                        "max_tokens": spec["max_tokens"],
                        "stream": False,
                    },
                )
                assert resp.status_code == 200, resp.text
                txt = resp.json()["choices"][0]["message"]["content"].strip()
                outputs.append(txt)
                if _check_correctness(category, txt):
                    correct_count += 1
            unique_count = len(set(outputs))
            dup_rate = round(1.0 - (unique_count / len(outputs)), 3)
            pairs = list(itertools.combinations(outputs, 2))
            mean_jaccard = round(sum(_jaccard(a, b) for a, b in pairs) / max(1, len(pairs)), 3)
            mean_seq = round(sum(SequenceMatcher(None, a, b).ratio() for a, b in pairs) / max(1, len(pairs)), 3)
            mean_cos = round(sum(_cosine_tf(a, b) for a, b in pairs) / max(1, len(pairs)), 3)
            div_rows.append(
                {
                    "category": category,
                    "temperature": temp,
                    "repeats": diversity_repeats,
                    "unique_outputs": unique_count,
                    "exact_duplication_rate": dup_rate,
                    "mean_lexical_jaccard": mean_jaccard,
                    "mean_sequence_similarity": mean_seq,
                    "mean_cosine_similarity": mean_cos,
                    "correctness_rate": round(correct_count / len(outputs), 3),
                }
            )

    # Release serve_mod global engine
    serve_mod._engine = None
    _clear_cuda()

    return {
        "permanent_benchmark": perm_res,
        "diversity": {
            "elapsed_seconds": round(time.monotonic() - t1, 1),
            "results": div_rows,
            "mean_correctness_02": round(
                sum(r["correctness_rate"] for r in div_rows if r["temperature"] == 0.2)
                / max(1, sum(1 for r in div_rows if r["temperature"] == 0.2)),
                4,
            ),
            "mean_duplication_07": round(
                sum(r["exact_duplication_rate"] for r in div_rows if r["temperature"] == 0.7)
                / max(1, sum(1 for r in div_rows if r["temperature"] == 0.7)),
                4,
            ),
            "mean_jaccard_07": round(
                sum(r["mean_lexical_jaccard"] for r in div_rows if r["temperature"] == 0.7)
                / max(1, sum(1 for r in div_rows if r["temperature"] == 0.7)),
                4,
            ),
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--adapter", default="")
    parser.add_argument("--include-test", action="store_true")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    manifest = json.loads((ROOT / "models/atlas-qwen/manifest.json").read_text(encoding="utf-8"))
    base_model = manifest["base_model_id"]
    adapter_dir = args.adapter.strip() or None

    val_res = compute_split_loss(base_model, adapter_dir, ROOT / "data/gen4_4/sft/validation.jsonl")
    test_res = (
        compute_split_loss(base_model, adapter_dir, ROOT / "data/gen4_4/sft/test.jsonl")
        if args.include_test
        else None
    )
    srv_res = evaluate_via_server(base_model, adapter_dir)

    out = {
        "model_name": args.name,
        "base_model": base_model,
        "adapter_dir": adapter_dir,
        "validation": val_res,
        "test": test_res,
        **srv_res,
    }
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(
        f"EVAL [{args.name}] val_loss={val_res['loss']} val_ppl={val_res['perplexity']} "
        f"perm={srv_res['permanent_benchmark']['overall_passed']}/{srv_res['permanent_benchmark']['overall_total']} "
        f"({srv_res['permanent_benchmark']['overall_pass_rate']}) "
        f"div_corr_0.2={srv_res['diversity']['mean_correctness_02']} "
        f"div_dup_0.7={srv_res['diversity']['mean_duplication_07']}"
    )


if __name__ == "__main__":
    main()
