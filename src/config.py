"""Shared settings: target countries, currencies, static FX rates and data paths."""

from __future__ import annotations

from pathlib import Path

FREE_ONLY = True  # never call paid services; LLM extraction falls back to rules-only

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DATA_RAW = DATA_DIR / "raw"
DATA_PROCESSED = DATA_DIR / "processed"

COUNTRY_NAMES = {
    "DE": "Germany", "IE": "Ireland", "NL": "Netherlands", "AT": "Austria", "PL": "Poland",
    "IT": "Italy", "FR": "France", "HU": "Hungary", "SE": "Sweden", "CH": "Switzerland",
    "SG": "Singapore", "AE": "United Arab Emirates", "SA": "Saudi Arabia", "JP": "Japan",
    "GB": "United Kingdom", "CA": "Canada", "AU": "Australia", "US": "United States",
    "NZ": "New Zealand", "KR": "South Korea",
}
TARGET_COUNTRIES = tuple(COUNTRY_NAMES)
TARGET_COUNTRY_SET = frozenset(TARGET_COUNTRIES)

COUNTRY_CURRENCY = {
    "DE": "EUR", "IE": "EUR", "NL": "EUR", "AT": "EUR", "PL": "PLN", "IT": "EUR", "FR": "EUR",
    "HU": "HUF", "SE": "SEK", "CH": "CHF", "SG": "SGD", "AE": "AED", "SA": "SAR", "JP": "JPY",
    "GB": "GBP", "CA": "CAD", "AU": "AUD", "US": "USD", "NZ": "NZD", "KR": "KRW",
}

# 1 unit of currency -> USD (approximate, update by hand)
FX_TO_USD = {
    "USD": 1.0, "EUR": 1.08, "GBP": 1.27, "CHF": 1.13, "PLN": 0.25, "HUF": 0.0027, "SEK": 0.095,
    "SGD": 0.74, "AED": 0.2723, "SAR": 0.2667, "JPY": 0.0066, "CAD": 0.73, "AUD": 0.66,
    "NZD": 0.60, "KRW": 0.00072,
}


def to_usd(amount: float, currency: str) -> float:
    code = currency.strip().upper()
    if code not in FX_TO_USD:
        raise KeyError(f"Unsupported currency: {currency!r}")
    return round(amount * FX_TO_USD[code], 2)
