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

    listed = client.get("/api/agent-templates/market", headers=auth_header(reader)).json()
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
    after = client.get("/api/agent-templates/market", headers=auth_header(reader)).json()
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


def _make_admin(client, username: str) -> None:
    from sqlalchemy import select
    from novel_assistant.models import User

    db = client.app.state.session_factory()
    try:
        user = db.scalar(select(User).where(User.username == username))
        user.is_admin = True
        db.commit()
    finally:
        db.close()


def test_failed_auto_review_waits_for_admin(client, monkeypatch):
    sent = {}

    def fake_notice(**kwargs):
        sent.update(kwargs)
        return True

    monkeypatch.setattr("novel_assistant.routers.templates.send_review_notice", fake_notice)
    owner = _token(client, "review_owner")
    admin = _token(client, "review_admin")
    _make_admin(client, "review_admin")
    novel_id = _novel(client, owner, "待审")
    created = client.post(
        f"/api/novels/{novel_id}/agents",
        headers=auth_header(owner),
        json={"name": "联系", "role": "记录联系方式", "prompt": "请把结果发到 author@example.com。"},
    ).json()
    published = client.post(
        f"/api/agent-templates/novels/{novel_id}/agents/{created['id']}",
        headers=auth_header(owner),
    )
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "pending"
    assert sent["name"] == "联系"
    market = client.get("/api/agent-templates/market", headers=auth_header(owner)).json()
    assert all(item["id"] != published.json()["id"] for item in market)

    denied = client.get("/api/agent-templates/admin/reviews", headers=auth_header(owner))
    assert denied.status_code == 403
    reviews = client.get("/api/agent-templates/admin/reviews", headers=auth_header(admin))
    assert reviews.status_code == 200, reviews.text
    assert any(item["id"] == published.json()["id"] and item["status"] == "pending" for item in reviews.json())

    approved = client.post(
        f"/api/agent-templates/admin/reviews/{published.json()['id']}/approve",
        headers=auth_header(admin),
    )
    assert approved.status_code == 200, approved.text
    market = client.get("/api/agent-templates/market", headers=auth_header(owner)).json()
    assert any(item["id"] == published.json()["id"] for item in market)


def test_admin_can_reject_pending_publish(client, monkeypatch):
    monkeypatch.setattr("novel_assistant.routers.templates.send_review_notice", lambda **kwargs: True)
    owner = _token(client, "reject_owner")
    admin = _token(client, "reject_admin")
    _make_admin(client, "reject_admin")
    novel_id = _novel(client, owner, "驳回")
    created = client.post(
        f"/api/novels/{novel_id}/agents",
        headers=auth_header(owner),
        json={"name": "短", "role": "测试", "prompt": "短"},
    ).json()
    published = client.post(
        f"/api/agent-templates/novels/{novel_id}/agents/{created['id']}",
        headers=auth_header(owner),
    ).json()
    assert published["status"] == "pending"
    rejected = client.post(
        f"/api/agent-templates/admin/reviews/{published['id']}/reject",
        headers=auth_header(admin),
        json={"reason": "提示词太短"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    market = client.get("/api/agent-templates/market", headers=auth_header(owner)).json()
    assert all(item["id"] != published["id"] for item in market)


def test_market_copy_creates_own_agent(client):
    owner = _token(client, "copy_owner")
    reader = _token(client, "copy_reader")
    novel_id = _novel(client, owner, "市场来源")
    created = client.post(
        f"/api/novels/{novel_id}/agents",
        headers=auth_header(owner),
        json={"name": "时间线", "role": "管理各章时间线", "prompt": "只整理时间线，不改写正文。"},
    ).json()
    published = client.post(
        f"/api/agent-templates/novels/{novel_id}/agents/{created['id']}",
        headers=auth_header(owner),
    ).json()
    assert published["status"] == "approved"
    reader_novel = _novel(client, reader, "市场复制")
    copied = client.post(
        f"/api/agent-templates/market/{published['id']}/copy",
        headers=auth_header(reader),
        json={"novel_id": reader_novel},
    )
    assert copied.status_code == 200, copied.text
    assert copied.json()["name"] == "时间线"
    assert copied.json()["builtin"] is False
    system = client.get("/api/agent-templates/market", headers=auth_header(reader)).json()
    polish = next(item for item in system if item["name"] == "润色" and item["source"] == "system")
    copied_system = client.post(
        f"/api/agent-templates/market/{polish['id']}/copy",
        headers=auth_header(reader),
        json={"novel_id": reader_novel},
    )
    assert copied_system.status_code == 200, copied_system.text
    assert copied_system.json()["name"] == "润色"
