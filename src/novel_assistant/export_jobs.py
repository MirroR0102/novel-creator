# -*- coding: utf-8 -*-
"""后台导出任务：可查询真实进度，可取消。"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from novel_assistant.chapter_history import atomic_write_text
from novel_assistant.export_files import (
    PdfFontMissingError,
    build_docx,
    build_md,
    build_pdf,
    build_txt,
)
from novel_assistant.workspace import WorkspaceError, ensure_novel_alive

logger = logging.getLogger(__name__)

EXPORT_DIR = "导出任务"
MAX_JOBS = 8
JOB_TTL_SECONDS = 3600
_jobs_guard = threading.Lock()
_cancel_flags: dict[str, threading.Event] = {}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _jobs_root(folder: Path) -> Path:
    return folder / EXPORT_DIR


def _job_dir(folder: Path, job_id: str) -> Path:
    safe = "".join(ch for ch in job_id if ch.isalnum() or ch in {"_", "-"})
    if not safe or safe != job_id:
        raise WorkspaceError("导出任务编号不合法")
    return _jobs_root(folder) / safe


def _meta_path(folder: Path, job_id: str) -> Path:
    return _job_dir(folder, job_id) / "status.json"


def _payload_path(folder: Path, job_id: str) -> Path:
    return _job_dir(folder, job_id) / "payload.bin"


def _read_meta(folder: Path, job_id: str) -> dict | None:
    path = _meta_path(folder, job_id)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _write_meta(folder: Path, job_id: str, meta: dict) -> None:
    path = _meta_path(folder, job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {**meta, "updated_at": _now()}
    atomic_write_text(path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n")


def _cleanup_old(folder: Path) -> None:
    root = _jobs_root(folder)
    if not root.is_dir():
        return
    entries: list[tuple[float, Path]] = []
    for child in root.iterdir():
        if not child.is_dir():
            continue
        meta_file = child / "status.json"
        try:
            mtime = meta_file.stat().st_mtime if meta_file.is_file() else child.stat().st_mtime
        except OSError:
            continue
        entries.append((mtime, child))
        meta = None
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else None
        except (OSError, json.JSONDecodeError):
            meta = None
        status = str((meta or {}).get("status") or "")
        age = time.time() - mtime
        if status in {"done", "cancelled", "error", "failed"} and age > JOB_TTL_SECONDS:
            _remove_tree(child)
            continue
        if age > JOB_TTL_SECONDS * 6:
            _remove_tree(child)
    # 超出数量时删最旧的已结束任务
    alive = [p for _, p in sorted(entries) if p.exists()]
    while len(alive) > MAX_JOBS:
        oldest = alive.pop(0)
        meta = _read_meta(folder, oldest.name)
        if meta and meta.get("status") == "running":
            alive.append(oldest)
            break
        _remove_tree(oldest)


def _remove_tree(path: Path) -> None:
    if not path.exists():
        return
    for child in sorted(path.rglob("*"), reverse=True):
        try:
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        except OSError:
            pass
    try:
        path.rmdir()
    except OSError:
        pass


def start_export(
    folder: Path,
    *,
    title: str,
    format: str,
    part: str | None,
) -> dict:
    ensure_novel_alive(folder)
    chosen = None if not part or part == "all" else part
    fmt = (format or "txt").lower().strip()
    if fmt not in {"txt", "md", "docx", "pdf"}:
        raise WorkspaceError("只支持导出 txt、md、Word 或 PDF")
    with _jobs_guard:
        _cleanup_old(folder)
        job_id = f"ex-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6]}"
        event = threading.Event()
        _cancel_flags[job_id] = event
        media, filename = _describe(fmt, title, chosen)
        meta = {
            "id": job_id,
            "status": "running",
            "format": fmt,
            "part": chosen or "all",
            "title": title,
            "filename": filename,
            "media_type": media,
            "percent": 0,
            "done_units": 0,
            "total_units": 0,
            "message": f"正在准备导出 {fmt.upper()}…",
            "error": "",
            "created_at": _now(),
        }
        _write_meta(folder, job_id, meta)
    threading.Thread(
        target=_run_export,
        args=(folder, job_id, title, fmt, chosen),
        name=f"export-{job_id}",
        daemon=True,
    ).start()
    return {"job_id": job_id, "status": "running"}


def get_export_status(folder: Path, job_id: str) -> dict:
    ensure_novel_alive(folder)
    meta = _read_meta(folder, job_id)
    if meta is None:
        raise WorkspaceError("找不到这个导出任务")
    return {
        "job_id": job_id,
        "status": meta.get("status") or "idle",
        "percent": int(meta.get("percent") or 0),
        "done_units": int(meta.get("done_units") or 0),
        "total_units": int(meta.get("total_units") or 0),
        "message": meta.get("message") or "",
        "error": meta.get("error") or "",
        "format": meta.get("format") or "",
        "filename": meta.get("filename") or "",
        "download_ready": meta.get("status") == "done" and _payload_path(folder, job_id).is_file(),
    }


def cancel_export(folder: Path, job_id: str) -> bool:
    ensure_novel_alive(folder)
    meta = _read_meta(folder, job_id)
    if meta is None:
        raise WorkspaceError("找不到这个导出任务")
    if meta.get("status") != "running":
        return False
    with _jobs_guard:
        event = _cancel_flags.get(job_id)
        if event is None:
            event = threading.Event()
            _cancel_flags[job_id] = event
        event.set()
    _write_meta(
        folder,
        job_id,
        {
            **meta,
            "status": "running",
            "message": "正在取消导出…",
        },
    )
    return True


def download_export(folder: Path, job_id: str) -> tuple[bytes, str, str]:
    ensure_novel_alive(folder)
    meta = _read_meta(folder, job_id)
    if meta is None:
        raise WorkspaceError("找不到这个导出任务")
    if meta.get("status") != "done":
        raise WorkspaceError("导出尚未完成，请稍后再下载")
    path = _payload_path(folder, job_id)
    if not path.is_file():
        raise WorkspaceError("导出文件已失效，请重新导出")
    return path.read_bytes(), str(meta.get("media_type") or "application/octet-stream"), str(
        meta.get("filename") or "export.bin"
    )


def _describe(fmt: str, title: str, part: str | None) -> tuple[str, str]:
    suffix = ""
    if part:
        suffix = f" · {Path(part).stem}"
    if fmt == "txt":
        return "text/plain; charset=utf-8", f"{title}{suffix}.txt"
    if fmt == "md":
        return "text/markdown; charset=utf-8", f"{title}{suffix}.md"
    if fmt == "docx":
        return (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            f"{title}{suffix}.docx",
        )
    return "application/pdf", f"{title}{suffix}.pdf"


def _should_stop(job_id: str) -> bool:
    with _jobs_guard:
        event = _cancel_flags.get(job_id)
        return bool(event and event.is_set())


def _progress(folder: Path, job_id: str, *, done: int, total: int, message: str) -> None:
    meta = _read_meta(folder, job_id) or {}
    if meta.get("status") not in {None, "running"}:
        return
    total = max(int(total), 0)
    done = max(0, min(int(done), total if total else int(done)))
    percent = 100 if total and done >= total else (int(done * 100 / total) if total else 0)
    _write_meta(
        folder,
        job_id,
        {
            **meta,
            "status": "running",
            "done_units": done,
            "total_units": total,
            "percent": percent,
            "message": message,
        },
    )


def _run_export(folder: Path, job_id: str, title: str, fmt: str, part: str | None) -> None:
    meta = _read_meta(folder, job_id) or {"id": job_id, "format": fmt, "title": title}
    try:
        if _should_stop(job_id):
            raise TurnCancelledExport()

        def on_progress(done: int, total: int, message: str) -> None:
            if _should_stop(job_id):
                raise TurnCancelledExport()
            _progress(folder, job_id, done=done, total=total, message=message)

        def should_stop() -> bool:
            return _should_stop(job_id)

        if fmt == "txt":
            payload = build_txt(folder, title, part, on_progress=on_progress, should_stop=should_stop)
        elif fmt == "md":
            payload = build_md(folder, title, part, on_progress=on_progress, should_stop=should_stop)
        elif fmt == "docx":
            payload = build_docx(folder, title, part, on_progress=on_progress, should_stop=should_stop)
        else:
            payload = build_pdf(folder, title, part, on_progress=on_progress, should_stop=should_stop)

        if _should_stop(job_id):
            raise TurnCancelledExport()
        path = _payload_path(folder, job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        media, filename = _describe(fmt, title, part)
        latest = _read_meta(folder, job_id) or meta
        total_units = int(latest.get("total_units") or 0) or 1
        _write_meta(
            folder,
            job_id,
            {
                **latest,
                "status": "done",
                "percent": 100,
                "done_units": total_units,
                "total_units": total_units,
                "message": "导出完成",
                "error": "",
                "media_type": media,
                "filename": filename,
            },
        )
    except TurnCancelledExport:
        current = _read_meta(folder, job_id) or meta
        _write_meta(
            folder,
            job_id,
            {
                **current,
                "status": "cancelled",
                "message": "已取消导出",
                "error": "",
            },
        )
        _payload_path(folder, job_id).unlink(missing_ok=True)
    except PdfFontMissingError as exc:
        current = _read_meta(folder, job_id) or meta
        _write_meta(
            folder,
            job_id,
            {
                **current,
                "status": "error",
                "message": "导出失败",
                "error": exc.message,
            },
        )
    except FileNotFoundError:
        current = _read_meta(folder, job_id) or meta
        _write_meta(
            folder,
            job_id,
            {
                **current,
                "status": "error",
                "message": "导出失败",
                "error": "要导出的部分不存在",
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("导出失败")
        current = _read_meta(folder, job_id) or meta
        _write_meta(
            folder,
            job_id,
            {
                **current,
                "status": "error",
                "message": "导出失败",
                "error": str(exc) or "导出失败，请稍后重试",
            },
        )
    finally:
        with _jobs_guard:
            _cancel_flags.pop(job_id, None)


class TurnCancelledExport(Exception):
    """导出被用户取消。"""
