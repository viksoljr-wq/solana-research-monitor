# Solana Research Monitor

A Python scanner for finding Solana trading pairs worth a closer look. It gathers DexScreener market data, checks RugCheck, asks a local Ollama model to assess the evidence, and can deliver qualifying reviews to Telegram.

## Run on Windows

Install Python 3.11 or newer and start Ollama with a locally installed chat model. In PowerShell, from this folder:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
.\.venv\Scripts\python.exe monitor_dashboard.py
```

Set OLLAMA_MODEL to the exact installed model name. To enable alerts, fill in TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in the local .env file. The dashboard opens in Firefox or prints a localhost address. Ctrl+C stops the monitor. For the terminal version, run ai_monitor.py using the same Python interpreter.

## Read the code

Start with run_cycle() in ai_monitor.py. market.py discovers and ranks pairs. analysis.py constructs the model request and validates the response. review_candidates() checks the stance, score and supporting reasons before notifications.py sends an alert. storage.py writes reviews as JSON Lines for later inspection.

The ranking and model scores are research heuristics. Market data availability and the installed model affect the results.

## Telegram cooldown

Each token has a one-hour notification cooldown by default. Configure a positive
duration with `ALERT_COOLDOWN_SECONDS` in your `.env`. Reviews continue to be
saved and displayed during the cooldown.

The scanner stores the last successful Telegram delivery time per token in
`notification_state.sqlite3`, using UTC epoch seconds. The cooldown survives
restarts. Failed deliveries and missing Telegram configuration do not start a
cooldown. Separate scanner processes using the same database serialize their
notification attempts.

Telegram delivery and the local database update cannot be committed together.
A crash after delivery, an ambiguous network timeout, or a failure partway
through a multi-part message can cause a repeat on a later scan. An unreadable
notification database stops notification processing with an error.

## Verify the scanner

Run `.\.venv\Scripts\python.exe -m unittest -v` from the repository root.
The tests use simulated HTTP responses and temporary records. They cover token
identity, model output validation, usage limits, partial failures, and Telegram
alerts. A rate-limit test checks that HTTP 429 pauses further requests to that
provider until its Retry-After deadline. Without a usable header the cooldown
is 60 seconds. The scanner resumes requests on a subsequent check.
