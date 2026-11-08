# Open interest study: BankNifty, end of day

Data: NSE F&O bhavcopy, 144 sessions from 2016-01-01 to 2016-08-01; next-session moves from Kite 5-minute candles. Numbers are shown as value ± about two standard errors: when two ranges overlap a lot, the difference is probably noise.

## A. Walls: does the strike with the most OI stop the next day's move?

Every strike within 3% of the close, next session. **Bounce rate** = of the times price reached the strike and then moved 0.25% either way, how often it came back (bounce) before going through (break). The wall is compared with other strikes **at the same distance**, so OI has to beat a plain level. Above = call OI (resistance), below = put OI (support).

| Side | Distance | Wall: bounce rate (n) | Rank 2-3 | Others | Wall reached | Others reached |
|---|---|---|---|---|---|---|
| above | 0-1% | 50.0% ± 37.8 (8) | 38.1% ± 21.7 (21) | 44.0% ± 14.2 (50) | 44.4% ± 24.1 | 48.1% ± 9.7 |
| above | 1-2% | - (1) | 21.4% ± 22.8 (14) | 21.7% ± 17.6 (23) | 13.6% ± 15.0 | 18.6% ± 6.9 |
| above | 2-3% | - (1) | 33.3% ± 66.7 (3) | 30.0% ± 30.6 (10) | 3.3% ± 6.7 | 7.5% ± 4.2 |
| below | 0-1% | 20.0% ± 26.7 (10) | 58.6% ± 18.6 (29) | 47.4% ± 13.3 (57) | 66.7% ± 25.2 | 50.4% ± 9.2 |
| below | 1-2% | 0.0% ± 0.0 (4) | 33.3% ± 25.2 (15) | 41.7% ± 20.6 (24) | 28.6% ± 25.1 | 18.8% ± 6.9 |
| below | 2-3% | 50.0% ± 57.7 (4) | 0.0% ± 0.0 (2) | 71.4% ± 36.9 (7) | 11.1% ± 10.6 | 4.4% ± 3.3 |

Round numbers vs OI (bounce rate, all distances up to 2%, both sides):

| Strike | Wall | Not wall |
|---|---|---|
| multiple of 1000 | 28.6% ± 25.1 (14) | 58.3% ± 29.7 (12) |
| multiple of 500 | 50.0% ± 44.7 (6) | 44.4% ± 24.1 (18) |
| multiple of other | 0.0% ± 0.0 (3) | 40.4% ± 6.9 (203) |

By era (bounce rate within 2%, wall vs others):

| Era | Wall | Others |
|---|---|---|
| 2016-2019 | 30.4% ± 19.6 (23) | 41.6% ± 8.0 (154) |

## B. Futures build-up: does it say anything about the next day?

Build-up from the index change and the change in futures OI (all months). Neutral = price under 0.5% or OI under 2%. Next-day return is close to close; range is vs the 20-day normal.

| Build-up today | Days | Next day up | Next-day return % | Next-day range (x normal) |
|---|---|---|---|---|
| long_build | 28 | 57.1% ± 19.0 | 0.410 ± 0.617 | 1.151 ± 0.204 |
| short_cover | 10 | 70.0% ± 30.6 | 0.201 ± 1.052 | 1.426 ± 0.563 |
| short_build | 20 | 30.0% ± 21.0 | -0.860 ± 0.569 | 1.265 ± 0.219 |
| long_unwind | 12 | 83.3% ± 22.5 | 0.588 ± 0.670 | 1.061 ± 0.188 |
| neutral | 74 | 56.8% ± 11.6 | 0.100 ± 0.269 | 1.085 ± 0.106 |
| all days | 144 | 56.2% ± 8.3 | 0.075 ± 0.227 | 1.145 ± 0.085 |

Same, split by era (next day up):

| Build-up | 2016-2019 |
|---|---|
| long_build | 57.1% ± 19.0 |
| short_cover | 70.0% ± 30.6 |
| short_build | 30.0% ± 21.0 |
| long_unwind | 83.3% ± 22.5 |

## C. PCR: does the put-call ratio lean the next day?

PCR of the nearest expiry, compared with its own last 60 days (z-score), in five equal groups.

| PCR vs normal | Days | Next day up | Next-day return % |
|---|---|---|---|
| 1 lowest | 17 | 76.5% ± 21.2 | 0.639 ± 0.546 |
| 2 | 17 | 64.7% ± 23.9 | -0.131 ± 0.609 |
| 3 | 16 | 68.8% ± 23.9 | 0.242 ± 0.368 |
| 4 | 17 | 52.9% ± 25.0 | 0.132 ± 0.588 |
| 5 highest | 17 | 47.1% ± 25.0 | 0.034 ± 0.365 |

## D. Max pain: does price move toward it during the next session?

Toward = from the next day's open to its close, price moved in the direction of max pain (a coin flip would be 50%).

| Next session | Days | Moved toward max pain | Of which max pain was 0.5%+ away |
|---|---|---|---|
| expiry day | 14 | 28.6% ± 25.1 | 25.0% ± 32.7 (8) |
| other days | 130 | 47.7% ± 8.8 | 45.8% ± 9.7 (107) |
