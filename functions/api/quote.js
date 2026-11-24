// GET /api/quote?code=2330 — 動能頁的現價轉發。
// 瀏覽器不能直接抓證交所 MIS（沒有 CORS 標頭），所以由這個 Pages Function 在伺服器端抓，
// 再以 JSON 回傳給頁面。資料來源是證交所官方即時報價（mis.twse.com.tw）。
// 只允許動能頁的 9 檔股票（白名單），其餘代碼一律拒絕。
// 回傳的現價只供顯示，不參與任何動能計算。

const ALLOW = {
  "2059": "tse", // 川湖
  "2308": "tse", // 台達電
  "2330": "tse", // 台積電
  "2360": "tse", // 致茂
  "3013": "tse", // 晟銘電
  "3017": "tse", // 奇鋐
  "3665": "tse", // 貿聯-KY
  "6117": "tse", // 迎廣
  "0050": "tse", // 元大台灣 50
};

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "Access-Control-Allow-Origin": "*",
    },
  });
}

export async function onRequest(context) {
  if (context.request.method !== "GET") {
    return json({ ok: false, error: "method_not_allowed" }, 405);
  }
  const url = new URL(context.request.url);
  const code = (url.searchParams.get("code") || "").trim();
  const ex = ALLOW[code];
  if (!ex) {
    return json({ ok: false, error: "code_not_allowed", code }, 400);
  }

  let upstream;
  try {
    upstream = await fetch(
      `https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=${ex}_${code}.tw&json=1&delay=0`,
      {
        headers: {
          "User-Agent":
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        },
      }
    );
  } catch {
    return json({ ok: false, error: "upstream_unreachable", code }, 502);
  }
  if (!upstream.ok) {
    return json({ ok: false, error: "upstream_error", code, status: upstream.status }, 502);
  }
  let data;
  try {
    data = await upstream.json();
  } catch {
    return json({ ok: false, error: "upstream_bad_json", code }, 502);
  }
  const row = (data && Array.isArray(data.msgArray) && data.msgArray[0]) || null;
  if (!row) {
    return json({ ok: false, error: "no_quote", code }, 502);
  }

  // 現價：最新一筆成交價 trade.z；z 本身在某些狀態下是 "-"，不能只看 z。
  // 還沒有成交時不硬湊數字，回錯誤讓頁面退回靜態收盤價。
  const rawPrice = row.trade && row.trade.z != null ? String(row.trade.z) : String(row.z ?? "");
  const price = Number(rawPrice);
  const prevClose = Number(String(row.y ?? ""));
  if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(prevClose) || prevClose <= 0) {
    return json({ ok: false, error: "no_trade_yet", code }, 502);
  }
  const change = Math.round((price - prevClose) * 100) / 100;
  const changePct = Math.round((change / prevClose) * 10000) / 100;

  // 時間是台北時間：d = YYYYMMDD、t = HH:MM:SS
  const d = String(row.d || "");
  const t = String(row.t || (row.trade && row.trade.t) || "");
  const time = d.length === 8 ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)} ${t}` : t;

  return json({
    ok: true,
    code,
    name: String(row.n || ""),
    price,
    prevClose,
    change,
    changePct,
    time,
    source: "TWSE MIS",
  });
}
