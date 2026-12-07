# ============================================================
# night_open.py — 夜盤開盤分析：昨晚夜盤 + ADR → 今日開盤缺口推算
#
# 兩個去處共用同一組數字（同一模組、同一來源）：
#   1. 每日日報 etf-monitor/README.md 的「夜盤開盤分析」段落
#      （main.py 接線，08:00 管線自動填入）
#   2. Market-Watch2026 台灣頁 taiwan.html 的「夜盤開盤分析」卡片
#      （讀 docs/reports/night-open.json，由本模組寫入）
#
# 資料來源：
#   - 夜盤：FinMind TaiwanFuturesDaily（TAIFEX 資料，免 token 亦可，
#     token 來自 FINMIND_TOKEN）。TX 台指期 + CDF 台積電期貨。
#     after_market 日期 D ＝ D-1 15:00 至 D 05:00 的夜盤。
#     漲跌幅以「前一日盤結算價」為基準（與 TAIFEX 日報表盤後列一致，
#     也是缺口模型驗證時用的定義）；結算價缺失時退回前一日盤收盤價，
#     並在輸出標明 night_base。
#   - ADR：Yahoo Finance（TSM）。前收：TWSE 官方——加權 FMTQIK、
#     台積電 STOCK_DAY（Yahoo ^TWII 晨間常晚一天，不用）。
#
# 缺口模型（2026-11-04 驗證定版，使用者 核准；只估開盤缺口，不預測全天）：
#   加權缺口 ＝ 0.0382 ＋ 0.0607×ADR% ＋ 0.3936×夜盤%
#   台積電缺口 ＝ 0.0305 ＋ 0.2170×ADR% ＋ 0.9639×夜盤%
#   誤差帶（測試集）：加權 ±0.33、台積電 ±0.73 個百分點；五期實測約 ±1.08。
#
# 時點：夜盤 05:00 結束；日報管線 08:00 跑，取最新可得的一期夜盤
# （往回找最多 4 天，含週末：週五夜盤標為週六，推算週一開盤）。
# 目標開盤日＝夜盤日期為平日就是當日，週六→下週一（假日未處理，
# 段落與卡片都會標明推算日期）。取不到當期夜盤／ADR／前收 →
# 回傳 None：日報留白、JSON 寫 null，絕不用舊數字推算。
# ============================================================

import datetime
import json
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from redact import redact

FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"
SGT = ZoneInfo("Asia/Singapore")
WALKBACK_DAYS = 4
TSMC_FUTURES_CODE = "CDF"  # 台積電期貨（FinMind TaiwanFuturesDaily data_id）

# 缺口模型係數（見模組說明；驗證報告見
# ~/workspace/your_files/taiwan-gap-model-validation-2026-11-04.md）
TAIEX_INTERCEPT, TAIEX_ADR, TAIEX_NIGHT, TAIEX_BAND = 0.0382, 0.0607, 0.3936, 0.33
TSMC_INTERCEPT, TSMC_ADR, TSMC_NIGHT, TSMC_BAND = 0.0305, 0.2170, 0.9639, 0.73

_TIMEOUT = 30


def _finmind_fetch(dataset, data_id, start, token=None, retries=2):
    params = {"dataset": dataset, "start_date": start}
    if data_id:
        params["data_id"] = data_id
    headers = {}
    if token:
        params["token"] = token
        headers["Authorization"] = f"Bearer {token}"
    last_err = None
    for attempt in range(retries + 1):
        try:
            r = requests.get(FINMIND_URL, params=params, headers=headers, timeout=_TIMEOUT)
            r.raise_for_status()
            body = r.json()
            if body.get("status") not in (200, None):
                raise RuntimeError(f"{dataset}: {body.get('msg')}")
            return body.get("data", []) or []
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(redact(f"FinMind fetch failed for {dataset}/{data_id}: {last_err}"))


def _twse_fmtqik(date_str: str):
    """TWSE FMTQIK 單日加權收盤指數（官方）；無資料回傳 None。
    注意：FMTQIK 回傳整月資料，須按民國日期對到指定那天，不能取 rows[0]。"""
    url = ("https://www.twse.com.tw/exchangeReport/FMTQIK"
           f"?response=json&date={date_str}")
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=_TIMEOUT)
        r.raise_for_status()
        body = r.json()
        rows = body.get("data") or []
        if body.get("stat") != "OK" or not rows:
            return None
        roc = f"{int(date_str[:4]) - 1911}/{date_str[4:6]}/{date_str[6:8]}"
        for row in rows:
            if str(row[0]).strip() == roc:
                return float(str(row[4]).replace(",", ""))
        return None
    except Exception:
        return None


def _twse_stock_day_close(stock_no: str, prev_date: datetime.date):
    """TWSE STOCK_DAY：取不大於 prev_date 的最後一筆收盤價。
    抓兩次比對（STOCK_DAY plain fetch 曾回傳舊快取）；兩次不一致
    或無資料時回傳 None，由呼叫端退回 Yahoo。"""
    month = prev_date.strftime("%Y%m01")
    url = ("https://www.twse.com.tw/exchangeReport/STOCK_DAY"
           f"?response=json&date={month}&stockNo={stock_no}")

    def _once():
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=_TIMEOUT)
            r.raise_for_status()
            body = r.json()
            rows = body.get("data") or []
            if body.get("stat") != "OK" or not rows:
                return None
            prev = prev_date.strftime("%Y%m%d")
            cand = [x for x in rows if str(x[0]).replace("/", "") <= prev]
            if not cand:
                return None
            last = cand[-1]
            return (str(last[0]), float(str(last[6]).replace(",", "")))
        except Exception:
            return None

    first, second = _once(), _once()
    if first is not None and first == second:
        return first
    return None


def _yahoo_closes(symbol, period="10d"):
    """回傳 [(date, close)]，由舊到新；失敗時拋出例外。"""
    import yfinance as yf

    df = yf.download(symbol, period=period, progress=False, auto_adjust=False)
    if df is None or df.empty:
        raise RuntimeError(f"Yahoo {symbol}: empty")
    s = df["Close"]
    if hasattr(s, "columns"):
        s = s.iloc[:, 0]
    idx = s.index
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    out = []
    for d, v in zip(idx, s):
        try:
            out.append((str(d.date()), float(v)))
        except (TypeError, ValueError):
            continue
    out = [(d, v) for d, v in out if v == v]
    if len(out) < 2:
        raise RuntimeError(f"Yahoo {symbol}: too few points")
    return out


def _front(rows):
    """每日期貨列中取近月：6 碼純月份契約、成交量最大者。"""
    outright = [
        r for r in rows
        if len(str(r.get("contract_date", ""))) == 6
        and str(r.get("contract_date", "")).isdigit()
        and r.get("close")
    ]
    if not outright:
        return None
    return max(outright, key=lambda r: float(r.get("volume") or 0))


def _pct(new, old):
    return round((new / old - 1) * 100, 2) if old else None


def _target_date(night_date: datetime.date) -> datetime.date:
    """夜盤結束日 → 推算開盤日：平日就是當日，週六→下週一。"""
    d = night_date
    while d.weekday() >= 5:  # 5=週六、6=週日
        d += datetime.timedelta(days=1)
    return d


def _night_block(rows, night_date_str):
    """一檔期貨的夜盤區塊：回傳 (夜盤收, 前結算價, 基準, 成交量, 契約月份) 或 None。"""
    am = [r for r in rows if r.get("trading_session") == "after_market"
          and str(r.get("date")) == night_date_str]
    am_row = _front(am)
    if am_row is None:
        return None
    pos_dates = sorted({str(r.get("date")) for r in rows
                        if r.get("trading_session") == "position"
                        and str(r.get("date")) < night_date_str})
    if not pos_dates:
        return None
    prev_date = pos_dates[-1]
    pos = [r for r in rows if r.get("trading_session") == "position"
           and str(r.get("date")) == prev_date
           and str(r.get("contract_date")) == str(am_row.get("contract_date"))]
    if not pos:
        return None
    prow = pos[0]
    settle = float(prow.get("settlement_price") or 0)
    close = float(prow.get("close") or 0)
    base, base_name = (settle, "settlement") if settle > 0 else (close, "close")
    if base <= 0:
        return None
    night_close = float(am_row["close"])
    return {
        "contract": str(am_row["contract_date"]),
        "night_close": night_close,
        "prev_settle": base,
        "prev_date": prev_date,
        "night_base": base_name,
        "chg_pts": round(night_close - base, 2),
        "night_pct": _pct(night_close, base),
        "volume": int(float(am_row.get("volume") or 0)),
    }


def fetch_night_open(ref_date: datetime.date | None = None, token=None) -> dict | None:
    """取最新一期夜盤，推算開盤缺口。取不到回傳 None（不拋錯，由呼叫端留白）。"""
    try:
        return _fetch_night_open(ref_date, token)
    except Exception:
        return None


def _fetch_night_open(ref_date, token):
    import os

    token = token or os.getenv("FINMIND_TOKEN") or None
    today = ref_date or datetime.datetime.now(SGT).date()
    start = (today - datetime.timedelta(days=14)).isoformat()
    tx_rows = _finmind_fetch("TaiwanFuturesDaily", "TX", start, token)
    am_dates = sorted({str(r.get("date")) for r in tx_rows
                       if r.get("trading_session") == "after_market"})
    night_date_str = None
    for back in range(0, WALKBACK_DAYS + 1):
        cand = (today - datetime.timedelta(days=back)).isoformat()
        if cand in am_dates:
            night_date_str = cand
            break
    if night_date_str is None:
        return None
    night_date = datetime.date.fromisoformat(night_date_str)
    tx = _night_block(tx_rows, night_date_str)
    if tx is None:
        return None

    # 台積電期貨夜盤（展示用；缺失不影響缺口推算）
    tsmc_fut = None
    try:
        cdf_rows = _finmind_fetch("TaiwanFuturesDaily", TSMC_FUTURES_CODE, start, token)
        tsmc_fut = _night_block(cdf_rows, night_date_str)
    except Exception:
        tsmc_fut = None

    # ADR（Yahoo TSM 最近兩個收盤）；最後一根不得比前一交易日舊超過 4 天
    # （Yahoo 延遲時寧可留白，不拿舊數字推算）
    tsm = _yahoo_closes("TSM")
    adr_pct = _pct(tsm[-1][1], tsm[-2][1])
    last_us = datetime.date.fromisoformat(tsm[-1][0])
    prev_date = datetime.date.fromisoformat(tx["prev_date"])
    if adr_pct is None or (prev_date - last_us).days > 4:
        return None

    # 前收：加權用 TWSE FMTQIK 官方（Yahoo ^TWII 晨間常晚一天，實測 11-20
    # 08:40 仍停在 11-18）；台積電用 TWSE STOCK_DAY（兩次比對一致才採用），
    # 否則退回 Yahoo（且日期須等於前一交易日）。
    taiex_prev = None
    for back in range(0, WALKBACK_DAYS + 1):
        cand = prev_date - datetime.timedelta(days=back)
        taiex_prev = _twse_fmtqik(cand.strftime("%Y%m%d"))
        if taiex_prev is not None:
            break
    tsmc_prev = None
    sd = _twse_stock_day_close("2330", prev_date)
    if sd is not None:
        tsmc_prev = sd[1]
    else:
        closes_2330 = _yahoo_closes("2330.TW")
        if closes_2330 and closes_2330[-1][0] == prev_date.isoformat():
            tsmc_prev = closes_2330[-1][1]
    if taiex_prev is None or tsmc_prev is None:
        return None

    night_pct = tx["night_pct"]
    taiex_gap = round(TAIEX_INTERCEPT + TAIEX_ADR * adr_pct + TAIEX_NIGHT * night_pct, 2)
    tsmc_gap = round(TSMC_INTERCEPT + TSMC_ADR * adr_pct + TSMC_NIGHT * night_pct, 2)
    target = _target_date(night_date)
    weekday = "一二三四五六日"[target.weekday()]
    return {
        "version": 1,
        "night_date": night_date_str,
        "target_date": target.isoformat(),
        "target_weekday": weekday,
        "tx": tx,
        "tsmc_fut": tsmc_fut,
        "adr": {"close": round(tsm[-1][1], 2), "pct": adr_pct, "prev_close": round(tsm[-2][1], 2)},
        "prev_close": {"taiex": round(taiex_prev, 2), "tsmc": round(tsmc_prev, 2)},
        "gap": {
            "taiex_pct": taiex_gap,
            "taiex_open": round(taiex_prev * (1 + taiex_gap / 100), 0),
            "taiex_band": TAIEX_BAND,
            "tsmc_pct": tsmc_gap,
            "tsmc_open": round(tsmc_prev * (1 + tsmc_gap / 100), 0),
            "tsmc_band": TSMC_BAND,
        },
        "night_base": tx["night_base"],
    }


def _fmt_signed(value, decimals=2, unit=""):
    if value is None:
        return "—"
    sign = "+" if value > 0 else ("−" if value < 0 else "")
    return f"{sign}{abs(value):,.{decimals}f}{unit}"


def build_night_open_lines(summary: dict | None = None) -> list[str]:
    """組出日報段落。summary 為 None 時回傳留白段落（不沿用舊數字）。"""
    if summary is None:
        return [
            "## 🌙 夜盤開盤分析（Night Session → Open）",
            "本日夜盤開盤分析未能取得（來源失敗），以下留白。",
        ]
    tx = summary["tx"]
    fut = summary.get("tsmc_fut")
    gap = summary["gap"]
    lines = [
        "## 🌙 夜盤開盤分析（Night Session → Open）",
        f"夜盤日期：{summary['night_date']}（截至當日 05:00，FinMind／TAIFEX 資料）；"
        f"推算 {summary['target_date']}（週{summary['target_weekday']}）開盤。",
        "",
        f"- 台指期 {tx['contract']} 夜盤收 {tx['night_close']:,.0f}（"
        f"{_fmt_signed(tx['chg_pts'], 0, '，')}"
        f"{_fmt_signed(tx['night_pct'], 2, '%')}，以 {tx['prev_date']} 日盤結算價 "
        f"{tx['prev_settle']:,.0f} 為基準）；夜盤基差 "
        f"{tx['night_close'] - summary['prev_close']['taiex']:,.2f}（"
        f"{'逆價差' if tx['night_close'] < summary['prev_close']['taiex'] else '正價差'}）；"
        f"成交 {tx['volume']:,} 口。",
    ]
    if fut is not None:
        lines.append(
            f"- 台積電期貨 {fut['contract']} 夜盤收 {fut['night_close']:,.0f}（"
            f"{_fmt_signed(fut['chg_pts'], 0, '，')}"
            f"{_fmt_signed(fut['night_pct'], 2, '%')}，以結算價 "
            f"{fut['prev_settle']:,.0f} 為基準）；成交 {fut['volume']:,} 口。"
        )
    lines += [
        f"- ADR：TSM {summary['adr']['close']:,.2f} 美元（{_fmt_signed(summary['adr']['pct'], 2, '%')}）。",
        f"- 缺口模型推算今日開盤：加權約 {gap['taiex_open']:,.0f} 點（"
        f"{_fmt_signed(gap['taiex_pct'], 2, '%')}，誤差帶 ±{gap['taiex_band']} 個百分點）；"
        f"台積電約 {gap['tsmc_open']:,.0f} 元（{_fmt_signed(gap['tsmc_pct'], 2, '%')}，"
        f"誤差帶 ±{gap['tsmc_band']} 個百分點）。",
        "- 推算不是預測：實際開盤由 09:00 集合競價決定；開盤缺口不等於全天方向。",
        "",
        "如何解讀夜盤開盤分析：",
        "- 夜盤 15:00 至隔日 05:00 橫跨美股時段，是市場對隔夜消息的即時定價；驗證顯示夜盤是估計開盤缺口最強的單一特徵，ADR 補上台積電自家的美國定價。",
        "- 誤差帶為測試集數字，五期實測平均誤差約 ±1.08 個百分點，比誤差帶寬；缺口估得準，不代表當天會怎麼走。",
    ]
    return lines


def write_night_open_json(summary: dict | None = None, path=None) -> None:
    """寫 docs/reports/night-open.json 供台灣頁卡片讀取。
    summary 為 None 時寫 null 內容（卡片顯示「尚未產生」，不沿用舊數字）。"""
    now = datetime.datetime.now(SGT).strftime("%Y-%m-%d %H:%M:%S")
    payload = {"version": 1, "updatedAt": now, "night_open": summary}
    out = Path(path) if path else Path(__file__).parent.parent / "docs" / "reports" / "night-open.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n", encoding="utf-8")
    try:
        shown = out.relative_to(Path(__file__).parent.parent)
    except ValueError:
        shown = out
    print(f"📄 {shown} 已更新")
