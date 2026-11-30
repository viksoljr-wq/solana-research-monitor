from __future__ import annotations

import os
import httpx
from rich.panel import Panel
from rich.text import Text
from settings import console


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


def deliver_alerts(alerts):
    if alerts:
        for message in alerts:
            console.print(Panel(Text(message), title="Research alert"))
            try:
                if send_telegram(message):
                    console.print("[green]Telegram alert sent.[/green]")
            except httpx.HTTPStatusError as exc:
                console.print(f"Telegram send failed (HTTP {exc.response.status_code}).", style="yellow")
            except httpx.RequestError as exc:
                # HTTP exception messages can contain the bot token in the URL.
                console.print(f"Telegram send failed ({type(exc).__name__}).", style="yellow")
    else:
        console.print("No Ollama research alerts this cycle.")
