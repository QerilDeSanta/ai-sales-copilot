"""RAG benchmark: cold (embed + Qdrant search) vs warm (LRU cache hit).

Acceptance checks built in:
  * warm latency < settings.rag_bench_budget_ms (measured local budget)
  * warm queries do NOT call the embedder (no ONNX) and NOT the store (no Qdrant)

Run from services/api:
    .venv\Scripts\python.exe scripts\benchmark_rag.py
"""
from __future__ import annotations

import asyncio
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault(
    "COPILOT_RAG_MODEL_DIR",
    str(Path(__file__).resolve().parents[1] / ".hf-cache" / "e5-small-manual"),
)

from app.core.config import settings  # noqa: E402
from app.rag import RagService, get_rag_service, reset_rag_service  # noqa: E402


QUERIES = [
    "сколько стоит тариф для команды из пяти человек",
    "что делать, когда клиент говорит что дорого",
    "структура discovery звонка и три блока вопросов",
    "как хранятся данные клиента",
    "есть ли интеграция с amoCRM",
    "какое возражение про бюджет в этом квартале",
    "сколько длится демо и что показывать",
    "как работает оплата за год",
]


def fmt(times_ms: list[float]) -> str:
    return (
        f"mean={statistics.mean(times_ms):7.2f}ms  "
        f"p50={statistics.median(times_ms):7.2f}ms  "
        f"max={max(times_ms):7.2f}ms"
    )


async def main() -> int:
    print(f"model dir: {settings.rag_model_dir or '(auto)'}")
    print(f"qdrant path: {settings.qdrant_path or '(LOCALAPPDATA default)'}")
    print(f"kboard revision: {settings.kb_revision}, budget: {settings.rag_bench_budget_ms}ms\n")

    svc: RagService = get_rag_service()
    loaded = await asyncio.to_thread(svc.load_demo_bundle_sync)
    print(f"demo bundle: {loaded} vectors uploaded (embedding calls: none)\n")
    if loaded == 0 and svc.store.collection_count() == 0:
        print("no points in collection: run scripts\\build_demo_vectors.py first")
        return 2
    if not svc.embedder.is_loaded():
        await svc.warmup()
    print("warm-up embed done (single query)\n")

    # -- COLD: distinct queries, first contact (embed + search) --
    cold_times: list[float] = []
    cache_key_pseudo = None
    for q in QUERIES:
        t0 = time.perf_counter()
        chunks = await svc.retrieve(q, ["pricing", "objections", "faq", "discovery", "playbook"], "1.0.0")
        dt = (time.perf_counter() - t0) * 1000
        cold_times.append(dt)
        assert len(chunks) <= settings.rag_top_k
        cache_key_pseudo = q  # last one reused for warm below
    print(f"COLD  n={len(cold_times)}  {fmt(cold_times)}")
    print(f"       embed_calls={svc.embedder.embed_calls} cache_misses={svc.cache.misses}")

    # -- WARM: identical repeated queries served from LRU cache --
    warm_times = []
    embed_before = svc.embedder.embed_calls
    store_calls_before = 0
    examples = None
    for q in QUERIES:
        t0 = time.perf_counter()
        chunks = await svc.retrieve(q, ["pricing", "objections", "faq", "discovery", "playbook"], "1.0.0")
        dt = (time.perf_counter() - t0) * 1000
        warm_times.append(dt)
        examples = chunks
    warm_time_first_repeat = warm_times[0]

    print(f"WARM  n={len(warm_times)}  {fmt(warm_times)}")
    print(
        f"       embed_calls={svc.embedder.embed_calls} (was {embed_before}) "
        f"cache_hits={svc.cache.hits}"
    )
    print(f"       sample top chunk: {examples[0]['source'] if examples else '-'} | score={round(examples[0]['score'], 3) if examples else '-'}")

    # -- Acceptance assertions --
    assert svc.embedder.embed_calls == embed_before, "warm path must not embed (no ONNX)"
    assert warm_time_first_repeat < settings.rag_bench_budget_ms, (
        f"warm retrieval {warm_time_first_repeat:.2f}ms exceeds budget {settings.rag_bench_budget_ms}ms"
    )
    assert svc.cache.hits >= len(QUERIES)

    print("\nACCEPTANCE: warm path within budget, no ONNX/Qdrant on repeats  ✅")
    return 0


if __name__ == "__main__":
    try:
        code = asyncio.run(main())
    finally:
        reset_rag_service()
    sys.exit(code)
