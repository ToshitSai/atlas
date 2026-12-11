"""Canonical Gen-4.4 SFT & DPO dataset schema, validation, and deduplication."""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional, Set, Tuple

GEN44_SFT_CATEGORIES: Tuple[str, ...] = (
    "general_assistant",
    "logical_reasoning",
    "mathematics",
    "coding_debugging",
    "factual_qa",
    "instruction_following",
    "summarization_rewriting",
    "document_rag",
    "safety_responsible",
    "natural_diversity",
)

GEN44_DPO_CATEGORIES: Tuple[str, ...] = (
    "factual_correctness",
    "reasoning_quality",
    "instruction_following",
    "natural_writing",
    "appropriate_length",
    "hallucination_avoidance",
    "code_correctness",
    "calculation_correctness",
    "user_intent",
    "safety_behavior",
    "context_retention",
)

CATEGORY_ALIASES: Dict[str, str] = {
    "general_instruction": "general_assistant",
    "general_conversation": "general_assistant",
    "general": "general_assistant",
    "communication_identity": "general_assistant",
    "identity": "general_assistant",
    "multi_turn": "general_assistant",
    "project_continuity": "general_assistant",
    "reasoning": "logical_reasoning",
    "scientific_reasoning": "logical_reasoning",
    "research_planning": "logical_reasoning",
    "research": "logical_reasoning",
    "science_math": "mathematics",
    "mathematics": "mathematics",
    "coding": "coding_debugging",
    "tool_calling": "coding_debugging",
    "tool_intelligence": "coding_debugging",
    "tool_selection": "coding_debugging",
    "factual": "factual_qa",
    "science": "factual_qa",
    "instruction_following_format": "instruction_following",
    "evidence_grounding": "document_rag",
    "leakage_chargeback": "logical_reasoning",
    "natural_diversity": "natural_diversity",
}

ALLOWED_QUALITY_STATUSES = {"approved", "candidate", "rejected"}
ALLOWED_REVIEW_STATUSES = {"human_reviewed", "pending_human_review", "auto_validated", "rejected"}

_PII_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"),
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
)


def normalize_text(text: Any) -> str:
    return " ".join(str(text or "").split()).strip().lower()


def tokenize_words(text: Any) -> List[str]:
    return re.findall(r"[a-z0-9_]+", normalize_text(text))


def jaccard_similarity(a: str, b: str) -> float:
    sa, sb = set(tokenize_words(a)), set(tokenize_words(b))
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def compute_content_hash(messages: List[Dict[str, str]]) -> str:
    parts = [f"{m['role']}:{normalize_text(m['content'])}" for m in messages]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def map_category(raw_category: str) -> str:
    key = normalize_text(raw_category).replace(" ", "_").replace("-", "_")
    if key in GEN44_SFT_CATEGORIES:
        return key
    return CATEGORY_ALIASES.get(key, "general_assistant")


def extract_primary_prompt(messages: List[Dict[str, Any]]) -> str:
    for m in messages:
        if isinstance(m, dict) and str(m.get("role") or "").strip().lower() == "user":
            return str(m.get("content") or "").strip()
    return ""


def extract_final_answer(messages: List[Dict[str, Any]]) -> str:
    for m in reversed(messages):
        if isinstance(m, dict) and str(m.get("role") or "").strip().lower() == "assistant":
            return str(m.get("content") or "").strip()
    return ""


def validate_sft_record(record: Dict[str, Any], require_strict_schema: bool = False) -> Tuple[bool, List[str]]:
    """Validate an SFT JSONL record, role alternation, non-empty content, and safety."""
    errors: List[str] = []
    if not isinstance(record, dict):
        return False, ["record_not_dict"]

    if require_strict_schema:
        if not str(record.get("id") or "").strip():
            errors.append("missing_id")
        cat = str(record.get("category") or "").strip()
        if cat not in GEN44_SFT_CATEGORIES:
            errors.append(f"invalid_category:{cat}")
        if str(record.get("quality_status") or "").strip() not in ALLOWED_QUALITY_STATUSES:
            errors.append("invalid_quality_status")
        meta = record.get("metadata")
        if not isinstance(meta, dict):
            errors.append("missing_metadata")
        elif str(meta.get("review_status") or "").strip() not in ALLOWED_REVIEW_STATUSES:
            errors.append("invalid_review_status")

    msgs = record.get("messages")
    if not isinstance(msgs, list) or len(msgs) < 2:
        return False, errors + ["invalid_or_short_messages"]

    seen_roles: List[str] = []
    for idx, m in enumerate(msgs):
        if not isinstance(m, dict):
            errors.append(f"message_{idx}_not_dict")
            continue
        role = str(m.get("role") or "").strip().lower()
        content = str(m.get("content") or "").strip()
        if role not in ("system", "user", "assistant"):
            errors.append(f"message_{idx}_invalid_role:{role}")
        if not content:
            errors.append(f"message_{idx}_empty_content")
        if idx > 0 and role == "system":
            errors.append("system_role_must_be_first")
        if role in ("user", "assistant"):
            if seen_roles and seen_roles[-1] == role:
                errors.append(f"consecutive_{role}_messages")
            seen_roles.append(role)
        for pat in _PII_PATTERNS:
            if pat.search(content):
                errors.append("potential_secret_or_pii_leak")
                break
        if '"review_status"' in content or '"source_id"' in content:
            errors.append("metadata_leaked_into_message_text")

    if not seen_roles or seen_roles[0] != "user" or seen_roles[-1] != "assistant":
        errors.append("conversation_must_start_user_and_end_assistant")

    return len(errors) == 0, errors


def strip_metadata_for_training(record: Dict[str, Any]) -> Dict[str, Any]:
    """Return only clean conversation messages for Qwen tokenizer chat-template formatting."""
    clean_msgs = [
        {"role": str(m["role"]).strip().lower(), "content": str(m["content"]).strip()}
        for m in record["messages"]
    ]
    return {"messages": clean_msgs}


def validate_dpo_record(record: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Validate a Gen-4.4 DPO preference pair for meaningful distinction and formatting."""
    errors: List[str] = []
    if not isinstance(record, dict):
        return False, ["record_not_dict"]

    if not str(record.get("id") or "").strip():
        errors.append("missing_id")
    prompt = str(record.get("prompt") or "").strip()
    chosen = str(record.get("chosen") or "").strip()
    rejected = str(record.get("rejected") or "").strip()

    if not prompt:
        errors.append("empty_prompt")
    if not chosen:
        errors.append("empty_chosen")
    if not rejected:
        errors.append("empty_rejected")
    if chosen and rejected:
        if normalize_text(chosen) == normalize_text(rejected):
            errors.append("identical_chosen_and_rejected")
        elif jaccard_similarity(chosen, rejected) > 0.90 and abs(len(chosen) - len(rejected)) < 15:
            errors.append("weak_or_trivial_distinction")

    cat = str(record.get("category") or "").strip()
    if cat not in GEN44_DPO_CATEGORIES:
        errors.append(f"invalid_dpo_category:{cat}")
    if not str(record.get("preference_reason") or "").strip():
        errors.append("missing_preference_reason")
    if str(record.get("review_status") or "").strip() not in ALLOWED_QUALITY_STATUSES | ALLOWED_REVIEW_STATUSES:
        errors.append("invalid_review_status")

    for txt in (prompt, chosen, rejected):
        for pat in _PII_PATTERNS:
            if pat.search(txt):
                errors.append("potential_secret_or_pii_leak")
                break

    return len(errors) == 0, errors


def detect_duplicates(
    records: List[Dict[str, Any]],
    near_dup_threshold: float = 0.85,
) -> Dict[str, Any]:
    """Run deterministic exact, normalized-prompt, and lightweight Jaccard near-duplicate detection."""
    seen_hashes: Set[str] = set()
    seen_prompts: Dict[str, str] = {}
    unique_records: List[Dict[str, Any]] = []
    exact_dups: List[str] = []
    norm_prompt_dups: List[str] = []
    near_dups: List[Dict[str, Any]] = []
    prompt_bank: List[Tuple[str, str]] = []

    for rec in records:
        rec_id = str(rec.get("id") or "")
        msgs = rec.get("messages") or []
        h = compute_content_hash(msgs)
        if h in seen_hashes:
            exact_dups.append(rec_id)
            continue
        seen_hashes.add(h)

        prompt_norm = normalize_text(extract_primary_prompt(msgs))
        if prompt_norm in seen_prompts:
            norm_prompt_dups.append(rec_id)
            continue

        matched_near = None
        if len(tokenize_words(prompt_norm)) >= 5:
            for prev_id, prev_p in prompt_bank:
                sim = jaccard_similarity(prompt_norm, prev_p)
                if sim >= near_dup_threshold:
                    matched_near = (prev_id, round(sim, 3))
                    break
        if matched_near is not None:
            near_dups.append({"id": rec_id, "matched_id": matched_near[0], "similarity": matched_near[1]})
            continue

        seen_prompts[prompt_norm] = rec_id
        prompt_bank.append((rec_id, prompt_norm))
        unique_records.append(rec)

    return {
        "input_count": len(records),
        "unique_count": len(unique_records),
        "exact_duplicates": len(exact_dups),
        "normalized_prompt_duplicates": len(norm_prompt_dups),
        "near_duplicates": len(near_dups),
        "near_duplicate_details": near_dups[:25],
        "unique_records": unique_records,
    }


def detect_dpo_duplicates(
    records: List[Dict[str, Any]],
    near_dup_threshold: float = 0.85,
) -> Dict[str, Any]:
    """Detect exact, normalized-prompt, and near-duplicate DPO preference pairs."""
    seen_hashes: Set[str] = set()
    seen_prompts: Dict[str, str] = {}
    unique_records: List[Dict[str, Any]] = []
    exact_dups: List[str] = []
    norm_prompt_dups: List[str] = []
    near_dups: List[Dict[str, Any]] = []
    prompt_bank: List[Tuple[str, str]] = []

    for rec in records:
        rec_id = str(rec.get("id") or "")
        prompt = str(rec.get("prompt") or "")
        chosen = str(rec.get("chosen") or "")
        rejected = str(rec.get("rejected") or "")
        pair_hash = hashlib.sha256(
            f"{normalize_text(prompt)}\n{normalize_text(chosen)}\n{normalize_text(rejected)}".encode("utf-8")
        ).hexdigest()
        if pair_hash in seen_hashes:
            exact_dups.append(rec_id)
            continue
        seen_hashes.add(pair_hash)

        prompt_norm = normalize_text(prompt)
        if prompt_norm in seen_prompts:
            norm_prompt_dups.append(rec_id)
            continue

        matched_near = None
        if len(tokenize_words(prompt_norm)) >= 5:
            for prev_id, prev_p in prompt_bank:
                sim = jaccard_similarity(prompt_norm, prev_p)
                if sim >= near_dup_threshold:
                    matched_near = (prev_id, round(sim, 3))
                    break
        if matched_near is not None:
            near_dups.append({"id": rec_id, "matched_id": matched_near[0], "similarity": matched_near[1]})
            continue

        seen_prompts[prompt_norm] = rec_id
        prompt_bank.append((rec_id, prompt_norm))
        unique_records.append(rec)

    return {
        "input_count": len(records),
        "unique_count": len(unique_records),
        "exact_duplicates": len(exact_dups),
        "exact_duplicate_ids": exact_dups,
        "normalized_prompt_duplicates": len(norm_prompt_dups),
        "normalized_prompt_duplicate_ids": norm_prompt_dups,
        "near_duplicates": len(near_dups),
        "near_duplicate_details": near_dups[:25],
        "unique_records": unique_records,
    }


def validate_dpo_dataset(
    records: List[Dict[str, Any]],
    forbidden_prompts: Optional[Set[str]] = None,
    near_dup_threshold: float = 0.85,
) -> Dict[str, Any]:
    """Validate DPO pairs for schema, quality, duplicates, and benchmark leakage."""
    valid_schema: List[Dict[str, Any]] = []
    rejected_records: List[Dict[str, Any]] = []
    forbidden_norm = {normalize_text(p) for p in (forbidden_prompts or set()) if p}

    for idx, rec in enumerate(records):
        ok, errs = validate_dpo_record(rec)
        p_norm = normalize_text(str(rec.get("prompt") or "")) if isinstance(rec, dict) else ""
        if p_norm and p_norm in forbidden_norm:
            errs = list(errs) + ["eval_or_benchmark_leakage"]
            ok = False
        if not ok:
            rejected_records.append({
                "index": idx,
                "id": rec.get("id") if isinstance(rec, dict) else None,
                "reason_codes": errs,
                "record": rec,
            })
        else:
            valid_schema.append(rec)

    dedup = detect_dpo_duplicates(valid_schema, near_dup_threshold=near_dup_threshold)
    unique_ids = {r.get("id") for r in dedup["unique_records"]}
    for rec in valid_schema:
        rid = rec.get("id")
        if rid not in unique_ids:
            reason = "duplicate_exact_pair" if rid in dedup["exact_duplicate_ids"] else (
                "duplicate_normalized_prompt" if rid in dedup["normalized_prompt_duplicate_ids"]
                else "near_duplicate_prompt"
            )
            rejected_records.append({
                "id": rid,
                "reason_codes": [reason],
                "record": rec,
            })

    return {
        "input_count": len(records),
        "valid_unique_count": len(dedup["unique_records"]),
        "rejected_count": len(rejected_records),
        "exact_duplicates": dedup["exact_duplicates"],
        "normalized_prompt_duplicates": dedup["normalized_prompt_duplicates"],
        "near_duplicates": dedup["near_duplicates"],
        "valid_records": dedup["unique_records"],
        "rejected_records": rejected_records,
    }
