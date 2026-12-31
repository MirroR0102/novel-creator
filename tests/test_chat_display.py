import threading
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
    response = client.post("/api/novels", json={"title": "对话显示"}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()



def _history_file(data_dir: Path, novel_id: str, agent_id: str) -> dict:
    matches = list((data_dir / "users").glob(f"*/novels/{novel_id}/对话/{agent_id}.json"))
    assert len(matches) == 1
    import json
    return json.loads(matches[0].read_text(encoding="utf-8"))


def _status_file(data_dir: Path, novel_id: str, agent_id: str) -> dict:
    matches = list((data_dir / "users").glob(f"*/novels/{novel_id}/对话/{agent_id}.status.json"))
    assert len(matches) == 1
    import json
    return json.loads(matches[0].read_text(encoding="utf-8"))

def test_user_message_is_saved_before_generation_finishes(client, fake_llm, monkeypatch, data_dir: Path):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    started = threading.Event()
    release = threading.Event()

    from novel_assistant import orchestrator

    original = orchestrator.complete_for_user

    def blocked(*args, **kwargs):
        started.set()
        assert release.wait(timeout=10)
        return original(*args, **kwargs)

    monkeypatch.setattr(orchestrator, "complete_for_user", blocked)

    observed = {}

    def inspect():
        try:
            assert started.wait(timeout=10)
            observed["messages"] = _history_file(data_dir, novel["id"], "characters")["messages"]
            observed["status"] = _status_file(data_dir, novel["id"], "characters")
        except Exception as exc:  # noqa: BLE001
            observed["error"] = exc
        finally:
            release.set()

    watcher = threading.Thread(target=inspect, daemon=True)
    watcher.start()
    response = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "characters", "message": "请设计主角"},
    )
    watcher.join(timeout=15)
    if "error" in observed:
        raise observed["error"]
    messages = observed["messages"]
    payload = observed["status"]
    assert len(messages) == 1
    assert messages[0]["role"] == "user"
    assert messages[0]["content"] == "请设计主角"
    assert payload["status"] == "running"
    assert "正在" in payload["progress"]
    assert response.status_code == 202
    holder = {"response": response}

    wait_for_chat(client, token, novel["id"], "characters")
    done = client.get(
        f"/api/novels/{novel['id']}/chat/characters",
        headers=auth_header(token),
    ).json()
    roles = [item["role"] for item in done["messages"]]
    assert roles == ["user", "assistant"]
    assert done["messages"][0]["content"] == "请设计主角"
    assert done["messages"][0]["turn_id"] == done["messages"][1]["turn_id"]
    assert done["status"] == "done"
    assert holder["response"].json()["turn_id"] == done["messages"][0]["turn_id"]


def test_main_agent_progress_names_sub_agent(client, fake_llm, monkeypatch, data_dir: Path):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    seen = []
    gate = threading.Event()
    release = threading.Event()

    from novel_assistant import orchestrator

    original = orchestrator.complete_for_user

    def blocked(db, fernet, user_id, messages, **kwargs):
        system = "\n".join(
            str(item.get("content") or "")
            for item in messages
            if isinstance(item, dict) and item.get("role") == "system"
        )
        if "你是「大纲」" in system:
            gate.set()
            assert release.wait(timeout=10)
        return original(db, fernet, user_id, messages, **kwargs)

    monkeypatch.setattr(orchestrator, "complete_for_user", blocked)

    observed = {}

    def inspect():
        try:
            assert gate.wait(timeout=10)
            observed["history"] = {
                "messages": _history_file(data_dir, novel["id"], "main")["messages"],
                **_status_file(data_dir, novel["id"], "main"),
            }
        except Exception as exc:  # noqa: BLE001
            observed["error"] = exc
        finally:
            release.set()

    watcher = threading.Thread(target=inspect, daemon=True)
    watcher.start()
    response = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "main", "message": "帮我写一个大纲"},
    )
    watcher.join(timeout=15)
    if "error" in observed:
        raise observed["error"]
    history = observed["history"]
    seen.append(history["progress"])
    assert response.status_code == 202
    assert history["status"] == "running"
    assert "大纲" in history["progress"]
    assert any(item["role"] == "user" and item["content"] == "帮我写一个大纲" for item in history["messages"])
    assert not any(item["role"] == "assistant" for item in history["messages"])

    wait_for_chat(client, token, novel["id"], "main")
    done = client.get(
        f"/api/novels/{novel['id']}/chat/main",
        headers=auth_header(token),
    ).json()
    roles = [item["role"] for item in done["messages"]]
    assert roles[0] == "user"
    assert roles[-1] == "assistant"
    assert any(item.get("kind") == "subagent" and item.get("agent_name") == "大纲" for item in done["messages"])
    assert done["messages"][-1].get("kind") == "final"
    assert seen


def test_second_chat_does_not_duplicate_previous_user_message(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    for _ in range(2):
        response = client.post(
            f"/api/novels/{novel['id']}/chat",
            headers=auth_header(token),
            json={"agent_id": "characters", "message": "请设计主角"},
        )
        assert response.status_code == 202
        wait_for_chat(client, token, novel["id"], "characters")
    messages = client.get(
        f"/api/novels/{novel['id']}/chat/characters",
        headers=auth_header(token),
    ).json()["messages"]
    assert [item["role"] for item in messages] == ["user", "assistant", "user", "assistant"]
    assert messages[0]["turn_id"] != messages[2]["turn_id"]


def test_frontend_shows_pending_chat_and_hides_gateway_html():
    root = Path(__file__).resolve().parents[1]
    script = (root / "src" / "novel_assistant" / "web" / "app.js").read_text(encoding="utf-8")
    assert "正在生成" in script
    assert "showPendingLocally" in script
    assert "pollPendingChats" in script
    assert "504" in script
    assert "looksLikeHtml" in script
    assert "renderMarkdown" in script
    assert "isFinalAssistant" in script
    assert "file-rail" in script
    assert "open-files" in script
    assert "filesOpen" in script
    assert "drawer-mask" in script
    assert "EXPORT_FORMATS" in script
    assert "openExportDialog" in script
    assert "models-source" in script
    css = (root / "src" / "novel_assistant" / "web" / "app.css").read_text(encoding="utf-8")
    assert "with-files" in css
    assert "files-toggle" in css
    assert "drawer-mask" in css
    assert "flex-direction: row" not in css
    assert "md-body" in css
    worker = (root / "src" / "novel_assistant" / "web" / "sw.js").read_text(encoding="utf-8")
    assert "novel-assistant-v46" in worker

def test_subagent_reply_appears_before_main_summary_finishes(client, fake_llm, monkeypatch, data_dir: Path):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    gate = threading.Event()
    release = threading.Event()

    from novel_assistant import orchestrator

    original = orchestrator.complete_for_user
    summary_calls = {"count": 0}

    def blocked(db, fernet, user_id, messages, **kwargs):
        joined = "\n".join(
            str(item.get("content") or "")
            for item in messages
            if isinstance(item, dict)
        )
        if "请汇总各子智能体的结果" in joined:
            summary_calls["count"] += 1
            gate.set()
            assert release.wait(timeout=10)
        return original(db, fernet, user_id, messages, **kwargs)

    monkeypatch.setattr(orchestrator, "complete_for_user", blocked)

    observed = {}

    def inspect():
        try:
            assert gate.wait(timeout=10)
            observed["messages"] = _history_file(data_dir, novel["id"], "main")["messages"]
            observed["status"] = _status_file(data_dir, novel["id"], "main")
        except Exception as exc:  # noqa: BLE001
            observed["error"] = exc
        finally:
            release.set()

    watcher = threading.Thread(target=inspect, daemon=True)
    watcher.start()
    response = client.post(
        f"/api/novels/{novel['id']}/chat",
        headers=auth_header(token),
        json={"agent_id": "main", "message": "帮我写一个大纲"},
    )
    watcher.join(timeout=15)
    if "error" in observed:
        raise observed["error"]
    assert response.status_code == 202
    assert observed["status"]["status"] == "running"
    assert summary_calls["count"] == 1
    messages = observed["messages"]
    assert messages[0]["role"] == "user"
    assert any(item.get("kind") == "subagent" and item.get("agent_name") == "大纲" for item in messages)
    assert not any(item.get("kind") == "final" for item in messages)

    wait_for_chat(client, token, novel["id"], "main")
    done = client.get(
        f"/api/novels/{novel['id']}/chat/main",
        headers=auth_header(token),
    ).json()
    assert done["messages"][-1].get("kind") == "final"

