"""Isolated 1 / 8 / 24 / 48-user mixed chat & file workload (synthetic fixtures only).

Never touches production or external databases (`STORE_DB_DISABLED=1`, temp store).
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

os.environ["STORE_DB_DISABLED"] = "1"
os.environ.setdefault("ATLAS_DISABLE_KB_AUTOPROBE", "true")
if os.name == "nt":
    import asyncio
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
import backend.main as main_module
import backend.llm as llm_mod
import backend.intent_router as intent_mod
import database.store as store_mod


def _parse_final(raw_sse: str) -> dict:
    for frame in raw_sse.replace("\r\n", "\n").split("\n\n"):
        if "event: final" in frame:
            for line in frame.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[5:].strip())
    raise AssertionError("Missing final SSE event")


def _single_user_flow(user_idx: int) -> dict:
    t0 = time.monotonic()
    client = TestClient(main_module.app)
    client.headers.update({"X-Forwarded-For": f"10.1.{user_idx // 250}.{user_idx % 250 + 1}"})
    r_auth = client.post(
        "/api/auth/signup",
        json={"email": f"wl_{user_idx}@example.com", "password": "SyntheticPassword123!", "displayName": f"WL {user_idx}"},
    )
    assert r_auth.status_code == 200, f"signup failed: {r_auth.status_code} {r_auth.text}"
    token_num = 100 + user_idx
    fname = f"synth_u{user_idx}.txt"
    content = f"Project User{user_idx} has {token_num} synthetic units.".encode("utf-8")

    # 1. File upload
    r_up = client.post(
        "/api/files",
        files={"file": (fname, io.BytesIO(content), "text/plain")},
        data={"workflow": "chat_attachment"},
    )
    assert r_up.status_code == 200, f"upload failed: {r_up.status_code}"
    doc_id = r_up.json()["id"]

    # 2. Grounded streaming chat
    r_doc = client.post(
        "/api/chat/stream",
        json={
            "message": f"How many synthetic units does Project User{user_idx} have?",
            "conversationId": f"conv-wl-{user_idx}",
            "attachments": [{"id": doc_id, "document_id": doc_id, "filename": fname}],
        },
    )
    assert r_doc.status_code == 200
    final_doc = _parse_final(r_doc.text)
    assert str(token_num) in final_doc.get("response", ""), f"Missing {token_num} in {final_doc}"
    assert any(fname in s.get("title", "") for s in final_doc.get("sources", [])), "Missing own citation"

    # 3. General chat without attachments (must not leak docs)
    r_gen = client.post(
        "/api/chat/stream",
        json={"message": "What is 2 + 2?", "conversationId": f"conv-wl-gen-{user_idx}"},
    )
    assert r_gen.status_code == 200
    final_gen = _parse_final(r_gen.text)
    assert final_gen.get("sources", []) == []

    return {"user": user_idx, "latency_ms": round((time.monotonic() - t0) * 1000, 1)}


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        store_mod.store.filepath = str(Path(tmp) / "store.json")
        store_mod.store.data = store_mod.store._default_state()
        store_mod.store.save = lambda *a, **k: None
        llm_mod.any_provider_configured = lambda: False
        intent_mod.any_provider_configured = lambda: False
        import backend.rag_service as rag_mod
        rag_mod.registry.generate_embeddings = lambda *a, **k: None

        summary = []
        for n_users in (1, 8, 24, 48):
            latencies = []
            errors = []
            t_tier = time.monotonic()
            with ThreadPoolExecutor(max_workers=n_users) as pool:
                futs = {pool.submit(_single_user_flow, i + n_users * 100): i for i in range(n_users)}
                for fut in as_completed(futs):
                    try:
                        res = fut.result()
                        latencies.append(res["latency_ms"])
                    except Exception as exc:
                        errors.append(f"{type(exc).__name__}: {exc}")
            latencies.sort()
            p50 = latencies[len(latencies) // 2] if latencies else 0.0
            p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))] if latencies else 0.0
            row = {
                "users": n_users,
                "passed": len(latencies),
                "failed": len(errors),
                "wall_sec": round(time.monotonic() - t_tier, 2),
                "p50_ms": p50,
                "p95_ms": p95,
                "errors": errors[:3],
            }
            summary.append(row)
            print(json.dumps(row), flush=True)
        return 0 if all(r["failed"] == 0 for r in summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
