import { useCallback, useEffect, useState } from "react";

import AppNav from "@/components/AppNav";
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

export default function WatchListPage() {
  const [items, setItems] = useState<WatchlistItem[]>([]);
  const [riskSummary, setRiskSummary] = useState<RiskSummary | null>(null);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadItems = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [watchlist, summary] = await Promise.all([
        fetchWatchlist(),
        fetchRiskSummary(),
      ]);
      setItems(watchlist);
      setRiskSummary(summary);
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
                href="/reports/etf-risk.md"
                target="_blank"
                rel="noopener noreferrer"
                className="text-blue-600 hover:underline"
              >
                查看完整報告
              </a>
            </p>
          ) : null}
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

        <section className="rounded-lg border border-gray-200 bg-white shadow-sm">
          <div className="border-b border-gray-200 px-6 py-4">
            <h2 className="text-lg font-medium text-gray-900">
              目前觀察名單與 ETF 風險簡報
            </h2>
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
                <thead className="bg-gray-50 text-left text-gray-600">
                  <tr>
                    <th className="px-4 py-3 font-medium">代碼</th>
                    <th className="px-4 py-3 font-medium">名稱</th>
                    <th className="px-4 py-3 font-medium">收盤</th>
                    <th className="px-4 py-3 font-medium">風險</th>
                    <th className="px-4 py-3 font-medium">五層評分</th>
                    <th className="px-4 py-3 font-medium">買入建議</th>
                    <th className="px-4 py-3 font-medium">市場情緒</th>
                    <th className="px-4 py-3 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {items.map((item) => {
                    const risk = riskMap.get(item.code.trim().toUpperCase());
                    return (
                      <tr key={item.code}>
                        <td className="px-4 py-3 font-mono font-medium text-gray-900">
                          {item.code}
                        </td>
                        <td className="px-4 py-3 text-gray-700">
                          {item.name ?? risk?.name ?? "—"}
                        </td>
                        <td className="px-4 py-3 text-gray-700">
                          {risk?.price ?? "—"}
                        </td>
                        <td className="px-4 py-3 text-gray-700">
                          {risk?.risk ?? "—"}
                        </td>
                        <td className="px-4 py-3 text-gray-700">
                          {risk?.score ?? "—"}
                        </td>
                        <td className="px-4 py-3 text-gray-700">
                          {risk?.verdict ?? "—"}
                        </td>
                        <td className="px-4 py-3 text-gray-700">
                          {risk?.sentiment ?? "—"}
                        </td>
                        <td className="px-4 py-3">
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
      </div>
    </div>
  );
}
