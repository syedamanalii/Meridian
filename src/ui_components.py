"""HTML building blocks for the dashboard: header, program cards, KPI tiles and the detail page."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import streamlit as st

from src.config import COUNTRY_NAMES
from src.schemas import Program
from src.ui_helpers import Catalog, esc, field_tags, fmt_usd

CSS = f"<style>\n{(Path(__file__).parent / 'style.css').read_text(encoding='utf-8')}</style>\n"
TIER_COLOURS = {"Safer": "#047857", "Good Fit": "#0369A1", "Reach": "#3730A3"}
HERO_COLOURS = [
    ("#0E7490", "#67E8F9"),
    ("#0369A1", "#7DD3FC"),
    ("#4338CA", "#A5B4FC"),
    ("#0F766E", "#5EEAD4"),
    ("#1E3A8A", "#93C5FD"),
    ("#155E75", "#A5F3FC"),
]
SCORE_PARTS = [
    ("Academic", "academic"),
    ("Budget", "budget"),
    ("Eligibility", "eligibility"),
    ("Country & domain", "country_domain"),
]


def num(value: float | None, fmt: str = ".1f", missing: str = "–") -> str:
    return missing if value is None else format(value, fmt)


def location(*parts: str | None) -> str:
    return " · ".join(p for p in parts if p) or "Location unknown"


def tier_pill(tier: str, text: str) -> str:
    return f'<span class="pill" style="background:{TIER_COLOURS[tier]};color:#fff">{esc(text)}</span>'


def brand_html() -> str:
    return (
        '<div class="brand"><div class="brand-name">🌐 Meridian</div>'
        '<div class="brand-sub">Find master\'s programs that fit you, across 20 study destinations</div></div>'
    )


def empty_html(title: str, text: str) -> str:
    return f'<div class="empty"><div class="t">{esc(title)}</div><div class="p">{esc(text)}</div></div>'


def hero_html(seed: str, country_code: str | None, big: bool = False, overlays: str = "") -> str:
    # the same university always gets the same colour gradient
    top, bottom = HERO_COLOURS[int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(HERO_COLOURS)]
    return (
        f'<div class="uni-hero{" big" if big else ""}" style="background:linear-gradient(135deg,{top},{bottom})">'
        f'<span class="campus">🏛️</span><span class="cc">{esc(country_code or "··")}</span>{overlays}</div>'
    )


def card_html(cat: Catalog, r: dict[str, Any]) -> str:
    p: Program = r["program"]
    cc, tier = cat.country(p), r.get("tier")
    badges = f'<span class="pill pill-white">{esc(cat.inst_type(p))}</span>'
    if p.is_anomaly:
        badges += '<span class="pill pill-amber">Anomaly</span>'
    overlays = f'<div class="hero-tl">{badges}</div>'
    if tier:
        overlays += f'<div class="hero-tr">{tier_pill(tier, f"{tier} · {r["fit_score"]:.0f}%")}</div>'
    tags = field_tags(p)
    uni = esc(cat.university(p))
    country = f"{COUNTRY_NAMES.get(cc, cc)} ({cc})" if cc else None
    return (
        f'<div class="uni-card">{hero_html(p.institution_ror_id, cc, overlays=overlays)}<div class="card-body">'
        f'<div class="card-uni" title="{uni}">{uni}</div>'
        f'<div class="card-loc"><b>◎</b> {esc(location(cat.city(p), country))}</div>'
        f'<div class="card-title" title="{esc(p.title)}">{esc(p.title)}</div>'
        f'<div class="card-meta"><b>{fmt_usd(p.tuition_annual_usd)}</b>'
        f"<span>GPA {num(p.gpa_min_4_scale)} · IELTS {num(p.ielts_min)}</span></div></div>"
        f'<div class="card-tags">{"".join(f"<span class=tag>{esc(t)}</span>" for t in tags)}</div></div>'
    )


def render_card(cat: Catalog, r: dict[str, Any], key: str, on_click: Callable[..., None], args: tuple) -> None:
    # an invisible button stretched over the card (see style.css) makes the whole card clickable
    with st.container(key=f"card_{key}"):
        st.markdown(card_html(cat, r), unsafe_allow_html=True)
        st.button("Open details", key=key, on_click=on_click, args=args, width="stretch")


def kpi_html(items: list[dict[str, Any]], counts: dict[str, int]) -> str:
    best = max((r["fit_score"] for r in items), default=0.0)
    tiles = [("Matches", f"{len(items):,}", "")]
    tiles += [
        (tier, f"{counts[tier]:,}", f'<span class="dot" style="background:{c}"></span>')
        for tier, c in TIER_COLOURS.items()
    ]
    tiles.append(("Best fit", f'{best:.0f}<span class="out-of">/100</span>', ""))
    html = "".join(
        f'<div class="kpi"><div class="k">{dot}{k}</div><div class="v">{v}</div></div>' for k, v, dot in tiles
    )
    return f'<div class="kpis">{html}</div>'


def breakdown_html(breakdown: dict[str, Any]) -> str:
    html = '<div class="bars">'
    for label, key in SCORE_PARTS:
        part = breakdown[key]
        weight = f"{part['weight'] * 100:.0f}"
        html += (
            f'<div class="bar-row"><div class="lbl"><span>{label} · {weight}%</span>'
            f"<span>{part['points']:.1f} / {weight}</span></div>"
            f'<div class="bar-track"><div class="bar-fill" style="width:{part["score"]:.0f}%"></div></div></div>'
        )
    marks = {True: ("ok", "✓"), False: ("bad", "✕"), None: ("", "?")}
    html += '</div><div class="hardmins">'
    html += "".join(
        f'<span class="hm {marks[ok][0]}">{marks[ok][1]} {k.upper()}</span>'
        for k, ok in breakdown["hard_minimums"].items()
    )
    html += "</div>"
    if breakdown["notes"]:
        html += '<ul class="notes">' + "".join(f"<li>{esc(n)}</li>" for n in breakdown["notes"]) + "</ul>"
    return html


def metric_tile(label: str, value: str, sub: str = "") -> str:
    texts = f'<div class="k">{esc(label)}</div><div class="v">{esc(value)}</div><div class="s">{esc(sub)}</div>'
    return f'<div class="d-metric">{texts}</div>'


def detail_html(cat: Catalog, p: Program, r: dict[str, Any] | None) -> str:
    cc, city = cat.country(p), cat.city(p)
    fit = ""
    if r:
        score = f'<span class="v">{r["fit_score"]:.0f}</span> {tier_pill(r["tier"], r["tier"])}'
        fit = f'<div class="d-fit"><div class="k">Fit score</div>{score}</div>'
    where = f"{location(city, COUNTRY_NAMES.get(cc, cc))} · {p.degree_level.title()}"
    html = (
        f'<div class="d-head"><div><div class="d-loc">◎ {esc(where)}</div>'
        f'<div class="d-uni">{esc(cat.university(p))}</div><div class="d-prog">{esc(p.title)}</div></div>{fit}</div>'
    )
    if p.is_anomaly:
        html += (
            '<div class="d-alert"><b>⚠ Isolation Forest flagged this program as an anomaly.</b> '
            "Its numbers differ from typical rows in the dataset, so double-check tuition currency, "
            "fee waivers and admission requirements on the official page.</div>"
        )
    if p.description:
        html += f'<div class="d-desc">{esc(p.description)}</div>'
    gre = {True: "GRE required", False: "GRE not required", None: "GRE not stated"}[p.gre_required]
    gpa_10 = f"≈ {p.gpa_min_4_scale * 2.5:.1f} / 10" if p.gpa_min_4_scale is not None else ""
    tiles = [
        metric_tile("Annual tuition (USD)", fmt_usd(p.tuition_annual_usd), p.original_tuition_text or ""),
        metric_tile("Min GPA (4.0 scale)", num(p.gpa_min_4_scale, ".2f", "Not stated"), gpa_10),
        metric_tile("Min IELTS / English", num(p.ielts_min, ".1f", "Not stated"), gre),
    ]
    html += f'<div class="d-metrics">{"".join(tiles)}</div>'
    if r:
        html += '<div class="d-section">Fit score breakdown</div>' + breakdown_html(r["score_breakdown"])
    return html
