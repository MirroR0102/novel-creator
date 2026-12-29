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


def test_backup_script_snapshots_sqlite_consistently():
    """运行中的 WAL 数据库不能直接 tar：要先做一致性快照再打包。"""
    text = (DEPLOY / "backup.sh").read_text(encoding="utf-8")
    assert "VACUUM INTO" in text
    assert "sqlite3" in text
    assert '"${BASE}/${DB_NAME}-wal"' in text
    assert "sqlite3.backup" in text or "source.backup(target)" in text
    # 备份目录、保留策略和文件名格式保持不变。
    assert "novel-assistant-${STAMP}.tar.gz" in text
    assert "RETENTION_DAYS" in text
    assert "mtime" in text


def test_backup_script_excludes_secret_files_and_restricts_permissions():
    """密钥（.encryption_key / .jwt_secret）不能进备份，产物只允许管理员读。"""
    text = (DEPLOY / "backup.sh").read_text(encoding="utf-8")
    assert "--exclude='.encryption_key'" in text
    assert "--exclude='.jwt_secret'" in text
    # 数据目录里的那份也要按 BASE 前缀排除。
    assert '"${BASE}/.encryption_key"' in text
    assert '"${BASE}/.jwt_secret"' in text
    # 打包后复查产物，发现密钥就删掉这次备份。
    assert "tar -tzf" in text
    assert "encryption_key|jwt_secret" in text
    # 权限：目录 700、文件 600。
    assert "umask 077" in text
    assert 'chmod 700 "${BACKUP_ROOT}"' in text
    assert 'chmod 600 "${TARGET}"' in text

    docs = (DEPLOY / "部署说明.md").read_text(encoding="utf-8")
    assert ".encryption_key" in docs
    assert "无法解密" in docs
    assert "重新" in docs


def test_service_runs_single_worker_and_docs_explain_why():
    unit = (DEPLOY / "novel-assistant.service").read_text(encoding="utf-8")
    assert "--workers 1" in unit
    docs = (DEPLOY / "部署说明.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for text in (docs, readme):
        assert "--workers 1" in text
        assert "多 worker" in text
    # 说明必须覆盖受限的三类进程内状态。
    for needle in ("流式", "限流", "中断"):
        assert needle in docs


def test_env_example_marks_dev_secrets_optional_and_lists_cert_check():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "JWT_SECRET=\n" in text
    assert "ENCRYPTION_KEY=\n" in text
    assert "CERT_CHECK_HOST=" in text
    assert "CERT_CHECK_PORT=" in text
    assert "python -m novel_assistant" in text
    production = (DEPLOY / "env.production.example").read_text(encoding="utf-8")
    assert "NOVEL_PDF_FONT=" in production
    assert "CERT_CHECK_HOST=" in production

