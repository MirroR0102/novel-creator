from pathlib import Path

import pytest

from novel_assistant.chapter_history import MAX_VERSIONS, count_words
from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


def _login(client, username: str = "alice") -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token: str, title: str = "历史测试"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _put_file(client, token: str, novel_id: str, path: str, content: str):
    payload = {"content": content, "actor": "分章节写作", "summary": f"写入 {path}"}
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


def _chapter(client, token: str, novel_id: str, path: str) -> dict:
    return next(item for item in _chapters(client, token, novel_id)["chapters"] if item["path"] == path)


def _save(client, token: str, novel_id: str, path: str, content: str, base_mtime=None):
    payload = {"path": path, "content": content}
    if base_mtime is not None:
        payload["base_mtime"] = base_mtime
    return client.put(
        f"/api/novels/{novel_id}/chapters/content",
        headers=auth_header(token),
        json=payload,
    )


def _history(client, token: str, novel_id: str, path: str):
    return client.get(
        f"/api/novels/{novel_id}/chapters/history",
        params={"path": path},
        headers=auth_header(token),
    )


def _detail(client, token: str, novel_id: str, path: str, version_id: str):
    return client.get(
        f"/api/novels/{novel_id}/chapters/history/{version_id}",
        params={"path": path},
        headers=auth_header(token),
    )


def _restore(client, token: str, novel_id: str, path: str, version_id: str, base_mtime=None):
    payload = {"path": path}
    if base_mtime is not None:
        payload["base_mtime"] = base_mtime
    return client.post(
        f"/api/novels/{novel_id}/chapters/history/{version_id}/restore",
        headers=auth_header(token),
        json=payload,
    )


def _file(client, token: str, novel_id: str, path: str) -> str:
    response = client.get(f"/api/novels/{novel_id}/files/{path}", headers=auth_header(token))
    assert response.status_code == 200
    return response.json()["content"]


def test_files_api_and_manual_writes_keep_previous_versions(client):
    """+`PUT /files/{path}` 与章节编辑器都算用户手动写入，来源标签统一为「手动编辑」。

    该接口的来源不再由客户端传的 actor 决定（服务端取当前用户），所以历史版本
    来源从以前的 agent 改成 manual。
    """
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    v1 = "# 第1章 启程\n\n林夏出发了。\n"
    v2 = "# 第1章 启程\n\n林夏站在星港，出发了。\n"
    v3 = "# 第1章 启程\n\n林夏深吸一口气，踏上了飞船。\n"

    _put_file(client, token, novel["id"], path, v1)
    assert _history(client, token, novel["id"], path).json()["versions"] == []

    _put_file(client, token, novel["id"], path, v2)
    versions = _history(client, token, novel["id"], path).json()["versions"]
    assert len(versions) == 1
    assert versions[0]["source"] == "manual"
    assert versions[0]["source_label"] == "手动编辑"
    assert versions[0]["title"] == "第1章 启程"
    assert versions[0]["words"] == count_words(v1)
    detail = _detail(client, token, novel["id"], path, versions[0]["id"]).json()
    assert detail["content"] == v1

    chapter = _chapter(client, token, novel["id"], path)
    saved = _save(client, token, novel["id"], path, v3, chapter["mtime"])
    assert saved.status_code == 200
    versions = _history(client, token, novel["id"], path).json()["versions"]
    assert len(versions) == 2
    assert versions[0]["source"] == "manual"
    assert versions[0]["source_label"] == "手动编辑"
    assert _detail(client, token, novel["id"], path, versions[0]["id"]).json()["content"] == v2
    assert versions[1]["id"] == _detail(client, token, novel["id"], path, versions[1]["id"]).json()["id"]
    assert _detail(client, token, novel["id"], path, versions[1]["id"]).json()["content"] == v1
    assert _file(client, token, novel["id"], path) == v3


def test_identical_write_does_not_add_history(client):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    content = "# 第1章\n\n正文。\n"
    _put_file(client, token, novel["id"], path, content)
    _put_file(client, token, novel["id"], path, content)
    assert _history(client, token, novel["id"], path).json()["versions"] == []
    chapter = _chapter(client, token, novel["id"], path)
    response = _save(client, token, novel["id"], path, content, chapter["mtime"])
    assert response.status_code == 200
    assert _history(client, token, novel["id"], path).json()["versions"] == []


def test_history_keeps_latest_ten_versions(client):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    _put_file(client, token, novel["id"], path, "# 第1章\n\n第 0 版。\n")
    for index in range(1, MAX_VERSIONS + 3):
        response = _save(client, token, novel["id"], path, f"# 第1章\n\n第 {index} 版。\n")
        assert response.status_code == 200
    versions = _history(client, token, novel["id"], path).json()["versions"]
    assert len(versions) == MAX_VERSIONS
    newest = _detail(client, token, novel["id"], path, versions[0]["id"]).json()["content"]
    oldest = _detail(client, token, novel["id"], path, versions[-1]["id"]).json()["content"]
    assert "第 11 版" in newest
    assert "第 2 版" in oldest
    assert _file(client, token, novel["id"], path).endswith("第 12 版。\n")


def test_restore_writes_old_version_and_saves_current(client):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    v1 = "# 第1章\n\n第一版。\n"
    v2 = "# 第1章\n\n第二版。\n"
    v3 = "# 第1章\n\n第三版。\n"
    _put_file(client, token, novel["id"], path, v1)
    _put_file(client, token, novel["id"], path, v2)
    chapter = _chapter(client, token, novel["id"], path)
    assert _save(client, token, novel["id"], path, v3, chapter["mtime"]).status_code == 200
    versions = _history(client, token, novel["id"], path).json()["versions"]
    # 三次写入都算用户手动写入，来源标签相同，这里按内容定位第一版。
    v1_id = next(
        item["id"]
        for item in versions
        if _detail(client, token, novel["id"], path, item["id"]).json()["content"] == v1
    )
    chapter = _chapter(client, token, novel["id"], path)

    response = _restore(client, token, novel["id"], path, v1_id, chapter["mtime"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["restored"]["id"] == v1_id
    assert body["chapter"]["words"] == count_words(v1)
    assert _file(client, token, novel["id"], path) == v1
    changelog = _file(client, token, novel["id"], "改动记录.md")
    assert "恢复到" in changelog

    versions = _history(client, token, novel["id"], path).json()["versions"]
    assert len(versions) == 3
    assert versions[0]["source"] == "restore"
    assert versions[0]["source_label"] == "恢复版本"
    assert _detail(client, token, novel["id"], path, versions[0]["id"]).json()["content"] == v3

    # 再恢复到同一版本：内容相同，不写文件也不新增历史
    chapter = _chapter(client, token, novel["id"], path)
    again = _restore(client, token, novel["id"], path, v1_id, chapter["mtime"])
    assert again.status_code == 200
    assert len(_history(client, token, novel["id"], path).json()["versions"]) == 3


def test_restore_rejects_stale_mtime_and_running_agent(client, monkeypatch):
    from novel_assistant import chapters

    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    v1 = "# 第1章\n\n第一版。\n"
    _put_file(client, token, novel["id"], path, v1)
    _put_file(client, token, novel["id"], path, "# 第1章\n\n第二版。\n")
    versions = _history(client, token, novel["id"], path).json()["versions"]
    version_id = versions[0]["id"]
    chapter = _chapter(client, token, novel["id"], path)

    stale = _restore(client, token, novel["id"], path, version_id, chapter["mtime"] - 100)
    assert stale.status_code == 409
    assert "更新过" in stale.json()["detail"]

    monkeypatch.setattr(chapters, "load_status", lambda folder, agent_id: {"status": "running"})
    running = _restore(client, token, novel["id"], path, version_id, chapter["mtime"])
    assert running.status_code == 409
    assert "正在生成" in running.json()["detail"]
    assert _file(client, token, novel["id"], path) == "# 第1章\n\n第二版。\n"


@pytest.mark.parametrize(
    "path, detail_part",
    [
        ("章节/目录.md", "目录.md"),
        ("大纲.md", "只能查看章节文件"),
        ("章节/子目录/第1章.md", "只能读写共享资料或章节文件"),
        ("../evil.md", "不合法"),
    ],
)
def test_history_rejects_non_chapter_paths(client, path, detail_part):
    token = _login(client)
    novel = _create_novel(client, token)
    _put_file(client, token, novel["id"], "章节/第1章.md", "# 第1章\n\n正文。\n")
    response = _history(client, token, novel["id"], path)
    assert response.status_code == 400
    assert detail_part in response.json()["detail"]


def test_history_unknown_version_and_auth(client):
    token_a = _login(client, "alice")
    token_b = _login(client, "bob")
    novel = _create_novel(client, token_a)
    path = "章节/第1章.md"
    _put_file(client, token_a, novel["id"], path, "# 第1章\n\n第一版。\n")
    _put_file(client, token_a, novel["id"], path, "# 第1章\n\n第二版。\n")

    assert client.get(f"/api/novels/{novel['id']}/chapters/history", params={"path": path}).status_code == 401
    assert _history(client, token_b, novel["id"], path).status_code == 404
    assert _detail(client, token_a, novel["id"], path, "bad-id").status_code == 400
    assert _detail(client, token_a, novel["id"], path, "20200101-000000-000000-agent").status_code == 400
    assert _restore(client, token_a, novel["id"], path, "bad-id").status_code == 400
    assert _restore(client, token_b, novel["id"], path, "bad-id").status_code == 404


def test_only_settings_files_and_chapters_keep_history(client, data_dir):
    """P1 修复后：三份核心设定文件也保留历史，改动记录与登记表仍然不保留。"""
    token = _login(client)
    novel = _create_novel(client, token)
    _put_file(client, token, novel["id"], "大纲.md", "# 大纲\n\n第一版。\n")
    _put_file(client, token, novel["id"], "大纲.md", "# 大纲\n\n第二版。\n")
    novel_dir = next(data_dir.rglob("登记表.json")).parent
    history_root = novel_dir / ".历史"
    assert history_root.is_dir()
    version_dirs = [path.name for path in history_root.iterdir() if path.is_dir()]
    assert len(version_dirs) == 1
    assert version_dirs[0].startswith("大纲-")
    # 改动记录也被写了多次，但不应产生版本目录。
    assert not any(name.startswith("改动记录") for name in version_dirs)
    # 这本小说还没有章节，章节历史目录不应被创建。
    assert not (novel_dir / "章节" / ".历史").exists()


def test_frontend_has_history_and_centered_confirm_dialogs():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    styles = (WEB / "app.css").read_text(encoding="utf-8")
    worker = (WEB / "sw.js").read_text(encoding="utf-8")
    assert "/chapters/history" in script
    assert "renderChapterHistory" in script
    assert "history-chapter" in script
    assert "restoreVersion" in script
    assert script.count("confirmDialog(") >= 4
    assert "window.confirm" not in script
    assert ".history-item" in styles
    assert ".confirm-card" in styles
    assert ".btn.danger" in styles
    assert ".modal-mask" in styles
    assert "place-items: center" in styles
    assert "novel-assistant-v44" in worker
