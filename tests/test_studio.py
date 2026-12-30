import importlib.util
import os
import time
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"
_spec = importlib.util.spec_from_file_location(
    "seed_demo_novel", ROOT / "scripts" / "seed_demo_novel.py"
)
seed_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_module)


def _demo_client(client) -> tuple[str, str]:
    token = login(client, "demo", "demo12345").json()["access_token"]
    novels = client.get("/api/novels", headers=auth_header(token)).json()
    return token, novels[0]["id"]


def test_studio_returns_workbench_and_setting_center(data_dir: Path):
    info = seed_module.seed(data_dir, "demo", "demo12345")
    from novel_assistant.main import create_app

    with TestClient(create_app()) as client:
        token, novel_id = _demo_client(client)
        response = client.get(f"/api/novels/{novel_id}/studio", headers=auth_header(token))
        assert response.status_code == 200
        data = response.json()

        counts = data["workbench"]["counts"]
        assert counts["chapter_count"] == 4
        assert counts["planned_count"] == 1
        assert counts["card_count"] == 5
        assert counts["character_count"] == 6
        assert counts["event_count"] == 7
        assert counts["foreshadowing_total"] == 5
        assert counts["foreshadowing_open"] == 4
        assert counts["issue_total"] == 4
        assert counts["issue_open"] == 3

        pipeline = {stage["id"]: stage for stage in data["workbench"]["pipeline"]}
        assert [stage["id"] for stage in data["workbench"]["pipeline"]] == [
            "outline",
            "world",
            "characters",
            "chapter_plan",
            "chapters",
            "review",
        ]
        assert all(stage["status"] == "done" for stage in pipeline.values())
        assert pipeline["chapter_plan"]["summary"] == "5 张章节卡（1 章待写）"
        assert "3 条待处理" in pipeline["review"]["summary"]

        chapters = data["workbench"]["chapters"]
        assert [(item["number"], item["status"], item["has_file"]) for item in chapters] == [
            (1, "reviewed", True),
            (2, "reviewed", True),
            (3, "reviewed", True),
            (4, "draft", True),
            (5, "planned", False),
        ]
        assert chapters[4]["card"]["goal"].startswith("陈怀安察觉调查")

        changes = data["workbench"]["recent_changes"]
        assert changes and changes[0]["actor"] == "审稿"
        assert any(change["actor"] == "分章节写作" for change in changes)

        characters = data["characters"]
        assert characters["available"] is True
        assert characters["stale"] is False
        assert len(characters["items"]) == 6
        shen_wu = next(item for item in characters["items"] if item["name"] == "沈雾")
        assert [appearance["number"] for appearance in shen_wu["appearances"]] == [1, 2, 3, 4]
        assert len(characters["relationships"]) == 6

        assert data["world"]["available"] is True
        assert len(data["world"]["sections"]) == 5
        assert len(data["world"]["facts"]) == 4
        assert data["timeline"]["available"] is True
        assert len(data["timeline"]["events"]) == 7
        assert data["foreshadowing"]["available"] is True
        assert len(data["foreshadowing"]["items"]) == 5
        assert data["review"]["available"] is True
        assert data["review"]["summary"] == {
            "total": 4,
            "open": 3,
            "fixed": 1,
            "ignored": 0,
            "errors": 1,
            "warnings": 2,
            "suggestions": 1,
        }
        assert data["review"]["issues"][0]["id"] == "R-001"
        assert data["workbench"]["activity"] == []


def test_studio_activity_stale_flags_and_isolated_access(data_dir: Path):
    info = seed_module.seed(data_dir, "demo", "demo12345")
    folder = Path(info["folder"])
    from novel_assistant import conversations
    from novel_assistant.main import create_app

    # 设定 Markdown 比结构化 JSON 新时提示可能过期。
    future = time.time() + 5
    os.utime(folder / "人物设定.md", (future, future))

    with TestClient(create_app()) as client:
        # 服务启动时会把 running 状态改成 interrupted，所以在应用创建后再写入运行中状态。
        conversations.save_status(folder, "main", status="running", progress="正在生成…", turn_id="turn-1")
        token, novel_id = _demo_client(client)
        data = client.get(f"/api/novels/{novel_id}/studio", headers=auth_header(token)).json()
        assert data["characters"]["stale"] is True
        assert data["world"]["stale"] is False
        activity = data["workbench"]["activity"]
        assert len(activity) == 1
        assert activity[0]["agent_id"] == "main"
        assert activity[0]["progress"] == "正在生成…"

        url = f"/api/novels/{novel_id}/studio"
        assert client.get(url).status_code == 401
        register(client, "bob")
        bob_token = login(client, "bob").json()["access_token"]
        assert client.get(url, headers=auth_header(bob_token)).status_code == 404


def test_studio_works_for_novel_without_structured_files(client):
    register(client, "alice")
    token = login(client, "alice").json()["access_token"]
    novel = client.post("/api/novels", json={"title": "空白小说"}, headers=auth_header(token)).json()
    response = client.get(f"/api/novels/{novel['id']}/studio", headers=auth_header(token))
    assert response.status_code == 200
    data = response.json()
    assert data["workbench"]["counts"]["chapter_count"] == 0
    assert data["workbench"]["counts"]["issue_open"] == 0
    assert [stage["status"] for stage in data["workbench"]["pipeline"]] == [
        "empty",
        "empty",
        "empty",
        "empty",
        "empty",
        "empty",
    ]
    assert data["characters"]["available"] is False
    assert data["world"]["available"] is False
    assert data["timeline"]["available"] is False
    assert data["foreshadowing"]["available"] is False
    assert data["review"]["available"] is False
    assert data["workbench"]["chapters"] == []


def test_sidebar_places_workbench_and_studio_entries():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    for needle in (
        'workbenchBtn.textContent = "工作台"',
        'studioBtn.textContent = "设定中心"',
        'state.view === "workbench"',
        'state.view === "studio"',
        "function renderWorkbench",
        "function renderStudio",
        'title: "工作台"',
        'title: "设定中心"',
        "/studio`",
        "创作流水线",
        "章节看板",
        "最近改动",
        "待处理问题",
        "data-stage",
        "data-wb-chapter",
        "data-wb-issue",
        "data-studio-tab",
        "studioCharactersHtml",
        "studioWorldHtml",
        "studioTimelineHtml",
        "studioForeshadowingHtml",
        "studioReviewHtml",
        "studioEmptyHtml",
        "stale-tip",
        "data-studio-chapter",
        "goToMainChat",
    ):
        assert needle in script
    css = (WEB / "app.css").read_text(encoding="utf-8")
    for needle in (
        ".wb-cols",
        ".pipeline-grid",
        ".pipeline-card",
        ".wb-stats",
        ".character-grid",
        ".character-card",
        ".relation-list",
        ".world-grid",
        ".timeline-list",
        ".foreshadow-card",
        ".issue-card",
        ".studio-tabs",
        ".studio-empty",
        ".stale-tip",
    ):
        assert needle in css
    assert "flex-direction: row" not in css

