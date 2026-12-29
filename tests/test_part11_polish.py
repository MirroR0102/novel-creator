"""第二轮整体巡检后的细节修复回归测试。"""

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from novel_assistant import llm_client, orchestrator
from novel_assistant.crypto import derive_fernet, encrypt_text
from novel_assistant.database import Base
from novel_assistant.models import LlmSettings, User
from novel_assistant.providers import resolve_base_url
from novel_assistant.rate_limit import PRUNE_THRESHOLD, LoginRateLimiter
from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"
SOURCE = ROOT / "src" / "novel_assistant"


def _login(client, username: str = "alice", password: str = "password123") -> str:
    register(client, username, password)
    return login(client, username, password).json()["access_token"]


# ---------- 1. 长时间流式输出期间刷新状态时间 ----------


def test_stream_delta_refreshes_running_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    folder = tmp_path / "novel"
    folder.mkdir()
    registry = {
        "main": {"id": "main", "name": "主智能体", "role": "", "prompt": "", "graph_file": "graphs/main.py"},
        "agents": [{"id": "outline", "name": "大纲", "role": "", "prompt": "", "graph_file": "graphs/outline.py"}],
    }
    (folder / "登记表.json").write_text(json.dumps(registry, ensure_ascii=False), encoding="utf-8")

    calls: list[dict] = []
    real_save = orchestrator.save_status

    def spy(folder_arg, agent_id, **kwargs):
        calls.append(kwargs)
        return real_save(folder_arg, agent_id, **kwargs)

    monkeypatch.setattr(orchestrator, "save_status", spy)
    monkeypatch.setattr(orchestrator, "STATUS_TOUCH_INTERVAL_SECONDS", 0)

    def fake_run_sub_agent(**kwargs):
        kwargs["on_progress"]("正在写大纲")
        kwargs["on_delta"]("第一段")
        kwargs["on_delta"]("第二段")
        return {"agent_id": "outline", "reply": "第一段第二段", "invoked_agents": ["outline"]}

    monkeypatch.setattr(orchestrator, "run_sub_agent", fake_run_sub_agent)
    result = orchestrator.execute_chat_turn(
        folder=folder,
        agent_id="outline",
        message="你好",
        turn_id="turn-1",
        db=None,
        fernet=None,
        user_id="u1",
    )
    assert result["reply"] == "第一段第二段"
    running = [item for item in calls if item.get("status") == "running"]
    # on_progress 一次 + 两次 on_delta 各刷新一次，进度文字保持为最新的进度
    assert len([item for item in running if item.get("progress") == "正在写大纲"]) >= 3
    assert calls[-1]["status"] == "done"


def test_status_touch_interval_is_reasonable():
    assert 5 <= orchestrator.STATUS_TOUCH_INTERVAL_SECONDS <= 120


# ---------- 2. 自定义接口地址协议校验 ----------


def test_base_url_requires_http_or_https():
    assert resolve_base_url("custom", "https://example.com/v1/") == "https://example.com/v1"
    assert resolve_base_url("custom", "http://127.0.0.1:8000/v1") == "http://127.0.0.1:8000/v1"
    for bad in ["example.com/v1", "ftp://example.com/v1", "file:///etc/passwd", "https://", "https://exa mple.com"]:
        with pytest.raises(ValueError):
            resolve_base_url("custom", bad)
    with pytest.raises(ValueError):
        resolve_base_url("deepseek", "javascript:alert(1)")


def test_invalid_base_url_returns_400(client):
    token = _login(client)
    response = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={"provider": "custom", "api_key": "sk-test", "base_url": "ftp://example.com/v1", "model": "m"},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_base_url"
    assert "http" in detail["message"]


# ---------- 3. 用户名去空白后校验长度；密码按字节限制 ----------


def test_register_username_stripped_and_length_checked(client):
    short = client.post("/api/auth/register", json={"username": "  a  ", "password": "password123"})
    assert short.status_code == 422
    ok = client.post("/api/auth/register", json={"username": "  bob  ", "password": "password123"})
    assert ok.status_code == 201
    assert ok.json()["username"] == "bob"


def test_password_over_bcrypt_limit_is_rejected_not_500(client):
    long_cn = "密" * 25  # 75 字节，超过 bcrypt 的 72 字节限制
    response = client.post("/api/auth/register", json={"username": "alice", "password": long_cn})
    assert response.status_code == 422

    ok = client.post("/api/auth/register", json={"username": "alice", "password": "中文密码12345678"})
    assert ok.status_code == 201


def test_change_password_rejects_overlong_password(client):
    token = _login(client)
    response = client.post(
        "/api/auth/change-password",
        headers=auth_header(token),
        json={"current_password": "password123", "new_password": "密" * 25},
    )
    assert response.status_code == 422


# ---------- 4. 调用模型期间不占用数据库连接 ----------


def test_complete_for_user_releases_db_transaction(monkeypatch: pytest.MonkeyPatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    fernet = derive_fernet("unit-test-secret")

    with Session() as setup:
        setup.add(User(id="u1", username="alice", password_hash="$2b$12$" + "x" * 53))
        setup.add(
            LlmSettings(
                user_id="u1",
                provider="custom",
                base_url="https://example.com/v1",
                model="test-model",
                api_key_encrypted=encrypt_text(fernet, "sk-test"),
                api_key_suffix="test",
            )
        )
        setup.commit()

    session = Session()
    in_transaction_during_call: list[bool] = []

    def fake_stream(base_url, api_key, model, messages, **kwargs):
        in_transaction_during_call.append(session.in_transaction())
        yield "你好"
        yield "世界"

    monkeypatch.setattr(llm_client, "chat_complete_stream", fake_stream)
    pieces: list[str] = []
    reply = llm_client.complete_for_user(
        session,
        fernet,
        "u1",
        [{"role": "user", "content": "hi"}],
        on_delta=pieces.append,
    )
    assert reply == "你好世界"
    assert pieces == ["你好", "世界"]
    assert in_transaction_during_call == [False]
    assert not session.in_transaction()
    session.close()


# ---------- 5. 其他细节 ----------


def test_chapter_settings_write_is_atomic():
    source = (SOURCE / "chapters.py").read_text(encoding="utf-8")
    start = source.index("def save_chapter_settings")
    end = source.index("def _chapter_item", start)
    body = source[start:end]
    assert "atomic_write_text(path" in body
    assert "path.write_text" not in body


def test_delete_novel_removes_marker_when_rmtree_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from novel_assistant import workspace

    folder = tmp_path / "novels" / "book-1"
    folder.mkdir(parents=True)

    def boom(path):
        raise OSError("disk busy")

    monkeypatch.setattr(workspace.shutil, "rmtree", boom)
    with pytest.raises(OSError):
        workspace.delete_novel_workspace(folder)
    assert not workspace.novel_was_deleted(folder)


def test_rate_limiter_prunes_expired_keys():
    now = [0.0]
    limiter = LoginRateLimiter(max_failures=5, window_seconds=60, clock=lambda: now[0])
    for index in range(PRUNE_THRESHOLD):
        limiter.record_failure(f"k{index}")
    assert len(limiter._failures) == PRUNE_THRESHOLD
    now[0] = 61.0
    limiter.record_failure("new-key")
    assert list(limiter._failures) == ["new-key"]


def test_frontend_polish_assertions():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert 'showToast("模型设置已保存")' in script
    assert "function closeExistingModal" in script
    assert script.count("mask._close = ") >= 3
    select_body = script[script.index("async function selectNovel") : script.index("async function renderShell")]
    assert "return false;" in select_body
    assert "return true;" in select_body
    assert "if (!(await selectNovel(novel.id, state.agentId, false))) return;" in script
    assert "function renderLoadError" in script
    assert "登录已过期，请重新登录" in script
    assert "new TextEncoder().encode(password).length > 72" in script
    assert "new TextEncoder().encode(newPassword).length > 72" in script
    assert "接口地址需以 http:// 或 https:// 开头" in script
    assert 'if (!body.querySelector("#model").value)' in script
    assert "current !== pending" in script
    assert "state.providers = [];" in script
