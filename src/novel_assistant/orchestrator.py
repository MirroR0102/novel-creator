from __future__ import annotations

import importlib.util
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from novel_assistant import context_budget, memory
from novel_assistant.chapters import chapter_number
from novel_assistant.conversations import append_history, begin_turn, save_status
from novel_assistant.graph_files import render_graph_file
from novel_assistant.llm_client import LlmError, TurnCancelled, complete_for_user, ensure_llm_ready
from novel_assistant.stream_parse import JsonReplyStreamExtractor
from novel_assistant.workspace import (
    CHANGELOG_FILE,
    CHAPTER_DIR,
    WorkspaceError,
    ensure_novel_alive,
    load_registry,
    read_for_agent,
    write_shared_file,
)

logger = logging.getLogger(__name__)

DELEGATED_KIND = "delegated"
DELEGATED_PROGRESS = "主智能体正在调用本智能体，正在生成…"
BUSY_MESSAGE = "这个对话正在生成中，请等当前回复完成后再发送。"
# 主智能体等待子智能体空闲的最长时间（秒），超时后报错让用户重试。
DELEGATED_WAIT_SECONDS = 300.0
# 流式输出期间刷新状态文件 updated_at 的最小间隔（秒），避免长回复被误判为已中断。
STATUS_TOUCH_INTERVAL_SECONDS = 30.0
# 共享资料注入模型的总字数上限，防止小说写长后每次调用都把整本书塞进 prompt。
SHARED_CONTEXT_MAX_CHARS = 30000
SHARED_DOC_MAX_CHARS = 6000
SHARED_CHANGELOG_CHARS = 2500
SHARED_REGISTRY_MAX_CHARS = 4000
SHARED_CATALOG_MAX_CHARS = 3000
# 用户点「停止」后写入对话的说明；这一轮算已取消，不是失败。
CANCELLED_NOTE = "（已停止生成，本轮被中止。）"

_cancel_events: dict[str, threading.Event] = {}
_cancel_guard = threading.Lock()


def register_turn(turn_id: str) -> None:
    """为一轮生成登记取消开关；已经存在时保留（避免晚到的停止请求被覆盖）。"""
    with _cancel_guard:
        _cancel_events.setdefault(turn_id, threading.Event())


def request_turn_stop(turn_id: str) -> bool:
    """给仍在登记中的轮次设置取消开关；这一轮早已结束时返回 False，不留残留记录。"""
    with _cancel_guard:
        event = _cancel_events.get(turn_id)
        if event is None:
            return False
        event.set()
        return True


def turn_stop_requested(turn_id: str) -> bool:
    with _cancel_guard:
        event = _cancel_events.get(turn_id)
        return bool(event and event.is_set())


def release_turn(turn_id: str) -> None:
    with _cancel_guard:
        _cancel_events.pop(turn_id, None)


class ChatBusyError(Exception):
    def __init__(self, message: str = BUSY_MESSAGE) -> None:
        super().__init__(message)
        self.message = message


def parse_json_object(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?", "", cleaned).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.S)
        if not match:
            return None
        try:
            payload = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
    return payload if isinstance(payload, dict) else None


def _history_block(
    folder: Path,
    agent_id: str,
    turn_id: str | None,
    budget: int | None = None,
) -> str:
    """读取某智能体的对话记忆；失败时退回空串，不能因此中断本轮生成。"""
    try:
        return memory.build_history_block(
            folder,
            agent_id,
            exclude_turn_id=turn_id,
            budget=budget,
        )
    except Exception:  # noqa: BLE001
        logger.warning("读取对话记忆失败：%s", agent_id, exc_info=True)
        return ""


def _context_plan(folder: Path, reader: str, db: Session | None, user_id: str) -> tuple[str, int]:
    """按用户模型窗口算预算：先给共享资料设上限，再把用剩的预算留给历史对话。"""
    total = context_budget.user_total_budget(db, user_id)
    context = _shared_context(folder, reader, max_chars=context_budget.shared_budget(total))
    history = context_budget.history_budget(total, len(context))
    return context, history


def _history_budget_for(folder: Path, reader: str, db: Session | None, user_id: str) -> int:
    total = context_budget.user_total_budget(db, user_id)
    context = _shared_context(folder, reader, max_chars=context_budget.shared_budget(total))
    return context_budget.history_budget(total, len(context))


def _refresh_memory(
    folder: Path,
    agent_id: str,
    reader: str,
    db: Session,
    fernet,
    user_id: str,
) -> None:
    """把滑出最近窗口的旧对话并入滚动摘要；失败只记日志。"""
    try:
        budget = _history_budget_for(folder, reader, db, user_id)
        memory.refresh_summary(
            folder,
            agent_id,
            complete=lambda messages: complete_for_user(db, fernet, user_id, messages),
            budget=budget,
        )
    except Exception:  # noqa: BLE001
        logger.debug("刷新对话摘要失败：%s", agent_id, exc_info=True)


def _schedule_folder_backfill(folder: Path, session_factory, fernet, user_id: str, db: Session) -> None:
    """智能体对话可能直接写入章节正文；本轮结束后补一次自动核对扫描。"""
    try:
        from novel_assistant import chapter_backfill

        ensure_llm_ready(db, fernet, user_id)
        chapter_backfill.schedule_stale(
            folder,
            session_factory=session_factory,
            fernet=fernet,
            user_id=user_id,
        )
    except Exception:  # noqa: BLE001
        logger.debug("扫描待核对章节失败", exc_info=True)


def _tail_clip(text: str, limit: int) -> str:
    """保留开头标题和最近的条目，用于改动记录这种只关心最新内容的文件。"""
    if len(text) <= limit:
        return text
    lines = text.splitlines(keepends=True)
    head = lines[0].strip() + "\n" if lines and lines[0].startswith("#") else ""
    note = "……（更早的条目已省略）\n"
    budget = limit - len(head) - len(note)
    if budget <= 0:
        return memory.clip_text(text, limit)
    return head + note + text[-budget:]


def _chapter_injection_key(name: str) -> tuple[bool, int, str]:
    """章节注入顺序：有章号的按章号从新到旧，没有章号的排在最后。

    不能直接按文件名倒序：那样「第9章」会排在「第10章」之后（字符串比较 9 > 1），
    最新写的第 10 章及之后反而最先被裁掉。
    """
    stem = name.rsplit("/", 1)[-1]
    if stem.endswith(".md"):
        stem = stem[:-3]
    number = chapter_number(stem)
    return (number is None, -(number or 0), name)


def _shared_context(
    folder: Path,
    reader: str,
    *,
    max_chars: int = SHARED_CONTEXT_MAX_CHARS,
) -> str:
    max_chars = max(1000, int(max_chars))
    # 小窗口模型下各部分上限跟着总预算按比例收紧，避免固定模块先把预算吃穿。
    registry_cap = min(SHARED_REGISTRY_MAX_CHARS, max(300, max_chars * 12 // 100))
    doc_cap = min(SHARED_DOC_MAX_CHARS, max(500, max_chars * 20 // 100))
    catalog_cap = min(SHARED_CATALOG_MAX_CHARS, max(200, max_chars * 8 // 100))
    changelog_cap = min(SHARED_CHANGELOG_CHARS, max(200, max_chars * 8 // 100))
    shared = read_for_agent(folder, reader)
    parts: list[str] = [f"当前阅读者：{reader}"]
    registry_text = json.dumps(shared["registry"], ensure_ascii=False, indent=2)
    parts.append("【登记表】\n" + memory.clip_text(registry_text, registry_cap))
    files = shared["files"]
    for name in ("大纲.md", "人物设定.md", "世界观.md"):
        content = files.get(name)
        if content is None:
            continue
        parts.append(f"【{name}】\n" + memory.clip_text(content, doc_cap))
    catalog_name = f"{CHAPTER_DIR}/目录.md"
    catalog = files.get(catalog_name)
    if catalog is not None:
        parts.append(f"【{catalog_name}】\n" + memory.clip_text(catalog, catalog_cap))
    changelog = files.get(CHANGELOG_FILE)
    if changelog is not None:
        parts.append(f"【{CHANGELOG_FILE}】\n" + _tail_clip(changelog, changelog_cap))
    used = sum(len(part) + 2 for part in parts)
    remaining = max(0, max_chars - used)
    chapters = sorted(
        (name for name in files if name.startswith(f"{CHAPTER_DIR}/") and name != catalog_name),
        key=_chapter_injection_key,
    )
    omitted: list[str] = []
    for name in chapters:
        header = f"【{name}】\n"
        if remaining <= len(header) + 200:
            omitted.append(name)
            continue
        body = memory.clip_text(files[name], remaining - len(header) - 2)
        section = header + body
        parts.append(section)
        remaining -= len(section) + 2
    if omitted:
        names = "、".join(name.split("/", 1)[-1] for name in omitted)
        parts.append(f"【篇幅所限未附上的章节】{names}")
    return "\n\n".join(parts)


def _find_agent(registry: dict, agent_id: str) -> dict[str, Any] | None:
    if agent_id == "main":
        return registry.get("main")
    for item in registry.get("agents") or []:
        if item.get("id") == agent_id:
            if agent_id == "chapters":
                from novel_assistant.prompts import BUILTIN_AGENTS

                current = next(agent for agent in BUILTIN_AGENTS if agent["id"] == "chapters")
                return {**item, "prompt": item["prompt"] + "\n\n" + current["prompt"]}
            return item
    return None


def _invoke_graph(folder: Path, agent: dict[str, Any], state: dict[str, Any], handler) -> dict[str, Any]:
    ensure_novel_alive(folder)
    graph_file = folder / agent["graph_file"]
    if not graph_file.exists():
        graph_file.write_text(render_graph_file(agent["id"], agent["name"]), encoding="utf-8")
    module_name = f"novel_graph_{agent['id']}_{uuid4().hex}"
    spec = importlib.util.spec_from_file_location(module_name, graph_file)
    if spec is None or spec.loader is None:
        raise LlmError("provider_error", f"无法加载智能体 graph：{agent['name']}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.RUNTIME_HANDLER = handler
    result = module.graph.invoke(state)
    return result if isinstance(result, dict) else dict(state)


def _apply_writes(folder: Path, actor: str, writes: list[Any]) -> None:
    for item in writes:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "").strip()
        content = item.get("content")
        if not path or content is None:
            continue
        summary = str(item.get("summary") or f"更新了 {path}")
        write_shared_file(folder, path, str(content), actor, summary)


def run_sub_agent(
    *,
    folder: Path,
    agent: dict[str, Any],
    message: str,
    db: Session,
    fernet,
    user_id: str,
    on_progress=None,
    on_delta=None,
    turn_id: str | None = None,
    should_stop=None,
) -> dict[str, Any]:
    if on_progress is not None:
        on_progress(f"正在调用「{agent['name']}」")
    context, history_budget = _context_plan(folder, agent["name"], db, user_id)
    history = _history_block(folder, agent["id"], turn_id, history_budget)
    history_section = f"之前的对话：\n{history}\n\n" if history else ""

    def handler(state: dict[str, Any]) -> dict[str, Any]:
        prompt = (
            f"{agent['prompt']}\n\n"
            "你必须只输出 JSON，不要输出其他文字。格式为："
            '{"reply":"给用户看的回复","writes":[{"path":"人物设定.md","content":"完整新内容","summary":"改了什么"}]}。'
            "如果不需要改文件，writes 用空数组。path 只能是 大纲.md、世界观.md、人物设定.md 或 章节/某章.md。章节卡只能到章节页生成、确认和回填，禁止通过 writes 写卡片。\n\n"
            f"{history_section}"
            f"共享资料：\n{context}\n\n用户说：{message}"
        )
        messages = [
            {"role": "system", "content": agent["prompt"]},
            {"role": "user", "content": prompt},
        ]
        if on_delta is None:
            # 主智能体委派子智能体时不向页面推送增量，但仍然用流式请求：
            # 一次性调用受 llm_client.TIMEOUT（90 秒）总时长限制，生成一整章正文很容易超时；
            # 流式只在两段之间计时，长输出不会因为总时长被判超时。
            raw = complete_for_user(
                db,
                fernet,
                user_id,
                messages,
                on_delta=lambda _piece: None,
                should_stop=should_stop,
            )
        else:
            # 直接和子智能体对话时流式显示；模型输出是 JSON，增量提取 reply 字段的文本。
            extractor = JsonReplyStreamExtractor()

            def emit(piece: str) -> None:
                visible = extractor.feed(piece)
                if visible:
                    on_delta(visible)

            raw = complete_for_user(db, fernet, user_id, messages, on_delta=emit, should_stop=should_stop)
        parsed = parse_json_object(raw) or {"reply": raw, "writes": []}
        reply = str(parsed.get("reply") or raw)
        writes = parsed.get("writes") if isinstance(parsed.get("writes"), list) else []
        _apply_writes(folder, agent["name"], writes)
        state["reply"] = reply
        state["writes"] = writes
        state["output"] = reply
        return state

    result = _invoke_graph(
        folder,
        agent,
        {"novel_id": folder.name, "user_input": message, "shared_context": context},
        handler,
    )
    return {
        "agent_id": agent["id"],
        "reply": str(result.get("reply") or result.get("output") or ""),
        "invoked_agents": [agent["id"]],
    }


def _plan_agents(
    registry: dict,
    message: str,
    db: Session,
    fernet,
    user_id: str,
    context: str,
    history: str = "",
    should_stop=None,
) -> list[str]:
    catalog = [
        {"id": item["id"], "name": item["name"], "role": item["role"]}
        for item in registry.get("agents") or []
    ]
    history_section = f"之前的对话：\n{history}\n\n" if history else ""
    raw = complete_for_user(
        db,
        fernet,
        user_id,
        [
            {"role": "system", "content": registry["main"]["prompt"]},
            {
                "role": "user",
                "content": (
                    "请给出调度计划。只输出 JSON："
                    '{"agents":["outline"],"reason":"..." }。'
                    "agents 里填写登记表中的子智能体 id，按执行顺序排列；如果不需要子智能体，返回空数组。\n"
                    f"可调用的子智能体：{json.dumps(catalog, ensure_ascii=False)}\n"
                    f"{history_section}"
                    f"共享资料摘要：\n{context[:4000]}\n"
                    f"用户说：{message}"
                ),
            },
        ],
        should_stop=should_stop,
    )
    parsed = parse_json_object(raw) or {}
    planned = parsed.get("agents") if isinstance(parsed.get("agents"), list) else []
    valid_ids = {item["id"] for item in registry.get("agents") or []}
    return [str(agent_id) for agent_id in planned if str(agent_id) in valid_ids]


def run_main_agent(
    *,
    folder: Path,
    message: str,
    db: Session,
    fernet,
    user_id: str,
    on_progress=None,
    on_delta=None,
    on_subagent=None,
    turn_id: str | None = None,
    should_stop=None,
) -> dict[str, Any]:
    registry = load_registry(folder)
    main = registry["main"]
    context, history_budget = _context_plan(folder, main["name"], db, user_id)
    history = _history_block(folder, "main", turn_id, history_budget)
    history_section = f"之前的对话：\n{history}\n\n" if history else ""
    invoked: list[str] = []
    sub_results: list[dict[str, Any]] = []

    def handler(state: dict[str, Any]) -> dict[str, Any]:
        if on_progress is not None:
            on_progress("正在安排要调用的子智能体")
        plan = _plan_agents(
            registry, message, db, fernet, user_id, context, history, should_stop=should_stop
        )
        for agent_id in plan:
            if should_stop is not None and should_stop():
                raise TurnCancelled()
            agent = _find_agent(registry, agent_id)
            if agent is None:
                continue
            sub_turn = _begin_delegated_turn(folder, agent, message, turn_id, should_stop)
            agent_name = str(agent.get("name") or agent_id)
            # 委托子智能体期间主智能体的 on_delta 不会触发（汇总阶段才有增量），
            # 子智能体自己也在长生成；用独立心跳同时刷新两边状态，避免超过 20 分钟后被当成已中断。
            heartbeat_stop = threading.Event()
            heartbeat = threading.Thread(
                target=_heartbeat_loop,
                args=(folder, agent_id, sub_turn, agent_name, on_progress, heartbeat_stop),
                name=f"novel-heartbeat-{sub_turn[:12]}",
                daemon=True,
            )
            heartbeat.start()
            try:
                try:
                    result = run_sub_agent(
                        folder=folder,
                        agent=agent,
                        message=message,
                        db=db,
                        fernet=fernet,
                        user_id=user_id,
                        on_progress=on_progress,
                        turn_id=sub_turn,
                        should_stop=should_stop,
                    )
                finally:
                    heartbeat_stop.set()
                    heartbeat.join(timeout=2.0)
            except Exception as exc:
                _finish_delegated_turn(
                    folder,
                    agent_id,
                    sub_turn,
                    error=exc,
                    cancelled=isinstance(exc, TurnCancelled),
                )
                raise
            _finish_delegated_turn(folder, agent_id, sub_turn, reply=str(result.get("reply") or ""))
            _refresh_memory(
                folder,
                agent_id,
                str(agent.get("name") or agent_id),
                db,
                fernet,
                user_id,
            )
            invoked.append(agent_id)
            sub_results.append(result)
            # 每个子智能体完成后立刻写入主对话，页面轮询时能先看到中间回复。
            if turn_id:
                append_history(
                    folder,
                    "main",
                    "assistant",
                    str(result.get("reply") or ""),
                    turn_id=turn_id,
                    kind="subagent",
                    agent_name=str(agent.get("name") or agent_id),
                )
            if on_subagent is not None:
                on_subagent(str(agent.get("name") or agent_id), str(result.get("reply") or ""))
        if on_progress is not None:
            on_progress("正在汇总回复")
        summary_input = json.dumps(sub_results, ensure_ascii=False, indent=2) if sub_results else "没有调用子智能体。"
        reply = complete_for_user(
            db,
            fernet,
            user_id,
            [
                {"role": "system", "content": main["prompt"]},
                {
                    "role": "user",
                    "content": (
                        f"请汇总各子智能体的结果，直接用中文回复用户。\n{history_section}用户原话：{message}\n"
                        f"子智能体结果：\n{summary_input}"
                    ),
                },
            ],
            on_delta=on_delta,
            should_stop=should_stop,
        )
        state["reply"] = reply
        state["invoked_agents"] = invoked
        state["output"] = reply
        return state

    result = _invoke_graph(
        folder,
        main,
        {"novel_id": folder.name, "user_input": message, "shared_context": context},
        handler,
    )
    return {
        "agent_id": "main",
        "reply": str(result.get("reply") or result.get("output") or ""),
        "invoked_agents": list(result.get("invoked_agents") or invoked),
    }


def _begin_delegated_turn(
    folder: Path,
    agent: dict[str, Any],
    message: str,
    main_turn_id: str | None,
    should_stop=None,
) -> str:
    """主智能体调用子智能体前，在该子智能体自己的对话里记下转交的用户原话，并标记为运行中。"""
    sub_turn = f"delegated-{main_turn_id or uuid4().hex}-{uuid4().hex[:8]}"
    deadline = time.monotonic() + DELEGATED_WAIT_SECONDS
    while not begin_turn(
        folder,
        agent["id"],
        sub_turn,
        user_message=message,
        progress=DELEGATED_PROGRESS,
        kind=DELEGATED_KIND,
        agent_name="主智能体",
    ):
        # 用户正在直接和这个子智能体对话时，等那一轮结束再写入，避免两轮交错；
        # 但等待要有上限，否则页面会一直停在「正在调用…」。
        if should_stop is not None and should_stop():
            raise TurnCancelled()
        ensure_novel_alive(folder)
        if time.monotonic() >= deadline:
            raise LlmError(
                "agent_busy",
                f"子智能体「{agent['name']}」正在处理其他对话，等待超时，请稍后再试",
            )
        time.sleep(0.3)
    return sub_turn


def _heartbeat_loop(
    folder: Path,
    agent_id: str,
    sub_turn: str,
    agent_name: str,
    on_progress,
    stop_event: threading.Event,
) -> None:
    """委托子智能体期间定期刷新主对话与子智能体状态文件的 updated_at。"""
    while not stop_event.wait(STATUS_TOUCH_INTERVAL_SECONDS):
        try:
            save_status(folder, agent_id, status="running", progress=DELEGATED_PROGRESS, turn_id=sub_turn)
            if on_progress is not None:
                on_progress(f"正在调用「{agent_name}」")
        except (WorkspaceError, OSError):
            logger.debug("刷新委托生成状态失败", exc_info=True)


def _finish_delegated_turn(
    folder: Path,
    agent_id: str,
    sub_turn: str,
    *,
    reply: str | None = None,
    error: Exception | None = None,
    cancelled: bool = False,
) -> None:
    try:
        if cancelled:
            append_history(folder, agent_id, "assistant", CANCELLED_NOTE, turn_id=sub_turn, kind="cancelled")
            save_status(folder, agent_id, status="cancelled", progress="", turn_id=sub_turn)
        elif error is None:
            append_history(folder, agent_id, "assistant", reply or "", turn_id=sub_turn, kind="final")
            save_status(folder, agent_id, status="done", progress="", turn_id=sub_turn)
        else:
            error_text = error.message if isinstance(error, LlmError) else "生成失败，请稍后重试"
            save_status(folder, agent_id, status="error", progress="", turn_id=sub_turn, error=error_text)
    except (WorkspaceError, OSError):
        pass


def prepare_chat_turn(
    *,
    folder: Path,
    agent_id: str,
    message: str,
    db: Session,
    fernet,
    user_id: str,
) -> str:
    """校验并接收这一轮：写入用户消息、标记运行中，然后立刻返回 turn_id。

    同一对话正在生成时抛出 ChatBusyError，不会重复写入。
    """
    registry = load_registry(folder)
    agent = _find_agent(registry, agent_id)
    if agent is None:
        raise LlmError("invalid_agent", "找不到这个智能体")
    ensure_llm_ready(db, fernet, user_id)
    turn_id = uuid4().hex
    register_turn(turn_id)
    if not begin_turn(folder, agent_id, turn_id, user_message=message, progress="正在生成…"):
        release_turn(turn_id)
        raise ChatBusyError()
    return turn_id


def execute_chat_turn(
    *,
    folder: Path,
    agent_id: str,
    message: str,
    turn_id: str,
    db: Session,
    fernet,
    user_id: str,
    on_event=None,
    card_task: dict | None = None,
) -> dict[str, Any]:
    """执行已经接收的这一轮生成。失败时保留用户消息和已写出的中间回复，并记录失败原因。

    on_event 用于向页面实时推送事件（progress / delta / subagent / done / error）；
    不传时行为与以前一致，状态和结果仍写入文件供轮询。
    """
    def emit(event: dict[str, Any]) -> None:
        if on_event is None:
            return
        try:
            on_event(event)
        except Exception:  # noqa: BLE001  推送失败不应影响生成本身
            logger.debug("推送对话事件失败", exc_info=True)

    progress_state = {"text": "正在生成…"}
    last_touch = {"at": time.monotonic()}
    partial = {"text": ""}

    def should_stop() -> bool:
        return turn_stop_requested(turn_id)

    def on_progress(text: str) -> None:
        progress_state["text"] = text
        last_touch["at"] = time.monotonic()
        save_status(folder, agent_id, status="running", progress=text, turn_id=turn_id)
        emit({"type": "progress", "text": text})

    def on_delta(text: str) -> None:
        if not text:
            return
        partial["text"] += text
        emit({"type": "delta", "text": text})
        now = time.monotonic()
        if now - last_touch["at"] >= STATUS_TOUCH_INTERVAL_SECONDS:
            # 流式回复可能持续很久，定期刷新状态时间，避免 20 分钟后被判定为「生成可能已中断」。
            last_touch["at"] = now
            try:
                save_status(
                    folder,
                    agent_id,
                    status="running",
                    progress=progress_state["text"],
                    turn_id=turn_id,
                )
            except (WorkspaceError, OSError):
                logger.debug("刷新对话状态失败", exc_info=True)

    def on_subagent(name: str, reply: str) -> None:
        emit({"type": "subagent", "agent_name": name, "content": reply})

    try:
        registry = load_registry(folder)
        agent = _find_agent(registry, agent_id)
        if agent is None:
            raise LlmError("invalid_agent", "找不到这个智能体")
        if card_task is not None:
            if card_task.get("kind") == "rewrite":
                from novel_assistant.chapter_rewrite import execute_task
            else:
                from novel_assistant.chapter_cards import execute_task

            context, _ = _context_plan(folder, agent["name"], db, user_id)

            def complete_card(messages):
                def touch(_piece):
                    if time.monotonic() - last_touch["at"] >= STATUS_TOUCH_INTERVAL_SECONDS:
                        on_progress(progress_state["text"])

                return complete_for_user(
                    db, fernet, user_id, messages, on_delta=touch, should_stop=should_stop
                )

            reply = execute_task(
                folder, card_task, complete_card, context, on_progress, should_stop,
                agent_prompt=agent["prompt"],
            )
            result = {"agent_id": agent_id, "reply": reply, "invoked_agents": [agent_id]}
        elif agent_id == "main":
            result = run_main_agent(
                folder=folder,
                message=message,
                db=db,
                fernet=fernet,
                user_id=user_id,
                on_progress=on_progress,
                on_delta=on_delta,
                on_subagent=on_subagent,
                turn_id=turn_id,
                should_stop=should_stop,
            )
        else:
            result = run_sub_agent(
                folder=folder,
                agent=agent,
                message=message,
                db=db,
                fernet=fernet,
                user_id=user_id,
                on_progress=on_progress,
                on_delta=on_delta,
                turn_id=turn_id,
                should_stop=should_stop,
            )
    except TurnCancelled:
        # 已写出的中间回复和已落盘的文件都保留，只补一条说明并标记为已取消。
        note = (partial["text"].rstrip() + "\n\n" + CANCELLED_NOTE) if partial["text"].strip() else CANCELLED_NOTE
        try:
            append_history(folder, agent_id, "assistant", note, turn_id=turn_id, kind="cancelled")
            save_status(folder, agent_id, status="cancelled", progress="", turn_id=turn_id)
        except (WorkspaceError, OSError):
            pass
        emit({"type": "cancelled", "turn_id": turn_id, "agent_id": agent_id})
        return {"agent_id": agent_id, "reply": note, "invoked_agents": [], "cancelled": True, "turn_id": turn_id}
    except Exception as exc:
        error_text = exc.message if isinstance(exc, (LlmError, WorkspaceError)) else "生成失败，请稍后重试"
        try:
            save_status(folder, agent_id, status="error", progress="", turn_id=turn_id, error=error_text)
        except (WorkspaceError, OSError):
            pass
        emit({"type": "error", "turn_id": turn_id, "message": error_text})
        raise
    append_history(folder, agent_id, "assistant", result["reply"], turn_id=turn_id, kind="final")
    save_status(folder, agent_id, status="done", progress="", turn_id=turn_id)
    result["turn_id"] = turn_id
    emit({"type": "done", "turn_id": turn_id, "agent_id": agent_id, "reply": result["reply"]})
    # 回复已经推给页面，这里再更新滚动摘要；多一次调用只发生在旧对话滑出最近窗口时。
    if not card_task or card_task.get("kind") != "rewrite":
        _refresh_memory(folder, agent_id, str(agent.get("name") or agent_id), db, fernet, user_id)
    return result


def run_chat_turn_in_background(
    *,
    session_factory,
    folder: Path,
    agent_id: str,
    message: str,
    turn_id: str,
    fernet,
    user_id: str,
    on_event=None,
    card_task: dict | None = None,
) -> None:
    """在后台线程里执行这一轮。使用独立的数据库会话，失败原因写入状态文件供页面轮询。"""
    db = session_factory()
    seen = {"type": ""}

    def forward(event: dict[str, Any]) -> None:
        seen["type"] = str(event.get("type") or "")
        if on_event is not None:
            try:
                on_event(event)
            except Exception:  # noqa: BLE001
                logger.debug("推送对话事件失败", exc_info=True)

    try:
        result = execute_chat_turn(
            folder=folder,
            agent_id=agent_id,
            message=message,
            turn_id=turn_id,
            db=db,
            fernet=fernet,
            user_id=user_id,
            on_event=forward if on_event is not None else None,
            card_task=card_task,
        )
        if card_task is None and not result.get("cancelled"):
            _schedule_folder_backfill(folder, session_factory, fernet, user_id, db)
    except Exception as exc:  # noqa: BLE001  失败原因已写入状态文件
        logger.info("后台生成结束但未成功：%s", exc)
        error_text = exc.message if isinstance(exc, (LlmError, WorkspaceError)) else "生成失败，请稍后重试"
        try:
            from novel_assistant.conversations import load_status

            current = load_status(folder, agent_id)
            if current.get("status") == "running" and current.get("turn_id") == turn_id:
                save_status(folder, agent_id, status="error", progress="", turn_id=turn_id, error=error_text)
        except Exception:  # noqa: BLE001  小说已删除时状态文件无法读取，仍要通知订阅者结束
            pass
        # 极早的失败（例如读取登记表失败）不会进入 execute_chat_turn 的推送分支，
        # 这里兜底发一条 error，保证事件通道一定关闭、已订阅的 SSE 不会一直挂起。
        if seen["type"] not in {"done", "error", "cancelled"}:
            try:
                forward({"type": "error", "turn_id": turn_id, "message": error_text})
            except Exception:  # noqa: BLE001
                pass
    finally:
        release_turn(turn_id)
        db.close()


def start_chat_turn_in_background(**kwargs) -> threading.Thread:
    thread = threading.Thread(
        target=run_chat_turn_in_background,
        kwargs=kwargs,
        name=f"novel-chat-{kwargs.get('turn_id', '')[:8]}",
        daemon=True,
    )
    thread.start()
    return thread


def generate_agent_prompt(
    *,
    folder: Path,
    name: str,
    duty: str,
    db: Session,
    fernet,
    user_id: str,
) -> str:
    ensure_llm_ready(db, fernet, user_id)
    context = _shared_context(folder, "主智能体")
    return complete_for_user(
        db,
        fernet,
        user_id,
        [
            {
                "role": "system",
                "content": "请为自建子智能体生成提示词。只输出提示词正文，不要解释。",
            },
            {
                "role": "user",
                "content": (
                    f"请为自建子智能体生成提示词。名称：{name}。职责：{duty}。\n"
                    f"本书已有设定：\n{context[:4000]}"
                ),
            },
        ],
    ).strip()
