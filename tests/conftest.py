import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def allow_loopback_llm_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    """测试里的大模型服务都是本机假服务器，默认把回环地址放进白名单。

    校验内网/回环地址被拒的用例，自己在用例里 monkeypatch.delenv 覆盖。
    """
    monkeypatch.setenv("LLM_ALLOWED_HOSTS", "127.0.0.1,::1")


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "data"
    target.mkdir()
    monkeypatch.setenv("DATA_DIR", str(target))
    monkeypatch.setenv("JWT_SECRET", "test-secret-for-t1-only-not-for-production")
    monkeypatch.setenv("JWT_EXPIRE_MINUTES", "60")
    monkeypatch.setenv("ENCRYPTION_KEY", "t2-test-encryption-key-not-for-production")
    return target


@pytest.fixture()
def client(data_dir: Path) -> TestClient:
    from novel_assistant.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def register(client: TestClient, username: str, password: str = "password123"):
    return client.post("/api/auth/register", json={"username": username, "password": password})


def login(client: TestClient, username: str, password: str = "password123"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def wait_for_chat(client: TestClient, token: str, novel_id: str, agent_id: str, timeout: float = 20.0) -> dict:
    """后台生成：等到这个对话不再处于 running，返回对话记录。"""
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        response = client.get(f"/api/novels/{novel_id}/chat/{agent_id}", headers=auth_header(token))
        assert response.status_code == 200
        last = response.json()
        if last.get("status") not in {"running"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"对话在 {timeout} 秒内没有结束：{last.get('status')} {last.get('progress')}")
