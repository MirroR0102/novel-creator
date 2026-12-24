from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from novel_assistant.deps import get_current_user, get_db
from novel_assistant.models import Novel, User
from novel_assistant.schemas import NovelCreateRequest, NovelFilePublic, NovelFileUpdate, NovelPublic
from novel_assistant.workspace import (
    WorkspaceError,
    bootstrap_novel,
    load_registry,
    read_for_agent,
    read_text,
    resolve_novel_path,
    write_shared_file,
)

router = APIRouter(prefix="/api/novels", tags=["novels"])


def _owned_novel(novel_id: str, current_user: User, db: Session) -> Novel:
    novel = db.get(Novel, novel_id)
    if novel is None or novel.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="小说不存在")
    return novel


def _folder(request: Request, current_user: User, novel: Novel):
    data_dir = request.app.state.settings.resolved_data_dir()
    bootstrap_novel(data_dir, current_user.id, novel.id, novel.title)
    return resolve_novel_path(data_dir, current_user.id, novel.id)


def _raise_workspace(error: WorkspaceError) -> None:
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error.message)


@router.get("", response_model=list[NovelPublic])
def list_novels(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Novel]:
    return list(db.scalars(select(Novel).where(Novel.owner_id == current_user.id).order_by(Novel.created_at)))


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
        return read_for_agent(_folder(request, current_user, novel), reader)
    except WorkspaceError as exc:
        _raise_workspace(exc)
    raise HTTPException(status_code=500, detail="无法读取共享资料")


@router.get("/{novel_id}/files/{file_path:path}", response_model=NovelFilePublic)
def get_file(
    novel_id: str,
    file_path: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NovelFilePublic:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        content = read_text(_folder(request, current_user, novel), file_path)
    except WorkspaceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    return NovelFilePublic(path=file_path, content=content)


@router.put("/{novel_id}/files/{file_path:path}", response_model=NovelFilePublic)
def update_file(
    novel_id: str,
    file_path: str,
    payload: NovelFileUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NovelFilePublic:
    novel = _owned_novel(novel_id, current_user, db)
    try:
        content = write_shared_file(
            _folder(request, current_user, novel),
            file_path,
            payload.content,
            payload.actor,
            payload.summary,
        )
    except WorkspaceError as exc:
        _raise_workspace(exc)
    return NovelFilePublic(path=file_path, content=content)
