"""超大雲業者資本支出觀察（有變化時才顯示）。

監看名單（Serena 2026-11-05 定）：微軟（MSFT，Azure）、亞馬遜（AMZN，AWS）、
Alphabet（GOOGL，Google Cloud）、Meta（META）、甲骨文（ORCL，Oracle Cloud）。
蘋果走消費電子週期、中國雲業者受出口管制影響，先不列入本節。

資料來源：Yahoo Finance 季度現金流量表 Capital Expenditure（經 yfinance 取得），
單位換算為億美元。每一家取最新一季，與基準檔
hyperscaler_capex_baseline.json 比對。

「有變化」的定義（預設值，Serena 可在 PR 審閱時調整）：
  新一季財報出現，且下列任一成立：
  (a) 年增率（與去年同季比，依季度結束月份對齊，不依序號對齊）
      與基準季的年增率相差 >= 30 個百分點；
  (b) 年增率方向翻轉（成長變衰退，或衰退變成長）。
  若去年同季缺失（例如 yfinance 漏季），年增率無法計算時，改用備援規則：
  新一季金額較基準季金額變動 >= 25% 才算有變化。

行為：
  - 至少一家觸發，才回傳段落文字；否則回傳空串列，主報告不留段落。
  - 來源失敗（yfinance 取不到、基準檔缺失）時回傳空串列，絕不沿用舊數字。
  - 本模組不自動更新基準檔：觸發後段落會持續出現，直到基準檔經 PR
    更新為新值為止，避免單日快閃讓人錯過變化。
  - 指引（guidance）上調／下修不在本資料來源內，無法由本模組偵測；
    若要追蹤指引文字，需另接新聞／財報文字來源。

定位：需求端背景，不是交易訊號；不接台積電 2,300 分批規則、不接外資賣壓預警。
"""

import json
import os

try:
    import yfinance as yf
except Exception:  # pragma: no cover - yfinance 缺失時整節靜默
    yf = None

WATCHLIST = [
    {"ticker": "MSFT", "name": "微軟", "note": "Azure"},
    {"ticker": "AMZN", "name": "亞馬遜", "note": "AWS"},
    {"ticker": "GOOGL", "name": "Alphabet", "note": "Google Cloud"},
    {"ticker": "META", "name": "Meta", "note": "自研 MTIA"},
    {"ticker": "ORCL", "name": "甲骨文", "note": "Oracle Cloud"},
]

BASELINE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "hyperscaler_capex_baseline.json"
)

TRIGGER_PP = 30.0       # 年增率變動達 30 個百分點
TRIGGER_LEVEL_PCT = 25.0  # 年增率無法計算時的備援：金額變動達 25%


def fetch_quarterly_capex(ticker):
    """回傳 [(quarter_end_date, capex_億美元)]，按日期排序；取不到回傳 None。"""
    if yf is None:
        return None
    try:
        cf = yf.Ticker(ticker).quarterly_cashflow
    except Exception:
        return None
    if cf is None or cf.empty:
        return None
    row = None
    for idx in cf.index:
        if "capital expenditure" in str(idx).lower():
            row = idx
            break
    if row is None:
        return None
    series = cf.loc[row].dropna().sort_index()
    out = []
    for d, v in series.items():
        try:
            out.append((d.date(), abs(float(v)) / 1e8))
        except Exception:
            continue
    return out or None


def yoy_pct(series, latest_date):
    """與去年同季（同月、去年）比的年增率 %；找不到去年同季回傳 None。"""
    latest_val = None
    prior_val = None
    for d, v in series:
        if d == latest_date:
            latest_val = v
        if d.year == latest_date.year - 1 and d.month == latest_date.month:
            prior_val = v
    if latest_val is None or prior_val in (None, 0):
        return None
    return (latest_val / prior_val - 1.0) * 100.0


def load_baseline(path=None):
    try:
        with open(path or BASELINE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _is_trigger(new_q, new_capex, new_yoy, base):
    """判斷一家公司是否觸發。base 為基準檔中的該公司紀錄（可能缺失）。"""
    if base is None:
        return True  # 新納入觀察，第一次出現即視為變化
    if str(base.get("quarter_end")) == str(new_q):
        return False  # 與基準同一季，無新財報
    base_yoy = base.get("yoy_pct")
    if new_yoy is not None and base_yoy is not None:
        if (new_yoy > 0) != (base_yoy > 0):
            return True
        return abs(new_yoy - base_yoy) >= TRIGGER_PP
    base_capex = base.get("capex_usd_100m")
    if base_capex:
        return abs(new_capex / base_capex - 1.0) * 100.0 >= TRIGGER_LEVEL_PCT
    return False


def build_hyperscaler_lines(baseline_path=None):
    """有變化時回傳段落文字列；無變化或來源失敗時回傳空串列。"""
    baseline = load_baseline(baseline_path)
    if baseline is None:
        return []
    companies = baseline.get("companies", {})
    triggered = []
    for item in WATCHLIST:
        ticker = item["ticker"]
        series = fetch_quarterly_capex(ticker)
        if not series:
            continue
        latest_date, latest_capex = series[-1]
        new_yoy = yoy_pct(series, latest_date)
        base = companies.get(ticker)
        if not _is_trigger(latest_date, latest_capex, new_yoy, base):
            continue
        if base is not None:
            base_yoy = base.get("yoy_pct")
            base_txt = (
                f"基準 {base.get('quarter_end')}：{base.get('capex_usd_100m'):.1f} 億美元"
                + (f"，年增 {base_yoy:+.1f}%" if base_yoy is not None else "，年增率未取得")
            )
            yoy_txt = f"，年增 {new_yoy:+.1f}%" if new_yoy is not None else "，年增率未取得"
        else:
            base_txt = "新納入觀察，尚無基準"
            yoy_txt = f"，年增 {new_yoy:+.1f}%" if new_yoy is not None else ""
        triggered.append(
            f"- {item['name']}（{ticker}，{item['note']}）：{latest_date} 資本支出 "
            f"{latest_capex:.1f} 億美元{yoy_txt}（{base_txt}）"
        )
    if not triggered:
        return []
    header = [
        "## ☁️ 超大雲業者資本支出（有變化時才顯示）",
        "來源：Yahoo Finance 季度現金流量表（Capital Expenditure）；"
        "本節只在監看名單出現重大變化時顯示，無變化時不留段落。"
        "資本支出是需求端背景，不是交易訊號。",
    ]
    return header + triggered
