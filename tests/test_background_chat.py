import threading
import time
from pathlib import Path

import pytest

from tests.conftest import auth_header, login, register, wait_for_chat
from tests.fake_llm_server import STATE, FakeLlmServer


@pytest.fixture()
def fake_llm():
    server = FakeLlmServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _setup_user(client, fake_llm, username: str = "alice") -> str:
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


def _create_novel(client, token: str):
    response = client.post("/api/novels", json={"title": "后台生成"}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _block_model(monkeypatch, predicate):
    from novel_assistant import orchestrator

    original = orchestrator.complete_for_user
    gate = threading.Event()
    release = threading.Event()

    def blocked(db, fernet, user_id, messages, **kwargs):
        joined = "\n".join(str(item.get("content") or "") for item in messages if isinstance(item, dict))
        system = "\n".join(str(item.get("content") or "") for item in messages if isinstance(item, dict) and item.get("role") == "system")
        if predicate(joined, system):
            gate.set()
            assert release.wait(timeout=15)
        return original(db, fernet, user_id, messages, **kwargs)

    monkeypatch.setattr(orchestrator, "complete_for_user", blocked)
    return gate, release


def _post(client, token, novel_id, agent_id, message):
    return client.post(
        f"/api/novels/{novel_id}/chat",
        headers=auth_header(token),
        json={"agent_id": agent_id, "message": message},
    )


def _history(client, token, novel_id, agent_id):
    response = client.get(f"/api/novels/{novel_id}/chat/{agent_id}", headers=auth_header(token))
    assert response.status_code == 200
    return response.json()


def test_post_returns_before_generation_finishes_and_polling_sees_progress(client, fake_llm, monkeypatch):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    gate, release = _block_model(monkeypatch, lambda text, system: "请汇总各子智能体的结果" in text)
    try:
        started = time.perf_counter()
        response = _post(client, token, novel["id"], "main", "设计主角并写出第一章")
        elapsed = time.perf_counter() - started
        assert response.status_code == 202
        payload = response.json()
        assert payload["accepted"] is True
        assert payload["status"] == "running"
        assert payload["turn_id"]
        assert elapsed < 3
        assert gate.wait(timeout=10)
        during = _history(client, token, novel["id"], "main")
        assert during["status"] == "running"
        assert during["messages"][0]["role"] == "user"
        assert during["messages"][0]["content"] == "设计主角并写出第一章"
        names = [item.get("agent_name") for item in during["messages"] if item.get("kind") == "subagent"]
        assert names == ["人物设定", "分章节写作"]
        assert not any(item.get("kind") == "final" for item in during["messages"])
        assert during["progress"]
    finally:
        release.set()
    done = wait_for_chat(client, token, novel["id"], "main")
    assert done["status"] == "done"
    assert done["messages"][-1].get("kind") == "final"
    assert [item.get("agent_name") for item in done["messages"] if item.get("kind") == "subagent"] == ["人物设定", "分章节写作"]


def test_called_subagent_records_delegated_message_and_reply(client, fake_llm, monkeypatch):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    gate, release = _block_model(monkeypatch, lambda text, system: "你是「人物设定」" in system)
    try:
        response = _post(client, token, novel["id"], "main", "设计主角并写出第一章")
        assert response.status_code == 202
        assert gate.wait(timeout=10)
        during = _history(client, token, novel["id"], "characters")
        assert during["status"] == "running"
        assert "主智能体" in during["progress"]
        assert len(during["messages"]) == 1
        assert during["messages"][0]["role"] == "user"
        assert during["messages"][0]["kind"] == "delegated"
        assert during["messages"][0]["content"] == "设计主角并写出第一章"
        later = _history(client, token, novel["id"], "chapters")
        assert later["messages"] == []
    finally:
        release.set()
    assert wait_for_chat(client, token, novel["id"], "main")["status"] == "done"

    characters = _history(client, token, novel["id"], "characters")
    assert characters["status"] == "done"
    assert [item["role"] for item in characters["messages"]] == ["user", "assistant"]
    assert characters["messages"][0]["kind"] == "delegated"
    assert characters["messages"][0]["content"] == "设计主角并写出第一章"
    assert characters["messages"][1]["role"] == "assistant"
    assert "林夏" in characters["messages"][1]["content"] or "人物设定" in characters["messages"][1]["content"]

    chapters = _history(client, token, novel["id"], "chapters")
    assert [item["role"] for item in chapters["messages"]] == ["user", "assistant"]
    assert chapters["messages"][0]["kind"] == "delegated"
    assert chapters["messages"][1]["role"] == "assistant"


def test_direct_subagent_chat_still_works_and_is_not_marked_delegated(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    response = _post(client, token, novel["id"], "characters", "请设计主角")
    assert response.status_code == 202
    assert response.json()["accepted"] is True
    done = wait_for_chat(client, token, novel["id"], "characters")
    assert done["status"] == "done"
    assert [item["role"] for item in done["messages"]] == ["user", "assistant"]
    assert done["messages"][0].get("kind") != "delegated"
    assert done["messages"][0]["content"] == "请设计主角"
    assert done["messages"][1].get("kind") == "final"

    assert _post(client, token, novel["id"], "main", "帮我写一个大纲").status_code == 202
    assert wait_for_chat(client, token, novel["id"], "main")["status"] == "done"
    after = _history(client, token, novel["id"], "characters")
    assert after["messages"][:2] == done["messages"]


def test_duplicate_submit_while_running_is_rejected(client, fake_llm, monkeypatch):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    gate, release = _block_model(monkeypatch, lambda text, system: "你是「人物设定」" in system)
    try:
        first = _post(client, token, novel["id"], "characters", "请设计主角")
        assert first.status_code == 202
        assert gate.wait(timeout=10)
        second = _post(client, token, novel["id"], "characters", "请设计主角")
        assert second.status_code == 409
        assert "正在生成" in str(second.json()["detail"])
        delegated = _post(client, token, novel["id"], "main", "帮我写一个大纲")
        assert delegated.status_code == 202
    finally:
        release.set()
    assert wait_for_chat(client, token, novel["id"], "characters")["status"] == "done"
    assert wait_for_chat(client, token, novel["id"], "main")["status"] == "done"
    messages = _history(client, token, novel["id"], "characters")["messages"]
    user_messages = [item for item in messages if item["role"] == "user"]
    assert len(user_messages) == 1
    assert user_messages[0]["content"] == "请设计主角"


def test_frontend_keeps_polling_after_send_is_accepted():
    root = Path(__file__).resolve().parents[1]
    script = (root / "src" / "novel_assistant" / "web" / "app.js").read_text(encoding="utf-8")
    assert "watchCurrentChat" in script
    assert "主智能体转交的用户原话" in script
    assert "409" in script
    send = script[script.index("async function sendChat()"):]
    send = send[: send.index("async function renderFiles")]
    assert "delete state.pendingChats[key];\n    stopPollingIfIdle();\n    if (state.novel && state.novel.id === novelId && state.agentId === agentId && state.view === \"chat\") {\n      await renderShell();" not in send.split("} catch (err)")[0]
