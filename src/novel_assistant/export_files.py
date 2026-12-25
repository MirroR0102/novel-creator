from __future__ import annotations

from io import BytesIO
from pathlib import Path

from docx import Document

from novel_assistant.workspace import read_for_agent


def collect_novel_text(folder: Path, title: str, part: str | None = None) -> str:
    shared = read_for_agent(folder, "导出")
    sections: list[tuple[str, str]] = [(f"《{title}》", "")]
    files = shared["files"]
    if part and part != "all":
        content = files.get(part)
        if content is None:
            raise FileNotFoundError(part)
        return f"{part}\n\n{content}".strip() + "\n"
    for name, content in files.items():
        if name == "改动记录.md":
            continue
        sections.append((name, content))
    chunks = [f"《{title}》", ""]
    for name, content in files.items():
        if name == "改动记录.md":
            continue
        chunks.append(f"## {name}")
        chunks.append(content.rstrip())
        chunks.append("")
    return "\n".join(chunks).strip() + "\n"


def build_txt(folder: Path, title: str, part: str | None = None) -> bytes:
    return collect_novel_text(folder, title, part).encode("utf-8")


def build_md(folder: Path, title: str, part: str | None = None) -> bytes:
    """导出为 Markdown：内容与 txt 相同，仅下载扩展名为 .md。"""
    return build_txt(folder, title, part)


def build_docx(folder: Path, title: str, part: str | None = None) -> bytes:
    document = Document()
    document.add_heading(title, level=0)
    text = collect_novel_text(folder, title, part)
    for line in text.splitlines():
        if line.startswith("## "):
            document.add_heading(line[3:], level=1)
        elif line.startswith("《") and line.endswith("》") and line == f"《{title}》":
            continue
        else:
            document.add_paragraph(line)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def decode_upload(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")
