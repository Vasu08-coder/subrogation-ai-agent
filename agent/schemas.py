"""Pydantic schemas for claims, extracted facts, liability, math, and Guidewire output."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


DecisionType = Literal["yes", "no", "unclear"]
ObjectionStatus = Literal["supported", "not_supported", "not_established"]
ObjectionSeverity = Literal["minor", "serious"]
MissingDocType = Literal["fir", "repair_invoice", "witness_statement", "other"]
ClaimStatus = Literal[
    "ingested",
    "investigating",
    "awaiting_human_info",
    "awaiting_review",
    "approved",
    "rejected",
]
CoverType = Literal["comprehensive", "third_party_only", "unknown"]


class ClaimRecord(BaseModel):
    """Structured claim metadata ingested at FNOL / payment stage."""

    claim_id: str
    loss_date: str
    policy_number: str
    insured_name: str
    insured_vehicle: str
    insured_insurer: str = "Insured Motor Co"
    insured_cover_type: CoverType = "comprehensive"
    insured_kfk_signatory: bool = True
    other_vehicle: Optional[str] = None
    other_insurer: Optional[str] = None
    other_kfk_signatory: Optional[bool] = None
    other_cover_type: CoverType = "unknown"
    insurer_paid: float = Field(..., ge=0)
    deductible: float = Field(default=0.0, ge=0)
    adjuster_notes: str = ""


class ExtractedFacts(BaseModel):
    """Structured facts extracted by Gemini from masked claim text."""

    incident_summary: str
    incident_date: Optional[str] = None
    location: Optional[str] = None
    insured_vehicle_role: Optional[str] = None
    third_party_vehicle_present: bool = False
    third_party_vehicle_ref: Optional[str] = None
    third_party_insurer: Optional[str] = None
    third_party_cover_type: CoverType = "unknown"
    alleged_violation_or_cause: Optional[str] = None
    missing_fields: list[str] = Field(default_factory=list)
    conflicts_detected: list[str] = Field(default_factory=list)


class EvidenceQuote(BaseModel):
    """Exact citation from a source document with verification flag."""

    document: str
    page: int = Field(..., ge=1)
    quote: str
    verified: bool = False


class OpponentObjection(BaseModel):
    """Adverse-party objection raised by the Opponent check."""

    text: str
    status: ObjectionStatus
    severity: ObjectionSeverity
    document: Optional[str] = None
    page: Optional[int] = Field(default=None, ge=1)
    quote: Optional[str] = None
    quote_verified: bool = False
    missing_document: bool = False
    missing_doc_type: Optional[MissingDocType] = None


class OpponentReview(BaseModel):
    """Structured output returned by the Opponent check step."""

    objections: list[OpponentObjection] = Field(default_factory=list)
    summary: str = ""


class LiabilityAssessment(BaseModel):
    """Structured liability determination mapped to YAML rules."""

    decision: DecisionType
    other_party_fault_percent: int = Field(..., ge=0, le=100)
    rule_id: str
    rule_citation: str
    knock_for_knock_blocked: bool = False
    reasoning: str
    evidence: list[EvidenceQuote] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)


class RecoveryCalculation(BaseModel):
    """Deterministic Python calculation of total recovery and deductible split."""

    insurer_paid: float = Field(..., ge=0)
    deductible: float = Field(..., ge=0)
    fault_percent: int = Field(..., ge=0, le=100)
    total_recoverable: float = Field(..., ge=0)
    insurer_recovery: float = Field(..., ge=0)
    customer_deductible_refund: float = Field(..., ge=0)


class GuidewirePayload(BaseModel):
    """Guidewire ClaimCenter-ready subrogation JSON payload."""

    claimNumber: str
    policyNumber: str
    lossDate: str
    subrogationEligible: bool
    decisionStatus: DecisionType
    adversePartyFaultPct: int
    adverseInsurerName: Optional[str] = None
    matchedRuleCode: str
    statutoryCitation: str
    knockForKnockBlocked: bool
    totalDemandAmountINR: float
    insurerRecoveryAmountINR: float
    insuredDeductibleRecoveryINR: float
    verifiedEvidence: list[EvidenceQuote] = Field(default_factory=list)
    generatedAtUTC: str = Field(default_factory=lambda: datetime.utcnow().isoformat() + "Z")


class ClaimResult(BaseModel):
    """End-to-end output persisted for adjuster review."""

    claim_id: str
    decision: DecisionType
    other_party_fault_percent: int
    initial_decision: Optional[DecisionType] = None
    initial_fault_percent: Optional[int] = None
    recoverable_amount: float
    insurer_recovery: float
    customer_deductible_refund: float
    rule_id: str
    rule_citation: str
    knock_for_knock_blocked: bool
    evidence: list[EvidenceQuote]
    missing_information: list[str]
    conflicts: list[str] = Field(default_factory=list)
    opponent_check_enabled: bool = True
    opponent_check_failed: bool = False
    opponent_error: Optional[str] = None
    opponent_objections: list[OpponentObjection] = Field(default_factory=list)
    status: ClaimStatus
    draft_letter_masked: str = ""
    guidewire_payload: Optional[GuidewirePayload] = None
