"""Subrogation Demand Letter generator (masked during drafting, restored on approval)."""

from __future__ import annotations

from datetime import date

from agent.schemas import ClaimRecord, LiabilityAssessment, RecoveryCalculation


def build_masked_demand_letter(
    claim: ClaimRecord,
    assessment: LiabilityAssessment,
    calc: RecoveryCalculation,
    masked_insured_name: str = "[INSURED_PERSON]",
    masked_insured_vehicle: str = "[INSURED_VEHICLE]",
    masked_other_vehicle: str = "[THIRD_PARTY_VEHICLE]",
    masked_policy_number: str = "[POLICY_NUMBER]",
) -> str:
    """Draft a formal subrogation demand letter using masked PII tokens.

    Real PII tokens are restored locally only after human adjuster approval.
    """
    if assessment.decision != "yes" or calc.total_recoverable <= 0:
        return ""

    evidence_lines = "\n".join(
        f"  - [{ev.document}, Page {ev.page}]: \"{ev.quote}\""
        for ev in assessment.evidence
        if ev.verified
    ) or "  - Supporting claim records attached."

    today_str = date.today().isoformat()
    other_insurer = claim.other_insurer or "Adverse Party / Third-Party Insurer"

    return f"""SUBROGATION RECOVERY DEMAND NOTICE
Date: {today_str}
Claim Reference: {claim.claim_id}
Policy Number: {masked_policy_number}

To:
Claims Recovery Department
{other_insurer}

Subject: Motor Subrogation Demand — Loss Date {claim.loss_date} | Insured Vehicle {masked_insured_vehicle} vs. Adverse Vehicle {masked_other_vehicle}

Dear Sir/Madam,

We write as the motor insurer ({claim.insured_insurer}) for our insured, {masked_insured_name}, regarding the motor accident on {claim.loss_date} involving our insured's vehicle ({masked_insured_vehicle}) and your insured/adverse vehicle ({masked_other_vehicle}).

1. Liability Basis
Based on verified claim documentation, your party's liability is assessed at {assessment.other_party_fault_percent}% under:
- Rule ID: {assessment.rule_id}
- Statutory Basis: {assessment.rule_citation}
- Summary: {assessment.reasoning}

2. Verified Documentary Evidence
{evidence_lines}

3. Recovery Demand Breakdown (INR)
- Total Gross Claim & Deductible Loss: INR {claim.insurer_paid + claim.deductible:,.2f}
- Adverse Party Fault Share: {assessment.other_party_fault_percent}%
- Total Recoverable Demand: INR {calc.total_recoverable:,.2f}
  * Insurer Recovery Share ({claim.insured_insurer}): INR {calc.insurer_recovery:,.2f}
  * Insured Customer Deductible Refund Share ({masked_insured_name}): INR {calc.customer_deductible_refund:,.2f}

Please remit INR {calc.total_recoverable:,.2f} within 30 days of receipt of this notice, quoting Claim Reference {claim.claim_id}, or provide your formal response with supporting documentation.

Yours faithfully,
Motor Subrogation Recovery Desk
{claim.insured_insurer}
(Draft pending Human Claims Adjuster approval — not valid until approved)
"""
