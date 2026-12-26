from __future__ import annotations

import html
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

DOC_EXTS = {".pdf", ".docx", ".txt", ".md"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v"}

LECTURE_EXTS = DOC_EXTS | VIDEO_EXTS
MEDIA_EXTS = AUDIO_EXTS | VIDEO_EXTS
GUIDE_EXTS = DOC_EXTS | AUDIO_EXTS | VIDEO_EXTS

DOC_MIME_MAP = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
}

AUDIO_MIME_MAP = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
}

VIDEO_MIME_MAP = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".m4v": "video/x-m4v",
}

ALL_MIME_MAP = {**DOC_MIME_MAP, **AUDIO_MIME_MAP, **VIDEO_MIME_MAP}

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_TAG = f"{{{W_NS}}}"


def get_media_type(ext: str) -> str:
    ext = ext.lower()
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext == ".pdf":
        return "pdf"
    return "doc"


def get_mime_type(ext: str, kind: str = "") -> str:
    return ALL_MIME_MAP.get(ext.lower(), "application/octet-stream")


def _render_text_lines_html(raw_text: str) -> str:
    """Safely render plain text or lightweight markdown into clean HTML."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return '<p class="doc-empty">Không có nội dung văn bản trong tài liệu này.</p>'

    blocks = re.split(r"\n{2,}", normalized)
    html_parts: list[str] = []

    for block in blocks:
        lines = [line for line in block.split("\n") if line.strip() != ""]
        if not lines:
            continue

        # Check if block is a simple bullet list
        if all(re.match(r"^\s*[-*•]\s+", line) for line in lines):
            items = []
            for line in lines:
                content = re.sub(r"^\s*[-*•]\s+", "", line)
                items.append(f"<li>{html.escape(content)}</li>")
            html_parts.append(f'<ul class="doc-list">{"".join(items)}</ul>')
            continue

        paragraph_buf: list[str] = []

        def flush_paragraph() -> None:
            if paragraph_buf:
                html_parts.append(f"<p>{'<br>'.join(paragraph_buf)}</p>")
                paragraph_buf.clear()

        for line in lines:
            heading_match = re.match(r"^(#{1,4})\s+(.*)$", line)
            if heading_match:
                flush_paragraph()
                level = min(len(heading_match.group(1)) + 1, 4)
                title = html.escape(heading_match.group(2).strip())
                html_parts.append(f"<h{level}>{title}</h{level}>")
            elif re.match(r"^\s*[-*•]\s+", line):
                flush_paragraph()
                content = html.escape(re.sub(r"^\s*[-*•]\s+", "", line))
                html_parts.append(f'<ul class="doc-list"><li>{content}</li></ul>')
            else:
                paragraph_buf.append(html.escape(line))
        flush_paragraph()

    return "\n".join(html_parts)


def _extract_pdf(file_path: Path) -> tuple[str, str]:
    page_texts: list[str] = []
    page_htmls: list[str] = []

    with fitz.open(str(file_path)) as doc:
        for index, page in enumerate(doc, start=1):
            text = (page.get_text("text") or "").strip()
            if text:
                page_texts.append(f"--- Trang {index} ---\n{text}")
                body_html = _render_text_lines_html(text)
            else:
                body_html = (
                    '<p class="doc-empty">Trang này không chứa lớp văn bản '
                    '(có thể là ảnh chụp/scan). Hãy chuyển sang chế độ xem PDF gốc.</p>'
                )
            page_htmls.append(
                f'<section class="doc-page">'
                f'<h4 class="doc-page-label">Trang {index}</h4>'
                f"{body_html}"
                f"</section>"
            )

    if not page_htmls:
        return "", '<p class="doc-empty">File PDF không có trang nào.</p>'

    return "\n\n".join(page_texts), "\n".join(page_htmls)


def _run_is_enabled(rpr: ET.Element | None, tag_name: str) -> bool:
    if rpr is None:
        return False
    el = rpr.find(f"{W_TAG}{tag_name}")
    if el is None:
        return False
    val = el.attrib.get(f"{W_TAG}val")
    if val is None:
        return True
    return val.lower() not in {"0", "false", "off", "none"}


def _extract_docx_paragraph(p_el: ET.Element) -> tuple[str, str]:
    ppr = p_el.find(f"{W_TAG}pPr")
    style_val = ""
    if ppr is not None:
        pstyle = ppr.find(f"{W_TAG}pStyle")
        if pstyle is not None:
            style_val = (pstyle.attrib.get(f"{W_TAG}val") or "").lower()

    plain_parts: list[str] = []
    html_parts: list[str] = []

    def process_node(node: ET.Element) -> None:
        tag = node.tag
        if tag == f"{W_TAG}r":
            rpr = node.find(f"{W_TAG}rPr")
            bold = _run_is_enabled(rpr, "b")
            italic = _run_is_enabled(rpr, "i")
            run_text_parts: list[str] = []
            for child in node:
                if child.tag == f"{W_TAG}t" and child.text:
                    run_text_parts.append(child.text)
                elif child.tag == f"{W_TAG}tab":
                    run_text_parts.append("\t")
                elif child.tag in {f"{W_TAG}br", f"{W_TAG}cr"}:
                    run_text_parts.append("\n")
            if not run_text_parts:
                return
            raw = "".join(run_text_parts)
            plain_parts.append(raw)
            escaped = html.escape(raw).replace("\n", "<br>").replace("\t", "    ")
            if bold and italic:
                escaped = f"<strong><em>{escaped}</em></strong>"
            elif bold:
                escaped = f"<strong>{escaped}</strong>"
            elif italic:
                escaped = f"<em>{escaped}</em>"
            html_parts.append(escaped)
        elif tag == f"{W_TAG}hyperlink":
            for child in node:
                process_node(child)

    for child in p_el:
        process_node(child)

    plain = "".join(plain_parts).strip()
    inner_html = "".join(html_parts)
    if not plain:
        return "", ""

    if "heading1" in style_val or style_val == "title":
        return plain, f"<h2>{inner_html}</h2>"
    if "heading2" in style_val or style_val == "subtitle":
        return plain, f"<h3>{inner_html}</h3>"
    if "heading3" in style_val or "heading4" in style_val:
        return plain, f"<h4>{inner_html}</h4>"
    return plain, f"<p>{inner_html}</p>"


def _extract_docx_table(tbl_el: ET.Element) -> tuple[str, str]:
    plain_rows: list[str] = []
    html_rows: list[str] = []
    for row_idx, tr in enumerate(tbl_el.findall(f"{W_TAG}tr")):
        cell_plains: list[str] = []
        cell_htmls: list[str] = []
        for tc in tr.findall(f"{W_TAG}tc"):
            p_texts: list[str] = []
            p_htmls: list[str] = []
            for p_el in tc.findall(f"{W_TAG}p"):
                pt, ph = _extract_docx_paragraph(p_el)
                if pt:
                    p_texts.append(pt)
                if ph:
                    # Strip outer <p> inside compact table cells
                    p_htmls.append(ph)
            cell_plains.append(" ".join(p_texts))
            tag = "th" if row_idx == 0 else "td"
            cell_htmls.append(f"<{tag}>{''.join(p_htmls) or '&nbsp;'}</{tag}>")
        if cell_plains:
            plain_rows.append(" | ".join(cell_plains))
            html_rows.append(f"<tr>{''.join(cell_htmls)}</tr>")

    if not html_rows:
        return "", ""
    return "\n".join(plain_rows), f'<div class="doc-table-wrap"><table class="doc-table">{"".join(html_rows)}</table></div>'


def _extract_docx(file_path: Path) -> tuple[str, str]:
    with zipfile.ZipFile(str(file_path), "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("Missing word/document.xml in DOCX archive")
        xml_bytes = zf.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    body = root.find(f"{W_TAG}body")
    if body is None:
        return "", '<p class="doc-empty">Không tìm thấy nội dung trong file DOCX.</p>'

    plain_blocks: list[str] = []
    html_blocks: list[str] = []

    for child in body:
        if child.tag == f"{W_TAG}p":
            pt, ph = _extract_docx_paragraph(child)
            if pt:
                plain_blocks.append(pt)
                html_blocks.append(ph)
        elif child.tag == f"{W_TAG}tbl":
            tt, th = _extract_docx_table(child)
            if tt:
                plain_blocks.append(tt)
                html_blocks.append(th)

    if not html_blocks:
        return "", '<p class="doc-empty">File Word không có nội dung văn bản.</p>'

    return "\n\n".join(plain_blocks), "\n".join(html_blocks)


def _extract_text(file_path: Path) -> tuple[str, str]:
    raw_bytes = file_path.read_bytes()
    text = ""
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    return text.strip(), _render_text_lines_html(text)


def extract_document_content(file_path: Path, ext: str) -> tuple[str, str]:
    """Extract (plain_text, safe_escaped_html) from a document file."""
    ext = ext.lower()
    try:
        if ext == ".pdf":
            return _extract_pdf(file_path)
        if ext == ".docx":
            return _extract_docx(file_path)
        if ext in {".txt", ".md"}:
            return _extract_text(file_path)
        return "", '<p class="doc-empty">Định dạng tài liệu không hỗ trợ xem trước trực tiếp.</p>'
    except Exception:
        return (
            "",
            '<p class="doc-empty">Không thể trích xuất nội dung văn bản tự động từ file này. '
            "Bạn vẫn có thể xem bản gốc (nếu là PDF) hoặc tải file về máy.</p>",
        )
