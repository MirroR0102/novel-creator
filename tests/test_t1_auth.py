from pathlib import Path

from tests.conftest import auth_header, login, register


def test_register_new_user(client):
    response = register(client, "alice")
    assert response.status_code == 201
    payload = response.json()
    assert payload["username"] == "alice"
    assert "id" in payload
    assert "password" not in payload
    assert "password_hash" not in payload


def test_duplicate_register_is_rejected(client):
    assert register(client, "alice").status_code == 201
    response = register(client, "alice")
    assert response.status_code == 409
    assert "用户名" in response.json()["detail"]


def test_login_success_returns_token(client):
    register(client, "alice")
    response = login(client, "alice")
    assert response.status_code == 200
    payload = response.json()
    assert payload["token_type"] == "bearer"
    assert payload["access_token"]


def test_login_wrong_password_is_rejected(client):
    register(client, "alice")
    response = login(client, "alice", "wrong-password")
    assert response.status_code == 401
    assert response.json()["detail"]


def test_password_is_stored_only_as_hash(client, data_dir: Path):
    password = "plain-secret-password"
    register(client, "alice", password)
    db_path = data_dir / "app.db"
    assert db_path.exists()
    raw = db_path.read_bytes()
    assert password.encode("utf-8") not in raw

    import sqlite3

    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute("SELECT password_hash FROM users WHERE username = ?", ("alice",)).fetchone()
    finally:
        conn.close()
    assert row is not None
    stored = row[0]
    assert stored != password
    assert stored.startswith("$2")


def test_protected_endpoint_rejects_missing_token(client):
    response = client.get("/api/auth/me")
    assert response.status_code == 401


def test_me_returns_current_user_when_logged_in(client):
    register(client, "alice")
    token = login(client, "alice").json()["access_token"]
    response = client.get("/api/auth/me", headers=auth_header(token))
    assert response.status_code == 200
    assert response.json()["username"] == "alice"
