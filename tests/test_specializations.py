"""Offline tests for the master's course (specialization) taxonomy used by the course selector."""

from __future__ import annotations

from collections import Counter

import pytest

from src.config import FX_TO_USD, TARGET_COUNTRIES, to_usd
from src.etl.curated_catalog import build_rows
from src.schemas import Program
from src.scoring.specializations import (
    SPECIALIZATION_NAMES,
    classify_title,
    matches_any,
    target_field_for,
)


def _program(title: str) -> Program:
    return Program(
        program_id=f"t-{abs(hash(title))}",
        institution_ror_id="https://ror.org/000000000",
        title=title,
        degree_level="master",
        source_url="https://example.edu/program",
        last_verified_utc="2026-12-11T00:00:00Z",
        extraction_method="manual",
    )


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("MSc Computer Science", "Computer Science"),
        ("MSc Artificial Intelligence", "Artificial Intelligence & Machine Learning"),
        ("MSc Cyber Security", "Cybersecurity"),
        ("MSc Cloud Computing and DevOps", "Cloud Computing & DevOps"),
        ("MSc Human-Computer Interaction", "Human-Computer Interaction"),
        ("MSc Financial Technology (FinTech)", "FinTech"),
    ],
)
def test_classify_title(title: str, expected: str) -> None:
    assert expected in classify_title(title)


def test_cloud_computing_is_not_plain_computer_science() -> None:
    assert "Computer Science" not in classify_title("MSc Cloud Computing and DevOps")


def test_matches_any_filters_by_selected_courses() -> None:
    cs = _program("MSc Computer Science")
    mba = _program("Master of Business Administration (MBA)")
    assert matches_any(cs, []) and matches_any(mba, [])
    assert matches_any(cs, ["Computer Science"]) and not matches_any(mba, ["Computer Science"])
    assert target_field_for(["Data Science & Analytics"])
    assert target_field_for([]) == ""


def test_every_course_and_country_has_catalog_programs() -> None:
    rows = build_rows()
    per_course: Counter[str] = Counter()
    for row in rows:
        labels = classify_title(row["program_title"])
        assert labels, f"unclassified catalog title: {row['program_title']}"
        per_course.update(labels)
    assert len(SPECIALIZATION_NAMES) >= 20
    for name in SPECIALIZATION_NAMES:
        assert per_course[name] >= 10, f"too few programs for {name}"
    assert {"NZ", "KR"} <= set(TARGET_COUNTRIES)
    assert {"NZD", "KRW"} <= set(FX_TO_USD)
    assert to_usd(100, "NZD") == pytest.approx(60.0)
