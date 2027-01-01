"""Excel/CSV bulk claim ingestion, strict validation, duplicate tracking, and batch execution."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Optional

import openpyxl

from agent.controller import RunOutcome, SubrogationController
from agent.llm_client import GeminiStructuredClient
from agent.schemas import ClaimRecord, CoverType
from data.demo_loader import DEMO_SPECS, OfflineDemoSimulatorLLM, ensure_demo_case_files
from db.database import SubrogationDB
from tools.pdf_reader import read_pdf_pages, read_text_file

TEMPLATE_COLUMNS = [
    "claim_id",
    "loss_date",
    "policy_number",
    "insured_name",
    "insured_vehicle",
    "insured_insurer",
    "insured_cover_type",
    "insured_kfk_signatory",
    "other_vehicle",
    "other_insurer",
    "other_kfk_signatory",
    "other_cover_type",
    "insurer_paid",
    "deductible",
    "adjuster_notes",
    "document_files",
]

_COLUMN_ALIASES: dict[str, str] = {
    "claimid": "claim_id",
    "claimno": "claim_id",
    "claimnumber": "claim_id",
    "lossdate": "loss_date",
    "dateofloss": "loss_date",
    "policynumber": "policy_number",
    "policyno": "policy_number",
    "insuredname": "insured_name",
    "customername": "insured_name",
    "insuredvehicle": "insured_vehicle",
    "vehicleno": "insured_vehicle",
    "insuredinsurer": "insured_insurer",
    "insuredcovertype": "insured_cover_type",
    "insuredcover": "insured_cover_type",
    "insuredkfksignatory": "insured_kfk_signatory",
    "insuredinsurersignedknockforknock": "insured_kfk_signatory",
    "othervehicle": "other_vehicle",
    "thirdpartyvehicle": "other_vehicle",
    "otherinsurer": "other_insurer",
    "thirdpartyinsurer": "other_insurer",
    "otherkfksignatory": "other_kfk_signatory",
    "otherinsurersignedknockforknock": "other_kfk_signatory",
    "othercovertype": "other_cover_type",
    "othercover": "other_cover_type",
    "insurerpaid": "insurer_paid",
    "insurerpaidinr": "insurer_paid",
    "amountpaid": "insurer_paid",
    "deductible": "deductible",
    "deductibleinr": "deductible",
    "customerdeductible": "deductible",
    "adjusternotes": "adjuster_notes",
    "fnolnotes": "adjuster_notes",
    "notes": "adjuster_notes",
    "documentfiles": "document_files",
    "documents": "document_files",
    "supportingdocuments": "document_files",
    "policereportfile": "police_report_file",
    "repairinvoicefile": "repair_invoice_file",
    "witnessstatementfile": "witness_statement_file",
}


@dataclass
class ValidatedImportRow:
    """Preview and processing state for a single spreadsheet/sheet row."""

    row_number: int
    claim_id: str
    raw_summary: str
    status: str  # valid_new | skip_unchanged | changed_in_progress | changed_completed | invalid
    errors: list[str] = field(default_factory=list)
    claim: Optional[ClaimRecord] = None
    doc_filenames: list[str] = field(default_factory=list)
    staged_doc_names: list[str] = field(default_factory=list)
    row_hash: Optional[str] = None
    existing_status: Optional[str] = None


@dataclass
class BatchRowResult:
    """Per-row execution outcome returned after running a batch."""

    row_number: int
    claim_id: str
    outcome_status: str  # Processed | Paused (Requires action) | Skipped (Unchanged) | Skipped (Needs confirmation) | Not processed | Rejected | Failed
    detail: str
    decision: str = "-"


def _normalize_header(header: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(header or "").strip().lower())


def map_row_headers(raw_row: dict[str, Any]) -> dict[str, Any]:
    """Map arbitrary header spellings onto canonical ClaimRecord + document keys."""
    mapped: dict[str, Any] = {}
    extra_docs: list[str] = []

    for key, value in raw_row.items():
        norm = _normalize_header(key)
        canonical = _COLUMN_ALIASES.get(norm)
        if canonical is None:
            continue
        if canonical in ("police_report_file", "repair_invoice_file", "witness_statement_file"):
            if value is not None and str(value).strip():
                extra_docs.append(str(value).strip())
        else:
            mapped[canonical] = value

    if extra_docs:
        existing_docs = str(mapped.get("document_files") or "").strip()
        merged = [existing_docs] if existing_docs else []
        merged.extend(extra_docs)
        mapped["document_files"] = ", ".join(merged)

    return mapped


def build_excel_template_bytes() -> bytes:
    """Generate a downloadable .xlsx template matching ClaimRecord + document_files."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Claims"
    ws.append(TEMPLATE_COLUMNS)
    ws.append(
        [
            "CLM-101",
            "2026-11-12",
            "POL-IN-2026-101",
            "Aarav Sharma",
            "MH12AB1234",
            "Bharati Motor General Insurance",
            "Comprehensive",
            "Yes",
            "MH14CD5678",
            "Apex Regional Mutual (Non-Signatory)",
            "No",
            "Third-party only",
            38000,
            2000,
            "Insured parked legally outside office gate; adverse vehicle reversed into rear bumper.",
            "CLM-101_fir.pdf, CLM-101_repair_invoice.pdf",
        ]
    )

    inst = wb.create_sheet("Instructions")
    inst.append(["Column", "Required", "Accepted Values / Notes"])
    guide = [
        ("claim_id", "Yes", "Unique ID using letters, numbers, hyphens, or underscores."),
        ("loss_date", "Yes", "YYYY-MM-DD (or DD/MM/YYYY, Excel Date cell)."),
        ("policy_number", "Yes", "Policy identifier string."),
        ("insured_name", "Yes", "Insured customer name (masked locally before LLM calls)."),
        ("insured_vehicle", "Yes", "Insured vehicle registration (e.g. MH12AB1234)."),
        ("insured_insurer", "Yes", "Insurer name."),
        ("insured_cover_type", "Yes", "Comprehensive | Third-party only | Unknown."),
        ("insured_kfk_signatory", "Yes", "Yes | No (Knock-for-Knock signatory status)."),
        ("other_vehicle", "No", "Adverse vehicle registration; leave blank for single-vehicle incidents."),
        ("other_insurer", "No", "Adverse insurer name; leave blank if unknown."),
        ("other_kfk_signatory", "No", "Yes | No | Unknown (leave blank if unknown)."),
        ("other_cover_type", "No", "Comprehensive | Third-party only | Unknown (defaults to Unknown if blank)."),
        ("insurer_paid", "Yes", "Non-negative INR amount (e.g. 38000 or ₹38,000)."),
        ("deductible", "Yes", "Non-negative INR deductible amount (e.g. 2000)."),
        ("adjuster_notes", "Yes", "FNOL / adjuster incident description."),
        ("document_files", "No", "Comma-separated PDF/TXT filenames uploaded alongside the sheet."),
    ]
    for row in guide:
        inst.append(list(row))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def read_excel_or_csv(file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
    """Parse an uploaded .xlsx or .csv file into normalized row dicts."""
    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        text = file_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValueError("CSV file has no header row.")
        rows = []
        for raw in reader:
            if any(str(v or "").strip() for v in raw.values()):
                rows.append(map_row_headers(raw))
        return rows

    if ext in (".xlsx", ".xlsm"):
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        ws = wb["Claims"] if "Claims" in wb.sheetnames else wb.active
        all_rows = list(ws.iter_rows(values_only=True))
        if not all_rows:
            raise ValueError("Excel sheet is empty.")
        headers = [str(h or "").strip() for h in all_rows[0]]
        if not any(headers):
            raise ValueError("Excel header row is empty.")
        parsed_rows: list[dict[str, Any]] = []
        for vals in all_rows[1:]:
            if not any(v is not None and str(v).strip() != "" for v in vals):
                continue
            raw = {headers[i]: vals[i] if i < len(vals) else None for i in range(len(headers))}
            parsed_rows.append(map_row_headers(raw))
        return parsed_rows

    raise ValueError(f"Unsupported file format '{ext}'. Upload a .xlsx or .csv file.")


def _require_text(val: Any, field_name: str) -> str:
    if val is None:
        raise ValueError(f"{field_name} is required.")
    s = str(val).strip()
    if not s:
        raise ValueError(f"{field_name} is required.")
    return s


def parse_safe_date(val: Any) -> str:
    """Parse date cell or string into ISO YYYY-MM-DD without guessing."""
    if val is None or str(val).strip() == "":
        raise ValueError("loss_date is required.")
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"Invalid loss_date '{s}' (expected YYYY-MM-DD or DD/MM/YYYY).")


def parse_safe_money(val: Any, field_name: str) -> float:
    """Parse non-negative INR amounts safely."""
    if val is None or str(val).strip() == "":
        raise ValueError(f"{field_name} is required.")
    if isinstance(val, bool):
        raise ValueError(f"{field_name} must be a number.")
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val) or val < 0:
            raise ValueError(f"{field_name} must be a non-negative number.")
        return round(float(val), 2)

    cleaned = str(val).strip()
    for prefix in ("INR", "Rs.", "Rs", "₹"):
        cleaned = cleaned.replace(prefix, "")
    cleaned = cleaned.replace(",", "").strip()
    try:
        num = float(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid {field_name} '{val}'.") from exc
    if math.isnan(num) or math.isinf(num) or num < 0:
        raise ValueError(f"{field_name} must be non-negative.")
    return round(num, 2)


def parse_cover_type(val: Any, field_name: str, allow_blank_as_unknown: bool = False) -> CoverType:
    """Parse policy cover type strictly without guessing."""
    if val is None or str(val).strip() == "":
        if allow_blank_as_unknown:
            return "unknown"
        raise ValueError(f"{field_name} is required (Comprehensive, Third-party only, or Unknown).")

    norm = re.sub(r"[^a-z]", "", str(val).strip().lower())
    mapping: dict[str, CoverType] = {
        "comprehensive": "comprehensive",
        "comp": "comprehensive",
        "od": "comprehensive",
        "thirdpartyonly": "third_party_only",
        "thirdparty": "third_party_only",
        "tp": "third_party_only",
        "tponly": "third_party_only",
        "unknown": "unknown",
    }
    if norm not in mapping:
        raise ValueError(f"Invalid {field_name} '{val}' (use Comprehensive, Third-party only, or Unknown).")
    return mapping[norm]


def parse_yes_no_unknown(val: Any, field_name: str, allow_unknown: bool) -> Optional[bool]:
    """Parse Yes/No/Unknown strictly."""
    if val is None or str(val).strip() == "":
        if allow_unknown:
            return None
        raise ValueError(f"{field_name} is required (Yes or No).")
    if isinstance(val, bool):
        return val
    norm = str(val).strip().lower()
    if norm in ("yes", "y", "true", "1"):
        return True
    if norm in ("no", "n", "false", "0"):
        return False
    if norm in ("unknown", "na", "n/a", "none") and allow_unknown:
        return None
    allowed = "Yes, No, or Unknown" if allow_unknown else "Yes or No"
    raise ValueError(f"Invalid {field_name} '{val}' (expected {allowed}).")


def parse_doc_filenames(val: Any) -> list[str]:
    """Split comma/semicolon-separated document filenames."""
    if val is None or str(val).strip() == "":
        return []
    parts = [Path(p.strip()).name for p in re.split(r"[,;]+", str(val)) if p.strip()]
    return parts


def _strip_claim_prefix(claim_id: str, doc_name: str) -> str:
    prefix = f"{claim_id}_"
    if doc_name.lower().startswith(prefix.lower()) and len(doc_name) > len(prefix):
        return doc_name[len(prefix):]
    return doc_name


def compute_row_fingerprint(
    claim: ClaimRecord,
    doc_payloads: list[tuple[str, bytes]],
) -> str:
    """Compute canonical SHA-256 fingerprint of claim metadata + uploaded document bytes."""
    doc_hashes = sorted(
        (name, hashlib.sha256(content).hexdigest())
        for name, content in doc_payloads
    )
    canonical = json.dumps(
        {"claim": claim.model_dump(), "docs": doc_hashes},
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _compare_claim_without_fingerprint(
    claim: ClaimRecord,
    staged_doc_names: list[str],
    existing_claim_row: dict[str, Any],
    db: SubrogationDB,
) -> bool:
    """Fallback unchanged check for claims originally created outside bulk import."""
    if existing_claim_row.get("payload") != claim.model_dump():
        return False
    stored_docs = sorted(
        {
            d["document_name"]
            for d in db.get_claim_documents(claim.claim_id)
            if d["document_name"] not in ("adjuster_notes.txt", "adjuster_followup.txt")
        }
    )
    return stored_docs == sorted(staged_doc_names)


def validate_import_rows(
    mapped_rows: list[dict[str, Any]],
    uploaded_files: dict[str, bytes],
    db: SubrogationDB,
) -> list[ValidatedImportRow]:
    """Validate all rows, match uploaded PDFs/TXT, and classify duplicates/changes."""
    # Case-insensitive lookup for uploaded documents
    lookup: dict[str, tuple[str, bytes]] = {
        Path(k).name.lower(): (Path(k).name, v)
        for k, v in uploaded_files.items()
    }
    seen_ids: set[str] = set()
    validated: list[ValidatedImportRow] = []

    for idx, row in enumerate(mapped_rows, start=2):  # Row 1 is header
        errors: list[str] = []
        raw_cid = str(row.get("claim_id") or "").strip()
        summary = f"{raw_cid or '(missing ID)'} | {str(row.get('insured_vehicle') or '').strip() or '-'}"

        if not raw_cid:
            errors.append("claim_id is required.")
        elif not re.fullmatch(r"[A-Za-z0-9_-]+", raw_cid):
            errors.append("claim_id may only contain letters, numbers, hyphens, and underscores.")
        elif raw_cid in seen_ids:
            errors.append(f"Duplicate claim_id '{raw_cid}' inside this import file.")
        if raw_cid:
            seen_ids.add(raw_cid)

        claim_obj: Optional[ClaimRecord] = None
        doc_names = parse_doc_filenames(row.get("document_files"))
        staged_names: list[str] = []
        doc_payloads: list[tuple[str, bytes]] = []

        missing_docs: list[str] = []
        for fname in doc_names:
            match = lookup.get(fname.lower())
            if match is None:
                missing_docs.append(fname)
            else:
                orig_name, content = match
                staged_name = _strip_claim_prefix(raw_cid, orig_name) if raw_cid else orig_name
                if Path(staged_name).suffix.lower() not in (".pdf", ".txt"):
                    errors.append(f"Unsupported document '{orig_name}' (PDF or TXT only).")
                else:
                    staged_names.append(staged_name)
                    doc_payloads.append((staged_name, content))

        if missing_docs:
            errors.append("Missing uploaded document(s): " + ", ".join(missing_docs))

        try:
            loss_date = parse_safe_date(row.get("loss_date"))
        except ValueError as exc:
            errors.append(str(exc))
            loss_date = ""

        try:
            policy_number = _require_text(row.get("policy_number"), "policy_number")
        except ValueError as exc:
            errors.append(str(exc))
            policy_number = ""

        try:
            insured_name = _require_text(row.get("insured_name"), "insured_name")
        except ValueError as exc:
            errors.append(str(exc))
            insured_name = ""

        try:
            insured_vehicle = _require_text(row.get("insured_vehicle"), "insured_vehicle")
        except ValueError as exc:
            errors.append(str(exc))
            insured_vehicle = ""

        try:
            insured_insurer = _require_text(row.get("insured_insurer"), "insured_insurer")
        except ValueError as exc:
            errors.append(str(exc))
            insured_insurer = ""

        try:
            insured_cover = parse_cover_type(row.get("insured_cover_type"), "insured_cover_type", allow_blank_as_unknown=False)
        except ValueError as exc:
            errors.append(str(exc))
            insured_cover = "unknown"

        try:
            insured_kfk = parse_yes_no_unknown(row.get("insured_kfk_signatory"), "insured_kfk_signatory", allow_unknown=False)
        except ValueError as exc:
            errors.append(str(exc))
            insured_kfk = True

        other_vehicle = str(row.get("other_vehicle") or "").strip() or None
        other_insurer = str(row.get("other_insurer") or "").strip() or None

        try:
            other_kfk = parse_yes_no_unknown(row.get("other_kfk_signatory"), "other_kfk_signatory", allow_unknown=True)
        except ValueError as exc:
            errors.append(str(exc))
            other_kfk = None

        try:
            other_cover = parse_cover_type(row.get("other_cover_type"), "other_cover_type", allow_blank_as_unknown=True)
        except ValueError as exc:
            errors.append(str(exc))
            other_cover = "unknown"

        try:
            insurer_paid = parse_safe_money(row.get("insurer_paid"), "insurer_paid")
        except ValueError as exc:
            errors.append(str(exc))
            insurer_paid = 0.0

        try:
            deductible = parse_safe_money(row.get("deductible"), "deductible")
        except ValueError as exc:
            errors.append(str(exc))
            deductible = 0.0

        try:
            adjuster_notes = _require_text(row.get("adjuster_notes"), "adjuster_notes")
        except ValueError as exc:
            errors.append(str(exc))
            adjuster_notes = ""

        if errors:
            validated.append(
                ValidatedImportRow(
                    row_number=idx,
                    claim_id=raw_cid or f"ROW-{idx}",
                    raw_summary=summary,
                    status="invalid",
                    errors=errors,
                    doc_filenames=doc_names,
                )
            )
            continue

        claim_obj = ClaimRecord(
            claim_id=raw_cid,
            loss_date=loss_date,
            policy_number=policy_number,
            insured_name=insured_name,
            insured_vehicle=insured_vehicle,
            insured_insurer=insured_insurer,
            insured_cover_type=insured_cover,
            insured_kfk_signatory=bool(insured_kfk),
            other_vehicle=other_vehicle,
            other_insurer=other_insurer,
            other_kfk_signatory=other_kfk,
            other_cover_type=other_cover,
            insurer_paid=insurer_paid,
            deductible=deductible,
            adjuster_notes=adjuster_notes,
        )
        row_hash = compute_row_fingerprint(claim_obj, doc_payloads)

        existing = db.get_claim(claim_obj.claim_id)
        if existing is None or existing["status"] == "investigating":
            row_status = "valid_new"
            existing_status = None
        else:
            existing_status = existing["status"]
            stored_fp = db.get_import_fingerprint(claim_obj.claim_id)
            if stored_fp is not None:
                is_same = stored_fp == row_hash
            else:
                is_same = _compare_claim_without_fingerprint(claim_obj, staged_names, existing, db)

            if is_same:
                row_status = "skip_unchanged"
            elif existing_status in ("approved", "rejected"):
                row_status = "changed_completed"
            else:
                row_status = "changed_in_progress"

        validated.append(
            ValidatedImportRow(
                row_number=idx,
                claim_id=claim_obj.claim_id,
                raw_summary=summary,
                status=row_status,
                claim=claim_obj,
                doc_filenames=doc_names,
                staged_doc_names=staged_names,
                row_hash=row_hash,
                existing_status=existing_status,
            )
        )

    return validated


def _extract_doc_texts(path: Path) -> list[str]:
    if path.suffix.lower() == ".pdf":
        return [p.text for p in read_pdf_pages(path)]
    return [p.text for p in read_text_file(path)]


def matches_builtin_sample(claim: ClaimRecord, staged_doc_paths: list[Path]) -> bool:
    """Return True ONLY if claim metadata AND attached document text match a built-in DEMO_SPEC exactly."""
    for label, spec in DEMO_SPECS.items():
        spec_claim: ClaimRecord = spec["claim"]
        if claim.model_dump() != spec_claim.model_dump():
            continue
        _, builtin_paths = ensure_demo_case_files(label)
        if sorted(p.name for p in staged_doc_paths) != sorted(p.name for p in builtin_paths):
            continue
        builtin_map = {p.name: _extract_doc_texts(p) for p in builtin_paths}
        staged_map = {p.name: _extract_doc_texts(p) for p in staged_doc_paths}
        if builtin_map == staged_map:
            return True
    return False


def _is_quota_or_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(tok in msg for tok in ("429", "resource_exhausted", "quota", "rate limit"))


def process_import_batch(
    validated_rows: list[ValidatedImportRow],
    uploaded_files: dict[str, bytes],
    db: SubrogationDB,
    simulator_mode: bool,
    max_batch_size: int = 5,
    confirm_changed_in_progress: bool = False,
    confirm_changed_completed: bool = False,
    enable_opponent_check: bool = True,
    llm_override: Any = None,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> tuple[list[BatchRowResult], dict[str, tuple[SubrogationController, RunOutcome, list[Path]]]]:
    """Process valid rows safely with quota cap, simulator exact-match guard, and error isolation."""
    lookup: dict[str, bytes] = {Path(k).name.lower(): v for k, v in uploaded_files.items()}
    llm = llm_override or (OfflineDemoSimulatorLLM() if simulator_mode else GeminiStructuredClient())
    ctrl = SubrogationController(llm=llm, db=db, enable_opponent_check=enable_opponent_check)

    results: list[BatchRowResult] = []
    live_outcomes: dict[str, tuple[SubrogationController, RunOutcome, list[Path]]] = {}

    # Pre-classify rows into runnable vs skipped/invalid
    runnable: list[ValidatedImportRow] = []
    for row in validated_rows:
        if row.status == "invalid":
            results.append(
                BatchRowResult(
                    row_number=row.row_number,
                    claim_id=row.claim_id,
                    outcome_status="Invalid",
                    detail="; ".join(row.errors),
                )
            )
        elif row.status == "skip_unchanged":
            results.append(
                BatchRowResult(
                    row_number=row.row_number,
                    claim_id=row.claim_id,
                    outcome_status="Skipped (Unchanged)",
                    detail="Claim ID already processed with identical data and documents.",
                )
            )
        elif row.status == "changed_in_progress" and not confirm_changed_in_progress:
            results.append(
                BatchRowResult(
                    row_number=row.row_number,
                    claim_id=row.claim_id,
                    outcome_status="Skipped (Needs confirmation)",
                    detail=f"Existing claim ({row.existing_status}) changed; confirm re-run to process.",
                )
            )
        elif row.status == "changed_completed" and not confirm_changed_completed:
            results.append(
                BatchRowResult(
                    row_number=row.row_number,
                    claim_id=row.claim_id,
                    outcome_status="Skipped (Needs confirmation)",
                    detail=f"Completed claim ({row.existing_status}) changed; separate confirmation required.",
                )
            )
        else:
            runnable.append(row)

    to_run = runnable[:max_batch_size]
    deferred = runnable[max_batch_size:]
    for row in deferred:
        results.append(
            BatchRowResult(
                row_number=row.row_number,
                claim_id=row.claim_id,
                outcome_status="Not processed",
                detail=f"Skipped due to batch size limit ({max_batch_size}).",
            )
        )

    total = len(to_run)
    quota_halted = False
    temp_root = Path(tempfile.mkdtemp(prefix="subro_import_"))

    try:
        for idx, row in enumerate(to_run):
            assert row.claim is not None and row.row_hash is not None
            if quota_halted:
                results.append(
                    BatchRowResult(
                        row_number=row.row_number,
                        claim_id=row.claim_id,
                        outcome_status="Not processed",
                        detail="Batch stopped after quota/rate-limit error on an earlier row.",
                    )
                )
                continue

            if progress_callback:
                progress_callback(idx + 1, total, row.claim_id)

            row_dir = temp_root / row.claim_id
            row_dir.mkdir(parents=True, exist_ok=True)
            staged_paths: list[Path] = []
            for raw_name, staged_name in zip(row.doc_filenames, row.staged_doc_names):
                dest = row_dir / staged_name
                dest.write_bytes(lookup[raw_name.lower()])
                staged_paths.append(dest)

            if simulator_mode and not matches_builtin_sample(row.claim, staged_paths):
                results.append(
                    BatchRowResult(
                        row_number=row.row_number,
                        claim_id=row.claim_id,
                        outcome_status="Rejected",
                        detail="Simulator mode only accepts exact built-in sample claims and matching sample PDFs.",
                    )
                )
                continue

            try:
                outcome = ctrl.start_claim(row.claim, document_paths=staged_paths)
                # Save fingerprint ONLY after start_claim succeeds cleanly
                db.save_import_fingerprint(row.claim.claim_id, row.row_hash)
                live_outcomes[row.claim.claim_id] = (ctrl, outcome, staged_paths)

                if outcome.interrupted:
                    results.append(
                        BatchRowResult(
                            row_number=row.row_number,
                            claim_id=row.claim.claim_id,
                            outcome_status="Paused (Requires action)",
                            detail="Missing info requested; queued under Claims queue -> Requires action.",
                            decision="PAUSED",
                        )
                    )
                else:
                    assert outcome.result is not None
                    dec = outcome.result.decision.upper()
                    amt = outcome.result.recoverable_amount
                    results.append(
                        BatchRowResult(
                            row_number=row.row_number,
                            claim_id=row.claim.claim_id,
                            outcome_status="Processed",
                            detail=f"Rule {outcome.result.rule_id} | Recoverable INR {amt:,.2f}",
                            decision=dec,
                        )
                    )
            except Exception as exc:
                if _is_quota_or_rate_limit_error(exc):
                    quota_halted = True
                    results.append(
                        BatchRowResult(
                            row_number=row.row_number,
                            claim_id=row.claim_id,
                            outcome_status="Failed (Quota / Rate Limit)",
                            detail="Gemini quota/rate limit reached. Batch stopped; completed rows preserved.",
                        )
                    )
                else:
                    results.append(
                        BatchRowResult(
                            row_number=row.row_number,
                            claim_id=row.claim_id,
                            outcome_status="Failed",
                            detail=f"Processing error ({type(exc).__name__}). Row can be retried.",
                        )
                    )
    finally:
        # Keep staged PDFs only if needed? Claim pages are already persisted in SQLite;
        # clean up temporary staging directory cleanly.
        shutil.rmtree(temp_root, ignore_errors=True)

    results.sort(key=lambda r: r.row_number)
    return results, live_outcomes
