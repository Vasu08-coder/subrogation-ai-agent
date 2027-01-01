"""CSS and escaped HTML helpers for the KnockCheck AI Adjuster Workbench."""

from __future__ import annotations

from html import escape

import streamlit as st

CSS = """<style>
.stApp{background:#F8F9FC}
.block-container{padding-top:1.35rem;padding-bottom:2rem;max-width:1360px}
[data-testid="stSidebarHeader"]{height:1.1rem}
[data-testid="stSidebar"]{background:#FFFFFF;border-right:1px solid #EAECF0}
[data-testid="stSidebar"] [class*="st-key-sb_nav_"] button{justify-content:flex-start !important;text-align:left !important;border:none !important;border-radius:8px !important;padding:7px 12px !important;font-size:.92rem !important;box-shadow:none !important}
[data-testid="stSidebar"] [class*="st-key-sb_nav_"] button[kind="secondary"]{background:transparent !important;color:#4B5563 !important;font-weight:500 !important}
[data-testid="stSidebar"] [class*="st-key-sb_nav_"] button[kind="secondary"]:hover{background:#F3F4F6 !important;color:#111827 !important}
[data-testid="stSidebar"] [class*="st-key-sb_nav_"] button[kind="primary"]{background:#EEF2FF !important;color:#4F46E5 !important;font-weight:600 !important}
.sb-brand{padding:2px 4px 12px}
.sb-brand-title{font-size:1.15rem;font-weight:800;color:#111827;letter-spacing:-.01em;line-height:1.2}
.sb-brand-sub{font-size:.78rem;color:#6B7280;margin-top:2px}
.topbar-wrap{display:flex;align-items:center;justify-content:space-between;padding:4px 0 12px;border-bottom:1px solid #EAECF0;margin-bottom:16px}
.topbar-crumb{font-size:.86rem;color:#6B7280}
.topbar-crumb b{color:#4F46E5;font-weight:600}
.avatar-badge{width:34px;height:34px;border-radius:50%;background:#EEF2FF;color:#4F46E5;border:1px solid #C7D2FE;font-weight:700;font-size:.82rem;display:inline-flex;align-items:center;justify-content:center}
.page-title{font-size:1.45rem;font-weight:700;color:#111827;margin:0 0 2px;letter-spacing:-.01em}
.page-sub{font-size:.85rem;color:#6B7280;margin:0 0 12px}
.saas-card{background:#FFFFFF;border:1px solid #E5E7EB;border-radius:12px;padding:16px 18px;box-shadow:0 1px 2px rgba(16,24,40,.04);margin-bottom:14px}
.saas-card-title{font-size:.98rem;font-weight:700;color:#111827;margin:0 0 2px}
.saas-card-sub{font-size:.8rem;color:#6B7280;margin:0 0 10px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:12px;margin:8px 0 16px}
.kpi,.card{background:#FFFFFF;border:1px solid #E5E7EB;border-radius:12px;padding:14px 16px;color:#111827;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.kpi-top{display:flex;align-items:center;gap:8px;margin-bottom:8px}
.kpi-icon{width:26px;height:26px;border-radius:7px;display:inline-flex;align-items:center;justify-content:center;font-size:.84rem;font-weight:700;flex-shrink:0}
.ki-indigo{background:#EEF2FF;color:#4F46E5}
.ki-blue{background:#EFF6FF;color:#2563EB}
.ki-green{background:#ECFDF5;color:#059669}
.ki-red{background:#FEF2F2;color:#DC2626}
.ki-amber{background:#FFFBEB;color:#D97706}
.kpi small{color:#6B7280;font-size:.8rem;font-weight:500;display:block;margin:0}
.kpi .val{font-size:1.58rem;font-weight:700;color:#111827;line-height:1.18;letter-spacing:-.02em}
.kpi .sub{font-size:.76rem;color:#6B7280;margin-top:6px}
.hdr{background:#FFFFFF;color:#111827;border:1px solid #E5E7EB;border-radius:12px;padding:14px 18px;display:flex;flex-wrap:wrap;gap:12px 26px;align-items:center;margin-bottom:14px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.hdr small{display:block;color:#6B7280;font-size:.72rem;text-transform:uppercase;letter-spacing:.03em}
.hdr b{font-size:.94rem;color:#111827}
.pill{padding:3px 9px;border-radius:99px;font-weight:600;font-size:.73rem;display:inline-block;line-height:1.35;white-space:nowrap !important;word-break:normal !important}
.hdr .pill{margin-left:auto}
.pill-navy,.pill-indigo{background:#EEF2FF;color:#4338CA}
.pill-green{background:#ECFDF5;color:#047857}
.pill-amber{background:#FEF3C7;color:#B45309}
.pill-red{background:#FEE2E2;color:#B91C1C}
.pill-slate{background:#F3F4F6;color:#374151}
.ban{border-radius:10px;padding:14px 18px;border:1px solid;border-left-width:5px;margin:4px 0 12px;background:#FFFFFF;color:#111827}
.ban h3{margin:0 0 4px;padding:0;font-size:1.08rem;color:inherit}
.green{border-color:#A7F3D0;border-left-color:#059669;background:#ECFDF5}
.amber{border-color:#FDE68A;border-left-color:#D97706;background:#FFFBEB}
.red{border-color:#FECACA;border-left-color:#DC2626;background:#FEF2F2}
.navy{border-color:#C7D2FE;border-left-color:#4F46E5;background:#EEF2FF}
.attn-row{border:1px solid #EAECF0;border-radius:10px;padding:11px 14px;background:#FFFFFF;margin-bottom:8px}
.attn-title{font-weight:700;font-size:.9rem;color:#111827}
.attn-meta{font-size:.78rem;color:#6B7280;margin-top:3px}
.tbl-hdr{display:grid;grid-template-columns:1.35fr 1.25fr 1.35fr .95fr 1.05fr 1.35fr .8fr;gap:10px;padding:8px 12px;background:#F9FAFB;border:1px solid #EAECF0;border-radius:8px;font-size:.75rem;font-weight:600;color:#6B7280;text-transform:uppercase;letter-spacing:.03em;margin-bottom:6px}
.kv-box{background:#FFFFFF;border:1px solid #E5E7EB;border-radius:12px;padding:14px 18px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.kv-row{display:flex;justify-content:space-between;gap:12px;padding:7px 0;border-bottom:1px solid #F3F4F6;font-size:.86rem}
.kv-row:last-child{border-bottom:none}
.kv-k{color:#6B7280}
.kv-v{color:#111827;font-weight:600;text-align:right}
.kv-note{background:#FFFBEB;border:1px solid #FDE68A;border-radius:8px;padding:10px 12px;font-size:.82rem;color:#92400E;margin-top:10px}
.kv-info{background:#EFF6FF;border:1px solid #BFDBFE;border-radius:8px;padding:10px 12px;font-size:.82rem;color:#1E40AF;margin-top:10px}
.prof-card{background:#F9FAFB;border:1px solid #E5E7EB;border-radius:10px;padding:9px 11px;display:flex;align-items:center;gap:10px;margin-bottom:8px}
.avatar{width:34px;height:34px;border-radius:50%;background:#EEF2FF;color:#4F46E5;border:1px solid #C7D2FE;font-weight:700;font-size:.82rem;display:flex;align-items:center;justify-content:center;position:relative;flex-shrink:0}
.avatar-dot{width:8px;height:8px;border-radius:50%;background:#10B981;border:2px solid #fff;position:absolute;bottom:0;right:0}
.prof-meta{min-width:0;line-height:1.25}
.prof-name{font-weight:700;font-size:.86rem;color:#111827;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.prof-role{font-size:.73rem;color:#6B7280;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card{margin-bottom:9px;white-space:pre-wrap;overflow-wrap:anywhere;font-size:.9rem}
.step{border-left:4px solid #4F46E5;border-radius:0 8px 8px 0;padding:10px 13px;background:#fff;border-top:1px solid #E5E7EB;border-right:1px solid #E5E7EB;border-bottom:1px solid #E5E7EB;margin-bottom:8px}
.step-paused{border-left-color:#D97706;background:#FFFBEB}
.step-blocked{border-left-color:#DC2626;background:#FEF2F2}
.tag{float:right;font-size:.7rem;font-weight:700;padding:2px 9px;border-radius:99px;color:#fff}
.ok{background:#059669}.bad{background:#DC2626}.warn{background:#D97706}.navy-bg{background:#4F46E5}
.hero-brand{font-size:1.28rem;font-weight:800;letter-spacing:.04em;color:#2E1065;line-height:2.2}
.hero-nav-links{color:#334155;font-size:.92rem;font-weight:500;display:flex;gap:28px;align-items:center;height:38px}
.hero-h1{font-family:Georgia,'Times New Roman',serif;font-size:2.75rem;line-height:1.12;font-weight:700;color:#1E1042;margin:18px 0 16px}
.hero-h1 span{color:#4F46E5}
.hero-lead{font-size:1.05rem;line-height:1.6;color:#475569;max-width:48ch;margin:0 0 18px}
.hero-sub{font-size:.92rem;line-height:1.55;color:#64748B;max-width:48ch;margin:0 0 22px}
.preview-frame{background:#fff;border:1px solid #CBD5E1;border-radius:12px;overflow:hidden;box-shadow:0 16px 36px rgba(15,41,66,.12);margin-top:8px}
.preview-frame-bar{background:linear-gradient(90deg,#1E1B4B,#312E81);color:#fff;padding:10px 16px;font-size:.82rem;font-weight:700;letter-spacing:.04em;display:flex;align-items:center;justify-content:space-between}
.preview-frame-dots{display:flex;gap:6px}
.preview-frame-dots i{width:8px;height:8px;border-radius:50%;background:rgba(255,255,255,.35);display:inline-block}
.preview-frame-body{padding:14px 16px;background:#F8FAFC}
.auth-box{background:#fff;border:1px solid #DCE3EB;border-radius:12px;padding:24px 28px;box-shadow:0 8px 24px rgba(15,41,66,.06)}
</style>"""

STATUS_TONES: dict[str, tuple[str, str]] = {
    "awaiting_human_info": ("Awaiting Human Info", "pill-amber"),
    "awaiting_review": ("Awaiting Review", "pill-indigo"),
    "approved": ("Approved", "pill-green"),
    "rejected": ("Rejected", "pill-red"),
    "investigating": ("Investigating", "pill-slate"),
    "not_started": ("Not Started", "pill-slate"),
}

DECISION_TONES: dict[str, tuple[str, str]] = {
    "yes": ("YES", "pill-green"),
    "no": ("NO", "pill-red"),
    "unclear": ("UNCLEAR", "pill-amber"),
    "paused": ("PAUSED", "pill-slate"),
}


def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def safe(value: object) -> str:
    """Escape HTML and prevent Markdown/LaTeX from reinterpreting claim text."""
    text = escape(str(value))
    for char in "$*_`[]":
        text = text.replace(char, f"&#{ord(char)};")
    return text.replace("\n", "<br>")


def status_label(status: str) -> str:
    return STATUS_TONES.get(status, (status.replace("_", " ").title(), "pill-slate"))[0]


def pill_html(label: str, tone: str = "pill-slate") -> str:
    return f'<span class="pill {tone}">{safe(label)}</span>'


def header(fields: dict[str, object], status: str) -> None:
    label, pill_cls = STATUS_TONES.get(status, (status, "pill-indigo"))
    cells = "".join(
        f"<span><small>{safe(k)}</small><b>{safe(v)}</b></span>"
        for k, v in fields.items()
    )
    html(f'<div class="hdr">{cells}<span class="pill {pill_cls}">{safe(label)}</span></div>')


def banner(tone: str, title: str, body: str) -> None:
    html(f'<div class="ban {tone}"><h3>{safe(title)}</h3>{safe(body)}</div>')


def kpis(items: list[tuple[str, str, str] | tuple[str, str]]) -> None:
    cards_html = []
    for item in items:
        if len(item) == 3:
            k, v, sub = item
            sub_html = f'<div class="sub">{safe(sub)}</div>' if sub else ""
        else:
            k, v = item
            sub_html = ""
        cards_html.append(f'<div class="kpi"><small>{safe(k)}</small><div class="val">{safe(v)}</div>{sub_html}</div>')
    html('<div class="kpis">' + "".join(cards_html) + "</div>")


SVG_ICONS: dict[str, str] = {
    "cases": '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>',
    "rupee": '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>',
    "check": '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></svg>',
    "alert": '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
}


def kpis_saas(items: list[tuple[str, str, str, str, str]]) -> None:
    """Render SaaS KPI cards with crisp monochrome SVG icons: (icon_key, tone, label, value, subtext)."""
    cards_html = []
    for icon_key, tone, label, val, sub in items:
        svg = SVG_ICONS.get(icon_key, safe(icon_key))
        sub_html = f'<div class="sub">{safe(sub)}</div>' if sub else ""
        cards_html.append(
            '<div class="kpi">'
            '<div class="kpi-top">'
            f'<span class="kpi-icon {tone}">{svg}</span>'
            f'<small>{safe(label)}</small>'
            "</div>"
            f'<div class="val">{safe(val)}</div>'
            f"{sub_html}"
            "</div>"
        )
    html('<div class="kpis">' + "".join(cards_html) + "</div>")


def user_initials(username: str) -> str:
    clean = username.strip() or "AD"
    parts = [p for p in clean.split() if p]
    return (parts[0][0] + parts[1][0]).upper() if len(parts) >= 2 else clean[:2].upper()


def profile_card(username: str, role: str) -> None:
    """Render a compact sidebar adjuster profile card with circular initials avatar."""
    clean = username.strip() or "AD"
    initials = user_initials(clean)
    html(
        '<div class="prof-card">'
        f'<div class="avatar">{safe(initials)}<span class="avatar-dot"></span></div>'
        '<div class="prof-meta">'
        f'<div class="prof-name">{safe(clean)}</div>'
        f'<div class="prof-role">{safe(role)}</div>'
        "</div>"
        "</div>"
    )
