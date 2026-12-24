from pathlib import Path


def ensure_data_layout(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "users").mkdir(parents=True, exist_ok=True)


def user_dir(data_dir: Path, user_id: str) -> Path:
    return data_dir / "users" / user_id


def novels_dir(data_dir: Path, user_id: str) -> Path:
    return user_dir(data_dir, user_id) / "novels"


def novel_dir(data_dir: Path, user_id: str, novel_id: str) -> Path:
    return novels_dir(data_dir, user_id) / novel_id


def ensure_user_dir(data_dir: Path, user_id: str) -> Path:
    path = novels_dir(data_dir, user_id)
    path.mkdir(parents=True, exist_ok=True)
    return user_dir(data_dir, user_id)


def ensure_novel_dir(data_dir: Path, user_id: str, novel_id: str) -> Path:
    path = novel_dir(data_dir, user_id, novel_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_or_create_secret_file(data_dir: Path, filename: str, configured: str) -> str:
    if configured.strip():
        return configured.strip()
    secret_path = data_dir / filename
    if secret_path.exists():
        value = secret_path.read_text(encoding="utf-8").strip()
        if value:
            return value
    import secrets

    value = secrets.token_urlsafe(48)
    secret_path.write_text(value, encoding="utf-8")
    return value


def load_or_create_jwt_secret(data_dir: Path, configured: str) -> str:
    return load_or_create_secret_file(data_dir, ".jwt_secret", configured)
