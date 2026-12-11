"""CRM endpoints: clients, notes, call history, stats, scripts, prep brief.

Everything is local-first (SQLite via app.store). The prep brief additionally
uses the RAG knowledge base when available and degrades gracefully otherwise.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.store import db as store
from app.engines.scripts import list_scripts, get_script

router = APIRouter()


# -- schemas --

class ClientIn(BaseModel):
    name: str
    company: str = ""
    role: str = ""
    phone: str = ""
    email: str = ""
    notes: str = ""


class ClientPatch(BaseModel):
    name: Optional[str] = None
    company: Optional[str] = None
    role: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    notes: Optional[str] = None


class NoteIn(BaseModel):
    title: str
    body: str = ""
    client_id: Optional[str] = None


class NotePatch(BaseModel):
    title: Optional[str] = None
    body: Optional[str] = None
    client_id: Optional[str] = None


class PrepRequest(BaseModel):
    client_id: Optional[str] = None
    query: str = ""
    categories: Optional[list[str]] = None


# -- clients --

@router.get("/clients")
async def get_clients(search: str = "") -> dict:
    return {"clients": store.list_clients(search)}


@router.post("/clients")
async def post_client(body: ClientIn) -> dict:
    return store.create_client(body.model_dump())


@router.patch("/clients/{cid}")
async def patch_client(cid: str, body: ClientPatch) -> dict:
    updated = store.update_client(cid, body.model_dump(exclude_none=True))
    if updated is None:
        raise HTTPException(status_code=404, detail="client not found")
    return updated


@router.delete("/clients/{cid}")
async def delete_client(cid: str) -> dict:
    return {"ok": store.delete_client(cid)}


# -- notes --

@router.get("/notes")
async def get_notes(client_id: Optional[str] = None) -> dict:
    return {"notes": store.list_notes(client_id)}


@router.post("/notes")
async def post_note(body: NoteIn) -> dict:
    return store.create_note(body.model_dump())


@router.patch("/notes/{nid}")
async def patch_note(nid: str, body: NotePatch) -> dict:
    updated = store.update_note(nid, body.model_dump(exclude_none=False))
    if updated is None:
        raise HTTPException(status_code=404, detail="note not found")
    return updated


@router.delete("/notes/{nid}")
async def delete_note(nid: str) -> dict:
    return {"ok": store.delete_note(nid)}


# -- calls --

@router.get("/calls")
async def get_calls(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    client_id: Optional[str] = None,
) -> dict:
    return {"calls": store.list_calls(limit, offset, client_id)}


@router.get("/calls/{cid}")
async def get_call_detail(cid: str) -> dict:
    call = store.get_call(cid)
    if call is None:
        raise HTTPException(status_code=404, detail="call not found")
    return call


@router.delete("/calls/{cid}")
async def delete_call(cid: str) -> dict:
    return {"ok": store.delete_call(cid)}


@router.get("/calls-stats")
async def get_call_stats() -> dict:
    return store.call_stats()


# -- scripts --

@router.get("/scripts")
async def get_scripts() -> dict:
    return {"scripts": list_scripts()}


@router.get("/scripts/{script_id}")
async def get_script_detail(script_id: str) -> dict:
    script = get_script(script_id)
    return {
        "script_id": script.script_id,
        "name": script.name,
        "version": script.version,
        "entry_node": script.entry_node,
        "nodes": [n.model_dump() for n in script.nodes.values()],
    }


# -- prep brief (RAG) --

@router.post("/prep-brief")
async def prep_brief(body: PrepRequest) -> dict:
    """Build a pre-call brief: client context + knowledge snippets + advice."""
    client = None
    query_parts: list[str] = []
    if body.client_id:
        for c in store.list_clients():
            if c["id"] == body.client_id:
                client = c
                break
    if body.query:
        query_parts.append(body.query)
    if client:
        query_parts.extend(filter(None, [client.get("company"), client.get("role"), client.get("notes")]))

    query = " ".join(query_parts).strip()
    categories = body.categories or ["discovery", "objections", "pricing", "playbook", "faq"]

    knowledge: list[dict] = []
    rag_available = False
    try:
        from app.rag import get_rag_service
        rag = get_rag_service()
        rag_available = rag.enabled
        if rag.enabled and query:
            chunks = await rag.retrieve(query, categories, get_script("default").version)
            knowledge = [
                {"text": c.get("text", ""), "source": c.get("source", ""),
                 "score": round(float(c.get("score", 0)), 3)}
                for c in chunks
            ]
    except Exception as exc:
        print(f"[prep] rag unavailable: {exc!r}")

    talking_points: list[str] = []
    if client and client.get("notes"):
        talking_points.append(f"Учесть из заметок: {client['notes'][:160]}")
    talking_points.append("Начните с открытого вопроса о текущем процессе продаж.")
    talking_points.append("Выясните главную боль и её стоимость для клиента.")
    if client and client.get("company"):
        talking_points.append(f"Уточните контекст компании «{client['company']}» и размер команды.")

    return {
        "client": client,
        "query": query,
        "rag_available": rag_available,
        "knowledge": knowledge,
        "talking_points": talking_points,
        "recommended_script": "default",
    }
