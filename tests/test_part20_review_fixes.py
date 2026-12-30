import json
import threading
import time
from pathlib import Path

import pytest

from novel_assistant import conversations, orchestrator
from novel_assistant.stream_bus import stream_key
from tests.conftest import auth_header, login, register, wait_for_chat
from tests.fake_llm_server import STATE, FakeLlmServer

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


@pytest.fixture()
def fake_llm():
    STATE.reset_stream()
    server = FakeLlmServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()
        STATE.reset_stream()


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


def _create_novel(client, token: str, title: str = "巡检测试") -> dict:
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _me(client, token: str) -> dict:
    return client.get("/api/auth/me", headers=auth_header(token)).json()


def _block_model(monkeypatch, predicate):
    original = orchestrator.complete_for_user
    gate = threading.Event()
    release = threading.Event()

    def blocked(db, fernet, user_id, messages, **kwargs):
        joined = "\n".join(str(item.get("content") or "") for item in messages if isinstance(item, dict))
        system = "\n".join(
            str(item.get("content") or "")
            for item in messages
            if isinstance(item, dict) and item.get("role") == "system"
        )
        if predicate(joined, system):
            gate.set()
            assert release.wait(timeout=15)
        return original(db, fernet, user_id, messages, **kwargs)

    monkeypatch.setattr(orchestrator, "complete_for_user", blocked)
    return gate, release


# ---------- 1. 停止接口不覆盖已经结束的状态 ----------


def test_stop_does_not_overwrite_finished_status(client, data_dir: Path, monkeypatch: pytest.MonkeyPatch):
    from novel_assistant.routers import novels as novels_router

    token = _login(client)
    novel = _create_novel(client, token)
    me = _me(client, token)
    folder = data_dir / "users" / me["id"] / "novels" / novel["id"]
    conversations.begin_turn(folder, "main", "turn-1", user_message="帮我写", progress="正在生成…")

    def finish_during_stop(turn_id: str) -> bool:
        # 模拟生成线程在「标成正在停止」之后、设置取消开关之前刚好写完结果。
        assert turn_id == "turn-1"
        conversations.save_status(folder, "main", status="cancelled", progress="", turn_id="turn-1")
        return True

    monkeypatch.setattr(novels_router, "request_turn_stop", finish_during_stop)
    response = client.post(
        f"/api/novels/{novel['id']}/chat/main/stop",
        headers=auth_header(token),
        json={"turn_id": "turn-1"},
    )
    assert response.status_code == 200
    # 已经写好的 cancelled 不能被停止请求改回 running，否则页面会一直转圈。
    status = conversations.load_status(folder, "main")
    assert status["status"] == "cancelled"
    assert status["progress"] == ""

    # 再次停止得到 409，也不会把状态改坏。
    again = client.post(
        f"/api/novels/{novel['id']}/chat/main/stop",
        headers=auth_header(token),
        json={"turn_id": "turn-1"},
    )
    assert again.status_code == 409
    assert conversations.load_status(folder, "main")["status"] == "cancelled"


def test_mark_turn_stopping_requires_running_turn(data_dir: Path):
    folder = data_dir / "users" / "u1" / "novels" / "n1"
    folder.mkdir(parents=True)
    conversations.save_status(folder, "main", status="done", progress="", turn_id="t1")
    assert conversations.mark_turn_stopping(folder, "main", turn_id="t1") is None
    assert conversations.load_status(folder, "main")["status"] == "done"


# ---------- 2. 取消事件后 SSE 流立即结束 ----------


def test_sse_stream_closes_after_cancelled_event(client, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    me = _me(client, token)
    folder = data_dir / "users" / me["id"] / "novels" / novel["id"]
    broker = client.app.state.stream_broker
    key = stream_key(folder, "main")
    broker.open(key, "turn-cancel")

    events: list[dict] = []
    errors: list[BaseException] = []

    def read_stream():
        try:
            with client.stream(
                "GET",
                f"/api/novels/{novel['id']}/chat/main/stream",
                headers=auth_header(token),
            ) as stream:
                assert stream.status_code == 200
                for line in stream.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    event = json.loads(line[5:].strip())
                    events.append(event)
                    # 不在这里主动 break：要验证服务端在 cancelled 后自己关闭连接。
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def publish_cancelled():
        deadline = time.time() + 5
        while time.time() < deadline and not events:
            time.sleep(0.02)
        broker.publish(key, {"type": "cancelled", "turn_id": "turn-cancel", "agent_id": "main"})

    reader = threading.Thread(target=read_stream, daemon=True)
    reader.start()
    threading.Thread(target=publish_cancelled, daemon=True).start()
    reader.join(timeout=5)
    assert not reader.is_alive(), "收到 cancelled 事件后 SSE 连接没有结束"
    assert not errors
    assert [event["type"] for event in events] == ["snapshot", "cancelled"]


# ---------- 3. 委托子智能体长生成期间刷新状态心跳 ----------


def test_delegated_generation_touches_status_heartbeat(
    client, fake_llm, data_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(orchestrator, "STATUS_TOUCH_INTERVAL_SECONDS", 0.05)
    token = _setup_llm_user(client, fake_llm)
    novel = _create_novel(client, token)
    me = _me(client, token)
    folder = data_dir / "users" / me["id"] / "novels" / novel["id"]
    gate, release = _block_model(monkeypatch, lambda text, system: "你是「大纲」" in system)
    try:
        started = client.post(
            f"/api/novels/{novel['id']}/chat",
            headers=auth_header(token),
            json={"agent_id": "main", "message": "帮我写一个大纲"},
        )
        assert started.status_code == 202
        assert gate.wait(timeout=10)

        main_status_file = conversations.status_path(folder, "main")
        child_status_file = conversations.status_path(folder, "outline")
        before = (main_status_file.stat().st_mtime_ns, child_status_file.stat().st_mtime_ns)
        deadline = time.monotonic() + 3
        changed = False
        while time.monotonic() < deadline:
            time.sleep(0.05)
            now = (main_status_file.stat().st_mtime_ns, child_status_file.stat().st_mtime_ns)
            if now[0] != before[0] and now[1] != before[1]:
                changed = True
                break
        assert changed, "委托子智能体生成期间主对话与子智能体的状态文件都没有被心跳刷新"
        assert conversations.load_status(folder, "main")["status"] == "running"
        child = conversations.load_status(folder, "outline")
        assert child["status"] == "running"
        assert child["progress"] == orchestrator.DELEGATED_PROGRESS
    finally:
        release.set()

    done = wait_for_chat(client, token, novel["id"], "main")
    assert done["status"] == "done"


# ---------- 4. 设置页保留已保存的模型并转义模型名 ----------


def test_settings_model_dropdown_keeps_saved_model_and_escapes_names():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    start = script.index("const fillModels =")
    end = script.index("const syncCustom =", start)
    block = script[start:end]
    assert "includeCurrent" in block
    assert "list.unshift(current.model)" in block
    assert 'value="${escapeHtml(name)}"' in block
    assert ">${escapeHtml(name)}</option>" in block
    assert "syncCustom(true)" in script
    assert "${escapeHtml(current.api_key_masked" in script
