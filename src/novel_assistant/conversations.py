from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

CHAT_DIR = "对话"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def chat_path(folder: Path, agent_id: str) -> Path:
    safe_id = "".join(ch for ch in agent_id if ch.isalnum() or ch in {"_", "-"})
    if not safe_id:
        raise ValueError("智能体编号不合法")
    path = folder / CHAT_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path / f"{safe_id}.json"


def load_history(folder: Path, agent_id: str) -> list[dict[str, str]]:
    path = chat_path(folder, agent_id)
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    messages = payload.get("messages") if isinstance(payload, dict) else payload
    if not isinstance(messages, list):
        return []
    return [item for item in messages if isinstance(item, dict)]


def append_history(folder: Path, agent_id: str, role: str, content: str) -> list[dict[str, str]]:
    messages = load_history(folder, agent_id)
    messages.append({"role": role, "content": content, "time": _now()})
    chat_path(folder, agent_id).write_text(
        json.dumps({"agent_id": agent_id, "messages": messages}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return messages
