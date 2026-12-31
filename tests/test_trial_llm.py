from pathlib import Path

from novel_assistant.llm_client import LlmError, complete_for_user, ensure_llm_ready
from novel_assistant.models import LlmSettings
from tests.conftest import auth_header, login, register
from tests.fake_llm_server import STATE, FakeLlmServer


def _token(client, username: str) -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def test_trial_disabled_without_server_key(client, monkeypatch):
    monkeypatch.delenv("TRIAL_LLM_API_KEY", raising=False)
    token = _token(client, "trial_off")
    payload = client.get("/api/llm/settings", headers=auth_header(token)).json()
    assert payload["configured"] is False
    assert payload["trial_available"] is False
    assert payload["using_trial"] is False
    assert "trial_llm_api_key" not in payload
    db = client.app.state.session_factory()
    try:
        user_id = payload and _user_id(db, "trial_off")
        try:
            ensure_llm_ready(db, client.app.state.fernet, user_id)
            raise AssertionError("没有试用 Key 时不应允许未配置用户调用模型")
        except LlmError as exc:
            assert exc.code == "not_configured"
    finally:
        db.close()


def _user_id(db, username: str) -> str:
    from novel_assistant.models import User
    from sqlalchemy import select

    return db.scalar(select(User).where(User.username == username)).id


def test_trial_settings_do_not_expose_key(client, monkeypatch):
    secret = "sk-trial-should-not-leak"
    monkeypatch.setenv("TRIAL_LLM_API_KEY", secret)
    token = _token(client, "trial_on")
    response = client.get("/api/llm/settings", headers=auth_header(token))
    assert response.status_code == 200
    payload = response.json()
    assert payload["trial_available"] is True
    assert payload["using_trial"] is True
    assert payload["trial_model"] == "glm-4.7-flash"
    assert payload["trial_daily_calls"] == 30
    assert payload["trial_daily_chars"] == 30000
    assert payload["configured"] is False
    assert secret not in response.text
    assert "api_key" not in payload or payload.get("api_key") in (None, "")


def test_trial_call_uses_glm_flash_when_user_has_no_key(client, monkeypatch):
    secret = "sk-trial-server-only"
    monkeypatch.setenv("TRIAL_LLM_API_KEY", secret)
    token = _token(client, "trial_call")
    seen = {}

    def fake_complete(base_url, api_key, model, messages, **kwargs):
        seen["base_url"] = base_url
        seen["api_key"] = api_key
        seen["model"] = model
        return "试用回复"

    monkeypatch.setattr("novel_assistant.llm_client.chat_complete", fake_complete)
    db = client.app.state.session_factory()
    try:
        user_id = _user_id(db, "trial_call")
        result = complete_for_user(db, client.app.state.fernet, user_id, [{"role": "user", "content": "写一句"}])
    finally:
        db.close()
    assert result == "试用回复"
    assert seen["model"] == "glm-4.7-flash"
    assert seen["api_key"] == secret
    assert "open.bigmodel.cn" in seen["base_url"]
    settings = client.get("/api/llm/settings", headers=auth_header(token)).json()
    assert settings["trial_remaining_calls"] == 29
    assert secret not in str(settings)


def test_saved_user_key_is_preferred_over_trial(client, monkeypatch):
    monkeypatch.setenv("TRIAL_LLM_API_KEY", "sk-trial-server-only")
    server = FakeLlmServer()
    server.start()
    try:
        token = _token(client, "trial_own")
        saved = client.put(
            "/api/llm/settings",
            headers=auth_header(token),
            json={
                "provider": "custom",
                "base_url": server.base_url,
                "api_key": STATE.valid_key,
                "model": "fake-chat",
            },
        )
        assert saved.status_code == 200, saved.text
        settings = client.get("/api/llm/settings", headers=auth_header(token)).json()
        assert settings["configured"] is True
        assert settings["using_trial"] is False
        seen = {}

        def fake_complete(base_url, api_key, model, messages, **kwargs):
            seen["api_key"] = api_key
            seen["model"] = model
            seen["base_url"] = base_url
            return "自己的模型"

        monkeypatch.setattr("novel_assistant.llm_client.chat_complete", fake_complete)
        db = client.app.state.session_factory()
        try:
            user_id = _user_id(db, "trial_own")
            result = complete_for_user(db, client.app.state.fernet, user_id, [{"role": "user", "content": "继续"}])
        finally:
            db.close()
        assert result == "自己的模型"
        assert seen["api_key"] == STATE.valid_key
        assert seen["model"] == "fake-chat"
    finally:
        server.stop()


def test_trial_daily_call_limit(client, monkeypatch):
    monkeypatch.setenv("TRIAL_LLM_API_KEY", "sk-trial-server-only")
    monkeypatch.setenv("TRIAL_LLM_DAILY_CALLS", "2")
    monkeypatch.setenv("TRIAL_LLM_DAILY_CHARS", "30000")
    _token(client, "trial_limit")
    monkeypatch.setattr(
        "novel_assistant.llm_client.chat_complete",
        lambda *args, **kwargs: "好",
    )
    db = client.app.state.session_factory()
    try:
        user_id = _user_id(db, "trial_limit")
        complete_for_user(db, client.app.state.fernet, user_id, [{"role": "user", "content": "一"}])
        complete_for_user(db, client.app.state.fernet, user_id, [{"role": "user", "content": "二"}])
        try:
            complete_for_user(db, client.app.state.fernet, user_id, [{"role": "user", "content": "三"}])
            raise AssertionError("超过每日次数后应拒绝试用")
        except LlmError as exc:
            assert exc.code == "trial_quota_exceeded"
            assert "填写自己的 API Key" in exc.message
    finally:
        db.close()


def test_trial_daily_char_limit(client, monkeypatch):
    monkeypatch.setenv("TRIAL_LLM_API_KEY", "sk-trial-server-only")
    monkeypatch.setenv("TRIAL_LLM_DAILY_CALLS", "30")
    monkeypatch.setenv("TRIAL_LLM_DAILY_CHARS", "4")
    _token(client, "trial_chars")
    monkeypatch.setattr(
        "novel_assistant.llm_client.chat_complete",
        lambda *args, **kwargs: "好",
    )
    db = client.app.state.session_factory()
    try:
        user_id = _user_id(db, "trial_chars")
        try:
            complete_for_user(db, client.app.state.fernet, user_id, [{"role": "user", "content": "超过四字的输入"}])
            raise AssertionError("超过每日字数后应拒绝试用")
        except LlmError as exc:
            assert exc.code == "trial_quota_exceeded"
            assert "填写自己的 API Key" in exc.message
    finally:
        db.close()


def test_frontend_mentions_trial_without_key():
    root = Path(__file__).resolve().parents[1]
    script = (root / "src" / "novel_assistant" / "web" / "app.js").read_text(encoding="utf-8")
    assert "GLM-4.7-Flash" in script
    assert "trial_available" in script
    assert "TRIAL_LLM_API_KEY" not in script


def test_saved_key_can_switch_to_trial_and_back(client, monkeypatch):
    monkeypatch.setenv("TRIAL_LLM_API_KEY", "sk-trial-server-only")
    server = FakeLlmServer()
    server.start()
    try:
        token = _token(client, "trial_switch")
        saved = client.put(
            "/api/llm/settings",
            headers=auth_header(token),
            json={
                "provider": "custom",
                "base_url": server.base_url,
                "api_key": STATE.valid_key,
                "model": "fake-chat",
            },
        )
        assert saved.status_code == 200, saved.text
        before = client.get("/api/llm/settings", headers=auth_header(token)).json()
        assert before["using_trial"] is False
        masked = before["api_key_masked"]

        switched = client.put(
            "/api/llm/trial-mode",
            headers=auth_header(token),
            json={"use_trial": True},
        )
        assert switched.status_code == 200, switched.text
        payload = switched.json()
        assert payload["using_trial"] is True
        assert payload["prefer_trial"] is True
        assert payload["api_key_masked"] == masked
        assert "sk-trial-server-only" not in switched.text

        seen = {}

        def fake_complete(base_url, api_key, model, messages, **kwargs):
            seen["api_key"] = api_key
            seen["model"] = model
            seen["base_url"] = base_url
            return "试用回复"

        monkeypatch.setattr("novel_assistant.llm_client.chat_complete", fake_complete)
        db = client.app.state.session_factory()
        try:
            user_id = _user_id(db, "trial_switch")
            result = complete_for_user(db, client.app.state.fernet, user_id, [{"role": "user", "content": "试用"}])
        finally:
            db.close()
        assert result == "试用回复"
        assert seen["model"] == "glm-4.7-flash"
        assert seen["api_key"] == "sk-trial-server-only"

        back = client.put(
            "/api/llm/trial-mode",
            headers=auth_header(token),
            json={"use_trial": False},
        )
        assert back.status_code == 200, back.text
        assert back.json()["using_trial"] is False
        assert back.json()["api_key_masked"] == masked

        def own_complete(base_url, api_key, model, messages, **kwargs):
            seen["api_key"] = api_key
            seen["model"] = model
            return "自己的模型"

        monkeypatch.setattr("novel_assistant.llm_client.chat_complete", own_complete)
        db = client.app.state.session_factory()
        try:
            user_id = _user_id(db, "trial_switch")
            result = complete_for_user(db, client.app.state.fernet, user_id, [{"role": "user", "content": "回来"}])
        finally:
            db.close()
        assert result == "自己的模型"
        assert seen["api_key"] == STATE.valid_key
        assert seen["model"] == "fake-chat"
    finally:
        server.stop()


def test_switch_back_requires_own_key(client, monkeypatch):
    monkeypatch.setenv("TRIAL_LLM_API_KEY", "sk-trial-server-only")
    token = _token(client, "trial_no_own")
    response = client.put(
        "/api/llm/trial-mode",
        headers=auth_header(token),
        json={"use_trial": False},
    )
    assert response.status_code == 400
    assert "自己的 API Key" in response.text
