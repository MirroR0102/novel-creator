from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

from novel_assistant.workspace import ensure_novel_alive

CHAT_DIR = "对话"
STALE_RUNNING_SECONDS = 20 * 60

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _lock_for(folder: Path, agent_id: str) -> threading.Lock:
    key = str((folder / CHAT_DIR / agent_id).resolve())
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _locks[key] = lock
        return lock


def chat_path(folder: Path, agent_id: str) -> Path:
    safe_id = "".join(ch for ch in agent_id if ch.isalnum() or ch in {"_", "-"})
    if not safe_id:
        raise ValueError("智能体编号不合法")
    ensure_novel_alive(folder)
    path = folder / CHAT_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path / f"{safe_id}.json"


def status_path(folder: Path, agent_id: str) -> Path:
    history = chat_path(folder, agent_id)
    return history.with_name(history.stem + ".status.json")


def _read_messages(folder: Path, agent_id: str) -> list[dict[str, str]]:
    path = chat_path(folder, agent_id)
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    messages = payload.get("messages") if isinstance(payload, dict) else payload
    if not isinstance(messages, list):
        return []
    return [item for item in messages if isinstance(item, dict)]


def _write_messages(folder: Path, agent_id: str, messages: list[dict[str, str]]) -> None:
    chat_path(folder, agent_id).write_text(
        json.dumps({"agent_id": agent_id, "messages": messages}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_history(folder: Path, agent_id: str) -> list[dict[str, str]]:
    with _lock_for(folder, agent_id):
        return _read_messages(folder, agent_id)


def append_history(
    folder: Path,
    agent_id: str,
    role: str,
    content: str,
    turn_id: str | None = None,
    *,
    kind: str | None = None,
    agent_name: str | None = None,
) -> list[dict[str, str]]:
    with _lock_for(folder, agent_id):
        messages = _read_messages(folder, agent_id)
        item: dict[str, str] = {"role": role, "content": content, "time": _now()}
        if turn_id:
            item["turn_id"] = turn_id
        if kind:
            item["kind"] = kind
        if agent_name:
            item["agent_name"] = agent_name
        messages.append(item)
        _write_messages(folder, agent_id, messages)
        return messages


def turn_has_subagent_replies(folder: Path, agent_id: str, turn_id: str) -> bool:
    with _lock_for(folder, agent_id):
        messages = _read_messages(folder, agent_id)
    return any(
        item.get("turn_id") == turn_id and item.get("kind") == "subagent"
        for item in messages
    )


def remove_turn_user_message(folder: Path, agent_id: str, turn_id: str) -> None:
    """生成失败时撤回这一轮刚写入的用户消息，避免留下没有回复的半截对话。"""
    with _lock_for(folder, agent_id):
        messages = _read_messages(folder, agent_id)
        kept = [
            item
            for item in messages
            if not (item.get("turn_id") == turn_id and item.get("role") == "user")
        ]
        if len(kept) != len(messages):
            _write_messages(folder, agent_id, kept)


def save_status(
    folder: Path,
    agent_id: str,
    *,
    status: str,
    progress: str = "",
    turn_id: str = "",
    error: str = "",
) -> dict[str, str]:
    payload = {
        "status": status,
        "progress": progress,
        "turn_id": turn_id,
        "error": error,
        "updated_at": _now(),
    }
    ensure_novel_alive(folder)
    with _lock_for(folder, agent_id):
        status_path(folder, agent_id).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return payload


def load_status(folder: Path, agent_id: str) -> dict[str, str]:
    path = status_path(folder, agent_id)
    idle = {"status": "idle", "progress": "", "turn_id": "", "error": "", "updated_at": ""}
    if not path.exists():
        return idle
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return idle
    if not isinstance(payload, dict):
        return idle
    status = str(payload.get("status") or "idle")
    updated_at = str(payload.get("updated_at") or "")
    if status == "running" and updated_at:
        try:
            updated = datetime.strptime(updated_at, "%Y-%m-%d %H:%M:%S")
            age = (datetime.now() - updated).total_seconds()
            if age > STALE_RUNNING_SECONDS:
                return {
                    "status": "interrupted",
                    "progress": "生成可能已中断，请重新发送。",
                    "turn_id": str(payload.get("turn_id") or ""),
                    "error": "",
                    "updated_at": updated_at,
                }
        except ValueError:
            pass
    return {
        "status": status,
        "progress": str(payload.get("progress") or ""),
        "turn_id": str(payload.get("turn_id") or ""),
        "error": str(payload.get("error") or ""),
        "updated_at": updated_at,
    }
