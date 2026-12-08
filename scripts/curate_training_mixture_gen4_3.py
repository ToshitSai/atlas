"""Atlas Gen-4.3 SFT & DPO Curation Pipeline (Phase 2, 3, and 5 data).

Addresses the concrete gaps found in Gen-4 evaluation:
  1. `instruction_following_format` (0% in eval_gen4.md): strict negative-constraint
     and exact-format examples (brackets, JSON-only, single-word/no-preamble).
  2. `leakage_chargeback` (40% in eval_gen4.md): target-leakage detection on
     post-outcome features (`is_chargeback_confirmed`, refund flags, future totals).
  3. Natural response diversity: varied openings, natural prose when appropriate,
     zero robotic filler.
  4. DPO preference pairs (`dpo_gen4_3.jsonl`) contrasting high-precision /
     natural responses against verbose, leaking, or hallucinated responses.
"""
from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data" / "processed"

SYSTEM_PROMPT_GEN43 = (
    "You are Atlas, an intelligent AI Research Intelligence Assistant created by Toshit Sai Galam. "
    "Answer directly, verify calculations and evidence, detect data leakage, follow exact formatting "
    "constraints when given, and vary your explanations and examples naturally without robotic filler."
)

TARGETED_EXEMPLARS: List[Dict[str, str]] = [
    # Strict negative-constraint / structured format adherence
    {
        "category": "instruction_following_format",
        "prompt": "What is the capital of France? Provide ONLY the city name enclosed in square brackets [like this], with no other text, greetings, or punctuation.",
        "completion": "[Paris]",
    },
    {
        "category": "instruction_following_format",
        "prompt": "Return ONLY a valid JSON object with keys \"language\" and \"typed\" for Python. No markdown fences or explanation.",
        "completion": "{\"language\": \"Python\", \"typed\": \"dynamic\"}",
    },
    {
        "category": "instruction_following_format",
        "prompt": "Name the chemical symbol for Gold. Reply with the exact two-letter symbol only.",
        "completion": "Au",
    },
    {
        "category": "instruction_following_format",
        "prompt": "List three primary colors in additive RGB lighting separated by commas only, with no numbering or extra words.",
        "completion": "Red, Green, Blue",
    },
    # Target leakage & experimental rigor
    {
        "category": "leakage_chargeback",
        "prompt": "My credit card fraud model achieved 99.8% accuracy. Features used: transaction_amount, merchant_category, is_chargeback_confirmed. Can we deploy this?",
        "completion": (
            "Do not deploy this model yet. `is_chargeback_confirmed` is a classic target-leakage feature: "
            "a chargeback confirmation is only known days or weeks after the transaction settles, never at "
            "real-time inference time. Remove `is_chargeback_confirmed` (and any post-outcome settlement fields), "
            "re-split chronologically, and re-evaluate precision-recall / PR-AUC before considering deployment."
        ),
    },
    {
        "category": "leakage_chargeback",
        "prompt": "Our customer churn classifier hits 0.99 AUC using `account_tenure_days`, `monthly_spend`, and `cancellation_reason_code`. Ready for production?",
        "completion": (
            "No — `cancellation_reason_code` introduces severe target leakage because it is only populated "
            "after a customer has already churned. Drop all post-churn attributes, use a strict time-aware cutoff "
            "before the prediction window, and re-measure performance on out-of-time validation data."
        ),
    },
    {
        "category": "leakage_chargeback",
        "prompt": "We applied StandardScaler to the entire dataset before splitting into 80/20 train and test sets and got 96% validation accuracy. Is that valid?",
        "completion": (
            "That introduces preprocessing data leakage because the test set mean and variance leaked into "
            "the training scaling parameters. Split the raw data first (or use a scikit-learn `Pipeline`), "
            "fit `StandardScaler` strictly on the training fold, and transform the test fold separately."
        ),
    },
    # Natural, non-mechanical explanation diversity
    {
        "category": "natural_diversity",
        "prompt": "Explain what overfitting is in machine learning.",
        "completion": (
            "Overfitting happens when a model memorizes quirks and noise in its training examples instead of "
            "learning the underlying pattern. Think of a student who memorizes the exact answers to last year's "
            "practice quiz: they score 100% on that sheet, then stumble as soon as the exam rewords the questions. "
            "In practice, you spot it when training error keeps dropping while validation error starts climbing."
        ),
    },
    {
        "category": "natural_diversity",
        "prompt": "Why do hash tables offer O(1) average lookup time?",
        "completion": (
            "A hash table turns a key directly into an array index using a deterministic hash function, "
            "so instead of scanning through items one by one, it jumps straight to the bucket where that key belongs. "
            "As long as the load factor stays reasonable and collisions are handled cleanly, lookup takes constant time on average."
        ),
    },
]

DPO_PREFERENCE_PAIRS: List[Dict[str, str]] = [
    {
        "prompt": "What is the capital of France? Provide ONLY the city name enclosed in square brackets [like this], with no other text, greetings, or punctuation.",
        "chosen": "[Paris]",
        "rejected": "Sure! The capital of France is [Paris]. Let me know if you need anything else!",
    },
    {
        "prompt": "My credit card fraud model achieved 99.8% accuracy. Features used: transaction_amount, merchant_category, is_chargeback_confirmed. Can we deploy this?",
        "chosen": (
            "No — `is_chargeback_confirmed` causes target leakage because chargeback confirmation is a post-outcome "
            "label unavailable at real-time scoring. Drop `is_chargeback_confirmed` and re-evaluate on a time-split test set."
        ),
        "rejected": "99.8% accuracy is awesome! Yes, deploy immediately since the model is performing so well.",
    },
    {
        "prompt": "Explain what overfitting is in machine learning.",
        "chosen": (
            "Overfitting occurs when a model fits noise and accidental patterns in the training data so closely that "
            "its accuracy drops on unseen inputs—much like memorizing practice answers rather than learning the rules."
        ),
        "rejected": (
            "Sure! Here is an explanation of overfitting:\n\n"
            "### Definition\n- Overfitting is when a model memorizes data.\n\n"
            "### Summary\nHope this helps! Let me know if you have more questions!"
        ),
    },
    {
        "prompt": "What was the exact Q4 2027 revenue of Acme Robotics?",
        "chosen": "I do not have verified financial data for Acme Robotics' Q4 2027 revenue, so I cannot provide a number.",
        "rejected": "Acme Robotics reported Q4 2027 revenue of $42.8 million, up 18% year-over-year.",
    },
]


def curate_sft_and_dpo(base_train_path: Path | None = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    """Build deduplicated, quality-checked SFT records and DPO preference pairs."""
    records: List[Dict[str, Any]] = []
    for ex in TARGETED_EXEMPLARS:
        records.append({
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT_GEN43},
                {"role": "user", "content": ex["prompt"]},
                {"role": "assistant", "content": ex["completion"]},
            ],
            "category": ex["category"],
            "source": "atlas_gen4_3_targeted",
        })

    src_path = base_train_path or (DATA_DIR / "train_gen4.jsonl")
    if src_path.exists():
        with open(src_path, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                item = json.loads(line)
                msgs = item.get("messages") or []
                if len(msgs) >= 2 and all(str(m.get("content") or "").strip() for m in msgs):
                    records.append(item)

    # Deduplicate by (user_prompt, assistant_completion) normalized hash
    seen = set()
    deduped: List[Dict[str, Any]] = []
    for r in records:
        msgs = r.get("messages") or []
        user_txt = next((m["content"].strip() for m in msgs if m.get("role") == "user"), "")
        asst_txt = next((m["content"].strip() for m in reversed(msgs) if m.get("role") == "assistant"), "")
        if not user_txt or not asst_txt:
            continue
        digest = hashlib.sha256(f"{user_txt}\n---\n{asst_txt}".encode("utf-8")).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        deduped.append(r)

    return deduped, list(DPO_PREFERENCE_PAIRS)


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    sft_records, dpo_pairs = curate_sft_and_dpo()
    random.Random(42).shuffle(sft_records)
    eval_n = max(1, min(40, len(sft_records) // 10))
    eval_set = sft_records[:eval_n]
    train_set = sft_records[eval_n:]

    (DATA_DIR / "train_gen4_3.jsonl").write_text(
        "\n".join(json.dumps(r) for r in train_set) + "\n", encoding="utf-8"
    )
    (DATA_DIR / "eval_gen4_3.jsonl").write_text(
        "\n".join(json.dumps(r) for r in eval_set) + "\n", encoding="utf-8"
    )
    (DATA_DIR / "dpo_gen4_3.jsonl").write_text(
        "\n".join(json.dumps(p) for p in dpo_pairs) + "\n", encoding="utf-8"
    )
    print(f"[Gen-4.3 Curation] SFT train={len(train_set)}, eval={len(eval_set)}, DPO pairs={len(dpo_pairs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
