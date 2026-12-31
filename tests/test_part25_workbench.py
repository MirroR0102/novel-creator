from pathlib import Path

from novel_assistant import chapter_backfill, conversations
from novel_assistant.studio import build_studio
from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


def _login(client, username="alice"):
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token, title="工作台"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _folder(data_dir: Path, novel_id: str) -> Path:
    return next((data_dir / "users").glob(f"*/novels/{novel_id}"))


def _stages(data: dict) -> dict:
    return {stage["id"]: stage for stage in data["workbench"]["pipeline"]}


def test_pipeline_marks_running_stages_from_agent_status(client, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    folder = _folder(data_dir, novel["id"])
    conversations.save_status(folder, "outline", status="running", progress="正在修订大纲", turn_id="t1")
    conversations.save_status(folder, "chapters", status="running", progress="正在生成第2章写作卡", turn_id="t2")
    conversations.save_status(folder, "review", status="running", progress="正在检查前后矛盾", turn_id="t3")

    data = client.get(f"/api/novels/{novel['id']}/studio", headers=auth_header(token)).json()
    stages = _stages(data)
    assert stages["outline"]["running"] is True
    assert stages["outline"]["progress"] == "正在修订大纲"
    assert stages["outline"]["status"] == "empty"
    assert stages["chapter_plan"]["running"] is True
    assert stages["chapter_plan"]["progress"] == "正在生成第2章写作卡"
    assert stages["chapters"]["running"] is False
    assert stages["chapters"]["progress"] == ""
    assert stages["review"]["running"] is True
    assert stages["review"]["progress"] == "正在检查前后矛盾"
    assert stages["world"]["running"] is False
    assert stages["characters"]["running"] is False
    assert data["workbench"]["active"] is True
    assert {item["agent_id"] for item in data["workbench"]["activity"]} == {"outline", "chapters", "review"}

    # 分章节写作在写正文时点亮「正文」而不是「章节计划」。
    conversations.save_status(folder, "chapters", status="running", progress="正在按确认的卡片撰写第2章", turn_id="t4")
    stages = _stages(client.get(f"/api/novels/{novel['id']}/studio", headers=auth_header(token)).json())
    assert stages["chapters"]["running"] is True
    assert stages["chapters"]["progress"] == "正在按确认的卡片撰写第2章"
    assert stages["chapter_plan"]["running"] is False
    assert stages["chapter_plan"]["progress"] == ""


def test_pipeline_lights_chapter_plan_while_backfill_running(data_dir: Path):
    from novel_assistant.workspace import bootstrap_novel

    folder = bootstrap_novel(data_dir, "u1", "n1", "工作台")
    keys = [chapter_backfill._key(folder, 1), chapter_backfill._key(folder, 4)]
    with chapter_backfill._jobs_lock:
        for key in keys:
            chapter_backfill._jobs[key] = {"pending": False}
    try:
        stages = _stages(build_studio(folder))
        assert stages["chapter_plan"]["running"] is True
        assert stages["chapter_plan"]["progress"] == "正在核对第1、4章实际结果"
        assert stages["chapters"]["running"] is False
        assert build_studio(folder)["workbench"]["active"] is True
    finally:
        with chapter_backfill._jobs_lock:
            for key in keys:
                chapter_backfill._jobs.pop(key, None)

    stages = _stages(build_studio(folder))
    assert stages["chapter_plan"]["running"] is False
    assert stages["chapter_plan"]["progress"] == ""
    assert build_studio(folder)["workbench"]["active"] is False


def test_pipeline_idle_keeps_stage_status_and_flags(client, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    data = client.get(f"/api/novels/{novel['id']}/studio", headers=auth_header(token)).json()
    stages = data["workbench"]["pipeline"]
    assert [stage["id"] for stage in stages] == [
        "outline",
        "world",
        "characters",
        "chapter_plan",
        "chapters",
        "review",
    ]
    assert [stage["status"] for stage in stages] == ["empty"] * 6
    assert all(stage["running"] is False and stage["progress"] == "" for stage in stages)
    assert data["workbench"]["active"] is False


def test_frontend_workbench_dynamic_pipeline_and_polling():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    for needle in (
        "function stopWorkbenchPolling",
        "function scheduleWorkbenchRefresh",
        "function workbenchSignature",
        "workbenchPollTimer",
        "workbenchSig",
        "scheduleWorkbenchRefresh(workbenchActive)",
        "stopWorkbenchPolling();",
        'class="pipeline-card ${escapeHtml(stage.status || "")}${running ? " running" : ""}"',
        'aria-busy="true"',
        "pipeline-live",
        "pipeline-progress",
        "workbenchActive",
        "实时更新中",
        "body.scrollTop = scrollTop",
        "const delay = active ? 2500 : 6000;",
        "if (workbenchSignature(fresh) !== state.workbenchSig) paintWorkbench(body, fresh);",
    ):
        assert needle in script
    css = (WEB / "app.css").read_text(encoding="utf-8")
    for needle in (
        ".pipeline-card.running",
        ".pipeline-card.running .pipeline-dot",
        ".pipeline-live",
        ".pipeline-progress",
        "@keyframes pipeline-pulse",
        "prefers-reduced-motion: reduce",
    ):
        assert needle in css
    assert "flex-direction: row" not in css
    worker = (WEB / "sw.js").read_text(encoding="utf-8")
    assert "novel-assistant-v45" in worker
