export interface CoreSatelliteDiagnosis {
  problem: string;
  evidence: string;
  rootCause: string;
}

export interface CoreSatelliteImprovement {
  priority: number;
  id: string;
  title: string;
  effect: string;
  difficulty: number;
  status: "live" | "planned" | string;
  note: string;
}

export interface CoreSatelliteRegime {
  state: "bull" | "bear" | "unknown" | string;
  label: string;
  aboveMa200: boolean | null;
  vix: number | null;
  exitRule: string;
}

export interface IdleAllocation {
  vix: number | null;
  mode: string;
  weights: Record<string, number>;
  note: string;
}

export interface SatellitePick {
  symbol: string;
  weight: number;
  score?: number;
  signal?: string;
}

export interface SatelliteAction {
  mode: "deploy" | "idle" | string;
  label: string;
  picks: SatellitePick[];
  note: string;
}

export interface CoreSatelliteAllocation {
  core: { symbol: string; weight: number; note: string };
  satelliteWeight: number;
  satellite: SatelliteAction;
  idleCash: IdleAllocation;
}

export interface BlueLightMetrics {
  rsi: number;
  distFromMa200: number;
  atrPct: number | null;
  volPercentile: number | null;
  volBucket: string;
  thresholdRsi: number;
  thresholdDist: number;
  score: number;
  maxScore: number;
  signal: string;
  tone: "blue" | "yellow" | "red" | string;
  price: number;
}

export interface BlueLightItem {
  symbol: string;
  name: string;
  group: string;
  status: string;
  metrics: BlueLightMetrics | null;
}

export interface CoreSatelliteReport {
  version: number;
  updatedAt: string;
  summary: string;
  philosophy: string;
  diagnosis: CoreSatelliteDiagnosis[];
  improvements: CoreSatelliteImprovement[];
  regime: CoreSatelliteRegime;
  allocation: CoreSatelliteAllocation;
  blueLightBoard: BlueLightItem[];
}

export async function fetchCoreSatellite(): Promise<CoreSatelliteReport | null> {
  try {
    const response = await fetch("/reports/core-satellite.json");
    if (!response.ok) return null;
    return (await response.json()) as CoreSatelliteReport;
  } catch {
    return null;
  }
}
