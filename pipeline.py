"""Process one chunk end-to-end: parse → extract cancellation record → store.
Needs the LLM endpoint (vLLM) up. Run per-chunk to fill the dashboard live.

  DATA_ROOT=/workspace/cancel-sort-data LLM_BASE_URL=http://localhost:8000/v1 \
  python3 pipeline.py --chunk 0
"""
from __future__ import annotations
import argparse, time

import tools  # noqa: F401 registers all tools
import registry
from tools.ingest import load_chunk, doc_text, doc_metadata


def run_chunk(chunk_id: int, limit: int | None = None, emit=None) -> dict:
    """Process a chunk. `emit` receives a per-document event (drives the live
    dashboard fill); it's a no-op when running from the CLI."""
    emit = emit or (lambda e: None)
    docs = load_chunk(chunk_id)
    if limit:
        docs = docs[:limit]
    saved = skipped = 0
    t0 = time.time()
    for i, d in enumerate(docs, 1):
        doc_id = d["doc_id"]
        text = doc_text(doc_id)
        if not text.strip():
            skipped += 1
            emit({"type": "doc", "i": i, "doc_id": doc_id, "saved": saved,
                  "skipped": skipped, "status": "empty"})
            continue
        rec = registry.call("extract_cancellation_info", {"text": text})
        if not isinstance(rec, dict) or "primary_reason" not in rec:
            skipped += 1
            emit({"type": "doc", "i": i, "doc_id": doc_id, "saved": saved,
                  "skipped": skipped, "status": "extract_fail"})
            continue
        meta = doc_metadata(doc_id)
        finding = {**rec, "document_id": doc_id, "source_type": meta["source_type"],
                   "doc_type": meta["source_type"], "source_path": meta["path"],
                   "text_excerpt": text[:500]}
        registry.call("save_finding", {"finding": finding})
        saved += 1
        emit({"type": "doc", "i": i, "doc_id": doc_id, "saved": saved, "skipped": skipped,
              "primary_reason": rec["primary_reason"], "confidence": rec["confidence"],
              "needs_review": rec.get("needs_review", False)})
        flag = "  <review>" if rec.get("needs_review") else ""
        print(f"  [{i:>3}] {doc_id:<34} -> {rec['primary_reason']:<16} "
              f"{rec['confidence']:.2f}{flag}")
    dt = time.time() - t0
    return {"chunk": chunk_id, "docs": len(docs), "saved": saved,
            "skipped": skipped, "seconds": round(dt, 1)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunk", type=int, required=True)
    ap.add_argument("--limit", type=int, default=None, help="cap docs (for a quick demo slice)")
    args = ap.parse_args()
    print(f"== chunk {args.chunk} ==")
    print(run_chunk(args.chunk, args.limit))
