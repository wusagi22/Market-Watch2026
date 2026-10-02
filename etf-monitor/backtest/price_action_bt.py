# ============================================================
# backtest/price_action_bt.py — Al Brooks 價格行為訊號的長期回測
#
# 問題：price_action.py 的型態 + 右側確認濾網，扣掉成本後有沒有優勢？
# 做法：
#   - 2010 起的日 K（另跑週 K），美股 ETF／個股、台股、新加坡股，涵蓋 2011、2015、2018、2020、2022 的空頭／盤整
#   - 每筆訊號以 R 倍數計（2R 目標、停損、20 根時間停損；保守撮合），扣來回成本
#   - 對照組：同一檔、同方向、同樣停損距離（ATR 倍數）、同出場規則，但進場時點隨機 → 扣掉「市場本身的漂移」
#   - 依 型態／市場／年度／多空 拆開，附 t 值
# 用法（需要網路，CI 上跑）：python -m backtest.price_action_bt
# ============================================================

from __future__ import annotations

import datetime
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import price_action as pa  # noqa: E402

START = "2010-01-01"
# 來回成本（%）：台股個股 手續費 0.1425%×2 + 證交稅 0.3%；ETF 稅 0.1%；美股以滑價 0.1% 計；星股 ~0.3%
UNIVERSE = {
    "US-ETF": (["SPY", "QQQ", "IWM", "DIA", "SMH", "XLE", "XLF", "XLV", "GLD", "TLT", "EEM", "EFA"], 0.10),
    "US-Stock": (["AAPL", "MSFT", "NVDA", "AMZN", "JPM", "XOM", "JNJ", "KO", "CAT", "INTC"], 0.10),
    "TW-Stock": (["2330.TW", "2317.TW", "2454.TW", "2308.TW", "2303.TW", "2882.TW", "2412.TW", "1301.TW"], 0.585),
    "TW-ETF": (["0050.TW", "0056.TW"], 0.385),
    "SG": (["D05.SI", "O39.SI", "U11.SI", "Z74.SI", "C38U.SI", "ES3.SI"], 0.30),
}
OUT_JSON = _ROOT.parent / "docs" / "reports" / "price-action-backtest.json"
OUT_MD = _ROOT / "PRICE_ACTION_BT.md"
N_RANDOM = 20


def download(tickers: list[str]) -> dict[str, pd.DataFrame]:
    """分批下載＋重試；整批失敗時逐檔用 Ticker.history 補。"""
    import time

    import yfinance as yf

    def clean(df: pd.DataFrame) -> pd.DataFrame | None:
        if df is None or df.empty:
            return None
        df = df[["Open", "High", "Low", "Close"]].dropna().rename(columns=str.lower)
        df.index = pd.DatetimeIndex(df.index).tz_localize(None)
        df = df[(df["high"] >= df["low"]) & (df["close"] > 0)]
        return df if len(df) > 500 else None

    out: dict[str, pd.DataFrame] = {}
    for attempt in range(3):
        todo = [t for t in tickers if t not in out]
        if not todo:
            break
        try:
            raw = yf.download(todo, start=START, auto_adjust=True, group_by="ticker", threads=False, progress=False)
            for t in todo:
                try:
                    df = clean(raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw)
                    if df is not None:
                        out[t] = df
                except KeyError:
                    pass
        except Exception as e:  # noqa: BLE001
            print(f"  批次下載失敗（第 {attempt + 1} 次）：{e!r}")
        time.sleep(3 * (attempt + 1))
    for t in [t for t in tickers if t not in out]:
        try:
            df = clean(yf.Ticker(t).history(start=START, auto_adjust=True))
            if df is not None:
                out[t] = df
        except Exception as e:  # noqa: BLE001
            print(f"  {t} 下載失敗：{e!r}")
        time.sleep(1)
    print(f"  {len(out)}/{len(tickers)}：缺 {[t for t in tickers if t not in out]}")
    return out


def weekly(df: pd.DataFrame) -> pd.DataFrame:
    w = df.resample("W-FRI").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return w.iloc[:-1] if df.index[-1] < w.index[-1] else w     # 去掉還沒收完的一週


def random_baseline(res: dict, trades: pd.DataFrame, cost: float, rng: np.random.Generator) -> pd.DataFrame:
    """每筆真訊號配一筆隨機進場：同方向、同停損 ATR 倍數，開盤價進場，出場規則相同。"""
    d = res["features"]
    o, atr = d["open"].to_numpy(), d["atr"].to_numpy()
    n = len(d)
    out = []
    for _ in range(N_RANDOM):
        ts = rng.integers(30, n - 1, size=len(trades))
        rows = []
        for t, tr in zip(ts, trades.itertuples()):
            side = 1 if tr.side == "long" else -1
            e = o[t]
            risk = tr.risk_atr * atr[t - 1]
            if not risk > 0:
                continue
            rows.append({"bar_index": int(t), "side": tr.side, "setup": "random", "entry": e, "stop": e - side * risk,
                         "target_2r": e + side * res["params"]["rr"] * risk, "signal_quality": 3,
                         "close_confirm": True, "risk_atr": tr.risk_atr})
        ev = pa.evaluate({**res, "signals": pd.DataFrame(rows)}, cost_pct=cost, return_trades=True)
        if ev.get("trades"):
            out.append(ev["trade_list"])
    return pd.concat(out) if out else pd.DataFrame()


def stats(r: pd.Series) -> dict:
    n = len(r)
    if n == 0:
        return {"trades": 0}
    m, sd = float(r.mean()), float(r.std(ddof=1)) if n > 1 else float("nan")
    return {"trades": n, "win_rate": round(float((r > 0).mean()), 3), "avg_r": round(m, 3),
            "t": round(m / (sd / math.sqrt(n)), 2) if n > 1 and sd > 0 else None,
            "total_r": round(float(r.sum()), 1)}


def run() -> dict:
    data: dict[str, tuple[str, float, pd.DataFrame]] = {}
    for mkt, (tickers, cost) in UNIVERSE.items():
        for t, df in download(tickers).items():
            data[t] = (mkt, cost, df)
    print(f"下載完成：{len(data)} 檔")
    if len(data) < 10:
        raise RuntimeError(f"只下載到 {len(data)} 檔：{list(data)}")
    rng = np.random.default_rng(20261002)
    report: dict = {"generated": datetime.date.today().isoformat(), "start": START, "tickers": len(data),
                    "costs_pct": {k: v[1] for k, v in UNIVERSE.items()}, "frames": {}}
    for freq in ("daily", "weekly"):
        allt, base = [], []
        for t, (mkt, cost, df) in data.items():
            df = df if freq == "daily" else weekly(df)
            res = pa.analyze(df)
            ev = pa.evaluate(res, cost_pct=cost, return_trades=True)
            if not ev.get("trades"):
                continue
            tl = ev["trade_list"].assign(ticker=t, market=mkt)
            allt.append(tl)
            b = random_baseline(res, tl, cost, rng)
            if not b.empty:
                base.append(b.assign(market=mkt))
        T = pd.concat(allt, ignore_index=True)
        B = pd.concat(base, ignore_index=True)
        T["year"] = pd.to_datetime(T["date"]).dt.year
        # 收盤確認組要用「收盤價進場」重算，不能直接從觸價進場的結果裡篩（那是未來函數）
        cc_parts = []
        for t, (mkt, cost, df) in data.items():
            res = pa.analyze(df if freq == "daily" else weekly(df))
            ev = pa.evaluate(res, cost_pct=cost, close_confirm=True, return_trades=True)
            if ev.get("trades"):
                cc_parts.append(ev["trade_list"].assign(ticker=t, market=mkt))
        cc = pd.concat(cc_parts, ignore_index=True)
        fr = {
            "all": stats(T["r"]),
            "close_confirm": stats(cc["r"]),
            "close_confirm_q3": stats(cc[cc["quality"] == 3]["r"]),
            "random_baseline": stats(B["r"]),
            "by_setup": {k: stats(g["r"]) for k, g in T.groupby("setup")},
            "by_setup_close_confirm": {k: stats(g["r"]) for k, g in cc.groupby("setup")},
            "by_market": {k: {"signals": stats(g["r"]), "random": stats(B[B["market"] == k]["r"])}
                          for k, g in T.groupby("market")},
            "by_side": {k: {"signals": stats(g["r"]), "random": stats(B[B["side"] == k]["r"])} for k, g in T.groupby("side")},
            "by_year": {int(k): stats(g["r"]) for k, g in T.groupby("year")},
            "avg_bars_held": round(float(T["bars_held"].mean()), 1),
        }
        report["frames"][freq] = fr
        print(freq, fr["all"], "| close_confirm", fr["close_confirm"], "| random", fr["random_baseline"])
    return report


def fmt(s: dict) -> str:
    if not s.get("trades"):
        return "| 0 | — | — | — |"
    return f"| {s['trades']} | {s['win_rate']:.0%} | {s['avg_r']:+.3f} | {s['t'] if s['t'] is not None else '—'} |"


def write_md(rep: dict) -> None:
    L = [f"# 價格行為訊號回測（{rep['start']} ~ {rep['generated']}，{rep['tickers']} 檔）", "",
         "由 `backtest/price_action_bt.py` 產生。R＝以停損距離為 1 單位；已扣來回成本："
         + "、".join(f"{k} {v}%" for k, v in rep["costs_pct"].items()) + "。",
         "對照組＝同檔、同方向、同停損 ATR 倍數、同出場規則的隨機進場（×20）。t 值 > 2 才算有統計意義。", ""]
    for freq, f in rep["frames"].items():
        L += [f"## {'日 K' if freq == 'daily' else '週 K'}（平均持有 {f['avg_bars_held']} 根）", "",
              "| 組別 | 筆數 | 勝率 | 平均 R | t |", "|---|---|---|---|---|"]
        for k, lab in [("all", "全部訊號"), ("close_confirm", "＋收盤確認"), ("close_confirm_q3", "＋收盤確認＋品質 3"),
                       ("random_baseline", "隨機進場對照")]:
            L.append(f"| {lab} " + fmt(f[k]))
        L += ["", "| 架構 | 筆數 | 勝率 | 平均 R | t | 收盤確認後 筆數 | 勝率 | 平均 R | t |", "|---|---|---|---|---|---|---|---|---|"]
        for k, s in f["by_setup"].items():
            L.append(f"| {k} " + fmt(s) + fmt(f["by_setup_close_confirm"].get(k, {}))[1:])
        L += ["", "| 市場 | 筆數 | 勝率 | 平均 R | t | 隨機 筆數 | 勝率 | 平均 R | t |", "|---|---|---|---|---|---|---|---|---|"]
        for k, s in {**f["by_market"], **{f"({k})": v for k, v in f["by_side"].items()}}.items():
            L.append(f"| {k} " + fmt(s["signals"]) + fmt(s["random"])[1:])
        L += ["", "| 年度 | 筆數 | 勝率 | 平均 R | t |", "|---|---|---|---|---|"]
        for k, s in f["by_year"].items():
            L.append(f"| {k} " + fmt(s))
        L.append("")
    OUT_MD.write_text("\n".join(L), encoding="utf-8")


def main() -> None:
    import traceback

    try:
        rep = run()
    except Exception:
        # Actions 日誌在某些環境讀不到 → 把錯誤寫進報告一起 commit，方便除錯
        OUT_MD.write_text("# 價格行為回測失敗\n\n```\n" + traceback.format_exc() + "```\n", encoding="utf-8")
        raise
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    write_md(rep)
    print(f"寫入 {OUT_JSON} 與 {OUT_MD}")


if __name__ == "__main__":
    main()
