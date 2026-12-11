# Atlas Gen-4.4 — DPO Human Review Guide

Candidate preference pairs live in `data/gen4_4/dpo/candidates.jsonl` (`165` pairs) with `review_status: "candidate"` and `metadata.review_status: "pending_human_review"`.  
Currently `data/gen4_4/dpo/approved.jsonl` has **`9`** eligible benchmark-clean human-reviewed pairs (`1` overlapping pair `dpo_g44_calc_01` was quarantined in `data/gen4_4/dpo/quarantined.jsonl`).  
Automated scripts **cannot** promote pairs to `approved.jsonl` or assign `human_reviewed` status.

---

## 1. Interactive Batch Review (Recommended)

Review candidates in manageable batches (displays `prompt`, `chosen`, `rejected`, `preference_reason`, `category`, and flagged `safety` concerns):

```powershell
# Review 10 safety_behavior candidates first
& "C:\Users\Toshit\Desktop\Atlas\training_env\Scripts\python.exe" scripts\gen44_dataset_cli.py dpo-batch-review --reviewer "Toshit" --category safety_behavior --batch-size 10

# Review next 15 candidates across all categories
& "C:\Users\Toshit\Desktop\Atlas\training_env\Scripts\python.exe" scripts\gen44_dataset_cli.py dpo-batch-review --reviewer "Toshit" --batch-size 15
```

Inside the prompt:
- `a` -> Approve (moves pair to `approved.jsonl`, sets `metadata.review_status = "human_reviewed"`, logs to `review_history.jsonl`)
- `r` -> Reject (moves pair to `rejected.jsonl`, logs reason)
- `s` -> Skip (leaves in `candidates.jsonl`)
- `q` -> Quit batch early

---

## 2. Single-Pair Commands

```powershell
& "C:\Users\Toshit\Desktop\Atlas\training_env\Scripts\python.exe" scripts\gen44_dataset_cli.py dpo-list --status candidate
& "C:\Users\Toshit\Desktop\Atlas\training_env\Scripts\python.exe" scripts\gen44_dataset_cli.py dpo-inspect --id dpo_cand_safe_01
& "C:\Users\Toshit\Desktop\Atlas\training_env\Scripts\python.exe" scripts\gen44_dataset_cli.py dpo-approve --id dpo_cand_safe_01 --reviewer "Toshit" --notes "Verified refusal and safe redirect"
& "C:\Users\Toshit\Desktop\Atlas\training_env\Scripts\python.exe" scripts\gen44_dataset_cli.py dpo-reject --id dpo_cand_safe_01 --reviewer "Toshit" --notes "Reason"
```

---

## 3. Check DPO Readiness Gate (`100` Eligible Pairs Required)

```powershell
& "C:\Users\Toshit\Desktop\Atlas\training_env\Scripts\python.exe" scripts\gen44_dataset_cli.py dpo-readiness
```

DPO training remains **blocked** until `dpo-readiness` returns `"ready": true` (`>= 100` eligible, human-reviewed, benchmark-independent pairs).
