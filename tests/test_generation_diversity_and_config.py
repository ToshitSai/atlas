import io
import json
import urllib.error
import urllib.request
from unittest.mock import patch

import backend.llm as llm
import backend.model_router as model_router
from scripts.serve_qlora import CompletionRequest, SUPPORTED_GENERATION_PARAMETERS


def test_env_generation_defaults_and_validation(monkeypatch):
    monkeypatch.delenv("LOCAL_LLM_TEMPERATURE", raising=False)
    monkeypatch.delenv("LOCAL_LLM_TOP_P", raising=False)
    monkeypatch.delenv("LOCAL_LLM_TOP_K", raising=False)
    monkeypatch.delenv("LOCAL_LLM_REPEAT_PENALTY", raising=False)

    defaults = llm.get_local_env_generation_defaults()
    assert defaults == {
        "temperature": 0.75,
        "top_p": 0.90,
        "top_k": 40,
        "repeat_penalty": 1.05,
    }

    # Invalid / out-of-range values fall back or clamp safely
    monkeypatch.setenv("LOCAL_LLM_TEMPERATURE", "not-a-number")
    monkeypatch.setenv("LOCAL_LLM_TOP_P", "5.0")
    monkeypatch.setenv("LOCAL_LLM_TOP_K", "-10")
    monkeypatch.setenv("LOCAL_LLM_REPEAT_PENALTY", "0.2")

    clamped = llm.get_local_env_generation_defaults()
    assert clamped["temperature"] == 0.75
    assert clamped["top_p"] == 1.0
    assert clamped["top_k"] == 1
    assert clamped["repeat_penalty"] == 1.0


def test_task_aware_sampling_profiles(monkeypatch):
    monkeypatch.delenv("LOCAL_LLM_TEMPERATURE", raising=False)
    assert llm.resolve_generation_config(task_type="general")["temperature"] == 0.75
    assert llm.resolve_generation_config(task_type="explanation")["temperature"] == 0.70
    assert llm.resolve_generation_config(task_type="creative")["temperature"] == 0.90
    assert llm.resolve_generation_config(task_type="coding")["temperature"] == 0.25
    assert llm.resolve_generation_config(task_type="mathematics")["temperature"] == 0.20
    assert llm.resolve_generation_config(task_type="factual")["temperature"] == 0.25

    # Explicit overrides take precedence without fixed seed
    cfg = llm.resolve_generation_config(task_type="coding", temperature=0.5, top_p=0.88)
    assert cfg["temperature"] == 0.5
    assert cfg["top_p"] == 0.88
    assert "seed" not in cfg


def test_local_api_sends_only_supported_params_and_no_seed_and_no_cache(monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("LOCAL_LLM_MODEL", "qwen3-1.7b-gen4")
    llm._LOCAL_CAPABILITIES_CACHE.clear()

    seen_payloads = []
    call_count = {"n": 0}

    class FakeResp:
        def __init__(self, body_dict):
            self._data = json.dumps(body_dict).encode("utf-8")

        def read(self):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=10):
        url = req.full_url if hasattr(req, "full_url") else req.get_full_url()
        if url.endswith("/health"):
            return FakeResp({"status": "healthy", "supported_parameters": SUPPORTED_GENERATION_PARAMETERS})
        body = json.loads(req.data.decode("utf-8"))
        seen_payloads.append(body)
        call_count["n"] += 1
        return FakeResp({
            "choices": [{"message": {"content": f"Answer variation #{call_count['n']}"}, "finish_reason": "stop"}]
        })

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        llm.set_generation_task("explanation")
        try:
            r1 = llm.call_local_api("Explain gravity", "Be helpful.")
            r2 = llm.call_local_api("Explain gravity", "Be helpful.")
        finally:
            llm.clear_generation_task()

    assert r1 != r2  # No response caching across repeated identical prompts
    assert len(seen_payloads) == 2
    for p in seen_payloads:
        assert p["temperature"] == 0.70
        assert p["top_p"] == 0.90
        assert p["top_k"] == 40
        assert p["repetition_penalty"] == 1.05
        assert "seed" not in p


def test_local_api_strips_unsupported_extended_params_on_400(monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("LOCAL_LLM_SEND_EXTENDED_SAMPLING", "true")
    llm._LOCAL_CAPABILITIES_CACHE.clear()

    seen_payloads = []

    class FakeResp:
        def __init__(self, body_dict):
            self._data = json.dumps(body_dict).encode("utf-8")

        def read(self):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=10):
        url = req.full_url if hasattr(req, "full_url") else req.get_full_url()
        if url.endswith("/health") or url.endswith("/v1/models"):
            return FakeResp({"status": "healthy"})  # No supported_parameters advertised
        body = json.loads(req.data.decode("utf-8"))
        seen_payloads.append(body)
        if "top_k" in body:
            raise urllib.error.HTTPError(url, 400, "Unknown field top_k", {}, io.BytesIO(b"Unknown field"))
        return FakeResp({"choices": [{"message": {"content": "Fallback ok"}, "finish_reason": "stop"}]})

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        res = llm.call_local_api("Hi", "Sys")

    assert res == "Fallback ok"
    assert len(seen_payloads) == 2
    assert "top_k" in seen_payloads[0]
    assert "top_k" not in seen_payloads[1]
    assert "repetition_penalty" not in seen_payloads[1]


def test_model_router_propagates_task_to_llm_context():
    decision = model_router.route(request_id="req-div-1", message="Write a Python function to sort numbers")
    model_router.apply(decision)
    try:
        cfg = llm.resolve_generation_config()
        assert cfg["temperature"] == 0.25
    finally:
        model_router.finalize("req-div-1", decision)
    assert llm.resolve_generation_config()["temperature"] == 0.75


def test_serve_qlora_completion_request_defaults():
    req = CompletionRequest(messages=[{"role": "user", "content": "Hello"}])
    assert req.temperature == 0.75
    assert req.top_p == 0.90
    assert req.top_k == 40
    assert req.repetition_penalty == 1.05
