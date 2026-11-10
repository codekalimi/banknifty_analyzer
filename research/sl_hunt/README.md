# Stop-loss hunting views

Tests the user's seven stop-loss hunting views (written as rules H1-H5) on 5-minute Bank Nifty data since 2015.

```
uv run python research/sl_hunt/evaluate.py
```

Writes `out/results.json` and `out/shakeout_trades.csv`. Write-up: `docs/results/2026-11-10_sl_hunt.md`.
