# Trader Lakshya's daily analysis vs the market

This checks the 199 pre-market "Analysis of the Bank Nifty Chart" posts from his Telegram channel (20 Oct 2025 to 9 Nov 2026) against our 5-minute candles.

Only the analysis posts are used. Trade calls ("Trade Done", "Target Done", "SL Hit"), P&L posts, greetings and announcements are left out.

- `labels.csv` has one row per post, labelled by hand from the export:
  - the plan for each opening (gap up, flat, gap down, and a big gap when he gave a separate plan);
  - his resistance and support numbers.
  - B means look for buy setups, S sell setups, `-` no plan or stay away, and `.` not mentioned.
- `evaluate.py` scores every post and writes `out/results.json`, `out/days.csv` (one row per day) and `out/called.csv`.

To re-run (about 15 seconds):

```
uv run python research/lakshya/evaluate.py
```

The keyword counts in the "style" section need the export at `data/trader_lakshya_telegram_msg/messages.html`. That folder is not in git. Everything else runs from `labels.csv` and the candles.

The full write-up is in `docs/results/2026-11-10_lakshya_analysis.md`.
