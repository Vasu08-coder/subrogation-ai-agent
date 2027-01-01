"""Subrogation Recovery Agent — 5-page Streamlit Adjuster Claims Software."""

from __future__ import annotations

import ast
import os
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

import ui_theme as ui
import welcome
from agent.controller import RunOutcome, SubrogationController
from agent.llm_client import GeminiStructuredClient
from agent.schemas import ClaimRecord, ClaimResult
from data.demo_loader import (
    DEMO_CASES_DIR,
    DEMO_SPECS,
    OfflineDemoSimulatorLLM,
    ensure_demo_case_files,
)
from db.database import SubrogationDB
from integrations.importer import (
    build_excel_template_bytes,
    process_import_batch,
    read_excel_or_csv,
    validate_import_rows,
)
from integrations.sheets_client import fetch_claims_from_google_sheet, is_sheets_configured
from tools.calculator import calculate_worth_pursuing
from tools.letter_writer import render_demand_letter_pdf_bytes
from tools.masking import PIIMasker
from tools.pdf_reader import PageText

load_dotenv()
st.set_page_config(page_title="KnockCheck AI — Subrogation Recovery", page_icon="🛡️", layout="wide")
ui.html(ui.CSS)

S = st.session_state
PAGES = ["Dashboard", "Claims queue", "New claim", "Import claims", "Claim workbench", "How it works"]
PAGE_LABELS = {
    "Dashboard": "📊  Dashboard",
    "Claims queue": "📁  Claims queue",
    "New claim": "➕  New claim",
    "Import claims": "📥  Import claims",
    "Claim workbench": "🛡️  Claim workbench",
    "How it works": "📘  How it works",
}
PAGE_CRUMBS = {
    "Dashboard": "Overview",
    "Claims queue": "All claims",
    "New claim": "New claim intake",
    "Import claims": "Bulk import",
    "Claim workbench": "Claim detail",
    "How it works": "How it works",
}
COVERS = ["comprehensive", "third_party_only", "unknown"]
COVER_NAMES = {
    "comprehensive": "Comprehensive",
    "third_party_only": "Third-party only",
    "unknown": "Unknown",
}
CASES_DIR = Path(__file__).resolve().parent / "data" / "cases"


def _init_session() -> None:
    if "page" not in S:
        S.page = "Dashboard"
    if "live_sessions" not in S:
        S.live_sessions = {}
    if "active_claim_id" not in S:
        S.active_claim_id = None
    if "form_claim" not in S:
        first_label = next(iter(DEMO_SPECS))
        c, docs = ensure_demo_case_files(first_label)
        S.form_claim = c.model_dump()
        S.form_docs = [str(p) for p in docs]
        S.form_version = 1
    if "rerun_confirm" not in S:
        S.rerun_confirm = {}


_init_session()

if not S.get("user"):
    welcome.sign_in_page()
    st.stop()


def _get_db() -> SubrogationDB:
    return SubrogationDB()


def _has_api_key() -> bool:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    return bool(key) and key != "your_google_ai_studio_api_key_here"


def _select_llm():
    return GeminiStructuredClient() if _has_api_key() else OfflineDemoSimulatorLLM()


def _load_sample_into_form(label: str) -> None:
    claim, docs = ensure_demo_case_files(label)
    S.form_claim = claim.model_dump()
    S.form_docs = [str(p) for p in docs]
    S.form_version = S.get("form_version", 0) + 1


def _open_claim(claim_id: str) -> None:
    S.active_claim_id = claim_id
    S.page = "Claim workbench"


def _run_claim_workflow(
    claim: ClaimRecord,
    doc_paths: list[Path],
    use_offline_demo: bool = False,
    enable_opponent_check: bool = True,
) -> None:
    llm = OfflineDemoSimulatorLLM() if use_offline_demo else _select_llm()
    ctrl = SubrogationController(llm=llm, db=_get_db(), enable_opponent_check=enable_opponent_check)
    outcome = ctrl.start_claim(claim, document_paths=doc_paths, enable_opponent_check=enable_opponent_check)
    S.live_sessions[claim.claim_id] = {
        "ctrl": ctrl,
        "outcome": outcome,
        "doc_paths": [str(p) for p in doc_paths],
        "pdf": None,
        "decision": None,
        "sent_note": None,
        "run_no": S.get("global_run_no", 0) + 1,
        "reopened": False,
    }
    S.global_run_no = S.get("global_run_no", 0) + 1
    S.active_claim_id = claim.claim_id
    S.rerun_confirm.pop(claim.claim_id, None)


def _load_all_sample_claims_to_db() -> None:
    """Run all 5 synthetic demo claims with the Offline Demo Simulator into SQLite."""
    db = _get_db()
    for label in DEMO_SPECS:
        claim, docs = ensure_demo_case_files(label)
        ctrl = SubrogationController(llm=OfflineDemoSimulatorLLM(), db=db)
        outcome = ctrl.start_claim(claim, document_paths=docs)
        S.live_sessions[claim.claim_id] = {
            "ctrl": ctrl,
            "outcome": outcome,
            "doc_paths": [str(p) for p in docs],
            "pdf": None,
            "decision": None,
            "sent_note": None,
            "run_no": S.get("global_run_no", 0) + 1,
            "reopened": False,
        }
        S.global_run_no = S.get("global_run_no", 0) + 1


def _build_masker_from_claim(claim: ClaimRecord) -> PIIMasker:
    masker = PIIMasker()
    masker.register_known_entities(
        insured_name=claim.insured_name,
        insured_vehicle=claim.insured_vehicle,
        other_vehicle=claim.other_vehicle,
        policy_number=claim.policy_number,
    )
    return masker


def _resolve_existing_docs(claim_id: str, expected_names: list[str]) -> tuple[list[Path], list[str]]:
    found: list[Path] = []
    missing: list[str] = []
    for name in expected_names:
        candidates = [
            DEMO_CASES_DIR / claim_id / name,
            CASES_DIR / claim_id / name,
        ]
        match = next((p for p in candidates if p.exists()), None)
        if match is not None:
            found.append(match)
        else:
            missing.append(name)
    return found, missing


def _extract_interrupt_questions(audit_rows: list[dict[str, Any]]) -> list[str]:
    for row in reversed(audit_rows):
        if row.get("step_name") == "hitl_interrupt":
            summary = row.get("result_summary", "")
            prefix = "Workflow paused awaiting human input:"
            if prefix in summary:
                raw_list = summary.split(prefix, 1)[1].strip()
                try:
                    parsed = ast.literal_eval(raw_list)
                    if isinstance(parsed, list) and parsed:
                        return [str(q) for q in parsed]
                except Exception:
                    pass
    return ["Please supply the missing third-party insurer or incident cause details."]


def _hydrate_session_from_db(cid: str, db: SubrogationDB) -> dict[str, Any] | None:
    """Reconstruct an interactive workbench session from SQLite after app restart."""
    claim_row = db.get_claim(cid)
    if claim_row is None:
        return None

    claim = ClaimRecord.model_validate(claim_row["payload"])
    status = claim_row["status"]
    latest_dec = db.get_latest_decision(cid) if status in ("awaiting_review", "approved", "rejected") else None
    doc_rows = db.get_claim_documents(cid)
    audit_rows = db.get_audit_trail(cid)

    ctrl = SubrogationController(llm=_select_llm(), db=db)
    masker = _build_masker_from_claim(claim)
    masked_pages = [
        PageText(
            document=d["document_name"],
            page=int(d["page_number"]),
            text=masker.mask(d["masked_text"]),
        )
        for d in doc_rows
    ]
    ctrl._claims[cid] = claim
    ctrl._maskers[cid] = masker
    ctrl._masked_pages_by_claim[cid] = masked_pages

    trace = [
        {
            "step": r["step_name"],
            "tool": r["tool_used"],
            "detail": r["result_summary"],
            "time": r["created_at"][:19].replace("T", " "),
        }
        for r in audit_rows
    ]

    if status in ("awaiting_human_info", "investigating") or latest_dec is None:
        outcome = RunOutcome(
            interrupted=True,
            questions=_extract_interrupt_questions(audit_rows),
            trace=trace,
            masked_pages=masked_pages,
            pii_mapping=masker.mapping,
        )
        decision_state = None
    else:
        result = ClaimResult.model_validate(latest_dec["result"])
        outcome = RunOutcome(
            interrupted=False,
            result=result,
            trace=trace,
            masked_pages=masked_pages,
            pii_mapping=masker.mapping,
        )
        decision_state = status if status in ("approved", "rejected") else None

    expected_doc_names = sorted(
        {
            d["document_name"]
            for d in doc_rows
            if d["document_name"] not in ("adjuster_notes.txt", "adjuster_followup.txt")
        }
    )
    disk_docs, _ = _resolve_existing_docs(cid, expected_doc_names)
    sent_note = None
    for row in reversed(audit_rows):
        if row.get("step_name") == "demand_letter_sent":
            sent_note = row.get("result_summary")
            break

    entry = {
        "ctrl": ctrl,
        "outcome": outcome,
        "doc_paths": [str(p) for p in disk_docs],
        "expected_doc_names": expected_doc_names,
        "pdf": None,
        "decision": decision_state,
        "sent_note": sent_note,
        "run_no": S.get("global_run_no", 0) + 1,
        "reopened": True,
    }
    S.global_run_no = S.get("global_run_no", 0) + 1
    S.live_sessions[cid] = entry
    return entry


def _step_badge(step_name: str, detail: str) -> tuple[str, str, str]:
    low = f"{step_name} {detail}".lower()
    if "interrupt" in low or "paused for adjuster" in low:
        return "PAUSED", "warn", "step-paused"
    if "blocked by kfk" in low or "failed verification" in low or "quotes=0/" in low:
        return "BLOCKED", "bad", "step-blocked"
    if "decision=unclear" in low:
        return "FLAGGED", "warn", "step-paused"
    return "DONE", "ok", ""


def _render_steps_panel(steps: list[dict[str, str]], title: str = "Recorded agent steps") -> None:
    with st.expander(f"{title} ({len(steps)})", expanded=False):
        if not steps:
            st.info("No execution steps recorded for this claim yet.")
            return
        for idx, step in enumerate(steps, 1):
            name = step.get("step", "step").replace("_", " ").capitalize()
            tool = step.get("tool", "Workflow")
            detail = step.get("detail", "")
            badge_text, badge_cls, card_cls = _step_badge(step.get("step", ""), detail)
            ts_html = f" · {ui.safe(step['time'])}" if step.get("time") else ""
            ui.html(
                f'<div class="step {card_cls}">'
                f'<span class="tag {badge_cls}">{badge_text}</span>'
                f'<b>{idx}. {ui.safe(name)}</b><br>'
                f'<span style="font-size:.86rem;color:#334155;">{ui.safe(detail)}</span><br>'
                f'<small style="color:#64748B;">Tool: {ui.safe(tool)}{ts_html}</small>'
                f"</div>"
            )


# ---------------------------------------------------------------------------
# Left Sidebar Navigation
# ---------------------------------------------------------------------------
with st.sidebar:
    ui.html(
        '<div class="sb-brand">'
        '<div class="sb-brand-title">KnockCheck AI</div>'
        '<div class="sb-brand-sub">Adjuster workspace</div>'
        "</div>"
    )
    nav_idx = PAGES.index(S.page) if S.page in PAGES else 0
    chosen_page = st.radio(
        "Navigation",
        PAGES,
        index=nav_idx,
        format_func=lambda p: PAGE_LABELS.get(p, p),
        label_visibility="collapsed",
    )
    if chosen_page != S.page:
        S.page = chosen_page
        st.rerun()

    st.divider()
    user_role = S.get("user_role", "Motor Claims Adjuster")
    ui.profile_card(S.user, user_role)
    p_col, s_col = st.columns(2)
    with p_col.popover("👤 Profile", width="stretch"):
        st.markdown(f"**{S.user}**")
        new_role = st.selectbox(
            "Role",
            ["Motor Claims Adjuster", "Senior Claims Adjuster", "Subrogation Specialist"],
            index=(
                ["Motor Claims Adjuster", "Senior Claims Adjuster", "Subrogation Specialist"].index(user_role)
                if user_role in ["Motor Claims Adjuster", "Senior Claims Adjuster", "Subrogation Specialist"]
                else 0
            ),
            key="profile_role_select",
        )
        if st.button("Save profile", type="primary", width="stretch"):
            _get_db().update_user_role(S.user, new_role)
            S.user_role = new_role
            st.rerun()
    if s_col.button("Sign out", width="stretch"):
        S.clear()
        st.rerun()
    st.caption("Internship project submission for ValueMomentum. Not a ValueMomentum product.")


def _render_workspace_topbar() -> None:
    crumb = PAGE_CRUMBS.get(S.page, S.page)
    initials = ui.user_initials(S.user)
    c_crumb, c_search, c_av = st.columns([2.8, 1.5, 0.28])
    c_crumb.markdown(
        f'<div class="topbar-crumb" style="padding-top:8px;">Adjuster workspace &nbsp;·&nbsp; '
        f'<b style="color:#4F46E5;">{ui.safe(crumb)}</b></div>',
        unsafe_allow_html=True,
    )
    quick_q = c_search.text_input(
        "Quick search",
        value=S.get("queue_search_query", ""),
        placeholder="Search claim ID or insured...",
        label_visibility="collapsed",
        key="topbar_quick_search",
    )
    if quick_q != S.get("queue_search_query", ""):
        S.queue_search_query = quick_q
        if quick_q.strip() and S.page != "Claims queue":
            S.page = "Claims queue"
            st.rerun()
    c_av.markdown(
        f'<div style="text-align:right;padding-top:3px;"><span class="avatar-badge">{ui.safe(initials)}</span></div>',
        unsafe_allow_html=True,
    )
    st.markdown('<hr style="margin:4px 0 14px;border:none;border-top:1px solid #EAECF0;">', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Page 1: Dashboard
# ---------------------------------------------------------------------------
def page_dashboard() -> None:
    st.markdown('<div class="page-title">Recovery overview</div>', unsafe_allow_html=True)
    st.caption(
        "Metrics count each claim once using its latest run in SQLite. "
        "Potential and approved recovery amounts are calculated demand estimates, not money actually recovered."
    )

    db = _get_db()
    summary = db.get_dashboard_summary()
    claims = db.list_claims_with_latest_decision()
    money = lambda x: f"₹{x:,.2f}"

    if summary["claims_reviewed"] == 0:
        with st.container(border=True):
            ui.banner(
                "navy",
                "No claims in the database yet",
                "Load the 5 synthetic sample claims below to explore clear recovery, Knock-for-Knock blocking, "
                "shared fault, missing-info pause, and conflicting evidence — or submit a new claim.",
            )
            c1, c2 = st.columns([1.2, 1])
            with c1:
                if st.button("Load sample claims (Sample Data)", type="primary", width="stretch"):
                    with st.spinner("Loading 5 synthetic sample claims..."):
                        _load_all_sample_claims_to_db()
                    st.success("Loaded 5 synthetic sample claims into SQLite.")
                    st.rerun()
                st.caption("Sample data only: loads synthetic cases CLM-DEMO-01 to CLM-DEMO-05.")
            with c2:
                if st.button("Create a new claim", width="stretch"):
                    S.page = "New claim"
                    st.rerun()
        return

    ui.kpis_saas(
        [
            ("📁", "ki-indigo", "Total claims", str(summary["claims_reviewed"]), f"{summary['awaiting_action']} awaiting action"),
            ("₹", "ki-blue", "Potential recovery", money(summary["potential_recovery_amount"]), "Eligible claims awaiting review"),
            ("✓", "ki-green", "Approved recovery", money(summary["approved_recovery_amount"]), "Adjuster-approved demands only"),
            ("⚠", "ki-red", "Blocked by KFK", str(summary["blocked_by_kfk"]), "GI Council treaty short-circuits"),
        ]
    )

    dc = summary["decision_counts"]
    total_claims = summary["claims_reviewed"]
    completed_claims = sum(1 for c in claims if c["status"] in ("approved", "rejected"))
    completion_pct = int(round((completed_claims / total_claims) * 100)) if total_claims else 0

    col_chart, col_prog = st.columns([1.6, 1], gap="medium")
    with col_chart:
        with st.container(border=True):
            st.markdown('<div class="saas-card-title">Claims by outcome</div>', unsafe_allow_html=True)
            st.markdown('<div class="saas-card-sub">Where every claim in SQLite currently stands</div>', unsafe_allow_html=True)
            chart_df = pd.DataFrame(
                [
                    {"Outcome": "YES (Eligible)", "Count": dc["yes"], "Color": "#059669"},
                    {"Outcome": "NO / KFK", "Count": dc["no"], "Color": "#DC2626"},
                    {"Outcome": "UNCLEAR", "Count": dc["unclear"], "Color": "#D97706"},
                    {"Outcome": "Paused (Info)", "Count": dc["awaiting_human_info"], "Color": "#5B4EF5"},
                ]
            )
            bars = (
                alt.Chart(chart_df)
                .mark_bar(cornerRadiusTopLeft=6, cornerRadiusTopRight=6, width=42)
                .encode(
                    x=alt.X("Outcome:N", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
                    y=alt.Y("Count:Q", title=None, axis=alt.Axis(tickMinStep=1, gridColor="#F1F5F9")),
                    color=alt.Color("Color:N", scale=None, legend=None),
                    tooltip=["Outcome", "Count"],
                )
            )
            labels = bars.mark_text(dy=-8, fontWeight="bold", color="#111827").encode(text="Count:Q")
            st.altair_chart((bars + labels).properties(height=210), width="stretch")

    with col_prog:
        with st.container(border=True):
            st.markdown('<div class="saas-card-title">Review completion</div>', unsafe_allow_html=True)
            st.markdown(
                f'<div style="font-size:1.75rem;font-weight:700;color:#4F46E5;margin:4px 0 4px;">{completion_pct}%</div>',
                unsafe_allow_html=True,
            )
            st.progress(completion_pct / 100.0)
            st.caption(f"{completed_claims} of {total_claims} claims approved or closed ({summary['awaiting_action']} awaiting action)")
            if st.button("Reload 5 sample claims (Sample Data)", type="primary", width="stretch"):
                with st.spinner("Refreshing 5 synthetic sample claims..."):
                    _load_all_sample_claims_to_db()
                st.rerun()
            b1, b2 = st.columns(2)
            if b1.button("Open queue", width="stretch"):
                S.page = "Claims queue"
                st.rerun()
            if b2.button("+ New claim", width="stretch"):
                S.page = "New claim"
                st.rerun()
            st.caption("Sample button loads synthetic CLM-DEMO-01 to CLM-DEMO-05.")

    attn_claims = [c for c in claims if c["status"] in ("awaiting_human_info", "awaiting_review", "investigating")]
    col_attn, col_summary = st.columns([1.6, 1], gap="medium")
    with col_attn:
        with st.container(border=True):
            st.markdown(f'<div class="saas-card-title">Needs attention ({len(attn_claims)})</div>', unsafe_allow_html=True)
            st.markdown('<div class="saas-card-sub">Claims awaiting human review or missing information</div>', unsafe_allow_html=True)
            if not attn_claims:
                st.success("All recorded claims have been reviewed.")
            for item in attn_claims[:5]:
                dec = item["latest_decision"]
                dec_key = dec["decision"].lower() if dec else "paused"
                dec_lbl, dec_tone = ui.DECISION_TONES.get(dec_key, ("PAUSED", "pill-slate"))
                st_lbl = ui.status_label(item["status"])
                st_tone = ui.STATUS_TONES.get(item["status"], ("", "pill-slate"))[1]
                rule_label = dec["rule_id"] if dec else "Awaiting adjuster input"
                amt = money(float(dec["recoverable_amount"])) if dec else "₹0.00"
                c_info, c_btn = st.columns([4.2, 1.0])
                c_info.markdown(
                    f'<div style="padding:2px 0;">'
                    f'<b>{ui.safe(item["claim_id"])}</b> &nbsp;{ui.safe(item["payload"].get("insured_name", ""))} '
                    f'&nbsp;{ui.pill_html(st_lbl, st_tone)} {ui.pill_html(dec_lbl, dec_tone)}<br>'
                    f'<small style="color:#6B7280;">{ui.safe(rule_label)} · Policy {ui.safe(item["policy_number"])} · {ui.safe(amt)}</small>'
                    f"</div>",
                    unsafe_allow_html=True,
                )
                if c_btn.button("Open", key=f"dash_open_{item['claim_id']}", width="stretch"):
                    _open_claim(item["claim_id"])
                    st.rerun()
                st.markdown('<hr style="margin:6px 0;border:none;border-top:1px solid #F3F4F6;">', unsafe_allow_html=True)

    with col_summary:
        with st.container(border=True):
            st.markdown('<div class="saas-card-title">Outcome summary</div>', unsafe_allow_html=True)
            st.markdown('<div class="saas-card-sub">Live counts across SQLite latest runs</div>', unsafe_allow_html=True)
            rows_summary = [
                ("Eligible (YES)", dc["yes"], "pill-green"),
                ("Blocked / NO", dc["no"], "pill-red"),
                ("Unclear (Escalated)", dc["unclear"], "pill-amber"),
                ("Paused (Missing Info)", dc["awaiting_human_info"], "pill-indigo"),
                ("Approved / Closed", completed_claims, "pill-slate"),
            ]
            for label, cnt, tone in rows_summary:
                ui.html(
                    f'<div class="kv-row">'
                    f'<span class="kv-k">{ui.safe(label)}</span>'
                    f'<span>{ui.pill_html(f"{cnt} claim(s)", tone)}</span>'
                    f"</div>"
                )


# ---------------------------------------------------------------------------
# Page 2: Claims Queue
# ---------------------------------------------------------------------------
def page_claims_queue() -> None:
    hdr_l, hdr_r1, hdr_r2 = st.columns([2.6, 1.0, 1.0])
    hdr_l.markdown('<div class="page-title">Recovery claims</div>', unsafe_allow_html=True)
    if hdr_r1.button("Upload / Import file", width="stretch"):
        S.page = "Import claims"
        st.rerun()
    if hdr_r2.button("+ New claim", type="primary", width="stretch"):
        S.page = "New claim"
        st.rerun()

    db = _get_db()
    claims = db.list_claims_with_latest_decision()
    if not claims:
        with st.container(border=True):
            st.info("No claims recorded yet. Load sample claims from the Dashboard or submit one under New claim.")
        return

    with st.container(border=True):
        f1, f2, f3 = st.columns([2.2, 1.1, 1.0])
        query = f1.text_input(
            "Search claims",
            value=S.get("queue_search_query", ""),
            placeholder="Search by Claim ID, Policy number, Insured, or Rule ID...",
            label_visibility="collapsed",
        ).strip().lower()
        S.queue_search_query = query
        status_filter = f2.selectbox(
            "Status filter",
            ["All statuses", "Requires action", "Completed"],
            label_visibility="collapsed",
        )
        decision_filter = f3.selectbox(
            "Decision filter",
            ["All decisions", "YES", "NO", "UNCLEAR", "PAUSED"],
            label_visibility="collapsed",
        )

        def matches(item: dict[str, Any]) -> bool:
            dec = item["latest_decision"] or {}
            dec_lbl = dec.get("decision", "paused").upper() if item["latest_decision"] else "PAUSED"
            if status_filter == "Requires action" and item["status"] not in ("awaiting_human_info", "awaiting_review", "investigating"):
                return False
            if status_filter == "Completed" and item["status"] not in ("approved", "rejected"):
                return False
            if decision_filter != "All decisions" and dec_lbl != decision_filter:
                return False
            if not query:
                return True
            haystack = " ".join(
                [
                    item["claim_id"],
                    item["policy_number"],
                    str(item["payload"].get("insured_name", "")),
                    str(dec.get("rule_id", "")),
                    str(item["status"]),
                ]
            ).lower()
            return query in haystack

        filtered = [c for c in claims if matches(c)]
        st.caption(f"Showing {len(filtered)} of {len(claims)} distinct claims in SQLite")

        if not filtered:
            st.info("No claims match this filter.")
            return

        ui.html(
            '<div class="tbl-hdr">'
            "<span>Claim</span>"
            "<span>Insured &amp; Vehicles</span>"
            "<span>Rule / Reason</span>"
            "<span>Decision</span>"
            "<span>Recoverable</span>"
            "<span>Status</span>"
            "<span>Action</span>"
            "</div>"
        )

        for item in filtered:
            cid = item["claim_id"]
            dec = item["latest_decision"]
            dec_key = dec["decision"].lower() if dec else "paused"
            dec_lbl, dec_tone = ui.DECISION_TONES.get(dec_key, ("PAUSED", "pill-slate"))
            st_lbl = ui.status_label(item["status"])
            st_tone = ui.STATUS_TONES.get(item["status"], ("", "pill-slate"))[1]
            rule_txt = dec["rule_id"] if dec else "Missing info"
            amt = f"₹{float(dec['recoverable_amount']):,.2f}" if dec else "₹0.00"

            c1, c2, c3, c4, c5, c6, c7 = st.columns([1.25, 1.55, 1.5, 0.85, 1.0, 1.05, 0.65])
            c1.markdown(
                f"**{cid}**  \n<small style='color:#6B7280;'>{item['policy_number']}</small>",
                unsafe_allow_html=True,
            )
            c2.markdown(
                f"{item['payload'].get('insured_name', '')}  \n"
                f"<small style='color:#6B7280;'>{item['payload'].get('insured_vehicle', '')} vs "
                f"{item['payload'].get('other_vehicle') or 'None'}</small>",
                unsafe_allow_html=True,
            )
            c3.markdown(
                f"<span style='font-size:.82rem;color:#374151;'>{ui.safe(rule_txt)}</span>  \n"
                f"<small style='color:#6B7280;'>Loss {item['loss_date']}</small>",
                unsafe_allow_html=True,
            )
            c4.markdown(ui.pill_html(dec_lbl, dec_tone), unsafe_allow_html=True)
            c5.markdown(f"**{amt}**", unsafe_allow_html=True)
            c6.markdown(ui.pill_html(st_lbl, st_tone), unsafe_allow_html=True)
            if c7.button("Open", key=f"q_open_{cid}", type="primary" if item["status"] in ("awaiting_human_info", "awaiting_review") else "secondary", width="stretch"):
                _open_claim(cid)
                st.rerun()
            st.markdown('<hr style="margin:6px 0;border:none;border-top:1px solid #F3F4F6;">', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Page 3: New Claim
# ---------------------------------------------------------------------------
def page_new_claim() -> None:
    st.subheader("New claim intake")
    st.caption("Load a synthetic sample case or enter a motor claim and upload supporting PDFs/TXT.")

    st.markdown("#### Quick-load synthetic sample cases")
    sample_cols = st.columns(len(DEMO_SPECS))
    short_names = [
        ("1. Parked Hit", "Clear third-party fault (YES, ₹40,000)"),
        ("2. KFK Blocked", "Blocked by GI Council Knock-for-Knock (NO)"),
        ("3. 50/50 Lane", "Simultaneous lane change (UNCLEAR, 50%)"),
        ("4. Missing Info", "Missing insurer/FIR (Pauses for human input)"),
        ("5. Conflict", "Conflicting FIR vs. witness (UNCLEAR)"),
    ]
    for idx, label in enumerate(DEMO_SPECS):
        btn_label, btn_help = short_names[idx]
        if sample_cols[idx].button(btn_label, key=f"new_sample_{idx}", help=btn_help, width="stretch"):
            _load_sample_into_form(label)
            st.rerun()

    c = S.form_claim
    v = S.form_version

    st.markdown("#### 1. Claim & policy details")
    col1, col2, col3, col4 = st.columns(4)
    claim_id = col1.text_input("Claim ID", value=c["claim_id"], key=f"nc_cid_{v}", help="Letters, numbers, hyphens, and underscores only.").strip()
    policy_number = col2.text_input("Policy number", value=c["policy_number"], key=f"nc_pol_{v}").strip()
    loss_date = col3.text_input("Loss date (YYYY-MM-DD)", value=c["loss_date"], key=f"nc_loss_{v}").strip()
    insured_name = col4.text_input("Insured name", value=c["insured_name"], key=f"nc_name_{v}", help="Masked locally before sending text to the AI.").strip()

    st.markdown("#### 2. Vehicles, insurers & GI Council Knock-for-Knock check")
    left, right = st.columns(2)
    with left:
        insured_vehicle = st.text_input("Insured vehicle", value=c["insured_vehicle"], key=f"nc_iv_{v}").strip()
        insured_insurer = st.text_input("Insured insurer", value=c["insured_insurer"], key=f"nc_ii_{v}").strip()
        insured_cover = st.selectbox(
            "Insured policy cover",
            COVERS,
            index=COVERS.index(c["insured_cover_type"]),
            format_func=COVER_NAMES.get,
            key=f"nc_ic_{v}",
        )
        insured_kfk = st.checkbox(
            "Insured insurer signed GI Council Knock-for-Knock",
            value=bool(c["insured_kfk_signatory"]),
            key=f"nc_ik_{v}",
            help="When both insurers signed Knock-for-Knock on comprehensive policies, inter-insurer recovery is blocked.",
        )
    with right:
        other_vehicle = st.text_input("Other vehicle (optional)", value=c.get("other_vehicle") or "", key=f"nc_ov_{v}").strip()
        other_insurer = st.text_input("Other insurer (leave blank if unknown)", value=c.get("other_insurer") or "", key=f"nc_oi_{v}").strip()
        other_cover = st.selectbox(
            "Other policy cover",
            COVERS,
            index=COVERS.index(c["other_cover_type"]),
            format_func=COVER_NAMES.get,
            key=f"nc_oc_{v}",
        )
        signed_opts = [None, True, False]
        other_kfk = st.selectbox(
            "Other insurer signed Knock-for-Knock",
            signed_opts,
            index=signed_opts.index(c.get("other_kfk_signatory")),
            format_func={None: "Unknown", True: "Yes", False: "No"}.get,
            key=f"nc_ok_{v}",
        )

    st.markdown("#### 3. Paid amounts (deterministic Python math)")
    f1, f2 = st.columns(2)
    insurer_paid = f1.number_input("Insurer paid (INR)", min_value=0.0, value=float(c["insurer_paid"]), step=500.0, key=f"nc_paid_{v}")
    deductible = f2.number_input("Customer deductible (INR)", min_value=0.0, value=float(c["deductible"]), step=500.0, key=f"nc_ded_{v}")

    st.markdown("#### 4. FNOL notes & supporting documents")
    adjuster_notes = st.text_area(
        "FNOL and adjuster notes",
        value=c["adjuster_notes"],
        height=110,
        key=f"nc_notes_{v}",
        help="Personal details are masked locally before any AI call.",
    )
    uploads = st.file_uploader(
        "Upload supporting documents (text-based PDF or TXT)",
        type=["pdf", "txt"],
        accept_multiple_files=True,
        key=f"nc_up_{v}",
    )
    if S.form_docs and not uploads:
        st.caption("Attached sample docs: " + ", ".join(Path(p).name for p in S.form_docs))

    opp_enabled = st.checkbox(
        "Enable Opponent check",
        value=True,
        key=f"nc_opp_{v}",
        help="Argues the adverse party's side after a YES liability finding and flags serious verified objections.",
    )

    if st.button("Run investigation", type="primary"):
        try:
            if not re.fullmatch(r"[A-Za-z0-9_-]+", claim_id):
                raise ValueError("Claim ID may use only letters, numbers, hyphens, and underscores.")
            date.fromisoformat(loss_date)
            claim = ClaimRecord(
                claim_id=claim_id,
                loss_date=loss_date,
                policy_number=policy_number,
                insured_name=insured_name,
                insured_vehicle=insured_vehicle,
                insured_insurer=insured_insurer,
                insured_cover_type=insured_cover,
                insured_kfk_signatory=insured_kfk,
                other_vehicle=other_vehicle or None,
                other_insurer=other_insurer or None,
                other_kfk_signatory=other_kfk,
                other_cover_type=other_cover,
                insurer_paid=insurer_paid,
                deductible=deductible,
                adjuster_notes=adjuster_notes,
            )
            docs = [Path(p) for p in S.form_docs]
            if uploads:
                folder = Path(tempfile.mkdtemp())
                docs = [folder / Path(f.name).name for f in uploads]
                for path, f in zip(docs, uploads):
                    path.write_bytes(f.getvalue())

            S.form_claim = claim.model_dump()
            S.form_docs = [str(p) for p in docs]
            is_sample = claim_id.startswith("CLM-DEMO-") and not uploads
            with st.spinner("Masking PII locally, checking Knock-for-Knock, and running investigation..."):
                _run_claim_workflow(
                    claim,
                    docs,
                    use_offline_demo=(is_sample and not _has_api_key()),
                    enable_opponent_check=opp_enabled,
                )
            S.page = "Claim workbench"
            st.rerun()
        except Exception as exc:
            st.error(f"Could not start investigation: {exc}")


# ---------------------------------------------------------------------------
# Page 4: Import Claims (Excel/CSV & Google Sheets)
# ---------------------------------------------------------------------------
def page_import_claims() -> None:
    st.subheader("Import claims")
    st.caption(
        "Bulk import motor claims from Excel/CSV or a read-only Google Sheet. "
        "Claims are never auto-approved or sent — every processed claim goes to Claims queue for human review."
    )

    with st.expander("Sample packs & template download", expanded=True):
        c_tpl, c_info = st.columns([1, 2.2])
        c_tpl.download_button(
            "Download Excel template (.xlsx)",
            data=build_excel_template_bytes(),
            file_name="subrogation_import_template.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
        )
        c_info.markdown(
            "- **Offline Demo Pack (5 built-in cases):** `data/import_samples/offline_demo_5_samples.xlsx` "
            "+ PDFs in `data/import_samples/offline_demo_docs/` *(exact match required for Offline Demo Simulator)*.\n"
            "- **Live Gemini Batch (10 synthetic rows: 7 valid + 3 invalid):** "
            "`data/import_samples/live_10_claims_sample.xlsx` + PDFs in `data/import_samples/live_10_docs/` "
            "*(requires Live Gemini API)*."
        )
        q1, q2 = st.columns(2)
        samples_root = Path(__file__).resolve().parent / "data" / "import_samples"
        if q1.button("Load 5-case Offline Demo pack", width="stretch"):
            xlsx_p = samples_root / "offline_demo_5_samples.xlsx"
            docs_p = samples_root / "offline_demo_docs"
            S["imp_rows"] = read_excel_or_csv(xlsx_p.read_bytes(), xlsx_p.name)
            S["imp_source"] = "Offline Demo Pack (5 built-in cases)"
            S["imp_docs"] = {p.name: p.read_bytes() for p in sorted(docs_p.iterdir()) if p.is_file()}
            S["imp_results"] = None
            st.rerun()
        if q2.button("Load 10-row Live Gemini sample pack", width="stretch"):
            xlsx_p = samples_root / "live_10_claims_sample.xlsx"
            docs_p = samples_root / "live_10_docs"
            S["imp_rows"] = read_excel_or_csv(xlsx_p.read_bytes(), xlsx_p.name)
            S["imp_source"] = "Live Gemini Sample Pack (10 rows: 7 valid, 3 invalid)"
            S["imp_docs"] = {p.name: p.read_bytes() for p in sorted(docs_p.iterdir()) if p.is_file()}
            S["imp_results"] = None
            st.rerun()

    tab_file, tab_gs = st.tabs(["Excel / CSV Upload", "Google Sheets (Read-Only)"])

    with tab_file:
        sheet_file = st.file_uploader(
            "Upload Excel (.xlsx) or CSV (.csv)",
            type=["xlsx", "csv"],
            key="imp_sheet_up",
        )
        if sheet_file is not None and st.button("Parse uploaded spreadsheet", type="primary"):
            try:
                S["imp_rows"] = read_excel_or_csv(sheet_file.getvalue(), sheet_file.name)
                S["imp_source"] = f"Uploaded file: {sheet_file.name}"
                S["imp_results"] = None
                st.rerun()
            except Exception as exc:
                st.error(f"Could not read spreadsheet: {exc}")

    with tab_gs:
        if is_sheets_configured():
            st.success("Google Sheets service account and Sheet ID are configured in .env (read-only).")
        else:
            st.info(
                "To enable Google Sheets sync, set `GOOGLE_SERVICE_ACCOUNT_FILE` and `GOOGLE_SHEET_ID` "
                "in `.env` (outside the repository). Supporting PDFs/TXT must still be uploaded below."
            )
        if st.button("Sync now", key="gs_sync_btn"):
            try:
                with st.spinner("Reading rows from Google Sheet..."):
                    S["imp_rows"] = fetch_claims_from_google_sheet()
                S["imp_source"] = "Google Sheet (Read-Only Sync)"
                S["imp_results"] = None
                st.success(f"Synced {len(S['imp_rows'])} row(s) from Google Sheet.")
                st.rerun()
            except Exception as exc:
                st.error(f"Google Sheets sync failed: {exc}")

    st.markdown("#### Supporting documents (PDF / TXT)")
    doc_uploads = st.file_uploader(
        "Upload PDF/TXT files referenced in the `document_files` column",
        type=["pdf", "txt"],
        accept_multiple_files=True,
        key="imp_docs_up",
    )
    if doc_uploads:
        docs_map = dict(S.get("imp_docs") or {})
        for uf in doc_uploads:
            docs_map[Path(uf.name).name] = uf.getvalue()
        S["imp_docs"] = docs_map

    uploaded_docs: dict[str, bytes] = S.get("imp_docs") or {}
    if uploaded_docs:
        st.caption(f"Staged documents ready for matching ({len(uploaded_docs)}): " + ", ".join(sorted(uploaded_docs.keys())))

    raw_rows = S.get("imp_rows")
    if not raw_rows:
        st.info("Upload an Excel/CSV file, sync from Google Sheets, or load a sample pack above to preview rows.")
        return

    db = _get_db()
    validated = validate_import_rows(raw_rows, uploaded_docs, db)
    st.markdown(f"#### Row preview — {S.get('imp_source', 'Loaded batch')}")

    counts = {
        "valid_new": sum(1 for r in validated if r.status == "valid_new"),
        "skip_unchanged": sum(1 for r in validated if r.status == "skip_unchanged"),
        "changed_in_progress": sum(1 for r in validated if r.status == "changed_in_progress"),
        "changed_completed": sum(1 for r in validated if r.status == "changed_completed"),
        "invalid": sum(1 for r in validated if r.status == "invalid"),
    }
    ui.kpis(
        [
            ("Total rows", str(len(validated))),
            ("Valid (New)", str(counts["valid_new"])),
            ("Skip (Unchanged)", str(counts["skip_unchanged"])),
            ("Changed (Confirm)", str(counts["changed_in_progress"] + counts["changed_completed"])),
            ("Invalid (Rejected)", str(counts["invalid"])),
        ]
    )

    status_labels = {
        "valid_new": "Valid (Ready)",
        "skip_unchanged": "Skip (Unchanged)",
        "changed_in_progress": "Changed (In-progress — confirm)",
        "changed_completed": "Changed (Completed — separate confirm)",
        "invalid": "Invalid (Error)",
    }
    preview_table = []
    for r in validated:
        note = "; ".join(r.errors) if r.errors else (
            "Unchanged since last processed run" if r.status == "skip_unchanged" else
            f"Existing status '{r.existing_status}' differs from import" if r.status.startswith("changed") else
            "Ready to process"
        )
        preview_table.append(
            {
                "Row": r.row_number,
                "Claim ID": r.claim_id,
                "Preview Status": status_labels.get(r.status, r.status),
                "Documents": ", ".join(r.doc_filenames) or "None",
                "Details": note,
            }
        )
    st.dataframe(preview_table, width="stretch", hide_index=True)

    confirm_in_prog = False
    confirm_comp = False
    if counts["changed_in_progress"] > 0:
        confirm_in_prog = st.checkbox(
            f"Confirm re-run of {counts['changed_in_progress']} changed in-progress claim(s)",
            key="imp_conf_inprog",
        )
    if counts["changed_completed"] > 0:
        confirm_comp = st.checkbox(
            f"Confirm re-run of {counts['changed_completed']} changed COMPLETED (approved/rejected) claim(s) — old audit history will be preserved",
            key="imp_conf_comp",
        )

    st.markdown("#### Batch processing options")
    b1, b2 = st.columns([1.4, 1])
    has_key = _has_api_key()
    mode_options = (
        ["Offline Demo Simulator (5 built-in sample cases only)", "Live Gemini API (.env)"]
        if has_key
        else ["Offline Demo Simulator (5 built-in sample cases only)"]
    )
    default_idx = 0 if "Offline Demo Pack" in (S.get("imp_source") or "") or not has_key else 1
    chosen_mode = b1.radio("Processing engine", mode_options, index=default_idx, key="imp_mode_radio")
    sim_mode = chosen_mode.startswith("Offline")
    if sim_mode:
        b1.caption("Simulator accepts ONLY exact matches to the 5 built-in CLM-DEMO-01..05 sample cases.")
    else:
        b1.caption("Uses Gemini API; stops automatically if quota/rate limits are hit.")

    max_batch = b2.number_input(
        "Max claims to process in this batch",
        min_value=1,
        max_value=20,
        value=5,
        step=1,
        help="Limits how many valid rows are sent in one run to protect live Gemini quota.",
    )
    imp_opp_enabled = b2.checkbox(
        "Enable Opponent check",
        value=True,
        key="imp_opp_chk",
        help="Turn off for comparison runs without the Opponent review step.",
    )

    if st.button("Process valid claims", type="primary"):
        prog = st.progress(0, text="Starting batch import...")

        def on_step(done: int, total: int, cid: str) -> None:
            pct = int(100 * (done - 1) / max(total, 1))
            prog.progress(pct, text=f"Processing {cid} ({done}/{total})...")

        batch_results, live_outcomes = process_import_batch(
            validated_rows=validated,
            uploaded_files=uploaded_docs,
            db=db,
            simulator_mode=sim_mode,
            max_batch_size=int(max_batch),
            confirm_changed_in_progress=confirm_in_prog,
            confirm_changed_completed=confirm_comp,
            enable_opponent_check=imp_opp_enabled,
            progress_callback=on_step,
        )
        prog.progress(100, text="Batch complete.")

        for cid, (ctrl_inst, outcome_obj, doc_paths_list) in live_outcomes.items():
            S.live_sessions[cid] = {
                "ctrl": ctrl_inst,
                "outcome": outcome_obj,
                "doc_paths": [],
                "expected_doc_names": [p.name for p in doc_paths_list],
                "pdf": None,
                "decision": None,
                "sent_note": None,
                "run_no": S.get("global_run_no", 0) + 1,
                "reopened": False,
            }
            S.global_run_no = S.get("global_run_no", 0) + 1

        S["imp_results"] = [
            {
                "Row": r.row_number,
                "Claim ID": r.claim_id,
                "Result": r.outcome_status,
                "Decision": r.decision,
                "Details": r.detail,
            }
            for r in batch_results
        ]

    if S.get("imp_results"):
        st.markdown("#### Batch processing results")
        st.dataframe(S["imp_results"], width="stretch", hide_index=True)
        if st.button("Go to Claims queue"):
            S.page = "Claims queue"
            st.rerun()


# ---------------------------------------------------------------------------
# Page 5: Claim Workbench
# ---------------------------------------------------------------------------
def page_claim_workbench() -> None:
    cid = S.get("active_claim_id")
    db = _get_db()

    if not cid:
        claims = db.list_claims_with_latest_decision()
        if claims:
            cid = claims[0]["claim_id"]
            S.active_claim_id = cid
        else:
            st.info("No claim selected yet. Choose a claim from the Claims queue or create one under New claim.")
            return

    entry = S.live_sessions.get(cid)
    if entry is None:
        entry = _hydrate_session_from_db(cid, db)
    if entry is None:
        st.error(f"Claim `{cid}` was not found in SQLite.")
        return

    _render_workbench(cid, entry)


def _render_decision_banner_and_kpis(result: ClaimResult) -> None:
    opp_changed = result.decision == "unclear" and result.initial_decision == "yes"
    if result.decision == "yes":
        tone, title = "green", "YES: Eligible for subrogation recovery"
    elif result.decision == "unclear":
        tone = "amber"
        if result.opponent_check_failed:
            title = "UNCLEAR: Opponent check failed (initial finding was YES)"
        elif opp_changed:
            title = "UNCLEAR: Changed from YES by Opponent check"
        else:
            title = "UNCLEAR: Escalated for human review"
    else:
        tone = "red"
        title = (
            "NO: Blocked by GI Council Knock-for-Knock"
            if result.knock_for_knock_blocked
            else "NO: Own fault"
            if result.other_party_fault_percent == 0
            else "NO: Not eligible"
        )
    ui.banner(tone, title, f"Rule {result.rule_id}: {result.rule_citation}")
    money = lambda x: f"₹{x:,.2f}"
    if opp_changed and result.initial_fault_percent is not None:
        fault_kpi = ("Initial fault (before check)", f"{result.initial_fault_percent}%", "Initial decision: YES")
        rec_sub = "Held — UNCLEAR"
    else:
        fault_kpi = ("Adverse fault", f"{result.other_party_fault_percent}%", "")
        rec_sub = ""

    ui.kpis(
        [
            fault_kpi,
            ("Total recoverable", money(result.recoverable_amount), rec_sub),
            ("Insurer recovery share", money(result.insurer_recovery), ""),
            ("Customer deductible refund", money(result.customer_deductible_refund), ""),
        ]
    )

    if not result.opponent_check_enabled:
        st.info("Opponent check was turned off for this run.")
    elif result.opponent_check_failed:
        st.error(
            f"**Opponent check status: Check failed** — "
            f"{result.opponent_error or 'The Opponent step could not complete.'} "
            "(This is a check failure, not an objection against the claim.)"
        )
    elif result.opponent_objections:
        serious_ct = sum(
            1 for o in result.opponent_objections if o.severity == "serious" and o.status in ("supported", "not_established")
        )
        if serious_ct:
            st.warning(f"Opponent check raised {len(result.opponent_objections)} objection(s) ({serious_ct} serious). See Evidence & PII tab.")
        else:
            st.info(f"Opponent check raised {len(result.opponent_objections)} minor/unverified note(s); YES maintained. See Evidence & PII tab.")

    for flag in result.conflicts:
        st.warning(flag)


def _render_workbench(cid: str, entry: dict[str, Any]) -> None:
    ctrl: SubrogationController = entry["ctrl"]
    out: RunOutcome = entry["outcome"]
    claim_obj = ctrl._claims[cid]
    claim_dict = claim_obj.model_dump()
    result: ClaimResult | None = out.result

    if entry.get("decision"):
        status = entry["decision"]
    elif out.interrupted:
        status = "awaiting_human_info"
    else:
        status = "awaiting_review"

    has_followup = any(p.document == "adjuster_followup.txt" for p in out.masked_pages)
    adverse_insurer_label = claim_dict.get("other_insurer") or (
        "Supplied in follow-up" if has_followup else "Unknown"
    )
    if st.button("← Back to claims queue", key=f"back_q_{cid}"):
        S.page = "Claims queue"
        st.rerun()

    st_lbl = ui.status_label(status)
    st_tone = ui.STATUS_TONES.get(status, ("", "pill-indigo"))[1]
    ui.html(
        f'<div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:2px 0 10px;">'
        f'<span style="font-size:1.35rem;font-weight:700;color:#111827;">{ui.safe(claim_dict["claim_id"])}</span>'
        f'<span style="font-size:.95rem;color:#6B7280;">{ui.safe(claim_dict["insured_name"])} · Policy {ui.safe(claim_dict["policy_number"])}</span>'
        f'{ui.pill_html(st_lbl, st_tone)}'
        f"</div>"
    )

    for problem in out.unreadable_files:
        st.warning(f"Could not read {problem}. Upload a text-based PDF or TXT file.")

    money = lambda x: f"₹{x:,.2f}"
    kfk_txt = (
        "Blocked (Both GI Council signatories)"
        if result is not None and result.knock_for_knock_blocked
        else "Eligible / Not blocked"
    )

    def _render_kv_summary() -> None:
        opp_html = ""
        if result is not None:
            if not result.opponent_check_enabled:
                opp_html = '<div class="kv-info">Opponent check was turned off for this run.</div>'
            elif result.opponent_check_failed:
                opp_html = (
                    f'<div class="kv-note"><b>Opponent check status: Check failed</b> — '
                    f'{ui.safe(result.opponent_error or "Could not complete.")} '
                    "(Not an objection against the claim.)</div>"
                )
            elif result.opponent_objections:
                serious_ct = sum(
                    1
                    for o in result.opponent_objections
                    if o.severity == "serious" and o.status in ("supported", "not_established")
                )
                note_cls = "kv-note" if serious_ct else "kv-info"
                msg = (
                    f"Opponent check raised {len(result.opponent_objections)} objection(s) ({serious_ct} serious). See Evidence & PII tab."
                    if serious_ct
                    else f"Opponent check raised {len(result.opponent_objections)} minor/unverified note(s); YES maintained. See Evidence & PII tab."
                )
                opp_html = f'<div class="{note_cls}">{ui.safe(msg)}</div>'

        rows = [
            ("Loss date", claim_dict["loss_date"]),
            ("Insured insurer", claim_dict["insured_insurer"]),
            ("Adverse insurer", adverse_insurer_label),
            ("Vehicles", f"{claim_dict['insured_vehicle']} vs {claim_dict.get('other_vehicle') or 'None'}"),
            ("Knock-for-Knock", kfk_txt),
            ("Paid by insurer", money(float(claim_dict["insurer_paid"]))),
            ("Customer deductible", money(float(claim_dict["deductible"]))),
        ]
        if result is not None:
            opp_changed = result.decision == "unclear" and result.initial_decision == "yes"
            fault_val = (
                f"{result.initial_fault_percent}% (initial YES)"
                if opp_changed and result.initial_fault_percent is not None
                else f"{result.other_party_fault_percent}%"
            )
            rows.extend(
                [
                    ("Adverse fault", fault_val),
                    ("Total recoverable", money(result.recoverable_amount)),
                    ("Insurer recovery share", money(result.insurer_recovery)),
                    ("Customer deductible refund", money(result.customer_deductible_refund)),
                ]
            )
        kv_rows = "".join(
            f'<div class="kv-row"><span class="kv-k">{ui.safe(k)}</span><span class="kv-v">{ui.safe(v)}</span></div>'
            for k, v in rows
        )
        ui.html(f'<div class="kv-box">{kv_rows}{opp_html}</div>')

    def _render_rerun_box() -> None:
        with st.expander("Re-run analysis", expanded=False):
            st.caption("Starts a new investigation run for this claim.")
            expected_names = entry.get("expected_doc_names") or [Path(p).name for p in entry.get("doc_paths", [])]
            if entry.get("expected_doc_names") is not None:
                disk_docs, missing_docs = _resolve_existing_docs(cid, expected_names)
            else:
                raw_paths = [Path(p) for p in entry.get("doc_paths", [])]
                disk_docs = [p for p in raw_paths if p.exists()]
                missing_docs = [p.name for p in raw_paths if not p.exists()]
            uploaded_replacements = []
            if missing_docs:
                st.warning("Missing original file(s): " + ", ".join(missing_docs) + ". Upload them again to re-run.")
                uploaded_replacements = st.file_uploader(
                    "Re-upload supporting docs",
                    type=["pdf", "txt"],
                    accept_multiple_files=True,
                    key=f"reup_{cid}_{entry['run_no']}",
                )
            ready_docs = list(disk_docs)
            still_missing = list(missing_docs)
            if uploaded_replacements:
                up_names = {Path(f.name).name for f in uploaded_replacements}
                still_missing = [m for m in missing_docs if m not in up_names]
                if not still_missing:
                    folder = Path(tempfile.mkdtemp())
                    for uf in uploaded_replacements:
                        dest = folder / Path(uf.name).name
                        dest.write_bytes(uf.getvalue())
                        ready_docs.append(dest)

            rerun_opp = st.checkbox(
                "Enable Opponent check",
                value=result.opponent_check_enabled if result is not None else True,
                key=f"rr_opp_{cid}_{entry['run_no']}",
            )
            is_completed = status in ("approved", "rejected")
            if st.button("Re-run analysis", disabled=bool(still_missing), key=f"rerun_btn_{cid}", width="stretch"):
                if is_completed and not S.rerun_confirm.get(cid):
                    S.rerun_confirm[cid] = True
                    st.rerun()
                else:
                    use_off = cid.startswith("CLM-DEMO-") and not _has_api_key()
                    with st.spinner("Running new investigation..."):
                        _run_claim_workflow(
                            claim_obj,
                            ready_docs,
                            use_offline_demo=use_off,
                            enable_opponent_check=rerun_opp,
                        )
                    st.rerun()

            if is_completed and S.rerun_confirm.get(cid):
                st.warning(f"Claim {cid} is already {status.upper()}. Confirm re-run?")
                rc1, rc2 = st.columns(2)
                if rc1.button("Confirm", type="primary", key=f"conf_rr_{cid}", width="stretch"):
                    use_off = cid.startswith("CLM-DEMO-") and not _has_api_key()
                    with st.spinner("Running new investigation..."):
                        _run_claim_workflow(
                            claim_obj,
                            ready_docs,
                            use_offline_demo=use_off,
                            enable_opponent_check=rerun_opp,
                        )
                    st.rerun()
                if rc2.button("Cancel", key=f"canc_rr_{cid}", width="stretch"):
                    S.rerun_confirm.pop(cid, None)
                    st.rerun()

    if out.interrupted:
        ov_l, ov_r = st.columns([1.2, 1], gap="medium")
        with ov_l:
            ui.banner(
                "amber",
                "Action required: agent paused for missing information",
                "\n".join(f"• {q}" for q in out.questions),
            )
            reopened_pause = bool(entry.get("reopened"))
            expected_names = entry.get("expected_doc_names", [])
            disk_docs, missing_docs = _resolve_existing_docs(cid, expected_names) if reopened_pause else ([], [])
            extra_uploads = []
            if reopened_pause and missing_docs:
                st.warning(
                    "Original document(s) missing after restart: "
                    + ", ".join(missing_docs)
                    + ". Re-upload them to continue this claim."
                )
                extra_uploads = st.file_uploader(
                    "Re-upload missing documents",
                    type=["pdf", "txt"],
                    accept_multiple_files=True,
                    key=f"pause_up_{cid}_{entry['run_no']}",
                )

            ready_docs = list(disk_docs)
            still_missing = list(missing_docs)
            if extra_uploads:
                up_names = {Path(f.name).name for f in extra_uploads}
                still_missing = [m for m in missing_docs if m not in up_names]
                if not still_missing:
                    folder = Path(tempfile.mkdtemp())
                    for uf in extra_uploads:
                        dest = folder / Path(uf.name).name
                        dest.write_bytes(uf.getvalue())
                        ready_docs.append(dest)

            reply = st.text_area(
                "Supply missing details",
                key=f"reply_{cid}_{entry['run_no']}_{len(out.trace)}",
                placeholder="Enter the missing third-party insurer or incident details...",
            )
            if st.button("Mask PII & Resume Investigation", type="primary", disabled=bool(still_missing)):
                if not reply.strip():
                    st.error("Enter the missing details before resuming.")
                else:
                    try:
                        with st.spinner("Masking your input locally and resuming investigation..."):
                            if not reopened_pause:
                                entry["outcome"] = ctrl.resume_claim(cid, reply)
                            else:
                                updated_notes = f"{claim_obj.adjuster_notes}\n\nAdjuster follow-up: {reply.strip()}"
                                updated_claim = claim_obj.model_copy(update={"adjuster_notes": updated_notes})
                                use_off = cid.startswith("CLM-DEMO-") and not _has_api_key()
                                _run_claim_workflow(updated_claim, ready_docs, use_offline_demo=use_off)
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not resume investigation: {exc}")
            st.caption("Automatic masking can miss uncommon names; avoid entering unnecessary personal details.")
            _render_steps_panel(out.trace, title="Recorded agent steps")
        with ov_r:
            _render_kv_summary()
            _render_rerun_box()
        return

    assert result is not None
    pursuit_log_note = "Estimated pursuit cost: Not calculated"
    pursuit_input_invalid = False

    tabs = st.tabs(["Overview", "Evidence & PII", "Letter & approval"])

    with tabs[0]:
        ov_l, ov_r = st.columns([1.15, 1], gap="medium")
        with ov_l:
            opp_changed = result.decision == "unclear" and result.initial_decision == "yes"
            if result.decision == "yes":
                tone, title = "green", "YES: Eligible for subrogation recovery"
            elif result.decision == "unclear":
                tone = "amber"
                if result.opponent_check_failed:
                    title = "UNCLEAR: Opponent check failed (initial finding was YES)"
                elif opp_changed:
                    title = "UNCLEAR: Changed from YES by Opponent check"
                else:
                    title = "UNCLEAR: Escalated for human review"
            else:
                tone = "red"
                title = (
                    "NO: Blocked by GI Council Knock-for-Knock"
                    if result.knock_for_knock_blocked
                    else "NO: Own fault"
                    if result.other_party_fault_percent == 0
                    else "NO: Not eligible"
                )
            ui.banner(tone, title, f"Rule {result.rule_id}: {result.rule_citation}")

            if result.decision == "yes" and result.insurer_recovery > 0:
                with st.container(border=True):
                    st.markdown("**Worth pursuing (advisory estimate)**")
                    wc1, wc2 = st.columns([1.05, 1.85])
                    raw_cost = wc1.text_input(
                        "Estimated pursuit cost (INR, estimate)",
                        value="",
                        placeholder="Leave blank if unknown",
                        key=f"pursuit_cost_{cid}_{entry['run_no']}",
                        help="Advisory only: Net = Insurer recovery share minus estimated pursuit cost.",
                    ).strip()
                    if raw_cost == "":
                        worth = calculate_worth_pursuing(result.insurer_recovery, None)
                        wc2.info("**Not calculated** — enter an estimated pursuit cost to compare against the insurer recovery share.")
                    else:
                        try:
                            parsed_cost = float(raw_cost.replace(",", "").replace("₹", "").strip())
                            worth = calculate_worth_pursuing(result.insurer_recovery, parsed_cost)
                            pursuit_log_note = (
                                f"Estimated pursuit cost: INR {worth.estimated_pursuit_cost:,.2f} | "
                                f"Net insurer share: INR {worth.net_estimated_recovery:,.2f} ({worth.status_label})"
                            )
                            if worth.worth_pursuing:
                                wc2.success(
                                    f"**{worth.status_label}** — Insurer share ₹{worth.insurer_recovery_share:,.2f} "
                                    f"− Estimated cost ₹{worth.estimated_pursuit_cost:,.2f} = **₹{worth.net_estimated_recovery:,.2f}**"
                                )
                            else:
                                wc2.warning(
                                    f"**{worth.status_label}** — Insurer share ₹{worth.insurer_recovery_share:,.2f} "
                                    f"− Estimated cost ₹{worth.estimated_pursuit_cost:,.2f} = **₹{worth.net_estimated_recovery:,.2f}**"
                                )
                        except ValueError as exc:
                            pursuit_input_invalid = True
                            wc2.error(f"Invalid estimated pursuit cost: {exc}")
                    st.caption("Advice only — based on insurer recovery share minus estimated pursuit cost. Does not change liability or approve anything.")

            _render_steps_panel(out.trace, title="Recorded agent steps")
            _render_rerun_box()

        with ov_r:
            _render_kv_summary()
            for flag in result.conflicts:
                st.warning(flag)

    with tabs[1]:
        masked = st.toggle("What Gemini Sees (Masked PII)", value=True, key=f"pii_tog_{cid}")
        st.caption("Showing masked text." if masked else "Local Adjuster View (Restored PII)")
        tokens = sorted(out.pii_mapping.items(), key=lambda kv: -len(kv[1]))

        def view(value: str) -> str:
            if not masked:
                return ctrl.restore_letter(cid, value)
            for token, original in tokens:
                value = re.sub(re.escape(original), lambda _: token, value, flags=re.I)
            return value

        for ev in result.evidence:
            tag = '<span class="tag ok">VERIFIED</span>' if ev.verified else '<span class="tag bad">FAILED</span>'
            ui.html(
                f'<div class="card">{tag}<b>{ui.safe(f"[{ev.document} | Page {ev.page}]")}</b>'
                f"<br>{ui.safe(view(ev.quote))}</div>"
            )
        if not result.evidence:
            st.info("No documentary evidence quotes attached to this decision.")

        if result.opponent_objections:
            st.markdown("#### Opponent check objections")
            for idx, obj in enumerate(result.opponent_objections, 1):
                sev_cls = "bad" if obj.severity == "serious" else "navy-bg"
                status_lbl = obj.status.replace("_", " ").upper()
                quote_html = ""
                if obj.quote:
                    q_flag = "VERIFIED" if obj.quote_verified else "UNVERIFIED"
                    loc_txt = f"[{obj.document or 'doc'} | Page {obj.page or '?'}]"
                    quote_html = f"<br><small><b>{ui.safe(loc_txt)} ({q_flag}):</b> {ui.safe(view(obj.quote))}</small>"
                elif obj.missing_document:
                    quote_html = f"<br><small><b>Missing document type:</b> {ui.safe(obj.missing_doc_type or 'unspecified')}</small>"
                ui.html(
                    f'<div class="card">'
                    f'<span class="tag {sev_cls}">{obj.severity.upper()} · {status_lbl}</span>'
                    f'<b>Objection {idx}</b><br>{ui.safe(view(obj.text))}{quote_html}'
                    f"</div>"
                )

        with st.expander("Parsed documents"):
            for page in out.masked_pages:
                st.markdown(f"**{page.document}, page {page.page}**")
                st.text(view(page.text))

        with st.expander(f"Local PII token vault ({len(out.pii_mapping)} tokens)"):
            if masked:
                st.info("Switch off the masked toggle to inspect original values.")
            else:
                st.table([{"Token": k, "Original": o} for k, o in out.pii_mapping.items()])

    with tabs[2]:
        eligible = result.decision == "yes" and result.recoverable_amount > 0
        locked = entry.get("decision") is not None
        letter = ""
        if eligible:
            left, right = st.columns(2)
            letter = left.text_area(
                "Letter to approve (restored, editable)",
                ctrl.restore_letter(cid, result.draft_letter_masked),
                height=380,
                key=f"letter_{cid}_{entry['run_no']}",
                disabled=locked,
            )
            right.text_area(
                "Masked draft letter (read-only)",
                result.draft_letter_masked,
                height=380,
                key=f"masked_{cid}_{entry['run_no']}",
                disabled=True,
            )
        else:
            st.info("No demand letter is drafted for this outcome. Record your review disposition below.")

        remark = st.text_input("Adjuster notes", key=f"remark_{cid}_{entry['run_no']}", disabled=locked)
        full_decision_note = f"{remark} | {pursuit_log_note}".strip(" |")

        if eligible:
            b_app, b_send, b_send_mask, b_rej = st.columns(4)
            if b_app.button("Approve & Generate PDF", type="primary", disabled=locked or pursuit_input_invalid, width="stretch"):
                try:
                    pdf = render_demand_letter_pdf_bytes(
                        ctrl.restore_letter(cid, letter),
                        result,
                        approved_by=S.user,
                    )
                    ctrl.record_human_decision(cid, "approve", result, notes=f"{S.user}: {full_decision_note}")
                    entry["pdf"] = pdf
                    entry["decision"] = "approved"
                    st.rerun()
                except Exception as exc:
                    st.error(f"Approval failed: {exc}")

            if b_send.button("Send letter", disabled=locked or pursuit_input_invalid, width="stretch"):
                try:
                    restored_body = ctrl.restore_letter(cid, letter)
                    pdf = render_demand_letter_pdf_bytes(restored_body, result, approved_by=S.user)
                    ctrl.record_human_decision(cid, "approve", result, notes=f"SENT by {S.user}: {full_decision_note}")
                    recipient = claim_dict.get("other_insurer") or "Adverse Party"
                    msg = f"Restored demand letter prepared & logged for dispatch to {recipient} by {S.user}."
                    ctrl.db.log_audit(cid, "demand_letter_sent", "AdjusterWorkbench", msg, human_action="send")
                    entry["pdf"] = pdf
                    entry["decision"] = "approved"
                    entry["sent_note"] = msg
                    entry["dispatch_text"] = restored_body
                    st.rerun()
                except Exception as exc:
                    st.error(f"Send failed: {exc}")

            if b_send_mask.button("Send masked draft", disabled=locked or pursuit_input_invalid, width="stretch"):
                try:
                    pdf = render_demand_letter_pdf_bytes(
                        result.draft_letter_masked,
                        result,
                        approved_by=S.user,
                    )
                    ctrl.record_human_decision(cid, "approve", result, notes=f"SENT MASKED by {S.user}: {full_decision_note}")
                    recipient = claim_dict.get("other_insurer") or "Adverse Party"
                    msg = f"Masked demand draft prepared & logged for dispatch to {recipient} by {S.user}."
                    ctrl.db.log_audit(cid, "demand_letter_sent", "AdjusterWorkbench", msg, human_action="send_masked")
                    entry["pdf"] = pdf
                    entry["decision"] = "approved"
                    entry["sent_note"] = msg
                    entry["dispatch_text"] = result.draft_letter_masked
                    st.rerun()
                except Exception as exc:
                    st.error(f"Send masked draft failed: {exc}")

            if b_rej.button("Reject", disabled=locked or pursuit_input_invalid, width="stretch"):
                ctrl.record_human_decision(cid, "reject", result, notes=f"{S.user}: {full_decision_note}")
                entry["decision"] = "rejected"
                st.rerun()
        else:
            if st.button("Close review as not recoverable", disabled=locked, width="stretch"):
                ctrl.record_human_decision(cid, "reject", result, notes=f"{S.user}: {remark}")
                entry["decision"] = "rejected"
                st.rerun()

        if entry.get("sent_note"):
            st.success(entry["sent_note"])

        dl1, dl2 = st.columns(2)
        if entry.get("pdf"):
            dl1.download_button(
                "Download demand letter (PDF)",
                entry["pdf"],
                f"demand_{cid}.pdf",
                "application/pdf",
                width="stretch",
            )
        elif entry.get("decision") == "approved" and eligible:
            restored_pdf = render_demand_letter_pdf_bytes(
                ctrl.restore_letter(cid, result.draft_letter_masked),
                result,
                approved_by=S.user,
            )
            dl1.download_button(
                "Download demand letter (PDF)",
                restored_pdf,
                f"demand_{cid}.pdf",
                "application/pdf",
                width="stretch",
            )
        if entry.get("dispatch_text"):
            dl2.download_button(
                "Download email notice (.txt)",
                entry["dispatch_text"],
                f"notice_{cid}.txt",
                "text/plain",
                width="stretch",
            )


# ---------------------------------------------------------------------------
# Workspace Top Bar & Page Router
# ---------------------------------------------------------------------------
_render_workspace_topbar()
if S.page == "Dashboard":
    page_dashboard()
elif S.page == "Claims queue":
    page_claims_queue()
elif S.page == "New claim":
    page_new_claim()
elif S.page == "Import claims":
    page_import_claims()
elif S.page == "Claim workbench":
    page_claim_workbench()
else:
    welcome.render_how_it_works_page()
