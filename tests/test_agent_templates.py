from tests.conftest import auth_header, login, register


def _token(client, username: str) -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _novel(client, token: str, title: str) -> str:
    response = client.post("/api/novels", headers=auth_header(token), json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_system_templates_include_map_design(client):
    token = _token(client, "tpl_system")
    response = client.get("/api/agent-templates", headers=auth_header(token))
    assert response.status_code == 200, response.text
    items = response.json()
    names = [item["name"] for item in items if item["source"] == "system"]
    assert names == ["润色", "对白检查", "伏笔检查", "节奏检查", "地图设计"]
    assert all(item["source_label"] == "系统模板" for item in items if item["source"] == "system")
    assert all(item["prompt"] for item in items)


def test_publish_custom_agent_and_copy_is_independent(client):
    owner = _token(client, "tpl_owner")
    reader = _token(client, "tpl_reader")
    novel_id = _novel(client, owner, "发布测试")
    created = client.post(
        f"/api/novels/{novel_id}/agents",
        headers=auth_header(owner),
        json={"name": "时间线", "role": "管理各章时间线", "prompt": "只整理时间线，不改写正文。"},
    )
    assert created.status_code == 201, created.text
    agent_id = created.json()["id"]

    builtin = client.post(
        f"/api/novels/{novel_id}/agents/outline/publish",
        headers=auth_header(owner),
    )
    rejected = client.post(
        f"/api/agent-templates/novels/{novel_id}/agents/outline",
        headers=auth_header(owner),
    )
    assert rejected.status_code == 400

    published = client.post(
        f"/api/agent-templates/novels/{novel_id}/agents/{agent_id}",
        headers=auth_header(owner),
    )
    assert published.status_code == 200, published.text
    template_id = published.json()["id"]

    listed = client.get("/api/agent-templates", headers=auth_header(reader)).json()
    shared = next(item for item in listed if item["id"] == template_id)
    assert shared["name"] == "时间线"
    assert shared["prompt"] == "只整理时间线，不改写正文。"
    assert shared["source"] == "user"
    assert shared["source_label"] == "tpl_owner 发布"
    assert shared["mine"] is False

    reader_novel = _novel(client, reader, "复制测试")
    copied = client.post(
        f"/api/novels/{reader_novel}/agents",
        headers=auth_header(reader),
        json={"name": shared["name"], "role": shared["role"], "prompt": shared["prompt"]},
    )
    assert copied.status_code == 201, copied.text

    withdrawn = client.delete(f"/api/agent-templates/{template_id}", headers=auth_header(owner))
    assert withdrawn.status_code == 200, withdrawn.text
    after = client.get("/api/agent-templates", headers=auth_header(reader)).json()
    assert all(item["id"] != template_id for item in after)

    registry = client.get(f"/api/novels/{reader_novel}/agents", headers=auth_header(reader)).json()
    copied_agent = next(item for item in registry["agents"] if item["name"] == "时间线")
    assert copied_agent["prompt"] == "只整理时间线，不改写正文。"
    assert copied_agent["builtin"] is False


def test_cannot_unpublish_someone_elses_template(client):
    owner = _token(client, "tpl_owner2")
    other = _token(client, "tpl_other2")
    novel_id = _novel(client, owner, "撤回权限")
    created = client.post(
        f"/api/novels/{novel_id}/agents",
        headers=auth_header(owner),
        json={"name": "润色稿", "role": "润色", "prompt": "润色这段文字。"},
    ).json()
    published = client.post(
        f"/api/agent-templates/novels/{novel_id}/agents/{created['id']}",
        headers=auth_header(owner),
    ).json()
    denied = client.delete(f"/api/agent-templates/{published['id']}", headers=auth_header(other))
    assert denied.status_code == 404
