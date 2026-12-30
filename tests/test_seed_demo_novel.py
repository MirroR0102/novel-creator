import importlib.util
import json
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import auth_header, login

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "seed_demo_novel", ROOT / "scripts" / "seed_demo_novel.py"
)
seed_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_module)


def test_seed_demo_novel_builds_workbench_dataset(data_dir: Path):
    info = seed_module.seed(data_dir, "demo", "demo12345")
    folder = Path(info["folder"])

    characters = json.loads((folder / "设定" / "人物.json").read_text(encoding="utf-8"))
    assert len(characters["characters"]) == 6
    assert len(characters["relationships"]) >= 5
    world = json.loads((folder / "设定" / "世界观.json").read_text(encoding="utf-8"))
    assert any(section["id"] == "climax_rules" for section in world["sections"])
    timeline = json.loads((folder / "设定" / "时间线.json").read_text(encoding="utf-8"))
    assert len(timeline["events"]) >= 6
    foreshadowing = json.loads((folder / "设定" / "伏笔.json").read_text(encoding="utf-8"))
    statuses = {item["status"] for item in foreshadowing["items"]}
    assert {"open", "resolved"} <= statuses

    review = json.loads((folder / "审稿报告.json").read_text(encoding="utf-8"))
    assert len(review["issues"]) == 4
    assert sum(1 for item in review["issues"] if item["status"] == "open") == 3
    assert sum(1 for item in review["issues"] if item["status"] == "fixed") == 1

    cards = sorted((folder / "章节").glob("*.card.json"))
    assert len(cards) == 5
    assert json.loads((folder / "章节" / "第5章.card.json").read_text(encoding="utf-8"))["status"] == "planned"

    from novel_assistant.chapters import list_chapter_history, list_chapters

    info_chapters = list_chapters(folder)
    assert info_chapters["count"] == 4
    assert info_chapters["next_number"] == 5
    assert info_chapters["target_words"] == 120000
    assert len(list_chapter_history(folder, "章节/第1章.md")["versions"]) >= 2

    # 重复运行会重置同一本演示小说，不会越堆越多。
    info_again = seed_module.seed(data_dir, "demo", "demo12345")
    novel_dirs = list((data_dir / "users").glob("*/novels/*"))
    assert len(novel_dirs) == 1
    assert Path(info_again["folder"]).is_dir()

    from novel_assistant.main import create_app

    with TestClient(create_app()) as client:
        token = login(client, "demo", "demo12345").json()["access_token"]
        novels = client.get("/api/novels", headers=auth_header(token)).json()
        assert [novel["title"] for novel in novels] == ["雾港来信"]
        novel_id = novels[0]["id"]
        chapters = client.get(f"/api/novels/{novel_id}/chapters", headers=auth_header(token)).json()
        assert chapters["count"] == 4
        shared = client.get(f"/api/novels/{novel_id}/shared", headers=auth_header(token)).json()
        assert "章节/第4章.md" in shared["files"]
        history = client.get(
            f"/api/novels/{novel_id}/chapters/history",
            params={"path": "章节/第1章.md"},
            headers=auth_header(token),
        )
        assert history.status_code == 200
        assert len(history.json()["versions"]) >= 2
