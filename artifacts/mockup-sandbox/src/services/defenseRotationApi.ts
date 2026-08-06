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
