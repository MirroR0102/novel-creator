from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from novel_assistant.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid4().hex


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("username", name="uq_users_username"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    username: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    is_admin: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="0")

    novels: Mapped[list["Novel"]] = relationship(back_populates="owner")
    llm_settings: Mapped["LlmSettings | None"] = relationship(back_populates="owner")


class Novel(Base):
    __tablename__ = "novels"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # 删除流程：先在库里标记「待清理」，文件删成功后才会删掉这条记录；
    # 中间失败时保留标记，启动时自动重试，避免出现「列表里有、打开没文件」。
    deletion_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )

    owner: Mapped[User] = relationship(back_populates="novels")


class LlmSettings(Base):
    __tablename__ = "llm_settings"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    api_key_encrypted: Mapped[str] = mapped_column(String(1000), nullable=False)
    api_key_suffix: Mapped[str] = mapped_column(String(8), nullable=False)
    # 上下文档位：auto 按模型名推断，其余为 32k/64k/128k/256k。
    context_tier: Mapped[str] = mapped_column(
        String(16), nullable=False, default="auto", server_default="auto"
    )
    # 已保存自己的 Key 时，用户仍可选择改用服务器试用模型。默认 False，继续用自己的 Key。
    prefer_trial: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="0")
    # 空字符串表示默认使用服务器试用。只有用户明确选择自己的 Key 时才是 own。
    model_source: Mapped[str] = mapped_column(String(16), nullable=False, default="", server_default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    owner: Mapped[User] = relationship(back_populates="llm_settings")


class TrialUsage(Base):
    __tablename__ = "trial_usage"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    calls: Mapped[int] = mapped_column(nullable=False, default=0)
    chars: Mapped[int] = mapped_column(nullable=False, default=0)


class PublishedAgent(Base):
    __tablename__ = "published_agents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    source_novel_id: Mapped[str] = mapped_column(String(32), nullable=False)
    source_agent_id: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    role: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt: Mapped[str] = mapped_column(String(8000), nullable=False)
    # pending 待人工审核，approved 已进入市场，rejected 已驳回。
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="approved", server_default="approved")
    auto_review_reason: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    review_reason: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

