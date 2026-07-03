import { pgTable, serial, text } from "drizzle-orm/pg-core";

export const watchlistTable = pgTable("watchlist", {
  id: serial("id").primaryKey(),
  code: text("code").notNull().unique(),
  name: text("name").notNull(),
});

export type WatchlistRow = typeof watchlistTable.$inferSelect;
