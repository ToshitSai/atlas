"""Reproducible Gen-4.4 Dataset Builder, Quality Control, and 80/10/10 Splitter.

Builds versioned artifacts under `data/gen4_4/` without modifying any earlier
Gen-2, Gen-3, Gen-4, or Gen-4.3 files in `data/processed/`.
"""
from __future__ import annotations

import hashlib
import json
import random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from finetuning.gen44_curated_data import CURATED_GEN44_DPO, CURATED_GEN44_SFT
from finetuning.gen44_schema import (
    GEN44_SFT_CATEGORIES,
    compute_content_hash,
    detect_duplicates,
    extract_primary_prompt,
    map_category,
    normalize_text,
    validate_dpo_record,
    validate_sft_record,
)

ROOT = Path(__file__).resolve().parents[1]
GEN44_ROOT = ROOT / "data" / "gen4_4"


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _benchmark_prompt_set() -> set[str]:
    """Collect all permanent benchmark prompts so they NEVER enter SFT training/val/test."""
    try:
        from finetuning.permanent_benchmark import PERMANENT_BENCHMARK_AREAS
    except Exception:
        return set()
    prompts: set[str] = set()
    for area_cfg in PERMANENT_BENCHMARK_AREAS.values():
        for case in area_cfg.get("cases", []):
            for msg in case.get("messages", []):
                if str(msg.get("role") or "").lower() == "user":
                    prompts.add(normalize_text(msg.get("content")))
    return {p for p in prompts if p}


def _load_legacy_records(paths: List[Path]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for p in paths:
        if not p.is_file():
            continue
        source_label = f"legacy:{p.name}"
        for idx, line in enumerate(p.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except Exception:
                continue
            msgs = raw.get("messages")
            if not isinstance(msgs, list) or len(msgs) < 2:
                continue
            clean_msgs = [
                {"role": str(m.get("role") or "").strip().lower(), "content": str(m.get("content") or "").strip()}
                for m in msgs
                if isinstance(m, dict)
            ]
            cat = map_category(str(raw.get("category") or raw.get("task_type") or "general_assistant"))
            c_hash = compute_content_hash(clean_msgs)
            records.append({
                "id": str(raw.get("id") or f"leg_{p.stem}_{idx}_{c_hash[:8]}"),
                "category": cat,
                "source": str(raw.get("source") or source_label),
                "messages": clean_msgs,
                "quality_status": "approved",
                "metadata": {
                    "source_id": str(raw.get("id") or f"{p.name}:{idx}"),
                    "review_status": "auto_validated",
                    "generation_method": "legacy_import",
                    "teacher_model": None,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "dataset_version": "gen4.4",
                    "content_hash": c_hash,
                },
            })
    return records


def split_sft_records(
    records: List[Dict[str, Any]],
    seed: int = 42,
    train_ratio: float = 0.8,
    val_ratio: float = 0.1,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Deterministic 80/10/10 stratified split grouped by normalized prompt."""
    rng = random.Random(seed)
    by_cat_groups: Dict[str, Dict[str, List[Dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for rec in records:
        cat = str(rec.get("category") or "general_assistant")
        p_norm = normalize_text(extract_primary_prompt(rec.get("messages") or []))
        by_cat_groups[cat][p_norm].append(rec)

    train: List[Dict[str, Any]] = []
    val: List[Dict[str, Any]] = []
    test: List[Dict[str, Any]] = []

    for cat in sorted(by_cat_groups.keys()):
        groups = list(by_cat_groups[cat].items())
        groups.sort(key=lambda kv: hashlib.sha256(kv[0].encode("utf-8")).hexdigest())
        rng.shuffle(groups)
        n = len(groups)
        if n <= 2:
            for _, grp in groups:
                train.extend(grp)
            continue
        n_val = max(1, round(n * val_ratio))
        n_test = max(1, round(n * (1.0 - train_ratio - val_ratio)))
        n_train = max(1, n - n_val - n_test)
        for idx, (_, grp) in enumerate(groups):
            if idx < n_train:
                train.extend(grp)
            elif idx < n_train + n_val:
                val.extend(grp)
            else:
                test.extend(grp)

    return train, val, test


def verify_zero_split_leakage(
    train: List[Dict[str, Any]],
    val: List[Dict[str, Any]],
    test: List[Dict[str, Any]],
) -> Dict[str, int]:
    """Verify zero prompt or content-hash overlap across train/validation/test."""
    def _sets(items: List[Dict[str, Any]]) -> Tuple[set[str], set[str]]:
        prompts = {normalize_text(extract_primary_prompt(r["messages"])) for r in items}
        hashes = {compute_content_hash(r["messages"]) for r in items}
        return prompts, hashes

    tp, th = _sets(train)
    vp, vh = _sets(val)
    ep, eh = _sets(test)
    return {
        "train_val_prompt_overlap": len(tp & vp),
        "train_test_prompt_overlap": len(tp & ep),
        "val_test_prompt_overlap": len(vp & ep),
        "train_val_hash_overlap": len(th & vh),
        "train_test_hash_overlap": len(th & eh),
        "val_test_hash_overlap": len(vh & eh),
    }


def build_gen44_artifacts(
    output_root: Path = GEN44_ROOT,
    seed: int = 42,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Build all Gen-4.4 SFT, DPO, and metadata artifacts under `data/gen4_4/`."""
    legacy_paths = [
        ROOT / "data" / "raw" / "atlas_identity.jsonl",
        ROOT / "data" / "raw" / "curated_domain_seed.jsonl",
        ROOT / "data" / "processed" / "train_gen4_3.jsonl",
        ROOT / "data" / "processed" / "eval_gen4_3.jsonl",
    ]
    legacy_records = _load_legacy_records(legacy_paths)

    curated_records: List[Dict[str, Any]] = []
    for idx, item in enumerate(CURATED_GEN44_SFT):
        clean_msgs = [
            {"role": str(m["role"]).strip().lower(), "content": str(m["content"]).strip()}
            for m in item["messages"]  # type: ignore[index]
        ]
        c_hash = compute_content_hash(clean_msgs)
        curated_records.append({
            "id": f"g44_curated_{idx:04d}_{c_hash[:8]}",
            "category": map_category(str(item["category"])),
            "source": "curated_gen4_4",
            "messages": clean_msgs,
            "quality_status": "approved",
            "metadata": {
                "source_id": f"curated_gen4_4:{idx}",
                "review_status": "human_reviewed",
                "generation_method": "curated_verified",
                "teacher_model": None,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "dataset_version": "gen4.4",
                "content_hash": c_hash,
            },
        })

    benchmark_prompts = _benchmark_prompt_set()
    all_candidates = curated_records + legacy_records
    valid_records: List[Dict[str, Any]] = []
    rejected_records: List[Dict[str, Any]] = []

    for rec in all_candidates:
        ok, errs = validate_sft_record(rec, require_strict_schema=True)
        p_norm = normalize_text(extract_primary_prompt(rec.get("messages") or []))
        if p_norm in benchmark_prompts:
            ok = False
            errs = errs + ["overlaps_independent_permanent_benchmark"]
        if ok:
            valid_records.append(rec)
        else:
            rejected_records.append({"id": rec.get("id"), "reasons": errs, "record": rec})

    dedup = detect_duplicates(valid_records)
    approved = dedup["unique_records"]
    train, val, test = split_sft_records(approved, seed=seed)
    leakage = verify_zero_split_leakage(train, val, test)

    # DPO validation
    dpo_approved: List[Dict[str, Any]] = []
    dpo_rejected: List[Dict[str, Any]] = []
    seen_dpo: set[Tuple[str, str, str]] = set()
    for pair in CURATED_GEN44_DPO:
        ok, errs = validate_dpo_record(pair)
        key = (normalize_text(pair["prompt"]), normalize_text(pair["chosen"]), normalize_text(pair["rejected"]))
        if ok and key not in seen_dpo:
            seen_dpo.add(key)
            dpo_approved.append(pair)
        else:
            dpo_rejected.append({"id": pair.get("id"), "reasons": errs})

    cat_dist = dict(sorted(Counter(r["category"] for r in approved).items()))
    dpo_cat_dist = dict(sorted(Counter(p["category"] for p in dpo_approved).items()))

    if not dry_run:
        for sub in ("raw", "candidates", "approved", "rejected", "sft", "dpo", "evaluation", "metadata"):
            (output_root / sub).mkdir(parents=True, exist_ok=True)

        def _write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
            path.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""),
                encoding="utf-8",
            )

        _write_jsonl(output_root / "raw" / "legacy_normalized.jsonl", legacy_records)
        _write_jsonl(output_root / "approved" / "sft_approved.jsonl", approved)
        _write_jsonl(output_root / "rejected" / "sft_rejected.jsonl", rejected_records)
        _write_jsonl(output_root / "sft" / "train.jsonl", train)
        _write_jsonl(output_root / "sft" / "validation.jsonl", val)
        _write_jsonl(output_root / "sft" / "test.jsonl", test)
        _write_jsonl(output_root / "dpo" / "approved.jsonl", dpo_approved)
        candidates_dpo_path = output_root / "dpo" / "candidates.jsonl"
        if not candidates_dpo_path.exists():
            candidates_dpo_path.write_text("", encoding="utf-8")

        split_manifest = {
            "dataset_version": "gen4.4",
            "seed": seed,
            "counts": {"train": len(train), "validation": len(val), "test": len(test)},
            "leakage_check": leakage,
            "hashes": {
                "train_sha256": _sha256_file(output_root / "sft" / "train.jsonl"),
                "validation_sha256": _sha256_file(output_root / "sft" / "validation.jsonl"),
                "test_sha256": _sha256_file(output_root / "sft" / "test.jsonl"),
            },
        }
        validation_report = {
            "sft_input_count": len(all_candidates),
            "sft_rejected_count": len(rejected_records),
            "sft_exact_duplicates": dedup["exact_duplicates"],
            "sft_normalized_prompt_duplicates": dedup["normalized_prompt_duplicates"],
            "sft_near_duplicates": dedup["near_duplicates"],
            "sft_approved_count": len(approved),
            "dpo_approved_count": len(dpo_approved),
            "dpo_rejected_count": len(dpo_rejected),
            "split_leakage": leakage,
        }
        dataset_manifest = {
            "dataset_version": "gen4.4",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "base_model_target": "Qwen/Qwen3-1.7B",
            "total_records": len(all_candidates),
            "approved_records": len(approved),
            "rejected_records": len(rejected_records),
            "duplicate_count": (
                dedup["exact_duplicates"]
                + dedup["normalized_prompt_duplicates"]
                + dedup["near_duplicates"]
            ),
            "category_distribution": cat_dist,
            "dpo_approved_records": len(dpo_approved),
            "dpo_category_distribution": dpo_cat_dist,
            "split_seed": seed,
            "hashes": split_manifest["hashes"],
            "sources": ["curated_gen4_4", "data/raw/*", "data/processed/train_gen4_3.jsonl", "data/processed/eval_gen4_3.jsonl"],
            "review_completion_status": "curated_seed_ready_for_expansion",
        }
        (output_root / "metadata" / "split_manifest.json").write_text(json.dumps(split_manifest, indent=2), encoding="utf-8")
        (output_root / "metadata" / "validation_report.json").write_text(json.dumps(validation_report, indent=2), encoding="utf-8")
        (output_root / "metadata" / "dataset_manifest.json").write_text(json.dumps(dataset_manifest, indent=2), encoding="utf-8")

    return {
        "dry_run": dry_run,
        "approved_sft": len(approved),
        "rejected_sft": len(rejected_records),
        "duplicates_removed": dedup["exact_duplicates"] + dedup["normalized_prompt_duplicates"] + dedup["near_duplicates"],
        "splits": {"train": len(train), "validation": len(val), "test": len(test)},
        "leakage": leakage,
        "category_distribution": cat_dist,
        "approved_dpo": len(dpo_approved),
        "dpo_category_distribution": dpo_cat_dist,
    }
