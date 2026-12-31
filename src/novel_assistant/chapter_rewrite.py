# -*- coding: utf-8 -*-
"""选区改稿：独立任务状态，不占用审稿智能体的对话记录。"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from uuid import uuid4

from novel_assistant.chapters import (
    ChapterConflictError,
    _check_chapter_content,
    _editable_chapter,
    _ensure_base_mtime,
)
from novel_assistant.conversations import load_status, save_status
from novel_assistant.llm_client import LlmError, TurnCancelled
from novel_assistant.workspace import WorkspaceError, ensure_novel_alive, file_lock, load_registry

logger = logging.getLogger(__name__)

STATUS_AGENT_ID = "_rewrite"
# 旧版改稿曾写入审稿对话的用户消息原文；展示时隐藏这类遗留记录。
LEGACY_REWRITE_USER_MESSAGE = "编辑器选区改稿"
BUSY_MESSAGE = "选区改稿正在进行中，请等待完成或先停止。"


class RewriteBusyError(Exception):
    def __init__(self, message: str = BUSY_MESSAGE) -> None:
        super().__init__(message)
        self.message = message


def _result_path(folder: Path) -> Path:
    from novel_assistant.conversations import status_path

    return status_path(folder, STATUS_AGENT_ID).with_name("_rewrite.result.json")


def _save_result(folder: Path, payload: dict | None) -> None:
    path = _result_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    if payload is None:
        path.unlink(missing_ok=True)
        return
    from novel_assistant.conversations import _atomic_write

    _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _load_result(folder: Path) -> dict | None:
    path = _result_path(folder)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def get_state(folder: Path) -> dict:
    ensure_novel_alive(folder)
    status = load_status(folder, STATUS_AGENT_ID)
    result = _load_result(folder)
    return {
        "running": status.get("status") == "running",
        "status": status.get("status") or "idle",
        "progress": status.get("progress") or "",
        "turn_id": status.get("turn_id") or "",
        "error": status.get("error") or "",
        "result": result,
    }


def preflight(folder: Path, payload) -> dict:
    ensure_novel_alive(folder)
    safe = _editable_chapter(payload.path)
    _check_chapter_content(payload.content)
    _check_chapter_content(payload.original)
    if not payload.instruction.strip() or "\x00" in payload.instruction:
        raise WorkspaceError("请输入有效的改稿要求")
    selected = payload.content[payload.start : payload.end]
    if payload.end > len(payload.content) or not selected.strip() or len(selected) > 12000:
        raise WorkspaceError("请选择 1 至 12000 字正文")
    with file_lock(folder, safe):
        path = folder / safe
        if not path.is_file():
            raise WorkspaceError("章节不存在或已被删除")
        _ensure_base_mtime(path, payload.base_mtime, "改稿")
        if path.read_text(encoding="utf-8") != payload.original:
            raise ChapterConflictError("正文已更新，请刷新后重新选择")
    return {
        "kind": "rewrite",
        "selected": selected,
        "instruction": payload.instruction,
        "before": payload.content[max(0, payload.start - 1500) : payload.start],
        "after": payload.content[payload.end : payload.end + 1500],
    }


def execute_task(folder, task, complete, context, on_progress, should_stop, agent_prompt=""):
    ensure_novel_alive(folder)
    on_progress("正在为所选段落生成改稿建议，正文不会自动写入")
    if should_stop():
        raise TurnCancelled()
    raw = complete(
        [
            {
                "role": "system",
                "content": agent_prompt
                + "\n你现在仅是选区改稿子智能体。仅输出 JSON："
                '{"replacement":"所选段落的完整替换文字"}。禁止 writes、路径、整章或文件操作。'
                "上下文只供参考，不得包含在替换文字中。",
            },
            {"role": "user", "content": json.dumps(task, ensure_ascii=False)},
        ]
    )
    if should_stop():
        raise TurnCancelled()
    from novel_assistant.orchestrator import parse_json_object

    parsed = parse_json_object(raw)
    replacement = parsed.get("replacement") if parsed else None
    if not isinstance(replacement, str) or not replacement.strip() or len(replacement) > 24000:
        raise WorkspaceError("模型未返回有效改稿建议，请重试")
    if set(parsed) != {"replacement"}:
        raise WorkspaceError("模型返回了选区之外的操作，已拒绝，请重试")
    _check_chapter_content(replacement)
    return json.dumps({"replacement": replacement}, ensure_ascii=False)


def _review_prompt(folder: Path) -> str:
    try:
        registry = load_registry(folder)
    except Exception:  # noqa: BLE001
        return ""
    for item in registry.get("agents") or []:
        if isinstance(item, dict) and str(item.get("id") or "") == "review":
            return str(item.get("prompt") or "")
    return ""


def start_rewrite(folder: Path, payload, *, session_factory, fernet, user_id: str) -> dict:
    """启动独立改稿任务：不写审稿对话，结果写在改稿状态里。"""
    from novel_assistant import orchestrator

    ensure_novel_alive(folder)
    if load_status(folder, STATUS_AGENT_ID).get("status") == "running":
        raise RewriteBusyError()
    task = preflight(folder, payload)
    probe = session_factory()
    try:
        orchestrator.ensure_llm_ready(probe, fernet, user_id)
    finally:
        try:
            probe.close()
        except Exception:  # noqa: BLE001
            pass
    turn_id = f"rw-{uuid4().hex[:12]}"
    _save_result(folder, None)
    orchestrator.register_turn(turn_id)
    save_status(
        folder,
        STATUS_AGENT_ID,
        status="running",
        progress="正在准备改稿…",
        turn_id=turn_id,
    )
    threading.Thread(
        target=_run_rewrite,
        args=(folder, turn_id, task, session_factory, fernet, user_id),
        name=f"rewrite-{turn_id}",
        daemon=True,
    ).start()
    return {
        "agent_id": STATUS_AGENT_ID,
        "turn_id": turn_id,
        "accepted": True,
        "status": "running",
    }


def stop_rewrite(folder: Path, turn_id: str | None = None) -> bool:
    from novel_assistant import orchestrator
    from novel_assistant.conversations import mark_turn_stopping

    status = load_status(folder, STATUS_AGENT_ID)
    if status.get("status") != "running":
        return False
    current = str(status.get("turn_id") or "")
    if turn_id and current and turn_id != current:
        return False
    target = turn_id or current
    if not target:
        return False
    if not orchestrator.request_turn_stop(target):
        return False
    mark_turn_stopping(folder, STATUS_AGENT_ID, target)
    return True


def _run_rewrite(folder: Path, turn_id: str, task: dict, session_factory, fernet, user_id: str) -> None:
    from novel_assistant import orchestrator

    db = session_factory()
    try:

        def should_stop() -> bool:
            return orchestrator.turn_stop_requested(turn_id)

        def on_progress(text: str) -> None:
            if load_status(folder, STATUS_AGENT_ID).get("turn_id") != turn_id:
                return
            save_status(
                folder,
                STATUS_AGENT_ID,
                status="running",
                progress=text or "正在生成改稿建议…",
                turn_id=turn_id,
            )

        def complete(messages):
            # 走 orchestrator.complete_for_user，便于测试与其他后台任务统一打补丁。
            return orchestrator.complete_for_user(
                db,
                fernet,
                user_id,
                messages,
                should_stop=should_stop,
            )

        reply = execute_task(
            folder,
            task,
            complete,
            "",
            on_progress,
            should_stop,
            agent_prompt=_review_prompt(folder),
        )
        if should_stop():
            raise TurnCancelled()
        parsed = json.loads(reply)
        _save_result(folder, parsed)
        save_status(folder, STATUS_AGENT_ID, status="done", progress="", turn_id=turn_id)
    except TurnCancelled:
        _save_result(folder, None)
        save_status(folder, STATUS_AGENT_ID, status="cancelled", progress="", turn_id=turn_id)
    except LlmError as exc:
        _save_result(folder, None)
        save_status(
            folder,
            STATUS_AGENT_ID,
            status="error",
            progress="",
            turn_id=turn_id,
            error=exc.message,
        )
    except WorkspaceError as exc:
        _save_result(folder, None)
        save_status(
            folder,
            STATUS_AGENT_ID,
            status="error",
            progress="",
            turn_id=turn_id,
            error=exc.message,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("选区改稿失败")
        _save_result(folder, None)
        save_status(
            folder,
            STATUS_AGENT_ID,
            status="error",
            progress="",
            turn_id=turn_id,
            error=str(exc) or "改稿失败，请重试",
        )
    finally:
        try:
            db.close()
        except Exception:  # noqa: BLE001
            pass
        from novel_assistant import orchestrator as orch

        orch.release_turn(turn_id)


def is_legacy_rewrite_pair(user_msg: dict | None, assistant_msg: dict | None) -> bool:
    """判断是否为旧版写入审稿对话的改稿请求/结果，供前端隐藏展示。"""
    if not user_msg or user_msg.get("role") != "user":
        return False
    if str(user_msg.get("content") or "") != LEGACY_REWRITE_USER_MESSAGE:
        return False
    if assistant_msg is None:
        return True
    if assistant_msg.get("role") != "assistant":
        return False
    if user_msg.get("turn_id") and assistant_msg.get("turn_id"):
        if user_msg.get("turn_id") != assistant_msg.get("turn_id"):
            return False
    try:
        parsed = json.loads(str(assistant_msg.get("content") or ""))
    except (TypeError, json.JSONDecodeError):
        return False
    return isinstance(parsed, dict) and set(parsed.keys()) == {"replacement"} and isinstance(
        parsed.get("replacement"), str
    )
