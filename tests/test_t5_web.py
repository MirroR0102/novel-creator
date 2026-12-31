from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import threading
from zipfile import ZipFile

import pytest

from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]


def _pdf_font_or_skip() -> Path:
    """字体已移出仓库：本机没配就跳过需要真实字体的用例，缺字体的报错另有专门用例覆盖。"""
    from novel_assistant.export_files import PdfFontMissingError, pdf_font_path

    try:
        return pdf_font_path()
    except PdfFontMissingError:
        pytest.skip("本机没有 PDF 中文字体（字体不随仓库分发，可用 NOVEL_PDF_FONT 指定）")


def _login(client, username: str = "alice") -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token: str, title: str = "网页测试小说"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()



def _export_download(client, novel_id: str, token: str, *, format: str = "txt", part: str | None = None, timeout: float = 30.0):
    """Async export helper."""
    import time

    params = {"format": format}
    if part:
        params["part"] = part
    started = client.post(
        f"/api/novels/{novel_id}/export",
        headers=auth_header(token),
        params=params,
    )
    assert started.status_code == 202, started.text
    job_id = started.json()["job_id"]
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        status = client.get(
            f"/api/novels/{novel_id}/export/{job_id}/status",
            headers=auth_header(token),
        )
        assert status.status_code == 200, status.text
        last = status.json()
        if last.get("status") == "done" and last.get("download_ready"):
            return client.get(
                f"/api/novels/{novel_id}/export/{job_id}/download",
                headers=auth_header(token),
            )
        if last.get("status") in {"error", "failed", "cancelled"}:
            raise AssertionError(f"export failed: {last}")
        time.sleep(0.05)
    raise AssertionError(f"export timeout: {last}")


def test_homepage_serves_web_app(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    text = response.text
    assert "小说生成助手" in text
    assert "viewport" in text
    assert "manifest" in text


def test_pwa_manifest_and_service_worker(client):
    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    payload = manifest.json()
    assert payload["name"]
    assert payload["display"] in {"standalone", "fullscreen", "minimal-ui"}
    assert payload["start_url"]
    worker = client.get("/sw.js")
    assert worker.status_code == 200
    assert "javascript" in worker.headers["content-type"]


def test_import_upload_writes_shared_file(client):
    token = _login(client)
    novel = _create_novel(client, token)
    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("outline.txt", "导入的大纲：主角离开家乡。".encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 200
    content = client.get(
        f"/api/novels/{novel['id']}/files/大纲.md",
        headers=auth_header(token),
    ).json()["content"]
    assert "导入的大纲" in content
    assert "主角离开家乡" in content


def test_export_txt_contains_chinese_content(client):
    token = _login(client)
    novel = _create_novel(client, token, "导出之书")
    client.put(
        f"/api/novels/{novel['id']}/files/人物设定.md",
        headers=auth_header(token),
        json={"content": "主角：林夏", "actor": "人物设定", "summary": "写入林夏"},
    )
    response = _export_download(client, novel['id'], token, format="txt")
    assert response.status_code == 200
    text = response.content.decode("utf-8")
    assert "导出之书" in text
    assert "林夏" in text
    assert "大纲" in text


def test_export_docx_is_valid_word_file(client):
    token = _login(client)
    novel = _create_novel(client, token, "Word之书")
    client.put(
        f"/api/novels/{novel['id']}/files/大纲.md",
        headers=auth_header(token),
        json={"content": "主线：寻找星门", "actor": "大纲", "summary": "写入大纲"},
    )
    response = _export_download(client, novel['id'], token, format="docx")
    assert response.status_code == 200
    assert response.content[:2] == b"PK"
    with ZipFile(BytesIO(response.content)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    assert "Word之书" in xml
    assert "寻找星门" in xml


def test_export_md_matches_txt_content(client):
    token = _login(client, "alice")
    novel = client.post("/api/novels", json={"title": "导出MD"}, headers=auth_header(token)).json()
    client.put(
        f"/api/novels/{novel['id']}/files/大纲.md",
        headers=auth_header(token),
        json={"content": "# 大纲\n\n**重点**情节。", "actor": "用户", "summary": "写入大纲"},
    )
    txt = _export_download(client, novel['id'], token, format="txt")
    md = _export_download(client, novel['id'], token, format="md")
    assert txt.status_code == 200
    assert md.status_code == 200
    assert "markdown" in (md.headers.get("content-type") or "")
    assert txt.content == md.content
    assert "**重点**".encode("utf-8") in md.content


def test_import_and_export_require_login(client):
    token = _login(client)
    novel = _create_novel(client, token)
    assert client.post(f"/api/novels/{novel['id']}/import").status_code == 401
    assert client.post(f"/api/novels/{novel['id']}/export", params={"format": "txt"}).status_code == 401


def test_requirements_include_python_docx():
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "python-docx" in text


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _docx_bytes() -> bytes:
    from docx import Document

    document = Document()
    document.add_heading("第一章 雪夜", level=1)
    document.add_paragraph("林夏推开门，风雪扑面。")
    document.add_paragraph("")
    document.add_heading("小标题", level=2)
    document.add_paragraph("远处传来钟声。")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_import_docx_converts_to_markdown(client):
    token = _login(client, "docxuser")
    novel = _create_novel(client, token, "Word 导入")
    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("大纲.docx", _docx_bytes(), DOCX_MIME)},
    )
    assert response.status_code == 200
    content = client.get(
        f"/api/novels/{novel['id']}/files/大纲.md",
        headers=auth_header(token),
    ).json()["content"]
    assert "# 第一章 雪夜" in content
    assert "## 小标题" in content
    assert "林夏推开门，风雪扑面。" in content
    assert "远处传来钟声。" in content
    assert "\n\n\n" not in content


def test_import_docx_rejects_broken_file(client):
    token = _login(client, "docxbad")
    novel = _create_novel(client, token, "坏 Word")
    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("坏文件.docx", b"not a real docx", DOCX_MIME)},
    )
    assert response.status_code == 400
    assert "Word" in response.json()["detail"]


def test_import_docx_rejects_archive_bomb(client):
    token = _login(client, "docxbomb")
    novel = _create_novel(client, token, "炸弹 Word")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", b"<w:document/>")
        for index in range(2000):
            archive.writestr(f"padding/{index}.xml", b"")
    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("炸弹.docx", buffer.getvalue(), DOCX_MIME)},
    )
    assert response.status_code == 400
    assert "Word" in response.json()["detail"]


def test_import_docx_without_text_is_rejected(client):
    from docx import Document

    token = _login(client, "docxempty")
    novel = _create_novel(client, token, "空 Word")
    document = Document()
    document.add_paragraph("   ")
    buffer = BytesIO()
    document.save(buffer)
    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("空.docx", buffer.getvalue(), DOCX_MIME)},
    )
    assert response.status_code == 400
    assert "正文" in response.json()["detail"]


def test_export_docx_heading_structure(client):
    from docx import Document

    token = _login(client, "docxexport")
    novel = _create_novel(client, token, "导出 Word")
    response = _export_download(client, novel['id'], token, format="docx")
    assert response.status_code == 200
    document = Document(BytesIO(response.content))
    headings = [p.text for p in document.paragraphs if p.style.name.startswith("Heading") or p.style.name == "Title"]
    assert any("导出 Word" in text for text in headings)
    assert any("大纲" in text for text in headings)


def test_export_then_import_round_trip_keeps_headings(client):
    token = _login(client, "docxround")
    novel = _create_novel(client, token, "往返测试")
    exported = _export_download(client, novel['id'], token, format="docx")
    assert exported.status_code == 200
    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "世界观.md"},
        files={"file": ("往返.docx", exported.content, DOCX_MIME)},
    )
    assert response.status_code == 200
    content = client.get(
        f"/api/novels/{novel['id']}/files/世界观.md",
        headers=auth_header(token),
    ).json()["content"]
    assert "# 大纲.md" in content


def test_frontend_upload_accepts_docx_and_exports_from_menu():
    script = (ROOT / "src" / "novel_assistant" / "web" / "app.js").read_text(encoding="utf-8")
    assert ".docx" in script
    assert "wordprocessingml.document" in script
    assert '"docx"' in script
    assert 'label class="btn secondary small">上传文件' in script
    assert "上传支持 txt / md / docx" in script
    # 格式与导出内容都用同一种下拉，格式清单仍由数组驱动
    assert 'id="export-format"' in script
    assert 'id="export-scope"' in script
    assert "EXPORT_FORMATS.map" in script
    assert '{ id: "pdf", label: "PDF（.pdf）", ext: "pdf" }' in script


def _long_outline() -> str:
    paragraph = "林夏推开门，风雪扑面而来，" + "灯火在长街上摇晃。" * 40
    return "\n\n".join(f"第{index}段：{paragraph}" for index in range(30))


def test_export_pdf_embeds_chinese_font_and_paginates(client):
    _pdf_font_or_skip()
    token = _login(client, "pdfuser")
    novel = _create_novel(client, token, "PDF之书")
    client.put(
        f"/api/novels/{novel['id']}/files/大纲.md",
        headers=auth_header(token),
        json={"content": "# 第一章 雪夜\n\n" + _long_outline(), "actor": "大纲", "summary": "写入大纲"},
    )
    response = _export_download(client, novel['id'], token, format="pdf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    body = response.content
    assert body.startswith(b"%PDF")
    # 中文字体以 TrueType 子集嵌入，不依赖阅读器本机字体。
    assert b"FontFile2" in body
    assert b"NotoSansSC" in body
    pages = body.count(b"/Type /Page") - body.count(b"/Type /Pages")
    assert pages > 1, "整本导出应该自动分页，而不是挤在一页"


def _pdf_folder(tmp_path: Path, body: str) -> Path:
    """直接造一个小说目录：正文写进大纲.md，其余共享文件由 bootstrap 生成。"""
    from novel_assistant.workspace import bootstrap_novel

    folder = bootstrap_novel(tmp_path, "user-1", "novel-1", "雪夜")
    (folder / "大纲.md").write_text(body, encoding="utf-8")
    return folder


def _run_with_deadline(func, *args, timeout: float = 20.0):
    """导出死循环时既不返回也不抛异常，只能用 daemon 线程限时：
    不用 ThreadPoolExecutor 的 with，退出时会跟着挂住。
    """
    outcome: dict = {}

    def runner() -> None:
        try:
            outcome["value"] = func(*args)
        except BaseException as exc:  # noqa: BLE001 - 异常带回主线程断言
            outcome["error"] = exc

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    thread.join(timeout)
    return thread, outcome


def _pdf_pages(body: bytes) -> int:
    return body.count(b"/Type /Page") - body.count(b"/Type /Pages")


def _paragraph(prefix: str) -> str:
    # 约 400 字，一定折行
    return prefix + "灯火在长街上摇晃，风雪盖过了远处的脚步声。" * 20


def test_export_pdf_adjacent_paragraphs_terminate(tmp_path: Path):
    """12 段正文之间只有一个换行（没有空行复位光标），导出必须限时返回。"""
    _pdf_font_or_skip()
    from novel_assistant.export_files import build_pdf

    body = "\n".join(_paragraph(f"第{index}段：") for index in range(12))
    folder = _pdf_folder(tmp_path, body)
    thread, outcome = _run_with_deadline(build_pdf, folder, "雪夜")
    assert not thread.is_alive(), "12 段相邻正文的 PDF 导出在 20 秒内没有返回（死循环）"
    assert "error" not in outcome, outcome.get("error")
    pdf = outcome["value"]
    assert pdf.startswith(b"%PDF")
    assert _pdf_pages(pdf) >= 2


def test_export_pdf_single_long_paragraph_wraps(tmp_path: Path):
    """单段几万字的长文一直折行，也要在限时内排完并分页。"""
    _pdf_font_or_skip()
    from novel_assistant.export_files import build_pdf

    folder = _pdf_folder(tmp_path, _paragraph("第1段：") + "风雪扑面而来。" * 400)
    thread, outcome = _run_with_deadline(build_pdf, folder, "雪夜")
    assert not thread.is_alive(), "单段长文折行的 PDF 导出在 20 秒内没有返回（死循环）"
    assert "error" not in outcome, outcome.get("error")
    pdf = outcome["value"]
    assert pdf.startswith(b"%PDF")
    assert _pdf_pages(pdf) >= 2


def test_pdf_layout_terminates_without_chinese_font():
    """没有中文字体时排版本身也要有覆盖：内置 Helvetica + 纯拉丁正文，只验证相邻行不死循环。"""
    from fpdf import FPDF

    from novel_assistant.export_files import render_pdf_text

    pdf = FPDF(format="A4")
    pdf.set_margins(18, 18, 18)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()
    body = "\n".join(f"Para {index} " + "the long street lamps sway in the snow " * 10 for index in range(12))
    thread, outcome = _run_with_deadline(render_pdf_text, pdf, body, "Snowy Night", False, "Helvetica")
    assert not thread.is_alive(), "相邻正文的 PDF 排版在 20 秒内没有返回（死循环）"
    assert "error" not in outcome, outcome.get("error")
    assert bytes(pdf.output()).startswith(b"%PDF")


def test_export_pdf_supports_single_chapter(client):
    _pdf_font_or_skip()
    token = _login(client, "pdfchapter")
    novel = _create_novel(client, token, "PDF单章")
    client.put(
        f"/api/novels/{novel['id']}/files/章节/第一章.md",
        headers=auth_header(token),
        json={"content": "# 第一章 启程\n\n林夏出发了。", "actor": "分章节写作", "summary": "写入第一章"},
    )
    response = _export_download(client, novel['id'], token, format="pdf", part="章节/第一章.md")
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")


def test_pdf_font_subset_covers_common_chinese():
    from fontTools.ttLib import TTFont

    font_path = _pdf_font_or_skip()
    # 字体文件本身不进仓库，但许可文本必须跟着代码走。
    assert (ROOT / "src" / "novel_assistant" / "assets" / "OFL-NotoSansSC.txt").is_file()
    cmap = TTFont(font_path).getBestCmap()
    for char in "小说生成助手雪夜林夏第一章大纲人物设定世界观，。！？“”":
        assert ord(char) in cmap, f"字体子集缺少字形：{char}"


def test_pdf_font_is_not_tracked_and_env_missing_font_is_readable(client, monkeypatch, tmp_path: Path):
    """Font missing path."""
    import time

    source = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "src/novel_assistant/assets/*.ttf" in source
    monkeypatch.setenv("NOVEL_PDF_FONT", str(tmp_path / "missing-font.ttf"))
    token = _login(client, "pdffont")
    novel = _create_novel(client, token, "missing-font")
    started = client.post(
        f"/api/novels/{novel['id']}/export",
        headers=auth_header(token),
        params={"format": "pdf"},
    )
    assert started.status_code == 202, started.text
    job_id = started.json()["job_id"]
    detail = ""
    for _ in range(200):
        status = client.get(
            f"/api/novels/{novel['id']}/export/{job_id}/status",
            headers=auth_header(token),
        )
        assert status.status_code == 200
        payload = status.json()
        st = payload.get("status")
        if st in {"error", "failed"}:
            detail = str(payload.get("error") or payload.get("message") or payload.get("detail") or "")
            break
        if st == "done":
            raise AssertionError("should fail without font")
        time.sleep(0.05)
    assert detail, "no error detail"
    assert "字体" in detail
    assert "NOVEL_PDF_FONT" in detail


def test_requirements_include_fpdf2():
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "fpdf2" in text


def _assert_rejected(client, token, novel, filename, payload, mime, expected):
    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": (filename, payload, mime)},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert expected in detail
    return detail


def test_import_rejects_empty_and_blank_files(client):
    token = _login(client, "importempty")
    novel = _create_novel(client, token, "空文件导入")
    _assert_rejected(client, token, novel, "空.txt", b"", "text/plain", "文件是空的")
    _assert_rejected(client, token, novel, "空白.md", "  \n\n".encode("utf-8"), "text/markdown", "没有可导入的正文")
    content = client.get(
        f"/api/novels/{novel['id']}/files/大纲.md",
        headers=auth_header(token),
    ).json()["content"]
    assert content.strip(), "被拒绝的导入不能把原正文清空"


def test_import_errors_are_readable(client):
    token = _login(client, "importerror")
    novel = _create_novel(client, token, "导入报错")
    detail = _assert_rejected(client, token, novel, "旧稿.wps", b"whatever", "application/octet-stream", "只支持上传")
    assert "txt" in detail and "docx" in detail
    _assert_rejected(client, token, novel, "坏.zip.docx", b"not a zip at all", DOCX_MIME, "Word")
    _assert_rejected(client, token, novel, "空正文.docx", _docx_bytes_without_text(), DOCX_MIME, "正文")


def test_import_rejects_oversize_payload_with_413(client, monkeypatch):
    token = _login(client, "importbig")
    novel = _create_novel(client, token, "超限导入")
    monkeypatch.setattr("novel_assistant.routers.novels.MAX_UPLOAD_BYTES", 2048)
    response = client.post(
        f"/api/novels/{novel['id']}/import",
        headers=auth_header(token),
        data={"target": "大纲.md"},
        files={"file": ("大文件.txt", b"a" * 2049, "text/plain")},
    )
    assert response.status_code == 413
    assert "2KB" in response.json()["detail"]


def _docx_bytes_without_text() -> bytes:
    from docx import Document

    document = Document()
    document.add_paragraph("   ")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_frontend_import_errors_name_file_and_reason():
    script = (ROOT / "src" / "novel_assistant" / "web" / "app.js").read_text(encoding="utf-8")
    # 每条失败提示都带文件名与原因
    assert "导入「${file.name}」失败：" in script
    assert "文件是空的，没有可导入的内容" in script
    assert "超过 10MB 上限" in script
    assert "只能导入 txt、md、docx" in script
    # 413（Nginx 返回 HTML）单独识别成「文件太大」，不再落到通用文案
    assert 'if (status === 413) return "文件太大，被服务器拒绝（上限约 10MB）";' in script
    assert "服务暂时没有响应（HTTP ${status}）" in script
    # 401 的提示不被后端文案覆盖，并提示重新上传
    assert "err.authExpired" in script
    assert "登录已过期，请重新登录后再上传一次" in script
    # 共享资料页要有可见的错误行，避免导入失败静默
    assert '<div class="error" data-error></div>' in script
    assert "已把「${file.name}」导入到「${target}」" in script


def test_friendly_http_message_gives_reason_for_413_html(tmp_path):
    """把前端错误映射函数抽出来跑一遍：413 的 HTML 页面要说「文件太大」，400 的 JSON 要原样透出。"""
    if shutil.which("node") is None:
        return
    script = (ROOT / "src" / "novel_assistant" / "web" / "app.js").read_text(encoding="utf-8")
    start = script.index("function looksLikeHtml")
    end = script.index("async function api(")
    engine = tmp_path / "http_message.js"
    engine.write_text(
        script[start:end]
        + """
const html413 = "<html><head><title>413 Request Entity Too Large</title></head><body>nginx</body></html>";
const cases = [
  friendlyHttpMessage(413, html413),
  friendlyHttpMessage(413, "plain text too"),
  friendlyHttpMessage(400, { detail: "文件是空的，没有可导入的内容" }),
  friendlyHttpMessage(400, { detail: "只支持上传 txt、md、docx 文件" }),
  friendlyHttpMessage(502, "<html><body>bad gateway</body></html>"),
  friendlyHttpMessage(500, "<html><body>oops</body></html>"),
];
console.log(JSON.stringify(cases));
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [shutil.which("node"), str(engine)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    messages = json.loads(result.stdout.strip())
    assert messages[0] == "文件太大，被服务器拒绝（上限约 10MB）"
    assert messages[1] == "文件太大，被服务器拒绝（上限约 10MB）"
    assert messages[2] == "文件是空的，没有可导入的内容"
    assert messages[3] == "只支持上传 txt、md、docx 文件"
    assert "HTTP 502" in messages[4]
    assert "HTTP 500" in messages[5]

