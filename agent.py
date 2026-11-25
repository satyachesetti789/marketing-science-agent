import os
import sys
from google import genai
import requests
from tavily import TavilyClient


def get_secret(name):
    val = os.environ.get(name)
    if not val:
        print(
            f"ERROR: Missing '{name}'. Add it in GitHub Settings -> Secrets -> Actions."
        )
        sys.exit(1)
    return val.strip()


def send_whatsapp_green_api(id_instance, api_token, phone, message):
    # Clean phone number to digits only (e.g., +91 98765-43210 -> 919876543210@c.us)
    clean_phone = "".join(filter(str.isdigit, phone))
    chat_id = f"{clean_phone}@c.us"

    # Automatically route to the right Green-API server cluster
    prefix = id_instance[:4]
    candidate_urls = [
        f"https://{prefix}.api.greenapi.com",
        f"https://{prefix}.api.green-api.com",
        "https://api.green-api.com",
    ]

    last_error = ""
    for base_url in candidate_urls:
        url = f"{base_url}/waInstance{id_instance}/sendMessage/{api_token}"
        try:
            res = requests.post(
                url,
                json={"chatId": chat_id, "message": message},
                timeout=30,
            )
            if res.status_code == 200:
                print(
                    f"SUCCESS! Sent to WhatsApp ({chat_id}). Response: {res.text}"
                )
                return
            last_error = f"{res.status_code} - {res.text}"
        except requests.RequestException as e:
            last_error = str(e)

    print(f"ERROR sending to WhatsApp: {last_error}")
    sys.exit(1)


def main():
    # 1. Load Secret Keys
    tavily_key = get_secret("TAVILY_API_KEY")
    gemini_key = get_secret("GEMINI_API_KEY")
    whatsapp_phone = get_secret("WHATSAPP_PHONE")
    green_id = get_secret("GREEN_ID_INSTANCE")
    green_token = get_secret("GREEN_API_TOKEN")

    # 2. Search Websites & LinkedIn
    print("Searching websites and LinkedIn for Marketing Science updates...")
    tavily = TavilyClient(api_key=tavily_key)

    web_news = tavily.search(
        query='"marketing science" OR "marketing mix modeling" OR "incrementality" OR "neuromarketing" OR "Ehrenberg-Bass" OR "brand effectiveness"',
        search_depth="advanced",
        topic="news",
        days=2,
        max_results=5,
    )

    linkedin_posts = tavily.search(
        query='site:linkedin.com/posts OR site:linkedin.com/pulse ("marketing science" OR "marketing mix modeling" OR "marketing effectiveness" OR "attribution")',
        search_depth="advanced",
        time_range="day",
        max_results=5,
    )

    if not linkedin_posts.get("results"):
        linkedin_posts = tavily.search(
            query='site:linkedin.com/posts ("marketing science" OR "marketing mix modeling" OR "marketing effectiveness")',
            search_depth="advanced",
            time_range="week",
            max_results=5,
        )

    raw_data = "=== WEB & RESEARCH ARTICLES ===\n"
    for r in web_news.get("results", []):
        raw_data += f"- Title: {r.get('title')}\n  Content: {r.get('content')}\n  URL: {r.get('url')}\n\n"

    raw_data += "=== LINKEDIN DISCUSSIONS ===\n"
    for r in linkedin_posts.get("results", []):
        raw_data += f"- Post: {r.get('content')}\n  URL: {r.get('url')}\n\n"

    # 3. Summarize with Google Gemini
    print("Summarizing insights with Gemini...")
    client = genai.Client(api_key=gemini_key)

    prompt = f"""You are an expert Marketing Science Analyst. Turn the raw data below into a sharp, daily morning WhatsApp briefing.

Rules:
- Keep it concise and easy to read on a phone in 1 minute.
- Use single asterisks for *bold* text (WhatsApp style), NOT double asterisks.
- Focus strictly on concrete marketing science insights (MMM, incrementality, behavioral science, ad effectiveness, research).
- Include the direct URL for each point.

Exact Format:
☕ *Morning Marketing Science Brief*

🌐 *Web & Research*
• *[Short Topic]:* [1 concise sentence takeaway] [URL]
• *[Short Topic]:* [1 concise sentence takeaway] [URL]

💼 *LinkedIn Pulse*
• [1 concise sentence on what practitioners are discussing] [URL]
• [1 concise sentence on a framework or study shared] [URL]

💡 *Actionable Takeaway*
[1 sentence on how to apply this today]

Data:
{raw_data}
"""

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
    )

    summary = (response.text or "").strip().replace("**", "*")
    print("Generated Summary:\n", summary)

    # 4. Send to WhatsApp via Green-API
    print("Sending message to WhatsApp...")
    send_whatsapp_green_api(green_id, green_token, whatsapp_phone, summary)


if __name__ == "__main__":
    main()
