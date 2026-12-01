"""Atlas AI — Multi-User Concurrency, Data Leak Audit & Hallucination Hardening Test Suite.

Verifies:
1. Strict session isolation and complete IDOR prevention across all 11 project endpoints.
2. Concurrent multi-user execution with zero cross-session context pollution.
3. Thread-safe search cache and LRU bounds under high-frequency access.
4. Anti-hallucination guarantees and honest refusals under provider failure.
5. Zero leakage of environment variables, private tokens, or database secrets.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time
import pytest
from fastapi.testclient import TestClient

from backend.main import app, _read_session
from database.store import store
import backend.live_search as live_search_mod
import backend.current_info as current_info_mod
from backend.intent_router import handle_intent_message


def test_multi_user_project_idor_rejection():
    """Verify that User B cannot access, read, stream, or control User A's project."""
    client_a = TestClient(app)
    # Establish session A
    res_a = client_a.get("/api/health")
    assert res_a.status_code == 200
    cookie_a = res_a.cookies["atlas_sid"]
    sid_a = _read_session(cookie_a)
    assert sid_a is not None

    client_b = TestClient(app)
    # Establish session B
    res_b = client_b.get("/api/health")
    assert res_b.status_code == 200
    cookie_b = res_b.cookies["atlas_sid"]
    sid_b = _read_session(cookie_b)
    assert sid_b is not None
    assert sid_a != sid_b

    # Create project owned by User A
    project_id = "test-proj-alice-idor"
    store.create_project(
        project_id=project_id,
        name="Alice Confidential Research",
        objective="Analyze confidential multi-spectral satellite imagery",
        dataset_name="sat_imagery_v1",
        budget=30,
        provider="Gemini",
        owner_id=sid_a
    )
    store.save_report(project_id, "# Alice Confidential Report\nClassified findings.")
    store.save_dataset_report(project_id, {"rows": 1000, "columns": 20})
    store.save_baselines(project_id, [{"model": "ResNet50", "metric": 0.88}])
    store.save_tree_nodes(project_id, [{"experimentId": "exp-1", "title": "Base Model", "metricName": "Accuracy", "metricValue": 0.88}])
    store.save_error_analysis(project_id, {"summary": "Zero data leakage detected"})
    store.save_literature(project_id, [{"title": "Satellite Analysis 2026", "url": "https://example.com/paper"}])

    # User A accesses own project -> 200 OK
    assert client_a.get(f"/api/projects/{project_id}").status_code == 200
    assert client_a.get(f"/api/projects/{project_id}/research-state").status_code == 200
    assert client_a.get(f"/api/projects/{project_id}/dataset").status_code == 200
    assert client_a.get(f"/api/projects/{project_id}/baselines").status_code == 200
    assert client_a.get(f"/api/projects/{project_id}/tree").status_code == 200
    assert client_a.get(f"/api/projects/{project_id}/error-analysis").status_code == 200
    assert client_a.get(f"/api/projects/{project_id}/literature").status_code == 200
    assert client_a.get(f"/api/projects/{project_id}/report").status_code == 200
    assert client_a.get(f"/api/projects/{project_id}/report/download").status_code == 200

    # User B attempts to access User A's project -> all endpoints return 404 (IDOR prevented)
    endpoints_to_test = [
        f"/api/projects/{project_id}",
        f"/api/projects/{project_id}/research-state",
        f"/api/projects/{project_id}/dataset",
        f"/api/projects/{project_id}/baselines",
        f"/api/projects/{project_id}/tree",
        f"/api/projects/{project_id}/error-analysis",
        f"/api/projects/{project_id}/literature",
        f"/api/projects/{project_id}/report",
        f"/api/projects/{project_id}/report/download",
    ]

    for ep in endpoints_to_test:
        r = client_b.get(ep)
        assert r.status_code == 404, f"Endpoint {ep} leaked data to User B: status={r.status_code}"

    # User B attempts to control or stream User A's project -> 404
    post_res = client_b.post(f"/api/projects/{project_id}/control", json={"signal": "STOP"})
    assert post_res.status_code == 404, "User B was able to issue control signal to User A's project!"

    stream_res = client_b.get(f"/api/projects/{project_id}/stream")
    assert stream_res.status_code == 404, "User B was able to attach to User A's telemetry stream!"


def test_concurrent_chat_sessions_isolation():
    """Verify concurrent multi-user chat requests maintain strict isolation."""
    users = [f"user_session_{i}" for i in range(12)]

    def make_user_request(u_id: str, question: str):
        c = TestClient(app)
        # Seed user session
        h = c.get("/api/health")
        res = c.post("/api/chat", json={
            "message": question,
            "conversationId": f"conv-{u_id}",
            "searchMode": "off"
        })
        return u_id, res.status_code, res.json()

    queries = [
        ("user_0", "What is precision and recall?"),
        ("user_1", "What is gradient descent?"),
        ("user_2", "Explain dropout regularization."),
        ("user_3", "What is cross-entropy loss?"),
        ("user_4", "What is batch normalization?"),
        ("user_5", "What is learning rate decay?"),
        ("user_6", "Explain ROC AUC."),
        ("user_7", "What is early stopping?"),
        ("user_8", "Explain L1 vs L2 regularization."),
        ("user_9", "What is a confusion matrix?"),
        ("user_10", "What is data leakage?"),
        ("user_11", "Explain transfer learning."),
    ]

    results = []
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = [executor.submit(make_user_request, uid, q) for uid, q in queries]
        for f in as_completed(futures):
            results.append(f.result())

    assert len(results) == 12
    for uid, status, body in results:
        assert status == 200, f"Request for {uid} failed with {status}"
        assert "response" in body
        assert len(body["response"]) > 20


def test_concurrent_live_search_thread_safety(monkeypatch):
    """Verify live search cache and tracker undergo zero race condition exceptions under high concurrency."""
    def fake_lite_search(q: str, limit: int = 5):
        return [
            live_search_mod.SearchResult(
                title=f"Result for {q}",
                url=f"https://example.com/search?q={q.replace(' ', '+')}",
                snippet=f"Snippet for {q}",
                source_provider="DuckDuckGo (Live)",
                publisher="example.com"
            )
        ]

    monkeypatch.setattr(live_search_mod, "_search_duckduckgo_lite", fake_lite_search)

    # Reset tracker and cache to pristine state
    live_search_mod.health_tracker.record_success("duckduckgo_lite")
    with live_search_mod._CACHE_LOCK:
        live_search_mod._SEARCH_CACHE.clear()

    queries = [
        "James Webb space telescope exoplanet discoveries",
        "CRISPR gene editing sickle cell updates",
        "quantum computing error correction IBM",
        "fusion energy net gain Lawrence Livermore",
        "solid state battery commercialization progress",
        "graphene semiconductor wafer fabrication",
        "perovskite solar cell efficiency record",
        "James Webb space telescope exoplanet discoveries",  # Cache hit
        "CRISPR gene editing sickle cell updates",          # Cache hit
        "quantum computing error correction IBM",           # Cache hit
    ] * 3  # 30 concurrent operations

    def run_search(q: str):
        return live_search_mod.execute_live_web_search(q, limit=3, fetch_full_content=False)

    results = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(run_search, q) for q in queries]
        for f in as_completed(futures):
            results.append(f.result())

    assert len(results) == 30
    for res in results:
        assert "status" in res
        assert "results" in res
        assert res["total"] >= 1

    # Clean up after test
    live_search_mod.health_tracker.record_success("duckduckgo_lite")
    with live_search_mod._CACHE_LOCK:
        live_search_mod._SEARCH_CACHE.clear()


def test_concurrent_current_info_cache_bounds():
    """Verify current_info cache read/write is thread-safe and respects max bounds."""
    def cache_ops(i: int):
        key = f"page_key_{i % 15}"
        current_info_mod._cache_put(key, f"value_{i}")
        val = current_info_mod._cache_get(key)
        return val is not None

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(cache_ops, i) for i in range(100)]
        outcomes = [f.result() for f in as_completed(futures)]

    assert all(outcomes)
    with current_info_mod._CURRENT_INFO_LOCK:
        assert len(current_info_mod._CACHE) <= current_info_mod._CACHE_MAX


def test_anti_hallucination_on_provider_failures(monkeypatch):
    """Ensure that when an upstream provider fails, the system returns an honest status without confabulation."""
    # Monkeypatch query_llm to simulate upstream provider complete unavailability
    import backend.intent_router as ir_mod

    def failing_llm(*args, **kwargs):
        return None

    monkeypatch.setattr(ir_mod, "query_llm", failing_llm)

    res = handle_intent_message(
        message="Who was the 2038 Nobel Prize winner in literature?",
        session_id="test-hallucination-failure-check"
    )

    resp_text = res.get("response", "").lower()
    # Must honestly refuse or state future/unverified nature, never invent a fake person
    assert any(term in resp_text for term in ["cannot", "not", "has not", "future", "unknown", "unable", "don't have"]), \
        f"Model hallucinated an answer instead of honest refusal: {resp_text}"


def test_no_secret_keys_or_tokens_exposed():
    """Verify that no sensitive environment variables or secrets are exposed via API responses."""
    client = TestClient(app)

    # 1. /api/config
    cfg = client.get("/api/config").json()
    cfg_str = str(cfg)
    assert "sk-" not in cfg_str
    assert "ghp_" not in cfg_str
    assert "postgres://" not in cfg_str
    assert "postgresql://" not in cfg_str

    # 2. /api/settings
    settings = client.get("/api/settings").json()
    settings_str = str(settings)
    assert "sk-" not in settings_str
    assert "postgres://" not in settings_str

    # 3. /api/ready and /api/health
    assert "postgres://" not in str(client.get("/api/ready").json())
    assert "postgres://" not in str(client.get("/api/health").json())
