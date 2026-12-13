"""Offline tests for Isolation Forest anomalies and TF-IDF program matching."""

from __future__ import annotations

from typing import Any

from src.etl.anomaly_check import detect_anomalies
from src.schemas import Program
from src.scoring.ml_matcher import get_similar_programs, score_domain_similarity

BASE: dict[str, Any] = {
    "institution_ror_id": "https://ror.org/0test0001",
    "degree_level": "master",
    "source_url": "https://example.edu/program",
    "last_verified_utc": "2026-12-11T00:00:00Z",
    "extraction_method": "rules",
}


def program(pid: str, title: str, description: str, **fields: Any) -> Program:
    return Program(program_id=pid, title=title, description=description, **{**BASE, **fields})


def corpus() -> list[Program]:
    return [
        program("cs", "MSc Computer Science", "Algorithms, software engineering and machine learning.",
                tuition_annual_usd=15_000.0, ielts_min=6.5, gpa_min_4_scale=3.0),
        program("ds", "MSc Data Science", "Statistics, machine learning and big data analytics.",
                tuition_annual_usd=16_000.0, ielts_min=6.5, gpa_min_4_scale=3.0),
        program("ai", "MSc Artificial Intelligence", "Deep learning, machine learning and NLP.",
                tuition_annual_usd=17_000.0, ielts_min=7.0, gpa_min_4_scale=3.2),
        program("hist", "MA History", "European history, archives and historiography.",
                tuition_annual_usd=12_000.0, ielts_min=7.0, gpa_min_4_scale=3.0),
        program("mba", "MBA", "Business strategy, corporate finance and leadership.",
                tuition_annual_usd=60_000.0, ielts_min=7.0, gpa_min_4_scale=3.0),
        program("mech", "MSc Mechanical Engineering", "Thermodynamics, robotics and product design.",
                tuition_annual_usd=14_000.0, ielts_min=6.5, gpa_min_4_scale=3.0),
    ]


def test_isolation_forest_flags_extreme_tuition() -> None:
    records: list[dict[str, Any]] = [
        {
            "program_id": f"p{i}",
            "tuition_annual_usd": 15_000.0 + (i % 10) * 1_000.0,
            "gpa_min_4_scale": 3.0 + (i % 3) * 0.1,
            "ielts_min": 6.5 if i % 2 else 7.0,
        }
        for i in range(39)
    ]
    records.append(
        {"program_id": "outlier", "tuition_annual_usd": 150_000.0, "gpa_min_4_scale": 3.1, "ielts_min": 6.5}
    )
    records[5]["ielts_min"] = None

    result = detect_anomalies(records)
    by_id = {r["program_id"]: r for r in result}
    assert by_id["outlier"]["is_anomaly"] is True
    assert by_id["outlier"]["anomaly_score"] == max(r["anomaly_score"] for r in result)
    assert sum(r["is_anomaly"] for r in result) <= 3
    assert all(isinstance(r["is_anomaly"], bool) for r in result)
    assert "is_anomaly" not in records[0]


def test_tfidf_domain_similarity_ranking_order() -> None:
    programs = corpus()
    scores = score_domain_similarity("machine learning", programs)
    assert set(scores) == {p.program_id for p in programs}
    assert all(0.0 <= s <= 1.0 for s in scores.values())
    ml_programs = {"cs", "ds", "ai"}
    lowest_ml = min(scores[p] for p in ml_programs)
    highest_other = max(scores[p] for p in scores if p not in ml_programs)
    assert lowest_ml > highest_other
    assert highest_other == 0.0

    history = score_domain_similarity("european history", programs)
    assert max(history, key=history.get) == "hist"


def test_get_similar_programs_output() -> None:
    programs = corpus()
    similar = get_similar_programs("ds", programs, top_k=3)
    assert len(similar) == 3
    assert "ds" not in similar
    assert len(set(similar)) == 3
    assert similar[0] == "cs"
    assert "mba" not in similar
    assert get_similar_programs("ds", programs, top_k=10)[-1] == "mba"
    assert get_similar_programs("ds", programs, top_k=10) == get_similar_programs("ds", programs, top_k=5)
    assert len(get_similar_programs("ds", programs, top_k=10)) == len(programs) - 1
