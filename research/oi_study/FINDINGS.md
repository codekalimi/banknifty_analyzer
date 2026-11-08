# Open interest study: BankNifty, end of day

Data: NSE F&O bhavcopy, 2677 sessions from 2016-01-01 to 2026-11-06; next-session moves from Kite 5-minute candles. Numbers are shown as value ± about two standard errors: when two ranges overlap a lot, the difference is probably noise.

## Verdict (run of 8 Nov 2026, data to 6 Nov 2026)

1. **Walls are not better support or resistance.** When price reached the strike with the most call OI (or put OI), it bounced 42% of the time, against 48-49% for ordinary strikes at the same distance. If anything walls break a little more often, and round numbers do no better. Reading: a wall is a pool of positions, and once price gets there the writers' exits add fuel (the stop-pool idea), so do not treat a wall as a place where price must turn.
2. **Futures build-up adds nothing beyond the price move.** Next-day direction is a coin flip for all four build-ups. Down days (short build-up, long unwinding) are followed by bigger days, but that is the down move itself, not the OI: short build-up and long unwinding give the same next day.
3. **PCR is the one lead.** When PCR is well above its own 60-day normal *on an up day*, the next day was up about 60% of the time (other up days: 52%), average +0.25% (others: about 0). It held in each era, including 2024-26, but it is a lean, not a signal: 4 days in 10 still went the other way.
4. **Max pain does not pull the price**, on expiry day or any other day (53-54%, a coin flip).

So: show OI as context (who is positioned where), use high PCR on an up day as a small lean for the next day, and do not base entries on walls or max pain.

## A. Walls: does the strike with the most OI stop the next day's move?

Every strike within 3% of the close, next session. **Bounce rate** = of the times price reached the strike and then moved 0.25% either way, how often it came back (bounce) before going through (break). The wall is compared with other strikes **at the same distance**, so OI has to beat a plain level. Above = call OI (resistance), below = put OI (support).

| Side | Distance | Wall: bounce rate (n) | Rank 2-3 | Others | Wall reached | Others reached |
|---|---|---|---|---|---|---|
| above | 0-1% | 42.2% ± 6.8 (211) | 40.7% ± 4.9 (396) | 48.8% ± 2.0 (2408) | 37.2% ± 3.9 | 44.7% ± 1.3 |
| above | 1-2% | 35.5% ± 12.3 (62) | 37.7% ± 8.0 (146) | 39.4% ± 3.4 (837) | 10.6% ± 2.4 | 12.5% ± 0.8 |
| above | 2-3% | 26.3% ± 20.8 (19) | 27.8% ± 15.1 (36) | 38.9% ± 6.3 (244) | 4.7% ± 1.9 | 3.4% ± 0.4 |
| below | 0-1% | 42.0% ± 6.5 (231) | 39.3% ± 4.8 (420) | 48.2% ± 2.0 (2575) | 36.4% ± 3.7 | 42.8% ± 1.2 |
| below | 1-2% | 34.5% ± 10.4 (84) | 29.2% ± 8.3 (120) | 43.9% ± 3.5 (820) | 12.3% ± 2.5 | 11.6% ± 0.7 |
| below | 2-3% | 40.0% ± 18.2 (30) | 40.0% ± 15.7 (40) | 43.5% ± 6.1 (269) | 6.7% ± 2.3 | 3.4% ± 0.4 |

Round numbers vs OI (bounce rate, all distances up to 2%, both sides):

| Strike | Wall | Not wall |
|---|---|---|
| multiple of 1000 | 41.9% ± 5.0 (396) | 40.0% ± 4.7 (435) |
| multiple of 500 | 37.3% ± 7.7 (158) | 43.6% ± 3.9 (651) |
| multiple of other | 35.3% ± 16.6 (34) | 46.2% ± 1.2 (6636) |

By era (bounce rate within 2%, wall vs others):

| Era | Wall | Others |
|---|---|---|
| 2016-2019 | 37.6% ± 7.4 (173) | 46.2% ± 2.7 (1352) |
| 2020-2023 | 43.4% ± 6.0 (274) | 44.5% ± 1.9 (2694) |
| 2024-2026 | 37.6% ± 8.2 (141) | 49.4% ± 2.0 (2594) |

## B. Futures build-up: does it say anything about the next day?

Build-up from the index change and the change in futures OI (all months). Neutral = price under 0.5% or OI under 2%. Next-day return is close to close; range is vs the 20-day normal.

| Build-up today | Days | Next day up | Next-day return % | Next-day range (x normal) |
|---|---|---|---|---|
| long_build | 372 | 56.7% ± 5.1 | 0.100 ± 0.164 | 1.125 ± 0.071 |
| short_cover | 246 | 59.3% ± 6.3 | 0.178 ± 0.194 | 1.118 ± 0.088 |
| short_build | 372 | 51.1% ± 5.2 | -0.053 ± 0.164 | 1.291 ± 0.072 |
| long_unwind | 181 | 55.2% ± 7.4 | 0.160 ± 0.203 | 1.246 ± 0.127 |
| neutral | 1506 | 52.9% ± 2.6 | 0.039 ± 0.060 | 1.090 ± 0.027 |
| all days | 2677 | 53.9% ± 1.9 | 0.056 ± 0.052 | 1.136 ± 0.024 |

Same, split by era (next day up):

| Build-up | 2016-2019 | 2020-2023 | 2024-2026 |
|---|---|---|---|
| long_build | 55.9% ± 7.4 | 56.9% ± 8.3 | 59.2% ± 14.2 |
| short_cover | 58.7% ± 12.5 | 62.3% ± 9.1 | 55.1% ± 12.1 |
| short_build | 47.0% ± 9.3 | 52.3% ± 8.2 | 53.8% ± 9.7 |
| long_unwind | 56.0% ± 10.5 | 54.4% ± 12.2 | 54.5% ± 21.7 |

## C. PCR: does the put-call ratio lean the next day?

PCR of the nearest expiry, compared with its own last 60 days (z-score), in five equal groups.

| PCR vs normal | Days | Next day up | Next-day return % |
|---|---|---|---|
| 1 lowest | 524 | 54.6% ± 4.4 | 0.042 ± 0.112 |
| 2 | 523 | 52.4% ± 4.4 | 0.025 ± 0.155 |
| 3 | 523 | 52.4% ± 4.4 | -0.050 ± 0.106 |
| 4 | 523 | 52.0% ± 4.4 | 0.052 ± 0.098 |
| 5 highest | 524 | 58.8% ± 4.3 | 0.223 ± 0.098 |

Check: is it just 'up days follow up days'? High PCR = top group (z ≥ 0.89). Split by today's move and by era:

| Today | Era | High PCR: next day up | return % | Other PCR: next day up | return % |
|---|---|---|---|---|---|
| up 0.5%+ | all | 60.7% ± 5.2 (351) | 0.255 ± 0.127 | 52.2% ± 4.7 (462) | -0.006 ± 0.157 |
| up 0.5%+ | 2016-2019 | 57.9% ± 8.8 (126) | 0.139 ± 0.174 | 50.9% ± 7.9 (161) | 0.003 ± 0.150 |
| up 0.5%+ | 2020-2023 | 63.3% ± 7.7 (158) | 0.358 ± 0.230 | 52.7% ± 7.4 (184) | 0.015 ± 0.346 |
| up 0.5%+ | 2024-2026 | 59.7% ± 12.1 (67) | 0.231 ± 0.197 | 53.0% ± 9.3 (117) | -0.052 ± 0.224 |
| flat | all | 55.9% ± 7.9 (161) | 0.169 ± 0.142 | 53.5% ± 3.2 (951) | 0.030 ± 0.070 |
| flat | 2016-2019 | 60.3% ± 12.4 (63) | 0.164 ± 0.189 | 56.5% ± 5.5 (331) | 0.125 ± 0.110 |
| flat | 2020-2023 | 61.5% ± 19.5 (26) | 0.445 ± 0.600 | 50.3% ± 5.4 (342) | -0.034 ± 0.134 |
| flat | 2024-2026 | 50.0% ± 11.9 (72) | 0.074 ± 0.164 | 54.0% ± 6.0 (278) | -0.005 ± 0.116 |

## D. Max pain: does price move toward it during the next session?

Toward = from the next day's open to its close, price moved in the direction of max pain (a coin flip would be 50%).

| Next session | Days | Moved toward max pain | Of which max pain was 0.5%+ away |
|---|---|---|---|
| expiry day | 470 | 53.8% ± 4.6 | 52.5% ± 6.8 (219) |
| other days | 2207 | 52.4% ± 2.1 | 54.6% ± 2.8 (1237) |
