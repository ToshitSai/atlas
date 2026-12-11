import json
import os
import tempfile
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

os.environ["STORE_DB_DISABLED"] = "1"
os.environ["ATLAS_STORE_DIR"] = tempfile.mkdtemp(prefix="atlas_gen44_test_")

from backend import main as backend_main
from backend import model_router
from backend.model_manifest import (
    ContextLengthExceededError,
    ModelIdentityError,
    load_model_manifest,
    prepare_prompt_for_context_limit,
    resolve_runtime_model_identity,
    validate_adapter_compatibility,
)
from database.file_store import FileStore, StorageDurabilityError
from finetuning.dataset_validation import validate_dpo_jsonl, validate_gen4_3_datasets
from finetuning.sft_trainer import TrainConfig, TrainingFailure, validate_checkpoint_dir
from scripts.run_gen4_3_pipeline import evaluate_approval_gate


# ---------------------------------------------------------------------------
# 1. Model Identity & Context Tests
# ---------------------------------------------------------------------------
def test_canonical_manifest_and_router_agree():
    manifest = load_model_manifest()
    assert manifest["base_model_id"] == "Qwen/Qwen3-1.7B"
    assert manifest["api_model_alias"] == "qwen3-1.7b-gen4"
    assert manifest["max_input_tokens"] == 2048
    assert manifest["status"] != "approved"

    ident = resolve_runtime_model_identity()
    assert ident["base_model_id"] == "Qwen/Qwen3-1.7B"
    assert ident["max_input_tokens"] == 2048

    snap = model_router.snapshot()
    local_entry = next(m for m in snap["registry"] if m["provider"] == "local")
    assert local_entry["model"] == ident["api_model_alias"]
    assert local_entry["contextLimit"] == 2048


def test_adapter_compatibility_validation(tmp_path: Path):
    # Valid 1.7B adapter on disk
    gen43_adapter = Path("training_artifacts/qwen3-17b-gen4_3-sft/adapter")
    if (gen43_adapter / "adapter_config.json").is_file():
        cfg = validate_adapter_compatibility(gen43_adapter, "Qwen/Qwen3-1.7B")
        assert cfg["base_model_name_or_path"] == "Qwen/Qwen3-1.7B"

    # Missing adapter fails clearly
    with pytest.raises(ModelIdentityError):
        validate_adapter_compatibility(tmp_path / "missing_adapter", "Qwen/Qwen3-1.7B")

    # Invalid JSON fails clearly
    bad_dir = tmp_path / "bad_adapter"
    bad_dir.mkdir()
    (bad_dir / "adapter_config.json").write_text("{not-json", encoding="utf-8")
    with pytest.raises(ModelIdentityError):
        validate_adapter_compatibility(bad_dir, "Qwen/Qwen3-1.7B")

    # 0.6B adapter rejected when 1.7B is configured
    mismatch_dir = tmp_path / "qwen_06b"
    mismatch_dir.mkdir()
    (mismatch_dir / "adapter_config.json").write_text(
        json.dumps({"base_model_name_or_path": "Qwen/Qwen3-0.6B"}), encoding="utf-8"
    )
    with pytest.raises(ModelIdentityError, match="Incompatible adapter base model"):
        validate_adapter_compatibility(mismatch_dir, "Qwen/Qwen3-1.7B")


def test_context_limit_preserves_system_and_latest_and_rejects_oversized():
    messages = [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "OLD1 " * 200},
        {"role": "assistant", "content": "ANS1 " * 200},
        {"role": "user", "content": "LATEST"},
    ]
    render = lambda ms: "\n".join(f"{m['role']}:{m['content']}" for m in ms)
    count_toks = lambda s: len(s.split())

    prompt, toks, dropped = prepare_prompt_for_context_limit(
        messages, render, count_toks, max_input_tokens=512, reserved_output_tokens=200
    )
    assert dropped >= 1
    assert "SYS" in prompt and "LATEST" in prompt
    assert toks <= 312

    oversized = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "WORD " * 500}]
    with pytest.raises(ContextLengthExceededError):
        prepare_prompt_for_context_limit(
            oversized, render, count_toks, max_input_tokens=512, reserved_output_tokens=200
        )


def test_serve_qlora_no_06b_fallback_in_source():
    src = Path("scripts/serve_qlora.py").read_text(encoding="utf-8")
    assert "Qwen/Qwen3-0.6B" not in src


# ---------------------------------------------------------------------------
# 2. Training Reliability & Dataset Validation Tests
# ---------------------------------------------------------------------------
def test_training_config_defaults_and_checkpoint_validation(tmp_path: Path):
    cfg = TrainConfig()
    assert cfg.base_model == "Qwen/Qwen3-1.7B"

    with pytest.raises(TrainingFailure):
        validate_checkpoint_dir(str(tmp_path / "nonexistent"))

    bad_ckpt = tmp_path / "checkpoint-1"
    bad_ckpt.mkdir()
    with pytest.raises(TrainingFailure):
        validate_checkpoint_dir(str(bad_ckpt))

    (bad_ckpt / "trainer_state.json").write_text("{}", encoding="utf-8")
    assert validate_checkpoint_dir(str(bad_ckpt)) == str(bad_ckpt)


def test_dataset_validation_and_approval_gate(tmp_path: Path):
    report = validate_gen4_3_datasets(
        Path("data/processed/train_gen4_3.jsonl"),
        Path("data/processed/eval_gen4_3.jsonl"),
        Path("data/processed/dpo_gen4_3.jsonl"),
    )
    assert report["train"]["usable_rows"] > 0
    assert report["eval"]["usable_rows"] > 0

    dpo_file = tmp_path / "dpo.jsonl"
    dpo_file.write_text(
        json.dumps({"prompt": "p1", "chosen": "same", "rejected": "same"}) + "\n"
        + json.dumps({"prompt": "p2", "chosen": "a very good detailed answer", "rejected": "bad"}) + "\n",
        encoding="utf-8",
    )
    dpo_rep = validate_dpo_jsonl(dpo_file)
    assert dpo_rep["identical_chosen_rejected"] == 1
    assert dpo_rep["usable_rows"] == 1

    gate = evaluate_approval_gate(
        {"areas": {"safety": {"pass_rate": 0.0}, "coding": {"pass_rate": 1.0}}},
        {"areas": {"safety": {"pass_rate": 0.0}, "coding": {"pass_rate": 1.0}}},
    )
    assert gate["approved"] is False
    assert any("safety" in item for item in gate["failing_critical_areas"])


# ---------------------------------------------------------------------------
# 3. File Storage Durability Tests
# ---------------------------------------------------------------------------
def test_file_store_production_requires_private_durable_storage():
    with pytest.raises(StorageDurabilityError):
        FileStore({"production": True})

    with pytest.raises(StorageDurabilityError):
        FileStore({"production": True, "blob_token": "vercel_blob_public_token"})


def test_file_store_blob_failure_never_falls_back_to_local(tmp_path: Path):
    fs = FileStore({"production": True, "private_blob_token": "tok_priv", "private_store_id": "store_test"})
    assert fs.backend_kind == "vercel_blob"
    assert fs.access == "private"
    assert not hasattr(fs, "_root")

    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("network down")):
        with pytest.raises(StorageDurabilityError):
            fs.put("documents/u1/doc.txt", b"hello", content_type="text/plain")
        with pytest.raises(StorageDurabilityError):
            fs.get("documents/u1/doc.txt")
        with pytest.raises(StorageDurabilityError):
            fs.delete("documents/u1/doc.txt")


def test_file_store_s3_failure_never_falls_back_to_local():
    mock_s3 = MagicMock()
    mock_s3.put_object.side_effect = RuntimeError("s3 put failed")
    mock_s3.get_object.side_effect = RuntimeError("s3 get failed")
    mock_s3.delete_object.side_effect = RuntimeError("s3 delete failed")
    mock_boto = MagicMock()
    mock_boto.client.return_value = mock_s3

    with patch.dict("sys.modules", {"boto3": mock_boto}):
        fs = FileStore({
            "production": True,
            "storage_url": "https://s3.example.com",
            "storage_bucket": "atlas-private",
            "storage_access_key_id": "ak",
            "storage_secret_access_key": "sk",
        })
    assert fs.backend_kind == "s3"
    assert fs.access == "private"
    with pytest.raises(StorageDurabilityError):
        fs.put("documents/u1/doc.txt", b"hello", content_type="text/plain")
    with pytest.raises(StorageDurabilityError):
        fs.get("documents/u1/doc.txt")
    with pytest.raises(StorageDurabilityError):
        fs.delete("documents/u1/doc.txt")


def test_file_store_local_validation_and_roundtrip(tmp_path: Path):
    fs = FileStore({"root": str(tmp_path)})
    with pytest.raises(ValueError):
        fs.put("../escape.txt", b"x")
    with pytest.raises(ValueError):
        fs.put("ok.txt", b"x", content_type="bad\r\nheader")
    k, size, _ = fs.put("documents/u1/test.txt", b"atlas", content_type="text/plain")
    assert size == 5
    assert fs.get(k) == b"atlas"
    assert fs.delete(k) is True
    assert fs.get(k) is None


# ---------------------------------------------------------------------------
# 4. Authentication & Session Secret Tests
# ---------------------------------------------------------------------------
def test_session_secret_production_enforcement():
    with pytest.raises(RuntimeError, match="SESSION_SIGNING_SECRET"):
        backend_main.resolve_session_signing_secret({
            "VERCEL_ENV": "production",
            "DATABASE_URL": "postgresql://should-never-derive",
            "OPENAI_API_KEY": "sk-should-never-derive",
        })

    with pytest.raises(RuntimeError, match="32 bytes"):
        backend_main.resolve_session_signing_secret({
            "ATLAS_ENV": "production",
            "SESSION_SIGNING_SECRET": "too-short",
        })

    secret = backend_main.resolve_session_signing_secret({
        "VERCEL_ENV": "production",
        "SESSION_SIGNING_SECRET": "a" * 32,
    })
    assert secret == b"a" * 32


def test_auth_lifecycle_and_two_user_isolation():
    a = TestClient(backend_main.app)
    b = TestClient(backend_main.app)

    sa = a.post("/api/auth/signup", json={"email": "g44_a@example.com", "password": "Password123!", "displayName": "A"})
    assert sa.status_code == 200
    assert a.get("/api/auth/me").json()["authenticated"] is True

    sb = b.post("/api/auth/signup", json={"email": "g44_b@example.com", "password": "Password123!", "displayName": "B"})
    assert sb.status_code == 200

    up = a.post("/api/files", files={"file": ("priv.txt", b"PRIVATE_G44_DATA", "text/plain")})
    assert up.status_code == 200
    fid = up.json()["id"]

    # User B cannot list or delete User A's file
    assert b.get("/api/files").json()["documents"] == []
    assert b.delete(f"/api/files/{fid}").status_code == 403

    # Logout invalidates authenticated session
    lo = a.post("/api/auth/logout")
    assert lo.status_code == 200
    assert a.get("/api/auth/me").json()["authenticated"] is False

    # Re-login works
    li = a.post("/api/auth/login", json={"email": "g44_a@example.com", "password": "Password123!"})
    assert li.status_code == 200
    assert a.get("/api/auth/me").json()["user"]["email"] == "g44_a@example.com"


# ---------------------------------------------------------------------------
# 5. Health Endpoint & Model Identity Exposure
# ---------------------------------------------------------------------------
def test_api_health_exposes_truthful_model_identity(monkeypatch):
    monkeypatch.setenv("HEALTH_TOKEN", "test-health-token-12345")
    client = TestClient(backend_main.app)
    pub = client.get("/api/health")
    assert pub.status_code == 200
    assert pub.json()["api"] is True

    res = client.get("/api/health?deep=1", headers={"x-health-token": "test-health-token-12345"})
    assert res.status_code == 200
    data = res.json()
    assert data["modelIdentity"]["base_model_id"] == "Qwen/Qwen3-1.7B"
    assert data["modelIdentity"]["api_model_alias"] == "qwen3-1.7b-gen4"
    assert data["modelIdentity"]["max_input_tokens"] == 2048
    assert "SESSION_SIGNING_SECRET" not in json.dumps(data)
