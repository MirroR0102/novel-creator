from __future__ import annotations

import json
import os
import threading
import time
from uuid import uuid4
from datetime import datetime
from pathlib import Path

from novel_assistant.workspace import ensure_novel_alive

CHAT_DIR = "对话"
STALE_RUNNING_SECONDS = 20 * 60

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write(path: Path, text: str) -> None:
    """先写临时文件再替换，避免轮询读到写了一半的内容。"""
    tmp = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(50):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            # Windows 上目标文件正被读取时替换可能暂时失败，稍等再试。
            if attempt == 49:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.02)


def _read_json_with_retry(path: Path):
    last_error: Exception | None = None
    for attempt in range(20):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.02)
        except json.JSONDecodeError as exc:
            last_error = exc
            time.sleep(0.02)
    raise last_error  # type: ignore[misc]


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
    payload = _read_json_with_retry(path)
    messages = payload.get("messages") if isinstance(payload, dict) else payload
    if not isinstance(messages, list):
        return []
    return [item for item in messages if isinstance(item, dict)]


def _write_messages(folder: Path, agent_id: str, messages: list[dict[str, str]]) -> None:
    _atomic_write(
        chat_path(folder, agent_id),
        json.dumps({"agent_id": agent_id, "messages": messages}, ensure_ascii=False, indent=2) + "\n",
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
        _atomic_write(
            status_path(folder, agent_id),
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        )
    return payload


def load_status(folder: Path, agent_id: str) -> dict[str, str]:
    path = status_path(folder, agent_id)
    idle = {"status": "idle", "progress": "", "turn_id": "", "error": "", "updated_at": ""}
    if not path.exists():
        return idle
    try:
        payload = _read_json_with_retry(path)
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


def _status_is_active(payload: dict) -> bool:
    if str(payload.get("status") or "") != "running":
        return False
    updated_at = str(payload.get("updated_at") or "")
    if updated_at:
        try:
            updated = datetime.strptime(updated_at, "%Y-%m-%d %H:%M:%S")
            if (datetime.now() - updated).total_seconds() > STALE_RUNNING_SECONDS:
                return False
        except ValueError:
            pass
    return True


def _read_status_raw(folder: Path, agent_id: str) -> dict:
    path = status_path(folder, agent_id)
    if not path.exists():
        return {}
    try:
        payload = _read_json_with_retry(path)
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def is_running(folder: Path, agent_id: str) -> bool:
    with _lock_for(folder, agent_id):
        return _status_is_active(_read_status_raw(folder, agent_id))


def begin_turn(
    folder: Path,
    agent_id: str,
    turn_id: str,
    *,
    user_message: str | None = None,
    progress: str = "正在生成…",
    kind: str | None = None,
    agent_name: str | None = None,
    only_if_idle: bool = True,
) -> bool:
    """原子地占用这个对话，并可写入本轮用户消息。

    同一对话已在生成且未超时时，only_if_idle 为真则返回 False，不写入任何内容。
    """
    ensure_novel_alive(folder)
    with _lock_for(folder, agent_id):
        if only_if_idle and _status_is_active(_read_status_raw(folder, agent_id)):
            return False
        if user_message is not None:
            messages = _read_messages(folder, agent_id)
            item: dict[str, str] = {"role": "user", "content": user_message, "time": _now(), "turn_id": turn_id}
            if kind:
                item["kind"] = kind
            if agent_name:
                item["agent_name"] = agent_name
            messages.append(item)
            _write_messages(folder, agent_id, messages)
        payload = {
            "status": "running",
            "progress": progress,
            "turn_id": turn_id,
            "error": "",
            "updated_at": _now(),
        }
        _atomic_write(
            status_path(folder, agent_id),
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        )
    return True


INTERRUPTED_PROGRESS = "生成可能已中断，请重新发送。"


def interrupt_unfinished_runs(data_dir: Path) -> int:
    """服务刚启动时调用：把上次进程留下、仍标记为 running 的对话改成 interrupted。

    生成跑在本进程的后台线程里，进程刚启动时不可能还有本进程的生成在跑，
    所以此时看到的 running（包括被主智能体调用而运行中的子智能体对话）都是上次没跑完的。
    只改状态文件，不改对话记录，已经写入的用户消息和中间回复都保留。
    done、error、idle 等其他状态不动。返回改动的对话数。
    """
    users_root = Path(data_dir) / "users"
    if not users_root.is_dir():
        return 0
    changed = 0
    for path in sorted(users_root.glob(f"*/novels/*/{CHAT_DIR}/*.status.json")):
        folder = path.parent.parent
        agent_id = path.name[: -len(".status.json")]
        try:
            with _lock_for(folder, agent_id):
                if not path.exists():
                    continue
                try:
                    payload = _read_json_with_retry(path)
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(payload, dict) or str(payload.get("status") or "") != "running":
                    continue
                updated = {
                    "status": "interrupted",
                    "progress": INTERRUPTED_PROGRESS,
                    "turn_id": str(payload.get("turn_id") or ""),
                    "error": "",
                    "updated_at": _now(),
                }
                _atomic_write(path, json.dumps(updated, ensure_ascii=False, indent=2) + "\n")
                changed += 1
        except OSError:
            # 单个状态文件读写失败不应阻止服务启动。
            continue
    return changed
