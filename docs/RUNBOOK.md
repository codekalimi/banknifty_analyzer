# Runbook

All commands are run from the project folder: `cd ~/Downloads/BankNifty/banknifty_analyzer`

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
