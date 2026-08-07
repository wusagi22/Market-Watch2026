import type { SpyMarketPulse } from "@/services/defenseRotationApi";

function fmt(n: number | null | undefined, digits = 2): string {
  if (typeof n !== "number" || Number.isNaN(n)) return "—";
  return n.toFixed(digits);
}

function vsLabel(vs: string | null | undefined): string {
  if (vs === "above") return "上方";
  if (vs === "below") return "下方";
  if (vs === "flat") return "貼近";
  return "—";
}

function toneClass(tone: string | undefined): string {
  if (tone === "bull") return "bg-emerald-50 text-emerald-700 border-emerald-200";
  if (tone === "bear") return "bg-orange-50 text-orange-700 border-orange-200";
  return "bg-slate-50 text-slate-600 border-slate-200";
}

interface SpyMarketPulsePanelProps {
  pulse: SpyMarketPulse | null | undefined;
}

export default function SpyMarketPulsePanel({ pulse }: SpyMarketPulsePanelProps) {
  if (!pulse) {
    return (
      <div className="mb-5 rounded-lg border border-dashed border-slate-200 bg-slate-50 p-4 text-xs text-gray-500">
        SPY 盤面脈搏尚未載入。點「更新風險數據」後可看到均線、VWAP、開盤量、尾盤
        Fib 與期權 OI。
      </div>
    );
  }

  const ma = pulse.movingAverages;
  const vwap = pulse.vwap;
  const orv = pulse.openingRange;
  const fib = pulse.lateFib;
  const oi = pulse.optionsOi;
  const turn = pulse.turnover;

  return (
    <div className="mb-5 space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-900">
          SPY 盤面脈搏 · 指標看板
        </h3>
        <p className="text-[11px] text-gray-400">
          {pulse.sessionDate ? `盤中日 ${pulse.sessionDate} · ` : ""}
          更新 {pulse.updatedAt}
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {/* MA + Close */}
        <article className="rounded-lg border border-slate-200 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-500">
            收盤 / 均線
          </p>
          {ma?.status === "ok" ? (
            <>
              <p className="mt-1 font-mono text-xl font-bold text-gray-900">
                {fmt(ma.price)}
              </p>
              <p className="mt-1 text-xs text-gray-600">{ma.structure}</p>
              <ul className="mt-2 space-y-1 text-xs text-gray-700">
                <li className="flex justify-between gap-2">
                  <span>MA5</span>
                  <span className="font-mono">
                    {fmt(ma.ma5)} · {vsLabel(ma.vsMa5)}
                  </span>
                </li>
                <li className="flex justify-between gap-2">
                  <span>MA20</span>
                  <span className="font-mono">
                    {fmt(ma.ma20)} · {vsLabel(ma.vsMa20)}
                    {ma.distMa20Pct != null ? ` (${ma.distMa20Pct > 0 ? "+" : ""}${ma.distMa20Pct}%)` : ""}
                  </span>
                </li>
                <li className="flex justify-between gap-2">
                  <span>MA30</span>
                  <span className="font-mono">
                    {fmt(ma.ma30)} · {vsLabel(ma.vsMa30)}
                  </span>
                </li>
              </ul>
            </>
          ) : (
            <p className="mt-2 text-xs text-gray-500">均線資料不足</p>
          )}
        </article>

        {/* VWAP */}
        <article
          className={`rounded-lg border p-3 ${toneClass(vwap?.tone)}`}
        >
          <p className="text-[11px] font-semibold uppercase tracking-wide opacity-70">
            VWAP · 盤中偏向
          </p>
          {vwap?.status === "ok" ? (
            <>
              <p className="mt-1 font-mono text-xl font-bold">
                {fmt(vwap.value)}
              </p>
              <p className="mt-1 text-xs">{vwap.bias}</p>
              <p className="mt-2 font-mono text-xs opacity-80">
                現價 {fmt(vwap.last)} · 偏離{" "}
                {vwap.biasPct != null
                  ? `${vwap.biasPct > 0 ? "+" : ""}${vwap.biasPct}%`
                  : "—"}
              </p>
            </>
          ) : (
            <p className="mt-2 text-xs opacity-70">需盤中 5 分 K（休市時為前一交易日）</p>
          )}
        </article>

        {/* Opening Range Volume */}
        <article className="rounded-lg border border-slate-200 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-500">
            前 {orv?.minutes ?? 30} 分鐘成交分佈
          </p>
          {orv?.status === "ok" ? (
            <>
              <p className="mt-1 text-sm font-semibold text-gray-900">
                {orv.breakout}
              </p>
              <ul className="mt-2 space-y-1 text-xs text-gray-700">
                <li className="flex justify-between">
                  <span>區間</span>
                  <span className="font-mono">
                    {fmt(orv.low)} – {fmt(orv.high)}
                  </span>
                </li>
                <li className="flex justify-between">
                  <span>開盤量佔比</span>
                  <span className="font-mono">
                    {orv.volumeSharePct != null ? `${orv.volumeSharePct}%` : "—"}
                  </span>
                </li>
              </ul>
              <p className="mt-2 text-[10px] text-gray-400">{orv.note}</p>
            </>
          ) : (
            <p className="mt-2 text-xs text-gray-500">開盤區間資料不足</p>
          )}
        </article>

        {/* Late Fib */}
        <article className="rounded-lg border border-slate-200 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-500">
            尾盤斐波那契回測
          </p>
          {fib?.status === "ok" && fib.levels ? (
            <>
              <p className="mt-1 text-xs text-gray-600">
                尾盤 {fib.windowMinutes} 分 · 高 {fmt(fib.high)} / 低 {fmt(fib.low)}
              </p>
              {fib.nearest ? (
                <p className="mt-1 text-sm font-semibold text-gray-900">
                  最近 {fib.nearest.level} → {fmt(fib.nearest.price)}
                </p>
              ) : null}
              {fib.retracementFromHigh != null ? (
                <p className="mt-1 font-mono text-xs text-gray-700">
                  自高點回撤 {((fib.retracementFromHigh) * 100).toFixed(1)}%
                </p>
              ) : null}
              <div className="mt-2 grid grid-cols-3 gap-1 text-[10px] text-gray-600">
                {["0.236", "0.382", "0.5", "0.618"].map((k) => (
                  <span key={k} className="rounded bg-slate-50 px-1.5 py-0.5 font-mono">
                    {k}:{fmt(fib.levels?.[k])}
                  </span>
                ))}
              </div>
              <p className="mt-2 text-[10px] text-gray-400">{fib.note}</p>
            </>
          ) : (
            <p className="mt-2 text-xs text-gray-500">尾盤區間不足</p>
          )}
        </article>

        {/* Turnover */}
        <article className="rounded-lg border border-slate-200 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-500">
            換手率動態
          </p>
          {turn?.status === "ok" ? (
            <>
              <p className="mt-1 font-mono text-xl font-bold text-gray-900">
                {turn.turnoverPct != null ? `${turn.turnoverPct}%` : "—"}
              </p>
              <p className="mt-1 text-xs text-gray-600">
                量 / 20 日均 ={" "}
                {turn.volumeVsAvg != null ? `${turn.volumeVsAvg}x` : "—"}
              </p>
              <p className="mt-2 text-[10px] text-gray-400">{turn.note}</p>
            </>
          ) : (
            <p className="mt-2 text-xs text-gray-500">換手資料不足</p>
          )}
        </article>

        {/* Options OI */}
        <article className="rounded-lg border border-slate-200 p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-500">
            期權未平倉 (OI)
          </p>
          {oi?.status === "ok" ? (
            <>
              <p className="mt-1 text-sm font-semibold text-gray-900">{oi.bias}</p>
              <ul className="mt-2 space-y-1 text-xs text-gray-700">
                <li className="flex justify-between">
                  <span>Put / Call OI</span>
                  <span className="font-mono">
                    {oi.putOi?.toLocaleString()} / {oi.callOi?.toLocaleString()}
                  </span>
                </li>
                <li className="flex justify-between">
                  <span>PC 比率</span>
                  <span className="font-mono">{fmt(oi.putCallOiRatio)}</span>
                </li>
                <li className="flex justify-between">
                  <span>近月到期</span>
                  <span className="font-mono text-[10px]">
                    {(oi.expiries ?? []).join(", ") || "—"}
                  </span>
                </li>
              </ul>
              <p className="mt-2 text-[10px] text-gray-400">{oi.note}</p>
            </>
          ) : (
            <p className="mt-2 text-xs text-gray-500">期權鏈暫不可用</p>
          )}
        </article>
      </div>
    </div>
  );
}
