"""上下文预算动态配置的回归测试：模型窗口档位、预算分配与动态历史窗口。"""

from pathlib import Path

import pytest

from novel_assistant import context_budget as cb
from novel_assistant import memory, orchestrator
from novel_assistant.conversations import append_history, begin_turn
from novel_assistant.database import ensure_schema, make_engine
from novel_assistant.workspace import bootstrap_novel
from tests.conftest import auth_header, login, register
from tests.fake_llm_server import STATE, FakeLlmServer

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "novel_assistant" / "web"


def _seed(folder: Path, agent_id: str, turns: list[tuple[str, str]]) -> None:
    for index, (question, answer) in enumerate(turns, start=1):
        turn_id = f"turn-{index}"
        assert begin_turn(folder, agent_id, turn_id, user_message=question, only_if_idle=False)
        if answer:
            append_history(folder, agent_id, "assistant", answer, turn_id=turn_id, kind="final")


def test_resolve_context_window_by_tier_and_model_name():
    # 手动档位优先于模型推断
    assert cb.resolve_context_window("deepseek-chat", "32k") == 32000
    assert cb.resolve_context_window("deepseek-chat", "128k") == 128000
    assert cb.resolve_context_window("whatever", "64k") == 64000
    assert cb.resolve_context_window("whatever", "256k") == 256000
    # 自动：常见厂商按关键字，带具体尺寸的按尺寸
    assert cb.resolve_context_window("deepseek-chat", "auto") == 128000
    assert cb.resolve_context_window("gpt-4o-mini", "auto") == 128000
    assert cb.resolve_context_window("claude-3-5-sonnet", "auto") == 200000
    assert cb.resolve_context_window("moonshot-v1-8k", "auto") == 8000
    assert cb.resolve_context_window("moonshot-v1-32k", "auto") == 32000
    assert cb.resolve_context_window("some-local-model", "auto") == cb.DEFAULT_WINDOW
    # 非法档位退回自动
    assert cb.resolve_context_window("deepseek-chat", "oops") == 128000


def test_total_budget_scales_with_window_and_stays_bounded():
    small = cb.total_chars_budget(32000)
    medium = cb.total_chars_budget(64000)
    large = cb.total_chars_budget(128000)
    assert small < medium < large
    assert large == cb.MAX_TOTAL_CHARS
    assert cb.total_chars_budget(8000) >= cb.MIN_TOTAL_CHARS
    assert cb.total_chars_budget(10_000_000) <= cb.MAX_TOTAL_CHARS


def test_history_budget_expands_when_shared_context_is_short():
    total = cb.total_chars_budget(64000)
    full = cb.shared_budget(total)
    short_history = cb.history_budget(total, full)
    long_history = cb.history_budget(total, 1000)
    assert long_history > short_history
    assert long_history == cb.HISTORY_MAX_CHARS
    assert short_history >= cb.HISTORY_MIN_CHARS
    # 共享资料本身有上限，不会把历史挤没
    assert cb.shared_budget(80000) == cb.SHARED_MAX_CHARS
    assert cb.shared_budget(cb.MIN_TOTAL_CHARS) == cb.SHARED_MIN_CHARS


def test_dynamic_window_keeps_more_turns_with_larger_budget(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "outline", [(f"问题{i}", f"回答{i}") for i in range(1, 13)])

    small = memory.build_history_block(folder, "outline", budget=3000)
    assert "问题12" in small and "问题9" in small
    assert "问题8" not in small
    assert len(small) <= 3000

    large = memory.build_history_block(folder, "outline", budget=14000)
    assert "问题1" in large and "问题12" in large
    assert len(large) <= 14000

    # 不传 budget 时保持原来的固定 6 轮
    default = memory.build_history_block(folder, "outline")
    assert "问题7" in default and "问题6" not in default


def test_refresh_summary_boundary_matches_dynamic_budget(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "outline", [(f"问题{i}", f"回答{i}") for i in range(1, 13)])
    assert memory.refresh_summary(folder, "outline", lambda _m: "早先的约定", budget=3000) is True
    block = memory.build_history_block(folder, "outline", budget=3000)
    assert "【更早对话摘要】" in block and "早先的约定" in block
    assert "问题9" in block and "问题8" not in block
    assert memory.refresh_summary(
        folder, "outline", lambda _m: pytest.fail("不应再次调用模型"), budget=3000
    ) is False


def test_shared_context_accepts_custom_max_chars(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "长书")
    (folder / "大纲.md").write_text("# 大纲\n" + "纲" * 12000, encoding="utf-8")
    for index in range(1, 5):
        (folder / "章节" / f"第{index}章.md").write_text(f"# 第{index}章\n" + "文" * 8000, encoding="utf-8")
    context = orchestrator._shared_context(folder, "主智能体", max_chars=5000)
    assert len(context) <= 5000 + 300
    assert "【篇幅所限未附上的章节】" in context


def test_legacy_database_gets_context_tier_column(tmp_path: Path):
    engine = make_engine(tmp_path / "old.db")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE llm_settings ("
            "user_id VARCHAR(32) PRIMARY KEY, provider VARCHAR(32) NOT NULL, "
            "base_url VARCHAR(500) NOT NULL, model VARCHAR(200) NOT NULL, "
            "api_key_encrypted VARCHAR(1000) NOT NULL, api_key_suffix VARCHAR(8) NOT NULL, "
            "updated_at DATETIME)"
        )
    ensure_schema(engine)
    with engine.begin() as conn:
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(llm_settings)").fetchall()}
    assert "context_tier" in columns
    # 重复执行不报错
    ensure_schema(engine)


@pytest.fixture()
def fake_llm():
    server = FakeLlmServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


def test_settings_api_saves_and_validates_context_tier(client, fake_llm):
    register(client, "alice")
    token = login(client, "alice").json()["access_token"]
    base_payload = {
        "provider": "custom",
        "api_key": STATE.valid_key,
        "base_url": fake_llm.base_url,
        "model": "fake-chat",
    }
    saved = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={**base_payload, "context_tier": "32k"},
    )
    assert saved.status_code == 200
    assert saved.json()["context_tier"] == "32k"
    fetched = client.get("/api/llm/settings", headers=auth_header(token)).json()
    assert fetched["context_tier"] == "32k"

    # 不传 context_tier 时保留原档位
    kept = client.put("/api/llm/settings", headers=auth_header(token), json=base_payload)
    assert kept.status_code == 200
    assert kept.json()["context_tier"] == "32k"

    # 非法档位返回 422
    bad = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={**base_payload, "context_tier": "999k"},
    )
    assert bad.status_code == 422
    # 支持手动大写归一化
    upper = client.put(
        "/api/llm/settings",
        headers=auth_header(token),
        json={**base_payload, "context_tier": "128K"},
    )
    assert upper.status_code == 200
    assert upper.json()["context_tier"] == "128k"


def test_frontend_exposes_context_tier_and_payload():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert 'id="context-tier"' in script
    for value in ("auto", "32k", "64k", "128k", "256k"):
        assert f'value="{value}"' in script
    start = script.index("function settingsPayload")
    end = script.index("async function downloadExport")
    body = script[start:end]
    assert 'card.querySelector("#context-tier").value' in body
    assert "payload.context_tier" in body
