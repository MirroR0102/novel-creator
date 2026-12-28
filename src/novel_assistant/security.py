import hashlib
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from novel_assistant.config import Settings

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def password_version(password_hash: str) -> str:
    """由当前密码哈希派生的令牌版本号；改密码后旧令牌自动失效。"""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


def create_access_token(user_id: str, settings: Settings, password_hash: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {"sub": user_id, "exp": expire, "pv": password_version(password_hash)}
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def decode_access_token(token: str, settings: Settings) -> tuple[str, str] | None:
    """返回 (user_id, password_version)；缺少版本号或令牌无效时返回 None。"""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None
    user_id = payload.get("sub")
    version = payload.get("pv")
    if not isinstance(user_id, str) or not user_id:
        return None
    if not isinstance(version, str) or not version:
        return None
    return user_id, version
