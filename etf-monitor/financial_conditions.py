#!/usr/bin/env python3
"""
financial_conditions.py — 美國金融條件 2×2 regime 監控（JPMorgan 式框架）

把金融條件拆成兩個維度：
  價格端（市場怎麼「定價」風險，反應快）
    - 高收益債利差   BAMLH0A0HYM2   越高越緊
    - 投資級債利差   BAMLC0A0CM     越高越緊
    - VIX           VIXCLS         越高越緊
    - 美元指數 6M 變化 DTWEXBGS      美元走強＝全球美元流動性收緊
  數量端（信用實際有沒有「流出去」，反應慢）
    - 銀行放款年增   TOTLL（H.8，週）  越高越寬
    - M2 年增        M2SL（月）        越高越寬
    - SLOOS 緊縮比例 DRTSCILM（季）    越高越緊

每個指標換算成相對過去 10 年的 z-score，並調整方向使「正＝寬鬆、負＝緊縮」，
再各自平均成價格分數與數量分數，落在 2×2 格子：

                 數量寬鬆                數量緊縮
  價格寬鬆   全面寬鬆                市場樂觀、實體緊縮（背離警訊）
  價格緊縮   市場恐慌、信用仍擴張     全面緊縮

資料來源：FRED（設定 FRED_API_KEY 走官方 API；未設定則退回公開 CSV）
輸出：
  etf-monitor/FINANCIAL_CONDITIONS.md
  etf-monitor/data/financial-conditions.json
  etf-monitor/data/financial-conditions-history.csv
  docs/reports/financial-conditions.json   → 前端 /reports/financial-conditions.json
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
TZ_TW = timezone(timedelta(hours=8))
START = "2004-01-01"           # 多抓 10 年當 z-score 的回看窗口
HISTORY_FROM = "2015-01-01"    # 歷史輸出從 2015 起（與先前驗證區間一致）
WINDOW_MONTHS = 120            # z-score 回看 10 年
MIN_MONTHS = 36
NEUTRAL_BAND = 0.25            # |分數| < 0.25 視為中性

ROOT = Path(__file__).resolve().parent.parent
OUT_MD = ROOT / "etf-monitor" / "FINANCIAL_CONDITIONS.md"
OUT_JSON = [ROOT / "etf-monitor" / "data" / "financial-conditions.json",
            ROOT / "docs" / "reports" / "financial-conditions.json"]
OUT_CSV = ROOT / "etf-monitor" / "data" / "financial-conditions-history.csv"


@dataclass(frozen=True)
class Indicator:
    key: str
    series: str
    label: str
    side: str          # "price" | "quantity"
    transform: str     # "level" | "yoy" | "chg6m"
    sign: int          # +1：數值越高越寬鬆；-1：越高越緊縮
    unit: str


INDICATORS = [
    Indicator("hy_oas", "BAMLH0A0HYM2", "高收益債利差", "price", "level", -1, "%"),
    Indicator("ig_oas", "BAMLC0A0CM", "投資級債利差", "price", "level", -1, "%"),
    Indicator("vix", "VIXCLS", "VIX", "price", "level", -1, ""),
    Indicator("usd_6m", "DTWEXBGS", "美元指數 6 個月變化", "price", "chg6m", -1, "%"),
    Indicator("loans_yoy", "TOTLL", "銀行放款年增率", "quantity", "yoy", +1, "%"),
    Indicator("m2_yoy", "M2SL", "M2 年增率", "quantity", "yoy", +1, "%"),
    Indicator("sloos", "DRTSCILM", "SLOOS 銀行緊縮比例", "quantity", "level", -1, "%"),
]

REGIMES = {
    (True, True): ("全面寬鬆", "風險資產順風；留意估值過熱"),
    (True, False): ("市場樂觀、實體緊縮", "利差與波動率樂觀，但銀行信用在收縮 — 典型背離，常領先修正"),
    (False, True): ("市場恐慌、信用仍擴張", "價格端先反應壓力，實體信用尚未斷 — 多為情緒性回檔"),
    (False, False): ("全面緊縮", "價格與數量同步收緊，衰退風險最高，偏防禦"),
}


# ---------------------------------------------------------------- data
FRED_API = "https://api.stlouisfed.org/fred/series/observations"
TIMEOUT = (10, 45)          # (connect, read) 秒 — 避免像 60s×3 那樣卡到 workflow 逾時
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def fetch_fred(series: str, retries: int = 2) -> pd.Series:
    """有 FRED_API_KEY 就走官方 API（穩定）；沒有就退回公開 CSV（免 key，但雲端 IP 偶爾會卡住）。"""
    key = os.getenv("FRED_API_KEY", "").strip()
    last = None
    for attempt in range(retries):
        try:
            if key:
                r = requests.get(FRED_API, timeout=TIMEOUT, params={
                    "series_id": series, "api_key": key, "file_type": "json", "observation_start": START})
                r.raise_for_status()
                return parse_fred_api(r.json(), series)
            r = requests.get(FRED_CSV, params={"id": series, "cosd": START}, timeout=TIMEOUT,
                             headers={"User-Agent": BROWSER_UA, "Accept": "text/csv,*/*"})
            r.raise_for_status()
            return parse_fred_csv(r.text, series)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"FRED {series} ({'api' if key else 'csv'}): {type(last).__name__}: {last}")


def parse_fred_api(body: dict, series: str) -> pd.Series:
    obs = body.get("observations", [])
    s = pd.Series({pd.Timestamp(o["date"]): o["value"] for o in obs}, dtype="object")
    s = pd.to_numeric(s, errors="coerce")
    return s.dropna().sort_index().rename(series)


def parse_fred_csv(text: str, series: str) -> pd.Series:
    df = pd.read_csv(io.StringIO(text))
    date_col = "observation_date" if "observation_date" in df.columns else df.columns[0]
    val_col = series if series in df.columns else df.columns[1]
    s = pd.to_numeric(df[val_col], errors="coerce")  # FRED 用 "." 表示缺值
    s.index = pd.to_datetime(df[date_col])
    return s.dropna().rename(series)


def to_monthly(raw: pd.Series, transform: str) -> pd.Series:
    m = raw.resample("ME").last().ffill()   # 季資料（SLOOS）往後填到下次公布
    if transform == "yoy":
        return (m / m.shift(12) - 1) * 100
    if transform == "chg6m":
        return (m / m.shift(6) - 1) * 100
    return m


def rolling_z(s: pd.Series) -> pd.Series:
    mean = s.rolling(WINDOW_MONTHS, min_periods=MIN_MONTHS).mean()
    std = s.rolling(WINDOW_MONTHS, min_periods=MIN_MONTHS).std()
    return (s - mean) / std


# ---------------------------------------------------------------- model
def build(raw: dict[str, pd.Series]) -> tuple[dict, pd.DataFrame]:
    values, scores = {}, {}
    for ind in INDICATORS:
        if ind.series not in raw:
            continue
        v = to_monthly(raw[ind.series], ind.transform)
        values[ind.key] = v
        scores[ind.key] = rolling_z(v) * ind.sign

    # 慢速資料（M2 落後約 1 個月、SLOOS 一季一次）最多沿用 3 個月，避免最新月份缺席
    zdf = pd.DataFrame(scores).ffill(limit=3)
    price_cols = [i.key for i in INDICATORS if i.side == "price" and i.key in zdf]
    qty_cols = [i.key for i in INDICATORS if i.side == "quantity" and i.key in zdf]
    if not price_cols or not qty_cols:
        raise RuntimeError("價格端或數量端指標全部缺失，無法分類")

    hist = pd.DataFrame({
        "price_score": zdf[price_cols].mean(axis=1, skipna=True),
        "quantity_score": zdf[qty_cols].mean(axis=1, skipna=True),
    }).dropna()
    hist = hist[hist.index >= HISTORY_FROM]
    hist["regime"] = [regime_of(p, q)[0] for p, q in zip(hist.price_score, hist.quantity_score)]

    latest_date = hist.index[-1]
    p, q = hist.iloc[-1].price_score, hist.iloc[-1].quantity_score
    name, note = regime_of(p, q)

    # 與 3 個月前比較方向
    prev = hist.iloc[-4] if len(hist) >= 4 else hist.iloc[0]

    indicators = []
    for ind in INDICATORS:
        if ind.key not in values:
            continue
        v = values[ind.key]
        last_obs = raw[ind.series].index[-1].date().isoformat()
        cur = v.loc[:latest_date].dropna()
        z = zdf[ind.key].loc[:latest_date].dropna()
        indicators.append({
            "key": ind.key, "series": ind.series, "label": ind.label, "side": ind.side,
            "value": round(float(cur.iloc[-1]), 2) if len(cur) else None,
            "unit": ind.unit,
            "score": round(float(z.iloc[-1]), 2) if len(z) else None,
            "lastObservation": last_obs,
        })

    # 背離持續幾個月
    streak = 0
    for r in reversed(hist.regime.tolist()):
        if r != name:
            break
        streak += 1

    now = datetime.now(TZ_TW)
    report = {
        "updatedAt": now.strftime("%Y-%m-%d %H:%M (台北)"),
        "generated_at_tw": now.isoformat(timespec="seconds"),
        "asOf": latest_date.strftime("%Y-%m"),
        "source": "FRED",
        "method": f"各指標相對過去 {WINDOW_MONTHS // 12} 年 z-score，正＝寬鬆、負＝緊縮；|分數|<{NEUTRAL_BAND} 視為中性",
        "regime": {"name": name, "note": note, "monthsInRegime": streak},
        "priceScore": round(float(p), 2),
        "quantityScore": round(float(q), 2),
        "priceLabel": lean(p),
        "quantityLabel": lean(q),
        "change3m": {
            "price": round(float(p - prev.price_score), 2),
            "quantity": round(float(q - prev.quantity_score), 2),
        },
        "indicators": indicators,
        "history": [
            {"month": d.strftime("%Y-%m"), "price": round(float(r.price_score), 2),
             "quantity": round(float(r.quantity_score), 2), "regime": r.regime}
            for d, r in hist.iloc[-36:].iterrows()
        ],
    }
    return report, hist


def regime_of(p: float, q: float) -> tuple[str, str]:
    return REGIMES[(p >= 0, q >= 0)]


def lean(x: float) -> str:
    if abs(x) < NEUTRAL_BAND:
        return "中性"
    return "寬鬆" if x > 0 else "緊縮"


# ---------------------------------------------------------------- output
def to_markdown(r: dict) -> str:
    def f(x):
        return "—" if x is None else f"{x:+.2f}"
    rg = r["regime"]
    lines = [
        f"# 金融條件 Regime（{r['asOf']}）",
        "",
        f"**目前：{rg['name']}**（已持續 {rg['monthsInRegime']} 個月）",
        f"> {rg['note']}",
        "",
        "| 維度 | 分數 | 傾向 | 3 個月變化 |",
        "|---|---|---|---|",
        f"| 價格端 | {f(r['priceScore'])} | {r['priceLabel']} | {f(r['change3m']['price'])} |",
        f"| 數量端 | {f(r['quantityScore'])} | {r['quantityLabel']} | {f(r['change3m']['quantity'])} |",
        "",
        "## 指標明細",
        "",
        "| 端 | 指標 | 數值 | 分數 (正＝寬鬆) | 最後資料日 |",
        "|---|---|---|---|---|",
    ]
    for i in r["indicators"]:
        side = "價格" if i["side"] == "price" else "數量"
        val = "—" if i["value"] is None else f"{i['value']:.2f}{i['unit']}"
        lines.append(f"| {side} | {i['label']} (`{i['series']}`) | {val} | {f(i['score'])} | {i['lastObservation']} |")
    lines += ["", f"_方法：{r['method']}。資料來源 FRED，更新於 {r['updatedAt']}。_", ""]
    return "\n".join(lines)


def main() -> int:
    raw, errors = {}, []
    src = "FRED API" if os.getenv("FRED_API_KEY", "").strip() else "FRED 公開 CSV（未設 FRED_API_KEY）"
    print(f"資料來源：{src}")
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=len(INDICATORS)) as pool:
        futures = {ind.series: pool.submit(fetch_fred, ind.series) for ind in INDICATORS}
        for series, fut in futures.items():
            try:
                raw[series] = fut.result()
                print(f"  {series:14s} {len(raw[series]):6d} obs, last {raw[series].index[-1].date()}")
            except Exception as e:  # noqa: BLE001 — 單一序列失敗就略過，平均時自動排除
                errors.append(str(e))
                # ::warning:: 會變成 GitHub Actions 的 annotation，不用翻 log 也看得到
                print(f"::warning title=FRED {series}::{e}")
    print(f"抓取耗時 {time.time() - t0:.1f}s，成功 {len(raw)}/{len(INDICATORS)}")

    try:
        report, hist = build(raw)
    except Exception as e:  # noqa: BLE001
        print(f"::error title=Financial conditions::Build failed, keeping previous outputs: {e}")
        return 1
    report["errors"] = errors

    payload = json.dumps(report, ensure_ascii=False, indent=2)
    for p in OUT_JSON:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    hist.round(3).to_csv(OUT_CSV, index_label="month", date_format="%Y-%m")
    md = to_markdown(report)
    OUT_MD.write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
