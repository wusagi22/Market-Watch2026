import type {
  BlueLightItem,
  CoreSatelliteReport,
} from "@/services/coreSatelliteApi";

function pct(value: number | null | undefined, digits = 1): string {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(digits)}%`;
}

function weightPct(value: number | null | undefined): string {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(0)}%`;
}

function toneClass(tone: string | undefined): string {
  if (tone === "blue") return "bg-sky-50 text-sky-700 border-sky-200";
  if (tone === "yellow") return "bg-amber-50 text-amber-700 border-amber-200";
  if (tone === "red") return "bg-rose-50 text-rose-700 border-rose-200";
  return "bg-slate-100 text-slate-600 border-slate-200";
}

function regimeClass(state: string | undefined): string {
  if (state === "bull") return "bg-emerald-50 text-emerald-700 border-emerald-200";
  if (state === "transition")
    return "bg-amber-50 text-amber-800 border-amber-200";
  if (state === "bear") return "bg-orange-50 text-orange-700 border-orange-200";
  return "bg-slate-100 text-slate-600 border-slate-200";
}

function sortedBoard(items: BlueLightItem[]): BlueLightItem[] {
  return [...items].sort((a, b) => {
    const aBlue = a.metrics?.blueScore ?? -1;
    const bBlue = b.metrics?.blueScore ?? -1;
    if (aBlue !== bBlue) return bBlue - aBlue;
    const aScore = a.metrics?.score ?? -1;
    const bScore = b.metrics?.score ?? -1;
    if (aScore !== bScore) return bScore - aScore;
    const aRsi = a.metrics?.rsi ?? 999;
    const bRsi = b.metrics?.rsi ?? 999;
    return aRsi - bRsi;
  });
}

interface CoreSatellitePanelProps {
  report: CoreSatelliteReport | null;
}

export default function CoreSatellitePanel({ report }: CoreSatellitePanelProps) {
  const regime = report?.regime;
  const allocation = report?.allocation;
  const board = sortedBoard(report?.blueLightBoard ?? []);
  const improvements = report?.improvements ?? [];
  const pack = report?.paramPack;

  return (
    <section className="rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-medium text-gray-900">
            核心-衛星策略（v7.3 + 多時間框架政權）
          </h2>
          <p className="mt-1 text-xs text-gray-500">
            {report
              ? `${report.summary} · 更新 ${report.updatedAt}`
              : "尚未載入策略資料。點「更新風險數據」後可看到藍燈儀表板。"}
          </p>
          <p className="mt-1 text-xs text-gray-400">
            {report?.philosophy ??
              "核心長持 + 衛星擇時 + 空倉收息：藍進／紅出／ATR 停損／時間停損"}
          </p>
        </div>
        <span
          className={`rounded-full border px-3 py-1 text-xs font-semibold ${regimeClass(regime?.state)}`}
        >
          {regime?.label ?? "等待更新"}
        </span>
      </div>

      {pack ? (
        <div className="mb-4 rounded-lg border border-indigo-100 bg-indigo-50/60 px-4 py-3 text-xs text-indigo-900">
          <span className="font-semibold">{pack.version}</span>
          {" · "}風險 {pack.riskPerTradePct}%/筆
          {" · "}高波 ATR%&gt;{pack.highVolThreshold} / 低波&lt;
          {pack.lowVolThreshold}
          {" · "}出場：{pack.exits.join(" / ")}
          <p className="mt-1 text-indigo-700/80">{pack.executionNote}</p>
        </div>
      ) : null}

      {regime?.weekly || regime?.warnings || regime?.execution ? (
        <div className="mb-5 grid gap-3 md:grid-cols-3">
          <article className="rounded-lg border border-slate-200 p-3">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-500">
              週線大方向
            </p>
            <p className="mt-1 text-sm font-semibold text-gray-900">
              {regime?.weekly?.label ?? "—"}
            </p>
            <p className="mt-1 font-mono text-xs text-gray-600">
              close {regime?.weekly?.close ?? "—"} · MA
              {regime?.weekly?.maFast ?? "—"}/
              {regime?.weekly?.maSlow ?? "—"}
            </p>
          </article>
          <article className="rounded-lg border border-slate-200 p-3">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-500">
              轉折預警
            </p>
            <p className="mt-1 text-sm font-semibold text-gray-900">
              {regime?.warnings?.label ?? "—"}
            </p>
            <ul className="mt-2 space-y-1 text-xs text-gray-600">
              {(regime?.warnings?.items ?? []).map((item) => (
                <li key={item.id} className="flex justify-between gap-2">
                  <span>{item.label}</span>
                  <span className="font-mono">score {item.score ?? 0}</span>
                </li>
              ))}
            </ul>
          </article>
          <article className="rounded-lg border border-slate-200 p-3">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-500">
              動態執行
            </p>
            <p className="mt-1 text-sm font-semibold text-gray-900">
              曝險 {weightPct(regime?.execution?.equityPct)} · stop×
              {regime?.execution?.stopMult ?? "—"}
            </p>
            <p className="mt-1 text-xs text-gray-600">
              {regime?.execution?.entryNote ?? "—"}
            </p>
            <p className="mt-2 text-[10px] text-gray-400">
              {regime?.execution?.floorNote}
            </p>
          </article>
        </div>
      ) : null}

      <div className="mb-5 grid gap-3 md:grid-cols-3">
        <article className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <p className="text-xs text-gray-500">核心倉</p>
          <p className="mt-1 font-mono text-lg font-bold text-gray-900">
            {allocation
              ? `${weightPct(allocation.core.weight)} ${allocation.core.symbol}`
              : "—"}
          </p>
          <p className="mt-1 text-xs text-gray-500">
            {allocation?.core.note ?? "依政權動態調整"}
          </p>
        </article>
        <article className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <p className="text-xs text-gray-500">
            衛星倉（{weightPct(allocation?.satelliteWeight)}）
          </p>
          <p className="mt-1 text-sm font-semibold text-gray-900">
            {allocation?.satellite.label ?? "—"}
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {(allocation?.satellite.picks ?? []).map((pick) => (
              <span
                key={`${pick.symbol}-${pick.weight}`}
                className="rounded border border-slate-300 bg-white px-2 py-0.5 font-mono text-xs font-bold text-gray-900"
              >
                {pick.symbol} {weightPct(pick.weight)}
                {pick.suggestedShares != null
                  ? ` · ${pick.suggestedShares}股`
                  : ""}
              </span>
            ))}
          </div>
          <p className="mt-2 text-xs text-gray-500">
            {allocation?.satellite.note ?? "—"}
          </p>
        </article>
        <article className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
          <p className="text-xs text-gray-500">
            {allocation?.defenseSleeve
              ? `防禦袖套（${weightPct(allocation.defenseSleeve.weight)}）`
              : "空倉收息 · VIX"}
          </p>
          {allocation?.defenseSleeve ? (
            <>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {Object.entries(allocation.defenseSleeve.weights).map(
                  ([sym, w]) => (
                    <span
                      key={sym}
                      className="rounded border border-slate-300 bg-white px-2 py-0.5 font-mono text-xs font-bold text-gray-900"
                    >
                      {sym} {weightPct(w)}
                    </span>
                  ),
                )}
              </div>
              <p className="mt-2 text-xs text-gray-500">
                {allocation.defenseSleeve.note}
              </p>
            </>
          ) : (
            <>
              <p className="mt-1 font-mono text-lg font-bold text-gray-900">
                {allocation?.idleCash.vix != null
                  ? allocation.idleCash.vix.toFixed(1)
                  : "—"}
              </p>
              <p className="mt-1 text-xs text-gray-500">
                {allocation?.idleCash.note ?? "—"}
              </p>
            </>
          )}
          <p className="mt-2 text-xs text-gray-600">
            出場規則：{regime?.exitRule ?? "—"}
          </p>
        </article>
      </div>

      <h3 className="text-sm font-medium text-gray-900">藍燈儀表板（含出場／定倉）</h3>
      <p className="mt-1 mb-3 text-xs text-gray-500">
        藍燈=進場；紅燈賣出=RSI greed + 站上 MA200；停損距離=ATR×倍數；定倉=風險金額÷停損距離。
      </p>

      {board.length === 0 ? (
        <div className="mb-5 rounded-lg border border-slate-200 p-4 text-xs text-gray-500">
          尚未產生藍燈資料。
        </div>
      ) : (
        <div className="mb-5 overflow-x-auto rounded-lg border border-slate-200">
          <table className="min-w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-gray-600">
              <tr>
                <th className="px-3 py-2.5 font-medium">ETF</th>
                <th className="px-3 py-2.5 font-medium">RSI</th>
                <th className="px-3 py-2.5 font-medium">距 MA200</th>
                <th className="px-3 py-2.5 font-medium">參數包</th>
                <th className="px-3 py-2.5 font-medium">進場</th>
                <th className="px-3 py-2.5 font-medium">出場</th>
                <th className="px-3 py-2.5 font-medium">Trail Stop</th>
                <th className="px-3 py-2.5 font-medium">定倉建議</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {board.map((item) => {
                const m = item.metrics;
                const highlight =
                  (m?.blueScore ?? 0) > 0 || (m?.score ?? 0) >= 2;
                const p = m?.params;
                return (
                  <tr
                    key={item.symbol}
                    className={highlight ? "bg-sky-50/70" : undefined}
                  >
                    <td className="px-3 py-2.5">
                      <span className="font-mono font-bold text-gray-900">
                        {item.symbol}
                      </span>
                      <span className="ml-2 text-xs text-gray-500">
                        {item.name} · {item.group}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 font-mono text-gray-800">
                      {m ? m.rsi.toFixed(1) : "—"}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-gray-800">
                      {pct(m?.distFromMa200)}
                    </td>
                    <td className="px-3 py-2.5 text-[11px] text-gray-600">
                      {p ? (
                        <>
                          {m?.volBucket} · panic≤{p.rsiPanic} / greed≥
                          {p.rsiGreed}
                          <br />
                          dist≥{p.distPct}% · ATR×{p.atrMult} · {p.timeStop}日
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      {m ? (
                        <span
                          className={`inline-block rounded-full border px-2 py-0.5 text-[11px] font-semibold ${toneClass(m.tone)}`}
                        >
                          {m.entrySignal ?? m.signal}
                        </span>
                      ) : (
                        <span className="text-xs text-gray-400">資料不足</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      {m?.redLightExit ? (
                        <span className="inline-block rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700">
                          紅燈賣出
                        </span>
                      ) : (
                        <span className="text-xs text-gray-500">
                          {m?.exitSignal ?? "—"}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-xs text-gray-700">
                      {m?.trailStop != null ? (
                        <>
                          {m.trailStop}
                          <span className="block text-gray-400">
                            Δ{m.stopDistance} · {m.timeStopDays}日
                          </span>
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-xs text-gray-700">
                      {m?.riskSizing ? (
                        <>
                          <span className="font-mono font-semibold">
                            {m.riskSizing.suggestedShares} 股
                          </span>
                          <span className="block text-gray-400">
                            ≈{weightPct(m.riskSizing.suggestedWeight)} ·{" "}
                            {m.riskSizing.note}
                          </span>
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <h3 className="text-sm font-medium text-gray-900">改進優先序</h3>
      <p className="mt-1 mb-3 text-xs text-gray-500">
        合規回測：`python -m backtest.core_satellite_bt`（於 etf-monitor）
      </p>
      <div className="grid gap-2">
        {improvements.map((item) => (
          <article
            key={item.id}
            className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-slate-200 px-4 py-3"
          >
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded bg-slate-900 px-2 py-0.5 text-[11px] font-bold text-white">
                  P{item.priority}
                </span>
                <h4 className="text-sm font-semibold text-gray-900">
                  {item.title}
                </h4>
                <span
                  className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                    item.status === "live"
                      ? "bg-emerald-50 text-emerald-700"
                      : "bg-slate-100 text-slate-600"
                  }`}
                >
                  {item.status === "live" ? "已上線監控" : "規劃中"}
                </span>
              </div>
              <p className="mt-1 text-xs text-gray-500">{item.note}</p>
            </div>
            <p className="text-xs font-medium text-gray-700">{item.effect}</p>
          </article>
        ))}
      </div>

      {report?.diagnosis?.length ? (
        <>
          <h3 className="mt-5 text-sm font-medium text-gray-900">回測診斷</h3>
          <div className="mt-3 grid gap-2 md:grid-cols-2">
            {report.diagnosis.map((d) => (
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
    </section>
  );
}
