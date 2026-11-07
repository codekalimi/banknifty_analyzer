# Own findings: what 12 years of BankNifty data says

These are independent studies of BankNifty price behaviour, measured from our own 5-minute data (2015–2026). They don't use the Trader Lakshya lessons; the book's last chapter only compares results with them at the end.

- `studies.py` runs every study and writes `out/results.json` and `out/charts/`.
- `build_book.py` builds `BANKNIFTY_OWN_FINDINGS.pdf` from those results. Every number in the book comes from `results.json`.

To re-run (about 30 seconds):

```
uv run --group research python research/own_findings/studies.py
uv run --group research python research/own_findings/build_book.py
```

**How the findings were tested:**
- Each finding is measured on 2015–2022 and then checked on 2023–2026.
- Results are compared with a baseline: arbitrary levels, all days, or a random market moving at the same speed.
- Conditions use only information available at the time, with no hindsight.
- The strongest patterns were also run as trades, with stops and costs.
