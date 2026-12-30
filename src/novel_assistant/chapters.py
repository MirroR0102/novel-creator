from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from novel_assistant.chapter_history import (
    ChapterHistoryError,
    atomic_write_text,
    count_words,
    get_history_version,
    latest_version_mtime,
    list_history,
)
from novel_assistant.conversations import load_status
from novel_assistant.workspace import (
    CHAPTER_DIR,
    WorkspaceError,
    _safe_relative_path,
    append_changelog,
    ensure_novel_alive,
    file_lock,
    snapshot_before_overwrite,
)

SETTINGS_FILE = "写作设置.json"
TOC_NAME = "目录.md"
CARD_SUFFIX = ".card.json"
MAX_TARGET_WORDS = 10_000_000
MAX_CHAPTER_BYTES = 2 * 1024 * 1024
MAX_CHAPTER_TITLE_CHARS = 120
# 自动保存很频繁：同一个历史版本窗口内只保留一个版本和一条改动记录，
# 避免用户正常打字把之前的版本挤出最近 10 个历史版本。
AUTOSAVE_SNAPSHOT_INTERVAL = 180.0


class ChapterConflictError(WorkspaceError):
    """章节保存冲突：文件已被更新，或写作智能体正在生成。"""


def _check_chapter_content(content: str) -> None:
    if not isinstance(content, str):
        raise WorkspaceError("章节内容格式不正确")
    if "\x00" in content:
        raise WorkspaceError("章节内容包含非法字符")
    if len(content.encode("utf-8")) > MAX_CHAPTER_BYTES:
        raise WorkspaceError("章节内容过大（最多 2MB）")


def _editable_chapter(relative: str) -> Path:
    safe = _safe_relative_path(relative)
    if safe.parts[0] != CHAPTER_DIR or len(safe.parts) != 2 or safe.suffix != ".md":
        raise WorkspaceError("只能编辑章节文件")
    if safe.name == TOC_NAME:
        raise WorkspaceError("目录.md 不能在这里编辑")
    return safe


def _ensure_base_mtime(path: Path, base_mtime: float | None, action: str) -> None:
    """编辑前比对客户端拿到的 mtime，防止覆盖别人刚写进去的内容。"""
    if base_mtime is None:
        return
    try:
        base = float(base_mtime)
    except (TypeError, ValueError):
        raise WorkspaceError("章节版本信息不正确") from None
    if abs(path.stat().st_mtime - base) > 1e-6:
        raise ChapterConflictError(f"这一章刚刚被更新过，请刷新页面查看最新内容后再{action}")


def chapter_write_guard(
    folder: Path,
    base_mtime: float | None = None,
    *,
    require_mtime: bool = False,
) -> Callable[[Path], None]:
    """给 /files 接口写章节用的冲突检查：写作智能体生成中或版本已过期时抛冲突。

    require_mtime=True 时，覆盖已存在的章节必须带 base_mtime：不带就无法发现
    客户端读到旧版本之后的并发写入，宁可拒绝也不覆盖。新建章节不受影响；
    目录.md 由系统按章节列表重建，不算可编辑章节，也不要求 mtime。
    返回的函数在 workspace 的文件锁内、覆盖之前执行。
    """

    def guard(path: Path) -> None:
        ensure_novel_alive(folder)
        if load_status(folder, "chapters").get("status") == "running":
            raise ChapterConflictError("「分章节写作」智能体正在生成中，请等它完成后再保存")
        if not path.is_file():
            return
        if base_mtime is None:
            if require_mtime and path.name != TOC_NAME:
                raise WorkspaceError("这一章已经存在，请刷新页面后再修改")
            return
        _ensure_base_mtime(path, base_mtime, "保存")

    return guard


_ARABIC_CHAPTER_RE = re.compile(r"第\s*([0-9]+)\s*章")
_CHINESE_CHAPTER_RE = re.compile(r"第\s*([零〇一二三四五六七八九十百两]+)\s*章")
_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100}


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


def _clean_title(title: str, *, required: bool = False) -> str:
    """章节标题只允许单行文本，去掉首尾空白并限制长度。"""
    if title is None:
        title = ""
    if not isinstance(title, str):
        raise WorkspaceError("章节标题格式不正确")
    cleaned = " ".join(title.replace("\r", " ").replace("\n", " ").split())
    if len(cleaned) > MAX_CHAPTER_TITLE_CHARS:
        raise WorkspaceError(f"章节标题最多 {MAX_CHAPTER_TITLE_CHARS} 个字符")
    if required and not cleaned:
        raise WorkspaceError("章节标题不能为空")
    return cleaned


def _heading_for(number: int, title: str) -> str:
    """标题为空时用「第N章」；用户已经写了「第N章 …」时不重复加前缀。"""
    if not title:
        return f"第{number}章"
    if re.match(rf"^第\s*{number}\s*章", title):
        return title
    return f"第{number}章 {title}"


def _replace_heading(content: str, title: str) -> str:
    """把正文第一行的一级标题替换成新标题；没有标题行时补在开头。"""
    lines = content.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if line.strip().startswith("# "):
            ending = "\n" if line.endswith("\n") else ""
            lines[index] = f"# {title}{ending}"
            return "".join(lines)
    return f"# {title}\n\n" + content.lstrip("\n")


def _save_result(folder: Path, safe: Path, content: str | None = None) -> dict:
    """保存类接口的统一返回：章节信息与全书统计。"""
    info = list_chapters(folder)
    item = next((chapter for chapter in info["chapters"] if chapter["path"] == safe.as_posix()), None)
    if item is None:
        raise WorkspaceError("章节不存在或已被删除")
    result = {
        "chapter": item,
        "count": info["count"],
        "total_words": info["total_words"],
        "target_words": info["target_words"],
    }
    if content is not None:
        result["content"] = content
    return result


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
    atomic_write_text(path, json.dumps({"target_words": target_words}, ensure_ascii=False, indent=2) + "\n")
    return {"target_words": target_words}


def _chapter_item(path: Path) -> dict:
    content = path.read_text(encoding="utf-8", errors="replace")
    stat = path.stat()
    number = chapter_number(path.stem)
    return {
        "name": path.stem,
        "path": f"{CHAPTER_DIR}/{path.name}",
        "title": _first_heading(content) or path.stem,
        "number": number,
        "words": count_words(content),
        "updated_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
        "mtime": stat.st_mtime,
    }


def _load_cards(folder: Path) -> list[dict]:
    from novel_assistant.chapter_cards import load_cards

    return load_cards(folder)


def list_chapters(folder: Path) -> dict:
    ensure_novel_alive(folder)
    chapter_dir = folder / CHAPTER_DIR
    items: list[dict] = []
    if chapter_dir.exists():
        for path in chapter_dir.glob("*.md"):
            if path.name == TOC_NAME:
                continue
            items.append(_chapter_item(path))
    items.sort(key=lambda item: (item["number"] is None, item["number"] or 0, item["name"]))
    numbers = [item["number"] for item in items if item["number"] is not None]
    next_number = (max(numbers) if numbers else 0) + 1
    total_words = sum(item["words"] for item in items)

    cards = _load_cards(folder)
    by_filename: dict[str, dict] = {}
    by_number: dict[int, dict] = {}
    for card in cards:
        filename = str(card.get("filename") or "")
        if filename:
            by_filename[filename] = card
        number = card.get("chapter")
        if isinstance(number, int) and not isinstance(number, bool):
            by_number[number] = card
    for item in items:
        item["card"] = by_filename.get(item["path"]) or by_number.get(item["number"])

    return {
        "chapters": items,
        "cards": cards,
        "count": len(items),
        "total_words": total_words,
        "target_words": _read_settings(folder)["target_words"],
        "next_number": next_number,
        "next_title": f"第{next_number}章",
    }


def create_chapter(folder: Path, title: str = "") -> dict:
    """新建空白章节：取下一章号；该章已有写作卡时沿用卡片的正文路径，保持联动。"""
    ensure_novel_alive(folder)
    cleaned = _clean_title(title)
    if load_status(folder, "chapters").get("status") == "running":
        raise ChapterConflictError("「分章节写作」智能体正在生成中，请等它完成后再新建章节")
    info = list_chapters(folder)
    number = info["next_number"]
    card = next((item for item in info["cards"] if item.get("chapter") == number), None)
    filename = card["filename"] if card else f"{CHAPTER_DIR}/第{number}章.md"
    safe = _editable_chapter(filename)
    path = folder / safe
    content = f"# {_heading_for(number, cleaned)}\n\n"
    with file_lock(folder, safe):
        if path.exists():
            raise ChapterConflictError("这一章已存在，请刷新页面后查看")
        atomic_write_text(path, content)
        append_changelog(folder, "用户", f"新建章节 {safe.as_posix()}")
    return _save_result(folder, safe, content)


def rename_chapter(folder: Path, relative: str, title: str, base_mtime: float | None = None) -> dict:
    """修改章节标题（正文第一行标题），旧内容先存历史版本，正文其余部分不动。"""
    ensure_novel_alive(folder)
    cleaned = _clean_title(title, required=True)
    safe = _editable_chapter(relative)
    path = folder / safe
    with file_lock(folder, safe):
        if not path.exists() or not path.is_file():
            raise WorkspaceError("章节不存在或已被删除")
        if load_status(folder, "chapters").get("status") == "running":
            raise ChapterConflictError("「分章节写作」智能体正在生成中，请等它完成后再重命名")
        _ensure_base_mtime(path, base_mtime, "重命名")
        existing = path.read_text(encoding="utf-8", errors="replace")
        updated = _replace_heading(existing, cleaned)
        if updated != existing:
            note = snapshot_before_overwrite(folder, safe, existing, "manual")
            atomic_write_text(path, updated)
            append_changelog(folder, "用户", f"重命名章节 {safe.as_posix()}" + note)
    return _save_result(folder, safe, updated)


def delete_chapter(folder: Path, relative: str, base_mtime: float | None = None) -> dict:
    """删除章节正文与对应写作卡；删除前保留一份历史版本，重新建同名章节仍可找回。"""
    ensure_novel_alive(folder)
    safe = _editable_chapter(relative)
    path = folder / safe
    removed_card = False
    with file_lock(folder, safe):
        if not path.exists() or not path.is_file():
            raise WorkspaceError("章节不存在或已被删除")
        if load_status(folder, "chapters").get("status") == "running":
            raise ChapterConflictError("「分章节写作」智能体正在生成中，请等它完成后再删除")
        _ensure_base_mtime(path, base_mtime, "删除")
        existing = path.read_text(encoding="utf-8", errors="replace")
        snapshot_before_overwrite(folder, safe, existing, "manual")
        path.unlink()
        number = chapter_number(safe.stem)
        if number is not None:
            from novel_assistant.chapter_cards import card_path

            card_rel = card_path(number)
            # 和自动核对写卡保持相同的加锁顺序（先正文、后卡片），避免互相覆盖。
            with file_lock(folder, card_rel):
                card_file = folder / card_rel
                if card_file.is_file():
                    card_file.unlink(missing_ok=True)
                    removed_card = True
        append_changelog(
            folder,
            "用户",
            f"删除章节 {safe.as_posix()}" + ("（含写作卡）" if removed_card else ""),
        )
    info = list_chapters(folder)
    return {
        "deleted": safe.as_posix(),
        "removed_card": removed_card,
        "count": info["count"],
        "total_words": info["total_words"],
        "target_words": info["target_words"],
    }


def save_chapter_content(
    folder: Path,
    relative: str,
    content: str,
    base_mtime: float | None = None,
    base_content: str | None = None,
    autosave: bool = False,
) -> dict:
    """手动编辑已有章节并写回原文件，返回更新后的章节与全书统计。

    autosave=True 表示编辑器自动保存：仍然做完整的冲突检查，但历史版本和
    改动记录按 AUTOSAVE_SNAPSHOT_INTERVAL 节流，避免频繁打字刷掉历史版本。
    """
    ensure_novel_alive(folder)
    _check_chapter_content(content)
    safe = _editable_chapter(relative)
    path = folder / safe
    with file_lock(folder, safe):
        if not path.exists() or not path.is_file():
            raise WorkspaceError("章节不存在或已被删除")
        if load_status(folder, "chapters").get("status") == "running":
            raise ChapterConflictError("「分章节写作」智能体正在生成中，请等它完成后再保存")
        _ensure_base_mtime(path, base_mtime, "编辑")
        existing = path.read_text(encoding="utf-8", errors="replace")
        if base_content is not None and existing != base_content:
            raise ChapterConflictError("正文已更新，请保留草稿并刷新后重新修改")
        if existing != content:
            save_version = True
            if autosave:
                latest = latest_version_mtime(folder, safe.as_posix())
                save_version = latest is None or (time.time() - latest) >= AUTOSAVE_SNAPSHOT_INTERVAL
            if save_version:
                note = snapshot_before_overwrite(folder, safe, existing, "manual")
                atomic_write_text(path, content)
                append_changelog(folder, "用户", f"手动编辑了 {safe.as_posix()}" + note)
            else:
                atomic_write_text(path, content)
    return _save_result(folder, safe)


def _chapter_target(folder: Path, relative: str) -> Path:
    safe = _safe_relative_path(relative)
    if safe.parts[0] != CHAPTER_DIR or len(safe.parts) != 2 or safe.suffix != ".md":
        raise WorkspaceError("只能查看章节文件的历史记录")
    if safe.name == TOC_NAME:
        raise WorkspaceError("目录.md 没有章节历史记录")
    return safe


def list_chapter_history(folder: Path, relative: str) -> dict:
    ensure_novel_alive(folder)
    safe = _chapter_target(folder, relative)
    try:
        versions = list_history(folder, safe.as_posix())
    except ChapterHistoryError as exc:
        raise WorkspaceError(exc.message) from None
    return {"path": safe.as_posix(), "versions": versions}


def read_chapter_history(folder: Path, relative: str, version_id: str) -> dict:
    ensure_novel_alive(folder)
    safe = _chapter_target(folder, relative)
    try:
        return get_history_version(folder, safe.as_posix(), version_id)
    except ChapterHistoryError as exc:
        raise WorkspaceError(exc.message) from None


def restore_chapter_history(
    folder: Path,
    relative: str,
    version_id: str,
    base_mtime: float | None = None,
) -> dict:
    """把章节恢复到指定历史版本；当前内容会先存入历史，恢复本身也可撤销。"""
    ensure_novel_alive(folder)
    safe = _chapter_target(folder, relative)
    path = folder / safe
    with file_lock(folder, safe):
        if not path.exists() or not path.is_file():
            raise WorkspaceError("章节不存在或已被删除")
        if load_status(folder, "chapters").get("status") == "running":
            raise ChapterConflictError("「分章节写作」智能体正在生成中，请等它完成后再恢复")
        _ensure_base_mtime(path, base_mtime, "恢复")
        try:
            version = get_history_version(folder, safe.as_posix(), version_id)
        except ChapterHistoryError as exc:
            raise WorkspaceError(exc.message) from None
        existing = path.read_text(encoding="utf-8", errors="replace")
        if existing != version["content"]:
            note = snapshot_before_overwrite(folder, safe, existing, "restore")
            atomic_write_text(path, version["content"])
            append_changelog(
                folder,
                "用户",
                f"把 {safe.as_posix()} 恢复到 {version['created_at']} 的版本" + note,
            )
    info = list_chapters(folder)
    item = next((chapter for chapter in info["chapters"] if chapter["path"] == safe.as_posix()), None)
    if item is None:
        raise WorkspaceError("章节不存在或已被删除")
    restored = {key: version[key] for key in ("id", "created_at", "source", "source_label", "title", "words")}
    return {
        "chapter": item,
        "count": info["count"],
        "total_words": info["total_words"],
        "target_words": info["target_words"],
        "restored": restored,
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
