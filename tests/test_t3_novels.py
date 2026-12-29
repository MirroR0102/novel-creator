from pathlib import Path

from tests.conftest import auth_header, login, register

SHARED_NAMES = ("大纲.md", "世界观.md", "人物设定.md", "改动记录.md", "登记表.json")
BUILTIN_AGENTS = ("大纲", "世界观", "人物设定", "分章节写作", "审稿")


def _login(client, username: str) -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token: str, title: str = "测试小说"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _novel_dir(data_dir: Path, user_id: str, novel_id: str) -> Path:
    return data_dir / "users" / user_id / "novels" / novel_id


def test_create_novel_builds_folder_and_shared_files(client, data_dir: Path):
    token = _login(client, "alice")
    me = client.get("/api/auth/me", headers=auth_header(token)).json()
    novel = _create_novel(client, token, "星河旅人")
    folder = _novel_dir(data_dir, me["id"], novel["id"])
    assert folder.is_dir()
    for name in SHARED_NAMES:
        assert (folder / name).is_file(), name
    assert (folder / "章节").is_dir()
    assert (folder / "graphs").is_dir()


def test_registry_lists_five_builtin_agents_with_required_fields(client):
    token = _login(client, "alice")
    novel = _create_novel(client, token)
    response = client.get(f"/api/novels/{novel['id']}/agents", headers=auth_header(token))
    assert response.status_code == 200
    payload = response.json()
    agents = payload["agents"]
    names = [item["name"] for item in agents]
    for name in BUILTIN_AGENTS:
        assert name in names
    assert len(agents) == 5
    for item in agents:
        assert item["name"]
        assert item["role"]
        assert item["prompt"]
        assert item["graph_file"]
        assert item["name"] in item["prompt"] or item["role"][:2] in item["prompt"]


def test_main_and_sub_agents_each_have_graph_files(client, data_dir: Path):
    token = _login(client, "alice")
    me = client.get("/api/auth/me", headers=auth_header(token)).json()
    novel = _create_novel(client, token)
    folder = _novel_dir(data_dir, me["id"], novel["id"])
    registry = client.get(f"/api/novels/{novel['id']}/agents", headers=auth_header(token)).json()
    main_graph = folder / registry["main"]["graph_file"]
    assert main_graph.is_file()
    main_text = main_graph.read_text(encoding="utf-8")
    assert "StateGraph" in main_text
    assert 'AGENT_ID = "main"' in main_text
    assert f'AGENT_NAME = "{registry["main"]["name"]}"' in main_text
    assert "{agent_id}" not in main_text
    assert "{agent_name}" not in main_text
    seen_ids = {"main"}
    for item in registry["agents"]:
        graph_path = folder / item["graph_file"]
        assert graph_path.is_file(), item["graph_file"]
        text = graph_path.read_text(encoding="utf-8")
        assert "StateGraph" in text
        assert "langgraph" in text
        assert f'AGENT_ID = "{item["id"]}"' in text
        assert f'AGENT_NAME = "{item["name"]}"' in text
        assert "{agent_id}" not in text
        assert "{agent_name}" not in text
        seen_ids.add(item["id"])
    assert seen_ids == {"main", "outline", "world", "characters", "chapters", "review"}


def test_update_shared_file_writes_changelog_and_other_agent_can_read(client):
    token = _login(client, "alice")
    novel = _create_novel(client, token)
    updated = client.put(
        f"/api/novels/{novel['id']}/files/人物设定.md",
        headers=auth_header(token),
        json={
            "content": "主角：林夏，性格冷静。",
            # 客户端传的 actor 不再生效：改动记录的来源由服务端按当前用户填写。
            "actor": "人物设定",
            "summary": "写入主角林夏的初步设定",
        },
    )
    assert updated.status_code == 200

    changelog = client.get(
        f"/api/novels/{novel['id']}/files/改动记录.md",
        headers=auth_header(token),
    )
    assert changelog.status_code == 200
    log_text = changelog.json()["content"]
    assert "| alice | 写入主角林夏的初步设定" in log_text
    assert "| 人物设定 |" not in log_text
    assert "林夏" in log_text or "写入主角林夏" in log_text

    shared = client.get(
        f"/api/novels/{novel['id']}/shared",
        headers=auth_header(token),
        params={"reader": "审稿"},
    )
    assert shared.status_code == 200
    payload = shared.json()
    assert payload["reader"] == "审稿"
    assert "林夏" in payload["files"]["人物设定.md"]
    assert "写入主角林夏的初步设定" in payload["changelog"]


def test_second_novel_has_independent_folder(client, data_dir: Path):
    token = _login(client, "alice")
    me = client.get("/api/auth/me", headers=auth_header(token)).json()
    first = _create_novel(client, token, "第一本")
    second = _create_novel(client, token, "第二本")
    first_dir = _novel_dir(data_dir, me["id"], first["id"])
    second_dir = _novel_dir(data_dir, me["id"], second["id"])
    assert first_dir != second_dir
    client.put(
        f"/api/novels/{first['id']}/files/大纲.md",
        headers=auth_header(token),
        json={"content": "第一本独有大纲", "actor": "大纲", "summary": "写入第一本大纲"},
    )
    second_outline = (second_dir / "大纲.md").read_text(encoding="utf-8")
    first_outline = (first_dir / "大纲.md").read_text(encoding="utf-8")
    assert "第一本独有大纲" in first_outline
    assert "第一本独有大纲" not in second_outline


def test_user_b_cannot_read_user_a_novel_files(client):
    token_a = _login(client, "alice")
    token_b = _login(client, "bob")
    novel = _create_novel(client, token_a, "爱丽丝的小说")
    assert client.get(f"/api/novels/{novel['id']}/agents", headers=auth_header(token_b)).status_code in (403, 404)
    assert client.get(f"/api/novels/{novel['id']}/files/大纲.md", headers=auth_header(token_b)).status_code in (403, 404)
    assert client.get(f"/api/novels/{novel['id']}/shared", headers=auth_header(token_b)).status_code in (403, 404)


def test_novel_workspace_endpoints_require_login(client):
    token = _login(client, "alice")
    novel = _create_novel(client, token)
    assert client.get(f"/api/novels/{novel['id']}/agents").status_code == 401
    assert client.get(f"/api/novels/{novel['id']}/files/大纲.md").status_code == 401
    assert client.put(
        f"/api/novels/{novel['id']}/files/大纲.md",
        json={"content": "x", "actor": "大纲", "summary": "x"},
    ).status_code == 401
