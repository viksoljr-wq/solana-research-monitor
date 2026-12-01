from __future__ import annotations

import math
import os
from pathlib import Path
from dotenv import load_dotenv
from rich.console import Console


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
console = Console()

DEX = "https://api.dexscreener.com"


def positive_threshold(name, default):
    value = float(os.getenv(name, default))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite number greater than zero.")
    return value


INTERVAL = max(300, int(os.getenv("SCAN_INTERVAL_SECONDS", "300")))
MAX_CANDIDATES = max(1, min(10, int(os.getenv("MAX_CANDIDATES", "5"))))
MIN_LIQUIDITY_USD = positive_threshold("MIN_LIQUIDITY_USD", "15000")
MIN_VOLUME_24H_USD = positive_threshold("MIN_VOLUME_24H_USD", "5000")
ALERT_CONFIDENCE = max(50, min(95, int(os.getenv("ALERT_CONFIDENCE", "75"))))
DB_PATH = ROOT / "ai_alerts.jsonl"
USAGE_PATH = ROOT / "ai_usage.json"
NOTIFICATION_DB_PATH = ROOT / "notification_state.sqlite3"
ALERT_COOLDOWN_SECONDS = positive_threshold("ALERT_COOLDOWN_SECONDS", "3600")
MAX_API_CALLS_PER_DAY = max(0, int(os.getenv("MAX_API_CALLS_PER_DAY", "1000000")))
MAX_SCANS_PER_DAY = max(0, int(os.getenv("MAX_SCANS_PER_DAY", "1000000")))

PROVIDERS = [
    {
        "name": "Ollama",
        "key": "ollama-local",
        "chat_url": "http://localhost:11434/api/chat",
        "model": os.getenv("OLLAMA_MODEL", "gemma4:latest"),
        "role": "Skeptical research analyst: assess the evidence, identify manipulation and liquidity risks, note data limitations, and explain bullish and bearish possibilities."
    },
]
