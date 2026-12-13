"""Focused regression tests for the four Codex-reported production bugs in Atlas dd323f8."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import weather as weather_mod
from backend.intent_router import handle_intent_message
from backend.model_manifest import ModelIdentityError, load_model_manifest


# --- 1. Weather intent routing ---
@pytest.mark.parametrize(
    "prompt,expected,expected_city",
    [
        ("Write a two-line poem about the rain in Hyderabad.", False, None),
        ("Explain the difference between wind and solar power.", False, None),
        ("Explain how wind turbines generate electricity.", False, None),
        ("What is the weather in Hyderabad right now?", True, "Hyderabad"),
        ("Will it rain in Hyderabad tomorrow?", True, "Hyderabad"),
        ("Write a story about a stormy night.", False, None),
    ],
)
def test_weather_intent_routing(prompt: str, expected: bool, expected_city: str | None):
    assert weather_mod.is_weather_query(prompt) is expected
    if expected and expected_city:
        assert weather_mod.city_from_question(prompt) == expected_city


# --- 2. Weather verification states & source attribution ---
def test_weather_forecast_verification_states(monkeypatch):
    fresh_time = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    stale_time = (datetime.now(timezone.utc) - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M")

    # 1. Valid verified response
    def fake_ok(url: str):
        if "geocoding-api" in url:
            return {"results": [{"name": "Hyderabad", "country": "India", "latitude": 17.38, "longitude": 78.48}]}
        return {
            "timezone": "Asia/Kolkata",
            "current": {"temperature_2m": 29.5, "apparent_temperature": 31.0, "relative_humidity_2m": 60, "wind_speed_10m": 12, "time": fresh_time},
            "daily": {"temperature_2m_max": [33.0, 32.0], "temperature_2m_min": [22.0, 21.0], "precipitation_probability_max": [20, 10]},
        }

    monkeypatch.setattr(weather_mod, "_get", fake_ok)
    res_ok = weather_mod.forecast("Hyderabad")
    assert res_ok["state"] == "verified"
    assert res_ok["status"] == "ok"
    assert "29.5°C" in weather_mod.format_answer(res_ok)
    assert "Open-Meteo" in weather_mod.format_answer(res_ok)

    # 2. Null response -> no_data
    monkeypatch.setattr(weather_mod, "_get", lambda _u: None)
    res_null = weather_mod.forecast("Hyderabad")
    assert res_null["state"] == "no_data"
    assert "Open-Meteo" not in weather_mod.format_answer(res_null)

    # 3. Empty geo results -> no_data
    monkeypatch.setattr(weather_mod, "_get", lambda _u: {"results": []})
    assert weather_mod.forecast("Hyderabad")["state"] == "no_data"

    # 4. Missing temperature / forecast data -> no_data
    def fake_empty_forecast(url: str):
        if "geocoding-api" in url:
            return {"results": [{"name": "Hyderabad", "latitude": 17.38, "longitude": 78.48}]}
        return {"current": {}, "daily": {}}

    monkeypatch.setattr(weather_mod, "_get", fake_empty_forecast)
    res_empty = weather_mod.forecast("Hyderabad")
    assert res_empty["state"] == "no_data"
    assert "Open-Meteo" not in weather_mod.format_answer(res_empty)

    # 5. Malformed JSON -> invalid_response
    def fake_bad_json(_url: str):
        raise json.JSONDecodeError("Expecting value", "bad", 0)

    monkeypatch.setattr(weather_mod, "_get", fake_bad_json)
    assert weather_mod.forecast("Hyderabad")["state"] == "invalid_response"

    # 6. Provider timeout / HTTP error -> provider_error
    def fake_timeout(_url: str):
        raise TimeoutError("timed out")

    monkeypatch.setattr(weather_mod, "_get", fake_timeout)
    assert weather_mod.forecast("Hyderabad")["state"] == "provider_error"

    # 7. Location mismatch -> location_mismatch
    monkeypatch.setattr(
        weather_mod,
        "_get",
        lambda _u: {"results": [{"name": "Tokyo", "latitude": 35.68, "longitude": 139.69}]},
    )
    assert weather_mod.forecast("Hyderabad")["state"] == "location_mismatch"

    # 8. Stale data -> stale_data
    def fake_stale(url: str):
        if "geocoding-api" in url:
            return {"results": [{"name": "Hyderabad", "latitude": 17.38, "longitude": 78.48}]}
        return {
            "current": {"temperature_2m": 28.0, "time": stale_time},
            "daily": {"temperature_2m_max": [30.0]},
        }

    monkeypatch.setattr(weather_mod, "_get", fake_stale)
    res_stale = weather_mod.forecast("Hyderabad")
    assert res_stale["state"] == "stale_data"
    assert "stale" in weather_mod.format_answer(res_stale).lower()
    assert "Open-Meteo" not in weather_mod.format_answer(res_stale)


def test_main_weather_endpoint_does_not_attribute_open_meteo_on_no_data(monkeypatch):
    from fastapi.testclient import TestClient
    import backend.main as main_mod

    monkeypatch.setattr(
        weather_mod,
        "forecast",
        lambda city: {"status": "no_data", "state": "no_data", "city": city},
    )
    client = TestClient(main_mod.app)
    resp = client.post(
        "/api/chat",
        json={"message": "What is the weather in Hyderabad right now?", "conversationHistory": []},
    )
    if resp.status_code == 401:
        pytest.skip("Auth required for /api/chat in this environment")
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("sources") == []
    assert body.get("verification", {}).get("available") is False
    assert body.get("verification", {}).get("failed") is True
    assert body.get("weatherState") == "no_data"


# --- 3. Missing attachment ---
@pytest.mark.parametrize(
    "prompt,expected_word",
    [
        ("Summarize the attached PDF.", "PDF"),
        ("Describe the attached image.", "image"),
    ],
)
def test_missing_attachment_prompts_upload_without_llm_call(monkeypatch, prompt: str, expected_word: str):
    import backend.llm as llm_mod

    called = {"llm": False}

    def fail_if_called(*_a, **_kw):
        called["llm"] = True
        raise AssertionError("LLM provider must not be called when attachment is missing")

    monkeypatch.setattr(llm_mod, "query_llm", fail_if_called)
    res = handle_intent_message(
        message=prompt,
        session_id="test-missing-att-session",
        owner_session="test-owner-missing-att",
        attachments=[],
    )
    assert called["llm"] is False
    assert expected_word in res["response"]
    assert "upload" in res["response"].lower()
    assert res.get("missingAttachment") is True
    assert res.get("sources") == []
    assert res.get("verification", {}).get("failed") is False


# --- 4. Qwen model manifest packaging ---
def test_model_manifest_is_not_gitignored_and_valid(tmp_path: Path):
    manifest = load_model_manifest()
    assert manifest["base_model_id"] == "Qwen/Qwen3-1.7B"
    assert manifest["provider_family"] == "qwen"
    raw = (ROOT / "models" / "atlas-qwen" / "manifest.json").read_text(encoding="utf-8")
    assert "C:\\" not in raw and "C:/" not in raw

    # Verify .gitignore explicitly unignores models/atlas-qwen/manifest.json (exit code 0 with '!' or non-zero)
    proc = subprocess.run(
        ["git", "check-ignore", "-v", "models/atlas-qwen/manifest.json"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0 or ":!" in proc.stdout, f"manifest.json is still gitignored: {proc.stdout}"

    # Missing manifest fails loudly
    with pytest.raises(ModelIdentityError):
        load_model_manifest(tmp_path / "missing_manifest.json")
