"""data_freshness.py — 資料新鮮度標示（第 3 步）

只做標示，不改任何計算：
- as_of_label：把日期統一顯示，缺失顯示 N/A。
- is_stale：最後日期距今天超過門檻就視為過期，缺失視為過期。
不同來源的門檻不同，日線價格 3 天、月營收/財報 45 天、FRED 月資料 90 天。
"""

from datetime import date


def as_of_label(last_date) -> str:
    if last_date is None:
        return "N/A"
    return str(last_date)


def is_stale(last_date, today: date | None = None, max_days: int = 3) -> bool:
    if last_date is None:
        return True
    today = today or date.today()
    try:
        d = last_date.date() if hasattr(last_date, "date") else last_date
        # 字串日期如 "2026-10-28" 也支援
        if isinstance(d, str):
            from datetime import datetime

            d = datetime.strptime(d[:10], "%Y-%m-%d").date()
        return (today - d).days > max_days
    except Exception:
        return True
