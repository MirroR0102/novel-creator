from pydantic import BaseModel, Field, field_validator


def _require_text(value: str, label: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{label}不能为空")
    return cleaned


# bcrypt 只接受不超过 72 字节的密码；中文一个字占 3 字节，按字符数限制会漏判。
PASSWORD_MAX_BYTES = 72
PASSWORD_MAX_HINT = "72 个字节（约 24 个汉字）"


def _check_password_bytes(value: str, label: str = "密码") -> str:
    if len(value.encode("utf-8")) > PASSWORD_MAX_BYTES:
        raise ValueError(f"{label}过长，请控制在 {PASSWORD_MAX_HINT}以内")
    return value


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=32)
    password: str = Field(min_length=8, max_length=72)

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2 or len(cleaned) > 32:
            raise ValueError("用户名长度需在 2 到 32 个字符之间")
        return cleaned

    @field_validator("password")
    @classmethod
    def _validate_password(cls, value: str) -> str:
        return _check_password_bytes(value)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=72)

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str) -> str:
        return value.strip()


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=72)
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def _validate_new_password(cls, value: str) -> str:
        return _check_password_bytes(value, "新密码")


class UserPublic(BaseModel):
    id: str
    username: str
    is_admin: bool = False


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class NovelCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        return _require_text(value, "小说标题")


class NovelPublic(BaseModel):
    id: str
    title: str
    owner_id: str


class NovelFilePublic(BaseModel):
    path: str
    content: str
    # 文件当前 mtime，供共享资料编辑器保存时做冲突检查；文件不存在时为 None。
    mtime: float | None = None


class NovelFileUpdate(BaseModel):
    # 章节正文的写入上限是 2MB，这里用同一上限，避免绕过章节接口写超长内容。
    content: str = Field(max_length=2 * 1024 * 1024)
    summary: str = Field(min_length=1, max_length=500)
    # 章节文件用当前版本 mtime 做「文件已被更新」的冲突检查：新建章节可以不传，
    # 覆盖已有章节必须传，否则服务端拒绝写入（避免用旧内容盖掉刚写进去的正文）。
    base_mtime: float | None = None

    @field_validator("content")
    @classmethod
    def _validate_content(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 2 * 1024 * 1024:
            raise ValueError("内容过大（最多 2MB）")
        return value


class LlmProviderPublic(BaseModel):
    id: str
    name: str
    base_url: str
    requires_base_url: bool
    models: list[str]


class LlmModelsRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=32)
    api_key: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=500)

    @field_validator("provider")
    @classmethod
    def _validate_provider(cls, value: str) -> str:
        return _require_text(value, "服务商")


class LlmModelsResponse(BaseModel):
    models: list[str]
    source: str


class LlmTestRequest(BaseModel):
    provider: str | None = Field(default=None, max_length=32)
    api_key: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=200)


class LlmTrialModeUpdate(BaseModel):
    use_trial: bool


class LlmSettingsUpdate(BaseModel):
    provider: str = Field(min_length=1, max_length=32)
    api_key: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=500)
    model: str = Field(min_length=1, max_length=200)
    # 可选：auto / 32k / 64k / 128k / 256k，不传时沿用已保存的值或 auto。
    context_tier: str | None = Field(default=None, max_length=16)

    @field_validator("provider")
    @classmethod
    def _validate_provider(cls, value: str) -> str:
        return _require_text(value, "服务商")

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        return _require_text(value, "模型")

    @field_validator("context_tier")
    @classmethod
    def _validate_context_tier(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if cleaned not in {"auto", "32k", "64k", "128k", "256k"}:
            raise ValueError("上下文长度只支持 auto、32k、64k、128k、256k")
        return cleaned


class LlmSettingsPublic(BaseModel):
    configured: bool
    provider: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key_masked: str | None = None
    context_tier: str = "auto"
    trial_available: bool = False
    using_trial: bool = False
    trial_model: str | None = None
    trial_daily_calls: int | None = None
    trial_daily_chars: int | None = None
    trial_remaining_calls: int | None = None
    trial_remaining_chars: int | None = None
    prefer_trial: bool = False


class ChatRequest(BaseModel):
    agent_id: str = Field(min_length=1, max_length=50)
    message: str = Field(min_length=1, max_length=8000)

    @field_validator("agent_id")
    @classmethod
    def _validate_agent_id(cls, value: str) -> str:
        return _require_text(value, "智能体编号")

    @field_validator("message")
    @classmethod
    def _validate_message(cls, value: str) -> str:
        return _require_text(value, "消息")


class ChatResponse(BaseModel):
    agent_id: str
    reply: str = ""
    invoked_agents: list[str] = []
    turn_id: str | None = None
    accepted: bool = True
    status: str = "running"


class ChatHistoryPublic(BaseModel):
    agent_id: str
    messages: list[dict]
    status: str = "idle"
    progress: str = ""
    turn_id: str = ""
    error: str = ""
    # 分页：total 是这条对话的消息总数，start 是本次返回的第一条在全文中的下标。
    total: int = 0
    start: int = 0


class ChatStopRequest(BaseModel):
    turn_id: str = Field(min_length=1, max_length=80)

    @field_validator("turn_id")
    @classmethod
    def _validate_turn_id(cls, value: str) -> str:
        return _require_text(value, "轮次编号")


class GeneratePromptRequest(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    duty: str = Field(min_length=1, max_length=500)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _require_text(value, "名称")

    @field_validator("duty")
    @classmethod
    def _validate_duty(cls, value: str) -> str:
        return _require_text(value, "职能")


class GeneratePromptResponse(BaseModel):
    prompt: str


class CustomAgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    role: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=8000)
    id: str | None = Field(default=None, max_length=50)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _require_text(value, "名称")

    @field_validator("role")
    @classmethod
    def _validate_role(cls, value: str) -> str:
        return _require_text(value, "职能")

    @field_validator("prompt")
    @classmethod
    def _validate_prompt(cls, value: str) -> str:
        return _require_text(value, "提示词")


class ChapterCardAction(BaseModel):
    revision: str = Field(min_length=64, max_length=64, pattern="^[a-f0-9]+$")


class ChapterItem(BaseModel):
    name: str
    path: str
    title: str
    number: int | None = None
    words: int
    updated_at: str
    mtime: float = 0.0
    card: dict | None = None


class ChapterListPublic(BaseModel):
    chapters: list[ChapterItem]
    cards: list[dict] = Field(default_factory=list)
    count: int
    total_words: int
    target_words: int = 0
    next_number: int = 1
    next_title: str = "第1章"


class ChapterSettingsUpdate(BaseModel):
    target_words: int = Field(ge=0, le=10_000_000)


class ChapterContinueResponse(ChatResponse):
    chapter: str
    filename: str
    message: str


class ChapterContentUpdate(BaseModel):
    path: str = Field(min_length=1, max_length=300)
    content: str = Field(max_length=2_000_000)
    base_mtime: float | None = None
    base_content: str | None = Field(default=None, max_length=2_000_000)
    # 编辑器自动保存：不触发章节卡自动核对，历史版本按时间节流。
    autosave: bool = False


class ChapterCreateRequest(BaseModel):
    title: str = Field(default="", max_length=200)

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        cleaned = " ".join(value.replace("\r", " ").replace("\n", " ").split())
        if len(cleaned) > 120:
            raise ValueError("章节标题最多 120 个字符")
        return cleaned


class ChapterRenameRequest(BaseModel):
    path: str = Field(min_length=1, max_length=300)
    title: str = Field(min_length=1, max_length=200)
    base_mtime: float | None = None

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        cleaned = " ".join(value.replace("\r", " ").replace("\n", " ").split())
        if not cleaned:
            raise ValueError("章节标题不能为空")
        if len(cleaned) > 120:
            raise ValueError("章节标题最多 120 个字符")
        return cleaned


class ChapterDeleteResponse(BaseModel):
    deleted: str
    removed_card: bool = False
    count: int
    total_words: int
    target_words: int = 0


class ChapterRewriteRequest(BaseModel):
    path: str = Field(min_length=1, max_length=300)
    content: str = Field(max_length=2_000_000)
    original: str = Field(max_length=2_000_000)
    base_mtime: float = Field(gt=0, allow_inf_nan=False)
    start: int = Field(ge=0, strict=True)
    end: int = Field(gt=0, strict=True)
    instruction: str = Field(min_length=1, max_length=2000)


class ChapterSaveResponse(BaseModel):
    chapter: ChapterItem
    count: int
    total_words: int
    target_words: int = 0


class ChapterCreateResponse(ChapterSaveResponse):
    content: str


class ChapterVersionItem(BaseModel):
    id: str
    created_at: str
    source: str
    source_label: str
    title: str
    words: int


class ChapterHistoryList(BaseModel):
    path: str
    versions: list[ChapterVersionItem]


class ChapterVersionDetail(ChapterVersionItem):
    content: str


class ChapterRestoreRequest(BaseModel):
    path: str = Field(min_length=1, max_length=300)
    base_mtime: float | None = None


class ChapterRestoreResponse(ChapterSaveResponse):
    restored: ChapterVersionItem


class NovelFileHistoryList(BaseModel):
    path: str
    versions: list[ChapterVersionItem]


class NovelFileVersionDetail(ChapterVersionItem):
    content: str


class NovelFileRestoreRequest(BaseModel):
    path: str = Field(min_length=1, max_length=300)


class NovelFileRestoreResponse(BaseModel):
    path: str
    content: str
    restored: ChapterVersionItem


class RoundtableStartRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    agents: list[str] = Field(min_length=2, max_length=6)
    rounds: int = Field(default=2, ge=1, le=3)

    @field_validator("topic")
    @classmethod
    def _validate_topic(cls, value: str) -> str:
        cleaned = " ".join(value.replace("\r", " ").replace("\n", " ").split())
        if not cleaned:
            raise ValueError("请先填写会议议题")
        if len(cleaned) > 200:
            raise ValueError("会议议题最多 200 个字符")
        return cleaned


class RoundtableInterjectRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=300)

    @field_validator("text")
    @classmethod
    def _validate_text(cls, value: str) -> str:
        cleaned = " ".join(value.replace("\r", " ").replace("\n", " ").split())
        if not cleaned:
            raise ValueError("请先写下要插的话")
        if len(cleaned) > 300:
            raise ValueError("插话最多 300 个字")
        return cleaned


class RoundtableAdoptRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=80)
