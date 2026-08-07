import type {
  BacktestWindowResult,
  CoreSatelliteBacktestReport,
} from "@/services/coreSatelliteBacktestApi";

function pct(value: number | null | undefined, digits = 1): string {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(digits)}%`;
}

function retClass(value: number | null | undefined): string {
  if (typeof value !== "number") return "text-gray-700";
  if (value > 0) return "text-emerald-700";
  if (value < 0) return "text-rose-700";
  return "text-gray-700";
}

function MetricsRow({ r }: { r: BacktestWindowResult }) {
  return (
    <tr>
      <td className="px-3 py-2 font-mono text-xs font-semibold text-gray-900">
        {r.year ?? r.label ?? "—"}
      </td>
      <td className="px-3 py-2 text-[11px] text-gray-500">
        {r.startDate} → {r.endDate}
      </td>
      <td className={`px-3 py-2 font-mono text-xs font-semibold ${retClass(r.totalReturnPct)}`}>
        {pct(r.totalReturnPct)}
      </td>
      <td className="px-3 py-2 font-mono text-xs text-gray-700">{pct(r.cagrPct)}</td>
      <td className="px-3 py-2 font-mono text-xs text-rose-700">
        {pct(r.maxDrawdownPct)}
      </td>
      <td className="px-3 py-2 font-mono text-xs text-gray-700">
        {r.sharpeRatio.toFixed(2)}
      </td>
      <td className="px-3 py-2 font-mono text-xs text-gray-700">
        {r.totalTrades} · {r.winRatePct.toFixed(0)}%
      </td>
      <td className={`px-3 py-2 font-mono text-xs ${retClass(r.vooBuyHoldReturnPct)}`}>
        {pct(r.vooBuyHoldReturnPct)}
      </td>
    </tr>
  );
}

interface CoreSatelliteBacktestPanelProps {
  report: CoreSatelliteBacktestReport | null;
}

export default function CoreSatelliteBacktestPanel({
  report,
}: CoreSatelliteBacktestPanelProps) {
  const full = report?.full10y;
  const yearly = report?.yearly ?? [];

  return (
    <section className="rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
      <div className="mb-4">
        <h2 className="text-lg font-medium text-gray-900">
          核心-衛星回測（10 年 + 逐年）
        </h2>
        <p className="mt-1 text-xs text-gray-500">
          {report
            ? `更新 ${report.updatedAt} · ${report.config?.cashProxyNote ?? ""} · T+1 open + 成本`
            : "尚未產生回測報告。於 etf-monitor 執行：python3 -m backtest.core_satellite_bt"}
        </p>
      </div>

      {!report ? (
        <div className="rounded-lg border border-slate-200 p-4 text-xs text-gray-500">
          無回測資料。
        </div>
      ) : (
        <>
          {full ? (
            <div className="mb-5 rounded-lg border border-indigo-100 bg-indigo-50/50 px-4 py-3">
              <p className="text-xs font-semibold text-indigo-900">① 完整 10 年連續</p>
              <p className="mt-1 text-[11px] text-indigo-700/80">
                {full.startDate} → {full.endDate}
              </p>
              <div className="mt-2 grid grid-cols-2 gap-2 text-sm md:grid-cols-4">
                <div>
                  <p className="text-[11px] text-gray-500">總報酬</p>
                  <p className={`font-mono font-bold ${retClass(full.totalReturnPct)}`}>
                    {pct(full.totalReturnPct)}
                  </p>
                </div>
                <div>
                  <p className="text-[11px] text-gray-500">CAGR</p>
                  <p className="font-mono font-bold text-gray-900">{pct(full.cagrPct)}</p>
                </div>
                <div>
                  <p className="text-[11px] text-gray-500">最大回撤</p>
                  <p className="font-mono font-bold text-rose-700">
                    {pct(full.maxDrawdownPct)}
                  </p>
                </div>
                <div>
                  <p className="text-[11px] text-gray-500">VOO B&H</p>
                  <p className={`font-mono font-bold ${retClass(full.vooBuyHoldReturnPct)}`}>
                    {pct(full.vooBuyHoldReturnPct)}
                  </p>
                </div>
              </div>
            </div>
          ) : null}

          <h3 className="text-sm font-medium text-gray-900">② 逐年獨立回測（每年重置資金）</h3>
          <p className="mt-1 mb-3 text-xs text-gray-500">
            不是把 10 年績效切開看，而是每個日曆年獨立跑一輪（可比較哪幾年策略有效）。
          </p>

          {yearly.length === 0 ? (
            <div className="rounded-lg border border-slate-200 p-4 text-xs text-gray-500">
              無逐年資料。
            </div>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="min-w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs text-gray-600">
                  <tr>
                    <th className="px-3 py-2.5 font-medium">年</th>
                    <th className="px-3 py-2.5 font-medium">區間</th>
                    <th className="px-3 py-2.5 font-medium">報酬</th>
                    <th className="px-3 py-2.5 font-medium">CAGR</th>
                    <th className="px-3 py-2.5 font-medium">最大回撤</th>
                    <th className="px-3 py-2.5 font-medium">夏普</th>
                    <th className="px-3 py-2.5 font-medium">交易·勝率</th>
                    <th className="px-3 py-2.5 font-medium">VOO B&H</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {yearly.map((r) => (
                    <MetricsRow key={`${r.year}-${r.startDate}`} r={r} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
