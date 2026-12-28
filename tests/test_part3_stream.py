import asyncio
import json
import threading
from pathlib import Path

import pytest

from novel_assistant.llm_client import LlmError, chat_complete_stream
from novel_assistant.stream_bus import StreamBroker
from novel_assistant.stream_parse import JsonReplyStreamExtractor
from tests.conftest import auth_header, login, register, wait_for_chat
from tests.fake_llm_server import STATE, FakeLlmServer, _fake_reply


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


def _create_novel(client, token: str, title: str = "流式测试"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _post(client, token, novel_id, agent_id, message):
    return client.post(
        f"/api/novels/{novel_id}/chat",
        headers=auth_header(token),
        json={"agent_id": agent_id, "message": message},
    )


def _block_model(monkeypatch, predicate):
    """拦住指定的一次模型调用，方便在生成中途观察流式事件。"""
    from novel_assistant import orchestrator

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


def _read_sse(client, url, headers, on_open=None):
    events = []
    with client.stream("GET", url, headers=headers) as stream:
        assert stream.status_code == 200
        if on_open is not None:
            on_open(stream)
        for line in stream.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            events.append(event)
            if event.get("type") in {"done", "error", "idle"}:
                break
    return events


# ---------- 模型流式调用 ----------


def test_chat_complete_stream_yields_multiple_deltas(fake_llm):
    STATE.stream_chunk_size = 4
    messages = [{"role": "user", "content": "你好"}]
    expected = _fake_reply(messages)
    pieces = list(chat_complete_stream(fake_llm.base_url, STATE.valid_key, "fake-chat", messages))
    assert len(pieces) > 1
    assert "".join(pieces) == expected
    assert STATE.stream_requests == 1


def test_chat_complete_stream_falls_back_when_provider_returns_plain_json(fake_llm):
    STATE.ignore_stream = True
    messages = [{"role": "user", "content": "你好"}]
    expected = _fake_reply(messages)
    pieces = list(chat_complete_stream(fake_llm.base_url, STATE.valid_key, "fake-chat", messages))
    assert pieces == [expected]
    assert STATE.stream_requests == 0


def test_chat_complete_stream_reports_invalid_key(fake_llm):
    with pytest.raises(LlmError) as error:
        list(chat_complete_stream(fake_llm.base_url, "sk-wrong", "fake-chat", [{"role": "user", "content": "你好"}]))
    assert error.value.code == "invalid_key"


# ---------- 子智能体 reply 字段增量提取 ----------


def test_reply_extractor_streams_text_with_escapes_and_unicode():
    payload = {"reply": '第一行\n"引号"和\\反斜杠，以及中文字😀', "writes": []}
    raw = json.dumps(payload, ensure_ascii=True)
    extractor = JsonReplyStreamExtractor()
    pieces = []
    for start in range(0, len(raw), 3):
        pieces.append(extractor.feed(raw[start : start + 3]))
    assert "".join(pieces) == payload["reply"]
    assert extractor.state == "done"


def test_reply_extractor_handles_code_fence_and_raw_text():
    payload = {"reply": "大纲已写好。", "writes": []}
    fenced = "```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"
    extractor = JsonReplyStreamExtractor()
    pieces = [extractor.feed(fenced[i : i + 4]) for i in range(0, len(fenced), 4)]
    assert "".join(pieces) == "大纲已写好。"

    plain = "这是普通文本回复，不是 JSON 格式的内容，用来测试退化显示，应当边生成边逐字显示出来。"
    assert len(plain) > 40
    extractor2 = JsonReplyStreamExtractor()
    pieces2 = [extractor2.feed(plain[i : i + 5]) for i in range(0, len(plain), 5)]
    assert "".join(pieces2) == plain


# ---------- 事件广播 ----------


def test_stream_broker_snapshot_partial_and_cleanup():
    broker = StreamBroker()
    broker.open("k", "turn-1")
    assert broker.active("k")

    async def scenario():
        snapshot, queue = broker.subscribe("k")
        assert snapshot == {"type": "snapshot", "turn_id": "turn-1", "progress": "正在生成…", "partial": ""}
        broker.publish("k", {"type": "delta", "text": "你好"})
        broker.publish("k", {"type": "progress", "text": "正在汇总回复"})
        first = await asyncio.wait_for(queue.get(), timeout=2)
        second = await asyncio.wait_for(queue.get(), timeout=2)
        assert first["text"] == "你好"
        assert second["text"] == "正在汇总回复"

        snapshot2, queue2 = broker.subscribe("k")
        assert snapshot2["partial"] == "你好"
        assert snapshot2["progress"] == "正在汇总回复"

        broker.publish("k", {"type": "done", "turn_id": "turn-1"})
        done_first = await asyncio.wait_for(queue.get(), timeout=2)
        done_second = await asyncio.wait_for(queue2.get(), timeout=2)
        assert done_first["type"] == "done" and done_second["type"] == "done"
        assert not broker.active("k")
        late, late_queue = broker.subscribe("k")
        assert late is None and late_queue is None
        broker.unsubscribe("k", queue)
        broker.unsubscribe("k", queue2)

    asyncio.run(scenario())


# ---------- SSE 接口 ----------


def test_sse_endpoint_streams_progress_deltas_and_done(client, fake_llm, monkeypatch):
    STATE.stream_chunk_size = 6
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    gate, release = _block_model(monkeypatch, lambda text, system: "请汇总各子智能体的结果" in text)
    url = f"/api/novels/{novel['id']}/chat/main/stream"
    try:
        response = _post(client, token, novel["id"], "main", "帮我写一个大纲")
        assert response.status_code == 202
        assert gate.wait(timeout=10)

        def release_on_open(stream):
            assert "text/event-stream" in stream.headers["content-type"]
            assert stream.headers.get("x-accel-buffering") == "no"
            release.set()

        events = _read_sse(client, url, auth_header(token), on_open=release_on_open)
    finally:
        release.set()

    types = [event["type"] for event in events]
    assert types[0] == "snapshot"
    # 订阅时已经在「正在汇总回复」阶段，快照里带着最新进度
    assert events[0]["progress"] == "正在汇总回复"
    assert "delta" in types
    assert types[-1] == "done"
    assert types.count("delta") > 1
    text = "".join(event["text"] for event in events if event["type"] == "delta")
    assert text == "已按你的要求完成调度，相关共享文件已经更新。"
    assert events[-1]["reply"] == text

    done = wait_for_chat(client, token, novel["id"], "main")
    assert done["status"] == "done"
    assert done["messages"][-1]["content"] == text
    assert done["messages"][-1]["kind"] == "final"


def test_sse_endpoint_streams_subagent_intermediate_reply(client, fake_llm, monkeypatch):
    STATE.stream_chunk_size = 4
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    gate, release = _block_model(monkeypatch, lambda text, system: "你是「大纲」" in system)
    url = f"/api/novels/{novel['id']}/chat/main/stream"
    try:
        assert _post(client, token, novel["id"], "main", "帮我写一个大纲").status_code == 202
        assert gate.wait(timeout=10)
        events = _read_sse(client, url, auth_header(token), on_open=lambda _s: release.set())
    finally:
        release.set()
    types = [event["type"] for event in events]
    assert types[0] == "snapshot"
    assert "大纲" in events[0]["progress"]
    subagents = [event for event in events if event["type"] == "subagent"]
    assert len(subagents) == 1
    assert subagents[0]["agent_name"] == "大纲"
    assert "大纲已写好" in subagents[0]["content"]
    assert "progress" in types
    assert types[-1] == "done"


def test_direct_subagent_stream_shows_reply_without_json_syntax(client, fake_llm, monkeypatch):
    STATE.stream_chunk_size = 5
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    gate, release = _block_model(monkeypatch, lambda text, system: "你是「人物设定」" in system)
    url = f"/api/novels/{novel['id']}/chat/characters/stream"
    try:
        assert _post(client, token, novel["id"], "characters", "请设计主角").status_code == 202
        assert gate.wait(timeout=10)
        events = _read_sse(client, url, auth_header(token), on_open=lambda _s: release.set())
    finally:
        release.set()
    text = "".join(event["text"] for event in events if event["type"] == "delta")
    assert text == "人物设定已更新，主角是林夏。"
    assert "{" not in text and "writes" not in text
    assert events[-1]["type"] == "done"
    done = wait_for_chat(client, token, novel["id"], "characters")
    assert done["status"] == "done"
    assert done["messages"][-1]["content"] == text


def test_sse_endpoint_returns_idle_when_nothing_is_running(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    events = _read_sse(client, f"/api/novels/{novel['id']}/chat/main/stream", auth_header(token))
    assert events == [{"type": "idle"}]


def test_sse_endpoint_requires_login_and_ownership(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    url = f"/api/novels/{novel['id']}/chat/main/stream"
    assert client.get(url).status_code == 401

    register(client, "bob")
    bob_token = login(client, "bob").json()["access_token"]
    assert client.get(url, headers=auth_header(bob_token)).status_code == 404


def test_streamed_turn_error_event_and_status(client, fake_llm, monkeypatch):
    from novel_assistant import orchestrator

    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    original = orchestrator.complete_for_user
    gate = threading.Event()
    release = threading.Event()

    def failing(db, fernet, user_id, messages, **kwargs):
        joined = "\n".join(str(item.get("content") or "") for item in messages if isinstance(item, dict))
        if "请汇总各子智能体的结果" in joined:
            gate.set()
            assert release.wait(timeout=15)
            raise LlmError("provider_error", "服务商暂时不可用，请稍后重试")
        return original(db, fernet, user_id, messages, **kwargs)

    monkeypatch.setattr(orchestrator, "complete_for_user", failing)
    try:
        assert _post(client, token, novel["id"], "main", "帮我写一个大纲").status_code == 202
        assert gate.wait(timeout=10)
        events = _read_sse(
            client,
            f"/api/novels/{novel['id']}/chat/main/stream",
            auth_header(token),
            on_open=lambda _s: release.set(),
        )
    finally:
        release.set()
    assert events[-1]["type"] == "error"
    assert "服务商暂时不可用" in events[-1]["message"]
    done = wait_for_chat(client, token, novel["id"], "main")
    assert done["status"] == "error"
    assert "服务商暂时不可用" in done["error"]


# ---------- 前端冒烟检查 ----------


def test_frontend_uses_sse_streaming_with_polling_fallback(client):
    script = client.get("/app.js").text
    assert "/stream" in script
    assert "text/event-stream" in script
    assert "getReader" in script
    assert "TextDecoder" in script
    assert "openChatStream" in script
    assert "handleStreamEvent" in script
    assert "streamText" in script
    assert "AbortController" in script
    assert "pollPendingChats" in script
    css = client.get("/app.css").text
    assert "streaming" in css
    assert "stream-blink" in css
    worker = client.get("/sw.js").text
    assert "novel-assistant-v20" in worker
