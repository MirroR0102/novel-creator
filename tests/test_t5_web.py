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
