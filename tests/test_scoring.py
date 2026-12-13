"""Offline tests for the weighted fit engine."""

from __future__ import annotations

from typing import Any

import pytest

from src.schemas import Program, StudentProfile
from src.scoring.fit_engine import assign_tier, rank_programs

BASE: dict[str, Any] = {
    "institution_ror_id": "https://ror.org/0test0001",
    "degree_level": "master",
    "source_url": "https://example.edu/program",
    "last_verified_utc": "2026-12-11T00:00:00Z",
    "extraction_method": "manual",
}
COUNTRIES = {"https://ror.org/0test0001": "DE"}


def program(pid: str, **fields: Any) -> Program:
    return Program(program_id=pid, **{**BASE, **fields})


@pytest.fixture()
def student() -> StudentProfile:
    return StudentProfile(
        gpa_10_scale=8.5,
        ielts_score=7.0,
        budget_annual_usd=30_000,
        preferred_countries=["DE"],
        target_field="machine learning computer science",
        has_gre=False,
    )


def test_fit_scores_stay_within_0_and_100(student: StudentProfile) -> None:
    programs = [
        program("perfect", title="MSc Computer Science", description="machine learning",
                tuition_annual_usd=0.0, ielts_min=5.0, gpa_min_4_scale=2.0, gre_required=False),
        program("impossible", title="MA Medieval Poetry", tuition_annual_usd=150_000.0,
                ielts_min=9.0, gpa_min_4_scale=4.0, gre_required=True),
        program("middle", title="MSc Data Science", tuition_annual_usd=28_000.0,
                ielts_min=7.0, gpa_min_4_scale=3.3),
    ]
    heavy = {"academic": 10, "budget": 0, "eligibility": 0, "country_domain": 0}
    for weights in (None, heavy):
        for result in rank_programs(student, programs, weights, COUNTRIES):
            assert 0.0 <= result["fit_score"] <= 100.0
            for name in ("academic", "budget", "eligibility", "country_domain"):
                assert 0.0 <= result["score_breakdown"][name]["score"] <= 100.0
    ranked = rank_programs(student, programs, country_lookup=COUNTRIES)
    assert [r["fit_score"] for r in ranked] == sorted((r["fit_score"] for r in ranked), reverse=True)
    assert ranked[0]["program"].program_id == "perfect"
    assert ranked[-1]["program"].program_id == "impossible"


def test_safer_good_fit_reach_bucketing(student: StudentProfile) -> None:
    assert assign_tier(85.0, True) == "Safer"
    assert assign_tier(90.0, False) == "Good Fit"
    assert assign_tier(84.4, True) == "Good Fit"
    assert assign_tier(65.0, True) == "Good Fit"
    assert assign_tier(65.0, False) == "Good Fit"
    assert assign_tier(64.4, True) == "Reach"

    programs = [
        program("safer", title="MSc Computer Science", description="machine learning",
                tuition_annual_usd=12_000.0, ielts_min=6.5, gpa_min_4_scale=3.0, gre_required=False),
        program("ielts_gap", title="MSc Artificial Intelligence", description="machine learning",
                tuition_annual_usd=10_000.0, ielts_min=7.5, gpa_min_4_scale=3.0, gre_required=False),
        program("reach", title="MA History", tuition_annual_usd=60_000.0,
                ielts_min=8.5, gpa_min_4_scale=3.9, gre_required=True),
    ]
    tiers = {r["program"].program_id: r for r in rank_programs(student, programs, country_lookup=COUNTRIES)}
    assert tiers["safer"]["tier"] == "Safer"
    assert tiers["safer"]["score_breakdown"]["meets_hard_minimums"] is True
    assert tiers["ielts_gap"]["tier"] == "Good Fit"  # scores 65-84 despite the missed IELTS minimum
    assert tiers["ielts_gap"]["score_breakdown"]["hard_minimums"]["ielts"] is False
    assert tiers["reach"]["tier"] == "Reach"


def test_missing_fields_are_handled_gracefully(student: StudentProfile) -> None:
    blank = program("blank", title="MSc Something")
    assert blank.tuition_annual_usd is None and blank.ielts_min is None
    results = rank_programs(student, [blank])
    assert len(results) == 1
    result = results[0]
    assert 0.0 <= result["fit_score"] <= 100.0
    assert result["tier"] in {"Safer", "Good Fit", "Reach"}
    hard = result["score_breakdown"]["hard_minimums"]
    assert hard == {"gpa": None, "budget": None, "ielts": None, "gre": None}
    assert result["score_breakdown"]["meets_hard_minimums"] is True
    assert any("Not stated" in note for note in result["score_breakdown"]["notes"])
    assert rank_programs(student, []) == []
