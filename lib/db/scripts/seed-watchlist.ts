import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { db, watchlistTable } from "../src/index.ts";

const __dirname = dirname(fileURLToPath(import.meta.url));
const seedPath = resolve(__dirname, "../../../etf-monitor/data/watchlist.json");

interface SeedFile {
  items: Array<{ symbol?: string; code?: string; name: string }>;
}

async function main() {
  const raw = readFileSync(seedPath, "utf-8");
  const data = JSON.parse(raw) as SeedFile;

  for (const item of data.items) {
    const code = (item.code ?? item.symbol ?? "").trim().toUpperCase();
    const name = item.name.trim();
    if (!code || !name) continue;

    await db
      .insert(watchlistTable)
      .values({ code, name })
      .onConflictDoNothing();
  }

  console.log(`Seeded watchlist from ${seedPath}`);
}

main()
  .catch((error) => {
    console.error(error);
    process.exit(1);
  })
  .finally(async () => {
    process.exit(0);
  });
