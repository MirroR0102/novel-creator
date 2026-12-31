import asyncio
import json
import logging
import re
import time
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from novel_assistant import chapters as chapters_module
from novel_assistant import roundtable
from novel_assistant.chapters import (
    ChapterConflictError,
    chapter_write_guard,
    create_chapter,
    delete_chapter,
    list_chapter_history,
    list_chapters,
    next_chapter_prompt,
    read_chapter_history,
    rename_chapter,
    restore_chapter_history,
    save_chapter_content,
    save_chapter_settings,
)
from novel_assistant.conversations import (
    DEFAULT_HISTORY_PAGE,
    MAX_HISTORY_PAGE,
    load_history_page,
    load_status,
    mark_turn_stopping,
)
from novel_assistant.deps import get_current_user, get_db
from novel_assistant import export_jobs
from novel_assistant.export_files import (
    DocxParseError,
    PdfFontMissingError,
    build_docx,
    build_md,
    build_pdf,
    build_txt,
    decode_upload,
    parse_docx,
)
from novel_assistant.llm_client import LlmError, ensure_llm_ready
from novel_assistant.models import Novel, User, utcnow
from novel_assistant.orchestrator import (
    ChatBusyError,
    generate_agent_prompt,
    prepare_chat_turn,
    request_turn_stop,
    start_chat_turn_in_background,
)
from novel_assistant.stream_bus import stream_key
from novel_assistant.studio import build_studio
from novel_assistant.schemas import (
    ChapterCardAction,
    ChapterContentUpdate,
    ChapterContinueResponse,
    ChapterCreateRequest,
    ChapterCreateResponse,
    ChapterDeleteResponse,
    ChapterHistoryList,
    ChapterListPublic,
    ChapterRenameRequest,
    ChapterRewriteRequest,
    ChapterRestoreRequest,
    ChapterRestoreResponse,
    ChapterSaveResponse,
    ChapterSettingsUpdate,
    ChapterVersionDetail,
    ChatHistoryPublic,
    ChatRequest,
    ChatResponse,
    ChatStopRequest,
    CustomAgentCreate,
    GeneratePromptRequest,
    GeneratePromptResponse,
    NovelCreateRequest,
    NovelFileHistoryList,
    NovelFilePublic,
    NovelFileRestoreRequest,
    NovelFileRestoreResponse,
    NovelFileUpdate,
    NovelFileVersionDetail,
    NovelPublic,
    RoundtableAdoptRequest,
    RoundtableInterjectRequest,
    RoundtableStartRequest,
)
from novel_assistant.workspace import (FileConflictError, WorkspaceError, add_custom_agent, bootstrap_novel, chapter_relative, delete_novel_workspace, file_mtime, list_file_history, load_registry, read_file_history, read_for_agent, read_text, resolve_novel_path, restore_file_history, shared_write_guard, write_shared_file)

router = APIRouter(prefix="/api/novels", tags=["novels"])
logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_UPLOAD_SUFFIXES = {".txt", ".md", ".markdown", ".docx"}
UPLOAD_CHUNK_BYTES = 1024 * 1024


def _upload_limit_label(limit: int) -> str:
    if limit % (1024 * 1024) == 0:
        return f"{limit // (1024 * 1024)}MB"
    if limit % 1024 == 0:
        return f"{limit // 1024}KB"
    return f"{limit} 字节"


async def _read_upload_limited(file: UploadFile, limit: int, *, too_large: str | None = None) -> bytes:
    """分块读取上传内容，超过上限立即拒绝，避免把超大文件整个读进内存。"""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=too_large or f"文件不能超过 {_upload_limit_label(limit)}",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _import_limits(target: str) -> tuple[int, str | None]:
    """按导入目标分档：章节文件用章节的 2MB 上限，共享资料仍用 10MB。

    章节正文超过 2MB 就永远保存不了，也不能再记历史版本；必须在导入前拦住，
    不能先写进文件再让用户发现不可编辑。
    """
    try:
        is_chapter = chapter_relative(target) is not None
    except WorkspaceError:
        is_chapter = False
    if not is_chapter:
        return MAX_UPLOAD_BYTES, None
    label = _upload_limit_label(chapters_module.MAX_CHAPTER_BYTES)
    return chapters_module.MAX_CHAPTER_BYTES, f"该章节文件超过 {label}，请拆分后导入"


def _owned_novel(novel_id: str, current_user: User, db: Session, *, allow_pending_delete: bool = False) -> Novel:
    novel = db.get(Novel, novel_id)
    if novel is None or novel.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="小说不存在")
    # 已标记待清理的小说对普通接口不可见，避免「列表里有、打开没文件」；
    # 只有删除接口自己还能再取到它，用于重试。
    if novel.deletion_requested_at is not None and not allow_pending_delete:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="小说不存在")
    return novel


def _folder(request: Request, current_user: User, novel: Novel):
    data_dir = request.app.state.settings.resolved_data_dir()
    bootstrap_novel(data_dir, current_user.id, novel.id, novel.title)
    return resolve_novel_path(data_dir, current_user.id, novel.id)


def _raise_workspace(error: WorkspaceError) -> None:
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.message)


def _raise_llm(error: LlmError) -> None:
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": error.code, "message": error.message},
    )


def _make_agent_id(raw: str | None, name: str) -> str:
    if raw and raw.strip():
        cleaned = re.sub(r"[^a-zA-Z0-9_-]", "", raw.strip())
        if cleaned:
            return cleaned
    slug = re.sub(r"[^a-zA-Z0-9_-]", "", name)
    return slug or f"custom_{uuid4().hex[:8]}"


def _start_turn(
    request: Request,
    current_user: User,
    db: Session,
    folder: Path,
    agent_id: str,
    message: str,
    card_task: dict | None = None,
) -> str:
    """接收一轮生成：写入用户消息、打开事件通道并启动后台线程。"""
    turn_id = prepare_chat_turn(
        folder=folder,
        agent_id=agent_id,
        message=message,
        db=db,
        fernet=request.app.state.fernet,
        user_id=current_user.id,
    )
    broker = request.app.state.stream_broker
    key = stream_key(folder, agent_id)
    broker.open(key, turn_id)
    start_chat_turn_in_background(
        session_factory=request.app.state.session_factory,
        folder=folder,
        agent_id=agent_id,
        message=message,
        turn_id=turn_id,
        fernet=request.app.state.fernet,
        user_id=current_user.id,
        on_event=lambda event: broker.publish(key, event),
        card_task=card_task,
    )
    return turn_id


def _auto_backfill(request: Request, current_user, db: Session, folder: Path, relative: str) -> None:
    """章节正文保存后自动核对写前计划；没有写作卡或未配置模型时静默跳过。

    只由手动保存、离开编辑器、重命名、导入、恢复历史、智能体写入等明确动作触发；
    编辑器自动保存不触发核对，核对之间的最小间隔由 chapter_backfill 统一控制。
    """
    from novel_assistant import chapter_backfill, orchestrator

    try:
        if not chapter_relative(relative):
            return
        orchestrator.ensure_llm_ready(db, request.app.state.fernet, current_user.id)
        chapter_backfill.schedule(
            folder,
            relative,
            session_factory=request.app.state.session_factory,
            fernet=request.app.state.fernet,
            user_id=current_user.id,
        )
    except Exception:  # noqa: BLE001 自动核对不能影响正文保存
        logger.debug("安排章节自动核对失败：%s", relative, exc_info=True)


@router.get("", response_model=list[NovelPublic])
def list_novels(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Novel]:
    return list(
        db.scalars(
            select(Novel)
            .where(Novel.owner_id == current_user.id, Novel.deletion_requested_at.is_(None))
            .order_by(Novel.created_at)
        )
    )


@router.post("", response_model=NovelPublic, status_code=status.HTTP_201_CREATED)
def create_novel(
    payload: NovelCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Novel:
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="小说标题不能为空")
    novel = Novel(title=title, owner_id=current_user.id)
    db.add(novel)
    db.commit()
    db.refresh(novel)
    bootstrap_novel(request.app.state.settings.resolved_data_dir(), current_user.id, novel.id, title)
    return novel


@router.delete("/{novel_id}")
def delete_novel(
    novel_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """删除小说：先在库里标记待清理，文件删成功后才删记录。

    文件删不掉时保留标记，页面报错但不再显示这本小说，服务器启动时会自动重试清理；
    这样不会出现「列表里还有、打开却没有文件」。
    """
    novel = _owned_novel(novel_id, current_user, db, allow_pending_delete=True)
    folder = resolve_novel_path(request.app.state.settings.resolved_data_dir(), current_user.id, novel.id)
    if novel.deletion_requested_at is None:
        novel.deletion_requested_at = utcnow()
        db.commit()
    try:
        delete_novel_workspace(folder)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="删除小说文件失败，已标记为待清理，服务器会自动重试",
        ) from exc
    try:
        db.delete(novel)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="删除小说记录失败，已标记为待清理，服务器会自动重试",
        ) from exc
    return {"ok": True, "id": novel_id}


def purge_pending_deletions(data_dir: Path, session_factory) -> int:
    """启动时重试上次没删干净的小说：文件删成功后再删记录，失败就留着下次再试。"""
    db = session_factory()
    removed = 0
    try:
        novels = list(db.scalars(select(Novel).where(Novel.deletion_requested_at.is_not(None))))
        for novel in novels:
            folder = resolve_novel_path(data_dir, novel.owner_id, novel.id)
            try:
                delete_novel_workspace(folder)
            except OSError:
                continue
            db.delete(novel)
            try:
                db.commit()
                removed += 1
            except SQLAlchemyError:
                db.rollback()
    finally:
        db.close()
    return removed


@router.get("/{novel_id}", response_model=NovelPublic)
def get_novel(
    novel_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Novel:
    return _owned_novel(novel_id, current_user, db)


@router.get("/{novel_id}/agents")
def get_agents(
    novel_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return load_registry(_folder(request, current_user, novel))
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法读取登记表")


@router.get("/{novel_id}/shared")
def get_shared(
    novel_id: str,
    request: Request,
    reader: str = Query(default="主智能体"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        shared = read_for_agent(_folder(request, current_user, novel), reader)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    # 登记表.json、章节卡 .card.json 是给智能体用的内部结构，不在共享资料页展示。
    files = {
        path: content for path, content in shared["files"].items() if not path.lower().endswith(".json")
    }
    return {"reader": shared["reader"], "files": files, "changelog": shared["changelog"]}


@router.get("/{novel_id}/studio")
def get_studio(
    novel_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """工作台与设定中心：汇总章节、写作卡、最近改动、人物/世界观/时间线/伏笔与审稿问题。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return build_studio(_folder(request, current_user, novel))
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法读取工作台数据")


@router.get("/{novel_id}/roundtable")
def get_roundtable(
    novel_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """圆桌会议：当前状态、历史会议记录与可选参与的子智能体。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return roundtable.get_state(_folder(request, current_user, novel))
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法读取圆桌会议")


@router.post("/{novel_id}/roundtable", status_code=status.HTTP_202_ACCEPTED)
def start_roundtable(
    novel_id: str,
    payload: RoundtableStartRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """开始一场圆桌会议：多位子智能体分轮发言，主智能体汇总结论。"""
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    try:
        ensure_llm_ready(db, request.app.state.fernet, current_user.id)
        return roundtable.start_session(
            folder,
            topic=payload.topic,
            agent_ids=payload.agents,
            rounds=payload.rounds,
            session_factory=request.app.state.session_factory,
            fernet=request.app.state.fernet,
            user_id=current_user.id,
        )
    except roundtable.RoundtableBusyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from None
    except LlmError as exc:
        _raise_llm(exc)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法开始圆桌会议")


@router.post("/{novel_id}/roundtable/stop")
def stop_roundtable(
    novel_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return {"stopped": roundtable.stop_session(_folder(request, current_user, novel))}
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法停止圆桌会议")


@router.post("/{novel_id}/roundtable/interject")
def interject_roundtable(
    novel_id: str,
    payload: RoundtableInterjectRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """会议进行中插话：从下一位发言者开始生效，也会进入主持总结。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        item = roundtable.add_interjection(_folder(request, current_user, novel), payload.session_id, payload.text)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    return {"interjection": item}


@router.post("/{novel_id}/roundtable/adopt")
def adopt_roundtable(
    novel_id: str,
    payload: RoundtableAdoptRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """把会议结论采纳为决议：写进改动记录，后续对话的智能体读资料时能看到。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return roundtable.adopt_session(_folder(request, current_user, novel), payload.session_id)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法采纳圆桌会议决议")


@router.get("/{novel_id}/files/history", response_model=NovelFileHistoryList)
def get_file_history(
    novel_id: str,
    request: Request,
    path: str = Query(min_length=1, max_length=300),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """列出三份核心设定文件保存过的历史版本（新的在前）。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return list_file_history(_folder(request, current_user, novel), path)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法读取历史版本")


@router.get("/{novel_id}/files/history/{version_id}", response_model=NovelFileVersionDetail)
def get_file_history_version(
    novel_id: str,
    version_id: str,
    request: Request,
    path: str = Query(min_length=1, max_length=300),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """读取核心设定文件某个历史版本的正文，用于预览。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return read_file_history(_folder(request, current_user, novel), path, version_id)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法读取历史版本")


@router.post(
    "/{novel_id}/files/history/{version_id}/restore",
    response_model=NovelFileRestoreResponse,
)
def restore_file_history_version(
    novel_id: str,
    version_id: str,
    payload: NovelFileRestoreRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """把核心设定文件恢复到某个历史版本；恢复前把当前内容也存入历史。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return restore_file_history(
            _folder(request, current_user, novel),
            payload.path,
            version_id,
        )
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法恢复历史版本")


@router.get("/{novel_id}/files/{file_path:path}", response_model=NovelFilePublic)
def get_file(
    novel_id: str,
    file_path: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NovelFilePublic:
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    try:
        content = read_text(folder, file_path)
    except WorkspaceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    return NovelFilePublic(path=file_path, content=content, mtime=file_mtime(folder, file_path))


@router.put("/{novel_id}/files/{file_path:path}", response_model=NovelFilePublic)
def update_file(
    novel_id: str,
    file_path: str,
    payload: NovelFileUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NovelFilePublic:
    """整篇覆盖共享资料或章节。

    来源（改动记录的 actor / 历史版本标签）一律由服务端决定，不接受客户端传入；
    章节文件走和章节编辑器一样的冲突检查（写作智能体生成中、base_mtime 已过期），
    覆盖已有章节时还必须带上 base_mtime，避免用旧内容盖掉别人刚写的正文。
    """
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    try:
        guard = (
            chapter_write_guard(folder, payload.base_mtime, require_mtime=True)
            if chapter_relative(file_path)
            else shared_write_guard(folder, payload.base_mtime)
        )
        content = write_shared_file(
            folder,
            file_path,
            payload.content,
            current_user.username,
            payload.summary,
            source="manual",
            guard=guard,
        )
    except (ChapterConflictError, FileConflictError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from None
    except WorkspaceError as exc:
        _raise_workspace(exc)
    if chapter_relative(file_path):
        _auto_backfill(request, current_user, db, folder, file_path)
    return NovelFilePublic(path=file_path, content=content, mtime=file_mtime(folder, file_path))


@router.post("/{novel_id}/agents/generate-prompt", response_model=GeneratePromptResponse)
def generate_prompt(
    novel_id: str,
    payload: GeneratePromptRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeneratePromptResponse:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        prompt = generate_agent_prompt(
            folder=_folder(request, current_user, novel),
            name=payload.name.strip(),
            duty=payload.duty.strip(),
            db=db,
            fernet=request.app.state.fernet,
            user_id=current_user.id,
        )
    except LlmError as exc:
        _raise_llm(exc)
    return GeneratePromptResponse(prompt=prompt)


@router.post("/{novel_id}/agents", status_code=status.HTTP_201_CREATED)
def create_custom_agent(
    novel_id: str,
    payload: CustomAgentCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return add_custom_agent(
            _folder(request, current_user, novel),
            _make_agent_id(payload.id, payload.name.strip()),
            payload.name.strip(),
            payload.role.strip(),
            payload.prompt.strip(),
        )
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法创建子智能体")


@router.post("/{novel_id}/chat", response_model=ChatResponse, status_code=status.HTTP_202_ACCEPTED)
def chat(
    novel_id: str,
    payload: ChatRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatResponse:
    """接收一条对话并在后台生成，立即返回 202。进度和回复通过 GET 对话记录轮询获取。"""
    novel = _owned_novel(novel_id, current_user, db)
    agent_id = payload.agent_id.strip()
    message = payload.message.strip()
    folder = _folder(request, current_user, novel)
    try:
        turn_id = _start_turn(request, current_user, db, folder, agent_id, message)
    except ChatBusyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from None
    except LlmError as exc:
        _raise_llm(exc)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    return ChatResponse(agent_id=agent_id, reply="", invoked_agents=[], turn_id=turn_id, accepted=True, status="running")


SSE_PING_SECONDS = 15.0
SSE_MAX_SECONDS = 30 * 60


@router.get("/{novel_id}/chat/{agent_id}/stream")
async def chat_stream(
    novel_id: str,
    agent_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """实时推送这个对话正在生成的内容（SSE）。

    事件格式：`data: {"type": ...}`。类型有 snapshot / progress / delta / subagent / done / error；
    没有正在生成的轮次时立刻返回一条 idle，页面回退到读取对话记录。
    """
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    broker = request.app.state.stream_broker
    key = stream_key(folder, agent_id)

    def sse(payload: dict) -> str:
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    async def event_stream():
        snapshot, queue = broker.subscribe(key)
        if snapshot is None or queue is None:
            yield sse({"type": "idle"})
            return
        yield sse(snapshot)
        deadline = time.monotonic() + SSE_MAX_SECONDS
        try:
            while True:
                if time.monotonic() > deadline:
                    yield sse({"type": "error", "message": "生成等待时间过长，请刷新页面查看结果。"})
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=SSE_PING_SECONDS)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield sse(event)
                if event.get("type") in {"done", "error", "cancelled"}:
                    return
        finally:
            broker.unsubscribe(key, queue)

    # 流式响应会持续到生成结束（最长 30 分钟）；提前释放查询用的数据库会话，
    # 避免每条 SSE 连接一直占用连接池。依赖的收尾函数稍后再次 close() 是安全的。
    db.close()
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{novel_id}/chat/{agent_id}/stop")
def stop_chat(
    novel_id: str,
    agent_id: str,
    payload: ChatStopRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """按 turn_id 停止当前这一轮生成；已写出的内容保留，状态记为已取消。"""
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    current = load_status(folder, agent_id)
    if current["status"] != "running":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="当前没有正在生成的轮次")
    if current["turn_id"] and current["turn_id"] != payload.turn_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="要停止的轮次已经结束")
    # 先在同一把对话锁内把仍在运行的轮次标成「正在停止…」：如果生成线程已经写完
    # done/cancelled/error，这里不会再把它覆盖回 running（否则页面会一直转圈）。
    if mark_turn_stopping(folder, agent_id, turn_id=current["turn_id"] or payload.turn_id) is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="当前没有正在生成的轮次")
    # 子智能体被主智能体调用时，它自己的 turn_id 形如 delegated-<主轮次>-<随机后缀>；
    # 这时要停的是主智能体那一轮，子智能体会跟着一起结束。
    target_turn = payload.turn_id
    if target_turn.startswith("delegated-"):
        parent_turn = target_turn[len("delegated-") :].rsplit("-", 1)[0]
        if parent_turn:
            target_turn = parent_turn
    if not request_turn_stop(target_turn):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="要停止的轮次已经结束")
    request.app.state.stream_broker.publish(
        stream_key(folder, agent_id),
        {"type": "progress", "text": "正在停止…"},
    )
    return {"ok": True, "turn_id": payload.turn_id, "status": "stopping"}


@router.get("/{novel_id}/chat/{agent_id}", response_model=ChatHistoryPublic)
def chat_history(
    novel_id: str,
    agent_id: str,
    request: Request,
    limit: int = Query(default=DEFAULT_HISTORY_PAGE, ge=1, le=MAX_HISTORY_PAGE),
    before: int | None = Query(default=None, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatHistoryPublic:
    """读取对话记录的一段：默认最近 limit 条，传 before 时再往前翻一页。

    全文一直在文件里，不删除；分页只为避免长对话每次都整包传输。
    """
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    messages, total, start = load_history_page(folder, agent_id, limit=limit, before=before)
    current = load_status(folder, agent_id)
    return ChatHistoryPublic(
        agent_id=agent_id,
        messages=messages,
        status=current["status"],
        progress=current["progress"],
        turn_id=current["turn_id"],
        error=current["error"],
        total=total,
        start=start,
    )


@router.get("/{novel_id}/chapters", response_model=ChapterListPublic)
def get_chapters(
    novel_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return list_chapters(_folder(request, current_user, novel))
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法读取章节")


@router.post("/{novel_id}/chapters", response_model=ChapterCreateResponse, status_code=status.HTTP_201_CREATED)
def create_chapter_file(
    novel_id: str,
    payload: ChapterCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """新建空白章节，让用户可以直接手动写作，不依赖智能体续写。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return create_chapter(_folder(request, current_user, novel), payload.title)
    except ChapterConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from None
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法新建章节")


@router.post("/{novel_id}/chapters/rename", response_model=ChapterCreateResponse)
def rename_chapter_file(
    novel_id: str,
    payload: ChapterRenameRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """修改章节标题；正文其余部分不动，旧内容进入历史版本。"""
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    try:
        saved = rename_chapter(folder, payload.path, payload.title, payload.base_mtime)
    except ChapterConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from None
    except WorkspaceError as exc:
        _raise_workspace(exc)
    _auto_backfill(request, current_user, db, folder, payload.path)
    return saved


@router.delete("/{novel_id}/chapters", response_model=ChapterDeleteResponse)
def delete_chapter_file(
    novel_id: str,
    request: Request,
    path: str = Query(min_length=1, max_length=300),
    base_mtime: float | None = Query(default=None, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """删除章节正文与对应写作卡，删除前保留一份历史版本。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return delete_chapter(_folder(request, current_user, novel), path, base_mtime)
    except ChapterConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from None
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法删除章节")


@router.put("/{novel_id}/chapters/settings")
def update_chapter_settings(
    novel_id: str,
    payload: ChapterSettingsUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return save_chapter_settings(_folder(request, current_user, novel), payload.target_words)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法保存写作设置")


@router.post("/{novel_id}/chapters/rewrite", status_code=status.HTTP_202_ACCEPTED)
def rewrite_chapter_selection(
    novel_id: str,
    payload: ChapterRewriteRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """选区改稿：独立任务，不占用审稿对话。"""
    from novel_assistant.chapter_rewrite import RewriteBusyError, start_rewrite

    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    try:
        return start_rewrite(
            folder,
            payload,
            session_factory=request.app.state.session_factory,
            fernet=request.app.state.fernet,
            user_id=current_user.id,
        )
    except (RewriteBusyError, ChapterConflictError) as exc:
        raise HTTPException(status_code=409, detail=exc.message) from None
    except LlmError as exc:
        _raise_llm(exc)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法启动改稿")


@router.get("/{novel_id}/chapters/rewrite/status")
def rewrite_status(
    novel_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    from novel_assistant.chapter_rewrite import get_state

    novel = _owned_novel(novel_id, current_user, db)
    return get_state(_folder(request, current_user, novel))


@router.post("/{novel_id}/chapters/rewrite/stop")
def rewrite_stop(
    novel_id: str,
    payload: ChatStopRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    from novel_assistant.chapter_rewrite import stop_rewrite

    novel = _owned_novel(novel_id, current_user, db)
    stopped = stop_rewrite(_folder(request, current_user, novel), turn_id=payload.turn_id)
    return {"stopped": stopped, "turn_id": payload.turn_id}


@router.put("/{novel_id}/chapters/content", response_model=ChapterSaveResponse)
def update_chapter_content(
    novel_id: str,
    payload: ChapterContentUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """手动编辑已有章节，写回原文件并返回更新后的章节信息。"""
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    try:
        saved = save_chapter_content(
            folder,
            payload.path,
            payload.content,
            payload.base_mtime,
            payload.base_content,
            autosave=payload.autosave,
        )
    except ChapterConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from None
    except WorkspaceError as exc:
        _raise_workspace(exc)
    # 自动保存只写正文，不触发核对；手动保存才核对（离开编辑器时前端会补一次手动保存）。
    if not payload.autosave:
        _auto_backfill(request, current_user, db, folder, payload.path)
    return saved


@router.get("/{novel_id}/chapters/history", response_model=ChapterHistoryList)
def get_chapter_history(
    novel_id: str,
    request: Request,
    path: str = Query(min_length=1, max_length=300),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """列出某章保存过的历史版本（新的在前）。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return list_chapter_history(_folder(request, current_user, novel), path)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法读取章节历史")


@router.get("/{novel_id}/chapters/history/{version_id}", response_model=ChapterVersionDetail)
def get_chapter_history_version(
    novel_id: str,
    version_id: str,
    request: Request,
    path: str = Query(min_length=1, max_length=300),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """读取某个历史版本的正文，用于预览。"""
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return read_chapter_history(_folder(request, current_user, novel), path, version_id)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法读取历史版本")


@router.post("/{novel_id}/chapters/history/{version_id}/restore", response_model=ChapterRestoreResponse)
def restore_chapter_history_version(
    novel_id: str,
    version_id: str,
    payload: ChapterRestoreRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """把章节恢复到某个历史版本；恢复前会把当前内容也存入历史。"""
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    try:
        restored = restore_chapter_history(
            folder,
            payload.path,
            version_id,
            payload.base_mtime,
        )
    except ChapterConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from None
    except WorkspaceError as exc:
        _raise_workspace(exc)
    _auto_backfill(request, current_user, db, folder, payload.path)
    return restored


@router.post("/{novel_id}/chapters/next", response_model=ChapterContinueResponse, status_code=status.HTTP_202_ACCEPTED)
def continue_next_chapter(
    novel_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChapterContinueResponse:
    """让「分章节写作」子智能体按大纲续写下一章。"""
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    try:
        info = list_chapters(folder)
        if any(card["chapter"] == info["next_number"] for card in info.get("cards", [])):
            raise ChatBusyError("下一章已有写作卡，请在章节页确认卡片后开始写作")
        message = next_chapter_prompt(info)
        turn_id = _start_turn(request, current_user, db, folder, "chapters", message)
    except ChatBusyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from None
    except LlmError as exc:
        _raise_llm(exc)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    chapter = info["next_title"]
    return ChapterContinueResponse(
        agent_id="chapters",
        reply="",
        invoked_agents=[],
        turn_id=turn_id,
        accepted=True,
        status="running",
        chapter=chapter,
        filename=f"章节/{chapter}.md",
        message=message,
    )


@router.post("/{novel_id}/studio/chapters/{chapter_num}/card", status_code=status.HTTP_202_ACCEPTED)
def generate_chapter_card(
    novel_id: str,
    chapter_num: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return _chapter_card_turn(novel_id, chapter_num, "generate", "", request, current_user, db)


@router.post("/{novel_id}/studio/chapters/{chapter_num}/card/{action}", status_code=status.HTTP_202_ACCEPTED)
def chapter_card_action(
    novel_id: str,
    chapter_num: int,
    action: str,
    payload: ChapterCardAction,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return _chapter_card_turn(novel_id, chapter_num, action, payload.revision, request, current_user, db)


def _chapter_card_turn(
    novel_id: str,
    number: int,
    action: str,
    revision: str,
    request: Request,
    current_user: User,
    db: Session,
) -> dict:
    from novel_assistant.chapter_cards import CardConflictError, task_preflight

    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    try:
        if load_status(folder, "chapters").get("status") == "running":
            raise ChatBusyError()
        task = task_preflight(folder, number, action, revision)
        labels = {"generate": "生成写作卡", "write": "确认章节卡并开始写作", "backfill": "回填实际结果"}
        message = f"第{number}章：{labels[action]}"
        turn_id = _start_turn(request, current_user, db, folder, "chapters", message, card_task=task)
    except (ChatBusyError, CardConflictError) as exc:
        raise HTTPException(status_code=409, detail=exc.message) from None
    except LlmError as exc:
        _raise_llm(exc)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    return {"agent_id": "chapters", "turn_id": turn_id, "accepted": True, "status": "running", "message": message}


@router.post("/{novel_id}/import", response_model=NovelFilePublic)
async def import_file(
    novel_id: str,
    request: Request,
    target: str = Form(...),
    file: UploadFile = File(...),
    base_mtime: float | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NovelFilePublic:
    novel = _owned_novel(novel_id, current_user, db)
    filename = file.filename or ""
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_UPLOAD_SUFFIXES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="只支持上传 txt、md、docx 文件",
        )
    limit, too_large = _import_limits(target)
    raw = await _read_upload_limited(file, limit, too_large=too_large)
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="文件是空的，没有可导入的内容")
    if suffix == ".docx":
        try:
            content = parse_docx(raw)
        except DocxParseError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from None
    else:
        content = decode_upload(raw)
        if not content.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="文件里没有可导入的正文")
    # docx 压缩后可能远小于正文，按解码后的实际字节数再核一次章节上限。
    if too_large and len(content.encode("utf-8")) > limit:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=too_large)
    try:
        folder = _folder(request, current_user, novel)
        # 目标已存在时必须带上页面看到的版本，避免用旧内容盖掉别处刚写的正文。
        existing_mtime = file_mtime(folder, target)
        if chapter_relative(target):
            guard = chapter_write_guard(folder, base_mtime, require_mtime=True)
        else:
            if existing_mtime is not None and base_mtime is None:
                raise WorkspaceError("文件已存在，请刷新页面后再导入")
            guard = shared_write_guard(folder, base_mtime)
        saved = write_shared_file(
            folder,
            target,
            content,
            "导入",
            f"从文件 {file.filename or '未命名'} 导入到 {target}",
            source="import",
            guard=guard,
        )
    except (ChapterConflictError, FileConflictError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from None
    except WorkspaceError as exc:
        _raise_workspace(exc)
    if chapter_relative(target):
        _auto_backfill(request, current_user, db, folder, target)
    return NovelFilePublic(path=target, content=saved)


@router.post("/{novel_id}/export", status_code=status.HTTP_202_ACCEPTED)
def start_export_novel(
    novel_id: str,
    request: Request,
    format: str = Query(default="txt"),
    part: str = Query(default="all"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """启动后台导出任务，返回 job_id；页面轮询进度，完成后再下载。"""
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    chosen = None if part == "all" else part
    try:
        return export_jobs.start_export(folder, title=novel.title, format=format, part=chosen)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法启动导出")


@router.get("/{novel_id}/export/{job_id}/status")
def export_job_status(
    novel_id: str,
    job_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        return export_jobs.get_export_status(_folder(request, current_user, novel), job_id)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法读取导出进度")


@router.post("/{novel_id}/export/{job_id}/cancel")
def export_job_cancel(
    novel_id: str,
    job_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        cancelled = export_jobs.cancel_export(_folder(request, current_user, novel), job_id)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    return {"cancelled": cancelled}


@router.get("/{novel_id}/export/{job_id}/download")
def export_job_download(
    novel_id: str,
    job_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        payload, media, filename = export_jobs.download_export(
            _folder(request, current_user, novel), job_id
        )
    except WorkspaceError as exc:
        _raise_workspace(exc)
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}
    return Response(content=payload, media_type=media, headers=headers)


# 兼容旧前端：同步导出仍可用，但新页面应走后台任务。
@router.get("/{novel_id}/export")
def export_novel_legacy(
    novel_id: str,
    request: Request,
    format: str = Query(default="txt"),
    part: str = Query(default="all"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    novel = _owned_novel(novel_id, current_user, db)
    folder = _folder(request, current_user, novel)
    chosen = None if part == "all" else part
    try:
        if format == "txt":
            payload = build_txt(folder, novel.title, chosen)
            media = "text/plain; charset=utf-8"
            filename = f"{novel.title}.txt"
        elif format == "md":
            payload = build_md(folder, novel.title, chosen)
            media = "text/markdown; charset=utf-8"
            filename = f"{novel.title}.md"
        elif format == "docx":
            payload = build_docx(folder, novel.title, chosen)
            media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            filename = f"{novel.title}.docx"
        elif format == "pdf":
            payload = build_pdf(folder, novel.title, chosen)
            media = "application/pdf"
            filename = f"{novel.title}.pdf"
        else:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="只支持导出 txt、md、Word 或 PDF")
    except FileNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="要导出的部分不存在") from None
    except PdfFontMissingError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=exc.message) from None
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}
    return Response(content=payload, media_type=media, headers=headers)
