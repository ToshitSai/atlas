"""Unit tests for Cloudflare Workers AI provider (@cf/qwen/qwen3.8-27b).

All network calls are mocked — zero real credentials, zero billable calls.
"""
from __future__ import annotations

import io
import json
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from backend import llm as llm_mod, model_router


FAKE_ACCOUNT_ID = "abc1234567890def"
FAKE_TOKEN = "cf_test_token_never_log_me_98765"


def _configure_cf(monkeypatch, *, model_id: str | None = None):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", FAKE_ACCOUNT_ID)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", FAKE_TOKEN)
    if model_id is not None:
        monkeypatch.setenv("CLOUDFLARE_MODEL_ID", model_id)
    else:
        monkeypatch.delenv("CLOUDFLARE_MODEL_ID", raising=False)


class _FakeHTTPResponse:
    def __init__(self, body_bytes: bytes, content_type: str = "application/json"):
        self._buf = io.BytesIO(body_bytes)
        self.headers = {"Content-Type": content_type}

    def read(self):
        return self._buf.read()

    def __iter__(self):
        return iter(self._buf)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestCloudflareConfigAndHealth:
    def test_health_check_missing_credentials_is_non_billable(self, monkeypatch):
        monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
        monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
        with patch("urllib.request.urlopen") as mock_open:
            health = llm_mod.check_cloudflare_health()
        mock_open.assert_not_called()
        assert health["provider"] == "cloudflare"
        assert health["configured"] is False
        assert health["status"] == "missing_credentials"
        assert health["billableCallPerformed"] is False
        assert health["model"] == "@cf/qwen/qwen3.8-27b"

    def test_health_check_configured_never_exposes_token(self, monkeypatch):
        _configure_cf(monkeypatch)
        with patch("urllib.request.urlopen") as mock_open:
            health = llm_mod.check_cloudflare_health()
        mock_open.assert_not_called()
        assert health["configured"] is True
        assert health["status"] == "configured"
        assert health["billableCallPerformed"] is False
        assert FAKE_TOKEN not in json.dumps(health)

    def test_health_check_rejects_invalid_account_id(self, monkeypatch):
        monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "bad/id?inject=1")
        monkeypatch.setenv("CLOUDFLARE_API_TOKEN", FAKE_TOKEN)
        health = llm_mod.check_cloudflare_health()
        assert health["configured"] is False
        assert health["status"] == "invalid_account_id"


class TestCloudflareChatAndStreaming:
    def test_call_cloudflare_api_normal_completion(self, monkeypatch):
        _configure_cf(monkeypatch)
        payload = {
            "model": "@cf/qwen/qwen3.8-27b",
            "choices": [{"message": {"content": "Hello from Cloudflare Qwen!"}, "finish_reason": "stop"}],
        }
        seen = {}

        def fake_urlopen(req, timeout=None):
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")
            seen["body"] = json.loads(req.data.decode("utf-8"))
            seen["timeout"] = timeout
            return _FakeHTTPResponse(json.dumps(payload).encode("utf-8"))

        llm_mod.begin_provider_outcomes()
        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res_text = llm_mod.call_cloudflare_api("Say hi", system_prompt="Be concise", timeout=15)
        assert isinstance(res_text, str)
        assert res_text == "Hello from Cloudflare Qwen!"

        llm_mod.begin_provider_outcomes()
        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = llm_mod.call_cloudflare_api("Say hi", system_prompt="Be concise", timeout=15, return_details=True)

        assert res is not None
        assert res["provider"] == "cloudflare"
        assert res["model"] == "@cf/qwen/qwen3.8-27b"
        assert res["text"] == "Hello from Cloudflare Qwen!"
        assert seen["url"] == f"https://api.cloudflare.com/client/v4/accounts/{FAKE_ACCOUNT_ID}/ai/v1/chat/completions"
        assert seen["auth"] == f"Bearer {FAKE_TOKEN}"
        assert seen["body"]["model"] == "@cf/qwen/qwen3.8-27b"
        assert seen["body"]["stream"] is False
        assert seen["timeout"] == 15
        outcomes = llm_mod.get_provider_outcomes()
        assert outcomes == [{"provider": "cloudflare", "ok": True, "note": ""}]

    def test_stream_cloudflare_api_sse(self, monkeypatch):
        _configure_cf(monkeypatch)
        sse_body = (
            'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'
            'data:{"choices":[{"delta":{"content":"Cloudflare!"}}]}\n\n'
            'data: [DONE]\n\n'
        ).encode("utf-8")
        tokens = []
        llm_mod.begin_provider_outcomes()
        with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(sse_body, "text/event-stream")):
            full = llm_mod.stream_cloudflare_api("Hi", on_token=tokens.append, timeout=20)
        assert full == "Hello Cloudflare!"
        assert tokens == ["Hello ", "Cloudflare!"]
        assert llm_mod.get_provider_outcomes()[-1]["provider"] == "cloudflare"
        assert llm_mod.get_provider_outcomes()[-1]["ok"] is True

    def test_stream_interrupted_raises_stream_interrupted_error(self, monkeypatch):
        _configure_cf(monkeypatch)

        class _PartialResp:
            headers = {"Content-Type": "text/event-stream"}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def __iter__(self):
                yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
                raise TimeoutError("mid-stream disconnect")

        with patch("urllib.request.urlopen", return_value=_PartialResp()):
            with pytest.raises(llm_mod.StreamInterruptedError) as exc_info:
                llm_mod.stream_cloudflare_api("Hi", on_token=lambda _t: None, timeout=5)
        assert exc_info.value.provider == "cloudflare"
        assert exc_info.value.partial_text == "partial"


class TestCloudflareErrorHandling:
    def test_http_401_does_not_retry_and_never_logs_token(self, monkeypatch, capsys):
        _configure_cf(monkeypatch)
        err = urllib.error.HTTPError(
            "https://api.cloudflare.com/", 401, "Unauthorized", {}, io.BytesIO(b'{"error":"invalid token"}')
        )
        llm_mod.begin_provider_outcomes()
        with patch("urllib.request.urlopen", side_effect=err) as mock_open:
            res = llm_mod.call_cloudflare_api("Hi", timeout=5)
        assert res is None
        assert mock_open.call_count == 1
        assert llm_mod.get_provider_outcomes()[-1] == {
            "provider": "cloudflare",
            "ok": False,
            "note": "authentication",
        }
        captured = capsys.readouterr()
        assert FAKE_TOKEN not in captured.out
        assert FAKE_TOKEN not in captured.err

    def test_http_429_retries_once_then_reports_rate_limited(self, monkeypatch):
        _configure_cf(monkeypatch)

        def make_429(*args, **kwargs):
            raise urllib.error.HTTPError(
                "https://api.cloudflare.com/", 429, "Too Many Requests", {}, io.BytesIO(b"rate limit")
            )

        llm_mod.begin_provider_outcomes()
        with patch("urllib.request.urlopen", side_effect=make_429) as mock_open, patch("time.sleep"):
            res = llm_mod.call_cloudflare_api("Hi", timeout=5)
        assert res is None
        assert mock_open.call_count == 2
        assert llm_mod.get_provider_outcomes()[-1]["note"] == "rate_limited"

    def test_quota_exhausted_does_not_retry(self, monkeypatch):
        _configure_cf(monkeypatch)
        err = urllib.error.HTTPError(
            "https://api.cloudflare.com/",
            429,
            "Quota Exceeded",
            {},
            io.BytesIO(b'{"error":"Daily free neurons quota exceeded"}'),
        )
        llm_mod.begin_provider_outcomes()
        with patch("urllib.request.urlopen", side_effect=err) as mock_open:
            res = llm_mod.call_cloudflare_api("Hi", timeout=5)
        assert res is None
        assert mock_open.call_count == 1
        assert llm_mod.get_provider_outcomes()[-1]["note"] == "quota_exhausted"

    def test_http_503_retries_once_then_reports_provider_outage(self, monkeypatch):
        _configure_cf(monkeypatch)

        def make_503(*args, **kwargs):
            raise urllib.error.HTTPError(
                "https://api.cloudflare.com/", 503, "Service Unavailable", {}, io.BytesIO(b"outage")
            )

        llm_mod.begin_provider_outcomes()
        with patch("urllib.request.urlopen", side_effect=make_503) as mock_open, patch("time.sleep"):
            res = llm_mod.call_cloudflare_api("Hi", timeout=5)
        assert res is None
        assert mock_open.call_count == 2
        assert llm_mod.get_provider_outcomes()[-1]["note"] == "provider_outage"

    def test_timeout_retries_once_then_reports_timeout(self, monkeypatch):
        _configure_cf(monkeypatch)
        llm_mod.begin_provider_outcomes()
        with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")) as mock_open, patch("time.sleep"):
            res = llm_mod.call_cloudflare_api("Hi", timeout=2)
        assert res is None
        assert mock_open.call_count == 2
        assert llm_mod.get_provider_outcomes()[-1]["note"] == "timeout"


class TestRouterPrivacyAndTelemetrySeparation:
    def test_cloudflare_does_not_silently_fallback_to_gemini(self, monkeypatch):
        monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
        monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
        monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
        monkeypatch.setenv("ATLAS_DEFAULT_PROVIDER", "cloudflare")

        decision = model_router.route("req-cf-priv", "Private message")
        assert decision.requested_provider == "cloudflare"
        assert decision.provider_order == []
        assert "cloudflare" in (decision.reason or "").lower()

    def test_cloudflare_and_local_telemetry_are_distinct(self, monkeypatch):
        _configure_cf(monkeypatch)
        monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8001")
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)

        cf_decision = model_router.route("req-cf", "Hi", preferred_model="@cf/qwen/qwen3.8-27b")
        local_decision = model_router.route("req-loc", "Hi", preferred_model="qwen3-1.7b-gen4")

        assert cf_decision.requested_provider == "cloudflare"
        assert cf_decision.provider == "cloudflare"
        assert cf_decision.model == "@cf/qwen/qwen3.8-27b"
        assert cf_decision.provider_order == ["cloudflare"]

        assert local_decision.requested_provider == "local"
        assert local_decision.provider == "local"
        assert local_decision.model == "qwen3-1.7b-gen4"
        assert local_decision.provider_order[0] == "local"

    def test_provider_from_setting_distinguishes_cloudflare_from_local(self):
        assert llm_mod.provider_from_setting("@cf/qwen/qwen3.8-27b") == "cloudflare"
        assert llm_mod.provider_from_setting("Cloudflare Qwen 3.8") == "cloudflare"
        assert llm_mod.provider_from_setting("qwen3-1.7b-gen4") == "local"
        assert llm_mod.provider_from_setting("local") == "local"
