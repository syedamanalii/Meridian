"""Match free-text university names to ROR IDs: exact cleaned name first, then RapidFuzz."""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from rapidfuzz import fuzz, process

from src.utils import read_json

SCORE_CUTOFF = 88
MIN_FUZZY_KEY_LEN = 5  # short keys (acronyms) only match exactly
STOP_WORDS = frozenset(
    "the of at de for et fur des in as a and und di del della du la le van der voor y e".split()
)
_TRANSLIT = str.maketrans({"ß": "ss", "æ": "ae", "ø": "o", "œ": "oe", "ł": "l", "đ": "d", "&": " and "})
_REWRITES = [
    (r"\buniv\b\.?", "university"),
    (r"\buniversi\w*", "university"),
    (r"\bhochschule\b", "university applied sciences"),
    (r"\binstitu\w*", "institute"),
    (r"\bcentre\b", "center"),
    (r"\bsaint\b|\bste?\b\.?", "st"),
    (r"\btech\b\.?", "technology"),
    (r"[/\-,;:.']", " "),
    (r"[^a-z0-9\s]", ""),
]


def clean_name(text: str) -> str:
    s = html.unescape(text).lower().translate(_TRANSLIT)
    s = re.sub(r"\([^()]*\)", " ", s)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    for pattern, repl in _REWRITES:
        s = re.sub(pattern, repl, s)
    return " ".join(w for w in s.split() if w not in STOP_WORDS)


@dataclass
class InstitutionLookup:
    key_to_rors: dict[str, list[str]] = field(default_factory=dict)
    ror_country: dict[str, str] = field(default_factory=dict)
    ror_name: dict[str, str] = field(default_factory=dict)
    fuzzy_keys: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> InstitutionLookup:
        lookup = cls()
        for inst in read_json(path, []):
            ror = inst["ror_id"]
            lookup.ror_country[ror] = inst["country_code"]
            lookup.ror_name[ror] = inst["name"]
            for label in [inst["name"], *inst.get("aliases", [])]:
                if key := clean_name(label):
                    rors = lookup.key_to_rors.setdefault(key, [])
                    if ror not in rors:
                        rors.append(ror)
        lookup.fuzzy_keys = [k for k in lookup.key_to_rors if len(k) >= MIN_FUZZY_KEY_LEN]
        return lookup

    def _pick(self, rors: list[str], country: str | None) -> str | None:
        # several universities can share a name; the country breaks the tie
        if len(rors) == 1:
            return rors[0]
        in_country = [r for r in rors if country and self.ror_country.get(r) == country]
        return in_country[0] if len(in_country) == 1 else None

    def resolve(self, name: str, country: str | None = None) -> tuple[str | None, float]:
        key = clean_name(name)
        if not key:
            return None, 0.0
        if key in self.key_to_rors and (ror := self._pick(self.key_to_rors[key], country)):
            return ror, 100.0
        match = process.extractOne(key, self.fuzzy_keys, scorer=fuzz.WRatio, score_cutoff=SCORE_CUTOFF)
        if match is None:
            return None, 0.0
        return self._pick(self.key_to_rors[match[0]], country), float(match[1])
