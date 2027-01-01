"""ReportLab PDF exporter for approved Subrogation Recovery Demand Letters."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from agent.schemas import ClaimResult


def render_demand_letter_pdf_bytes(
    letter_text: str,
    result: ClaimResult,
    approved_by: str = "Claims Adjuster",
) -> bytes:
    """Render an approved, PII-restored demand letter into a formatted PDF byte stream."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"Subrogation Demand - {result.claim_id}",
    )

    styles = getSampleStyleSheet()
    header_style = ParagraphStyle(
        "SubroHeader",
        parent=styles["Heading1"],
        fontSize=15,
        textColor=colors.HexColor("#0F2942"),
        spaceAfter=6,
    )
    meta_style = ParagraphStyle(
        "SubroMeta",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    body_style = ParagraphStyle(
        "SubroBody",
        parent=styles["Normal"],
        fontSize=10.5,
        leading=14.5,
        spaceAfter=6,
    )
    footer_style = ParagraphStyle(
        "SubroFooter",
        parent=styles["Normal"],
        fontSize=8.5,
        textColor=colors.HexColor("#334155"),
        spaceBefore=12,
    )

    story = [
        Paragraph("SUBROGATION RECOVERY DEMAND LETTER", header_style),
        Paragraph(
            f"Claim ID: <b>{escape(result.claim_id)}</b> &nbsp;|&nbsp; "
            f"Rule: <b>{escape(result.rule_id)}</b> &nbsp;|&nbsp; "
            f"Status: <b>APPROVED FOR ISSUE</b>",
            meta_style,
        ),
    ]

    summary_rows = [
        ["Recovery Component", "Amount / Value"],
        ["Adverse Party Fault Share", f"{result.other_party_fault_percent}%"],
        ["Insurer Recovery Share", f"INR {result.insurer_recovery:,.2f}"],
        ["Customer Deductible Refund Share", f"INR {result.customer_deductible_refund:,.2f}"],
        ["Total Recoverable Demand", f"INR {result.recoverable_amount:,.2f}"],
    ]
    summary_table = Table(summary_rows, colWidths=[95 * mm, 70 * mm])
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F2942")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.whitesmoke, colors.white]),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E2E8F0")),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(summary_table)
    story.append(Spacer(1, 10))

    # Strip the pending-approval draft disclaimer if still present
    cleaned_text = letter_text.replace(
        "(Draft pending Human Claims Adjuster approval — not valid until approved)",
        "",
    ).strip()

    for paragraph in cleaned_text.split("\n\n"):
        lines = "<br/>".join(escape(line) for line in paragraph.splitlines())
        if lines.strip():
            story.append(Paragraph(lines, body_style))

    story.append(
        Paragraph(
            f"<b>Human-in-the-Loop Approval:</b> Reviewed and approved by {escape(approved_by)}. "
            f"Statutory Basis: {escape(result.rule_citation)}.",
            footer_style,
        )
    )

    doc.build(story)
    return buffer.getvalue()


def save_demand_letter_pdf(
    output_path: str | Path,
    letter_text: str,
    result: ClaimResult,
    approved_by: str = "Claims Adjuster",
) -> Path:
    """Write the formatted PDF demand letter to disk."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf_bytes = render_demand_letter_pdf_bytes(letter_text, result, approved_by=approved_by)
    path.write_bytes(pdf_bytes)
    return path


def create_text_pdf(output_path: str | Path, title: str, pages_lines: list[list[str]]) -> Path:
    """Generate a clean text-based multi-page PDF (used for synthetic FIRs/invoices/witness docs)."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=title,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading2"],
        fontSize=13,
        textColor=colors.HexColor("#1E293B"),
        spaceAfter=10,
    )
    line_style = ParagraphStyle(
        "DocLine",
        parent=styles["Normal"],
        fontSize=10.5,
        leading=15,
        spaceAfter=6,
    )

    from reportlab.platypus import PageBreak

    story = []
    for idx, lines in enumerate(pages_lines):
        if idx == 0:
            story.append(Paragraph(escape(title), title_style))
        for line in lines:
            story.append(Paragraph(escape(line), line_style))
        if idx < len(pages_lines) - 1:
            story.append(PageBreak())

    doc.build(story)
    return path
