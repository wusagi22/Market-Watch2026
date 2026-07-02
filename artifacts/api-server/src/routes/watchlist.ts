import { Router, type IRouter } from "express";
import { z } from "zod";
import {
  addWatchlistItem,
  deleteWatchlistItem,
  listWatchlistItems,
  WatchlistNotFoundError,
  WatchlistValidationError,
} from "../lib/watchlist-store";
import {
  commitWatchlist,
  WatchlistGitError,
} from "../lib/watchlist-git";

const router: IRouter = Router();

const createWatchlistBodySchema = z.object({
  symbol: z.string().min(1, "代碼為必填欄位"),
  name: z.string().min(1, "名稱為必填欄位"),
});

router.get("/watchlist", async (_req, res) => {
  try {
    const items = await listWatchlistItems();
    res.json({ items });
  } catch (error) {
    res.status(500).json({ error: "無法讀取監測名單" });
  }
});

router.post("/watchlist", async (req, res) => {
  const parsed = createWatchlistBodySchema.safeParse(req.body);
  if (!parsed.success) {
    res.status(400).json({ error: parsed.error.errors[0]?.message ?? "請求格式錯誤" });
    return;
  }

  try {
    const item = await addWatchlistItem(parsed.data.symbol, parsed.data.name);
    res.status(201).json({ item });
  } catch (error) {
    if (error instanceof WatchlistValidationError) {
      res.status(400).json({ error: error.message });
      return;
    }
    res.status(500).json({ error: "無法新增監測標的" });
  }
});

router.post("/watchlist/commit", async (_req, res) => {
  try {
    const result = await commitWatchlist();
    res.json(result);
  } catch (error) {
    if (error instanceof WatchlistGitError) {
      res.status(400).json({ error: error.message });
      return;
    }
    res.status(500).json({ error: "無法提交 watchlist.json" });
  }
});

router.delete("/watchlist/:symbol", async (req, res) => {
  const symbol = req.params.symbol;
  if (!symbol) {
    res.status(400).json({ error: "代碼為必填欄位" });
    return;
  }

  try {
    await deleteWatchlistItem(symbol);
    res.status(204).send();
  } catch (error) {
    if (error instanceof WatchlistValidationError) {
      res.status(400).json({ error: error.message });
      return;
    }
    if (error instanceof WatchlistNotFoundError) {
      res.status(404).json({ error: error.message });
      return;
    }
    res.status(500).json({ error: "無法刪除監測標的" });
  }
});

export default router;
