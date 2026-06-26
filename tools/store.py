"""Findings store + exploration layer.

This is the data engine behind the discovery dashboard. It does NOT just count
the predefined taxonomy — it exposes the raw, the ambiguous, and the unsorted so
a human can spot sorting ideas the taxonomy never anticipated. Every function is
registered as a tool (the chatbot can call it) and importable directly (the REST
dashboard calls it)."""
from __future__ import annotations
import os
import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone

from registry import tool
from config import settings

# Columns the UI may safely group/pivot/filter on (whitelist → no SQL injection
# even though group_by/dimension can come from the LLM or a query string).
FACET_COLUMNS = {
    "source_type", "doc_type", "cancellation_status", "primary_reason",
    "sentiment", "needs_review", "is_cancellation_related",
}


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(settings.db_path)
    c.row_factory = sqlite3.Row
    return c


def init_db() -> None:
    os.makedirs(os.path.dirname(os.path.abspath(settings.db_path)), exist_ok=True)
    with _conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS findings (
                document_id          TEXT PRIMARY KEY,
                source_type          TEXT,
                doc_type             TEXT,
                is_cancellation_related INTEGER,
                cancellation_status  TEXT,
                primary_reason       TEXT,
                secondary_reasons    TEXT,      -- json array
                reason_verbatim      TEXT,
                account_id           TEXT,
                sentiment            TEXT,
                confidence           REAL,
                needs_review         INTEGER,
                source_path          TEXT,
                text_excerpt         TEXT,
                created_at           TEXT
            )
        """)


def _where(filters: dict | None) -> tuple[str, list]:
    """Build a parameterized WHERE clause from a {column: value} dict."""
    if not filters:
        return "", []
    clauses, params = [], []
    for col, val in filters.items():
        if col not in FACET_COLUMNS and col != "account_id":
            continue
        clauses.append(f"{col} = ?")
        params.append(int(val) if isinstance(val, bool) else val)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


# ── write ────────────────────────────────────────────────────────────────────
@tool(
    name="save_finding",
    category="store",
    description="Persist one extraction record (merged with its source metadata) to the findings store. Upserts by document_id.",
    parameters={
        "type": "object",
        "properties": {
            "finding": {
                "type": "object",
                "description": "An ExtractionRecord plus document_id, source_type, doc_type, source_path, text_excerpt.",
            }
        },
        "required": ["finding"],
    },
)
def save_finding(finding: dict) -> dict:
    init_db()
    row = {
        "document_id": finding.get("document_id"),
        "source_type": finding.get("source_type"),
        "doc_type": finding.get("doc_type"),
        "is_cancellation_related": int(bool(finding.get("is_cancellation_related"))),
        "cancellation_status": finding.get("cancellation_status"),
        "primary_reason": finding.get("primary_reason"),
        "secondary_reasons": json.dumps(finding.get("secondary_reasons", [])),
        "reason_verbatim": finding.get("reason_verbatim", ""),
        "account_id": finding.get("account_id"),
        "sentiment": finding.get("sentiment"),
        "confidence": finding.get("confidence"),
        "needs_review": int(bool(finding.get("needs_review"))),
        "source_path": finding.get("source_path"),
        "text_excerpt": (finding.get("text_excerpt") or "")[:500],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    cols = ", ".join(row)
    ph = ", ".join("?" for _ in row)
    with _conn() as c:
        c.execute(f"INSERT OR REPLACE INTO findings ({cols}) VALUES ({ph})", list(row.values()))
    return {"saved": row["document_id"]}


@tool(
    name="flag_for_review",
    category="store",
    description="Mark a finding as needing human review with a short reason.",
    parameters={
        "type": "object",
        "properties": {
            "document_id": {"type": "string"},
            "why": {"type": "string"},
        },
        "required": ["document_id", "why"],
    },
)
def flag_for_review(document_id: str, why: str) -> dict:
    init_db()
    with _conn() as c:
        c.execute("UPDATE findings SET needs_review = 1 WHERE document_id = ?", (document_id,))
    return {"flagged": document_id, "why": why}


# ── read / explore ───────────────────────────────────────────────────────────
@tool(
    name="stats",
    category="store",
    description="Overview numbers for the dashboard header: totals, % cancellation-related, % needs-review, average confidence.",
    parameters={"type": "object", "properties": {}},
)
def stats() -> dict:
    init_db()
    with _conn() as c:
        r = c.execute("""
            SELECT COUNT(*) total,
                   SUM(CASE WHEN primary_reason != 'NONE' THEN 1 ELSE 0 END) complaints,
                   SUM(needs_review) review,
                   AVG(confidence) avg_conf
            FROM findings
        """).fetchone()
    total = r["total"] or 0
    return {
        "total": total,
        "complaints": r["complaints"] or 0,
        "needs_review": r["review"] or 0,
        "avg_confidence": round(r["avg_conf"], 3) if r["avg_conf"] is not None else None,
    }


@tool(
    name="aggregate",
    category="store",
    description="Distribution (counts) over one facet column, e.g. primary_reason, source_type, sentiment, cancellation_status. Optional filters narrow the set first.",
    parameters={
        "type": "object",
        "properties": {
            "dimension": {"type": "string", "description": "Column to group by (must be a facet column)."},
            "filters": {"type": "object", "description": "Optional {column: value} pre-filter."},
        },
        "required": ["dimension"],
    },
)
def aggregate(dimension: str, filters: dict | None = None) -> dict:
    init_db()
    if dimension not in FACET_COLUMNS:
        return {"error": f"'{dimension}' is not a facet column", "allowed": sorted(FACET_COLUMNS)}
    where, params = _where(filters)
    with _conn() as c:
        rows = c.execute(
            f"SELECT {dimension} k, COUNT(*) n FROM findings{where} GROUP BY {dimension} ORDER BY n DESC",
            params,
        ).fetchall()
    return {"dimension": dimension, "buckets": [{"key": r["k"], "count": r["n"]} for r in rows]}


@tool(
    name="crosstab",
    category="store",
    description="Pivot: counts of one facet column against another (e.g. primary_reason x source_type). Surfaces patterns the taxonomy alone hides.",
    parameters={
        "type": "object",
        "properties": {
            "row_dim": {"type": "string"},
            "col_dim": {"type": "string"},
        },
        "required": ["row_dim", "col_dim"],
    },
)
def crosstab(row_dim: str, col_dim: str) -> dict:
    init_db()
    if row_dim not in FACET_COLUMNS or col_dim not in FACET_COLUMNS:
        return {"error": "both dims must be facet columns", "allowed": sorted(FACET_COLUMNS)}
    with _conn() as c:
        rows = c.execute(
            f"SELECT {row_dim} r, {col_dim} k, COUNT(*) n FROM findings GROUP BY {row_dim}, {col_dim}",
        ).fetchall()
    cells = [{"row": r["r"], "col": r["k"], "count": r["n"]} for r in rows]
    return {"row_dim": row_dim, "col_dim": col_dim, "cells": cells}


@tool(
    name="query_findings",
    category="store",
    description="Return raw finding rows for the table view. Supports facet filters and a full-text LIKE search over the verbatim quote.",
    parameters={
        "type": "object",
        "properties": {
            "filters": {"type": "object", "description": "{column: value} facet filters."},
            "search": {"type": "string", "description": "Substring to match in reason_verbatim / text_excerpt."},
            "limit": {"type": "integer"},
        },
    },
)
def query_findings(filters: dict | None = None, search: str | None = None, limit: int = 100) -> dict:
    init_db()
    where, params = _where(filters)
    if search:
        joiner = " AND " if where else " WHERE "
        where += f"{joiner}(reason_verbatim LIKE ? OR text_excerpt LIKE ?)"
        params += [f"%{search}%", f"%{search}%"]
    with _conn() as c:
        rows = c.execute(
            f"SELECT * FROM findings{where} ORDER BY confidence ASC LIMIT ?",
            params + [int(limit)],
        ).fetchall()
    return {"count": len(rows), "rows": [dict(r) for r in rows]}


# ── the creativity engine ────────────────────────────────────────────────────
_STOP = set("""the a an and or to of in on for with at by from is are was were be been
being this that these those it its as account cancel cancelled cancelling cancellation
subscription service customer we you they i im not no would will can could just really
about because so my our your their have has had do does did get got""".split())


@tool(
    name="discover_themes",
    category="store",
    description="Mine recurring phrases from the UNSORTED pile (OTHER + low-confidence + needs_review verbatims) to surface candidate NEW reason categories. This is the human's idea generator: high-frequency phrases with no taxonomy home.",
    parameters={
        "type": "object",
        "properties": {
            "confidence_below": {"type": "number", "description": "Include findings under this confidence (default 0.6)."},
            "min_count": {"type": "integer", "description": "Minimum phrase frequency to report (default 3)."},
            "top": {"type": "integer", "description": "How many phrases to return (default 25)."},
        },
    },
)
def discover_themes(confidence_below: float = 0.6, min_count: int = 3, top: int = 25) -> dict:
    init_db()
    with _conn() as c:
        rows = c.execute(
            "SELECT reason_verbatim, text_excerpt FROM findings "
            "WHERE primary_reason = 'OTHER' OR needs_review = 1 OR confidence < ?",
            (confidence_below,),
        ).fetchall()

    def tokens(s: str) -> list[str]:
        return [w for w in re.findall(r"[a-z']+", (s or "").lower()) if w not in _STOP and len(w) > 2]

    unigrams: Counter = Counter()
    bigrams: Counter = Counter()
    for r in rows:
        toks = tokens(r["reason_verbatim"]) or tokens(r["text_excerpt"])
        unigrams.update(toks)
        bigrams.update(f"{a} {b}" for a, b in zip(toks, toks[1:]))

    phrases = [
        {"phrase": p, "count": n, "kind": "bigram" if " " in p else "unigram"}
        for p, n in (bigrams + unigrams).most_common()
        if n >= min_count
    ][:top]
    return {
        "unsorted_docs": len(rows),
        "candidate_themes": phrases,
        "hint": "High-count phrases with no taxonomy home are candidate new reason codes. "
                "Tell the agent to add one and re-tag the pile.",
    }
