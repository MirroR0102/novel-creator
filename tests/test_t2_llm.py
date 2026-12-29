import sqlite3
from pathlib import Path

import pytest

from novel_assistant.llm_client import classify_http_error
from tests.conftest import auth_header, login, register
from tests.fake_llm_server import STATE, FakeLlmServer

ROOT = Path(__file__).resolve().parents[1]
ALICE_KEY = "sk-alice-secret-key-aaaa"
BOB_KEY = "sk-bob-secret-key-bbbb"


@pytest.fixture()
def fake_llm():
    server = FakeLlmServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _login(client, username: str) -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def test_llm_endpoints_require_login(client):
    assert client.get("/api/llm/providers").status_code == 401
    assert client.get("/api/llm/settings").status_code == 401
    assert client.post("/api/llm/models", json={"provider": "deepseek", "api_key": "x"}).status_code == 401
    assert client.post("/api/llm/test", json={"provider": "deepseek", "api_key": "x", "model": "x"}).status_code == 401
    assert client.put("/api/llm/settings", json={"provider": "deepseek", "api_key": "x", "model": "x"}).status_code == 401


def test_providers_include_common_vendors_custom_and_builtin_models(client):
    token = _login(client, "alice")
    response = client.get("/api/llm/providers", headers=auth_header(token))
    assert response.status_code == 200
    providers = {item["id"]: item for item in response.json()}
    for provider_id in ("deepseek", "qwen", "openai", "kimi", "custom"):
        assert provider_id in providers
    assert providers["custom"]["requires_base_url"] is True
    assert providers["deepseek"]["models"]
    assert providers["openai"]["models"]
    assert providers["qwen"]["models"]
    assert providers["kimi"]["models"]


def test_list_models_from_provider_key(client, fake_llm):
    token = _login(client, "alice")
    response = client.post(
        "/api/llm/models",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": STATE.valid_key,
            "base_url": fake_llm.base_url,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "remote"
    assert "fake-chat" in payload["models"]


def test_builtin_models_available_when_selecting_common_provider(client):
    token = _login(client, "alice")
    providers = client.get("/api/llm/providers", headers=auth_header(token)).json()
    deepseek = next(item for item in providers if item["id"] == "deepseek")
    assert isinstance(deepseek["models"], list)
    assert len(deepseek["models"]) >= 1


def test_save_settings_after_successful_connectivity_check(client, fake_llm, data_dir: Path):
    token = _login(client, "alice")
    response = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": STATE.valid_key,
            "base_url": fake_llm.base_url,
            "model": "fake-chat",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"] == "custom"
    assert payload["model"] == "fake-chat"
    assert payload["api_key_masked"].endswith(STATE.valid_key[-4:])
    assert STATE.valid_key not in str(payload)

    saved = client.get("/api/llm/settings", headers=auth_header(token))
    assert saved.status_code == 200
    body = saved.json()
    assert body["configured"] is True
    assert body["api_key_masked"].endswith(STATE.valid_key[-4:])
    assert STATE.valid_key not in str(body)
    assert "api_key" not in body


def test_wrong_key_reports_key_problem(client, fake_llm):
    token = _login(client, "alice")
    response = client.post(
        "/api/llm/test",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": "sk-wrong-key",
            "base_url": fake_llm.base_url,
            "model": "fake-chat",
        },
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_key"
    assert "Key" in detail["message"]


def test_wrong_model_reports_model_problem(client, fake_llm):
    token = _login(client, "alice")
    response = client.post(
        "/api/llm/test",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": STATE.valid_key,
            "base_url": fake_llm.base_url,
            "model": "model-does-not-exist",
        },
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_model"
    assert "模型" in detail["message"]


def test_wrong_base_url_reports_address_problem(client):
    token = _login(client, "alice")
    response = client.post(
        "/api/llm/test",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": STATE.valid_key,
            # 本地关闭端口，稳定触发连接失败；不依赖 DNS 或系统代理的状态。
            "base_url": "http://127.0.0.1:1",
            "model": "fake-chat",
        },
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_base_url"
    assert "地址" in detail["message"]


def test_api_key_is_encrypted_in_database(client, fake_llm, data_dir: Path):
    token = _login(client, "alice")
    response = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": ALICE_KEY,
            "base_url": fake_llm.base_url,
            "model": "fake-chat",
        },
    )
    # fake server only accepts STATE.valid_key; save must fail connectivity first
    assert response.status_code == 400

    ok = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": STATE.valid_key,
            "base_url": fake_llm.base_url,
            "model": "fake-chat",
        },
    )
    assert ok.status_code == 200

    db_path = data_dir / "app.db"
    raw = db_path.read_bytes()
    assert STATE.valid_key.encode("utf-8") not in raw
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute("SELECT api_key_encrypted FROM llm_settings").fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row[0]
    assert STATE.valid_key not in row[0]


def test_users_cannot_see_or_use_each_others_keys(client, fake_llm):
    token_a = _login(client, "alice")
    token_b = _login(client, "bob")
    saved = client.put(
        "/api/llm/settings",
        headers=auth_header(token_a),
        json={
            "provider": "custom",
            "api_key": STATE.valid_key,
            "base_url": fake_llm.base_url,
            "model": "fake-chat",
        },
    )
    assert saved.status_code == 200

    bob_settings = client.get("/api/llm/settings", headers=auth_header(token_b))
    assert bob_settings.status_code == 200
    body = bob_settings.json()
    assert body["configured"] is False
    assert not body.get("api_key_masked")
    assert STATE.valid_key not in str(body)

    bob_test = client.post("/api/llm/test", headers=auth_header(token_b), json={})
    assert bob_test.status_code == 400


def test_settings_reuse_saved_key_when_key_omitted(client, fake_llm):
    """保存设置时可以留空 API Key：沿用已保存的 Key，但仍要先做连通测试。"""
    token = _login(client, "alice")
    first = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": STATE.valid_key,
            "base_url": fake_llm.base_url,
            "model": "fake-chat",
        },
    )
    assert first.status_code == 200
    omitted = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "base_url": fake_llm.base_url,
            "model": "fake-chat-mini",
        },
    )
    assert omitted.status_code == 200
    assert omitted.json()["model"] == "fake-chat-mini"
    assert omitted.json()["api_key_masked"] == f"****{STATE.valid_key[-4:]}"


def test_list_models_can_use_saved_key(client, fake_llm):
    token = _login(client, "alice")
    saved = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": STATE.valid_key,
            "base_url": fake_llm.base_url,
            "model": "fake-chat",
        },
    )
    assert saved.status_code == 200
    listed = client.post(
        "/api/llm/models",
        headers=auth_header(token),
        json={"provider": "custom", "base_url": fake_llm.base_url},
    )
    assert listed.status_code == 200
    payload = listed.json()
    assert payload["source"] == "remote"
    assert "fake-chat" in payload["models"]


def test_saved_key_not_written_into_project_files(client, fake_llm):
    token = _login(client, "alice")
    client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": STATE.valid_key,
            "base_url": fake_llm.base_url,
            "model": "fake-chat",
        },
    )
    needle = STATE.valid_key
    skip_dirs = {".venv", "data", ".git", "__pycache__", ".pytest_cache"}
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        assert needle not in text, f"plaintext key found in {path}"


def test_proxy_connect_failure_on_502_is_treated_as_address_problem():
    error = classify_http_error(
        502,
        {"message": "upstream connect failed: 不知道这样的主机。 (os error 11001)"},
        context="chat",
    )
    assert error.code == "invalid_base_url"
    assert "地址" in error.message


def test_plain_gateway_error_on_502_is_still_provider_error():
    error = classify_http_error(502, {"message": "<html>502 Bad Gateway</html>"}, context="chat")
    assert error.code == "provider_error"
