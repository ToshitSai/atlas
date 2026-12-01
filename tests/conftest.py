"""Shared pytest fixtures.

Three guarantees for every test:
  * The on-disk research store is never touched (isolated temp file + no-op save).
  * No real database is ever contacted (Postgres layer fully disabled).
  * The LLM is disabled, so tests exercise the deterministic fallback logic and
    prove the bot still behaves correctly when no provider is reachable.
"""
import os

# Starlette/AnyIO TestClient can stall on Windows when the Proactor loop tries
# to create its self-pipe inside the worker portal. Use the supported selector
# loop for deterministic in-process HTTP tests; this does not affect production
# server event-loop configuration.
if os.name == "nt":
    import asyncio
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# Must be set BEFORE database.store is imported: forces the store singleton to
# the JSON-file path even when a developer's .env sets DATABASE_URL.
os.environ.setdefault("STORE_DB_DISABLED", "1")

import pytest

import database.store as store_mod
import backend.llm as llm_mod
import backend.intent_router as intent_mod


@pytest.fixture(autouse=True)
def isolate_store(tmp_path, monkeypatch):
    """Point the store singleton at a temp file, reset state, disable writes."""
    store = store_mod.store
    monkeypatch.setattr(store, "filepath", str(tmp_path / "store.json"))
    # Never let a developer's local DATABASE_URL turn the unit suite into a live
    # DB test: the isolated store must use the in-memory/temp-file path only.
    monkeypatch.setattr(store, "backend", None)
    monkeypatch.setattr(store, "repo", None)
    monkeypatch.setattr(store, "_db_healthy", False)
    store.data = store._default_state()
    monkeypatch.setattr(store, "save", lambda *a, **k: None)
    return store


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    """Force every LLM call to return None (simulates unavailable/invalid keys)."""
    monkeypatch.setattr(llm_mod, "query_llm", lambda *a, **k: None)
    monkeypatch.setattr(intent_mod, "query_llm", lambda *a, **k: None)
    monkeypatch.setattr(llm_mod, "query_llm_stream", lambda *a, **k: None)
    monkeypatch.setattr(intent_mod, "query_llm_stream", lambda *a, **k: None)
    monkeypatch.setattr(llm_mod, "any_provider_configured", lambda: False)
    monkeypatch.setattr(intent_mod, "any_provider_configured", lambda: False)


@pytest.fixture(autouse=True)
def no_network_tools(monkeypatch):
    """Keep the unit suite hermetic: patch the low-level search providers (not
    search_web itself) so no test touches the network, while the real provider
    selection logic stays testable. Tests can still stub higher-level layers."""
    import backend.web_search as ws
    import backend.literature_search as ls
    import backend.deep_research as dr
    for name in ("_search_tavily", "_search_serper", "_search_brave", "_search_duckduckgo"):
        monkeypatch.setattr(ws, name, lambda *a, **k: [])
    monkeypatch.setattr(ls, "search_literature", lambda *a, **k: [])
    monkeypatch.setattr(dr, "search_web", lambda *a, **k: [])
    monkeypatch.setattr(dr, "search_literature", lambda *a, **k: [])
    monkeypatch.setattr(dr, "query_llm", lambda *a, **k: None)
