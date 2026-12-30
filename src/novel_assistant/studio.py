"""工作台与设定中心：把共享资料、章节、历史改动和结构化 JSON 汇总给界面。

结构化 JSON 是派生视图，Markdown 仍是事实来源：
- 设定/人物.json、设定/世界观.json、设定/时间线.json、设定/伏笔.json
- 审稿报告.json
- 章节/第N章.card.json
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from novel_assistant.chapter_backfill import active_numbers
from novel_assistant.chapter_history import count_words
from novel_assistant.chapters import CHAPTER_DIR, TOC_NAME, list_chapters
from novel_assistant.conversations import load_status
from novel_assistant.workspace import CHANGELOG_FILE, load_registry, read_text

SETTINGS_DIR = "设定"
CHARACTERS_FILE = f"{SETTINGS_DIR}/人物.json"
WORLD_FILE = f"{SETTINGS_DIR}/世界观.json"
TIMELINE_FILE = f"{SETTINGS_DIR}/时间线.json"
FORESHADOWING_FILE = f"{SETTINGS_DIR}/伏笔.json"
REVIEW_FILE = "审稿报告.json"
CARD_SUFFIX = ".card.json"
PIPELINE_FILES = (
    ("outline", "大纲.md", "大纲"),
    ("world", "世界观.md", "世界观"),
    ("characters", "人物设定.md", "人物设定"),
)
RECENT_CHANGES_LIMIT = 20


def _read_json(path: Path) -> tuple[dict | None, float]:
    if not path.is_file():
        return None, 0.0
    try:
        mtime = path.stat().st_mtime
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, 0.0
    if not isinstance(payload, dict):
        return None, mtime
    return payload, mtime


def _mtime_text(mtime: float) -> str:
    if not mtime:
        return ""
    return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")


def _source_mtime(folder: Path, names: tuple[str, ...]) -> float:
    latest = 0.0
    for name in names:
        path = folder / name
        try:
            if path.is_file():
                latest = max(latest, path.stat().st_mtime)
        except OSError:
            continue
    return latest


def _chapter_source_mtime(folder: Path) -> float:
    latest = 0.0
    chapter_dir = folder / CHAPTER_DIR
    if not chapter_dir.is_dir():
        return latest
    for path in chapter_dir.glob("*.md"):
        if path.name == TOC_NAME:
            continue
        try:
            latest = max(latest, path.stat().st_mtime)
        except OSError:
            continue
    return latest


def _is_stale(structured_mtime: float, source_mtime: float) -> bool:
    return bool(structured_mtime and source_mtime and source_mtime > structured_mtime)


def _load_cards(folder: Path) -> list[dict]:
    from novel_assistant.chapter_cards import load_cards

    return load_cards(folder)


def _merge_chapters(info: dict, cards: list[dict]) -> list[dict]:
    by_filename: dict[str, dict] = {}
    by_number: dict[int, dict] = {}
    for card in cards:
        filename = str(card.get("filename") or "")
        if filename:
            by_filename[filename] = card
        number = card.get("chapter")
        if isinstance(number, int) and not isinstance(number, bool):
            by_number[number] = card

    entries: list[dict] = []
    file_paths: set[str] = set()
    for chapter in info.get("chapters") or []:
        file_paths.add(chapter["path"])
        card = by_filename.get(chapter["path"]) or by_number.get(chapter.get("number"))
        entry = dict(chapter)
        entry["card"] = card
        status = str((card or {}).get("status") or "written")
        # 已有正文但卡片还停在计划状态（例如用户直接手写），按初稿展示。
        if card and status in {"planned", "confirmed"}:
            status = "draft"
        entry["status"] = status
        entry["has_file"] = True
        entries.append(entry)

    for card in cards:
        filename = str(card.get("filename") or "")
        if filename and filename in file_paths:
            continue
        number = card.get("chapter") if isinstance(card.get("chapter"), int) else None
        card_title = str(card.get("title") or "").strip()
        if number is not None:
            title = f"第{number}章 {card_title}".strip()
            name = f"第{number}章"
        else:
            title = card_title or filename
            name = Path(filename).stem if filename else "未命名章节"
        entries.append(
            {
                "name": name,
                "path": filename or f"{CHAPTER_DIR}/{name}.md",
                "title": title,
                "number": number,
                "words": 0,
                "updated_at": str(card.get("updated_at") or ""),
                "mtime": 0.0,
                "card": card,
                "status": str(card.get("status") or "planned"),
                "has_file": False,
            }
        )

    entries.sort(key=lambda item: (item.get("number") is None, item.get("number") or 0, item.get("name") or ""))
    return entries


def _recent_changes(folder: Path, limit: int = RECENT_CHANGES_LIMIT) -> list[dict]:
    try:
        text = read_text(folder, CHANGELOG_FILE)
    except Exception:  # noqa: BLE001  改动记录读不到时工作台仍应显示其他内容
        return []
    entries: list[dict] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("- "):
            continue
        parts = stripped[2:].split(" | ", 2)
        if len(parts) == 3:
            when, actor, summary = parts
        elif len(parts) == 2:
            when, actor, summary = "", parts[0], parts[1]
        else:
            when, actor, summary = "", "", parts[0]
        entries.append({"time": when.strip(), "actor": actor.strip(), "summary": summary.strip()})
    return list(reversed(entries[-limit:]))


def _running_activity(folder: Path) -> list[dict]:
    try:
        registry = load_registry(folder)
    except Exception:  # noqa: BLE001
        return []
    agents = [{"id": "main", "name": str((registry.get("main") or {}).get("name") or "主智能体")}]
    for item in registry.get("agents") or []:
        if isinstance(item, dict) and item.get("id"):
            agents.append({"id": str(item["id"]), "name": str(item.get("name") or item["id"])})
    activity: list[dict] = []
    for agent in agents:
        try:
            status = load_status(folder, agent["id"])
        except Exception:  # noqa: BLE001
            continue
        if status.get("status") == "running":
            activity.append(
                {
                    "agent_id": agent["id"],
                    "name": agent["name"],
                    "progress": status.get("progress") or "正在生成…",
                }
            )
    try:
        meeting = load_status(folder, "roundtable")
    except Exception:  # noqa: BLE001
        meeting = {}
    if meeting.get("status") == "running":
        activity.append(
            {
                "agent_id": "roundtable",
                "name": "圆桌会议",
                "progress": meeting.get("progress") or "正在开会…",
            }
        )
    return activity


def _agent_progress(activity: list[dict], agent_id: str) -> str | None:
    for item in activity or []:
        if item.get("agent_id") == agent_id:
            return str(item.get("progress") or "")
    return None


def _plan_progress(activity: list[dict], backfilling: list[int]) -> str:
    """「章节计划」阶段是否在进行：写作卡生成/确认/核对，或后台自动核对。"""
    agent = _agent_progress(activity, "chapters")
    if agent is not None and any(word in agent for word in ("写作卡", "核对", "计划")):
        return agent
    if backfilling:
        shown = "、".join(str(number) for number in backfilling[:3])
        more = " 等" if len(backfilling) > 3 else ""
        return f"正在核对第{shown}章实际结果{more}"
    return ""


def _stage_progress(stage: dict, progress: str) -> dict:
    stage["running"] = bool(progress)
    stage["progress"] = progress or ""
    return stage


def _pipeline(
    folder: Path,
    cards: list[dict],
    chapter_entries: list[dict],
    review_summary: dict,
    review_available: bool,
    activity: list[dict] | None = None,
) -> list[dict]:
    activity = activity or []
    try:
        backfilling = sorted(active_numbers(folder))
    except Exception:  # noqa: BLE001 读取后台任务状态失败不影响工作台
        backfilling = []
    plan_progress = _plan_progress(activity, backfilling)
    chapter_agent = _agent_progress(activity, "chapters")
    plan_agent_running = chapter_agent is not None and any(
        word in chapter_agent for word in ("写作卡", "核对", "计划")
    )
    chapters_progress = chapter_agent if (chapter_agent is not None and not plan_agent_running) else ""

    stages: list[dict] = []
    for stage_id, filename, title in PIPELINE_FILES:
        try:
            content = read_text(folder, filename)
        except Exception:  # noqa: BLE001
            content = ""
        written = bool(content.strip()) and "尚未撰写" not in content
        words = count_words(content) if content else 0
        stages.append(
            _stage_progress(
                {
                    "id": stage_id,
                    "title": title,
                    "status": "done" if written else "empty",
                    "summary": f"已撰写 · {words} 字" if written else "尚未撰写",
                    "action": "file",
                    "target": filename,
                },
                _agent_progress(activity, stage_id) or "",
            )
        )

    planned_entries = [entry for entry in chapter_entries if not entry["has_file"]]
    if cards:
        summary = f"{len(cards)} 张章节卡"
        if planned_entries:
            summary += f"（{len(planned_entries)} 章待写）"
        stages.append(
            _stage_progress(
                {
                    "id": "chapter_plan",
                    "title": "章节计划",
                    "status": "done",
                    "summary": summary,
                    "action": "chapters",
                    "target": "",
                },
                plan_progress,
            )
        )
    else:
        stages.append(
            _stage_progress(
                {
                    "id": "chapter_plan",
                    "title": "章节计划",
                    "status": "empty",
                    "summary": "还没有章节写作卡",
                    "action": "chapters",
                    "target": "",
                },
                plan_progress,
            )
        )

    written_entries = [entry for entry in chapter_entries if entry["has_file"]]
    words_total = sum(int(entry.get("words") or 0) for entry in written_entries)
    if written_entries:
        stages.append(
            _stage_progress(
                {
                    "id": "chapters",
                    "title": "正文",
                    "status": "done",
                    "summary": f"{len(written_entries)} 章 · {words_total} 字",
                    "action": "chapters",
                    "target": "",
                },
                chapters_progress,
            )
        )
    elif planned_entries:
        stages.append(
            _stage_progress(
                {
                    "id": "chapters",
                    "title": "正文",
                    "status": "partial",
                    "summary": f"{len(planned_entries)} 章已有计划，尚未开始写作",
                    "action": "chapters",
                    "target": "",
                },
                chapters_progress,
            )
        )
    else:
        stages.append(
            _stage_progress(
                {
                    "id": "chapters",
                    "title": "正文",
                    "status": "empty",
                    "summary": "还没有章节正文",
                    "action": "chapters",
                    "target": "",
                },
                chapters_progress,
            )
        )

    review_progress = _agent_progress(activity, "review") or ""
    if review_available:
        open_count = int(review_summary.get("open") or 0)
        total = int(review_summary.get("total") or 0)
        stages.append(
            _stage_progress(
                {
                    "id": "review",
                    "title": "审稿",
                    "status": "done",
                    "summary": f"{total} 条问题 · {open_count} 条待处理" if total else "审稿完成，没有问题",
                    "action": "review",
                    "target": "",
                },
                review_progress,
            )
        )
    else:
        stages.append(
            _stage_progress(
                {
                    "id": "review",
                    "title": "审稿",
                    "status": "empty",
                    "summary": "还没有审稿报告",
                    "action": "review",
                    "target": "",
                },
                review_progress,
            )
        )
    return stages


def _characters_section(
    folder: Path,
    chapters_info: dict,
    chapter_texts: dict[str, str],
) -> dict:
    payload, mtime = _read_json(folder / CHARACTERS_FILE)
    if payload is None:
        return {"available": False, "updated_at": "", "stale": False, "items": [], "relationships": []}
    raw_items = payload.get("characters") if isinstance(payload.get("characters"), list) else []
    raw_relations = payload.get("relationships") if isinstance(payload.get("relationships"), list) else []
    items: list[dict] = []
    names: list[tuple[str, list[str]]] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        name = str(item.get("name") or "").strip()
        aliases = [str(alias) for alias in item.get("aliases") or [] if str(alias).strip()]
        names.append((name, aliases))
        items.append(item)
    appearances: dict[str, list[dict]] = {name: [] for name, _ in names if name}
    for chapter in chapters_info.get("chapters") or []:
        content = chapter_texts.get(chapter["path"], "")
        for name, aliases in names:
            if not name:
                continue
            if name in content or any(alias in content for alias in aliases):
                appearances[name].append(
                    {
                        "path": chapter["path"],
                        "name": chapter["name"],
                        "title": chapter["title"],
                        "number": chapter.get("number"),
                    }
                )
    for item in items:
        item["appearances"] = appearances.get(str(item.get("name") or "").strip(), [])
    relationships = [dict(rel) for rel in raw_relations if isinstance(rel, dict)]
    source_mtime = _source_mtime(folder, ("人物设定.md",))
    return {
        "available": True,
        "updated_at": str(payload.get("updated_at") or _mtime_text(mtime)),
        "stale": _is_stale(mtime, source_mtime),
        "items": items,
        "relationships": relationships,
    }


def _world_section(folder: Path) -> dict:
    payload, mtime = _read_json(folder / WORLD_FILE)
    if payload is None:
        return {"available": False, "updated_at": "", "stale": False, "summary": "", "sections": [], "facts": []}
    sections = []
    for raw in payload.get("sections") or []:
        if not isinstance(raw, dict):
            continue
        items = raw.get("items") if isinstance(raw.get("items"), list) else []
        sections.append(
            {
                "id": str(raw.get("id") or ""),
                "title": str(raw.get("title") or ""),
                "items": items,
            }
        )
    facts = [dict(item) for item in payload.get("facts") or [] if isinstance(item, dict)]
    source_mtime = _source_mtime(folder, ("世界观.md",))
    return {
        "available": True,
        "updated_at": str(payload.get("updated_at") or _mtime_text(mtime)),
        "stale": _is_stale(mtime, source_mtime),
        "summary": str(payload.get("summary") or ""),
        "sections": sections,
        "facts": facts,
    }


def _timeline_section(folder: Path) -> dict:
    payload, mtime = _read_json(folder / TIMELINE_FILE)
    if payload is None:
        return {"available": False, "updated_at": "", "stale": False, "events": []}
    events = [dict(event) for event in payload.get("events") or [] if isinstance(event, dict)]
    source_mtime = max(
        _source_mtime(folder, ("大纲.md", "人物设定.md")),
        _chapter_source_mtime(folder),
    )
    return {
        "available": True,
        "updated_at": str(payload.get("updated_at") or _mtime_text(mtime)),
        "stale": _is_stale(mtime, source_mtime),
        "events": events,
    }


def _foreshadowing_section(folder: Path) -> dict:
    payload, mtime = _read_json(folder / FORESHADOWING_FILE)
    if payload is None:
        return {"available": False, "updated_at": "", "stale": False, "items": []}
    items = [dict(item) for item in payload.get("items") or [] if isinstance(item, dict)]
    source_mtime = max(
        _source_mtime(folder, ("大纲.md", "人物设定.md")),
        _chapter_source_mtime(folder),
    )
    return {
        "available": True,
        "updated_at": str(payload.get("updated_at") or _mtime_text(mtime)),
        "stale": _is_stale(mtime, source_mtime),
        "items": items,
    }


def _review_section(folder: Path) -> dict:
    payload, mtime = _read_json(folder / REVIEW_FILE)
    if payload is None:
        return {
            "available": False,
            "updated_at": "",
            "stale": False,
            "by": "",
            "summary": {"total": 0, "open": 0, "fixed": 0, "ignored": 0, "errors": 0, "warnings": 0, "suggestions": 0},
            "issues": [],
        }
    issues = [dict(issue) for issue in payload.get("issues") or [] if isinstance(issue, dict)]
    open_count = sum(1 for issue in issues if str(issue.get("status") or "open") == "open")
    fixed_count = sum(1 for issue in issues if str(issue.get("status") or "") == "fixed")
    ignored_count = sum(1 for issue in issues if str(issue.get("status") or "") == "ignored")
    summary = {
        "total": len(issues),
        "open": open_count,
        "fixed": fixed_count,
        "ignored": ignored_count,
        "errors": sum(1 for issue in issues if issue.get("severity") == "error"),
        "warnings": sum(1 for issue in issues if issue.get("severity") == "warning"),
        "suggestions": sum(1 for issue in issues if issue.get("severity") == "suggestion"),
    }
    return {
        "available": True,
        "updated_at": str(payload.get("generated_at") or _mtime_text(mtime)),
        "stale": _is_stale(mtime, _chapter_source_mtime(folder)),
        "by": str(payload.get("by") or ""),
        "summary": summary,
        "issues": issues,
    }


def build_studio(folder: Path) -> dict:
    """汇总工作台与设定中心需要的全部数据。Markdown 文件缺失或 JSON 不存在时给出空结构。"""
    chapters_info = list_chapters(folder)
    chapter_texts: dict[str, str] = {}
    for chapter in chapters_info.get("chapters") or []:
        try:
            chapter_texts[chapter["path"]] = read_text(folder, chapter["path"])
        except Exception:  # noqa: BLE001
            chapter_texts[chapter["path"]] = ""

    cards = _load_cards(folder)
    chapter_entries = _merge_chapters(chapters_info, cards)
    characters = _characters_section(folder, chapters_info, chapter_texts)
    world = _world_section(folder)
    timeline = _timeline_section(folder)
    foreshadowing = _foreshadowing_section(folder)
    review = _review_section(folder)
    activity = _running_activity(folder)
    pipeline = _pipeline(folder, cards, chapter_entries, review["summary"], review["available"], activity)

    planned_entries = [entry for entry in chapter_entries if not entry["has_file"]]
    foreshadow_items = foreshadowing["items"]
    counts = {
        "total_words": int(chapters_info["total_words"]),
        "target_words": int(chapters_info["target_words"]),
        "chapter_count": int(chapters_info["count"]),
        "planned_count": len(planned_entries),
        "card_count": len(cards),
        "character_count": len(characters["items"]),
        "event_count": len(timeline["events"]),
        "foreshadowing_total": len(foreshadow_items),
        "foreshadowing_open": sum(
            1 for item in foreshadow_items if str(item.get("status") or "open") != "resolved"
        ),
        "issue_total": int(review["summary"]["total"]),
        "issue_open": int(review["summary"]["open"]),
    }
    workbench = {
        "counts": counts,
        "pipeline": pipeline,
        "chapters": chapter_entries,
        "recent_changes": _recent_changes(folder),
        "activity": activity,
        "active": bool(activity) or any(stage.get("running") for stage in pipeline),
    }
    return {
        "workbench": workbench,
        "characters": characters,
        "world": world,
        "timeline": timeline,
        "foreshadowing": foreshadowing,
        "review": review,
    }
