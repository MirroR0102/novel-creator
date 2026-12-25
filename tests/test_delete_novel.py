from pathlib import Path

from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]


def _login(client, username: str) -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token: str, title: str):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _novel_dir(data_dir: Path, user_id: str, novel_id: str) -> Path:
    return data_dir / "users" / user_id / "novels" / novel_id


def test_delete_novel_removes_record_and_related_files(client, data_dir: Path):
    token = _login(client, "alice")
    me = client.get("/api/auth/me", headers=auth_header(token)).json()
    keep = _create_novel(client, token, "留下的小说")
    gone = _create_novel(client, token, "要删的小说")
    folder = _novel_dir(data_dir, me["id"], gone["id"])
    (folder / "对话").mkdir(parents=True, exist_ok=True)
    (folder / "对话" / "main.json").write_text('{"messages": []}\n', encoding="utf-8")
    assert (folder / "大纲.md").is_file()
    assert (folder / "登记表.json").is_file()
    assert (folder / "graphs" / "outline.py").is_file()

    response = client.delete(f"/api/novels/{gone['id']}", headers=auth_header(token))
    assert response.status_code == 200
    assert response.json()["id"] == gone["id"]

    listed = client.get("/api/novels", headers=auth_header(token)).json()
    assert [item["id"] for item in listed] == [keep["id"]]
    assert client.get(f"/api/novels/{gone['id']}", headers=auth_header(token)).status_code == 404
    assert not folder.exists()
    assert _novel_dir(data_dir, me["id"], keep["id"]).is_dir()
    assert (_novel_dir(data_dir, me["id"], keep["id"]) / "大纲.md").is_file()


def test_delete_novel_requires_owner(client, data_dir: Path):
    alice = _login(client, "alice")
    bob = _login(client, "bob")
    novel = _create_novel(client, alice, "爱丽丝的小说")
    me = client.get("/api/auth/me", headers=auth_header(alice)).json()
    folder = _novel_dir(data_dir, me["id"], novel["id"])

    assert client.delete(f"/api/novels/{novel['id']}").status_code == 401
    denied = client.delete(f"/api/novels/{novel['id']}", headers=auth_header(bob))
    assert denied.status_code == 404
    assert folder.is_dir()
    assert client.get(f"/api/novels/{novel['id']}", headers=auth_header(alice)).status_code == 200


def test_sub_agents_cannot_be_deleted(client, data_dir: Path):
    token = _login(client, "alice")
    me = client.get("/api/auth/me", headers=auth_header(token)).json()
    novel = _create_novel(client, token, "不能删子智能体")
    created = client.post(
        f"/api/novels/{novel['id']}/agents",
        headers=auth_header(token),
        json={"name": "时间线", "role": "管理时间线", "prompt": "你负责时间线。"},
    )
    assert created.status_code == 201
    custom_id = created.json()["id"]

    for agent_id in ("outline", "review", custom_id, "main"):
        response = client.delete(
            f"/api/novels/{novel['id']}/agents/{agent_id}",
            headers=auth_header(token),
        )
        assert response.status_code in {404, 405}

    registry = client.get(f"/api/novels/{novel['id']}/agents", headers=auth_header(token)).json()
    ids = {item["id"] for item in registry["agents"]}
    assert {"outline", "world", "characters", "chapters", "review", custom_id} <= ids
    folder = _novel_dir(data_dir, me["id"], novel["id"])
    assert (folder / "graphs" / "outline.py").is_file()
    assert (folder / "graphs" / f"{custom_id}.py").is_file()

    script = (ROOT / "src" / "novel_assistant" / "web" / "app.js").read_text(encoding="utf-8")
    assert "novel-delete" in script
    assert "dataset.deleteNovel" in script
    assert "deleteNovel" in script
    assert "window.confirm" in script
    assert "data-delete-agent" not in script
