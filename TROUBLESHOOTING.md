# Why the WhatsApp briefing stopped arriving

## Latest investigation — 2026-12-05

The scheduled runs on December 3, 4, and 5 all failed at **Run Marketing
Science Agent (run)**. Checkout, installation, and the required-secret gate
succeeded. The December 5 run is:
https://github.com/satyachesetti789/marketing-science-agent/actions/runs/47512075523

This confirms an agent-stage failure, but does **not** establish which upstream
API or WhatsApp operation failed. Detailed Actions logs redirect to hosts blocked
by the investigation sandbox. The Checks API exposes only exit code 1. Secret
listing is also forbidden to this integration; secret values were not accessed.
The older findings below are historical, not a diagnosis of these new failures.

Changes in this branch (applied 2026-12-15, branch arena/6b1a32e0-marketing-science-agent):

- Check that a successful run actually executed a full briefing send before
  using it to suppress future briefings. Diagnostics, short test messages and
  skipped runs are not delivery evidence.
- Require Green-API's `idMessage`, and distinguish API acceptance/queueing from
  actual delivery. A successful HTTP response alone is insufficient.
- Surface agent failures as GitHub error annotations, including the failing
  stage, so future investigations can read errors through the Checks API.
- Allow `test-send` with only the three WhatsApp secrets, independently of
  search and summarisation credentials.

### Finish the live diagnosis

In **Actions → Daily Marketing Science Agent → Run workflow**:

1. Choose `check` to test credentials, Tavily, Gemini, and WhatsApp instance
   authorization without sending a message. Inspect its failed checks and summary.
2. Choose `test-send` to bypass Tavily/Gemini and send one short message.
   If the instance is `notAuthorized`, relink it by scanning the QR code in
   the Green-API console. If the API accepts a message but it never arrives,
   inspect the outgoing queue/delivery status and recipient international number.
3. If the short message arrives but a full `run` fails, inspect the search or
   summarise error; WhatsApp transport is not the blocker for that test.

These branch changes need deployment before scheduled runs use them. No live WhatsApp test was performed from the sandbox (no API secrets and no network access to the messaging provider).

Deploy reminder: merge to main, verify test.yml passes, then run a manual run once to confirm the Dec 05-stage failures are resolved.

---

Date: 2026-12-01 · repo `satyachesetti789/marketing-science-agent`

## What the run history shows

| Run | Fired (UTC) | Result |
| --- | --- | --- |
| #11 | 2026-11-30 11:59 | **cancelled** after 15m17s (`exceeded the maximum execution time of 15m0s`) |
| #10 | 2026-11-29 10:46 | success (5m9s) |
| #9 | 2026-11-28 10:41 | success (9m38s) |
| #8 | 2026-11-27 11:07 | success (3m2s) |
| #7 | 2026-11-26 11:13 | success (1m47s) |

Two independent faults are visible:

1. **Yesterday's run hung and was killed**, so nothing was sent.
2. **Today's run never fired at all.** There is no run for 2026-12-01. The
   workflow is `active` and its cron (`30 2 * * *`) is intact, so this is
   GitHub's scheduler, not the code.

Note also that every scheduled run fires **~8 hours late** (cron is 02:30 UTC,
runs start 10:41–11:59 UTC). GitHub's scheduled queue is heavily delayed and
can drop events under load.

## Root cause of the hang (reproduced)

`agent.py` built its Gemini client with no `HttpOptions`:

```python
client = genai.Client(api_key=gemini_key)   # <-- no timeout
```

`google-genai` then defaults the timeout to `None` internally
(`_api_client.py`: `if 'timeout' not in args: args['timeout'] = None`). The
httpx client is built as `Timeout(timeout=None)` for
connect/read/write/pool, and because `HttpOptions.timeout` is unset the SDK
also passes no per-request timeout (`get_timeout_in_seconds(None) -> None`),
so a stalled response waits **forever**.

Passing `HttpOptions(timeout=...)` fixes it at the request level: the SDK
converts it to `HttpRequest.timeout` and hands it to httpx per call
(verified: `timeout=4000` became `HttpRequest.timeout = 4.0s`).

It gets worse: the SDK has its own implicit retry layer
(`_RETRY_ATTEMPTS = 5`, exponential backoff up to 60s, retrying 408/429/5xx)
on top of `agent.py`'s own 3 models × 3 attempts. A bad Gemini day therefore
multiplies into tens of minutes of silent waiting, blowing straight through
`timeout-minutes: 15`. GitHub kills the job, the log ends with a bare
`cancelled`, and there is no error to read.

### Reproduction

A local server that accepts the connection and never replies:

| Client | Result |
| --- | --- |
| `genai.Client(api_key=...)` (the old code) | **still hanging after 20s**, killed by the test harness |
| `genai.Client(..., http_options=HttpOptions(base_url=..., timeout=3000, retry_options=HttpRetryOptions(attempts=1)))` | `ReadTimeout` after **3.1s** |

## What was changed

`agent.py`
- **Per-request timeouts**: `HttpOptions(timeout=60_000,
  retry_options=HttpRetryOptions(attempts=1))` in `make_gemini_client()`.
  Verified on the real client: it raises `ReadTimeout` at the cap instead of
  hanging. SDK retries are disabled so the module's own loop owns them and
  logs each one.
- **Tavily timeout**: `timeout=25` on every search (its default is 60s; three
  searches could otherwise eat the budget).
- **`Deadline` budget**: `AGENT_DEADLINE_SECONDS` (default 780) reserves time
  per stage, so a slow API produces
  `Out of time during 'summarise': ...` instead of a silent cancellation.
- **`--check`** mode: verifies all five secrets, calls Tavily once, exercises
  every Gemini model, and reads `stateInstance` from Green-API. Sends nothing.
- **`--test-send`** mode: one short WhatsApp test message.
- Timeouts now appear in the failure text (previously a `ReadTimeout` was
  reported as an opaque SDK error).

`.github/workflows/morning_run.yml`
- `timeout-minutes: 20` with `AGENT_DEADLINE_SECONDS: '900'` so the agent
  always gets to explain itself before the job is killed.
- `workflow_dispatch` `mode` input (`run` / `check` / `test-send`).

`README.md`
- Step-by-step troubleshooting runbook + the modes table.

## What still needs doing (needs your secrets, not code)

1. Run **Actions → Run workflow → mode: `check`**. This is the fastest way to
   see which of Tavily / Gemini / Green-API is failing right now.
2. If `check` reports `stateInstance: notAuthorized`, re-scan the QR code in
   the Green-API console.
3. Then run mode `run` to send today's briefing.
4. **Scheduling**: for an 08:00 IST delivery that actually arrives near 08:00,
   move the job off GitHub's cron to an external scheduler with a reliable
   trigger (e.g. cron-job.org hitting the workflow-dispatch API), or accept
   that GitHub fires hours late. `workflow_dispatch` runs start immediately,
   which is also why the manual "Run workflow" button is the reliable path.

## Verified

- `python -m py_compile agent.py` passes.
- Stalled-endpoint test through the real `make_gemini_client()`:
  `ReadTimeout`; through `summarise()`: `AgentError` in 3.1s with a readable
  message (previously: hung until the harness killed it).
- `--check` with no secrets: 9 checks, all reported `FAIL`, exit path clean,
  no crash.
- `--check` with dummy secrets: network errors are caught per-check; one
  failure never aborts the rest of the report.
- Workflow YAML parses; `AGENT_MODE` expands to `--check` / `--test-send` /
  `--run`, all accepted by the arg parser.
