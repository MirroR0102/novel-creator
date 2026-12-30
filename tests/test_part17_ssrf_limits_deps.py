"""本轮三项修复的回归测试：自定义接口地址的内网限制、导入与章节 2MB 规则统一、依赖锁定。

- 自定义接口地址：默认拒绝私网/回环/链路本地/保留地址，白名单可显式放开，重定向逐跳校验。
- 导入：导入到章节按章节 2MB 上限校验，导入到共享资料仍是 10MB；历史版本因超限被跳过时写进改动记录。
- 依赖：requirements.lock.txt 锁定线上实际版本、测试依赖拆到 requirements-dev.txt。
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

import novel_assistant.chapters as chapters_module
from novel_assistant.llm_client import LlmError, chat_complete_stream, list_remote_models
from novel_assistant.providers import resolve_base_url
from novel_assistant.workspace import bootstrap_novel, write_shared_file
from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]


def _login(client, username: str = "alice") -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token: str, title: str = "加固") -> dict:
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201, response.text
    return response.json()


# ---------- 一、自定义接口地址的内网限制 ----------


BLOCKED_URLS = [
    "http://127.0.0.1:8000/v1",
    "http://localhost:8000/v1",
    "http://169.254.169.254/latest/meta-data",
    "http://10.1.2.3/v1",
    "http://192.168.1.10/v1",
    "http://172.16.0.5/v1",
    "http://[::1]:8000/v1",
    "http://0.0.0.0:8000/v1",
    "http://100.64.0.1/v1",
]


def test_private_and_metadata_targets_are_rejected_by_default(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("LLM_ALLOWED_HOSTS", raising=False)
    for url in BLOCKED_URLS:
        with pytest.raises(ValueError) as excinfo:
            resolve_base_url("custom", url)
        message = str(excinfo.value)
        assert "内网" in message or "保留" in message, (url, message)
        # 提示不暴露解析结果，只说明被拒和怎么放开。
        assert "127.0.0.1" not in message
        assert "169.254" not in message


def test_public_ip_target_is_allowed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("LLM_ALLOWED_HOSTS", raising=False)
    # 公网 IP 字面量不需要 DNS，离线也能稳定通过校验。
    assert resolve_base_url("custom", "https://1.1.1.1/v1") == "https://1.1.1.1/v1"


def test_allowlist_can_open_loopback_and_private_networks(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_ALLOWED_HOSTS", "127.0.0.1, 10.0.0.0/8")
    assert resolve_base_url("custom", "http://127.0.0.1:8000/v1") == "http://127.0.0.1:8000/v1"
    assert resolve_base_url("custom", "http://10.2.3.4:8000/v1") == "http://10.2.3.4:8000/v1"
    # 白名单之外的内网地址仍然拒绝。
    with pytest.raises(ValueError):
        resolve_base_url("custom", "http://192.168.1.10/v1")


def test_hostname_resolving_to_private_ip_is_rejected(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("LLM_ALLOWED_HOSTS", raising=False)
    answers = {
        "internal.example.com": ["93.184.216.34", "10.0.0.7"],
        "public.example.com": ["93.184.216.34"],
    }

    def fake_getaddrinfo(host, port, *args, **kwargs):
        import socket as socket_module

        return [
            (socket_module.AF_INET, socket_module.SOCK_STREAM, 6, "", (ip, port or 0))
            for ip in answers[host]
        ]

    monkeypatch.setattr("socket.getaddrinfo", fake_getaddrinfo)
    # 解析出多个 IP 时，只要有一个是内网就拒绝。
    with pytest.raises(ValueError):
        resolve_base_url("custom", "https://internal.example.com/v1")
    assert resolve_base_url("custom", "https://public.example.com/v1") == "https://public.example.com/v1"
    # 整个域名在白名单里时放行（允许内网网关用域名）。
    monkeypatch.setenv("LLM_ALLOWED_HOSTS", "internal.example.com")
    assert resolve_base_url("custom", "https://internal.example.com/v1") == "https://internal.example.com/v1"


def _serve(handler) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


class _SameHostRedirectHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/models":
            self.send_response(302)
            self.send_header("Location", "/v1/models")
            self.end_headers()
            return
        if self.path.rstrip("/") == "/v1/models":
            body = json.dumps({"data": [{"id": "gateway-model"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()


class _RedirectToMetadataHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def _redirect(self) -> None:
        self.send_response(302)
        self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        self._redirect()

    def do_POST(self) -> None:  # noqa: N802
        self._redirect()


def test_same_host_redirect_is_followed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_ALLOWED_HOSTS", "127.0.0.1")
    server, base_url = _serve(_SameHostRedirectHandler)
    try:
        assert list_remote_models(base_url, "sk-test") == ["gateway-model"]
    finally:
        server.shutdown()
        server.server_close()


def test_redirect_to_internal_address_is_blocked(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_ALLOWED_HOSTS", "127.0.0.1")
    server, base_url = _serve(_RedirectToMetadataHandler)
    try:
        with pytest.raises(LlmError) as excinfo:
            list_remote_models(base_url, "sk-test")
        assert excinfo.value.code == "invalid_base_url"
        assert "169.254" not in excinfo.value.message
        # 流式调用同样不能借重定向跳到内网。
        with pytest.raises(LlmError) as stream_error:
            list(chat_complete_stream(base_url, "sk-test", "m", [{"role": "user", "content": "ping"}]))
        assert stream_error.value.code == "invalid_base_url"
    finally:
        server.shutdown()
        server.server_close()


def test_llm_api_rejects_private_base_url(client, monkeypatch: pytest.MonkeyPatch):
    token = _login(client)
    response = client.post(
        "/api/llm/test",
        headers=auth_header(token),
        json={
            "provider": "custom",
            "api_key": "sk-test",
            "base_url": "http://169.254.169.254/latest/meta-data",
            "model": "fake-chat",
        },
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_base_url"
    assert "内网" in detail["message"] or "保留" in detail["message"]
    assert "169.254" not in detail["message"]


# ---------- 二、导入 10MB 与章节 2MB 的规则统一 ----------


def test_import_to_chapter_uses_chapter_limit(client, monkeypatch: pytest.MonkeyPatch):
    token = _login(client, "chapterlimit")
    novel = _create_novel(client, token, "章节导入上限")
    monkeypatch.setattr(chapters_module, "MAX_CHAPTER_BYTES", 200)

    rejected = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "章节/第1章.md"},
        files={"file": ("初稿.txt", "字".encode("utf-8") * 100, "text/plain")},
    )
    assert rejected.status_code == 413
    assert "请拆分后导入" in rejected.json()["detail"]
    chapters = client.get(f"/api/novels/{novel['id']}/chapters", headers=auth_header(token)).json()
    assert chapters["count"] == 0

    # 同一份内容导入到共享资料仍然可以（共享资料走 10MB 档）。
    accepted = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("初稿.txt", "字".encode("utf-8") * 100, "text/plain")},
    )
    assert accepted.status_code == 200, accepted.text


def test_shared_import_still_allows_up_to_10mb(client):
    token = _login(client, "sharedbig")
    novel = _create_novel(client, token, "共享资料大文件")
    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("大纲.txt", "字".encode("utf-8") * 1_000_000, "text/plain")},  # 约 3MB
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["content"]) > 900_000


def test_docx_import_checks_decoded_chapter_size(client, monkeypatch: pytest.MonkeyPatch):
    from docx import Document
    from io import BytesIO

    token = _login(client, "docxlimit")
    novel = _create_novel(client, token, "docx 章节上限")
    document = Document()
    document.add_paragraph("字" * 60_000)
    buffer = BytesIO()
    document.save(buffer)
    raw = buffer.getvalue()
    # docx 里重复文字压缩后很小：原始字节能过检查，但解出来的正文超过章节上限。
    limit = 100_000
    assert len(raw) < limit
    monkeypatch.setattr(chapters_module, "MAX_CHAPTER_BYTES", limit)

    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "章节/第1章.md"},
        files={"file": ("第1章.docx", raw, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert response.status_code == 413
    assert "请拆分后导入" in response.json()["detail"]


def test_oversized_chapter_history_skip_is_reported(client, data_dir: Path):
    token = _login(client, "historynote")
    novel = _create_novel(client, token, "历史超限")
    folder = next(data_dir.rglob(f"{novel['id']}"))
    path = folder / "章节" / "第1章.md"
    # 智能体写入没有 2MB 限制，这里模拟一个已经超限的章节。
    path.write_text("# 第1章\n\n" + "字" * 800_000, encoding="utf-8")

    saved = client.put(
        f"/api/novels/{novel['id']}/chapters/content",
        headers=auth_header(token),
        json={"path": "章节/第1章.md", "content": "# 第1章\n\n改短了。\n"},
    )
    assert saved.status_code == 200, saved.text
    changelog = client.get(
        f"/api/novels/{novel['id']}/files/改动记录.md", headers=auth_header(token)
    ).json()["content"]
    assert "未保存历史版本" in changelog
    history = client.get(
        f"/api/novels/{novel['id']}/chapters/history",
        headers=auth_header(token),
        params={"path": "章节/第1章.md"},
    ).json()
    assert history["versions"] == []


def test_shared_file_history_skip_is_reported(tmp_path: Path):
    folder = bootstrap_novel(tmp_path, "u1", "n1", "书")
    write_shared_file(folder, "大纲.md", "# 大纲\n\n" + "字" * 800_000, "智能体", "写入大纲")
    write_shared_file(folder, "大纲.md", "# 大纲\n\n短版本。\n", "智能体", "改为短版本")
    changelog = (folder / "改动记录.md").read_text(encoding="utf-8")
    assert "改为短版本" in changelog
    assert "未保存历史版本" in changelog


def test_frontend_import_checks_chapter_limit():
    script = (ROOT / "src" / "novel_assistant" / "web" / "app.js").read_text(encoding="utf-8")
    assert "MAX_CHAPTER_BYTES" in script
    assert "该章节文件超过" in script
    assert "章节文件不超过 2MB" in script
    assert '"novel-assistant-v32"' in (ROOT / "src" / "novel_assistant" / "web" / "sw.js").read_text(encoding="utf-8")


# ---------- 三、依赖锁版本 ----------


def _lock_packages() -> dict[str, str]:
    lines = (ROOT / "requirements.lock.txt").read_text(encoding="utf-8").splitlines()
    packages: dict[str, str] = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        assert "==" in line, line
        name, version = line.split("==", 1)
        packages[name.lower()] = version
    return packages


def test_lock_file_pins_production_versions():
    packages = _lock_packages()
    for name in ("fastapi", "uvicorn", "langgraph", "sqlalchemy", "httpx", "fpdf2", "cryptography"):
        assert name in packages
    # 与线上 venv 实际安装的版本一致（部署时不会漂移）。
    assert packages["langgraph"] == "1.3.6"
    assert packages["fastapi"] == "0.168.4"


def test_lock_file_excludes_test_dependencies():
    packages = _lock_packages()
    for name in ("pytest", "iniconfig", "pluggy", "pygments", "pip"):
        assert name not in packages
    dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").lower()
    assert "pytest" in dev
    assert "-r requirements.txt" in dev


def test_deploy_docs_install_from_lock_and_describe_upgrade():
    text = (ROOT / "deploy" / "部署说明.md").read_text(encoding="utf-8")
    assert "requirements.lock.txt" in text
    assert "requirements-dev.txt" in text
    assert "pip install -r requirements.lock.txt" in text
    for needle in ("升级", "重新生成", "freeze"):
        assert needle in text
