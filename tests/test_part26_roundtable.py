import json
import time
from pathlib import Path

from novel_assistant import orchestrator, roundtable
from novel_assistant.conversations import save_status
from novel_assistant.llm_client import TurnCancelled
from novel_assistant.routers import novels as novels_router
from novel_assistant.studio import build_studio
from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


def _login(client, username="alice"):
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token, title="圆桌"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _folder(data_dir: Path, novel_id: str) -> Path:
    return next((data_dir / "users").glob(f"*/novels/{novel_id}"))


def _patch_llm(monkeypatch, complete):
    monkeypatch.setattr(novels_router, "ensure_llm_ready", lambda *args, **kwargs: None)
    monkeypatch.setattr(orchestrator, "ensure_llm_ready", lambda *args, **kwargs: None)
    monkeypatch.setattr(orchestrator, "_context_plan", lambda *args, **kwargs: ("共享资料内容", 1000))
    monkeypatch.setattr(orchestrator, "complete_for_user", complete)


def _wait_state(client, headers, base, predicate, timeout=6.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(base + "/roundtable", headers=headers).json()
        if predicate(last):
            return last
        time.sleep(0.05)
    raise AssertionError(f"等待圆桌会议状态超时：{json.dumps(last, ensure_ascii=False)[:500]}")


def test_roundtable_runs_rounds_and_saves_summary(client, monkeypatch, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    base = f"/api/novels/{novel['id']}"
    calls = []

    def complete(db, fernet, user_id, messages, **kwargs):
        calls.append(messages)
        system = messages[0]["content"]
        if "圆桌会议主持人" in system:
            return json.dumps(
                {
                    "conclusion": "动机成立，但需要补一段动机铺垫。",
                    "consensus": ["主角动机成立"],
                    "disagreements": ["是否新增配角"],
                    "actions": ["在第2章补一段回忆"],
                },
                ensure_ascii=False,
            )
        return f"发言{len(calls)}：从职责出发给出建议。"

    _patch_llm(monkeypatch, complete)
    started = client.post(
        base + "/roundtable",
        headers=headers,
        json={"topic": "  第3章动机  ", "agents": ["outline", "characters"], "rounds": 2},
    )
    assert started.status_code == 202
    session_id = started.json()["session_id"]
    assert session_id.startswith("rt-")

    state = _wait_state(client, headers, base, lambda data: not data["running"] and data["session"]["id"] == session_id)
    session = state["session"]
    assert session["topic"] == "第3章动机"
    assert session["rounds"] == 2
    assert [item["name"] for item in session["participants"]] == ["大纲", "人物设定"]
    assert session["status"] == "done"
    assert [(item["round"], item["agent_id"]) for item in session["statements"]] == [
        (1, "outline"),
        (1, "characters"),
        (2, "outline"),
        (2, "characters"),
    ]
    assert all(item["content"].startswith("发言") for item in session["statements"])
    assert session["summary"] == {
        "conclusion": "动机成立，但需要补一段动机铺垫。",
        "consensus": ["主角动机成立"],
        "disagreements": ["是否新增配角"],
        "actions": ["在第2章补一段回忆"],
    }
    # 2 轮 × 2 人 + 1 次主持总结
    assert len(calls) == 5
    assert "第3章动机" in calls[0][1]["content"]
    assert "共享资料内容" in calls[0][1]["content"]
    assert "第 1 轮" in calls[0][1]["content"]
    assert "发言1" in calls[2][1]["content"]
    assert "这是最后一轮" in calls[3][1]["content"]

    changelog = client.get(base + "/files/改动记录.md", headers=headers).json()["content"]
    assert "圆桌会议：第3章动机" in changelog


def test_roundtable_validation_and_busy(client, monkeypatch, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    base = f"/api/novels/{novel['id']}"
    folder = _folder(data_dir, novel["id"])
    monkeypatch.setattr(novels_router, "ensure_llm_ready", lambda *args, **kwargs: None)

    assert client.post(base + "/roundtable", headers=headers, json={"topic": "", "agents": ["outline", "world"]}).status_code == 422
    assert client.post(base + "/roundtable", headers=headers, json={"topic": "   ", "agents": ["outline", "world"]}).status_code == 422
    assert client.post(base + "/roundtable", headers=headers, json={"topic": "议题", "agents": ["outline"]}).status_code == 422
    assert (
        client.post(base + "/roundtable", headers=headers, json={"topic": "议题", "agents": ["outline", "world"], "rounds": 4}).status_code
        == 422
    )
    unknown = client.post(base + "/roundtable", headers=headers, json={"topic": "议题", "agents": ["outline", "nope"]})
    assert unknown.status_code == 400
    assert "nope" in unknown.json()["detail"]

    save_status(folder, roundtable.STATUS_AGENT_ID, status="running", progress="第1轮 · 大纲 发言中", turn_id="busy-turn")
    busy = client.post(base + "/roundtable", headers=headers, json={"topic": "议题", "agents": ["outline", "world"]})
    assert busy.status_code == 409
    save_status(folder, roundtable.STATUS_AGENT_ID, status="done", progress="", turn_id="busy-turn")

    state = client.get(base + "/roundtable", headers=headers).json()
    assert state["running"] is False
    assert [item["id"] for item in state["agents"]] == ["outline", "world", "characters", "chapters", "review"]
    assert state["limits"]["max_rounds"] == 3


def test_roundtable_stop_marks_session_cancelled(client, monkeypatch, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    base = f"/api/novels/{novel['id']}"

    def slow(db, fernet, user_id, messages, **kwargs):
        should_stop = kwargs.get("should_stop")
        deadline = time.time() + 5
        while time.time() < deadline:
            if should_stop and should_stop():
                raise TurnCancelled()
            time.sleep(0.02)
        return "迟迟未停"

    _patch_llm(monkeypatch, slow)
    started = client.post(base + "/roundtable", headers=headers, json={"topic": "停一下", "agents": ["outline", "world"], "rounds": 1})
    assert started.status_code == 202
    session_id = started.json()["session_id"]
    _wait_state(client, headers, base, lambda data: data["running"] and data["session"]["id"] == session_id)

    stopped = client.post(base + "/roundtable/stop", headers=headers)
    assert stopped.status_code == 200
    assert stopped.json() == {"stopped": True}
    state = _wait_state(
        client, headers, base, lambda data: not data["running"] and data["session"]["status"] == "cancelled"
    )
    assert state["session"]["error"] == "会议已被停止。"
    assert state["session"]["statements"] == []
    assert client.post(base + "/roundtable/stop", headers=headers).json() == {"stopped": False}


def test_roundtable_stale_session_is_reconciled_and_workbench_shows_activity(client, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    headers = auth_header(token)
    base = f"/api/novels/{novel['id']}"
    folder = _folder(data_dir, novel["id"])

    # 模拟服务重启：状态文件已不是 running，但会议记录仍停在 running。
    (folder / "圆桌").mkdir(parents=True, exist_ok=True)
    (folder / "圆桌" / "会议.json").write_text(
        json.dumps(
            {
                "sessions": [
                    {
                        "id": "rt-stale",
                        "topic": "中断的会议",
                        "created_at": "2026-12-30 10:00:00",
                        "rounds": 1,
                        "participants": [{"id": "outline", "name": "大纲"}],
                        "status": "running",
                        "progress": "第1轮 · 大纲 发言中",
                        "error": "",
                        "statements": [],
                        "summary": None,
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    state = client.get(base + "/roundtable", headers=headers).json()
    assert state["running"] is False
    assert state["session"]["status"] == "interrupted"
    assert "中断" in state["session"]["error"]

    save_status(folder, roundtable.STATUS_AGENT_ID, status="running", progress="第1轮 · 大纲 发言中", turn_id="t1")
    activity = build_studio(folder)["workbench"]["activity"]
    assert {"agent_id": "roundtable", "name": "圆桌会议", "progress": "第1轮 · 大纲 发言中"} in activity
    save_status(folder, roundtable.STATUS_AGENT_ID, status="done", progress="", turn_id="t1")
    assert all(item["agent_id"] != "roundtable" for item in build_studio(folder)["workbench"]["activity"])


def test_frontend_roundtable_page_and_styles():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    for needle in (
        'roundtableBtn.textContent = "圆桌会议"',
        'state.view === "roundtable"',
        'title: "圆桌会议"',
        "function renderRoundtable",
        "function paintRoundtable",
        "function scheduleRoundtableRefresh",
        "function stopRoundtablePolling",
        "function roundtableSignature",
        "roundtablePollTimer",
        "/roundtable",
        "/roundtable/stop",
        "rt-agent-check",
        "data-rt-session",
        "data-rt-body",
        "会议纪要",
        "rt-stop",
    ):
        assert needle in script
    css = (WEB / "app.css").read_text(encoding="utf-8")
    for needle in (
        ".rt-page",
        ".rt-form",
        ".rt-agents",
        ".rt-agent",
        ".rt-running",
        ".rt-detail",
        ".rt-statement",
        ".rt-summary",
        ".rt-summary-grid",
        ".rt-session",
    ):
        assert needle in css
    assert "flex-direction: row" not in css
    worker = (WEB / "sw.js").read_text(encoding="utf-8")
    assert "novel-assistant-v41" in worker
