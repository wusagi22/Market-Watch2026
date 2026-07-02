# ============================================================
# watchlist.py — 監測名單載入（Neon PostgreSQL）
# ============================================================

from __future__ import annotations

import datetime
import os
from typing import TypedDict

import psycopg

DEFAULT_META: dict[str, str] = {
    "category": "自訂標的",
    "vol_profile": "待評估",
    "role": "使用者新增監測標的",
    "bull_market": "—",
    "bear_market": "—",
}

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
    code: str
    name: str


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL 環境變數未設定，無法連線 Neon 讀取監測名單")
    return url


def _build_info(code: str, name: str) -> dict[str, str]:
    meta = KNOWN_META.get(code, DEFAULT_META)
    return {"name": name, **meta}


def load_watchlist_items() -> list[WatchlistItem]:
    """從 Neon watchlist 資料表讀取監測名單。"""
    with psycopg.connect(_database_url()) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT code, name FROM watchlist ORDER BY id")
            rows = cur.fetchall()

    return [{"code": code, "name": name} for code, name in rows]


def load_watchlist() -> dict[str, dict[str, str]]:
    """回傳 {code: info_dict}，供 main.py 分析流程使用。"""
    items = load_watchlist_items()
    if not items:
        raise RuntimeError("監測名單為空，請透過 UI 新增標的至 Neon watchlist 資料表")

    return {
        item["code"]: _build_info(item["code"], item["name"])
        for item in items
    }


def format_symbol_label(code: str, name: str) -> str:
    """報告用：代碼 - 名稱"""
    return f"{code} - {name}"


def write_root_readme() -> None:
    """更新 repo 根目錄 README：監測名單表格 + Cloudflare UI 連結。"""
    from pathlib import Path

    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    items = load_watchlist_items()
    ui_url = os.environ.get("WATCHLIST_UI_URL", "https://your-project.pages.dev/watchlist")
    root_readme_path = Path(__file__).parent.parent / "README.md"

    lines = [
        "# 📊 ETF 風險與市場監控儀表板",
        "",
        "這是一個自動化的投資輔助系統，每天會自動抓取市場數據與新聞情緒，並生成分析報告。",
        "",
        "---",
        "",
        "## 📋 監測名單 (Watch List)",
        "",
        "| 代碼 | 名稱 |",
        "|------|------|",
    ]

    for item in items:
        lines.append(f"| **{item['code']}** | {item['name']} |")

    lines += [
        "",
        f"👉 **[開啟管理介面 (UI)]({ui_url})**",
        "",
        "_資料來源：Neon PostgreSQL `watchlist` 資料表_",
        "",
        "---",
        "",
        "## 📈 每日監控報表 (自動更新)",
        "",
        "| 報表類型 | 說明 |",
        "| :--- | :--- |",
        "| **[📊 ETF 風險詳細監測報告](etf-monitor/README.md)** | 包含五層買入決策框架、MACD/MA 技術分析及各標的風險評估。 |",
        "| **[💬 每日市場情緒討論表](etf-monitor/MARKET_BUZZ.md)** | 彙整全球重要 RSS 新聞、恐慌貪婪指數及市場熱門話題與情緒分數。 |",
        "",
        "---",
        "",
        "### ℹ️ 關於本專案",
        "* **自動更新時間**：每天 UTC 00:00 (新加坡時間上午 8:00)",
        f"* **最後更新時間**：`{now}`",
        "",
        "> *本系統僅作為投資參考，不構成任何財務建議。*",
        "",
    ]

    root_readme_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"📄 {root_readme_path.name} 已更新（含 Neon 監測名單）")
