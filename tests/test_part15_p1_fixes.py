"""第十五部分：三条 P1 修复的回归测试。

- P1-1：大纲 / 世界观 / 人物设定被整文件覆盖后仍能查到并恢复历史版本。
- P1-2：主智能体委派子智能体时不再走非流式一次性调用（受 90 秒总超时限制）。
- P1-3：注入上下文的章节按章号从新到旧排列，最新章节不会被最先裁掉。
"""

import json
from pathlib import Path

import pytest

from novel_assistant import llm_client, orchestrator
from novel_assistant.workspace import bootstrap_novel
from tests.conftest import auth_header, login, register, wait_for_chat
from tests.fake_llm_server import STATE, FakeLlmServer, _fake_reply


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


def _create_novel(client, token: str, title: str = "P1 修复") -> dict:
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _put_file(client, token: str, novel_id: str, path: str, content: str) -> None:
    response = client.put(
        f"/api/novels/{novel_id}/files/{path}",
        headers=auth_header(token),
        json={"content": content, "actor": "测试", "summary": f"写入 {path}"},
    )
    assert response.status_code == 200


def _file_content(client, token: str, novel_id: str, path: str) -> str:
    response = client.get(f"/api/novels/{novel_id}/files/{path}", headers=auth_header(token))
    assert response.status_code == 200
    return response.json()["content"]


def _versions(client, token: str, novel_id: str, path: str) -> list[dict]:
    response = client.get(
        f"/api/novels/{novel_id}/files/history",
        headers=auth_header(token),
        params={"path": path},
    )
    assert response.status_code == 200
    return response.json()["versions"]


def _version_content(client, token: str, novel_id: str, path: str, version_id: str) -> str:
    response = client.get(
        f"/api/novels/{novel_id}/files/history/{version_id}",
        headers=auth_header(token),
        params={"path": path},
    )
    assert response.status_code == 200
    return response.json()["content"]


# ---------- P1-1：核心设定文件的历史版本 ----------


def test_outline_overwrite_keeps_history_and_can_restore(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    novel_id = novel["id"]

    _put_file(client, token, novel_id, "大纲.md", "# 大纲\n\n第一版：林夏出海。\n")
    _put_file(client, token, novel_id, "大纲.md", "# 大纲\n\n第二版：林夏改去雪山。\n")
    assert "第二版" in _file_content(client, token, novel_id, "大纲.md")

    versions = _versions(client, token, novel_id, "大纲.md")
    assert len(versions) == 2
    # 新的在前：第 1 版是「第一版」，第 2 版是初始化时的默认内容。
    assert "第一版" in _version_content(client, token, novel_id, "大纲.md", versions[0]["id"])
    assert "尚未撰写" in _version_content(client, token, novel_id, "大纲.md", versions[1]["id"])

    restored = client.post(
        f"/api/novels/{novel_id}/files/history/{versions[0]['id']}/restore",
        headers=auth_header(token),
        json={"path": "大纲.md"},
    )
    assert restored.status_code == 200
    assert "第一版" in restored.json()["content"]
    assert "第一版" in _file_content(client, token, novel_id, "大纲.md")
    # 恢复前的「第二版」也进了历史，恢复本身可以再撤回。
    assert len(_versions(client, token, novel_id, "大纲.md")) == 3

    changelog = _file_content(client, token, novel_id, "改动记录.md")
    assert "把 大纲.md 恢复到" in changelog


def test_history_rejects_files_without_versions(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    novel_id = novel["id"]
    for path in ("改动记录.md", "登记表.json", "章节/目录.md", "../evil.md"):
        response = client.get(
            f"/api/novels/{novel_id}/files/history",
            headers=auth_header(token),
            params={"path": path},
        )
        assert response.status_code == 400, path


def test_agent_overwrite_of_settings_keeps_history(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    novel_id = novel["id"]

    response = client.post(
        f"/api/novels/{novel_id}/chat",
        headers=auth_header(token),
        json={"agent_id": "outline", "message": "帮我写大纲"},
    )
    assert response.status_code == 202
    history = wait_for_chat(client, token, novel_id, "outline")
    assert history["status"] == "done"
    assert "林夏踏上星河旅途" in _file_content(client, token, novel_id, "大纲.md")

    versions = _versions(client, token, novel_id, "大纲.md")
    assert len(versions) == 1
    # 智能体覆盖掉的是初始化时写入的默认内容，现在可以从历史里找回。
    assert "尚未撰写" in _version_content(client, token, novel_id, "大纲.md", versions[0]["id"])


# ---------- P1-3：章节注入顺序 ----------


def _chapter_context(tmp_path: Path, chapter_chars: int = 0, max_chars: int | None = None) -> str:
    folder = bootstrap_novel(tmp_path, "u1", "n1", "长书")
    body = "文" * chapter_chars
    for index in range(1, 13):
        (folder / "章节" / f"第{index}章.md").write_text(
            f"# 第{index}章\n{body}\n", encoding="utf-8"
        )
    if max_chars is None:
        return orchestrator._shared_context(folder, "主智能体")
    return orchestrator._shared_context(folder, "主智能体", max_chars=max_chars)


def test_shared_context_injects_newest_chapters_first(tmp_path: Path):
    context = _chapter_context(tmp_path)
    positions = {
        number: context.index(f"【章节/第{number}章.md】") for number in (1, 9, 10, 11, 12)
    }
    # 新的在前：12 -> 11 -> 10 -> 9 -> … -> 1，不能把第 10 章以后排到最后。
    assert positions[12] < positions[11] < positions[10] < positions[9]
    assert positions[9] < positions[1]


def test_shared_context_drops_oldest_chapters_first(tmp_path: Path):
    context = _chapter_context(tmp_path, chapter_chars=3000, max_chars=9000)
    assert "【篇幅所限未附上的章节】" in context
    assert "【章节/第12章.md】" in context
    assert "【章节/第1章.md】" not in context
    omitted = context.split("【篇幅所限未附上的章节】", 1)[1]
    assert "第1章.md" in omitted
    assert "第12章.md" not in omitted


# ---------- P1-2：委派调用不再受总超时限制 ----------


def test_delegated_sub_agent_call_uses_streaming(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    registry = orchestrator.load_registry(folder)
    agent = next(item for item in registry["agents"] if item["id"] == "outline")
    captured: dict = {}

    def fake_complete(db, fernet, user_id, messages, **kwargs):
        captured["on_delta"] = kwargs.get("on_delta")
        return json.dumps({"reply": "大纲已写好", "writes": []}, ensure_ascii=False)

    monkeypatch.setattr(orchestrator, "complete_for_user", fake_complete)
    result = orchestrator.run_sub_agent(
        folder=folder,
        agent=agent,
        message="帮我写大纲",
        db=None,
        fernet=None,
        user_id="u1",
    )
    assert callable(captured["on_delta"])
    assert result["reply"] == "大纲已写好"


def test_delegated_chat_never_uses_non_streaming_completion(client, fake_llm, monkeypatch):
    """主智能体委派子智能体时，子智能体那一轮必须走流式请求。"""
    real_chat_complete = llm_client.chat_complete

    def guard(base_url, api_key, model, messages, **kwargs):
        system = str(messages[0].get("content") or "")
        if system.startswith("你是「"):
            raise AssertionError("委派子智能体不应再走非流式一次性调用")
        return real_chat_complete(base_url, api_key, model, messages, **kwargs)

    monkeypatch.setattr(llm_client, "chat_complete", guard)
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    response = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "main", "message": "帮我写大纲"},
    )
    assert response.status_code == 202
    history = wait_for_chat(client, token, novel["id"], "main")
    assert history["status"] == "done"
    assert "林夏踏上星河旅途" in _file_content(client, token, novel["id"], "大纲.md")


def test_streaming_tolerates_generation_longer_than_timeout(fake_llm, monkeypatch):
    """流式只在两段之间计时：整段生成的时长超过 TIMEOUT 也不会失败。"""
    STATE.stream_chunk_size = 4
    STATE.stream_delay = 0.15
    monkeypatch.setattr(llm_client, "TIMEOUT", 0.5)
    messages = [{"role": "user", "content": "写大纲"}]
    expected = _fake_reply(messages)
    pieces = list(
        llm_client.chat_complete_stream(fake_llm.base_url, STATE.valid_key, "fake-chat", messages)
    )
    assert "".join(pieces) == expected
    assert len(pieces) > 3  # 多段返回，总时长超过 TIMEOUT 仍然成功


# ---------- 前端入口 ----------


def test_web_exposes_shared_file_history_entry(client):
    script = client.get("/app.js").text
    assert "openFileHistoryDialog" in script
    assert 'id="file-history"' in script
    assert "novel-assistant-v35" in client.get("/sw.js").text
