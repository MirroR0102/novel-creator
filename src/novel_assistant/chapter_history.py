from __future__ import annotations

import hashlib
import os
import re
import time
from datetime import datetime
from pathlib import Path

CHAPTER_DIR = "章节"
HISTORY_DIR = ".历史"
TOC_NAME = "目录.md"
MAX_VERSIONS = 10
MAX_HISTORY_BYTES = 2 * 1024 * 1024
# 三份核心设定文件同样会被智能体整篇覆盖（提示词要求返回「完整新内容」），
# 覆盖后没有原文就找不回来，所以和章节一样保存历史版本。
SHARED_VERSION_FILES = ("大纲.md", "世界观.md", "人物设定.md")

SOURCE_LABELS = {
    "manual": "手动编辑",
    "agent": "智能体写入",
    "restore": "恢复版本",
    "import": "导入",
}

_VERSION_RE = re.compile(r"^(\d{8}-\d{6}-\d{6})-(manual|agent|restore|import)$")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_WORD_RE = re.compile(r"[A-Za-z0-9]+")


class ChapterHistoryError(Exception):
    """章节历史记录相关错误（路径非法、版本不存在等）。"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def count_words(text: str) -> int:
    """统计字数：中文按字计，连续英文/数字按一个词计，忽略空白与标点。"""
    if not text:
        return 0
    return len(_CJK_RE.findall(text)) + len(_WORD_RE.findall(text))


def _first_heading(content: str) -> str:
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return ""


def atomic_write_text(path: Path, text: str) -> None:
    """先写临时文件再替换，避免中途失败把原章节写坏。"""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(50):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 49:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.02)


def _version_relative(relative: str) -> Path | None:
    """只接受 章节/*.md（不含目录.md）与三份核心设定文件，其余返回 None。"""
    cleaned = str(relative or "").replace("\\", "/").strip().lstrip("/")
    if not cleaned:
        return None
    candidate = Path(cleaned)
    if ".." in candidate.parts:
        return None
    if candidate.as_posix() in SHARED_VERSION_FILES:
        return candidate
    if len(candidate.parts) != 2 or candidate.parts[0] != CHAPTER_DIR:
        return None
    if candidate.suffix != ".md" or candidate.name == TOC_NAME:
        return None
    return candidate


def source_for_actor(actor: str) -> str:
    """把写入来源（改动记录里的 actor）映射为历史版本来源。"""
    value = (actor or "").strip()
    if value in {"用户", "手动编辑"}:
        return "manual"
    if value == "导入":
        return "import"
    return "agent"


def _history_dir(folder: Path, relative: Path) -> Path:
    stem = relative.stem
    safe = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]", "_", stem).strip("_") or "chapter"
    digest = hashlib.sha1(stem.encode("utf-8")).hexdigest()[:8]
    # 章节历史放在 章节/.历史 下；核心设定文件的历史放在小说根目录的 .历史 下。
    base = folder if relative.as_posix() in SHARED_VERSION_FILES else folder / CHAPTER_DIR
    return base / HISTORY_DIR / f"{safe}-{digest}"


def _version_files(folder: Path, relative: Path) -> list[Path]:
    directory = _history_dir(folder, relative)
    if not directory.is_dir():
        return []
    files = [path for path in directory.glob("*.md") if _VERSION_RE.match(path.stem)]
    files.sort(key=lambda path: path.stem)
    return files


def _version_item(path: Path, content: str) -> dict:
    match = _VERSION_RE.match(path.stem)
    version_id = path.stem
    source = match.group(2) if match else "agent"
    raw_time = match.group(1) if match else ""
    try:
        created = datetime.strptime(raw_time, "%Y%m%d-%H%M%S-%f")
        created_at = created.strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        created_at = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    return {
        "id": version_id,
        "created_at": created_at,
        "source": source,
        "source_label": SOURCE_LABELS.get(source, source),
        "title": _first_heading(content) or path.stem,
        "words": count_words(content),
    }


def _prune(folder: Path, relative: Path) -> None:
    files = _version_files(folder, relative)
    for stale in files[:-MAX_VERSIONS]:
        stale.unlink(missing_ok=True)


def snapshot_version(folder: Path, relative: str, source: str = "agent") -> dict | None:
    """把文件当前内容保存为一个历史版本；不支持的文件或内容未变化时返回 None。"""
    target = _version_relative(relative)
    if target is None:
        return None
    chapter_path = folder / target
    if not chapter_path.is_file():
        return None
    current = chapter_path.read_text(encoding="utf-8", errors="replace")
    if len(current.encode("utf-8")) > MAX_HISTORY_BYTES:
        return None
    if source not in SOURCE_LABELS:
        source = "agent"
    existing = _version_files(folder, target)
    if existing:
        latest = existing[-1]
        try:
            if latest.read_text(encoding="utf-8", errors="replace") == current:
                return None
        except OSError:
            pass
    directory = _history_dir(folder, target)
    directory.mkdir(parents=True, exist_ok=True)
    for _ in range(20):
        version_id = f"{datetime.now():%Y%m%d-%H%M%S-%f}-{source}"
        path = directory / f"{version_id}.md"
        if not path.exists():
            break
        time.sleep(0.000002)
    else:
        raise ChapterHistoryError("无法生成章节历史版本")
    atomic_write_text(path, current)
    _prune(folder, target)
    return _version_item(path, current)


def latest_version_mtime(folder: Path, relative: str) -> float | None:
    """最近一个历史版本的写入时间；没有历史版本或不支持的文件返回 None。"""
    target = _version_relative(relative)
    if target is None:
        return None
    files = _version_files(folder, target)
    if not files:
        return None
    try:
        return files[-1].stat().st_mtime
    except OSError:
        return None


def list_history(folder: Path, relative: str) -> list[dict]:
    """返回某个章节/设定文件的历史版本列表，新的在前。"""
    target = _version_relative(relative)
    if target is None:
        raise ChapterHistoryError("只能查看章节文件或核心设定文件的历史记录")
    items: list[dict] = []
    for path in reversed(_version_files(folder, target)):
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        items.append(_version_item(path, content))
    return items


def get_history_version(folder: Path, relative: str, version_id: str) -> dict:
    """读取某个历史版本的完整内容，用于预览或恢复。"""
    target = _version_relative(relative)
    if target is None:
        raise ChapterHistoryError("只能查看章节文件或核心设定文件的历史记录")
    if not _VERSION_RE.match(version_id or ""):
        raise ChapterHistoryError("历史版本不存在")
    path = _history_dir(folder, target) / f"{version_id}.md"
    if not path.is_file():
        raise ChapterHistoryError("历史版本不存在或已被清理")
    content = path.read_text(encoding="utf-8", errors="replace")
    item = _version_item(path, content)
    item["content"] = content
    return item
