export interface TriggerReportResult {
  ok: boolean;
  message: string;
  actionsUrl: string;
}

export async function triggerRiskReport(): Promise<TriggerReportResult> {
  const response = await fetch("/api/reports/trigger", {
    method: "POST",
    headers: {
      Accept: "application/json",
    },
  });

  const data = (await response.json()) as TriggerReportResult & {
    error?: string;
  };

  if (!response.ok) {
    throw new Error(data.error || `HTTP ${response.status}`);
  }

  return data;
}
