"""Focused regression tests for Atlas Authentication & RAG repairs.

Uses mocked provider responses and isolated in-memory/temp storage — never touches
Production data, credentials, or user accounts.
"""
from __future__ import annotations

import io
import json
import time
import urllib.error
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend import embedding_registry, main as main_mod, rag_storage


def _fake_http_resp(payload: dict):
    class _R:
        def read(self):
            return json.dumps(payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    return _R()


class TestGoogleOAuthAndSessionSecurity:
    def test_google_config_enabled_and_disabled(self, monkeypatch):
        client = TestClient(main_mod.app)
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret-never-expose")
        r = client.get("/api/auth/google/config")
        assert r.status_code == 200
        assert r.json()["enabled"] is True
        assert "test-client-secret-never-expose" not in r.text

        monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
        monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
        r2 = client.get("/api/auth/google/config")
        assert r2.status_code == 200
        assert r2.json()["enabled"] is False

    def test_oauth_callback_clears_state_cookie_on_cancelled(self):
        client = TestClient(main_mod.app)
        r = client.get(
            "/api/auth/google/callback?error=access_denied",
            cookies={"atlas_oauth_state": "stale-state"},
            follow_redirects=False,
        )
        assert r.status_code == 302
        assert r.headers["location"] == "/signin?error=google_cancelled"
        assert "atlas_oauth_state=" in (r.headers.get("set-cookie") or "")

    def test_oauth_callback_clears_state_cookie_on_invalid_state(self):
        client = TestClient(main_mod.app)
        r = client.get(
            "/api/auth/google/callback?code=abc&state=bad",
            cookies={"atlas_oauth_state": "different"},
            follow_redirects=False,
        )
        assert r.status_code == 302
        assert r.headers["location"] == "/signin?error=google_state_invalid"
        assert "atlas_oauth_state=" in (r.headers.get("set-cookie") or "")

    def test_oauth_callback_missing_code_does_not_report_not_configured(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
        valid_state = main_mod._sign_oauth_state("nonce123", int(time.time()) + 300)
        client = TestClient(main_mod.app)
        r = client.get(
            f"/api/auth/google/callback?state={valid_state}",
            cookies={"atlas_oauth_state": valid_state},
            follow_redirects=False,
        )
        assert r.status_code == 302
        assert r.headers["location"] == "/signin?error=google_auth_failed"
        assert "atlas_oauth_state=" in (r.headers.get("set-cookie") or "")

    def test_oauth_callback_http_error_logs_corr_id_without_secrets(self, monkeypatch, caplog):
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "super-secret-oauth-value")
        valid_state = main_mod._sign_oauth_state("nonce456", int(time.time()) + 300)
        http_err = urllib.error.HTTPError(
            "https://oauth2.googleapis.com/token",
            400,
            "Bad Request",
            {},
            io.BytesIO(b'{"error":"redirect_uri_mismatch"}'),
        )
        client = TestClient(main_mod.app)
        with patch("urllib.request.urlopen", side_effect=http_err):
            r = client.get(
                f"/api/auth/google/callback?code=secret-auth-code&state={valid_state}",
                cookies={"atlas_oauth_state": valid_state},
                follow_redirects=False,
            )
        assert r.status_code == 302
        assert r.headers["location"] == "/signin?error=google_auth_failed"
        assert "atlas_oauth_state=" in (r.headers.get("set-cookie") or "")
        logs = caplog.text
        assert "redirect_uri_mismatch" in logs
        assert "corr_id=" in logs
        assert "super-secret-oauth-value" not in logs
        assert "secret-auth-code" not in logs

    def test_oauth_callback_unverified_email_rejected_and_clears_state(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
        valid_state = main_mod._sign_oauth_state("nonce789", int(time.time()) + 300)
        client = TestClient(main_mod.app)
        with patch(
            "urllib.request.urlopen",
            side_effect=[
                _fake_http_resp({"access_token": "tok"}),
                _fake_http_resp({"email": "user@example.com", "email_verified": False, "sub": "123"}),
            ],
        ):
            r = client.get(
                f"/api/auth/google/callback?code=code123&state={valid_state}",
                cookies={"atlas_oauth_state": valid_state},
                follow_redirects=False,
            )
        assert r.status_code == 302
        assert r.headers["location"] == "/signin?error=google_email_unverified"
        assert "atlas_oauth_state=" in (r.headers.get("set-cookie") or "")

    def test_oauth_callback_success_issues_secure_cookie_behind_proxy(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
        monkeypatch.delenv("VERCEL_ENV", raising=False)
        valid_state = main_mod._sign_oauth_state("nonce-ok", int(time.time()) + 300)
        fake_user = {"id": "usr-google-1", "email": "ok@example.com", "displayName": "OK User"}
        client = TestClient(main_mod.app)
        with patch(
            "urllib.request.urlopen",
            side_effect=[
                _fake_http_resp({"access_token": "tok"}),
                _fake_http_resp({"email": "ok@example.com", "email_verified": True, "name": "OK User", "sub": "sub1"}),
            ],
        ), patch.object(main_mod.store, "upsert_oauth_user", return_value=fake_user):
            r = client.get(
                f"/api/auth/google/callback?code=code-ok&state={valid_state}",
                cookies={"atlas_oauth_state": valid_state},
                headers={"x-forwarded-proto": "https"},
                follow_redirects=False,
            )
        assert r.status_code == 302
        assert r.headers["location"] == "/atlas"
        sc = r.headers.get("set-cookie") or ""
        assert "Secure" in sc
        assert "HttpOnly" in sc
        assert "SameSite=lax" in sc

    def test_tampered_session_cookie_is_rejected(self):
        client = TestClient(main_mod.app)
        with patch.object(main_mod.store, "get_user_account", return_value=None):
            r = client.get("/api/auth/me", cookies={main_mod.SESSION_COOKIE: "fake.9999999999.invalidsig"})
        assert r.status_code == 200
        assert r.json()["authenticated"] is False


class TestRAGStorageAndTransactionSafety:
    def test_postgres_get_document_chunks_does_not_resurrect_from_sqlite(self):
        fake_repo = MagicMock()
        fake_repo._execute.return_value = []
        storage = rag_storage.PostgresRAGStorage(fake_repo)
        storage._fallback_sqlite = MagicMock()
        storage._fallback_sqlite.get_document_chunks.return_value = [{"content": "stale ghost chunk"}]

        chunks = storage.get_document_chunks("doc-123", "user-a")
        assert chunks == []
        storage._fallback_sqlite.get_document_chunks.assert_not_called()

    def test_postgres_delete_document_failure_does_not_desync_sqlite(self):
        fake_conn = MagicMock()
        fake_conn.transaction.return_value.__enter__.side_effect = RuntimeError("db outage")
        fake_repo = MagicMock()
        fake_repo._conn.return_value = fake_conn
        storage = rag_storage.PostgresRAGStorage(fake_repo)
        storage._fallback_sqlite = MagicMock()

        ok = storage.delete_document("doc-123", "user-a")
        assert ok is False
        storage._fallback_sqlite.delete_document.assert_not_called()

    def test_postgres_repo_conn_rolls_back_after_select_1(self):
        from database.repository import Repository

        repo = Repository("postgresql://user:pass@localhost:5432/atlas")
        fake_conn = MagicMock()
        repo._local.conn = fake_conn
        returned = repo._conn()
        assert returned is fake_conn
        fake_conn.execute.assert_called_once_with("SELECT 1")
        fake_conn.rollback.assert_called_once()

    def test_embedding_registry_prevents_dimension_mismatch(self):
        reg = embedding_registry.EmbeddingRegistry()
        with pytest.raises(embedding_registry.IncompatibleEmbeddingError):
            reg.validate_vector_compatibility(
                [0.1] * 384,
                embedding_registry.PROFILE_GEMINI_EMBEDDING_1536,
            )
