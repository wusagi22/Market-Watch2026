# ============================================================
# watchlist.py — 監測名單載入（JSON 持久化）
# ============================================================

from __future__ import annotations

import datetime
import json
import os
import shutil
from pathlib import Path
from typing import TypedDict

WATCHLIST_PATH = Path(__file__).parent / "data" / "watchlist.json"
ROOT_README_PATH = Path(__file__).parent.parent / "README.md"
PAGES_DATA_PATH = Path(__file__).parent.parent / "docs" / "data" / "watchlist.json"
PAGES_REPORTS_DIR = Path(__file__).parent.parent / "docs" / "reports"
PAGES_UI_URL = os.environ.get(
    "PAGES_UI_URL",
    "https://new-market-watch2026.pages.dev/",
)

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


class WatchlistItem(TypedDict, total=False):
    symbol: str
    name: str
    createdAt: str | None


def _normalize_symbol(symbol: str) -> str:
    return symbol.strip().upper()


def _build_info(symbol: str, name: str) -> dict[str, str]:
    meta = KNOWN_META.get(symbol, DEFAULT_META)
    return {"name": name, **meta}


def _coerce_items(raw_items: list[object]) -> list[WatchlistItem]:
    """正規化 items：支援 symbol/code，空名稱以代碼代替。"""
    result: list[WatchlistItem] = []
    seen: set[str] = set()

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        raw_symbol = item.get("symbol", item.get("code", ""))
        symbol = _normalize_symbol(str(raw_symbol or ""))
        name = str(item.get("name") or "").strip() or symbol
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        row: WatchlistItem = {"symbol": symbol, "name": name}
        created = item.get("createdAt") or item.get("created_at")
        if created:
            row["createdAt"] = str(created)
        result.append(row)

    return result


def _load_watchlist_items_from_json() -> list[WatchlistItem]:
    """從本地 JSON 讀取監測名單。"""
    if not WATCHLIST_PATH.exists():
        return []

    try:
        raw = json.loads(WATCHLIST_PATH.read_text(encoding="utf-8"))
        items = raw.get("items", [])
        if not isinstance(items, list):
            return []
        return _coerce_items(items)
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"無法讀取監測名單：{WATCHLIST_PATH}") from exc


def _load_watchlist_items_from_neon() -> list[WatchlistItem] | None:
    """從 Neon Postgres 讀取監測名單；無 DATABASE_URL 或失敗時回傳 None。"""
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        return None

    try:
        import psycopg

        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT code, name, created_at FROM watchlist ORDER BY id ASC"
                )
                rows = cur.fetchall()
    except Exception as exc:
        print(f"⚠️ 無法從 Neon 讀取監測名單，改用本地 JSON：{exc}")
        return None

    raw_items: list[object] = [
        {
            "code": str(code or ""),
            "name": name,
            "created_at": created_at.isoformat() if created_at else None,
        }
        for code, name, created_at in rows
    ]
    return _coerce_items(raw_items)


def write_watchlist_json(items: list[WatchlistItem]) -> None:
    """寫入 etf-monitor/data/watchlist.json。"""
    payload = {"version": 1, "items": items}
    WATCHLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    WATCHLIST_PATH.write_text(
        f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n",
        encoding="utf-8",
    )


def sync_watchlist_from_neon() -> list[WatchlistItem]:
    """
    以 Neon 為準同步本地 JSON。
    有 DATABASE_URL 且連線成功時寫回 watchlist.json；否則讀本地 JSON。
    """
    db_items = _load_watchlist_items_from_neon()
    if db_items is not None:
        write_watchlist_json(db_items)
        print(f"✅ 已從 Neon 同步 {len(db_items)} 檔標的到 {WATCHLIST_PATH}")
        return db_items

    items = _load_watchlist_items_from_json()
    print(f"ℹ️ 使用本地 JSON 監測名單：{len(items)} 檔標的")
    return items


def load_watchlist_items() -> list[WatchlistItem]:
    """優先從 Neon 讀取；否則回退本地 JSON。"""
    db_items = _load_watchlist_items_from_neon()
    if db_items is not None:
        return db_items
    return _load_watchlist_items_from_json()


def load_watchlist() -> dict[str, dict[str, str]]:
    """回傳 {symbol: info_dict}，供 main.py 分析流程使用。"""
    items = load_watchlist_items()
    if not items:
        raise RuntimeError(
            "監測名單為空，請透過 UI 新增標的（Neon）或編輯 "
            f"{WATCHLIST_PATH}"
        )

    return {
        item["symbol"]: _build_info(item["symbol"], item["name"])
        for item in items
    }


def format_symbol_label(symbol: str, name: str) -> str:
    """報告用：代碼 - 名稱"""
    return f"{symbol} - {name}"


def _github_repo() -> str:
    return os.environ.get("GITHUB_REPOSITORY", "wusagi22/Market-Watch2026")


def sync_pages_watchlist() -> None:
    """同步 watchlist.json 到 docs/data，供 GitHub Pages 讀取。"""
    items = load_watchlist_items()
    payload = {"version": 1, "items": items}
    PAGES_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    PAGES_DATA_PATH.write_text(
        f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n",
        encoding="utf-8",
    )


def sync_pages_reports() -> None:
    """同步 ETF 風險簡報到 docs/reports，供 Cloudflare Pages 靜態讀取。"""
    PAGES_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_dir = Path(__file__).parent
    mappings = {
        report_dir / "README.md": PAGES_REPORTS_DIR / "etf-risk.md",
        report_dir / "MARKET_BUZZ.md": PAGES_REPORTS_DIR / "market-buzz.md",
        report_dir / "data" / "market-buzz.json": PAGES_REPORTS_DIR / "market-buzz.json",
    }
    for src, dest in mappings.items():
        if src.exists():
            shutil.copy2(src, dest)


def write_root_readme() -> None:
    """更新 repo 根目錄 README：監測名單表格 + 管理 UI 連結。"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    items = load_watchlist_items()
    repo = _github_repo()
    pages_url = PAGES_UI_URL
    edit_url = f"https://github.com/{repo}/edit/main/etf-monitor/data/watchlist.json"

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
        lines.append(f"| **{item['symbol']}** | {item['name']} |")

    lines += [
        "",
        f"👉 **[開啟管理介面 (UI)]({pages_url})** ｜ [直接編輯 JSON]({edit_url})",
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

    ROOT_README_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"📄 {ROOT_README_PATH.name} 已更新（含監測名單 UI 連結）")
