export interface DefenseScenario {
  id: string;
  title: string;
  drawdownRange: string;
  condition: string;
  flows: string[];
  flowNote: string;
  manual?: boolean;
  active: boolean;
}

export interface RelativeStrengthMetrics {
  numReturn: number;
  denReturn: number;
  rsSpread: number;
  ratioChange: number | null;
  signal: string;
  tone: "hedge" | "risk_on" | "neutral";
  windowDays: number;
  zScore?: number | null;
  zMean?: number | null;
  zStdDev?: number | null;
  zSampleSize?: number;
  zLookback?: number;
  significance?: "strong" | "mild" | "normal" | "none" | "insufficient" | string;
  zHistory?: Array<{ date: string; spread: number; zScore: number }>;
  thresholds?: { mild: number; strong: number };
}

export interface ZScoreGuide {
  lookback: number;
  rsWindow: number;
  mild: number;
  strong: number;
  note: string;
}

export interface RelativeStrengthItem {
  id: string;
  label: string;
  numerator: string;
  denominator: string;
  meaning: string;
  status: string;
  metrics: RelativeStrengthMetrics | null;
  volume: {
    latest: number;
    avg: number;
    multiple: number;
    spike: boolean;
  } | null;
}

export interface FundFlowMetrics {
  return20d: number;
  spyReturn20d: number;
  rsSpread: number;
  tone: "hedge" | "risk_on" | "neutral";
}

export interface FundFlowItem {
  symbol: string;
  scenarios: string[];
  status: string;
  metrics: FundFlowMetrics | null;
}

export interface RatioSeriesPoint {
  date: string;
  ratio: number;
  indexed: number;
}

export interface DefenseRotationReport {
  version: number;
  updatedAt: string;
  spy: {
    price: number | null;
    drawdownFromHigh: number | null;
    drawdownPct: string | null;
    activeScenarioId: string | null;
  };
  regime: string;
  zScoreGuide?: ZScoreGuide;
  scenarios: DefenseScenario[];
  relativeStrength: RelativeStrengthItem[];
  fundFlowComparison?: FundFlowItem[];
  ratioSeries?: Record<string, RatioSeriesPoint[]>;
}

export async function fetchDefenseRotation(): Promise<DefenseRotationReport | null> {
  try {
    const response = await fetch("/reports/defense-rotation.json");
    if (!response.ok) return null;
    return (await response.json()) as DefenseRotationReport;
  } catch {
    return null;
  }
}
