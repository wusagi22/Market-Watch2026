"""Market data fetch with corporate-action policy."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import yfinance as yf

from pattern.errors import validation_error

OHLCV_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


def fetch_ohlcv(
    symbol: str,
    start: date,
    end: date,
) -> pd.DataFrame:
    """
    Fetch daily OHLCV. Missing trading rows (holidays/weekends) are accepted.
    Rows with any NaN in OHLCV are dropped — never filled.
    Price mode always uses auto_adjust=True (dividend/split adjusted).
    """
    sym = symbol.strip()
    if not sym:
        raise validation_error("INVALID_SYMBOL", "Symbol must not be empty.", field="symbol")

    ticker = yf.Ticker(sym)
    try:
        df = ticker.history(
            start=str(start),
            end=str(end + timedelta(days=1)),
            auto_adjust=True,
        )
    except Exception as exc:
        raise validation_error(
            "MARKET_DATA_FETCH_FAILED",
            f"Failed to fetch market data for {sym}.",
            field="symbol",
            reason=str(exc),
        ) from exc

    if df.empty:
        raise validation_error(
            "SYMBOL_NOT_FOUND",
            f"No market data returned for symbol '{sym}'.",
            field="symbol",
        )

    missing = [c for c in OHLCV_COLUMNS if c not in df.columns]
    if missing:
        raise validation_error(
            "MARKET_DATA_INCOMPLETE",
            f"Missing columns from market data: {missing}",
            field="symbol",
        )

    df = df[OHLCV_COLUMNS].copy()
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df = df.dropna(how="any")

    if df.empty:
        raise validation_error(
            "NO_MARKET_DATA",
            f"All rows contained NaN after strict drop for '{sym}'.",
            field="symbol",
        )

    return df.sort_index()
