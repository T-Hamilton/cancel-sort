"""Ingestion: turn heterogeneous files into normalized text + metadata.

Dispatch is by a self-describing `doc_id`:
  - "enron/enron_0001.eml", "pdf/Foo.pdf", "html/AAPL_8-K_x.htm", "images/y.png"
    → a file under DATA_ROOT, parsed by extension.
  - "cfpb/<complaint_id>" → a row-document inside the CFPB JSON (the narrative).

Registered as tools (the agent enumerates/reads the corpus) and importable
directly (the batch pipeline calls the same functions)."""
from __future__ import annotations
import os, re, json, email
from email import policy

import registry
from registry import tool
from config import settings

DATA_ROOT = os.getenv("DATA_ROOT", settings.data_dir)
MAX_TEXT = 20000  # cap normalized text fed downstream

SOURCE_TYPE = {"eml": "email", "pdf": "pdf_document", "html": "filing_html",
               "image": "scanned_form", "cfpb": "support_complaint"}

# ── per-format parsers (each tolerant; never raise to caller) ─────────────────
def _read_pdf(path: str) -> str:
    from pypdf import PdfReader
    out = []
    for p in PdfReader(path).pages:
        out.append(p.extract_text() or "")
    return "\n".join(out)

def _read_eml(path: str) -> str:
    with open(path, "rb") as f:
        msg = email.message_from_binary_file(f, policy=policy.default)
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                try: body += part.get_content()
                except Exception: pass
    else:
        try: body = msg.get_content()
        except Exception: body = ""
    return f"From: {msg.get('from','')}\nTo: {msg.get('to','')}\nSubject: {msg.get('subject','')}\n\n{body}"

def _read_html(path: str) -> str:
    raw = open(path, encoding="utf-8", errors="ignore").read()
    try:
        from bs4 import BeautifulSoup
        return BeautifulSoup(raw, "lxml").get_text(" ", strip=True)
    except Exception:
        return re.sub(r"<[^>]+>", " ", raw)

def _read_image(path: str) -> str:
    import pytesseract
    from PIL import Image
    return pytesseract.image_to_string(Image.open(path))

# ── CFPB row-documents (loaded once) ──────────────────────────────────────────
_CFPB: dict[str, dict] | None = None
def _cfpb_index() -> dict[str, dict]:
    global _CFPB
    if _CFPB is None:
        _CFPB = {}
        path = os.path.join(DATA_ROOT, "cfpb", "cfpb_500.json")
        if os.path.exists(path):
            for r in json.load(open(path)):
                _CFPB[str(r["complaint_id"])] = r
    return _CFPB

def _read_cfpb(cid: str) -> str:
    r = _cfpb_index().get(cid, {})
    # Give the model the narrative plus light routing context (NOT the label).
    return f"[{r.get('product','')} / {r.get('sub_product','')}]\n{r.get('narrative','')}"

# ── resolution ────────────────────────────────────────────────────────────────
def _fmt_of(doc_id: str) -> str:
    if doc_id.startswith("cfpb/"):
        return "cfpb"
    ext = os.path.splitext(doc_id)[1].lower()
    return {".pdf": "pdf", ".eml": "eml", ".htm": "html", ".html": "html",
            ".png": "image", ".jpg": "image", ".jpeg": "image",
            ".tif": "image", ".tiff": "image"}.get(ext, "text")

def doc_text(doc_id: str) -> str:
    """Normalized text for a doc_id. Returns '' on any parse failure."""
    fmt = _fmt_of(doc_id)
    try:
        if fmt == "cfpb":
            txt = _read_cfpb(doc_id.split("/", 1)[1])
        else:
            path = os.path.join(DATA_ROOT, doc_id)
            txt = {"pdf": _read_pdf, "eml": _read_eml, "html": _read_html,
                   "image": _read_image}.get(fmt, lambda p: open(p, errors="ignore").read())(path)
    except Exception as e:
        return ""
    return (txt or "")[:MAX_TEXT]

def doc_metadata(doc_id: str) -> dict:
    fmt = _fmt_of(doc_id)
    path = doc_id if fmt == "cfpb" else os.path.join(DATA_ROOT, doc_id)
    gt = None
    if fmt == "cfpb":
        r = _cfpb_index().get(doc_id.split("/", 1)[1], {})
        gt = {"issue": r.get("issue"), "sub_issue": r.get("sub_issue")}  # held-out ground truth
    return {"doc_id": doc_id, "format": fmt, "source_type": SOURCE_TYPE.get(fmt, "other"),
            "path": path, "ground_truth": gt}

def load_chunk(chunk_id: int) -> list[dict]:
    p = os.path.join(DATA_ROOT, "chunks", f"chunk_{int(chunk_id):03d}.json")
    return json.load(open(p))

# ── tool wrappers ─────────────────────────────────────────────────────────────
@tool(name="list_documents", category="ingest",
      description="List document descriptors. With a chunk index, returns just that chunk's docs (for staged demos); otherwise the whole corpus index.",
      parameters={"type": "object", "properties": {"chunk": {"type": "integer", "description": "Chunk id, or omit for the full index."}}})
def list_documents(chunk: int | None = None) -> dict:
    if chunk is not None:
        return {"chunk": chunk, "docs": load_chunk(chunk)}
    idx = os.path.join(DATA_ROOT, "chunks", "index.json")
    return json.load(open(idx)) if os.path.exists(idx) else {"error": "no chunk index; run chunker.py"}

@tool(name="extract_text", category="ingest",
      description="Parse one document (by doc_id) into normalized plain text. Handles PDF, email, HTML, scanned image (OCR), and CFPB complaint rows.",
      parameters={"type": "object", "properties": {"doc_id": {"type": "string"}}, "required": ["doc_id"]})
def extract_text(doc_id: str) -> dict:
    t = doc_text(doc_id)
    return {"doc_id": doc_id, "format": _fmt_of(doc_id), "chars": len(t), "text": t}

@tool(name="get_metadata", category="ingest",
      description="Source metadata for a doc_id (format, source_type, path, and held-out ground-truth label for CFPB docs).",
      parameters={"type": "object", "properties": {"doc_id": {"type": "string"}}, "required": ["doc_id"]})
def get_metadata(doc_id: str) -> dict:
    return doc_metadata(doc_id)


@tool(name="process_document", category="ingest",
      description="Run the FULL pipeline on one document by doc_id: parse -> extract the grievance record -> save it to the store. Use when asked to sort, classify, or process a specific document.",
      parameters={"type": "object", "properties": {"doc_id": {"type": "string"}}, "required": ["doc_id"]})
def process_document(doc_id: str) -> dict:
    text = doc_text(doc_id)
    if not text.strip():
        return {"doc_id": doc_id, "status": "empty (nothing parsed)"}
    rec = registry.call("extract_cancellation_info", {"text": text})
    if not isinstance(rec, dict) or "primary_reason" not in rec:
        return {"doc_id": doc_id, "status": "extraction failed"}
    meta = doc_metadata(doc_id)
    registry.call("save_finding", {"finding": {
        **rec, "document_id": doc_id, "source_type": meta["source_type"],
        "doc_type": meta["source_type"], "source_path": meta["path"], "text_excerpt": text[:500]}})
    return {"doc_id": doc_id, "primary_reason": rec["primary_reason"],
            "confidence": rec["confidence"], "needs_review": rec.get("needs_review"), "saved": True}
