#!/usr/bin/env python3
"""Warn if secrets are older than a threshold."""
import os, sys
from datetime import datetime, timezone, timedelta

THRESHOLD_DAYS = 90

def age_days(path_or_env_name):
    # In real use, check file mtime of downloaded key files or secret creation
    # via GitHub API. Here we check environment timestamp if set.
    raw = os.environ.get(path_or_env_name + "_CREATED", "")
    if not raw:
        return None
    try:
        created = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - created).days
    except Exception:
        return None

for name in ("GEMINI_API_KEY", "TAVILY_API_KEY", "GREEN_API_TOKEN"):
    days = age_days(name)
    msg = f"{name}: age unknown (no CREATED timestamp). Set {name}_CREATED to enable checks."
    if days is not None:
        msg = f"{name}: {days} days old"
        if days > THRESHOLD_DAYS:
            msg += " — ROTATE RECOMMENDED"
    print(msg)

sys.exit(0 if all(age_days(n) is None or age_days(n) < THRESHOLD_DAYS for n in ("GEMINI_API_KEY","TAVILY_API_KEY","GREEN_API_TOKEN")) else 1)
