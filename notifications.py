from __future__ import annotations

import os
import sqlite3
import time
from contextlib import closing
import httpx
from rich.panel import Panel
from rich.text import Text
from settings import console, ALERT_COOLDOWN_SECONDS, NOTIFICATION_DB_PATH


def send_telegram(message):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        console.print("[dim]Telegram not configured; alert shown in terminal only.[/dim]")
        return False
    while message:
        chunk = message[:4096]
        if len(chunk) < len(message):
            split = chunk.rfind("\n")
            if split > 0:
                chunk = chunk[:split + 1]
        response = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True},
            timeout=20,
        )
        response.raise_for_status()
        message = message[len(chunk):]
    return True


def send_with_cooldown(message: str, token_address: str) -> bool:
    """Serialize sends and persist the last successful delivery across restarts."""
    with closing(sqlite3.connect(NOTIFICATION_DB_PATH, timeout=120)) as connection:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS notifications "
                "(token_address TEXT PRIMARY KEY, sent_at REAL NOT NULL)"
            )
            previous = connection.execute(
                "SELECT sent_at FROM notifications WHERE token_address = ?",
                (token_address,),
            ).fetchone()
            if previous and time.time() - previous[0] < ALERT_COOLDOWN_SECONDS:
                console.print("Telegram alert suppressed during token cooldown.", style="dim")
                return False
            if not send_telegram(message):
                return False
            connection.execute(
                "INSERT INTO notifications (token_address, sent_at) VALUES (?, ?) "
                "ON CONFLICT(token_address) DO UPDATE SET sent_at = excluded.sent_at",
                (token_address, time.time()),
            )
            return True


def deliver_alerts(alerts, token_address=None):
    if alerts:
        for message in alerts:
            console.print(Panel(Text(message), title="Research alert"))
            try:
                sent = (
                    send_with_cooldown(message, token_address)
                    if token_address else send_telegram(message)
                )
                if sent:
                    console.print("[green]Telegram alert sent.[/green]")
            except httpx.HTTPStatusError as exc:
                console.print(f"Telegram send failed (HTTP {exc.response.status_code}).", style="yellow")
            except httpx.RequestError as exc:
                # HTTP exception messages can contain the bot token in the URL.
                console.print(f"Telegram send failed ({type(exc).__name__}).", style="yellow")
    else:
        console.print("No Ollama research alerts this cycle.")
