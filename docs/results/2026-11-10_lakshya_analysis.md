# Trader Lakshya's daily analysis vs the market, 10 Nov 2026

**Command:** `uv run python research/lakshya/evaluate.py`. Numbers come from `research/lakshya/out/results.json`.

**Question:** how often did his pre-market analysis point the right way for the day? Do his support and resistance levels matter? Does his analysis follow his own lessons?

**Data:**
- 199 analysis posts, 20 Oct 2025 to 9 Nov 2026, one per trading day.
- All 199 days are full sessions in our 5-minute data.
- 9 posts went out after 09:15, when the opening was already known.
- Trade calls, P&L posts and announcements are not used.

## How each post was scored

1. **His plan for the day.** Each post gives a plan per opening type: gap up, flat open, gap down, and sometimes a big gap. I labelled every post by hand.
   - A keyword check agreed with my labels on 382 of 385 scenario plans. The 3 disagreements were checked by hand.
2. **The plan that applies.** The day's actual opening decides which plan counts.
   - Flat means the open is within 0.15% of the previous close (about ±85 pts).
   - A big gap is 0.75% or more.
3. **Right or wrong.** A buy call is right if the day closed above its open. A sell call is right if it closed below.
   - I also checked from 09:45, after the first 30 minutes, when his setups usually start.
   - And which way price moved 0.4% (about 230 pts) first.
4. **Comparisons.** Simple rules were scored on the same days: always buy, follow yesterday, follow the gap, fade the gap, and the app's rules engine (rules_v1, built from his lessons).

The day's plan: 110 buy, 74 sell, 7 stay away, 8 not covered by the post.

## Results: direction

| Measure | His analysis | Notes |
|---|---|---|
| **Open → close went his way** | **52.2%** (96 / 184) | 95% range 45–59% |
| Clear days only (move ≥ 0.15%) | 51.6% (79 / 153) | |
| From 09:45 to close | 50.0% (92 / 184) | |
| First 0.4% move went his way | 50.3% (81 / 161) | |
| Points in his direction, open → close | +37 average, +30 median | Day-to-day spread ±413 pts |
| **Shuffle test** (his same calls on random days) | p = 0.24 | 1 in 4 random orderings did as well |

**The same 184 days, other approaches:**

| Approach | Right |
|---|---|
| His analysis | **52.2%** |
| Random calls with his buy/sell mix | 49.1% |
| Follow the gap | 50.0% |
| Always buy | 45.7% |
| The app's rules engine (rules_v1) | 44.6% |
| Follow yesterday's direction | 42.4% |

Changing the definitions doesn't change the picture: flat 0.10–0.25% and big gap 0.5–1.0% give 50.8–51.4%.

**Over the whole year, the direction is close to a coin flip.** He beats the simple rules on these days, which were unusual: the market fell from the open on 54% of them. But he isn't far enough above 50% to rule out luck.

### Where it worked and where it didn't

| Split | Right | Days |
|---|---|---|
| Oct–Dec 2025 | 42.5% | 40 |
| Jan–Mar 2026 | 28.6% | 21 |
| **May–Nov 2026** | **59.3%** (95% range 50.5–67.6%) | 123 |
| Buy calls | 48.2% | 110 |
| Sell calls | 58.1% | 74 |
| Gap-down opening | **61.7%** | 60 |
| Flat opening | 48.5% | 66 |
| Gap-up opening | 46.6% | 58 |
| Gap up + buy (chase the gap) | 44.9% | 49 |
| Call against yesterday's direction ("trap the late side") | **61.2%** | 80 |
| Call with yesterday's direction ("go with the market") | 45.2% | 104 |
| Call against the gap | 63.0% | 27 |
| Call with the gap | 51.6% | 91 |

- **Bad start, better since May.**
  - Oct 2025 to Mar 2026 was weak: 23 of 61 right.
  - The channel itself said this on 8 Jan 2026 ("repeated losses", a break), then posted only now and then until May.
  - Since restarting on 4 May 2026 he is at 59%, just above chance. This is one stretch picked after the fact, so it needs more months before trusting it.
- **His contrarian calls beat his trend calls.**
  - The "trap" calls (against yesterday's move or against the gap) were right 61–63% of the time.
  - His "go with the market" calls were right 45%.
  - Buying into a gap up was his weakest setup, at 45%.
- **Staying away cost him big days.** On the 7 "no plan" days the market moved 1.1% on average from the open, twice the 0.56% of the days he made a call. These were mostly big-gap days (3 Feb, 4 Mar, 30 Mar, 12 Jun).

## Results: support and resistance levels

There were 771 levels within 5% of the previous close. Each was compared with an arbitrary level at the same distance, tested on other days (200 shuffles).

| | His levels | Same distance, random days |
|---|---|---|
| Price reached the level (±0.1%) | 41.5% | 38.8% |
| Closed back on the right side after touching | 58.4% | 57.6% |
| Moved 0.25% away after touching | 77.8% | 84.1% |

**His levels behave like any level at that distance.**
- Price reaches them about as often as arbitrary levels.
- After touching them, price holds or turns about as often too.
- The levels show where the range might be. They don't show where price will turn.

## Does the analysis follow his lessons?

The lessons are R1–R52 in `knowledge/core_rules.md`. These are keyword counts over the 199 posts.

| Idea from the lessons | Posts using it |
|---|---|
| R49 a plan for gap up, flat and gap down | **88%** |
| R2 reasons about where buyers and sellers are | **94%** |
| R1/R4 stop-loss hunting and traps | **51%** |
| R1/R4 names the side to target ("target the buyers") | 32% |
| R9 round numbers, psychological levels | 24% |
| R6 who is sitting in profit (so not a target) | 19% |
| Retail emotion (fear, confidence) | 18% |
| R27/R31 holidays, weekends, news | 10% |
| R52 confirm with Nifty or Sensex | 5% |
| R28 expiry | 4% |
| R14–R27 **operator** | **1 post** |
| R33–R35 gap fill | 0 |
| Indicators (RSI, MACD, averages) | 0 |

**Matches his teaching:**
- Three opening plans (R49) in nearly every post.
- Thinking in buyers vs sellers (R2) and stop-loss hunting and traps (R1, R4).
- "Don't target the side that's in profit" (R6).
- Round numbers (R9).
- No indicators.

His best results also fit the core lesson. The calls built on "this side is trapped, hunt its stop losses" (against yesterday or against the gap) worked best.

**Missing from the daily posts:**
- The **operator** (R14–R27), which is half of the lessons. It shows up in only one post. In our own backtest, the operator's distance move (R14) was the only rule that held up out-of-sample (`docs/results/2026-11-07_rules_v001.md`).
- Gap fills (R33–R35).
- Expiry-day rules (R28).
- Checking Nifty or Sensex (R52).

**Different from the lessons:**
- Flat open:
  - R37 says a flat open usually means a sideways day.
  - He gave a buy or sell plan for the flat open in most posts (stay away in only 13).
  - Those flat-open calls were right 48.5% of the time.
- Gap down in a rising market:
  - R11/R12 say the gap takes out the buyers' stops, then price goes back up. The app's engine buys the reclaim.
  - He usually said "flat to gap-down: sell to target the buyers".
  - Both worked on gap-down days in this year (his sells 60%, his buys 67%), so the data doesn't settle it.

**Against the app's rules engine** (the lessons turned into fixed rules):
- His side matched the engine's on only 50% of days.
- On days they disagreed, he was right 57.6% and the engine wasn't. On days they agreed, they were right 46.7%.
- So his daily calls are his own reading, not a mechanical use of the lessons, and over this year his reading did better than the engine.

## Bottom line

1. **Overall success rate: 52%** for direction from the open. That isn't reliably better than chance (p = 0.24), though better than always buying (46%) or the app's engine (45%) on the same days.
2. **Since May 2026: 59%** over 123 days. That's encouraging, but it's one period picked after the fact.
3. **His edge, if any, is in the trap calls**: going against yesterday's move or the gap (61–63%). It isn't in "go with the market" calls (45%) or in buying gap ups (45%).
4. **His support and resistance levels are no better than arbitrary levels** at the same distance.
5. **The style matches the lessons** (three-opening plans, buyers vs sellers, stop-loss hunting). But the operator, gap and expiry parts of the lessons are almost absent from the daily posts.

**Limits:**
- One person labelled the posts.
- "Look for buy setups" is a lean, not a trade, so open→close is a stand-in.
- 184 days is too few to separate a 55% edge from luck.
