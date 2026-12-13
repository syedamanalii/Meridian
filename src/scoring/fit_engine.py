"""Weighted fit score (0-100) for each program and its Safer / Good Fit / Reach tier."""

from __future__ import annotations

from typing import Any

from src.schemas import Program, StudentProfile
from src.scoring.ml_matcher import score_domain_similarity

DEFAULT_WEIGHTS = {"academic": 0.35, "budget": 0.30, "eligibility": 0.20, "country_domain": 0.15}
SAFER_THRESHOLD = 85  # 85-100% = Safer, 65-84% = Good Fit, below 65% = Reach
GOOD_FIT_THRESHOLD = 65
FAILED_MINIMUM_PENALTY = 0.85  # each missed hard minimum multiplies the score by this
UNKNOWN_SCORE = {"gpa": 0.6, "tuition": 0.5, "ielts": 0.6, "gre": 0.8, "country": 0.5}  # program didn't say
OUT_OF_REACH_GPA_GAP = 0.3
OUT_OF_REACH_IELTS_GAP = 0.5
OUT_OF_REACH_BUDGET_RATIO = 1.3
DOMAIN_SIM_SATURATION = 0.4  # TF-IDF cosine at or above this counts as a full domain match


def resolve_weights(custom: dict[str, float] | None = None) -> dict[str, float]:
    weights = dict(DEFAULT_WEIGHTS)
    for key, value in (custom or {}).items():
        if key not in weights:
            raise ValueError(f"Unknown weight key: {key!r}")
        if value is None or float(value) < 0:
            raise ValueError(f"Weight for {key!r} must be a non-negative number")
        weights[key] = float(value)
    total = sum(weights.values())
    if total <= 0:
        raise ValueError("At least one weight must be positive")
    return {k: v / total for k, v in weights.items()}


# Each component returns (score 0-1, hard minimum met: True / False / None = unknown)
def academic_score(profile: StudentProfile, program: Program) -> tuple[float, bool | None]:
    if program.gpa_min_4_scale is None:
        return UNKNOWN_SCORE["gpa"], None
    margin = profile.gpa_4_scale - program.gpa_min_4_scale
    if margin >= 0:
        return 0.7 + 0.3 * min(1.0, margin / 0.6), True  # 0.6 above the minimum = full marks
    return max(0.0, 0.6 + 2.0 * margin), False  # 0.3 below the minimum = zero


def budget_score(profile: StudentProfile, program: Program) -> tuple[float, bool | None]:
    tuition, budget = program.tuition_annual_usd, profile.budget_annual_usd
    if tuition is None:
        return UNKNOWN_SCORE["tuition"], None
    if tuition <= 0:
        return 1.0, True
    if budget <= 0:
        return 0.0, False
    ratio = tuition / budget
    if ratio <= 1.0:
        return 1.0 - 0.4 * max(0.0, ratio - 0.5) / 0.5, True  # half the budget or less = full marks
    return max(0.0, 0.5 * (1.0 - (ratio - 1.0) / 0.3)), False  # 30% over budget = zero


def ielts_score(profile: StudentProfile, program: Program) -> tuple[float, bool | None]:
    if program.ielts_min is None:
        return UNKNOWN_SCORE["ielts"], None
    gap = program.ielts_min - profile.ielts_score
    if gap <= 0:
        return 0.8 + 0.2 * min(1.0, -gap), True
    return max(0.0, 0.5 - gap), False  # half a band short = zero


def gre_score(profile: StudentProfile, program: Program) -> tuple[float, bool | None]:
    if program.gre_required is None:
        return UNKNOWN_SCORE["gre"], None
    if program.gre_required and not profile.has_gre:
        return 0.0, False
    return 1.0, True


def country_score(profile: StudentProfile, country_code: str | None) -> float:
    if profile.preferred_countries and country_code is None:
        return UNKNOWN_SCORE["country"]
    return float(country_allowed(profile, country_code))


def country_allowed(profile: StudentProfile, country_code: str | None) -> bool:
    if not profile.preferred_countries:
        return True
    return country_code is not None and country_code.upper() in profile.preferred_countries


def out_of_reach_reasons(profile: StudentProfile, program: Program) -> list[str]:
    reasons = []
    if program.gpa_min_4_scale is not None and program.gpa_min_4_scale - profile.gpa_4_scale > OUT_OF_REACH_GPA_GAP:
        reasons.append("GPA well below minimum")
    if program.ielts_min is not None and program.ielts_min - profile.ielts_score > OUT_OF_REACH_IELTS_GAP:
        reasons.append("IELTS well below minimum")
    tuition, budget = program.tuition_annual_usd, profile.budget_annual_usd
    if tuition and (budget <= 0 or tuition / budget > OUT_OF_REACH_BUDGET_RATIO):
        reasons.append("Tuition far above budget")
    if program.gre_required and not profile.has_gre:
        reasons.append("GRE required")
    return reasons


def assign_tier(fit_score: float, meets_hard_minimums: bool) -> str:
    # compare the whole-number percent the user sees; a missed minimum caps the tier at Good Fit
    percent = round(fit_score)
    if percent >= SAFER_THRESHOLD:
        return "Safer" if meets_hard_minimums else "Good Fit"
    return "Good Fit" if percent >= GOOD_FIT_THRESHOLD else "Reach"


def score_program(
    profile: StudentProfile,
    program: Program,
    weights: dict[str, float],
    domain_similarity: float | None,
    country_code: str | None,
) -> dict[str, Any]:
    acad, gpa_ok = academic_score(profile, program)
    budg, budget_ok = budget_score(profile, program)
    ielts, ielts_ok = ielts_score(profile, program)
    gre, gre_ok = gre_score(profile, program)
    ctry = country_score(profile, country_code)
    dom = max(0.0, min(1.0, (domain_similarity or 0.0) / DOMAIN_SIM_SATURATION))
    components = {
        "academic": acad,
        "budget": budg,
        "eligibility": 0.7 * ielts + 0.3 * gre,
        "country_domain": 0.5 * ctry + 0.5 * dom,
    }
    hard = {"gpa": gpa_ok, "budget": budget_ok, "ielts": ielts_ok, "gre": gre_ok}
    failed = sum(v is False for v in hard.values())
    raw = sum(weights[k] * v for k, v in components.items()) * 100.0
    fit = round(max(0.0, min(100.0, raw * FAILED_MINIMUM_PENALTY**failed)), 1)

    notes = []
    if gpa_ok is False:
        notes.append(f"GPA {profile.gpa_4_scale:.2f}/4 is below the minimum {program.gpa_min_4_scale:.2f}/4")
    if budget_ok is False:
        notes.append(f"Tuition ${program.tuition_annual_usd:,.0f} exceeds budget ${profile.budget_annual_usd:,.0f}")
    if ielts_ok is False:
        notes.append(f"IELTS {profile.ielts_score:g} is below the minimum {program.ielts_min:g}")
    if gre_ok is False:
        notes.append("GRE required but not taken")
    if failed:
        cut = round((1 - FAILED_MINIMUM_PENALTY**failed) * 100)
        notes.append(f"Score reduced by {cut}% for {failed} missed minimum(s)")
    if unknown := sorted(k for k, v in hard.items() if v is None):
        notes.append("Not stated by program: " + ", ".join(unknown))
    if program.is_anomaly:
        notes.append("Program data flagged as an anomaly; verify on the source page")

    breakdown: dict[str, Any] = {}
    for name, v in components.items():
        w = weights[name]
        breakdown[name] = {"score": round(v * 100, 1), "weight": round(w, 4), "points": round(v * w * 100, 1)}
    breakdown["country_domain"] |= {"country_match": round(ctry * 100.0, 1), "domain_similarity": round(dom * 100.0, 1)}
    breakdown |= {
        "hard_minimums": hard,
        "meets_hard_minimums": failed == 0,
        "in_preferred_country": country_allowed(profile, country_code),
        "out_of_reach": out_of_reach_reasons(profile, program),
        "notes": notes,
    }
    return {"program": program, "fit_score": fit, "tier": assign_tier(fit, failed == 0), "score_breakdown": breakdown}


def rank_programs(
    profile: StudentProfile,
    programs: list[Program],
    weights: dict[str, float] | None = None,
    country_lookup: dict[str, str] | None = None,
    strict_countries: bool = False,
    hide_out_of_reach: bool = False,
) -> list[dict[str, Any]]:
    # country_lookup maps program_id or institution_ror_id -> ISO-2 country code
    resolved = resolve_weights(weights)
    lookup = country_lookup or {}

    def country_of(p: Program) -> str | None:
        return lookup.get(p.program_id) or lookup.get(p.institution_ror_id)

    candidates = [
        p
        for p in programs
        if (not strict_countries or country_allowed(profile, country_of(p)))
        and (not hide_out_of_reach or not out_of_reach_reasons(profile, p))
    ]
    if not candidates:
        return []
    similarities = score_domain_similarity(profile.target_field, candidates)
    results = [score_program(profile, p, resolved, similarities.get(p.program_id), country_of(p)) for p in candidates]
    # best score first; ties go to the safer tier, then the cheaper program
    tiers = ("Safer", "Good Fit", "Reach")
    results.sort(key=lambda r: (
        -r["fit_score"],
        tiers.index(r["tier"]),
        r["program"].tuition_annual_usd if r["program"].tuition_annual_usd is not None else float("inf"),
        r["program"].program_id,
    ))
    for position, result in enumerate(results, start=1):
        result["rank"] = position
    return results
