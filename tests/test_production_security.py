"""Atlas AI — Production Security Audit Test Suite."""

import io
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.rag_service import safe_filename, extract_document_text
from backend.live_search import is_safe_url

client = TestClient(app)


def test_anonymous_session_cookie():
    res = client.get("/api/health")
    assert res.status_code == 200
    cookies = res.cookies
    assert "atlas_sid" in cookies
    # The cookie is an opaque signed token, not a client-usable raw owner id.
    sid = cookies["atlas_sid"]
    assert len(sid) > 32
    assert sid.count(".") == 1
    assert all(c.isalnum() or c in "-_." for c in sid)


def test_tampered_session_cookie_is_rotated():
    user = TestClient(app)
    original = user.get("/api/health").cookies["atlas_sid"]
    tampered = original[:-1] + ("A" if original[-1] != "A" else "B")
    forged = TestClient(app, cookies={"atlas_sid": tampered})
    response = forged.get("/api/health")
    assert response.status_code == 200
    assert response.cookies.get("atlas_sid") != tampered


def test_path_traversal_sanitization():
    unsafe_names = [
        "../../etc/passwd",
        "..\\..\\Windows\\System32\\cmd.exe",
        "/var/log/secrets.txt",
        "....//....//config.json",
        "nested/sub/dir/myfile.pdf"
    ]
    for name in unsafe_names:
        clean = safe_filename(name)
        assert "/" not in clean
        assert "\\" not in clean
        assert ".." not in clean


def test_cross_session_document_isolation():
    # User 1 uploads document
    client1 = TestClient(app)
    res1 = client1.post(
        "/api/files",
        files={"file": ("secret_notes.txt", io.BytesIO(b"Confidential user 1 notes"), "text/plain")}
    )
    assert res1.status_code == 200
    doc1 = res1.json()
    doc_id = doc1["id"]

    # User 2 lists documents -> should be empty
    client2 = TestClient(app)
    res2 = client2.get("/api/documents")
    assert res2.status_code == 200
    docs2 = res2.json()["documents"]
    assert all(d["id"] != doc_id for d in docs2)

    # User 2 attempts to delete User 1's document -> forbidden / not found
    del_res = client2.delete(f"/api/documents/{doc_id}")
    assert del_res.status_code == 403

    # Document still exists for User 1
    docs1 = client1.get("/api/documents").json()["documents"]
    assert any(d["id"] == doc_id for d in docs1)

    # Cleanup by User 1
    client1.delete(f"/api/documents/{doc_id}")


def test_ssrf_internal_network_rejections():
    # Loopbacks
    assert is_safe_url("http://127.0.0.1:8000/api") is False
    assert is_safe_url("http://localhost:3000/") is False
    assert is_safe_url("http://0.0.0.0:8000/") is False

    # Cloud metadata
    assert is_safe_url("http://169.254.169.254/latest/meta-data/") is False
    assert is_safe_url("http://metadata.google.internal/") is False

    # Private LAN
    assert is_safe_url("http://192.168.1.1/admin") is False
    assert is_safe_url("http://10.0.0.1/") is False
    assert is_safe_url("http://172.16.0.1/") is False

    # Dangerous schemes
    assert is_safe_url("file:///etc/shadow") is False
    assert is_safe_url("ftp://127.0.0.1/") is False


def test_oversized_document_rejection():
    # 51 MB dummy bytes
    oversized = b"a" * (51 * 1024 * 1024)
    with pytest.raises(ValueError, match="exceeds maximum allowed size"):
        extract_document_text("large.txt", oversized)


def test_project_authorization_fails_closed_when_store_is_unavailable(monkeypatch):
    import backend.main as main_module

    def unavailable(_project_id):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(main_module.store, "get_project", unavailable)
    res = TestClient(main_module.app).get("/api/projects/private-project")
    assert res.status_code == 503
    assert "temporarily unavailable" in res.json()["detail"].lower()


def test_chat_project_authorization_fails_closed_when_store_is_unavailable(monkeypatch):
    import backend.main as main_module

    def unavailable(_project_id, _owner_id):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(main_module.store, "project_owned_by", unavailable)
    res = TestClient(main_module.app).post("/api/chat", json={"message": "hello", "projectId": "private-project"})
    assert res.status_code == 503
    assert "temporarily unavailable" in res.json()["detail"].lower()


def test_diagnostics_are_not_public():
    res = TestClient(app).get("/api/diagnostics")
    assert res.status_code == 404


def test_settings_response_excludes_unknown_and_secret_fields(monkeypatch):
    import backend.main as main_module

    monkeypatch.setattr(main_module.store, "get_settings", lambda: {
        "llmProvider": "default",
        "apiKeySet": True,
        "privateCredential": "do-not-return",
        "DATABASE_URL": "postgres://secret",
    })
    response = TestClient(main_module.app).get("/api/settings")
    assert response.status_code == 200
    body = response.json()
    assert body["llmProvider"] == "default"
    assert "privateCredential" not in body
    assert "DATABASE_URL" not in body


def test_deployed_store_refuses_file_backend(monkeypatch, tmp_path):
    from database import store as store_module

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(store_module, "DB_DISABLED", True)
    with pytest.raises(RuntimeError, match="File-backed storage is disabled"):
        store_module.ResearchStore(filepath=str(tmp_path / "store.json"))


def test_shared_network_rate_limit_does_not_throttle_separate_sessions(monkeypatch):
    import backend.main as main_module

    monkeypatch.setattr(main_module, "_rate_buckets", {})
    # 80 different visitors behind one NAT are below the broad-flood guard.
    for i in range(80):
        assert not main_module._is_rate_limited("shared-ip", limit=300)
        assert not main_module._is_rate_limited(f"session:{i}", limit=30)


def test_auth_signup_login_rename_and_history_isolation():
    from fastapi.testclient import TestClient
    import backend.main as main_module

    client = TestClient(main_module.app)
    email = f"atlas-user-{id(client)}@example.com"

    # Anonymous user cannot rename display name
    r_anon = client.patch("/api/auth/profile", json={"displayName": "Hacker"})
    assert r_anon.status_code == 401

    # Sign up creates account and sets signed cookie
    r_up = client.post("/api/auth/signup", json={"email": email, "password": "secret-password-1", "name": "Toshit"})
    assert r_up.status_code == 200
    data_up = r_up.json()
    assert data_up["authenticated"] is True
    assert data_up["user"]["displayName"] == "Toshit"
    assert "passwordHash" not in data_up["user"]

    # Rename display name while logged in
    r_ren = client.patch("/api/auth/profile", json={"displayName": "Toshit Sai"})
    assert r_ren.status_code == 200
    assert r_ren.json()["user"]["displayName"] == "Toshit Sai"

    r_me = client.get("/api/auth/me")
    assert r_me.status_code == 200
    assert r_me.json()["user"]["displayName"] == "Toshit Sai"

    # Create a chat message, list conversations, retrieve messages, then delete
    conv_id = "conv-auth-test-1"
    r_chat = client.post("/api/chat", json={"message": "hi", "conversationId": conv_id, "stream": False})
    assert r_chat.status_code == 200
    r_list = client.get("/api/conversations")
    assert r_list.status_code == 200
    ids = [item["id"] for item in r_list.json()]
    assert conv_id in ids

    r_msgs = client.get(f"/api/conversations/{conv_id}/messages")
    assert r_msgs.status_code == 200
    assert len(r_msgs.json()) >= 2

    # Sign out -> anonymous again, cannot see or delete user's conversation
    r_out = client.post("/api/auth/logout")
    assert r_out.status_code == 200
    assert r_out.json()["authenticated"] is False
    assert client.delete(f"/api/conversations/{conv_id}").status_code == 404

    # Wrong password rejected, valid password restores account & history
    assert client.post("/api/auth/login", json={"email": email, "password": "wrong-password"}).status_code == 401
    r_in = client.post("/api/auth/login", json={"email": email, "password": "secret-password-1"})
    assert r_in.status_code == 200
    assert r_in.json()["user"]["displayName"] == "Toshit Sai"
    assert client.delete(f"/api/conversations/{conv_id}").status_code == 200


def test_chat_requires_login_when_enforced(monkeypatch):
    from fastapi.testclient import TestClient
    import backend.main as main_module

    monkeypatch.setenv("REQUIRE_AUTH_FOR_CHAT", "1")
    client = TestClient(main_module.app)

    # Anonymous chat blocked with 401
    r_anon = client.post("/api/chat", json={"message": "hi", "stream": False})
    assert r_anon.status_code == 401

    # Signed-in user can chat cleanly
    email = f"chat-auth-{id(client)}@example.com"
    assert client.post("/api/auth/signup", json={"email": email, "password": "secret-password-1", "name": "Tester"}).status_code == 200
    r_ok = client.post("/api/chat", json={"message": "hi", "stream": False})
    assert r_ok.status_code == 200
