import type { CoreSatelliteReport } from "@/services/coreSatelliteApi";
import type { CoreSatelliteBacktestReport } from "@/services/coreSatelliteBacktestApi";

interface StrategyLabPanelProps {
  report: CoreSatelliteReport | null;
  backtest: CoreSatelliteBacktestReport | null;
}

export default function StrategyLabPanel({
  report,
  backtest,
}: StrategyLabPanelProps) {
  const improvements = report?.improvements ?? [];
  const diagnosis = report?.diagnosis ?? [];
  const full = backtest?.full10y;
  const yearly = backtest?.yearly ?? [];

  return (
    <section className="rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
      <h2 className="text-lg font-medium text-gray-900">策略實驗室</h2>
      <p className="mt-1 text-xs text-gray-500">
        改進路線圖、回測診斷與 10 年回測（獨立頁：
        <a className="text-blue-600 hover:underline" href="/strategy-lab.html">
          strategy-lab.html
        </a>
        ）
      </p>

      <h3 className="mt-5 text-sm font-medium text-gray-900">改進優先序</h3>
      <div className="mt-2 grid gap-2">
        {improvements.map((item) => (
          <article
            key={item.id}
            className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-slate-200 px-4 py-3"
          >
            <div>
              <span className="rounded bg-slate-900 px-2 py-0.5 text-[11px] font-bold text-white">
                P{item.priority}
              </span>{" "}
              <strong className="text-sm">{item.title}</strong>
              <p className="mt-1 text-xs text-gray-500">{item.note}</p>
            </div>
            <p className="text-xs font-medium text-gray-700">{item.effect}</p>
          </article>
        ))}
      </div>

      {diagnosis.length ? (
        <>
          <h3 className="mt-5 text-sm font-medium text-gray-900">回測診斷</h3>
          <div className="mt-2 grid gap-2 md:grid-cols-2">
            {diagnosis.map((d) => (
              <article
                key={d.problem}
                className="rounded-lg border border-slate-200 px-4 py-3"
              >
                <p className="text-sm font-semibold text-gray-900">{d.problem}</p>
                <p className="mt-1 text-xs text-gray-500">{d.evidence}</p>
                <p className="mt-1 text-xs text-gray-700">根因：{d.rootCause}</p>
              </article>
            ))}
          </div>
        </>
      ) : null}

      <h3 className="mt-5 text-sm font-medium text-gray-900">
        核心-衛星回測（10 年 + 逐年）
      </h3>
      {full ? (
        <div className="mt-2 grid gap-3 md:grid-cols-3">
          <article className="rounded-lg border border-slate-200 p-4">
            <p className="text-xs text-gray-500">完整 10 年</p>
            <p className="text-xl font-bold">
              {full.totalReturnPct > 0 ? "+" : ""}
              {full.totalReturnPct}%
            </p>
            <p className="text-xs text-gray-500">
              CAGR {full.cagrPct}% · 回撤 {full.maxDrawdownPct}%
            </p>
          </article>
          <article className="rounded-lg border border-slate-200 p-4">
            <p className="text-xs text-gray-500">交易 / 勝率</p>
            <p className="text-xl font-bold">
              {full.totalTrades} · {full.winRatePct}%
            </p>
          </article>
          <article className="rounded-lg border border-slate-200 p-4">
            <p className="text-xs text-gray-500">現金代理</p>
            <p className="text-xl font-bold">{backtest?.config?.cashProxy ?? "BIL"}</p>
          </article>
        </div>
      ) : (
        <p className="mt-2 text-sm text-gray-500">尚無回測資料</p>
      )}

      {yearly.length ? (
        <div className="mt-4 overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase text-gray-500">
              <tr>
                <th className="px-3 py-2">年</th>
                <th className="px-3 py-2">報酬</th>
                <th className="px-3 py-2">CAGR</th>
                <th className="px-3 py-2">回撤</th>
                <th className="px-3 py-2">VOO B&H</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {yearly.map((r) => (
                <tr key={r.year ?? r.label}>
                  <td className="px-3 py-2 font-medium">{r.year ?? r.label}</td>
                  <td className="px-3 py-2">
                    {r.totalReturnPct > 0 ? "+" : ""}
                    {r.totalReturnPct}%
                  </td>
                  <td className="px-3 py-2">{r.cagrPct}%</td>
                  <td className="px-3 py-2 text-red-700">{r.maxDrawdownPct}%</td>
                  <td className="px-3 py-2">
                    {r.vooBuyHoldReturnPct > 0 ? "+" : ""}
                    {r.vooBuyHoldReturnPct}%
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
