import json
import sqlite3
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from novel_assistant.security import hash_password
from tests.conftest import auth_header, login, register, wait_for_chat
from tests.fake_llm_server import STATE, FakeLlmServer

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


@pytest.fixture()
def fake_llm():
    server = FakeLlmServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _login(client, username: str = "alice") -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _setup_llm_user(client, fake_llm, username: str = "alice") -> str:
    register(client, username)
    token = login(client, username).json()["access_token"]
    saved = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": STATE.valid_key,
            "base_url": fake_llm.base_url,
            "model": "fake-chat",
        },
    )
    assert saved.status_code == 200
    return token


def _create_novel(client, token: str, title: str = "测试小说") -> dict:
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _me(client, token: str) -> dict:
    return client.get("/api/auth/me", headers=auth_header(token)).json()


def _chat_history(client, token: str, novel_id: str, agent_id: str = "main", query: str = "") -> dict:
    response = client.get(f"/api/novels/{novel_id}/chat/{agent_id}{query}", headers=auth_header(token))
    assert response.status_code == 200
    return response.json()


# ---------- 1. 生产环境拒绝占位密钥 ----------


def test_production_rejects_placeholder_and_short_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "import-data"))
    from novel_assistant import main as main_module

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("JWT_SECRET", "please-change-this-to-a-long-random-string")
    monkeypatch.setenv("ENCRYPTION_KEY", "x" * 40)
    with pytest.raises(RuntimeError, match="JWT_SECRET") as placeholder_error:
        main_module.create_app()
    # 报错只说哪一项不合规，不能把密钥内容写进日志或异常。
    assert "please-change" not in str(placeholder_error.value)

    monkeypatch.setenv("JWT_SECRET", "y" * 40)
    monkeypatch.setenv("ENCRYPTION_KEY", "too-short")
    with pytest.raises(RuntimeError, match="ENCRYPTION_KEY"):
        main_module.create_app()


# ---------- 2. 生成中可以停止 ----------


def test_stop_cancels_turn_keeps_written_content_and_allows_resend(client, fake_llm, monkeypatch):
    token = _setup_llm_user(client, fake_llm)
    novel = _create_novel(client, token)
    from novel_assistant import orchestrator

    original = orchestrator.complete_for_user
    gate = threading.Event()
    release = threading.Event()

    def blocked(db, fernet, user_id, messages, **kwargs):
        text = "\n".join(str(item.get("content") or "") for item in messages if isinstance(item, dict))
        if "请汇总各子智能体的结果" in text:
            gate.set()
            assert release.wait(timeout=15)
        return original(db, fernet, user_id, messages, **kwargs)

    monkeypatch.setattr(orchestrator, "complete_for_user", blocked)
    started = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "main", "message": "帮我写一个大纲"},
    )
    assert started.status_code == 202
    turn_id = started.json()["turn_id"]
    try:
        assert gate.wait(timeout=10)
        wrong = client.post(
            f"/api/novels/{novel['id']}/chat/main/stop",
            headers=auth_header(token),
            json={"turn_id": "not-this-turn"},
        )
        assert wrong.status_code == 409
        stopped = client.post(
            f"/api/novels/{novel['id']}/chat/main/stop",
            headers=auth_header(token),
            json={"turn_id": turn_id},
        )
        assert stopped.status_code == 200
        assert stopped.json()["status"] == "stopping"
    finally:
        release.set()

    history = wait_for_chat(client, token, novel["id"], "main")
    assert history["status"] == "cancelled"
    assert history["messages"][-1]["kind"] == "cancelled"
    assert "已停止生成" in history["messages"][-1]["content"]
    # 已经写出的子智能体中间回复保留。
    assert any(item.get("kind") == "subagent" for item in history["messages"])
    # 停止后不再卡在 running，可以马上重新发送。
    again = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "main", "message": "重新写一个大纲"},
    )
    assert again.status_code == 202
    done = wait_for_chat(client, token, novel["id"], "main")
    assert done["status"] == "done"
    # 这一轮已经结束，再停止会得到 409。
    late = client.post(
        f"/api/novels/{novel['id']}/chat/main/stop",
        headers=auth_header(token),
        json={"turn_id": turn_id},
    )
    assert late.status_code == 409


def test_stop_endpoint_requires_running_turn_and_owner(client):
    alice = _login(client, "alice")
    bob = _login(client, "bob")
    novel = _create_novel(client, alice)
    stopped = client.post(
        f"/api/novels/{novel['id']}/chat/main/stop",
        headers=auth_header(alice),
        json={"turn_id": "t1"},
    )
    assert stopped.status_code == 409
    denied = client.post(
        f"/api/novels/{novel['id']}/chat/main/stop",
        headers=auth_header(bob),
        json={"turn_id": "t1"},
    )
    assert denied.status_code == 404


# ---------- 3. 对话与改动记录只增不减 ----------


def test_chat_history_pages_instead_of_returning_everything(client, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    me = _me(client, token)
    folder = data_dir / "users" / me["id"] / "novels" / novel["id"]

    from novel_assistant import conversations

    for index in range(7):
        conversations.append_history(folder, "main", "user", f"m{index}")

    tail = _chat_history(client, token, novel["id"], query="?limit=3")
    assert [item["content"] for item in tail["messages"]] == ["m4", "m5", "m6"]
    assert tail["total"] == 7
    assert tail["start"] == 4

    middle = _chat_history(client, token, novel["id"], query="?limit=3&before=4")
    assert [item["content"] for item in middle["messages"]] == ["m1", "m2", "m3"]
    assert middle["start"] == 1

    head = _chat_history(client, token, novel["id"], query="?limit=3&before=1")
    assert [item["content"] for item in head["messages"]] == ["m0"]
    assert head["start"] == 0

    # 原文一直在文件里，没有被删。
    raw = json.loads((folder / "对话" / "main.json").read_text(encoding="utf-8"))
    assert len(raw["messages"]) == 7
    assert _chat_history(client, token, novel["id"])["total"] == 7


def test_changelog_archives_old_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from novel_assistant import workspace

    folder = tmp_path / "book"
    folder.mkdir()
    monkeypatch.setattr(workspace, "CHANGELOG_MAX_ENTRIES", 5)
    monkeypatch.setattr(workspace, "CHANGELOG_KEEP_ENTRIES", 2)
    for index in range(6):
        workspace.append_changelog(folder, "系统", f"第{index}条")

    main = (folder / workspace.CHANGELOG_FILE).read_text(encoding="utf-8")
    archive = (folder / workspace.CHANGELOG_ARCHIVE_FILE).read_text(encoding="utf-8")
    assert "第4条" in main and "第5条" in main
    assert "第0条" not in main
    assert "第0条" in archive and "第3条" in archive
    assert main.startswith("# 改动记录")


# ---------- 4. 保存模型设置可以留空 API Key ----------


def test_saving_settings_with_blank_key_reuses_saved_key(client, fake_llm):
    token = _setup_llm_user(client, fake_llm)
    saved = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": "",
            "base_url": fake_llm.base_url,
            "model": "fake-chat",
        },
    )
    assert saved.status_code == 200
    assert saved.json()["api_key_masked"] == f"****{STATE.valid_key[-4:]}"


def test_saving_settings_with_blank_key_requires_previous_key(client):
    token = _login(client)
    response = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={"provider": "custom", "api_key": "", "base_url": "https://example.com/v1", "model": "gpt"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_key"


# ---------- 5. 删除小说先标记后删除 ----------


def test_delete_marks_record_then_purges_on_next_start(client, data_dir: Path, monkeypatch):
    token = _login(client)
    novel = _create_novel(client, token)
    me = _me(client, token)
    folder = data_dir / "users" / me["id"] / "novels" / novel["id"]
    assert folder.is_dir()

    from novel_assistant.routers import novels as novels_router

    original = novels_router.delete_novel_workspace

    def boom(_folder):
        raise OSError("disk busy")

    monkeypatch.setattr(novels_router, "delete_novel_workspace", boom)
    failed = client.delete(f"/api/novels/{novel['id']}", headers=auth_header(token))
    assert failed.status_code == 503
    assert "待清理" in failed.json()["detail"]

    # 标记后不再出现在列表里，避免「列表里有、打开没文件」。
    assert client.get("/api/novels", headers=auth_header(token)).json() == []
    with sqlite3.connect(data_dir / "app.db") as conn:
        row = conn.execute("SELECT deletion_requested_at FROM novels").fetchone()
    assert row is not None and row[0] is not None

    # 恢复删除能力后，服务重启会重试清理：文件删掉，记录也删掉。
    monkeypatch.setattr(novels_router, "delete_novel_workspace", original)
    from novel_assistant.main import create_app

    with TestClient(create_app()) as restarted:
        token2 = login(restarted, "alice").json()["access_token"]
        assert restarted.get("/api/novels", headers=auth_header(token2)).json() == []
    assert not folder.exists()
    with sqlite3.connect(data_dir / "app.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM novels").fetchone()[0] == 0


# ---------- 6. 注册与改密密码最短 8 位 ----------


def test_register_and_change_password_require_eight_characters(client, data_dir: Path):
    assert register(client, "alice", "1234567").status_code == 422
    assert register(client, "alice", "12345678").status_code == 201
    token = login(client, "alice", "12345678").json()["access_token"]

    short = client.post(
        "/api/auth/change-password",
        headers=auth_header(token),
        json={"current_password": "12345678", "new_password": "1234567"},
    )
    assert short.status_code == 422

    # 已有账号的旧短密码仍可登录：长度限制只作用于注册和改密。
    from novel_assistant.models import User

    db = client.app.state.session_factory()
    try:
        db.add(User(username="legacy", password_hash=hash_password("123456")))
        db.commit()
    finally:
        db.close()
    assert login(client, "legacy", "123456").status_code == 200


# ---------- 7. 限流计数持久化 ----------


def test_login_failures_survive_restart(client, data_dir: Path):
    register(client, "alice")
    headers = {"X-Real-IP": "203.0.113.20"}
    for _ in range(5):
        assert client.post(
            "/api/auth/login",
            json={"username": "alice", "password": "wrong-password"},
            headers=headers,
        ).status_code == 401
    assert client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "password123"},
        headers=headers,
    ).status_code == 429

    from novel_assistant.main import create_app

    with TestClient(create_app()) as restarted:
        blocked = restarted.post(
            "/api/auth/login",
            json={"username": "alice", "password": "password123"},
            headers=headers,
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) > 0


# ---------- 8. 开放注册可关闭 ----------


def test_registration_switch_closes_only_new_signups(client, data_dir: Path, monkeypatch: pytest.MonkeyPatch):
    assert client.get("/api/auth/config").json() == {"allow_registration": True}
    register(client, "alice")

    monkeypatch.setenv("ALLOW_REGISTRATION", "false")
    from novel_assistant.main import create_app

    with TestClient(create_app()) as restarted:
        assert restarted.get("/api/auth/config").json() == {"allow_registration": False}
        closed = restarted.post(
            "/api/auth/register", json={"username": "bob", "password": "password123"}
        )
        assert closed.status_code == 403
        assert "关闭注册" in closed.json()["detail"]
        # 已有账号照常登录。
        assert login(restarted, "alice").status_code == 200


def test_register_frequency_is_tightened(client):
    from novel_assistant.rate_limit import REGISTER_MAX_ATTEMPTS

    headers = {"X-Real-IP": "203.0.113.30"}
    for index in range(REGISTER_MAX_ATTEMPTS):
        response = client.post(
            "/api/auth/register",
            json={"username": f"user{index}", "password": "password123"},
            headers=headers,
        )
        assert response.status_code == 201
    limited = client.post(
        "/api/auth/register",
        json={"username": "one-more", "password": "password123"},
        headers=headers,
    )
    assert limited.status_code == 429


# ---------- 9. 前端与文档 ----------


def test_frontend_exposes_stop_button_and_history_paging():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    for needle in (
        'id="stop-chat"',
        "async function stopChat",
        "/stop`",
        "async function fetchChatOlder",
        "加载更早的消息",
        "已停止生成，可以重新发送。",
        "至少 8 位",
        "留空则沿用已保存的 Key",
        "allow_registration",
    ):
        assert needle in script
    css = (WEB / "app.css").read_text(encoding="utf-8")
    assert ".composer-actions" in css


def test_readme_documents_pdf_export_and_current_security_behavior():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "PDF" in readme
    assert "至少 8 位" in readme
    assert "ALLOW_REGISTRATION" in readme
    assert "停止" in readme
