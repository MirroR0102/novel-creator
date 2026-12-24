import base64
import hashlib
import secrets
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


def derive_fernet(secret: str) -> Fernet:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def load_or_create_encryption_key(data_dir: Path, configured: str) -> str:
    if configured.strip():
        return configured.strip()
    secret_path = data_dir / ".encryption_key"
    if secret_path.exists():
        value = secret_path.read_text(encoding="utf-8").strip()
        if value:
            return value
    value = secrets.token_urlsafe(48)
    secret_path.write_text(value, encoding="utf-8")
    return value


def encrypt_text(fernet: Fernet, value: str) -> str:
    return fernet.encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_text(fernet: Fernet, token: str) -> str:
    try:
        return fernet.decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("无法解密已保存的 API Key") from exc


def mask_api_key(suffix: str) -> str:
    return f"****{suffix}"


def key_suffix(api_key: str) -> str:
    cleaned = api_key.strip()
    if len(cleaned) <= 4:
        return cleaned
    return cleaned[-4:]
