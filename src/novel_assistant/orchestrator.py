from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from novel_assistant.conversations import append_history, remove_turn_user_message, save_status, turn_has_subagent_replies
from novel_assistant.graph_files import render_graph_file
from novel_assistant.llm_client import LlmError, complete_for_user, ensure_llm_ready
from novel_assistant.workspace import WorkspaceError, ensure_novel_alive, load_registry, read_for_agent, write_shared_file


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


def _shared_context(folder: Path, reader: str) -> str:
    shared = read_for_agent(folder, reader)
    parts = [f"当前阅读者：{reader}", "【登记表】", json.dumps(shared["registry"], ensure_ascii=False, indent=2)]
    for name, content in shared["files"].items():
        parts.append(f"【{name}】\n{content}")
    return "\n\n".join(parts)


def _find_agent(registry: dict, agent_id: str) -> dict[str, Any] | None:
    if agent_id == "main":
        return registry.get("main")
    for item in registry.get("agents") or []:
        if item.get("id") == agent_id:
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
) -> dict[str, Any]:
    if on_progress is not None:
        on_progress(f"正在调用「{agent['name']}」")
    context = _shared_context(folder, agent["name"])

    def handler(state: dict[str, Any]) -> dict[str, Any]:
        prompt = (
            f"{agent['prompt']}\n\n"
            "你必须只输出 JSON，不要输出其他文字。格式为："
            '{"reply":"给用户看的回复","writes":[{"path":"人物设定.md","content":"完整新内容","summary":"改了什么"}]}。'
            "如果不需要改文件，writes 用空数组。path 只能是 大纲.md、世界观.md、人物设定.md 或 章节/某章.md。\n\n"
            f"共享资料：\n{context}\n\n用户说：{message}"
        )
        raw = complete_for_user(
            db,
            fernet,
            user_id,
            [
                {"role": "system", "content": agent["prompt"]},
                {"role": "user", "content": prompt},
            ],
        )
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


def _plan_agents(registry: dict, message: str, db: Session, fernet, user_id: str, context: str) -> list[str]:
    catalog = [
        {"id": item["id"], "name": item["name"], "role": item["role"]}
        for item in registry.get("agents") or []
    ]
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
                    f"共享资料摘要：\n{context[:4000]}\n"
                    f"用户说：{message}"
                ),
            },
        ],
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
    turn_id: str | None = None,
) -> dict[str, Any]:
    registry = load_registry(folder)
    main = registry["main"]
    context = _shared_context(folder, main["name"])
    invoked: list[str] = []
    sub_results: list[dict[str, Any]] = []

    def handler(state: dict[str, Any]) -> dict[str, Any]:
        if on_progress is not None:
            on_progress("正在安排要调用的子智能体")
        plan = _plan_agents(registry, message, db, fernet, user_id, context)
        for agent_id in plan:
            agent = _find_agent(registry, agent_id)
            if agent is None:
                continue
            result = run_sub_agent(
                folder=folder,
                agent=agent,
                message=message,
                db=db,
                fernet=fernet,
                user_id=user_id,
                on_progress=on_progress,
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
                        f"请汇总各子智能体的结果，直接用中文回复用户。\n用户原话：{message}\n"
                        f"子智能体结果：\n{summary_input}"
                    ),
                },
            ],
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


def chat_with_agent(
    *,
    folder: Path,
    agent_id: str,
    message: str,
    db: Session,
    fernet,
    user_id: str,
) -> dict[str, Any]:
    registry = load_registry(folder)
    agent = _find_agent(registry, agent_id)
    if agent is None:
        raise LlmError("invalid_agent", "找不到这个智能体")
    ensure_llm_ready(db, fernet, user_id)

    turn_id = uuid4().hex

    def on_progress(text: str) -> None:
        save_status(folder, agent_id, status="running", progress=text, turn_id=turn_id)

    # 开始处理时就写入用户消息。页面或 Nginx 先超时后，刷新仍能看到这句话。
    append_history(folder, agent_id, "user", message, turn_id=turn_id)
    on_progress("正在生成…")
    try:
        if agent_id == "main":
            result = run_main_agent(
                folder=folder,
                message=message,
                db=db,
                fernet=fernet,
                user_id=user_id,
                on_progress=on_progress,
                turn_id=turn_id,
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
            )
    except Exception as exc:
        try:
            # 若本轮已写出子智能体中间回复，保留用户消息和这些中间回复，便于查看进度。
            if not turn_has_subagent_replies(folder, agent_id, turn_id):
                remove_turn_user_message(folder, agent_id, turn_id)
            error_text = exc.message if isinstance(exc, LlmError) else "生成失败，请稍后重试"
            save_status(folder, agent_id, status="error", progress="", turn_id=turn_id, error=error_text)
        except (WorkspaceError, OSError):
            pass
        raise
    append_history(folder, agent_id, "assistant", result["reply"], turn_id=turn_id, kind="final")
    save_status(folder, agent_id, status="done", progress="", turn_id=turn_id)
    result["turn_id"] = turn_id
    return result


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
