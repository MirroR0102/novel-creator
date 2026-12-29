from sqlalchemy import text

from tests.conftest import auth_header, login, register


def _login(client, username: str = "alice", password: str = "password123") -> str:
    register(client, username, password)
    return login(client, username, password).json()["access_token"]


def _create_novel(client, token: str, title: str = "安全测试小说") -> dict:
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _read_shared(client, token: str, novel_id: str, name: str = "大纲.md") -> str:
    response = client.get(f"/api/novels/{novel_id}/files/{name}", headers=auth_header(token))
    assert response.status_code == 200
    return response.json()["content"]


# ---------- 修改密码 ----------


def test_change_password_requires_login(client):
    response = client.post(
        "/api/auth/change-password",
        json={"current_password": "password123", "new_password": "newpassword456"},
    )
    assert response.status_code == 401


def test_change_password_rejects_wrong_current_password(client):
    token = _login(client)
    response = client.post(
        "/api/auth/change-password",
        headers=auth_header(token),
        json={"current_password": "wrong-password", "new_password": "newpassword456"},
    )
    assert response.status_code == 400
    assert "当前密码" in response.json()["detail"]
    assert login(client, "alice", "password123").status_code == 200


def test_change_password_rejects_short_or_same_password(client):
    token = _login(client)
    short = client.post(
        "/api/auth/change-password",
        headers=auth_header(token),
        json={"current_password": "password123", "new_password": "123"},
    )
    assert short.status_code == 422
    same = client.post(
        "/api/auth/change-password",
        headers=auth_header(token),
        json={"current_password": "password123", "new_password": "password123"},
    )
    assert same.status_code == 400
    assert "不能和当前密码相同" in same.json()["detail"]


def test_change_password_invalidates_old_tokens_and_returns_new_token(client):
    register(client, "alice")
    first_token = login(client, "alice").json()["access_token"]
    second_token = login(client, "alice").json()["access_token"]

    response = client.post(
        "/api/auth/change-password",
        headers=auth_header(first_token),
        json={"current_password": "password123", "new_password": "newpassword456"},
    )
    assert response.status_code == 200
    new_token = response.json()["access_token"]
    assert new_token

    # 改密码前签发的所有旧令牌都失效（包括当前设备和另一台设备）
    for old in (first_token, second_token):
        rejected = client.get("/api/auth/me", headers=auth_header(old))
        assert rejected.status_code == 401
        assert "重新登录" in rejected.json()["detail"]
    # 接口返回的新令牌可以继续用
    assert client.get("/api/auth/me", headers=auth_header(new_token)).status_code == 200
    # 旧密码登录失败，新密码登录成功
    assert login(client, "alice", "password123").status_code == 401
    assert login(client, "alice", "newpassword456").status_code == 200


# ---------- 登录失败限流 ----------


def test_login_is_rate_limited_after_five_failures(client):
    register(client, "alice")
    ip_headers = {"X-Real-IP": "203.0.113.9"}
    for _ in range(5):
        failed = client.post(
            "/api/auth/login",
            json={"username": "alice", "password": "wrong-password"},
            headers=ip_headers,
        )
        assert failed.status_code == 401

    blocked = client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "password123"},
        headers=ip_headers,
    )
    assert blocked.status_code == 429
    assert "登录失败次数过多" in blocked.json()["detail"]
    assert int(blocked.headers["retry-after"]) > 0

    # 换一个 IP 不受影响
    other_ip = client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "password123"},
        headers={"X-Real-IP": "203.0.113.10"},
    )
    assert other_ip.status_code == 200


def test_rate_limit_falls_back_to_forwarded_for(client):
    register(client, "alice")
    headers = {"X-Forwarded-For": "198.51.100.7, 10.0.0.1"}
    for _ in range(5):
        failed = client.post(
            "/api/auth/login",
            json={"username": "alice", "password": "wrong-password"},
            headers=headers,
        )
        assert failed.status_code == 401
    blocked = client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "password123"},
        headers=headers,
    )
    assert blocked.status_code == 429


def test_successful_login_resets_failure_counter(client):
    register(client, "alice")
    ip_headers = {"X-Real-IP": "203.0.113.11"}
    for _ in range(4):
        assert client.post(
            "/api/auth/login",
            json={"username": "alice", "password": "wrong-password"},
            headers=ip_headers,
        ).status_code == 401
    assert client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "password123"},
        headers=ip_headers,
    ).status_code == 200
    for _ in range(4):
        assert client.post(
            "/api/auth/login",
            json={"username": "alice", "password": "wrong-password"},
            headers=ip_headers,
        ).status_code == 401
    assert client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "password123"},
        headers=ip_headers,
    ).status_code == 200


def test_rate_limiter_window_expires():
    from novel_assistant.rate_limit import LoginRateLimiter

    now = [0.0]
    limiter = LoginRateLimiter(max_failures=2, window_seconds=60, clock=lambda: now[0])
    key = "198.51.100.1|alice"
    assert limiter.retry_after(key) == 0
    limiter.record_failure(key)
    limiter.record_failure(key)
    assert limiter.retry_after(key) > 0
    now[0] = 60.5
    assert limiter.retry_after(key) == 0
    limiter.record_failure(key)
    assert limiter.retry_after(key) == 0


# ---------- 上传限制 ----------


def test_import_rejects_oversized_file(client, monkeypatch):
    token = _login(client)
    novel = _create_novel(client, token)
    before = _read_shared(client, token, novel["id"])
    monkeypatch.setattr("novel_assistant.routers.novels.MAX_UPLOAD_BYTES", 1024)
    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("big.txt", b"a" * 1025, "text/plain")},
    )
    assert response.status_code == 413
    assert "1KB" in response.json()["detail"]
    assert _read_shared(client, token, novel["id"]) == before


def test_import_rejects_unsupported_extension(client):
    token = _login(client)
    novel = _create_novel(client, token)
    before = _read_shared(client, token, novel["id"])
    pdf = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("notes.pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert pdf.status_code == 400
    assert "txt" in pdf.json()["detail"]
    no_suffix = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("README", b"hello", "text/plain")},
    )
    assert no_suffix.status_code == 400
    assert _read_shared(client, token, novel["id"]) == before


def test_import_accepts_md_and_markdown(client):
    token = _login(client)
    novel = _create_novel(client, token)
    md = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("outline.md", "# 大纲\n\n主角启程。".encode("utf-8"), "text/markdown")},
    )
    assert md.status_code == 200
    assert "主角启程" in _read_shared(client, token, novel["id"])
    markdown = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("outline.markdown", "第二版大纲".encode("utf-8"), "text/markdown")},
    )
    assert markdown.status_code == 200
    assert "第二版大纲" in _read_shared(client, token, novel["id"])


# ---------- SQLite 并发设置 ----------


def test_sqlite_uses_wal_and_busy_timeout(client):
    engine = client.app.state.engine
    with engine.connect() as conn:
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar()
        busy_timeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
        foreign_keys = conn.execute(text("PRAGMA foreign_keys")).scalar()
    assert str(journal_mode).lower() == "wal"
    assert int(busy_timeout) >= 15000
    assert int(foreign_keys) == 1


# ---------- 前端冒烟检查 ----------


def test_web_has_password_dialog_and_upload_guard(client):
    script = client.get("/app.js").text
    assert "/api/auth/change-password" in script
    assert "修改密码" in script
    assert "MAX_UPLOAD_BYTES" in script
    assert "只支持上传 txt、md、docx 文件" in script
    worker = client.get("/sw.js").text
    assert "novel-assistant-v26" in worker
