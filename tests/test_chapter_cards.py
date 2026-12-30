from concurrent.futures import ThreadPoolExecutor
import json
import threading
from pathlib import Path

import pytest

from novel_assistant import orchestrator
from novel_assistant.chapter_cards import (
    digest, execute_task, load_card, load_cards, save_card, task_preflight, validate_card,
)
from novel_assistant.chapters import list_chapters
from novel_assistant.llm_client import TurnCancelled
from novel_assistant.workspace import WorkspaceError, bootstrap_novel, read_for_agent, write_shared_file
from tests.conftest import auth_header, login, register, wait_for_chat


def plan(number=1, filename=None):
    return {"chapter": number, "filename": filename or f"章节/第{number}章.md", "title": "启程",
            "target_words": 1200, "goal": "寻找失踪者", "conflict": "封锁港口", "characters": ["林夏"],
            "foreshadowing": ["F1"], "scenes": ["码头相遇"], "status": "planned"}


def result():
    return {"goal_outcome": "达成：林夏突破封锁", "conflict_outcome": "获得通行证",
            "foreshadowing_outcome": ["F1 尚未回收"]}


@pytest.fixture()
def folder(tmp_path):
    return bootstrap_novel(tmp_path, "user", "novel", "测试")


def run(folder, action, responses, *, stop=None):
    card = load_card(folder, 1)
    task = task_preflight(folder, 1, action, card["revision"] if card else "")
    replies = iter(responses)
    return execute_task(folder, task, lambda messages: json.dumps(next(replies), ensure_ascii=False),
                        "大纲：寻找失踪者", lambda text: None, stop or (lambda: False))


def test_plan_confirm_write_and_actual_results_are_separate(folder):
    run(folder, "generate", [plan()])
    card = load_card(folder, 1)
    assert card["status"] == "planned"
    assert not (folder / card["filename"]).exists()
    assert list_chapters(folder)["cards"][0]["revision"] == card["revision"]
    assert "章节/第1章.card.json" in read_for_agent(folder, "测试")["files"]
    run(folder, "write", [{"content": "# 第1章 启程\n林夏突破封锁。"}, result()])
    saved = load_card(folder, 1)
    assert saved["status"] == "draft"
    assert saved["goal"] == card["goal"]
    assert saved["conflict"] == card["conflict"]
    assert saved["backfill"]["goal_outcome"] == result()["goal_outcome"]
    assert saved["backfill"]["words"] == list_chapters(folder)["chapters"][0]["words"]
    assert saved["body_digest"] == digest((folder / saved["filename"]).read_text(encoding="utf-8"))
    assert list_chapters(folder)["chapters"][0]["card"]["status"] == "draft"
    assert not (folder / "审稿报告.json").exists()
    with pytest.raises(WorkspaceError, match="正文已存在"):
        task_preflight(folder, 1, "write", saved["revision"])


@pytest.mark.parametrize("key,value", [("chapter", True), ("chapter", 2), ("target_words", True),
    ("target_words", 0), ("characters", "林夏"), ("scenes", [{}]), ("goal", ""), ("status", []),
    ("filename", "章节/../世界观.md"), ("filename", "章节/第2章.md"),
    ("filename", "章节/目录.md"), ("filename", "章节/子目录/第1章.md"),
    ("filename", "章节/C:第1章.md")])
def test_card_validation_rejects_invalid_structure(key, value):
    card = plan()
    card[key] = value
    with pytest.raises(WorkspaceError):
        validate_card(card, 1)


def test_invalid_generation_cannot_write_files(folder):
    bad = plan(filename="章节/第2章.md")
    bad["writes"] = [{"path": "世界观.md", "content": "替换"}]
    before = (folder / "世界观.md").read_text(encoding="utf-8")
    with pytest.raises(WorkspaceError):
        run(folder, "generate", [bad])
    assert load_cards(folder) == []
    assert (folder / "世界观.md").read_text(encoding="utf-8") == before


def test_card_generic_write_is_denied_and_revision_protects_changes(folder):
    with pytest.raises(WorkspaceError, match="只能通过章节卡任务"):
        write_shared_file(folder, "章节/第1章.card.json", json.dumps(plan()), "用户", "测试")
    run(folder, "generate", [plan()])
    old = load_card(folder, 1)
    changed = {**old, "goal": "更新计划"}
    save_card(folder, changed, revision=old["revision"])
    with pytest.raises(WorkspaceError, match="更新"):
        task_preflight(folder, 1, "write", old["revision"])
    with pytest.raises(WorkspaceError, match="更新"):
        save_card(folder, old, revision=old["revision"])
    with pytest.raises(WorkspaceError, match="已存在"):
        run(folder, "generate", [plan()])


def test_backfill_failure_preserves_body_and_retry_does_not_rewrite_it(folder):
    run(folder, "generate", [plan()])
    reply = run(folder, "write", [{"content": "# 第1章\n完整正文"}, {"summary": []}])
    assert "回填失败" in reply
    card = load_card(folder, 1)
    body = folder / card["filename"]
    before, mtime = body.read_text(encoding="utf-8"), body.stat().st_mtime_ns
    assert card["status"] == "backfill_failed"
    run(folder, "backfill", [result()])
    assert body.read_text(encoding="utf-8") == before
    assert body.stat().st_mtime_ns == mtime
    assert load_card(folder, 1)["status"] == "draft"
    write_shared_file(folder, card["filename"], "# 第1章\n修改后正文", "用户", "修改")
    assert load_card(folder, 1)["stale"] is True
    run(folder, "backfill", [result()])
    assert load_card(folder, 1)["stale"] is False


def test_existing_noncanonical_chapter_can_get_a_card_and_backfill(folder):
    filename = "章节/第一章 启程.md"
    write_shared_file(folder, filename, "# 第一章 启程\n旧正文", "用户", "旧章节")
    run(folder, "generate", [plan(filename=filename)])
    run(folder, "backfill", [result()])
    assert load_card(folder, 1)["filename"] == filename
    assert list_chapters(folder)["count"] == 1


def test_cancellation_before_write_preserves_confirmed_plan(folder):
    run(folder, "generate", [plan()])
    with pytest.raises(TurnCancelled):
        run(folder, "write", [{"content": "正文"}], stop=lambda: True)
    assert not (folder / "章节/第1章.md").exists()
    assert load_card(folder, 1)["status"] == "confirmed"


def test_cancellation_during_backfill_keeps_body_and_allows_retry(folder):
    run(folder, "generate", [plan()])
    count = 0

    def stopped():
        nonlocal count
        count += 1
        return count >= 4

    with pytest.raises(TurnCancelled):
        run(folder, "write", [{"content": "# 第1章\n正文保留"}], stop=stopped)
    assert (folder / "章节/第1章.md").is_file()
    assert load_card(folder, 1)["status"] == "backfill_failed"
    run(folder, "backfill", [result()])
    assert load_card(folder, 1)["status"] == "draft"


def test_backfill_discards_result_for_changed_body_and_checks_latest(folder):
    run(folder, "generate", [plan()])
    write_shared_file(folder, "章节/第1章.md", "原正文", "用户", "写入")
    card = load_card(folder, 1)
    calls = {"count": 0}

    def complete(messages):
        calls["count"] += 1
        if calls["count"] == 1:
            write_shared_file(folder, card["filename"], "另一个智能体改后的正文", "世界观", "改写")
            return json.dumps({**result(), "goal_outcome": "旧正文结果"}, ensure_ascii=False)
        assert "另一个智能体改后的正文" in messages[-1]["content"]
        return json.dumps({**result(), "goal_outcome": "新正文结果"}, ensure_ascii=False)

    reply = execute_task(folder, task_preflight(folder, 1, "backfill", card["revision"]), complete,
                         "资料", lambda _: None, lambda: False)
    assert "已核对" in reply
    saved = load_card(folder, 1)
    assert saved["status"] == "draft"
    assert saved["backfill"]["goal_outcome"] == "新正文结果"
    assert saved["body_digest"] == digest((folder / saved["filename"]).read_text(encoding="utf-8"))
    assert calls["count"] == 2


def api_setup(client, monkeypatch):
    register(client, "alice")
    token = login(client, "alice").json()["access_token"]
    novel = client.post("/api/novels", headers=auth_header(token), json={"title": "章节卡测试"}).json()
    monkeypatch.setattr(orchestrator, "ensure_llm_ready", lambda *args, **kwargs: None)
    return token, novel["id"]


def test_card_api_runs_in_background_and_exposes_validated_card(client, monkeypatch):
    token, novel_id = api_setup(client, monkeypatch)
    headers = auth_header(token)
    base = f"/api/novels/{novel_id}"
    replies = iter([plan(), {"content": "# 第1章\n林夏突破封锁。"}, result()])
    monkeypatch.setattr(orchestrator, "complete_for_user", lambda *args, **kwargs: json.dumps(next(replies), ensure_ascii=False))
    response = client.post(base + "/studio/chapters/1/card", headers=headers)
    assert response.status_code == 202
    assert response.json()["turn_id"]
    assert wait_for_chat(client, token, novel_id, "chapters")["status"] == "done"
    info = client.get(base + "/chapters", headers=headers).json()
    assert info["count"] == 0
    card = info["cards"][0]
    assert card["status"] == "planned"
    assert client.post(base + "/studio/chapters/1/card", headers=headers).status_code == 409
    assert client.post(base + "/studio/chapters/1/card/write", headers=headers, json={"revision": "a" * 64}).status_code == 409
    response = client.post(base + "/studio/chapters/1/card/write", headers=headers, json={"revision": card["revision"]})
    assert response.status_code == 202
    assert wait_for_chat(client, token, novel_id, "chapters")["status"] == "done"
    info = client.get(base + "/chapters", headers=headers).json()
    assert info["chapters"][0]["card"]["backfill"]["goal_outcome"] == result()["goal_outcome"]
    studio = client.get(base + "/studio", headers=headers).json()
    assert studio["workbench"]["chapters"][0]["status"] == "draft"
    assert client.put(base + "/files/章节/第1章.card.json", headers=headers, json={"content": json.dumps(plan()), "summary": "绕过章节卡任务"}).status_code == 400


def test_card_api_auth_validation_busy_and_cancel(client, monkeypatch):
    token, novel_id = api_setup(client, monkeypatch)
    base = f"/api/novels/{novel_id}/studio/chapters"
    assert client.post(base + "/1/card").status_code == 401
    register(client, "bob")
    bob = login(client, "bob").json()["access_token"]
    assert client.post(base + "/1/card", headers=auth_header(bob)).status_code == 404
    assert client.post(base + "/0/card", headers=auth_header(token)).status_code == 400
    gate, release = threading.Event(), threading.Event()

    def blocked(*args, **kwargs):
        gate.set()
        assert release.wait(10)
        return json.dumps(plan(), ensure_ascii=False)

    monkeypatch.setattr(orchestrator, "complete_for_user", blocked)
    response = client.post(base + "/1/card", headers=auth_header(token))
    assert response.status_code == 202
    try:
        assert gate.wait(5)
        assert client.post(base + "/2/card", headers=auth_header(token)).status_code == 409
        stopped = client.post(f"/api/novels/{novel_id}/chat/chapters/stop", headers=auth_header(token),
                              json={"turn_id": response.json()["turn_id"]})
        assert stopped.status_code == 200
    finally:
        release.set()
    assert wait_for_chat(client, token, novel_id, "chapters")["status"] == "cancelled"
    assert client.get(f"/api/novels/{novel_id}/chapters", headers=auth_header(token)).json()["cards"] == []


def test_card_api_reports_invalid_generation_without_writes(client, monkeypatch):
    token, novel_id = api_setup(client, monkeypatch)
    monkeypatch.setattr(orchestrator, "complete_for_user", lambda *args, **kwargs: '{"writes":[]}')
    assert client.post(f"/api/novels/{novel_id}/studio/chapters/1/card", headers=auth_header(token)).status_code == 202
    done = wait_for_chat(client, token, novel_id, "chapters")
    assert done["status"] == "error"
    assert client.get(f"/api/novels/{novel_id}/chapters", headers=auth_header(token)).json()["cards"] == []


def test_frontend_card_controls_and_safe_rendering():
    script = (Path(__file__).resolve().parents[1] / "src/novel_assistant/web/app.js").read_text(encoding="utf-8")
    for text in ("startChapterCardTask", "chapterCardHtml", "bindChapterCards", "写前计划", "计划核对",
                 "确认并开始写作", "重新核对", "reader-generate-card", "card.revision", "scheduleChapterRefresh"):
        assert text in script
    assert "回填实际结果 / 重试" not in script
    assert "escapeHtml(card.title)" in script


def test_concurrent_creation_only_saves_one_plan(folder):
    def create(index):
        try:
            save_card(folder, {**plan(), "goal": f"计划{index}"}, create=True)
            return True
        except WorkspaceError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        saved = list(pool.map(create, range(2)))
    assert sum(saved) == 1
    assert len(load_cards(folder)) == 1


def test_provider_error_during_backfill_preserves_body(folder):
    from novel_assistant.llm_client import LlmError

    run(folder, "generate", [plan()])
    card = load_card(folder, 1)
    calls = 0

    def complete(messages):
        nonlocal calls
        calls += 1
        if calls == 1:
            return json.dumps({"content": "# 第1章\n完整正文"}, ensure_ascii=False)
        raise LlmError("provider_error", "服务商暂时失败")

    reply = execute_task(folder, task_preflight(folder, 1, "write", card["revision"]), complete,
                         "资料", lambda _: None, lambda: False)
    assert "回填失败" in reply
    assert (folder / card["filename"]).read_text(encoding="utf-8") == "# 第1章\n完整正文"
    assert load_card(folder, 1)["status"] == "backfill_failed"


def test_invalid_backfill_and_generation_do_not_apply_model_writes(folder):
    card = plan()
    card["writes"] = [{"path": "世界观.md", "content": "覆盖世界观"}]
    card["backfill"] = result()
    card["status"] = "reviewed"
    before = (folder / "世界观.md").read_text(encoding="utf-8")
    run(folder, "generate", [card])
    saved = load_card(folder, 1)
    assert saved["status"] == "planned"
    assert "backfill" not in saved
    assert (folder / "世界观.md").read_text(encoding="utf-8") == before


def test_existing_card_blocks_legacy_continue_and_old_prompt_gets_current_rules(client, monkeypatch):
    token, novel_id = api_setup(client, monkeypatch)
    monkeypatch.setattr(orchestrator, "complete_for_user", lambda *args, **kwargs: json.dumps(plan(), ensure_ascii=False))
    base = f"/api/novels/{novel_id}"
    assert client.post(base + "/studio/chapters/1/card", headers=auth_header(token)).status_code == 202
    assert wait_for_chat(client, token, novel_id, "chapters")["status"] == "done"
    response = client.post(base + "/chapters/next", headers=auth_header(token))
    assert response.status_code == 409
    assert "确认" in response.json()["detail"]
    agent = orchestrator._find_agent({"agents": [{"id": "chapters", "prompt": "旧版自定义规则"}]}, "chapters")
    assert agent["prompt"].startswith("旧版自定义规则")
    assert "专用后台任务" in agent["prompt"]


def test_missing_model_is_mapped_before_accepting_card_job(client, monkeypatch):
    from novel_assistant.llm_client import LlmError

    token, novel_id = api_setup(client, monkeypatch)

    def unavailable(*args, **kwargs):
        raise LlmError("missing_settings", "请先配置大模型")

    monkeypatch.setattr(orchestrator, "ensure_llm_ready", unavailable)
    response = client.post(f"/api/novels/{novel_id}/studio/chapters/1/card", headers=auth_header(token))
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "missing_settings"
    history = client.get(f"/api/novels/{novel_id}/chat/chapters", headers=auth_header(token)).json()
    assert history["messages"] == []
