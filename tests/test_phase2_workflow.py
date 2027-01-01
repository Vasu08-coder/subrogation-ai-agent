"""Mockable Phase 2 unit tests for the LangGraph investigation workflow & guardrails."""

from __future__ import annotations

from pathlib import Path
from typing import Type, TypeVar

from pydantic import BaseModel

from agent.controller import SubrogationController
from agent.prompts import InvestigationAction
from agent.schemas import (
    ClaimRecord,
    EvidenceQuote,
    ExtractedFacts,
    LiabilityAssessment,
    OpponentReview,
)
from db.database import SubrogationDB

T = TypeVar("T", bound=BaseModel)


class MockStructuredLLM:
    """Deterministic mock implementing StructuredLLM and recording all LLM inputs."""

    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: list[tuple[str, str]] = []

    def generate_structured(
        self,
        system_instruction: str,
        user_content: str,
        response_schema: Type[T],
        max_retries: int = 2,
    ) -> T:
        self.calls.append((response_schema.__name__, user_content))
        return self.handler(response_schema, user_content, len(self.calls))


def _base_claim(**overrides) -> ClaimRecord:
    data = {
        "claim_id": "CLM-TEST-1",
        "loss_date": "2026-11-12",
        "policy_number": "POL-IN-9991",
        "insured_name": "Aarav Sharma",
        "insured_vehicle": "MH12AB1234",
        "insured_insurer": "Bharati Motor General",
        "insured_cover_type": "comprehensive",
        "insured_kfk_signatory": True,
        "other_vehicle": "MH14CD5678",
        "other_insurer": "Apex Regional Non-Signatory",
        "other_kfk_signatory": False,
        "other_cover_type": "third_party_only",
        "insurer_paid": 38000,
        "deductible": 2000,
        "adjuster_notes": "Insured Aarav Sharma (+91-9876543210) reported damage to MH12AB1234.",
    }
    data.update(overrides)
    return ClaimRecord(**data)


def test_kfk_short_circuit_skips_llm_completely(tmp_path: Path) -> None:
    llm = MockStructuredLLM(lambda *_: (_ for _ in ()).throw(AssertionError("LLM should not be called")))
    ctrl = SubrogationController(llm=llm, db=SubrogationDB(tmp_path / "kfk.db"))

    claim = _base_claim(other_kfk_signatory=True, other_insurer="Signatory Mutual")
    outcome = ctrl.start_claim(claim)

    assert not outcome.interrupted
    assert outcome.result is not None
    assert outcome.result.decision == "no"
    assert outcome.result.knock_for_knock_blocked is True
    assert outcome.result.rule_id == "KFK_SIGNATORY_BLOCKED"
    assert outcome.result.recoverable_amount == 0.0
    assert len(llm.calls) == 0


def test_bounded_search_finds_fir_verifies_quote_and_masks_pii(tmp_path: Path) -> None:
    def handler(schema, user_content, call_idx):
        if schema is ExtractedFacts:
            return ExtractedFacts(
                incident_summary="Damage reported to [INSURED_VEHICLE]",
                third_party_vehicle_present=True,
                third_party_vehicle_ref="[THIRD_PARTY_VEHICLE]",
                missing_fields=["cause_of_impact"],
            )
        if schema is InvestigationAction:
            if "fir.txt" in user_content and "Currently Inspected Documents: ['adjuster_notes.txt', 'fir.txt']" in user_content:
                return InvestigationAction(
                    action="proceed_to_assessment",
                    reason="FIR loaded with exact cause of impact.",
                )
            return InvestigationAction(
                action="search_documents",
                keywords=["reversed", "parked"],
                reason="Check FIR for cause of collision.",
            )
        if schema is LiabilityAssessment:
            return LiabilityAssessment(
                decision="yes",
                other_party_fault_percent=100,
                rule_id="PARKED_VEHICLE_HIT",
                rule_citation="Regulation 22 (Stopping and Parking)",
                reasoning="[THIRD_PARTY_VEHICLE] reversed into parked [INSURED_VEHICLE].",
                evidence=[
                    EvidenceQuote(
                        document="fir.txt",
                        page=1,
                        quote="Vehicle [THIRD_PARTY_VEHICLE] reversed negligently into parked [INSURED_VEHICLE]",
                    )
                ],
            )
        if schema is OpponentReview:
            return OpponentReview(objections=[], summary="No objections.")
        raise AssertionError(f"Unexpected schema {schema}")

    llm = MockStructuredLLM(handler)
    ctrl = SubrogationController(llm=llm, db=SubrogationDB(tmp_path / "search.db"))

    claim = _base_claim()
    fir_text = "Police FIR: Vehicle MH14CD5678 reversed negligently into parked MH12AB1234 near gate."
    outcome = ctrl.start_claim(claim, extra_text_docs=[("fir.txt", fir_text)])

    assert not outcome.interrupted
    assert outcome.result is not None
    assert outcome.result.decision == "yes"
    assert outcome.result.recoverable_amount == 40000.0
    assert outcome.result.insurer_recovery == 38000.0
    assert outcome.result.customer_deductible_refund == 2000.0
    assert outcome.result.evidence[0].verified is True
    assert "MH14CD5678" in outcome.result.evidence[0].quote
    assert outcome.result.guidewire_payload is not None
    assert outcome.result.guidewire_payload.totalDemandAmountINR == 40000.0

    # Verify PII never leaked into any LLM call
    for _, content in llm.calls:
        assert "Aarav Sharma" not in content
        assert "9876543210" not in content
        assert "MH12AB1234" not in content
        assert "MH14CD5678" not in content

    # Verify draft letter is masked until restore_letter is called
    assert "[INSURED_PERSON]" in outcome.result.draft_letter_masked
    assert "Aarav Sharma" not in outcome.result.draft_letter_masked
    restored = ctrl.restore_letter(claim.claim_id, outcome.result.draft_letter_masked)
    assert "Aarav Sharma" in restored
    assert "MH12AB1234" in restored


def test_hitl_interrupt_and_resume_completes_claim(tmp_path: Path) -> None:
    def handler(schema, user_content, call_idx):
        if schema is ExtractedFacts:
            return ExtractedFacts(
                incident_summary="[THIRD_PARTY_VEHICLE] rear-ended [INSURED_VEHICLE].",
                third_party_vehicle_present=True,
                missing_fields=["third_party_insurer"],
            )
        if schema is InvestigationAction:
            if "Human Follow-up Answer Provided: None" in user_content:
                return InvestigationAction(
                    action="ask_human",
                    questions_for_human=["What is the third-party insurer name?"],
                    reason="Missing adverse insurer.",
                )
            return InvestigationAction(
                action="proceed_to_assessment",
                reason="Human provided adverse insurer.",
            )
        if schema is LiabilityAssessment:
            return LiabilityAssessment(
                decision="yes",
                other_party_fault_percent=100,
                rule_id="REAR_END_COLLISION",
                rule_citation="Regulation 17 (Following Distance)",
                reasoning="Rear-end impact while insured was stopped.",
                evidence=[
                    EvidenceQuote(
                        document="adjuster_notes.txt",
                        page=1,
                        quote="stopped at signal when [THIRD_PARTY_VEHICLE] hit from behind",
                    )
                ],
            )
        if schema is OpponentReview:
            return OpponentReview(objections=[], summary="No objections.")
        raise AssertionError(f"Unexpected schema {schema}")

    llm = MockStructuredLLM(handler)
    ctrl = SubrogationController(llm=llm, db=SubrogationDB(tmp_path / "hitl.db"))

    claim = _base_claim(
        other_insurer=None,
        adjuster_notes="[INSURED_VEHICLE] was stopped at signal when MH14CD5678 hit from behind.",
    )
    paused = ctrl.start_claim(claim)
    assert paused.interrupted is True
    assert "third-party insurer" in paused.questions[0].lower()

    resumed = ctrl.resume_claim(claim.claim_id, "Adverse insurer is Apex Regional Non-Signatory.")
    assert resumed.interrupted is False
    assert resumed.result is not None
    assert resumed.result.decision == "yes"
    assert resumed.result.rule_id == "REAR_END_COLLISION"


def test_hallucinated_quote_forces_unclear_and_zero_payout(tmp_path: Path) -> None:
    def handler(schema, user_content, call_idx):
        if schema is ExtractedFacts:
            return ExtractedFacts(incident_summary="Collision reported.")
        if schema is InvestigationAction:
            return InvestigationAction(action="proceed_to_assessment", reason="Ready.")
        if schema is LiabilityAssessment:
            return LiabilityAssessment(
                decision="yes",
                other_party_fault_percent=100,
                rule_id="WRONG_SIDE_OR_SIGNAL_VIOLATION",
                rule_citation="MV Act s.184",
                reasoning="Fabricated claim.",
                evidence=[
                    EvidenceQuote(
                        document="adjuster_notes.txt",
                        page=1,
                        quote="This sentence does not exist anywhere in the claim documents.",
                    )
                ],
            )
        raise AssertionError(f"Unexpected schema {schema}")

    llm = MockStructuredLLM(handler)
    ctrl = SubrogationController(llm=llm, db=SubrogationDB(tmp_path / "halluc.db"))
    outcome = ctrl.start_claim(_base_claim())

    assert outcome.result is not None
    assert outcome.result.decision == "unclear"
    assert outcome.result.recoverable_amount == 0.0
    assert outcome.result.evidence[0].verified is False
    assert outcome.result.conflicts


def test_investigation_loop_caps_at_three_rounds(tmp_path: Path) -> None:
    def handler(schema, user_content, call_idx):
        if schema is ExtractedFacts:
            return ExtractedFacts(incident_summary="Collision", missing_fields=["extra_detail"])
        if schema is InvestigationAction:
            return InvestigationAction(
                action="search_documents",
                keywords=["collision"],
                reason="Keep searching.",
            )
        if schema is LiabilityAssessment:
            return LiabilityAssessment(
                decision="unclear",
                other_party_fault_percent=0,
                rule_id="CONFLICTING_OR_INSUFFICIENT_EVIDENCE",
                rule_citation="Human Review Required",
                reasoning="Insufficient evidence after 3 rounds.",
                evidence=[],
            )
        raise AssertionError(f"Unexpected schema {schema}")

    llm = MockStructuredLLM(handler)
    ctrl = SubrogationController(llm=llm, db=SubrogationDB(tmp_path / "cap.db"))
    docs = [(f"doc{i}.txt", f"collision page {i}") for i in range(1, 11)]
    outcome = ctrl.start_claim(_base_claim(), extra_text_docs=docs)

    assert not outcome.interrupted
    assert outcome.result is not None
    search_steps = [t for t in outcome.trace if t["step"].startswith("search_documents_round_")]
    assert len(search_steps) == 3
    assert any("Reached max 3 investigation rounds" in t["detail"] for t in outcome.trace)
