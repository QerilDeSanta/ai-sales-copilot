"""Heading-aware chunking: blocks are split under their heading breadcrumbs.

Produces dict chunks:
    {
      "chunk_id": stable uuid5 id,
      "text": chunk text,
      "source": file name,
      "heading": breadcrumb,
      "chunk_index": int,
      "content_hash": sha256 of text,
      "categories": [..],      # inherited from the document's front declaration
    }

Documents declare categories in their first line as
    <!-- kb_categories: pricing, objections -->
(Markdown). Foroun TXT/DOCX/PDF the caller passes categories explicitly.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path

from app.rag.parsers import Block, parse_file

_CATEGORIES_RE = re.compile(r"^<!--\s*kb_categories:\s*([^>]+?)\s*-->\s*$", re.M)


def kb_categories_from_text(text: str) -> list[str]:
    m = _CATEGORIES_RE.search(text)
    if not m:
        return []
    return [c.strip() for c in m.group(1).split(",") if c.strip()]


def _split_long_text(text: str, target: int, overlap: int) -> list[str]:
    if len(text) <= target:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + target, len(text))
        if end < len(text):
            # extend to the last paragraph/word boundary inside the window
            window = text[start:end]
            cut = max(window.rfind("\n\n"), window.rfind(". "), window.rfind("\n"))
            if cut > target // 2:
                end = start + cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


def chunk_blocks(
    blocks: list[Block],
    *,
    source: str,
    categories: list[str] | None = None,
    target_chars: int = 900,
    overlap_chars: int = 150,
    kb_revision: str = "v1",
) -> list[dict]:
    """Chunk per heading block, sliding-window for overlong blocks."""
    out: list[dict] = []
    idx = 0
    for heading_path, text in blocks:
        pieces = _split_long_text(text, target_chars, overlap_chars)
        for piece in pieces:
            full_text = (f"{heading_path}\n" if heading_path else "") + piece
            content_hash = hashlib.sha256(full_text.encode("utf-8")).hexdigest()
            chunk_id = str(uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"kb:{kb_revision}:{source}:{heading_path}:{idx}",
            ))
            out.append({
                "chunk_id": chunk_id,
                "text": full_text,
                "source": source,
                "heading": heading_path,
                "chunk_index": idx,
                "content_hash": content_hash,
                "categories": list(categories or []),
            })
            idx += 1
    return out


def chunk_file(path: Path, *, target_chars: int = 900, overlap_chars: int = 150,
               kb_revision: str = "v1", categories_override: list[str] | None = None) -> list[dict]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    categories = categories_override or kb_categories_from_text(raw)
    blocks = parse_file(path)
    return chunk_blocks(
        blocks,
        source=path.name,
        categories=categories,
        target_chars=target_chars,
        overlap_chars=overlap_chars,
        kb_revision=kb_revision,
    )
