interface ZScoreGaugeProps {
  zScore: number | null | undefined;
  mean?: number | null;
  stdDev?: number | null;
  mild?: number;
  strong?: number;
}

/** Horizontal ±2σ gauge with current Z pin. */
export default function ZScoreGauge({
  zScore,
  mean,
  stdDev,
  mild = 1,
  strong = 2,
}: ZScoreGaugeProps) {
  if (typeof zScore !== "number" || Number.isNaN(zScore)) {
    return (
      <p className="mt-2 text-[11px] text-gray-400">
        Z-score 樣本不足（需 ≥30 筆滾動 RS 價差）
      </p>
    );
  }

  const clamped = Math.max(-2.5, Math.min(2.5, zScore));
  // Map -2.5..+2.5 → 0%..100%
  const pct = ((clamped + 2.5) / 5) * 100;

  return (
    <div className="mt-3">
      <div className="mb-1 flex items-center justify-between text-[11px] text-gray-500">
        <span>Z = {zScore > 0 ? "+" : ""}{zScore.toFixed(2)}</span>
        <span>
          μ {typeof mean === "number" ? `${(mean * 100).toFixed(1)}%` : "—"} · σ{" "}
          {typeof stdDev === "number" ? `${(stdDev * 100).toFixed(1)}%` : "—"}
        </span>
      </div>
      <div className="relative h-3 rounded-full bg-gradient-to-r from-emerald-200 via-slate-100 to-orange-200">
        {/* mild / strong bands */}
        <div
          className="absolute inset-y-0 border-l border-dashed border-slate-400/70"
          style={{ left: `${(( -strong + 2.5) / 5) * 100}%` }}
          title={`−${strong}σ`}
        />
        <div
          className="absolute inset-y-0 border-l border-dotted border-slate-300"
          style={{ left: `${((-mild + 2.5) / 5) * 100}%` }}
          title={`−${mild}σ`}
        />
        <div
          className="absolute inset-y-0 border-l border-slate-500"
          style={{ left: "50%" }}
          title="0"
        />
        <div
          className="absolute inset-y-0 border-l border-dotted border-slate-300"
          style={{ left: `${((mild + 2.5) / 5) * 100}%` }}
          title={`+${mild}σ`}
        />
        <div
          className="absolute inset-y-0 border-l border-dashed border-slate-400/70"
          style={{ left: `${((strong + 2.5) / 5) * 100}%` }}
          title={`+${strong}σ`}
        />
        <div
          className="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-slate-900 shadow"
          style={{ left: `${pct}%` }}
          title={`Z=${zScore.toFixed(2)}`}
        />
      </div>
      <div className="mt-1 flex justify-between text-[10px] text-gray-400">
        <span>−2σ 風險偏好</span>
        <span>0</span>
        <span>+2σ 避險</span>
      </div>
    </div>
  );
}
