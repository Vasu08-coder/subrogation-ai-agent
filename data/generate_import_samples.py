"""Generate both sample import packs:
1. Offline Demo Pack (exact 5 built-in DEMO_SPECS cases + matching PDFs)
2. Live Gemini Synthetic Batch (10 rows: 7 valid + 3 deliberately invalid rows + matching PDFs)
"""

from __future__ import annotations

import csv
import shutil
import sys
from pathlib import Path

import openpyxl

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from data.demo_loader import DEMO_SPECS, ensure_demo_case_files
from integrations.importer import TEMPLATE_COLUMNS
from tools.letter_writer import create_text_pdf

SAMPLES_DIR = ROOT_DIR / "data" / "import_samples"


def _write_xlsx_and_csv(rows: list[list[object]], xlsx_path: Path, csv_path: Path) -> None:
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Claims"
    ws.append(TEMPLATE_COLUMNS)
    for r in rows:
        ws.append(r)
    wb.save(xlsx_path)

    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(TEMPLATE_COLUMNS)
        writer.writerows(rows)


def generate_offline_demo_pack(base_dir: Path = SAMPLES_DIR) -> tuple[Path, Path, Path]:
    """Create Excel/CSV + uniquely named PDFs matching all 5 built-in DEMO_SPECS exactly."""
    docs_dir = base_dir / "offline_demo_docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    rows: list[list[object]] = []

    for label in DEMO_SPECS:
        claim, pdf_paths = ensure_demo_case_files(label)
        prefixed_names: list[str] = []
        for p in pdf_paths:
            dest_name = f"{claim.claim_id}_{p.name}"
            shutil.copyfile(p, docs_dir / dest_name)
            prefixed_names.append(dest_name)

        rows.append(
            [
                claim.claim_id,
                claim.loss_date,
                claim.policy_number,
                claim.insured_name,
                claim.insured_vehicle,
                claim.insured_insurer,
                claim.insured_cover_type,
                "Yes" if claim.insured_kfk_signatory else "No",
                claim.other_vehicle or "",
                claim.other_insurer or "",
                "Unknown" if claim.other_kfk_signatory is None else ("Yes" if claim.other_kfk_signatory else "No"),
                claim.other_cover_type,
                claim.insurer_paid,
                claim.deductible,
                claim.adjuster_notes,
                ", ".join(prefixed_names),
            ]
        )

    xlsx_path = base_dir / "offline_demo_5_samples.xlsx"
    csv_path = base_dir / "offline_demo_5_samples.csv"
    _write_xlsx_and_csv(rows, xlsx_path, csv_path)
    return xlsx_path, csv_path, docs_dir


def generate_live_10_claim_pack(base_dir: Path = SAMPLES_DIR) -> tuple[Path, Path, Path]:
    """Create 10 synthetic rows (7 valid + 3 deliberately invalid) for live Gemini testing."""
    docs_dir = base_dir / "live_10_docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    valid_specs = [
        ("IMP-LIVE-001", "2026-11-10", "POL-IMP-101", "Aarav Sharma", "MH12AB1234", "Bharati Motor General",
         "Comprehensive", "Yes", "MH14CD5678", "Apex Regional Mutual", "No", "Third-party only",
         38000, 2000, "Insured vehicle parked legally; adverse vehicle reversed into rear bumper.",
         "Vehicle MH14CD5678 reversed negligently into parked MH12AB1234 outside Gate 3."),
        ("IMP-LIVE-002", "2026-11-12", "POL-IMP-102", "Priya Nair", "KA01MJ4321", "Bharati Motor General",
         "Comprehensive", "Yes", "KA05ZZ9012", "National Shield General", "Yes", "Comprehensive",
         45000, 2000, "Rear-end collision at Silk Board junction; both insurers signed Knock-for-Knock.",
         "Vehicle KA05ZZ9012 rear-ended stationary KA01MJ4321 at traffic signal."),
        ("IMP-LIVE-003", "2026-11-14", "POL-IMP-103", "Karthik Iyer", "TN09JK2211", "Bharati Motor General",
         "Comprehensive", "Yes", "TN10LM3344", "Coromandel Regional Insurer", "No", "Third-party only",
         29000, 1000, "Stopped at traffic signal when rear-ended by TN10LM3344.",
         "Driver of TN10LM3344 failed to brake and rear-ended stopped TN09JK2211."),
        ("IMP-LIVE-004", "2026-11-16", "POL-IMP-104", "Rohan Verma", "DL8CAA1234", "Bharati Motor General",
         "Comprehensive", "Yes", "HR26DK9876", "Northstar Regional", "No", "Third-party only",
         28000, 2000, "Side-swipe collision during highway lane merge.",
         "Both vehicles DL8CAA1234 and HR26DK9876 merged into the center lane simultaneously."),
        ("IMP-LIVE-005", "2026-11-18", "POL-IMP-105", "Ritu Malhotra", "DL4CAA8877", "Bharati Motor General",
         "Comprehensive", "Yes", "", "", "Unknown", "Unknown",
         36000, 2000, "Single-vehicle skid on wet road into roadside median.",
         "Single-vehicle skid involving DL4CAA8877 hitting concrete divider; no other vehicle present."),
        ("IMP-LIVE-006", "2026-11-20", "POL-IMP-106", "Divya Menon", "KL07NP5566", "Bharati Motor General",
         "Comprehensive", "Yes", "KL01QR7788", "Malabar Motor Co-op", "No", "Third-party only",
         55000, 5000, "Adverse vehicle jumped red signal at MG Road junction.",
         "Traffic signal camera and officer confirmed KL01QR7788 jumped red light and struck KL07NP5566."),
        ("IMP-LIVE-007", "2026-11-22", "POL-IMP-107", "Sneha Kulkarni", "MH02XY7788", "Bharati Motor General",
         "Comprehensive", "Yes", "MH04PQ3344", "", "Unknown", "Unknown",
         52000, 3000, "Front bumper damage involving MH04PQ3344; third-party insurer and FIR cause missing.",
         ""),
    ]

    rows: list[list[object]] = []
    for item in valid_specs:
        cid = item[0]
        fir_line = item[15]
        doc_cell = ""
        if fir_line:
            fname = f"{cid}_fir.pdf"
            create_text_pdf(docs_dir / fname, title=f"{cid} - Police FIR (Synthetic)", pages_lines=[[fir_line]])
            doc_cell = fname
        rows.append(list(item[:15]) + [doc_cell])

    # 3 deliberately invalid rows for preview error verification
    rows.extend(
        [
            # Row 8: Missing insured_name and invalid date
            ["IMP-LIVE-BAD1", "not-a-date", "POL-IMP-108", "", "MH01AA1111", "Bharati Motor General",
             "Comprehensive", "Yes", "MH01BB2222", "Apex Regional", "No", "Third-party only",
             15000, 1000, "Missing name and bad date test row.", ""],
            # Row 9: Negative / invalid money & invalid Yes/No value
            ["IMP-LIVE-BAD2", "2026-11-24", "POL-IMP-109", "Suresh Patel", "GJ01ST9900", "Bharati Motor General",
             "Comprehensive", "Maybe", "GJ05UV1122", "Saurashtra Mutual", "No", "Third-party only",
             -500, 1000, "Invalid KFK flag and negative paid amount.", ""],
            # Row 10: References a missing PDF that is not uploaded
            ["IMP-LIVE-BAD3", "2026-11-25", "POL-IMP-110", "Vikram Mehta", "GJ01KL5566", "Bharati Motor General",
             "Comprehensive", "Yes", "GJ05MN7788", "Gujarat Mutual", "No", "Third-party only",
             33000, 2000, "Valid text but listed PDF file is missing.", "IMP-LIVE-BAD3_missing_fir.pdf"],
        ]
    )

    xlsx_path = base_dir / "live_10_claims_sample.xlsx"
    csv_path = base_dir / "live_10_claims_sample.csv"
    _write_xlsx_and_csv(rows, xlsx_path, csv_path)
    return xlsx_path, csv_path, docs_dir


if __name__ == "__main__":
    generate_offline_demo_pack()
    generate_live_10_claim_pack()
    print(f"Generated offline 5-case pack and live 10-row pack in {SAMPLES_DIR}")
