"""整体巡检后逐项修复的回归测试。"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from novel_assistant import llm_client, orchestrator, workspace
from novel_assistant.llm_client import LlmError, resolve_runtime_config
from novel_assistant.schemas import ChatRequest, CustomAgentCreate, GeneratePromptRequest
from novel_assistant.stream_bus import StreamBroker, stream_key
from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"
SOURCE = ROOT / "src" / "novel_assistant"


def _login(client, username: str = "alice", password: str = "password123") -> str:
    register(client, username, password)
    return login(client, username, password).json()["access_token"]


# ---------- 1. 切换服务商不再沿用旧 base_url ----------


def test_settings_payload_only_sends_base_url_for_custom_provider():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    start = script.index("function settingsPayload")
    end = script.index("async function downloadExport")
    body = script[start:end]
    assert "provider.requires_base_url" in body
    assert "isCustomProvider" in script
    assert 'body.querySelector("#base-url").value = "";' in script
    assert "customAddressMissing" in script
    # 只有当前服务商确实是自定义时才回填地址
    assert 'isCustomProvider(current.provider) ? (current.base_url || "") : ""' in script


def test_switch_provider_ignores_old_base_url_and_model():
    saved = SimpleNamespace(
        provider="deepseek",
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        api_key_encrypted="",
    )
    provider, _key, base_url, model = resolve_runtime_config(
        provider="qwen",
        api_key="sk-test",
        base_url=None,
        model=None,
        saved=saved,
        fernet=None,
        allow_saved_key=False,
    )
    assert provider == "qwen"
    assert base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1"
    assert model == ""

    # 同一个服务商仍沿用已保存的地址和模型
    _provider, _key, same_base, same_model = resolve_runtime_config(
        provider="deepseek",
        api_key="sk-test",
        base_url=None,
        model=None,
        saved=saved,
        fernet=None,
        allow_saved_key=False,
    )
    assert same_base == "https://api.deepseek.com"
    assert same_model == "deepseek-chat"


# ---------- 2. 流式响应前释放数据库会话 ----------


def test_stream_releases_db_before_streaming():
    source = (SOURCE / "routers" / "novels.py").read_text(encoding="utf-8")
    start = source.index("async def chat_stream")
    end = source.index("def chat_history", start)
    body = source[start:end]
    assert "db.close()" in body
    assert body.index("db.close()") < body.index("return StreamingResponse")


# ---------- 3. 异常路径下事件通道一定关闭 ----------


def test_background_turn_emits_error_and_closes_channel_when_registry_missing(tmp_path: Path):
    folder = tmp_path / "novels" / "gone-novel"
    folder.parent.mkdir(parents=True)
    marker = folder.parent / f".deleted-{folder.name}"
    marker.write_text("deleted\n", encoding="utf-8")

    broker = StreamBroker()
    key = stream_key(folder, "main")
    broker.open(key, "turn-1")
    engine = create_engine("sqlite://")
    session_factory = sessionmaker(bind=engine)

    events: list[dict] = []
    orchestrator.run_chat_turn_in_background(
        session_factory=session_factory,
        folder=folder,
        agent_id="main",
        message="你好",
        turn_id="turn-1",
        fernet=None,
        user_id="user-1",
        on_event=lambda event: (events.append(event), broker.publish(key, event)),
    )

    assert events and events[-1]["type"] == "error"
    assert events[-1]["turn_id"] == "turn-1"
    assert not broker.active(key)
    assert not folder.exists()


# ---------- 4. 共享资料原子写入、改动记录加锁、删除标记清理 ----------


def test_append_changelog_keeps_all_entries_under_concurrency(tmp_path: Path):
    folder = tmp_path / "novel"
    folder.mkdir()
    (folder / "改动记录.md").write_text("# 改动记录\n\n", encoding="utf-8")

    def write(index: int) -> None:
        workspace.append_changelog(folder, "测试", f"第 {index} 条")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(30)))

    lines = [
        line
        for line in (folder / "改动记录.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("- ")
    ]
    assert len(lines) == 30


def test_shared_writes_use_atomic_helper():
    source = (SOURCE / "workspace.py").read_text(encoding="utf-8")
    assert "atomic_write_text(path, content)" in source
    assert "atomic_write_text(\n        folder / REGISTRY_FILE" in source
    assert "with _changelog_lock:" in source
    assert "with _registry_lock:" in source


def test_stale_deleted_marker_is_cleaned(tmp_path: Path):
    root = tmp_path / "novels"
    root.mkdir()
    stale = root / ".deleted-old"
    fresh = root / ".deleted-fresh"
    stale.write_text("deleted\n", encoding="utf-8")
    fresh.write_text("deleted\n", encoding="utf-8")
    old_time = 1_000_000.0
    import os

    os.utime(stale, (old_time, old_time))
    workspace.cleanup_stale_deleted_markers(root)
    assert not stale.exists()
    assert fresh.exists()


# ---------- 5. 主智能体等待子智能体有上限 ----------


def test_delegated_wait_times_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    folder = tmp_path / "novel"
    folder.mkdir()
    monkeypatch.setattr(orchestrator, "begin_turn", lambda *args, **kwargs: False)
    monkeypatch.setattr(orchestrator, "DELEGATED_WAIT_SECONDS", 0)
    with pytest.raises(LlmError) as excinfo:
        orchestrator._begin_delegated_turn(
            folder,
            {"id": "outline", "name": "大纲"},
            "写大纲",
            "turn-1",
        )
    assert excinfo.value.code == "agent_busy"
    assert "等待超时" in excinfo.value.message


# ---------- 6. 空白字符校验 ----------


def test_blank_fields_are_rejected():
    with pytest.raises(ValidationError):
        ChatRequest(agent_id="main", message="   \n\t ")
    with pytest.raises(ValidationError):
        ChatRequest(agent_id="  ", message="你好")
    with pytest.raises(ValidationError):
        GeneratePromptRequest(name="  ", duty="负责时间线")
    with pytest.raises(ValidationError):
        GeneratePromptRequest(name="时间线", duty="   ")
    with pytest.raises(ValidationError):
        CustomAgentCreate(name="时间线", role="职能", prompt="   ")
    assert ChatRequest(agent_id=" main ", message=" 你好 ").message == "你好"


def test_blank_chat_message_returns_422(client):
    token = _login(client)
    response = client.post(
        "/api/novels",
        json={"title": "测试小说"},
        headers=auth_header(token),
    )
    novel_id = response.json()["id"]
    blank = client.post(
        f"/api/novels/{novel_id}/chat",
        json={"agent_id": "main", "message": "   "},
        headers=auth_header(token),
    )
    assert blank.status_code == 422


# ---------- 7. 模型超时不再误报为地址错误 ----------


def test_timeout_error_is_reported_as_timeout(monkeypatch: pytest.MonkeyPatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def request(self, *args, **kwargs):
            raise httpx.ReadTimeout("slow model")

    monkeypatch.setattr(llm_client.httpx, "Client", FakeClient)
    with pytest.raises(LlmError) as excinfo:
        llm_client._request("POST", ["https://example.com/v1/chat/completions"], "sk-test", {})
    assert excinfo.value.code == "timeout"
    assert "超时" in excinfo.value.message


# ---------- 体验与安全补充 ----------


def test_change_password_is_rate_limited(client):
    token = _login(client, "alice")
    for _ in range(5):
        response = client.post(
            "/api/auth/change-password",
            headers=auth_header(token),
            json={"current_password": "wrong-password", "new_password": "newpassword456"},
        )
        assert response.status_code == 400
    limited = client.post(
        "/api/auth/change-password",
        headers=auth_header(token),
        json={"current_password": "wrong-password", "new_password": "newpassword456"},
    )
    assert limited.status_code == 429
    assert "次数过多" in limited.json()["detail"]


def test_frontend_interaction_fixes_present():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert "Array.isArray(detail)" in script
    assert 'node.scrollIntoView({ block: "nearest" })' in script
    password_part = script[script.index("function openPasswordDialog") : script.index("async function deleteNovel")]
    assert 'event.key === "Escape"' in password_part
    assert "deletingCurrent && !(await confirmDiscardChapterEdit())" in script
    assert "覆盖导入" in script
    assert "setTimeout(() => URL.revokeObjectURL(url), 10000)" in script


def test_nginx_examples_have_security_headers():
    for name in ("nginx.conf.example", "nginx-ip.conf.example"):
        text = (ROOT / "deploy" / name).read_text(encoding="utf-8")
        assert "X-Content-Type-Options" in text
        assert "X-Frame-Options" in text
        assert "Referrer-Policy" in text


def test_dead_code_removed():
    conversations = (SOURCE / "conversations.py").read_text(encoding="utf-8")
    orchestrator_source = (SOURCE / "orchestrator.py").read_text(encoding="utf-8")
    export_source = (SOURCE / "export_files.py").read_text(encoding="utf-8")
    assert "def remove_turn_user_message" not in conversations
    assert "def turn_has_subagent_replies" not in conversations
    assert "def chat_with_agent" not in orchestrator_source
    assert "sections" not in export_source
