"""Tests for Excel/CSV bulk import, strict validation, duplicate/change tracking, and quota guards."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Type, TypeVar

from pydantic import BaseModel

from agent.prompts import InvestigationAction
from agent.schemas import ExtractedFacts, LiabilityAssessment
from data.generate_import_samples import (
    generate_live_10_claim_pack,
    generate_offline_demo_pack,
)
from db.database import SubrogationDB
from integrations.importer import (
    build_excel_template_bytes,
    map_row_headers,
    process_import_batch,
    read_excel_or_csv,
    validate_import_rows,
)

T = TypeVar("T", bound=BaseModel)


class _QuotaAfterOneLLM:
    """Succeeds on first claim, then raises 429 RESOURCE_EXHAUSTED on second."""

    def __init__(self) -> None:
        self.claim_count = 0

    def generate_structured(
        self,
        system_instruction: str,
        user_content: str,
        response_schema: Type[T],
        max_retries: int = 2,
    ) -> T:
        if "IMP-LIVE-002" in user_content or self.claim_count >= 1:
            if response_schema is ExtractedFacts:
                raise RuntimeError("429 RESOURCE_EXHAUSTED: Gemini quota exceeded")

        if response_schema is ExtractedFacts:
            self.claim_count += 1
            return ExtractedFacts(incident_summary="Crash", missing_fields=[])  # type: ignore[return-value]
        if response_schema is InvestigationAction:
            return InvestigationAction(action="proceed_to_assessment", reason="Ready")  # type: ignore[return-value]
        if response_schema is LiabilityAssessment:
            return LiabilityAssessment(
                decision="no",
                other_party_fault_percent=0,
                rule_id="INSURED_AT_FAULT_OR_ACT_OF_GOD",
                rule_citation="No TP fault",
                reasoning="Single-vehicle or no recovery.",
                evidence=[],
            )  # type: ignore[return-value]
        raise AssertionError("Unexpected schema")


class _FailOnceThenPassLLM:
    """Fails with generic error on first call, succeeds on subsequent run."""

    def __init__(self, fail: bool) -> None:
        self.fail = fail

    def generate_structured(
        self,
        system_instruction: str,
        user_content: str,
        response_schema: Type[T],
        max_retries: int = 2,
    ) -> T:
        if self.fail:
            raise ValueError("Transient parse error")
        if response_schema is ExtractedFacts:
            return ExtractedFacts(incident_summary="Crash", missing_fields=[])  # type: ignore[return-value]
        if response_schema is InvestigationAction:
            return InvestigationAction(action="proceed_to_assessment", reason="Ready")  # type: ignore[return-value]
        if response_schema is LiabilityAssessment:
            return LiabilityAssessment(
                decision="no",
                other_party_fault_percent=0,
                rule_id="INSURED_AT_FAULT_OR_ACT_OF_GOD",
                rule_citation="No TP fault",
                reasoning="No recovery.",
                evidence=[],
            )  # type: ignore[return-value]
        raise AssertionError("Unexpected schema")


def _load_folder_bytes(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}


def test_excel_template_and_column_mapping() -> None:
    xlsx_bytes = build_excel_template_bytes()
    rows = read_excel_or_csv(xlsx_bytes, "template.xlsx")
    assert len(rows) == 1
    assert rows[0]["claim_id"] == "CLM-101"

    mapped = map_row_headers(
        {
            "Claim ID": "CLM-200",
            "Date of Loss": datetime(2026, 11, 15),
            "Policy No": "POL-200",
            "Customer Name": "Test User",
            "Vehicle No": "MH12XX0001",
            "Insured Insurer": "Insurer A",
            "Insured Cover": "Third-party only",
            "Insured KFK Signatory": "No",
            "Insurer Paid (INR)": "₹12,500.50",
            "Customer Deductible": "INR 1,000",
            "FNOL Notes": "Rear collision",
            "Police Report File": "fir.pdf",
            "Repair Invoice File": "inv.pdf",
        }
    )
    assert mapped["claim_id"] == "CLM-200"
    assert mapped["insurer_paid"] == "₹12,500.50"
    assert mapped["document_files"] == "fir.pdf, inv.pdf"


def test_live_10_claim_pack_validation_and_bad_rows(tmp_path: Path) -> None:
    xlsx_path, csv_path, docs_dir = generate_live_10_claim_pack(tmp_path / "samples")
    docs_map = _load_folder_bytes(docs_dir)
    db = SubrogationDB(tmp_path / "db.sqlite")

    xlsx_rows = read_excel_or_csv(xlsx_path.read_bytes(), xlsx_path.name)
    csv_rows = read_excel_or_csv(csv_path.read_bytes(), csv_path.name)
    assert len(xlsx_rows) == 10
    assert len(csv_rows) == 10

    validated = validate_import_rows(xlsx_rows, docs_map, db)
    valid = [r for r in validated if r.status == "valid_new"]
    invalid = [r for r in validated if r.status == "invalid"]
    assert len(valid) == 7
    assert len(invalid) == 3

    # Verify specific error reasons without guessing
    bad1, bad2, bad3 = invalid
    assert any("loss_date" in e for e in bad1.errors)
    assert any("insured_name" in e for e in bad1.errors)
    assert any("insured_kfk_signatory" in e for e in bad2.errors)
    assert any("insurer_paid" in e for e in bad2.errors)
    assert any("Missing uploaded document" in e for e in bad3.errors)


def test_offline_demo_5_pack_simulator_exact_match_and_paused_status(tmp_path: Path) -> None:
    xlsx_path, _, docs_dir = generate_offline_demo_pack(tmp_path / "offline")
    docs_map = _load_folder_bytes(docs_dir)
    db = SubrogationDB(tmp_path / "offline.db")

    rows = read_excel_or_csv(xlsx_path.read_bytes(), xlsx_path.name)
    validated = validate_import_rows(rows, docs_map, db)
    assert len(validated) == 5
    assert all(r.status == "valid_new" for r in validated)

    batch_res, _ = process_import_batch(
        validated,
        docs_map,
        db,
        simulator_mode=True,
        max_batch_size=5,
    )
    by_id = {r.claim_id: r for r in batch_res}
    assert by_id["CLM-DEMO-01"].outcome_status == "Processed"
    assert by_id["CLM-DEMO-01"].decision == "YES"
    assert by_id["CLM-DEMO-02"].outcome_status == "Processed"
    assert by_id["CLM-DEMO-02"].decision == "NO"
    assert by_id["CLM-DEMO-04"].outcome_status == "Paused (Requires action)"
    assert db.get_claim("CLM-DEMO-04")["status"] == "awaiting_human_info"
    assert db.get_import_fingerprint("CLM-DEMO-04") is not None

    # Re-importing same unchanged file skips all 5 even on a fresh DB instance (simulating restart)
    db_restarted = SubrogationDB(tmp_path / "offline.db")
    revalidated = validate_import_rows(rows, docs_map, db_restarted)
    assert all(r.status == "skip_unchanged" for r in revalidated)

    # Tampering with one field on CLM-DEMO-01 causes Simulator mode to reject it
    tampered_rows = [dict(rows[0])]
    tampered_rows[0]["insurer_paid"] = 99999
    tampered_val = validate_import_rows(tampered_rows, docs_map, db_restarted)
    assert tampered_val[0].status == "changed_in_progress"
    tampered_res, _ = process_import_batch(
        tampered_val,
        docs_map,
        db_restarted,
        simulator_mode=True,
        confirm_changed_in_progress=True,
    )
    assert tampered_res[0].outcome_status == "Rejected"


def test_changed_completed_claim_requires_separate_confirm_and_keeps_audit_history(tmp_path: Path) -> None:
    xlsx_path, _, docs_dir = generate_offline_demo_pack(tmp_path / "comp")
    docs_map = _load_folder_bytes(docs_dir)
    db = SubrogationDB(tmp_path / "comp.db")

    rows = read_excel_or_csv(xlsx_path.read_bytes(), xlsx_path.name)[:1]  # CLM-DEMO-01
    val1 = validate_import_rows(rows, docs_map, db)
    process_import_batch(val1, docs_map, db, simulator_mode=True, max_batch_size=5)

    # Mark CLM-DEMO-01 as approved
    dec = db.get_latest_decision("CLM-DEMO-01")
    assert dec is not None
    c_row = db.get_claim("CLM-DEMO-01")
    assert c_row is not None
    db.upsert_claim("CLM-DEMO-01", c_row["loss_date"], c_row["policy_number"], "approved", c_row["payload"])
    db.save_decision("CLM-DEMO-01", "yes", 100, 40000.0, "PARKED_VEHICLE_HIT", dec["result"], human_action="approve")
    old_audit_count = len(db.get_audit_trail("CLM-DEMO-01"))

    # Modify row notes -> flagged as changed_completed
    modified = [dict(rows[0])]
    modified[0]["adjuster_notes"] = "Updated note after approval."
    val2 = validate_import_rows(modified, docs_map, db)
    assert val2[0].status == "changed_completed"

    # Confirming only in-progress changes must NOT re-run a completed claim
    res_skip, _ = process_import_batch(
        val2,
        docs_map,
        db,
        simulator_mode=False,
        confirm_changed_in_progress=True,
        confirm_changed_completed=False,
        llm_override=_FailOnceThenPassLLM(fail=False),
    )
    assert res_skip[0].outcome_status == "Skipped (Needs confirmation)"

    # Confirming completed changes re-runs and preserves prior audit history
    res_rerun, _ = process_import_batch(
        val2,
        docs_map,
        db,
        simulator_mode=False,
        confirm_changed_completed=True,
        llm_override=_FailOnceThenPassLLM(fail=False),
    )
    assert res_rerun[0].outcome_status == "Processed"
    assert len(db.get_audit_trail("CLM-DEMO-01")) > old_audit_count


def test_quota_stop_and_failed_row_retry(tmp_path: Path) -> None:
    xlsx_path, _, docs_dir = generate_live_10_claim_pack(tmp_path / "quota")
    docs_map = _load_folder_bytes(docs_dir)
    db = SubrogationDB(tmp_path / "quota.db")

    rows = read_excel_or_csv(xlsx_path.read_bytes(), xlsx_path.name)
    # Pick IMP-LIVE-001, IMP-LIVE-003, IMP-LIVE-004 (all require LLM; 002 is KFK short-circuit)
    subset = [r for r in rows if r["claim_id"] in ("IMP-LIVE-001", "IMP-LIVE-003", "IMP-LIVE-004")]
    val = validate_import_rows(subset, docs_map, db)

    res, _ = process_import_batch(
        val,
        docs_map,
        db,
        simulator_mode=False,
        max_batch_size=5,
        llm_override=_QuotaAfterOneLLM(),
    )
    by_id = {r.claim_id: r for r in res}
    assert by_id["IMP-LIVE-001"].outcome_status == "Processed"
    assert by_id["IMP-LIVE-003"].outcome_status == "Failed (Quota / Rate Limit)"
    assert by_id["IMP-LIVE-004"].outcome_status == "Not processed"
    # Fingerprints saved ONLY for IMP-LIVE-001
    assert db.get_import_fingerprint("IMP-LIVE-001") is not None
    assert db.get_import_fingerprint("IMP-LIVE-003") is None
    assert db.get_import_fingerprint("IMP-LIVE-004") is None

    # Failed row can be retried cleanly
    val_retry = validate_import_rows(subset, docs_map, db)
    retry_map = {r.claim_id: r.status for r in val_retry}
    assert retry_map["IMP-LIVE-001"] == "skip_unchanged"
    assert retry_map["IMP-LIVE-003"] == "valid_new"
    assert retry_map["IMP-LIVE-004"] == "valid_new"


def test_google_sheets_readonly_sync_mocked(tmp_path: Path, monkeypatch) -> None:
    import gspread
    from google.oauth2.service_account import Credentials
    from integrations.sheets_client import READONLY_SHEETS_SCOPE, fetch_claims_from_google_sheet

    fake_creds_file = tmp_path / "sa.json"
    fake_creds_file.write_text("{}", encoding="utf-8")

    captured_scopes: list[str] = []

    class _FakeWorksheet:
        def get_all_values(self):
            return [
                ["Claim ID", "Loss Date", "Policy Number", "Insured Name", "Insured Vehicle",
                 "Insured Insurer", "Insured Cover Type", "Insured KFK Signatory",
                 "Insurer Paid", "Deductible", "Adjuster Notes", "Document Files"],
                ["GS-001", "2026-11-12", "POL-GS-1", "Ravi Rao", "KA01AA1111",
                 "Bharati Motor General", "Comprehensive", "Yes",
                 "20000", "2000", "Parked vehicle hit.", "fir.pdf"],
            ]

    class _FakeSpreadsheet:
        def worksheet(self, name: str):
            assert name == "Sheet1"
            return _FakeWorksheet()

    class _FakeClient:
        def open_by_key(self, key: str):
            assert key == "sheet-123"
            return _FakeSpreadsheet()

    def _fake_from_sa(path: str, scopes: list[str]):
        captured_scopes.extend(scopes)
        return object()

    monkeypatch.setattr(Credentials, "from_service_account_file", staticmethod(_fake_from_sa))
    monkeypatch.setattr(gspread, "authorize", lambda creds: _FakeClient())

    rows = fetch_claims_from_google_sheet(
        creds_file=str(fake_creds_file),
        sheet_id="sheet-123",
        worksheet_name="Sheet1",
    )
    assert captured_scopes == READONLY_SHEETS_SCOPE
    assert len(rows) == 1
    assert rows[0]["claim_id"] == "GS-001"
    assert rows[0]["document_files"] == "fir.pdf"

