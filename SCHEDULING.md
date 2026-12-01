# Getting the briefing at 08:00 IST — reliably

## Why the cron alone cannot do it

The workflow's schedule is already correct: `30 2 * * *` is 08:00 IST
(India is UTC+5:30 with no DST, so it never shifts). The problem is that
**GitHub's `schedule:` is best-effort**. It runs on a shared queue and is
routinely delayed, and sometimes dropped.

Actual history from this repo:

| Cron target | Actually started | Delay | Arrived (IST) |
| --- | --- | --- | --- |
| 02:30 UTC | — | never fired | — |
| 02:30 UTC | 10:41 UTC | +8h11m | 16:11 |
| 02:30 UTC | 10:46 UTC | +8h16m | 16:16 |
| 02:30 UTC | 11:07 UTC | +8h37m | 16:37 |
| 02:30 UTC | 11:13 UTC | +8h43m | 16:43 |
| 02:30 UTC | 11:59 UTC | +9h29m | 17:29 (then cancelled) |

No cron expression fixes this. So the punctual trigger lives outside GitHub.

## How it is wired now

```
External scheduler ──POST──> repository_dispatch ──> dispatch_trigger.yml
   (02:30 UTC / 08:00 IST)                              │
                                                        ├─ verify token
                                                        ├─ delivery window (08:00 ±45m)
                                                        ├─ already sent today?
                                                        └─ send WhatsApp briefing

GitHub cron ──> morning_run.yml (backup, 8-9h late)
                    └─ skip if a briefing already went out today
```

The two workflows share the concurrency group `daily-marketing-science`, so
they run one at a time and cannot both send.

Everything is fail-open: if the GitHub API is unreachable, the "already sent?"
check returns False and the briefing is **sent** rather than silently dropped.

## Setup (10 minutes, one time)

### 1. Add the `TRIGGER_TOKEN` secret

This is a shared password between your scheduler and the workflow. It is
compared inside the run, because the workflow file is readable by anyone who
can see the repo — the secret must never appear in the file.

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

GitHub → Settings → Secrets and variables → Actions → *New repository secret*
→ name `TRIGGER_TOKEN`, paste the value.

Optional but recommended: also set `TRIGGER_WINDOW_MINUTES` as a **repository
variable** (Settings → Secrets and variables → Actions → *Variables*) to change
the ±45 minute window; the default is fine for most people.

> Without `TRIGGER_TOKEN` the trigger still works, but it is **unprotected** —
> anyone who can call the dispatch API on the repo can send you a briefing.
> The run log warns about this.

### 2. Create a fine-grained token for the scheduler

GitHub → Settings → Developer settings → *Fine-grained tokens* → *Generate new token*:

- **Repository access:** only `marketing-science-agent`
- **Permissions:** `Actions: Read and write` (nothing else)
- **Expiration:** 1 year — put a reminder to rotate it

### 3. Points the scheduler at the dispatch API

Sign up at [cron-job.org](https://cron-job.org) (free) and create a job:

| Field | Value |
| --- | --- |
| URL | `https://api.github.com/repos/satyachesetti789/marketing-science-agent/dispatches` |
| Method | `POST` |
| Schedule | **02:30 UTC daily** (in the UI, pick UTC and set 02:30) |
| Headers | `Authorization: Bearer <the fine-grained token>`<br>`Accept: application/vnd.github+json`<br>`X-GitHub-Api-Version: 2022-11-28`<br>`Content-Type: application/json` |
| Body | `{"event_type":"morning-brief","client_payload":{"token":"<TRIGGER_TOKEN>"}}` |

A successful call returns **HTTP 204** with no body.

> **Why `repository_dispatch` and not `workflow_dispatch`?** A `workflow_dispatch`
> call needs a full classic `workflow`-scoped PAT *and* has to POST a `ref` in
> the body; the `repository_dispatch` endpoint accepts a fine-grained
> `Actions: write` token, which is far less dangerous if it leaks.

**Alternative if you do not want a third-party service:** any machine you
already run can do it with cron:

```cron
30 2 * * * GH_DISPATCH_TOKEN=... TRIGGER_TOKEN=... /path/to/scripts/trigger.sh
```

## Testing it right now

Do not wait for 08:00 IST. From the Actions tab:

**Actions → Dispatch Trigger (08:00 IST, punctual) → Run workflow → force: `yes`**

That runs the entire path — checkout, token check, distinct send step — and
delivers a briefing immediately. `force=yes` skips the time window and the
duplicate check.

To send a second copy on the same day you also need `force_message: yes`.

To exercise the *scheduler* path (including the token check), use
`scripts/trigger.sh`; it will SKIP outside the window unless your scheduler is
configured to fire at 02:30 UTC.

## Verifying it worked

Each run writes a short summary on its Summary page:

```
Decision: true
Reason: on time and not yet delivered
Trigger time: 2026-12-02 08:00 IST
Event: repository_dispatch
```

If you see `SKIP` with `outside the delivery window`, the scheduler is firing at
the wrong time (check its timezone — it must send at **02:30 UTC**), or your
cron-job.org job is set to the wrong hour.

If you see `SKIP` with `already delivered today`, the guard is working: a
briefing already went out.

## What to do if a message goes missing

1. **Actions → Dispatch Trigger** — was there a run at 02:30 UTC, and did it
   `SEND` or `SKIP`? The reason is in the summary.
2. **No run at all** — the scheduler did not call GitHub. Check the job history
   at cron-job.org (it shows the HTTP status for every call) and that the token
   has not expired.
3. **Run failed** — read the failing step; the agent names the exact problem
   (`FAILED (send): ...`, `CONFIG ERROR ...`).
4. **Unsure whether the pipeline itself is healthy** — run `morning_run.yml`
   with mode `check`; it validates every secret and API without sending.
