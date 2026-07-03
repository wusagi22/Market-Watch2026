"""STUMPY MASS search with exclusion zone and deterministic top-k."""

from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd
import stumpy

from pattern.config import VARIANCE_EPSILON
from pattern.types import MatchInternal, SearchDiagnostics, TransformResult
from pattern.validate import window_std


def _to_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return pd.Timestamp(value).date()


def _better_than_pct(distance: float, valid_distances: np.ndarray) -> float:
    if valid_distances.size == 0:
        return 0.0
    return float(100.0 * np.mean(valid_distances > distance))


def _profile_index_to_dates(
    index: int,
    price_dates: np.ndarray,
    query_trading_days: int,
) -> tuple[date, date]:
    """Map distance-profile index to inclusive price calendar dates."""
    start = _to_date(price_dates[index])
    end_idx = index + query_trading_days - 1
    if end_idx >= len(price_dates):
        end_idx = len(price_dates) - 1
    end = _to_date(price_dates[end_idx])
    return start, end


def compute_distance_profile(
    result: TransformResult,
) -> tuple[np.ndarray, SearchDiagnostics]:
    """Run stumpy.mass and mask invalid candidate windows."""
    m = result.effective_m
    history = result.history_vec
    query = result.query_vec

    distances = np.asarray(stumpy.mass(query, history), dtype=np.float64)
    profile_len = distances.size
    diagnostics = SearchDiagnostics(candidate_count=profile_len)

    valid_mask = np.isfinite(distances)
    skipped = int((~valid_mask).sum())

    for i in range(profile_len):
        if not valid_mask[i]:
            continue
        if window_std(history, i, m) < VARIANCE_EPSILON:
            valid_mask[i] = False
            skipped += 1

    masked = distances.copy()
    masked[~valid_mask] = np.inf

    diagnostics.skipped_windows = skipped
    diagnostics.valid_candidate_count = int(valid_mask.sum())
    return masked, diagnostics


def pick_top_k_matches(
    distances: np.ndarray,
    result: TransformResult,
    top_k: int,
) -> list[MatchInternal]:
    """Select top-k non-overlapping matches; deterministic tie-breaking."""
    m = result.effective_m
    exclusion_zone = m
    query_days = result.query.trading_days
    price_dates = result.history_price_dates.values

    candidates: list[tuple[float, date, int]] = []
    for i, dist in enumerate(distances):
        if not np.isfinite(dist):
            continue
        start, _ = _profile_index_to_dates(i, price_dates, query_days)
        candidates.append((float(dist), start, i))

    candidates.sort(key=lambda x: (x[0], x[1]))

    valid_distances = np.array([c[0] for c in candidates], dtype=np.float64)

    excluded: set[int] = set()
    matches: list[MatchInternal] = []
    rank = 0

    for dist, _, idx in candidates:
        if idx in excluded:
            continue
        rank += 1
        start, end = _profile_index_to_dates(idx, price_dates, query_days)
        matches.append(
            MatchInternal(
                rank=rank,
                start_date=start,
                end_date=end,
                distance=dist,
                profile_index=idx,
                better_than_pct=_better_than_pct(dist, valid_distances),
            )
        )
        for j in range(idx - exclusion_zone, idx + exclusion_zone + 1):
            excluded.add(j)
        if len(matches) >= top_k:
            break

    return matches
