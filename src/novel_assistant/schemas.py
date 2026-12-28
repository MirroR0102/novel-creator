from pydantic import BaseModel, Field


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=32)
    password: str = Field(min_length=6, max_length=72)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=72)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=72)
    new_password: str = Field(min_length=6, max_length=72)


class UserPublic(BaseModel):
    id: str
    username: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class NovelCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class NovelPublic(BaseModel):
    id: str
    title: str
    owner_id: str


class NovelFilePublic(BaseModel):
    path: str
    content: str


class NovelFileUpdate(BaseModel):
    content: str
    actor: str = Field(min_length=1, max_length=50)
    summary: str = Field(min_length=1, max_length=500)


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


class LlmModelsResponse(BaseModel):
    models: list[str]
    source: str


class LlmTestRequest(BaseModel):
    provider: str | None = Field(default=None, max_length=32)
    api_key: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=200)


class LlmSettingsUpdate(BaseModel):
    provider: str = Field(min_length=1, max_length=32)
    api_key: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=500)
    model: str = Field(min_length=1, max_length=200)


class LlmSettingsPublic(BaseModel):
    configured: bool
    provider: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key_masked: str | None = None


class ChatRequest(BaseModel):
    agent_id: str = Field(min_length=1, max_length=50)
    message: str = Field(min_length=1, max_length=8000)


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


class GeneratePromptRequest(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    duty: str = Field(min_length=1, max_length=500)


class GeneratePromptResponse(BaseModel):
    prompt: str


class CustomAgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    role: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=8000)
    id: str | None = Field(default=None, max_length=50)


class ChapterItem(BaseModel):
    name: str
    path: str
    title: str
    number: int | None = None
    words: int
    updated_at: str
    mtime: float = 0.0


class ChapterListPublic(BaseModel):
    chapters: list[ChapterItem]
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


class ChapterSaveResponse(BaseModel):
    chapter: ChapterItem
    count: int
    total_words: int
    target_words: int = 0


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
