"""Week 1 foundation unit tests (no live Gemini API key required)."""

from __future__ import annotations

from pathlib import Path

from agent.schemas import ClaimRecord
from db.database import SubrogationDB
from tools.calculator import calculate_recovery
from tools.masking import PIIMasker
from tools.pdf_reader import PageText, search_pages, verify_verbatim_quote
from tools.rules_loader import check_knock_for_knock, load_liability_rules


def test_pii_masker_masks_and_restores_locally() -> None:
    masker = PIIMasker()
    masker.register_known_entities(
        insured_name="Aarav Sharma",
        insured_vehicle="MH12AB1234",
        other_vehicle="MH14CD5678",
        policy_number="POL-IN-2026-88412",
    )
    raw = (
        "Insured Aarav Sharma (Phone: +91-9876543210, Email: aarav@example.com, "
        "DL: MH14 20180012345) parked MH12AB1234. Hit by MH14CD5678 under POL-IN-2026-88412.\n"
        "Address: 42 MG Road, Pune 411001"
    )
    masked = masker.mask(raw)

    assert "Aarav Sharma" not in masked
    assert "9876543210" not in masked
    assert "MH12AB1234" not in masked
    assert "MH14CD5678" not in masked
    assert "aarav@example.com" not in masked
    assert "POL-IN-2026-88412" not in masked
    assert "42 MG Road" not in masked
    assert "[INSURED_PERSON]" in masked
    assert "[INSURED_VEHICLE]" in masked
    assert "[THIRD_PARTY_VEHICLE]" in masked
    assert "[ADDRESS_1]" in masked

    restored = masker.restore(masked)
    assert restored == raw


def test_deterministic_calculator_includes_deductible_split() -> None:
    calc_full = calculate_recovery(insurer_paid=38000, deductible=2000, fault_percent=100)
    assert calc_full.total_recoverable == 40000.0
    assert calc_full.insurer_recovery == 38000.0
    assert calc_full.customer_deductible_refund == 2000.0

    calc_half = calculate_recovery(insurer_paid=38000, deductible=2000, fault_percent=50)
    assert calc_half.total_recoverable == 20000.0
    assert calc_half.insurer_recovery == 19000.0
    assert calc_half.customer_deductible_refund == 1000.0


def test_knock_for_knock_short_circuits_when_both_signatories() -> None:
    rules = load_liability_rules()
    blocked_claim = ClaimRecord(
        claim_id="CLM-KFK",
        loss_date="2026-11-12",
        policy_number="POL-1",
        insured_name="Priya Nair",
        insured_vehicle="KA01AB1111",
        insured_cover_type="comprehensive",
        insured_kfk_signatory=True,
        other_vehicle="KA01CD2222",
        other_insurer="Signatory Insurer B",
        other_kfk_signatory=True,
        insurer_paid=45000,
        deductible=2000,
    )
    res = check_knock_for_knock(blocked_claim, rules)
    assert res is not None
    assert res.decision == "no"
    assert res.knock_for_knock_blocked is True
    assert res.rule_id == "KFK_SIGNATORY_BLOCKED"

    eligible_claim = blocked_claim.model_copy(update={"other_kfk_signatory": False})
    assert check_knock_for_knock(eligible_claim, rules) is None


def test_verbatim_quote_verification_and_search() -> None:
    pages = [
        PageText(document="fir.pdf", page=1, text="Vehicle MH14CD5678 reversed negligently into parked MH12AB1234."),
        PageText(document="invoice.pdf", page=1, text="Rear bumper replacement INR 38000."),
    ]
    assert verify_verbatim_quote("reversed negligently into parked MH12AB1234", pages, document="fir.pdf", page=1)
    assert not verify_verbatim_quote("Vehicle jumped a red traffic signal", pages, document="fir.pdf", page=1)

    hits = search_pages(pages, ["reversed", "parked"])
    assert len(hits) == 1
    assert hits[0].document == "fir.pdf"


def test_sqlite_audit_log_roundtrip(tmp_path: Path) -> None:
    db = SubrogationDB(tmp_path / "test.db")
    db.upsert_claim("CLM-001", "2026-11-12", "POL-1", "awaiting_review", {"claim_id": "CLM-001"})
    db.log_audit("CLM-001", "pii_masking", "PIIMasker", "Masked 4 fields")
    db.log_audit("CLM-001", "human_review", "StreamlitUI", "Approved demand letter", human_action="approve")

    trail = db.get_audit_trail("CLM-001")
    assert len(trail) == 2
    assert trail[0]["step_name"] == "pii_masking"
    assert trail[1]["human_action"] == "approve"
