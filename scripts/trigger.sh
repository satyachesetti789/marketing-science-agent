#!/usr/bin/env bash
# Fire the punctual briefing trigger by hand.
# WARNING: GH_DISPATCH_TOKEN and TRIGGER_TOKEN are sensitive; avoid exposing
# them in process listings. Run in an isolated environment if possible.
#
# Useful for testing the external-scheduler path without waiting for 08:00 IST.
# It calls repository_dispatch, so the full token + window + once-per-day logic
# in scripts/verify_dispatch.py runs exactly as it will for the scheduler.
#
# Usage:
#   export GH_DISPATCH_TOKEN=github_pat_xxx        # fine-grained, Actions: write
#   export TRIGGER_TOKEN=some-long-random-string    # same value as the repo secret
#   ./scripts/trigger.sh
#
# Optional:
#   REPO_OWNER=... REPO_NAME=...   override the repository
#
# Note: outside 08:00 IST +/- TRIGGER_WINDOW_MINUTES the run will (correctly)
# decide to SKIP. That is the guard working, not a failure.

set -euo pipefail

REPO_OWNER="${REPO_OWNER:-satyachesetti789}"
REPO_NAME="${REPO_NAME:-marketing-science-agent}"

: "${GH_DISPATCH_TOKEN:?Set GH_DISPATCH_TOKEN to a token with Actions: write on this repo}"
: "${TRIGGER_TOKEN:?Set TRIGGER_TOKEN to the same value as the TRIGGER_TOKEN repository secret}"

echo "Dispatching morning-brief to ${REPO_OWNER}/${REPO_NAME}..."

# The token goes in the JSON body and is compared inside the run with
# hmac.compare_digest. It is never placed in the workflow file, which is
# visible to anyone who can read the repository.
body_file=$(mktemp)
python3 - "$TRIGGER_TOKEN" <<'PY' > "$body_file"
import json, sys
print(json.dumps({"event_type": "morning-brief",
                  "client_payload": {"token": sys.argv[1]}}))
PY

status=$(curl -sS -o /tmp/dispatch_response.txt -w '%{http_code}' \
  -X POST \
  -H "Accept: application/vnd.github+json" \
  -H "Authorization: Bearer ${GH_DISPATCH_TOKEN}" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  "https://api.github.com/repos/${REPO_OWNER}/${REPO_NAME}/dispatches" \
  -d "@$body_file")

if [ "$status" = "204" ]; then
  echo "Dispatched (HTTP 204). Watch it at:"
  echo "  https://github.com/${REPO_OWNER}/${REPO_NAME}/actions/workflows/dispatch_trigger.yml"
  echo
  echo "Check the run summary for the gating decision (SEND or SKIP + reason)."
else
  echo "Dispatch failed with HTTP ${status}:" >&2
  cat /tmp/dispatch_response.txt >&2
  echo >&2
  echo "404 usually means the token cannot see the repo (it is private) or it" >&2
  echo "lacks 'Actions: write'. 401 usually means the token is expired." >&2
  exit 1
fi
