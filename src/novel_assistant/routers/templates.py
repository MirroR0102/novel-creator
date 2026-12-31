from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from novel_assistant.agent_templates import SYSTEM_TEMPLATES
from novel_assistant.deps import get_current_user, get_db
from novel_assistant.models import Novel, PublishedAgent, User, utcnow
from novel_assistant.workspace import WorkspaceError, load_registry

router = APIRouter(prefix="/api/agent-templates", tags=["agent-templates"])


def _novel_folder(request: Request, user: User, novel: Novel):
    from novel_assistant.storage import novel_dir

    return novel_dir(request.app.state.settings.resolved_data_dir(), user.id, novel.id)


def _owned_novel(novel_id: str, user: User, db: Session) -> Novel:
    novel = db.get(Novel, novel_id)
    if novel is None or novel.owner_id != user.id or novel.deletion_requested_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="小说不存在")
    return novel


def _public_item(row: PublishedAgent, username: str, current_user_id: str) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "role": row.role,
        "prompt": row.prompt,
        "source": "user",
        "source_label": f"{username} 发布",
        "publisher": username,
        "mine": row.owner_id == current_user_id,
        "source_novel_id": row.source_novel_id,
        "source_agent_id": row.source_agent_id,
    }


@router.get("")
def list_templates(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    items = [
        {
            "id": item["id"],
            "name": item["name"],
            "role": item["role"],
            "prompt": item["prompt"],
            "source": "system",
            "source_label": "系统模板",
            "publisher": "",
            "mine": False,
        }
        for item in SYSTEM_TEMPLATES
    ]
    rows = db.execute(
        select(PublishedAgent, User.username)
        .join(User, User.id == PublishedAgent.owner_id)
        .order_by(PublishedAgent.updated_at.desc())
    ).all()
    for row, username in rows:
        items.append(_public_item(row, username, current_user.id))
    return items


@router.post("/novels/{novel_id}/agents/{agent_id}")
def publish_agent(
    novel_id: str,
    agent_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    novel = _owned_novel(novel_id, current_user, db)
    if agent_id == "main":
        raise HTTPException(status_code=400, detail="只能发布自己建好的子智能体")
    try:
        registry = load_registry(_novel_folder(request, current_user, novel))
    except WorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    agent = next((item for item in registry.get("agents") or [] if item.get("id") == agent_id), None)
    if agent is None:
        raise HTTPException(status_code=404, detail="子智能体不存在")
    if agent.get("builtin"):
        raise HTTPException(status_code=400, detail="基础子智能体不能发布")
    name = str(agent.get("name") or "").strip()
    role = str(agent.get("role") or "").strip()
    prompt = str(agent.get("prompt") or "").strip()
    if not name or not role or not prompt:
        raise HTTPException(status_code=400, detail="这个子智能体缺少名称、职能或提示词，不能发布")
    existing = db.scalar(
        select(PublishedAgent).where(
            PublishedAgent.owner_id == current_user.id,
            PublishedAgent.source_novel_id == novel_id,
            PublishedAgent.source_agent_id == agent_id,
        )
    )
    if existing is None:
        existing = PublishedAgent(
            owner_id=current_user.id,
            source_novel_id=novel_id,
            source_agent_id=agent_id,
            name=name,
            role=role,
            prompt=prompt,
        )
        db.add(existing)
    else:
        existing.name = name
        existing.role = role
        existing.prompt = prompt
        existing.updated_at = utcnow()
    db.commit()
    db.refresh(existing)
    return _public_item(existing, current_user.username, current_user.id)


@router.delete("/{template_id}")
def unpublish_template(
    template_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    row = db.get(PublishedAgent, template_id)
    if row is None or row.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    db.delete(row)
    db.commit()
    return {"status": "ok"}
