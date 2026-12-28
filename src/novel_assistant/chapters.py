from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from novel_assistant.workspace import CHAPTER_DIR, WorkspaceError, ensure_novel_alive

SETTINGS_FILE = "写作设置.json"
TOC_NAME = "目录.md"
MAX_TARGET_WORDS = 10_000_000

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_WORD_RE = re.compile(r"[A-Za-z0-9]+")
_ARABIC_CHAPTER_RE = re.compile(r"第\s*([0-9]+)\s*章")
_CHINESE_CHAPTER_RE = re.compile(r"第\s*([零〇一二三四五六七八九十百两]+)\s*章")
_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100}


def count_words(text: str) -> int:
    """统计字数：中文按字计，连续英文/数字按一个词计，忽略空白与标点。"""
    if not text:
        return 0
    return len(_CJK_RE.findall(text)) + len(_WORD_RE.findall(text))


def _chinese_to_int(raw: str) -> int | None:
    total = 0
    current = 0
    for char in raw:
        if char in _CN_DIGITS:
            current = _CN_DIGITS[char]
        elif char in _CN_UNITS:
            if current == 0:
                current = 1
            total += current * _CN_UNITS[char]
            current = 0
        else:
            return None
    return total + current


def chapter_number(name: str) -> int | None:
    match = _ARABIC_CHAPTER_RE.search(name)
    if match:
        return int(match.group(1))
    match = _CHINESE_CHAPTER_RE.search(name)
    if match:
        return _chinese_to_int(match.group(1))
    return None


def _first_heading(content: str) -> str:
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return ""


def _read_settings(folder: Path) -> dict:
    path = folder / SETTINGS_FILE
    if not path.exists():
        return {"target_words": 0}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"target_words": 0}
    value = payload.get("target_words") if isinstance(payload, dict) else 0
    if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > MAX_TARGET_WORDS:
        value = 0
    return {"target_words": value}


def save_chapter_settings(folder: Path, target_words: int) -> dict:
    ensure_novel_alive(folder)
    if isinstance(target_words, bool) or not isinstance(target_words, int):
        raise WorkspaceError("目标字数必须是整数")
    if target_words < 0 or target_words > MAX_TARGET_WORDS:
        raise WorkspaceError("目标字数需在 0 到 1000 万之间")
    path = folder / SETTINGS_FILE
    path.write_text(json.dumps({"target_words": target_words}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"target_words": target_words}


def list_chapters(folder: Path) -> dict:
    ensure_novel_alive(folder)
    chapter_dir = folder / CHAPTER_DIR
    items: list[dict] = []
    if chapter_dir.exists():
        for path in chapter_dir.glob("*.md"):
            if path.name == TOC_NAME:
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
            number = chapter_number(path.stem)
            updated = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            items.append(
                {
                    "name": path.stem,
                    "path": f"{CHAPTER_DIR}/{path.name}",
                    "title": _first_heading(content) or path.stem,
                    "number": number,
                    "words": count_words(content),
                    "updated_at": updated,
                }
            )
    items.sort(key=lambda item: (item["number"] is None, item["number"] or 0, item["name"]))
    numbers = [item["number"] for item in items if item["number"] is not None]
    next_number = (max(numbers) if numbers else 0) + 1
    total_words = sum(item["words"] for item in items)
    return {
        "chapters": items,
        "count": len(items),
        "total_words": total_words,
        "target_words": _read_settings(folder)["target_words"],
        "next_number": next_number,
        "next_title": f"第{next_number}章",
    }


def next_chapter_prompt(info: dict) -> str:
    number = info["next_number"]
    existing = "、".join(item["name"] for item in info["chapters"]) or "暂无"
    return (
        f"请续写第{number}章。\n"
        f"要求：按大纲和已有章节推进剧情，保持人物与设定一致；"
        f"正文写入 章节/第{number}章.md，第一行使用「# 第{number}章 章节标题」的格式；"
        f"写完后把章节目录更新到 章节/目录.md。\n"
        f"已有章节：{existing}。"
    )
