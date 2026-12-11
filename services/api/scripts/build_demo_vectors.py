"""Build-time demo script: precompute embeddings for demo/kb into
demo/prebuilt/demo_vectors.npz + demo_payload.jsonl.

The USER's first run never calls this: startup only uploads the stored
vectors into Qdrant (services.api.app.rag.service.load_demo_bundle_sync).

Run from services/api:
    .venv\Scripts\python.exe scripts\build_demo_vectors.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Model weights live outside the repo; keep the HF cache near the project.
os.environ.setdefault("HF_HOME", str(Path(__file__).resolve().parents[1] / ".hf-cache"))
# Mirrored HF endpoint default ON for slow links (overridable).
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

# If a locally downloaded model copy exists, use it (no network, no auto-download).
_local_model = Path(__file__).resolve().parents[1] / ".hf-cache" / "e5-small-manual"
if _local_model.exists() and (_local_model / "onnx" / "model.onnx").exists():
    os.environ.setdefault("COPILOT_RAG_MODEL_DIR", str(_local_model))

import numpy as np  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.rag.chunking import chunk_file  # noqa: E402
from app.rag.embedder import Embedder  # noqa: E402

KB_DIR = Path(__file__).resolve().parents[1] / "demo" / "kb"
OUT_DIR = Path(__file__).resolve().parents[1] / "demo" / "prebuilt"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    chunks: list[dict] = []
    files = sorted(p for p in KB_DIR.rglob("*") if p.suffix.lower() in {".md", ".txt", ".pdf", ".docx"})
    if not files:
        raise SystemExit(f"no KB files under {KB_DIR}")
    for path in files:
        chunks.extend(chunk_file(
            path,
            target_chars=settings.rag_chunk_target_chars,
            overlap_chars=settings.rag_chunk_overlap_chars,
            kb_revision=settings.kb_revision,
        ))
    print(f"chunked {len(files)} files -> {len(chunks)} chunks")

    embedder = Embedder()
    vectors = embedder.embed_passages([c["text"] for c in chunks])
    arr = np.asarray(vectors, dtype=np.float32)
    assert arr.shape[0] == len(chunks) and arr.shape[1] == settings.fastembed_dim, arr.shape

    np.savez_compressed(OUT_DIR / "demo_vectors.npz", vectors=arr)
    with (OUT_DIR / "demo_payload.jsonl").open("w", encoding="utf-8") as fh:
        for c in chunks:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")

    print(f"backend: {embedder.backend}")
    print(f"saved {arr.shape} -> {OUT_DIR / 'demo_vectors.npz'}")
    print(f"saved {len(chunks)} payloads -> {OUT_DIR / 'demo_payload.jsonl'}")


if __name__ == "__main__":
    main()
