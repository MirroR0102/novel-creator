import json
import subprocess
import threading
from pathlib import Path

import pytest

from novel_assistant import orchestrator
from novel_assistant.chapter_rewrite import execute_task, preflight
from novel_assistant.chapters import ChapterConflictError, save_chapter_content
from novel_assistant.llm_client import LlmError, TurnCancelled
from novel_assistant.schemas import ChapterRewriteRequest
from novel_assistant.workspace import WorkspaceError, bootstrap_novel, write_shared_file
from tests.conftest import auth_header, login, register, wait_for_chat


@pytest.fixture()
def folder(tmp_path):
    result = bootstrap_novel(tmp_path, "user", "novel", "改稿测试")
    write_shared_file(result, "章节/第1章.md", "# 第一章\n前文😀。原段落。后文。", "用户", "建立章节")
    return result


def payload(folder, **changes):
    path = folder / "章节/第1章.md"
    original = path.read_text(encoding="utf-8")
    start = original.index("原段落")
    return ChapterRewriteRequest(**{**dict(path="章节/第1章.md", content=original, original=original,
        base_mtime=path.stat().st_mtime, start=start, end=start + 3, instruction="加强动作"), **changes})


def execute(folder, response, stop=lambda: False):
    return execute_task(folder, preflight(folder, payload(folder)), lambda _: response, "", lambda _: None, stop)


def test_preflight_accepts_unsaved_draft_with_unicode_and_context(folder):
    draft = payload(folder).content.replace("前文", "新草稿")
    start = draft.index("原段落")
    task = preflight(folder, payload(folder, content=draft, start=start, end=start + 3))
    assert task["selected"] == "原段落"
    assert task["before"].endswith("😀。")
    assert task["after"] == "。后文。"
    assert len(task["before"]) <= 1500


@pytest.mark.parametrize("changes", [dict(path="../世界观.md"), dict(path="世界观.md"),
    dict(path="章节/目录.md"), dict(path="章节/sub/第1章.md"), dict(path="章节/missing.md"),
    dict(start=9999, end=10000), dict(start=3, end=2), dict(start=0, end=100000),
    dict(instruction="  "), dict(instruction="a\x00b"), dict(content="\x00"),
    dict(content="中" * 800000), dict(content="a" * 13000, start=0, end=13000)])
def test_invalid_preflight_preserves_body(folder, changes):
    before = (folder / "章节/第1章.md").read_bytes()
    with pytest.raises(WorkspaceError):
        preflight(folder, payload(folder, **changes))
    assert (folder / "章节/第1章.md").read_bytes() == before


def test_preflight_rejects_stale_mtime_and_body_even_if_mtime_matches(folder):
    with pytest.raises(ChapterConflictError):
        preflight(folder, payload(folder, base_mtime=1))
    with pytest.raises(ChapterConflictError):
        preflight(folder, payload(folder, original="旧正文"))


@pytest.mark.parametrize("response", ["not json", '{}', '{"replacement":[]}', '{"replacement":""}',
    json.dumps({"replacement": "a" * 24001}), '{"replacement":"a\\u0000b"}',
    '{"replacement":"新段落","writes":[{"path":"章节/第1章.md","content":"攻击"}]}'])
def test_invalid_model_output_never_writes(folder, response):
    before = (folder / "章节/第1章.md").read_bytes()
    with pytest.raises(WorkspaceError):
        execute(folder, response)
    assert (folder / "章节/第1章.md").read_bytes() == before


def test_suggestion_cancel_failure_retry_and_history(folder):
    path = folder / "章节/第1章.md"
    original, mtime = path.read_text(encoding="utf-8"), path.stat().st_mtime
    task = preflight(folder, payload(folder))
    with pytest.raises(TurnCancelled):
        execute_task(folder, task, lambda _: "", "", lambda _: None, lambda: True)
    with pytest.raises(LlmError):
        execute_task(folder, task, lambda _: (_ for _ in ()).throw(LlmError("timeout", "超时")),
                     "", lambda _: None, lambda: False)
    assert path.read_text(encoding="utf-8") == original
    result = json.loads(execute(folder, '{"replacement":"新段落"}'))
    assert path.stat().st_mtime == mtime
    changed = original.replace("原段落", result["replacement"])
    save_chapter_content(folder, "章节/第1章.md", changed, mtime, original)
    from novel_assistant.chapters import list_chapter_history, read_chapter_history

    versions = list_chapter_history(folder, "章节/第1章.md")["versions"]
    assert read_chapter_history(folder, "章节/第1章.md", versions[0]["id"])["content"] == original
    assert path.read_text(encoding="utf-8") == changed
    with pytest.raises(ChapterConflictError):
        save_chapter_content(folder, "章节/第1章.md", "旧覆盖", path.stat().st_mtime, original)
    assert path.read_text(encoding="utf-8") == changed


def api_setup(client, monkeypatch):
    register(client, "alice")
    token = login(client, "alice").json()["access_token"]
    headers = auth_header(token)
    novel = client.post("/api/novels", headers=headers, json={"title": "改稿"}).json()["id"]
    base = f"/api/novels/{novel}"
    created = client.put(base + "/files/章节/第1章.md", headers=headers,
                         json={"content": "前文原段落后文", "summary": "建立章节"})
    assert created.status_code == 200, created.text
    item = client.get(base + "/chapters", headers=headers).json()["chapters"][0]
    request = dict(path=item["path"], content="前文原段落后文", original="前文原段落后文",
                   base_mtime=item["mtime"], start=2, end=5, instruction="润色")
    monkeypatch.setattr(orchestrator, "ensure_llm_ready", lambda *a, **k: None)
    monkeypatch.setattr(orchestrator, "_refresh_memory", lambda *a, **k: None)
    return base, token, novel, request


def _wait_rewrite(client, headers, base, turn_id, timeout=8):
    deadline = __import__("time").time() + timeout
    while __import__("time").time() < deadline:
        state = client.get(base + "/chapters/rewrite/status", headers=headers).json()
        if state.get("turn_id") == turn_id and state.get("status") in {"done", "error", "cancelled", "interrupted"}:
            return state
        __import__("time").sleep(0.05)
    raise AssertionError("改稿状态等待超时")


def test_api_background_sse_busy_cancel_failure_retry_and_no_file_writes(client, monkeypatch):
    base, token, novel, request = api_setup(client, monkeypatch)
    headers = auth_header(token)
    entered, release = threading.Event(), threading.Event()

    def complete(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        if kwargs.get("should_stop") and kwargs["should_stop"]():
            raise TurnCancelled()
        return '{"replacement":"新段落"}'

    monkeypatch.setattr(orchestrator, "complete_for_user", complete)
    response = client.post(base + "/chapters/rewrite", headers=headers, json=request)
    assert response.status_code == 202
    turn_id = response.json()["turn_id"]
    assert entered.wait(5)
    try:
        assert client.post(base + "/chapters/rewrite", headers=headers, json=request).status_code == 409
        stop = client.post(base + "/chapters/rewrite/stop", headers=headers, json={"turn_id": turn_id})
        assert stop.status_code == 200
        timer = threading.Timer(0.2, release.set)
        timer.start()
        cancelled = _wait_rewrite(client, headers, base, turn_id)
        assert cancelled["status"] == "cancelled"
        timer.join()
    finally:
        release.set()
    review = client.get(base + "/chat/review", headers=headers).json()
    assert review["status"] != "running"
    assert not any(m.get("content") == "编辑器选区改稿" for m in review.get("messages") or [])

    monkeypatch.setattr(orchestrator, "complete_for_user", lambda *a, **k: "bad")
    bad = client.post(base + "/chapters/rewrite", headers=headers, json=request)
    assert bad.status_code == 202
    failed = _wait_rewrite(client, headers, base, bad.json()["turn_id"])
    assert failed["status"] == "error"

    monkeypatch.setattr(orchestrator, "complete_for_user", lambda *a, **k: '{"replacement":"新段落"}')
    ok = client.post(base + "/chapters/rewrite", headers=headers, json=request)
    assert ok.status_code == 202
    done = _wait_rewrite(client, headers, base, ok.json()["turn_id"])
    assert done["status"] == "done"
    assert done["result"]["replacement"] == "新段落"
    assert client.get(base + "/files/章节/第1章.md", headers=headers).json()["content"] == request["original"]
    assert client.put(base + "/chapters/content", headers=headers, json={"path": request["path"],
        "content": "前文新段落后文", "base_mtime": request["base_mtime"], "base_content": request["original"]}).status_code == 200
    assert client.post(base + "/chapters/rewrite", headers=headers, json=request).status_code == 409


def test_api_ownership_validation_and_input_limits(client, monkeypatch):
    base, token, novel, request = api_setup(client, monkeypatch)
    assert client.post(base + "/chapters/rewrite", json=request).status_code == 401
    register(client, "bob")
    other = login(client, "bob").json()["access_token"]
    assert client.post(base + "/chapters/rewrite", headers=auth_header(other), json=request).status_code == 404
    for changes in (dict(instruction="x" * 2001), dict(content="a" * 2000001),
                    dict(base_mtime="Infinity"), dict(base_mtime="NaN"), dict(start=-1), dict(start=True)):
        response = client.post(base + "/chapters/rewrite", headers=auth_header(token), json={**request, **changes})
        assert response.status_code == 422


def test_editor_runtime_selection_only_stale_draft_selection_discard_and_unicode():
    source = (Path(__file__).parents[1] / "src/novel_assistant/web/app.js").read_text(encoding="utf-8")
    functions = source[source.index("function bindSelectionRewrite("):source.index("async function downloadChapter(")]
    script = r'''
const assert = require("node:assert/strict");
class Element {
  constructor() { this.listeners = {}; this.value = ""; this.textContent = ""; this.disabled = false; this.hidden = false; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  async fire(name) { for (const fn of this.listeners[name] || []) await fn(); }
}
let state, api, watchRewriteStream;
const authHeaders = () => ({});
const flush = () => new Promise(resolve => setImmediate(resolve));
async function scenario(mode) {
  state = { novel: { id: "novel" }, chapterPath: "章节/第1章.md", chapterEditing: true,
    chapterOriginal: "前😀原段落后", chapterMtime: 1, chapterDraft: "前😀原段落后" };
  const elements = {};
  const body = { querySelector: key => elements[key] ||= new Element() };
  const editor = new Element();
  editor.value = state.chapterDraft; editor.selectionStart = 3; editor.selectionEnd = 6; editor.isConnected = true;
  body.querySelector("#rewrite-instruction").value = "润色";
  let resolveHistory, request;
  api = async (url, options) => {
    if (url.endsWith("/rewrite")) { request = JSON.parse(options.body); return { turn_id: "turn" }; }
    return new Promise(resolve => { resolveHistory = resolve; });
  };
  watchRewriteStream = async () => {};
  bindSelectionRewrite(body, editor, state.chapterPath, new Element(), () => {});
  const pending = body.querySelector("#rewrite-start").fire("click");
  await flush();
  assert.equal(request.start, 2); assert.equal(request.end, 5);
  if (mode === "input") { editor.value += "新"; await editor.fire("input"); }
  if (mode === "aba") { editor.value += "新"; await editor.fire("input"); editor.value = state.chapterDraft; await editor.fire("input"); }
  if (mode === "selection") editor.selectionStart = 0;
  if (mode === "navigation") editor.isConnected = false;
  if (mode === "discardPending") await body.querySelector("#rewrite-discard").fire("click");
  resolveHistory({ turn_id: "turn", status: "done", result: { replacement: "新段落" } });
  await pending;
  if (["input", "aba", "selection", "navigation", "discardPending"].includes(mode)) {
    assert.equal(body.querySelector("#rewrite-accept").disabled, true); return;
  }
  assert.equal(body.querySelector("#rewrite-original").textContent, "原段落");
  if (mode === "discard") { await body.querySelector("#rewrite-discard").fire("click"); assert.equal(editor.value, state.chapterOriginal); return; }
  if (mode === "lateInput") { editor.value += "变"; await editor.fire("input"); }
  if (mode === "lateSelection") editor.selectionEnd = 7;
  if (mode === "saving") editor.disabled = true;
  await body.querySelector("#rewrite-accept").fire("click");
  assert.equal(editor.value, mode === "lateInput" ? state.chapterOriginal + "变" : ["lateSelection", "saving"].includes(mode) ? state.chapterOriginal : "前😀新段落后");
}
(async () => { for (const mode of ["accept", "input", "aba", "selection", "navigation", "discardPending", "discard", "lateInput", "lateSelection", "saving"]) await scenario(mode); })().catch(err => { console.error(err); process.exitCode = 1; });
'''
    result = subprocess.run(["node", "-e", functions + script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
