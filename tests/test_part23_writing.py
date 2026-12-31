import json
import time
from pathlib import Path

from novel_assistant import chapter_backfill, chapters, orchestrator
from novel_assistant.chapter_cards import digest, load_card, save_card
from novel_assistant.chapter_history import list_history
from novel_assistant.chapters import list_chapters, save_chapter_content
from novel_assistant.workspace import bootstrap_novel, write_shared_file
from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


def _login(client, username="alice"):
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token, title="写作体验"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _folder(data_dir: Path, novel_id: str) -> Path:
    return next((data_dir / "users").glob(f"*/novels/{novel_id}"))


def _plan(number=1, filename=None):
    return {
        "chapter": number,
        "filename": filename or f"章节/第{number}章.md",
        "title": "启程",
        "target_words": 1200,
        "goal": "寻找失踪者",
        "conflict": "封锁港口",
        "characters": ["林夏"],
        "foreshadowing": ["F1"],
        "scenes": ["码头相遇"],
        "status": "planned",
    }


def test_create_chapter_api_heading_changelog_and_validation(client, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    base = f"/api/novels/{novel['id']}"

    created = client.post(base + "/chapters", headers=headers, json={"title": "  启程  "})
    assert created.status_code == 201
    body = created.json()
    assert body["chapter"]["path"] == "章节/第1章.md"
    assert body["chapter"]["title"] == "第1章 启程"
    assert body["chapter"]["number"] == 1
    assert body["content"] == "# 第1章 启程\n\n"
    assert body["count"] == 1

    second = client.post(base + "/chapters", headers=headers, json={})
    assert second.status_code == 201
    assert second.json()["content"] == "# 第2章\n\n"

    listing = client.get(base + "/chapters", headers=headers).json()
    assert [item["path"] for item in listing["chapters"]] == ["章节/第1章.md", "章节/第2章.md"]
    changelog = client.get(base + "/files/改动记录.md", headers=headers).json()["content"]
    assert "新建章节 章节/第1章.md" in changelog

    assert client.post(base + "/chapters", headers=headers, json={"title": "字" * 121}).status_code == 422
    assert client.post(base + "/chapters", json={"title": "未登录"}).status_code == 401
    other = _login(client, "bob")
    assert client.post(base + "/chapters", headers=auth_header(other), json={}).status_code == 404


def test_create_chapter_reuses_planned_card_filename(client, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    folder = _folder(data_dir, novel["id"])
    save_card(folder, _plan(1, "章节/第1章 启程.md"))

    created = client.post(f"/api/novels/{novel['id']}/chapters", headers=headers, json={"title": "启程"})
    assert created.status_code == 201
    payload = created.json()
    assert payload["chapter"]["path"] == "章节/第1章 启程.md"
    assert payload["chapter"]["card"]["chapter"] == 1
    assert payload["chapter"]["card"]["filename"] == "章节/第1章 启程.md"
    assert payload["chapter"]["card"]["status"] == "planned"


def test_create_chapter_blocked_while_chapters_agent_running(client, monkeypatch):
    token = _login(client)
    novel = _create_novel(client, token)
    monkeypatch.setattr(chapters, "load_status", lambda folder, agent_id: {"status": "running"})
    response = client.post(f"/api/novels/{novel['id']}/chapters", headers=auth_header(token), json={})
    assert response.status_code == 409
    assert "正在生成" in response.json()["detail"]


def test_rename_chapter_keeps_body_history_and_checks_mtime(client, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    folder = _folder(data_dir, novel["id"])
    write_shared_file(folder, "章节/第1章.md", "# 第1章 旧标题\n\n正文第一段。\n", "用户", "写入")
    item = list_chapters(folder)["chapters"][0]
    base = f"/api/novels/{novel['id']}"

    renamed = client.post(base + "/chapters/rename", headers=headers,
                          json={"path": item["path"], "title": "第1章 新标题", "base_mtime": item["mtime"]})
    assert renamed.status_code == 200
    payload = renamed.json()
    assert payload["chapter"]["title"] == "第1章 新标题"
    assert payload["content"] == "# 第1章 新标题\n\n正文第一段。\n"
    assert (folder / "章节/第1章.md").read_text(encoding="utf-8") == payload["content"]
    versions = list_history(folder, "章节/第1章.md")
    assert versions and versions[0]["title"] == "第1章 旧标题"
    changelog = client.get(base + "/files/改动记录.md", headers=headers).json()["content"]
    assert "重命名章节 章节/第1章.md" in changelog

    stale = client.post(base + "/chapters/rename", headers=headers,
                        json={"path": item["path"], "title": "第1章 再改", "base_mtime": item["mtime"]})
    assert stale.status_code == 409
    assert client.post(base + "/chapters/rename", headers=headers,
                       json={"path": item["path"], "title": "  "}).status_code == 422
    other = _login(client, "bob")
    assert client.post(base + "/chapters/rename", headers=auth_header(other),
                       json={"path": item["path"], "title": "别人的"}).status_code == 404


def test_delete_chapter_removes_card_and_keeps_history(client, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    folder = _folder(data_dir, novel["id"])
    base = f"/api/novels/{novel['id']}"
    write_shared_file(folder, "章节/第1章.md", "# 第1章 启程\n\n将被删除的正文。\n", "用户", "写入")
    save_card(folder, _plan(1))
    item = list_chapters(folder)["chapters"][0]

    stale = client.delete(f"{base}/chapters?path={item['path']}&base_mtime=1", headers=headers)
    assert stale.status_code == 409
    deleted = client.delete(f"{base}/chapters?path={item['path']}&base_mtime={item['mtime']}", headers=headers)
    assert deleted.status_code == 200
    payload = deleted.json()
    assert payload["deleted"] == "章节/第1章.md"
    assert payload["removed_card"] is True
    assert payload["count"] == 0
    assert not (folder / "章节/第1章.md").exists()
    assert not (folder / "章节/第1章.card.json").exists()
    versions = list_history(folder, "章节/第1章.md")
    assert versions and versions[0]["title"] == "第1章 启程"
    changelog = client.get(base + "/files/改动记录.md", headers=headers).json()["content"]
    assert "删除章节 章节/第1章.md（含写作卡）" in changelog

    missing = client.delete(f"{base}/chapters?path={item['path']}", headers=headers)
    assert missing.status_code == 400
    other = _login(client, "bob")
    write_shared_file(folder, "章节/第2章.md", "# 第2章\n正文", "用户", "写入")
    assert client.delete(f"{base}/chapters?path=章节/第2章.md", headers=auth_header(other)).status_code == 404


def test_autosave_throttles_history_versions_and_changelog(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "user", "novel", "自动保存")
    write_shared_file(folder, "章节/第1章.md", "# 第1章\n\n最初正文。", "用户", "写入")

    def save(content, autosave):
        return save_chapter_content(folder, "章节/第1章.md", content, autosave=autosave)

    save("# 第1章\n\n第一版自动保存。", True)
    assert (folder / "章节/第1章.md").read_text(encoding="utf-8") == "# 第1章\n\n第一版自动保存。"
    assert len(list_history(folder, "章节/第1章.md")) == 1
    changelog = (folder / "改动记录.md").read_text(encoding="utf-8")
    assert changelog.count("手动编辑了 章节/第1章.md") == 1

    save("# 第1章\n\n第二版自动保存。", True)
    assert (folder / "章节/第1章.md").read_text(encoding="utf-8") == "# 第1章\n\n第二版自动保存。"
    assert len(list_history(folder, "章节/第1章.md")) == 1
    assert (folder / "改动记录.md").read_text(encoding="utf-8").count("手动编辑了 章节/第1章.md") == 1

    save("# 第1章\n\n手动保存版本。", False)
    assert len(list_history(folder, "章节/第1章.md")) == 2
    assert (folder / "改动记录.md").read_text(encoding="utf-8").count("手动编辑了 章节/第1章.md") == 2
    versions = list_history(folder, "章节/第1章.md")
    assert versions[0]["title"] == "第1章"


def test_autosave_keeps_conflict_detection(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "user", "novel", "自动保存冲突")
    write_shared_file(folder, "章节/第1章.md", "# 第1章\n\n原文。", "用户", "写入")
    path = folder / "章节/第1章.md"
    mtime = path.stat().st_mtime
    write_shared_file(folder, "章节/第1章.md", "# 第1章\n\n别处改过。", "用户", "写入")
    try:
        save_chapter_content(folder, "章节/第1章.md", "# 第1章\n\n自动保存。", mtime, autosave=True)
    except chapters.ChapterConflictError as exc:
        assert "更新" in exc.message
    else:
        raise AssertionError("自动保存应继续做冲突检查")
    assert path.read_text(encoding="utf-8") == "# 第1章\n\n别处改过。"


def test_autosave_does_not_trigger_backfill_and_manual_save_does(client, monkeypatch, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    base = f"/api/novels/{novel['id']}"
    folder = _folder(data_dir, novel["id"])
    save_card(folder, _plan(1))
    write_shared_file(folder, "章节/第1章.md", "# 第1章 启程\n\n旧正文。", "用户", "写入")
    item = list_chapters(folder)["chapters"][0]
    monkeypatch.setattr(orchestrator, "ensure_llm_ready", lambda *args, **kwargs: None)
    calls = []

    def fake_schedule(folder_arg, relative, **kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr(chapter_backfill, "schedule", fake_schedule)

    saved = client.put(base + "/chapters/content", headers=headers, json={
        "path": item["path"], "content": "# 第1章 启程\n\n自动保存的正文。",
        "base_mtime": item["mtime"], "base_content": "# 第1章 启程\n\n旧正文。", "autosave": True,
    })
    assert saved.status_code == 200
    assert calls == []

    updated = list_chapters(folder)["chapters"][0]
    manual = client.put(base + "/chapters/content", headers=headers, json={
        "path": item["path"], "content": "# 第1章 启程\n\n手动保存的正文。",
        "base_mtime": updated["mtime"], "base_content": "# 第1章 启程\n\n自动保存的正文。",
    })
    assert manual.status_code == 200
    assert len(calls) == 1
    assert set(calls[0]) == {"session_factory", "fernet", "user_id"}


def test_backfill_cooldown_merges_rapid_saves_into_one_call(client, monkeypatch, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    folder = _folder(data_dir, novel["id"])
    save_card(folder, _plan(1))
    write_shared_file(folder, "章节/第1章.md", "# 第1章 启程\n\n第一版。", "用户", "写入")
    monkeypatch.setattr(orchestrator, "ensure_llm_ready", lambda *args, **kwargs: None)
    monkeypatch.setattr(chapter_backfill, "MIN_INTERVAL_SECONDS", 1.2)
    calls = {"count": 0, "prompts": []}

    def complete(*args, **kwargs):
        calls["count"] += 1
        messages = args[3] if len(args) > 3 else kwargs.get("messages")
        calls["prompts"].append(messages[-1]["content"])
        return json.dumps({"goal_outcome": "达成：找到线索", "conflict_outcome": "解决", "foreshadowing_outcome": ["F1 已埋"]},
                          ensure_ascii=False)

    monkeypatch.setattr(orchestrator, "complete_for_user", complete)
    state = client.app.state

    def wait_for(text: str, timeout: float = 6.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            card = load_card(folder, 1)
            if card and card.get("status") == "draft" and card.get("body_digest") == digest(text):
                return card
            time.sleep(0.02)
        raise AssertionError("核对未在预期时间内完成")

    first = chapter_backfill.schedule(
        folder, "章节/第1章.md", session_factory=state.session_factory, fernet=state.fernet,
        user_id="user", delay=0,
    )
    assert first is True
    wait_for("# 第1章 启程\n\n第一版。")
    assert calls["count"] == 1
    key = chapter_backfill._key(folder, 1)
    deadline = time.time() + 2
    started = None
    while time.time() < deadline:
        with chapter_backfill._jobs_lock:
            started = chapter_backfill._last_run.get(key)
        if started is not None:
            break
        time.sleep(0.01)
    assert started is not None

    write_shared_file(folder, "章节/第1章.md", "# 第1章 启程\n\n第二版。", "用户", "写入")
    chapter_backfill.schedule(
        folder, "章节/第1章.md", session_factory=state.session_factory, fernet=state.fernet,
        user_id="user", delay=0,
    )
    time.sleep(0.3)
    assert calls["count"] == 1, "核对间隔内不应再次调用模型"
    wait_for("# 第1章 启程\n\n第二版。")
    assert calls["count"] == 2
    assert time.monotonic() - started >= 1.1
    assert "第二版" in calls["prompts"][1]


def test_frontend_writing_experience_and_styles():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    worker = (WEB / "sw.js").read_text(encoding="utf-8")
    for text in (
        "function splitChapterContent", "function composeChapterContent", "chapter-title-input",
        'id="new-chapter"', "openChapterCreateDialog", "openChapterRenameDialog", "deleteChapterFile",
        "/chapters/rename", "autosave: true", "AUTOSAVE_DELAY_MS", "event.ctrlKey",
        "focus-mode", "editor-prefs", "readLocalDraft", "writeLocalDraft", "flushChapterCheck",
        "beforeunload",
    ):
        assert text in script, text
    for text in (".editor-prefs", "body.focus-mode", ".chapter-title-input", ".chapter-editor.paper-paper",
                 "body.focus-mode .sidebar"):
        assert text in css, text
    assert "flex-direction: row" not in css
    assert "window.confirm" not in script
    assert "novel-assistant-v50" in worker
