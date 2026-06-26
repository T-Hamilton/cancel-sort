"""The extraction target. This schema is the contract that makes messy free-text
cancel reasons aggregatable, and it's fed to vLLM guided decoding so the model
*cannot* emit an invalid record."""
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class CancelReason(str, Enum):
    """Customer-grievance reason taxonomy. Covers cancellation/churn AND the
    broader complaint space the corpus actually contains (CFPB-style), so real
    documents land on a real reason instead of all resolving to NONE."""
    BILLING_FEES = "BILLING_FEES"        # overcharged, unexpected fees, payment problems
    FRAUD_SECURITY = "FRAUD_SECURITY"    # fraud, unauthorized activity, identity theft, scam
    CREDIT_REPORTING = "CREDIT_REPORTING"  # incorrect info on a credit report, reporting disputes
    DEBT_COLLECTION = "DEBT_COLLECTION"  # improper collection, debt not owed, harassment
    ACCOUNT_CLOSURE = "ACCOUNT_CLOSURE"  # account cancelled/closed/terminated (the churn case)
    SERVICE_QUALITY = "SERVICE_QUALITY"  # poor/slow/unhelpful support, unresponsive
    PRODUCT_MISREP = "PRODUCT_MISREP"    # misleading terms, not as described, deception
    TECH_ACCESS = "TECH_ACCESS"          # can't log in / access, outage, technical failure
    OTHER = "OTHER"                      # a genuine grievance that fits none of the above
    NONE = "NONE"                        # not a customer complaint (contract, filing, routine doc)


# Human-readable labels + cue phrases. Used by the UI legend and by the
# taxonomy-mapping tool to anchor free text to an enum.
REASON_GUIDE: dict[str, str] = {
    "BILLING_FEES": "Money: overcharged, surprise/incorrect fees, payment not applied, refund fight.",
    "FRAUD_SECURITY": "Fraud, scam, identity theft, unauthorized transactions or accounts.",
    "CREDIT_REPORTING": "Wrong/inaccurate information on a credit report; disputes about what was reported.",
    "DEBT_COLLECTION": "Debt collection problems: debt not owed, wrong amount, harassment, re-aged debt.",
    "ACCOUNT_CLOSURE": "Account cancelled, closed, or terminated — by the customer or unexpectedly.",
    "SERVICE_QUALITY": "Bad service: slow, unhelpful, unresponsive, runaround, broken promises.",
    "PRODUCT_MISREP": "Misleading or deceptive terms; product/service not as described or sold.",
    "TECH_ACCESS": "Can't log in / access funds or account; outage; technical failure.",
    "OTHER": "A real customer grievance that fits none of the above categories.",
    "NONE": "Not a customer complaint at all (a contract, financial filing, internal/routine document).",
}


class CancellationStatus(str, Enum):
    HARD_CANCEL = "hard_cancel"   # account terminated / will not renew
    DOWNGRADE = "downgrade"       # moving to a cheaper tier
    PAUSE = "pause"               # temporary hold, intends to return
    AT_RISK = "at_risk"           # threatening to leave, not yet gone
    NONE = "none"                 # not applicable


class Sentiment(str, Enum):
    NEGATIVE = "negative"
    NEUTRAL = "neutral"
    POSITIVE = "positive"


class ExtractionRecord(BaseModel):
    """One structured verdict per document. `reason_verbatim` keeps every machine
    decision auditable against the source — that's what a paying client wants."""
    is_cancellation_related: bool = Field(description="True if the document concerns an account cancelling, downgrading, pausing, or at risk.")
    cancellation_status: CancellationStatus
    primary_reason: CancelReason
    secondary_reasons: list[CancelReason] = Field(default_factory=list)
    reason_verbatim: str = Field(default="", description="Exact quote from the source supporting the reason. Empty if none.")
    account_id: Optional[str] = Field(default=None, description="Account/customer identifier if present in the document, else null.")
    sentiment: Sentiment = Sentiment.NEUTRAL
    confidence: float = Field(ge=0.0, le=1.0, description="Model confidence in this record, 0–1.")
    needs_review: bool = Field(default=False, description="True when confidence is low or signals conflict; routes to human queue.")


# Precomputed JSON schema for vLLM guided decoding (guided_json).
EXTRACTION_JSON_SCHEMA = ExtractionRecord.model_json_schema()
