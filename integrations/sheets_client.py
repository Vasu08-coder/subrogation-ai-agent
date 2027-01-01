"""Read-only Google Sheets claim loader using a Service Account JSON and Sheet ID from .env."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from integrations.importer import map_row_headers

load_dotenv()

READONLY_SHEETS_SCOPE = ["https://www.googleapis.com/auth/spreadsheets.readonly"]


def get_sheets_config() -> tuple[str, str, str]:
    """Read Google Sheets settings from environment without exposing secret values."""
    creds_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    worksheet_name = os.getenv("GOOGLE_SHEET_WORKSHEET", "Sheet1").strip() or "Sheet1"
    return creds_path, sheet_id, worksheet_name


def is_sheets_configured() -> bool:
    """Return True when both service account file path and Sheet ID are present."""
    creds_path, sheet_id, _ = get_sheets_config()
    return bool(creds_path and sheet_id and Path(creds_path).exists())


def fetch_claims_from_google_sheet(
    creds_file: str | None = None,
    sheet_id: str | None = None,
    worksheet_name: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch rows read-only from Google Sheets and map headers onto ClaimRecord fields.

    Uses uploaded local PDF/TXT files for supporting documents (Drive links are not fetched).
    """
    env_creds, env_sheet, env_ws = get_sheets_config()
    resolved_creds = (creds_file if creds_file is not None else env_creds).strip()
    resolved_sheet = (sheet_id if sheet_id is not None else env_sheet).strip()
    resolved_ws = (worksheet_name if worksheet_name is not None else env_ws).strip() or "Sheet1"

    if not resolved_creds or not resolved_sheet:
        raise RuntimeError(
            "Google Sheets is not configured. Set GOOGLE_SERVICE_ACCOUNT_FILE and GOOGLE_SHEET_ID in .env."
        )

    creds_path = Path(resolved_creds)
    if not creds_path.exists():
        raise FileNotFoundError("Configured Google Service Account JSON file was not found on disk.")

    import gspread
    from google.oauth2.service_account import Credentials

    creds = Credentials.from_service_account_file(str(creds_path), scopes=READONLY_SHEETS_SCOPE)
    client = gspread.authorize(creds)
    spreadsheet = client.open_by_key(resolved_sheet)
    worksheet = spreadsheet.worksheet(resolved_ws)
    all_values = worksheet.get_all_values()
    if not all_values:
        return []

    headers = [str(h or "").strip() for h in all_values[0]]
    mapped_rows: list[dict[str, Any]] = []
    for row_vals in all_values[1:]:
        if not any(str(v or "").strip() for v in row_vals):
            continue
        raw = {headers[i]: row_vals[i] if i < len(row_vals) else "" for i in range(len(headers))}
        mapped_rows.append(map_row_headers(raw))
    return mapped_rows
