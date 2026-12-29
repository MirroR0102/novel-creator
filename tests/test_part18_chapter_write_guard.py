"""章节写入冲突检查的两处补齐：

- 导入章节（POST /import）与页面保存、`PUT /files` 一样受写作状态与版本检查保护。
- `PUT /files` 覆盖已有章节必须带 base_mtime，新建章节不要求。
"""

import pytest

import novel_assistant.chapters as chapters_module
from tests.conftest import auth_header, login, register

CHAPTER = "章节/第1章.md"


def _login(client, username: str = "alice") -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token: str, title: str = "导入冲突") -> dict:
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201, response.text
    return response.json()


def _put_file(client, token: str, novel_id: str, path: str, content: str, base_mtime=None):
    payload = {"content": content, "summary": f"写入 {path}"}
    if base_mtime is not None:
        payload["base_mtime"] = base_mtime
    return client.put(f"/api/novels/{novel_id}/files/{path}", headers=auth_header(token), json=payload)


def _import(client, token: str, novel_id: str, target: str, text: str):
    return client.post(
        f"/api/novels/{novel_id}/import",
        headers=auth_header(token),
        data={"target": target},
        files={"file": ("草稿.txt", text.encode("utf-8"), "text/plain")},
    )


def _chapter(client, token: str, novel_id: str, path: str = CHAPTER) -> dict:
    chapters = client.get(f"/api/novels/{novel_id}/chapters", headers=auth_header(token)).json()["chapters"]
    return next(item for item in chapters if item["path"] == path)


def _file(client, token: str, novel_id: str, path: str = CHAPTER) -> str:
    response = client.get(f"/api/novels/{novel_id}/files/{path}", headers=auth_header(token))
    assert response.status_code == 200
    return response.json()["content"]


# ---------- 一、导入章节同样走冲突检查 ----------


def test_import_chapter_rejected_while_chapters_agent_running(client, monkeypatch: pytest.MonkeyPatch):
    token = _login(client)
    novel = _create_novel(client, token)
    assert _put_file(client, token, novel["id"], CHAPTER, "# 第1章\n\n原文。\n").status_code == 200

    monkeypatch.setattr(chapters_module, "load_status", lambda folder, agent_id: {"status": "running"})
    rejected = _import(client, token, novel["id"], CHAPTER, "# 第1章\n\n导入覆盖。\n")

    # 和页面保存一致：冲突用 409，并给出可读原因。
    assert rejected.status_code == 409
    assert "正在生成" in rejected.json()["detail"]
    assert _file(client, token, novel["id"]) == "# 第1章\n\n原文。\n"

    # 共享资料不受章节写作状态影响。
    assert _import(client, token, novel["id"], "大纲.md", "# 大纲\n\n导入正常。\n").status_code == 200


def test_import_chapter_keeps_previous_content_in_history(client):
    token = _login(client)
    novel = _create_novel(client, token)
    assert _put_file(client, token, novel["id"], CHAPTER, "# 第1章\n\n导入前的正文。\n").status_code == 200

    assert _import(client, token, novel["id"], CHAPTER, "# 第1章\n\n导入后的正文。\n").status_code == 200
    assert _file(client, token, novel["id"]) == "# 第1章\n\n导入后的正文。\n"

    versions = client.get(
        f"/api/novels/{novel['id']}/chapters/history",
        params={"path": CHAPTER},
        headers=auth_header(token),
    ).json()["versions"]
    assert versions, "导入覆盖前的旧内容应进入历史版本"
    latest = client.get(
        f"/api/novels/{novel['id']}/chapters/history/{versions[0]['id']}",
        params={"path": CHAPTER},
        headers=auth_header(token),
    ).json()
    assert "导入前的正文" in latest["content"]
    assert versions[0]["source"] == "import"


# ---------- 二、覆盖已有章节必须带 base_mtime ----------


def test_files_api_requires_base_mtime_for_existing_chapter(client):
    token = _login(client)
    novel = _create_novel(client, token)
    # 新建章节不要求 base_mtime。
    assert _put_file(client, token, novel["id"], CHAPTER, "# 第1章\n\n第一版。\n").status_code == 200
    assert _put_file(client, token, novel["id"], "章节/第2章.md", "# 第2章\n\n新建。\n").status_code == 200

    missing = _put_file(client, token, novel["id"], CHAPTER, "# 第1章\n\n没带版本。\n")
    assert missing.status_code == 400
    assert "请刷新" in missing.json()["detail"]
    # 被拒绝的写入不能改动原文。
    assert _file(client, token, novel["id"]) == "# 第1章\n\n第一版。\n"

    stale = _chapter(client, token, novel["id"])
    saved = _put_file(
        client, token, novel["id"], CHAPTER, "# 第1章\n\n第二版。\n", base_mtime=stale["mtime"]
    )
    assert saved.status_code == 200

    expired = _put_file(
        client, token, novel["id"], CHAPTER, "# 第1章\n\n基于旧版本。\n", base_mtime=stale["mtime"]
    )
    assert expired.status_code == 409
    assert _file(client, token, novel["id"]) == "# 第1章\n\n第二版。\n"

    fresh = _chapter(client, token, novel["id"])
    assert _put_file(
        client, token, novel["id"], CHAPTER, "# 第1章\n\n第三版。\n", base_mtime=fresh["mtime"]
    ).status_code == 200
