"""Pattern search limits and policy constants."""

from __future__ import annotations

# Query length (trading days, inclusive calendar slice)
MIN_QUERY_TRADING_DAYS = 7
MAX_QUERY_TRADING_DAYS = 60

# Search history
MAX_HISTORY_TRADING_DAYS = 2520  # ~10 years
MIN_SEARCH_TO_QUERY_RATIO = 3

# Top-k
MIN_TOP_K = 1
MAX_TOP_K = 10
DEFAULT_TOP_K = 3

# Variance gate for z-normalized similarity (STUMPY)
VARIANCE_EPSILON = 1e-12

# Missing data: accept absent trading rows; never fill NaN
MISSING_DATA_POLICY = "strict_drop_only"

# Corporate actions: price mode always uses adjusted OHLC
CORPORATE_ACTION_POLICY = "auto_adjust_only"

# Volume (future OHLCV): log1p then diff — never pct_change on volume
VOLUME_TRANSFORM_DOC = "log1p_then_diff"

SCHEMA_VERSION = 1
