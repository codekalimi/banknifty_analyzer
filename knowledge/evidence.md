# What the 11-year backtest says (rules v1, Feb 2015 – Nov 2026)

Use this to weigh the rules. Each is tested on its own as a next-day signal. In-sample is 2015–2022; out-of-sample is 2023–2026.

**Confirmed in both periods**
- **R14, the operator side** (the direction of the latest 250+ point move): the next day drifts his way. That's +0.12–0.15% vs +0.04% normally (p = 0.001 in-sample, 0.008 out-of-sample).
  - It's small, about 60–80 pts at 55,000. Treat it as the default bias, not a trade by itself.

**Promising, small samples**
- **R15, a sideways day closing high in its range** (sell plan): the next day broke below that day's low about 50% of the time, vs about 30% for comparable days. That's 64 days in total.

**Possibly reversed**
- **R21 bearish**: after a non-stop fall closing at the low, the next day tended to **rise after the open** (p ≈ 0.06 in both periods). Don't chase the sell into the next morning.

**Not predictive on their own**
- R18 (close near the extreme), R11 (SL hunt), R22, R38, R20, R5, R13 and R47 add little to next-day direction alone.
- R18's "the next day goes past today's high" happens about 84% of the time, but that's mechanical: any day that closes near its high does it about 84% of the time.

**Plan-level backtest (mechanical rules-only plan v1)**
- The result: about break-even after slippage, and no better than "always buy" or "follow yesterday".
- **Gap up, then buy only if price returns to yesterday's close:** lost in both periods (−0.10 / −0.12 R). When a gap up fills all the way back, it usually keeps falling (R35). Avoid buying a fully filled gap.
- **Gap against the bias, then trade the 30-minute range reclaim toward the gap fill:** the best scenario. 55–59% wins, slightly positive, not yet proven.
- **Flat open, buying the nearest support below the close:** break-even. Choose the level by its meaning (operator level, breakout box, round number with stops below it), not just the nearest one.
