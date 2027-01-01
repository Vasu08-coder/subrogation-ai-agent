"""CSS and escaped HTML helpers for the Subrogation Recovery Workbench."""

from __future__ import annotations

from html import escape

import streamlit as st

CSS = """<style>
.block-container{padding-top:2.2rem;padding-bottom:2.5rem;max-width:1320px}
[data-testid="stSidebarHeader"]{height:2rem}
.hdr{background:#0F2942;color:#fff;border-radius:10px;padding:18px 22px;display:flex;flex-wrap:wrap;gap:12px 30px;align-items:center;margin-bottom:12px}
.hdr small{display:block;color:#A9BCD0;font-size:.74rem;text-transform:uppercase;letter-spacing:.03em}
.hdr b{font-size:.96rem}
.pill{margin-left:auto;padding:5px 14px;border-radius:99px;font-weight:700;font-size:.8rem;display:inline-block}
.pill-navy{background:#E2E8F0;color:#0F2942}
.pill-green{background:#D1FAE5;color:#065F46}
.pill-amber{background:#FEF3C7;color:#92400E}
.pill-red{background:#FEE2E2;color:#991B1B}
.pill-slate{background:#F1F5F9;color:#334155}
.ban{border-radius:8px;padding:15px 18px;border:1px solid;border-left-width:7px;margin:8px 0 12px;background:#fff;color:#1E293B}
.ban h3{margin:0 0 4px;padding:0;font-size:1.18rem;color:inherit}
.green{border-color:#047857;background:#ECFDF5}
.amber{border-color:#B45309;background:#FFFBEB}
.red{border-color:#B91C1C;background:#FEF2F2}
.navy{border-color:#0F2942;background:#F8FAFC}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(138px,1fr));gap:10px;margin:10px 0 14px}
.kpi,.card{background:#fff;border:1px solid #DCE3EB;border-radius:8px;padding:11px 13px;color:#1E293B}
.kpi small{color:#64748B;font-size:.78rem;display:block;margin-bottom:3px}
.kpi .val{font-size:1.42rem;font-weight:700;color:#0F2942;line-height:1.2}
.kpi .sub{font-size:.75rem;color:#64748B;margin-top:4px}
.prof-card{background:#F8FAFC;border:1px solid #DCE3EB;border-radius:10px;padding:10px 12px;display:flex;align-items:center;gap:10px;margin-bottom:8px}
.avatar{width:36px;height:36px;border-radius:50%;background:#0F2942;color:#fff;font-weight:700;font-size:.86rem;display:flex;align-items:center;justify-content:center;position:relative;flex-shrink:0}
.avatar-dot{width:9px;height:9px;border-radius:50%;background:#10B981;border:2px solid #fff;position:absolute;bottom:0;right:0}
.prof-meta{min-width:0;line-height:1.25}
.prof-name{font-weight:700;font-size:.9rem;color:#0F2942;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.prof-role{font-size:.75rem;color:#64748B;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card{margin-bottom:9px;white-space:pre-wrap;overflow-wrap:anywhere;font-size:.92rem}
.step{border-left:4px solid #0F2942;border-radius:0 8px 8px 0;padding:10px 13px;background:#fff;border-top:1px solid #DCE3EB;border-right:1px solid #DCE3EB;border-bottom:1px solid #DCE3EB;margin-bottom:8px}
.step-paused{border-left-color:#B45309;background:#FFFBEB}
.step-blocked{border-left-color:#B91C1C;background:#FEF2F2}
.tag{float:right;font-size:.72rem;font-weight:700;padding:2px 9px;border-radius:99px;color:#fff}
.ok{background:#047857}.bad{background:#B91C1C}.warn{background:#B45309}.navy-bg{background:#0F2942}
.hero{background:#0F2942;color:#fff;border-radius:10px;padding:32px 36px;margin-bottom:14px}
.hero h1{color:#fff;margin:0;padding:0 0 10px;font-size:1.95rem}
.hero p{max-width:74ch;font-size:1.02rem;line-height:1.55;margin:0 0 12px}
.hero span{color:#CBD5E1;font-size:.86rem}
.sec-title{font-size:1.05rem;font-weight:700;color:#0F2942;margin:10px 0 6px}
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
    "awaiting_review": ("Awaiting Review", "pill-navy"),
    "approved": ("Approved", "pill-green"),
    "rejected": ("Rejected", "pill-red"),
    "investigating": ("Investigating", "pill-slate"),
    "not_started": ("Not Started", "pill-slate"),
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


def header(fields: dict[str, object], status: str) -> None:
    label, pill_cls = STATUS_TONES.get(status, (status, "pill-navy"))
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


def profile_card(username: str, role: str) -> None:
    """Render a compact sidebar adjuster profile card with circular initials avatar."""
    clean = username.strip() or "AD"
    parts = [p for p in clean.split() if p]
    initials = (parts[0][0] + parts[1][0]).upper() if len(parts) >= 2 else clean[:2].upper()
    html(
        '<div class="prof-card">'
        f'<div class="avatar">{safe(initials)}<span class="avatar-dot"></span></div>'
        '<div class="prof-meta">'
        f'<div class="prof-name">{safe(clean)}</div>'
        f'<div class="prof-role">{safe(role)}</div>'
        "</div>"
        "</div>"
    )
