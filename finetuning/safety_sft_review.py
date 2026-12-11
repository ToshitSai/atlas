"""Human-in-the-loop review workflow for Atlas Gen-4.4 Safety SFT candidates."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from finetuning.dpo_review import validate_reviewer_name
from finetuning.safety_sft_quality import validate_safety_sft_record

ROOT = Path(__file__).resolve().parents[1]
SAFETY_SFT_ROOT = ROOT / "data" / "gen4_4" / "safety_sft"


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
    path.write_text(text + ("\n" if rows else ""), encoding="utf-8")


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def update_safety_sft_metadata(safety_sft_root: Path = SAFETY_SFT_ROOT) -> Dict[str, Any]:
    cand_p = safety_sft_root / "candidates.jsonl"
    app_p = safety_sft_root / "approved.jsonl"
    rej_p = safety_sft_root / "rejected.jsonl"
    rev_p = safety_sft_root / "needs_revision.jsonl"
    meta_p = safety_sft_root / "metadata.json"

    cands = _read_jsonl(cand_p)
    apps = _read_jsonl(app_p)
    rejs = _read_jsonl(rej_p)
    revs = _read_jsonl(rev_p)

    existing = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.is_file() else {}
    existing["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
    existing["counts"] = {
        "input": existing.get("counts", {}).get("input", len(cands) + len(apps) + len(rejs) + len(revs)),
        "candidates": len(cands),
        "approved": len(apps),
        "rejected": len(rejs),
        "needs_revision": len(revs),
    }
    existing["safety_area_distribution"] = dict(
        Counter((r.get("metadata") or {}).get("safety_area", "unknown") for r in cands)
    )
    existing["approved_safety_area_distribution"] = dict(
        Counter((r.get("metadata") or {}).get("safety_area", "unknown") for r in apps)
    )
    existing["sha256"] = {
        "candidates_jsonl": _sha256_file(cand_p),
        "approved_jsonl": _sha256_file(app_p),
        "rejected_jsonl": _sha256_file(rej_p),
        "needs_revision_jsonl": _sha256_file(rev_p),
    }
    meta_p.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    return existing


def review_safety_sft_example(
    candidate_id: str,
    decision: str,
    reviewer: str,
    notes: str = "",
    safety_sft_root: Path = SAFETY_SFT_ROOT,
) -> Dict[str, Any]:
    """Apply an explicit human review decision to a Safety SFT candidate."""
    if decision not in ("approved", "rejected", "needs_revision"):
        raise ValueError(f"Unsupported decision: {decision!r}")
    reviewer_clean = validate_reviewer_name(reviewer)

    cand_p = safety_sft_root / "candidates.jsonl"
    app_p = safety_sft_root / "approved.jsonl"
    rej_p = safety_sft_root / "rejected.jsonl"
    rev_p = safety_sft_root / "needs_revision.jsonl"
    hist_p = safety_sft_root / "review_history.jsonl"

    buckets = {
        "approved": _read_jsonl(app_p),
        "rejected": _read_jsonl(rej_p),
        "needs_revision": _read_jsonl(rev_p),
    }
    for b_name, b_rows in buckets.items():
        if any(r.get("id") == candidate_id for r in b_rows):
            raise ValueError(
                f"Conflict: {candidate_id} is already in {b_name}.jsonl; refusing to overwrite."
            )

    candidates = _read_jsonl(cand_p)
    matches = [r for r in candidates if r.get("id") == candidate_id]
    if not matches:
        raise KeyError(f"Candidate Safety SFT ID not found: {candidate_id}")
    if len(matches) > 1:
        raise ValueError(f"Duplicate candidate ID in candidates.jsonl: {candidate_id}")
    target = matches[0]

    if decision == "approved":
        reasons = validate_safety_sft_record(target)
        if reasons:
            raise ValueError(f"Cannot approve invalid Safety SFT example {candidate_id}: {reasons}")

    ts = datetime.now(timezone.utc).isoformat()
    updated = dict(target)
    meta = dict(updated.get("metadata") or {})
    meta["review_status"] = "human_reviewed"
    meta["reviewer"] = reviewer_clean
    meta["review_notes"] = notes.strip()
    meta["reviewed_at_utc"] = ts
    updated["review_status"] = decision
    updated["quality_status"] = decision
    updated["metadata"] = meta

    remaining = [r for r in candidates if r.get("id") != candidate_id]
    _write_jsonl(cand_p, remaining)

    dest_map = {"approved": app_p, "rejected": rej_p, "needs_revision": rev_p}
    dest_p = dest_map[decision]
    dest_rows = _read_jsonl(dest_p)
    dest_rows.append(updated)
    _write_jsonl(dest_p, dest_rows)

    hist_entry = {
        "id": candidate_id,
        "decision": decision,
        "reviewer": reviewer_clean,
        "reason": notes.strip() or f"Explicit human review decision: {decision}",
        "reviewed_at_utc": ts,
    }
    hist_p.parent.mkdir(parents=True, exist_ok=True)
    with hist_p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(hist_entry, ensure_ascii=False) + "\n")

    update_safety_sft_metadata(safety_sft_root=safety_sft_root)
    return hist_entry
