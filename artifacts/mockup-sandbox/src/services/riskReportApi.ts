export interface PriceVolumeInsight {
  status: string;
  pattern?: string;
  position?: string;
  interpretation?: string;
  tone?: string;
  detail?: string;
  volumeVsAvg20?: number;
  daysAboveVolMa5?: number;
  divergence?: string | null;
}

export interface RiskSummaryItem {
  code: string;
  name: string;
  price: number;
  risk: string;
  score: string | null;
  scoreTotal: number | null;
  verdict: string | null;
  volumeStatus: string | null;
  priceVolume?: PriceVolumeInsight | null;
  sentiment: string;
}

export interface RiskSummary {
  version: number;
  updatedAt: string;
  items: RiskSummaryItem[];
}

export async function fetchRiskSummary(): Promise<RiskSummary | null> {
  try {
    const response = await fetch("/reports/risk-summary.json");
    if (!response.ok) return null;
    return (await response.json()) as RiskSummary;
  } catch {
    return null;
  }
}

export function riskByCode(
  summary: RiskSummary | null,
): Map<string, RiskSummaryItem> {
  const map = new Map<string, RiskSummaryItem>();
  if (!summary) return map;
  for (const item of summary.items) {
    map.set(item.code.trim().toUpperCase(), item);
  }
  return map;
}
