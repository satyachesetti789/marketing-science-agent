#!/usr/bin/env python3
"""Decide whether a briefing should be sent right now.

Two jobs, both dependency-free (stdlib only) so they run in seconds before any
``pip install``:

``--dispatch``
    Gate for the punctual external trigger: verifies the shared trigger token,
    checks the delivery window around 08:00 IST, and refuses to send a second
    briefing if one already went out today.

``--dedupe-only``
    Once-per-day guard for the scheduled workflow, so GitHub's (badly delayed)
    cron acts as a *backup* rather than a duplicate delivery.

Exit code is always 0 unless the script itself breaks: a decision of "do not
send" is a normal outcome, reported through ``should_run=false``.
"""

import argparse
import hmac
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

# Both workflows can succeed without sending (diagnostics or dedupe skips).
SCHEDULED_WORKFLOW = "morning_run.yml"
# A dispatch run may decide to skip, so only a run that really sent counts.
DISPATCH_WORKFLOW = "dispatch_trigger.yml"
# The send step is named exactly this in dispatch_trigger.yml.
SEND_STEP_PREFIX = "Send briefing"

# A briefing counts as "already sent today" if EITHER holds:
#   * it went out within this many hours, or
#   * it went out earlier on the same IST calendar day.
# The union matters because this repo's cron has fired up to 9h29m late: a
# plain 6-hour window would treat an 08:00 briefing as "not today" when the
# backup cron ran at 16:11 IST and would deliver a duplicate. 12h covers every
# delay seen so far, and the same-day rule covers an arbitrarily late run.
SENT_WINDOW_HOURS = 12


def log(message=""):
    print(message, flush=True)


def write_output(**values):
    """Expose decisions to the workflow through GITHUB_OUTPUT."""
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            for key, value in values.items():
                handle.write(f"{key}={value}\n")
    except OSError as exc:
        log(f"Warning: could not write GITHUB_OUTPUT ({exc}).")


def now_utc():
    """Single clock entry point, so tests can freeze time."""
    return datetime.now(timezone.utc)


def to_ist(moment):
    return moment.astimezone(IST)


def parse_timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def api_get(path, token):
    """GET the GitHub API. Returns None when it is not usable."""
    if not token:
        return None
    request = urllib.request.Request(
        f"https://api.github.com{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "marketing-science-agent",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        log(f"  GitHub API {path} -> HTTP {exc.code} ({exc.reason}).")
    except Exception as exc:  # noqa: BLE001 - never let a guard break delivery
        log(f"  GitHub API {path} failed ({type(exc).__name__}: {exc}).")
    return None


def step_sent_briefing(run_id, token, repo):
    """True only when a full briefing send step completed successfully."""
    payload = api_get(f"/repos/{repo}/actions/runs/{run_id}/jobs", token)
    if not payload:
        return False
    for job in payload.get("jobs", []):
        for step in job.get("steps", []):
            if (
                (str(step.get("name", "")).startswith(SEND_STEP_PREFIX)
                 or step.get("name") == "Run Marketing Science Agent (run)")
                and step.get("conclusion") == "success"
            ):
                return True
    return False


def delivered_recently(repo, token, run_id):
    """Return (True, description) if a briefing already went out recently.

    Fails *open* (returns False) when the API is unavailable: a possibly
    duplicate message is better than a silently missing one.
    """
    if not token:
        log("  No GITHUB_TOKEN: cannot check history, assuming nothing sent.")
        return False, ""

    now = now_utc()
    cutoff = now - timedelta(hours=SENT_WINDOW_HOURS)
    today_ist = to_ist(now).date()
    for workflow in (SCHEDULED_WORKFLOW, DISPATCH_WORKFLOW):
        payload = api_get(
            f"/repos/{repo}/actions/workflows/{workflow}/runs?per_page=20", token
        )
        if not payload:
            log(f"  Could not list runs for {workflow}; assuming nothing sent.")
            log("  WARNING: fail-open behavior — briefings may duplicate if API is down.")
            return False, ""
        for run in payload.get("workflow_runs", []):
            if str(run.get("id")) == str(run_id):
                continue
            if run.get("conclusion") != "success":
                continue
            try:
                created = parse_timestamp(run["created_at"])
            except (KeyError, ValueError):
                continue
            if created < cutoff and to_ist(created).date() != today_ist:
                continue
            if not step_sent_briefing(
                run["id"], token, repo
            ):
                continue
            when = to_ist(created).strftime("%H:%M IST")
            return True, f"{workflow} run #{run.get('run_number')} at {when}"
    return False, ""


def in_window(now_ist, target_minutes, tolerance_minutes):
    """True if now is within +/- tolerance of the target time (IST)."""
    now_minutes = now_ist.hour * 60 + now_ist.minute
    delta = abs(now_minutes - target_minutes)
    delta = min(delta, 24 * 60 - delta)  # wrap around midnight
    return delta <= tolerance_minutes, delta


def env_int(name, default):
    raw = os.environ.get(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        log(f"Warning: {name}={raw!r} is not a number; using {default}.")
        return default


def decide_dispatch(now_ist):
    """Gate for the external trigger."""
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    force = os.environ.get("FORCE", "").strip().lower() in {"1", "true", "yes"}
    force_message = os.environ.get("FORCE_MESSAGE", "").strip().lower() == "yes"
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")

    expected = os.environ.get("TRIGGER_TOKEN", "").strip()
    supplied = os.environ.get("EVENT_TOKEN", "").strip()

    # 1. Shared token. Enforced only for repository_dispatch: a manual
    #    workflow_dispatch already requires repo write access, and GitHub sends
    #    no client_payload there, so checking it would block legitimate runs.
    if event == "repository_dispatch":
        if not expected:
            log("  TRIGGER_TOKEN secret is not set; the trigger is UNPROTECTED.")
            log("  Set it in Settings -> Secrets and variables -> Actions to lock it.")
        elif not supplied:
            return False, "trigger token missing from the dispatch payload"
        elif not hmac.compare_digest(expected, supplied):
            return False, "trigger token does not match"
        else:
            log("  Trigger token verified.")
    elif expected:
        log("  Manual run (write access already required); token not checked.")

    # 2. Manual runs from the Actions tab may always force.
    if force and event == "workflow_dispatch":
        return True, "forced by a manual run"

    # 3. Delivery window around the 08:00 IST target.
    target = env_int("TRIGGER_TARGET_MINUTE", 8 * 60)
    tolerance = env_int("TRIGGER_WINDOW_MINUTES", 45)
    ok, delta = in_window(now_ist, target, tolerance)
    if not ok:
        return (
            False,
            f"outside the delivery window: {now_ist.strftime('%H:%M IST')} is "
            f"{delta} minutes from the {target // 60:02d}:{target % 60:02d} IST "
            f"target (+/-{tolerance})",
        )
    log(f"  Inside the delivery window ({delta} minutes from target).")

    # 4. Once per day unless explicitly overridden.
    sent, when = delivered_recently(repo, token, os.environ.get("GITHUB_RUN_ID", ""))
    if sent and not force_message:
        return (
            False,
            f"already delivered today ({when}); set force_message=yes to send again",
        )
    if sent:
        log(f"  Already delivered ({when}) but force_message=yes; sending anyway.")
    return True, "on time and not yet delivered"


def decide_dedupe(now_ist):
    """Once-per-day guard for the scheduled workflow."""
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    if event != "schedule":
        return True, "manual run, always allowed"
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")
    sent, when = delivered_recently(repo, token, os.environ.get("GITHUB_RUN_ID", ""))
    if sent:
        return False, f"already delivered today ({when})"
    return True, "nothing sent yet today"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dispatch", action="store_true", help="gate the external trigger")
    group.add_argument(
        "--dedupe-only", action="store_true", help="once-per-day guard for the cron"
    )
    args = parser.parse_args()

    now_ist = to_ist(now_utc())
    log(f"Now: {now_ist.strftime('%Y-%m-%d %H:%M IST')}")
    log(f"Event: {os.environ.get('GITHUB_EVENT_NAME', '(none)')}"
        f" run {os.environ.get('GITHUB_RUN_ID', '(none)')}")

    if args.dispatch:
        should_run, reason = decide_dispatch(now_ist)
    else:
        should_run, reason = decide_dedupe(now_ist)

    log(f"Decision: {'SEND' if should_run else 'SKIP'} -- {reason}")
    write_output(
        should_run="true" if should_run else "false",
        reason=reason,
        ist_time=now_ist.strftime("%Y-%m-%d %H:%M IST"),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
