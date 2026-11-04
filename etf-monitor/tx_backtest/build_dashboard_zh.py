"""Build a self-contained HTML dashboard from backtest results."""
import json, os, sys
import pandas as pd
import numpy as np

W = os.path.dirname(os.path.abspath(__file__))
res = json.load(open(os.path.join(W, 'data', 'backtest_results.json')))
cur = pd.read_csv(os.path.join(W, 'data', 'equity_curves.csv'), parse_dates=['date'])
S = res['strategies']
COLORS = {'benchmark_long': '#2563eb', 'gap_follow': '#dc2626', 'gap_fade': '#059669'}
NAMES = {'benchmark_long': '基準：長期持有 TX（連續合約）',
         'gap_follow': '缺口順勢（研究用）',
         'gap_fade': '缺口逆勢（研究用）'}

def svg_lines(series_dict, width=900, height=320, y_label='', zero_line=True):
    xs = np.arange(len(cur))
    allv = np.concatenate([np.asarray(v, dtype=float) for v in series_dict.values()])
    lo, hi = float(allv.min()), float(allv.max())
    pad = (hi - lo) * 0.05 or 1
    lo, hi = lo - pad, hi + pad
    def X(i): return 60 + i / max(1, len(cur) - 1) * (width - 80)
    def Y(v): return 10 + (hi - v) / (hi - lo) * (height - 40)
    parts = [f'<svg viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg" class="chart">']
    for gv in [0, 250000, 500000, 1000000, 2000000, 3000000, 4000000]:
        if lo <= gv <= hi:
            parts.append(f'<line x1="60" y1="{Y(gv):.1f}" x2="{width-20}" y2="{Y(gv):.1f}" stroke="#e5e7eb"/>'
                         f'<text x="55" y="{Y(gv)+4:.1f}" text-anchor="end" font-size="11" fill="#6b7280">{gv/1e6:.2f}M</text>')
    if zero_line and lo <= 0 <= hi:
        parts.append(f'<line x1="60" y1="{Y(0):.1f}" x2="{width-20}" y2="{Y(0):.1f}" stroke="#9ca3af" stroke-dasharray="4,4"/>')
    for key, vals in series_dict.items():
        pts = ' '.join(f'{X(i):.1f},{Y(v):.1f}' for i, v in enumerate(vals))
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{COLORS[key]}" stroke-width="1.8"/>')
    dates = pd.to_datetime(cur['date'])
    for yr in ['2024-01-01', '2024-07-01', '2025-01-01', '2025-07-01', '2026-01-01', '2026-07-01']:
        t = pd.Timestamp(yr)
        idx = int(np.argmin(np.abs((dates - t).dt.days)))
        parts.append(f'<text x="{X(idx):.1f}" y="{height-8}" text-anchor="middle" font-size="11" fill="#6b7280">{yr[:7]}</text>')
    parts.append(f'<text x="8" y="{height/2}" font-size="11" fill="#6b7280" transform="rotate(-90 8 {height/2})">{y_label}</text>')
    parts.append('</svg>')
    return ''.join(parts)

def legend():
    return ''.join(f'<span class="lg"><span class="dot" style="background:{COLORS[k]}"></span>{NAMES[k]}</span>'
                   for k in NAMES)

eq_all = {k: cur[k + '_equity_nt'].values for k in NAMES}
eq_day = {k: cur[k + '_equity_nt'].values for k in ['gap_follow', 'gap_fade']}
dd = {}
for k in NAMES:
    e = cur[k + '_equity_nt'].values
    peak = np.maximum.accumulate(np.concatenate([[200000], e]))
    dd[k] = -(np.concatenate([[200000], e]) - peak)[1:]  # depth >= 0, plot negative
dd_plot = {k: -v for k, v in dd.items()}
# note: dd_plot has same length as cur (684); svg_lines indexes by len(cur) -- ok

def kpi_cards():
    out = []
    for k in ['benchmark_long', 'gap_follow', 'gap_fade']:
        r = S[k]
        out.append(f'''<div class="card"><h3>{NAMES[k]}</h3>
        <div class="big">{r['total_pts']:+,.0f} 點</div>
        <div class="sub">NT$ {r['total_nt']:+,.0f} &nbsp;·&nbsp; {r['total_return_pct']:+,.1f}%（名目本金 NT$200,000）</div>
        <table class="kpi">
        <tr><td>勝率</td><td><b>{r['win_rate']*100:.1f}%</b> （{r['traded_days']} 個交易日）</td></tr>
        <tr><td>獲利因子</td><td><b>{r['profit_factor']:.2f}</b></td></tr>
        <tr><td>年化 Sharpe</td><td><b>{r['sharpe_annualized']:.2f}</b></td></tr>
        <tr><td>最大回撤</td><td><b>NT$ {r['max_drawdown_nt']:,.0f} ({r['max_drawdown_pct']:.1f}%)</b></td></tr>
        <tr><td>回撤高點 → 低點</td><td>{r['dd_peak_date']} → {r['dd_trough_date']} ({'已收復' if r['dd_recovered'] else '到結尾未收復'})</td></tr>
        <tr><td>平均獲利 / 平均虧損</td><td>{r['avg_win_pts']:+.1f} / {r['avg_loss_pts']:+.1f} 點</td></tr>
        <tr><td>最佳 / 最差單日</td><td>{r['best_day_pts']:+.0f} / {r['worst_day_pts']:+.0f} 點</td></tr>
        <tr><td>最長連續虧損</td><td>{r['max_consecutive_losses']} 天</td></tr>
        </table></div>''')
    return ''.join(out)

def year_table():
    rows = []
    for yr in ['2024', '2025', '2026']:
        cells = [f'<td>{yr}</td>']
        for k in ['benchmark_long', 'gap_follow', 'gap_fade']:
            y = S[k]['per_year'][yr]
            cells.append(f"<td>{y['total_pts']:+,.0f} pts<br>Sharpe {y['sharpe']:.2f}<br>勝率 {y['win_rate']*100:.1f}%</td>")
        rows.append('<tr>' + ''.join(cells) + '</tr>')
    return ('<table class="yr"><tr><th>年度</th><th>基準長期持有</th><th>缺口順勢</th><th>缺口逆勢</th></tr>'
            + ''.join(rows) + '</table>')

html = f'''<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">
<title>台指期回測績效儀表板 — 2024–2026</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;max-width:980px;margin:0 auto;padding:24px;color:#111827;line-height:1.5}}
h1{{font-size:26px}}h2{{font-size:20px;margin-top:36px;border-bottom:2px solid #e5e7eb;padding-bottom:6px}}
.card{{border:1px solid #e5e7eb;border-radius:10px;padding:16px;margin:12px 0}}
.big{{font-size:28px;font-weight:700}}.sub{{color:#6b7280;margin-bottom:8px}}
table.kpi td{{padding:2px 12px 2px 0}}table.kpi td:first-child{{color:#6b7280}}
table.yr{{border-collapse:collapse;width:100%}}table.yr th,table.yr td{{border:1px solid #e5e7eb;padding:8px;text-align:left}}
.lg{{margin-right:16px}}.dot{{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px}}
.chart{{width:100%;height:auto;background:#fafafa;border:1px solid #e5e7eb;border-radius:8px}}
.note{{background:#fef3c7;border-radius:8px;padding:12px 16px}}code{{background:#f3f4f6;padding:1px 5px;border-radius:4px}}
.small{{color:#6b7280;font-size:13px}}ul{{padding-left:20px}}
</style></head><body>
<h1>🇹🇼 台灣加權指數期貨（TX）— 回測績效儀表板</h1>
<p class="small">測試區間：<b>2024-01-02 → 2026-11-03</b> · 684 個交易日 · 每組策略 1 口 · 每點 NT$200 ·
每口名目本金 NT$200,000（Sharpe 與回撤 % 的分母）· 資料來源：期交所官方每日交易行情表（日盤）＋
缺口模型特徵（ADR＋夜盤）。產生時間 2026-11-04。</p>

<h2>策略總覽</h2>
{kpi_cards()}

<h2>權益曲線 — 全部策略（NT$）</h2>
<p>{legend()}</p>
{svg_lines(eq_all, y_label='NT$')}
<p class="small">基準從 NT$200,000 開始，結束於 NT${S['benchmark_long']['final_equity_nt']:,.0f}。
日內策略的曲線在大盤 2.5 倍漲幅旁邊顯得很小，見下方放大圖。</p>

<h2>權益曲線 — 僅日內策略（NT$，放大）</h2>
<p>{legend()}</p>
{svg_lines(eq_day, y_label='NT$')}
<div class="note"><b>先看這段：</b>兩條日內策略的權益曲線在最差時都跌破<b>零</b>
（缺口順勢低點約 NT$−114 萬，缺口逆勢低點約 NT$−68 萬，相對於 NT$20 萬起始名目本金）。
本回測沒有模擬追繳保證金——實盤上這些路徑在曲線收復之前就會被斷頭。
以每 NT$20 萬名目本金做 1 口的規模，撐不過這種回撤。</div>

<h2>最大回撤（水下圖，NT$，相對滾動高點的深度）</h2>
<p>{legend()}</p>
{svg_lines(dd_plot, y_label='NT$（低於高點）', zero_line=False)}
<p class="small">基準最大回撤：NT$1,672,600（27.6%），從高點到低點，後來有收復。
缺口順勢最大回撤：NT$2,015,400（高點的 230.5%——權益變成負數）。
缺口逆勢最大回撤：NT$967,800（高點的 338.9%——權益變成負數）。</p>

<h2>分年度表現</h2>
{year_table()}
<p class="small">缺口逆勢只在 2026 年賺錢（+5,362 點），2024 年（−682 點）與 2025 年（−1,520 點）都是賠的：
全期獲利是 regime 依賴，不是穩定的 edge。缺口順勢在 2024／2025 年大致打平小賺，
2026 年大賠（−5,762 點）。</p>

<h2>結論 — 以及不能這樣解讀的地方</h2>
<ul>
<li><b>基準就是大盤，不是策略能力。</b>+23,436 點大部分是加權指數本身從約 17,900 漲到 43,376。它的 Sharpe（1.04）與 55.5% 上漲日比率描述的是市場環境，不是技巧。</li>
<li><b>缺口模型的方向資訊撐不過開盤。</b>缺口順勢（跟著預估缺口方向從開盤做到收盤）扣成本後賠 −4,528 點。這與 2024–2026 年驗證一致：隔夜資訊預測的是<i>缺口</i>，不是日盤走勢——開盤時缺口已經發生了。</li>
<li><b>缺口逆勢全期獲利（+3,160 點，Sharpe 0.24，獲利因子 1.05）不是穩定的 edge：</b>三年裡有兩年賠錢，最差回撤超過名目本金。不要把它當成建議。</li>
<li><b>成本在這個規模下很關鍵：</b>每趟 1 點 × 約 683 個交易日＝683 點的拖累——比缺口逆勢在 2024–2025 年的全部毛利還大。</li>
<li><b>沒有接任何實盤部位或規則。</b>這份儀表板純屬研究，沒有接台積電 2,300 分批規則、沒有接任何部位、也不構成交易決策。</li>
</ul>

<h2>轉倉處理模組（專章）</h2>
<p><b>問題。</b>期貨回測絕不能把兩個契約之間的價差誤算成損益。期交所檔案有兩個特性讓直接拼接會出錯：
（1）每個月到期日當天，到期契約的 <code>settlement</code> 欄位在檔案裡是 <b>0.0</b>（本區間 34 個到期日全部驗證過——實際成交收盤價是正常的，結算價欄位不是）；
（2）檔案裡還列了價差契約（到期代碼像 <code>202312/202401</code>），那不是單邊部位。</p>
<p><b><code>rollover.py</code> 實作的規則：</b></p>
<ul>
<li>近月＝當天有正常收盤價的最小 6 位數月到期契約。價差契約（非 6 位數代碼）排除在外。週契約如果存在，也會被同一規則排除。</li>
<li>持有契約＝當天的近月。到期日當天到期契約還在交易，會持有到當天收盤；轉倉發生在<b>下一個</b>交易日。本區間共 35 次轉倉（2023 年 12 月 → 2026 年 11 月）。</li>
<li>每天的報酬與點數損益一律在<b>同一契約內</b>計算（close<sub>t</sub> 對同一契約的 close<sub>t−1</sub>）。持有新契約的第一天，基期用<b>新</b>契約自己的前一日收盤——舊契約與新契約之間的價差永遠不會被相減，所以<b>權益曲線裡不會出現轉倉跳空</b>。</li>
<li><code>settlement</code> 欄位永遠不用來算報酬（到期日當天它是 0.0）；只用實際成交收盤價。結算價數值只在稽核記錄裡列出供參考。</li>
<li>轉倉日期跟著資料走，不是寫死的行事曆：例如 2026 年 2 月在 <b>2026-02-24</b> 才轉倉，不是往常第三個週三後的週四，因為 202602 契約最後交易日是 2026-02-23（春節休市週——第三個週三 2026-02-18 沒有交易）。</li>
<li>基準點數交叉驗證：+23,436 點 vs 指數原始漲幅約 25,476 點——差的約 2,040 點正好是 35 次轉倉排除掉的價差總和（平均每次約 60 點），符合設計。</li>
</ul>
<p class="small">轉倉日期： 2023-12-21, 2024-01-18, 2024-02-22, 2024-03-21, 2024-04-18, 2024-05-16, 2024-06-20, 2024-07-18,
2024-08-22, 2024-09-19, 2024-10-17, 2024-11-21, 2024-12-19, 2025-01-16, 2025-02-20, 2025-03-20, 2025-04-17, 2025-05-22,
2025-06-19, 2025-07-17, 2025-08-21, 2025-09-18, 2025-10-16, 2025-11-20, 2025-12-18, 2026-01-22, 2026-02-24, 2026-03-19,
2026-04-16, 2026-05-21, 2026-06-18, 2026-07-16, 2026-08-20, 2026-09-17, 2026-10-22.</p>

<h2>策略定義與假設</h2>
<ul>
<li><b>基準長期持有：</b>持有連續 TX 契約；每日損益＝持有契約收盤對收盤的點數變化。不計每日交易成本；轉倉成本忽略（已明說）。</li>
<li><b>缺口順勢（研究用）：</b>用 ADR＋夜盤 OLS 模型預測加權缺口，模型只用 <b>2021–2023 年</b>配適（截距 0.0202，ADR 0.0411，夜盤 0.4477——對 2024–2026 年是樣本外，沒有偷看未來）。預估缺口 &gt; 0 就在日盤開盤做多、收盤出場；&lt; 0 就開盤放空、收盤回補；剛好等於 0 就空手。每趟成本 1 點。</li>
<li><b>缺口逆勢（研究用）：</b>與缺口順勢反向，持有區間與成本相同。</li>
<li><b>Sharpe：</b>每日報酬＝每日損益（NT$）／NT$200,000 名目本金；年化 × √252。分年度 Sharpe 只用該年度的日報酬。</li>
<li><b>勝率：</b>獲利天數／交易天數（損益非零的天數）。<b>獲利因子：</b>總獲利／|總虧損|，有成本的策略為扣成本後。</li>
<li><b>限制：</b>只有日資料（沒有盤中成交、沒有買賣價差、沒有超過假設 1 點的滑價）；沒有模擬追繳保證金、沒有假設成本以外的稅費；沒有超過名目本金的槓桿；過去績效不代表未來。這是研究儀表板，不是投資建議。</li>
</ul>
<p class="small">引擎：<code>extract_tx.py</code>（期交所檔案抽取，本地）·
<code>rollover.py</code>（連續合約）· <code>backtest.py</code>（策略＋指標）·
<code>build_dashboard_zh.py</code>（產生本頁）。資料檔：<code>data/tx_daily.csv</code>、
<code>data/continuous.csv</code>、<code>data/equity_curves.csv</code>、<code>data/backtest_results.json</code>。</p>
</body></html>'''

out = sys.argv[1] if len(sys.argv) > 1 else os.path.normpath(os.path.join(W, '..', '..', 'docs', 'tx-backtest-dashboard.html'))
open(out, 'w').write(html)
print(f'wrote {out} ({len(html)} bytes)')
