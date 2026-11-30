from __future__ import annotations

import json
from datetime import datetime, timezone
from settings import (DB_PATH, USAGE_PATH, MAX_API_CALLS_PER_DAY, MAX_SCANS_PER_DAY)


def utc_day():
    return datetime.now(timezone.utc).date().isoformat()


def read_usage():
    """Persist local call/scan counters so restarting the script won't reset caps."""
    today = utc_day()
    try:
        data = json.loads(USAGE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if data.get("date_utc") != today:
        data = {"date_utc": today, "api_calls": 0, "scans": 0}
        write_usage(data)
    return data


def write_usage(data):
    USAGE_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def limit_reached(usage):
    return usage["api_calls"] >= MAX_API_CALLS_PER_DAY or usage["scans"] >= MAX_SCANS_PER_DAY


def append_record(record):
    with DB_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
