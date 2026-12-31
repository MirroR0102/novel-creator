from __future__ import annotations

import os
import re
import zipfile
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from novel_assistant.workspace import read_for_agent

DOCX_SUFFIX = ".docx"
# PDF 用 fpdf2 生成，中文字体（Noto Sans SC 子集，SIL OFL 1.1）不再随仓库提供：
# 部署时把字体放到服务器固定目录，再用 NOVEL_PDF_FONT 指过去。
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
PDF_FONT_FAMILY = "NotoSansSC"
DEFAULT_PDF_FONT = ASSETS_DIR / "NotoSansSC-Regular.ttf"
PDF_FONT_ENV = "NOVEL_PDF_FONT"
PDF_FONT_SERVER_HINT = "/usr/local/share/fonts/novel-assistant/NotoSansSC-Regular.ttf"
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


def _check_stop(should_stop) -> None:
    if should_stop and should_stop():
        from novel_assistant.export_jobs import TurnCancelledExport

        raise TurnCancelledExport()


def _emit_progress(on_progress, done: int, total: int, message: str) -> None:
    if on_progress:
        on_progress(done, total, message)


def build_txt(
    folder: Path,
    title: str,
    part: str | None = None,
    *,
    on_progress=None,
    should_stop=None,
) -> bytes:
    text = collect_novel_text(folder, title, part)
    lines = text.splitlines()
    total = max(len(lines), 1)
    out: list[str] = []
    for index, line in enumerate(lines, start=1):
        _check_stop(should_stop)
        out.append(line)
        if index == total or index % 20 == 0:
            _emit_progress(on_progress, index, total, f"正在生成 TXT，已处理 {index}/{total} 行")
    _emit_progress(on_progress, total, total, f"正在生成 TXT，已处理 {total}/{total} 行")
    joined = chr(10).join(out)
    if text.endswith(chr(10)):
        joined += chr(10)
    return joined.encode("utf-8")


def build_md(
    folder: Path,
    title: str,
    part: str | None = None,
    *,
    on_progress=None,
    should_stop=None,
) -> bytes:
    """导出为 Markdown：内容与 txt 相同，仅下载扩展名为 .md。"""
    return build_txt(
        folder, title, part, on_progress=on_progress, should_stop=should_stop
    )


def build_docx(
    folder: Path,
    title: str,
    part: str | None = None,
    *,
    on_progress=None,
    should_stop=None,
) -> bytes:
    document = Document()
    document.add_heading(title, level=0)
    text = collect_novel_text(folder, title, part)
    lines = text.splitlines()
    total = max(len(lines), 1)
    for index, line in enumerate(lines, start=1):
        _check_stop(should_stop)
        if line.startswith("## "):
            document.add_heading(line[3:], level=1)
        elif line.startswith("《") and line.endswith("》") and line == f"《{title}》":
            pass
        else:
            document.add_paragraph(line)
        if index == total or index % 10 == 0:
            _emit_progress(on_progress, index, total, f"正在生成 Word，已处理 {index}/{total} 行")
    buffer = BytesIO()
    document.save(buffer)
    _emit_progress(on_progress, total, total, f"正在生成 Word，已处理 {total}/{total} 行")
    return buffer.getvalue()


class PdfFontMissingError(RuntimeError):
    """PDF 中文字体缺失，message 直接展示给用户。"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def pdf_font_path() -> Path:
    """返回 PDF 用的中文字体路径；可用 NOVEL_PDF_FONT 指向别的字体文件。

    字体不随仓库分发：没设 NOVEL_PDF_FONT 时只在本机开发目录里找，
    找不到就抛可读错误，避免生成中文全是方块的 PDF。
    """
    override = os.environ.get(PDF_FONT_ENV, "").strip()
    path = Path(override).expanduser() if override else DEFAULT_PDF_FONT
    if not path.is_file():
        if override:
            raise PdfFontMissingError(
                f"PDF 导出缺少中文字体：环境变量 {PDF_FONT_ENV} 指向的 {path} 不存在，请联系管理员修正"
            )
        raise PdfFontMissingError(
            "PDF 导出缺少中文字体：字体文件不随代码仓库分发，请联系管理员把 NotoSansSC-Regular.ttf 放到服务器固定目录"
            f"（例如 {PDF_FONT_SERVER_HINT}），并用环境变量 {PDF_FONT_ENV} 指向它"
        )
    return path


def build_pdf(
    folder: Path,
    title: str,
    part: str | None = None,
    *,
    on_progress=None,
    should_stop=None,
) -> bytes:
    """导出为 PDF：标题用大字号，## 段落转小标题，正文按字符换行并自动分页。"""
    from fpdf import FPDF  # 只有导出 PDF 时才需要 fpdf2

    font_path = pdf_font_path()
    text = collect_novel_text(folder, title, part)
    pdf = FPDF(format="A4")
    pdf.set_margins(18, 18, 18)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_font(PDF_FONT_FAMILY, fname=str(font_path))
    pdf.add_page()
    render_pdf_text(
        pdf,
        text,
        title,
        bool(part and part != "all"),
        on_progress=on_progress,
        should_stop=should_stop,
    )
    return bytes(pdf.output())


def render_pdf_text(
    pdf,
    text: str,
    title: str,
    single_part: bool,
    family: str = PDF_FONT_FAMILY,
    *,
    on_progress=None,
    should_stop=None,
) -> None:
    """把导出文本排进已建好页面的 pdf。

    每个 multi_cell 都必须显式带上 new_x=XPos.LMARGIN：fpdf2 默认写完停在右边界，
    下一行 w=0 会算出 0 有效宽度，wrapmode="CHAR" 下 manual_break() 返回空行且不推进，
    外层 while 永远拿到空行 → 死循环 + 内存线性增长（相邻两行正文即可触发）。
    """
    from fpdf.enums import XPos, YPos

    lines = text.splitlines()
    total = max(len(lines), 1)
    for index, line in enumerate(lines):
        _check_stop(should_stop)
        stripped = line.rstrip()
        if stripped == f"《{title}》":
            pdf.set_font(family, size=20)
            pdf.multi_cell(0, 12, title, align="C", wrapmode="CHAR", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(4)
        elif single_part and index == 0:
            pdf.set_font(family, size=18)
            pdf.multi_cell(0, 11, Path(stripped).stem, wrapmode="CHAR", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.ln(3)
        elif stripped.startswith("## ") or stripped.startswith("# "):
            hashes = 3 if stripped.startswith("## ") else 2
            pdf.ln(3)
            pdf.set_font(family, size=15)
            pdf.multi_cell(
                0, 9, stripped[hashes:], wrapmode="CHAR", new_x=XPos.LMARGIN, new_y=YPos.NEXT
            )
            pdf.ln(2)
        elif stripped == "":
            pdf.ln(3)
        else:
            pdf.set_font(family, size=11)
            pdf.multi_cell(0, 7, stripped, wrapmode="CHAR", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        done = index + 1
        if done == total or done % 5 == 0:
            _emit_progress(on_progress, done, total, f"正在生成 PDF，已处理 {done}/{total} 行")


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
