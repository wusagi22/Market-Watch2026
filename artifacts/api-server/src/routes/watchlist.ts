import { Router, type IRouter } from "express";
import { z } from "zod";
import {
  addWatchlistItem,
  deleteWatchlistItem,
  listWatchlistItems,
  WatchlistNotFoundError,
  WatchlistValidationError,
} from "../lib/watchlist-store";

const router: IRouter = Router();

const createWatchlistBodySchema = z.object({
  code: z.string().min(1, "代碼為必填欄位"),
  name: z.string().optional(),
});

router.get("/watchlist", async (_req, res) => {
  try {
    const items = await listWatchlistItems();
    res.json({ items });
  } catch (error) {
    res.status(500).json({
      error:
        error instanceof Error ? error.message : "無法讀取 Neon 監測名單",
    });
  }
});

router.post("/watchlist", async (req, res) => {
  const parsed = createWatchlistBodySchema.safeParse(req.body);
  if (!parsed.success) {
    res.status(400).json({
      error: parsed.error.errors[0]?.message ?? "請求格式錯誤",
    });
    return;
  }

  try {
    const item = await addWatchlistItem(parsed.data.code, parsed.data.name);
    res.status(201).json(item);
  } catch (error) {
    if (error instanceof WatchlistValidationError) {
      res.status(400).json({ error: error.message });
      return;
    }
    res.status(500).json({
      error: error instanceof Error ? error.message : "無法新增監測標的",
    });
  }
});

router.delete("/watchlist/:code", async (req, res) => {
  const code = req.params.code;
  if (!code) {
    res.status(400).json({ error: "代碼為必填欄位" });
    return;
  }

  try {
    await deleteWatchlistItem(code);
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
