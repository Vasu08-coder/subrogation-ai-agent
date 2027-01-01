"""PDF extraction, page-wise keyword search, and verbatim quote verification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass
class PageText:
    """Text extracted from a single page of a document."""

    document: str
    page: int
    text: str


class UnreadablePDFError(RuntimeError):
    """Raised when a PDF cannot be parsed or contains no extractable text."""


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def read_pdf_pages(pdf_path: str | Path) -> list[PageText]:
    """Extract text page-by-page from a text-based PDF using pdfplumber."""
    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError(
            "pdfplumber is required to read PDF files. Run: pip install -r requirements.txt"
        ) from exc

    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    pages: list[PageText] = []
    try:
        with pdfplumber.open(path) as pdf:
            for idx, page in enumerate(pdf.pages, start=1):
                extracted = (page.extract_text() or "").strip()
                pages.append(PageText(document=path.name, page=idx, text=extracted))
    except Exception as exc:
        raise UnreadablePDFError(
            f"Could not read PDF '{path.name}'. Please provide a text-based PDF or plain text version."
        ) from exc

    if not any(p.text for p in pages):
        raise UnreadablePDFError(
            f"PDF '{path.name}' contains no extractable text (possibly scanned). Please provide a text version."
        )
    return pages


def read_text_file(text_path: str | Path) -> list[PageText]:
    """Load a plain-text document as page 1 for uniform downstream search and verification."""
    path = Path(text_path)
    if not path.exists():
        raise FileNotFoundError(f"Text file not found: {path}")
    content = path.read_text(encoding="utf-8").strip()
    return [PageText(document=path.name, page=1, text=content)]


def verify_verbatim_quote(quote: str, pages: Iterable[PageText], document: str | None = None, page: int | None = None) -> bool:
    """Verify that quote exists verbatim (case/whitespace normalized) in parsed pages."""
    normalized_quote = _normalize_ws(quote)
    if not normalized_quote or len(normalized_quote) < 6:
        return False

    for p in pages:
        if document and p.document != document:
            continue
        if page is not None and p.page != page:
            continue
        if normalized_quote in _normalize_ws(p.text):
            return True
    return False


def search_pages(pages: Iterable[PageText], keywords: list[str], top_k: int = 5) -> list[PageText]:
    """Deterministic page-wise keyword search across claim documents."""
    clean_keywords = [kw.strip().lower() for kw in keywords if kw.strip()]
    if not clean_keywords:
        return []

    scored: list[tuple[int, PageText]] = []
    for p in pages:
        lowered = p.text.lower()
        score = sum(1 for kw in clean_keywords if kw in lowered)
        if score > 0:
            scored.append((score, p))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [p for _, p in scored[:top_k]]
