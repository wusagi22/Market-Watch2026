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
    if not ticker.endswith("=X"):          # 匯率沒有成交量，不能用量濾掉非交易日
        df = df[df["volume"] > 0]
    df = df.dropna(subset=["open", "high", "low", "close"])
    if ticker.endswith((".TW", ".TWO")):
        df["volume"] = (df["volume"] / 1000).round()
    return df


# 有 ADR 的台股：代號 → (ADR 代號, 1 ADR 代表幾股普通股)；與 tw_semis.py 的 ADR 對照一致
ADR = {"2330": ("TSM", 5), "2303": ("UMC", 5), "3711": ("ASX", 2), "2412": ("CHT", 10)}


def _closed_us_bars(df: pd.DataFrame) -> pd.DataFrame:
    """美股盤中跑的話，最後一根是還沒收盤的半根 → 丟掉，只留已收盤的日 K。"""
    now = pd.Timestamp.now(tz="America/New_York")
    if len(df) and df.index[-1].date() == now.date() and (now.hour, now.minute) < (16, 10):
        df = df.iloc[:-1]
    return df


def adr_block(sid: str, tw: pd.DataFrame, show_from: str, adr_df: pd.DataFrame | None = None,
              fx_df: pd.DataFrame | None = None) -> dict | None:
    """ADR 收盤、換算台幣每股價格、對台股收盤的溢價、隔天台股開盤參考。
    換算價 = ADR × USD/TWD ÷ 每 ADR 股數。溢價以「同一個日曆日」的台股收盤比較（ADR 晚於台股收盤，代表當晚美股的看法）。"""
    if sid not in ADR:
        return None
    sym, ratio = ADR[sid]
    if adr_df is None:
        adr_df = _closed_us_bars(download(sym, str(tw.index[0].date())))
    if fx_df is None:
        fx_df = download("TWD=X", str(tw.index[0].date()))
    a = adr_df["close"].rename("adr")
    fx = fx_df["close"].rename("fx").reindex(a.index.union(fx_df.index)).ffill().reindex(a.index)
    eq = (a * fx / ratio).rename("eq")
    j = pd.concat([a, fx, eq, tw["close"].rename("tw")], axis=1)
    j["tw"] = j["tw"].ffill()
    j = j.dropna(subset=["adr", "fx", "tw"])
    j["prem"] = (j["eq"] / j["tw"] - 1) * 100
    if j.empty:
        print(f"  {sid} ADR：{sym} 或匯率沒有可對齊的資料（ADR {len(adr_df)} 根、匯率 {len(fx_df)} 根）")
        return None
    last, prev = j.iloc[-1], j.iloc[-2] if len(j) > 1 else j.iloc[-1]
    eq_chg = (last["eq"] / prev["eq"] - 1) * 100
    tw_last_date, tw_last = tw.index[-1], float(tw["close"].iloc[-1])
    overnight = j.index[-1] >= tw_last_date           # ADR 的最新收盤是否在台股最後一根之後（＝隔天開盤參考）
    series = [{"t": str(d.date()), "eq": round(float(r["eq"]), 2), "adr": round(float(r["adr"]), 2), "p": round(float(r["prem"]), 2)}
              for d, r in j.iterrows() if d >= pd.Timestamp(show_from) and d in tw.index]
    return {"symbol": sym, "ratio": ratio, "us_date": str(j.index[-1].date()), "close": round(float(last["adr"]), 2),
            "chg_pct": round(float((last["adr"] / prev["adr"] - 1) * 100), 2), "fx": round(float(last["fx"]), 3),
            "eq": round(float(last["eq"]), 2), "eq_chg_pct": round(float(eq_chg), 2),
            "tw_date": str(tw_last_date.date()), "tw_close": tw_last,
            "premium_pct": round(float((last["eq"] / tw_last - 1) * 100), 2),
            "premium_avg_120d": round(float(j["prem"].tail(120).mean()), 2),
            "overnight": bool(overnight),
            "open_ref": round(tw_last * (1 + eq_chg / 100), 2) if overnight else None,
            "series": series}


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


def _clean(o):
    """NaN / inf 不是合法 JSON（瀏覽器 JSON.parse 會整份失敗），一律轉成 null。"""
    if isinstance(o, float):
        return None if o != o or o in (float("inf"), float("-inf")) else o
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def _write(ticker: str, name: str, df: pd.DataFrame, show_from: str, cost: float, fetched_at: str) -> dict:
    out = {"ticker": ticker, "name": name, "fetched_at": fetched_at, **build(df, show_from, cost)}
    sid = ticker.split(".")[0]
    try:
        adr = adr_block(sid, df, show_from) if ticker.endswith((".TW", ".TWO")) else None
    except Exception as e:  # noqa: BLE001  ADR 失敗不影響主資料
        print(f"  {sid} ADR 失敗：{e!r}")
        adr = None
    if adr:
        out["adr"] = adr
    out = _clean(out)
    (OUT / f"pa-demo-{sid}.json").write_text(json.dumps(out, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    last, snap = out["bars"][-1], out["snapshot"]
    return {"id": sid, "name": name, "ticker": ticker, "fetched_at": fetched_at, "date": last["t"], "close": last["c"],
            "regime": snap["regime"], "signals": len(out["signals"]), "pending": len(snap["pending_patterns"])}


def _update_index(entries: list[dict], fetched_at: str) -> None:
    p = OUT / "pa-demo-index.json"
    try:
        old = {e["id"]: e for e in json.loads(p.read_text(encoding="utf-8"))["stocks"]}
    except (OSError, ValueError, KeyError):
        old = {}
    old.update({e["id"]: e for e in entries})
    p.write_text(json.dumps({"updated": fetched_at,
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
    fetched_at = pd.Timestamp.now(tz="Asia/Taipei").isoformat(timespec="minutes")  # 本次取數時間（台北時間），寫進每檔 JSON 與索引
    entries, errors = [], []
    jobs = [(a.ticker, a.name or a.ticker)] if a.ticker else watchlist_ids()
    for k, (sym, name) in enumerate(jobs):
        if k:
            __import__("time").sleep(2)       # 檔與檔之間稍等，避免 Yahoo 限流
        cands = [sym] if "." in sym or not sym[:1].isdigit() else [f"{sym}.TW", f"{sym}.TWO"]   # 上市找不到再試上櫃
        for t in cands:
            try:
                e = _write(t, name, download(t, a.start), a.show_from, a.cost, fetched_at)
                entries.append(e)
                print(f"{t} {name}：{e['date']} 收 {e['close']}，{e['regime']}，{e['signals']} 筆訊號")
                break
            except Exception as ex:  # noqa: BLE001
                last_err = f"{t}: {ex!r}"
        else:
            errors.append(last_err)
            print("失敗", last_err)
    if entries:
        _update_index(entries, fetched_at)
    if errors:
        print("::warning::部分代號失敗（沿用舊資料）：" + "; ".join(errors))
    if errors and not entries:
        raise SystemExit("全部失敗：" + "; ".join(errors))


if __name__ == "__main__":
    main()
