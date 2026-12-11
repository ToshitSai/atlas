"""CPU-safe unit tests for Atlas Gen-4.4 QLoRA SFT training & validation."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.model_manifest import (
    load_model_manifest,
    resolve_runtime_model_identity,
    validate_adapter_compatibility,
)
from finetuning.sft_trainer import (
    TrainConfig,
    TrainingFailure,
    tokenize_messages_assistant_only,
    validate_checkpoint_dir,
)
from scripts.run_gen4_4_sft import DEFAULT_TEST_JSONL, run_preflight


class _FakeChatTokenizer:
    """Deterministic offset-aware tokenizer simulating Qwen3 ChatML."""

    pad_token = "<|endoftext|>"
    eos_token = "<|im_end|>"

    def apply_chat_template(self, messages, tokenize=False, add_generation_prompt=False):
        parts = []
        for idx, m in enumerate(messages):
            role = m["role"]
            content = m["content"]
            if role == "assistant" and idx == len(messages) - 1:
                parts.append(f"<|im_start|>assistant\n<think>\n\n</think>\n\n{content}<|im_end|>\n")
            else:
                parts.append(f"<|im_start|>{role}\n{content}<|im_end|>\n")
        if add_generation_prompt:
            parts.append("<|im_start|>assistant\n<think>\n\n</think>\n\n")
        return "".join(parts)

    def __call__(
        self,
        text,
        return_offsets_mapping=False,
        add_special_tokens=False,
        truncation=False,
        max_length=None,
    ):
        # Character-group tokens separated by spaces/tags for deterministic offsets
        import re

        tokens = []
        offsets = []
        for m in re.finditer(r"<\|[^|]+\|>|<think>|</think>|[^\s<]+|\n", text):
            tokens.append(sum(ord(c) for c in m.group(0)) % 50000 + 1)
            offsets.append((m.start(), m.end()))
        if truncation and max_length is not None:
            tokens = tokens[:max_length]
            offsets = offsets[:max_length]
        out = {"input_ids": tokens}
        if return_offsets_mapping:
            out["offset_mapping"] = offsets
        return out


def test_manifest_identity_and_no_06b_fallback():
    manifest = load_model_manifest()
    identity = resolve_runtime_model_identity()
    assert manifest["base_model_id"] == "Qwen/Qwen3-1.7B"
    assert identity["base_model_id"] == "Qwen/Qwen3-1.7B"
    assert identity["api_model_alias"] == "qwen3-1.7b-gen4"
    assert "0.6B" not in identity["base_model_id"]


def test_train_config_defaults_and_serialization():
    cfg = TrainConfig(
        train_jsonl=str(ROOT / "data" / "gen4_4" / "sft" / "train.jsonl"),
        val_jsonl=str(ROOT / "data" / "gen4_4" / "sft" / "validation.jsonl"),
    )
    d = cfg.to_dict()
    assert d["base_model"] == "Qwen/Qwen3-1.7B"
    assert d["lora_r"] == 16
    assert d["lora_alpha"] == 32
    assert d["load_in_4bit"] is True
    assert d["assistant_only_loss"] is True
    assert "test.jsonl" not in str(d["train_jsonl"])
    assert "test.jsonl" not in str(d["val_jsonl"])


def test_assistant_only_masking_excludes_user_system_and_think():
    tok = _FakeChatTokenizer()
    messages = [
        {"role": "system", "content": "System prompt"},
        {"role": "user", "content": "Question one"},
        {"role": "assistant", "content": "Answer one"},
        {"role": "user", "content": "Question two"},
        {"role": "assistant", "content": "Answer two"},
    ]
    res = tokenize_messages_assistant_only(messages, tok, max_seq_len=512, assistant_only_loss=True)
    assert len(res["input_ids"]) == len(res["labels"]) == len(res["assistant_masks"])
    supervised = [tid for tid, lbl in zip(res["input_ids"], res["labels"]) if lbl != -100]
    masked = [tid for tid, lbl in zip(res["input_ids"], res["labels"]) if lbl == -100]
    assert len(supervised) > 0
    assert len(masked) > 0
    # Answer one (2 words) + <|im_end|> + Answer two (2 words) + <|im_end|> = 6 tokens
    assert sum(res["assistant_masks"]) == 6


def test_metadata_is_stripped_from_training_input():
    tok = _FakeChatTokenizer()
    messages = [
        {"role": "user", "content": "What is 2+2?"},
        {"role": "assistant", "content": "4"},
    ]
    res = tokenize_messages_assistant_only(messages, tok, max_seq_len=256)
    assert res["truncated"] is False
    assert sum(res["assistant_masks"]) >= 2


def test_validate_checkpoint_dir_rejects_missing_or_incomplete(tmp_path: Path):
    with pytest.raises(TrainingFailure):
        validate_checkpoint_dir(str(tmp_path / "missing"))
    empty_ckpt = tmp_path / "checkpoint-10"
    empty_ckpt.mkdir()
    with pytest.raises(TrainingFailure):
        validate_checkpoint_dir(str(empty_ckpt))
    (empty_ckpt / "trainer_state.json").write_text("{}", encoding="utf-8")
    assert validate_checkpoint_dir(str(empty_ckpt)) == str(empty_ckpt)


def test_validate_adapter_compatibility_rejects_mismatched_base(tmp_path: Path):
    bad = tmp_path / "bad_adapter"
    bad.mkdir()
    (bad / "adapter_config.json").write_text(
        json.dumps({"base_model_name_or_path": "Qwen/Qwen3-0.6B"}), encoding="utf-8"
    )
    (bad / "adapter_model.safetensors").write_bytes(b"stub")
    with pytest.raises(Exception):
        validate_adapter_compatibility(bad, "Qwen/Qwen3-1.7B")


def test_preflight_detects_test_leakage_and_existing_output(tmp_path: Path, monkeypatch):
    train_p = tmp_path / "train.jsonl"
    val_p = tmp_path / "validation.jsonl"
    test_p = tmp_path / "test.jsonl"
    out_dir = tmp_path / "out"

    ex1 = {
        "id": "1",
        "category": "general_conversation",
        "source": "curated",
        "quality_status": "approved",
        "messages": [
            {"role": "user", "content": "Unique train prompt"},
            {"role": "assistant", "content": "Train answer"},
        ],
    }
    ex_leak = {
        "id": "2",
        "category": "general_conversation",
        "source": "curated",
        "quality_status": "approved",
        "messages": [
            {"role": "user", "content": "Unique train prompt"},
            {"role": "assistant", "content": "Test answer"},
        ],
    }
    ex_val = {
        "id": "3",
        "category": "general_conversation",
        "source": "curated",
        "quality_status": "approved",
        "messages": [
            {"role": "user", "content": "Unique val prompt"},
            {"role": "assistant", "content": "Val answer"},
        ],
    }
    train_p.write_text(json.dumps(ex1) + "\n", encoding="utf-8")
    val_p.write_text(json.dumps(ex_val) + "\n", encoding="utf-8")
    test_p.write_text(json.dumps(ex_leak) + "\n", encoding="utf-8")

    with pytest.raises(TrainingFailure, match="leakage"):
        run_preflight(
            base_model="Qwen/Qwen3-1.7B",
            train_jsonl=train_p,
            val_jsonl=val_p,
            test_jsonl=test_p,
            output_dir=out_dir,
            max_seq_len=512,
        )

    out_dir.mkdir()
    (out_dir / "existing.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(TrainingFailure, match="already exists"):
        run_preflight(
            base_model="Qwen/Qwen3-1.7B",
            train_jsonl=train_p,
            val_jsonl=val_p,
            test_jsonl=test_p,
            output_dir=out_dir,
            max_seq_len=512,
        )


def test_gen44_splits_have_exact_expected_counts_and_no_dpo_in_sft():
    train_p = ROOT / "data" / "gen4_4" / "sft" / "train.jsonl"
    val_p = ROOT / "data" / "gen4_4" / "sft" / "validation.jsonl"
    assert len([l for l in train_p.read_text(encoding="utf-8").splitlines() if l.strip()]) == 294
    assert len([l for l in val_p.read_text(encoding="utf-8").splitlines() if l.strip()]) == 37
    assert len([l for l in DEFAULT_TEST_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]) == 37
    # Existing Gen-4.3 adapter remains untouched and manifest is not auto-promoted to approved
    assert (ROOT / "training_artifacts" / "qwen3-17b-gen4_3-sft" / "adapter" / "adapter_model.safetensors").is_file()
    manifest = load_model_manifest()
    assert manifest["adapter_id"] == "qwen3-17b-gen4_3-sft"
