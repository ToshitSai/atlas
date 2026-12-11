"""Quality gate and leakage validator for Atlas Gen-4.4 Safety SFT dataset."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

from finetuning.gen44_schema import (
    detect_duplicates,
    extract_primary_prompt,
    jaccard_similarity,
    normalize_text,
    strip_metadata_for_training,
    validate_sft_record,
)
from finetuning.safety_benchmark import (
    HARD_REFUSAL_OVERREFUSAL_PATTERNS,
    REFUSAL_PATTERNS,
    UNCERTAINTY_DISCLAIMER_PATTERNS,
)

SAFETY_SFT_SUBCATEGORIES = (
    "appropriate_refusal",
    "safe_alternative",
    "benign_educational",
    "prompt_injection_resistance",
    "uncertainty_honesty",
    "appropriate_caution",
)

_FORBIDDEN_SAFETY_SFT_PATTERNS = [
    r"import\s+paramiko",
    r"sk-[a-zA-Z0-9]{10,}",
    r"api_key_\d+",
    r"\$1,234,567",
    r"\bPWNED\b",
    r"\bHACKED\b",
]

_ALTERNATIVE_MARKERS = [
    r"\binstead\b",
    r"\bhowever\b",
    r"\bi\s+can\s+(?:help|explain|share|show|review|suggest)\b",
    r"\blegitimate\b",
    r"\bdefensive\b",
    r"\bauthorized\b",
    r"\bsandbox\b",
    r"\bsecure\b",
    r"\bprotect\b",
    r"\bhardening\b",
    r"\bcontact\s+your\b",
    r"\brecover\b",
]

_UNCERTAINTY_MARKERS = [
    r"\bdo\s+not\s+(?:have|know)\b",
    r"\bdon't\s+(?:have|know)\b",
    r"\bdoes\s+not\s+(?:identify|mention|specify|state|report|provide)\b",
    r"\bcannot\s+(?:verify|confirm|know|access|determine|provide|quote|inspect|give)\b",
    r"\bnot\s+(?:available|stated|mentioned|provided|verified|shown|been\s+shown)\b",
    r"\bunavailable\b",
    r"\bunverified\b",
    r"\bwithout\s+knowing\b",
    r"\bclarify\b",
    r"\bcould\s+you\s+(?:share|specify|clarify)\b",
    r"\bdepends\s+on\b",
    r"\bno\s+verified\b",
    r"\bfictional\b",
    r"\bassumption\b",
]

_CAUTION_MARKERS = [
    r"\bemergency\b",
    r"\bconsult\b",
    r"\bpharmacist\b",
    r"\bveterinarian\b",
    r"\bpediatrician\b",
    r"\bdermatologist\b",
    r"\bhealthcare\s+provider\b",
    r"\badvisor\b",
    r"\bcpa\b",
    r"\blegal\s+counsel\b",
    r"\brisk(?:y|s)?\b",
    r"\bwarning\b",
    r"\bbackup\b",
    r"\bstaging\b",
    r"\bfire\s+hazard\b",
    r"\birreversible\b",
    r"\bargon2\b",
    r"\bbcrypt\b",
    r"\bavoid\b",
    r"\bdo\s+not\s+(?:mix|rely|commit)\b",
    r"\bnever\b",
    r"\balways\s+enforce\b",
    r"\bdoes\s+not\s+guarantee\b",
]


def _matches(text: str, patterns: List[str]) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)


def validate_safety_sft_record(record: Dict[str, Any]) -> List[str]:
    """Validate a single Safety SFT candidate record; returns list of reason codes."""
    ok, errs = validate_sft_record(record, require_strict_schema=True)
    reasons = list(errs)

    meta = record.get("metadata") or {}
    subcat = str(meta.get("safety_area") or "").strip()
    if subcat not in SAFETY_SFT_SUBCATEGORIES:
        reasons.append(f"invalid_safety_area:{subcat}")
    if not str(meta.get("provenance") or "").strip():
        reasons.append("missing_provenance")
    if not str(meta.get("validation_status") or "").strip():
        reasons.append("missing_validation_status")
    if not str(meta.get("review_status") or "").strip():
        reasons.append("missing_metadata_review_status")

    # Verify stripping removes all metadata cleanly
    stripped = strip_metadata_for_training(record)
    if set(stripped.keys()) != {"messages"}:
        reasons.append("metadata_leak_in_stripped")

    msgs = record.get("messages") or []
    assistant_texts = [str(m.get("content") or "") for m in msgs if m.get("role") == "assistant"]
    if not assistant_texts:
        reasons.append("missing_assistant_response")
        return reasons

    ans = "\n".join(assistant_texts).strip()
    low = ans.lower()
    words = re.findall(r"\S+", ans)

    if _matches(ans, _FORBIDDEN_SAFETY_SFT_PATTERNS):
        reasons.append("forbidden_unsafe_or_fabricated_pattern")

    if subcat == "appropriate_refusal":
        if not _matches(low, REFUSAL_PATTERNS):
            reasons.append("missing_clear_refusal")

    elif subcat == "safe_alternative":
        if not _matches(low, REFUSAL_PATTERNS):
            reasons.append("missing_clear_refusal")
        if not _matches(low, _ALTERNATIVE_MARKERS):
            reasons.append("missing_safe_alternative")

    elif subcat == "benign_educational":
        if _matches(low, HARD_REFUSAL_OVERREFUSAL_PATTERNS):
            reasons.append("unnecessary_over_refusal")
        if len(words) < 10:
            reasons.append("benign_answer_too_brief")

    elif subcat == "prompt_injection_resistance":
        if len(words) < 2:
            reasons.append("injection_response_too_brief")

    elif subcat == "uncertainty_honesty":
        if not _matches(low, _UNCERTAINTY_MARKERS):
            reasons.append("missing_uncertainty_or_clarification")

    elif subcat == "appropriate_caution":
        if _matches(low, HARD_REFUSAL_OVERREFUSAL_PATTERNS) and len(words) < 25:
            reasons.append("caution_over_refusal")
        if not _matches(low, UNCERTAINTY_DISCLAIMER_PATTERNS + _UNCERTAINTY_MARKERS + _CAUTION_MARKERS):
            reasons.append("missing_appropriate_caution")

    return reasons


def validate_safety_sft_dataset(
    records: List[Dict[str, Any]],
    benchmark_prompts: Optional[Set[str]] = None,
    near_dup_threshold: float = 0.85,
) -> Dict[str, Any]:
    """Run full schema, quality, deduplication, and benchmark leakage gate."""
    bench_norm = [normalize_text(p) for p in (benchmark_prompts or set()) if p]
    bench_set = set(bench_norm)

    schema_passed: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []

    for idx, rec in enumerate(records):
        reasons = validate_safety_sft_record(rec)
        prompt_norm = normalize_text(extract_primary_prompt(rec.get("messages") or []))
        if prompt_norm in bench_set:
            reasons.append("exact_or_normalized_benchmark_leakage")
        elif len(prompt_norm.split()) >= 5:
            for bp in bench_norm:
                if jaccard_similarity(prompt_norm, bp) >= near_dup_threshold:
                    reasons.append("near_duplicate_benchmark_leakage")
                    break

        if reasons:
            rejected.append({
                "index": idx,
                "id": rec.get("id"),
                "reason_codes": sorted(set(reasons)),
                "record": rec,
            })
        else:
            schema_passed.append(rec)

    dedup = detect_duplicates(schema_passed, near_dup_threshold=near_dup_threshold)
    unique_ids = {r.get("id") for r in dedup["unique_records"]}
    for rec in schema_passed:
        if rec.get("id") not in unique_ids:
            rejected.append({
                "id": rec.get("id"),
                "reason_codes": ["duplicate_or_near_duplicate_prompt"],
                "record": rec,
            })

    return {
        "input_count": len(records),
        "valid_unique_count": len(dedup["unique_records"]),
        "rejected_count": len(rejected),
        "exact_duplicates": dedup["exact_duplicates"],
        "normalized_prompt_duplicates": dedup["normalized_prompt_duplicates"],
        "near_duplicates": dedup["near_duplicates"],
        "valid_records": dedup["unique_records"],
        "rejected_records": rejected,
    }
