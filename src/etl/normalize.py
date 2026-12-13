"""Step 4: merge scraped, manual and curated programs, match universities, convert units and validate."""

from __future__ import annotations

import argparse
import csv
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.config import DATA_PROCESSED, DATA_RAW, FX_TO_USD
from src.etl.curated_catalog import CURATED_CSV, ensure_curated_csv
from src.etl.extract_programs import (
    _DATE_PATTERNS,
    _to_date,
    dollar_currency,
    extract_tuition,
    infer_degree_level,
    make_program_id,
    to_float,
)
from src.etl.matching import SCORE_CUTOFF, InstitutionLookup, clean_name
from src.schemas import Program
from src.utils import read_rows, write_json

INSTITUTIONS_JSON = DATA_PROCESSED / "institutions_tier1.json"
SCRAPED_JSON = DATA_PROCESSED / "programs_raw.json"
MANUAL_CSV = DATA_RAW / "manual_programs.csv"
OUTPUT_JSON = DATA_PROCESSED / "programs_normalized.json"
UNRESOLVED_JSON = DATA_PROCESSED / "programs_unresolved.json"

MANUAL_COLUMNS = [
    "institution_name", "program_title", "degree_level", "tuition_amount", "tuition_currency", "tuition_period",
    "ielts_min", "gpa_min", "gpa_scale", "gre_required", "deadline", "source_url", "description",
]
# same column order as MANUAL_COLUMNS
SAMPLE_MANUAL_ROWS = [
    ("Technical University of Munich", "M.Sc. Informatics", "master", "6000", "EUR", "semester", "6.5", "7.5", "10",
     "no", "2027-05-31", "https://www.tum.de/en/studies/degree-programs/detail/informatics-master-of-science-msc",
     "Sample manual entry: two-year research-oriented CS master."),
    ("University of Amsterdam", "MSc Artificial Intelligence", "master", "25,000", "EUR", "year", "7.0", "3.0", "4",
     "no", "2027-02-01", "https://www.uva.nl/en/programmes/masters/artificial-intelligence/artificial-intelligence.html",
     "Sample manual entry: AI master with ML and NLP tracks."),
    ("University of Edinburgh", "MSc Data Science", "master", "39,900", "GBP", "total", "6.5", "", "", "no",
     "30 June 2027", "https://www.ed.ac.uk/studying/postgraduate/degrees/index.php?r=site/view&id=902",
     "Sample manual entry: one-year taught data science MSc."),
    ("University of Tokyo", "Master of Information Science and Technology", "master", "535,800", "JPY", "year", "", "",
     "", "", "2027-01-10", "https://www.i.u-tokyo.ac.jp/edu/entra/index_e.shtml",
     "Sample manual entry: graduate school of IST."),
    ("University of Melbourne", "Master of Data Science", "master", "53,000", "AUD", "year", "6.5", "65", "100", "no",
     "2027-10-31", "https://study.unimelb.edu.au/find/courses/graduate/master-of-data-science/",
     "Sample manual entry: two-year coursework master."),
]


def to_bool(value: Any) -> bool | None:
    if isinstance(value, bool) or value is None:
        return value
    text = str(value).strip().lower()
    if text in {"yes", "y", "true", "1", "required"}:
        return True
    if text in {"no", "n", "false", "0", "not required", "optional"}:
        return False
    return None


def normalize_tuition(amount: Any, currency: Any, period: Any = "year") -> tuple[float | None, str | None]:
    # semester fees are doubled to get a yearly figure; totals are kept as given
    value = to_float(amount)
    code = str(currency or "").strip().upper()
    if value is None or value < 0 or code not in FX_TO_USD:
        return None, None
    per = str(period or "year").strip().lower() or "year"
    factor = 2.0 if per.startswith("sem") else 1.0
    return round(value * factor * FX_TO_USD[code], 2), f"{value:,.2f} {code} per {per}"


def tuition_of(row: dict[str, Any]) -> tuple[float | None, str | None]:
    return normalize_tuition(row.get("tuition_amount"), row.get("tuition_currency"), row.get("tuition_period"))


def normalize_gpa(value: Any, scale: Any = None) -> float | None:
    # without a scale, guess it from the value: <=4 -> /4, <=10 -> /10, else /100
    gpa = to_float(value)
    if gpa is None or gpa < 0:
        return None
    sc = to_float(scale)
    if sc is None or sc <= 0:
        sc = 4.0 if gpa <= 4.0 else 10.0 if gpa <= 10.0 else 100.0
    return None if gpa > sc else round(min(4.0, gpa / sc * 4.0), 2)


def normalize_date(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    for pattern, kind in _DATE_PATTERNS:
        if (m := pattern.search(text)) and (d := _to_date(m.groups(), kind)):
            return d.isoformat()
    return None


def _load_csv(path: Path, curated: bool) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
            if not row.get("program_title") or not row.get("source_url"):
                continue
            usd, text = tuition_of(row)
            rec: dict[str, Any] = {
                "institution_name": row.get("institution_name", ""),
                "institution_ror_id": None if curated else row.get("institution_ror_id") or None,
            }
            if curated:
                rec["country_code"] = row.get("country_code", "").upper() or None
                text = f"{text} (approximate)" if text else None
            rec |= {
                "title": row["program_title"],
                "degree_level": row.get("degree_level") or infer_degree_level(row["program_title"]),
                "description": row.get("description") or None,
                "tuition_annual_usd": usd,
                "original_tuition_text": text,
                "ielts_min": to_float(row.get("ielts_min")),
                "gpa_min_4_scale": normalize_gpa(row.get("gpa_min"), row.get("gpa_scale")),
                "gre_required": to_bool(row.get("gre_required")),
                "deadline_iso": normalize_date(row.get("deadline")),
                "source_url": row["source_url"],
                "last_verified_utc": now,
                "extraction_method": "manual",
            }
            if curated:
                rec["data_source"] = "curated"
            rows.append(rec)
    return rows


def load_manual(path: Path = MANUAL_CSV) -> list[dict[str, Any]]:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as fh:
            csv.writer(fh).writerows([MANUAL_COLUMNS, *SAMPLE_MANUAL_ROWS])
        print(f"Created sample manual programs file with {len(SAMPLE_MANUAL_ROWS)} rows -> {path}")
    return _load_csv(path, curated=False)


def load_curated(path: Path = CURATED_CSV) -> list[dict[str, Any]]:
    ensure_curated_csv(path)
    return _load_csv(path, curated=True)


def load_scraped(path: Path = SCRAPED_JSON) -> list[dict[str, Any]]:
    if not path.exists():
        print(f"No scraped records found at {path}; continuing with manual rows only.")
    return read_rows(path)


def normalize_scraped(record: dict[str, Any]) -> dict[str, Any]:
    rec = dict(record)
    if rec.get("tuition_annual_usd") is None:
        if rec.get("tuition_amount") is not None and rec.get("tuition_currency"):
            usd, text = tuition_of(rec)
            rec["tuition_annual_usd"] = usd
            rec["original_tuition_text"] = rec.get("original_tuition_text") or text
        elif rec.get("original_tuition_text"):
            text = f"Tuition fee: {rec['original_tuition_text']}"
            rec["tuition_annual_usd"] = extract_tuition(text, dollar_currency(rec.get("country_code")))[0]
    if rec.get("gpa_min_4_scale") is not None:
        rec["gpa_min_4_scale"] = normalize_gpa(rec["gpa_min_4_scale"], rec.get("gpa_scale"))
    rec["deadline_iso"] = normalize_date(rec.get("deadline_iso"))
    rec["gre_required"] = to_bool(rec.get("gre_required"))
    return rec


@dataclass
class NormalizeStats:
    scraped_in: int = 0
    manual_in: int = 0
    curated_in: int = 0
    curated_unmatched_kept: int = 0
    resolved_exact: int = 0
    resolved_fuzzy: int = 0
    unresolved: int = 0
    duplicates_replaced: int = 0
    invalid: int = 0
    output: int = 0
    errors: list[str] = field(default_factory=list)

    def report(self) -> str:
        return "\n".join([
            f"Scraped records:         {self.scraped_in}",
            f"Manual records:          {self.manual_in}",
            f"Curated catalog records: {self.curated_in}",
            f"Resolved (exact/kept):   {self.resolved_exact}",
            f"Resolved (fuzzy >= {SCORE_CUTOFF}):  {self.resolved_fuzzy}",
            f"Unresolved:              {self.unresolved}",
            f"Curated kept w/o ROR:    {self.curated_unmatched_kept}",
            f"Duplicates replaced:     {self.duplicates_replaced}",
            f"Invalid rows:            {self.invalid}",
            f"Normalized output rows:  {self.output}",
        ])


def resolve_record(rec: dict[str, Any], lookup: InstitutionLookup, stats: NormalizeStats) -> bool:
    if (rec.get("institution_ror_id") or "") in lookup.ror_country:
        stats.resolved_exact += 1
        return True
    expected = rec.get("country_code")
    ror, score = lookup.resolve(rec.get("institution_name") or "", expected)
    if ror is None or (expected and lookup.ror_country.get(ror) not in (None, expected)):
        stats.unresolved += 1
        rec["match_score"] = score
        return False
    rec["institution_ror_id"] = ror
    rec["match_score"] = score
    if score >= 100.0:
        stats.resolved_exact += 1
    else:
        stats.resolved_fuzzy += 1
    return True


def _precedence(rec: dict[str, Any]) -> tuple[int, str]:
    # your manual rows > scraped pages > curated catalog; then the newest wins
    manual = rec.get("extraction_method") == "manual"
    rank = 0 if rec.get("data_source") == "curated" else 2 if manual else 1
    return rank, rec.get("last_verified_utc") or ""


def merge_records(records: list[dict[str, Any]], stats: NormalizeStats) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for rec in records:
        key = (rec["institution_ror_id"], re.sub(r"\s+", " ", rec["title"]).strip().casefold())
        if key in merged:
            stats.duplicates_replaced += 1
            if _precedence(rec) < _precedence(merged[key]):
                continue
        merged[key] = rec
    return list(merged.values())


def to_program(rec: dict[str, Any], stats: NormalizeStats) -> Program | None:
    payload = {k: rec[k] for k in Program.model_fields if k in rec}
    payload["program_id"] = payload.get("program_id") or make_program_id(rec["source_url"], rec["title"])
    payload["degree_level"] = payload.get("degree_level") or infer_degree_level(rec["title"])
    try:
        return Program.model_validate(payload)
    except ValidationError as exc:
        stats.invalid += 1
        stats.errors.append(f"{rec.get('title')!r}: {exc.errors()[0]['loc']} {exc.errors()[0]['msg']}")
        return None


def normalize(
    scraped: list[dict[str, Any]],
    manual: list[dict[str, Any]],
    lookup: InstitutionLookup,
    curated: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], NormalizeStats]:
    curated = curated or []
    stats = NormalizeStats(scraped_in=len(scraped), manual_in=len(manual), curated_in=len(curated))
    resolved, unresolved = [], []
    for rec in [*map(normalize_scraped, scraped), *manual, *curated]:
        if not rec.get("title") or not rec.get("source_url"):
            stats.invalid += 1
        elif resolve_record(rec, lookup, stats):
            resolved.append(rec)
        elif rec.get("data_source") == "curated" and rec.get("country_code"):
            # curated universities missing from the ROR file are kept under a "curated:<name>" id
            stats.unresolved -= 1
            stats.curated_unmatched_kept += 1
            slug = re.sub(r"[^a-z0-9]+", "-", clean_name(rec["institution_name"])).strip("-")
            rec["institution_ror_id"] = f"curated:{slug}"
            resolved.append(rec)
        else:
            unresolved.append(rec)

    output = []
    for rec in merge_records(resolved, stats):
        if (program := to_program(rec, stats)) is None:
            continue
        ror = program.institution_ror_id
        source = rec.get("data_source") or ("manual" if rec.get("extraction_method") == "manual" else "scraped")
        output.append(program.model_dump() | {
            "institution_name": lookup.ror_name.get(ror, rec.get("institution_name")),
            "country_code": lookup.ror_country.get(ror) or rec.get("country_code"),
            "match_score": rec.get("match_score", 100.0),
            "data_source": source,
        })
    output.sort(key=lambda r: (r["country_code"] or "", r["institution_name"] or "", r["title"]))
    stats.output = len(output)
    return output, unresolved, stats


def run(
    institutions_path: Path = INSTITUTIONS_JSON,
    scraped_path: Path = SCRAPED_JSON,
    manual_path: Path = MANUAL_CSV,
    output_path: Path = OUTPUT_JSON,
    unresolved_path: Path = UNRESOLVED_JSON,
    curated_path: Path | None = CURATED_CSV,
) -> NormalizeStats:
    if not institutions_path.exists():
        print(f"Institutions file not found ({institutions_path}); every record will be unresolved.")
    lookup = InstitutionLookup.load(institutions_path)
    curated = load_curated(curated_path) if curated_path is not None else []
    output, unresolved, stats = normalize(load_scraped(scraped_path), load_manual(manual_path), lookup, curated)
    write_json(output_path, output)
    write_json(unresolved_path, unresolved)
    print(stats.report())
    for line in stats.errors[:10]:
        print(f"  invalid: {line}")
    print(f"Saved {stats.output} programs -> {output_path}")
    if unresolved:
        print(f"Saved {len(unresolved)} unresolved records for review -> {unresolved_path}")
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Normalize and merge program records.")
    parser.add_argument("--institutions", type=Path, default=INSTITUTIONS_JSON)
    parser.add_argument("--scraped", type=Path, default=SCRAPED_JSON)
    parser.add_argument("--manual", type=Path, default=MANUAL_CSV)
    parser.add_argument("--output", type=Path, default=OUTPUT_JSON)
    parser.add_argument("--unresolved", type=Path, default=UNRESOLVED_JSON)
    parser.add_argument("--curated", type=Path, default=CURATED_CSV, help="Offline curated catalog CSV.")
    parser.add_argument("--no-curated", action="store_true", help="Skip the curated catalog.")
    args = parser.parse_args(argv)
    curated = None if args.no_curated else args.curated
    run(args.institutions, args.scraped, args.manual, args.output, args.unresolved, curated)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
