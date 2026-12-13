"""Offline tests for country filtering, out-of-reach gating, profile sensitivity and the curated catalog."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.config import TARGET_COUNTRIES
from src.etl.curated_catalog import UNIVERSITIES, build_rows, write_curated_csv
from src.etl.normalize import InstitutionLookup, load_curated, normalize
from src.schemas import Program, StudentProfile
from src.scoring.fit_engine import out_of_reach_reasons, rank_programs

BASE: dict[str, Any] = {
    "degree_level": "master",
    "source_url": "https://example.edu/program",
    "last_verified_utc": "2026-12-11T00:00:00Z",
    "extraction_method": "manual",
}
COUNTRY_OF = {"ror-jp": "JP", "ror-de": "DE", "ror-us": "US"}


def program(pid: str, ror: str, **fields: Any) -> Program:
    defaults = {"title": "MSc Computer Science", "description": "machine learning and software"}
    return Program(program_id=pid, institution_ror_id=ror, **{**BASE, **defaults, **fields})


def student(**overrides: Any) -> StudentProfile:
    values: dict[str, Any] = {
        "gpa_10_scale": 8.0,
        "ielts_score": 7.0,
        "budget_annual_usd": 30_000,
        "preferred_countries": ["JP"],
        "target_field": "computer science machine learning",
        "has_gre": False,
    }
    values.update(overrides)
    return StudentProfile(**values)


def catalog() -> list[Program]:
    return [
        program("jp1", "ror-jp", tuition_annual_usd=3_500.0, ielts_min=6.5, gpa_min_4_scale=3.0),
        program("jp2", "ror-jp", tuition_annual_usd=10_000.0, ielts_min=6.0, gpa_min_4_scale=3.5),
        program("de1", "ror-de", tuition_annual_usd=0.0, ielts_min=6.5, gpa_min_4_scale=3.0),
        program("us1", "ror-us", tuition_annual_usd=60_000.0, ielts_min=7.0, gpa_min_4_scale=3.5),
        program("nocountry", "ror-xx", tuition_annual_usd=5_000.0, ielts_min=6.0, gpa_min_4_scale=2.8),
    ]


def test_strict_country_filter_keeps_only_selected_countries() -> None:
    results = rank_programs(student(), catalog(), country_lookup=COUNTRY_OF, strict_countries=True)
    assert {r["program"].program_id for r in results} == {"jp1", "jp2"}

    both = rank_programs(
        student(preferred_countries=["JP", "DE"]), catalog(), country_lookup=COUNTRY_OF, strict_countries=True
    )
    assert {r["program"].program_id for r in both} == {"jp1", "jp2", "de1"}

    no_preference = rank_programs(
        student(preferred_countries=[]), catalog(), country_lookup=COUNTRY_OF, strict_countries=True
    )
    assert len(no_preference) == len(catalog())

    soft = rank_programs(student(), catalog(), country_lookup=COUNTRY_OF)
    assert len(soft) == len(catalog())
    assert all(r["score_breakdown"]["in_preferred_country"] == (r["program"].program_id.startswith("jp")) for r in soft)


def test_out_of_reach_programs_are_hidden_and_failed_minimums_are_reach() -> None:
    weak = student(gpa_10_scale=6.5, ielts_score=6.0, budget_annual_usd=8_000, preferred_countries=[])
    reasons = {p.program_id: out_of_reach_reasons(weak, p) for p in catalog()}
    assert reasons["us1"] == ["GPA well below minimum", "IELTS well below minimum", "Tuition far above budget"]
    assert reasons["de1"] == ["GPA well below minimum"]
    assert reasons["nocountry"] == []
    hidden = rank_programs(weak, catalog(), country_lookup=COUNTRY_OF, hide_out_of_reach=True)
    assert {r["program"].program_id for r in hidden} == {"nocountry"}
    assert hidden[0]["tier"] == "Reach"
    for r in rank_programs(weak, catalog(), country_lookup=COUNTRY_OF):
        if not r["score_breakdown"]["meets_hard_minimums"]:
            assert r["tier"] == "Reach"


def test_scores_respond_to_profile_strength() -> None:
    programs = catalog()
    strong = {r["program"].program_id: r for r in rank_programs(
        student(gpa_10_scale=9.5, ielts_score=8.0, budget_annual_usd=80_000, preferred_countries=[]),
        programs, country_lookup=COUNTRY_OF)}
    weak = {r["program"].program_id: r for r in rank_programs(
        student(gpa_10_scale=6.5, ielts_score=6.0, budget_annual_usd=8_000, preferred_countries=[]),
        programs, country_lookup=COUNTRY_OF)}
    for pid in strong:
        assert strong[pid]["fit_score"] > weak[pid]["fit_score"]
    assert strong["us1"]["tier"] == "Safer"
    assert weak["us1"]["tier"] == "Reach"
    assert strong["us1"]["fit_score"] - weak["us1"]["fit_score"] >= 40


def test_curated_catalog_covers_all_20_countries(tmp_path: Path) -> None:
    rows = build_rows()
    assert len(rows) >= 1500
    assert {r["country_code"] for r in rows} == set(TARGET_COUNTRIES)
    assert len(TARGET_COUNTRIES) == 20
    assert all(r["degree_level"] == "master" for r in rows)
    assert all(r["source_url"].startswith("https://") for r in rows)
    assert all("approximate" in r["description"] for r in rows)
    assert len({(r["institution_name"], r["program_title"]) for r in rows}) == len(rows)

    path = tmp_path / "curated.csv"
    assert write_curated_csv(path) == len(rows)
    loaded = load_curated(path)
    assert len(loaded) == len(rows)
    assert all(r["data_source"] == "curated" and r["extraction_method"] == "manual" for r in loaded)
    assert all(r["tuition_annual_usd"] is not None and r["deadline_iso"] for r in loaded)
    assert len({u.name for u in UNIVERSITIES}) == len(UNIVERSITIES)


def test_curated_rows_keep_country_and_lose_to_scraped_and_manual(tmp_path: Path) -> None:
    institutions = [
        {"ror_id": "https://ror.org/02kkvpp62", "name": "Technical University of Munich", "aliases": ["TUM"],
         "country_code": "DE", "city": "Munich", "website": None, "wikidata_id": None, "types": ["education"]},
        {"ror_id": "https://ror.org/0birmus01", "name": "University of Birmingham", "aliases": [],
         "country_code": "US", "city": "Birmingham", "website": None, "wikidata_id": None, "types": ["education"]},
    ]
    inst_path = tmp_path / "institutions.json"
    inst_path.write_text(json.dumps(institutions), encoding="utf-8")
    lookup = InstitutionLookup.load(inst_path)

    def curated_row(name: str, country: str, title: str, tuition: float) -> dict[str, Any]:
        return {
            "institution_name": name, "institution_ror_id": None, "country_code": country, "title": title,
            "degree_level": "master", "tuition_annual_usd": tuition, "source_url": "https://example.edu",
            "last_verified_utc": "2026-12-11T00:00:00+00:00", "extraction_method": "manual", "data_source": "curated",
        }

    curated = [
        curated_row("Technical University of Munich", "DE", "MSc Informatics", 1.0),
        curated_row("University of Birmingham", "GB", "MSc Data Science", 2.0),
        curated_row("Universidad Inexistente", "JP", "MSc Robotics", 3.0),
    ]
    scraped = [{
        "program_id": "s1", "institution_ror_id": "https://ror.org/02kkvpp62", "institution_name": "TUM",
        "title": "MSc Informatics", "degree_level": "master", "tuition_annual_usd": 12_960.0,
        "source_url": "https://www.tum.de/informatics", "last_verified_utc": "2026-01-01T00:00:00+00:00",
        "extraction_method": "rules",
    }]
    output, unresolved, stats = normalize(scraped, [], lookup, curated)
    assert unresolved == []
    by_title = {r["title"]: r for r in output}
    assert by_title["MSc Informatics"]["tuition_annual_usd"] == 12_960.0
    assert by_title["MSc Data Science"]["country_code"] == "GB"
    assert by_title["MSc Data Science"]["institution_ror_id"].startswith("curated:")
    assert by_title["MSc Robotics"]["country_code"] == "JP"
    assert stats.curated_unmatched_kept == 2

    manual = [{**curated_row("TUM", "DE", "MSc Informatics", 9.0), "data_source": None, "country_code": None,
               "last_verified_utc": "2025-01-01T00:00:00+00:00"}]
    output, _, _ = normalize(scraped, manual, lookup, curated)
    assert {r["title"]: r for r in output}["MSc Informatics"]["tuition_annual_usd"] == 9.0


@pytest.mark.parametrize("countries", [["JP"], ["DE", "US"]])
def test_every_strict_result_is_in_a_selected_country(countries: list[str]) -> None:
    results = rank_programs(
        student(preferred_countries=countries), catalog(), country_lookup=COUNTRY_OF, strict_countries=True
    )
    assert results
    assert all(COUNTRY_OF.get(r["program"].institution_ror_id) in countries for r in results)
