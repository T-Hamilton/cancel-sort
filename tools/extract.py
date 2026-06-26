"""AI-core tools: turn document text into structured cancellation records.

These call the LLM directly (not the agent loop). `extract_cancellation_info`
uses guided_json so the output is schema-valid by construction — the model
fills in a form it cannot break."""
import json

from registry import tool
from llm import chat
from schemas import (
    EXTRACTION_JSON_SCHEMA,
    ExtractionRecord,
    CancelReason,
    REASON_GUIDE,
)

_REASON_LEGEND = "\n".join(f"- {k}: {v}" for k, v in REASON_GUIDE.items())

_EXTRACT_SYS = f"""You read one document and decide whether it expresses a CUSTOMER
COMPLAINT or GRIEVANCE — a problem, dispute, unfair treatment, or a reason the customer
is unhappy or is ending/closing an account. If so, classify the primary reason. Output a
single JSON record matching the schema.

Customer-grievance reason taxonomy (pick the single best `primary_reason`):
{_REASON_LEGEND}

Rules:
- Treat it as a grievance when the writer is a customer reporting a problem, dispute, or
  intent to cancel. Set is_cancellation_related=true and choose the best reason.
- If it is NOT a customer complaint (a contract, SEC/financial filing, internal memo,
  routine business email, or a blank form), set is_cancellation_related=false,
  cancellation_status="none", primary_reason="NONE".
- `reason_verbatim` MUST be an exact substring quote from the document (or "").
- Set needs_review=true when confidence < 0.6 or the reason is ambiguous.
- Only use account_id if an identifier actually appears in the text."""


@tool(
    name="extract_cancellation_info",
    category="extract",
    description="Extract a structured cancellation record (status, primary/secondary reason, verbatim quote, confidence) from raw document text. Use on any document that might concern an account cancelling, downgrading, pausing, or being at risk.",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "The document's plain text."},
        },
        "required": ["text"],
    },
)
def extract_cancellation_info(text: str) -> dict:
    messages = [
        {"role": "system", "content": _EXTRACT_SYS},
        {"role": "user", "content": f'Document:\n"""\n{text[:8000]}\n"""\n\nReturn the JSON record.'},
    ]
    resp = chat(messages, guided_json=EXTRACTION_JSON_SCHEMA, temperature=0.0)
    raw = resp.choices[0].message.content or "{}"
    # guided_json guarantees shape, but we still validate to normalize enums/defaults.
    record = ExtractionRecord.model_validate_json(raw)
    return record.model_dump(mode="json")


@tool(
    name="classify_document_type",
    category="extract",
    description="Identify what kind of document this is (support_ticket, email, call_transcript, survey, letter, crm_note, other) from a text sample. Cheap router before deciding how to handle a document.",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "A sample of the document text (first ~1500 chars is enough)."},
        },
        "required": ["text"],
    },
)
def classify_document_type(text: str) -> dict:
    schema = {
        "type": "object",
        "properties": {
            "doc_type": {
                "type": "string",
                "enum": ["support_ticket", "email", "call_transcript", "survey", "letter", "crm_note", "other"],
            },
            "confidence": {"type": "number"},
        },
        "required": ["doc_type", "confidence"],
    }
    messages = [
        {"role": "system", "content": "Classify the document type. Output JSON only."},
        {"role": "user", "content": text[:1500]},
    ]
    resp = chat(messages, guided_json=schema, temperature=0.0)
    return json.loads(resp.choices[0].message.content or "{}")


@tool(
    name="map_reason_to_taxonomy",
    category="extract",
    description="Anchor a free-text cancellation reason to the controlled taxonomy enum. Use when you have a customer's own words and need the canonical reason code.",
    parameters={
        "type": "object",
        "properties": {
            "verbatim": {"type": "string", "description": "The customer's free-text reason."},
        },
        "required": ["verbatim"],
    },
)
def map_reason_to_taxonomy(verbatim: str) -> dict:
    schema = {
        "type": "object",
        "properties": {
            "reason": {"type": "string", "enum": [r.value for r in CancelReason]},
            "confidence": {"type": "number"},
        },
        "required": ["reason", "confidence"],
    }
    messages = [
        {"role": "system", "content": f"Map the reason to one code.\n{_REASON_LEGEND}\nOutput JSON only."},
        {"role": "user", "content": verbatim[:1000]},
    ]
    resp = chat(messages, guided_json=schema, temperature=0.0)
    return json.loads(resp.choices[0].message.content or "{}")
