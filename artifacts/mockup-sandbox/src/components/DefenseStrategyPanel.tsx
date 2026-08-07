import type {
  DefenseRotationReport,
  DefenseScenario,
} from "@/services/defenseRotationApi";
import DefenseFlowChart from "@/components/DefenseFlowChart";
import FundFlowComparisonTable from "@/components/FundFlowComparisonTable";
import SpyMarketPulsePanel from "@/components/SpyMarketPulsePanel";
import ZScoreGauge from "@/components/ZScoreGauge";

const FALLBACK_SCENARIOS = [
  {
    id: "cyclical_pullback",
    title: "週期性回調",
    drawdownRange: "-5% ~ -15%",
    condition: "景氣仍佳",
    flows: ["XLU", "XLP", "SCHD", "USMV"],
    flowNote: "防禦輪動",
    manual: false,
    active: false,
  },
  {
    id: "systemic_crash",
    title: "系統性股災",
    drawdownRange: "-20% 以上",
    condition: "經濟衰退",
    flows: ["TLT", "GLD", "BIL", "SH"],
    flowNote: "債券+黃金+現金+做空",
    manual: false,
    active: false,
  },
  {
    id: "stock_bond_selloff",
    title: "股債雙殺",
    drawdownRange: "升息環境（如 2022）",
    condition: "股債同步承壓",
    flows: ["SGOV", "BIL", "GLD", "XLU"],
    flowNote: "短債+黃金+公用事業",
    manual: true,
    active: false,
  },
] as const;

function pct(value: number | null | undefined): string {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${(value * 100).toFixed(1)}%`;
}

function toneClass(tone: string | undefined): string {
  if (tone === "hedge") return "bg-orange-50 text-orange-700";
  if (tone === "risk_on") return "bg-emerald-50 text-emerald-700";
  return "bg-slate-100 text-slate-600";
}

interface DefenseStrategyPanelProps {
  report: DefenseRotationReport | null;
}

export default function DefenseStrategyPanel({
  report,
}: DefenseStrategyPanelProps) {
  const scenarios: DefenseScenario[] = report?.scenarios?.length
    ? report.scenarios
    : FALLBACK_SCENARIOS.map((sc) => ({ ...sc, flows: [...sc.flows] }));
  const regime = report?.regime ?? "等待更新";
  const regimeClass = regime.includes("避險")
    ? "bg-orange-50 text-orange-700 border-orange-200"
    : regime.includes("風險偏好")
      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
      : "bg-slate-100 text-slate-600 border-slate-200";

  return (
    <section className="rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-medium text-gray-900">
            S&P 500 下跌策略
          </h2>
          <p className="mt-1 text-xs text-gray-500">
            {report
              ? `SPY ${report.spy.price ?? "—"} · 距近期高點 ${report.spy.drawdownPct ?? "—"} · 更新 ${report.updatedAt}`
              : "尚未載入策略資料。點「更新風險數據」後可看到相對強度。"}
          </p>
        </div>
        <span
          className={`rounded-full border px-3 py-1 text-xs font-semibold ${regimeClass}`}
        >
          {regime}
        </span>
      </div>

      <SpyMarketPulsePanel pulse={report?.spyPulse} />

      <div className="mb-5 grid gap-3">
        {scenarios.map((sc) => (
          <article
            key={sc.id}
            className={`rounded-lg border px-4 py-3 ${
              sc.active
                ? "border-orange-300 bg-orange-50"
                : "border-slate-200 bg-slate-50"
            }`}
          >
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold text-gray-900">{sc.title}</h3>
              {sc.active ? (
                <span className="rounded-full bg-orange-100 px-2 py-0.5 text-[11px] font-semibold text-orange-700">
                  目前對應
                </span>
              ) : null}
              {"manual" in sc && sc.manual ? (
                <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
                  需人工判斷
                </span>
              ) : null}
            </div>
            <p className="mt-1 text-xs text-gray-500">
              {sc.drawdownRange} · {sc.condition}
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              <span className="text-xs text-gray-500">資金流向：</span>
              {sc.flows.map((code) => (
                <span
                  key={code}
                  className="rounded border border-slate-300 bg-white px-2 py-0.5 font-mono text-xs font-bold text-gray-900"
                >
                  {code}
                </span>
              ))}
              <span className="text-xs text-gray-500">（{sc.flowNote}）</span>
            </div>
          </article>
        ))}
      </div>

      <h3 className="text-sm font-medium text-gray-900">
        資金流向 vs SPY（近 20 交易日）
      </h3>
      <p className="mt-1 mb-3 text-xs text-gray-500">
        各避險標的報酬與 S&P 500 比較；相對 SPY 為正代表資金正在輪入該避險資產。
      </p>
      <FundFlowComparisonTable
        items={report?.fundFlowComparison ?? []}
        scenarios={scenarios}
        activeScenarioId={report?.spy.activeScenarioId ?? null}
      />

      <h3 className="mt-6 text-sm font-medium text-gray-900">
        相對強度走勢（近 60 交易日）
      </h3>
      <p className="mt-1 mb-3 text-xs text-gray-500">
        XLU/SPY、TLT/SPY、GLD/SPY、SH/SPY 指數化比值；高於 100 表示避險資產相對走強。
      </p>
      {report?.ratioSeries ? (
        <DefenseFlowChart ratioSeries={report.ratioSeries} />
      ) : (
        <div className="rounded-lg border border-slate-200 p-4 text-xs text-gray-500">
          尚未產生走勢資料。點「更新風險數據」後重新整理。
        </div>
      )}

      <h3 className="mt-6 text-sm font-medium text-gray-900">
        相對強度確認（近 20 交易日 · 滾動 Z-score）
      </h3>
      <p className="mt-1 mb-3 text-xs text-gray-500">
        {report?.zScoreGuide?.note ??
          "用避險資產相對 SPY 的強弱，確認資金是否真的在避險。訊號改以滾動歷史標準差（Z-score）判定顯著性。"}
      </p>
      <div className="mb-3 flex flex-wrap gap-2 text-[11px] text-gray-500">
        <span className="rounded-full bg-slate-100 px-2 py-0.5">|Z|&lt;1 正常波動</span>
        <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-700">
          1≤|Z|&lt;2 輕度異常
        </span>
        <span className="rounded-full bg-orange-50 px-2 py-0.5 text-orange-700">
          |Z|≥2 顯著訊號
        </span>
        {report?.zScoreGuide ? (
          <span className="rounded-full border border-slate-200 px-2 py-0.5">
            滾動 {report.zScoreGuide.lookback} 日 · RS 窗{" "}
            {report.zScoreGuide.rsWindow} 日
          </span>
        ) : null}
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        {(report?.relativeStrength ?? []).length === 0 ? (
          <div className="rounded-lg border border-slate-200 p-4 text-xs text-gray-500 md:col-span-2">
            尚未產生相對強度資料。
          </div>
        ) : (
          report?.relativeStrength.map((item) => (
            <article
              key={item.id}
              className="rounded-lg border border-slate-200 p-4"
            >
              <p className="font-mono text-sm font-bold text-gray-900">
                {item.label}
              </p>
              <p className="mt-1 min-h-[2.4em] text-xs text-gray-500">
                {item.meaning}
              </p>
              {item.metrics ? (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-semibold ${toneClass(item.metrics.tone)}`}
                    >
                      {item.metrics.signal}
                    </span>
                    {typeof item.metrics.zScore === "number" ? (
                      <span className="font-mono text-[11px] text-gray-600">
                        Z = {item.metrics.zScore > 0 ? "+" : ""}
                        {item.metrics.zScore.toFixed(2)}
                        {item.metrics.significance === "strong"
                          ? " · 顯著"
                          : item.metrics.significance === "mild"
                            ? " · 輕度"
                            : ""}
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-2 text-xs text-gray-700">
                    RS 價差：{pct(item.metrics.rsSpread)}（{item.numerator}{" "}
                    {pct(item.metrics.numReturn)} / {item.denominator}{" "}
                    {pct(item.metrics.denReturn)}）
                  </p>
                  <ZScoreGauge
                    zScore={item.metrics.zScore}
                    mean={item.metrics.zMean}
                    stdDev={item.metrics.zStdDev}
                    mild={item.metrics.thresholds?.mild ?? 1}
                    strong={item.metrics.thresholds?.strong ?? 2}
                  />
                  {item.metrics.zSampleSize ? (
                    <p className="mt-1 text-[10px] text-gray-400">
                      樣本 n={item.metrics.zSampleSize}
                      {item.metrics.zLookback
                        ? ` · 滾動窗 ${item.metrics.zLookback} 日`
                        : ""}
                    </p>
                  ) : null}
                  {item.volume ? (
                    <p className="mt-1 text-xs text-gray-700">
                      SH 成交量：近值 / 20日均 = {item.volume.multiple.toFixed(2)}
                      x
                      {item.volume.spike ? " · 量能暴增" : ""}
                    </p>
                  ) : null}
                </>
              ) : (
                <span className="inline-block rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
                  資料不足
                </span>
              )}
            </article>
          ))
        )}
      </div>
    </section>
  );
}
