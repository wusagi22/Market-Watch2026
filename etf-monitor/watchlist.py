# ============================================================
# watchlist.py — 監測名單載入（JSON 持久化）
# ============================================================

from __future__ import annotations

import json
from pathlib import Path
from typing import TypedDict

WATCHLIST_PATH = Path(__file__).parent / "data" / "watchlist.json"

DEFAULT_META: dict[str, str] = {
    "category": "自訂標的",
    "vol_profile": "待評估",
    "role": "使用者新增監測標的",
    "bull_market": "—",
    "bear_market": "—",
}

# 保留原 hardcoded 清單的戰略定位 metadata（僅供已知標的）
KNOWN_META: dict[str, dict[str, str]] = {
    "VOO": {
        "category": "核心基準",
        "vol_profile": "低 (<15%)",
        "role": "資產底座，長期持有",
        "bull_market": "穩健跟漲",
        "bear_market": "相對抗跌",
    },
    "SPY": {
        "category": "核心基準",
        "vol_profile": "低 (<15%)",
        "role": "資產底座，高流動性",
        "bull_market": "穩健跟漲",
        "bear_market": "相對抗跌",
    },
    "0050.TW": {
        "category": "核心基準",
        "vol_profile": "中 (15%-20%)",
        "role": "台股大盤與半導體權值",
        "bull_market": "強勢跟漲",
        "bear_market": "隨外資提款回撤",
    },
    "0056.TW": {
        "category": "防禦收息",
        "vol_profile": "低 (<15%)",
        "role": "創造穩定現金流",
        "bull_market": "溫和緩漲",
        "bear_market": "展現強大抗跌韌性",
    },
    "QQQ": {
        "category": "進攻引擎",
        "vol_profile": "中 (15%-25%)",
        "role": "科技巨頭資本利得增長",
        "bull_market": "領跑大盤",
        "bear_market": "回撤大於大盤",
    },
    "SMH": {
        "category": "產業進攻",
        "vol_profile": "中高 (20%-30%)",
        "role": "捕捉硬體與AI爆發力",
        "bull_market": "極度強勢",
        "bear_market": "劇烈修正",
    },
    "VIG": {
        "category": "防禦板塊",
        "vol_profile": "低 (<15%)",
        "role": "降低投組波動，股息保護",
        "bull_market": "落後大盤",
        "bear_market": "避風港效應",
    },
    "SOXL": {
        "category": "極端槓桿",
        "vol_profile": "極高 (>60%)",
        "role": "短線投機與波段暴擊",
        "bull_market": "瘋狂飆升",
        "bear_market": "毀滅性打擊",
    },
    "TQQQ": {
        "category": "極端槓桿",
        "vol_profile": "高 (45%-60%)",
        "role": "強勢多頭趨勢放大器",
        "bull_market": "大幅跑贏",
        "bear_market": "資產快速縮水",
    },
    "UVXY": {
        "category": "避險對沖",
        "vol_profile": "極高 (>60%)",
        "role": "黑天鵝系統性風險保護",
        "bull_market": "價值持續耗損",
        "bear_market": "逆勢暴漲",
    },
    "D05.SI": {
        "category": "區域金融",
        "vol_profile": "低 (<15%)",
        "role": "亞太高息防禦與降息受惠",
        "bull_market": "穩定收息",
        "bear_market": "資金避風港",
    },
    "CLR.SI": {
        "category": "實體資產",
        "vol_profile": "低 (<15%)",
        "role": "工業與物流底層現金流",
        "bull_market": "溫和收息",
        "bear_market": "抗通膨防禦",
    },
    "HST.SI": {
        "category": "實體資產",
        "vol_profile": "中低 (15%)",
        "role": "全球旅遊與商務復甦",
        "bull_market": "穩定增長",
        "bear_market": "景氣連動修正",
    },
}


class WatchlistItem(TypedDict):
    symbol: str
    name: str


def _normalize_symbol(symbol: str) -> str:
    return symbol.strip().upper()


def _build_info(symbol: str, name: str) -> dict[str, str]:
    meta = KNOWN_META.get(symbol, DEFAULT_META)
    return {"name": name, **meta}


def load_watchlist_items() -> list[WatchlistItem]:
    """從 JSON 讀取監測名單（symbol + name）。"""
    if not WATCHLIST_PATH.exists():
        return []

    try:
        raw = json.loads(WATCHLIST_PATH.read_text(encoding="utf-8"))
        items = raw.get("items", [])
        result: list[WatchlistItem] = []
        seen: set[str] = set()

        for item in items:
            if not isinstance(item, dict):
                continue
            symbol = _normalize_symbol(str(item.get("symbol", "")))
            name = str(item.get("name", "")).strip()
            if not symbol or not name or symbol in seen:
                continue
            seen.add(symbol)
            result.append({"symbol": symbol, "name": name})

        return result
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"無法讀取監測名單：{WATCHLIST_PATH}") from exc


def load_watchlist() -> dict[str, dict[str, str]]:
    """回傳 {symbol: info_dict}，供 main.py 分析流程使用。"""
    items = load_watchlist_items()
    if not items:
        raise RuntimeError(
            f"監測名單為空，請透過 UI 新增標的或編輯 {WATCHLIST_PATH}"
        )

    return {
        item["symbol"]: _build_info(item["symbol"], item["name"])
        for item in items
    }


def format_symbol_label(symbol: str, name: str) -> str:
    """報告用：代碼 - 名稱"""
    return f"{symbol} - {name}"
