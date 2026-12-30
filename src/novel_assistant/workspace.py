from __future__ import annotations

import json
import logging
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from novel_assistant.chapter_history import (
    MAX_HISTORY_BYTES,
    SHARED_VERSION_FILES,
    ChapterHistoryError,
    atomic_write_text,
    get_history_version,
    list_history,
    snapshot_version,
    source_for_actor,
)
from novel_assistant.graph_files import render_graph_file
from novel_assistant.prompts import BUILTIN_AGENTS, main_agent_record
from novel_assistant.storage import ensure_novel_dir, novel_dir

SHARED_FILES = ("大纲.md", "世界观.md", "人物设定.md", "改动记录.md", "登记表.json")
CHAPTER_DIR = "章节"
GRAPH_DIR = "graphs"
CHANGELOG_FILE = "改动记录.md"
CHANGELOG_ARCHIVE_FILE = "改动记录.archive.md"
REGISTRY_FILE = "登记表.json"
DELETED_MARKER_TTL_SECONDS = 7 * 24 * 3600
# 改动记录只增不减会拖慢每次对话的读写；超过阈值时把旧条目搬到归档文件，
# 主文件只保留最近 KEEP 条，供智能体和页面继续查看。
CHANGELOG_MAX_ENTRIES = 2000
CHANGELOG_MAX_BYTES = 1024 * 1024
CHANGELOG_KEEP_ENTRIES = 500

logger = logging.getLogger(__name__)

# 改动记录和登记表都是「读—改—写」，同一进程里并发写入时用锁避免丢条目。
_changelog_lock = threading.Lock()
_registry_lock = threading.Lock()
# 每个文件一把锁：一次写入是「读旧内容 → 存快照 → 覆盖 → 记改动」，
# 不加锁时两处并发（主智能体对话 + 用户直接找子智能体对话）会静默丢掉其中一次改动。
_file_locks: dict[str, threading.Lock] = {}
_file_locks_guard = threading.Lock()


def deleted_marker(folder: Path) -> Path:
    return folder.parent / f".deleted-{folder.name}"


def novel_was_deleted(folder: Path) -> bool:
    return deleted_marker(folder).exists()


def ensure_novel_alive(folder: Path) -> None:
    if novel_was_deleted(folder):
        raise WorkspaceError("小说已删除")


def delete_novel_workspace(folder: Path) -> None:
    """删除这本小说的整个文件夹，并留下删除标记，避免仍在生成的任务把文件写回来。"""
    cleanup_stale_deleted_markers(folder.parent)
    marker = deleted_marker(folder)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("deleted\n", encoding="utf-8")
    try:
        if folder.exists():
            shutil.rmtree(folder)
    except OSError:
        # 文件夹没删干净时撤掉标记，否则这段记录会永久无法访问。
        marker.unlink(missing_ok=True)
        raise


def cleanup_stale_deleted_markers(root: Path, max_age_seconds: float = DELETED_MARKER_TTL_SECONDS) -> None:
    """清理很久以前删除小说留下的标记文件；超过保留期后残留的生成任务早已结束。"""
    if not root.is_dir():
        return
    cutoff = time.time() - max_age_seconds
    for marker in root.glob(".deleted-*"):
        try:
            if marker.stat().st_mtime < cutoff:
                marker.unlink(missing_ok=True)
        except OSError:
            continue


class WorkspaceError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class FileConflictError(WorkspaceError):
    """共享资料保存冲突：文件已在别处更新。"""


def file_mtime(folder: Path, relative: str) -> float | None:
    """文件当前修改时间；文件不存在时返回 None。"""
    ensure_novel_alive(folder)
    path = folder / _safe_relative_path(relative)
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def shared_write_guard(folder: Path, base_mtime: float | None) -> Callable[[Path], None]:
    """共享资料保存的冲突检查：带上 base_mtime 时，文件已被别处更新就拒绝覆盖。

    不带 base_mtime 时保持旧行为（导入、智能体写入等内部流程直接覆盖）。
    返回的函数在 workspace 的文件锁内、覆盖之前执行。
    """

    def guard(path: Path) -> None:
        ensure_novel_alive(folder)
        if base_mtime is None or not path.is_file():
            return
        if abs(path.stat().st_mtime - float(base_mtime)) > 1e-6:
            raise FileConflictError("文件已在别处更新，请刷新页面查看最新内容后再保存")

    return guard


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def resolve_novel_path(data_dir: Path, user_id: str, novel_id: str) -> Path:
    return novel_dir(data_dir, user_id, novel_id)


def _safe_relative_path(relative: str) -> Path:
    cleaned = relative.replace("\\", "/").strip().lstrip("/")
    if not cleaned or ".." in Path(cleaned).parts:
        raise WorkspaceError("文件路径不合法")
    path = Path(cleaned)
    if path.as_posix() in SHARED_FILES:
        return path
    if path.parts[0] == CHAPTER_DIR and len(path.parts) == 2:
        if path.suffix == ".md":
            return path
        import re

        if re.fullmatch(r"第[1-9][0-9]{0,6}章\.card\.json", path.name):
            return path
    raise WorkspaceError("只能读写共享资料或章节文件")


def chapter_relative(relative: str) -> Path | None:
    """章节文件的相对路径；不是章节文件时返回 None（路径非法时抛 WorkspaceError）。"""
    safe = _safe_relative_path(relative)
    if safe.parts[0] == CHAPTER_DIR and len(safe.parts) == 2 and safe.suffix == ".md":
        return safe
    return None


def file_lock(folder: Path, relative: Path | str) -> threading.Lock:
    """按文件路径缓存一把锁，用于串行化同一份资料的「读—存快照—覆盖—记改动」。"""
    key = str((folder / Path(relative)).resolve())
    with _file_locks_guard:
        lock = _file_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _file_locks[key] = lock
        return lock


def bootstrap_novel(data_dir: Path, user_id: str, novel_id: str, title: str) -> Path:
    folder = resolve_novel_path(data_dir, user_id, novel_id)
    ensure_novel_alive(folder)
    cleanup_stale_deleted_markers(folder.parent)
    folder = ensure_novel_dir(data_dir, user_id, novel_id)
    (folder / CHAPTER_DIR).mkdir(parents=True, exist_ok=True)
    (folder / GRAPH_DIR).mkdir(parents=True, exist_ok=True)

    defaults = {
        "大纲.md": f"# 大纲\n\n《{title}》的大纲尚未撰写。\n",
        "世界观.md": f"# 世界观\n\n《{title}》的世界观尚未撰写。\n",
        "人物设定.md": f"# 人物设定\n\n《{title}》的人物设定尚未撰写。\n",
        "章节/目录.md": f"# 章节目录\n\n《{title}》尚未开始分章写作。\n",
    }
    for relative, content in defaults.items():
        path = folder / relative
        if not path.exists():
            atomic_write_text(path, content)

    changelog = folder / CHANGELOG_FILE
    if not changelog.exists():
        atomic_write_text(
            changelog,
            f"# 改动记录\n\n- {_now()} | 系统 | 创建小说《{title}》，并初始化共享资料与五个基础子智能体\n",
        )

    registry = folder / REGISTRY_FILE
    if not registry.exists():
        payload = {
            "main": main_agent_record(),
            "agents": [{**item, "builtin": True} for item in BUILTIN_AGENTS],
        }
        atomic_write_text(registry, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

    main = main_agent_record()
    graph_targets = [(main["id"], main["name"], main["graph_file"])]
    graph_targets.extend((item["id"], item["name"], item["graph_file"]) for item in BUILTIN_AGENTS)
    for agent_id, agent_name, graph_file in graph_targets:
        path = folder / graph_file
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        if (
            (not path.exists())
            or "{agent_id}" in current
            or "{agent_name}" in current
            or "RUNTIME_HANDLER" not in current
        ):
            atomic_write_text(path, render_graph_file(agent_id, agent_name))
    (folder / "对话").mkdir(parents=True, exist_ok=True)
    return folder


def save_registry(folder: Path, payload: dict) -> None:
    ensure_novel_alive(folder)
    atomic_write_text(
        folder / REGISTRY_FILE,
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
    )


def add_custom_agent(folder: Path, agent_id: str, name: str, role: str, prompt: str) -> dict:
    graph_file = f"{GRAPH_DIR}/{agent_id}.py"
    graph_content = render_graph_file(agent_id, name)
    try:
        # 名称来自用户输入：先确认生成的 graph 是合法 Python，再登记，避免留下每次对话都加载失败的书。
        compile(graph_content, graph_file, "exec")
    except SyntaxError:
        raise WorkspaceError("子智能体名称无法生成合法的 graph 文件，请换一个名称后重试") from None
    with _registry_lock:
        registry = load_registry(folder)
        existing_ids = {registry["main"]["id"], *[item["id"] for item in registry.get("agents") or []]}
        existing_names = {item["name"] for item in registry.get("agents") or []}
        if agent_id in existing_ids:
            raise WorkspaceError("智能体编号已存在")
        if name in existing_names:
            raise WorkspaceError("已有同名子智能体")
        record = {
            "id": agent_id,
            "name": name,
            "role": role,
            "prompt": prompt,
            "graph_file": graph_file,
            "builtin": False,
        }
        registry.setdefault("agents", []).append(record)
        save_registry(folder, registry)
    atomic_write_text(folder / graph_file, graph_content)
    append_changelog(folder, "系统", f"新建子智能体「{name}」")
    return record


def load_registry(folder: Path) -> dict:
    path = folder / REGISTRY_FILE
    if not path.exists():
        raise WorkspaceError("登记表不存在")
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(folder: Path, relative: str) -> str:
    path = folder / _safe_relative_path(relative)
    if path.name.endswith(".card.json"):
        from novel_assistant.chapter_cards import load_card

        number = int(path.name[1:].split("章", 1)[0])
        card = load_card(folder, number)
        if card is None:
            raise WorkspaceError("章节卡不存在")
        return json.dumps(card, ensure_ascii=False, indent=2)
    if not path.exists():
        raise WorkspaceError("文件不存在")
    return path.read_text(encoding="utf-8")


def append_changelog(folder: Path, actor: str, summary: str) -> None:
    ensure_novel_alive(folder)
    path = folder / CHANGELOG_FILE
    with _changelog_lock:
        existing = path.read_text(encoding="utf-8") if path.exists() else "# 改动记录\n\n"
        if not existing.endswith("\n"):
            existing += "\n"
        atomic_write_text(path, existing + f"- {_now()} | {actor} | {summary}\n")
        archive_changelog_if_needed(folder)


def archive_changelog_if_needed(folder: Path) -> bool:
    """改动记录超过条数或体积阈值时，把较早的条目追加到归档文件。

    主文件保留标题和最近 CHANGELOG_KEEP_ENTRIES 条；归档文件只追加、不删除。
    返回是否发生了归档。
    """
    path = folder / CHANGELOG_FILE
    if not path.exists():
        return False
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    entries = [line for line in lines if line.startswith("- ")]
    if len(entries) <= CHANGELOG_MAX_ENTRIES and len(text.encode("utf-8")) <= CHANGELOG_MAX_BYTES:
        return False
    archived = entries[:-CHANGELOG_KEEP_ENTRIES]
    kept = entries[-CHANGELOG_KEEP_ENTRIES:]
    if not archived:
        return False
    archive = folder / CHANGELOG_ARCHIVE_FILE
    header = "" if archive.exists() else f"# 改动记录（归档）\n\n"
    previous = archive.read_text(encoding="utf-8") if archive.exists() else ""
    if previous and not previous.endswith("\n"):
        previous += "\n"
    atomic_write_text(archive, header + previous + "".join(archived))
    atomic_write_text(path, "# 改动记录\n\n" + "".join(kept))
    return True


def snapshot_before_overwrite(folder: Path, relative: Path, previous: str, source: str) -> str:
    """覆盖前把旧内容存成历史版本，返回要追加到改动记录里的说明（正常为空字符串）。

    旧内容超过 2MB 时历史版本会被跳过；这种情况必须写进改动记录，
    否则用户以为存了历史，实际什么都没有。
    """
    if len(previous.encode("utf-8")) > MAX_HISTORY_BYTES:
        return "（原内容超过 2MB，本次未保存历史版本）"
    try:
        snapshot_version(folder, relative.as_posix(), source)
    except Exception:
        logger.warning("保存历史版本失败：%s", relative.as_posix(), exc_info=True)
        return "（本次未能保存历史版本）"
    return ""


def write_shared_file(
    folder: Path,
    relative: str,
    content: str,
    actor: str,
    summary: str,
    *,
    source: str | None = None,
    guard: Callable[[Path], None] | None = None,
) -> str:
    """整篇覆盖共享资料或章节；同一文件上的读、存快照、写、记改动在一把锁里完成。

    guard 在锁内、覆盖之前调用，供调用方追加自己的冲突检查（例如章节的
    「写作智能体正在生成」与 base_mtime 校验）。source 覆盖历史版本来源标签。
    """
    ensure_novel_alive(folder)
    safe = _safe_relative_path(relative)
    if safe.name.endswith(".card.json"):
        raise WorkspaceError("章节卡只能通过章节卡任务保存")
    if safe.as_posix() in {CHANGELOG_FILE, REGISTRY_FILE}:
        raise WorkspaceError("改动记录和登记表不能通过该接口直接覆盖")
    with file_lock(folder, safe):
        path = folder / safe
        if guard is not None:
            guard(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        history_note = ""
        if path.is_file():
            try:
                previous = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                previous = None
            if previous is not None and previous != content:
                history_note = snapshot_before_overwrite(
                    folder, safe, previous, source or source_for_actor(actor)
                )
        atomic_write_text(path, content)
        append_changelog(
            folder,
            actor.strip() or "未知",
            (summary.strip() or f"更新了 {safe.as_posix()}") + history_note,
        )
        return path.read_text(encoding="utf-8")


def _version_target(relative: str) -> Path:
    """三份核心设定文件才有历史版本；改动记录、登记表、章节走各自的接口。"""
    safe = _safe_relative_path(relative)
    if safe.as_posix() not in SHARED_VERSION_FILES:
        raise WorkspaceError("只有大纲、世界观、人物设定保留历史版本")
    return safe


def list_file_history(folder: Path, relative: str) -> dict:
    """列出核心设定文件保存过的历史版本（新的在前）。"""
    ensure_novel_alive(folder)
    safe = _version_target(relative)
    try:
        versions = list_history(folder, safe.as_posix())
    except ChapterHistoryError as exc:
        raise WorkspaceError(exc.message) from None
    return {"path": safe.as_posix(), "versions": versions}


def read_file_history(folder: Path, relative: str, version_id: str) -> dict:
    """读取某个历史版本的正文，用于预览。"""
    ensure_novel_alive(folder)
    safe = _version_target(relative)
    try:
        return get_history_version(folder, safe.as_posix(), version_id)
    except ChapterHistoryError as exc:
        raise WorkspaceError(exc.message) from None


def restore_file_history(folder: Path, relative: str, version_id: str) -> dict:
    """把核心设定文件恢复到某个历史版本；恢复前把当前内容也存入历史。"""
    ensure_novel_alive(folder)
    safe = _version_target(relative)
    try:
        version = get_history_version(folder, safe.as_posix(), version_id)
    except ChapterHistoryError as exc:
        raise WorkspaceError(exc.message) from None
    path = folder / safe
    with file_lock(folder, safe):
        current = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        if current != version["content"]:
            note = ""
            if path.is_file():
                note = snapshot_before_overwrite(folder, safe, current, "restore")
            atomic_write_text(path, version["content"])
            append_changelog(
                folder,
                "用户",
                f"把 {safe.as_posix()} 恢复到 {version['created_at']} 的版本" + note,
            )
        restored = {
            key: version[key]
            for key in ("id", "created_at", "source", "source_label", "title", "words")
        }
        return {
            "path": safe.as_posix(),
            "content": path.read_text(encoding="utf-8"),
            "restored": restored,
        }


def read_for_agent(folder: Path, reader: str) -> dict:
    files: dict[str, str] = {}
    for name in ("大纲.md", "世界观.md", "人物设定.md", CHANGELOG_FILE):
        files[name] = read_text(folder, name)
    chapter_dir = folder / CHAPTER_DIR
    if chapter_dir.exists():
        for path in sorted(chapter_dir.glob("*.md")):
            files[f"{CHAPTER_DIR}/{path.name}"] = path.read_text(encoding="utf-8")
    from novel_assistant.chapter_cards import load_cards

    for card in load_cards(folder):
        files[f"{CHAPTER_DIR}/第{card['chapter']}章.card.json"] = json.dumps(card, ensure_ascii=False)
    return {
        "reader": reader,
        "files": files,
        "changelog": files[CHANGELOG_FILE],
        "registry": load_registry(folder),
    }
