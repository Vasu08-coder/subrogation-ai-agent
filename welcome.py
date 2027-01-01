"""Home landing page, separate Sign-in / Registration page, and guide."""

from __future__ import annotations

import streamlit as st

import ui_theme as ui

STEPS = [
    ("1. Read & mask claim", "Extracts FNOL notes and PDFs with page numbers. Masks names, plates, phones, and emails locally first."),
    ("2. Check Knock-for-Knock", "Stops recovery immediately when both insurers signed India's GI Council Knock-for-Knock agreement."),
    ("3. Investigate & verify", "Searches PDFs, matches a driving rule, checks every quote word-for-word, and runs Opponent review."),
    ("4. Adjuster decides", "Python calculates the rupee split and net pursuit advice. An adjuster approves, sends, or rejects."),
]


def workflow_cards() -> None:
    ui.html(
        '<div class="kpis">'
        + "".join(
            f'<div class="kpi"><b>{ui.safe(title)}</b><div class="sub" style="margin-top:6px;font-size:.84rem;color:#334155;">{ui.safe(desc)}</div></div>'
            for title, desc in STEPS
        )
        + "</div>"
    )


def _render_top_navbar(show_auth_buttons: bool = True) -> None:
    c_brand, c_links, c_in, c_reg = st.columns([1.8, 2.8, 0.9, 1.0])
    c_brand.markdown('<div class="hero-brand">KNOCKCHECK AI</div>', unsafe_allow_html=True)
    c_links.markdown(
        '<div class="hero-nav-links">'
        "<span>Knock-for-Knock Gate</span>"
        "<span>Evidence Audit</span>"
        "<span>Adjuster Workbench</span>"
        "</div>",
        unsafe_allow_html=True,
    )
    if show_auth_buttons:
        if c_in.button("Sign in", key="nav_signin", width="stretch"):
            st.session_state.auth_view = "signin"
            st.rerun()
        if c_reg.button("Register", key="nav_register", type="primary", width="stretch"):
            st.session_state.auth_view = "register"
            st.rerun()
    else:
        if c_reg.button("← Home", key="nav_back_home", width="stretch"):
            st.session_state.auth_view = "landing"
            st.rerun()
    st.markdown('<hr style="margin:6px 0 18px;border:none;border-top:1px solid #E2E8F0;">', unsafe_allow_html=True)


def _render_workflow_preview_frame() -> None:
    svg_graph = """
<svg viewBox="0 0 460 235" width="100%" xmlns="http://www.w3.org/2000/svg" style="display:block;">
  <defs>
    <marker id="arr" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
      <path d="M0,0 L0,6 L6,3 z" fill="#64748B"/>
    </marker>
  </defs>
  <!-- Connectors -->
  <line x1="125" y1="52" x2="175" y2="52" stroke="#94A3B8" stroke-width="2" marker-end="url(#arr)"/>
  <line x1="295" y1="52" x2="345" y2="52" stroke="#94A3B8" stroke-width="2" marker-end="url(#arr)"/>
  <line x1="235" y1="78" x2="235" y2="112" stroke="#94A3B8" stroke-width="2" marker-end="url(#arr)"/>
  <line x1="175" y1="138" x2="125" y2="138" stroke="#94A3B8" stroke-width="2" marker-end="url(#arr)"/>
  <line x1="295" y1="138" x2="345" y2="138" stroke="#94A3B8" stroke-width="2" marker-end="url(#arr)"/>
  <line x1="235" y1="164" x2="235" y2="188" stroke="#94A3B8" stroke-width="2" marker-end="url(#arr)"/>

  <!-- Node 1: PII Mask -->
  <rect x="15" y="26" width="110" height="52" rx="8" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>
  <circle cx="33" cy="52" r="9" fill="#E0E7FF"/>
  <text x="50" y="48" font-family="sans-serif" font-size="11" font-weight="700" fill="#0F2942">PII Masker</text>
  <text x="50" y="63" font-family="sans-serif" font-size="9.5" fill="#64748B">Local tokens</text>

  <!-- Node 2: Knock-for-Knock -->
  <rect x="175" y="26" width="120" height="52" rx="8" fill="#EEF2FF" stroke="#4F46E5" stroke-width="1.8"/>
  <circle cx="193" cy="52" r="9" fill="#4F46E5"/>
  <text x="208" y="48" font-family="sans-serif" font-size="11" font-weight="700" fill="#1E1B4B">KFK Gate</text>
  <text x="208" y="63" font-family="sans-serif" font-size="9.5" fill="#4338CA">GI Council check</text>

  <!-- Node 3: Blocked / Stop -->
  <rect x="345" y="26" width="102" height="52" rx="8" fill="#FEF2F2" stroke="#EF4444" stroke-width="1.4"/>
  <text x="396" y="48" text-anchor="middle" font-family="sans-serif" font-size="10.5" font-weight="700" fill="#991B1B">KFK Blocked</text>
  <text x="396" y="63" text-anchor="middle" font-family="sans-serif" font-size="9.5" fill="#B91C1C">0% · No recovery</text>

  <!-- Node 4: PDF Search & Rules -->
  <rect x="175" y="112" width="120" height="52" rx="8" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>
  <text x="235" y="134" text-anchor="middle" font-family="sans-serif" font-size="11" font-weight="700" fill="#0F2942">PDF + MV Rules</text>
  <text x="235" y="149" text-anchor="middle" font-family="sans-serif" font-size="9.5" fill="#64748B">Verbatim quotes</text>

  <!-- Node 5: HITL Pause -->
  <rect x="15" y="112" width="110" height="52" rx="8" fill="#FFFBEB" stroke="#D97706" stroke-width="1.4"/>
  <text x="70" y="134" text-anchor="middle" font-family="sans-serif" font-size="10.5" font-weight="700" fill="#92400E">Ask Adjuster</text>
  <text x="70" y="149" text-anchor="middle" font-family="sans-serif" font-size="9.5" fill="#B45309">Missing info</text>

  <!-- Node 6: Opponent Check -->
  <rect x="345" y="112" width="102" height="52" rx="8" fill="#FFFFFF" stroke="#0F2942" stroke-width="1.5"/>
  <text x="396" y="134" text-anchor="middle" font-family="sans-serif" font-size="10.5" font-weight="700" fill="#0F2942">Opponent</text>
  <text x="396" y="149" text-anchor="middle" font-family="sans-serif" font-size="9.5" fill="#475569">Adverse review</text>

  <!-- Node 7: Final Adjuster Approval -->
  <rect x="105" y="188" width="260" height="40" rx="8" fill="#ECFDF5" stroke="#059669" stroke-width="1.6"/>
  <text x="235" y="212" text-anchor="middle" font-family="sans-serif" font-size="10.2" font-weight="700" fill="#065F46">Adjuster Approves · PDF &amp; Pursuit Net</text>
</svg>
"""
    ui.html(
        '<div class="preview-frame">'
        '<div class="preview-frame-bar">'
        "<span>KNOCKCHECK AI · WORKBENCH</span>"
        '<span class="preview-frame-dots"><i></i><i></i><i></i></span>'
        "</div>"
        f'<div class="preview-frame-body">{svg_graph}</div>'
        "</div>"
    )


def _render_landing_home() -> None:
    _render_top_navbar(show_auth_buttons=True)

    col_left, col_right = st.columns([1.08, 1.0], gap="large")
    with col_left:
        ui.html(
            '<h1 class="hero-h1">Experience <span>Knock-for-Knock</span> subrogation AI in action</h1>'
            '<p class="hero-lead">Checks whether motor claim recovery is allowed, quotes verified documentary '
            "evidence, calculates the rupee split deterministically, and leaves final approval to an adjuster.</p>"
            '<p class="hero-sub">Built to stop motor claims leakage: PII is masked locally before AI calls, '
            "Indian Knock-for-Knock signatories are screened first, and an Opponent step challenges weak findings.</p>"
        )
        b1, b2, _ = st.columns([1, 1, 1.2])
        if b1.button("Sign in", key="hero_signin", type="primary", width="stretch"):
            st.session_state.auth_view = "signin"
            st.rerun()
        if b2.button("Create account", key="hero_register", width="stretch"):
            st.session_state.auth_view = "register"
            st.rerun()

    with col_right:
        _render_workflow_preview_frame()

    st.markdown('<div style="margin-top:18px;"></div>', unsafe_allow_html=True)
    workflow_cards()
    st.caption("Internship project submission for ValueMomentum. Not a ValueMomentum product.")


def _render_auth_page(mode: str) -> None:
    from db.database import SubrogationDB

    db = SubrogationDB()
    has_existing_users = db.has_users()
    _render_top_navbar(show_auth_buttons=False)

    _, mid, _ = st.columns([1, 1.35, 1])
    with mid:
        if mode == "register":
            tab_order = ["Create account", "Sign in"]
        else:
            tab_order = ["Sign in", "Create account"]

        tabs = st.tabs(tab_order)
        tab_in = tabs[tab_order.index("Sign in")]
        tab_reg = tabs[tab_order.index("Create account")]

        with tab_in:
            with st.form("signin_form"):
                st.subheader("Sign in to workbench")
                username = st.text_input("Username", placeholder="Enter your username")
                password = st.text_input("Password", type="password", placeholder="Enter password")
                if not has_existing_users:
                    st.info("No local adjuster account exists yet on this database. Switch to the **Create account** tab to register.")
                else:
                    st.caption("Sign in with your registered local adjuster account, or register a new one in **Create account**.")
                if st.form_submit_button("Sign in & start workbench", type="primary", width="stretch"):
                    auth = db.authenticate_user(username, password)
                    if auth is not None:
                        st.session_state.user = auth["username"]
                        st.session_state.user_role = auth["role"]
                        st.session_state.auth_view = "landing"
                        st.rerun()
                    st.error("Invalid username or password.")

        with tab_reg:
            with st.form("register_form"):
                st.subheader("Register adjuster account")
                new_user = st.text_input("Username", placeholder="Choose a username")
                new_role = st.selectbox(
                    "Role",
                    ["Motor Claims Adjuster", "Senior Claims Adjuster", "Subrogation Specialist"],
                )
                new_pw = st.text_input("Password", type="password", placeholder="At least 4 characters")
                conf_pw = st.text_input("Confirm password", type="password", placeholder="Re-enter password")
                if st.form_submit_button("Create account & start workbench", type="primary", width="stretch"):
                    if new_pw != conf_pw:
                        st.error("Passwords do not match.")
                    else:
                        ok, msg = db.register_user(new_user, new_pw, role=new_role)
                        if ok:
                            st.session_state.user = new_user.strip()
                            st.session_state.user_role = new_role
                            st.session_state.auth_view = "landing"
                            st.rerun()
                        st.error(msg)
        st.caption("Internship project submission for ValueMomentum. Not a ValueMomentum product.")


def sign_in_page() -> None:
    """Two-step home landing page -> dedicated Sign-in / Register page."""
    view = st.session_state.get("auth_view", "landing")
    if view in ("signin", "register"):
        _render_auth_page(view)
    else:
        _render_landing_home()


def render_how_it_works_page() -> None:
    st.subheader("How it works")

    ui.banner(
        "navy",
        "The claims leakage problem",
        "When an insured vehicle is damaged by a third party, the insurer often pays the garage bill right away "
        "so the customer is not kept waiting. If the file is closed without checking third-party liability, the "
        "insurer absorbs a loss it could have recovered — and the customer loses their deductible refund.",
    )

    st.markdown("#### Worked rupee example")
    st.markdown(
        "- **Incident:** Vehicle `MH14CD5678` reversed into legally parked `MH12AB1234`.\n"
        "- **Insurer paid:** `₹38,000` | **Customer deductible:** `₹2,000` | **Other party fault:** `100%`\n"
        "- **Knock-for-Knock check:** Adverse insurer is a non-signatory, so recovery is allowed.\n"
        "- **Deterministic Python math:** `(₹38,000 + ₹2,000) × 100% = ₹40,000` total demand "
        "(`₹38,000` insurer recovery + `₹2,000` customer deductible refund)."
    )

    st.markdown("#### Four-step single-agent workflow")
    workflow_cards()

    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### Guardrails built into code")
        st.markdown(
            "- **Local PII masking:** `PIIMasker` replaces names, registration plates, phone numbers, driving licences, "
            "emails, and addresses with placeholder tokens before any LLM call.\n"
            "- **GI Council Knock-for-Knock pre-check:** Short-circuits recovery when both insurers are signatories on "
            "comprehensive policies.\n"
            "- **Verbatim quote & Opponent check:** Every cited quote is verified word-for-word, and an Opponent check "
            "argues the other party's side after any preliminary YES finding.\n"
            "- **Zero LLM math:** All rupee calculations and worth-pursuing advice run strictly in Python (`tools/calculator.py`)."
        )
    with c2:
        st.markdown("#### Scope & data notes")
        st.markdown(
            "- **Synthetic data:** Built and tested on invented Indian motor claim files and text-based PDFs.\n"
            "- **Simplified rule book:** Rules in `rules/liability_rules.yaml` are inspired by the Motor Vehicles Act, 1988, "
            "Driving Regulations, 2017, and GI Council principles — **not legal advice**.\n"
            "- **Persistent workbench:** Claims saved in SQLite can be reopened, reviewed, approved, sent, or rejected "
            "even after an app restart.\n"
            "- **Submission notice:** Internship project submission for ValueMomentum. Not a ValueMomentum product."
        )
