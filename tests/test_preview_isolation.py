"""Synthetic tests verifying Vercel Preview fail-closed infrastructure isolation.

No production credentials, customer records, or live network calls are used.
"""
from __future__ import annotations

import hashlib
import hmac
import pytest

from backend import main as backend_main
from database.file_store import FileStore, StorageDurabilityError
from database.store import ResearchStore


def test_private_blob_missing_store_id_fails_closed(monkeypatch):
    """Never silently fall back to a hardcoded Production store ID."""
    monkeypatch.delenv("PRIVATE_STORE_ID", raising=False)
    monkeypatch.setenv("VERCEL_ENV", "preview")
    with pytest.raises(StorageDurabilityError, match="PRIVATE_STORE_ID is required"):
        FileStore({"private_blob_token": "tok_synthetic_preview"})


def test_preview_rejects_public_blob_token_and_local_fallback(monkeypatch):
    """VERCEL_ENV=preview must reject public Blob and ephemeral local disk."""
    monkeypatch.setenv("VERCEL_ENV", "preview")
    monkeypatch.delenv("PRIVATE_READ_WRITE_TOKEN", raising=False)
    monkeypatch.delenv("PRIVATE_STORE_ID", raising=False)
    monkeypatch.delenv("STORAGE_URL", raising=False)
    monkeypatch.delenv("STORAGE_BUCKET", raising=False)
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN", raising=False)

    with pytest.raises(StorageDurabilityError, match="Durable object storage is required"):
        FileStore()

    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", "tok_synthetic_public")
    with pytest.raises(StorageDurabilityError, match="Public Vercel Blob"):
        FileStore()


def test_preview_and_prod_private_blob_hosts_differ(monkeypatch):
    """Distinct PRIVATE_STORE_ID values resolve to distinct private Blob hosts."""
    monkeypatch.setenv("VERCEL_ENV", "preview")
    preview_fs = FileStore({
        "private_blob_token": "tok_synthetic_preview",
        "private_store_id": "store_previewSynthetic01",
    })
    prod_fs = FileStore({
        "production": True,
        "private_blob_token": "tok_synthetic_prod",
        "private_store_id": "store_prodSynthetic01",
    })
    assert preview_fs.access == "private"
    assert prod_fs.access == "private"
    assert preview_fs._base_host != prod_fs._base_host
    assert preview_fs._store_id != prod_fs._store_id
    assert "previewsynthetic01.private.blob.vercel-storage.com" == preview_fs._base_host


def test_preview_session_secret_fails_closed():
    """VERCEL_ENV=preview must reject missing or short SESSION_SIGNING_SECRET."""
    with pytest.raises(RuntimeError, match="production and preview"):
        backend_main.resolve_session_signing_secret({"VERCEL_ENV": "preview"})

    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        backend_main.resolve_session_signing_secret({
            "VERCEL_ENV": "preview",
            "SESSION_SIGNING_SECRET": "too-short",
        })

    preview_secret = backend_main.resolve_session_signing_secret({
        "VERCEL_ENV": "preview",
        "SESSION_SIGNING_SECRET": "p" * 48,
    })
    prod_secret = backend_main.resolve_session_signing_secret({
        "VERCEL_ENV": "production",
        "SESSION_SIGNING_SECRET": "q" * 48,
    })
    payload = b"synthetic-user-id.1900000000"
    preview_sig = hmac.new(preview_secret, payload, hashlib.sha256).digest()
    prod_sig = hmac.new(prod_secret, payload, hashlib.sha256).digest()
    assert not hmac.compare_digest(preview_sig, prod_sig)


def test_preview_database_missing_url_fails_closed(monkeypatch, tmp_path):
    """VERCEL_ENV=preview requires DATABASE_URL and never falls back to JSON or POSTGRES_*."""
    from database import store as store_module

    monkeypatch.setenv("VERCEL_ENV", "preview")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("POSTGRES_URL", "postgresql://should-not-be-used@example.invalid/db")

    monkeypatch.setattr(store_module, "DB_DISABLED", True)
    with pytest.raises(RuntimeError, match="File-backed storage is disabled in deployed environments"):
        ResearchStore(filepath=str(tmp_path / "unused.json"))

    monkeypatch.setattr(store_module, "DB_DISABLED", False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is required in deployed environments"):
        ResearchStore(filepath=str(tmp_path / "unused.json"))


def test_synthetic_owner_storage_isolation(tmp_path):
    """Two synthetic owners writing under separate storage prefixes cannot read each other."""
    preview_root = tmp_path / "preview_store"
    prod_root = tmp_path / "prod_store"
    preview_fs = FileStore({"root": str(preview_root)})
    prod_fs = FileStore({"root": str(prod_root)})

    prod_key = "documents/prod-user/doc-prod-1_secret.txt"
    preview_key = "documents/preview-user/doc-prev-1_test.txt"

    prod_fs.put(prod_key, b"synthetic-prod-only", content_type="text/plain")
    preview_fs.put(preview_key, b"synthetic-preview-only", content_type="text/plain")

    assert preview_fs.get(prod_key) is None
    assert prod_fs.get(preview_key) is None
    assert preview_fs.get(preview_key) == b"synthetic-preview-only"


def test_legacy_blob_upload_delegates_to_filestore_and_blocks_public_token(monkeypatch):
    """Legacy backend.rag.blob_upload must never read BLOB_READ_WRITE_TOKEN directly."""
    import io
    import json
    import urllib.request
    from backend import rag
    from database import file_store as fs_mod

    monkeypatch.setenv("VERCEL_ENV", "preview")
    monkeypatch.delenv("PRIVATE_READ_WRITE_TOKEN", raising=False)
    monkeypatch.delenv("PRIVATE_STORE_ID", raising=False)
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", "tok_shared_prod_public")
    monkeypatch.setattr(fs_mod, "_default_file_store", None)

    with pytest.raises(StorageDurabilityError, match="Public Vercel Blob"):
        rag.blob_upload("dummy.pdf", b"synthetic-bytes")

    # Now configure isolated Preview private credentials and mock HTTP PUT
    captured = {}

    class _FakeResp:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return json.dumps({"url": "https://previewsynth.private.blob.vercel-storage.com/atlas/x"}).encode()

    def _fake_urlopen(req, timeout=30):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        return _FakeResp()

    monkeypatch.setenv("PRIVATE_READ_WRITE_TOKEN", "tok_preview_private_only")
    monkeypatch.setenv("PRIVATE_STORE_ID", "store_previewSynth02")
    monkeypatch.setattr(fs_mod, "_default_file_store", None)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)

    key = rag.blob_upload("dummy.pdf", b"synthetic-bytes")
    assert key.startswith("atlas/")
    assert captured["headers"].get("x-vercel-blob-access") == "private"
    assert captured["headers"].get("authorization") == "Bearer tok_preview_private_only"
    monkeypatch.setattr(fs_mod, "_default_file_store", None)


def test_embedding_config_and_vector_dimension_compatibility(monkeypatch):
    """Gemini embeddings match vector(1536); missing OpenAI key in legacy embed_texts fails clearly."""
    from backend import rag
    from backend.embedding_registry import EmbeddingRegistry
    from database.vector_memory import EMBEDDING_DIM

    assert EMBEDDING_DIM == 1536

    monkeypatch.delenv("EMBEDDING_PROVIDER", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-gemini-key")
    profile = EmbeddingRegistry().resolve_default_profile()
    assert profile.provider == "gemini"
    assert profile.model_id == "gemini-embedding-001"
    assert profile.dimensions == EMBEDDING_DIM

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY is missing"):
        rag.embed_texts(["synthetic chunk"])
