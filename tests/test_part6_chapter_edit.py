from pathlib import Path

import pytest

from novel_assistant.chapters import count_words
from tests.conftest import auth_header, login, register

WEB = Path(__file__).resolve().parents[1] / "src" / "novel_assistant" / "web"


def _login(client, username: str = "alice") -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token: str, title: str = "编辑测试"):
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


def _save(client, token: str, novel_id: str, path: str, content: str, base_mtime=None):
    payload = {"path": path, "content": content}
    if base_mtime is not None:
        payload["base_mtime"] = base_mtime
    return client.put(
        f"/api/novels/{novel_id}/chapters/content",
        headers=auth_header(token),
        json=payload,
    )


def _chapter(client, token: str, novel_id: str, path: str) -> dict:
    return next(item for item in _chapters(client, token, novel_id)["chapters"] if item["path"] == path)


def test_edit_chapter_updates_file_words_title_and_changelog(client):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    _put_file(client, token, novel["id"], path, "# 第1章 启程\n\n林夏出发了。\n")
    _put_file(client, token, novel["id"], "章节/第2章.md", "# 第2章 相遇\n\n她遇见了他。\n")
    chapter = _chapter(client, token, novel["id"], path)
    assert chapter["mtime"] > 0

    new_content = "# 第1章 启程\n\n林夏站在星港，深吸一口气，出发了。\n"
    response = _save(client, token, novel["id"], path, new_content, chapter["mtime"])
    assert response.status_code == 200
    body = response.json()
    assert body["chapter"]["path"] == path
    assert body["chapter"]["words"] == count_words(new_content)
    assert body["chapter"]["mtime"] != chapter["mtime"]
    assert body["chapter"]["title"] == "第1章 启程"
    assert body["count"] == 2
    assert body["total_words"] == count_words(new_content) + count_words("# 第2章 相遇\n\n她遇见了他。\n")

    stored = client.get(f"/api/novels/{novel['id']}/files/{path}", headers=auth_header(token))
    assert stored.json()["content"] == new_content
    changelog = client.get(f"/api/novels/{novel['id']}/files/改动记录.md", headers=auth_header(token)).json()["content"]
    assert "手动编辑了 章节/第1章.md" in changelog


def test_edit_chapter_updates_title_from_first_heading(client):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    _put_file(client, token, novel["id"], path, "# 第1章 旧标题\n\n正文。\n")
    chapter = _chapter(client, token, novel["id"], path)
    response = _save(client, token, novel["id"], path, "# 第1章 新标题\n\n改过的正文。\n", chapter["mtime"])
    assert response.status_code == 200
    assert response.json()["chapter"]["title"] == "第1章 新标题"


def test_save_unchanged_content_does_not_touch_file(client):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    content = "# 第1章\n\n原样内容。\n"
    _put_file(client, token, novel["id"], path, content)
    chapter = _chapter(client, token, novel["id"], path)
    before_changelog = client.get(
        f"/api/novels/{novel['id']}/files/改动记录.md", headers=auth_header(token)
    ).json()["content"]
    response = _save(client, token, novel["id"], path, content, chapter["mtime"])
    assert response.status_code == 200
    assert response.json()["chapter"]["mtime"] == chapter["mtime"]
    after_changelog = client.get(
        f"/api/novels/{novel['id']}/files/改动记录.md", headers=auth_header(token)
    ).json()["content"]
    assert after_changelog == before_changelog


def test_save_conflict_when_file_changed_since_loaded(client):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    _put_file(client, token, novel["id"], path, "# 第1章\n\n第一版。\n")
    chapter = _chapter(client, token, novel["id"], path)
    # 模拟智能体在用户编辑期间改写了这一章
    _put_file(client, token, novel["id"], path, "# 第1章\n\n智能体改写后的第二版。\n")
    response = _save(client, token, novel["id"], path, "# 第1章\n\n用户编辑的第三版。\n", chapter["mtime"])
    assert response.status_code == 409
    assert "更新" in response.json()["detail"]
    stored = client.get(f"/api/novels/{novel['id']}/files/{path}", headers=auth_header(token))
    assert stored.json()["content"] == "# 第1章\n\n智能体改写后的第二版。\n"


def test_save_rejected_while_chapters_agent_running(client, monkeypatch):
    from novel_assistant import chapters

    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    _put_file(client, token, novel["id"], path, "# 第1章\n\n正文。\n")
    chapter = _chapter(client, token, novel["id"], path)
    monkeypatch.setattr(chapters, "load_status", lambda folder, agent_id: {"status": "running"})
    response = _save(client, token, novel["id"], path, "# 第1章\n\n新正文。\n", chapter["mtime"])
    assert response.status_code == 409
    assert "正在生成" in response.json()["detail"]


@pytest.mark.parametrize(
    "path, detail_part",
    [
        ("章节/第99章.md", "不存在"),
        ("章节/目录.md", "目录.md"),
        ("大纲.md", "只能编辑章节文件"),
        ("章节/子目录/第1章.md", "只能读写共享资料或章节文件"),
        ("../evil.md", "不合法"),
    ],
)
def test_save_rejects_missing_toc_and_unsafe_paths(client, path, detail_part):
    token = _login(client)
    novel = _create_novel(client, token)
    _put_file(client, token, novel["id"], "章节/第1章.md", "# 第1章\n\n正文。\n")
    response = _save(client, token, novel["id"], path, "改过的内容")
    assert response.status_code == 400
    assert detail_part in response.json()["detail"]


def test_save_rejects_oversized_chapter(client):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    _put_file(client, token, novel["id"], path, "# 第1章\n\n正文。\n")
    chapter = _chapter(client, token, novel["id"], path)
    big = "字" * 1_000_000  # 约 3MB，超过 2MB 限制
    response = _save(client, token, novel["id"], path, big, chapter["mtime"])
    assert response.status_code == 400
    assert "过大" in response.json()["detail"]


def test_save_requires_login_and_ownership(client):
    token_a = _login(client, "alice")
    token_b = _login(client, "bob")
    novel = _create_novel(client, token_a)
    path = "章节/第1章.md"
    _put_file(client, token_a, novel["id"], path, "# 第1章\n\n正文。\n")
    chapter = _chapter(client, token_a, novel["id"], path)

    assert client.put(
        f"/api/novels/{novel['id']}/chapters/content",
        json={"path": path, "content": "x"},
    ).status_code == 401
    response = _save(client, token_b, novel["id"], path, "# 第1章\n\n别人改的。\n", chapter["mtime"])
    assert response.status_code == 404
    stored = client.get(f"/api/novels/{novel['id']}/files/{path}", headers=auth_header(token_a))
    assert stored.json()["content"] == "# 第1章\n\n正文。\n"


def test_frontend_has_chapter_editor():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    styles = (WEB / "app.css").read_text(encoding="utf-8")
    worker = (WEB / "sw.js").read_text(encoding="utf-8")
    assert "/chapters/content" in script
    assert "renderChapterEditor" in script
    assert "edit-chapter" in script
    assert "beforeunload" in script
    assert "confirmDiscardChapterEdit" in script
    assert "base_mtime" in script
    assert ".chapter-editor" in styles
    assert ".toast" in styles
    assert "novel-assistant-v52" in worker
