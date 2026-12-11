"""Atlas Gen-4.4 Dataset & Evaluation Management CLI.

Provides reproducible commands with `--dry-run` support for:
  - audit          Audit existing Gen-2/3/4/4.3 datasets
  - validate       Validate any SFT or DPO JSONL file
  - dedupe         Detect exact, normalized, and near-duplicates
  - build          Build data/gen4_4/ SFT splits, DPO pairs, benchmarks, manifests
  - review         Approve or reject a candidate SFT record
  - export-eval    Export permanent and repeated-prompt benchmarks
  - verify-splits  Verify reproducibility of 80/10/10 splits across seeds
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from finetuning.dataset_validation import validate_gen4_3_datasets
from finetuning.gen44_dataset_builder import GEN44_ROOT, build_gen44_artifacts
from finetuning.dpo_review import (
    batch_review_dpo_pairs,
    check_dpo_readiness,
    inspect_dpo_pair,
    list_dpo_pairs,
    review_dpo_pair,
)
from finetuning.safety_sft_review import review_safety_sft_example
from finetuning.gen44_schema import (
    detect_dpo_duplicates,
    detect_duplicates,
    validate_dpo_dataset,
    validate_dpo_record,
    validate_sft_record,
)
from finetuning.permanent_benchmark import export_permanent_benchmark_jsonl
from scripts.eval_repeated_prompt_diversity import BENCHMARK_PROMPTS, TEMPERATURES
from scripts.teacher_generate_gen44 import review_candidate


def _export_repeated_prompt_benchmark(out_path: Path) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows: List[str] = []
    for cat, spec in BENCHMARK_PROMPTS.items():
        rows.append(json.dumps({
            "category": cat,
            "prompt": spec["prompt"],
            "max_tokens": spec["max_tokens"],
            "temperatures": TEMPERATURES,
        }, ensure_ascii=False))
    out_path.write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
    return len(rows)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Atlas Gen-4.4 Dataset & Evaluation CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("audit", help="Audit existing Gen-4.3 datasets and leakage")

    p_val = sub.add_parser("validate", help="Validate an SFT or DPO JSONL file")
    p_val.add_argument("path", help="Path to JSONL file")
    p_val.add_argument("--kind", choices=["sft", "dpo"], default="sft")
    p_val.add_argument("--strict", action="store_true")

    p_dup = sub.add_parser("dedupe", help="Inspect duplicates in an SFT JSONL file (read-only)")
    p_dup.add_argument("path", help="Path to SFT JSONL file")
    p_dup.add_argument("--threshold", type=float, default=0.85)

    p_build = sub.add_parser("build", help="Build data/gen4_4/ artifacts, splits, and manifests")
    p_build.add_argument("--seed", type=int, default=42)
    p_build.add_argument("--dry-run", action="store_true")

    p_rev = sub.add_parser("review", help="Approve or reject a candidate SFT record")
    p_rev.add_argument("--id", required=True, dest="candidate_id")
    p_rev.add_argument("--decision", required=True, choices=["approved", "rejected"])

    p_eval = sub.add_parser("export-eval", help="Export permanent & repeated-prompt benchmarks")
    p_eval.add_argument("--dry-run", action="store_true")

    p_rep = sub.add_parser("verify-splits", help="Verify deterministic split reproducibility")
    p_rep.add_argument("--seed", type=int, default=42)

    p_dpo_list = sub.add_parser("dpo-list", help="List DPO pairs by status bucket")
    p_dpo_list.add_argument("--status", choices=["candidate", "approved", "rejected"], default="candidate")

    p_dpo_insp = sub.add_parser("dpo-inspect", help="Inspect a DPO pair by ID")
    p_dpo_insp.add_argument("--id", required=True, dest="pair_id")

    p_dpo_app = sub.add_parser("dpo-approve", help="Explicitly approve a candidate DPO pair as a human reviewer")
    p_dpo_app.add_argument("--id", required=True, dest="pair_id")
    p_dpo_app.add_argument("--reviewer", required=True)
    p_dpo_app.add_argument("--notes", default="")

    p_dpo_rej = sub.add_parser("dpo-reject", help="Explicitly reject a candidate DPO pair as a human reviewer")
    p_dpo_rej.add_argument("--id", required=True, dest="pair_id")
    p_dpo_rej.add_argument("--reviewer", required=True)
    p_dpo_rej.add_argument("--notes", default="")

    p_dpo_batch = sub.add_parser("dpo-batch-review", help="Interactively review candidate DPO pairs in batches")
    p_dpo_batch.add_argument("--reviewer", required=True)
    p_dpo_batch.add_argument("--category", default=None)
    p_dpo_batch.add_argument("--batch-size", type=int, default=10)
    p_dpo_batch.add_argument("--offset", type=int, default=0)

    p_ssft_rev = sub.add_parser("safety-sft-review", help="Approve, reject, or mark needs_revision for a Safety SFT candidate")
    p_ssft_rev.add_argument("--id", required=True, dest="candidate_id")
    p_ssft_rev.add_argument("--decision", required=True, choices=["approved", "rejected", "needs_revision"])
    p_ssft_rev.add_argument("--reviewer", required=True)
    p_ssft_rev.add_argument("--notes", default="")

    sub.add_parser("dpo-readiness", help="Check all Phase-7 DPO readiness gates")

    args = parser.parse_args(argv)

    if args.command == "audit":
        rep = validate_gen4_3_datasets(
            ROOT / "data" / "processed" / "train_gen4_3.jsonl",
            ROOT / "data" / "processed" / "eval_gen4_3.jsonl",
            ROOT / "data" / "processed" / "dpo_gen4_3.jsonl",
        )
        print(json.dumps(rep, indent=2))
        return 0

    if args.command == "validate":
        p = Path(args.path)
        rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
        invalid = []
        for idx, row in enumerate(rows):
            ok, errs = (
                validate_sft_record(row, require_strict_schema=args.strict)
                if args.kind == "sft"
                else validate_dpo_record(row)
            )
            if not ok:
                invalid.append({"index": idx, "id": row.get("id"), "errors": errs})
        print(json.dumps({"total": len(rows), "valid": len(rows) - len(invalid), "invalid": invalid[:20]}, indent=2))
        return 0 if not invalid else 1

    if args.command == "dedupe":
        p = Path(args.path)
        rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
        res = detect_duplicates(rows, near_dup_threshold=args.threshold)
        res.pop("unique_records", None)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "build":
        res = build_gen44_artifacts(output_root=GEN44_ROOT, seed=args.seed, dry_run=args.dry_run)
        if not args.dry_run:
            perm_n = export_permanent_benchmark_jsonl(GEN44_ROOT / "evaluation" / "permanent_benchmark.jsonl")
            rep_n = _export_repeated_prompt_benchmark(GEN44_ROOT / "evaluation" / "repeated_prompt_benchmark.jsonl")
            res["permanent_benchmark_cases"] = perm_n
            res["repeated_prompt_cases"] = rep_n
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "review":
        res = review_candidate(candidate_id=args.candidate_id, decision=args.decision)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "export-eval":
        if args.dry_run:
            print(json.dumps({"dry_run": True, "permanent_areas": 10, "repeated_prompt_categories": len(BENCHMARK_PROMPTS)}, indent=2))
            return 0
        perm_n = export_permanent_benchmark_jsonl(GEN44_ROOT / "evaluation" / "permanent_benchmark.jsonl")
        rep_n = _export_repeated_prompt_benchmark(GEN44_ROOT / "evaluation" / "repeated_prompt_benchmark.jsonl")
        print(json.dumps({"permanent_benchmark_cases": perm_n, "repeated_prompt_cases": rep_n}, indent=2))
        return 0

    if args.command == "verify-splits":
        r1 = build_gen44_artifacts(seed=args.seed, dry_run=True)
        r2 = build_gen44_artifacts(seed=args.seed, dry_run=True)
        same = (r1["splits"] == r2["splits"]) and (r1["category_distribution"] == r2["category_distribution"])
        print(json.dumps({"reproducible": same, "seed": args.seed, "splits": r1["splits"]}, indent=2))
        return 0 if same else 1

    if args.command == "dpo-list":
        rows = list_dpo_pairs(status=args.status)
        print(json.dumps({"status": args.status, "count": len(rows), "ids": [r.get("id") for r in rows]}, indent=2))
        return 0

    if args.command == "dpo-inspect":
        item = inspect_dpo_pair(args.pair_id)
        if item is None:
            print(json.dumps({"error": f"DPO pair not found: {args.pair_id}"}))
            return 1
        print(json.dumps(item, indent=2))
        return 0

    if args.command in ("dpo-approve", "dpo-reject"):
        decision = "approved" if args.command == "dpo-approve" else "rejected"
        res = review_dpo_pair(
            pair_id=args.pair_id,
            decision=decision,
            reviewer=args.reviewer,
            notes=args.notes,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "dpo-batch-review":
        res = batch_review_dpo_pairs(
            reviewer=args.reviewer,
            category=args.category,
            batch_size=args.batch_size,
            offset=args.offset,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "safety-sft-review":
        res = review_safety_sft_example(
            candidate_id=args.candidate_id,
            decision=args.decision,
            reviewer=args.reviewer,
            notes=args.notes,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "dpo-readiness":
        rep = check_dpo_readiness()
        print(json.dumps(rep, indent=2))
        return 0 if rep["ready"] else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
