"""Regression tests for Atlas AI — Primary Qwen, Live Web Search (SEC2-018), and Timezone/IST repair."""
from __future__ import annotations

import datetime as dt
import sys
import types
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from backend import intent_router, live_search, llm as llm_mod, model_manifest, model_router, web_search


# ============================================================================
# Phase 1 — Primary Qwen selection, adapter validation, honest fallback
# ============================================================================

class TestQwenPrimaryAndFallback:
    def test_canonical_manifest_identity_preserved(self):
        ident = model_manifest.resolve_runtime_model_identity()
        assert ident["base_model_id"] == "Qwen/Qwen3-1.7B"
        assert ident["api_model_alias"] == "qwen3-1.7b-gen4"
        assert ident["provider_family"] == "qwen"
        assert ident["adapter_id"] == "qwen3-17b-gen4_3-sft"

    def test_missing_adapter_raises_model_identity_error(self, tmp_path):
        missing = tmp_path / "does_not_exist" / "adapter"
        with pytest.raises(model_manifest.ModelIdentityError):
            model_manifest.validate_adapter_compatibility(missing, "Qwen/Qwen3-1.7B")

    def test_qwen_selected_when_configured_and_healthy(self, monkeypatch):
        monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8080/v1")
        monkeypatch.setenv("LOCAL_LLM_MODEL", "qwen3-1.7b-gen4")
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        monkeypatch.setenv("ATLAS_DEFAULT_PROVIDER", "local")
        monkeypatch.setenv("ATLAS_ALLOW_CLOUD_FALLBACK", "1")
        model_router.health.record("local", True, "")
        decision = model_router.route("req-qwen-ok", "Explain transformers", preferred_model="qwen3-1.7b-gen4")
        assert decision.requested_provider == "local"
        assert decision.provider_order[0] == "local"
        assert decision.provider == "local"
        assert decision.model == "qwen3-1.7b-gen4"

        llm_mod.begin_provider_outcomes()
        llm_mod.record_provider_outcome("local", True, "")
        summary = model_router.finalize("req-qwen-ok", decision)
        assert summary["fallbackUsed"] is False
        assert summary["actualProvider"] == "local"
        assert summary["actualModelId"] == "qwen3-1.7b-gen4"

    def test_qwen_unavailable_reports_exact_reason_on_gemini_fallback(self, monkeypatch):
        monkeypatch.delenv("LOCAL_LLM_BASE_URL", raising=False)
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        monkeypatch.setenv("ATLAS_ALLOW_CLOUD_FALLBACK", "1")
        decision = model_router.route("req-qwen-missing", "Explain transformers", preferred_model="qwen3-1.7b-gen4")
        assert decision.requested_provider == "local"
        assert "LOCAL_LLM_BASE_URL" in (decision.reason or "")
        assert "gemini" in decision.provider_order

        llm_mod.begin_provider_outcomes()
        llm_mod.record_provider_outcome("gemini", True, "")
        summary = model_router.finalize("req-qwen-missing", decision)
        assert summary["fallbackUsed"] is True
        assert summary["primaryProvider"] == "local"
        assert summary["actualProvider"] == "gemini"
        assert "LOCAL_LLM_BASE_URL" in (summary["fallbackReason"] or "")

    def test_model_server_timeout_recorded_in_fallback_reason(self, monkeypatch):
        monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8080/v1")
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        monkeypatch.setenv("ATLAS_ALLOW_CLOUD_FALLBACK", "1")
        decision = model_router.route("req-qwen-timeout", "Hello", preferred_model="qwen3-1.7b-gen4")

        llm_mod.begin_provider_outcomes()
        llm_mod.record_provider_outcome("local", False, "timeout")
        llm_mod.record_provider_outcome("gemini", True, "")
        summary = model_router.finalize("req-qwen-timeout", decision)
        assert summary["fallbackUsed"] is True
        assert summary["failureCategory"] == "timeout"
        assert "timeout" in (summary["fallbackReason"] or "")
        assert summary["actualProvider"] == "gemini"

    def test_invalid_model_alias_records_reason(self, monkeypatch):
        monkeypatch.delenv("LOCAL_LLM_BASE_URL", raising=False)
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        decision = model_router.route("req-bad-alias", "Hello", preferred_model="nonexistent-model-xyz")
        assert "not recognized" in (decision.reason or "").lower()

    def test_explicit_gemini_selection_is_not_marked_as_fallback(self, monkeypatch):
        monkeypatch.delenv("LOCAL_LLM_BASE_URL", raising=False)
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        decision = model_router.route("req-gemini", "Hello", preferred_model="gemini")
        assert decision.requested_provider == "gemini"
        assert decision.provider_order[0] == "gemini"

        llm_mod.begin_provider_outcomes()
        llm_mod.record_provider_outcome("gemini", True, "")
        summary = model_router.finalize("req-gemini", decision)
        assert summary["fallbackUsed"] is False
        assert summary["actualProvider"] == "gemini"


# ============================================================================
# Phase 2 — Live Web Search & SEC2-018 DNS-pinning SSRF guard
# ============================================================================

class TestLiveSearchAndSSRF:
    def test_pinned_https_connection_connects_to_resolved_ip_with_hostname_sni(self):
        fake_raw = MagicMock()
        fake_wrapped = MagicMock()
        fake_ctx = MagicMock()
        fake_ctx.wrap_socket.return_value = fake_wrapped

        conn = live_search._PinnedHTTPSConnection(
            "example.com", port=443, pinned_ip="93.184.216.34", context=fake_ctx
        )
        with patch.object(conn, "_create_connection", return_value=fake_raw) as mock_create:
            conn.connect()
        mock_create.assert_called_once_with(("93.184.216.34", 443), conn.timeout, conn.source_address)
        fake_ctx.wrap_socket.assert_called_once_with(fake_raw, server_hostname="example.com")
        assert conn.sock is fake_wrapped

    def test_pinned_redirect_handler_blocks_private_ip(self):
        handler = live_search._PinnedSafeRedirectHandler({}, max_redirects=3)
        req = urllib.request.Request("https://example.com/")
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            handler.redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1:8000/admin")
        assert exc_info.value.code == 403

    def test_search_web_marks_unavailable_when_all_providers_error(self, monkeypatch):
        monkeypatch.setenv("SEARCH_PROVIDER", "tavily")
        with patch.object(web_search, "_search_tavily", side_effect=RuntimeError("boom")):
            results = web_search.search_web("latest Apple news", limit=3)
        assert results == []
        assert web_search._LAST_SEARCH_STATUS["status"] == "unavailable"
        assert web_search._LAST_SEARCH_STATUS["error"] == "RuntimeError"

    def test_search_web_marks_empty_when_provider_returns_no_hits(self, monkeypatch):
        monkeypatch.setenv("SEARCH_PROVIDER", "tavily")
        with patch.object(web_search, "_search_tavily", return_value=[]):
            results = web_search.search_web("xyznonexistentquery123", limit=3)
        assert results == []
        assert web_search._LAST_SEARCH_STATUS["status"] == "empty"

    def test_execute_live_web_search_never_fabricates_when_all_providers_fail(self, monkeypatch):
        for k in ("TAVILY_API_KEY", "BRAVE_API_KEY", "SERPER_API_KEY"):
            monkeypatch.delenv(k, raising=False)
        live_search._SEARCH_CACHE.clear()
        with patch.object(live_search, "_search_duckduckgo_lite", return_value=[]), \
             patch.object(live_search, "_search_openalex", return_value=[]):
            res = live_search.execute_live_web_search("nonexistent offline probe", limit=3, fetch_full_content=False)
        assert res["status"] == "unavailable"
        assert res["results"] == []
        assert res["provider"] == "none"


# ============================================================================
# Phase 3 — Timezone / IST (Asia/Kolkata) handling
# ============================================================================

class TestTimezoneHandling:
    @pytest.mark.parametrize(
        "tz_input,expected_iana,expected_source",
        [
            ("Asia/Kolkata", "Asia/Kolkata", "user_timezone"),
            ("UTC", "UTC", "user_timezone"),
            ("America/New_York", "America/New_York", "user_timezone"),
            ("Europe/London", "Europe/London", "user_timezone"),
            (None, "UTC", "fallback_utc"),
            ("", "UTC", "fallback_utc"),
            ("Mars/Olympus_Mons", "UTC", "fallback_utc"),
        ],
    )
    def test_resolve_effective_timezone(self, tz_input, expected_iana, expected_source):
        iana, _label, source = intent_router.resolve_effective_timezone("time now", user_timezone=tz_input)
        assert iana == expected_iana
        assert source == expected_source

    def test_explicit_message_location_overrides_user_timezone(self):
        iana, label, source = intent_router.resolve_effective_timezone("time in Tokyo", user_timezone="Asia/Kolkata")
        assert iana == "Asia/Tokyo"
        assert source == "message"
        assert "Tokyo" in label

    def test_handle_intent_message_time_now_uses_asia_kolkata_across_midnight(self):
        # 2026-12-14 20:00:00 UTC == 2026-12-15 01:30 AM IST (UTC+05:30)
        fixed_utc = dt.datetime(2026, 12, 14, 20, 0, 0, tzinfo=dt.timezone.utc)

        class _FakeDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed_utc.astimezone(tz) if tz is not None else fixed_utc

        with patch("datetime.datetime", _FakeDateTime):
            res = intent_router.handle_intent_message("time now", session_id="tz-test", user_timezone="Asia/Kolkata")

        assert res["taskType"] == "datetime"
        assert res["timezone"] == "Asia/Kolkata"
        assert res["timezoneSource"] == "user_timezone"
        assert "1:30 AM" in res["response"]
        assert "December 15, 2026" in res["response"]
        assert "UTC+05:30" in res["response"]

    def test_handle_intent_message_missing_timezone_discloses_utc_fallback(self):
        res = intent_router.handle_intent_message("time now", session_id="tz-test-missing", user_timezone=None)
        assert res["taskType"] == "datetime"
        assert res["timezone"] == "UTC"
        assert res["timezoneSource"] == "fallback_utc"
        assert "UTC" in res["response"]
        assert "not provided" in res["response"].lower()

    def test_api_chat_propagates_client_timezone_to_response(self):
        from fastapi.testclient import TestClient
        from backend import main as main_mod

        client = TestClient(main_mod.app)
        with patch.object(main_mod, "_is_chat_auth_required", return_value=False):
            resp = client.post(
                "/api/chat",
                json={"message": "time now", "timezone": "Asia/Kolkata", "conversationId": "tz-api-test"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["taskType"] == "datetime"
        assert data["timezone"] == "Asia/Kolkata"
        assert data["timezoneSource"] == "user_timezone"
        assert "UTC+05:30" in data["response"]


class TestTargetedSecurityAndIntegration:
    def test_dns_rebinding_between_validation_and_connect_uses_validated_ip(self):
        """Even if DNS changes after validate_and_resolve_url, connect uses the originally validated IP."""
        fake_raw = MagicMock()
        fake_ctx = MagicMock()
        fake_ctx.wrap_socket.return_value = MagicMock()
        seen_targets = []

        def fake_create(addr, timeout, source_address):
            seen_targets.append(addr)
            return fake_raw

        # Simulate DNS returning public IP during validation, then private IP later.
        with patch.object(live_search, "validate_and_resolve_url", return_value=(True, "rebind.example", "93.184.216.34", 443)):
            safe, host, validated_ip, port = live_search.validate_and_resolve_url("https://rebind.example/page")
        assert safe is True
        conn = live_search._PinnedHTTPSConnection(host, port=port, pinned_ip=validated_ip, context=fake_ctx)
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]), \
             patch.object(conn, "_create_connection", side_effect=fake_create):
            conn.connect()
        assert seen_targets == [("93.184.216.34", 443)]
        fake_ctx.wrap_socket.assert_called_once_with(fake_raw, server_hostname="rebind.example")

    @pytest.mark.parametrize(
        "target_url",
        [
            "http://127.0.0.1:8000/secret",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.5/internal",
        ],
    )
    def test_pinned_redirect_handler_blocks_all_private_targets(self, target_url):
        handler = live_search._PinnedSafeRedirectHandler({}, max_redirects=3)
        req = urllib.request.Request("https://example.com/")
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            handler.redirect_request(req, None, 302, "Found", {}, target_url)
        assert exc_info.value.code == 403

    def test_api_chat_explicit_web_search_runs_even_with_document_attached(self):
        from fastapi.testclient import TestClient
        from backend import main as main_mod

        fake_web_hits = [
            {
                "title": "Official OpenAI Site",
                "url": "https://openai.com/",
                "snippet": "OpenAI builds AI research and products.",
                "source": "Tavily",
            }
        ]
        client = TestClient(main_mod.app)
        with patch.object(main_mod, "_is_chat_auth_required", return_value=False), \
             patch.object(
                 main_mod,
                 "handle_intent_message",
                 return_value={
                     "intent": "DOCUMENT_ANALYSIS",
                     "response": "Document summary without Apple.",
                     "sources": [{"filename": "cobalt.pdf", "sourceType": "document"}],
                 },
             ) if hasattr(main_mod, "handle_intent_message") else patch(
                 "backend.intent_router.handle_intent_message",
                 return_value={
                     "intent": "DOCUMENT_ANALYSIS",
                     "response": "Document summary without Apple.",
                     "sources": [{"filename": "cobalt.pdf", "sourceType": "document"}],
                 },
             ), \
             patch("backend.web_search.search_web", return_value=fake_web_hits) as mock_search, \
             patch("backend.llm.query_llm", return_value="OpenAI builds AI systems [1]."):
            resp = client.post(
                "/api/chat",
                json={
                    "message": "Search the internet for the latest Apple news, not just my uploaded document.",
                    "searchMode": "on",
                    "attachments": [{"document_id": "doc-1", "filename": "cobalt.pdf"}],
                    "conversationId": "doc-web-iso-test",
                },
            )
        assert resp.status_code == 200
        mock_search.assert_called()
        data = resp.json()
        assert data["intent"] == "WEB_SEARCH"
        assert data["sources"][0]["sourceType"] == "web"
        assert data["sources"][0]["url"] == "https://openai.com/"
        assert data["searchStatus"]["executed"] is True

    def test_api_chat_web_search_unavailable_returns_no_fabricated_sources(self):
        from fastapi.testclient import TestClient
        from backend import main as main_mod

        client = TestClient(main_mod.app)
        web_search._LAST_SEARCH_STATUS.update({
            "provider": None,
            "status": "unavailable",
            "query": "latest Apple news",
            "error": "RuntimeError",
            "results": 0,
        })
        with patch.object(main_mod, "_is_chat_auth_required", return_value=False), \
             patch("backend.web_search.search_web", return_value=[]):
            resp = client.post(
                "/api/chat",
                json={
                    "message": "Search the web for latest Apple news today.",
                    "searchMode": "on",
                    "conversationId": "search-unavail-test",
                },
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["intent"] == "WEB_SEARCH"
        assert data["sources"] == []
        assert data["verification"] == {"available": False, "failed": True}
        assert data["searchStatus"]["status"] == "unavailable"
        assert "unavailable" in data["response"].lower()

    def test_src_api_stream_chat_cleans_up_reader_in_finally(self):
        api_js = Path("src/api.js").read_text(encoding="utf-8")
        assert "finally {" in api_js
        assert "reader.cancel()" in api_js
        assert "reader.releaseLock()" in api_js
        assert "Intl.DateTimeFormat().resolvedOptions().timeZone" in api_js

