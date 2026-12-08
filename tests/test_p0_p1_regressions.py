import threading
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import backend.main as main_module
from database.store import ResearchStore


def test_auth_distinguishes_401_invalid_credentials_from_503_storage_outage(monkeypatch):
    client = TestClient(main_module.app)

    monkeypatch.setattr(main_module.store, "authenticate_user_account", lambda email, password: None)
    r_401 = client.post("/api/auth/login", json={"email": "a@example.com", "password": "wrongpassword"})
    assert r_401.status_code == 401
    assert "invalid email or password" in r_401.json()["detail"].lower()

    def raise_outage(*args, **kwargs):
        raise RuntimeError("Account storage is temporarily unavailable.")

    monkeypatch.setattr(main_module.store, "authenticate_user_account", raise_outage)
    r_503 = client.post("/api/auth/login", json={"email": "a@example.com", "password": "wrongpassword"})
    assert r_503.status_code == 503
    assert "unavailable" in r_503.json()["detail"].lower()

    monkeypatch.setattr(main_module.store, "get_user_account", raise_outage)
    r_me = client.get("/api/auth/me")
    assert r_me.status_code == 503


def test_expired_session_returns_401_and_signed_out_sees_no_projects_or_conversations():
    client = TestClient(main_module.app)
    expired_token = main_module._session_token("usr-1234567890abcdef", 1)
    client.cookies.set(main_module.SESSION_COOKIE, expired_token)

    r_conv = client.get("/api/conversations")
    assert r_conv.status_code == 401

    r_proj = client.get("/api/projects")
    assert r_proj.status_code == 200
    assert r_proj.json() == []


def test_signup_requires_owner_mapping_before_succeeding():
    fake_store = ResearchStore.__new__(ResearchStore)
    fake_store.lock = threading.RLock()
    fake_store.data = {"users": {}}
    fake_store.filepath = None
    fake_store._db_healthy = True
    fake_store.save = MagicMock()

    fake_store.repo = MagicMock()
    fake_store.repo._query_one.return_value = None
    fake_store.repo.get_or_create_user.side_effect = RuntimeError("owner mapping failed")

    with pytest.raises(RuntimeError, match="unavailable"):
        fake_store.create_user_account("newuser@example.com", "StrongPass123!", "New User")

    # Account must not have been written to kv_store when owner mapping failed
    fake_store.repo._execute.assert_not_called()


def test_list_projects_never_performs_unscoped_lookup():
    fake_store = ResearchStore.__new__(ResearchStore)
    fake_store.lock = threading.RLock()
    fake_store.data = {
        "projects": {
            "p1": {"id": "p1", "ownerId": "usr-aaa", "name": "Secret A"},
            "p2": {"id": "p2", "ownerId": "usr-bbb", "name": "Secret B"},
        }
    }
    fake_store.filepath = None
    fake_store._db_healthy = True
    fake_store.repo = MagicMock()
    fake_store.repo.get_user_id_by_external.return_value = None

    assert fake_store.list_projects(None) == []
    assert fake_store.list_projects("") == []
    assert fake_store.list_projects("usr-unknown") == []
    fake_store.repo.list_projects.assert_not_called()
