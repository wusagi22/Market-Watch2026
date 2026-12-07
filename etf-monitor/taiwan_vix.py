# ============================================================
# taiwan_vix.py — 臺指選擇權波動率指數（TAIWAN VIX）每日收盤＋近 20 日歷史
#
# 餵給 Market-Watch2026 台灣頁 taiwan.html 的「TAIWAN VIX」卡片
# （讀 docs/reports/taiwan-vix.json，由本模組寫入；main.py 接線，
# 08:00 管線自動更新）。日報 README 不另開段落。
#
# 資料來源（主／備援）：
#   主：期交所（TAIFEX）官方每日檔案，直接下載——
#     https://www.taifex.com.tw/file/taifex/Dailydownload/vix/log2data/YYYYMMnew.txt
#     Big5 編碼、Tab 分隔；欄位：交易日期（YYYYMMDD）、時間（13450000＝13:45:00）、
#     臺指選擇權波動率指數（新版，CBOE VIX 公式）、收盤前 1 分鐘平均指數。
#     取第一個 VIX 欄位（13:45 收盤值），即一般引用的數值。
#     每月一檔；近 20 個交易日通常跨兩個月，往回取到湊滿為止（最多回推 3 個月）。
#   備援：FinMind TaiwanOptionVix（date, time, vix；Backer 方案；token 來自
#     FINMIND_TOKEN）。日收盤＝當日最後一筆 time 的 vix。
#   兩邊都失敗 → 回傳 None：main.py 不寫 JSON（留著上一份，不用舊數字
#   冒充今日），卡片顯示該份資料的日期，絕不造數。
#
# 數值定義：VIX 是以臺指選擇權報價、按 CBOE VIX 公式計算的預期年化波動率
# （×100），反映市場對未來約 30 天加權指數波動的預期，又稱恐慌指數。
# 參考區間（描述性，非閾值、非觸發條件）：20 以下偏平靜、20–30 偏高、
# 30–50 高度恐慌、50 以上極端。VIX 衡量預期波動，不是方向；高不代表
# 一定反彈，也不代表一定續跌。本模組只做狀態描述，不構成投資建議，
# 不進 2,300 分批規則、外資賣壓預警與任何日報評分。
#
# 實測核對（TAIFEX 官方 202611new.txt，直接抓取驗證）：
#   11/20 52.13、11/23 55.36（較前一交易日 +3.23），與次要來源一致。
# ============================================================

import datetime
import json
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from redact import redact

TAIFEX_VIX_URL = ("https://www.taifex.com.tw/file/taifex/Dailydownload/vix"
                  "/log2data/{yyyymm}new.txt")
FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"
SGT = ZoneInfo("Asia/Singapore")
HISTORY_DAYS = 20
_MAX_MONTHS_BACK = 3
_TIMEOUT = 30


def _band(value: float) -> str:
    """描述性參考區間（非閾值、非觸發條件）。"""
    if value < 20:
        return "偏平靜"
    if value < 30:
        return "偏高"
    if value < 50:
        return "高度恐慌"
    return "極端"


def _decode_taifex_bytes(raw: bytes) -> str:
    """TAIFEX 檔案為 Big5；解不開時退回 UTF-8。"""
    try:
        return raw.decode("big5")
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace")


def _parse_taifex_text(text: str) -> list:
    """解析 TAIFEX 月檔文字，回傳 [(date_iso, vix_close)]（由舊到新）。
    容忍欄位間的空欄：日期為第一欄（8 碼），收盤值為時間欄之後
    第一個非空數字欄，收盤前 1 分鐘平均為其後第一個非空數字欄（不用）。"""
    out = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        date_raw = parts[0].strip()
        if len(date_raw) != 8 or not date_raw.isdigit():
            continue
        try:
            d = datetime.date(int(date_raw[:4]), int(date_raw[4:6]), int(date_raw[6:8]))
        except ValueError:
            continue
        nums = [p.strip() for p in parts[2:] if p.strip()]
        if not nums:
            continue
        try:
            value = float(nums[0])
        except ValueError:
            continue
        out.append((d.isoformat(), value))
    out.sort(key=lambda x: x[0])
    return out


def _fetch_taifex_month(yyyymm: str) -> list:
    """抓一個月的 TAIFEX 檔案；HTTP 失敗或無資料時拋出例外（由呼叫端退回備援）。"""
    url = TAIFEX_VIX_URL.format(yyyymm=yyyymm)
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=_TIMEOUT)
    r.raise_for_status()
    rows = _parse_taifex_text(_decode_taifex_bytes(r.content))
    if not rows:
        raise RuntimeError(f"TAIFEX {yyyymm}: no rows parsed")
    return rows


def _fetch_finmind_vix(start: str, token=None) -> list:
    """FinMind TaiwanOptionVix：日收盤＝當日最後一筆 time 的 vix。失敗時拋出例外。"""
    params = {"dataset": "TaiwanOptionVix", "start_date": start}
    headers = {}
    if token:
        params["token"] = token
        headers["Authorization"] = f"Bearer {token}"
    last_err = None
    for attempt in range(3):
        try:
            r = requests.get(FINMIND_URL, params=params, headers=headers, timeout=_TIMEOUT)
            r.raise_for_status()
            body = r.json()
            if body.get("status") not in (200, None):
                raise RuntimeError(f"TaiwanOptionVix: {body.get('msg')}")
            rows = body.get("data", []) or []
            by_date = {}
            for row in rows:
                date = str(row.get("date", "")).strip()
                vix = row.get("vix")
                if len(date) != 10 or vix is None:
                    continue
                t = str(row.get("time", "")).strip()
                if date not in by_date or t >= by_date[date][0]:
                    by_date[date] = (t, float(vix))
            return sorted((d, v[1]) for d, v in by_date.items())
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(redact(f"FinMind TaiwanOptionVix failed: {last_err}"))


def _build_summary(rows: list, history_days: int, source: str) -> dict | None:
    """rows 為 [(date_iso, value)]（由舊到新）；取最近 history_days 筆。"""
    if not rows:
        return None
    rows = sorted(rows, key=lambda x: x[0])
    # 同日重複時取最後一筆
    dedup = {}
    for d, v in rows:
        dedup[d] = v
    rows = sorted(dedup.items())
    hist = rows[-history_days:]
    latest_date, latest = hist[-1]
    prev_date, prev = hist[-2] if len(hist) >= 2 else (None, None)
    change = round(latest - prev, 2) if prev is not None else None
    return {
        "version": 1,
        "date": latest_date,
        "value": round(latest, 2),
        "change": change,
        "prev_value": round(prev, 2) if prev is not None else None,
        "prev_date": prev_date,
        "band": _band(latest),
        "history": [{"date": d, "value": round(v, 2)} for d, v in hist],
        "source": source,
    }


def fetch_taiwan_vix(ref_date: datetime.date | None = None, token=None,
                     history_days: int = HISTORY_DAYS) -> dict | None:
    """取 TAIWAN VIX 最新收盤＋近 history_days 個交易日。
    主：TAIFEX 官方月檔；備援：FinMind。兩邊都失敗回傳 None（不拋錯，
    由呼叫端決定不寫 JSON，絕不用舊數字冒充今日）。"""
    try:
        return _fetch_taiwan_vix(ref_date, token, history_days)
    except Exception:
        return None


def _fetch_taiwan_vix(ref_date, token, history_days):
    import os

    token = token or os.getenv("FINMIND_TOKEN") or None
    today = ref_date or datetime.datetime.now(SGT).date()
    # 主：TAIFEX 月檔，往回取到湊滿 history_days 筆（最多回推 3 個月）。
    # 單月檔案缺失（例如月初當月檔尚未產生）只跳過該月，不中斷往回找。
    taifex_rows = []
    y, m = today.year, today.month
    for _ in range(_MAX_MONTHS_BACK + 1):
        try:
            taifex_rows += _fetch_taifex_month(f"{y:04d}{m:02d}")
        except Exception:
            pass
        taifex_rows = sorted(set(taifex_rows), key=lambda x: x[0])
        if len({d for d, _ in taifex_rows}) >= history_days:
            break
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    if len({d for d, _ in taifex_rows}) >= 2:
        return _build_summary(taifex_rows, history_days, "TAIFEX")
    # 備援：FinMind（取最近 45 天，足夠湊滿 20 個交易日）
    try:
        start = (today - datetime.timedelta(days=45)).isoformat()
        fm_rows = _fetch_finmind_vix(start, token)
        s = _build_summary(fm_rows, history_days, "FinMind")
        if s is not None:
            return s
    except Exception:
        pass
    # FinMind 也失敗：TAIFEX 哪怕只有 1 筆也比沒有好（change 為 None）
    return _build_summary(taifex_rows, history_days, "TAIFEX")


def write_taiwan_vix_json(summary: dict | None = None, path=None) -> None:
    """寫 docs/reports/taiwan-vix.json 供台灣頁卡片讀取。
    summary 為 None 時寫 null 內容（卡片顯示「尚未產生」）；但 08:00 管線
    在取數失敗時不會呼叫本函式（留著上一份 JSON，不用舊數字冒充今日）。"""
    now = datetime.datetime.now(SGT).strftime("%Y-%m-%d %H:%M:%S")
    payload = {"version": 1, "updatedAt": now, "taiwan_vix": summary}
    out = Path(path) if path else Path(__file__).parent.parent / "docs" / "reports" / "taiwan-vix.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n", encoding="utf-8")
    try:
        shown = out.relative_to(Path(__file__).parent.parent)
    except ValueError:
        shown = out
    print(f"📄 {shown} 已更新")
