import json
from pathlib import Path

from novel_assistant import orchestrator
from novel_assistant.chapter_cards import save_card
from novel_assistant.workspace import bootstrap_novel, write_shared_file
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


def test_shared_endpoint_hides_internal_json_and_registry(client, monkeypatch, data_dir: Path):
    register(client, "alice")
    token = login(client, "alice").json()["access_token"]
    headers = auth_header(token)
    novel = client.post("/api/novels", headers=headers, json={"title": "共享资料"}).json()
    base = f"/api/novels/{novel['id']}"

    monkeypatch.setattr(orchestrator, "ensure_llm_ready", lambda *args, **kwargs: None)
    monkeypatch.setattr(orchestrator, "complete_for_user", lambda *args, **kwargs: json.dumps(_plan(), ensure_ascii=False))
    assert client.post(base + "/studio/chapters/1/card", headers=headers).status_code == 202
    assert wait_for_chat(client, token, novel["id"], "chapters")["status"] == "done"

    payload = client.get(base + "/shared", headers=headers).json()
    assert "registry" not in payload
    assert all(not path.lower().endswith(".json") for path in payload["files"])
    assert "登记表.json" not in payload["files"]
    assert "章节/第1章.card.json" not in payload["files"]
    assert "大纲.md" in payload["files"]

    folder = next((data_dir / "users").glob(f"*/novels/{novel['id']}"))
    assert (folder / "登记表.json").is_file()
    assert (folder / "章节" / "第1章.card.json").is_file()


def test_shared_endpoint_still_lists_chapter_markdown(client, data_dir: Path):
    register(client, "bob")
    token = login(client, "bob").json()["access_token"]
    headers = auth_header(token)
    novel = client.post("/api/novels", headers=headers, json={"title": "章节"}).json()
    folder = next((data_dir / "users").glob(f"*/novels/{novel['id']}"))
    write_shared_file(folder, "章节/第1章.md", "# 第1章 启程\n正文", "用户", "写入")
    save_card(folder, _plan())

    payload = client.get(f"/api/novels/{novel['id']}/shared", headers=headers).json()
    assert "章节/第1章.md" in payload["files"]
    assert "章节/第1章.card.json" not in payload["files"]


def test_chapters_page_merges_cards_and_body_into_one_list():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    assert "function chapterRows" in script
    assert "chapterStatusMeta" in script
    assert 'id="chapter-cards"' not in script
    assert "wb-writing-cards" not in script
    assert "chapterCardHtml(card, { open: !chapter, hasBody: Boolean(chapter) })" in script
    assert "open-next-card" in script
    assert "data-wb-chapter" in script
    # 卡片默认折叠、计划与实际结果并排展示。
    assert '<details class="progress-card chapter-writing-card"' in script
    assert ".chapter-card-cols" in css
    assert ".chapter-item-side" in css
    assert "flex-direction: row" not in css
    assert "novel-assistant-v52" in (WEB / "sw.js").read_text(encoding="utf-8")


def test_card_only_chapter_reader_has_placeholder_and_action():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert "这一章还没有正文" in script
    assert 'confirmText: "重新核对"' in script
    assert 'confirmText: "确认并开始写作"' in script
    assert "重新核对" in script


def test_shared_fixture_helper_keeps_card_json_for_agents(tmp_path):
    folder = bootstrap_novel(tmp_path, "user", "novel", "测试")
    write_shared_file(folder, "章节/第1章.md", "# 第1章\n正文", "用户", "写入")
    save_card(folder, _plan())
    from novel_assistant.workspace import read_for_agent

    assert "章节/第1章.card.json" in read_for_agent(folder, "主智能体")["files"]
