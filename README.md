# banknifty_analyzer

A BankNifty analysis agent based on the Trader Lakshya lessons. It writes a daily plan, backtests the rules and improves them with your approval.
**Analysis only: it never places orders.**

Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · Day-to-day commands: [docs/RUNBOOK.md](docs/RUNBOOK.md)

## Status
| Phase | Status |
|---|---|
| 0. Foundation | done |
| 1. Data | done: 11 years of candles, quality checks, verified expiry/holiday calendar |
| 2. Fact engine | done: 19 rule detectors, golden tests on the worked examples, no look-ahead |
| 3. Rule backtest | done: first results in docs/results/2026-11-07_rules_v001.md |
| 4a. Plan schema, rules-only planner, plan-level backtest | done: docs/results/2026-11-07_plans_v001.md |
| 4b. AI analyst (Claude) | done: plans in the teacher's style, code checks, budget ledger; first backtest in docs/results/2026-11-07_ai_v1.md |
| 5. Cloud + live daily operations | next |

## Quick start (Mac, development)
```bash
cd ~/Downloads/BankNifty/banknifty_analyzer
uv sync                 # create .venv with Python 3.12 and all packages
uv run bna doctor       # check the setup
uv run pytest           # run tests
```
