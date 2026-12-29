from __future__ import annotations

import re
import zipfile
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from novel_assistant.workspace import read_for_agent

DOCX_SUFFIX = ".docx"
# .docx 是压缩包，先限制条目数与解压体积，避免解析炸弹。
MAX_DOCX_ENTRIES = 2000
MAX_DOCX_ENTRY_BYTES = 20 * 1024 * 1024
MAX_DOCX_UNPACKED_BYTES = 40 * 1024 * 1024
DOCX_BODY_XML = "word/document.xml"
_BAD_DOCX_MESSAGE = "不是有效的 Word（.docx）文件，请在 Word/WPS 里另存为 .docx 后重试"
_LIST_STYLES = {"list paragraph", "list bullet", "list number", "列表段落", "项目符号", "编号"}


class DocxParseError(ValueError):
    """Word 文件解析失败，message 直接展示给用户。"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def collect_novel_text(folder: Path, title: str, part: str | None = None) -> str:
    shared = read_for_agent(folder, "导出")
    files = shared["files"]
    if part and part != "all":
        content = files.get(part)
        if content is None:
            raise FileNotFoundError(part)
        return f"{part}\n\n{content}".strip() + "\n"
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


def _guard_docx_package(raw: bytes) -> None:
    """只按 zip 目录做体积/条目校验，不解压内容。"""
    if not raw.startswith(b"PK"):
        raise DocxParseError(_BAD_DOCX_MESSAGE)
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                raise DocxParseError("Word 文件内部条目过多，已拒绝解析")
            total = 0
            for info in infos:
                if info.file_size > MAX_DOCX_ENTRY_BYTES:
                    raise DocxParseError("Word 文件内部单个条目过大，已拒绝解析")
                total += info.file_size
                if total > MAX_DOCX_UNPACKED_BYTES:
                    raise DocxParseError("Word 文件解压后超过 40MB，已拒绝解析")
            if DOCX_BODY_XML not in archive.namelist():
                raise DocxParseError("Word 文件缺少正文，可能已损坏")
    except zipfile.BadZipFile:
        raise DocxParseError(_BAD_DOCX_MESSAGE) from None


def _heading_level(style_name: str) -> int:
    name = (style_name or "").strip()
    if not name:
        return 0
    match = re.match(r"^(?:heading|标题)\s*([1-6])$", name, re.IGNORECASE)
    if match:
        return int(match.group(1))
    if name.lower() in {"title", "标题"}:
        return 1
    return 0


def _iter_docx_blocks(document: Document):
    """按正文顺序产出段落与表格（python-docx 自带的 paragraphs/tables 两者会丢顺序）。"""
    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            yield Paragraph(child, document)
        elif child.tag.endswith("}tbl"):
            yield Table(child, document)


def parse_docx(raw: bytes) -> str:
    """把 .docx 正文转成 Markdown：保留标题层级、列表与段落分隔。"""
    _guard_docx_package(raw)
    try:
        document = Document(BytesIO(raw))
        blocks = list(_iter_docx_blocks(document))
    except DocxParseError:
        raise
    except Exception:
        raise DocxParseError("Word 文件解析失败，请确认文件未损坏后重试") from None
    lines: list[str] = []
    for block in blocks:
        if isinstance(block, Table):
            for row in block.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if any(cells):
                    lines.append(" | ".join(cells))
            lines.append("")
            continue
        text = (block.text or "").strip()
        style = block.style.name if block.style is not None else ""
        level = _heading_level(style)
        if level and text:
            lines.append("")
            lines.append(f"{'#' * level} {text}")
        elif text and (style or "").strip().lower() in _LIST_STYLES:
            lines.append(f"- {text}")
        elif text:
            lines.append(text)
        else:
            lines.append("")
    markdown = _tidy_lines(lines)
    if not markdown:
        raise DocxParseError("Word 文件里没有可导入的正文")
    return markdown


def _tidy_lines(lines: list[str]) -> str:
    """合并连续空行并去掉首尾空行。"""
    out: list[str] = []
    for line in lines:
        if line == "" and (not out or out[-1] == ""):
            continue
        out.append(line)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out).strip()
