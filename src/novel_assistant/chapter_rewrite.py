import json
from pathlib import Path

from novel_assistant.chapters import (
    ChapterConflictError, _check_chapter_content, _editable_chapter, _ensure_base_mtime,
)
from novel_assistant.llm_client import TurnCancelled
from novel_assistant.workspace import WorkspaceError, ensure_novel_alive, file_lock


def preflight(folder: Path, payload) -> dict:
    ensure_novel_alive(folder)
    safe = _editable_chapter(payload.path)
    _check_chapter_content(payload.content)
    _check_chapter_content(payload.original)
    if not payload.instruction.strip() or "\x00" in payload.instruction:
        raise WorkspaceError("请输入有效的改稿要求")
    selected = payload.content[payload.start:payload.end]
    if payload.end > len(payload.content) or not selected.strip() or len(selected) > 12000:
        raise WorkspaceError("请选择 1 至 12000 字正文")
    with file_lock(folder, safe):
        path = folder / safe
        if not path.is_file():
            raise WorkspaceError("章节不存在或已被删除")
        _ensure_base_mtime(path, payload.base_mtime, "改稿")
        if path.read_text(encoding="utf-8") != payload.original:
            raise ChapterConflictError("正文已更新，请刷新后重新选择")
    return {"kind": "rewrite", "selected": selected, "instruction": payload.instruction,
            "before": payload.content[max(0, payload.start - 1500):payload.start],
            "after": payload.content[payload.end:payload.end + 1500]}


def execute_task(folder, task, complete, context, on_progress, should_stop, agent_prompt=""):
    ensure_novel_alive(folder)
    on_progress("正在为所选段落生成改稿建议，正文不会自动写入")
    if should_stop():
        raise TurnCancelled()
    raw = complete([
        {"role": "system", "content": agent_prompt + "\n你现在仅是选区改稿子智能体。仅输出 JSON："
         '{"replacement":"所选段落的完整替换文字"}。禁止 writes、路径、整章或文件操作。'
         "上下文只供参考，不得包含在替换文字中。"},
        {"role": "user", "content": json.dumps(task, ensure_ascii=False)},
    ])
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
