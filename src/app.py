"""Meridian: Streamlit study-abroad recommender for master's programs. Run with `streamlit run src/app.py`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # lets `from src...` work under streamlit run

import streamlit as st  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from src.config import COUNTRY_NAMES, TARGET_COUNTRIES  # noqa: E402
from src.schemas import StudentProfile  # noqa: E402
from src.scoring.fit_engine import DEFAULT_WEIGHTS, rank_programs  # noqa: E402
from src.scoring.specializations import SPECIALIZATION_NAMES, SPECIALIZATIONS, target_field_for  # noqa: E402
from src.ui_components import (  # noqa: E402
    CSS,
    TIER_COLOURS,
    brand_html,
    detail_html,
    empty_html,
    hero_html,
    kpi_html,
    render_card,
)
from src.ui_helpers import Catalog, esc, filter_results, get_matcher  # noqa: E402

PAGE_SIZE = 24
SPEC_CATEGORY = {s.name: s.category for s in SPECIALIZATIONS}
ENGLISH_OPTIONS = {
    0.0: "Not taken yet",
    5.5: "IELTS 5.5 / TOEFL 65+",
    6.0: "IELTS 6.0 / TOEFL 75+",
    6.5: "IELTS 6.5 / TOEFL 85+",
    7.0: "IELTS 7.0 / TOEFL 95+",
    7.5: "IELTS 7.5 / TOEFL 105+",
    8.0: "IELTS 8.0+ / TOEFL 110+",
}
BUDGET_OPTIONS = {
    5_000: "Up to $5,000 / yr",
    15_000: "Up to $15,000 / yr",
    30_000: "Up to $30,000 / yr",
    50_000: "Up to $50,000 / yr",
    999_999: "Any budget ($50,000+)",
}
SORT_OPTIONS = {
    "fit_desc": "Sort: Best fit score",
    "tuition_asc": "Sort: Tuition (low → high)",
    "tuition_desc": "Sort: Tuition (high → low)",
    "name_asc": "Sort: University (A–Z)",
}
DEFAULT_STATE = {
    "f_courses": [],
    "f_cgpa": 8.0,
    "f_scale": 10,
    "f_english": 6.5,
    "f_budget": 30_000,
    "f_countries": [],
    "chip": "All",
    "search": "",
    "sort": "fit_desc",
    "page_size": PAGE_SIZE,
    "view": "finder",
    "selected": None,
}


def go(view: str, selected: str | None = None) -> None:
    st.session_state["view"], st.session_state["selected"] = view, selected


def build_profile() -> tuple[StudentProfile | None, str | None]:
    s = st.session_state
    if s["f_cgpa"] > s["f_scale"]:
        return None, f"CGPA {s['f_cgpa']:g} is above the /{s['f_scale']} scale."
    try:
        return StudentProfile(
            gpa_10_scale=s["f_cgpa"] * 10 / s["f_scale"],
            ielts_score=s["f_english"],
            budget_annual_usd=s["f_budget"],
            preferred_countries=s["f_countries"],
            target_field=target_field_for(s["f_courses"]) or "general",
            has_gre=False,
        ), None
    except ValidationError as exc:
        return None, exc.errors()[0]["msg"]


def card_grid(cat: Catalog, results: list[dict[str, Any]], prefix: str) -> None:
    for start in range(0, len(results), 4):
        for col, r in zip(st.columns(4), results[start : start + 4]):
            with col:
                pid = r["program"].program_id
                render_card(cat, r, key=f"{prefix}-{pid}", on_click=go, args=("detail", pid))


def finder_form(cat: Catalog) -> None:
    countries = len({cat.country(p) for p in cat.programs} - {None})
    with st.container(key="finder"):
        head_l, head_r = st.columns([3, 1])
        head_l.markdown(
            '<div class="m18-h1">Find your master\'s program</div>'
            '<div class="m18-lead">Tell us what you want to study, your grades, English score and budget. '
            "We'll rank programs you can realistically get into as Safer, Good Fit or Reach.</div>",
            unsafe_allow_html=True,
        )
        head_r.markdown(
            f'<div class="m18-dataset"><b>{len(cat.programs):,}</b> programs · <b>{countries}</b> countries</div>',
            unsafe_allow_html=True,
        )
        with st.form("finder_form", border=False):
            r1 = st.columns([1, 2.2, 1.8])
            r1[0].text_input("Degree", value="Master's", disabled=True)
            r1[1].multiselect(
                "Courses",
                SPECIALIZATION_NAMES,
                format_func=lambda n: f"{n} · {SPEC_CATEGORY[n]}",
                placeholder="Search courses, e.g. Data Science (leave empty for all)",
                key="f_courses",
            )
            r1[2].multiselect(
                f"Countries ({len(TARGET_COUNTRIES)})",
                TARGET_COUNTRIES,
                format_func=COUNTRY_NAMES.get,
                placeholder=f"All {len(TARGET_COUNTRIES)} countries",
                key="f_countries",
            )
            r2 = st.columns([1.4, 1, 1, 1.1], vertical_alignment="bottom")
            g1, g2 = r2[0].columns([2, 1])
            g1.number_input("CGPA", 0.0, 10.0, step=0.01, format="%.2f", key="f_cgpa")
            g2.selectbox("Scale", [10, 4], format_func=lambda s: f"/ {s}", key="f_scale")
            r2[1].selectbox("English test", list(ENGLISH_OPTIONS), format_func=ENGLISH_OPTIONS.get, key="f_english")
            r2[2].selectbox("Annual budget", list(BUDGET_OPTIONS), format_func=BUDGET_OPTIONS.get, key="f_budget")
            if r2[3].form_submit_button("Find programs", type="primary", width="stretch"):
                st.session_state["chip"], st.session_state["page_size"] = "All", PAGE_SIZE
        st.markdown(
            '<div class="m18-note">Nothing you enter leaves your computer. Scores estimate fit; they are not '
            "a guarantee of admission. Always confirm requirements on the university's page.</div>",
            unsafe_allow_html=True,
        )


def finder_view(cat: Catalog) -> None:
    s = st.session_state
    finder_form(cat)
    if not cat.programs:
        hint = "Run python -m src.etl.normalize and python -m src.etl.anomaly_check to load the offline catalog."
        st.markdown(empty_html("No programs loaded yet", hint), unsafe_allow_html=True)
        return
    profile, error = build_profile()
    if profile is None:
        st.error(f"Profile is invalid: {error}")
        return

    results = rank_programs(profile, cat.programs, DEFAULT_WEIGHTS, cat.country_lookup)
    matches, too_low = filter_results(
        cat,
        results,
        query=s["search"],
        courses=s["f_courses"],
        strict_country=bool(s["f_countries"]),
        sort=s["sort"],
        degree_level="master",
    )
    # the KPI tiles always count every tier; the chips only change which cards are shown
    counts = {t: sum(r["tier"] == t for r in matches) for t in TIER_COLOURS}
    st.markdown(kpi_html(matches, counts), unsafe_allow_html=True)
    items = [r for r in matches if s["chip"] in (None, "All", r["tier"])]

    countries = ", ".join(COUNTRY_NAMES[c] for c in s["f_countries"]) or "All countries"
    courses = ", ".join(s["f_courses"]) or "All courses"
    hidden = f"{too_low:,} programs hidden because your grades, English or budget are well below them."
    h_l, h_r = st.columns([1.3, 1], vertical_alignment="bottom")
    h_l.markdown(
        f'<div class="m18-h2">{len(items):,} programs for you</div>'
        f'<div class="m18-summary">Master\'s · {esc(courses)} · {esc(countries)}</div>'
        + (f'<div class="m18-summary">{hidden}</div>' if too_low else ""),
        unsafe_allow_html=True,
    )
    with h_r.container(key="searchrow"):
        s1, s2 = st.columns([1.4, 1])
        s1.text_input("Search", placeholder="Search university, city, or program...", key="search")
        s2.selectbox("Sort", list(SORT_OPTIONS), format_func=SORT_OPTIONS.get, key="sort")
    with st.container(key="chipbar"):
        st.segmented_control("Tier", ["All", *TIER_COLOURS], key="chip", required=True)

    if not items:
        st.markdown(
            empty_html("No matching programs found", "Try another course, more countries or a higher budget."),
            unsafe_allow_html=True,
        )
        return
    card_grid(cat, items[: s["page_size"]], "open")
    if len(items) > s["page_size"]:
        _, mid, _ = st.columns([2, 1, 2])
        if mid.button(f"Show more ({len(items) - s['page_size']:,} left)", width="stretch"):
            s["page_size"] += PAGE_SIZE
            st.rerun()


def detail_view(cat: Catalog) -> None:
    pid = st.session_state["selected"]
    p = cat.by_id[pid]
    profile, _ = build_profile()
    ranked = rank_programs(profile, cat.programs, DEFAULT_WEIGHTS, cat.country_lookup) if profile else []
    results = {r["program"].program_id: r for r in ranked}

    back, link = st.columns([3, 1], vertical_alignment="center")
    back.button("← All universities", type="tertiary", on_click=go, args=("finder",))
    link.link_button("🌐 Official website", p.source_url, type="primary", width="stretch")
    st.markdown(hero_html(p.institution_ror_id, cat.country(p), big=True), unsafe_allow_html=True)
    with st.container(key="detail_main"):
        st.markdown(detail_html(cat, p, results.get(pid)), unsafe_allow_html=True)

    st.markdown('<div class="m18-h2">Similar programs</div>', unsafe_allow_html=True)
    matcher = get_matcher(cat.programs, cat.data_key)
    similar = matcher.similar(pid, top_k=4) if pid in matcher.index else []
    if not similar:
        st.caption("No similar programs yet.")
    card_grid(cat, [results.get(sid) or {"program": cat.by_id[sid]} for sid in similar], "sim")


def main() -> None:
    st.set_page_config(page_title="Meridian · Master's Program Finder", page_icon="🌐", layout="wide")
    st.markdown(CSS + brand_html(), unsafe_allow_html=True)
    for key, value in DEFAULT_STATE.items():
        st.session_state.setdefault(key, value)
    cat = Catalog()
    if cat.invalid:
        st.warning(f"{cat.invalid} program rows in programs_normalized.json failed validation and were skipped.")
    if st.session_state["view"] == "detail" and st.session_state["selected"] in cat.by_id:
        detail_view(cat)
    else:
        finder_view(cat)


main()
