import time
from pathlib import Path

from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


def _login(client, username="alice"):
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token, title="共享资料编辑"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def test_shared_file_edit_checks_mtime_and_returns_new_mtime(client):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    base = f"/api/novels/{novel['id']}"

    first = client.get(base + "/files/大纲.md", headers=headers)
    assert first.status_code == 200
    original = first.json()
    assert isinstance(original["mtime"], float)

    time.sleep(0.02)
    saved = client.put(base + "/files/大纲.md", headers=headers, json={
        "content": "# 大纲\n\n用户手动改写的大纲。",
        "summary": "手动编辑 大纲.md",
        "base_mtime": original["mtime"],
    })
    assert saved.status_code == 200
    body = saved.json()
    assert body["content"] == "# 大纲\n\n用户手动改写的大纲。"
    assert isinstance(body["mtime"], float)
    assert body["mtime"] != original["mtime"]

    # 带着旧 mtime 再保存：说明别处已经更新过，拒绝覆盖并返回 409。
    stale = client.put(base + "/files/大纲.md", headers=headers, json={
        "content": "# 大纲\n\n旧页面盖回去的内容。",
        "summary": "手动编辑 大纲.md",
        "base_mtime": original["mtime"],
    })
    assert stale.status_code == 409
    assert "已在别处更新" in stale.json()["detail"]
    assert client.get(base + "/files/大纲.md", headers=headers).json()["content"] == "# 大纲\n\n用户手动改写的大纲。"

    # 不带 base_mtime 的旧调用（导入、脚本）仍按原行为直接覆盖。
    compat = client.put(base + "/files/大纲.md", headers=headers, json={
        "content": "# 大纲\n\n脚本覆盖。",
        "summary": "脚本覆盖",
    })
    assert compat.status_code == 200
    assert compat.json()["content"] == "# 大纲\n\n脚本覆盖。"


def test_shared_file_edit_records_history_and_changelog(client):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    base = f"/api/novels/{novel['id']}"

    original = client.get(base + "/files/人物设定.md", headers=headers).json()
    time.sleep(0.02)
    first = client.put(base + "/files/人物设定.md", headers=headers, json={
        "content": "# 人物设定\n\n林夏：码头管理员。",
        "summary": "手动编辑 人物设定.md",
        "base_mtime": original["mtime"],
    })
    assert first.status_code == 200

    versions = client.get(base + "/files/history", headers=headers, params={"path": "人物设定.md"}).json()["versions"]
    assert len(versions) == 1
    assert versions[0]["source_label"] == "手动编辑"
    assert "人物设定" in versions[0]["title"]

    changelog = client.get(base + "/files/改动记录.md", headers=headers).json()["content"]
    assert "手动编辑 人物设定.md" in changelog

    time.sleep(0.02)
    second = client.put(base + "/files/人物设定.md", headers=headers, json={
        "content": "# 人物设定\n\n林夏：码头管理员，暗中调查失踪案。",
        "summary": "手动编辑 人物设定.md",
        "base_mtime": first.json()["mtime"],
    })
    assert second.status_code == 200
    versions = client.get(base + "/files/history", headers=headers, params={"path": "人物设定.md"}).json()["versions"]
    assert len(versions) == 2

    shared = client.get(base + "/shared", headers=headers).json()
    assert shared["files"]["人物设定.md"] == "# 人物设定\n\n林夏：码头管理员，暗中调查失踪案。"
    assert all(not path.endswith(".json") for path in shared["files"])


def test_shared_edit_rejects_internal_files_and_keeps_chapter_guard(client):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    base = f"/api/novels/{novel['id']}"

    changelog = client.put(base + "/files/改动记录.md", headers=headers, json={
        "content": "# 改动记录\n\n伪造记录",
        "summary": "手动编辑 改动记录.md",
    })
    assert changelog.status_code == 400

    created = client.post(base + "/chapters", headers=headers, json={"title": "启程"})
    assert created.status_code == 201
    chapter = client.put(base + "/files/章节/第1章.md", headers=headers, json={
        "content": "# 第1章 启程\n\n没有版本信息。",
        "summary": "手动编辑 章节/第1章.md",
    })
    assert chapter.status_code == 400
    stale = client.put(base + "/files/章节/第1章.md", headers=headers, json={
        "content": "# 第1章 启程\n\n旧版本。",
        "summary": "手动编辑 章节/第1章.md",
        "base_mtime": 1.0,
    })
    assert stale.status_code == 409


def test_frontend_shared_file_editor():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    worker = (WEB / "sw.js").read_text(encoding="utf-8")
    for text in (
        "function fileEditDirty", "function resetFileEdit", "function confirmDiscardFileEdit",
        "function enterFileEdit", "function saveSharedFile", "function finishFileEdit",
        'id="edit-file"', "file-editor", "base_mtime: baseMtime", "summary: `手动编辑 ${path}`",
        "applyEditorPrefs(wrap, readEditorPrefs())", 'id="finish-file-edit"', 'id="save-file"',
        "event.ctrlKey",
    ):
        assert text in script, text
    assert "共享资料只读展示" not in script
    assert "flex-direction: row" not in css
    assert "novel-assistant-v51" in worker
