"""Input and series validation."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from pattern.config import (
    MAX_HISTORY_TRADING_DAYS,
    MAX_QUERY_TRADING_DAYS,
    MAX_TOP_K,
    MIN_QUERY_TRADING_DAYS,
    MIN_SEARCH_TO_QUERY_RATIO,
    MIN_TOP_K,
    VARIANCE_EPSILON,
)
from pattern.errors import validation_error
from pattern.types import SearchConfig, TransformResult


def validate_dates(start: date, end: date) -> None:
    if start > end:
        raise validation_error(
            "INVALID_QUERY_DATES",
            "query_start must be on or before query_end.",
            field="query",
        )


def validate_config(config: SearchConfig) -> None:
    validate_dates(config.query_start, config.query_end)

    if config.top_k < MIN_TOP_K or config.top_k > MAX_TOP_K:
        raise validation_error(
            "INVALID_TOP_K",
            f"top_k must be between {MIN_TOP_K} and {MAX_TOP_K}.",
            field="top_k",
            topK=config.top_k,
        )

    if config.history_years < 1:
        raise validation_error(
            "INVALID_HISTORY_YEARS",
            "history_years must be at least 1.",
            field="history_years",
        )

    approx_days = config.history_years * 366
    if approx_days > MAX_HISTORY_TRADING_DAYS * 1.5:
        raise validation_error(
            "HISTORY_TOO_LONG",
            f"Requested history exceeds maximum supported span.",
            field="history_years",
            maxTradingDays=MAX_HISTORY_TRADING_DAYS,
        )


def validate_query_trading_days(trading_days: int, transform: str) -> None:
    if trading_days < MIN_QUERY_TRADING_DAYS:
        raise validation_error(
            "QUERY_TOO_SHORT",
            f"Query must span at least {MIN_QUERY_TRADING_DAYS} trading days.",
            field="query",
            tradingDays=trading_days,
            minTradingDays=MIN_QUERY_TRADING_DAYS,
            transform=transform,
        )
    if trading_days > MAX_QUERY_TRADING_DAYS:
        raise validation_error(
            "QUERY_TOO_LONG",
            f"Query must span at most {MAX_QUERY_TRADING_DAYS} trading days.",
            field="query",
            tradingDays=trading_days,
            maxTradingDays=MAX_QUERY_TRADING_DAYS,
        )


def validate_transformed_lengths(result: TransformResult, top_k: int) -> None:
    validate_query_trading_days(result.query.trading_days, result.transform)

    m = result.effective_m
    n_hist = result.history_vec.size

    if result.transform == "returns":
        expected_m = result.query.trading_days - 1
        if m != expected_m:
            raise validation_error(
                "TRANSFORM_LENGTH_MISMATCH",
                "Internal effective length does not match returns policy.",
                field="transform",
                effectiveM=m,
                expectedM=expected_m,
            )

    if m >= n_hist:
        raise validation_error(
            "INSUFFICIENT_HISTORY",
            "Search history must be longer than transformed query length.",
            field="history",
            effectiveM=m,
            historyLength=n_hist,
        )

    min_search = MIN_SEARCH_TO_QUERY_RATIO * result.query.trading_days
    if len(result.history_price_dates) < min_search:
        raise validation_error(
            "INSUFFICIENT_HISTORY",
            f"Search history must contain at least {MIN_SEARCH_TO_QUERY_RATIO}x query trading days.",
            field="history",
            searchTradingDays=len(result.history_price_dates),
            requiredTradingDays=min_search,
        )

    profile_len = n_hist - m + 1
    if profile_len < 1:
        raise validation_error(
            "INSUFFICIENT_CANDIDATES",
            "Not enough candidate windows after transformation.",
            field="history",
        )

    if top_k > profile_len:
        # Allowed — partial results; no error
        pass


def check_variance(vec: np.ndarray, *, context: str) -> None:
    if vec.size == 0:
        raise validation_error(
            "EMPTY_SERIES",
            f"{context} is empty.",
            field="query" if context == "Query" else "history",
        )
    if np.isnan(vec).any() or np.isinf(vec).any():
        raise validation_error(
            "NAN_IN_SERIES",
            f"{context} contains NaN or Inf after preprocessing.",
            field="query" if context == "Query" else "history",
        )
    if float(np.std(vec)) < VARIANCE_EPSILON:
        raise validation_error(
            "QUERY_VARIANCE_TOO_SMALL",
            "Query variance is too small for normalized similarity search.",
            field="query",
            std=float(np.std(vec)),
            epsilon=VARIANCE_EPSILON,
        )


def window_std(history: np.ndarray, index: int, length: int) -> float:
    window = history[index : index + length]
    return float(np.std(window))


def history_start_date(query_start: date, history_years: int) -> date:
    return query_start - timedelta(days=history_years * 366)
