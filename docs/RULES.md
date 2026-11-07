# Core Rules → fact engine

Rule numbers are the ones in **BankNifty Core Rules.pdf**. Parameters live in `rules/rules_v001.yaml`.

**How point values work.** They're set at BankNifty 50,000 and scale with price. For example, "250 pts" means 295 at 59,000 and 90 at 18,000 (2015).

**Status key:**
- **Measured:** the code decides it from candles and the calendar.
- **Context:** the code supplies numbers, and the AI judges.
- **Judgement:** the AI only, guided by the lessons.
- **Not available:** the data isn't there yet.

## Measured by the engine

| Rule | Lesson | How it's measured (v1) |
|---|---|---|
| R5 | The final move often comes as a big gap | Today's open vs yesterday's close ≥ 300 pts |
| R8 | In a very fast move, nobody could enter | An intraday swing leg of ≥ 250 pts that averages ≥ 25 pts per 5-min bar. Reports the trapped side. |
| R11 | One quick break, then back, is just an SL hunt | Price held beyond a key level for ≥ 30 min, then broke it by 40–150 pts and closed back across it within 45 min. Key levels are the previous 3 days' high/low/close, breakout/breakdown box edges and round 500s. Hunts within ~60 pts count as one defended zone. |
| R13 | 4–5 days of falling | Count of consecutive lower closes (≥ 4). Also checks for a breakdown close (below the prior 5-day low). |
| R14 | No distance = no operator | The latest move of ≥ 250 pts on the 5-min chart that touches today. In practice it fires on almost every non-sideways day, because the median daily range is about 615 pts, so its value is the **level**. Swings are measured with the same 250-pt threshold, so small dips don't split a move. Its start is the **operator level**, and its direction is his side. |
| R15 | A sideways day closing inside its range has no operator | Range ≤ 75% of the 20-day median and no 250-pt leg inside the day. Closing in the lower 40% → buy plan (target sellers); upper 40% → sell plan (target buyers). |
| R18 | Close near the high/low with no pullback = he hasn't booked | Close in the top or bottom 15% of the day's range |
| R20 | Stops and holds near the broken level = he probably exited | Closed beyond yesterday's high/low, ran less than 250 pts, and closed within 100 pts of the broken level |
| R21 | Keeps going, no pause, no retracement = he's still in | The last operator leg is still running, is ≥ 250 pts, and had pullbacks of ≤ 30%. The rising mirror case is included. |
| R22 | A bounce into resistance that doesn't cross it | The day's high came within 40 pts of a key level and the close was ≥ 100 pts away. The support mirror case is included. |
| R24 | A rally that closes right on support = warning | Rallied ≥ 250 pts above a support level, then closed within 40 pts of it **without** breaking it by more than 10 pts (no SL hunt below) |
| R27 | He often builds on Friday or before a holiday | The next trading day is more than 1 calendar day away (verified calendar) |
| R28 | Read expiry-day charts separately | Today is expiry, or tomorrow is (verified expiry calendar) |
| R33–R35 | Open gaps; gap above = buyers' target, below = sellers' target; fills only after the crowd is removed | Unfilled daily gaps (high-to-low), with how much is left, within 12% of price |
| R37 | A flat opening usually means a sideways day | \|open − previous close\| ≤ 60 pts |
| R38 | If everyone can see a pattern, be careful | Today's high (or low) within 50 pts of the last daily swing high (or low) in the last 10 days, with no close beyond it |
| R45 | Fibonacci 0.618 only on trend days | On trend days: the 0.618 retracement from the breakout box (or the day's low/high) to the extreme |
| R47 | Indicators work on one-sided trend days | Range ≥ the median, and the close in the top or bottom 20% |
| R52 | Confirm with a second index | Nifty: same direction, and a close position within 25% of BankNifty's |

## Context for the AI (numbers given, AI judges)
- **R1–R4, R6, R9, R10:** whose SL is where, and the crowd's obvious target. The engine supplies key levels, hunts, legs and gaps.
- **R12, R19, R23, R25, R26:** trend holders, exits after breakouts, operator building the other side. The engine supplies legs, R14, R18, R20, R21 and R24.
- **R16, R17:** the operator doesn't enter a running market, but buys a very fast fall. The engine supplies R8 and the leg speeds.
- **R31:** news days. Needs `calendar/events.yaml` (RBI, budget, bank results), which isn't built yet.
- **R36:** the first candle after a gap. Needs the next day's first candle; that's the opening update at 9:20 (Phase 5).
- **R40–R44:** traps. The engine supplies boxes, breakouts, R8 and R38.
- **R48–R51:** planning and execution. They shape the AI's plan format.

## Judgement only
- **R7, R29, R30, R32, R39.** R29–R30 need option-chain data, which is live-only on Kite.

## Not available yet
- **R46 (highest-volume price):** Kite's index candles have no volume. This needs BankNifty futures volume, which is a later data addition.

## Firing rates over 2,896 days (2015–2026), rules v1
| Fires on | Rules |
|---|---|
| ~5–30% of days | R13 5%, R15 5%, R18 30%, R20 17%, R21 27%, R37 22%, R38 21%, R47 29% |
| By construction | R27 24% (Fri/holiday), R28 33% (expiry or the day before; weeklies existed 2016–2024), R33 85% (some gap is usually open) |
| **Too often, to calibrate in Phase 3** | R8 68%, R11 89%, R22 58% |
| **Too rare, to review in Phase 3** | R24 0.1% (3 days) |

Thresholds will **not** be hand-tuned to hit firing counts. Phase 3 measures what each rule predicts for the next day. Changes are made from that and confirmed on years not used for tuning.
