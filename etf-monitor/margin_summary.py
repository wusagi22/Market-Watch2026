# ============================================================
# margin_summary.py — 全市場融資餘額（信用交易）for the daily report
#
# 資料來源：TWSE MI_MARGN 官方（selectType=MS「信用交易統計」），免 token。
#   https://www.twse.com.tw/exchangeReport/MI_MARGN?response=json&date=YYYYMMDD&selectType=MS
#   回傳 tables 結構；第一表「信用交易統計」有三列：
#     融資(交易單位) / 融券(交易單位) / 融資金額(仟元)，
#     每列：[項目, 買進, 賣出, 現金(券)償還, 前日餘額, 今日餘額]。
#
# 時點：MI_MARGN 約 21:00 才公布；日報管線 08:00 跑，取得到的是前一
# 交易日的數字。找不到當日時往回找最多 5 天（週末／假日），並在段落
# 標明資料日期。取不到或算術自查不過 → 回傳 None，報告留白，絕不沿
# 用舊數字（與路透社／影響因素章節同一規則）。
#
# 解讀門檻是固定文字規則（不是模型、不是預測）：
#   融資餘額單日 ±3% 為「大幅」；融券餘額單日 ±5% 為「明顯」。
#   11-19 實例：融資餘額 −4.66%（大減）、融券 +8.41%（增加）。
# ============================================================

import datetime
import json

import requests

MI_MARGN_URL = (
    "https://www.twse.com.tw/exchangeReport/MI_MARGN"
    "?response=json&date={date}&selectType=MS"
)
WALKBACK_DAYS = 5
MARGIN_BIG_MOVE_PCT = 3.0   # 融資餘額單日「大幅」門檻（百分點）
SHORT_BIG_MOVE_PCT = 5.0    # 融券餘額單日「明顯」門檻（百分點）
AMOUNT_SHARES_GAP_PP = 1.0  # 金額跌幅比張數跌幅多出多少才提「高價部位先被砍」
_TIMEOUT = 20

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0 Safari/537.36"
    )
}


def _to_int(raw) -> int:
    return int(str(raw).replace(",", "").strip())


def _fetch_payload(date_str: str):
    """抓一天的 MI_MARGN 原始 JSON；失敗回傳 None（不拋錯）。"""
    try:
        resp = requests.get(
            MI_MARGN_URL.format(date=date_str), headers=_HEADERS, timeout=_TIMEOUT
        )
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return None


def _parse_margin_payload(payload) -> dict | None:
    """解析 MI_MARGN tables，算術自查不過回傳 None。"""
    if not isinstance(payload, dict) or payload.get("stat") != "OK":
        return None
    table = None
    for t in payload.get("tables") or []:
        if isinstance(t, dict) and "信用交易統計" in str(t.get("title") or ""):
            table = t
            break
    if table is None:
        return None
    rows = {}
    for row in table.get("data") or []:
        if len(row) >= 6:
            rows[str(row[0]).strip()] = row[1:6]
    try:
        mg = [_to_int(v) for v in rows["融資(交易單位)"]]
        st = [_to_int(v) for v in rows["融券(交易單位)"]]
        am = [_to_int(v) for v in rows["融資金額(仟元)"]]
    except (KeyError, ValueError):
        return None
    # 算術自查（買進／賣出／償還的方向：融資買進加餘額、賣出減餘額；
    # 融券相反，賣出加餘額、買進是回補減餘額）。
    if mg[3] + mg[0] - mg[1] - mg[2] != mg[4]:
        return None
    if st[3] - st[0] + st[1] - st[2] != st[4]:
        return None
    if am[3] + am[0] - am[1] - am[2] != am[4]:
        return None

    def _pct(today: int, prev: int) -> float:
        return round((today - prev) / prev * 100, 2) if prev else 0.0

    date_raw = str(payload.get("date") or "")
    date_iso = (
        f"{date_raw[:4]}-{date_raw[4:6]}-{date_raw[6:8]}"
        if len(date_raw) == 8 and date_raw.isdigit()
        else date_raw
    )
    return {
        "date": date_iso,
        "margin_balance_100m": round(am[4] / 100_000, 2),  # 仟元 → 億元
        "margin_balance_chg_100m": round((am[4] - am[3]) / 100_000, 2),
        "margin_balance_pct": _pct(am[4], am[3]),
        "margin_shares": mg[4],
        "margin_shares_chg": mg[4] - mg[3],
        "margin_shares_pct": _pct(mg[4], mg[3]),
        "short_shares": st[4],
        "short_shares_chg": st[4] - st[3],
        "short_shares_pct": _pct(st[4], st[3]),
    }


def fetch_margin_summary(ref_date: datetime.date | None = None) -> dict | None:
    """取最新可得的一日全市場融資餘額。ref_date 預設今天（台北），從
    前一日往回找最多 WALKBACK_DAYS 天。"""
    tz = datetime.timezone(datetime.timedelta(hours=8))
    today = ref_date or datetime.datetime.now(tz).date()
    for back in range(1, WALKBACK_DAYS + 1):
        day = today - datetime.timedelta(days=back)
        payload = _fetch_payload(day.strftime("%Y%m%d"))
        parsed = _parse_margin_payload(payload) if payload else None
        if parsed is not None:
            return parsed
    return None


def interpret(summary: dict) -> list[str]:
    """固定文字規則解讀（描述性，不做預測、不接分批規則）。"""
    lines = []
    pct = summary["margin_balance_pct"]
    if pct <= -MARGIN_BIG_MOVE_PCT:
        lines.append("融資餘額單日大減，槓桿多頭去槓桿（斷頭／追繳、停損、主動降槓桿）")
    elif pct >= MARGIN_BIG_MOVE_PCT:
        lines.append("融資餘額單日大增，散戶槓桿升溫（過熱訊號，不是買訊）")
    else:
        lines.append("融資餘額單日變化不大")
    spct = summary["short_shares_pct"]
    if spct >= SHORT_BIG_MOVE_PCT:
        lines.append("融券餘額增加，新開空單多於回補")
    elif spct <= -SHORT_BIG_MOVE_PCT:
        lines.append("融券餘額減少，空單回補多於新開")
    else:
        lines.append("融券餘額單日變化不大")
    if pct < summary["margin_shares_pct"] - AMOUNT_SHARES_GAP_PP:
        lines.append("融資餘額金額跌幅大於張數跌幅，被砍的部位多半是高價買進的（參考解讀）")
    return lines


def _fmt_signed(value, decimals: int = 2, unit: str = "") -> str:
    sign = "+" if value > 0 else ("−" if value < 0 else "")
    return f"{sign}{abs(value):,.{decimals}f}{unit}"


def build_margin_lines(summary: dict | None = None) -> list[str]:
    """組出日報段落。summary 為 None 時回傳留白段落（不沿用舊數字）。"""
    if summary is None:
        return [
            "## 💰 全市場融資餘額（信用交易）",
            "本日融資餘額未能取得（來源失敗），以下留白。",
        ]
    reading = "；".join(interpret(summary))
    return [
        "## 💰 全市場融資餘額（信用交易）",
        f"資料日期：{summary['date']}（TWSE MI_MARGN 官方，今日餘額；"
        "TWSE 註明以次日核對後的前日餘額為準，次日可能修正）",
        "",
        f"- **融資餘額 {summary['margin_balance_100m']:,.2f} 億元**，較前日 "
        f"{_fmt_signed(summary['margin_balance_chg_100m'], 2, ' 億元')}（"
        f"{_fmt_signed(summary['margin_balance_pct'], 2, '%')}）；"
        f"融資張數 {summary['margin_shares']:,} 張（"
        f"{_fmt_signed(summary['margin_shares_chg'], 0, ' 張')}，"
        f"{_fmt_signed(summary['margin_shares_pct'], 2, '%')}）。",
        f"- **融券餘額 {summary['short_shares']:,} 張**，較前日 "
        f"{_fmt_signed(summary['short_shares_chg'], 0, ' 張')}（"
        f"{_fmt_signed(summary['short_shares_pct'], 2, '%')}）。",
        f"- 解讀：{reading}。",
        "",
        "如何解讀融資餘額：",
        "- 融資餘額是散戶槓桿的溫度計：暴增通常是過熱，不是買訊；大減反映去槓桿的賣壓。",
        "- 單日急降是去槓桿的訊號，不代表底部；底部是幾天到幾週的打底過程。",
    ]
