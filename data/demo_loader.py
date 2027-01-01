"""1-Click demo cases with generated text-based PDFs and optional offline simulator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Type, TypeVar

from pydantic import BaseModel

from agent.prompts import InvestigationAction
from agent.schemas import (
    ClaimRecord,
    EvidenceQuote,
    ExtractedFacts,
    LiabilityAssessment,
    OpponentObjection,
    OpponentReview,
)
from tools.letter_writer import create_text_pdf

T = TypeVar("T", bound=BaseModel)

DEMO_CASES_DIR = Path(__file__).resolve().parent / "demo_cases"


DEMO_SPECS: dict[str, dict[str, Any]] = {
    "1. Clear Parked-Car Hit (Eligible YES — ₹40,000)": {
        "claim": ClaimRecord(
            claim_id="CLM-DEMO-01",
            loss_date="2026-11-12",
            policy_number="POL-IN-2026-88412",
            insured_name="Aarav Sharma",
            insured_vehicle="MH12AB1234",
            insured_insurer="Bharati Motor General Insurance",
            insured_cover_type="comprehensive",
            insured_kfk_signatory=True,
            other_vehicle="MH14CD5678",
            other_insurer="Apex Regional Mutual (Non-Signatory)",
            other_kfk_signatory=False,
            other_cover_type="third_party_only",
            insurer_paid=38000,
            deductible=2000,
            adjuster_notes=(
                "Insured Aarav Sharma (+91-9876543210, aarav@example.com) reported rear damage to "
                "MH12AB1234 while parked outside office gate. See attached Police FIR and repair invoice."
            ),
        ),
        "pdfs": {
            "fir.pdf": [
                [
                    "MAHARASHTRA TRAFFIC POLICE - FIRST INFORMATION REPORT (SYNTHETIC)",
                    "FIR No: FIR-2026-4419 | Date: 2026-11-12 | Location: Hinjewadi Phase 2, Pune",
                    "Statement of Officer: Vehicle MH14CD5678 reversed negligently into parked MH12AB1234 outside Gate 3.",
                    "Driver of MH14CD5678 admitted failing to check rear mirrors while reversing.",
                ]
            ],
            "repair_invoice.pdf": [
                [
                    "METRO AUTO GARAGE - TAX INVOICE (SYNTHETIC)",
                    "Vehicle: MH12AB1234 | Owner: Aarav Sharma",
                    "Rear bumper assembly, tail lamp, and paintwork total: INR 40,000.00",
                    "Insurer Paid: INR 38,000.00 | Compulsory Deductible: INR 2,000.00",
                ]
            ],
        },
    },
    "2. Blocked by GI Council Knock-for-Knock (NO Recovery)": {
        "claim": ClaimRecord(
            claim_id="CLM-DEMO-02",
            loss_date="2026-11-18",
            policy_number="POL-IN-2026-55210",
            insured_name="Priya Nair",
            insured_vehicle="KA01MJ4321",
            insured_insurer="Bharati Motor General Insurance",
            insured_cover_type="comprehensive",
            insured_kfk_signatory=True,
            other_vehicle="KA05ZZ9012",
            other_insurer="National Shield General Insurance (GI Council Signatory)",
            other_kfk_signatory=True,
            other_cover_type="comprehensive",
            insurer_paid=45000,
            deductible=2000,
            adjuster_notes=(
                "Insured vehicle KA01MJ4321 was rear-ended at Silk Board junction by KA05ZZ9012. "
                "Both insurers are GI Council Knock-for-Knock signatories under comprehensive policies."
            ),
        ),
        "pdfs": {
            "fir.pdf": [
                [
                    "BENGALURU TRAFFIC POLICE REPORT (SYNTHETIC)",
                    "Vehicle KA05ZZ9012 rear-ended stationary KA01MJ4321 at traffic signal.",
                ]
            ],
        },
    },
    "3. Shared 50/50 Lane-Change Dispute (UNCLEAR — Escalate)": {
        "claim": ClaimRecord(
            claim_id="CLM-DEMO-03",
            loss_date="2026-11-21",
            policy_number="POL-IN-2026-77301",
            insured_name="Rohan Verma",
            insured_vehicle="DL8CAA1234",
            insured_insurer="Bharati Motor General Insurance",
            insured_cover_type="comprehensive",
            insured_kfk_signatory=True,
            other_vehicle="HR26DK9876",
            other_insurer="Northstar Regional Assurance (Non-Signatory)",
            other_kfk_signatory=False,
            other_cover_type="third_party_only",
            insurer_paid=28000,
            deductible=2000,
            adjuster_notes=(
                "Side-swipe collision on NH-48 expressway between DL8CAA1234 and HR26DK9876. "
                "Both drivers claim the other drifted lanes."
            ),
        ),
        "pdfs": {
            "fir.pdf": [
                [
                    "HIGHWAY PATROL INCIDENT LOG (SYNTHETIC)",
                    "Both vehicles DL8CAA1234 and HR26DK9876 merged into the center lane simultaneously.",
                    "No independent CCTV footage available at spot.",
                ]
            ],
        },
    },
    "4. Missing Third-Party Insurer & Cause (Triggers Human Interrupt)": {
        "claim": ClaimRecord(
            claim_id="CLM-DEMO-04",
            loss_date="2026-11-25",
            policy_number="POL-IN-2026-99104",
            insured_name="Sneha Kulkarni",
            insured_vehicle="MH02XY7788",
            insured_insurer="Bharati Motor General Insurance",
            insured_cover_type="comprehensive",
            insured_kfk_signatory=True,
            other_vehicle="MH04PQ3344",
            other_insurer=None,
            other_kfk_signatory=False,
            other_cover_type="unknown",
            insurer_paid=52000,
            deductible=3000,
            adjuster_notes=(
                "Insured Sneha Kulkarni (+91-9988776655) filed FNOL for front bumper damage to MH02XY7788. "
                "Third-party vehicle MH04PQ3344 noted, but adverse insurer and Police FIR details are not yet uploaded."
            ),
        ),
        "pdfs": {},
    },
    "5. Conflicting Witness vs. FIR (UNCLEAR — Reject Auto-Decision)": {
        "claim": ClaimRecord(
            claim_id="CLM-DEMO-05",
            loss_date="2026-11-29",
            policy_number="POL-IN-2026-66420",
            insured_name="Vikram Mehta",
            insured_vehicle="GJ01KL5566",
            insured_insurer="Bharati Motor General Insurance",
            insured_cover_type="comprehensive",
            insured_kfk_signatory=True,
            other_vehicle="GJ05MN7788",
            other_insurer="Gujarat Mutual Non-Signatory",
            other_kfk_signatory=False,
            other_cover_type="third_party_only",
            insurer_paid=33000,
            deductible=2000,
            adjuster_notes=(
                "Collision at SG Highway intersection between GJ01KL5566 and GJ05MN7788. "
                "Review attached FIR and independent witness statement."
            ),
        ),
        "pdfs": {
            "fir.pdf": [
                [
                    "AHMEDABAD TRAFFIC POLICE FIR (SYNTHETIC)",
                    "Complainant states GJ05MN7788 jumped the red signal and struck GJ01KL5566.",
                ]
            ],
            "witness_statement.pdf": [
                [
                    "WITNESS STATEMENT - SHOPKEEPER (SYNTHETIC)",
                    "Witness states GJ01KL5566 entered the intersection on amber-red while GJ05MN7788 had green.",
                ]
            ],
        },
    },
}


def ensure_demo_case_files(label: str) -> tuple[ClaimRecord, list[Path]]:
    """Create demo case JSON & synthetic PDFs on disk if missing, and return them."""
    spec = DEMO_SPECS[label]
    claim: ClaimRecord = spec["claim"]
    case_dir = DEMO_CASES_DIR / claim.claim_id
    case_dir.mkdir(parents=True, exist_ok=True)

    claim_json_path = case_dir / "claim.json"
    claim_json_path.write_text(claim.model_dump_json(indent=2), encoding="utf-8")

    pdf_paths: list[Path] = []
    for filename, pages_lines in spec["pdfs"].items():
        pdf_path = case_dir / filename
        create_text_pdf(pdf_path, title=f"{claim.claim_id} - {filename}", pages_lines=pages_lines)
        pdf_paths.append(pdf_path)

    return claim, pdf_paths


class OfflineDemoSimulatorLLM:
    """Deterministic simulator for offline Streamlit UI demos when no API key is used."""

    def generate_structured(
        self,
        system_instruction: str,
        user_content: str,
        response_schema: Type[T],
        max_retries: int = 2,
    ) -> T:
        if response_schema is ExtractedFacts:
            if "CLM-DEMO-04" in user_content:
                return ExtractedFacts(
                    incident_summary="Front bumper damage to [INSURED_VEHICLE] involving [THIRD_PARTY_VEHICLE].",
                    third_party_vehicle_present=True,
                    third_party_vehicle_ref="[THIRD_PARTY_VEHICLE]",
                    missing_fields=["third_party_insurer", "police_fir_details"],
                )
            return ExtractedFacts(
                incident_summary="Motor collision involving [INSURED_VEHICLE] and [THIRD_PARTY_VEHICLE].",
                third_party_vehicle_present=True,
                third_party_vehicle_ref="[THIRD_PARTY_VEHICLE]",
                missing_fields=["cause_of_impact"] if "fir.pdf" in user_content or "CLM-DEMO-01" in user_content else [],
            )

        if response_schema is InvestigationAction:
            if "police_fir_details" in user_content:
                if "Human Follow-up Answer Provided: None" in user_content:
                    return InvestigationAction(
                        action="ask_human",
                        questions_for_human=[
                            "Please enter the Third-Party Insurer name and whether they are a GI Council Knock-for-Knock signatory.",
                            "Please describe how the collision occurred (e.g., parked hit, rear-end, signal violation).",
                        ],
                        reason="Adverse insurer and Police FIR details are missing.",
                    )
                return InvestigationAction(
                    action="proceed_to_assessment",
                    reason="Adjuster supplied missing third-party details.",
                )

            if "Uninspected Supporting Documents Available: []" not in user_content and "Currently Inspected Documents: ['adjuster_notes.txt']" in user_content:
                return InvestigationAction(
                    action="search_documents",
                    keywords=["reversed", "parked", "merged", "signal", "witness"],
                    reason="Inspect supporting FIR/witness PDFs before liability assessment.",
                )
            return InvestigationAction(
                action="proceed_to_assessment",
                reason="All relevant supporting documents have been inspected.",
            )

        if response_schema is LiabilityAssessment:
            if "reversed negligently into parked" in user_content:
                return LiabilityAssessment(
                    decision="yes",
                    other_party_fault_percent=100,
                    rule_id="PARKED_VEHICLE_HIT",
                    rule_citation="Regulation 22 (Stopping and Parking) & Regulation 5 (General Duties of Driver)",
                    reasoning="FIR confirms [THIRD_PARTY_VEHICLE] reversed into parked [INSURED_VEHICLE].",
                    evidence=[
                        EvidenceQuote(
                            document="fir.pdf",
                            page=1,
                            quote="Vehicle [THIRD_PARTY_VEHICLE] reversed negligently into parked [INSURED_VEHICLE] outside Gate 3.",
                        )
                    ],
                )
            if "merged into the center lane simultaneously" in user_content:
                return LiabilityAssessment(
                    decision="unclear",
                    other_party_fault_percent=50,
                    rule_id="SIMULTANEOUS_LANE_CHANGE",
                    rule_citation="Regulation 12 (Changing Lanes) & Comparative Negligence",
                    reasoning="Both vehicles changed lanes simultaneously; escalating 50/50 split to adjuster.",
                    evidence=[
                        EvidenceQuote(
                            document="fir.pdf",
                            page=1,
                            quote="Both vehicles [INSURED_VEHICLE] and [THIRD_PARTY_VEHICLE] merged into the center lane simultaneously.",
                        )
                    ],
                )
            if "witness_statement.pdf" in user_content and "jumped the red signal" in user_content:
                return LiabilityAssessment(
                    decision="unclear",
                    other_party_fault_percent=0,
                    rule_id="CONFLICTING_OR_INSUFFICIENT_EVIDENCE",
                    rule_citation="Human Review Required",
                    reasoning="FIR and independent witness statement directly contradict each other on who jumped the red signal.",
                    evidence=[
                        EvidenceQuote(
                            document="fir.pdf",
                            page=1,
                            quote="Complainant states [THIRD_PARTY_VEHICLE] jumped the red signal and struck [INSURED_VEHICLE].",
                        ),
                        EvidenceQuote(
                            document="witness_statement.pdf",
                            page=1,
                            quote="Witness states [INSURED_VEHICLE] entered the intersection on amber-red while [THIRD_PARTY_VEHICLE] had green.",
                        ),
                    ],
                    conflicts=["FIR blames [THIRD_PARTY_VEHICLE] for red-light jump; witness blames [INSURED_VEHICLE]."],
                )
            # CLM-DEMO-04 resumed case
            if "adjuster_followup.txt" in user_content:
                if "rear" in user_content.lower() or "parked" in user_content.lower():
                    return LiabilityAssessment(
                        decision="yes",
                        other_party_fault_percent=100,
                        rule_id="REAR_END_COLLISION",
                        rule_citation="Regulation 17 (Following Distance) & Motor Vehicles Act, 1988 s.184",
                        reasoning="Based on adjuster follow-up confirmation.",
                        evidence=[
                            EvidenceQuote(
                                document="adjuster_followup.txt",
                                page=1,
                                quote=user_content.split("[DOCUMENT: adjuster_followup.txt | PAGE: 1]\n")[-1].strip()[:120],
                            )
                        ],
                    )
            return LiabilityAssessment(
                decision="unclear",
                other_party_fault_percent=0,
                rule_id="CONFLICTING_OR_INSUFFICIENT_EVIDENCE",
                rule_citation="Human Review Required",
                reasoning="Insufficient verified third-party fault evidence in demo simulator.",
                evidence=[],
            )

        if response_schema is OpponentReview:
            if "reversed negligently into parked" in user_content:
                return OpponentReview(
                    objections=[
                        OpponentObjection(
                            text="Minor note: FIR does not list an independent eyewitness, though adverse driver admission is recorded.",
                            status="supported",
                            severity="minor",
                            document="fir.pdf",
                            page=1,
                            quote="Driver of [THIRD_PARTY_VEHICLE] admitted failing to check rear mirrors while reversing.",
                        )
                    ],
                    summary="Only a minor corroboration note raised; primary liability unchallenged.",
                )
            return OpponentReview(objections=[], summary="No valid adverse-party objections raised.")

        raise ValueError(f"Unsupported schema in demo simulator: {response_schema}")
