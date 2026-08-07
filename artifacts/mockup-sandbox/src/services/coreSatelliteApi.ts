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
  state: "bull" | "bear" | "transition" | "unknown" | string;
  label: string;
  aboveMa200: boolean | null;
  vix: number | null;
  exitRule: string;
  weekly?: {
    direction?: string;
    label?: string;
    close?: number | null;
    maFast?: number | null;
    maSlow?: number | null;
  };
  daily?: {
    state?: string;
    label?: string;
    aboveMa200?: boolean | null;
    distMa200Pct?: number | null;
  };
  warnings?: {
    score?: number;
    severity?: string;
    label?: string;
    items?: Array<{
      id: string;
      label?: string;
      score?: number;
      status?: string;
    }>;
  };
  execution?: {
    equityPct?: number;
    coreWeight?: number;
    satWeight?: number;
    defenseWeight?: number;
    stopMult?: number;
    entryMode?: string;
    entryNote?: string;
    floorNote?: string;
  };
  pipeline?: string[];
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
  blueScore?: number;
  signal?: string;
  suggestedShares?: number;
  trailStop?: number;
  timeStopDays?: number;
  exitSignal?: string;
}

export interface SatelliteAction {
  mode: "deploy" | "idle" | string;
  label: string;
  picks: SatellitePick[];
  note: string;
}

export interface DefenseSleeve {
  weight: number;
  weights: Record<string, number>;
  note: string;
}

export interface CoreSatelliteAllocation {
  core: { symbol: string; weight: number; note: string };
  satelliteWeight: number;
  satellite: SatelliteAction;
  defenseSleeve?: DefenseSleeve | null;
  idleCash: IdleAllocation;
  equityPct?: number;
  execution?: {
    stopMult?: number;
    entryMode?: string;
    neverFlat?: boolean;
    floorNote?: string;
  };
}

export interface AdaptiveParams {
  rsiPanic: number;
  rsiGreed: number;
  distPct: number;
  atrMult: number;
  timeStop: number;
}

export interface RiskSizing {
  riskPerTradePct: number;
  equityRef: number;
  suggestedShares: number;
  suggestedNotional: number;
  suggestedWeight: number;
  note: string;
}

export interface BlueLightMetrics {
  rsi: number;
  distFromMa200: number;
  atr?: number | null;
  atrPct: number | null;
  avgAtrPct60?: number | null;
  volPercentile: number | null;
  volBucket: string;
  params?: AdaptiveParams;
  thresholdRsi: number;
  thresholdDist: number;
  score: number;
  maxScore: number;
  blueScore?: number;
  signal: string;
  tone: "blue" | "yellow" | "red" | "neutral" | string;
  entrySignal?: string;
  exitSignal?: string;
  redLightExit?: boolean;
  trailStop?: number;
  stopDistance?: number;
  timeStopDays?: number;
  riskSizing?: RiskSizing;
  price: number;
}

export interface BlueLightItem {
  symbol: string;
  name: string;
  group: string;
  status: string;
  metrics: BlueLightMetrics | null;
}

export interface ParamPack {
  version: string;
  riskPerTradePct: number;
  highVolThreshold: number;
  lowVolThreshold: number;
  executionNote: string;
  exits: string[];
}

export interface CoreSatelliteReport {
  version: number;
  updatedAt: string;
  summary: string;
  philosophy: string;
  paramPack?: ParamPack;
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
