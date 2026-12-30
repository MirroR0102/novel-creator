"""圆桌会议：多位子智能体围绕一个议题分轮发言，再由主智能体汇总共识与分歧。

会议记录保存在 圆桌/会议.json（不在共享资料页展示，避免干扰智能体读取），
运行状态复用 conversations 的状态文件（agent_id = roundtable），
这样工作台的活动提示与启动时的中断清理都能直接生效。
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from novel_assistant import memory
from novel_assistant.chapter_history import atomic_write_text
from novel_assistant.conversations import load_status, save_status
from novel_assistant.workspace import (
    WorkspaceError,
    append_changelog,
    ensure_novel_alive,
    load_registry,
)

logger = logging.getLogger(__name__)

ROUNDTABLE_DIR = "圆桌"
SESSIONS_FILE = f"{ROUNDTABLE_DIR}/会议.json"
STATUS_AGENT_ID = "roundtable"
STATUS_NAME = "圆桌会议"
MAX_TOPIC_CHARS = 200
MAX_ROUNDS = 3
MIN_PARTICIPANTS = 2
MAX_PARTICIPANTS = 6
MAX_SESSIONS = 10
MAX_STATEMENT_CHARS = 4000
CONTEXT_MAX_CHARS = 12000
TRANSCRIPT_MAX_CHARS = 8000
SUMMARY_TRANSCRIPT_CHARS = 12000

_sessions_lock = threading.Lock()


class RoundtableBusyError(Exception):
    def __init__(self, message: str = "圆桌会议正在进行中，请等待当前会议结束或先停止。") -> None:
        super().__init__(message)
        self.message = message


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _sessions_path(folder: Path) -> Path:
    return folder / SESSIONS_FILE


def load_sessions(folder: Path) -> list[dict]:
    path = _sessions_path(folder)
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    sessions = payload.get("sessions") if isinstance(payload, dict) else None
    if not isinstance(sessions, list):
        return []
    return [item for item in sessions if isinstance(item, dict) and item.get("id")]


def _save_sessions(folder: Path, sessions: list[dict]) -> None:
    path = _sessions_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps({"sessions": sessions[:MAX_SESSIONS]}, ensure_ascii=False, indent=2) + "\n")


def _update_session(folder: Path, session_id: str, mutate) -> dict | None:
    with _sessions_lock:
        sessions = load_sessions(folder)
        for session in sessions:
            if session.get("id") == session_id:
                mutate(session)
                _save_sessions(folder, sessions)
                return session
    return None


def reconcile_stale(folder: Path) -> None:
    """服务重启或后台线程异常退出后，把仍标记 running 的会议改为 interrupted。"""
    status = load_status(folder, STATUS_AGENT_ID)
    if status.get("status") == "running":
        return
    with _sessions_lock:
        sessions = load_sessions(folder)
        changed = False
        for session in sessions:
            if session.get("status") == "running":
                session["status"] = "interrupted"
                session["progress"] = ""
                session["error"] = "服务重启或任务中断，本次会议未完成。"
                changed = True
        if changed:
            _save_sessions(folder, sessions)


def list_agents(folder: Path) -> list[dict]:
    try:
        registry = load_registry(folder)
    except Exception:  # noqa: BLE001 登记表异常时会议页仍可打开
        return []
    agents: list[dict] = []
    for item in registry.get("agents") or []:
        if isinstance(item, dict) and item.get("id"):
            agents.append(
                {
                    "id": str(item["id"]),
                    "name": str(item.get("name") or item["id"]),
                    "role": str(item.get("role") or ""),
                }
            )
    return agents


def _normalize_agents(folder: Path, agent_ids: list[str]) -> list[dict]:
    available = {item["id"]: item for item in list_agents(folder)}
    picked: list[dict] = []
    seen: set[str] = set()
    for raw in agent_ids or []:
        agent_id = str(raw or "").strip()
        if not agent_id or agent_id in seen:
            continue
        if agent_id not in available:
            raise WorkspaceError(f"没有找到子智能体：{agent_id}")
        seen.add(agent_id)
        picked.append({"id": available[agent_id]["id"], "name": available[agent_id]["name"]})
    if len(picked) < MIN_PARTICIPANTS:
        raise WorkspaceError(f"圆桌会议至少需要 {MIN_PARTICIPANTS} 位参与的子智能体")
    if len(picked) > MAX_PARTICIPANTS:
        raise WorkspaceError(f"圆桌会议最多 {MAX_PARTICIPANTS} 位参与的子智能体")
    return picked


def get_state(folder: Path) -> dict:
    ensure_novel_alive(folder)
    reconcile_stale(folder)
    status = load_status(folder, STATUS_AGENT_ID)
    with _sessions_lock:
        sessions = load_sessions(folder)
    return {
        "running": status.get("status") == "running",
        "progress": status.get("progress") or "",
        "session": sessions[0] if sessions else None,
        "sessions": sessions,
        "agents": list_agents(folder),
        "limits": {
            "max_topic_chars": MAX_TOPIC_CHARS,
            "max_rounds": MAX_ROUNDS,
            "min_participants": MIN_PARTICIPANTS,
            "max_participants": MAX_PARTICIPANTS,
        },
    }


def start_session(
    folder: Path,
    *,
    topic: str,
    agent_ids: list[str],
    rounds: int,
    session_factory,
    fernet,
    user_id: str,
) -> dict:
    from novel_assistant import orchestrator

    ensure_novel_alive(folder)
    cleaned_topic = " ".join(str(topic or "").split())
    if not cleaned_topic:
        raise WorkspaceError("请先填写会议议题")
    if len(cleaned_topic) > MAX_TOPIC_CHARS:
        raise WorkspaceError(f"会议议题最多 {MAX_TOPIC_CHARS} 个字符")
    try:
        round_count = int(rounds)
    except (TypeError, ValueError):
        round_count = 2
    if round_count < 1 or round_count > MAX_ROUNDS:
        raise WorkspaceError(f"讨论轮数需要在 1 到 {MAX_ROUNDS} 之间")
    participants = _normalize_agents(folder, agent_ids)

    reconcile_stale(folder)
    with _sessions_lock:
        if load_status(folder, STATUS_AGENT_ID).get("status") == "running":
            raise RoundtableBusyError()
        session_id = f"rt-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:4]}"
        session = {
            "id": session_id,
            "topic": cleaned_topic,
            "created_at": _now(),
            "rounds": round_count,
            "participants": participants,
            "status": "running",
            "progress": "正在准备会议…",
            "error": "",
            "statements": [],
            "summary": None,
        }
        sessions = load_sessions(folder)
        sessions.insert(0, session)
        _save_sessions(folder, sessions)

    orchestrator.register_turn(session_id)
    save_status(folder, STATUS_AGENT_ID, status="running", progress="正在准备圆桌会议…", turn_id=session_id)
    threading.Thread(
        target=_run_session,
        args=(folder, session_id, session_factory, fernet, user_id),
        name=f"roundtable-{session_id}",
        daemon=True,
    ).start()
    return {"session_id": session_id, "status": "running"}


def stop_session(folder: Path) -> bool:
    from novel_assistant import orchestrator

    reconcile_stale(folder)
    status = load_status(folder, STATUS_AGENT_ID)
    if status.get("status") != "running":
        return False
    turn_id = str(status.get("turn_id") or "")
    if not turn_id:
        return False
    if not orchestrator.request_turn_stop(turn_id):
        return False
    save_status(folder, STATUS_AGENT_ID, status="running", progress="正在停止…", turn_id=turn_id)
    return True


def _find_session(folder: Path, session_id: str) -> dict | None:
    with _sessions_lock:
        for session in load_sessions(folder):
            if session.get("id") == session_id:
                return dict(session)
    return None


def _set_progress(folder: Path, session_id: str, text: str) -> None:
    save_status(folder, STATUS_AGENT_ID, status="running", progress=text, turn_id=session_id)
    _update_session(folder, session_id, lambda session: session.__setitem__("progress", text))


def _finish_failed(folder: Path, session_id: str, message: str) -> None:
    def mark(session: dict) -> None:
        session["status"] = "failed"
        session["progress"] = ""
        session["error"] = message

    _update_session(folder, session_id, mark)
    save_status(folder, STATUS_AGENT_ID, status="error", progress="", turn_id=session_id, error=message)


def _clean_statement(raw: str) -> str:
    text = str(raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    if len(text) > MAX_STATEMENT_CHARS:
        text = text[:MAX_STATEMENT_CHARS].rstrip() + "\n…"
    return text or "（本次没有返回发言内容）"


def _transcript_text(statements: list[dict], limit: int) -> str:
    parts = [
        f"第{item.get('round')}轮 · {item.get('name')}：\n{item.get('content')}"
        for item in statements
    ]
    text = "\n\n".join(parts)
    if len(text) > limit:
        text = "（更早的发言已省略）\n" + text[-limit:]
    return text or "（暂无发言）"


def _statement_messages(
    agent: dict,
    topic: str,
    context: str,
    transcript: list[dict],
    round_no: int,
    rounds: int,
) -> list[dict]:
    if round_no == 1:
        instruction = "这是第 1 轮。请从你的职责出发，就议题给出明确观点、依据和具体建议，控制在 300 字以内。"
    elif round_no == rounds:
        instruction = (
            "这是最后一轮。请结合前面各轮发言，说明你赞同、反对或需要修正的地方，"
            "并给出最终立场和可执行的建议，控制在 300 字以内。"
        )
    else:
        instruction = (
            "请阅读其他成员的发言，指出你赞同、反对或需要补充的地方，修正或强化你的观点，控制在 300 字以内。"
        )
    system = (
        f"{agent.get('prompt') or agent.get('role') or agent.get('name')}\n\n"
        "你现在参加一场圆桌会议，只代表你的职责发言。直接输出发言正文（可用简短 Markdown 列表），"
        "不要输出 JSON，不要修改任何文件，也不要重复其他人的话。"
    )
    user = (
        f"会议议题：{topic}\n\n"
        f"共享资料：\n{context}\n\n"
        f"已有发言：\n{_transcript_text(transcript, TRANSCRIPT_MAX_CHARS)}\n\n"
        f"{instruction}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _clip_list(value, limit: int = 6, item_limit: int = 300) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for raw in value:
        text = str(raw or "").strip()
        if not text:
            continue
        items.append(text[:item_limit])
        if len(items) >= limit:
            break
    return items


def _summarize(
    folder: Path,
    registry: dict,
    topic: str,
    statements: list[dict],
    db,
    fernet,
    user_id: str,
    should_stop,
) -> dict:
    from novel_assistant import orchestrator

    main = registry.get("main") or {}
    system = (
        f"{main.get('prompt') or ''}\n\n"
        "你现在是圆桌会议主持人。请根据议题和各位成员的发言整理会议纪要，"
        "只输出 JSON，不要输出其他文字。"
    )
    user = (
        f"会议议题：{topic}\n\n"
        f"发言记录：\n{_transcript_text(statements, SUMMARY_TRANSCRIPT_CHARS)}\n\n"
        "只输出 JSON："
        '{"conclusion":"一两句话的总体结论","consensus":["达成的共识"],'
        '"disagreements":["仍存在的分歧"],"actions":["可执行的下一步"]}。'
        "没有的内容用空数组。"
    )
    raw = orchestrator.complete_for_user(
        db,
        fernet,
        user_id,
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        on_delta=lambda _piece: None,
        should_stop=should_stop,
    )
    parsed = orchestrator.parse_json_object(raw)
    if not isinstance(parsed, dict):
        return {
            "conclusion": str(raw or "").strip()[:2000],
            "consensus": [],
            "disagreements": [],
            "actions": [],
        }
    return {
        "conclusion": str(parsed.get("conclusion") or "").strip()[:2000],
        "consensus": _clip_list(parsed.get("consensus")),
        "disagreements": _clip_list(parsed.get("disagreements")),
        "actions": _clip_list(parsed.get("actions")),
    }


def _run_session(folder: Path, session_id: str, session_factory, fernet, user_id: str) -> None:
    from novel_assistant import orchestrator
    from novel_assistant.llm_client import LlmError, TurnCancelled

    def should_stop() -> bool:
        return orchestrator.turn_stop_requested(session_id)

    db = session_factory()
    try:
        session = _find_session(folder, session_id)
        if session is None:
            return
        topic = str(session.get("topic") or "")
        rounds = int(session.get("rounds") or 1)
        participants = session.get("participants") or []
        try:
            orchestrator.ensure_llm_ready(db, fernet, user_id)
        except LlmError as exc:
            _finish_failed(folder, session_id, exc.message)
            return
        registry = load_registry(folder)
        agents_by_id = {item["id"]: item for item in registry.get("agents") or []}
        context, _budget = orchestrator._context_plan(folder, STATUS_NAME, db, user_id)
        context_text = memory.clip_text(context, CONTEXT_MAX_CHARS)
        statements: list[dict] = []

        for round_no in range(1, rounds + 1):
            for participant in participants:
                if should_stop():
                    raise TurnCancelled()
                agent = agents_by_id.get(str(participant.get("id") or ""))
                if agent is None:
                    continue
                _set_progress(folder, session_id, f"第{round_no}轮 · {participant.get('name')} 发言中")
                messages = _statement_messages(agent, topic, context_text, statements, round_no, rounds)
                raw = orchestrator.complete_for_user(
                    db,
                    fernet,
                    user_id,
                    messages,
                    on_delta=lambda _piece: None,
                    should_stop=should_stop,
                )
                statement = {
                    "round": round_no,
                    "agent_id": str(agent.get("id") or participant.get("id")),
                    "name": str(agent.get("name") or participant.get("name")),
                    "content": _clean_statement(raw),
                }
                statements.append(statement)
                _update_session(folder, session_id, lambda item, statement=statement: item["statements"].append(statement))

        if should_stop():
            raise TurnCancelled()
        _set_progress(folder, session_id, "主持人正在汇总共识与分歧")
        summary = _summarize(folder, registry, topic, statements, db, fernet, user_id, should_stop)

        def finish(item: dict) -> None:
            item["summary"] = summary
            item["progress"] = ""
            item["status"] = "done"

        _update_session(folder, session_id, finish)
        append_changelog(folder, STATUS_NAME, f"圆桌会议：{topic}")
        save_status(folder, STATUS_AGENT_ID, status="done", progress="", turn_id=session_id)
    except TurnCancelled:
        def cancel(item: dict) -> None:
            item["status"] = "cancelled"
            item["progress"] = ""
            item["error"] = "会议已被停止。"

        _update_session(folder, session_id, cancel)
        save_status(folder, STATUS_AGENT_ID, status="cancelled", progress="", turn_id=session_id)
    except LlmError as exc:
        _finish_failed(folder, session_id, exc.message)
    except Exception:  # noqa: BLE001 圆桌会议失败不能影响服务
        logger.warning("圆桌会议运行失败：%s", session_id, exc_info=True)
        _finish_failed(folder, session_id, "圆桌会议运行失败，请稍后重试。")
    finally:
        db.close()
        orchestrator.release_turn(session_id)
