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
# 同一章两次核对之间的最小间隔：一段时间内不允许多次核对，期间的保存合并到下一次。
MIN_INTERVAL_SECONDS = 60.0
MAX_ATTEMPTS = MAX_BACKFILL_ATTEMPTS

_jobs: dict[str, dict] = {}
# 每个「小说+章节」最近一次真正调用模型核对的时间（monotonic），用于核对间隔限制。
_last_run: dict[str, float] = {}
_jobs_lock = threading.Lock()


def _key(folder: Path, number: int) -> str:
    try:
        base = str(folder.resolve())
    except OSError:
        base = str(folder)
    return f"{base}|{number}"


def active_numbers(folder: Path) -> set[int]:
    """当前进程里正在排队或核对中的章节号，供工作台点亮「章节计划」阶段。"""
    try:
        prefix = str(folder.resolve()) + "|"
    except OSError:
        prefix = str(folder) + "|"
    with _jobs_lock:
        keys = [key for key in _jobs if key.startswith(prefix)]
    numbers: set[int] = set()
    for key in keys:
        tail = key[len(prefix):]
        if tail.isdigit():
            numbers.add(int(tail))
    return numbers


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
) -> bool:
    """正文保存后安排一次自动核对；没有写作卡、正文未变或已失败过则跳过。

    同一章的多次保存会合并：已有后台任务在跑或等待防抖时只标记 pending，
    等当前任务结束后再针对最新正文核对一次；两次核对之间至少间隔
    MIN_INTERVAL_SECONDS，间隔内的保存不会立即再核对，而是等间隔结束后
    用最新正文核对一次。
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
        _mark_pending(folder, number)
        key = _key(folder, number)
        wait = DEBOUNCE_SECONDS if delay is None else delay
        with _jobs_lock:
            job = _jobs.get(key)
            if job is not None:
                job["pending"] = True
                return True
            job = {"pending": False}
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


def _wait_cooldown(key: str) -> None:
    """两次核对之间至少间隔 MIN_INTERVAL_SECONDS；间隔内的任务等到期后再核对。"""
    while True:
        with _jobs_lock:
            last = _last_run.get(key)
        if last is None:
            return
        remaining = last + MIN_INTERVAL_SECONDS - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 0.25))


def _worker(key, job, folder, number, session_factory, fernet, user_id, delay) -> None:
    try:
        if delay > 0:
            time.sleep(delay)
        while True:
            _wait_cooldown(key)
            with _jobs_lock:
                job["pending"] = False
            attempted = False
            try:
                attempted = _run_once(folder, number, session_factory, fernet, user_id)
            except Exception:  # noqa: BLE001 自动任务失败不能影响服务
                logger.warning("自动核对章节卡失败：第%s章", number, exc_info=True)
            finally:
                if attempted:
                    with _jobs_lock:
                        _last_run[key] = time.monotonic()
            with _jobs_lock:
                if not job.get("pending"):
                    if _jobs.get(key) is job:
                        _jobs.pop(key, None)
                    return
    finally:
        with _jobs_lock:
            if _jobs.get(key) is job and not job.get("pending"):
                _jobs.pop(key, None)


def _run_once(folder: Path, number: int, session_factory, fernet, user_id: str) -> bool:
    """执行一次核对；返回是否真正调用了模型核对（未调用时不计入核对间隔）。"""
    from novel_assistant import orchestrator
    from novel_assistant.llm_client import LlmError
    from novel_assistant.workspace import load_registry

    try:
        ensure_novel_alive(folder)
    except WorkspaceError:
        return False
    card = load_card(folder, number)
    if card is None:
        return False
    body = folder / card["filename"]
    if not body.is_file():
        return False
    try:
        body_digest = digest(body.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return False
    if not _needs_backfill(card, body_digest):
        return False

    db = session_factory()
    try:
        try:
            orchestrator.ensure_llm_ready(db, fernet, user_id)
        except LlmError:
            _revert_pending(folder, number)
            return False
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
                return False
            logger.info("自动核对模型调用失败：第%s章 %s", number, exc.message)
        return True
    finally:
        db.close()
