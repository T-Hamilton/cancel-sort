"""FastAPI server for the /lab portal. Runs on the pod (next to data + vLLM),
port 8001. Exposes the tool registry, the discovery-dashboard data, the chunk
pipeline, and the chat agent. No token streaming — chat + pipeline emit discrete
STEP events (over WS / via a polled job status).

  DATA_ROOT=/workspace/cancel-sort-data LLM_BASE_URL=http://localhost:8000/v1 \
  uvicorn server:app --host 0.0.0.0 --port 8001
"""
from __future__ import annotations
import asyncio, threading, csv, io
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

import tools  # noqa: F401  registers all tools
import registry
from agent import run_agent
from pipeline import run_chunk

app = FastAPI(title="Cancel-Sort API")
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://(localhost(:\d+)?|(.*\.)?geohamilton\.com)",
    allow_methods=["*"], allow_headers=["*"], allow_credentials=False,
)


@app.get("/health")
def health():
    return {"ok": True, "tools": len(registry.names())}


# ── tool palette ──────────────────────────────────────────────────────────────
@app.get("/tools")
def tools_list():
    return {"tools": registry.cards()}

class ToolRun(BaseModel):
    name: str
    args: dict = {}

@app.post("/tools/run")
def tool_run(body: ToolRun):
    return {"name": body.name, "result": registry.call(body.name, body.args)}


# ── corpus / chunks ───────────────────────────────────────────────────────────
@app.get("/corpus")
def corpus():
    return registry.call("list_documents", {})

@app.get("/corpus/{chunk_id}")
def corpus_chunk(chunk_id: int):
    return registry.call("list_documents", {"chunk": chunk_id})


# ── discovery dashboard (reads the store; no LLM) ─────────────────────────────
@app.get("/dashboard/stats")
def d_stats():
    return registry.call("stats", {})

@app.get("/dashboard/aggregate")
def d_aggregate(dimension: str):
    return registry.call("aggregate", {"dimension": dimension})

@app.get("/dashboard/crosstab")
def d_crosstab(row_dim: str, col_dim: str):
    return registry.call("crosstab", {"row_dim": row_dim, "col_dim": col_dim})

@app.get("/dashboard/findings")
def d_findings(search: str | None = None, limit: int = 100):
    return registry.call("query_findings", {"search": search, "limit": limit})

@app.get("/dashboard/themes")
def d_themes():
    return registry.call("discover_themes", {})


# ── chunk pipeline (LLM extraction; background job + polled status) ────────────
_JOB = {"running": False, "chunk": None, "i": 0, "total": 0,
        "saved": 0, "skipped": 0, "last": None}

def _run_job(chunk_id: int, limit: int | None):
    def emit(ev):
        _JOB["i"] = ev.get("i", _JOB["i"])
        _JOB["saved"] = ev.get("saved", _JOB["saved"])
        _JOB["skipped"] = ev.get("skipped", _JOB["skipped"])
        _JOB["last"] = {k: ev.get(k) for k in ("doc_id", "primary_reason", "confidence", "needs_review", "status")}
    try:
        _JOB.update(run_chunk(chunk_id, limit, emit=emit))
    finally:
        _JOB["running"] = False

class ChunkReq(BaseModel):
    chunk: int
    limit: int | None = None

@app.post("/pipeline/run-chunk")
def pipeline_run(body: ChunkReq):
    if _JOB["running"]:
        return {"error": "a chunk is already running", "job": _JOB}
    docs = registry.call("list_documents", {"chunk": body.chunk}).get("docs", [])
    total = min(len(docs), body.limit) if body.limit else len(docs)
    _JOB.update({"running": True, "chunk": body.chunk, "i": 0, "total": total,
                 "saved": 0, "skipped": 0, "last": None})
    threading.Thread(target=_run_job, args=(body.chunk, body.limit), daemon=True).start()
    return {"started": True, "chunk": body.chunk, "total": total}

@app.get("/pipeline/status")
def pipeline_status():
    return _JOB


# ── full-corpus run (every chunk, sequentially) ───────────────────────────────
_ALL = {"running": False, "chunk": None, "chunks_total": 0, "processed": 0,
        "saved": 0, "total": 0, "last": None}

def _run_all_job():
    idx = registry.call("list_documents", {})
    n = idx.get("num_chunks", 0)
    _ALL.update({"running": True, "chunks_total": n, "total": idx.get("total_docs", 0),
                 "processed": 0, "saved": 0, "chunk": 0, "last": None})

    def emit(ev):
        if ev.get("type") == "doc":
            _ALL["processed"] += 1
            if "primary_reason" in ev:
                _ALL["saved"] += 1
            _ALL["last"] = {"doc_id": ev.get("doc_id"), "primary_reason": ev.get("primary_reason")}

    try:
        for c in range(n):
            _ALL["chunk"] = c
            run_chunk(c, emit=emit)
    finally:
        _ALL["running"] = False

@app.post("/pipeline/run-all")
def pipeline_run_all():
    if _ALL["running"] or _JOB["running"]:
        return {"error": "a pipeline job is already running"}
    threading.Thread(target=_run_all_job, daemon=True).start()
    return {"started": True}

@app.get("/pipeline/run-all/status")
def pipeline_run_all_status():
    return _ALL


# ── CSV export — one row per document, duplicates included ─────────────────────
@app.get("/export/findings.csv")
def export_findings_csv(reasons_only: bool = False):
    rows = registry.call("query_findings", {"limit": 100000}).get("rows", [])
    if reasons_only:
        rows = [r for r in rows if r.get("primary_reason") not in (None, "NONE")]
    cols = ["document_id", "source_type", "primary_reason", "secondary_reasons",
            "reason_verbatim", "account_id", "sentiment", "confidence",
            "needs_review", "created_at"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=cancel_reasons.csv"})


# ── chat agent over WebSocket (step events, NOT token streaming) ──────────────
@app.websocket("/ws/chat")
async def ws_chat(ws: WebSocket):
    await ws.accept()
    loop = asyncio.get_event_loop()
    try:
        while True:
            msg = await ws.receive_text()
            q: asyncio.Queue = asyncio.Queue()

            def emit(ev):
                loop.call_soon_threadsafe(q.put_nowait, ev)

            def work():
                try:
                    run_agent(msg, emit=emit)
                finally:
                    loop.call_soon_threadsafe(q.put_nowait, {"type": "_done"})

            threading.Thread(target=work, daemon=True).start()
            while True:
                ev = await q.get()
                if ev.get("type") == "_done":
                    break
                await ws.send_json(ev)
            await ws.send_json({"type": "turn_end"})
    except WebSocketDisconnect:
        pass
