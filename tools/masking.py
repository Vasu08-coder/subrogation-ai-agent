"""Local reversible PII masker for Indian motor claim texts."""

from __future__ import annotations

import re
from typing import Iterable, Optional


class PIIMasker:
    """Masks sensitive PII before LLM calls and restores it locally after approval."""

    # Indian vehicle registration numbers: e.g., MH12AB1234, KA-01-MJ-4321, DL 8C AA 1234
    _REG_PATTERN = re.compile(
        r"\b[A-Z]{2}[-\s]?\d{1,2}[-\s]?[A-Z]{1,3}[-\s]?\d{3,4}\b"
    )
    # Indian driving licence formats: e.g., MH14 20180012345, DL-0420110149646
    _DL_PATTERN = re.compile(
        r"\b[A-Z]{2}[-\s]?\d{2}[-\s]?(?:19|20)\d{2}[-\s]?\d{6,8}\b"
    )
    # Indian phone numbers (+91 or 10-digit starting with 6-9)
    _PHONE_PATTERN = re.compile(
        r"(?<!\d)(?:\+91[-\s]?|0)?[6-9]\d{4}[-\s]?\d{5}(?!\d)"
    )
    # Email addresses
    _EMAIL_PATTERN = re.compile(
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
    )
    # Labeled street address lines (group 1 = label, group 2 = street value)
    _ADDRESS_PATTERN = re.compile(
        r"(?i)(\baddress\s*:\s*)([^\n]+)"
    )

    def __init__(self) -> None:
        self._token_to_original: dict[str, str] = {}
        self._original_to_token: dict[str, str] = {}
        self._counters: dict[str, int] = {}

    def _get_or_create_token(self, prefix: str, original: str, fixed_token: Optional[str] = None) -> str:
        if original in self._original_to_token:
            return self._original_to_token[original]
        if fixed_token and fixed_token not in self._token_to_original:
            token = fixed_token
        else:
            self._counters[prefix] = self._counters.get(prefix, 0) + 1
            token = f"[{prefix}_{self._counters[prefix]}]"
        self._original_to_token[original] = token
        self._token_to_original[token] = original
        return token

    def register_known_entities(
        self,
        insured_name: Optional[str] = None,
        insured_vehicle: Optional[str] = None,
        other_vehicle: Optional[str] = None,
        policy_number: Optional[str] = None,
        extra_names: Optional[Iterable[str]] = None,
    ) -> None:
        """Pre-register known claim identifiers for consistent semantic tokens."""
        if insured_name and insured_name.strip():
            self._get_or_create_token("PERSON", insured_name.strip(), "[INSURED_PERSON]")
        if insured_vehicle and insured_vehicle.strip():
            self._get_or_create_token("VEHICLE", insured_vehicle.strip(), "[INSURED_VEHICLE]")
        if other_vehicle and other_vehicle.strip():
            self._get_or_create_token("VEHICLE", other_vehicle.strip(), "[THIRD_PARTY_VEHICLE]")
        if policy_number and policy_number.strip():
            self._get_or_create_token("POLICY", policy_number.strip(), "[POLICY_NUMBER]")
        if extra_names:
            for name in extra_names:
                if name and name.strip():
                    self._get_or_create_token("PERSON", name.strip())

    def mask(self, text: str) -> str:
        """Replace PII in text with deterministic placeholder tokens."""
        if not text:
            return text

        masked = text

        # 1. Replace pre-registered exact entities first (longest first to avoid partial overlaps)
        known_items = sorted(self._original_to_token.items(), key=lambda kv: len(kv[0]), reverse=True)
        for original, token in known_items:
            if original:
                pattern = re.compile(re.escape(original), re.IGNORECASE)
                masked = pattern.sub(token, masked)

        # 2. Replace regex-detected PII (DL before REG so DL prefix isn't split)
        masked = self._DL_PATTERN.sub(
            lambda m: self._get_or_create_token("DL", m.group(0)), masked
        )
        masked = self._REG_PATTERN.sub(
            lambda m: self._get_or_create_token("REG_NO", m.group(0)), masked
        )
        masked = self._PHONE_PATTERN.sub(
            lambda m: self._get_or_create_token("PHONE", m.group(0)), masked
        )
        masked = self._EMAIL_PATTERN.sub(
            lambda m: self._get_or_create_token("EMAIL", m.group(0)), masked
        )
        masked = self._ADDRESS_PATTERN.sub(
            lambda m: f"{m.group(1)}{self._get_or_create_token('ADDRESS', m.group(2).strip())}",
            masked,
        )
        return masked

    def restore(self, text: str) -> str:
        """Restore masked tokens back to original values locally."""
        if not text:
            return text
        restored = text
        for token, original in self._token_to_original.items():
            restored = restored.replace(token, original)
        return restored

    @property
    def mapping(self) -> dict[str, str]:
        """Return a copy of token -> original mapping for audit/UI inspection."""
        return dict(self._token_to_original)

    @property
    def masked_count(self) -> int:
        """Number of unique PII values currently tracked."""
        return len(self._token_to_original)
