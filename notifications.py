from __future__ import annotations

import json
import os
import httpx
from rich.panel import Panel
from settings import (console)


def send_telegram(message):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        console.print("[dim]Telegram not configured; alert shown in terminal only.[/dim]")
        return False
    response = httpx.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": message, "disable_web_page_preview": True},
        timeout=20,
    )
    response.raise_for_status()
    return True


def deliver_alerts(alerts):
    if alerts:
        for message in alerts:
            console.print(Panel(message, title="Research alert"))
            try:
                if send_telegram(message):
                    console.print("[green]Telegram alert sent.[/green]")
            except httpx.HTTPError as e:
                console.print(f"[yellow]Telegram send failed:[/yellow] {e}")
    else:
        console.print("No Ollama research alerts this cycle.")
