const REPORT_LINKS = {
  buzz: "https://github.com/wusagi22/Market-Watch2026/blob/main/etf-monitor/MARKET_BUZZ.md",
  risk: "https://github.com/wusagi22/Market-Watch2026/blob/main/etf-monitor/README.md",
} as const;

export default function AppNav() {
  return (
    <nav className="border-b border-slate-200 bg-white/90 backdrop-blur">
      <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3 px-6 py-4">
        <div className="flex items-center gap-3">
          <a
            href="/watchlist"
            className="text-sm font-semibold text-slate-900 hover:text-blue-600"
          >
            監測名單
          </a>
          <span className="text-xs text-slate-400">Market Watch 2026</span>
        </div>
        <div className="flex flex-wrap gap-2">
          <a
            href={REPORT_LINKS.buzz}
            target="_blank"
            rel="noopener noreferrer"
            className="rounded-full border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm font-medium text-emerald-700 hover:bg-emerald-100"
          >
            市場情緒報告
          </a>
          <a
            href={REPORT_LINKS.risk}
            target="_blank"
            rel="noopener noreferrer"
            className="rounded-full border border-blue-200 bg-blue-50 px-4 py-2 text-sm font-medium text-blue-700 hover:bg-blue-100"
          >
            ETF 風險報告
          </a>
        </div>
      </div>
    </nav>
  );
}
