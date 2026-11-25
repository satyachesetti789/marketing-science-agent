from datetime import datetime
import os
import time
import urllib.parse
from google import genai
import requests
from tavily import TavilyClient

# 1. LOAD & VALIDATE SECRET KEYS
required_secrets = [
    "TAVILY_API_KEY",
    "GEMINI_API_KEY",
    "WHATSAPP_PHONE",
    "WHATSAPP_API_KEY",
]
for secret in required_secrets:
    if not os.environ.get(secret, "").strip():
        raise ValueError(
            f"Missing {secret}! Please check GitHub Settings -> Secrets and variables -> Actions."
        )

TAVILY_KEY = os.environ["TAVILY_API_KEY"].strip()
GEMINI_KEY = os.environ["GEMINI_API_KEY"].strip()
WHATSAPP_PHONE = (
    os.environ["WHATSAPP_PHONE"].strip().replace(" ", "").replace("-", "")
)
WHATSAPP_KEY = os.environ["WHATSAPP_API_KEY"].strip()

# 2. SEARCH ALL WEBSITES & LINKEDIN
print("Searching websites and LinkedIn for Marketing Science updates...")
tavily = TavilyClient(api_key=TAVILY_KEY)

# Search A: Marketing Science News, Journals & Blogs (Last 24 Hours)
web_news = tavily.search(
    query='"marketing science" OR "marketing mix modeling" OR "incrementality" OR "neuromarketing" OR "Ehrenberg-Bass" OR "advertising effectiveness"',
    search_depth="advanced",
    topic="news",
    days=1,
    max_results=5,
)

# Fallback if it's a quiet news day (e.g., Sunday)
if not web_news.get("results"):
    web_news = tavily.search(
        query='"marketing science" OR "marketing mix modeling" OR "marketing effectiveness" research',
        search_depth="advanced",
        max_results=5,
    )

# Search B: LinkedIn Posts & Pulse Articles
try:
    linkedin_posts = tavily.search(
        query='site:linkedin.com/posts OR site:linkedin.com/pulse ("marketing science" OR "marketing mix modeling" OR "incrementality" OR "brand building")',
        search_depth="advanced",
        time_range="day",
        max_results=5,
    )
    # Fallback to recent week if search engines haven't indexed today's LinkedIn posts yet
    if len(linkedin_posts.get("results", [])) < 2:
        linkedin_posts = tavily.search(
            query='site:linkedin.com/posts OR site:linkedin.com/pulse ("marketing science" OR "marketing mix modeling" OR "incrementality")',
            search_depth="advanced",
            time_range="week",
            max_results=5,
        )
except TypeError:
    linkedin_posts = tavily.search(
        query='site:linkedin.com/posts OR site:linkedin.com/pulse ("marketing science" OR "marketing mix modeling" OR "incrementality")',
        search_depth="advanced",
        max_results=5,
    )

raw_data = "WEB & RESEARCH ARTICLES:\n" + "\n".join(
    [
        f"- {r.get('title', 'Article')}: {r.get('content', '')} (Link: {r.get('url', '')})"
        for r in web_news.get("results", [])
    ]
)
raw_data += "\n\nLINKEDIN DISCUSSIONS:\n" + "\n".join(
    [
        f"- {r.get('content', '')} (Link: {r.get('url', '')})"
        for r in linkedin_posts.get("results", [])
    ]
)

# 3. SUMMARIZE WITH GOOGLE GEMINI
print("Creating morning summary with Gemini...")
client = genai.Client(api_key=GEMINI_KEY)

today_str = datetime.utcnow().strftime("%b %d")
prompt = f"""
You are an expert Marketing Science Analyst. Summarize the raw findings below into a sharp, high-value morning WhatsApp briefing.
STRICT RULE: Keep the ENTIRE output under 950 characters so it delivers cleanly in a single WhatsApp message.

Use this exact WhatsApp format (*bold* headings, short bullet points, direct URLs):

☕ *Marketing Science Daily ({today_str})*

🌐 *Top Web & Research:*
• [1 concise sentence insight] - [URL]
• [1 concise sentence insight] - [URL]

💼 *Trending on LinkedIn:*
• [1 concise sentence on what practitioners are debating] - [URL]
• [1 concise sentence insight] - [URL]

💡 *Takeaway:* [1 sharp, actionable sentence]

Raw Data:
{raw_data}
"""

response = client.models.generate_content(
    model="gemini-2.5-flash", contents=prompt
)
summary = response.text.strip()


# 4. SEND TO WHATSAPP (Via CallMeBot)
def send_whatsapp(text_chunk):
    encoded = urllib.parse.quote(text_chunk)
    url = f"https://api.callmebot.com/whatsapp.php?phone={WHATSAPP_PHONE}&text={encoded}&apikey={WHATSAPP_KEY}"
    resp = requests.get(url, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(
            f"WhatsApp failed (Status {resp.status_code}): {resp.text}"
        )


print("Sending to WhatsApp...")
# If summary is long, split safely so URL limits are never exceeded
if len(summary) <= 1100:
    send_whatsapp(summary)
else:
    midpoint = summary.rfind("\n", 0, 1000)
    if midpoint == -1:
        midpoint = 1000
    send_whatsapp(summary[:midpoint])
    time.sleep(5)
    send_whatsapp(summary[midpoint:].strip())

print("Success! Morning Marketing Science brief delivered to WhatsApp.")
