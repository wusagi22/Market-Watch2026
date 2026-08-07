export interface BacktestWindowResult {
  label?: string | null;
  year?: number;
  startDate: string;
  endDate: string;
  totalReturnPct: number;
  cagrPct: number;
  maxDrawdownPct: number;
  sharpeRatio: number;
  totalTrades: number;
  winRatePct: number;
  avgWinPct: number;
  avgLossPct: number;
  avgHoldDays: number;
  finalEquity: number;
  vooBuyHoldReturnPct: number;
}

export interface CoreSatelliteBacktestReport {
  version: number;
  updatedAt: string;
  mode?: string;
  config?: {
    cashProxy?: string;
    cashProxyNote?: string;
    decadeStart?: string;
    decadeEnd?: string;
    years?: number;
    execution?: string;
  };
  /** legacy single-window fields */
  totalReturnPct?: number;
  cagrPct?: number;
  maxDrawdownPct?: number;
  sharpeRatio?: number;
  totalTrades?: number;
  winRatePct?: number;
  vooBuyHoldReturnPct?: number;
  full10y?: BacktestWindowResult;
  yearly?: BacktestWindowResult[];
}

export async function fetchCoreSatelliteBacktest(): Promise<CoreSatelliteBacktestReport | null> {
  try {
    const response = await fetch("/reports/core-satellite-backtest.json");
    if (!response.ok) return null;
    return (await response.json()) as CoreSatelliteBacktestReport;
  } catch {
    return null;
  }
}
