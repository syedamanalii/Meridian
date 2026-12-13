"""TF-IDF text similarity plus scaled numbers: "similar programs" and how well a program fits a field."""

from __future__ import annotations

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity, euclidean_distances
from sklearn.preprocessing import StandardScaler

from src.schemas import Program
from src.utils import median_imputed

NUMERIC_FEATURES = ("tuition_annual_usd", "gpa_min_4_scale", "ielts_min")
TEXT_WEIGHT = 0.7  # the remaining 0.3 goes to the numeric features


class ProgramMatcher:
    def __init__(self, programs: list[Program]) -> None:
        self.programs = list(programs)
        self.ids = [p.program_id for p in self.programs]
        self.index = {pid: i for i, pid in enumerate(self.ids)}
        self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        docs = [f"{p.title} {p.description or ''}".strip() for p in self.programs]
        try:
            self.tfidf = self.vectorizer.fit_transform(docs)
            self.has_vocab = True
        except ValueError:  # empty corpus or only stop words
            self.tfidf = csr_matrix((len(docs), 0))
            self.has_vocab = False
        rows = [[getattr(p, f) for f in NUMERIC_FEATURES] for p in self.programs]
        numeric = median_imputed(rows, len(NUMERIC_FEATURES))
        self.numeric = StandardScaler().fit_transform(numeric) if self.programs else numeric

    def domain_similarity(self, target_field: str) -> dict[str, float]:
        if not self.has_vocab or not target_field.strip():
            return dict.fromkeys(self.ids, 0.0)
        sims = cosine_similarity(self.vectorizer.transform([target_field]), self.tfidf).ravel()
        return {pid: float(np.clip(s, 0.0, 1.0)) for pid, s in zip(self.ids, sims, strict=True)}

    def similar(self, program_id: str, top_k: int = 3) -> list[str]:
        if program_id not in self.index:
            raise KeyError(f"Unknown program_id: {program_id!r}")
        if top_k <= 0 or len(self.programs) < 2:
            return []
        i = self.index[program_id]
        text_sim = cosine_similarity(self.tfidf[i], self.tfidf).ravel() if self.has_vocab else np.zeros(len(self.ids))
        numeric_sim = 1.0 / (1.0 + euclidean_distances(self.numeric[i : i + 1], self.numeric).ravel())
        combined = TEXT_WEIGHT * text_sim + (1.0 - TEXT_WEIGHT) * numeric_sim
        order = sorted((j for j in range(len(self.ids)) if j != i), key=lambda j: (-combined[j], self.ids[j]))
        return [self.ids[j] for j in order[:top_k]]


def score_domain_similarity(target_field: str, programs: list[Program]) -> dict[str, float]:
    return ProgramMatcher(programs).domain_similarity(target_field)


def get_similar_programs(program_id: str, programs: list[Program], top_k: int = 3) -> list[str]:
    return ProgramMatcher(programs).similar(program_id, top_k)
