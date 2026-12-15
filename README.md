# marketing-science-agent

A GitHub Actions agent that runs every morning at **08:00 IST** and sends a
Marketing Science briefing to your WhatsApp.

**Pipeline:** Tavily search (web news + LinkedIn) → Gemini summary → WhatsApp
via Green-API.

## Setup

1. **Add the 5 repository secrets** — Settings → Secrets and variables →
   Actions → *New repository secret*:

   | Secret | Where to get it |
   | --- | --- |
   | `TAVILY_API_KEY` | https://app.tavily.com (starts with `tvly-`) |
   | `GEMINI_API_KEY` | https://aistudio.google.com/apikey |
   | `WHATSAPP_PHONE` | Recipient in international format, e.g. `919876543210` |
   | `GREEN_ID_INSTANCE` | Green-API console → instance card → `idInstance` (e.g. `7105123456`) |
   | `GREEN_API_TOKEN` | Green-API console → instance card → `apiTokenInstance` |

2. **Optional:** `GREEN_API_URL` — the exact `apiUrl` shown in your Green-API
   console (e.g. `https://7105.api.greenapi.com`). If omitted, the agent derives
   it from the first 4 digits of the instance ID and falls back through the
   known clusters.

3. **Optional, for punctual delivery:** `TRIGGER_TOKEN` — a shared password
   used by the external scheduler (see [SCHEDULING.md](SCHEDULING.md)). Also
   set the `TRIGGER_WINDOW_MINUTES` repository *variable* to change the
   ±45 minute window. Skipping this leaves the dispatch endpoint unprotected.

4. **Link your WhatsApp number:** in the Green-API console click *Get QR code*
   and scan it. Until you do, every send fails with `stateInstance:
   notAuthorized`, and the agent will tell you so explicitly.

5. Run it: **Actions → Daily Marketing Science Agent → Run workflow**.
   The `mode` picker controls what happens:

   | mode | what it does | sends WhatsApp? |
   | --- | --- | --- |
   | `run` | the full morning briefing (same as the 08:00 schedule) | yes |
   | `check` | validates every secret and calls Tavily, Gemini and Green-API once | **no** |
   | `test-send` | sends one short "delivery works" message | yes (one only) |

   Use `check` first when a briefing stops arriving: it names the exact failing
   secret or API without spending a briefing.

## Reading a failed run

The agent prints a labelled stage for every step and exits non-zero with an
actionable message, also copied to the run's Summary page:

```
CONFIG ERROR (configuration): Missing secret 'TAVILY_API_KEY'. Add it in ...
FAILED (search):    Tavily usage limit or credit balance exhausted...
FAILED (summarise): Gemini API error 400: API key not valid...
FAILED (send):      WhatsApp instance '7105...' is in state 'notAuthorized'...
```

## Timing: why 08:00 IST needs an external trigger

The cron is already 08:00 IST (`30 2 * * *`), but GitHub's scheduler has been
running it **8-9 hours late** and sometimes not at all. The punctual path is
therefore a small external scheduler calling the `Dispatch Trigger` workflow at
02:30 UTC, with the cron kept as a deduplicated backup.

**See [SCHEDULING.md](SCHEDULING.md) for the setup (one 10-minute, one-time
job) and for how to test it without waiting until morning.**

| Workflow | Role |
| --- | --- |
| `dispatch_trigger.yml` | punctual trigger from the external scheduler; enforces the trigger token, the 08:00 ±45m window and one send per day |
| `morning_run.yml` | backup cron; sends only if nothing went out today (last 12h, or earlier the same IST day) |

## Troubleshooting: the briefing stopped arriving

Work through this in order; each step is one click in the Actions tab.

1. **Is there a run at all?** Actions → *Daily Marketing Science Agent* →
   run history. Scheduled runs are notoriously late under GitHub load; a
   timestamp of `02:30 UTC` may actually fire hours later or, rarely, be
   dropped. **No run for today** means nothing in this repo is broken — press
   *Run workflow* with mode `run` to send it manually.
2. **Did the run get cancelled at the 15/20-minute limit?** A bare
   `cancelled` with `The job has exceeded the maximum execution time` used to
   mean a stalled API request (the Gemini client defaulted to *no timeout*).
   `agent.py` now caps every request and enforces its own deadline, so this
   should surface as a plain error instead.
3. **Did a step fail?** Read the failing step's log. Every failure is printed
   as `CONFIG ERROR (...)` or `FAILED (stage): ...` with the fix in the
   message, and is copied to the run's Summary page.
4. **Secrets intact?** Repository secrets are not visible after saving; if one
   was rotated or the Green-API instance was re-created, the instance ID and
   token change. Run mode `check` to verify all five.
5. **WhatsApp still linked?** Green-API drops the link if the phone is offline
   too long, logged out, or WhatsApp Web sessions were cleared. The console
   will show `notAuthorized`; re-scan the QR code. Mode `check` reports it.
6. **Green-API balance/plan expired?** Sends then fail with an HTTP error body;
   `check` shows it.
7. **Nothing obvious?** Run mode `test-send`. If that arrives, delivery works
   and the problem is upstream (search/summarise). If it does not, the problem
   is Green-API or the recipient number.

### Running tests locally

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

CI runs these on every push via `.github/workflows/test.yml`.

### Never silence the errors

A failed run is far better than a silent one. Do not add `|| true` or
`continue-on-error` to the agent step — that turns a real failure into a green
checkmark and makes the next outage much harder to diagnose.

## Notes / gotchas

- **GitHub cron is UTC.** `30 2 * * *` = 08:00 IST. In practice it has been
  delayed by *hours* and occasionally dropped, which is why the punctual path
  moved to an external trigger — see [SCHEDULING.md](SCHEDULING.md).
- **Scheduled workflows only fire on the default branch**, and GitHub disables
  schedules automatically after ~60 days of repository inactivity — re-enable
  from the Actions tab if the briefings stop.
- **The API token is part of the Green-API URL** (that is Green-API's design),
  so keep logs private and treat the token as a password.
- A successful run posts the brief to the run summary too, so you can read it
  without opening WhatsApp.
- **Timeouts are explicit.** `GEMINI_TIMEOUT_MS` (60s per request) and
  `TAVILY_TIMEOUT_S` (25s) live in `agent.py`; the whole run is capped by
  `AGENT_DEADLINE_SECONDS` (900) in the workflow. Keep that below
  `timeout-minutes` so a slow API reports an error instead of being killed.

## Local run

```bash
pip install -r requirements.txt
export TAVILY_API_KEY=... GEMINI_API_KEY=... WHATSAPP_PHONE=...
export GREEN_ID_INSTANCE=... GREEN_API_TOKEN=...

python agent.py --check      # diagnose everything, sends nothing
python agent.py --test-send  # one short test message
python agent.py              # the full briefing
```
