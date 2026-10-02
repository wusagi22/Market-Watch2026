# 價格行為回測失敗

```
Traceback (most recent call last):
  File "/home/runner/work/Market-Watch2026/Market-Watch2026/etf-monitor/backtest/price_action_bt.py", line 213, in main
    rep = run()
          ^^^^^
  File "/home/runner/work/Market-Watch2026/Market-Watch2026/etf-monitor/backtest/price_action_bt.py", line 142, in run
    ev = pa.evaluate(res, cost_pct=cost, return_trades=True)
         ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/runner/work/Market-Watch2026/Market-Watch2026/etf-monitor/price_action.py", line 347, in evaluate
    r -= cost_pct / 100 * e / risk
         ~~~~~~~~~~~~~~~~~~~^~~~~~
ZeroDivisionError: float division by zero
```
