"""本轮 10 项修复中与「写入一致性 / 生成安全」有关的回归测试。

- 自建子智能体名称里的引号、反斜杠、换行不能再生成语法非法的 graph 文件。
- `PUT /api/novels/{id}/files/{path}` 的内容上限、来源取值与章节冲突检查。
- 共享资料写入按文件串行，避免并发覆盖丢改动。
- 对话摘要刷新调模型时不持有对话锁，上一轮结束后的新消息不被阻塞。
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from novel_assistant import chapters, memory, workspace
from novel_assistant.conversations import append_history, begin_turn
from novel_assistant.workspace import bootstrap_novel
from tests.conftest import auth_header, login, register


def _login(client, username: str = "alice") -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token: str, title: str = "加固测试") -> dict:
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


def _put_file(client, token: str, novel_id: str, path: str, content: str, **extra):
    payload = {"content": content, "summary": f"写入 {path}"}
    if "base_mtime" not in extra and path.startswith("章节/"):
        # 覆盖已有章节必须带 base_mtime；新建章节还查不到，自然不传。
        listing = client.get(f"/api/novels/{novel_id}/chapters", headers=auth_header(token))
        existing = next((item for item in listing.json().get("chapters", []) if item["path"] == path), None)
        if existing is not None:
            payload["base_mtime"] = existing["mtime"]
    payload.update(extra)
    return client.put(
        f"/api/novels/{novel_id}/files/{path}",
        headers=auth_header(token),
        json=payload,
    )


def _file(client, token: str, novel_id: str, path: str) -> str:
    response = client.get(f"/api/novels/{novel_id}/files/{path}", headers=auth_header(token))
    assert response.status_code == 200
    return response.json()["content"]


# ---------- 自建子智能体：名称注入防护 ----------


HOSTILE_NAME = '时间线"\\\n设定'


def test_custom_agent_name_with_quotes_backslash_newline_still_works(client, data_dir: Path):
    token = _login(client)
    novel = _create_novel(client, token)
    created = client.post(
        f"/api/novels/{novel['id']}/agents",
        headers=auth_header(token),
        json={"name": HOSTILE_NAME, "role": "记录时间线", "prompt": "你是时间线管理员。"},
    )
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["name"] == HOSTILE_NAME

    graph_file = next(data_dir.rglob(f"graphs/{record['id']}.py"), None)
    assert graph_file is not None
    source = graph_file.read_text(encoding="utf-8")
    compile(source, str(graph_file), "exec")
    namespace: dict = {}
    exec(compile(source, str(graph_file), "exec"), namespace)  # noqa: S102 - 验证生成的 graph 可执行
    assert namespace["AGENT_NAME"] == HOSTILE_NAME
    assert namespace["AGENT_ID"] == record["id"]


def test_custom_agent_creation_rejects_uncompilable_graph(client, monkeypatch):
    """安全网本身要有效：万一生成结果仍然非法，创建时返回 400 而不是留下坏文件。"""
    token = _login(client)
    novel = _create_novel(client, token)
    monkeypatch.setattr(workspace, "render_graph_file", lambda agent_id, name: "def broken(:\n")
    response = client.post(
        f"/api/novels/{novel['id']}/agents",
        headers=auth_header(token),
        json={"name": "坏文件", "role": "测试", "prompt": "测试"},
    )
    assert response.status_code == 400
    assert "graph" in response.json()["detail"]
    registry = client.get(f"/api/novels/{novel['id']}/agents", headers=auth_header(token)).json()
    assert all(item["name"] != "坏文件" for item in registry["agents"])


# ---------- PUT /files 收紧 ----------


def test_files_api_rejects_oversized_content(client):
    token = _login(client)
    novel = _create_novel(client, token)
    response = _put_file(client, token, novel["id"], "大纲.md", "字" * 800_000)  # 约 2.4MB
    assert response.status_code == 422
    assert "过大" in response.text


def test_files_api_ignores_client_actor_and_marks_manual_source(client):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    first = _put_file(client, token, novel["id"], path, "# 第1章\n\n第一版。\n")
    assert first.status_code == 200
    second = _put_file(
        client, token, novel["id"], path, "# 第1章\n\n第二版。\n", actor="伪造来源"
    )
    assert second.status_code == 200

    changelog = _file(client, token, novel["id"], "改动记录.md")
    assert "alice" in changelog
    assert "伪造来源" not in changelog
    versions = client.get(
        f"/api/novels/{novel['id']}/chapters/history",
        headers=auth_header(token),
        params={"path": path},
    ).json()["versions"]
    assert versions and versions[0]["source"] == "manual"


def test_files_api_chapter_write_blocked_while_chapters_agent_running(client, monkeypatch):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    assert _put_file(client, token, novel["id"], path, "# 第1章\n\n正文。\n").status_code == 200

    monkeypatch.setattr(chapters, "load_status", lambda folder, agent_id: {"status": "running"})
    blocked = _put_file(client, token, novel["id"], path, "# 第1章\n\n生成中写入。\n")
    assert blocked.status_code == 409
    assert "正在生成" in blocked.json()["detail"]
    assert _file(client, token, novel["id"], path) == "# 第1章\n\n正文。\n"

    # 共享资料不受章节写作状态影响。
    assert _put_file(client, token, novel["id"], "大纲.md", "# 大纲\n\n照常写入。\n").status_code == 200


def test_files_api_chapter_write_honours_base_mtime(client):
    token = _login(client)
    novel = _create_novel(client, token)
    path = "章节/第1章.md"
    assert _put_file(client, token, novel["id"], path, "# 第1章\n\n第一版。\n").status_code == 200
    chapter = client.get(f"/api/novels/{novel['id']}/chapters", headers=auth_header(token)).json()[
        "chapters"
    ][0]
    assert chapter["path"] == path

    assert _put_file(client, token, novel["id"], path, "# 第1章\n\n第二版。\n").status_code == 200
    stale = _put_file(
        client,
        token,
        novel["id"],
        path,
        "# 第1章\n\n基于旧版本。\n",
        base_mtime=chapter["mtime"],
    )
    assert stale.status_code == 409
    assert "更新" in stale.json()["detail"]
    assert _file(client, token, novel["id"], path) == "# 第1章\n\n第二版。\n"

    fresh = client.get(f"/api/novels/{novel['id']}/chapters", headers=auth_header(token)).json()[
        "chapters"
    ][0]["mtime"]
    assert _put_file(
        client, token, novel["id"], path, "# 第1章\n\n第三版。\n", base_mtime=fresh
    ).status_code == 200


# ---------- 共享资料写入按文件串行 ----------


def test_shared_file_writes_are_serialized_per_file(tmp_path: Path, monkeypatch):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    state = {"active": 0, "max": 0}
    state_lock = threading.Lock()
    real_write = workspace.atomic_write_text

    def slow_write(path: Path, text: str) -> None:
        with state_lock:
            state["active"] += 1
            state["max"] = max(state["max"], state["active"])
        time.sleep(0.03)
        try:
            real_write(path, text)
        finally:
            with state_lock:
                state["active"] -= 1

    monkeypatch.setattr(workspace, "atomic_write_text", slow_write)

    def write(index: int) -> None:
        workspace.write_shared_file(folder, "大纲.md", f"# 大纲\n\n第 {index} 版。\n", "测试", f"写入 {index}")

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(write, range(6)))

    # 同一文件的「读旧内容 → 存快照 → 覆盖 → 记改动」不能交错。
    assert state["max"] == 1
    changelog = (folder / "改动记录.md").read_text(encoding="utf-8")
    for index in range(6):
        assert f"写入 {index}" in changelog
    assert (folder / "大纲.md").read_text(encoding="utf-8").startswith("# 大纲")


# ---------- 摘要刷新：调模型不持有对话锁 ----------


def _seed(folder: Path, agent_id: str, turns: list[tuple[str, str]]) -> None:
    for index, (question, answer) in enumerate(turns, start=1):
        turn_id = f"turn-{index}"
        assert begin_turn(folder, agent_id, turn_id, user_message=question, only_if_idle=False)
        append_history(folder, agent_id, "assistant", answer, turn_id=turn_id, kind="final")


def test_refresh_summary_calls_model_outside_chat_lock(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "outline", [(f"问题{i}", f"回答{i}") for i in range(1, 9)])

    started = threading.Event()
    release = threading.Event()
    outcome: dict = {}

    def complete(_messages):
        started.set()
        assert release.wait(5), "模型调用未被放行"
        return "早先的约定：保持第一人称。"

    worker = threading.Thread(
        target=lambda: outcome.setdefault(
            "ok", memory.refresh_summary(folder, "outline", complete)
        )
    )
    worker.start()
    try:
        assert started.wait(5), "摘要刷新没有调用模型"
        # 模型调用进行中：同一对话的 begin_turn 必须能立刻拿到锁，而不是等 90 秒。
        before = time.monotonic()
        assert begin_turn(folder, "outline", "turn-next", user_message="下一句", only_if_idle=False)
        assert time.monotonic() - before < 2.0
    finally:
        release.set()
        worker.join(5)
    assert worker.is_alive() is False
    assert outcome.get("ok") is True
    assert "第一人称" in memory.build_history_block(folder, "outline")


def test_refresh_summary_discards_result_when_summary_already_updated(tmp_path: Path):
    """锁内比较 covered 指针：期间别人已经写好摘要就放弃本次结果。"""
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    _seed(folder, "outline", [(f"问题{i}", f"回答{i}") for i in range(1, 9)])

    def complete(_messages):
        # 模拟并发：模型调用期间另一个进程/线程更新了摘要指针。
        memory._save_memory(folder, "outline", "别人的摘要", 99)
        return "本轮的摘要"

    assert memory.refresh_summary(folder, "outline", complete) is False
    stored = memory.memory_path(folder, "outline").read_text(encoding="utf-8")
    assert "别人的摘要" in stored
    assert "本轮的摘要" not in stored
