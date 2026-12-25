import json
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import auth_header, login, register, wait_for_chat
from tests.test_background_chat import _create_novel, _history, _post, _setup_user, fake_llm  # noqa: F401


def _novel_folder(data_dir: Path, novel_id: str) -> Path:
    matches = list((data_dir / "users").glob(f"*/novels/{novel_id}"))
    assert len(matches) == 1
    return matches[0]


def _write_status(folder: Path, agent_id: str, status: str, progress: str = "", turn_id: str = "", error: str = "") -> Path:
    chat_dir = folder / "对话"
    chat_dir.mkdir(parents=True, exist_ok=True)
    path = chat_dir / f"{agent_id}.status.json"
    payload = {
        "status": status,
        "progress": progress,
        "turn_id": turn_id,
        "error": error,
        "updated_at": "2026-12-25 15:00:00",
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _write_history(folder: Path, agent_id: str, messages: list[dict]) -> Path:
    chat_dir = folder / "对话"
    chat_dir.mkdir(parents=True, exist_ok=True)
    path = chat_dir / f"{agent_id}.json"
    path.write_text(
        json.dumps({"agent_id": agent_id, "messages": messages}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def _restart_app():
    from novel_assistant.main import create_app

    return TestClient(create_app())


def test_startup_marks_unfinished_running_chats_as_interrupted(client, data_dir):
    register(client, "alice")
    token = login(client, "alice").json()["access_token"]
    novel = _create_novel(client, token)
    folder = _novel_folder(data_dir, novel["id"])

    main_messages = [
        {"role": "user", "content": "设计主角并写出第一章", "time": "2026-12-25 15:00:00", "turn_id": "turn-main"},
        {
            "role": "assistant",
            "content": "人物设定的中间回复",
            "time": "2026-12-25 15:00:05",
            "turn_id": "turn-main",
            "kind": "subagent",
            "agent_name": "人物设定",
        },
    ]
    delegated_messages = [
        {
            "role": "user",
            "content": "设计主角并写出第一章",
            "time": "2026-12-25 15:00:06",
            "turn_id": "delegated-turn-main-abc",
            "kind": "delegated",
            "agent_name": "主智能体",
        },
    ]
    done_messages = [
        {"role": "user", "content": "写大纲", "time": "2026-12-25 14:00:00", "turn_id": "turn-done"},
        {"role": "assistant", "content": "大纲内容", "time": "2026-12-25 14:00:10", "turn_id": "turn-done", "kind": "final"},
    ]
    error_messages = [
        {"role": "user", "content": "写世界观", "time": "2026-12-25 14:10:00", "turn_id": "turn-error"},
    ]
    _write_history(folder, "main", main_messages)
    _write_history(folder, "chapters", delegated_messages)
    _write_history(folder, "outline", done_messages)
    _write_history(folder, "world", error_messages)
    _write_status(folder, "main", "running", progress="正在汇总回复", turn_id="turn-main")
    _write_status(folder, "chapters", "running", progress="主智能体正在调用本智能体，正在生成…", turn_id="delegated-turn-main-abc")
    done_status = _write_status(folder, "outline", "done", turn_id="turn-done")
    error_status = _write_status(folder, "world", "error", turn_id="turn-error", error="模型服务暂时不可用")
    done_before = done_status.read_bytes()
    error_before = error_status.read_bytes()

    with _restart_app() as restarted:
        main = _history(restarted, token, novel["id"], "main")
        assert main["status"] == "interrupted"
        assert main["progress"] == "生成可能已中断，请重新发送。"
        assert main["turn_id"] == "turn-main"
        assert main["messages"] == main_messages

        chapters = _history(restarted, token, novel["id"], "chapters")
        assert chapters["status"] == "interrupted"
        assert chapters["progress"] == "生成可能已中断，请重新发送。"
        assert chapters["messages"] == delegated_messages
        assert chapters["messages"][0]["kind"] == "delegated"

        outline = _history(restarted, token, novel["id"], "outline")
        assert outline["status"] == "done"
        assert outline["messages"] == done_messages
        world = _history(restarted, token, novel["id"], "world")
        assert world["status"] == "error"
        assert world["error"] == "模型服务暂时不可用"
        assert world["messages"] == error_messages

    assert done_status.read_bytes() == done_before
    assert error_status.read_bytes() == error_before
    saved = json.loads((folder / "对话" / "main.status.json").read_text(encoding="utf-8"))
    assert saved["status"] == "interrupted"


def test_chat_works_again_after_startup_interruption(client, data_dir, fake_llm):
    token = _setup_user(client, fake_llm)
    novel = _create_novel(client, token)
    folder = _novel_folder(data_dir, novel["id"])
    _write_history(
        folder,
        "characters",
        [{"role": "user", "content": "请设计主角", "time": "2026-12-25 15:00:00", "turn_id": "turn-old"}],
    )
    _write_status(folder, "characters", "running", progress="正在生成…", turn_id="turn-old")

    with _restart_app() as restarted:
        before = _history(restarted, token, novel["id"], "characters")
        assert before["status"] == "interrupted"
        response = _post(restarted, token, novel["id"], "characters", "重新设计主角")
        assert response.status_code == 202
        done = wait_for_chat(restarted, token, novel["id"], "characters")
        assert done["status"] == "done"
        contents = [item["content"] for item in done["messages"] if item["role"] == "user"]
        assert contents == ["请设计主角", "重新设计主角"]
        assert done["messages"][-1]["role"] == "assistant"
