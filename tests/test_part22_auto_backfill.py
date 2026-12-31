import json
import time
from pathlib import Path

from novel_assistant import chapter_backfill, orchestrator
from novel_assistant.chapter_cards import digest, load_card, save_card
from novel_assistant.chapters import list_chapters
from novel_assistant.workspace import write_shared_file
from tests.conftest import auth_header, login, register, wait_for_chat

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


def _plan(number=1):
    return {
        "chapter": number,
        "filename": f"章节/第{number}章.md",
        "title": "启程",
        "target_words": 1200,
        "goal": "寻找失踪者",
        "conflict": "封锁港口",
        "characters": ["林夏"],
        "foreshadowing": ["F1"],
        "scenes": ["码头相遇"],
        "status": "planned",
    }


def _result(goal="达成：林夏找到线索"):
    return {"goal_outcome": goal, "conflict_outcome": "拿到通行证", "foreshadowing_outcome": ["F1 已埋"]}


def _wait_card(folder, predicate, timeout=6.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = load_card(folder, 1)
        if last is not None and predicate(last):
            return last
        time.sleep(0.02)
    raise AssertionError(f"等待章节卡状态超时：{last}")


def _setup(client, monkeypatch, data_dir, *, with_card=True):
    register(client, "alice")
    token = login(client, "alice").json()["access_token"]
    headers = auth_header(token)
    novel = client.post("/api/novels", headers=headers, json={"title": "自动核对"}).json()
    folder = next((data_dir / "users").glob(f"*/novels/{novel['id']}"))
    monkeypatch.setattr(orchestrator, "ensure_llm_ready", lambda *args, **kwargs: None)
    monkeypatch.setattr(chapter_backfill, "DEBOUNCE_SECONDS", 0)
    monkeypatch.setattr(chapter_backfill, "RETRY_DELAY_SECONDS", 0)
    monkeypatch.setattr(chapter_backfill, "MIN_INTERVAL_SECONDS", 0.3)
    if with_card:
        save_card(folder, _plan())
    write_shared_file(folder, "大纲.md", "测试大纲：林夏追查失踪者。", "用户", "写入大纲")
    write_shared_file(folder, "章节/第1章.md", "# 第1章 启程\n最初的正文。", "用户", "写入正文")
    return token, novel["id"], headers, folder


def _save(client, headers, novel_id, folder, content):
    chapter = next(item for item in list_chapters(folder)["chapters"] if item["path"] == "章节/第1章.md")
    return client.put(
        f"/api/novels/{novel_id}/chapters/content",
        headers=headers,
        json={"path": "章节/第1章.md", "content": content, "base_mtime": chapter["mtime"]},
    )


def test_save_triggers_auto_backfill_with_shared_context(client, monkeypatch, data_dir: Path):
    token, novel_id, headers, folder = _setup(client, monkeypatch, data_dir)
    prompts = []

    def complete(*args, **kwargs):
        prompts.append(args[3] if len(args) > 3 else kwargs.get("messages"))
        return json.dumps(_result(), ensure_ascii=False)

    monkeypatch.setattr(orchestrator, "complete_for_user", complete)
    response = _save(client, headers, novel_id, folder, "# 第1章 启程\n林夏在码头找到线索。")
    assert response.status_code == 200
    card = _wait_card(folder, lambda item: item["status"] == "draft" and item.get("backfill"))
    assert card["backfill"]["goal_outcome"] == "达成：林夏找到线索"
    assert card["backfill"]["words"] > 0
    assert card["body_digest"] == digest("# 第1章 启程\n林夏在码头找到线索。")
    assert len(prompts) == 1
    user_prompt = prompts[0][-1]["content"]
    assert "测试大纲：林夏追查失踪者。" in user_prompt
    assert "goal_outcome" in user_prompt
    assert "林夏在码头找到线索" in user_prompt

    # 内容没变时再次保存，不重复调用模型。
    assert _save(client, headers, novel_id, folder, "# 第1章 启程\n林夏在码头找到线索。").status_code == 200
    time.sleep(0.15)
    assert len(prompts) == 1

    # 正文变化后再次自动核对。
    assert _save(client, headers, novel_id, folder, "# 第1章 启程\n林夏拿到了通行证。").status_code == 200
    _wait_card(folder, lambda item: item.get("backfill") and item["body_digest"] == digest("# 第1章 启程\n林夏拿到了通行证。"))
    assert len(prompts) == 2


def test_manual_writing_without_card_never_calls_model(client, monkeypatch, data_dir: Path):
    token, novel_id, headers, folder = _setup(client, monkeypatch, data_dir, with_card=False)
    calls = {"count": 0}

    def complete(*args, **kwargs):
        calls["count"] += 1
        return json.dumps(_result(), ensure_ascii=False)

    monkeypatch.setattr(orchestrator, "complete_for_user", complete)
    response = _save(client, headers, novel_id, folder, "# 第1章 启程\n用户自己写的正文。")
    assert response.status_code == 200
    time.sleep(0.2)
    assert calls["count"] == 0
    assert not (folder / "章节" / "第1章.card.json").exists()


def test_three_failures_show_retry_and_manual_retry_recovers(client, monkeypatch, data_dir: Path):
    token, novel_id, headers, folder = _setup(client, monkeypatch, data_dir)
    calls = {"count": 0}

    def broken(*args, **kwargs):
        calls["count"] += 1
        return "这不是 JSON"

    monkeypatch.setattr(orchestrator, "complete_for_user", broken)
    assert _save(client, headers, novel_id, folder, "# 第1章 启程\n需要核对的新正文。").status_code == 200
    failed = _wait_card(folder, lambda item: item["status"] == "backfill_failed")
    assert calls["count"] == 3
    assert "重新核对" in failed["error"]
    assert failed["last_failed_digest"] == digest("# 第1章 启程\n需要核对的新正文。")

    # 同一份正文再次保存不会自动重跑，避免死循环；按钮只在这时出现。
    assert _save(client, headers, novel_id, folder, "# 第1章 启程\n需要核对的新正文。").status_code == 200
    time.sleep(0.2)
    assert calls["count"] == 3

    monkeypatch.setattr(
        orchestrator,
        "complete_for_user",
        lambda *args, **kwargs: json.dumps(_result("部分达成：找到线索"), ensure_ascii=False),
    )
    response = client.post(
        f"/api/novels/{novel_id}/studio/chapters/1/card/backfill",
        headers=headers,
        json={"revision": failed["revision"]},
    )
    assert response.status_code == 202
    assert wait_for_chat(client, token, novel_id, "chapters")["status"] == "done"
    recovered = load_card(folder, 1)
    assert recovered["status"] == "draft"
    assert recovered["backfill"]["goal_outcome"] == "部分达成：找到线索"
    assert "last_failed_digest" not in recovered


def test_retry_then_success_on_third_attempt(client, monkeypatch, data_dir: Path):
    token, novel_id, headers, folder = _setup(client, monkeypatch, data_dir)
    calls = {"count": 0}

    def flaky(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] < 3:
            raise RuntimeError("临时失败")
        return json.dumps(_result(), ensure_ascii=False)

    monkeypatch.setattr(orchestrator, "complete_for_user", flaky)
    assert _save(client, headers, novel_id, folder, "# 第1章 启程\n第三次才成功的正文。").status_code == 200
    card = _wait_card(folder, lambda item: item["status"] == "draft" and item.get("backfill"))
    assert calls["count"] == 3
    assert card["backfill"]["goal_outcome"] == "达成：林夏找到线索"


def test_rapid_saves_are_coalesced(client, monkeypatch, data_dir: Path):
    token, novel_id, headers, folder = _setup(client, monkeypatch, data_dir)
    monkeypatch.setattr(chapter_backfill, "DEBOUNCE_SECONDS", 0.15)
    calls = {"count": 0, "contents": []}

    def complete(*args, **kwargs):
        calls["count"] += 1
        calls["contents"].append(args[3][-1]["content"] if len(args) > 3 else kwargs["messages"][-1]["content"])
        return json.dumps(_result(), ensure_ascii=False)

    monkeypatch.setattr(orchestrator, "complete_for_user", complete)
    assert _save(client, headers, novel_id, folder, "# 第1章\n第一版正文。").status_code == 200
    assert _save(client, headers, novel_id, folder, "# 第1章\n第二版正文。").status_code == 200
    card = _wait_card(folder, lambda item: item["status"] == "draft" and item.get("backfill"))
    time.sleep(0.1)
    assert card["body_digest"] == digest("# 第1章\n第二版正文。")
    assert calls["count"] == 1
    assert "第二版正文" in calls["contents"][0]


def test_frontend_only_shows_retry_after_failed_and_polls_status():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert "回填实际结果 / 重试" not in script
    assert 'const canRetry = card.status === "backfill_failed"' in script
    assert 'if (card.status !== "backfill_failed") {' in script
    assert "重新核对" in script
    assert "scheduleChapterRefresh" in script
    assert "正在自动核对正文" in script
    assert "novel-assistant-v45" in (WEB / "sw.js").read_text(encoding="utf-8")
