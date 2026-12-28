from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"


def test_deploy_files_exist():
    required = [
        DEPLOY / "部署说明.md",
        DEPLOY / "env.production.example",
        DEPLOY / "nginx.conf.example",
        DEPLOY / "novel-assistant.service",
        DEPLOY / "backup.sh",
        ROOT / "requirements.txt",
    ]
    for path in required:
        assert path.is_file(), path


def test_deploy_docs_cover_start_proxy_env_data_and_backup():
    text = (DEPLOY / "部署说明.md").read_text(encoding="utf-8")
    for needle in ("依赖", "启动", "Nginx", "JWT_SECRET", "ENCRYPTION_KEY", "DATA_DIR", "备份", "HTTPS"):
        assert needle in text


def test_production_env_example_has_secrets_and_data_dir():
    text = (DEPLOY / "env.production.example").read_text(encoding="utf-8")
    assert "JWT_SECRET=" in text
    assert "ENCRYPTION_KEY=" in text
    assert "DATA_DIR=" in text
    assert "APP_ENV=production" in text
    assert "please-change" in text or "change-this" in text


def test_nginx_example_proxies_to_local_app():
    text = (DEPLOY / "nginx.conf.example").read_text(encoding="utf-8")
    assert "proxy_pass" in text
    assert "127.0.0.1:8000" in text
    assert "ssl_certificate" in text


def test_systemd_unit_uses_env_file_and_data_dir():
    text = (DEPLOY / "novel-assistant.service").read_text(encoding="utf-8")
    assert "EnvironmentFile=" in text
    assert "uvicorn" in text
    assert "novel_assistant.main:app" in text


def test_secrets_are_not_hardcoded_in_source():
    source_files = list((ROOT / "src").rglob("*.py"))
    joined = "\n".join(path.read_text(encoding="utf-8") for path in source_files)
    assert "please-change-this-to-a-long-random-string" not in joined
    assert "JWT_SECRET" in (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "ENCRYPTION_KEY" in (ROOT / ".env.example").read_text(encoding="utf-8")


def test_production_refuses_to_start_without_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # 先在开发环境导入模块，避免模块级 app = create_app() 在 import 时就因生产环境缺密钥失败；
    # 这样单独运行本文件时也能稳定测到 create_app() 的拒绝启动逻辑。
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "import-data"))
    from novel_assistant import main as main_module

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)

    with pytest.raises(RuntimeError, match="JWT_SECRET|ENCRYPTION_KEY"):
        main_module.create_app()


def test_data_dir_can_live_outside_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "var-lib-novel"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("JWT_SECRET", "test-secret-for-t6")
    monkeypatch.setenv("ENCRYPTION_KEY", "test-encryption-for-t6")
    from novel_assistant.main import create_app

    create_app()
    assert data_dir.is_dir()
    assert (data_dir / "app.db").exists()
