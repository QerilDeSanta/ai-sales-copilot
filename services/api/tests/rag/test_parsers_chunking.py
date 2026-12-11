"""Parser + heading-aware chunking tests (MD / TXT / DOCX / PDF)."""
from pathlib import Path

import pytest

from app.rag.chunking import chunk_blocks, chunk_file, kb_categories_from_text
from app.rag.parsers import parse_docx, parse_file, parse_markdown, parse_pdf

pytestmark = pytest.mark.asyncio


def _md_file(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "doc.md"
    p.write_text(text, encoding="utf-8")
    return p


def _minimal_pdf_bytes() -> bytes:
    """Hand-assembled one-page PDF with a 28pt heading and 12pt body lines."""
    header = b"%PDF-1.4\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        None,  # content stream, filled below
    ]
    content = (
        b"BT /F1 28 Tf 72 720 Td (CloudFlow Pricing Guide) Tj ET\n"
        b"BT /F2 12 Tf 72 680 Td (The Starter plan costs 4000 rubles per month.) Tj ET\n"
        b"BT /F2 12 Tf 72 660 Td (The Team plan costs 12000 rubles per month.) Tj ET\n"
    )
    objects[5] = b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream"

    out = bytearray(header)
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects)+1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode()
    )
    return bytes(out)


def test_markdown_headings_and_breadcrumbs(tmp_path: Path):
    f = _md_file(
        tmp_path,
        "# Top\nintro text\n## Sub\nsub body\n### Deep\ndeep body\n## Sub2\nmore body\n",
    )
    blocks = parse_markdown(f)
    assert blocks == [
        ("Top", "intro text"),
        ("Top > Sub", "sub body"),
        ("Top > Sub > Deep", "deep body"),
        ("Top > Sub2", "more body"),
    ]


def test_categories_declaration():
    assert kb_categories_from_text("<!-- kb_categories: pricing, products -->\nrest") == ["pricing", "products"]
    assert kb_categories_from_text("no declaration") == []


def test_txt_single_block(tmp_path: Path):
    f = tmp_path / "note.txt"
    f.write_text("plain text", encoding="utf-8")
    assert parse_file(f) == [("", "plain text")]


def test_docx_headings(tmp_path: Path):
    import docx

    doc = docx.Document()
    doc.add_heading("Прайс", level=1)
    doc.add_paragraph("Starter: 4000 руб/мес.")
    doc.add_heading("Скидки", level=2)
    doc.add_paragraph("Годовая оплата: минус 15%.")
    f = tmp_path / "prices.docx"
    doc.save(str(f))

    blocks = parse_docx(f)
    assert blocks[0][0] == "Прайс"
    assert "4000" in blocks[0][1]
    assert blocks[1][0] == "Прайс > Скидки"


def test_pdf_font_size_headings(tmp_path: Path):
    f = tmp_path / "guide.pdf"
    f.write_bytes(_minimal_pdf_bytes())
    blocks = parse_pdf(f)
    assert blocks, "PDF should produce at least one block"
    headings = [b[0] for b in blocks]
    assert "CloudFlow Pricing Guide" in headings[0]
    body = "\n".join(b[1] for b in blocks)
    assert "4000" in body and "12000" in body


def test_chunking_stable_ids_and_categories(tmp_path: Path):
    f = _md_file(
        tmp_path,
        "<!-- kb_categories: pricing -->\n# Pricing\n" + "body text line.\n" * 40,
    )
    chunks = chunk_file(f, target_chars=200, overlap_chars=30, kb_revision="v1")
    assert all(c["categories"] == ["pricing"] for c in chunks)
    assert all(c["heading"] == "Pricing" for c in chunks), "comment line must not create headless chunks"
    ids1 = [c["chunk_id"] for c in chunks]
    chunks2 = chunk_file(f, target_chars=200, overlap_chars=30, kb_revision="v1")
    assert ids1 == [c["chunk_id"] for c in chunks2], "chunk ids must be deterministic"
    long_input = "body text line.\n" * 40
    assert len(long_input) > 200, "test premise"
    assert len(chunks) >= 2, "overlong block must be split into several chunks"


def test_chunk_blocks_counts_and_sequence():
    blocks = [("H", "abc " * 300), ("H2", "short text")]
    out = chunk_blocks(blocks, source="x.md", target_chars=300, overlap_chars=50, kb_revision="v1")
    assert [c["chunk_index"] for c in out] == list(range(len(out)))
    assert len(out) > 1  # first block split into several
