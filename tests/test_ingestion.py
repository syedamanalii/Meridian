"""Offline tests for ROR v2.1 ingestion and Institution validation."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from src.etl.ror_ingest import extract_wikidata_id, ingest
from src.schemas import Institution


def make_record(
    suffix: str,
    country: str,
    status: str = "active",
    types: tuple[str, ...] = ("education",),
    wikidata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    external_ids: list[dict[str, Any]] = [{"type": "isni", "all": ["0000 0001"], "preferred": None}]
    if wikidata is not None:
        external_ids.append({"type": "wikidata", **wikidata})
    return {
        "id": f"https://ror.org/0abc{suffix}",
        "status": status,
        "types": list(types),
        "names": [
            {"value": f"University {suffix}", "types": ["ror_display", "label"], "lang": "en"},
            {"value": f"U{suffix}", "types": ["acronym"], "lang": None},
        ],
        "locations": [
            {"geonames_id": 1, "geonames_details": {"country_code": country, "name": f"City {suffix}"}}
        ],
        "links": [{"type": "website", "value": f"https://u{suffix}.edu"}],
        "external_ids": external_ids,
    }


def test_country_filter_keeps_only_target_countries() -> None:
    records = [make_record("de001", "DE"), make_record("br002", "BR"), make_record("jp003", "JP")]
    institutions, stats = ingest(records)
    assert stats.total_scanned == 3
    assert stats.in_scope == 2
    assert {i.country_code for i in institutions} == {"DE", "JP"}
    tum = next(i for i in institutions if i.country_code == "DE")
    assert tum.name == "University de001"
    assert tum.aliases == ["Ude001"]
    assert tum.city == "City de001"
    assert tum.website == "https://ude001.edu"


def test_inactive_and_non_education_records_are_excluded() -> None:
    records = [
        make_record("aa001", "GB", status="inactive"),
        make_record("aa002", "GB", status="withdrawn"),
        make_record("aa003", "GB", types=("company",)),
        make_record("aa004", "GB"),
    ]
    institutions, stats = ingest(records)
    assert stats.in_scope == 1
    assert [i.ror_id for i in institutions] == ["https://ror.org/0abcaa004"]


def test_wikidata_id_prefers_preferred_then_first_of_all() -> None:
    preferred = make_record("wd001", "FR", wikidata={"all": ["Q2", "Q3"], "preferred": "Q1"})
    first_of_all = make_record("wd002", "FR", wikidata={"all": ["Q20", "Q30"], "preferred": None})
    missing = make_record("wd003", "FR")
    assert extract_wikidata_id(preferred) == "Q1"
    assert extract_wikidata_id(first_of_all) == "Q20"
    assert extract_wikidata_id(missing) is None

    institutions, stats = ingest([preferred, first_of_all, missing])
    assert stats.wikidata_found == 2
    assert {i.wikidata_id for i in institutions} == {"Q1", "Q20", None}


@pytest.mark.parametrize("bad_url", ["www.example.edu", "ftp://example.edu", "example", "http://"])
def test_bad_website_url_raises_validation_error(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        Institution(ror_id="https://ror.org/0abc12345", name="Test", country_code="DE", website=bad_url)
