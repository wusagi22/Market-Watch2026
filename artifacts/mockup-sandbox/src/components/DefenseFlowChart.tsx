import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { RatioSeriesPoint } from "@/services/defenseRotationApi";

const SERIES_META: Record<
  string,
  { label: string; color: string; meaning: string }
> = {
  xlu_spy: {
    label: "XLU / SPY",
    color: "#ea580c",
    meaning: "公用事業相對大盤",
  },
  tlt_spy: {
    label: "TLT / SPY",
    color: "#2563eb",
    meaning: "長債相對大盤",
  },
  gld_spy: {
    label: "GLD / SPY",
    color: "#ca8a04",
    meaning: "黃金相對大盤",
  },
  sh_spy: {
    label: "SH / SPY",
    color: "#dc2626",
    meaning: "做空 ETF 相對大盤",
  },
};

function formatDateTick(value: string): string {
  const parts = value.split("-");
  if (parts.length !== 3) return value;
  return `${parts[1]}/${parts[2]}`;
}

interface DefenseFlowChartProps {
  ratioSeries: Record<string, RatioSeriesPoint[]>;
}

export default function DefenseFlowChart({
  ratioSeries,
}: DefenseFlowChartProps) {
  const seriesIds = Object.keys(SERIES_META).filter(
    (id) => (ratioSeries[id]?.length ?? 0) > 0,
  );

  if (seriesIds.length === 0) {
    return (
      <div className="rounded-lg border border-slate-200 p-4 text-xs text-gray-500">
        尚未產生相對強度走勢資料。
      </div>
    );
  }

  const dateSet = new Set<string>();
  for (const id of seriesIds) {
    for (const point of ratioSeries[id] ?? []) {
      dateSet.add(point.date);
    }
  }
  const dates = [...dateSet].sort();

  const chartData = dates.map((date) => {
    const row: Record<string, string | number> = { date };
    for (const id of seriesIds) {
      const point = ratioSeries[id]?.find((p) => p.date === date);
      if (point) row[id] = point.indexed;
    }
    return row;
  });

  return (
    <div className="rounded-lg border border-slate-200 p-4">
      <ResponsiveContainer width="100%" height={280}>
        <LineChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
          <XAxis
            dataKey="date"
            tickFormatter={formatDateTick}
            tick={{ fontSize: 11, fill: "#64748b" }}
            minTickGap={28}
          />
          <YAxis
            domain={["auto", "auto"]}
            tick={{ fontSize: 11, fill: "#64748b" }}
            tickFormatter={(v: number) => `${v.toFixed(0)}`}
            width={42}
          />
          <ReferenceLine y={100} stroke="#94a3b8" strokeDasharray="4 4" />
          <Tooltip
            labelFormatter={(label) => `日期：${label}`}
            formatter={(value: number, name: string) => [
              `${value.toFixed(2)}（基期=100）`,
              SERIES_META[name]?.label ?? name,
            ]}
            contentStyle={{ fontSize: 12 }}
          />
          <Legend
            formatter={(value: string) => SERIES_META[value]?.label ?? value}
            wrapperStyle={{ fontSize: 12 }}
          />
          {seriesIds.map((id) => (
            <Line
              key={id}
              type="monotone"
              dataKey={id}
              name={id}
              stroke={SERIES_META[id].color}
              strokeWidth={2}
              dot={false}
              connectNulls
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
      <p className="mt-2 text-[11px] text-gray-400">
        指數化比值（起點=100）：高於 100 表示避險資產相對 SPY 走強。
      </p>
    </div>
  );
}
