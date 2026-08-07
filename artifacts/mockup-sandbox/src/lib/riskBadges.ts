/** Shared badge styling helpers for risk / verdict / sentiment cells. */

export type BadgeTone = "low" | "mid" | "high" | "buy" | "hold" | "avoid" | "neutral";

const TONE_CLASS: Record<BadgeTone, string> = {
  low: "bg-emerald-50 text-emerald-700 border-emerald-200",
  mid: "bg-amber-50 text-amber-700 border-amber-200",
  high: "bg-rose-50 text-rose-700 border-rose-200",
  buy: "bg-emerald-50 text-emerald-700 border-emerald-200",
  hold: "bg-amber-50 text-amber-700 border-amber-200",
  avoid: "bg-rose-50 text-rose-700 border-rose-200",
  neutral: "bg-slate-100 text-slate-600 border-slate-200",
};

export function cleanStatusLabel(text: string | null | undefined): string {
  if (!text) return "—";
  return text.replace(/^[^\w\u4e00-\u9fff]+/, "").trim() || "—";
}

export function riskTone(text: string | null | undefined): BadgeTone {
  const t = String(text || "");
  if (t.includes("低")) return "low";
  if (t.includes("中")) return "mid";
  if (t.includes("高")) return "high";
  return "neutral";
}

export function verdictTone(text: string | null | undefined): BadgeTone {
  const t = String(text || "");
  if (t.includes("積極") || t.includes("買入")) return "buy";
  if (t.includes("觀望")) return "hold";
  if (t.includes("迴避") || t.includes("謹慎")) return "avoid";
  return "neutral";
}

export function sentimentTone(text: string | null | undefined): BadgeTone {
  const t = String(text || "");
  if (t.includes("正面") || t.includes("偏多")) return "buy";
  if (t.includes("負面") || t.includes("偏空")) return "avoid";
  return "neutral";
}

export function badgeClass(tone: BadgeTone): string {
  return `inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${TONE_CLASS[tone]}`;
}

export function scoreBarWidth(scoreTotal: number | null | undefined): number {
  if (typeof scoreTotal !== "number" || Number.isNaN(scoreTotal)) return 0;
  return Math.max(0, Math.min(100, (scoreTotal / 5) * 100));
}
