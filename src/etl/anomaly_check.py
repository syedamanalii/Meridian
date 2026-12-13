"""Step 5: flag programs with unusual tuition/GPA/IELTS using an Isolation Forest."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from sklearn.ensemble import IsolationForest

from src.config import DATA_PROCESSED
from src.schemas import Program
from src.utils import median_imputed, read_rows, write_json

PROGRAMS_JSON = DATA_PROCESSED / "programs_normalized.json"
FEATURES = ("tuition_annual_usd", "gpa_min_4_scale", "ielts_min")


def detect_anomalies(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [dict(r) for r in records]
    if len(out) < 2:
        return [r | {"is_anomaly": False, "anomaly_score": None} for r in out]
    x = median_imputed([[r.get(f) for f in FEATURES] for r in out], len(FEATURES))
    model = IsolationForest(contamination=0.05, random_state=42)
    labels = model.fit_predict(x)
    scores = -model.score_samples(x)  # higher = more unusual (roughly 0.3-0.8)
    for r, label, score in zip(out, labels, scores, strict=True):
        r["is_anomaly"] = bool(label == -1)
        r["anomaly_score"] = round(float(score), 4)
    return out


def run(path: Path = PROGRAMS_JSON) -> list[dict[str, Any]]:
    updated = detect_anomalies(read_rows(path))
    for r in updated:
        Program.model_validate(r)
    write_json(path, updated)
    flagged = sorted((r for r in updated if r["is_anomaly"]), key=lambda r: r["anomaly_score"] or 0.0, reverse=True)
    print(f"Programs checked: {len(updated)}")
    print(f"Anomalies:        {len(flagged)}")
    for r in flagged:
        values = ", ".join(f"{f}={r.get(f)}" for f in FEATURES)
        name = r.get("institution_name", r.get("institution_ror_id"))
        print(f"  [{r['anomaly_score']:.3f}] {r.get('title')} ({name}): {values}")
    print(f"Updated in place -> {path}")
    return updated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Isolation Forest anomaly check on programs.")
    parser.add_argument("--input", type=Path, default=PROGRAMS_JSON)
    args = parser.parse_args(argv)
    if not args.input.exists():
        print(f"Programs file not found: {args.input}. Run `python -m src.etl.normalize` first.")
        return 1
    run(args.input)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
