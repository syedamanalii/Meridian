"""Pydantic v2 models that every institution, program and student profile must pass."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_URL_RE = re.compile(r"^https?://[^\s/$.?#][^\s]*$", re.IGNORECASE)


def _clamp(value: float | None, low: float, high: float) -> float | None:
    return None if value is None else max(low, min(high, float(value)))


def _url(value: str) -> str:
    if not _URL_RE.match(value.strip()):
        raise ValueError(f"URL must start with http:// or https:// and contain a host: {value!r}")
    return value.strip()


def _iso2(value: str) -> str:
    code = value.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", code):
        raise ValueError(f"Country code must be ISO 3166-1 alpha-2: {value!r}")
    return code


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(v.strip() for v in values if v.strip()))


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, validate_assignment=True)


class Institution(_Base):
    ror_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)
    country_code: str
    city: str | None = None
    website: str | None = None
    wikidata_id: str | None = None
    types: list[str] = Field(default_factory=list)

    _check_country = field_validator("country_code")(_iso2)
    _dedupe = field_validator("aliases", "types")(_unique)

    @field_validator("website")
    @classmethod
    def _check_website(cls, v: str | None) -> str | None:
        return _url(v) if v and v.strip() else None


class Program(_Base):
    program_id: str = Field(min_length=1)
    institution_ror_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    degree_level: str = Field(min_length=1)
    description: str | None = None
    tuition_annual_usd: float | None = Field(default=None, ge=0)
    original_tuition_text: str | None = None
    ielts_min: float | None = None
    gpa_min_4_scale: float | None = None
    gre_required: bool | None = None
    deadline_iso: str | None = None
    source_url: str
    last_verified_utc: str
    extraction_method: Literal["rules", "llm", "hybrid", "manual"]
    is_anomaly: bool = False
    anomaly_score: float | None = None

    _clamp_ielts = field_validator("ielts_min")(lambda v: _clamp(v, 0.0, 9.0))
    _clamp_gpa = field_validator("gpa_min_4_scale")(lambda v: _clamp(v, 0.0, 4.0))
    _check_url = field_validator("source_url")(_url)

    @field_validator("deadline_iso")
    @classmethod
    def _check_deadline(cls, v: str | None) -> str | None:
        if not v or not v.strip():
            return None
        try:
            return date.fromisoformat(v.strip()).isoformat()
        except ValueError as exc:
            raise ValueError(f"deadline_iso must be YYYY-MM-DD: {v!r}") from exc

    @field_validator("last_verified_utc")
    @classmethod
    def _check_verified(cls, v: str) -> str:
        try:
            datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"last_verified_utc must be an ISO 8601 timestamp: {v!r}") from exc
        return v.strip()


class StudentProfile(_Base):
    gpa_10_scale: float
    ielts_score: float
    budget_annual_usd: float = Field(ge=0)
    preferred_countries: list[str] = Field(default_factory=list)
    target_field: str = Field(min_length=1)
    has_gre: bool

    _clamp_gpa = field_validator("gpa_10_scale")(lambda v: _clamp(v, 0.0, 10.0))
    _clamp_ielts = field_validator("ielts_score")(lambda v: _clamp(v, 0.0, 9.0))
    _check_countries = field_validator("preferred_countries")(lambda v: list(dict.fromkeys(map(_iso2, v))))

    @property
    def gpa_4_scale(self) -> float:
        return round(self.gpa_10_scale * 0.4, 2)
