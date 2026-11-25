"""Daily Marketing Science morning briefing.

Flow: Tavily search (web + LinkedIn) -> Gemini summary -> WhatsApp via Green-API.

Every stage logs what it is doing and fails with a message that says exactly
what to fix, so a failed GitHub Actions run is debuggable from the log alone.
"""

import os
import sys
import time
import traceback

import requests
from google import genai
from google.genai import errors as genai_errors
from tavily import (
    BadRequestError,
    InvalidAPIKeyError,
    MissingAPIKeyError,
    TavilyClient,
    UsageLimitExceededError,
)

# Primary model. Google retires model IDs roughly yearly, so the list below is
# used when the primary is busy (503/429) or no longer available (404).
MODEL = "gemini-3.8-flash"
MODEL_FALLBACKS = ["gemini-3.6-flash", "gemini-3.5-flash-lite"]

# Retries per model for transient errors (503 high demand, 429 rate limit).
MAX_ATTEMPTS = 3


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def log(message=""):
    """Print immediately so output is never lost when a run fails."""
    print(message, flush=True)


class ConfigError(RuntimeError):
    """A secret or setting is missing/invalid."""


class AgentError(RuntimeError):
    """A runtime step (search, summarise, send) failed."""


def get_secret(name):
    """Return a required environment variable or raise a fixable error."""
    value = os.environ.get(name)
    if value is None or not value.strip():
        raise ConfigError(
            f"Missing secret '{name}'. Add it in GitHub: "
            "Settings -> Secrets and variables -> Actions -> "
            "New repository secret, then re-run the workflow."
        )
    return value.strip()


def write_step_summary(text):
    """Publish the brief to the Actions run summary page, if available."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text.rstrip() + "\n")
    except OSError as exc:  # summary is a convenience, never fatal
        log(f"Warning: could not write step summary ({exc}).")


# --------------------------------------------------------------------------- #
# WhatsApp / Green-API
# --------------------------------------------------------------------------- #
def normalise_phone(phone):
    """Turn '+91 98765-43210' into '919876543210@c.us'."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) < 8:
        raise ConfigError(
            f"WHATSAPP_PHONE looks wrong ({len(digits)} digits). Use full "
            "international format without '+', e.g. 919876543210."
        )
    return f"{digits}@c.us"


def green_api_base_urls(id_instance):
    """Build candidate Green-API hosts, most specific first.

    The instance ID's first 4 digits select the API cluster, e.g. instance
    '7105123456' lives on https://7105.api.greenapi.com. An explicit
    GREEN_API_URL secret always wins because it is copied from the console.
    """
    urls = []

    explicit = os.environ.get("GREEN_API_URL", "").strip()
    if explicit:
        urls.append(explicit.rstrip("/"))

    prefix = "".join(ch for ch in id_instance if ch.isdigit())[:4]
    if len(prefix) == 4:
        urls.append(f"https://{prefix}.api.greenapi.com")

    # Cluster-agnostic fallbacks.
    urls.append("https://api.greenapi.com")

    seen, unique = set(), []
    for url in urls:
        if url not in seen:
            seen.add(url)
            unique.append(url)
    return unique


def check_instance_state(base_url, id_instance, api_token):
    """Ask Green-API whether the instance is linked to WhatsApp.

    Gives an actionable error instead of a generic send failure when the
    instance has never had its QR code scanned.
    """
    url = f"{base_url}/waInstance{id_instance}/getStateInstance/{api_token}"
    try:
        res = requests.get(url, timeout=20)
    except requests.RequestException as exc:
        log(f"  state check at {base_url} could not connect ({exc}); continuing.")
        return None

    if res.status_code != 200:
        log(f"  state check at {base_url} returned HTTP {res.status_code}.")
        return None

    try:
        state = res.json().get("stateInstance")
    except ValueError:
        return None

    log(f"  instance state at {base_url}: {state}")
    if state and state != "authorized":
        raise AgentError(
            f"WhatsApp instance '{id_instance}' is in state '{state}', not "
            "'authorized'. Open the Green-API console, click 'Get QR code' and "
            "scan it with the phone that owns the number."
        )
    return state


def send_whatsapp(id_instance, api_token, phone, message):
    chat_id = normalise_phone(phone)
    log(f"Sending to WhatsApp chat {chat_id} ({len(message)} characters)...")

    attempts = []
    for base_url in green_api_base_urls(id_instance):
        log(f"Trying Green-API host: {base_url}")
        try:
            check_instance_state(base_url, id_instance, api_token)
            res = requests.post(
                f"{base_url}/waInstance{id_instance}/sendMessage/{api_token}",
                json={"chatId": chat_id, "message": message},
                timeout=30,
            )
            if res.status_code == 200:
                log(f"SUCCESS: WhatsApp message sent to {chat_id}.")
                return
            attempts.append(f"{base_url} -> HTTP {res.status_code}: {res.text[:300]}")
            log(f"  failed: HTTP {res.status_code} {res.text[:300]}")
        except requests.RequestException as exc:
            attempts.append(f"{base_url} -> connection error: {exc}")
            log(f"  connection error: {exc}")

    raise AgentError(
        "Could not send the WhatsApp message. Attempts:\n  "
        + "\n  ".join(attempts)
        + "\nCheck GREEN_ID_INSTANCE, GREEN_API_TOKEN and WHATSAPP_PHONE. "
        "If your console shows a different apiUrl, save it as GREEN_API_URL."
    )


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #
def gather_research(tavily):
    log("Searching the web for marketing science news...")
    try:
        web_news = tavily.search(
            query='"marketing science" OR "marketing mix modeling" OR "incrementality" '
            'OR "neuromarketing" OR "Ehrenberg-Bass" OR "brand effectiveness"',
            search_depth="advanced",
            topic="news",
            days=2,
            max_results=5,
        )

        log("Searching LinkedIn posts and articles...")
        linkedin_posts = tavily.search(
            query="site:linkedin.com/posts OR site:linkedin.com/pulse "
            '("marketing science" OR "marketing mix modeling" '
            'OR "marketing effectiveness" OR "attribution")',
            search_depth="advanced",
            time_range="day",
            max_results=5,
        )

        if not linkedin_posts.get("results"):
            log("No LinkedIn results in the last day; widening to a week.")
            linkedin_posts = tavily.search(
                query='site:linkedin.com/posts ("marketing science" '
                'OR "marketing mix modeling" OR "marketing effectiveness")',
                search_depth="advanced",
                time_range="week",
                max_results=5,
            )
    except (InvalidAPIKeyError, MissingAPIKeyError):
        raise ConfigError(
            "Tavily rejected the API key. Re-copy it from "
            "https://app.tavily.com into the TAVILY_API_KEY secret."
        )
    except UsageLimitExceededError:
        raise AgentError(
            "Tavily usage limit or credit balance exhausted. Check the plan at "
            "https://app.tavily.com."
        )
    except BadRequestError as exc:
        raise AgentError(f"Tavily rejected the search request: {exc}")
    except Exception as exc:  # noqa: BLE001 - any SDK/transport error
        raise AgentError(
            f"Tavily search failed ({type(exc).__name__}: {exc}). Check that "
            "api.tavily.com is reachable and the key is valid."
        )

    web_results = web_news.get("results", [])
    linkedin_results = linkedin_posts.get("results", [])
    log(f"Found {len(web_results)} web and {len(linkedin_results)} LinkedIn results.")
    if not web_results and not linkedin_results:
        raise AgentError(
            "Both searches returned zero results. Check that TAVILY_API_KEY is "
            "valid and has remaining credits."
        )

    raw_data = "=== WEB & RESEARCH ARTICLES ===\n"
    for item in web_results:
        raw_data += (
            f"- Title: {item.get('title')}\n"
            f"  Content: {item.get('content')}\n"
            f"  URL: {item.get('url')}\n\n"
        )

    raw_data += "=== LINKEDIN DISCUSSIONS ===\n"
    for item in linkedin_results:
        raw_data += f"- Post: {item.get('content')}\n  URL: {item.get('url')}\n\n"
    return raw_data


def build_prompt(raw_data):
    return f"""You are an expert Marketing Science Analyst. Turn the raw data below into a sharp, daily morning WhatsApp briefing.

Rules:
- Keep it concise and easy to read on a phone in 1 minute.
- Use single asterisks for *bold* text (WhatsApp style), NOT double asterisks.
- Focus strictly on concrete marketing science insights (MMM, incrementality, behavioral science, ad effectiveness, research).
- Include the direct URL for each point.

Exact Format:
\u2615 *Morning Marketing Science Brief*

\U0001f310 *Web & Research*
\u2022 *[Short Topic]:* [1 concise sentence takeaway] [URL]
\u2022 *[Short Topic]:* [1 concise sentence takeaway] [URL]

\U0001f4bc *LinkedIn Pulse*
\u2022 [1 concise sentence on what practitioners are discussing] [URL]
\u2022 [1 concise sentence on a framework or study shared] [URL]

\U0001f4a1 *Actionable Takeaway*
[1 sentence on how to apply this today]

Data:
{raw_data}
"""


def call_gemini(client, prompt):
    """Call Gemini, retrying transient errors and falling back to other models."""
    problems = []

    for model_name in [MODEL, *MODEL_FALLBACKS]:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = client.models.generate_content(
                    model=model_name, contents=prompt
                )
                if model_name != MODEL:
                    log(f"  Used fallback model: {model_name}")
                return response
            except genai_errors.APIError as exc:
                code = getattr(exc, "code", None)
                message = getattr(exc, "message", exc)
                problems.append(f"{model_name} (try {attempt}): {code} {message}")
                transient = code == 429 or (isinstance(code, int) and 500 <= code < 600)
                if transient and attempt < MAX_ATTEMPTS:
                    wait = 2**attempt
                    log(f"  {model_name} busy ({code}); retrying in {wait}s...")
                    time.sleep(wait)
                    continue
                log(f"  {model_name} failed ({code}); moving on.")
                break
            except Exception as exc:  # noqa: BLE001 - any SDK/transport error
                problems.append(f"{model_name}: {type(exc).__name__}: {exc}")
                log(f"  {model_name} error ({type(exc).__name__}); moving on.")
                break

    raise AgentError(
        "Gemini failed on every model. Last errors: "
        + " | ".join(problems[-3:])
        + ". Check GEMINI_API_KEY and your quota. A 503 means Google was busy: "
        "just re-run the workflow."
    )


def summarise(gemini_key, raw_data):
    log(f"Summarising with Gemini ({MODEL})...")
    client = genai.Client(api_key=gemini_key)
    response = call_gemini(client, build_prompt(raw_data))

    summary = (response.text or "").strip().replace("**", "*")
    if not summary:
        raise AgentError(
            "Gemini returned an empty response (often a safety block or an "
            "unavailable model). Check GEMINI_API_KEY."
        )
    return summary


def main():
    stage = "configuration"
    try:
        tavily_key = get_secret("TAVILY_API_KEY")
        gemini_key = get_secret("GEMINI_API_KEY")
        whatsapp_phone = get_secret("WHATSAPP_PHONE")
        green_id = get_secret("GREEN_ID_INSTANCE")
        green_token = get_secret("GREEN_API_TOKEN")
        log("All 5 required secrets loaded.")

        stage = "search"
        raw_data = gather_research(TavilyClient(api_key=tavily_key))

        stage = "summarise"
        summary = summarise(gemini_key, raw_data)
        log(
            "\n----- Generated briefing -----\n"
            + summary
            + "\n------------------------------"
        )

        write_step_summary("### Morning Marketing Science Brief\n\n" + summary)

        stage = "send"
        send_whatsapp(green_id, green_token, whatsapp_phone, summary)
        log("Done.")
        return 0

    except ConfigError as exc:
        log(f"CONFIG ERROR ({stage}): {exc}")
        write_step_summary(f"### Run failed: configuration\n\n{exc}")
        return 1
    except AgentError as exc:
        log(f"FAILED ({stage}): {exc}")
        write_step_summary(f"### Run failed: {stage}\n\n```\n{exc}\n```")
        return 1
    except Exception as exc:  # noqa: BLE001 - last resort: keep traceback
        log(f"UNEXPECTED ERROR ({stage}): {type(exc).__name__}: {exc}")
        traceback.print_exc()
        write_step_summary(f"### Run failed: {stage}\n\n`{type(exc).__name__}: {exc}`")
        return 1


if __name__ == "__main__":
    sys.exit(main())
