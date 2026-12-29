from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_requirements_list_core_dependencies():
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "fastapi" in text
    assert "langgraph" in text
    assert "uvicorn" in text
    assert "sqlalchemy" in text
    assert "bcrypt" in text
    assert "cryptography" in text


def test_gitignore_excludes_data_secrets_venv_and_cache():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "data/" in text
    assert ".env" in text
    assert ".venv/" in text
    assert "__pycache__/" in text
    # 长期未跟踪的本地目录，避免 git status 噪音。
    assert ".workbuddy/" in text
    assert "docs/" in text
    # PDF 字体不随仓库分发。
    assert "src/novel_assistant/assets/*.ttf" in text


def test_project_is_git_repository():
    assert (ROOT / ".git").exists()
