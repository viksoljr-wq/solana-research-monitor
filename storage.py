from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from settings import (DB_PATH, USAGE_PATH, MAX_API_CALLS_PER_DAY, MAX_SCANS_PER_DAY)


def utc_day():
    return datetime.now(timezone.utc).date().isoformat()


def read_usage():
    """Persist local call/scan counters so restarting the script won't reset caps."""
    today = utc_day()
    try:
        data = json.loads(USAGE_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"date_utc": today, "api_calls": 0, "scans": 0}
    if not isinstance(data, dict) or not isinstance(data.get("date_utc"), str):
        raise ValueError(f"Invalid usage file: {USAGE_PATH}")
    if data["date_utc"] != today:
        return {"date_utc": today, "api_calls": 0, "scans": 0}
    if any(type(data.get(k)) is not int or data[k] < 0 for k in ("scans", "api_calls")):
        raise ValueError(f"Invalid daily counters in {USAGE_PATH}")
    return data


def write_usage(data):
    with tempfile.NamedTemporaryFile(dir=USAGE_PATH.parent, delete=False) as temp:
        name = temp.name
    try:
        with open(name, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
        os.replace(name, USAGE_PATH)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextmanager
def usage_lock():
    # Lock a separate, stable file because write_usage replaces the JSON file.
    with USAGE_PATH.with_suffix(".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        # Closing the handle releases the lock, including on exceptions.
        yield


def reserve_usage(counter):
    with usage_lock():
        usage = read_usage()
        if counter == "scans":
            capped = limit_reached(usage)
        elif counter == "api_calls":
            capped = usage[counter] >= MAX_API_CALLS_PER_DAY
        else:
            raise ValueError(f"Unknown usage counter: {counter}")
        if not capped:
            usage[counter] += 1
            write_usage(usage)
        return not capped, usage


def limit_reached(usage):
    return usage["api_calls"] >= MAX_API_CALLS_PER_DAY or usage["scans"] >= MAX_SCANS_PER_DAY


def append_record(record):
    with usage_lock(), DB_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
