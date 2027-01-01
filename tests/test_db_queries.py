"""Unit tests for read-only SubrogationDB query and dashboard summary methods."""

from __future__ import annotations

from pathlib import Path

from db.database import SubrogationDB


def _seed_sample_runs(db: SubrogationDB) -> None:
    # 1. CLM-A: run twice, latest run is awaiting_review with YES 40,000
    db.upsert_claim("CLM-A", "2026-11-12", "POL-A", "awaiting_review", {"claim_id": "CLM-A", "insured_name": "Aarav"})
    db.add_document_page("CLM-A", "adjuster_notes.txt", 1, "old notes")
    db.add_document_page("CLM-A", "old_doc.pdf", 1, "old pdf")
    db.save_decision("CLM-A", "unclear", 0, 0.0, "CONFLICTING_OR_INSUFFICIENT_EVIDENCE", {"decision": "unclear"})

    # Second (latest) run for CLM-A
    db.add_document_page("CLM-A", "adjuster_notes.txt", 1, "new notes [INSURED_PERSON]")
    db.add_document_page("CLM-A", "fir.pdf", 1, "new fir")
    db.save_decision(
        "CLM-A",
        "yes",
        100,
        40000.0,
        "PARKED_VEHICLE_HIT",
        {"decision": "yes", "knock_for_knock_blocked": False},
    )

    # 2. CLM-B: approved YES 25,000
    db.upsert_claim("CLM-B", "2026-11-14", "POL-B", "approved", {"claim_id": "CLM-B", "insured_name": "Priya"})
    db.save_decision(
        "CLM-B",
        "yes",
        100,
        25000.0,
        "REAR_END_COLLISION",
        {"decision": "yes", "knock_for_knock_blocked": False},
        human_action="approve",
    )

    # 3. CLM-C: Knock-for-Knock blocked (awaiting_review, NO)
    db.upsert_claim("CLM-C", "2026-11-16", "POL-C", "awaiting_review", {"claim_id": "CLM-C", "insured_name": "Rohan"})
    db.save_decision(
        "CLM-C",
        "no",
        0,
        0.0,
        "KFK_SIGNATORY_BLOCKED",
        {"decision": "no", "knock_for_knock_blocked": True},
    )

    # 4. CLM-D: previously had a decision, then re-run and currently paused at awaiting_human_info
    db.upsert_claim("CLM-D", "2026-11-18", "POL-D", "awaiting_human_info", {"claim_id": "CLM-D", "insured_name": "Sneha"})
    db.save_decision("CLM-D", "yes", 100, 15000.0, "REAR_END_COLLISION", {"decision": "yes"})


def test_read_queries_use_latest_run_only(tmp_path: Path) -> None:
    db = SubrogationDB(tmp_path / "queries.db")
    _seed_sample_runs(db)

    claim_a = db.get_claim("CLM-A")
    assert claim_a is not None
    assert claim_a["payload"]["insured_name"] == "Aarav"
    assert db.get_claim("DOES-NOT-EXIST") is None

    latest_a = db.get_latest_decision("CLM-A")
    assert latest_a is not None
    assert latest_a["decision"] == "yes"
    assert latest_a["recoverable_amount"] == 40000.0

    # Latest documents batch starts at the latest adjuster_notes.txt
    docs_a = db.get_claim_documents("CLM-A")
    assert [d["document_name"] for d in docs_a] == ["adjuster_notes.txt", "fir.pdf"]
    assert docs_a[0]["masked_text"] == "new notes [INSURED_PERSON]"

    # Dashboard counts each claim once, using its latest run
    summary = db.get_dashboard_summary()
    assert summary["claims_reviewed"] == 4
    assert summary["awaiting_action"] == 3  # CLM-A (awaiting_review), CLM-C (awaiting_review), CLM-D (awaiting_human_info)
    assert summary["potential_recovery_amount"] == 40000.0  # Only CLM-A; CLM-D is paused so stale 15k is ignored
    assert summary["approved_recovery_amount"] == 25000.0   # Only CLM-B
    assert summary["blocked_by_kfk"] == 1
    assert summary["decision_counts"] == {
        "yes": 2,
        "no": 1,
        "unclear": 0,
        "awaiting_human_info": 1,
    }


def test_empty_dashboard_summary(tmp_path: Path) -> None:
    db = SubrogationDB(tmp_path / "empty.db")
    summary = db.get_dashboard_summary()
    assert summary["claims_reviewed"] == 0
    assert summary["awaiting_action"] == 0
    assert summary["potential_recovery_amount"] == 0.0
    assert summary["approved_recovery_amount"] == 0.0
    assert summary["blocked_by_kfk"] == 0


def test_user_registration_and_authentication(tmp_path: Path) -> None:
    db = SubrogationDB(tmp_path / "users.db")
    # Fresh database has no pre-seeded default account
    assert db.has_users() is False
    assert db.authenticate_user("anyone", "somepass123") is None

    # Register first user on fresh database and verify duplicate rejection
    ok, _ = db.register_user("arjun", "secret123", role="Senior Claims Adjuster")
    assert ok is True
    assert db.has_users() is True
    dup_ok, _ = db.register_user("arjun", "secret123")
    assert dup_ok is False

    assert db.authenticate_user("arjun", "wrongpass") is None
    auth = db.authenticate_user("arjun", "secret123")
    assert auth is not None
    assert auth["username"] == "arjun"
    assert auth["role"] == "Senior Claims Adjuster"

    db.update_user_role("arjun", "Subrogation Specialist")
    updated = db.authenticate_user("arjun", "secret123")
    assert updated is not None
    assert updated["role"] == "Subrogation Specialist"
