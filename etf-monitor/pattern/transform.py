"""Series transformation — strict missing-data policy, no fill."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from pattern.config import VOLUME_TRANSFORM_DOC
from pattern.errors import validation_error
from pattern.types import InputSeries, QueryWindow, Transform, TransformResult

# Documented for future OHLCV / Volume support (not implemented in v1)
VOLUME_TRANSFORM_POLICY = VOLUME_TRANSFORM_DOC


def _slice_inclusive(df: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    mask = (df.index.date >= start) & (df.index.date <= end)
    return df.loc[mask]


def _day_before(index: pd.DatetimeIndex, d: date) -> date | None:
    prior = index[index.date < d]
    if len(prior) == 0:
        return None
    return prior[-1].date()


def apply_transform(series: pd.Series, transform: Transform) -> pd.Series:
    """Transform a single series. Only drops transform-induced NaN — never fills."""
    base = series.astype(np.float64)
    if base.isna().any():
        raise validation_error(
            "NAN_IN_SERIES",
            "Input series contains NaN; strict policy rejects filled data.",
            field="query",
        )

    if transform == "price":
        out = base
    elif transform == "returns":
        out = base.pct_change().dropna()
    else:
        raise validation_error(
            "INVALID_TRANSFORM",
            f"Unsupported transform '{transform}'.",
            field="transform",
        )

    if out.isna().any() or np.isinf(out).any():
        raise validation_error(
            "NAN_AFTER_TRANSFORM",
            "NaN or Inf detected after transform.",
            field="transform",
        )
    return out


def build_transform_result(
    full_df: pd.DataFrame,
    input_series: InputSeries,
    transform: Transform,
    query_start: date,
    query_end: date,
) -> TransformResult:
    """Build query/history vectors and preserve original query calendar."""
    if input_series != "Close":
        raise validation_error(
            "UNSUPPORTED_INPUT_SERIES",
            f"inputSeries '{input_series}' is not supported in v1.",
            field="inputSeries",
        )

    query_df = _slice_inclusive(full_df, query_start, query_end)
    if query_df.empty:
        raise validation_error(
            "INVALID_QUERY_DATES",
            "Query date range contains no trading rows.",
            field="query",
            queryStart=str(query_start),
            queryEnd=str(query_end),
        )

    query_window = QueryWindow(
        start_date=query_start,
        end_date=query_end,
        trading_days=len(query_df),
    )

    search_end = _day_before(full_df.index, query_start)
    if search_end is None:
        raise validation_error(
            "INSUFFICIENT_HISTORY",
            "No trading history exists before query start.",
            field="query",
        )

    search_df = _slice_inclusive(full_df, full_df.index[0].date(), search_end)
    if search_df.empty:
        raise validation_error(
            "INSUFFICIENT_HISTORY",
            "Search history is empty before query start.",
            field="history",
        )

    query_series = apply_transform(query_df[input_series], transform)
    history_series = apply_transform(search_df[input_series], transform)

    query_vec = np.array(query_series.to_numpy(dtype=np.float64), copy=True)
    history_vec = np.array(history_series.to_numpy(dtype=np.float64), copy=True)

    if query_vec.size == 0 or history_vec.size == 0:
        raise validation_error(
            "INSUFFICIENT_TRANSFORMED_DATA",
            "Transformed query or history is empty.",
            field="transform",
        )

    effective_m = int(query_vec.size)

    return TransformResult(
        query_vec=query_vec,
        history_vec=history_vec,
        effective_m=effective_m,
        query=query_window,
        history_price_dates=search_df.index,
        transform=transform,
        input_series=input_series,
    )
