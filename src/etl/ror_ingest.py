"""Step 1: read a ROR v2 data dump and keep active universities in the target countries."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.config import DATA_PROCESSED, DATA_RAW, TARGET_COUNTRY_SET
from src.schemas import Institution
from src.utils import read_json, write_json

DEFAULT_INPUT = DATA_RAW / "ror_data.json"
DEFAULT_OUTPUT = DATA_PROCESSED / "institutions_tier1.json"


@dataclass
class IngestStats:
    total_scanned: int = 0
    in_scope: int = 0
    wikidata_found: int = 0
    resolved: int = 0
    duplicates: int = 0
    validation_errors: list[str] = field(default_factory=list)

    def report(self) -> str:
        lines = [
            f"Total scanned:       {self.total_scanned}",
            f"In-scope:            {self.in_scope}",
            f"Wikidata IDs found:  {self.wikidata_found}",
            f"Resolved (valid):    {self.resolved}",
        ]
        if self.duplicates:
            lines.append(f"Duplicate ROR IDs:   {self.duplicates}")
        if self.validation_errors:
            lines.append(f"Validation errors:   {len(self.validation_errors)}")
        return "\n".join(lines)


def load_ror_dump(path: Path) -> list[dict[str, Any]]:
    data = read_json(path)
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        data = data["items"]
    if not isinstance(data, list):
        raise ValueError(f"Unexpected ROR dump structure in {path}: expected a list of records")
    return data


def _location(record: dict[str, Any]) -> dict[str, Any]:
    locations = record.get("locations") or []
    if not locations or not isinstance(locations[0], dict):
        return {}
    return locations[0].get("geonames_details") or {}


def _clean(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def country_code_of(record: dict[str, Any]) -> str | None:
    code = _clean(_location(record).get("country_code"))
    return code.upper() if code else None


def is_in_scope(record: dict[str, Any]) -> bool:
    return (
        record.get("status") == "active"
        and "education" in (record.get("types") or [])
        and country_code_of(record) in TARGET_COUNTRY_SET
    )


def extract_names(record: dict[str, Any]) -> tuple[str | None, list[str]]:
    display, others = None, []
    for entry in record.get("names") or []:
        value = (entry.get("value") or "").strip()
        if not value:
            continue
        if display is None and "ror_display" in (entry.get("types") or []):
            display = value
        else:
            others.append(value)
    if display is None and others:
        display = others.pop(0)
    return display, list(dict.fromkeys(v for v in others if v != display))


def extract_website(record: dict[str, Any]) -> str | None:
    for link in record.get("links") or []:
        if link.get("type") == "website":
            return (link.get("value") or "").strip() or None
    return None


def extract_wikidata_id(record: dict[str, Any]) -> str | None:
    for ext in record.get("external_ids") or []:
        if ext.get("type") != "wikidata":
            continue
        qid = _clean(ext.get("preferred")) or _clean((ext.get("all") or [None])[0])
        if qid:
            return qid
    return None


def record_to_institution_dict(record: dict[str, Any]) -> dict[str, Any]:
    name, aliases = extract_names(record)
    return {
        "ror_id": record.get("id"),
        "name": name,
        "aliases": aliases,
        "country_code": country_code_of(record),
        "city": _clean(_location(record).get("name")),
        "website": extract_website(record),
        "wikidata_id": extract_wikidata_id(record),
        "types": list(record.get("types") or []),
    }


def _validate(raw: dict[str, Any], stats: IngestStats) -> Institution | None:
    try:
        return Institution.model_validate(raw)
    except ValidationError as exc:
        if raw.get("website"):  # a broken website should not drop a valid institution
            try:
                return Institution.model_validate({**raw, "website": None})
            except ValidationError:
                pass
        stats.validation_errors.append(f"{raw.get('ror_id')}: {exc.errors()[0]['msg']}")
        return None


def ingest(records: list[dict[str, Any]]) -> tuple[list[Institution], IngestStats]:
    stats = IngestStats(total_scanned=len(records))
    by_id: dict[str, Institution] = {}
    for record in records:
        if not isinstance(record, dict) or not is_in_scope(record):
            continue
        stats.in_scope += 1
        raw = record_to_institution_dict(record)
        stats.wikidata_found += bool(raw["wikidata_id"])
        inst = _validate(raw, stats)
        if inst is None:
            continue
        if inst.ror_id in by_id:
            stats.duplicates += 1
        else:
            by_id[inst.ror_id] = inst
    institutions = sorted(by_id.values(), key=lambda i: (i.country_code, i.name.casefold()))
    stats.resolved = len(institutions)
    return institutions, stats


def save_institutions(institutions: list[Institution], path: Path) -> None:
    write_json(path, [i.model_dump() for i in institutions])


def run(input_path: Path = DEFAULT_INPUT, output_path: Path = DEFAULT_OUTPUT) -> IngestStats:
    institutions, stats = ingest(load_ror_dump(input_path))
    save_institutions(institutions, output_path)
    print(stats.report())
    for line in stats.validation_errors[:10]:
        print(f"  invalid: {line}")
    print(f"Saved {stats.resolved} institutions -> {output_path}")
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest ROR v2.1 dump into tier-1 institutions.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    if not args.input.exists():
        print(f"ROR dump not found: {args.input}. Download it from https://zenodo.org/communities/ror-data")
        return 1
    run(args.input, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
