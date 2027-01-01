"""SQLite persistence for claims, documents, decisions, and immutable audit_log."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "subrogation.db"


class SubrogationDB:
    """Manages the four core tables: claims, documents, decisions, and audit_log."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS claims (
                    claim_id TEXT PRIMARY KEY,
                    loss_date TEXT NOT NULL,
                    policy_number TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    claim_id TEXT NOT NULL,
                    document_name TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    masked_text TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (claim_id) REFERENCES claims(claim_id)
                );

                CREATE TABLE IF NOT EXISTS decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    claim_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    fault_percent INTEGER NOT NULL,
                    recoverable_amount REAL NOT NULL,
                    rule_id TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    human_action TEXT,
                    human_notes TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (claim_id) REFERENCES claims(claim_id)
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    claim_id TEXT NOT NULL,
                    step_name TEXT NOT NULL,
                    tool_used TEXT NOT NULL,
                    result_summary TEXT NOT NULL,
                    human_action TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY,
                    role TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    salt TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS import_fingerprints (
                    claim_id TEXT PRIMARY KEY,
                    row_hash TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def upsert_claim(self, claim_id: str, loss_date: str, policy_number: str, status: str, payload: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO claims (claim_id, loss_date, policy_number, status, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(claim_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (claim_id, loss_date, policy_number, status, json.dumps(payload), self._utc_now()),
            )

    def add_document_page(self, claim_id: str, document_name: str, page_number: int, masked_text: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO documents (claim_id, document_name, page_number, masked_text, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (claim_id, document_name, page_number, masked_text, self._utc_now()),
            )

    def save_decision(
        self,
        claim_id: str,
        decision: str,
        fault_percent: int,
        recoverable_amount: float,
        rule_id: str,
        result_json: dict[str, Any],
        human_action: Optional[str] = None,
        human_notes: Optional[str] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO decisions (
                    claim_id, decision, fault_percent, recoverable_amount,
                    rule_id, result_json, human_action, human_notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    claim_id,
                    decision,
                    fault_percent,
                    recoverable_amount,
                    rule_id,
                    json.dumps(result_json),
                    human_action,
                    human_notes,
                    self._utc_now(),
                ),
            )

    def log_audit(
        self,
        claim_id: str,
        step_name: str,
        tool_used: str,
        result_summary: str,
        human_action: Optional[str] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_log (claim_id, step_name, tool_used, result_summary, human_action, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (claim_id, step_name, tool_used, result_summary, human_action, self._utc_now()),
            )

    def get_audit_trail(self, claim_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE claim_id = ? ORDER BY id ASC",
                (claim_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_claim(self, claim_id: str) -> Optional[dict[str, Any]]:
        """Return the stored claim row with parsed payload_json, or None."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM claims WHERE claim_id = ?",
                (claim_id,),
            ).fetchone()
            if row is None:
                return None
            data = dict(row)
            data["payload"] = json.loads(data["payload_json"])
            return data

    def get_latest_decision(self, claim_id: str) -> Optional[dict[str, Any]]:
        """Return the latest persisted decision row for claim_id, or None."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM decisions WHERE claim_id = ? ORDER BY id DESC LIMIT 1",
                (claim_id,),
            ).fetchone()
            if row is None:
                return None
            data = dict(row)
            data["result"] = json.loads(data["result_json"])
            return data

    def get_claim_documents(self, claim_id: str) -> list[dict[str, Any]]:
        """Return masked document pages from the latest ingestion batch for claim_id."""
        with self._connect() as conn:
            anchor = conn.execute(
                """
                SELECT MAX(id) AS start_id
                FROM documents
                WHERE claim_id = ? AND document_name = 'adjuster_notes.txt'
                """,
                (claim_id,),
            ).fetchone()
            start_id = anchor["start_id"] if anchor and anchor["start_id"] is not None else 0
            rows = conn.execute(
                """
                SELECT * FROM documents
                WHERE claim_id = ? AND id >= ?
                ORDER BY id ASC
                """,
                (claim_id, start_id),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_claims_with_latest_decision(self) -> list[dict[str, Any]]:
        """Return each claim once, paired with its latest-run decision if completed."""
        with self._connect() as conn:
            claim_rows = conn.execute(
                "SELECT * FROM claims ORDER BY updated_at DESC, claim_id ASC"
            ).fetchall()

            results: list[dict[str, Any]] = []
            for crow in claim_rows:
                item = dict(crow)
                payload = json.loads(item["payload_json"])
                item["payload"] = payload

                # Only attach a decision when the latest run is past investigation/HITL pause.
                latest_dec: Optional[dict[str, Any]] = None
                if item["status"] in ("awaiting_review", "approved", "rejected"):
                    drow = conn.execute(
                        "SELECT * FROM decisions WHERE claim_id = ? ORDER BY id DESC LIMIT 1",
                        (item["claim_id"],),
                    ).fetchone()
                    if drow is not None:
                        latest_dec = dict(drow)
                        latest_dec["result"] = json.loads(latest_dec["result_json"])

                item["latest_decision"] = latest_dec
                results.append(item)
            return results

    def get_dashboard_summary(self) -> dict[str, Any]:
        """Compute dashboard counts and recovery totals from each claim's latest run."""
        claims = self.list_claims_with_latest_decision()
        summary = {
            "claims_reviewed": len(claims),
            "awaiting_action": 0,
            "potential_recovery_amount": 0.0,
            "approved_recovery_amount": 0.0,
            "blocked_by_kfk": 0,
            "decision_counts": {
                "yes": 0,
                "no": 0,
                "unclear": 0,
                "awaiting_human_info": 0,
            },
        }
        for item in claims:
            status = item["status"]
            dec = item["latest_decision"]
            if status in ("awaiting_review", "awaiting_human_info", "investigating"):
                summary["awaiting_action"] += 1

            if status in ("awaiting_human_info", "investigating") or dec is None:
                summary["decision_counts"]["awaiting_human_info"] += 1
                continue

            decision_val = dec["decision"]
            if decision_val in summary["decision_counts"]:
                summary["decision_counts"][decision_val] += 1

            amount = float(dec["recoverable_amount"] or 0.0)
            if status == "awaiting_review" and decision_val == "yes" and amount > 0:
                summary["potential_recovery_amount"] += amount
            elif status == "approved" and decision_val == "yes" and amount > 0:
                summary["approved_recovery_amount"] += amount

            result_obj = dec.get("result", {})
            if dec.get("rule_id") == "KFK_SIGNATORY_BLOCKED" or result_obj.get("knock_for_knock_blocked"):
                summary["blocked_by_kfk"] += 1

        summary["potential_recovery_amount"] = round(summary["potential_recovery_amount"], 2)
        summary["approved_recovery_amount"] = round(summary["approved_recovery_amount"], 2)
        return summary

    @staticmethod
    def _hash_password(password: str, salt: str) -> str:
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
        return digest.hex()

    def ensure_default_user(self) -> None:
        """Seed a default local adjuster account if no users exist yet."""
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if count == 0:
                salt = secrets.token_hex(16)
                pw_hash = self._hash_password("adjuster123", salt)
                conn.execute(
                    "INSERT INTO users (username, role, password_hash, salt, created_at) VALUES (?, ?, ?, ?, ?)",
                    ("vasu", "Motor Claims Adjuster", pw_hash, salt, self._utc_now()),
                )

    def register_user(self, username: str, password: str, role: str = "Motor Claims Adjuster") -> tuple[bool, str]:
        """Register a new local adjuster account."""
        clean_user = username.strip()
        if not clean_user:
            return False, "Username cannot be empty."
        if len(password) < 4:
            return False, "Password must be at least 4 characters."
        with self._connect() as conn:
            existing = conn.execute("SELECT 1 FROM users WHERE LOWER(username) = LOWER(?)", (clean_user,)).fetchone()
            if existing is not None:
                return False, f"Username '{clean_user}' already exists."
            salt = secrets.token_hex(16)
            pw_hash = self._hash_password(password, salt)
            conn.execute(
                "INSERT INTO users (username, role, password_hash, salt, created_at) VALUES (?, ?, ?, ?, ?)",
                (clean_user, role.strip() or "Motor Claims Adjuster", pw_hash, salt, self._utc_now()),
            )
            return True, "Account created."

    def authenticate_user(self, username: str, password: str) -> Optional[dict[str, Any]]:
        """Verify username and password against SQLite users table."""
        self.ensure_default_user()
        clean_user = username.strip()
        if not clean_user or not password:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT username, role, password_hash, salt, created_at FROM users WHERE LOWER(username) = LOWER(?)",
                (clean_user,),
            ).fetchone()
            if row is None:
                return None
            candidate = self._hash_password(password, row["salt"])
            if not hmac.compare_digest(candidate, row["password_hash"]):
                return None
            return {"username": row["username"], "role": row["role"], "created_at": row["created_at"]}

    def update_user_role(self, username: str, role: str) -> None:
        """Update an adjuster's displayed role."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET role = ? WHERE LOWER(username) = LOWER(?)",
                (role.strip() or "Motor Claims Adjuster", username.strip()),
            )

    def get_import_fingerprint(self, claim_id: str) -> Optional[str]:
        """Return stored SHA-256 fingerprint for an imported claim, or None."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT row_hash FROM import_fingerprints WHERE claim_id = ?",
                (claim_id,),
            ).fetchone()
            return str(row["row_hash"]) if row is not None else None

    def save_import_fingerprint(self, claim_id: str, row_hash: str) -> None:
        """Persist fingerprint only after a claim row has been processed successfully."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO import_fingerprints (claim_id, row_hash, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(claim_id) DO UPDATE SET
                    row_hash = excluded.row_hash,
                    updated_at = excluded.updated_at
                """,
                (claim_id, row_hash, self._utc_now()),
            )
