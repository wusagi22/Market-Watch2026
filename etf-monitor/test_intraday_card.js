// ============================================================
// test_intraday_card.js — 日內動能卡片盤中／收盤標籤測試（Node）
// 執行：node test_intraday_card.js（在 etf-monitor/ 目錄下）
// 做法：從 docs/intraday.html 直接抽出 summaryCard 實際程式碼（不是複製品），
//   以 2026-11-24 實測夾具渲染，檢查盤中與收盤兩種標籤。
// 夾具數值為當日實測值：盤中 2330（11/24 11:15，收 2230，分數 +2 偏多）、
//   收盤 2330（11/23 13:15，收 2030，分數 +2 偏多）。
// ============================================================

const fs = require("fs");
const path = require("path");

const HERE = __dirname;
const HTML_PATH = path.join(HERE, "..", "docs", "intraday.html");
const FIXTURE_PATH = path.join(HERE, "testdata-intraday-20261124.json");

function main() {
  const html = fs.readFileSync(HTML_PATH, "utf-8");
  const fixture = JSON.parse(fs.readFileSync(FIXTURE_PATH, "utf-8"));

  // 抽出卡片實際使用的函式：從 const esc 起，到 function chartCard() 為止
  // （含 num / plain / cls / scoreTone / gauge / summaryCard）
  const start = html.indexOf("const esc = ");
  if (start < 0) throw new Error("找不到 const esc");
  const end = html.indexOf("function chartCard()", start);
  if (end < 0) throw new Error("找不到 function chartCard()");
  const src = html.slice(start, end);

  eval(src); // eslint-disable-line no-eval

  const failures = [];
  const check = (name, cond, detail = "") => {
    if (cond) console.log(`PASS ${name}`);
    else { failures.push(name); console.log(`FAIL ${name}: ${detail}`); }
  };
  const hasUndef = (s) => /undefined|NaN/.test(s);

  // --- 盤中卡片 ---
  const intra = summaryCard("2330", { name: "台積電" }, fixture.intraday);
  check("盤中標題為 盤中動能", intra.includes("盤中動能") && !intra.includes("收盤動能"), intra.slice(0, 400));
  check("盤中 meta 顯示 截至 11:15（延遲約15分鐘）",
    intra.includes("盤中、截至 11:15（延遲約15分鐘）"), intra.slice(0, 400));
  check("盤中收盤價 2,230.00", intra.includes("2,230.00"), intra.slice(0, 600));
  check("盤中無 undefined/NaN", !hasUndef(intra));

  // --- 收盤卡片 ---
  const close = summaryCard("2330", { name: "台積電" }, fixture.close);
  check("收盤標題為 收盤動能", close.includes("收盤動能") && !close.includes("盤中動能"), close.slice(0, 400));
  check("收盤 meta 顯示 最後一根 13:15–13:30",
    close.includes("最後一根 13:15–13:30"), close.slice(0, 400));
  check("收盤價 2,030.00", close.includes("2,030.00"), close.slice(0, 600));
  check("收盤無 undefined/NaN", !hasUndef(close));

  // --- 頁尾說明提到盤中刷新 ---
  check("頁尾提到 盤中每 15 分鐘刷新", html.includes("盤中每 15 分鐘刷新"));

  if (failures.length) {
    console.log(`\n${failures.length} FAILURES: ${failures.join(", ")}`);
    process.exit(1);
  }
  console.log("\nALL TESTS PASSED");
}

main();
