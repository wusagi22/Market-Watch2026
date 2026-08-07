import { useCallback, useEffect, useState, type ReactNode } from "react";

import AppNav from "@/components/AppNav";
import StrategyLabPanel from "@/components/StrategyLabPanel";
import CoreSatellitePanel from "@/components/CoreSatellitePanel";
import DefenseStrategyPanel from "@/components/DefenseStrategyPanel";
import {
  fetchCoreSatellite,
  type CoreSatelliteReport,
} from "@/services/coreSatelliteApi";
import {
  fetchCoreSatelliteBacktest,
  type CoreSatelliteBacktestReport,
} from "@/services/coreSatelliteBacktestApi";
import {
  fetchDefenseRotation,
  type DefenseRotationReport,
} from "@/services/defenseRotationApi";
import {
  fetchRiskSummary,
  riskByCode,
  type RiskSummary,
} from "@/services/riskReportApi";
import {
  createWatchlistItem,
  fetchWatchlist,
  removeWatchlistItem,
  type WatchlistItem,
} from "@/services/watchlistApi";
import { triggerRiskReport } from "@/services/reportTriggerApi";
import {
  badgeClass,
  cleanStatusLabel,
  riskTone,
  scoreBarWidth,
  sentimentTone,
  verdictTone,
} from "@/lib/riskBadges";

export default function WatchListPage() {
  const [items, setItems] = useState<WatchlistItem[]>([]);
  const [riskSummary, setRiskSummary] = useState<RiskSummary | null>(null);
  const [defenseReport, setDefenseReport] =
    useState<DefenseRotationReport | null>(null);
  const [coreSatelliteReport, setCoreSatelliteReport] =
    useState<CoreSatelliteReport | null>(null);
  const [backtestReport, setBacktestReport] =
    useState<CoreSatelliteBacktestReport | null>(null);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [triggeringReport, setTriggeringReport] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<ReactNode | null>(null);

  const loadItems = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [watchlist, summary, defense, coreSatellite, backtest] =
        await Promise.all([
          fetchWatchlist(),
          fetchRiskSummary(),
          fetchDefenseRotation(),
          fetchCoreSatellite(),
          fetchCoreSatelliteBacktest(),
        ]);
      setItems(watchlist);
      setRiskSummary(summary);
      setDefenseReport(defense);
      setCoreSatelliteReport(coreSatellite);
      setBacktestReport(backtest);
    } catch (err) {
      setError(err instanceof Error ? err.message : "載入失敗");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  const riskMap = riskByCode(riskSummary);

  async function handleAddWatchlist() {
    const trimmedCode = code.trim();
    if (!trimmedCode) {
      setError("請輸入代碼");
      return;
    }

    setSubmitting(true);
    setError(null);
    setSuccess(null);
    try {
      await createWatchlistItem(trimmedCode, name);
      setCode("");
      setName("");
      setSuccess("已加入觀察名單，並同步至 Neon 雲端資料庫。");
      await loadItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : "加入觀察失敗");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleTriggerReport() {
    setTriggeringReport(true);
    setError(null);
    setSuccess(null);
    try {
      const result = await triggerRiskReport();
      setSuccess(
        <>
          {result.message}{" "}
          <a
            href={result.actionsUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium underline"
          >
            查看 Actions 進度
          </a>
        </>,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "觸發報告失敗");
    } finally {
      setTriggeringReport(false);
    }
  }

  async function handleDelete(itemCode: string) {
    setError(null);
    setSuccess(null);
    try {
      await removeWatchlistItem(itemCode);
      setSuccess("已從觀察名單移除。");
      await loadItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : "刪除失敗");
    }
  }

  return (
    <div className="min-h-screen bg-gray-50">
      <AppNav />
      <div className="mx-auto max-w-6xl space-y-8 p-6 md:p-10">
        <header>
          <h1 className="text-2xl font-semibold text-gray-900">
            觀察名單 (Watchlist)
          </h1>
          <p className="mt-2 text-sm text-gray-500">
            觀察股由 Neon 雲端資料庫管理；風險評分、買入建議與市場情緒來自
            etf-monitor 每日簡報。
          </p>
          {riskSummary?.updatedAt ? (
            <p className="mt-1 text-xs text-gray-400">
              ETF 風險簡報最後更新：{riskSummary.updatedAt}
              {" · "}
              <a
                href="/etf-risk.html"
                target="_blank"
                rel="noopener noreferrer"
                className="text-blue-600 hover:underline"
              >
                查看風險簡報（可讀版）
              </a>
              {" · "}
              <a
                href="/reports/etf-risk.md"
                target="_blank"
                rel="noopener noreferrer"
                className="text-gray-500 hover:underline"
              >
                原始 Markdown
              </a>
            </p>
          ) : null}
          <div className="mt-4">
            <button
              type="button"
              onClick={() => void handleTriggerReport()}
              disabled={triggeringReport}
              className="rounded-md border border-indigo-200 bg-indigo-50 px-4 py-2 text-sm font-medium text-indigo-700 hover:bg-indigo-100 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {triggeringReport ? "觸發中..." : "更新風險數據"}
            </button>
            <p className="mt-2 text-xs text-gray-400">
              觸發 GitHub Actions 重新產生 ETF 風險簡報，完成後請重新整理頁面。
            </p>
          </div>
        </header>

        <section className="rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
          <h2 className="mb-4 text-lg font-medium text-gray-900">新增觀察股</h2>
          <div className="grid gap-4 md:grid-cols-[1fr_1fr_auto]">
            <label className="block text-sm">
              <span className="mb-1 block font-medium text-gray-700">代碼 *</span>
              <input
                value={code}
                onChange={(event) => setCode(event.target.value)}
                placeholder="例如：VOO、SPY、0050.TW"
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium text-gray-700">
                名稱（選填）
              </span>
              <input
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="例如：Vanguard S&P 500"
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
              />
            </label>
            <div className="flex items-end">
              <button
                type="button"
                onClick={() => void handleAddWatchlist()}
                disabled={submitting}
                className="w-full rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60 md:w-auto"
              >
                {submitting ? "加入中..." : "加入觀察"}
              </button>
            </div>
          </div>
        </section>

        {error ? (
          <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
            {error}
          </div>
        ) : null}

        {success ? (
          <div className="rounded-md border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-700">
            {success}
          </div>
        ) : null}

        <DefenseStrategyPanel report={defenseReport} />

        <CoreSatellitePanel report={coreSatelliteReport} />

        <section className="rounded-lg border border-gray-200 bg-white shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-200 px-6 py-4">
            <div>
              <h2 className="text-lg font-medium text-gray-900">
                目前觀察名單與 ETF 風險簡報
              </h2>
              <p className="mt-1 text-xs text-gray-500">
                風險 / 建議以顏色標籤區分；完整說明見風險簡報頁。
              </p>
            </div>
            <a
              href="/etf-risk.html"
              target="_blank"
              rel="noopener noreferrer"
              className="rounded-full border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-100"
            >
              開啟可讀版簡報
            </a>
          </div>
          {loading ? (
            <p className="px-6 py-8 text-sm text-gray-500">載入中...</p>
          ) : items.length === 0 ? (
            <p className="px-6 py-8 text-sm text-gray-500">
              尚未加入任何觀察股。
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-gray-500">
                  <tr>
                    <th className="px-4 py-3 font-semibold">代碼</th>
                    <th className="px-4 py-3 font-semibold">名稱</th>
                    <th className="px-4 py-3 font-semibold">收盤</th>
                    <th className="px-4 py-3 font-semibold">風險</th>
                    <th className="px-4 py-3 font-semibold">五層評分</th>
                    <th className="px-4 py-3 font-semibold">買入建議</th>
                    <th className="px-4 py-3 font-semibold">市場情緒</th>
                    <th className="px-4 py-3 font-semibold">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {items.map((item) => {
                    const risk = riskMap.get(item.code.trim().toUpperCase());
                    const scoreLabel =
                      risk?.score ??
                      (risk?.scoreTotal != null ? `${risk.scoreTotal}/5` : "—");
                    const bar = scoreBarWidth(risk?.scoreTotal ?? null);
                    return (
                      <tr key={item.code} className="hover:bg-slate-50/80">
                        <td className="px-4 py-3.5 font-mono text-[0.95rem] font-bold text-gray-900">
                          {item.code}
                        </td>
                        <td className="px-4 py-3.5 text-gray-600">
                          {item.name ?? risk?.name ?? "—"}
                        </td>
                        <td className="px-4 py-3.5 font-mono tabular-nums text-gray-800">
                          {risk?.price ?? "—"}
                        </td>
                        <td className="px-4 py-3.5">
                          {risk?.risk ? (
                            <span className={badgeClass(riskTone(risk.risk))}>
                              {cleanStatusLabel(risk.risk)}
                            </span>
                          ) : (
                            <span className="text-gray-400">—</span>
                          )}
                        </td>
                        <td className="px-4 py-3.5">
                          <span className="inline-flex items-center gap-2">
                            <span className="inline-block h-2 w-16 overflow-hidden rounded-full bg-slate-200">
                              <span
                                className="block h-full rounded-full bg-blue-600"
                                style={{ width: `${bar}%` }}
                              />
                            </span>
                            <span className="font-semibold text-gray-800">
                              {scoreLabel}
                            </span>
                          </span>
                        </td>
                        <td className="px-4 py-3.5">
                          {risk?.verdict ? (
                            <span className={badgeClass(verdictTone(risk.verdict))}>
                              {cleanStatusLabel(risk.verdict)}
                            </span>
                          ) : (
                            <span className="text-gray-400">—</span>
                          )}
                        </td>
                        <td className="px-4 py-3.5">
                          {risk?.sentiment ? (
                            <span
                              className={badgeClass(sentimentTone(risk.sentiment))}
                            >
                              {cleanStatusLabel(risk.sentiment)}
                            </span>
                          ) : (
                            <span className="text-gray-400">—</span>
                          )}
                        </td>
                        <td className="px-4 py-3.5">
                          <button
                            type="button"
                            onClick={() => void handleDelete(item.code)}
                            className="rounded-md border border-red-200 px-3 py-1.5 text-red-600 hover:bg-red-50"
                          >
                            移除
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {!loading && !riskSummary ? (
            <p className="border-t border-gray-100 px-6 py-4 text-xs text-amber-700">
              尚未載入 ETF 風險簡報資料。請確認報告 workflow 已執行，或重新部署
              Pages。
            </p>
          ) : null}
        </section>

        <StrategyLabPanel
          report={coreSatelliteReport}
          backtest={backtestReport}
        />
      </div>
    </div>
  );
}
