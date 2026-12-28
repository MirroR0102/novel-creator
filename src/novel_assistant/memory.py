"""对话记忆：把最近几轮对话原文和更早对话的滚动摘要带进模型上下文。

每个智能体的对话记忆独立保存在 `对话/{agent_id}.memory.json`：
- summary：更早对话的滚动摘要；
- covered：对话记录里已经纳入摘要的消息条数（前缀长度）。
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Callable

from novel_assistant.conversations import _atomic_write, _read_json_with_retry, chat_path, load_history

logger = logging.getLogger(__name__)

# 最近几轮对话原文直接带给模型；更早的压缩进摘要。
RECENT_TURNS = 6
RECENT_CHARS = 5000
SUMMARY_CHARS = 1500
# 生成一次摘要时最多读入多少字的旧对话，避免摘要调用本身超长。
SUMMARY_INPUT_CHARS = 8000
# 子智能体的中间回复在主对话历史里只保留开头，避免占满窗口。
SUBAGENT_ENTRY_CHARS = 300
MEMORY_FILE_SUFFIX = ".memory.json"

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(folder: Path, agent_id: str) -> threading.Lock:
    key = str((folder / "对话" / agent_id).resolve())
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _locks[key] = lock
        return lock


def memory_path(folder: Path, agent_id: str) -> Path:
    chat = chat_path(folder, agent_id)
    if chat.stem.endswith(".memory"):
        return chat
    return chat.with_name(chat.stem + MEMORY_FILE_SUFFIX)


def clip_text(text: str, limit: int, note: str = "……（内容过长，已截断）") -> str:
    """按字数截断文本，截断时在末尾附一行提示，总长度不超过 limit。"""
    text = text or ""
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    keep = max(1, limit - len(note) - 1)
    return text[:keep].rstrip() + "\n" + note


def _load_memory(folder: Path, agent_id: str) -> dict:
    path = memory_path(folder, agent_id)
    if not path.exists():
        return {"summary": "", "covered": 0}
    try:
        payload = _read_json_with_retry(path)
    except (OSError, json.JSONDecodeError):
        return {"summary": "", "covered": 0}
    if not isinstance(payload, dict):
        return {"summary": "", "covered": 0}
    summary = str(payload.get("summary") or "").strip()
    try:
        covered = int(payload.get("covered") or 0)
    except (TypeError, ValueError):
        covered = 0
    if covered < 0 or not summary:
        return {"summary": "", "covered": 0}
    return {"summary": summary, "covered": covered}


def _save_memory(folder: Path, agent_id: str, summary: str, covered: int) -> None:
    payload = {"agent_id": agent_id, "summary": summary, "covered": covered}
    _atomic_write(
        memory_path(folder, agent_id),
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
    )


def _format_message(item: dict) -> str:
    role = str(item.get("role") or "")
    content = str(item.get("content") or "").strip()
    if not content:
        return ""
    kind = str(item.get("kind") or "")
    if role == "user":
        if kind == "delegated":
            return f"主智能体转交：{clip_text(content, SUBAGENT_ENTRY_CHARS)}"
        return f"用户：{content}"
    if role == "assistant":
        if kind == "subagent":
            name = str(item.get("agent_name") or "子智能体")
            return f"[子智能体·{name}] {clip_text(content, SUBAGENT_ENTRY_CHARS)}"
        return f"助手：{content}"
    return ""


def _select_recent(
    messages: list[dict],
    start_index: int,
    exclude_turn_id: str | None = None,
) -> list[tuple[int, str]]:
    """从 start_index 起从新到旧挑出最近几轮，返回 (原下标, 文本)，按时间正序。"""
    selected: list[tuple[int, str]] = []
    used = 0
    turns = 0
    for index in range(len(messages) - 1, start_index - 1, -1):
        item = messages[index]
        if not isinstance(item, dict):
            continue
        if exclude_turn_id and str(item.get("turn_id") or "") == exclude_turn_id:
            continue
        text = _format_message(item)
        if not text:
            continue
        if turns >= RECENT_TURNS:
            # 凑满轮数后不再往前拿，保证窗口从某一轮的用户消息开始，不切进半轮。
            break
        is_user = item.get("role") == "user"
        cost = len(text) + 1
        if used + cost > RECENT_CHARS:
            if selected:
                break
            # 最新一条本身就超预算时截断保留，不让窗口变空。
            text = clip_text(text, RECENT_CHARS)
            cost = len(text) + 1
        selected.append((index, text))
        used += cost
        if is_user:
            turns += 1
    selected.reverse()
    return selected


def build_history_block(folder: Path, agent_id: str, exclude_turn_id: str | None = None) -> str:
    """拼出注入模型提示词的对话记忆文本块；没有历史时返回空字符串。"""
    messages = load_history(folder, agent_id)
    memory = _load_memory(folder, agent_id)
    covered = memory["covered"]
    if covered > len(messages):
        # 对话记录被清空或重写时，旧摘要失效。
        memory = {"summary": "", "covered": 0}
        covered = 0
    selected = _select_recent(messages, covered, exclude_turn_id=exclude_turn_id)
    parts: list[str] = []
    if memory["summary"]:
        parts.append("【更早对话摘要】\n" + memory["summary"])
    if selected:
        parts.append("【最近对话】\n" + "\n".join(text for _, text in selected))
    return "\n\n".join(parts)


def _summary_prompt(old_summary: str, chunk_text: str) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": "你是对话记忆整理助手，负责把较早的对话压缩成一份简洁的中文摘要。",
        },
        {
            "role": "user",
            "content": (
                f"已有摘要：\n{old_summary or '（无）'}\n\n"
                f"新增对话（按时间顺序）：\n{chunk_text}\n\n"
                "请把已有摘要和新增对话合并成一份新的摘要，只输出摘要正文。要求：\n"
                "- 用简短条目记下：用户提出的明确要求与约定（文风、视角、禁忌、命名等）、"
                "被否决或放弃的方案、待办与未决事项、对文件的改动结论。\n"
                "- 剧情与设定细节以共享资料为准，不要抄写；不要编造对话里没有的内容。\n"
                f"- 控制在 {SUMMARY_CHARS} 字以内，不要解释。"
            ),
        },
    ]


def refresh_summary(
    folder: Path,
    agent_id: str,
    complete: Callable[[list[dict[str, str]]], str],
) -> bool:
    """把滑出最近窗口的旧对话并入滚动摘要。

    complete 接收 messages 列表返回模型回复文本。没有需要归档的旧对话时
    不调用模型，直接返回 False；摘要生成或写入失败同样返回 False，旧的
    摘要保持不动，不影响当前这一轮。
    """
    with _lock_for(folder, agent_id):
        try:
            messages = load_history(folder, agent_id)
            memory = _load_memory(folder, agent_id)
            covered = memory["covered"]
            if covered > len(messages):
                memory = {"summary": "", "covered": 0}
                covered = 0
            recent = _select_recent(messages, 0)
            if not recent:
                return False
            start = recent[0][0]
            if start <= covered:
                return False
            chunk = messages[covered:start]
            lines: list[str] = []
            used = 0
            for item in reversed(chunk):
                text = _format_message(item) if isinstance(item, dict) else ""
                if not text:
                    continue
                cost = len(text) + 1
                if used + cost > SUMMARY_INPUT_CHARS:
                    if not lines:
                        text = clip_text(text, SUMMARY_INPUT_CHARS)
                        cost = len(text) + 1
                    else:
                        break
                lines.append(text)
                used += cost
            lines.reverse()
            if not lines:
                return False
            reply = complete(_summary_prompt(memory["summary"], "\n".join(lines)))
            summary = clip_text(str(reply or "").strip(), SUMMARY_CHARS)
            if not summary:
                return False
            _save_memory(folder, agent_id, summary, start)
            return True
        except Exception:  # noqa: BLE001  摘要只是辅助记忆，失败不能影响正常对话
            logger.warning("更新对话摘要失败：%s", agent_id, exc_info=True)
            return False
