import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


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
