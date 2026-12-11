"""Safeguarded Teacher-Model Candidate Data Generator for Atlas Gen-4.4.

All external API outputs are saved ONLY as `quality_status="candidate"` with
`metadata.review_status="pending_human_review"`. Never auto-approves or
marks generated data as human-reviewed, and never calls external APIs in
`--dry-run` mode or during tests.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from finetuning.gen44_schema import (
    GEN44_SFT_CATEGORIES,
    compute_content_hash,
    map_category,
    normalize_text,
    validate_sft_record,
)

PROMPT_GENERATION_VERSION = "gen4.4-teacher-v1"
DEFAULT_CANDIDATES_PATH = ROOT / "data" / "gen4_4" / "candidates" / "sft_candidates.jsonl"
DEFAULT_APPROVED_PATH = ROOT / "data" / "gen4_4" / "approved" / "sft_approved.jsonl"
DEFAULT_REJECTED_PATH = ROOT / "data" / "gen4_4" / "rejected" / "sft_rejected.jsonl"

# Conservative per-example USD estimate when provider pricing is not exact
ESTIMATED_COST_PER_CALL_USD: Dict[str, float] = {
    "openai": 0.002,
    "gemini": 0.001,
    "anthropic": 0.006,
    "mistral": 0.002,
    "deepseek": 0.001,
}


class BudgetExceededError(RuntimeError):
    """Raised when teacher generation reaches the configured USD budget ceiling."""


def _prompt_hash(prompt: str) -> str:
    return hashlib.sha256(normalize_text(prompt).encode("utf-8")).hexdigest()[:16]


def _default_teacher_call(provider: str, prompt: str, category: str, timeout: float) -> Dict[str, Any]:
    """Call an explicitly requested external provider through backend.llm."""
    from backend import llm as llm_mod

    system_prompt = (
        "You are generating a high-quality, accurate, concise training example for Atlas AI. "
        f"Category: {category}. Never invent facts or include filler."
    )
    llm_mod.set_selected_provider(provider)
    try:
        res = llm_mod.query_llm(
            prompt=prompt,
            system_prompt=system_prompt,
            timeout=timeout,
            return_details=True,
        )
    finally:
        llm_mod.set_selected_provider("auto")

    if isinstance(res, dict):
        return {
            "text": str(res.get("text") or "").strip(),
            "model": str(res.get("model") or provider),
            "provider": str(res.get("provider") or provider),
        }
    return {"text": str(res or "").strip(), "model": provider, "provider": provider}


def generate_teacher_candidates(
    prompts: List[Dict[str, str]],
    provider: str = "openai",
    output_path: Path = DEFAULT_CANDIDATES_PATH,
    dry_run: bool = True,
    max_count: int = 20,
    max_budget_usd: float = 1.0,
    timeout: float = 30.0,
    max_retries: int = 2,
    resume: bool = True,
    teacher_call_fn: Optional[Callable[[str, str, str, float], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Generate candidate SFT examples with strict dry-run, budget, retry, and resume guards."""
    provider_norm = str(provider or "openai").strip().lower()
    if provider_norm not in ESTIMATED_COST_PER_CALL_USD:
        raise ValueError(f"Unsupported teacher provider: {provider!r}")

    existing_prompt_hashes: set[str] = set()
    if resume and output_path.is_file():
        for line in output_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                p = next((m.get("content", "") for m in (rec.get("messages") or []) if m.get("role") == "user"), "")
                if p:
                    existing_prompt_hashes.add(_prompt_hash(p))
            except Exception:
                continue

    est_unit_cost = ESTIMATED_COST_PER_CALL_USD[provider_norm]
    spent_usd = 0.0
    generated: List[Dict[str, Any]] = []
    skipped_existing = 0
    failures: List[Dict[str, str]] = []
    budget_halted = False

    if not dry_run:
        output_path.parent.mkdir(parents=True, exist_ok=True)

    caller = teacher_call_fn or _default_teacher_call

    for item in prompts:
        if len(generated) >= max_count:
            break
        raw_prompt = str(item.get("prompt") or "").strip()
        if not raw_prompt:
            continue
        p_hash = _prompt_hash(raw_prompt)
        if p_hash in existing_prompt_hashes:
            skipped_existing += 1
            continue
        existing_prompt_hashes.add(p_hash)

        if spent_usd + est_unit_cost > max_budget_usd + 1e-9:
            budget_halted = True
            break

        category = map_category(str(item.get("category") or "general_assistant"))
        if category not in GEN44_SFT_CATEGORIES:
            category = "general_assistant"

        if dry_run:
            generated.append({
                "id": f"cand_{provider_norm}_{p_hash}",
                "category": category,
                "source": f"teacher_{provider_norm}_dry_run",
                "messages": [
                    {"role": "user", "content": raw_prompt},
                    {"role": "assistant", "content": "[DRY-RUN CANDIDATE — NO EXTERNAL API CALLED]"},
                ],
                "quality_status": "candidate",
                "metadata": {
                    "source_id": f"prompt_{p_hash}",
                    "review_status": "pending_human_review",
                    "generation_method": "teacher_dry_run",
                    "teacher_provider": provider_norm,
                    "teacher_model": "dry_run",
                    "prompt_version": PROMPT_GENERATION_VERSION,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "dataset_version": "gen4.4",
                },
            })
            spent_usd += est_unit_cost
            continue

        last_err = None
        response_payload = None
        for attempt in range(max(1, max_retries + 1)):
            try:
                response_payload = caller(provider_norm, raw_prompt, category, timeout)
                if response_payload and str(response_payload.get("text") or "").strip():
                    break
                last_err = "empty_response"
            except Exception as exc:
                last_err = f"{type(exc).__name__}"
                if attempt < max_retries:
                    time.sleep(0.2 * (attempt + 1))

        if not response_payload or not str(response_payload.get("text") or "").strip():
            failures.append({"prompt_hash": p_hash, "error": str(last_err or "failed")})
            continue

        spent_usd += est_unit_cost
        msgs = [
            {"role": "user", "content": raw_prompt},
            {"role": "assistant", "content": str(response_payload["text"]).strip()},
        ]
        record = {
            "id": f"cand_{provider_norm}_{p_hash}",
            "category": category,
            "source": f"teacher_{provider_norm}",
            "messages": msgs,
            "quality_status": "candidate",
            "metadata": {
                "source_id": f"prompt_{p_hash}",
                "review_status": "pending_human_review",
                "generation_method": "teacher_api",
                "teacher_provider": str(response_payload.get("provider") or provider_norm),
                "teacher_model": str(response_payload.get("model") or provider_norm),
                "prompt_version": PROMPT_GENERATION_VERSION,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "dataset_version": "gen4.4",
                "content_hash": compute_content_hash(msgs),
            },
        }
        valid, errs = validate_sft_record(record, require_strict_schema=True)
        if not valid:
            failures.append({"prompt_hash": p_hash, "error": ",".join(errs)})
            continue

        generated.append(record)
        with output_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    return {
        "dry_run": dry_run,
        "provider": provider_norm,
        "generated_count": len(generated),
        "skipped_existing": skipped_existing,
        "failures": failures,
        "estimated_spent_usd": round(spent_usd, 4),
        "budget_halted": budget_halted,
        "output_path": str(output_path),
    }


def review_candidate(
    candidate_id: str,
    decision: str,
    candidates_path: Path = DEFAULT_CANDIDATES_PATH,
    approved_path: Path = DEFAULT_APPROVED_PATH,
    rejected_path: Path = DEFAULT_REJECTED_PATH,
    reviewer: str = "human",
) -> Dict[str, Any]:
    """Explicitly approve or reject a candidate record into approved/ or rejected/."""
    if decision not in ("approved", "rejected"):
        raise ValueError("decision must be 'approved' or 'rejected'")
    if not candidates_path.is_file():
        raise FileNotFoundError(f"Candidates file not found: {candidates_path}")

    remaining: List[Dict[str, Any]] = []
    target_rec: Optional[Dict[str, Any]] = None
    for line in candidates_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("id") == candidate_id and target_rec is None:
            target_rec = rec
        else:
            remaining.append(rec)

    if target_rec is None:
        raise KeyError(f"Candidate id not found: {candidate_id}")

    target_rec["quality_status"] = decision
    meta = dict(target_rec.get("metadata") or {})
    meta["review_status"] = "human_reviewed" if decision == "approved" else "rejected"
    meta["reviewed_by"] = reviewer
    meta["reviewed_at"] = datetime.now(timezone.utc).isoformat()
    target_rec["metadata"] = meta

    dest = approved_path if decision == "approved" else rejected_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("a", encoding="utf-8") as f:
        f.write(json.dumps(target_rec, ensure_ascii=False) + "\n")

    candidates_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in remaining) + ("\n" if remaining else ""),
        encoding="utf-8",
    )
    return {"id": candidate_id, "decision": decision, "destination": str(dest)}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Atlas Gen-4.4 Safeguarded Teacher Data Generator")
    parser.add_argument("--provider", default="openai", choices=sorted(ESTIMATED_COST_PER_CALL_USD))
    parser.add_argument("--prompts-jsonl", default=None, help="Input JSONL of {prompt, category} objects")
    parser.add_argument("--output", default=str(DEFAULT_CANDIDATES_PATH))
    parser.add_argument("--execute", action="store_true", help="Actually call external API (otherwise dry-run)")
    parser.add_argument("--dry-run", action="store_true", help="Dry-run without calling external APIs")
    parser.add_argument("--max-count", type=int, default=10)
    parser.add_argument("--max-budget-usd", type=float, default=0.50)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--no-resume", action="store_true")
    args = parser.parse_args(argv)

    is_dry_run = not args.execute or args.dry_run
    prompts: List[Dict[str, str]] = []
    if args.prompts_jsonl:
        p = Path(args.prompts_jsonl)
        prompts = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    else:
        prompts = [
            {"category": "general_assistant", "prompt": "Explain the difference between precision and recall in plain English."},
            {"category": "logical_reasoning", "prompt": "A project has 3 sequential tasks taking 2, 4, and 3 days. What is the critical path duration?"},
        ]

    summary = generate_teacher_candidates(
        prompts=prompts,
        provider=args.provider,
        output_path=Path(args.output),
        dry_run=is_dry_run,
        max_count=args.max_count,
        max_budget_usd=args.max_budget_usd,
        timeout=args.timeout,
        max_retries=args.max_retries,
        resume=not args.no_resume,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
