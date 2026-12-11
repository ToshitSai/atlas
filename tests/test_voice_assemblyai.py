import io
import json
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.main as main_module


def test_voice_config_and_unconfigured_503(monkeypatch):
    monkeypatch.delenv("ASSEMBLYAI_API_KEY", raising=False)
    client = TestClient(main_module.app)

    cfg = client.get("/api/voice/config")
    assert cfg.status_code == 200
    assert cfg.json() == {"configured": False, "provider": "browser"}

    resp = client.post(
        "/api/voice/transcribe",
        files={"file": ("voice.webm", io.BytesIO(b"RIFF\x00\x00\x00\x00WAVE"), "audio/webm")},
    )
    assert resp.status_code == 503
    assert resp.json()["fallback"] == "browser"


def test_voice_transcribe_assemblyai_flow(monkeypatch):
    monkeypatch.setenv("ASSEMBLYAI_API_KEY", "test-assemblyai-secret-key")
    client = TestClient(main_module.app)

    cfg = client.get("/api/voice/config")
    assert cfg.status_code == 200
    assert cfg.json() == {"configured": True, "provider": "assemblyai"}

    class FakeResp:
        def __init__(self, data):
            self._bytes = json.dumps(data).encode("utf-8")

        def read(self):
            return self._bytes

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    seen_urls = []

    def fake_urlopen(req, timeout=10):
        url = req.full_url if hasattr(req, "full_url") else req.get_full_url()
        seen_urls.append(url)
        assert req.headers.get("Authorization") == "test-assemblyai-secret-key"
        if url.endswith("/v2/upload"):
            return FakeResp({"upload_url": "https://cdn.assemblyai.com/upload/abc"})
        if url.endswith("/v2/transcript"):
            body = json.loads(req.data.decode("utf-8"))
            assert body.get("language_code") == "en"
            return FakeResp({"id": "tx-123", "status": "queued"})
        if url.endswith("/v2/transcript/tx-123"):
            return FakeResp({"id": "tx-123", "status": "completed", "text": "Explain quantum tunneling."})
        raise AssertionError(f"Unexpected URL: {url}")

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        resp = client.post(
            "/api/voice/transcribe",
            files={"file": ("voice.webm", io.BytesIO(b"audio-bytes"), "audio/webm")},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["text"] == "Explain quantum tunneling."
    assert body["provider"] == "assemblyai"
    assert "test-assemblyai-secret-key" not in json.dumps(body)
