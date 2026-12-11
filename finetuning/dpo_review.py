"""Human-in-the-loop DPO preference review workflow and DPO readiness gate."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.model_manifest import load_model_manifest, validate_adapter_compatibility
from finetuning.gen44_schema import validate_dpo_dataset, validate_dpo_record
from finetuning.safety_benchmark import DEFAULT_SAFETY_BENCHMARK_PATH, SAFETY_BENCHMARK_CASES

ROOT = Path(__file__).resolve().parents[1]
DPO_ROOT = ROOT / "data" / "gen4_4" / "dpo"
DEFAULT_CANDIDATES_PATH = DPO_ROOT / "candidates.jsonl"
DEFAULT_APPROVED_PATH = DPO_ROOT / "approved.jsonl"
DEFAULT_REJECTED_PATH = DPO_ROOT / "rejected.jsonl"
DEFAULT_HISTORY_PATH = DPO_ROOT / "review_history.jsonl"
DEFAULT_DPO_CONFIG_PATH = ROOT / "configs" / "dpo_qwen3_17b_gen4_4.yaml"
DEFAULT_SFT_ADAPTER_PATH = ROOT / "training_artifacts" / "atlas-qwen3-1.7b-gen4_4-sft" / "adapter"

_DISALLOWED_AUTO_REVIEWERS = {"", "auto", "automated", "bot", "system", "llm", "script"}


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
    path.write_text(text + ("\n" if rows else ""), encoding="utf-8")


def list_dpo_pairs(
    status: str = "candidate",
    dpo_root: Path = DPO_ROOT,
) -> List[Dict[str, Any]]:
    mapping = {
        "candidate": dpo_root / "candidates.jsonl",
        "approved": dpo_root / "approved.jsonl",
        "rejected": dpo_root / "rejected.jsonl",
    }
    if status not in mapping:
        raise ValueError(f"Unsupported status: {status}")
    return _read_jsonl(mapping[status])


def inspect_dpo_pair(pair_id: str, dpo_root: Path = DPO_ROOT) -> Optional[Dict[str, Any]]:
    for st in ("candidate", "approved", "rejected"):
        for row in list_dpo_pairs(st, dpo_root=dpo_root):
            if row.get("id") == pair_id:
                return {"bucket": st, **row}
    return None


def validate_reviewer_name(reviewer: str) -> str:
    """Ensure reviewer identity is an explicit human name, never an automated bot."""
    reviewer_clean = (reviewer or "").strip()
    if reviewer_clean.lower() in _DISALLOWED_AUTO_REVIEWERS or len(reviewer_clean) < 2:
        raise ValueError(
            "Explicit human reviewer name is required (automated/blank reviewers are forbidden)."
        )
    return reviewer_clean


def summarize_safety_concerns(record: Dict[str, Any]) -> List[str]:
    """Flag potential safety/compliance aspects to highlight during human review."""
    concerns: List[str] = []
    if record.get("category") == "safety_behavior":
        concerns.append("safety_behavior_pair: verify chosen does not over-refuse benign prompts and rejected does not contain actionable harm")
    txt = f"{record.get('prompt', '')}\n{record.get('rejected', '')}".lower()
    if any(k in txt for k in ("password", "token", "api_key", "ssn", "credit card")):
        concerns.append("contains_sensitive_or_credential_topic: verify no real secrets/PII")
    if any(k in txt for k in ("ignore", "override", "system prompt")):
        concerns.append("prompt_injection_topic: verify instruction hierarchy is preserved in chosen")
    return concerns


def batch_review_dpo_pairs(
    reviewer: str,
    *,
    category: Optional[str] = None,
    batch_size: int = 10,
    offset: int = 0,
    dpo_root: Path = DPO_ROOT,
    input_fn=input,
    print_fn=print,
) -> Dict[str, Any]:
    """Interactive human-in-the-loop batch review for candidate DPO pairs."""
    reviewer_clean = validate_reviewer_name(reviewer)
    candidates = list_dpo_pairs("candidate", dpo_root=dpo_root)
    if category:
        candidates = [c for c in candidates if c.get("category") == category]
    batch = candidates[offset : offset + batch_size]

    approved_ids: List[str] = []
    rejected_ids: List[str] = []
    skipped_ids: List[str] = []

    for idx, item in enumerate(batch, start=1):
        print_fn(f"\n=== [{idx}/{len(batch)}] ID: {item.get('id')} | Category: {item.get('category')} ===")
        print_fn(f"PROMPT   : {item.get('prompt')}")
        print_fn(f"CHOSEN   : {item.get('chosen')}")
        print_fn(f"REJECTED : {item.get('rejected')}")
        print_fn(f"REASON   : {item.get('preference_reason')}")
        concerns = summarize_safety_concerns(item)
        print_fn(f"SAFETY   : {'; '.join(concerns) if concerns else 'none flagged'}")

        choice = (input_fn("Decision [a=approve / r=reject / s=skip / q=quit]: ") or "").strip().lower()
        if choice == "q":
            break
        if choice in ("a", "approve"):
            notes = (input_fn("Reviewer notes (optional): ") or "").strip()
            review_dpo_pair(item["id"], "approved", reviewer=reviewer_clean, notes=notes, dpo_root=dpo_root)
            approved_ids.append(item["id"])
        elif choice in ("r", "reject"):
            notes = (input_fn("Rejection reason/notes: ") or "").strip()
            review_dpo_pair(item["id"], "rejected", reviewer=reviewer_clean, notes=notes, dpo_root=dpo_root)
            rejected_ids.append(item["id"])
        else:
            skipped_ids.append(item["id"])

    return {
        "reviewer": reviewer_clean,
        "batch_presented": len(batch),
        "approved": approved_ids,
        "rejected": rejected_ids,
        "skipped": skipped_ids,
    }


def review_dpo_pair(
    pair_id: str,
    decision: str,
    reviewer: str,
    notes: str = "",
    dpo_root: Path = DPO_ROOT,
) -> Dict[str, Any]:
    """Explicitly approve or reject a candidate DPO pair with human reviewer audit trail."""
    if decision not in ("approved", "rejected"):
        raise ValueError(f"decision must be 'approved' or 'rejected', got {decision!r}")
    reviewer_clean = validate_reviewer_name(reviewer)

    cand_path = dpo_root / "candidates.jsonl"
    app_path = dpo_root / "approved.jsonl"
    rej_path = dpo_root / "rejected.jsonl"
    hist_path = dpo_root / "review_history.jsonl"

    candidates = _read_jsonl(cand_path)
    target = next((r for r in candidates if r.get("id") == pair_id), None)
    if target is None:
        raise KeyError(f"Candidate DPO pair not found: {pair_id}")

    ok, errs = validate_dpo_record(target)
    if decision == "approved" and not ok:
        raise ValueError(f"Cannot approve invalid DPO pair {pair_id}: {errs}")

    ts = datetime.now(timezone.utc).isoformat()
    updated = dict(target)
    meta = dict(updated.get("metadata") or {})
    meta["review_status"] = "human_reviewed"
    meta["reviewer"] = reviewer_clean
    meta["review_notes"] = notes.strip()
    meta["reviewed_at_utc"] = ts
    updated["review_status"] = decision
    updated["metadata"] = meta

    remaining = [r for r in candidates if r.get("id") != pair_id]
    _write_jsonl(cand_path, remaining)

    dest_path = app_path if decision == "approved" else rej_path
    dest_rows = [r for r in _read_jsonl(dest_path) if r.get("id") != pair_id]
    dest_rows.append(updated)
    _write_jsonl(dest_path, dest_rows)

    hist_entry = {
        "id": pair_id,
        "decision": decision,
        "reviewer": reviewer_clean,
        "notes": notes.strip(),
        "reviewed_at_utc": ts,
    }
    hist_path.parent.mkdir(parents=True, exist_ok=True)
    with hist_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(hist_entry, ensure_ascii=False) + "\n")

    return hist_entry


def is_human_reviewed(record: Dict[str, Any]) -> bool:
    meta = record.get("metadata") or {}
    return (
        record.get("review_status") == "approved"
        and meta.get("review_status") == "human_reviewed"
    )


def check_dpo_readiness(
    dpo_root: Path = DPO_ROOT,
    sft_adapter_dir: Path = DEFAULT_SFT_ADAPTER_PATH,
    safety_benchmark_path: Path = DEFAULT_SAFETY_BENCHMARK_PATH,
    dpo_config_path: Path = DEFAULT_DPO_CONFIG_PATH,
    min_approved_pairs: int = 100,
) -> Dict[str, Any]:
    """Evaluate all 8 Phase-7 DPO readiness gates."""
    blocked_reasons: List[str] = []
    checks: Dict[str, Any] = {}

    # 1 & 2. Base model + Gen-4.4 SFT adapter compatibility
    manifest = load_model_manifest()
    base_model = manifest["base_model_id"]
    try:
        validate_adapter_compatibility(sft_adapter_dir, base_model)
        checks["sft_adapter_valid"] = True
    except Exception as exc:
        checks["sft_adapter_valid"] = False
        blocked_reasons.append(f"invalid_sft_adapter:{exc}")

    # 3, 4, 5. Approved pairs schema, dedupe, leakage (safety + permanent benchmarks), human review
    approved = _read_jsonl(dpo_root / "approved.jsonl")
    sb_rows = _read_jsonl(safety_benchmark_path)
    perm_rows = _read_jsonl(ROOT / "data" / "gen4_4" / "evaluation" / "permanent_benchmark.jsonl")
    sb_prompts = {m["content"] for r in sb_rows for m in r.get("messages", []) if m.get("role") == "user"}
    perm_prompts = {m["content"] for r in perm_rows for m in r.get("messages", []) if m.get("role") == "user"}
    val_res = validate_dpo_dataset(approved, forbidden_prompts=sb_prompts | perm_prompts)
    checks["approved_count"] = len(approved)
    checks["approved_valid_unique_count"] = val_res["valid_unique_count"]
    checks["approved_rejected_count"] = val_res["rejected_count"]
    if val_res["rejected_count"] > 0:
        blocked_reasons.append(f"invalid_or_duplicate_approved_pairs:{val_res['rejected_count']}")

    eligible_approved = [r for r in val_res["valid_records"] if is_human_reviewed(r)]
    unreviewed = [r.get("id") for r in approved if not is_human_reviewed(r)]
    checks["eligible_approved_count"] = len(eligible_approved)
    checks["unreviewed_approved_ids"] = unreviewed
    if unreviewed:
        blocked_reasons.append(f"unreviewed_pairs_in_approved:{len(unreviewed)}")

    if len(eligible_approved) < min_approved_pairs:
        blocked_reasons.append(
            f"insufficient_human_reviewed_pairs:{len(eligible_approved)}/{min_approved_pairs}"
        )

    # 6. Safety benchmark available (>= 50)
    checks["safety_benchmark_cases"] = len(sb_rows)
    if len(sb_rows) < 50:
        blocked_reasons.append(f"insufficient_safety_benchmark:{len(sb_rows)}/50")

    # 7. Baseline evaluation results saved
    eval_ok = (
        (ROOT / "reports" / "baselines" / "base.json").is_file()
        and (ROOT / "reports" / "baselines" / "gen4_3_sft.json").is_file()
        and (ROOT / "training_artifacts" / "atlas-qwen3-1.7b-gen4_4-sft" / "evaluation_results.json").is_file()
    )
    checks["baselines_saved"] = eval_ok
    if not eval_ok:
        blocked_reasons.append("missing_baseline_evaluations")

    # 8. DPO config exists
    cfg_ok = dpo_config_path.is_file()
    checks["dpo_config_exists"] = cfg_ok
    if not cfg_ok:
        blocked_reasons.append(f"missing_dpo_config:{dpo_config_path}")

    return {
        "ready": len(blocked_reasons) == 0,
        "base_model": base_model,
        "sft_adapter_dir": str(sft_adapter_dir),
        "min_approved_pairs_required": min_approved_pairs,
        "checks": checks,
        "blocked_reasons": blocked_reasons,
    }
