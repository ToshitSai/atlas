"""Phase 8 regression tests for local serving, routing policy, registry, and SSE streaming."""
from __future__ import annotations

import io
import json
import os
import threading
import urllib.error
import pytest

from backend import llm as llm_mod
from backend import model_router as mr

_REAL_QUERY_LLM = llm_mod.query_llm
_REAL_QUERY_LLM_STREAM = llm_mod.query_llm_stream
_REAL_ANY_CONFIGURED = llm_mod.any_provider_configured


@pytest.fixture(autouse=True)
def _restore_real_llm(monkeypatch):
    monkeypatch.setattr(llm_mod, "query_llm", _REAL_QUERY_LLM)
    monkeypatch.setattr(llm_mod, "query_llm_stream", _REAL_QUERY_LLM_STREAM)
    monkeypatch.setattr(llm_mod, "any_provider_configured", _REAL_ANY_CONFIGURED)


class _FakeHTTPResponse:
    def __init__(self, lines: list[bytes], content_type: str = "text/event-stream"):
        self._buf = io.BytesIO(b"".join(lines))
        self.headers = {"Content-Type": content_type}

    def __iter__(self):
        return iter(self._buf)

    def read(self):
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _set_env(monkeypatch, **vars_):
    for k in ("ATLAS_DEFAULT_PROVIDER", "ATLAS_ALLOW_CLOUD_FALLBACK", "LOCAL_LLM_BASE_URL",
              "LOCAL_LLM_API_KEY", "LOCAL_LLM_MODEL", "MODEL_REGISTRY",
              "OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    for k, v in vars_.items():
        if v is not None:
            monkeypatch.setenv(k, v)


def test_1_2_local_default_and_first_in_order(monkeypatch):
    _set_env(monkeypatch, LOCAL_LLM_BASE_URL="http://127.0.0.1:8000", OPENAI_API_KEY="sk-test")
    d = mr.route("req-1", "Explain gradient descent")
    assert d.provider == "local"
    assert d.provider_order[0] == "local"
    assert d.requested_provider == "local"


def test_3_explicit_cloud_selection_respected(monkeypatch):
    _set_env(monkeypatch, LOCAL_LLM_BASE_URL="http://127.0.0.1:8000",
             ANTHROPIC_API_KEY="ant-test", OPENAI_API_KEY="sk-test")
    d = mr.route("req-2", "Write a distributed queue", preferred_model="Atlas Large")
    assert d.provider == "anthropic"
    assert d.provider_order[0] == "anthropic"


def test_4_explicit_local_selection_and_dispatch(monkeypatch):
    _set_env(monkeypatch, LOCAL_LLM_BASE_URL="http://127.0.0.1:8000", LOCAL_LLM_MODEL="qwen3-1.7b-gen4")
    assert llm_mod.provider_from_setting("Atlas Research (Gen-4 Local)") == "local"
    assert llm_mod.provider_from_setting("Qwen3 Local") == "local"

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode())
        assert body["model"] == "qwen3-1.7b-gen4"
        return _FakeHTTPResponse(
            [json.dumps({"choices": [{"message": {"content": "Local ok"}, "finish_reason": "stop"}]}).encode()],
            content_type="application/json",
        )

    monkeypatch.setattr(llm_mod.urllib.request, "urlopen", fake_urlopen)
    out = llm_mod.query_llm("Hi", provider="local")
    assert out == "Local ok"


def test_5_6_local_configured_vs_reachable(monkeypatch):
    _set_env(monkeypatch)
    assert "local" not in llm_mod.configured_provider_names()
    h0 = llm_mod.check_local_endpoint_health()
    assert h0["configured"] is False and h0["reachable"] is False

    _set_env(monkeypatch, LOCAL_LLM_BASE_URL="http://127.0.0.1:9999")
    assert "local" in llm_mod.configured_provider_names()
    assert llm_mod.any_provider_configured() is True
    assert "Local" in llm_mod.effective_provider_label("local")

    monkeypatch.setattr(llm_mod.urllib.request, "urlopen", lambda *a, **kw: (_ for _ in ()).throw(urllib.error.URLError("down")))
    h1 = llm_mod.check_local_endpoint_health()
    assert h1["configured"] is True and h1["reachable"] is False


def test_7_8_9_cloud_fallback_policy_and_identity(monkeypatch):
    _set_env(monkeypatch, LOCAL_LLM_BASE_URL="http://127.0.0.1:8000", OPENAI_API_KEY="sk-test")
    d_closed = mr.route("req-closed", "Explain transformers")
    assert d_closed.provider_order == ["local"]

    monkeypatch.setenv("ATLAS_ALLOW_CLOUD_FALLBACK", "true")
    d_open = mr.route("req-open", "Explain transformers")
    assert d_open.provider_order[0] == "local"
    assert "openai" in d_open.provider_order

    mr.apply(d_open)
    llm_mod.record_provider_outcome("local", False, "timeout")
    llm_mod.record_provider_outcome("openai", True, "")
    summary = mr.finalize("req-open", d_open)
    assert summary["fallbackAttempted"] is True
    assert summary["fallbackUsed"] is True
    assert summary["actualProvider"] == "openai"
    assert summary["actualModelId"] == mr.model_id_for("openai")


def test_10_11_model_registry_consistency_and_malformed_safety(monkeypatch):
    _set_env(
        monkeypatch,
        LOCAL_LLM_BASE_URL="http://127.0.0.1:8000",
        MODEL_REGISTRY=json.dumps({"local": {"model": "custom-qwen-test", "reasoning_tier": 2}}),
    )
    reg = {e["provider"]: e for e in mr.build_registry()}
    assert reg["local"]["model"] == "custom-qwen-test"
    assert mr.model_id_for("local") == "custom-qwen-test"
    assert reg["local"]["reasoning_tier"] == 2

    monkeypatch.setenv("MODEL_REGISTRY", "{not-valid-json")
    reg_bad = {e["provider"]: e for e in mr.build_registry()}
    assert reg_bad["local"]["model"] == "qwen3-1.7b-gen4"
    assert mr.model_id_for("local") == "qwen3-1.7b-gen4"


def test_12_13_14_local_streaming_deltas_done_and_malformed_sse(monkeypatch):
    _set_env(monkeypatch, LOCAL_LLM_BASE_URL="http://127.0.0.1:8000")
    sse_lines = [
        b"\n",
        b"data: {malformed\n",
        b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n',
        b'data: {"choices":[{"delta":{"content":" world"}}]}\n',
        b"data: [DONE]\n",
    ]
    monkeypatch.setattr(llm_mod.urllib.request, "urlopen", lambda req, timeout=None: _FakeHTTPResponse(sse_lines))
    deltas = []
    full = llm_mod.query_llm_stream("Say hi", on_token=deltas.append, provider="local")
    assert full == "Hello world"
    assert deltas == ["Hello", " world"]


def test_15_16_pre_and_post_token_failure_behavior(monkeypatch):
    _set_env(monkeypatch, LOCAL_LLM_BASE_URL="http://127.0.0.1:8000", OPENAI_API_KEY="sk-test")

    # Pre-token failure with fallback disabled -> does NOT call OpenAI
    monkeypatch.setattr(llm_mod, "stream_local_api", lambda *a, **kw: None)
    monkeypatch.setitem(llm_mod._PROVIDER_FUNCS, "local", lambda *a, **kw: None)
    openai_called = []
    monkeypatch.setattr(llm_mod, "stream_openai_api", lambda *a, **kw: openai_called.append(True) or "cloud")
    monkeypatch.setitem(llm_mod._PROVIDER_FUNCS, "openai", lambda *a, **kw: openai_called.append(True) or "cloud")
    deltas = []
    assert llm_mod.query_llm_stream("Hi", on_token=deltas.append) is None
    assert openai_called == []

    # Pre-token failure with fallback enabled -> falls back cleanly
    monkeypatch.setenv("ATLAS_ALLOW_CLOUD_FALLBACK", "true")
    res = llm_mod.query_llm_stream("Hi", on_token=deltas.append)
    assert res == "cloud"
    assert len(openai_called) == 1

    # Post-token failure -> preserves partial output, raises StreamInterruptedError, NEVER restarts OpenAI
    openai_called.clear()
    def partial_local(prompt, sys_p, timeout=None, max_tokens=None, on_token=None):
        on_token("partial ")
        raise RuntimeError("mid-stream drop")
    monkeypatch.setattr(llm_mod, "stream_local_api", partial_local)
    deltas2 = []
    with pytest.raises(llm_mod.StreamInterruptedError):
        llm_mod.query_llm_stream("Hi", on_token=deltas2.append)
    assert deltas2 == ["partial "]
    assert openai_called == []


def test_17_concurrent_requests_do_not_leak_provider_preference():
    results = {}

    def worker(idx: int, provider: str):
        llm_mod.set_selected_provider(provider)
        results[idx] = llm_mod._selected_provider.get()
        llm_mod.set_selected_provider("auto")

    t1 = threading.Thread(target=worker, args=(1, "local"))
    t2 = threading.Thread(target=worker, args=(2, "openai"))
    t1.start(); t2.start(); t1.join(); t2.join()
    assert results == {1: "local", 2: "openai"}


def test_18_no_secrets_or_prompts_in_diagnostics(monkeypatch):
    _set_env(
        monkeypatch,
        LOCAL_LLM_BASE_URL="http://127.0.0.1:8000",
        LOCAL_LLM_API_KEY="super-secret-local-token",
        OPENAI_API_KEY="sk-super-secret-openai-key",
    )
    secret_prompt = "CONFIDENTIAL_USER_PROMPT_XYZ_999"
    d = mr.route("req-sec", secret_prompt)
    snap = mr.snapshot()
    blob = json.dumps({"decision": d.to_safe_dict(), "snapshot": snap})
    assert "super-secret-local-token" not in blob
    assert "sk-super-secret-openai-key" not in blob
    assert secret_prompt not in blob
    assert "127.0.0.1:8000" not in blob


@pytest.mark.skipif(not os.environ.get("LOCAL_LLM_BASE_URL"), reason="LOCAL_LLM_BASE_URL not configured")
def test_optional_live_local_integration():
    health = llm_mod.check_local_endpoint_health(timeout=3.0)
    assert health["configured"] is True
    assert health["reachable"] is True
