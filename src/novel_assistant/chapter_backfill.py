from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from novel_assistant.chapter_cards import (
    MAX_BACKFILL_ATTEMPTS,
    backfill_card,
    digest,
    load_card,
    load_cards,
    save_card,
)
from novel_assistant.workspace import WorkspaceError, ensure_novel_alive

logger = logging.getLogger(__name__)

# 保存后稍等片刻再开始核对，把连续保存合并成一次；模型失败后的重试间隔。
DEBOUNCE_SECONDS = 2.5
RETRY_DELAY_SECONDS = 1.5
# 编辑器自动保存触发的核对：等到连续这么多秒没有新保存才开始，避免边打字边调用模型。
AUTOSAVE_QUIET_SECONDS = 20.0
MAX_ATTEMPTS = MAX_BACKFILL_ATTEMPTS

_jobs: dict[str, dict] = {}
# 每个「小说+章节」最近一次安排核对的时间，用于自动保存的静默期判断。
_last_scheduled: dict[str, float] = {}
_jobs_lock = threading.Lock()


def _key(folder: Path, number: int) -> str:
    try:
        base = str(folder.resolve())
    except OSError:
        base = str(folder)
    return f"{base}|{number}"


def _find_card(folder: Path, relative: str) -> dict | None:
    for card in load_cards(folder):
        if card.get("filename") == relative:
            return card
    return None


def _needs_backfill(card: dict, body_digest: str) -> bool:
    if card.get("backfill") and card.get("body_digest") == body_digest:
        return False
    # 已经针对当前正文连续失败过 3 次：等正文再次变化或用户手动重新核对。
    if card.get("status") == "backfill_failed" and card.get("last_failed_digest") == body_digest:
        return False
    return True


def _mark_pending(folder: Path, number: int) -> None:
    try:
        card = load_card(folder, number)
        if card is None or card.get("status") == "backfill_pending":
            return
        card["status"] = "backfill_pending"
        card["error"] = ""
        save_card(folder, card, revision=card["revision"])
    except (WorkspaceError, OSError):
        pass


def _revert_pending(folder: Path, number: int) -> None:
    try:
        card = load_card(folder, number)
        if card is None or card.get("status") != "backfill_pending":
            return
        body_exists = (folder / card["filename"]).is_file()
        card["status"] = "draft" if (card.get("backfill") or body_exists) else "planned"
        card["error"] = ""
        save_card(folder, card, revision=card["revision"])
    except (WorkspaceError, OSError):
        pass


def schedule(
    folder: Path,
    relative: str,
    *,
    session_factory,
    fernet,
    user_id: str,
    delay: float | None = None,
    quiet: float = 0.0,
    mark_pending: bool = True,
) -> bool:
    """正文保存后安排一次自动核对；没有写作卡、正文未变或已失败过则跳过。

    同一章的多次保存会合并：已有后台任务在跑或等待防抖时只标记 pending，
    等当前任务结束后再针对最新正文核对一次。quiet > 0 时（编辑器自动保存），
    要等连续 quiet 秒没有新保存才开始核对；mark_pending=False 时不提前把卡片
    标成「核对中」，避免用户还在打字时界面就显示核对中。
    """
    try:
        ensure_novel_alive(folder)
        card = _find_card(folder, relative)
        if card is None:
            return False
        body = folder / card["filename"]
        if not body.is_file():
            return False
        body_digest = digest(body.read_text(encoding="utf-8"))
        if not _needs_backfill(card, body_digest):
            return False
        number = card["chapter"]
        if mark_pending:
            _mark_pending(folder, number)
        key = _key(folder, number)
        wait = DEBOUNCE_SECONDS if delay is None else delay
        with _jobs_lock:
            _last_scheduled[key] = time.time()
            job = _jobs.get(key)
            if job is not None:
                job["pending"] = True
                job["quiet"] = min(float(job.get("quiet") or 0.0), float(quiet))
                return True
            job = {"pending": False, "quiet": float(quiet)}
            _jobs[key] = job
        threading.Thread(
            target=_worker,
            args=(key, job, folder, number, session_factory, fernet, user_id, wait),
            name=f"chapter-backfill-{number}",
            daemon=True,
        ).start()
        return True
    except (WorkspaceError, OSError, UnicodeError):
        logger.debug("安排自动核对失败", exc_info=True)
        return False


def schedule_stale(
    folder: Path,
    *,
    session_factory,
    fernet,
    user_id: str,
    delay: float | None = None,
) -> int:
    """扫描整本小说，把所有正文已变化但尚未核对的章节安排进自动核对。"""
    try:
        cards = load_cards(folder)
    except (WorkspaceError, OSError):
        return 0
    scheduled = 0
    for card in cards:
        if schedule(
            folder,
            str(card.get("filename") or ""),
            session_factory=session_factory,
            fernet=fernet,
            user_id=user_id,
            delay=delay,
        ):
            scheduled += 1
    return scheduled


def _wait_quiet(key: str, job: dict) -> None:
    """自动保存触发的核对：等到连续 quiet 秒没有新的保存再继续。"""
    while True:
        with _jobs_lock:
            quiet = float(job.get("quiet") or 0.0)
            last = _last_scheduled.get(key, 0.0)
        if quiet <= 0:
            return
        remaining = last + quiet - time.time()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 0.25))


def _worker(key, job, folder, number, session_factory, fernet, user_id, delay) -> None:
    try:
        if delay > 0:
            time.sleep(delay)
        while True:
            _wait_quiet(key, job)
            with _jobs_lock:
                job["pending"] = False
            try:
                _run_once(folder, number, session_factory, fernet, user_id)
            except Exception:  # noqa: BLE001 自动任务失败不能影响服务
                logger.warning("自动核对章节卡失败：第%s章", number, exc_info=True)
            with _jobs_lock:
                if not job.get("pending"):
                    if _jobs.get(key) is job:
                        _jobs.pop(key, None)
                    _last_scheduled.pop(key, None)
                    return
    finally:
        with _jobs_lock:
            if _jobs.get(key) is job and not job.get("pending"):
                _jobs.pop(key, None)
                _last_scheduled.pop(key, None)


def _run_once(folder: Path, number: int, session_factory, fernet, user_id: str) -> None:
    from novel_assistant import orchestrator
    from novel_assistant.llm_client import LlmError
    from novel_assistant.workspace import load_registry

    try:
        ensure_novel_alive(folder)
    except WorkspaceError:
        return
    card = load_card(folder, number)
    if card is None:
        return
    body = folder / card["filename"]
    if not body.is_file():
        return
    try:
        body_digest = digest(body.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return
    if not _needs_backfill(card, body_digest):
        return

    db = session_factory()
    try:
        try:
            orchestrator.ensure_llm_ready(db, fernet, user_id)
        except LlmError:
            _revert_pending(folder, number)
            return
        try:
            agent = orchestrator._find_agent(load_registry(folder), "chapters") or {}
        except (WorkspaceError, OSError):
            agent = {}
        agent_name = str(agent.get("name") or "分章节写作")
        agent_prompt = str(agent.get("prompt") or "")
        try:
            context, _ = orchestrator._context_plan(folder, agent_name, db, user_id)
        except (WorkspaceError, OSError):
            context = ""
        try:
            backfill_card(
                folder,
                number,
                lambda messages: orchestrator.complete_for_user(db, fernet, user_id, messages),
                context,
                agent_prompt=agent_prompt,
                max_attempts=MAX_ATTEMPTS,
                retry_delay=RETRY_DELAY_SECONDS,
            )
        except LlmError as exc:
            if exc.code in {"not_configured", "missing_settings"}:
                _revert_pending(folder, number)
            else:
                logger.info("自动核对模型调用失败：第%s章 %s", number, exc.message)
    finally:
        db.close()
