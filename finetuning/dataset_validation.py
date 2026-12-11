"""Reproducible dataset validation for Atlas SFT and DPO JSONL datasets."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _norm_text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip().lower()


def _message_fingerprint(messages: List[Dict[str, Any]]) -> str:
    parts = [f"{str(m.get('role') or '').strip().lower()}:{_norm_text(m.get('content'))}" for m in messages]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _first_user_prompt(messages: List[Dict[str, Any]]) -> str:
    for m in messages:
        if isinstance(m, dict) and str(m.get("role") or "").strip().lower() == "user":
            return _norm_text(m.get("content"))
    return ""


def validate_sft_jsonl(path: Path) -> Dict[str, Any]:
    """Inspect an SFT JSONL file for usability, categories, empties, and duplicates."""
    if not path.is_file():
        return {"path": str(path), "exists": False, "total_rows": 0, "usable_rows": 0}

    total_rows = 0
    usable_rows = 0
    empty_or_malformed = 0
    duplicate_rows = 0
    categories: Counter[str] = Counter()
    fingerprints: set[str] = set()
    user_prompts: set[str] = set()

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        total_rows += 1
        try:
            row = json.loads(raw_line)
        except Exception:
            empty_or_malformed += 1
            continue
        if not isinstance(row, dict):
            empty_or_malformed += 1
            continue
        msgs = row.get("messages")
        if not isinstance(msgs, list) or len(msgs) < 2:
            empty_or_malformed += 1
            continue
        has_user = any(
            isinstance(m, dict) and str(m.get("role") or "").strip().lower() == "user" and str(m.get("content") or "").strip()
            for m in msgs
        )
        has_assistant = any(
            isinstance(m, dict) and str(m.get("role") or "").strip().lower() == "assistant" and str(m.get("content") or "").strip()
            for m in msgs
        )
        if not (has_user and has_assistant):
            empty_or_malformed += 1
            continue

        fp = _message_fingerprint(msgs)
        if fp in fingerprints:
            duplicate_rows += 1
            continue
        fingerprints.add(fp)
        up = _first_user_prompt(msgs)
        if up:
            user_prompts.add(up)
        usable_rows += 1
        cat = str(row.get("category") or row.get("task_type") or "uncategorized").strip()
        categories[cat] += 1

    return {
        "path": str(path),
        "exists": True,
        "total_rows": total_rows,
        "usable_rows": usable_rows,
        "empty_or_malformed": empty_or_malformed,
        "duplicate_rows": duplicate_rows,
        "categories": dict(sorted(categories.items())),
        "_fingerprints": fingerprints,
        "_user_prompts": user_prompts,
    }


def validate_dpo_jsonl(path: Path) -> Dict[str, Any]:
    """Inspect a DPO preference JSONL file for empty, duplicate, identical, or weak pairs."""
    if not path.is_file():
        return {"path": str(path), "exists": False, "total_rows": 0, "usable_rows": 0}

    total_rows = 0
    usable_rows = 0
    empty_or_malformed = 0
    duplicate_rows = 0
    identical_pairs = 0
    weak_or_ambiguous_pairs = 0
    seen: set[Tuple[str, str, str]] = set()
    categories: Counter[str] = Counter()

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        total_rows += 1
        try:
            row = json.loads(raw_line)
        except Exception:
            empty_or_malformed += 1
            continue
        if not isinstance(row, dict):
            empty_or_malformed += 1
            continue

        prompt = str(row.get("prompt") or "").strip()
        chosen = str(row.get("chosen") or "").strip()
        rejected = str(row.get("rejected") or "").strip()
        if not prompt or not chosen or not rejected:
            empty_or_malformed += 1
            continue
        if _norm_text(chosen) == _norm_text(rejected):
            identical_pairs += 1
            continue

        key = (_norm_text(prompt), _norm_text(chosen), _norm_text(rejected))
        if key in seen:
            duplicate_rows += 1
            continue
        seen.add(key)

        # Flag weak/ambiguous distinctions: very short chosen/rejected or >90% token overlap
        chosen_words = set(_norm_text(chosen).split())
        rejected_words = set(_norm_text(rejected).split())
        union = chosen_words | rejected_words
        jaccard = (len(chosen_words & rejected_words) / len(union)) if union else 0.0
        if jaccard > 0.90 or len(chosen) < 12:
            weak_or_ambiguous_pairs += 1

        usable_rows += 1
        cat = str(row.get("category") or "uncategorized").strip()
        categories[cat] += 1

    return {
        "path": str(path),
        "exists": True,
        "total_rows": total_rows,
        "usable_rows": usable_rows,
        "empty_or_malformed": empty_or_malformed,
        "duplicate_rows": duplicate_rows,
        "identical_chosen_rejected": identical_pairs,
        "weak_or_ambiguous_pairs": weak_or_ambiguous_pairs,
        "categories": dict(sorted(categories.items())),
    }


def validate_gen4_3_datasets(
    train_path: Path,
    eval_path: Path,
    dpo_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate SFT train/eval splits (checking leakage) and optional DPO dataset."""
    train_report = validate_sft_jsonl(train_path)
    eval_report = validate_sft_jsonl(eval_path)

    train_fps = train_report.pop("_fingerprints", set())
    eval_fps = eval_report.pop("_fingerprints", set())
    train_prompts = train_report.pop("_user_prompts", set())
    eval_prompts = eval_report.pop("_user_prompts", set())

    exact_leakage = len(train_fps & eval_fps)
    prompt_leakage = len(train_prompts & eval_prompts)

    result: Dict[str, Any] = {
        "train": train_report,
        "eval": eval_report,
        "leakage": {
            "exact_example_overlap": exact_leakage,
            "user_prompt_overlap": prompt_leakage,
        },
    }
    if dpo_path is not None:
        result["dpo"] = validate_dpo_jsonl(dpo_path)
    return result
