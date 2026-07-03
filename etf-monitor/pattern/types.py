"""Internal types for pattern search pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

import numpy as np
import pandas as pd

Transform = Literal["returns", "price"]
InputSeries = Literal["Close"]


@dataclass(frozen=True)
class QueryWindow:
    start_date: date
    end_date: date
    trading_days: int


@dataclass
class TransformResult:
    query_vec: np.ndarray
    history_vec: np.ndarray
    effective_m: int
    query: QueryWindow
    history_price_dates: pd.DatetimeIndex
    transform: Transform
    input_series: InputSeries


@dataclass
class MatchInternal:
    rank: int
    start_date: date
    end_date: date
    distance: float
    profile_index: int
    better_than_pct: float


@dataclass
class SearchDiagnostics:
    skipped_windows: int = 0
    candidate_count: int = 0
    valid_candidate_count: int = 0


@dataclass
class DistanceStats:
    min: float
    median: float
    max: float
    p10: float
    p25: float
    candidate_count: int
    valid_candidate_count: int
    skipped_windows: int
    rank1_percentile: float | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "min": self.min,
            "median": self.median,
            "max": self.max,
            "p10": self.p10,
            "p25": self.p25,
            "candidateCount": self.candidate_count,
            "validCandidateCount": self.valid_candidate_count,
            "skippedWindows": self.skipped_windows,
        }
        if self.rank1_percentile is not None:
            out["rank1Percentile"] = self.rank1_percentile
        return out


@dataclass
class SearchConfig:
    symbol: str
    query_start: date
    query_end: date
    input_series: InputSeries = "Close"
    transform: Transform = "returns"
    history_years: int = 5
    top_k: int = 3
    name: str | None = None
    dimension_weights: dict[str, float] | None = None  # future MMASS; None = equal
