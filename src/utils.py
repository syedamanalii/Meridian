"""Small helpers shared by the pipeline and the app: JSON files and median imputation."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import numpy as np


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def read_rows(path: Path) -> list[dict[str, Any]]:
    data = read_json(path, [])
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def write_json(path: Path, data: Any, sort_keys: bool = False) -> None:
    # write to a temp file first so a crash never leaves a half-written file
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.{uuid.uuid4().hex[:6]}.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=sort_keys)
    tmp.replace(path)


def median_imputed(rows: list[list[float | None]], width: int) -> np.ndarray:
    matrix = np.array([[np.nan if v is None else float(v) for v in row] for row in rows], dtype=float)
    matrix = matrix.reshape(len(rows), width)
    for col in matrix.T:
        missing = np.isnan(col)
        if missing.all():
            col[:] = 0.0
        elif missing.any():
            col[missing] = float(np.nanmedian(col))
    return matrix
