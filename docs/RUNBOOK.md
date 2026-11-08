# Runbook

All commands are run from the project folder: `cd ~/Downloads/BankNifty/banknifty_analyzer`

## Web UI, React (new)

```bash
uv run bna web            # builds the page if its source changed, opens http://127.0.0.1:8502
uv run bna web --rebuild  # force a rebuild of the page
```

Same tabs as the Streamlit page, in a Kalimi Quant Labs terminal layout (navy and gold, like kalimigroup.com):
a navy side rail on the left (sections, Kite login, data dates, AI spend, light/dark switch at the bottom), a quote
bar on top (Bank Nifty close, VIX, expected range, IST clock), then the plan day and the daily buttons
(1 Log in to Kite, 2 Update data). The live OI view refreshes itself every 5 minutes in market hours (tick "Auto"),
and the address keeps the day and tab
(`?day=2026-11-06&tab=oi`). Keep the terminal window open while you use it; Ctrl+C stops it.
Needs Node.js once (for the build). Code: `src/bna/api/` (Python API) and `web/` (React).
For page development: `uv run bna web --dev` in one terminal, `cd web && npm run dev` in another.

## Web UI, Streamlit (older)
```bash
uv run bna ui            # opens http://127.0.0.1:8501 in your browser; keep the terminal open
```
- Sidebar: Kite login status, data date, AI spend, and the daily buttons (1 Log in to Kite, 2 Update data).
- Tabs:
  - **Claude plan:** the data-study notes and the paid "Make the Claude plan" button (it asks you to confirm first).
  - **Plan vs market:** for the day picked in the sidebar, what the next session did and how the Claude and rules plans played out (entry, exit, points, R), with a chart.
  - **Track record:** running score (trades, win rate, total points, bias right), cumulative points, and every reviewed day.
  - **Chart**, **Rules plan (free)**, **Book & help**.
- Open a past day directly: `http://127.0.0.1:8501/?day=2026-11-05`.
- It runs only on this Mac (127.0.0.1); nobody else can open it. Stop it with Ctrl+C in the terminal.
- The buttons run the same `bna` commands as the terminal, so both always agree.

## Plan vs market (terminal)
```bash
uv run bna review              # every reviewed day (Claude plans + rules plan, last 60 days)
uv run bna review 2026-11-06   # just the plan made at that close
```
Plans are played on the next session's 5-minute bars with the backtest simulator (conservative fills, costs).

## Open interest (NSE's free end-of-day file)

```bash
uv run bna oi update                     # days not stored yet (the UI's "Update data" does this too)
uv run bna oi update --from 2016-01-01   # one-time history (about an hour; BANKNIFTY rows only)
uv run bna oi show                       # last day: build-up, call/put walls, OI added, PCR, max pain
uv run bna oi show 2026-11-06
uv run python research/oi_study/study.py # does any of it predict the next day? -> research/oi_study/FINDINGS.md
```

The file is published in the evening (usually by 18:00-19:00). Days stored under `data/oi/BANKNIFTY/`.

### Live intraday OI (Kite, needs today's login)

```bash
uv run bna oi live                       # today so far: futures build-up per 15-min block, banks, saves the day
uv run bna oi live --window 30           # 30-minute blocks
uv run bna oi live 2026-11-06            # an earlier session (only while its contracts still trade)
```

In the UI: Open interest tab, "Live today (Kite)", button "Refresh from Kite" (about 20 s, 56 requests).
Each fetch saves `data/oi_live/<day>.parquet`: Kite keeps no intraday OI for expired contracts, so these
files are our only intraday OI history. Live-feed OI can differ from the official end-of-day figure
(6 Nov 2026: live +1.7%, official -4.6%); read the blocks as the flow within the day.

## Health check
```bash
uv run bna doctor        # OK / WARN / FAIL for every part; exit code 1 if anything failed
uv run bna config show   # effective settings (no secrets)
```

## Secrets (API keys)
Stored in the macOS Keychain on the Mac and in root-only files on the server. They're never written to the project folder, git or logs.
```bash
uv run bna secrets list                    # which are set (values hidden)
uv run bna secrets set kite_api_key        # you type it, hidden, twice
uv run bna secrets set kite_api_secret
uv run bna secrets delete <name>
```
| Name | Needed from |
|---|---|
| kite_api_key, kite_api_secret | Phase 1 (data) |
| anthropic_api_key | Phase 4 (AI analyst) |
| telegram_bot_token, telegram_chat_id | Phase 5 (reports) |

## Changing settings
Edit `config/settings.toml`, or override one value with an environment variable:
`BNA_BUDGET__MONTHLY_USD=80 uv run bna doctor`

## Code quality (also runs in CI)
```bash
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run pytest
uv run pre-commit install     # once: run the checks before every commit
```

## Logs
`data/logs/bna.jsonl`: one JSON record per line, rotated at 10 MB. Secret values are replaced with `***`.

## Daily Kite login and data
```bash
uv run bna auth login        # opens the Kite login page; valid until 06:00 IST next morning
uv run bna auth status
uv run bna data update       # downloads anything new (first run: full history from 2015)
uv run bna data quality      # exit code 1 if errors/warnings in the last 30 days
uv run bna data status       # rows and date range per series
uv run bna data show BANKNIFTY 5minute --last 12
```
- **Logging in before 06:00 is pointless:** that login expires at 06:00, and on 7 Nov 2026 Kite also reset it at about 05:06. Log in after 06:00.
- If Kite refuses every call, the downloader stops, keeps what it already has, and tells you to log in again. Re-running continues where it stopped.

## Known data issues (Kite's own data, kept as downloaded)
| Series | Days | What | Impact |
|---|---|---|---|
| All, intraday | 24 Feb 2021 | NSE trading outage; trading resumed 15:45–17:00 | short day, extra bars after 15:30 |
| All, intraday | 2 Mar 2024, 18 May 2024 | NSE special Saturday (DR test) sessions | short weekend days |
| All, intraday | Diwali Muhurat days (e.g. 11 Nov 2015, 30 Oct 2016, 21 Oct 2025) | one-hour special session | treated as special, not missing |
| All, intraday | 16 Jan 2015, plus a few days with 1–9 missing bars | gaps in Kite's history | flagged as warnings; analysis should skip incomplete days |
| VIX 5/15-minute | Dec 2018 – 2019 (≈255 / 56 candles) | high/low inconsistent with open/close by 0.01–0.05 | VIX intraday is context only; use daily VIX |

## Calendar (trading days, holidays, expiries)
```bash
uv run bna calendar show                 # next ~6 weeks: trading days, expiry, trading days to expiry
uv run bna calendar holidays             # download NSE's holiday list for this year (merges into calendar/nse_holidays.csv)
uv run bna calendar build                # regenerate expiries from rules and verify against NSE (cached; fast after the first run)
```
- **Every December:** NSE publishes next year's holidays. Run `bna calendar holidays`, then `bna calendar build`, and commit `calendar/`. Until then, only Republic Day 2027 is added by hand.
- **When NSE changes an expiry rule:** add a new regime to `calendar/expiry_rules.yaml` (with the circular number), run `bna calendar build`, and check that there are 0 mismatches.
- Statuses in `calendar/banknifty_expiries.csv`:
  - `verified`: NSE's bhavcopy of that day shows BANKNIFTY contracts expiring that day
  - `kite_confirmed`: a future date that Kite's live contract list matches
  - `future`: a rule-generated date not yet confirmable
  - `mismatch`: investigate (usually a missing holiday)

## Fact engine
```bash
uv run bna facts show                    # latest day: every rule, levels, SL hunts, gaps, legs, boxes
uv run bna facts show 2026-11-02         # any past day (uses only data up to that day's close)
uv run bna facts show 2026-11-02 --json  # the full facts, as the AI analyst will receive them
uv run bna facts scan --from 2015-02-01  # how often each rule fires (all 11 years in ~40 s)
```
- Rule definitions: `docs/RULES.md`. Parameters: `rules/rules_v001.yaml`.
- Golden tests (`tests/golden/`) pin the engine to the hand-analysed days of 29 Oct – 6 Nov 2026.

## Backtests
```bash
uv run bna backtest rules                # each rule vs next day, in-sample (<2023) and out-of-sample (2023+)
uv run bna backtest rules --rebuild      # rebuild the signal table (after changing rules or detectors)
uv run bna backtest rules --split 2024-01-01
uv run bna backtest plans               # rules-only plans played on next-day 5-min bars, vs baselines
uv run bna facts plan                    # tomorrow's rules-only plan (gap up / flat / gap down)
uv run bna facts plan 2026-10-29         # the plan made at any past close
```
- The signal table is cached in `data/research/` per rules version and last data day. JSON reports go to `data/reports/backtest/`.
- Dated summaries of important runs: `docs/results/`.

## AI analyst (Claude)
```bash
uv run bna ai plan                 # tomorrow's AI plan from the latest close (~$0.45 on Opus 5.5)
uv run bna ai plan 2026-11-06      # the plan the AI would have made at a past close
uv run bna ai payload 2026-11-06   # exactly what the AI receives (no API call)
uv run bna ai pack                 # size of the knowledge packs in tokens (free)
uv run bna ai spend                # this month's AI spend vs the $100 budget
uv run bna backtest ai             # AI vs rules-only plans, Jul-Oct 2026 (~$9 on Opus, capped)
```
- **Knowledge pack (`knowledge/`):** the analyst instructions, Core Rules, Operator Checklist, worked examples, backtest evidence and the 13 lesson transcripts.
  - The **backtest** pack leaves out the worked examples and the evidence, because they contain late-2026 prices and results.
  - Edit `knowledge/analyst_prompt.md` to change how the analyst thinks. The pack hash changes, and every saved plan records which pack made it.
- **Code checks on every AI plan:**
  - entries and targets must sit at real candidate levels;
  - a stop must be on the correct side, with risk inside the limits;
  - a target must give at least 0.8× the risk;
  - entry times must respect the cut-off.

  A failed plan is sent back once for a fix. After that, the rules-only plan is used and the output says so.
- **Budget:** every call is costed and recorded in `data/journal.sqlite`.
  - Research calls (backtests) stop at $60 a month, so they can never use the live reserve. All calls stop at $100.
  - Prices are in `config/settings.toml`.
- **Safety fallback:** if the model declines a request, the server retries it on a fallback model (`fallbacks: "default"`). Turn it off with `use_fallbacks = false`.
- **Dates and backtest honesty:**
  - The AI sees relative days (D0, D-1…), never calendar dates.
  - For backtests on days before the model's training cutoff (mid-2026), use `--factor 0.9` (or similar) to shift all prices so remembered levels don't help.
