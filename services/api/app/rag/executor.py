"""Single shared CPU executor for blocking RAG work (embedding, Qdrant IO).

max_workers=2 by design (task requirement): bounds CPU contention with the
asyncio event loop and the hint LLM path.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any, Callable, TypeVar

T = TypeVar("T")

_executor: ThreadPoolExecutor | None = None


def get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(
            max_workers=2,
            thread_name_prefix="rag-cpu",
        )
    return _executor


async def run_cpu(fn: Callable[[], T], *args: Any, **kwargs: Any) -> T:
    """Run a blocking callable on the shared RAG executor."""
    loop = asyncio.get_running_loop()
    if kwargs:
        call = partial(fn, *args, **kwargs)
    else:
        call = fn if not args else partial(fn, *args)
    return await loop.run_in_executor(get_executor(), call)
