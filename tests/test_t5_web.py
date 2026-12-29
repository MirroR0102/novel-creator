from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from tests.conftest import auth_header, login, register

ROOT = Path(__file__).resolve().parents[1]


def _login(client, username: str = "alice") -> str:
    register(client, username)
    return login(client, username).json()["access_token"]


def _create_novel(client, token: str, title: str = "网页测试小说"):
    response = client.post("/api/novels", json={"title": title}, headers=auth_header(token))
    assert response.status_code == 201
    return response.json()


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
    response = client.get(
        f"/api/novels/{novel['id']}/export",
        headers=auth_header(token),
        params={"format": "txt"},
    )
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
    response = client.get(
        f"/api/novels/{novel['id']}/export",
        headers=auth_header(token),
        params={"format": "docx"},
    )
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
    txt = client.get(
        f"/api/novels/{novel['id']}/export",
        headers=auth_header(token),
        params={"format": "txt"},
    )
    md = client.get(
        f"/api/novels/{novel['id']}/export",
        headers=auth_header(token),
        params={"format": "md"},
    )
    assert txt.status_code == 200
    assert md.status_code == 200
    assert "markdown" in (md.headers.get("content-type") or "")
    assert txt.content == md.content
    assert "**重点**".encode("utf-8") in md.content


def test_import_and_export_require_login(client):
    token = _login(client)
    novel = _create_novel(client, token)
    assert client.post(f"/api/novels/{novel['id']}/import").status_code == 401
    assert client.get(f"/api/novels/{novel['id']}/export", params={"format": "txt"}).status_code == 401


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
    response = client.get(
        f"/api/novels/{novel['id']}/export",
        headers=auth_header(token),
        params={"format": "docx"},
    )
    assert response.status_code == 200
    document = Document(BytesIO(response.content))
    headings = [p.text for p in document.paragraphs if p.style.name.startswith("Heading") or p.style.name == "Title"]
    assert any("导出 Word" in text for text in headings)
    assert any("大纲" in text for text in headings)


def test_export_then_import_round_trip_keeps_headings(client):
    token = _login(client, "docxround")
    novel = _create_novel(client, token, "往返测试")
    exported = client.get(
        f"/api/novels/{novel['id']}/export",
        headers=auth_header(token),
        params={"format": "docx"},
    )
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
