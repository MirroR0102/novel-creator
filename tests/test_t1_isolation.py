from tests.conftest import auth_header, login, register


def _token(client, username: str) -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def test_users_cannot_access_each_others_novels(client):
    token_a = _token(client, "alice")
    token_b = _token(client, "bob")

    created = client.post(
        "/api/novels",
        json={"title": "爱丽丝的小说"},
        headers=auth_header(token_a),
    )
    assert created.status_code == 201
    novel_id = created.json()["id"]

    own = client.get(f"/api/novels/{novel_id}", headers=auth_header(token_a))
    assert own.status_code == 200
    assert own.json()["title"] == "爱丽丝的小说"

    listed_b = client.get("/api/novels", headers=auth_header(token_b))
    assert listed_b.status_code == 200
    assert listed_b.json() == []

    stolen = client.get(f"/api/novels/{novel_id}", headers=auth_header(token_b))
    assert stolen.status_code in (403, 404)

    listed_a = client.get("/api/novels", headers=auth_header(token_a))
    assert listed_a.status_code == 200
    assert len(listed_a.json()) == 1
    assert listed_a.json()[0]["id"] == novel_id


def test_novel_endpoints_require_login(client):
    assert client.get("/api/novels").status_code == 401
    assert client.post("/api/novels", json={"title": "未登录"}).status_code == 401
