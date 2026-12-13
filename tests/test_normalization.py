"""Offline tests for institution matching, FX conversion, rules extraction and manual merges."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from src.config import FX_TO_USD, to_usd
from src.etl.extract_programs import extract_rules
from src.etl.normalize import (
    InstitutionLookup,
    NormalizeStats,
    load_manual,
    merge_records,
    normalize,
    normalize_tuition,
)

INSTITUTIONS = [
    {
        "ror_id": "https://ror.org/02kkvpp62",
        "name": "Technical University of Munich",
        "aliases": ["Technische Universität München", "TUM"],
        "country_code": "DE",
        "city": "Munich",
        "website": None,
        "wikidata_id": None,
        "types": ["education"],
    },
    {
        "ror_id": "https://ror.org/01nrxwf90",
        "name": "University of Edinburgh",
        "aliases": [],
        "country_code": "GB",
        "city": "Edinburgh",
        "website": None,
        "wikidata_id": None,
        "types": ["education"],
    },
]


@pytest.fixture()
def lookup(tmp_path: Path) -> InstitutionLookup:
    path = tmp_path / "institutions.json"
    path.write_text(json.dumps(INSTITUTIONS), encoding="utf-8")
    return InstitutionLookup.load(path)


def test_rapidfuzz_exact_and_alias_match(lookup: InstitutionLookup) -> None:
    ror, score = lookup.resolve("Technical University of Munich")
    assert ror == "https://ror.org/02kkvpp62" and score == 100.0

    ror, score = lookup.resolve("Technische Universitat Munchen")
    assert ror == "https://ror.org/02kkvpp62" and score == 100.0

    ror, score = lookup.resolve("TUM")
    assert ror == "https://ror.org/02kkvpp62"

    ror, score = lookup.resolve("University of Edinbrugh")
    assert ror == "https://ror.org/01nrxwf90"
    assert 88.0 <= score < 100.0


def test_below_threshold_names_are_rejected(lookup: InstitutionLookup) -> None:
    assert lookup.resolve("Hogwarts School of Witchcraft")[0] is None
    assert lookup.resolve("Munich Business School")[0] is None
    assert lookup.resolve("")[0] is None


def test_fx_conversion_to_usd() -> None:
    assert to_usd(10_000, "EUR") == pytest.approx(10_000 * FX_TO_USD["EUR"])
    assert to_usd(100, "usd") == 100.0
    usd, text = normalize_tuition("6.000", "EUR", "semester")
    assert usd == pytest.approx(12_000 * FX_TO_USD["EUR"])
    assert text is not None and "EUR" in text
    assert normalize_tuition("1000", "XYZ") == (None, None)
    with pytest.raises(KeyError):
        to_usd(1, "XYZ")


def test_regex_rules_extraction() -> None:
    markdown = (
        "## Fees\n"
        "Tuition fees for international students: €6,000 per semester.\n"
        "## Language requirements\n"
        "IELTS Academic overall 6.5 with no band below 6.0. TOEFL iBT 88.\n"
        "Minimum GPA of 7.5/10 or equivalent.\n"
        "## Application deadline\n"
        "Applications close 31 May 2027. The previous deadline was 2026-01-15.\n"
    )
    extracted = extract_rules(markdown, today=date(2026, 12, 11))
    assert extracted.tuition_annual_usd == pytest.approx(12_000 * FX_TO_USD["EUR"])
    assert extracted.ielts_min == 6.5
    assert extracted.gpa_min_4_scale == 3.0
    assert extracted.deadline_iso == "2027-05-31"
    assert extracted.method == "rules"


def test_manual_csv_load_creates_sample_and_tags_manual(tmp_path: Path) -> None:
    path = tmp_path / "manual_programs.csv"
    rows = load_manual(path)
    assert path.exists()
    assert len(rows) == 5
    assert all(r["extraction_method"] == "manual" for r in rows)
    assert all(r["last_verified_utc"] for r in rows)
    tum = next(r for r in rows if r["institution_name"] == "Technical University of Munich")
    assert tum["gpa_min_4_scale"] == 3.0
    assert tum["tuition_annual_usd"] == pytest.approx(12_000 * FX_TO_USD["EUR"])


def test_manual_record_takes_precedence_over_scraped(lookup: InstitutionLookup) -> None:
    base: dict[str, Any] = {
        "institution_name": "Technical University of Munich",
        "institution_ror_id": None,
        "title": "M.Sc. Informatics",
        "degree_level": "master",
        "source_url": "https://www.tum.de/informatics",
    }
    scraped = {
        **base,
        "program_id": "scraped1",
        "tuition_annual_usd": 99_999.0,
        "last_verified_utc": "2026-12-11T12:00:00+00:00",
        "extraction_method": "rules",
    }
    manual = {
        **base,
        "title": "M.Sc.  informatics",
        "tuition_annual_usd": 12_960.0,
        "last_verified_utc": "2026-01-01T00:00:00+00:00",
        "extraction_method": "manual",
    }
    output, unresolved, stats = normalize([scraped], [manual], lookup)
    assert unresolved == []
    assert stats.duplicates_replaced == 1
    assert len(output) == 1
    assert output[0]["extraction_method"] == "manual"
    assert output[0]["tuition_annual_usd"] == 12_960.0
    assert output[0]["institution_ror_id"] == "https://ror.org/02kkvpp62"

    reversed_merge = merge_records(
        [
            {**manual, "institution_ror_id": "r"},
            {**scraped, "institution_ror_id": "r"},
        ],
        NormalizeStats(),
    )
    assert reversed_merge[0]["extraction_method"] == "manual"
