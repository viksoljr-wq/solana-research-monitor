from __future__ import annotations

import json
import time
from datetime import datetime, timezone
import httpx
from rich.table import Table
from rich.panel import Panel
from settings import (console, INTERVAL, MAX_CANDIDATES, ALERT_CONFIDENCE, DB_PATH, MAX_API_CALLS_PER_DAY, MAX_SCANS_PER_DAY, PROVIDERS)
from market import (discover_candidates)
from storage import (read_usage, write_usage, limit_reached, append_record)
from analysis import (call_agent)
from notifications import (deliver_alerts)


def review_candidates(candidates, results):
    by_address = {
        str(r.get("token_address", "")): r
        for r in results if isinstance(r, dict)
    }

    table = Table(title="Ollama research review ? not a price prediction")
    for col in ["Token", "Ollama stance", "Evidence score", "Alert"]:
        table.add_column(col, overflow="fold")

    alerts = []
    for token in candidates:
        address = token["token_address"]
        result = by_address.get(address)

        if not result:
            table.add_row(f'{token.get("symbol")} ({address[:8]}...)',
                          "missing result", "N/A", "No alert")
            continue

        allowed_stances = {
            "bullish_watch", "neutral", "bearish", "insufficient_data"
        }
        raw_stance = result.get("stance")
        stance = (
            raw_stance
            if isinstance(raw_stance, str) and raw_stance in allowed_stances
            else "insufficient_data"
        )

        raw_confidence = result.get("confidence")
        confidence = (
            raw_confidence
            if type(raw_confidence) is int and 0 <= raw_confidence <= 100
            else 0
        )

        reasons_for = result.get("reasons_for")
        valid_reasons = (
            isinstance(reasons_for, list)
            and all(isinstance(reason, str) and reason.strip() for reason in reasons_for)
        )

        # A single model is not independent confirmation. This is only a research flag.
        should_alert = (
            stance == "bullish_watch"
            and confidence >= ALERT_CONFIDENCE
            and valid_reasons
            and len(reasons_for) > 0
        )

        table.add_row(
            f'{token.get("symbol")} ({address[:8]}...)',
            stance,
            f"{confidence}/100",
            "RESEARCH ALERT" if should_alert else "No alert",
        )

        record = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "token": token,
            "ollama": result,
            "alert": should_alert,
            "notice": "Single-model research flag only; not a prediction or instruction to buy."
        }
        append_record(record)

        if should_alert:
            message = (
                "SOLANA RESEARCH ALERT ? NOT A BUY SIGNAL\n"
                f'{token.get("symbol")} / {token.get("name")}\n'
                f'Address: {token.get("token_address")}\n'
                f'Price snapshot: ${token.get("price_usd")}\n'
                f'Liquidity: ${token.get("liquidity_usd"):,.0f} | '
                f'24h volume: ${token.get("volume_24h_usd"):,.0f}\n'
                f'Ollama stance: {stance}, evidence score {confidence}/100\n'
                f'Reasons: {json.dumps(result.get("reasons_for", [])[:3], ensure_ascii=False)}\n'
                f'AI risks: {json.dumps(result.get("risk_flags", [])[:5], ensure_ascii=False)}\n'
                f'RugCheck status: {token.get("safety_status", "UNKNOWN")}\n'
                f'RugCheck raw score: {token.get("rugcheck_score", "UNKNOWN")} | '
                f'normalized: {token.get("rugcheck_normalized_score", "UNKNOWN")}\n'
                f'Mint authority check: {token.get("mint_authority_status", "UNKNOWN")}\n'
                f'Freeze authority check: {token.get("freeze_authority_status", "UNKNOWN")}\n'
                f'Independent safety findings: '
                f'{json.dumps(token.get("safety_risks", []), ensure_ascii=False)}\n'
                f'Missing safety checks: '
                f'{json.dumps(token.get("safety_missing_checks", ["Safety data unavailable"]), ensure_ascii=False)}\n'
                f'Source: {token.get("pair_url")}\n'
                "RugCheck data is third-party and may be incomplete or stale. "
                "UNKNOWN is not PASS. Reported authority status is not an overall safety verdict. "
                "AI confidence and ranking scores are not probabilities of profit. "
                "Research alert only; not a buy instruction."
            )
            alerts.append(message)

    console.print(table)
    return alerts


def run_cycle():
    usage = read_usage()
    if limit_reached(usage):
        console.print(
            f"[yellow]Daily local limit reached (UTC): {usage['api_calls']}/{MAX_API_CALLS_PER_DAY} API calls, "
            f"{usage['scans']}/{MAX_SCANS_PER_DAY} scans. Monitor will stop.[/yellow]"
        )
        return False

    # Local Ollama requires no cloud API key.

    with httpx.Client(timeout=300, headers={"User-Agent": "SolanaAIResearch/0.1"}) as client:
        try:
            candidates = discover_candidates(client)
        except Exception as e:
            console.print(f"[red]Market data collection failed:[/red] {e}")
            return True

        if not candidates:
            console.print("No candidates passed the liquidity/volume filters this cycle.")
            return True

        usage["scans"] += 1
        write_usage(usage)

        if usage["api_calls"] >= MAX_API_CALLS_PER_DAY:
            console.print("[yellow]Daily API-call cap reached. No AI call will be made.[/yellow]")
            return False


        console.print(
            f"Sending {len(candidates)} candidate(s) to local Ollama "
            f"(today: {usage['api_calls']}/{MAX_API_CALLS_PER_DAY} API calls, "
            f"{usage['scans']}/{MAX_SCANS_PER_DAY} scans; UTC)"
        )

        try:
            results = []
            for single in candidates:
                if usage["api_calls"] >= MAX_API_CALLS_PER_DAY:
                    break
                usage["api_calls"] += 1
                write_usage(usage)
                results.extend(call_agent(client, PROVIDERS[0], [single]))
        except Exception as e:
            console.print(f"[red]Ollama analysis failed:[/red] {e}")
            console.print("[yellow]Stopping after AI failure to avoid repeated requests. Fix the issue and restart manually.[/yellow]")
            return False

    deliver_alerts(review_candidates(candidates, results))
    console.print(f"Saved records to {DB_PATH}")
    return True


def main():
    console.print(Panel(
        "AI Solana Research Monitor\n"
        "Public data + local Ollama analysis; alerts are unconfirmed research flags.\n"
        "No wallet access, signing, or trading. AI opinions can be wrong.",
        title="Research-only mode"
    ))
    console.print(f"Interval: {INTERVAL}s | Max candidates: {MAX_CANDIDATES} | Alert threshold: {ALERT_CONFIDENCE}/100")
    console.print(f"Local daily caps (UTC): {MAX_API_CALLS_PER_DAY} AI API calls and {MAX_SCANS_PER_DAY} scans. These are local caps, not provider account-balance checks.")
    while True:
        started = time.time()
        keep_running = run_cycle()
        if keep_running is False:
            console.print("Monitor stopped after a cycle failure. Review the error above, fix it, and restart manually.")
            break
        elapsed = time.time() - started
        sleep_for = max(30, INTERVAL - elapsed)
        console.print(f"Next cycle in {int(sleep_for)} seconds. Press Ctrl+C to stop.")
        try:
            time.sleep(sleep_for)
        except KeyboardInterrupt:
            console.print("Stopped.")
            break


if __name__ == "__main__":
    main()
