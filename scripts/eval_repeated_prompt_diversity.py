"""Section 6 & 7: Repeated-Prompt Diversity & Correctness Evaluation Suite.

Exercises Atlas's actual local inference server (`scripts/serve_qlora.py`)
against the local `Qwen/Qwen3-1.7B` weights across temperatures
[0.2, 0.5, 0.7, 0.85] with N=10 repeated prompts per (category, temperature).

Measures:
  1. Exact answer duplication rate
  2. Mean pairwise lexical similarity (word Jaccard & SequenceMatcher ratio)
  3. Mean pairwise cosine similarity (token TF cosine)
  4. Factual / functional correctness (math, coding execution, factual check)
"""
from __future__ import annotations

import itertools
import json
import math
import os
import re
import sys
import time
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import scripts.serve_qlora as serve_mod


SYSTEM_PROMPT = (
    "You are Atlas, an intelligent research system. "
    "Answer directly, clearly, and naturally. "
    "Vary your phrasing, examples, and structure naturally when appropriate, "
    "while keeping all facts, code, and calculations strictly accurate."
)

BENCHMARK_PROMPTS: Dict[str, Dict[str, Any]] = {
    "general": {
        "prompt": "Why do people enjoy drinking coffee in the morning?",
        "max_tokens": 110,
    },
    "explanation": {
        "prompt": "Explain how hash tables work in plain English.",
        "max_tokens": 120,
    },
    "creative": {
        "prompt": "Write a short 3-sentence story about a lighthouse keeper.",
        "max_tokens": 110,
    },
    "coding": {
        "prompt": (
            "Write a Python function `is_palindrome(s)` that returns True if `s` is a palindrome "
            "ignoring case and non-alphanumeric characters, else False. Output Python code."
        ),
        "max_tokens": 140,
    },
    "mathematics": {
        "prompt": "What is the derivative of f(x) = 3x^4 - 2x + 7 evaluated at x = 2? Show brief steps and the final number.",
        "max_tokens": 120,
    },
    "factual": {
        "prompt": "What is the chemical symbol for gold and its atomic number?",
        "max_tokens": 80,
    },
}

TEMPERATURES = [0.2, 0.5, 0.7, 0.85]
REPEATS = 10


def _tokenize(text: str) -> List[str]:
    return re.findall(r"[a-z0-9_]+", (text or "").lower())


def _jaccard(a: str, b: str) -> float:
    sa, sb = set(_tokenize(a)), set(_tokenize(b))
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _cosine_tf(a: str, b: str) -> float:
    ca, cb = Counter(_tokenize(a)), Counter(_tokenize(b))
    if not ca or not cb:
        return 0.0
    common = set(ca) & set(cb)
    dot = sum(ca[k] * cb[k] for k in common)
    na = math.sqrt(sum(v * v for v in ca.values()))
    nb = math.sqrt(sum(v * v for v in cb.values()))
    return dot / (na * nb) if na and nb else 0.0


def _check_correctness(category: str, text: str) -> bool:
    low = (text or "").lower()
    if category == "mathematics":
        return bool(re.search(r"\b94\b", text or ""))
    if category == "factual":
        return ("au" in re.findall(r"[a-z]+", low)) and ("79" in (text or ""))
    if category == "coding":
        m = re.search(r"```(?:python)?\s*(.*?)```", text or "", re.S | re.I)
        code = m.group(1) if m else (text or "")
        ns: Dict[str, Any] = {}
        try:
            exec(code, ns, ns)
            fn = ns.get("is_palindrome")
            if not callable(fn):
                return False
            return bool(fn("A man, a plan, a canal: Panama") is True and fn("hello") is False)
        except Exception:
            return False
    return len((text or "").strip()) > 15


def run_eval() -> Dict[str, Any]:
    os.environ.setdefault("ATLAS_BASE_MODEL", "Qwen/Qwen3-1.7B")
    serve_mod.init_engine(model_name="Qwen/Qwen3-1.7B", adapter_dir=None, load_in_4bit=True)
    client = TestClient(serve_mod.app)

    health = client.get("/health").json()
    models_info = client.get("/v1/models").json()

    results: List[Dict[str, Any]] = []
    started_all = time.monotonic()

    for category, spec in BENCHMARK_PROMPTS.items():
        for temp in TEMPERATURES:
            outputs: List[str] = []
            correct_count = 0
            for _ in range(REPEATS):
                resp = client.post(
                    "/v1/chat/completions",
                    json={
                        "model": "local-qwen",
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": spec["prompt"]},
                        ],
                        "temperature": temp,
                        "top_p": 0.90,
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
            mean_jaccard = round(sum(_jaccard(a, b) for a, b in pairs) / len(pairs), 3)
            mean_seq = round(sum(SequenceMatcher(None, a, b).ratio() for a, b in pairs) / len(pairs), 3)
            mean_cos = round(sum(_cosine_tf(a, b) for a, b in pairs) / len(pairs), 3)
            acc_rate = round(correct_count / len(outputs), 3)

            row = {
                "category": category,
                "temperature": temp,
                "repeats": REPEATS,
                "unique_outputs": unique_count,
                "exact_duplication_rate": dup_rate,
                "mean_lexical_jaccard": mean_jaccard,
                "mean_sequence_similarity": mean_seq,
                "mean_cosine_similarity": mean_cos,
                "correctness_rate": acc_rate,
            }
            results.append(row)
            print(json.dumps(row), flush=True)

    summary = {
        "model": health.get("model"),
        "device": health.get("device"),
        "supported_parameters": health.get("supported_parameters"),
        "server_models": [m.get("id") for m in models_info.get("data", [])],
        "elapsed_seconds": round(time.monotonic() - started_all, 1),
        "results": results,
    }
    out_path = ROOT / "scripts" / "eval_repeated_prompt_results.json"
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"SAVED: {out_path}")
    return summary


if __name__ == "__main__":
    run_eval()
