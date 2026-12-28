"""对话记忆与共享资料长度上限的回归测试。"""

import json
from pathlib import Path

import pytest

from novel_assistant import memory, orchestrator
from novel_assistant.conversations import append_history, begin_turn
from novel_assistant.workspace import bootstrap_novel


def _seed(folder: Path, agent_id: str, turns: list[tuple[str, str]]) -> None:
    for index, (question, answer) in enumerate(turns, start=1):
        turn_id = f"turn-{index}"
        assert begin_turn(folder, agent_id, turn_id, user_message=question, only_if_idle=False)
        if answer:
            append_history(folder, agent_id, "assistant", answer, turn_id=turn_id, kind="final")


def test_history_block_empty_without_conversation(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    assert memory.build_history_block(folder, "outline", exclude_turn_id="x") == ""


def test_recent_window_keeps_latest_turns_and_excludes_current(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    turns = [(f"问题{i}", f"回答{i}") for i in range(1, 9)]
    _seed(folder, "outline", turns)
    begin_turn(folder, "outline", "turn-9", user_message="当前这句", only_if_idle=False)
    block = memory.build_history_block(folder, "outline", exclude_turn_id="turn-9")
    assert "问题8" in block and "回答8" in block
    assert "问题3" in block
    assert "问题2" not in block and "问题1" not in block
    assert "当前这句" not in block


def test_recent_chars_budget_limits_single_long_message(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "outline", [("短问题", "长" * 20000)])
    block = memory.build_history_block(folder, "outline")
    assert "……（内容过长，已截断）" in block
    assert len(block) <= memory.RECENT_CHARS + len("【最近对话】\n") + 4


def test_history_isolated_per_agent_and_labels(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "outline", [("问大纲", "答大纲")])
    _seed(folder, "characters", [("问人物", "答人物")])
    outline_block = memory.build_history_block(folder, "outline")
    characters_block = memory.build_history_block(folder, "characters")
    assert "问大纲" in outline_block and "问人物" not in outline_block
    assert "问人物" in characters_block and "问大纲" not in characters_block
    begin_turn(
        folder,
        "outline",
        "d1",
        user_message="转交内容",
        kind="delegated",
        agent_name="主智能体",
        only_if_idle=False,
    )
    append_history(folder, "outline", "assistant", "中间回复", turn_id="d1", kind="subagent", agent_name="分章节写作")
    block = memory.build_history_block(folder, "outline")
    assert "主智能体转交：转交内容" in block
    assert "[子智能体·分章节写作]" in block


def test_refresh_summary_folds_old_turns_and_build_uses_it(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "outline", [(f"问题{i}", f"回答{i}") for i in range(1, 9)])
    seen: dict = {}

    def fake_complete(messages):
        seen["messages"] = messages
        return "用户希望用第一人称写作。"

    assert memory.refresh_summary(folder, "outline", fake_complete) is True
    prompt = seen["messages"][-1]["content"]
    assert "问题1" in prompt and "回答2" in prompt
    assert "问题3" not in prompt
    payload = json.loads(memory.memory_path(folder, "outline").read_text(encoding="utf-8"))
    assert payload["summary"] == "用户希望用第一人称写作。"
    assert payload["covered"] > 0
    block = memory.build_history_block(folder, "outline")
    assert "【更早对话摘要】" in block and "用户希望用第一人称写作。" in block
    assert "问题2" not in block and "问题8" in block
    assert memory.refresh_summary(folder, "outline", lambda _m: pytest.fail("不应再次调用模型")) is False


def test_refresh_summary_noop_when_all_turns_within_window(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "outline", [("问1", "答1"), ("问2", "答2"), ("问3", "答3")])
    assert memory.refresh_summary(folder, "outline", lambda _m: pytest.fail("不应调用模型")) is False
    assert not memory.memory_path(folder, "outline").exists()


def test_refresh_summary_failure_keeps_previous_memory(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "outline", [(f"问题{i}", f"回答{i}") for i in range(1, 9)])

    def boom(_messages):
        raise RuntimeError("模型挂了")

    assert memory.refresh_summary(folder, "outline", boom) is False
    assert not memory.memory_path(folder, "outline").exists()
    assert "回答8" in memory.build_history_block(folder, "outline")


def test_summary_capped_and_corrupt_memory_file_tolerated(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "outline", [(f"问题{i}", f"回答{i}") for i in range(1, 9)])
    assert memory.refresh_summary(folder, "outline", lambda _m: "长" * 5000) is True
    payload = json.loads(memory.memory_path(folder, "outline").read_text(encoding="utf-8"))
    assert len(payload["summary"]) <= memory.SUMMARY_CHARS
    memory.memory_path(folder, "outline").write_text("{not json", encoding="utf-8")
    block = memory.build_history_block(folder, "outline")
    assert "【更早对话摘要】" not in block
    assert "回答8" in block


def test_shared_context_respects_budget_and_priority(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "长书")
    (folder / "大纲.md").write_text("# 大纲\n" + "纲" * 12000, encoding="utf-8")
    chapters = folder / "章节"
    for index in range(1, 8):
        (chapters / f"第{index}章.md").write_text(f"# 第{index}章\n" + "文" * 12000, encoding="utf-8")
    changelog = folder / "改动记录.md"
    changelog.write_text(
        "# 改动记录\n\n" + "".join(f"- 2026-01-01 00:00:00 | 系统 | 第{index}次改动\n" for index in range(1, 400)),
        encoding="utf-8",
    )
    context = orchestrator._shared_context(folder, "主智能体")
    assert len(context) <= orchestrator.SHARED_CONTEXT_MAX_CHARS + 300
    assert "当前阅读者：主智能体" in context
    assert "……（内容过长，已截断）" in context
    assert "……（更早的条目已省略）" in context
    assert "【篇幅所限未附上的章节】" in context
    assert "【大纲.md】" in context and "【人物设定.md】" in context
    assert "【章节/第7章.md】" in context
    assert "【章节/目录.md】" in context


def test_sub_agent_prompt_includes_history_without_duplicating_current(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    registry = orchestrator.load_registry(folder)
    agent = next(item for item in registry["agents"] if item["id"] == "outline")
    _seed(folder, "outline", [("上一轮的问题", "上一轮的回答")])
    begin_turn(folder, "outline", "turn-now", user_message="现在的问题", only_if_idle=False)
    captured: dict = {}

    def fake_complete(db, fernet, user_id, messages, **kwargs):
        captured["messages"] = messages
        return json.dumps({"reply": "好的", "writes": []}, ensure_ascii=False)

    monkeypatch.setattr(orchestrator, "complete_for_user", fake_complete)
    result = orchestrator.run_sub_agent(
        folder=folder,
        agent=agent,
        message="现在的问题",
        db=None,
        fernet=None,
        user_id="u1",
        turn_id="turn-now",
    )
    assert result["reply"] == "好的"
    user_prompt = captured["messages"][-1]["content"]
    assert "【最近对话】" in user_prompt
    assert "上一轮的问题" in user_prompt and "上一轮的回答" in user_prompt
    assert user_prompt.count("现在的问题") == 1
    assert "你必须只输出 JSON" in user_prompt


def test_main_planner_and_summary_receive_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "main", [("我要求用第一人称", "好的，记住用第一人称")])
    begin_turn(folder, "main", "main-now", user_message="接着写第二章", only_if_idle=False)
    prompts: list[str] = []

    def fake_complete(db, fernet, user_id, messages, **kwargs):
        content = messages[-1]["content"]
        prompts.append(content)
        if "请给出调度计划" in content:
            return json.dumps({"agents": [], "reason": "无需子智能体"}, ensure_ascii=False)
        return "好的，已继续。"

    monkeypatch.setattr(orchestrator, "complete_for_user", fake_complete)
    result = orchestrator.run_main_agent(
        folder=folder,
        message="接着写第二章",
        db=None,
        fernet=None,
        user_id="u1",
        turn_id="main-now",
    )
    assert result["reply"] == "好的，已继续。"
    assert len(prompts) == 2
    assert "我要求用第一人称" in prompts[0]
    assert prompts[0].count("接着写第二章") == 1
    assert "好的，记住用第一人称" in prompts[1]
