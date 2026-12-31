import threading
from pathlib import Path

import pytest

from novel_assistant.chapters import chapter_number, count_words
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


def _login(client, username: str = "alice") -> str:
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


def _create_novel(client, token: str, title: str = "章节测试"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _put_file(client, token: str, novel_id: str, path: str, content: str):
    payload = {"content": content, "actor": "测试", "summary": f"写入 {path}"}
    if path.startswith("章节/"):
        # 覆盖已有章节必须带 base_mtime；新建章节还查不到，自然不传。
        listing = client.get(f"/api/novels/{novel_id}/chapters", headers=auth_header(token))
        existing = next((item for item in listing.json().get("chapters", []) if item["path"] == path), None)
        if existing is not None:
            payload["base_mtime"] = existing["mtime"]
    response = client.put(
        f"/api/novels/{novel_id}/files/{path}",
        headers=auth_header(token),
        json=payload,
    )
    assert response.status_code == 200
    return response.json()


def _chapters(client, token: str, novel_id: str) -> dict:
    response = client.get(f"/api/novels/{novel_id}/chapters", headers=auth_header(token))
    assert response.status_code == 200
    return response.json()


def test_count_words_counts_chinese_and_latin_words():
    assert count_words("") == 0
    assert count_words("   \n\t ") == 0
    assert count_words("你好，世界！") == 4
    assert count_words("Hello world 123") == 3
    assert count_words("第1章 林夏") == 5


def test_chapter_number_parses_arabic_and_chinese():
    assert chapter_number("第12章 启程") == 12
    assert chapter_number("第 3 章") == 3
    assert chapter_number("第一章") == 1
    assert chapter_number("第二十三章") == 23
    assert chapter_number("第一百零三章") == 103
    assert chapter_number("序章") is None
    assert chapter_number("番外") is None


def test_new_novel_has_no_chapters(client):
    token = _login(client)
    novel = _create_novel(client, token)
    data = _chapters(client, token, novel["id"])
    assert data["chapters"] == []
    assert data["count"] == 0
    assert data["total_words"] == 0
    assert data["target_words"] == 0
    assert data["next_number"] == 1
    assert data["next_title"] == "第1章"


def test_chapter_list_orders_counts_titles_and_excludes_toc(client):
    token = _login(client)
    novel = _create_novel(client, token)
    _put_file(client, token, novel["id"], "章节/目录.md", "# 章节目录\n\n第一章、第二章\n")
    first = "# 第一章 启程\n\n林夏站在星港，准备出发。\n"
    second = "# 第二章 相遇\n\n她遇见了苏晚。\n"
    tenth = "# 第十章 远方\n\n新的旅程开始了。\n"
    _put_file(client, token, novel["id"], "章节/第10章 远方.md", tenth)
    _put_file(client, token, novel["id"], "章节/第一章.md", first)
    _put_file(client, token, novel["id"], "章节/第2章 相遇.md", second)

    data = _chapters(client, token, novel["id"])
    names = [item["name"] for item in data["chapters"]]
    assert names == ["第一章", "第2章 相遇", "第10章 远方"]
    assert data["count"] == 3
    assert [item["number"] for item in data["chapters"]] == [1, 2, 10]
    assert data["chapters"][0]["title"] == "第一章 启程"
    assert data["chapters"][0]["path"] == "章节/第一章.md"
    assert data["chapters"][1]["title"] == "第二章 相遇"
    assert data["chapters"][0]["words"] == count_words(first)
    assert data["chapters"][2]["words"] == count_words(tenth)
    assert data["total_words"] == count_words(first) + count_words(second) + count_words(tenth)
    assert data["next_number"] == 11
    assert data["next_title"] == "第11章"
    assert all(item["updated_at"] for item in data["chapters"])


def test_target_words_setting_persists_and_validates(client):
    token = _login(client)
    novel = _create_novel(client, token)
    saved = client.put(
        f"/api/novels/{novel['id']}/chapters/settings",
        headers=auth_header(token),
        json={"target_words": 120000},
    )
    assert saved.status_code == 200
    assert saved.json() == {"target_words": 120000}
    assert _chapters(client, token, novel["id"])["target_words"] == 120000

    assert client.put(
        f"/api/novels/{novel['id']}/chapters/settings",
        headers=auth_header(token),
        json={"target_words": -1},
    ).status_code == 422
    assert client.put(
        f"/api/novels/{novel['id']}/chapters/settings",
        headers=auth_header(token),
        json={"target_words": 10000001},
    ).status_code == 422
    cleared = client.put(
        f"/api/novels/{novel['id']}/chapters/settings",
        headers=auth_header(token),
        json={"target_words": 0},
    )
    assert cleared.status_code == 200
    assert _chapters(client, token, novel["id"])["target_words"] == 0


def test_continue_next_chapter_writes_next_chapter(client, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    _put_file(client, token, novel["id"], "章节/第一章.md", "# 第一章 启程\n\n林夏出发了。\n")
    response = client.post(f"/api/novels/{novel['id']}/chapters/next", headers=auth_header(token))
    assert response.status_code == 202
    payload = response.json()
    assert payload["accepted"] is True
    assert payload["status"] == "running"
    assert payload["agent_id"] == "chapters"
    assert payload["chapter"] == "第2章"
    assert payload["filename"] == "章节/第2章.md"
    assert "续写第2章" in payload["message"]
    assert "第一章" in payload["message"]
    assert payload["turn_id"]

    done = wait_for_chat(client, token, novel["id"], "chapters")
    assert done["status"] == "done"
    assert done["messages"][0]["role"] == "user"
    assert done["messages"][0]["content"] == payload["message"]
    assert done["messages"][-1].get("kind") == "final"

    data = _chapters(client, token, novel["id"])
    assert data["count"] == 2
    assert data["chapters"][1]["name"] == "第2章"
    assert data["chapters"][1]["title"] == "第2章"
    assert data["next_number"] == 3


def test_continue_next_chapter_rejects_when_chapters_agent_busy(client, fake_llm, monkeypatch):
    from novel_assistant import orchestrator

    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    original = orchestrator.complete_for_user
    gate = threading.Event()
    release = threading.Event()

    def blocked(db, fernet, user_id, messages, **kwargs):
        system = "\n".join(
            str(item.get("content") or "") for item in messages if isinstance(item, dict) and item.get("role") == "system"
        )
        if "你是「分章节写作」" in system:
            gate.set()
            assert release.wait(timeout=15)
        return original(db, fernet, user_id, messages, **kwargs)

    monkeypatch.setattr(orchestrator, "complete_for_user", blocked)
    try:
        first = client.post(f"/api/novels/{novel['id']}/chapters/next", headers=auth_header(token))
        assert first.status_code == 202
        assert gate.wait(timeout=10)
        second = client.post(f"/api/novels/{novel['id']}/chapters/next", headers=auth_header(token))
        assert second.status_code == 409
        assert "正在生成" in str(second.json()["detail"])
    finally:
        release.set()
    assert wait_for_chat(client, token, novel["id"], "chapters")["status"] == "done"
    assert _chapters(client, token, novel["id"])["count"] == 1


def test_chapters_endpoints_require_login_and_ownership(client):
    token_a = _login(client, "alice")
    token_b = _login(client, "bob")
    novel = _create_novel(client, token_a)
    assert client.get(f"/api/novels/{novel['id']}/chapters").status_code == 401
    assert client.post(f"/api/novels/{novel['id']}/chapters/next").status_code == 401
    assert client.put(
        f"/api/novels/{novel['id']}/chapters/settings",
        json={"target_words": 1000},
    ).status_code == 401
    assert client.get(f"/api/novels/{novel['id']}/chapters", headers=auth_header(token_b)).status_code == 404
    assert client.post(f"/api/novels/{novel['id']}/chapters/next", headers=auth_header(token_b)).status_code == 404
    assert client.put(
        f"/api/novels/{novel['id']}/chapters/settings",
        headers=auth_header(token_b),
        json={"target_words": 1000},
    ).status_code == 404


def test_frontend_has_chapters_view_and_auto_reload():
    root = Path(__file__).resolve().parents[1]
    script = (root / "src" / "novel_assistant" / "web" / "app.js").read_text(encoding="utf-8")
    styles = (root / "src" / "novel_assistant" / "web" / "app.css").read_text(encoding="utf-8")
    worker = (root / "src" / "novel_assistant" / "web" / "sw.js").read_text(encoding="utf-8")
    assert "renderChapters" in script
    assert "/chapters/next" in script
    assert "/chapters/settings" in script
    assert "目标字数" in script
    assert "写作进度" in script
    assert "controllerchange" in script
    assert "location.reload" in script
    assert ".progress-track" in styles
    assert ".chapter-item" in styles
    assert "novel-assistant-v46" in worker
