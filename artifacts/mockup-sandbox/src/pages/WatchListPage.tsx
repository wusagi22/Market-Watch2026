import { FormEvent, useCallback, useEffect, useState } from "react";

import {
  commitWatchlist,
  createWatchlistItem,
  fetchWatchlist,
  removeWatchlistItem,
  type WatchlistItem,
} from "@/services/watchlistApi";

export default function WatchListPage() {
  const [items, setItems] = useState<WatchlistItem[]>([]);
  const [symbol, setSymbol] = useState("");
  const [name, setName] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadItems = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setItems(await fetchWatchlist());
    } catch (err) {
      setError(err instanceof Error ? err.message : "載入失敗");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    setSuccess(null);
    try {
      await createWatchlistItem(symbol, name);
      setSymbol("");
      setName("");
      await loadItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : "新增失敗");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDelete(itemSymbol: string) {
    setError(null);
    setSuccess(null);
    try {
      await removeWatchlistItem(itemSymbol);
      await loadItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : "刪除失敗");
    }
  }

  async function handleCommit() {
    setCommitting(true);
    setError(null);
    setSuccess(null);
    try {
      const result = await commitWatchlist();
      if (result.committed) {
        setSuccess(
          `已提交 ${result.commitHash ?? ""}：${result.message}`.trim(),
        );
      } else {
        setSuccess(result.message);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Commit 失敗");
    } finally {
      setCommitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-gray-50 p-6 md:p-10">
      <div className="mx-auto max-w-4xl space-y-8">
        <header className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-gray-900">
              監測名單管理 (Watch List)
            </h1>
            <p className="mt-2 text-sm text-gray-500">
              新增或刪除標的後，資料會寫入{" "}
              <code className="rounded bg-gray-100 px-1.5 py-0.5">
                etf-monitor/data/watchlist.json
              </code>
              ，下次執行監測報告時自動套用。
            </p>
          </div>
          <button
            type="button"
            onClick={() => void handleCommit()}
            disabled={committing}
            className="rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-900 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {committing ? "提交中..." : "一鍵 Commit watchlist.json"}
          </button>
        </header>

        <section className="rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
          <h2 className="mb-4 text-lg font-medium text-gray-900">新增標的</h2>
          <form className="grid gap-4 md:grid-cols-[1fr_1fr_auto]" onSubmit={handleSubmit}>
            <label className="block text-sm">
              <span className="mb-1 block font-medium text-gray-700">代碼 *</span>
              <input
                required
                value={symbol}
                onChange={(event) => setSymbol(event.target.value)}
                placeholder="例如：AAPL、0050.TW"
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium text-gray-700">名稱 *</span>
              <input
                required
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="例如：Apple Inc."
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
              />
            </label>
            <div className="flex items-end">
              <button
                type="submit"
                disabled={submitting}
                className="w-full rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60 md:w-auto"
              >
                {submitting ? "新增中..." : "新增"}
              </button>
            </div>
          </form>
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
            <h2 className="text-lg font-medium text-gray-900">目前監測名單</h2>
          </div>
          {loading ? (
            <p className="px-6 py-8 text-sm text-gray-500">載入中...</p>
          ) : items.length === 0 ? (
            <p className="px-6 py-8 text-sm text-gray-500">尚未新增任何標的。</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="bg-gray-50 text-left text-gray-600">
                  <tr>
                    <th className="px-6 py-3 font-medium">代碼</th>
                    <th className="px-6 py-3 font-medium">名稱</th>
                    <th className="px-6 py-3 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {items.map((item) => (
                    <tr key={item.symbol}>
                      <td className="px-6 py-3 font-mono font-medium text-gray-900">
                        {item.symbol}
                      </td>
                      <td className="px-6 py-3 text-gray-700">{item.name}</td>
                      <td className="px-6 py-3">
                        <button
                          type="button"
                          onClick={() => void handleDelete(item.symbol)}
                          className="rounded-md border border-red-200 px-3 py-1.5 text-red-600 hover:bg-red-50"
                        >
                          刪除
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
