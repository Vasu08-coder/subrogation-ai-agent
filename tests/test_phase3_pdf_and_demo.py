"""Phase 3 tests: ReportLab PDF demand letter export and 1-click demo cases."""

from __future__ import annotations

from pathlib import Path

from agent.controller import SubrogationController
from data.demo_loader import (
    DEMO_SPECS,
    OfflineDemoSimulatorLLM,
    ensure_demo_case_files,
)
from db.database import SubrogationDB
from tools.letter_writer import save_demand_letter_pdf
from tools.pdf_reader import read_pdf_pages


def test_demo_cases_generate_readable_pdfs_and_expected_outcomes(tmp_path: Path) -> None:
    labels = list(DEMO_SPECS.keys())
    ctrl = SubrogationController(llm=OfflineDemoSimulatorLLM(), db=SubrogationDB(tmp_path / "demo.db"))

    # 1. Clear parked-car hit -> YES, INR 40,000
    c1, p1 = ensure_demo_case_files(labels[0])
    out1 = ctrl.start_claim(c1, document_paths=p1)
    assert not out1.interrupted
    assert out1.result is not None
    assert out1.result.decision == "yes"
    assert out1.result.recoverable_amount == 40000.0
    assert out1.result.evidence[0].verified is True

    # Export ReportLab PDF with restored PII and verify pdfplumber reads it back
    restored_letter = ctrl.restore_letter(c1.claim_id, out1.result.draft_letter_masked)
    pdf_out = save_demand_letter_pdf(tmp_path / "demand_CLM-DEMO-01.pdf", restored_letter, out1.result)
    pages = read_pdf_pages(pdf_out)
    full_pdf_text = "\n".join(p.text for p in pages)
    assert "Aarav Sharma" in full_pdf_text
    assert "MH12AB1234" in full_pdf_text
    assert "40,000.00" in full_pdf_text

    # 2. Knock-for-Knock -> NO
    c2, p2 = ensure_demo_case_files(labels[1])
    out2 = ctrl.start_claim(c2, document_paths=p2)
    assert out2.result is not None
    assert out2.result.decision == "no"
    assert out2.result.knock_for_knock_blocked is True

    # 3. Simultaneous lane change -> UNCLEAR (50%)
    c3, p3 = ensure_demo_case_files(labels[2])
    out3 = ctrl.start_claim(c3, document_paths=p3)
    assert out3.result is not None
    assert out3.result.decision == "unclear"
    assert out3.result.other_party_fault_percent == 50
    assert out3.result.recoverable_amount == 0.0

    # 4. Missing info -> Interrupt -> Resume -> YES
    c4, p4 = ensure_demo_case_files(labels[3])
    out4_paused = ctrl.start_claim(c4, document_paths=p4)
    assert out4_paused.interrupted is True
    out4_resumed = ctrl.resume_claim(c4.claim_id, "Adverse insurer is Regional Non-Signatory. MH04PQ3344 rear-ended us while stopped.")
    assert not out4_resumed.interrupted
    assert out4_resumed.result is not None
    assert out4_resumed.result.decision == "yes"

    # 5. Conflicting FIR vs Witness -> UNCLEAR
    c5, p5 = ensure_demo_case_files(labels[4])
    out5 = ctrl.start_claim(c5, document_paths=p5)
    assert out5.result is not None
    assert out5.result.decision == "unclear"
    assert out5.result.rule_id == "CONFLICTING_OR_INSUFFICIENT_EVIDENCE"
