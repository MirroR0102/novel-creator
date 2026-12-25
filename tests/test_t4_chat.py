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


def _login(client, username: str) -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _setup_user(client, fake_llm, username: str = "alice") -> str:
    token = _login(client, username)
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


def _create_novel(client, token: str, title: str = "测试小说"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def test_chat_requires_login(client):
    token = _login(client, "alice")
    novel = _create_novel(client, token)
    assert client.post(f"/api/novels/{novel['id']}/chat", json={"agent_id": "main", "message": "你好"}).status_code == 401


def test_main_agent_writes_outline(client, fake_llm, data_dir: Path):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    response = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "main", "message": "帮我写一个大纲"},
    )
    assert response.status_code == 202
    payload = response.json()
    assert payload["agent_id"] == "main"
    assert payload["accepted"] is True
    done = wait_for_chat(client, token, novel["id"], "main")
    assert done["status"] == "done"
    outline = client.get(
        f"/api/novels/{novel['id']}/files/大纲.md",
        headers=auth_header(token),
    ).json()["content"]
    assert "林夏" in outline or "星河" in outline
    changelog = client.get(
        f"/api/novels/{novel['id']}/files/改动记录.md",
        headers=auth_header(token),
    ).json()["content"]
    assert "大纲" in changelog
    history = client.get(
        f"/api/novels/{novel['id']}/chat/main",
        headers=auth_header(token),
    ).json()["messages"]
    assert any(item.get("kind") == "subagent" and item.get("agent_name") == "大纲" for item in history)
    assert history[-1].get("kind") == "final"


def test_main_agent_dispatches_multiple_sub_agents(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    response = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "main", "message": "设计主角并写出第一章"},
    )
    assert response.status_code == 202
    done = wait_for_chat(client, token, novel["id"], "main")
    assert done["status"] == "done"
    sub_names = [item.get("agent_name") for item in done["messages"] if item.get("kind") == "subagent"]
    assert sub_names[:2] == ["人物设定", "分章节写作"]
    characters = client.get(
        f"/api/novels/{novel['id']}/files/人物设定.md",
        headers=auth_header(token),
    ).json()["content"]
    chapter = client.get(
        f"/api/novels/{novel['id']}/files/章节/第一章.md",
        headers=auth_header(token),
    ).json()["content"]
    assert "林夏" in characters
    assert "林夏" in chapter
    assert done["messages"][-1]["content"]
    assert done["messages"][-1].get("kind") == "final"


def test_direct_chat_with_characters_agent(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    response = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "characters", "message": "请设计主角"},
    )
    assert response.status_code == 202
    payload = response.json()
    assert payload["agent_id"] == "characters"
    done = wait_for_chat(client, token, novel["id"], "characters")
    assert done["status"] == "done"
    reply = done["messages"][-1]["content"]
    assert "人物设定" in reply or "林夏" in reply


def test_sub_agents_share_updated_character_setting(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    first = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "characters", "message": "把主角改成苏晚"},
    )
    assert first.status_code == 202
    assert wait_for_chat(client, token, novel["id"], "characters")["status"] == "done"
    second = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "chapters", "message": "请续写第二章"},
    )
    assert second.status_code == 202
    assert wait_for_chat(client, token, novel["id"], "chapters")["status"] == "done"
    chapter = client.get(
        f"/api/novels/{novel['id']}/files/章节/第二章.md",
        headers=auth_header(token),
    ).json()["content"]
    assert "苏晚" in chapter
    assert "林夏" not in chapter


def test_review_agent_points_out_contradiction(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    client.put(
        f"/api/novels/{novel['id']}/files/人物设定.md",
        headers=auth_header(token),
        json={"content": "主角：林夏", "actor": "人物设定", "summary": "写入林夏"},
    )
    client.put(
        f"/api/novels/{novel['id']}/files/章节/第一章.md",
        headers=auth_header(token),
        json={"content": "张三走进了酒馆。", "actor": "分章节写作", "summary": "写入矛盾章节"},
    )
    response = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "review", "message": "请审稿，检查前后矛盾"},
    )
    assert response.status_code == 202
    done = wait_for_chat(client, token, novel["id"], "review")
    reply = done["messages"][-1]["content"]
    assert "矛盾" in reply
    assert "林夏" in reply or "张三" in reply


def test_generate_custom_agent_prompt(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    response = client.post(
        f"/api/novels/{novel['id']}/agents/generate-prompt",
        headers=auth_header(token),
        json={"name": "时间线", "duty": "专门管理各章的时间线"},
    )
    assert response.status_code == 200
    prompt = response.json()["prompt"]
    assert prompt
    assert "时间线" in prompt


def test_create_custom_agent_with_manual_prompt_and_register(client, fake_llm, data_dir: Path):
    token = _setup_user(client, fake_llm)
    me = client.get("/api/auth/me", headers=auth_header(token)).json()
    novel = _create_novel(client, token)
    created = client.post(
        f"/api/novels/{novel['id']}/agents",
        headers=auth_header(token),
        json={
            "name": "时间线",
            "role": "专门管理各章的时间线",
            "prompt": "你是「时间线」子智能体，负责整理各章时间。",
        },
    )
    assert created.status_code == 201
    agent = created.json()
    assert agent["name"] == "时间线"
    registry = client.get(f"/api/novels/{novel['id']}/agents", headers=auth_header(token)).json()
    names = [item["name"] for item in registry["agents"]]
    assert "时间线" in names
    graph_path = data_dir / "users" / me["id"] / "novels" / novel["id"] / agent["graph_file"]
    assert graph_path.is_file()
    text = graph_path.read_text(encoding="utf-8")
    assert f'AGENT_ID = "{agent["id"]}"' in text
    assert 'AGENT_NAME = "时间线"' in text


def test_custom_agent_can_be_called_directly_and_by_main(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    created = client.post(
        f"/api/novels/{novel['id']}/agents",
        headers=auth_header(token),
        json={
            "id": "timeline",
            "name": "时间线",
            "role": "专门管理各章的时间线",
            "prompt": "你是「时间线」子智能体，负责整理各章时间。",
        },
    )
    assert created.status_code == 201
    direct = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "timeline", "message": "请整理时间线"},
    )
    assert direct.status_code == 202
    assert direct.json()["agent_id"] == "timeline"
    assert wait_for_chat(client, token, novel["id"], "timeline")["status"] == "done"
    main = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "main", "message": "请让时间线子智能体整理各章时间"},
    )
    assert main.status_code == 202
    done = wait_for_chat(client, token, novel["id"], "main")
    assert any(item.get("kind") == "subagent" and item.get("agent_name") == "时间线" for item in done["messages"])


def test_chat_history_persists(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "characters", "message": "请设计主角"},
    )
    wait_for_chat(client, token, novel["id"], "characters")
    history = client.get(
        f"/api/novels/{novel['id']}/chat/characters",
        headers=auth_header(token),
    )
    assert history.status_code == 200
    messages = history.json()["messages"]
    assert any(item["role"] == "user" and "请设计主角" in item["content"] for item in messages)
    assert any(item["role"] == "assistant" for item in messages)


def test_chat_without_llm_settings_does_not_leave_unfinished_user_message(client):
    token = _login(client, "alice")
    novel = _create_novel(client, token)
    response = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "characters", "message": "请设计主角"},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    message = detail["message"] if isinstance(detail, dict) else str(detail)
    assert "大模型" in message or "API Key" in message or "模型" in message
    history = client.get(
        f"/api/novels/{novel['id']}/chat/characters",
        headers=auth_header(token),
    )
    assert history.status_code == 200
    assert history.json()["messages"] == []


def test_failed_chat_keeps_user_message_and_reports_reason(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    fake_llm.stop()
    response = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "characters", "message": "请设计主角"},
    )
    assert response.status_code == 202
    done = wait_for_chat(client, token, novel["id"], "characters")
    assert done["status"] == "error"
    assert done["error"]
    messages = done["messages"]
    assert len(messages) == 1
    assert messages[0]["role"] == "user"
    assert messages[0]["content"] == "请设计主角"


def test_user_b_cannot_read_user_a_chat(client, fake_llm):
    token_a = _setup_user(client, fake_llm, "alice")
    token_b = _setup_user(client, fake_llm, "bob")
    novel = _create_novel(client, token_a)
    client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token_a),
        json={"agent_id": "characters", "message": "请设计主角"},
    )
    stolen = client.get(
        f"/api/novels/{novel['id']}/chat/characters",
        headers=auth_header(token_b),
    )
    assert stolen.status_code in (403, 404)
