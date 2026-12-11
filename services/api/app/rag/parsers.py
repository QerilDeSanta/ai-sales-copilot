"""Document parsers: PDF / DOCX / TXT / MD -> (heading_path, text) blocks.

All parsers return list of blocks; each block is (heading_path, text) where
heading_path is a "H1 > H2 > H3" style breadcrumb used later for
heading-aware chunking and payload metadata.

PDF headings: detected via font size from pypdf's visitor API (size clearly
larger than the document median body size -> heading).
DOCX headings: paragraphs with style names Heading1..Heading9 / Title.
MD headings: '#', '##', ... markers.
TXT: no structure -- one block with empty heading path.
"""

from __future__ import annotations

import re
from pathlib import Path

Block = tuple[str, str]  # (heading_path, text)

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
isolated_comment = re.compile(r"^\s*<!--.*?-->\s*$")

def _keep_line(line: str) -> bool:
    """Standalone HTML comments (e.g. kb_categories declarations) are metadata, not content."""
    return not isolated_comment.match(line)


def parse_file(path: Path) -> list[Block]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return parse_pdf(path)
    if suffix == ".docx":
        return parse_docx(path)
    if suffix in (".md", ".markdown"):
        return parse_markdown(path)
    if suffix in (".txt",):
        return parse_txt(path)
    raise ValueError(f"Unsupported file type: {path.name}")


def parse_txt(path: Path) -> list[Block]:
    lines = [ln for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()
             if _keep_line(ln)]
    text = "\n".join(lines).strip()
    return [("", text)] if text else []


def parse_markdown(path: Path) -> list[Block]:
    blocks: list[Block] = []
    heading_parts: list[tuple[int, str]] = []
    buf: list[str] = []

    def flush() -> None:
        text = "\n".join(buf).strip()
        if text:
            blocks.append((" > ".join(t for _, t in heading_parts), text))
        buf.clear()

    for line in (path.read_text(encoding="utf-8", errors="replace")).splitlines():
        if not _keep_line(line):
            continue
        m = _MD_HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            # pop deeper or equal levels
            while heading_parts and heading_parts[-1][0] >= level:
                heading_parts.pop()
            heading_parts.append((level, m.group(2)))
        else:
            buf.append(line)
    flush()
    return blocks


def parse_docx(path: Path) -> list[Block]:
    import docx  # python-docx

    doc = docx.Document(str(path))
    blocks: list[Block] = []
    heading_parts: list[tuple[int, str]] = []
    buf: list[str] = []

    def flush() -> None:
        text = "\n".join(buf).strip()
        if text:
            blocks.append((" > ".join(t for _, t in heading_parts), text))
        buf.clear()

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (para.style.name or "").lower() if para.style is not None else ""
        level = None
        if style == "title":
            level = 1
        else:
            m = re.match(r"^heading\s*(\d)$", style.lower())
            if m:
                level = int(m.group(1))
        if level:
            flush()
            while heading_parts and heading_parts[-1][0] >= level:
                heading_parts.pop()
            heading_parts.append((level, text))
        else:
            buf.append(text)
    flush()
    return blocks


def parse_pdf(path: Path) -> list[Block]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))

    # Pass 1: collect font sizes to find the body size (median)
    page_parts: list[tuple[int, list[tuple[float | None, str]]]] = []
    for page_no, page in enumerate(reader.pages):
        parts: list[tuple[float | None, str]] = []

        def visitor(text, cm, tm, font_dict, font_size, _parts=parts):
            if text and text.strip():
                _parts.append((font_size, text))

        page.extract_text(visitor_text=visitor)
        page_parts.append((page_no, parts))

    sizes = sorted(s for _, parts in page_parts for s, _ in parts if s)
    body_size = sizes[len(sizes) // 2] if sizes else None

    # Pass 2: walk lines, group into current-heading sections
    blocks: list[Block] = []
    heading_parts: list[tuple[int, str]] = []
    buf: list[str] = []
    first_heading_seen = False

    def flush() -> None:
        text = "\n".join(buf).strip()
        if text:
            blocks.append((" > ".join(t for _, t in heading_parts), text))
        buf.clear()

    for _page_no, parts in page_parts:
        for size, text in parts:
            text = text.strip()
            if not text:
                continue
            is_heading = (
                size is not None
                and body_size is not None
                and size > body_size * 1.15
                and len(text) < 120
            )
            if is_heading:
                flush()
                level = 1 if not first_heading_seen else 2
                first_heading_seen = True
                while heading_parts and heading_parts[-1][0] >= level:
                    heading_parts.pop()
                heading_parts.append((level, text))
            else:
                buf.append(text)
    flush()
    return blocks
