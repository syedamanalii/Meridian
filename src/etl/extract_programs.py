"""Step 3: crawl program pages and pull out tuition, IELTS, GPA and deadline (regex rules first, free LLM second)."""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

from src.config import COUNTRY_CURRENCY, DATA_PROCESSED, DATA_RAW, FREE_ONLY, FX_TO_USD
from src.etl.matching import InstitutionLookup
from src.schemas import Program
from src.utils import write_json

SEED_CSV = DATA_RAW / "seed_urls.csv"
PAGES_DIR = DATA_RAW / "pages"
INSTITUTIONS_JSON = DATA_PROCESSED / "institutions_tier1.json"
OUTPUT_JSON = DATA_PROCESSED / "programs_raw.json"

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
LLM_CONTEXT_CHARS = 12000
DOLLAR_CURRENCIES = {"USD", "CAD", "AUD", "SGD", "NZD"}
CORE_FIELDS = ("tuition_annual_usd", "ielts_min", "deadline_iso")
ALL_FIELDS = ("tuition_annual_usd", "ielts_min", "gpa_min_4_scale", "deadline_iso")

SAMPLE_SEEDS = [
    ("Technical University of Munich", "M.Sc. Informatics",
     "https://www.tum.de/en/studies/degree-programs/detail/informatics-master-of-science-msc"),
    ("Trinity College Dublin", "MSc Computer Science - Data Science",
     "https://www.tcd.ie/courses/postgraduate/courses/computer-science-data-science-msc/"),
    ("ETH Zurich", "MSc Computer Science",
     "https://ethz.ch/en/studies/master/degree-programmes/engineering-sciences/computer-science.html"),
    ("National University of Singapore", "Master of Computing (Computer Science)",
     "https://www.comp.nus.edu.sg/programmes/pg/mcomp-cs/"),
    ("University of Toronto", "Master of Science in Applied Computing", "https://mscac.utoronto.ca/"),
]


@dataclass(frozen=True)
class Seed:
    institution_name: str
    program_title: str
    url: str


def load_seeds(path: Path = SEED_CSV) -> list[Seed]:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["institution_name", "program_title", "url"])
            writer.writerows(SAMPLE_SEEDS)
        print(f"Created sample seed file with {len(SAMPLE_SEEDS)} rows -> {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        columns = ("institution_name", "program_title", "url")
        rows = [[(r.get(k) or "").strip() for k in columns] for r in csv.DictReader(fh)]
    return [Seed(*row) for row in rows if all(row)]


def page_cache_path(url: str, pages_dir: Path = PAGES_DIR) -> Path:
    return pages_dir / f"{hashlib.sha1(url.encode('utf-8')).hexdigest()[:16]}.md"


async def crawl_markdown(urls: list[str], pages_dir: Path = PAGES_DIR, refresh: bool = False) -> dict[str, str | None]:
    # pages are cached as Markdown on disk, so reruns work offline
    pages_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, str | None] = {}
    for url in urls:
        cached = page_cache_path(url, pages_dir)
        if cached.exists() and not refresh:
            out[url] = cached.read_text(encoding="utf-8")
    to_fetch = [u for u in urls if u not in out]
    if not to_fetch:
        return out
    try:
        from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
    except ImportError:
        print("crawl4ai is not installed; only cached pages will be used.")
        return out | dict.fromkeys(to_fetch)

    run_config = CrawlerRunConfig(cache_mode=CacheMode.ENABLED)
    try:
        async with AsyncWebCrawler(config=BrowserConfig(headless=True)) as crawler:
            for url in to_fetch:
                out[url] = None
                try:
                    result = await crawler.arun(url, config=run_config)
                except Exception as exc:  # noqa: BLE001 - one bad page must not stop the run
                    print(f"  crawl error {url}: {exc}")
                    continue
                markdown = str(result.markdown or "") if result.success else ""
                if not markdown.strip():
                    print(f"  crawl failed {url}: {result.error_message or 'empty page'}")
                    continue
                page_cache_path(url, pages_dir).write_text(markdown, encoding="utf-8")
                out[url] = markdown
    except Exception as exc:  # noqa: BLE001 - e.g. browser binaries missing
        print(f"Crawler unavailable ({exc}); run `crawl4ai-setup` to install browsers.")
        for url in to_fetch:
            out.setdefault(url, None)
    return out


# Rules-first extraction
_NUM = r"\d{1,3}(?:[,.\s  ']\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
_CUR = r"US\$|USD|NZ\$|NZD|CA\$|C\$|CAD|AU\$|A\$|AUD|S\$|SG\$|SGD|₩|KRW|\$|€|EUR|£|GBP|¥|JPY|円|yen|CHF|Fr\.|SFr\."
_MONEY_RE = re.compile(
    rf"(?P<cur1>{_CUR})\s?(?P<amt1>{_NUM})(?!\d)|(?<![\w.])(?P<amt2>{_NUM})\s?(?P<cur2>{_CUR})(?![A-Za-z])", re.I
)
_CUR_MAP = {
    "us$": "USD", "usd": "USD", "nz$": "NZD", "nzd": "NZD", "₩": "KRW", "krw": "KRW",
    "ca$": "CAD", "c$": "CAD", "cad": "CAD", "au$": "AUD", "a$": "AUD", "aud": "AUD",
    "s$": "SGD", "sg$": "SGD", "sgd": "SGD", "€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP",
    "¥": "JPY", "jpy": "JPY", "円": "JPY", "yen": "JPY", "chf": "CHF", "fr.": "CHF", "sfr.": "CHF",
}
_TUITION_KW = re.compile(r"tuition|fee|studiengebühr|cost of (?:study|programme|program)", re.I)
_FREE_KW = re.compile(
    r"no tuition fees?|tuition[- ]free|free of tuition|no tuition is charged|do(?:es)? not charge tuition", re.I
)
_SEMESTER_KW = re.compile(r"per semester|/\s?semester|each semester|a semester", re.I)
_YEAR_KW = re.compile(r"per (?:academic )?year|per annum|annual|/\s?year|p\.a\.|a year|yearly", re.I)
_TOTAL_KW = re.compile(r"total|entire program|whole program|full program|programme fee", re.I)
_INTL_KW = re.compile(r"international|non[- ]eu|overseas|third[- ]country|non[- ]eea|foreign", re.I)
_DOMESTIC_KW = re.compile(r"\b(?:home|domestic|eu/eea|eu students|citizens?|permanent residents?)\b", re.I)
_IELTS_RE = re.compile(r"IELTS[^\n]{0,120}", re.I)
_BAND_RE = re.compile(r"(?<![\d.])([4-9](?:\.[05])?)(?![\d.]*\d)")
_GPA_RE = re.compile(
    r"\b(?:C?GPA|grade point average)\b[^\n\d]{0,40}?(?P<val>\d(?:\.\d{1,2})?)"
    r"(?:\s*(?:/|out of|on a)\s*(?P<scale>\d{1,2}(?:\.\d{1,2})?))?",
    re.I,
)
_MONTHS = {
    name: i
    for i, names in enumerate(
        ["january jan", "february feb", "march mar", "april apr", "may", "june jun", "july jul", "august aug",
         "september sep sept", "october oct", "november nov", "december dec"],
        start=1,
    )
    for name in names.split()
}
_MONTH_ALT = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DEADLINE_KW = re.compile(
    r"deadline|apply by|closing date|application period|applications? (?:close|open|due)|"
    r"application window|bewerbungsfrist|submit (?:your )?application",
    re.I,
)
_DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "ymd"),
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_ALT})\.?,?\s+(\d{{4}})\b", re.I), "dMy"),
    (re.compile(rf"\b({_MONTH_ALT})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I), "Mdy"),
    (re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b"), "dmy"),
]


def parse_amount(text: str) -> float | None:
    # handles "1,234.56", "1.234,56", "12 000" and "1'000"
    s = re.sub(r"[\s  ']", "", text)
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        parts = s.split(sep)
        s = s.replace(sep, "" if len(parts) > 2 or len(parts[1]) == 3 else ".")
    try:
        return float(s)
    except ValueError:
        return None


def to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    return parse_amount(text) if text else None


def _segments(markdown: str) -> list[str]:
    segs = []
    for line in markdown.splitlines():
        if line := line.strip(" |\t#>*-"):
            segs.extend(p.strip() for p in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line) if p.strip())
    return segs


def extract_tuition(markdown: str, default_dollar: str = "USD") -> tuple[float | None, str | None]:
    segs = _segments(markdown)
    hits = []
    for i, seg in enumerate(segs):
        if not _TUITION_KW.search(" ".join(segs[max(0, i - 3) : i + 1])):
            continue
        for m in _MONEY_RE.finditer(seg):
            raw_cur = (m.group("cur1") or m.group("cur2") or "").lower()
            currency = default_dollar if raw_cur == "$" else _CUR_MAP.get(raw_cur)
            amount = parse_amount(m.group("amt1") or m.group("amt2") or "")
            if currency is None or amount is None or amount <= 0:
                continue
            window = seg[max(0, m.start() - 60) : m.end() + 60]
            if _SEMESTER_KW.search(window):
                period, factor = 1, 2.0
            elif _TOTAL_KW.search(window) and not _YEAR_KW.search(window):
                period, factor = 0, 1.0
            else:
                period, factor = 2, 1.0
            annual_usd = round(amount * factor * FX_TO_USD[currency], 2)
            if 100 <= annual_usd <= 150_000:
                # prefer international fees, then yearly fees, then the highest amount
                audience = 2 if _INTL_KW.search(window) else 0 if _DOMESTIC_KW.search(window) else 1
                hits.append(((audience, period, annual_usd), seg[:300]))
    if hits:
        (_, _, usd), text = max(hits, key=lambda h: h[0])
        return usd, text
    free = next((s for s in segs if _FREE_KW.search(s)), None)
    return (0.0, free[:300]) if free else (None, None)


def extract_ielts(markdown: str) -> float | None:
    bands = []
    for m in _IELTS_RE.finditer(markdown):
        window = re.split(r"TOEFL|PTE|Duolingo|Cambridge", m.group(0), maxsplit=1, flags=re.I)[0]
        bands.extend(float(b) for b in _BAND_RE.findall(window))
    return max((b for b in bands if 4.0 <= b <= 9.0), default=None)


def extract_gpa(markdown: str) -> float | None:
    values = []
    for m in _GPA_RE.finditer(markdown):
        val = float(m.group("val"))
        scale = float(m.group("scale")) if m.group("scale") else (4.0 if val <= 4.0 else 10.0)
        if 0 < scale and val <= scale:
            values.append(round(val / scale * 4.0, 2))
    return min(values, default=None)


def _to_date(groups: tuple[str, ...], kind: str) -> date | None:
    a, b, c = groups
    try:
        if kind == "ymd":
            return date(int(a), int(b), int(c))
        if kind == "dMy":
            return date(int(c), _MONTHS[b.lower()], int(a))
        if kind == "Mdy":
            return date(int(c), _MONTHS[a.lower()], int(b))
        return date(int(c), int(b), int(a))
    except (ValueError, KeyError):
        return None


def extract_deadline(markdown: str, today: date | None = None) -> str | None:
    # earliest upcoming date near a deadline keyword, else the latest past one
    today = today or datetime.now(timezone.utc).date()
    segs = _segments(markdown)
    found = []
    for i, seg in enumerate(segs):
        if not _DEADLINE_KW.search(" ".join(segs[max(0, i - 1) : i + 1])):
            continue
        for pattern, kind in _DATE_PATTERNS:
            for m in pattern.finditer(seg):
                d = _to_date(m.groups(), kind)
                if d and 2000 <= d.year <= today.year + 3:
                    found.append(d)
    if not found:
        return None
    return min((d for d in found if d >= today), default=max(found)).isoformat()


@dataclass
class Extracted:
    tuition_annual_usd: float | None = None
    original_tuition_text: str | None = None
    ielts_min: float | None = None
    gpa_min_4_scale: float | None = None
    deadline_iso: str | None = None
    llm_fields: set[str] = field(default_factory=set)
    rule_fields: set[str] = field(default_factory=set)

    def missing_core(self) -> list[str]:
        return [f for f in CORE_FIELDS if getattr(self, f) is None]

    @property
    def method(self) -> str:
        if self.llm_fields:
            return "hybrid" if self.rule_fields else "llm"
        return "rules"


def extract_rules(markdown: str, default_dollar: str = "USD", today: date | None = None) -> Extracted:
    ex = Extracted()
    ex.tuition_annual_usd, ex.original_tuition_text = extract_tuition(markdown, default_dollar)
    ex.ielts_min = extract_ielts(markdown)
    ex.gpa_min_4_scale = extract_gpa(markdown)
    ex.deadline_iso = extract_deadline(markdown, today)
    ex.rule_fields = {f for f in ALL_FIELDS if getattr(ex, f) is not None}
    return ex


# LLM fallback: local Ollama, then Gemini's free tier; never a paid service
LLM_PROMPT = """You extract admission facts from a university program web page.
Return ONLY a JSON object with exactly these keys (use null when the page does not state it):
{{
  "tuition_amount": number,          // tuition fee for international students, as written
  "tuition_currency": string,        // ISO 4217 code, e.g. EUR, GBP, USD, JPY, SGD, CAD, AUD, CHF
  "tuition_period": string,          // "year", "semester" or "total"
  "tuition_text": string,            // the sentence stating the fee, verbatim
  "ielts_min": number,               // minimum overall IELTS band
  "gpa_min_4_scale": number,         // minimum GPA converted to a 4.0 scale
  "deadline_iso": string             // next application deadline as YYYY-MM-DD
}}
Program: {title}
Page content:
---
{content}
---"""
_FOCUS_KW = re.compile(r"tuition|fee|ielts|english|gpa|grade|deadline|apply|application", re.I)


def focus_content(markdown: str, limit: int = LLM_CONTEXT_CHARS) -> str:
    # keep only lines near useful keywords so the prompt fits the context window
    if len(markdown) <= limit:
        return markdown
    lines = markdown.splitlines()
    hits = [i for i, line in enumerate(lines) if _FOCUS_KW.search(line)]
    keep = sorted({j for i in hits for j in range(max(0, i - 2), min(len(lines), i + 3))})
    return ("\n".join(lines[i] for i in keep) if keep else markdown)[:limit]


class LLMClient:
    def __init__(self, http: httpx.Client | None = None, enabled: bool = True) -> None:
        self.http = http or httpx.Client(timeout=120.0)
        self.gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
        self.provider = self._detect() if enabled else None
        if self.provider:
            print(f"LLM fallback: {self.provider}")
        elif enabled:
            level = "info" if FREE_ONLY else "warning"
            print(f"LLM fallback [{level}]: no free LLM reachable; using rules-only extraction.")

    @property
    def available(self) -> bool:
        return self.provider is not None

    def _detect(self) -> str | None:
        try:
            if self.http.get(OLLAMA_URL.rsplit("/api/", 1)[0] + "/api/tags", timeout=3.0).status_code == 200:
                return "ollama"
        except httpx.HTTPError:
            pass
        return "gemini" if self.gemini_key else None

    def _ask(self, prompt: str) -> str:
        if self.provider == "ollama":
            options = {"temperature": 0}
            body = {"model": OLLAMA_MODEL, "prompt": prompt, "format": "json", "stream": False, "options": options}
            resp = self.http.post(OLLAMA_URL, json=body)
            resp.raise_for_status()
            return resp.json().get("response", "")
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
        }
        headers = {"x-goog-api-key": self.gemini_key}
        resp = self.http.post(GEMINI_URL.format(model=GEMINI_MODEL), headers=headers, json=body)
        resp.raise_for_status()
        return "".join(p.get("text", "") for p in resp.json()["candidates"][0]["content"]["parts"])

    def extract(self, title: str, markdown: str) -> dict[str, Any] | None:
        if not self.available:
            return None
        try:
            data = json.loads(self._ask(LLM_PROMPT.format(title=title, content=focus_content(markdown))))
        except (httpx.HTTPError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            print(f"  LLM call failed ({self.provider}): {exc}")
            return None
        return data if isinstance(data, dict) else None

    def close(self) -> None:
        self.http.close()


def merge_llm(ex: Extracted, data: dict[str, Any]) -> Extracted:
    # the LLM only fills fields the rules left empty, and only with sane values
    if ex.tuition_annual_usd is None:
        amount = to_float(data.get("tuition_amount"))
        currency = str(data.get("tuition_currency") or "").strip().upper()
        period = data.get("tuition_period")
        if amount is not None and amount >= 0 and currency in FX_TO_USD:
            usd = round(amount * (2.0 if str(period or "").lower() == "semester" else 1.0) * FX_TO_USD[currency], 2)
            if usd <= 150_000:
                text = data.get("tuition_text")
                ex.tuition_annual_usd = usd
                ex.original_tuition_text = str(text)[:300] if text else f"{amount:g} {currency} per {period or 'year'}"
                ex.llm_fields.add("tuition_annual_usd")
    ielts, gpa = to_float(data.get("ielts_min")), to_float(data.get("gpa_min_4_scale"))
    if ex.ielts_min is None and ielts is not None and 4.0 <= ielts <= 9.0:
        ex.ielts_min = ielts
        ex.llm_fields.add("ielts_min")
    if ex.gpa_min_4_scale is None and gpa is not None and 0.0 < gpa <= 4.0:
        ex.gpa_min_4_scale = gpa
        ex.llm_fields.add("gpa_min_4_scale")
    if ex.deadline_iso is None and isinstance(data.get("deadline_iso"), str):
        try:
            ex.deadline_iso = date.fromisoformat(data["deadline_iso"].strip()).isoformat()
            ex.llm_fields.add("deadline_iso")
        except ValueError:
            pass
    return ex


_DEGREE_PATTERNS = [
    (re.compile(r"\b(?:ph\.?\s?d|doctor(?:ate|al)?|dphil)\b", re.I), "phd"),
    (re.compile(r"\b(?:m\.?\s?sc|m\.?\s?a|m\.?\s?eng|mba|mcomp|mphil|m\.?\s?res|llm|master)", re.I), "master"),
    (re.compile(r"\b(?:b\.?\s?sc|b\.?\s?a|b\.?\s?eng|bachelor|undergraduate)", re.I), "bachelor"),
    (re.compile(r"\b(?:pg\s?dip|postgraduate diploma|graduate certificate)", re.I), "postgraduate_diploma"),
]


def infer_degree_level(title: str) -> str:
    return next((level for pattern, level in _DEGREE_PATTERNS if pattern.search(title)), "unknown")


def make_program_id(url: str, title: str) -> str:
    return hashlib.sha1(f"{url}|{title}".encode("utf-8")).hexdigest()[:12]


def dollar_currency(country: str | None) -> str:
    # a bare "$" means the local dollar in dollar countries, otherwise USD
    currency = COUNTRY_CURRENCY.get(country or "", "USD")
    return currency if currency in DOLLAR_CURRENCIES else "USD"


@dataclass
class RunStats:
    seeds: int = 0
    pages_available: int = 0
    pages_missing: int = 0
    llm_calls: int = 0
    by_method: dict[str, int] = field(default_factory=dict)
    invalid: int = 0
    unresolved_institutions: int = 0

    def report(self) -> str:
        methods = ", ".join(f"{k}={v}" for k, v in sorted(self.by_method.items())) or "none"
        return "\n".join([
            f"Seeds:                    {self.seeds}",
            f"Pages available:          {self.pages_available}",
            f"Pages unavailable:        {self.pages_missing}",
            f"LLM calls:                {self.llm_calls}",
            f"Records by method:        {methods}",
            f"Invalid records:          {self.invalid}",
            f"Unresolved institutions:  {self.unresolved_institutions}",
        ])


def build_record(
    seed: Seed,
    markdown: str,
    lookup: InstitutionLookup,
    llm: LLMClient | None,
    stats: RunStats,
    today: date | None = None,
) -> dict[str, Any] | None:
    ror_id, _ = lookup.resolve(seed.institution_name)
    country = lookup.ror_country.get(ror_id or "")
    if ror_id is None:
        stats.unresolved_institutions += 1
        ror_id = "unresolved:" + re.sub(r"[^a-z0-9]+", "-", seed.institution_name.lower()).strip("-")

    ex = extract_rules(markdown, dollar_currency(country), today)
    if ex.missing_core() and llm is not None and llm.available:
        stats.llm_calls += 1
        if data := llm.extract(seed.program_title, markdown):
            merge_llm(ex, data)
    try:
        program = Program(
            program_id=make_program_id(seed.url, seed.program_title),
            institution_ror_id=ror_id,
            title=seed.program_title,
            degree_level=infer_degree_level(seed.program_title),
            tuition_annual_usd=ex.tuition_annual_usd,
            original_tuition_text=ex.original_tuition_text,
            ielts_min=ex.ielts_min,
            gpa_min_4_scale=ex.gpa_min_4_scale,
            deadline_iso=ex.deadline_iso,
            source_url=seed.url,
            last_verified_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            extraction_method=ex.method,
        )
    except ValidationError as exc:
        stats.invalid += 1
        print(f"  invalid record for {seed.url}: {exc.errors()[0]['msg']}")
        return None
    stats.by_method[ex.method] = stats.by_method.get(ex.method, 0) + 1
    return program.model_dump() | {
        "institution_name": seed.institution_name,
        "country_code": country,
        "page_cache": page_cache_path(seed.url).name,
    }


async def run_async(
    seeds_path: Path = SEED_CSV,
    output_path: Path = OUTPUT_JSON,
    pages_dir: Path = PAGES_DIR,
    institutions_path: Path = INSTITUTIONS_JSON,
    use_llm: bool = True,
    refresh: bool = False,
    llm: LLMClient | None = None,
) -> tuple[list[dict[str, Any]], RunStats]:
    seeds = load_seeds(seeds_path)
    stats = RunStats(seeds=len(seeds))
    lookup = InstitutionLookup.load(institutions_path)
    pages = await crawl_markdown([s.url for s in seeds], pages_dir, refresh)
    client = llm or LLMClient(enabled=use_llm)
    records = []
    try:
        for seed in seeds:
            markdown = pages.get(seed.url)
            if not markdown:
                stats.pages_missing += 1
                continue
            stats.pages_available += 1
            if record := build_record(seed, markdown, lookup, client if use_llm else None, stats):
                records.append(record)
    finally:
        if llm is None:
            client.close()
    write_json(output_path, records)
    print(stats.report())
    print(f"Saved {len(records)} program records -> {output_path}")
    return records, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crawl program pages and extract admission facts.")
    parser.add_argument("--seeds", type=Path, default=SEED_CSV)
    parser.add_argument("--output", type=Path, default=OUTPUT_JSON)
    parser.add_argument("--pages-dir", type=Path, default=PAGES_DIR)
    parser.add_argument("--institutions", type=Path, default=INSTITUTIONS_JSON)
    parser.add_argument("--no-llm", action="store_true", help="Rules-only extraction.")
    parser.add_argument("--refresh", action="store_true", help="Ignore cached page Markdown.")
    args = parser.parse_args(argv)
    asyncio.run(run_async(args.seeds, args.output, args.pages_dir, args.institutions, not args.no_llm, args.refresh))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
