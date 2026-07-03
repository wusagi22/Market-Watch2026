"""Shared fixtures for pattern search tests."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from pattern.types import QueryWindow, TransformResult


def make_ohlcv_df(start: str, n: int, close: np.ndarray | None = None) -> pd.DataFrame:
    idx = pd.bdate_range(start, periods=n)
    if close is None:
        rng = np.random.default_rng(42)
        close = 100 + np.cumsum(rng.normal(0, 1, n))
    n = len(idx)
    return pd.DataFrame(
        {
            "Open": close * 0.99,
            "High": close * 1.01,
            "Low": close * 0.98,
            "Close": close,
            "Volume": np.full(n, 1_000_000.0),
        },
        index=idx,
    )


def make_transform_result(
    history_prices: np.ndarray,
    query_prices: np.ndarray,
    *,
    transform: str = "returns",
    history_start: str = "2020-01-01",
    query_start_idx: int = 200,
    query_len: int = 7,
) -> TransformResult:
    """Build TransformResult from concatenated price arrays."""
    combined = np.concatenate([history_prices, query_prices])
    df = make_ohlcv_df(history_start, len(combined), close=combined)
    q_start = df.index[query_start_idx].date()
    q_end = df.index[query_start_idx + query_len - 1].date()

    from pattern.transform import build_transform_result

    return build_transform_result(df, "Close", transform, q_start, q_end)


@pytest.fixture
def sample_full_df() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    prices = 100 + np.cumsum(rng.normal(0, 0.5, 300))
    return make_ohlcv_df("2020-01-01", 300, close=prices)
