import type {
  DefenseScenario,
  FundFlowItem,
} from "@/services/defenseRotationApi";

const SCENARIO_LABEL: Record<string, string> = {
  cyclical_pullback: "週期性",
  systemic_crash: "系統性",
  stock_bond_selloff: "股債雙殺",
};

function pct(value: number | null | undefined): string {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${(value * 100).toFixed(1)}%`;
}

function toneClass(tone: string | undefined): string {
  if (tone === "hedge") return "text-orange-700 bg-orange-50";
  if (tone === "risk_on") return "text-emerald-700 bg-emerald-50";
  return "text-slate-600 bg-slate-100";
}

function toneLabel(tone: string | undefined): string {
  if (tone === "hedge") return "相對走強";
  if (tone === "risk_on") return "相對走弱";
  return "中性";
}

interface FundFlowComparisonTableProps {
  items: FundFlowItem[];
  scenarios: DefenseScenario[];
  activeScenarioId: string | null;
}

export default function FundFlowComparisonTable({
  items,
  scenarios,
  activeScenarioId,
}: FundFlowComparisonTableProps) {
  const activeFlows = new Set(
    scenarios.find((s) => s.id === activeScenarioId)?.flows ?? [],
  );

  const sorted = [...items].sort((a, b) => {
    const aActive = activeFlows.has(a.symbol) ? 0 : 1;
    const bActive = activeFlows.has(b.symbol) ? 0 : 1;
    if (aActive !== bActive) return aActive - bActive;
    const aRs = a.metrics?.rsSpread ?? -Infinity;
    const bRs = b.metrics?.rsSpread ?? -Infinity;
    return bRs - aRs;
  });

  if (sorted.length === 0) {
    return (
      <div className="rounded-lg border border-slate-200 p-4 text-xs text-gray-500">
        尚未產生資金流向比較資料。
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200">
      <table className="min-w-full text-sm">
        <thead className="bg-slate-50 text-left text-xs text-gray-600">
          <tr>
            <th className="px-4 py-2.5 font-medium">ETF</th>
            <th className="px-4 py-2.5 font-medium">適用情境</th>
            <th className="px-4 py-2.5 font-medium">20日報酬</th>
            <th className="px-4 py-2.5 font-medium">SPY 20日</th>
            <th className="px-4 py-2.5 font-medium">相對 SPY</th>
            <th className="px-4 py-2.5 font-medium">訊號</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {sorted.map((item) => {
            const isActiveFlow = activeFlows.has(item.symbol);
            const m = item.metrics;
            return (
              <tr
                key={item.symbol}
                className={isActiveFlow ? "bg-orange-50/60" : undefined}
              >
                <td className="px-4 py-2.5">
                  <span className="font-mono font-bold text-gray-900">
                    {item.symbol}
                  </span>
                  {isActiveFlow ? (
                    <span className="ml-2 rounded bg-orange-100 px-1.5 py-0.5 text-[10px] font-semibold text-orange-700">
                      目前情境
                    </span>
                  ) : null}
                </td>
                <td className="px-4 py-2.5 text-xs text-gray-600">
                  {item.scenarios
                    .map((id) => SCENARIO_LABEL[id] ?? id)
                    .join(" · ")}
                </td>
                <td className="px-4 py-2.5 font-mono text-gray-800">
                  {pct(m?.return20d)}
                </td>
                <td className="px-4 py-2.5 font-mono text-gray-500">
                  {pct(m?.spyReturn20d)}
                </td>
                <td className="px-4 py-2.5 font-mono font-semibold text-gray-900">
                  {pct(m?.rsSpread)}
                </td>
                <td className="px-4 py-2.5">
                  {m ? (
                    <span
                      className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-semibold ${toneClass(m.tone)}`}
                    >
                      {toneLabel(m.tone)}
                    </span>
                  ) : (
                    <span className="text-xs text-gray-400">—</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
