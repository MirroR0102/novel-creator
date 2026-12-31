from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from novel_assistant.config import Settings
from novel_assistant.crypto import decrypt_text
from novel_assistant.models import LlmSettings, TrialUsage

TRIAL_PROVIDER = "zhipu"
TRIAL_MODEL = "glm-4.7-flash"
TRIAL_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
DEFAULT_DAILY_CALLS = 30
DEFAULT_DAILY_CHARS = 30000
QUOTA_MESSAGE = "今日试用额度已用完，请在「模型设置」中填写自己的 API Key。"

_lock = threading.Lock()
_SHANGHAI = timezone(timedelta(hours=8))


def _settings() -> Settings:
    return Settings()


def trial_api_key() -> str:
    return (_settings().trial_llm_api_key or "").strip()


def trial_enabled() -> bool:
    return bool(trial_api_key())


def daily_call_limit() -> int:
    value = int(_settings().trial_llm_daily_calls or DEFAULT_DAILY_CALLS)
    return max(1, value)


def daily_char_limit() -> int:
    value = int(_settings().trial_llm_daily_chars or DEFAULT_DAILY_CHARS)
    return max(1, value)


def shanghai_day() -> str:
    return datetime.now(_SHANGHAI).strftime("%Y-%m-%d")


def user_has_own_key(db: Session, fernet, user_id: str) -> bool:
    saved = db.get(LlmSettings, user_id)
    if saved is None or not (saved.api_key_encrypted or "").strip():
        return False
    try:
        return bool(decrypt_text(fernet, saved.api_key_encrypted).strip())
    except ValueError:
        return False


def _usage(db: Session, user_id: str, day: str) -> TrialUsage | None:
    return db.get(TrialUsage, {"user_id": user_id, "day": day})


def user_model_source(db: Session, user_id: str) -> str:
    saved = db.get(LlmSettings, user_id)
    if saved is None:
        return ""
    return str(getattr(saved, "model_source", "") or "")


def user_prefers_trial(db: Session, user_id: str) -> bool:
    """默认使用服务器试用。只有明确选择自己的 Key 时才不用试用。"""
    return user_model_source(db, user_id) != "own"


def user_uses_trial(db: Session, fernet, user_id: str) -> bool:
    if not trial_enabled():
        return False
    if user_model_source(db, user_id) == "own" and user_has_own_key(db, fernet, user_id):
        return False
    return True


def trial_status(db: Session, fernet, user_id: str) -> dict:
    enabled = trial_enabled()
    own = user_has_own_key(db, fernet, user_id)
    prefers = user_prefers_trial(db, user_id)
    calls_limit = daily_call_limit()
    chars_limit = daily_char_limit()
    used_calls = 0
    used_chars = 0
    if enabled:
        row = _usage(db, user_id, shanghai_day())
        if row is not None:
            used_calls = int(row.calls or 0)
            used_chars = int(row.chars or 0)
    return {
        "trial_available": enabled,
        "using_trial": enabled and not (user_model_source(db, user_id) == "own" and own),
        "prefer_trial": prefers,
        "trial_model": TRIAL_MODEL if enabled else None,
        "trial_daily_calls": calls_limit if enabled else None,
        "trial_daily_chars": chars_limit if enabled else None,
        "trial_remaining_calls": max(0, calls_limit - used_calls) if enabled else None,
        "trial_remaining_chars": max(0, chars_limit - used_chars) if enabled else None,
    }


def quota_exhausted(db: Session, user_id: str) -> bool:
    row = _usage(db, user_id, shanghai_day())
    if row is None:
        return False
    return int(row.calls or 0) >= daily_call_limit() or int(row.chars or 0) >= daily_char_limit()


def message_chars(messages: list[dict[str, str]]) -> int:
    total = 0
    for item in messages:
        content = item.get("content") if isinstance(item, dict) else ""
        if isinstance(content, str):
            total += len(content)
    return total


def reserve_trial_call(db: Session, user_id: str, input_chars: int) -> None:
    from novel_assistant.llm_client import LlmError

    day = shanghai_day()
    with _lock:
        row = _usage(db, user_id, day)
        if row is None:
            row = TrialUsage(user_id=user_id, day=day, calls=0, chars=0)
            db.add(row)
            db.flush()
        calls = int(row.calls or 0)
        chars = int(row.chars or 0)
        if calls >= daily_call_limit() or chars >= daily_char_limit() or chars + max(0, input_chars) > daily_char_limit():
            db.rollback()
            raise LlmError("trial_quota_exceeded", QUOTA_MESSAGE)
        row.calls = calls + 1
        row.chars = chars + max(0, input_chars)
        db.commit()


def add_trial_output_chars(db: Session, user_id: str, output_chars: int) -> None:
    if output_chars <= 0:
        return
    day = shanghai_day()
    with _lock:
        row = _usage(db, user_id, day)
        if row is None:
            row = TrialUsage(user_id=user_id, day=day, calls=0, chars=0)
            db.add(row)
        row.chars = int(row.chars or 0) + output_chars
        db.commit()
