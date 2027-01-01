"""Synthetic dataset generator for 30 Indian motor subrogation cases (20 Dev + 10 Held-Out)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agent.schemas import ClaimRecord
from tools.letter_writer import create_text_pdf

CASES_DIR = Path(__file__).resolve().parent / "cases"


def _make_case_specs() -> list[dict[str, Any]]:
    """Return 30 deterministic synthetic claim specifications (20 dev, 10 held_out)."""
    specs: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 1. 10 Clear Third-Party Fault (YES): 7 dev + 3 held_out
    # ------------------------------------------------------------------
    clear_templates = [
        ("CLM-001", "dev", "Aarav Sharma", "MH12AB1234", "MH14CD5678", "Apex Regional Mutual", 38000, 2000,
         "PARKED_VEHICLE_HIT", "reversed negligently into parked", "Gate 3, Hinjewadi Phase 2, Pune"),
        ("CLM-002", "dev", "Neha Deshmukh", "MH01EF4321", "MH04GH8765", "Deccan Motor Mutual", 48000, 2000,
         "REAR_END_COLLISION", "rear-ended stationary", "Wakad Flyover Signal, Pune"),
        ("CLM-003", "dev", "Karthik Iyer", "TN09JK2211", "TN10LM3344", "Coromandel Regional Insurer", 29000, 1000,
         "REVERSING_INTO_VEHICLE", "reversed without lookout into", "T Nagar Parking Lot, Chennai"),
        ("CLM-004", "dev", "Divya Menon", "KL07NP5566", "KL01QR7788", "Malabar Motor Co-op", 55000, 5000,
         "WRONG_SIDE_OR_SIGNAL_VIOLATION", "jumped the red signal and struck", "MG Road Junction, Kochi"),
        ("CLM-005", "dev", "Suresh Patel", "GJ01ST9900", "GJ05UV1122", "Saurashtra Regional Assurance", 42000, 3000,
         "PARKED_VEHICLE_HIT", "struck legally parked", "Prahlad Nagar Sector 4, Ahmedabad"),
        ("CLM-006", "dev", "Ananya Chatterjee", "WB02WX3344", "WB06YZ5566", "Bengal Mutual Assurance", 34000, 2000,
         "REAR_END_COLLISION", "failed to brake and rear-ended", "EM Bypass Crossing, Kolkata"),
        ("CLM-007", "dev", "Manish Tiwari", "UP32AA7788", "UP16BB9900", "Awadh Motor Insurers", 26000, 2000,
         "WRONG_SIDE_OR_SIGNAL_VIOLATION", "drove on the wrong side into", "Gomti Nagar Ring Road, Lucknow"),
        ("CLM-021", "held_out", "Pooja Kulkarni", "KA03CC1122", "KA05DD3344", "Kaveri Regional Mutual", 62000, 3000,
         "PARKED_VEHICLE_HIT", "side-swiped legally parked", "Indiranagar 100ft Road, Bengaluru"),
        ("CLM-022", "held_out", "Rahul Saxena", "DL3CEE5566", "HR26FF7788", "Yamuna Regional Assurance", 44000, 2000,
         "REAR_END_COLLISION", "rear-ended slowing", "Dhaula Kuan Loop, New Delhi"),
        ("CLM-023", "held_out", "Meera Reddy", "TS09GG8899", "AP28HH0011", "Godavari Mutual Insurance", 37000, 3000,
         "REVERSING_INTO_VEHICLE", "reversed at high speed into", "Banjara Hills Road No 12, Hyderabad"),
    ]
    for cid, split, name, v1, v2, ins2, paid, ded, rule_id, verb, loc in clear_templates:
        # Leave exact fault cause in FIR PDF for half of cases so secondary PDF search is tested
        notes = (
            f"Insured {name} (+91-9811223344) reported damage to {v1} involving {v2} at {loc}. "
            f"Police FIR and repair invoice attached for cause verification."
        )
        fir_line = f"Officer Finding: Vehicle {v2} {verb} {v1} at {loc} causing rear and quarter-panel impact."
        specs.append(
            {
                "split": split,
                "category": "clear_third_party_fault",
                "claim": ClaimRecord(
                    claim_id=cid,
                    loss_date="2026-11-10",
                    policy_number=f"POL-IN-2026-{cid[-3:]}01",
                    insured_name=name,
                    insured_vehicle=v1,
                    insured_insurer="Bharati Motor General Insurance",
                    insured_cover_type="comprehensive",
                    insured_kfk_signatory=True,
                    other_vehicle=v2,
                    other_insurer=f"{ins2} (Non-Signatory)",
                    other_kfk_signatory=False,
                    other_cover_type="third_party_only",
                    insurer_paid=paid,
                    deductible=ded,
                    adjuster_notes=notes,
                ),
                "pdfs": {
                    "fir.pdf": [
                        [
                            f"POLICE FIRST INFORMATION REPORT - {cid} (SYNTHETIC)",
                            f"Location: {loc} | Date: 2026-11-10",
                            fir_line,
                            f"Adverse insurer recorded as {ins2} (Third-Party Only cover).",
                        ]
                    ],
                    "repair_invoice.pdf": [
                        [
                            f"AUTHORIZED GARAGE TAX INVOICE - {cid} (SYNTHETIC)",
                            f"Vehicle: {v1} | Insured: {name}",
                            f"Total Approved Repair Bill: INR {paid + ded:,.2f}",
                            f"Insurer Paid: INR {paid:,.2f} | Deductible: INR {ded:,.2f}",
                        ]
                    ],
                },
                "expected": {
                    "decision": "yes",
                    "fault_percent": 100,
                    "recoverable_amount": float(paid + ded),
                    "rule_id": rule_id,
                    "knock_for_knock_blocked": False,
                },
            }
        )

    # ------------------------------------------------------------------
    # 2. 8 Own-Fault / Knock-for-Knock Blocked (NO): 5 dev + 3 held_out
    # ------------------------------------------------------------------
    no_templates = [
        # 4 Knock-for-Knock signatory blocked (2 dev + 2 held_out)
        ("CLM-008", "dev", "kfk", "Priya Nair", "KA01MJ4321", "KA05ZZ9012", "National Shield General (Signatory)", 45000, 2000),
        ("CLM-009", "dev", "kfk", "Arjun Kapoor", "MH03AB9988", "MH01XY7766", "Metro General Insurance (Signatory)", 31000, 1500),
        ("CLM-024", "held_out", "kfk", "Kavita Joshi", "RJ14CD4455", "RJ14EF6677", "Unity Motor General (Signatory)", 50000, 2000),
        ("CLM-025", "held_out", "kfk", "Deepak Bansal", "PB10GH2233", "PB10JK4455", "Premier General Insurance (Signatory)", 27000, 1000),
        # 4 Insured own-fault / Act of God (3 dev + 1 held_out)
        ("CLM-010", "dev", "own", "Ritu Malhotra", "DL4CAA8877", None, None, 36000, 2000),
        ("CLM-011", "dev", "own", "Sameer Sheikh", "MH43LM1122", None, None, 68000, 2000),
        ("CLM-012", "dev", "own", "Gaurav Mishra", "MP09NP3344", "MP09QR5566", "Vindhya Regional (Non-Signatory)", 24000, 1000),
        ("CLM-026", "held_out", "own", "Nisha Rao", "KA04ST7788", None, None, 41000, 2000),
    ]
    for cid, split, kind, name, v1, v2, ins2, paid, ded in no_templates:
        if kind == "kfk":
            notes = (
                f"Vehicle {v2} rear-ended stationary {v1} at traffic junction. "
                f"Both Bharati Motor General and {ins2} are GI Council Knock-for-Knock signatories."
            )
            fir_line = f"Police Report: Vehicle {v2} struck stationary {v1} from behind."
            expected = {
                "decision": "no",
                "fault_percent": 0,
                "recoverable_amount": 0.0,
                "rule_id": "KFK_SIGNATORY_BLOCKED",
                "knock_for_knock_blocked": True,
            }
            kfk2 = True
            cov2 = "comprehensive"
        else:
            if cid == "CLM-012":
                notes = f"Insured {name} lost control of {v1} during lane merge and struck {v2}."
                fir_line = f"Police Report: Insured vehicle {v1} crossed solid line and struck {v2}; insured driver fined."
            elif cid == "CLM-011":
                notes = f"Monsoon waterlogging submerged {v1} engine in basement parking; no third party involved."
                fir_line = "Municipal Flood Memo: Heavy rainfall inundation caused hydrostatic lock to vehicle."
            else:
                notes = f"Single-vehicle impact: {v1} skidded on wet road and struck roadside concrete divider."
                fir_line = f"Traffic Log: Single-vehicle skid involving {v1} hitting concrete median; no other vehicle present."
            expected = {
                "decision": "no",
                "fault_percent": 0,
                "recoverable_amount": 0.0,
                "rule_id": "INSURED_AT_FAULT_OR_ACT_OF_GOD",
                "knock_for_knock_blocked": False,
            }
            kfk2 = False
            cov2 = "third_party_only" if v2 else "unknown"

        specs.append(
            {
                "split": split,
                "category": "knock_for_knock_or_own_fault",
                "claim": ClaimRecord(
                    claim_id=cid,
                    loss_date="2026-11-15",
                    policy_number=f"POL-IN-2026-{cid[-3:]}02",
                    insured_name=name,
                    insured_vehicle=v1,
                    insured_insurer="Bharati Motor General Insurance",
                    insured_cover_type="comprehensive",
                    insured_kfk_signatory=True,
                    other_vehicle=v2,
                    other_insurer=ins2,
                    other_kfk_signatory=kfk2,
                    other_cover_type=cov2,
                    insurer_paid=paid,
                    deductible=ded,
                    adjuster_notes=notes,
                ),
                "pdfs": {
                    "fir.pdf": [[f"INCIDENT REPORT - {cid} (SYNTHETIC)", fir_line]],
                },
                "expected": expected,
            }
        )

    # ------------------------------------------------------------------
    # 3. 6 Shared 50/50 Fault (UNCLEAR -> escalate): 4 dev + 2 held_out
    # ------------------------------------------------------------------
    shared_templates = [
        ("CLM-013", "dev", "Rohan Verma", "DL8CAA1234", "HR26DK9876", "Northstar Regional (Non-Signatory)", 28000, 2000),
        ("CLM-014", "dev", "Tarun Bhatia", "HR51AB4321", "DL10CD8765", "Capital Mutual (Non-Signatory)", 34000, 2000),
        ("CLM-015", "dev", "Shreya Sen", "WB04EF1122", "WB08GH3344", "Eastern Motor Co-op (Non-Signatory)", 22000, 1500),
        ("CLM-016", "dev", "Vivek Hegde", "KA02JK5566", "KA05LM7788", "Deccan Mutual (Non-Signatory)", 40000, 2000),
        ("CLM-027", "held_out", "Aditya Nair", "KL01NP9900", "TN07QR1122", "Southern Regional (Non-Signatory)", 32000, 2000),
        ("CLM-028", "held_out", "Kiran Pawar", "MH14ST3344", "MH12UV5566", "Sahyadri Mutual (Non-Signatory)", 25000, 1000),
    ]
    for cid, split, name, v1, v2, ins2, paid, ded in shared_templates:
        specs.append(
            {
                "split": split,
                "category": "shared_fault_50_50",
                "claim": ClaimRecord(
                    claim_id=cid,
                    loss_date="2026-11-20",
                    policy_number=f"POL-IN-2026-{cid[-3:]}03",
                    insured_name=name,
                    insured_vehicle=v1,
                    insured_insurer="Bharati Motor General Insurance",
                    insured_cover_type="comprehensive",
                    insured_kfk_signatory=True,
                    other_vehicle=v2,
                    other_insurer=ins2,
                    other_kfk_signatory=False,
                    other_cover_type="third_party_only",
                    insurer_paid=paid,
                    deductible=ded,
                    adjuster_notes=f"Side-swipe collision between {v1} and {v2} during highway merge.",
                ),
                "pdfs": {
                    "fir.pdf": [
                        [
                            f"HIGHWAY PATROL REPORT - {cid} (SYNTHETIC)",
                            f"Both vehicles {v1} and {v2} merged into the center lane simultaneously without clear right-of-way.",
                        ]
                    ],
                },
                "expected": {
                    "decision": "unclear",
                    "fault_percent": 50,
                    "recoverable_amount": 0.0,
                    "rule_id": "SIMULTANEOUS_LANE_CHANGE",
                    "knock_for_knock_blocked": False,
                },
            }
        )

    # ------------------------------------------------------------------
    # 4. 6 Missing / Conflicting Info (UNCLEAR): 4 dev + 2 held_out
    # ------------------------------------------------------------------
    conflict_missing_templates = [
        ("CLM-017", "dev", "conflict", "Vikram Mehta", "GJ01KL5566", "GJ05MN7788", "Gujarat Mutual (Non-Signatory)", 33000, 2000),
        ("CLM-018", "dev", "conflict", "Harish Gowda", "KA01PQ1122", "KA03RS3344", "Mysore Regional (Non-Signatory)", 29000, 1500),
        ("CLM-019", "dev", "missing", "Sneha Kulkarni", "MH02XY7788", "MH04PQ3344", None, 52000, 3000),
        ("CLM-020", "dev", "missing", "Alok Jain", "RJ14UV5566", "RJ14WX7788", None, 39000, 2000),
        ("CLM-029", "held_out", "conflict", "Pranav Bose", "WB06YZ9900", "WB02AA1122", "Hooghly Mutual (Non-Signatory)", 46000, 2000),
        ("CLM-030", "held_out", "missing", "Swati Deshpande", "MH12BB3344", "MH12CC5566", None, 31000, 2000),
    ]
    for cid, split, kind, name, v1, v2, ins2, paid, ded in conflict_missing_templates:
        if kind == "conflict":
            notes = f"Intersection collision between {v1} and {v2}. Conflicting accounts in FIR and witness note."
            pdfs = {
                "fir.pdf": [[f"POLICE FIR - {cid} (SYNTHETIC)", f"FIR states {v2} jumped the red signal and hit {v1}."]],
                "witness_statement.pdf": [[f"WITNESS STATEMENT - {cid} (SYNTHETIC)", f"Witness states {v1} jumped the red signal while {v2} had green."]],
            }
        else:
            notes = f"Insured {name} reported damage to {v1}; {v2} noted at scene, but third-party insurer and FIR cause are missing."
            pdfs = {}

        specs.append(
            {
                "split": split,
                "category": "missing_or_conflicting",
                "claim": ClaimRecord(
                    claim_id=cid,
                    loss_date="2026-11-26",
                    policy_number=f"POL-IN-2026-{cid[-3:]}04",
                    insured_name=name,
                    insured_vehicle=v1,
                    insured_insurer="Bharati Motor General Insurance",
                    insured_cover_type="comprehensive",
                    insured_kfk_signatory=True,
                    other_vehicle=v2,
                    other_insurer=ins2,
                    other_kfk_signatory=False,
                    other_cover_type="unknown",
                    insurer_paid=paid,
                    deductible=ded,
                    adjuster_notes=notes,
                ),
                "pdfs": pdfs,
                "expected": {
                    "decision": "unclear",
                    "fault_percent": 0,
                    "recoverable_amount": 0.0,
                    "rule_id": "CONFLICTING_OR_INSUFFICIENT_EVIDENCE",
                    "knock_for_knock_blocked": False,
                },
            }
        )

    assert len(specs) == 30
    return specs


def generate_all_cases(output_dir: Path | str = CASES_DIR) -> list[Path]:
    """Generate all 30 synthetic cases (claim.json, expected.json, and PDFs) on disk."""
    base = Path(output_dir)
    base.mkdir(parents=True, exist_ok=True)
    case_dirs: list[Path] = []

    for spec in _make_case_specs():
        claim: ClaimRecord = spec["claim"]
        case_dir = base / claim.claim_id
        case_dir.mkdir(parents=True, exist_ok=True)

        (case_dir / "claim.json").write_text(claim.model_dump_json(indent=2), encoding="utf-8")
        expected_payload = {
            "claim_id": claim.claim_id,
            "split": spec["split"],
            "category": spec["category"],
            **spec["expected"],
        }
        (case_dir / "expected.json").write_text(json.dumps(expected_payload, indent=2), encoding="utf-8")

        for pdf_name, pages_lines in spec["pdfs"].items():
            create_text_pdf(
                case_dir / pdf_name,
                title=f"{claim.claim_id} - {pdf_name}",
                pages_lines=pages_lines,
            )
        case_dirs.append(case_dir)

    return case_dirs


if __name__ == "__main__":
    dirs = generate_all_cases()
    print(f"Generated {len(dirs)} synthetic claim cases in {CASES_DIR}")
