"""Speech-to-text service backed by AssemblyAI REST API v2."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict

import backend.config  # Ensure .env is loaded locally

ASSEMBLYAI_BASE = "https://api.assemblyai.com/v2"
MAX_VOICE_AUDIO_BYTES = 4 * 1024 * 1024  # 4 MB (fits Vercel serverless body limit)


class VoiceNotConfiguredError(RuntimeError):
    """Raised when ASSEMBLYAI_API_KEY is not set."""


class VoiceTranscriptionError(RuntimeError):
    """Raised when AssemblyAI upload or transcription fails."""


def is_assemblyai_configured() -> bool:
    return bool((os.environ.get("ASSEMBLYAI_API_KEY") or "").strip())


def _api_key() -> str:
    key = (os.environ.get("ASSEMBLYAI_API_KEY") or "").strip()
    if not key:
        raise VoiceNotConfiguredError("AssemblyAI speech-to-text is not configured (missing ASSEMBLYAI_API_KEY).")
    return key


def transcribe_audio_bytes(
    audio_bytes: bytes,
    *,
    filename: str = "voice.webm",
    timeout_seconds: float = 40.0,
) -> Dict[str, Any]:
    """Upload raw audio bytes to AssemblyAI and poll until transcription completes."""
    if not audio_bytes:
        raise ValueError("Recorded audio is empty.")
    if len(audio_bytes) > MAX_VOICE_AUDIO_BYTES:
        raise ValueError("Recorded audio exceeds the 4 MB upload limit.")

    key = _api_key()
    deadline = time.monotonic() + max(5.0, timeout_seconds)

    # 1. Upload raw audio bytes
    upload_req = urllib.request.Request(
        f"{ASSEMBLYAI_BASE}/upload",
        data=audio_bytes,
        headers={
            "Authorization": key,
            "Content-Type": "application/octet-stream",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(upload_req, timeout=min(15.0, max(2.0, deadline - time.monotonic()))) as resp:
            upload_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise VoiceTranscriptionError(f"AssemblyAI upload failed (HTTP {exc.code}).") from exc
    except Exception as exc:
        raise VoiceTranscriptionError(f"AssemblyAI upload failed ({type(exc).__name__}).") from exc

    upload_url = upload_data.get("upload_url")
    if not upload_url:
        raise VoiceTranscriptionError("AssemblyAI upload did not return an upload_url.")

    # 2. Request transcription (default to English to avoid auto-detection misclassifying short clips)
    language_code = (os.environ.get("ASSEMBLYAI_LANGUAGE_CODE") or "en").strip() or "en"
    tx_req = urllib.request.Request(
        f"{ASSEMBLYAI_BASE}/transcript",
        data=json.dumps({"audio_url": upload_url, "language_code": language_code}).encode("utf-8"),
        headers={
            "Authorization": key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(tx_req, timeout=min(10.0, max(2.0, deadline - time.monotonic()))) as resp:
            tx_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise VoiceTranscriptionError(f"AssemblyAI transcription request failed (HTTP {exc.code}).") from exc
    except Exception as exc:
        raise VoiceTranscriptionError(f"AssemblyAI transcription request failed ({type(exc).__name__}).") from exc

    tx_id = tx_data.get("id")
    if not tx_id:
        raise VoiceTranscriptionError("AssemblyAI did not return a transcript id.")

    # 3. Poll until completed or error
    poll_headers = {"Authorization": key}
    while time.monotonic() < deadline:
        poll_req = urllib.request.Request(f"{ASSEMBLYAI_BASE}/transcript/{tx_id}", headers=poll_headers)
        try:
            with urllib.request.urlopen(poll_req, timeout=min(8.0, max(1.0, deadline - time.monotonic()))) as resp:
                status_data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            raise VoiceTranscriptionError(f"AssemblyAI polling failed ({type(exc).__name__}).") from exc

        status = status_data.get("status")
        if status == "completed":
            return {
                "text": str(status_data.get("text") or "").strip(),
                "provider": "assemblyai",
                "transcriptId": tx_id,
                "filename": filename,
            }
        if status == "error":
            err_msg = str(status_data.get("error") or "Transcription failed.")
            if "no spoken audio" in err_msg.lower():
                return {
                    "text": "",
                    "provider": "assemblyai",
                    "transcriptId": tx_id,
                    "filename": filename,
                    "noSpeech": True,
                }
            raise VoiceTranscriptionError(err_msg)

        time.sleep(0.5)

    raise VoiceTranscriptionError("AssemblyAI transcription timed out.")
