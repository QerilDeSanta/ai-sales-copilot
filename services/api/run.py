"""Standalone entrypoint for IDE debugging (Visual Studio / VS Code).

Runs uvicorn programmatically so the debugger attaches to the API process.
Note: --reload is intentionally OFF here; the reloader spawns a child process
that IDE debuggers cannot attach to. Use `uvicorn app.main:app --reload`
in a terminal when you want hot reload instead of debugging.
"""

from __future__ import annotations

import uvicorn

from app.core.config import settings

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.api_port,
        reload=False,
    )
