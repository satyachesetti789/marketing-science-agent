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

3. **Link your WhatsApp number:** in the Green-API console click *Get QR code*
   and scan it. Until you do, every send fails with `stateInstance:
   notAuthorized`, and the agent will tell you so explicitly.

4. Run it: **Actions → Daily Marketing Science Agent → Run workflow**.

## Reading a failed run

The agent prints a labelled stage for every step and exits non-zero with an
actionable message, also copied to the run's Summary page:

```
CONFIG ERROR (configuration): Missing secret 'TAVILY_API_KEY'. Add it in ...
FAILED (search):    Tavily usage limit or credit balance exhausted...
FAILED (summarise): Gemini API error 400: API key not valid...
FAILED (send):      WhatsApp instance '7105...' is in state 'notAuthorized'...
```

## Notes / gotchas

- **GitHub cron is UTC.** `30 2 * * *` = 08:00 IST. Scheduled runs can be
  delayed by a few minutes (occasionally longer) under load.
- **Scheduled workflows only fire on the default branch**, and GitHub disables
  schedules automatically after ~60 days of repository inactivity — re-enable
  from the Actions tab if the briefings stop.
- **The API token is part of the Green-API URL** (that is Green-API's design),
  so keep logs private and treat the token as a password.
- A successful run posts the brief to the run summary too, so you can read it
  without opening WhatsApp.

## Local run

```bash
pip install -r requirements.txt
export TAVILY_API_KEY=... GEMINI_API_KEY=... WHATSAPP_PHONE=...
export GREEN_ID_INSTANCE=... GREEN_API_TOKEN=...
python agent.py
```
