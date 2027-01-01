"""Unit tests for the Opponent check, missing-document rules, and worth-pursuing math."""

from __future__ import annotations

from pathlib import Path
from typing import Type, TypeVar

import pytest
from pydantic import BaseModel

from agent.controller import SubrogationController
from agent.prompts import InvestigationAction
from agent.schemas import (
    ClaimRecord,
    ClaimResult,
    EvidenceQuote,
    ExtractedFacts,
    LiabilityAssessment,
    OpponentObjection,
    OpponentReview,
)
from db.database import SubrogationDB
from tools.calculator import calculate_worth_pursuing

T = TypeVar("T", bound=BaseModel)


class _ScriptedLLM:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.schemas_called: list[str] = []

    def generate_structured(
        self,
        system_instruction: str,
        user_content: str,
        response_schema: Type[T],
        max_retries: int = 2,
    ) -> T:
        self.schemas_called.append(response_schema.__name__)
        return self.handler(response_schema, user_content)


def _sample_claim(**overrides) -> ClaimRecord:
    base = {
        "claim_id": "CLM-OPP-1",
        "loss_date": "2026-11-12",
        "policy_number": "POL-OPP-1",
        "insured_name": "Aarav Sharma",
        "insured_vehicle": "MH12AB1234",
        "insured_insurer": "Bharati Motor General",
        "insured_cover_type": "comprehensive",
        "insured_kfk_signatory": True,
        "other_vehicle": "MH14CD5678",
        "other_insurer": "Apex Regional Mutual (Non-Signatory)",
        "other_kfk_signatory": False,
        "other_cover_type": "third_party_only",
        "insurer_paid": 38000,
        "deductible": 2000,
        "adjuster_notes": "Insured parked MH12AB1234 outside gate; MH14CD5678 reversed into it.",
    }
    base.update(overrides)
    return ClaimRecord(**base)


def _yes_handler(opponent_fn, evidence_doc: str = "fir.txt", evidence_quote: str = "Vehicle [THIRD_PARTY_VEHICLE] reversed into parked [INSURED_VEHICLE]"):
    def _handle(schema, user_content):
        if schema is ExtractedFacts:
            return ExtractedFacts(incident_summary="Parked hit", missing_fields=[])
        if schema is InvestigationAction:
            if evidence_doc != "adjuster_notes.txt" and f"Currently Inspected Documents: ['adjuster_notes.txt']" in user_content and f"'{evidence_doc}'" in user_content:
                return InvestigationAction(action="search_documents", keywords=["reversed"], reason="Inspect doc")
            return InvestigationAction(action="proceed_to_assessment", reason="Ready")
        if schema is LiabilityAssessment:
            return LiabilityAssessment(
                decision="yes",
                other_party_fault_percent=100,
                rule_id="PARKED_VEHICLE_HIT",
                rule_citation="Regulation 22",
                reasoning="[THIRD_PARTY_VEHICLE] hit parked [INSURED_VEHICLE].",
                evidence=[EvidenceQuote(document=evidence_doc, page=1, quote=evidence_quote)],
            )
        if schema is OpponentReview:
            return opponent_fn(user_content)
        raise AssertionError(f"Unexpected schema {schema}")
    return _handle


def test_serious_supported_objection_turns_yes_to_unclear_preserves_initial_fault_and_clears_letter(tmp_path: Path) -> None:
    def opp(_):
        return OpponentReview(
            objections=[
                OpponentObjection(
                    text="FIR notes [INSURED_VEHICLE] was parked illegally in a no-parking zone without hazard lights.",
                    status="supported",
                    severity="serious",
                    document="fir.txt",
                    page=1,
                    quote="[INSURED_VEHICLE] was parked in a marked no-parking zone without lights",
                )
            ],
            summary="Contributory parking violation raised.",
        )

    llm = _ScriptedLLM(_yes_handler(opp))
    db = SubrogationDB(tmp_path / "serious.db")
    ctrl = SubrogationController(llm=llm, db=db)

    fir = (
        "Vehicle MH14CD5678 reversed into parked MH12AB1234. "
        "Note: MH12AB1234 was parked in a marked no-parking zone without lights."
    )
    out = ctrl.start_claim(_sample_claim(), extra_text_docs=[("fir.txt", fir)])
    res = out.result
    assert res is not None
    assert res.decision == "unclear"
    assert res.initial_decision == "yes"
    assert res.initial_fault_percent == 100
    assert res.other_party_fault_percent == 100  # Not masked as 0% fault
    assert res.recoverable_amount == 0.0
    assert res.draft_letter_masked == ""
    assert len(res.opponent_objections) == 1
    assert res.opponent_objections[0].quote_verified is True
    assert res.opponent_objections[0].status == "supported"

    trail = db.get_audit_trail("CLM-OPP-1")
    assert any(r["step_name"] == "opponent_check" for r in trail)
    assert any(r["step_name"] == "opponent_objection" for r in trail)


def test_minor_objection_keeps_yes_and_letter(tmp_path: Path) -> None:
    def opp(_):
        return OpponentReview(
            objections=[
                OpponentObjection(
                    text="Invoice omits paint shade code.",
                    status="supported",
                    severity="minor",
                    document="fir.txt",
                    page=1,
                    quote="Vehicle [THIRD_PARTY_VEHICLE] reversed into parked [INSURED_VEHICLE]",
                )
            ]
        )

    llm = _ScriptedLLM(_yes_handler(opp))
    ctrl = SubrogationController(llm=llm, db=SubrogationDB(tmp_path / "minor.db"))
    out = ctrl.start_claim(
        _sample_claim(),
        extra_text_docs=[("fir.txt", "Vehicle MH14CD5678 reversed into parked MH12AB1234.")],
    )
    res = out.result
    assert res is not None
    assert res.decision == "yes"
    assert res.recoverable_amount == 40000.0
    assert res.insurer_recovery == 38000.0
    assert res.draft_letter_masked != ""
    assert len(res.opponent_objections) == 1


def test_fake_quote_cannot_support_serious_objection(tmp_path: Path) -> None:
    def opp(_):
        return OpponentReview(
            objections=[
                OpponentObjection(
                    text="Claimant braked abruptly without tail lights.",
                    status="supported",
                    severity="serious",
                    document="fir.txt",
                    page=1,
                    quote="Fabricated quote that does not exist in FIR.",
                )
            ]
        )

    llm = _ScriptedLLM(_yes_handler(opp))
    ctrl = SubrogationController(llm=llm, db=SubrogationDB(tmp_path / "fake.db"))
    out = ctrl.start_claim(
        _sample_claim(),
        extra_text_docs=[("fir.txt", "Vehicle MH14CD5678 reversed into parked MH12AB1234.")],
    )
    res = out.result
    assert res is not None
    assert res.decision == "yes"
    assert res.opponent_objections[0].quote_verified is False
    assert res.opponent_objections[0].status == "not_supported"


def test_missing_fir_rules_with_and_without_uploaded_or_independent_evidence(tmp_path: Path) -> None:
    def opp_missing_fir(_):
        return OpponentReview(
            objections=[
                OpponentObjection(
                    text="Police FIR is missing to corroborate collision fault.",
                    status="not_established",
                    severity="serious",
                    missing_document=True,
                    missing_doc_type="fir",
                )
            ]
        )

    # 1. FIR WAS uploaded -> Python marks missing-FIR objection not_supported; YES remains
    llm1 = _ScriptedLLM(_yes_handler(opp_missing_fir, evidence_doc="fir.txt"))
    ctrl1 = SubrogationController(llm=llm1, db=SubrogationDB(tmp_path / "hasfir.db"))
    out1 = ctrl1.start_claim(
        _sample_claim(),
        extra_text_docs=[("fir.txt", "Vehicle MH14CD5678 reversed into parked MH12AB1234.")],
    )
    assert out1.result is not None
    assert out1.result.decision == "yes"
    assert out1.result.opponent_objections[0].status == "not_supported"

    # 2. FIR missing, verified independent witness_statement.txt establishes fault -> downgraded to minor; YES remains
    llm2 = _ScriptedLLM(
        _yes_handler(
            opp_missing_fir,
            evidence_doc="witness_statement.txt",
            evidence_quote="Witness saw [THIRD_PARTY_VEHICLE] reverse into parked [INSURED_VEHICLE]",
        )
    )
    ctrl2 = SubrogationController(llm=llm2, db=SubrogationDB(tmp_path / "witness.db"))
    out2 = ctrl2.start_claim(
        _sample_claim(),
        extra_text_docs=[("witness_statement.txt", "Witness saw MH14CD5678 reverse into parked MH12AB1234.")],
    )
    assert out2.result is not None
    assert out2.result.decision == "yes"
    assert out2.result.opponent_objections[0].severity == "minor"

    # 3. FIR missing and only self-reported adjuster_notes.txt exists -> stays serious; YES -> UNCLEAR
    llm3 = _ScriptedLLM(
        _yes_handler(
            opp_missing_fir,
            evidence_doc="adjuster_notes.txt",
            evidence_quote="[THIRD_PARTY_VEHICLE] reversed into it",
        )
    )
    ctrl3 = SubrogationController(llm=llm3, db=SubrogationDB(tmp_path / "nofir.db"))
    out3 = ctrl3.start_claim(_sample_claim())
    assert out3.result is not None
    assert out3.result.decision == "unclear"
    assert out3.result.initial_decision == "yes"
    assert out3.result.opponent_objections[0].severity == "serious"


def test_failed_opponent_call_marks_unclear_without_fake_objection_and_logs(tmp_path: Path) -> None:
    def opp_boom(_):
        raise RuntimeError("API timeout during Opponent step")

    llm = _ScriptedLLM(_yes_handler(opp_boom))
    db = SubrogationDB(tmp_path / "fail.db")
    ctrl = SubrogationController(llm=llm, db=db)

    out = ctrl.start_claim(
        _sample_claim(),
        extra_text_docs=[("fir.txt", "Vehicle MH14CD5678 reversed into parked MH12AB1234.")],
    )
    res = out.result
    assert res is not None
    assert res.decision == "unclear"
    assert res.initial_decision == "yes"
    assert res.initial_fault_percent == 100
    assert res.opponent_check_failed is True
    assert res.opponent_error is not None and "Check failed" in res.opponent_error
    assert res.opponent_objections == []
    assert res.draft_letter_masked == ""
    assert any(r["step_name"] == "opponent_check" and "Check failed" in r["result_summary"] for r in db.get_audit_trail("CLM-OPP-1"))


def test_kfk_blocked_claim_and_toggle_off_skip_opponent_check(tmp_path: Path) -> None:
    llm = _ScriptedLLM(_yes_handler(lambda _: OpponentReview()))
    ctrl = SubrogationController(llm=llm, db=SubrogationDB(tmp_path / "kfk.db"))

    # Blocked by KFK -> 0 LLM calls
    blocked = _sample_claim(other_kfk_signatory=True, other_insurer="Signatory B")
    out_blk = ctrl.start_claim(blocked)
    assert out_blk.result is not None
    assert out_blk.result.decision == "no"
    assert "OpponentReview" not in llm.schemas_called

    # Toggle off -> OpponentReview skipped even on YES
    out_off = ctrl.start_claim(
        _sample_claim(),
        extra_text_docs=[("fir.txt", "Vehicle MH14CD5678 reversed into parked MH12AB1234.")],
        enable_opponent_check=False,
    )
    assert out_off.result is not None
    assert out_off.result.decision == "yes"
    assert out_off.result.opponent_check_enabled is False
    assert "OpponentReview" not in llm.schemas_called


def test_worth_pursuing_uses_insurer_share_and_rejects_negative() -> None:
    blank = calculate_worth_pursuing(insurer_recovery_share=38000.0, estimated_pursuit_cost=None)
    assert blank.status_label == "Not calculated"
    assert blank.net_estimated_recovery is None

    worth = calculate_worth_pursuing(insurer_recovery_share=38000.0, estimated_pursuit_cost=5000.0)
    assert worth.net_estimated_recovery == 33000.0
    assert worth.worth_pursuing is True
    assert worth.status_label == "Worth pursuing"

    not_worth = calculate_worth_pursuing(insurer_recovery_share=38000.0, estimated_pursuit_cost=40000.0)
    assert not_worth.net_estimated_recovery == -2000.0
    assert not_worth.worth_pursuing is False
    assert not_worth.status_label == "Not worth pursuing"

    with pytest.raises(ValueError):
        calculate_worth_pursuing(insurer_recovery_share=38000.0, estimated_pursuit_cost=-100.0)


def test_legacy_saved_result_json_deserializes_cleanly() -> None:
    legacy_payload = {
        "claim_id": "CLM-OLD",
        "decision": "yes",
        "other_party_fault_percent": 100,
        "recoverable_amount": 40000.0,
        "insurer_recovery": 38000.0,
        "customer_deductible_refund": 2000.0,
        "rule_id": "PARKED_VEHICLE_HIT",
        "rule_citation": "Regulation 22",
        "knock_for_knock_blocked": False,
        "evidence": [],
        "missing_information": [],
        "status": "awaiting_review",
    }
    parsed = ClaimResult.model_validate(legacy_payload)
    assert parsed.opponent_check_enabled is True
    assert parsed.opponent_objections == []
    assert parsed.initial_decision is None
