# banknifty_analyzer: Plan and System Architecture

Version 0.2 (draft for review) · 7 Nov 2026

Changes in 0.2: production runs on a cloud server (the Mac is for development only); the AI budget is $100 a month.

## 1. Purpose

A personal analysis agent for BankNifty that:

1. reads the market the way the Trader Lakshya lessons teach (who is trapped, where the stop losses are, which side the operator is on),
2. writes a daily plan (bias, levels, gap up / flat / gap down scenarios, invalidation),
3. backtests every rule and the full agent on past data and measures success rates,
4. scores itself every day and improves the rules slowly, with the trader's approval.

**Non-goals.** It never places, modifies or cancels orders. It gives no automatic trade signals for execution. It is a decision-support tool.

## 2. Design principles

| Principle | What it means in practice |
|---|---|
| Numbers come from code, reasoning comes from the AI | Prices, levels, gaps and SL zones are computed exactly. The AI may only cite levels that exist in the computed facts (a guard checks this). |
| Every rule is testable | Each Core Rule becomes a detector with an id (R1, R2 …) and parameters in a versioned YAML file. |
| No look-ahead | All analysis for day D uses only data up to D's close. One `MarketView(as_of)` object enforces this. |
| Everything is versioned | Every plan stores the rule-set version, prompt version, model id and data snapshot. Any past plan can be reproduced. |
| Beat a baseline or it's not an edge | Every success rate is compared with simple baselines (always up, follow yesterday, random) and shown with a confidence range. |
| Human in the loop | Rule changes are proposed by the system, tested out-of-sample, and applied only after the trader approves. |
| Fail loudly | Missing data, a failed login or a failed job sends a Telegram alert. A report is never silently wrong. |

## 3. System overview

```
                          ┌──────────────────────────────┐
                          │       Zerodha Kite Connect    │
                          │ historical · quotes · OI      │
                          └──────────────┬───────────────┘
                                         │ (read-only API)
 ┌───────────────────────────────────────▼──────────────────────────────────┐
 │ 1. DATA LAYER                                                            │
 │   auth (daily login) → ingest (chunked, resumable) → quality checks     │
 │   Parquet candle store  ·  trading calendar (expiry/holiday/news)        │
 └───────────────────────────────────────┬──────────────────────────────────┘
                                         │ MarketView(as_of)  ← no look-ahead
 ┌───────────────────────────────────────▼──────────────────────────────────┐
 │ 2. FACT ENGINE (deterministic)                                           │
 │   levels · swings · gaps · distance · close position · SL hunts ·       │
 │   day type · round numbers · second-index check  → Facts (JSON)          │
 │   driven by rules/rules_vNNN.yaml                                        │
 └──────────────┬──────────────────────────────────────────┬────────────────┘
                │                                          │
 ┌──────────────▼───────────────┐            ┌─────────────▼──────────────────┐
 │ 3. AI ANALYST (Claude)       │            │ 6. BACKTEST LAB                │
 │  knowledge pack (lessons,    │            │  rule backtest (years, cheap)  │
 │  rules, worked examples)     │            │  agent backtest (sampled)      │
 │  tools: similar days, rule   │            │  scoring · baselines · stats   │
 │  stats, candles              │            │  in-sample / out-of-sample     │
 │  → Plan (validated JSON)     │            └─────────────┬──────────────────┘
 │  guard: levels must exist    │                          │
 └──────────────┬───────────────┘                          │
                │                                          │
 ┌──────────────▼───────────────┐   ┌──────────────────────▼─────────────────┐
 │ 4. REPORTS                   │   │ 7. IMPROVEMENT LOOP                    │
 │  morning · opening · evening │   │  mistake notes · weekly proposals ·    │
 │  web dashboard · Telegram    │   │  out-of-sample check · trader approval │
 └──────────────┬───────────────┘   │  → new rules_vNNN.yaml + changelog     │
                │                   └──────────────────────▲─────────────────┘
 ┌──────────────▼──────────────────────────────────────────┴─────────────────┐
 │ 5. JOURNAL (SQLite): facts · plans (AI / rules-only / manual) · outcomes ·│
 │    scores · trader notes · rule versions                                  │
 └───────────────────────────────────────────────────────────────────────────┘
```

## 4. Components

### 4.1 Data layer
- **Kite auth.** At about 08:00 the server sends a Telegram message with the Kite login link. The trader taps it, logs in on the phone, and Kite redirects to `https://<domain>/kite/callback`. The server checks the `state` value, exchanges the request token for the day's access token, stores it, and replies "Logged in". Tokens expire daily (about 6 am).
  - **On the Mac (development):** before the server exists, the redirect URL is `http://127.0.0.1:8765/kite/callback`, caught by a local listener. After go-live the Kite app's redirect URL is switched to the cloud URL, and the Mac pulls the day's token from the server over SSH (`bna auth pull`). The Mac mostly works with downloaded history, so it rarely needs a live token.
- **Ingest.** Downloads 5-minute, 15-minute and daily candles for NIFTY BANK, NIFTY 50 and INDIA VIX, plus the current BankNifty future (with OI). Requests are split into chunks within Kite's limits and rate-limited. The download can resume after a failure and is idempotent (safe to re-run).
- **Store.** Candles go in Parquet files (one partition per symbol, timeframe and year) and are queried with DuckDB. Raw data is never edited. Corrections go in a separate layer.
- **Quality checks.** Each check fails the job with an alert:
  - the expected bar count (a full session = 75 five-minute bars)
  - gaps or duplicates
  - OHLC sanity
  - timezone (IST)
  - holidays and special sessions (e.g. Muhurat trading)
- **Calendar.** Trading days come from the stored candles (past) and NSE's holiday list (future). BankNifty expiry days come from rule periods in `calendar/expiry_rules.yaml`, each sourced to an NSE circular. **Every past expiry is checked against NSE's F&O bhavcopy for that day** (483 of 483 verified for 2015–2026), and future ones against Kite's live contracts. The result is `calendar/banknifty_expiries.csv`. News days (RBI policy, budget, bank results) go in `calendar/events.yaml`, which is not built yet.

### 4.2 Fact engine
- **Level builder:** swing highs and lows, previous day high/low/close, round numbers (100s and 500s), open gaps (high to low, with how much is left), the starting point of each distance move (the operator level), and the most-traded price.
- **Detectors:** one per rule. Each one returns `{rule_id, fired, side, level, strength, evidence}`. Examples:
  - `R21 close_near_extreme_no_pullback`
  - `R11 sl_hunt_reclaim`
  - `R14 distance_move`
  - `R15 sideways_close_side`
  - `R33–35 open_gaps`
  - `R24 close_on_support_warning`
  - `R27 special_day`
- **Parameters** live in `rules/rules_vNNN.yaml`, e.g. distance = 250 points, near the extreme = top 15% of the range, SL-hunt depth 30–120 points. Code and parameters stay separate, so tuning never needs a code change.
- **Output:** a typed `Facts` object (Pydantic) stored in the journal.

### 4.3 AI analyst
- **Model:** Claude via the Anthropic Python SDK. Opus 5.5 (`claude-opus-5-5`) writes the daily plan. A cheaper model may be used for bulk agent backtests. The model id is in config.
- **Knowledge pack** (versioned files, sent with prompt caching):
  - the Core Rules
  - the Operator Checklist
  - lesson summaries and the 13 audio transcripts
  - worked examples: the teacher's charts, plus 29 Oct, 30 Oct–3 Nov and 4–6 Nov 2026
- **Method prompt:** answer the 7 "ask before every trade" questions in order, then the three scenarios.
- **Tools the agent can call:**
  - `get_facts(date)`
  - `get_candles(range, tf)`
  - `find_similar_days(pattern)`
  - `get_rule_stats(rule_id, day_type)`
  - `get_journal(date)`
- **Output:** a structured `Plan` that is validated against a schema:
  - bias (up / down / neutral) and confidence
  - key levels with their roles
  - scenarios for gap up, flat and gap down, each with entry zone, SL, target and invalidation
  - the rules used
  - a written explanation in the teacher's style
- **Guards:**
  - every price in the plan must match a computed level (within a few points)
  - each SL must sit on the correct side of its entry
  - a plan that fails validation is retried once, then flagged
- **Fallback:** if the AI is unavailable, a **rules-only plan** is produced from the detectors alone. This plan is also produced every day as a baseline to compare the AI against.

### 4.4 Reports
| Time (IST) | Report | Content |
|---|---|---|
| ~08:00 | Login reminder | Telegram ping if today's Kite token is missing |
| 08:45 | Morning plan | Full plan with a chart image (dashboard + Telegram summary) |
| ~09:20 | Opening update | Which scenario is active after the first 5-min candle (rules about the first candle after a gap) |
| ~16:00 | Evening review | Plan vs. what happened, score, mistake note, prompt for the trader's comments |
| Saturday | Weekly | Scorecard, rule stats, tuning proposals |

- Charts: matplotlib / mplfinance images for Telegram, Plotly for the dashboard.
- Dashboard: Streamlit at `https://<domain>`, behind a login (Cloudflare Access, so only the trader's email can open it). Works on laptop and phone. Pages: today's plan, the journal, the scorecard, rule stats, the backtest lab, rule versions, AI spend.
- Telegram: a private bot that sends only to the trader's chat id. Commands: `/plan`, `/note <text>`, `/myplan <text>`.

### 4.5 Journal (SQLite, WAL mode)
Tables:
- `facts`
- `plans`, with a source of `ai`, `rules_only` or `manual`
- `outcomes`
- `scores`
- `notes`
- `rule_versions`
- `prompt_versions`
- `runs` (job log)

The trader's own manual plan is entered **before** seeing the AI plan, so both can be scored fairly.

### 4.6 Backtest lab
- **Walk-forward runner.** For each day D: build `MarketView(as_of=D close)`, then compute facts, then make the plan, then score it on D+1. It never touches data after D.
- **Scoring (on 5-minute bars of D+1):**
  - **Bias:** compares D+1's close with D's close. Moves under about 0.3% count as neutral.
  - **Levels:** whether each key level was touched and then held or broke.
  - **Scenarios:**
    - the active scenario is chosen from D+1's open
    - checks whether the entry triggered
    - whether the SL or the target was hit first (if both fall inside one bar, it counts as SL, to stay conservative)
    - the result in points and in R
  - **Breakdowns** by day type: expiry, Friday, news, gap up, gap down, trend, sideways.
- **Statistics:**
  - hit rate with a Wilson confidence interval
  - average R and expectancy
  - the improvement over each baseline
  - a minimum sample size before any claim is made
- **Two kinds of backtest:**
  1. **Rule backtest:** detectors only, run over all years of data. Cheap and fast.
  2. **Agent backtest:** the full AI, run on sampled days with a budget cap.
- **LLM memory leak (important).** Claude was trained on data up to about mid-2026, so it may "remember" what happened on older dates. Agent backtests on older data therefore **hide the real dates and shift price levels**. Only results from after the model's cutoff, and the live forward test, count as true evidence.
- **Data splits:**
  - tune on an in-sample period (e.g. 2019–2023)
  - confirm on an out-of-sample period (2024–2026)
  - the **live forward test** from go-live is the final judge

### 4.7 Improvement loop
1. **Daily:** the evening review writes a mistake note: which rule misled the plan, and was it a news day or a special day. The trader adds comments.
2. **Weekly:** the system proposes changes, e.g. "R11 depth 50 → 80 pts" or "R21 is weak on expiry days, so add an exception".
3. Each proposal is tested **in-sample, then out-of-sample**. It's accepted only if out-of-sample results improve and the sample is large enough.
4. **The trader approves.** Then a new `rules_vNNN.yaml` and a changelog entry are created. Old versions are kept and can be restored.
5. Good corrections from the trader become new **worked examples** in the knowledge pack.

### 4.8 AI budget ($100 / month)
- Every Claude call records its input, output and cached tokens. Cost is calculated from the prices in `config/settings.toml`.
- **Split:**

  | Pool | Amount | Used for |
  |---|---|---|
  | Live | $40 reserved | Morning plan, opening update, evening review, weekly summary |
  | Research | $60 | Agent backtests, tuning experiments |

- Research jobs stop when their pool runs out. Live reports always have their reserved money.
- Telegram alerts at 50%, 80% and 100% of the monthly total.
- **At 100%:** the system switches to rules-only plans (no AI) until the next month, and every report says so clearly.
- **Saving money:** prompt caching for the knowledge pack (it's the same every day); a cheaper model for bulk backtests; rule backtests use no AI at all.

## 5. Environments and deployment

### 5.1 Two environments
| | Development (Mac) | Production (cloud) |
|---|---|---|
| Purpose | Write code, run tests, research, backtests | Daily live runs, reports, dashboard, journal |
| Data | Copy of the candle store (synced from backups) | Master candle store and journal |
| Kite token | Local listener (before go-live), then `bna auth pull` over SSH | Phone login via Telegram link |
| Secrets | macOS Keychain | Secret files on the server, readable only by the app user |
| Telegram | Separate test bot | Real bot |

### 5.2 Cloud setup
```
 Phone / laptop ──HTTPS──► Cloudflare (DNS, Access login, Tunnel)
                                   │  (no open ports on the server)
                                   ▼
 ┌──────────── Cloud VM · Mumbai · Ubuntu 24.04 · Docker Compose ───────────┐
 │  worker     scheduler + all jobs (ingest, facts, plan, review, backtest) │
 │  web        Kite callback + health endpoint (FastAPI)                    │
 │  dashboard  Streamlit                                                    │
 │  tunnel     cloudflared                                                  │
 │  volume     /data: parquet/ · journal.sqlite · reports/ · logs/          │
 └──────────────────────────────┬───────────────────────────────────────────┘
                                │ nightly encrypted backup (restic)
                                ▼
                      Object storage (Cloudflare R2 / S3)
```
- **Server:** one small VM in **Mumbai** (AWS Lightsail ap-south-1, 2 GB RAM, static IP). It's close to Zerodha, has a fixed monthly price, and a static IP in case Zerodha ever asks for one.
- **Domain:** a cheap domain managed in Cloudflare. **Cloudflare Tunnel** connects the server to the internet without opening ports. **Cloudflare Access** protects the dashboard with email login. The `/kite/callback` path is allowed through and secured with a one-time `state` value.
- **Containers (Docker Compose):** `worker`, `web`, `dashboard` and `tunnel`, all built from the same image. They restart automatically and start again after a reboot.
- **Scheduling:** APScheduler inside `worker`, using `Asia/Kolkata` time and the NSE trading calendar (no runs on holidays). Each run is recorded in the journal's `runs` table.
- **Monitoring:**
  - every job pings a dead-man's switch (healthchecks.io), so a job that never ran still sends an alert
  - job errors go to Telegram
  - one `bna doctor` command checks everything
- **Backups:** nightly, encrypted and versioned (restic) to object storage. A restore test runs every month. The Mac can restore the latest data for research.
- **Deployment:**
  1. code lives in a private GitHub repository
  2. GitHub Actions runs lint and tests on every push
  3. a version tag builds a Docker image (GitHub Container Registry)
  4. the server pulls it and restarts
  5. a one-command rollback goes back to the previous image

## 6. Technology stack

| Area | Choice | Why |
|---|---|---|
| Language | Python 3.12 | Best ecosystem for data and finance |
| Env / packages | `uv` (lockfile, venv, installs Python 3.12 without Homebrew) | Fast, reproducible |
| Broker API | `kiteconnect` (official SDK) | Supported by Zerodha |
| Data frames | pandas + numpy | Mature, widely supported |
| Candle store | Parquet + DuckDB | Fast analytics, single files, no server |
| Journal / state | SQLite (WAL) | Transactional, zero admin, easy backup |
| Schemas / config | Pydantic v2, pydantic-settings, YAML | Typed facts and plans; validated config |
| AI | `anthropic` SDK; Claude with prompt caching, tool use, structured output | Reasoning in the teacher's style |
| Statistics | scipy / statsmodels | Confidence intervals, significance |
| Charts | matplotlib + mplfinance, Plotly | Static images for Telegram, interactive for the dashboard |
| Dashboard | Streamlit (local) | Python-only, quick to extend |
| Telegram | Bot API via `httpx` | Simple, no heavy framework |
| CLI | Typer (`bna ingest`, `bna facts`, `bna plan`, `bna backtest`, `bna review`, `bna doctor`) | Every job runs and can be tested from the terminal |
| Web endpoints | FastAPI + uvicorn | Kite callback, health check |
| Scheduling | APScheduler (IST, trading calendar) | Runs inside the worker container |
| Containers | Docker + Docker Compose | Same setup on the Mac and the server |
| Hosting | AWS Lightsail, Mumbai (Ubuntu 24.04) | Close to Zerodha, fixed price, static IP |
| Network / login | Cloudflare DNS, Tunnel, Access | HTTPS, no open ports, email login for the dashboard |
| Secrets | macOS Keychain (dev); root-only secret files (prod) | No keys in git, logs or Telegram |
| Logging | Python logging (JSON lines, rotating files) + Telegram alerts | Debuggable, nothing silent |
| Monitoring | healthchecks.io dead-man's switch + `bna doctor` | A job that never ran still raises an alert |
| Quality | git, pytest, ruff, pyright, pre-commit | Professional code hygiene |
| CI/CD | GitHub (private), GitHub Actions, GitHub Container Registry | Tested, versioned deployments with rollback |
| Backup | restic → Cloudflare R2 / S3, nightly, monthly restore test | The journal is the most valuable asset |

## 7. Repository layout

```
banknifty_analyzer/
├── pyproject.toml · uv.lock · README.md
├── config/settings.toml            # non-secret settings (times, symbols, model id, budget cap)
├── rules/rules_v001.yaml           # rule parameters (versioned)
├── calendar/events.yaml            # news / special days (hand-edited)
├── knowledge/                      # lessons, core rules, checklist, worked examples, prompts
├── src/bna/
│   ├── data/      kite_client · auth · ingest · store · quality · calendar · marketview
│   ├── engine/    levels · detectors/ · registry · facts
│   ├── agent/     schemas · prompts · tools · analyst · guards · rules_only
│   ├── backtest/  runner · scoring · baselines · stats · anonymize
│   ├── review/    evening · weekly · tuning
│   ├── report/    charts · render · telegram · templates/
│   ├── app/       dashboard (Streamlit)
│   ├── web/       FastAPI: Kite callback, health
│   ├── ops/       scheduler · budget · alerts · doctor
│   └── cli.py
├── tests/         unit/ · golden/ (our hand-analysed days) · fixtures/
├── deploy/        Dockerfile · compose.yaml · cloudflared config · restic scripts · server setup
├── .github/workflows/   ci.yaml (lint + tests) · release.yaml (build + deploy)
├── docs/          ARCHITECTURE.md · RULES.md · RUNBOOK.md · CHANGELOG-RULES.md
└── data/          (git-ignored) parquet/ · journal.sqlite · reports/ · logs/
```

## 8. Delivery plan

| Phase | Scope | Done when |
|---|---|---|
| **0. Foundation** | Repo (local git + private GitHub), uv + Python 3.12, lint/test/CI, config, Keychain secrets, logging, Docker image, `bna doctor` | `bna doctor` passes; CI green |
| **1. Data** | Kite login flow, historical downloader, Parquet store, quality checks, calendar | Several years of clean 5-min BankNifty / Nifty / VIX, with a clean quality report |
| **2. Fact engine** | Levels, all detectors, `rules_v001.yaml` | Golden tests reproduce our hand analysis of 29 Oct, 30 Oct–3 Nov and 4–6 Nov 2026 |
| **3. Rule backtest** | Runner, scoring, baselines, statistics, splits | First "which rules have an edge" report |
| **4. AI analyst** | Knowledge pack, prompts, tools, schemas, guards, rules-only fallback, budget tracker | Golden-day plans match ours; agent backtest on post-cutoff days within budget |
| **5a. Cloud setup** | Lightsail VM, Cloudflare domain/Tunnel/Access, Docker Compose, secrets, backups, monitoring, deploy pipeline | Server restore test passes; phone login via Telegram works |
| **5b. Live operations** | Scheduler, 4 daily reports, Telegram bot, dashboard, journal, manual-plan entry | 2 weeks of unattended daily runs |
| **6. Improvement loop** | Mistake notes, weekly proposals, out-of-sample gate, approval, rule versioning | First approved rule change with evidence; then ongoing |

**Paper-only period.** For at least the first 1–3 months live, plans are scored but not traded with size. Size should grow only after the live forward-test scorecard holds up.

## 9. Risks and controls

| Risk | Control |
|---|---|
| Overfitting rules to the past | Out-of-sample gate, minimum sample size, baselines, few parameters |
| Look-ahead in data | `MarketView(as_of)` and tests that try to read the future and must fail |
| LLM remembers history | Anonymised agent backtests; trust post-cutoff and live results |
| AI invents numbers | Guard: every price must match a computed fact; schema validation |
| Missing / bad data | Quality checks block the report; alert sent |
| Server down / job didn't run | Docker auto-restart; dead-man's switch alert; nightly backups with tested restore |
| Kite login missed | 08:00 Telegram link, reminder at 08:30; at 08:45 a rules-only plan on yesterday's data is sent, clearly marked |
| Exposed server | No open ports (Cloudflare Tunnel); dashboard behind email login; SSH by key only; automatic security updates |
| News-driven days | Calendar flags them; the plan lowers confidence and says "psychology beats chart" |
| API cost | $100 monthly cap with a reserved live pool; alerts at 50/80/100%; rules-only fallback |
| Secret leakage | Keychain (dev) / root-only files (prod); nothing secret in git, logs or Telegram |
| Bad deploy | CI tests first; versioned images; one-command rollback |

## 10. Operating costs (approx. per month)
| Item | Cost |
|---|---|
| Kite Connect | 500 credits / 30 days (about Rs 500) |
| Claude API | capped at **$100** ($40 live, $60 research) |
| Cloud VM (Lightsail Mumbai, 2 GB) | about $10–12 |
| Domain | about $1 (around $10–15 a year) |
| Backup storage | under $1 |
| Cloudflare, GitHub, healthchecks.io, all software | free tiers / open source |

## 11. Later options (not in v1)
- Option-chain / OI context for expiry days (live data only; Kite has no history for expired contracts).
- Nifty and stock coverage using the same engine.
