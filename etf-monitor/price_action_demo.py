# ============================================================
# price_action_demo.py — 產生價格行為 demo 用的 JSON（K 線＋MA5/10/30＋KD(9,1,3)＋價格行為判讀）
#
# 用法（需網路）：python price_action_demo.py                    # 整份台股觀察名單（tw-semis.json）
#                 python price_action_demo.py --ticker NVDA --name NVIDIA   # 單一代號，也會加進選單
# 價格用未還原（auto_adjust=False），與券商看盤軟體一致；成交量換算成張（÷1000）。
# KD(9,1,3)：K＝9 日 RSV（平滑 1＝不平滑），D＝K 的 3 日平均——與常見台灣看盤軟體設定一致。
# ============================================================

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

import pa_decision as pdl
import price_action as pa

OUT = Path(__file__).resolve().parent.parent / "docs" / "reports"


def download(ticker: str, start: str) -> pd.DataFrame:
    """Yahoo 連續抓多檔容易被限流 → 每檔最多試 4 次，間隔遞增。"""
    import time

    import yfinance as yf

    raw, err = pd.DataFrame(), None
    for attempt in range(4):
        try:
            raw = yf.Ticker(ticker).history(start=start, auto_adjust=False)
            if not raw.empty:
                break
        except Exception as e:  # noqa: BLE001
            err = e
        time.sleep(5 * (attempt + 1))
    if raw.empty:
        raise RuntimeError(f"{ticker} 沒有資料（{err!r}）")
    df = raw[["Open", "High", "Low", "Close", "Volume"]].rename(columns=str.lower)
    df.index = pd.DatetimeIndex(df.index).tz_localize(None).normalize()
    df = df[df["volume"] > 0].dropna()
    if ticker.endswith((".TW", ".TWO")):
        df["volume"] = (df["volume"] / 1000).round()
    return df


def build(df: pd.DataFrame, show_from: str, cost_pct: float) -> dict:
    c = df["close"]
    lo, hi = df["low"].rolling(9).min(), df["high"].rolling(9).max()
    K = 100 * (c - lo) / (hi - lo)
    D = K.rolling(3).mean()
    res = pa.analyze(df)
    f = res["features"]
    n = len(f)
    first = int((f.index >= pd.Timestamp(show_from)).argmax())   # 前段只當暖身（MA30、EMA、擺盪點）
    ds = lambda i: str(f.index[i])[:10]                           # noqa: E731
    r = lambda v, d=2: None if pd.isna(v) else round(float(v), d)  # noqa: E731
    ma = {k: c.rolling(k).mean() for k in (5, 10, 30)}
    bars = [{"t": ds(i), "o": float(row.open), "h": float(row.high), "l": float(row.low), "c": float(row.close),
             "v": int(df["volume"].iat[i]), "ma5": r(ma[5].iat[i]), "ma10": r(ma[10].iat[i]), "ma30": r(ma[30].iat[i]),
             "k": r(K.iat[i]), "d": r(D.iat[i]), "ema": r(row.ema), "reg": row.regime, "tr": int(row.trend),
             "bar": row.bar, "H": int(row.H), "L": int(row.L)} for i, row in enumerate(f.itertuples()) if i >= first]
    swings = [{"k": s["kind"], "t": ds(s["i"]), "p": s["price"]} for s in res["swings"] if s["i"] >= first]
    def geo(p):          # 圖上要畫的點與虛線（日期化）；突破回測的水平線往後延伸幾根方便看回測
        g = p.get("geo") or {}
        lines = []
        for i1, p1, i2, p2 in g.get("lines", []):
            if p["pattern"] == "BO-PB":
                i1, i2 = max(i1, i2 - 8), min(n - 1, i2 + 6)
            lines.append([ds(max(i1, first)), round(float(p1), 2), ds(i2), round(float(p2), 2)])
        return {"pts": [[ds(i), round(float(v), 2)] for i, v in g.get("pts", []) if i >= first], "lines": lines}
    pats = [{"pattern": p["pattern"], "side": p["side"], "t": ds(p["armed_at"]), "stop": round(p["stop"], 2),
             "target": None if p["target"] is None else round(p["target"], 2), **geo(p)}
            for p in res["patterns"] if p["armed_at"] >= first]
    ev = pa.evaluate(res, cost_pct=cost_pct, return_trades=True)
    tl = ev.get("trade_list")
    sigs = []
    for s in res["signals"].itertuples():
        if s.bar_index < first:
            continue
        m = tl[(tl["date"] == s.date) & (tl["side"] == s.side)] if tl is not None else []
        rr = float(m["r"].iloc[0]) if len(m) else None
        held = int(m["bars_held"].iloc[0]) if len(m) else None
        sigs.append({"t": ds(s.bar_index), "side": s.side, "setup": s.setup, "all": s.all_setups, "entry": s.entry,
                     "stop": s.stop, "tgt": s.target_2r, "q": int(s.signal_quality), "cc": bool(s.close_confirm),
                     "reg": s.regime, "r": None if rr is None else round(rr, 2),
                     "exit": None if held is None else ds(min(s.bar_index + held, n - 1))})
    closed = [s["r"] for s in sigs if s["r"] is not None]
    # 每根 K 棒當時的決策流程（游標移到哪根就看哪根的判讀）；欄位縮短以控制檔案大小
    ladders = []
    for i in range(first, n):
        L = pdl.ladder(res, i)
        ladders.append({"st": [[x["a"], x["s"]] for x in L["steps"]], "d": L["decision"], "p": L["plan"],
                        "c": [[x["n"], x["ok"]] for x in L["checks"]], "sc": L["score"], "rw": L["rows"]})
    return {"bars": bars, "swings": swings, "patterns": pats, "signals": sigs, "ladders": ladders,
            "ladder_q": [x["q"] for x in pdl.ladder(res, n - 1)["steps"]], "playbook": pdl.PLAYBOOK,
            "snapshot": json.loads(json.dumps(pa.snapshot(res), default=str)),
            "eval": {"trades": len(closed), "win_rate": round(sum(x > 0 for x in closed) / len(closed), 3) if closed else None,
                     "avg_r": round(sum(closed) / len(closed), 3) if closed else None, "cost_pct": cost_pct}}


def _write(ticker: str, name: str, df: pd.DataFrame, show_from: str, cost: float) -> dict:
    out = {"ticker": ticker, "name": name, **build(df, show_from, cost)}
    sid = ticker.split(".")[0]
    (OUT / f"pa-demo-{sid}.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    last, snap = out["bars"][-1], out["snapshot"]
    return {"id": sid, "name": name, "ticker": ticker, "date": last["t"], "close": last["c"],
            "regime": snap["regime"], "signals": len(out["signals"]), "pending": len(snap["pending_patterns"])}


def _update_index(entries: list[dict]) -> None:
    p = OUT / "pa-demo-index.json"
    try:
        old = {e["id"]: e for e in json.loads(p.read_text(encoding="utf-8"))["stocks"]}
    except (OSError, ValueError, KeyError):
        old = {}
    old.update({e["id"]: e for e in entries})
    p.write_text(json.dumps({"updated": pd.Timestamp.now(tz="Asia/Taipei").isoformat(timespec="minutes"),
                             "stocks": list(old.values())}, ensure_ascii=False, indent=1), encoding="utf-8")


def watchlist_ids() -> list[tuple[str, str]]:
    """台股觀察名單：沿用 tw-semis.json（名單來自 Neon tw_watchlist）。"""
    d = json.loads((OUT / "tw-semis.json").read_text(encoding="utf-8"))
    return [(sid, v.get("name") or sid) for sid, v in d["stocks"].items()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ticker", help="單一 Yahoo 代號（例如 2330.TW、NVDA）；省略則跑整份台股觀察名單")
    ap.add_argument("--name", default="")
    ap.add_argument("--start", default="2025-01-01")
    ap.add_argument("--show-from", default="2025-05-01")
    ap.add_argument("--cost", type=float, default=0.585)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    entries, errors = [], []
    jobs = [(a.ticker, a.name or a.ticker)] if a.ticker else watchlist_ids()
    for k, (sym, name) in enumerate(jobs):
        if k:
            __import__("time").sleep(2)       # 檔與檔之間稍等，避免 Yahoo 限流
        cands = [sym] if "." in sym or not sym[:1].isdigit() else [f"{sym}.TW", f"{sym}.TWO"]   # 上市找不到再試上櫃
        for t in cands:
            try:
                e = _write(t, name, download(t, a.start), a.show_from, a.cost)
                entries.append(e)
                print(f"{t} {name}：{e['date']} 收 {e['close']}，{e['regime']}，{e['signals']} 筆訊號")
                break
            except Exception as ex:  # noqa: BLE001
                last_err = f"{t}: {ex!r}"
        else:
            errors.append(last_err)
            print("失敗", last_err)
    if entries:
        _update_index(entries)
    if errors:
        print("::warning::部分代號失敗（沿用舊資料）：" + "; ".join(errors))
    if errors and not entries:
        raise SystemExit("全部失敗：" + "; ".join(errors))


if __name__ == "__main__":
    main()
