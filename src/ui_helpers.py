"""Non-visual app logic: cached data loading, the program catalog, filtering and formatting."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

import streamlit as st
from pydantic import ValidationError

from src.config import COUNTRY_NAMES, DATA_PROCESSED
from src.schemas import Program
from src.scoring.ml_matcher import ProgramMatcher
from src.scoring.specializations import matches_any
from src.utils import read_rows

PROGRAMS_JSON = DATA_PROCESSED / "programs_normalized.json"
INSTITUTIONS_JSON = DATA_PROCESSED / "institutions_tier1.json"
FIELD_TAGS = {
    "AI / ML": ("artificial intelligence", "machine learning", "deep learning", " ai "),
    "Data": ("data",),
    "Computing": ("computer", "computing", "informatic", "software"),
    "Engineering": ("engineering",),
    "Business": ("business", "mba", "management"),
    "Robotics": ("robot",),
}


def _mtime(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


# mtime_key is only part of the cache key: editing the file invalidates the cache
@st.cache_data(show_spinner=False)
def load_json_rows(path_str: str, mtime_key: float) -> list[dict[str, Any]]:
    return read_rows(Path(path_str))


@st.cache_resource(show_spinner=False)
def get_matcher(_programs: list[Program], mtime_key: float) -> ProgramMatcher:
    return ProgramMatcher(_programs)


class Catalog:
    def __init__(self) -> None:
        self.data_key = _mtime(PROGRAMS_JSON)
        self.programs, self.meta, self.invalid = [], {}, 0
        for row in load_json_rows(str(PROGRAMS_JSON), self.data_key):
            try:
                program = Program.model_validate(row)
            except ValidationError:
                self.invalid += 1
                continue
            self.programs.append(program)
            self.meta[program.program_id] = row
        self.by_id = {p.program_id: p for p in self.programs}
        institutions = load_json_rows(str(INSTITUTIONS_JSON), _mtime(INSTITUTIONS_JSON))
        self.inst_by_ror = {i["ror_id"]: i for i in institutions}
        self.country_lookup = {i["ror_id"]: i["country_code"] for i in institutions}
        self.country_lookup |= {pid: row["country_code"] for pid, row in self.meta.items() if row.get("country_code")}

    def university(self, p: Program) -> str:
        inst = self.inst_by_ror.get(p.institution_ror_id, {})
        return self.meta[p.program_id].get("institution_name") or inst.get("name") or p.institution_ror_id

    def country(self, p: Program) -> str | None:
        return self.country_lookup.get(p.program_id) or self.country_lookup.get(p.institution_ror_id)

    def city(self, p: Program) -> str | None:
        return self.inst_by_ror.get(p.institution_ror_id, {}).get("city")

    def inst_type(self, p: Program) -> str:
        types = self.inst_by_ror.get(p.institution_ror_id, {}).get("types") or []
        return "Public" if "government" in types else "University" if "education" in types else "Program"


def filter_results(
    cat: Catalog,
    results: list[dict[str, Any]],
    *,
    query: str,
    courses: list[str],
    strict_country: bool,
    sort: str,
    degree_level: str,
) -> tuple[list[dict[str, Any]], int]:
    # returns the visible results and how many were hidden as out of reach
    query = query.strip().casefold()
    too_low = 0
    out = []
    for r in results:
        p: Program = r["program"]
        if p.degree_level != degree_level or not matches_any(p, courses):
            continue
        if strict_country and not r["score_breakdown"]["in_preferred_country"]:
            continue
        if r["score_breakdown"]["out_of_reach"]:
            too_low += 1
            continue
        searchable = f"{p.title} {cat.university(p)} {cat.city(p) or ''} {COUNTRY_NAMES.get(cat.country(p), '')}"
        if query in searchable.casefold():
            out.append(r)

    def tuition(r: dict[str, Any]) -> float:
        return r["program"].tuition_annual_usd or 0

    if sort == "tuition_asc":
        out.sort(key=lambda r: (r["program"].tuition_annual_usd is None, tuition(r)))
    elif sort == "tuition_desc":
        out.sort(key=lambda r: (r["program"].tuition_annual_usd is None, -tuition(r)))
    elif sort == "name_asc":
        out.sort(key=lambda r: cat.university(r["program"]).casefold())
    return out, too_low


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def fmt_usd(value: float | None) -> str:
    if value is None:
        return "Varies"
    return "Free" if value == 0 else f"${value:,.0f}/yr"


def field_tags(p: Program) -> list[str]:
    text = f" {p.title} {p.description or ''}".lower()
    return [label for label, words in FIELD_TAGS.items() if any(w in text for w in words)][:2]
