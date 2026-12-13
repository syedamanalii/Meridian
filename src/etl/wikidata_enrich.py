"""Step 2: fill missing Wikidata IDs and websites by looking up each ROR ID on Wikidata (cached)."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

from src.config import DATA_PROCESSED, DATA_RAW
from src.etl.ror_ingest import save_institutions
from src.schemas import Institution
from src.utils import read_json, write_json

SPARQL_ENDPOINT = "https://query.wikidata.org/sparql"
CONTACT_ENV = "WIKIDATA_CONTACT"
DEFAULT_INSTITUTIONS = DATA_PROCESSED / "institutions_tier1.json"
DEFAULT_CACHE = DATA_RAW / "wikidata_cache.json"
BATCH_SIZE = 50
REQUEST_DELAY_S = 1.0
MAX_RETRIES = 4
MAX_CONSECUTIVE_FAILURES = 3
RETRYABLE_STATUS = {429, 500, 502, 503, 504}

_ROR_ID_RE = re.compile(r"^0[a-z0-9]{6}[0-9]{2}$")
_QID_RE = re.compile(r"(Q\d+)$")
_CONTACT_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$|^https?://\S+\.\S+$")


class WikidataForbiddenError(RuntimeError):
    pass


@dataclass
class EnrichStats:
    candidates: int = 0
    cache_hits: int = 0
    queried: int = 0
    query_failures: int = 0
    skipped_online: int = 0
    wikidata_filled: int = 0
    website_filled: int = 0

    def report(self) -> str:
        return "\n".join([
            f"Needing enrichment:  {self.candidates}",
            f"Cache hits:          {self.cache_hits}",
            f"Queried online:      {self.queried}",
            f"Failed batches:      {self.query_failures}",
            f"Not queried:         {self.skipped_online}",
            f"Wikidata IDs filled: {self.wikidata_filled}",
            f"Websites filled:     {self.website_filled}",
        ])


def resolve_contact(cli_value: str | None = None) -> str | None:
    # Wikimedia rejects requests whose User-Agent has no contact URL or email
    value = (cli_value or os.environ.get(CONTACT_ENV, "")).strip()
    return value if _CONTACT_RE.match(value) else None


def build_user_agent(contact: str) -> str:
    return f"StudyAbroadETL/0.2 ({contact}) httpx/{httpx.__version__}"


def bare_ror_id(ror_id: str) -> str:
    return ror_id.strip().rstrip("/").rsplit("/", 1)[-1].lower()


def load_cache(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = read_json(path, {})
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def build_query(ror_ids: list[str]) -> str:
    values = " ".join(f'"{rid}"' for rid in ror_ids if _ROR_ID_RE.match(rid))
    return (
        "SELECT ?item ?ror ?website WHERE {\n"
        f"  VALUES ?ror {{ {values} }}\n"
        "  ?item wdt:P6782 ?ror .\n"
        "  OPTIONAL { ?item wdt:P856 ?website . }\n"
        "}"
    )


def parse_bindings(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, tuple[set[str], set[str]]] = {}
    for row in payload.get("results", {}).get("bindings", []):
        ror = row.get("ror", {}).get("value")
        match = _QID_RE.search(row.get("item", {}).get("value", ""))
        if not ror or not match:
            continue
        qids, sites = grouped.setdefault(ror.lower(), (set(), set()))
        qids.add(match.group(1))
        if site := row.get("website", {}).get("value"):
            sites.add(site.strip())
    result = {}
    for ror, (qids, sites) in grouped.items():
        qid = min(qids, key=lambda q: int(q[1:]) if q[1:].isdigit() else 10**12)
        best_site = min(sites, key=lambda u: (not u.startswith("https://"), len(u), u), default=None)
        result[ror] = {"wikidata_id": qid, "website": best_site}
    return result


def query_batch(client: httpx.Client, ror_ids: list[str], user_agent: str, sleep: Any = time.sleep) -> dict[str, Any]:
    # retries with exponential backoff on 429/5xx and network errors; a 403 stops immediately
    headers = {"User-Agent": user_agent, "Accept": "application/sparql-results+json"}
    last_error = "unknown error"
    for attempt in range(MAX_RETRIES):
        backoff = 2.0 * (2**attempt)
        try:
            resp = client.post(SPARQL_ENDPOINT, data={"query": build_query(ror_ids)}, headers=headers)
        except httpx.TransportError as exc:
            last_error = f"network error: {exc}"
            sleep(backoff)
            continue
        if resp.status_code == 403:
            raise WikidataForbiddenError(resp.text[:200].strip())
        if resp.status_code in RETRYABLE_STATUS:
            retry_after = resp.headers.get("Retry-After", "")
            last_error = f"HTTP {resp.status_code}"
            sleep(min(float(retry_after) if retry_after.isdigit() else backoff, 120.0))
            continue
        if resp.status_code != 200:
            raise httpx.HTTPError(f"HTTP {resp.status_code} from Wikidata")
        try:
            return parse_bindings(resp.json())
        except json.JSONDecodeError:
            last_error = "response was not JSON"
            sleep(backoff)
    raise httpx.HTTPError(f"gave up after {MAX_RETRIES} attempts ({last_error})")


def needs_enrichment(inst: Institution) -> bool:
    return inst.wikidata_id is None or inst.website is None


def fetch_missing(
    ror_ids: list[str],
    cache: dict[str, dict[str, Any]],
    cache_path: Path,
    client: httpx.Client,
    stats: EnrichStats,
    user_agent: str,
    delay_s: float = REQUEST_DELAY_S,
    sleep: Any = time.sleep,
) -> None:
    total = (len(ror_ids) + BATCH_SIZE - 1) // BATCH_SIZE
    failures_in_row = 0
    for number, start in enumerate(range(0, len(ror_ids), BATCH_SIZE), start=1):
        batch = ror_ids[start : start + BATCH_SIZE]
        try:
            found = query_batch(client, batch, user_agent, sleep)
        except WikidataForbiddenError as exc:
            stats.query_failures += 1
            stats.skipped_online = len(ror_ids) - start
            print(
                "Wikidata refused the request (HTTP 403). This is almost always the User-Agent policy:\n"
                f"  sent User-Agent: {user_agent}\n"
                f"  fix: set {CONTACT_ENV} to a real URL or email you control, then rerun.\n"
                "  policy: https://meta.wikimedia.org/wiki/User-Agent_policy"
                + (f"\n  server said: {exc}" if str(exc) else "")
            )
            print("Stopped querying; continuing with cached results only.")
            return
        except httpx.HTTPError as exc:
            stats.query_failures += 1
            failures_in_row += 1
            print(f"  batch {number}/{total} failed: {exc}")
            if failures_in_row >= MAX_CONSECUTIVE_FAILURES:
                stats.skipped_online = len(ror_ids) - start - len(batch)
                print(
                    f"Stopped after {failures_in_row} failed batches in a row; "
                    "continuing with cached results only. Rerun later to resume."
                )
                return
            continue
        failures_in_row = 0
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for rid in batch:
            hit = found.get(rid) or {}
            cache[rid] = {"wikidata_id": hit.get("wikidata_id"), "website": hit.get("website"), "fetched_utc": stamp}
        stats.queried += len(batch)
        write_json(cache_path, cache, sort_keys=True)
        if number % 10 == 0 or number == total:
            print(f"  {number}/{total} batches done")
        if number < total:
            sleep(delay_s)


def apply_cache(institutions: list[Institution], cache: dict[str, Any], stats: EnrichStats) -> list[Institution]:
    out = []
    for inst in institutions:
        entry = cache.get(bare_ror_id(inst.ror_id)) or {}
        updates = {k: entry[k] for k in ("wikidata_id", "website") if getattr(inst, k) is None and entry.get(k)}
        try:
            enriched = Institution.model_validate({**inst.model_dump(), **updates})
        except ValidationError:  # cached website is not a valid URL
            updates.pop("website", None)
            enriched = Institution.model_validate({**inst.model_dump(), **updates})
        stats.wikidata_filled += "wikidata_id" in updates
        stats.website_filled += "website" in updates
        out.append(enriched if updates else inst)
    return out


def enrich(
    institutions: list[Institution],
    cache_path: Path = DEFAULT_CACHE,
    offline: bool = False,
    client: httpx.Client | None = None,
    delay_s: float = REQUEST_DELAY_S,
    contact: str | None = None,
    sleep: Any = time.sleep,
) -> tuple[list[Institution], EnrichStats]:
    stats = EnrichStats()
    cache = load_cache(cache_path)
    targets = list(dict.fromkeys(
        rid for rid in (bare_ror_id(i.ror_id) for i in institutions if needs_enrichment(i)) if _ROR_ID_RE.match(rid)
    ))
    missing = [t for t in targets if t not in cache]
    stats.candidates, stats.cache_hits = len(targets), len(targets) - len(missing)

    if missing and not offline:
        resolved_contact = resolve_contact(contact)
        if resolved_contact is None:
            stats.skipped_online = len(missing)
            print(
                f"No contact set, so Wikidata was not queried ({len(missing)} institutions left as they are).\n"
                f"Wikimedia requires a contact URL or email in the User-Agent. Set {CONTACT_ENV}, e.g.\n"
                f'  PowerShell:  $env:{CONTACT_ENV} = "https://github.com/<you>/<repo>"\n'
                f'  macOS/Linux: export {CONTACT_ENV}="you@example.org"\n'
                "or pass --contact. Continuing with cached results only."
            )
        else:
            http = client or httpx.Client(timeout=60.0, follow_redirects=True)
            try:
                agent = build_user_agent(resolved_contact)
                fetch_missing(missing, cache, cache_path, http, stats, agent, delay_s, sleep)
            finally:
                if client is None:
                    http.close()

    return apply_cache(institutions, cache, stats), stats


def run(
    institutions_path: Path = DEFAULT_INSTITUTIONS,
    cache_path: Path = DEFAULT_CACHE,
    output_path: Path | None = None,
    offline: bool = False,
    contact: str | None = None,
) -> EnrichStats:
    institutions = [Institution.model_validate(item) for item in read_json(institutions_path)]
    enriched, stats = enrich(institutions, cache_path=cache_path, offline=offline, contact=contact)
    target = output_path or institutions_path
    save_institutions(enriched, target)
    print(stats.report())
    print(f"Institutions with Wikidata ID: {sum(bool(i.wikidata_id) for i in enriched)}/{len(enriched)}")
    print(f"Institutions with website:     {sum(bool(i.website) for i in enriched)}/{len(enriched)}")
    print(f"Saved -> {target}")
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Enrich institutions via Wikidata P6782 lookups.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INSTITUTIONS)
    parser.add_argument("--output", type=Path, default=None, help="Defaults to overwriting --input.")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--offline", action="store_true", help="Use the cache only; no network.")
    parser.add_argument(
        "--contact", default=None, help=f"Contact URL or email for the Wikimedia User-Agent (overrides {CONTACT_ENV})."
    )
    args = parser.parse_args(argv)
    if not args.input.exists():
        print(f"Institutions file not found: {args.input}. Run `python -m src.etl.ror_ingest` first.")
        return 1
    if args.contact and resolve_contact(args.contact) is None:
        print(f"--contact must be a URL (https://...) or an email address, got {args.contact!r}.")
        return 1
    run(args.input, args.cache, args.output, args.offline, args.contact)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
