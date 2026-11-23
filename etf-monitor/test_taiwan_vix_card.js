// ============================================================
// test_taiwan_vix_card.js — 台灣 VIX 卡片渲染測試（Node）
// 執行：node test_taiwan_vix_card.js（在 etf-monitor/ 目錄下）
// 做法：從 docs/taiwan.html 直接抽出 esc / num / tone / renderTaiwanVix
//   的實際程式碼（不是複製品），以假 document 渲染夾具
//   testdata-taiwan-vix-20261123.json，檢查輸出 HTML。
// 夾具數值為 TAIFEX 官方 202611new.txt 實測值（11/23 55.36，+3.23）。
// ============================================================

const fs = require("fs");
const path = require("path");

const HERE = __dirname;
const HTML_PATH = path.join(HERE, "..", "docs", "taiwan.html");
const FIXTURE_PATH = path.join(HERE, "testdata-taiwan-vix-20261123.json");

function extract(src, startMarker, endMarker) {
  const start = src.indexOf(startMarker);
  if (start < 0) throw new Error(`找不到：${startMarker}`);
  const end = src.indexOf(endMarker, start + startMarker.length);
  if (end < 0) throw new Error(`找不到結束標記：${endMarker}`);
  return src.slice(start, end);
}

function main() {
  const html = fs.readFileSync(HTML_PATH, "utf-8");
  const fixture = JSON.parse(fs.readFileSync(FIXTURE_PATH, "utf-8"));

  // 抽出卡片實際使用的函式（依檔案內的順序切段）
  const escSrc = extract(html, "function esc(t) {", "function num(");
  const numSrc = extract(html, "function num(", "const plain");
  const toneSrc = extract(html, "function tone(v) {", "const TONE_LABEL");
  const renderSrc = extract(html, "function renderTaiwanVix(data) {", "async function loadTaiwanVix");

  // 假 document：只提供 getElementById，元素以 innerHTML / textContent 記錄
  const elements = {};
  const document = {
    getElementById: (id) => {
      if (!elements[id]) elements[id] = { innerHTML: "", textContent: "" };
      return elements[id];
    },
  };
  const $ = (id) => document.getElementById(id);

  // 在此 scope 內定義抽出的函式（它們引用 $ / esc / num / tone）
  eval(escSrc + numSrc + toneSrc + renderSrc); // eslint-disable-line no-eval

  const failures = [];
  const check = (name, cond, detail = "") => {
    if (cond) console.log(`PASS ${name}`);
    else { failures.push(name); console.log(`FAIL ${name}: ${detail}`); }
  };

  // --- 正常渲染 ---
  renderTaiwanVix(fixture);
  const out = elements["taiwan-vix"].innerHTML;
  const meta = elements["vix-meta"].textContent;
  check("latest value 55.36", out.includes("55.36"), out.slice(0, 200));
  check("change +3.23", out.includes("+3.23"), out.slice(0, 400));
  check("latest date 2026-11-23", out.includes("2026-11-23"));
  check("prev date 2026-11-20", out.includes("2026-11-20"));
  check("band 極端", out.includes("極端"));
  check("history oldest 2026-10-27", out.includes("2026-10-27"));
  check("history mid 2026-11-18 45.77", out.includes("2026-11-18") && out.includes("45.77"));
  check("no undefined/NaN", !out.includes("undefined") && !out.includes("NaN"), out.slice(0, 300));
  check("meta shows date + source", meta.includes("2026-11-23") && meta.includes("期交所"), meta);
  const rows = (out.match(/<tr>/g) || []).length - 1; // 扣掉表頭
  check("history table has 20 rows", rows === 20, `rows=${rows}`);

  // --- 空資料：顯示「尚未產生」，不炸掉 ---
  renderTaiwanVix({ taiwan_vix: null });
  check("null payload shows empty state",
    elements["taiwan-vix"].innerHTML.includes("尚未產生台灣 VIX"));
  renderTaiwanVix(null);
  check("null data shows empty state",
    elements["taiwan-vix"].innerHTML.includes("尚未產生台灣 VIX"));

  console.log(failures.length === 0 ? "ALL PASSED" : `${failures.length} FAILED`);
  process.exit(failures.length === 0 ? 0 : 1);
}

main();
