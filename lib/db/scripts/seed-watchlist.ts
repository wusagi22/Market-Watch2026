import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { db, watchlistTable } from "../src/index";

const seedPath = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../../etf-monitor/data/watchlist.json",
);

async function main(): Promise<void> {
  const raw = JSON.parse(fs.readFileSync(seedPath, "utf-8")) as {
    items?: Array<{ symbol?: string; code?: string; name?: string }>;
  };

  const rows = (raw.items ?? [])
    .map((item) => ({
      code: (item.code ?? item.symbol ?? "").trim().toUpperCase(),
      name: (item.name ?? "").trim(),
    }))
    .filter((item) => item.code && item.name);

  if (rows.length === 0) {
    throw new Error("No watchlist rows found in seed file.");
  }

  await db
    .insert(watchlistTable)
    .values(rows)
    .onConflictDoNothing({ target: watchlistTable.code });

  console.log(`Seeded ${rows.length} watchlist rows (duplicates skipped).`);
  process.exit(0);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
