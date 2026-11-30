from __future__ import annotations

import json
import os
from pathlib import Path
from dotenv import load_dotenv
from rich.console import Console


ROOT = Path(__file__).resolve().parent
if not (ROOT / ".env").exists() and (ROOT.parent / "ai_monitor.py").is_file():
    ROOT = ROOT.parent
load_dotenv(ROOT / ".env")
console = Console()

DEX = "https://api.dexscreener.com"
INTERVAL = max(300, int(os.getenv("SCAN_INTERVAL_SECONDS", "300")))
MAX_CANDIDATES = max(1, min(10, int(os.getenv("MAX_CANDIDATES", "5"))))
MIN_LIQUIDITY_USD = float(os.getenv("MIN_LIQUIDITY_USD", "15000"))
MIN_VOLUME_24H_USD = float(os.getenv("MIN_VOLUME_24H_USD", "5000"))
ALERT_CONFIDENCE = max(50, min(95, int(os.getenv("ALERT_CONFIDENCE", "75"))))
DB_PATH = ROOT / "ai_alerts.jsonl"
USAGE_PATH = ROOT / "ai_usage.json"
MAX_API_CALLS_PER_DAY = 1000000
MAX_SCANS_PER_DAY = 1000000

PROVIDERS = [
    {
        "name": "Ollama",
        "key": "ollama-local",
        "base": "http://localhost:11434/v1",
        "model": os.getenv("OLLAMA_MODEL", "gemma4:latest"),
        "role": "Skeptical research analyst: assess the evidence, identify manipulation and liquidity risks, note data limitations, and explain bullish and bearish possibilities."
    },
]
