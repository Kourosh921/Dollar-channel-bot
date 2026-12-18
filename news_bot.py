import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import requests

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = os.getenv("CHANNEL_ID", "@dollariran5")
STATE_FILE = "news_state.json"
RSS_URL = "https://news.google.com/rss/search"
TIMEOUT = 25
MAX_AGE_HOURS = 168
MAX_HISTORY = 500

# Separate searches are more reliable than one long OR expression.
SEARCH_QUERIES = [
    "قیمت دلار ایران",
    "قیمت طلا و سکه ایران",
    "بیت کوین و ارز دیجیتال",
    "بازار ارز ایران",
    "اقتصاد ایران",
    "بازارهای جهانی اقتصاد",
    "قیمت تتر",
]


def clean_text(value):
    value = re.sub(r"<[^>]+>", "", value or "")
    return re.sub(r"\s+", " ", value).strip()


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, dict) else {"sent": []}
    except FileNotFoundError:
        return {"sent": []}


def get_news():
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=MAX_AGE_HOURS)
    articles_by_id = {}

    for query in SEARCH_QUERIES:
        try:
            response = requests.get(
                RSS_URL,
                params={
                    "q": f"{query} when:7d",
                    "hl": "fa",
                    "gl": "IR",
                    "ceid": "IR:fa",
                },
                headers={"User-Agent": "Mozilla/5.0 NabzDollarNewsBot/2.0"},
                timeout=TIMEOUT,
            )
            response.raise_for_status()
            root = ET.fromstring(response.content)
        except (requests.RequestException, ET.ParseError) as exc:
            print(f"RSS search failed for {query!r}: {exc}")
            continue

        for item in root.findall("./channel/item"):
            title = clean_text(item.findtext("title"))
            link = (item.findtext("link") or "").strip()
            guid = (item.findtext("guid") or link).strip()
            source_node = item.find("source")
            source = clean_text(source_node.text if source_node is not None else "")
            date_text = item.findtext("pubDate")

            if not title or not link or not guid or guid in articles_by_id:
                continue

            try:
                published = parsedate_to_datetime(date_text)
                if published.tzinfo is None:
                    published = published.replace(tzinfo=timezone.utc)
                published = published.astimezone(timezone.utc)
            except (TypeError, ValueError):
                continue

            if published < cutoff or published > now + timedelta(hours=1):
                continue

            host = urlparse(link).netloc.removeprefix("www.")
            articles_by_id[guid] = {
                "title": title,
                "link": link,
                "source": source or host or "Google News",
                "published": published,
                "id": guid,
            }

    articles = list(articles_by_id.values())
    articles.sort(key=lambda article: article["published"], reverse=True)
    print(f"Collected {len(articles)} recent articles from {len(SEARCH_QUERIES)} searches.")
    return articles


def send_news(articles):
    now = datetime.now(timezone.utc).astimezone(
        timezone(timedelta(hours=3, minutes=30))
    )
    lines = [
        "📰 ۵ خبر مهم بازار | نبض دلار",
        "━━━━━━━━━━━━━━━━",
    ]
    for index, article in enumerate(articles, 1):
        title = article["title"]
        if len(title) > 240:
            title = title[:237].rstrip() + "..."
        lines.extend([
            f"{index}. {title}",
            f"منبع: {article['source']}",
            article["link"],
            "",
        ])
    lines.extend([
        "━━━━━━━━━━━━━━━━",
        f"🕒 زمان انتشار: {now.strftime('%Y/%m/%d - %H:%M')} تهران",
        "📢 @dollariran5",
    ])

    response = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data={
            "chat_id": CHANNEL_ID,
            "text": chr(10).join(lines),
            "disable_web_page_preview": True,
        },
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API error: {result}")


def main():
    state = load_state()
    sent_ids = set(state.get("sent", []))
    all_articles = get_news()
    fresh = [
        article for article in all_articles
        if article["id"] not in sent_ids
    ][:5]

    if len(fresh) < 5:
        raise RuntimeError(
            f"Only {len(fresh)} new recent articles found after "
            f"{len(SEARCH_QUERIES)} searches; nothing was posted."
        )

    send_news(fresh)
    state["sent"] = (state.get("sent", []) + [a["id"] for a in fresh])[-MAX_HISTORY:]
    with open(STATE_FILE, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False, indent=2)
        file.write(chr(10))
    print("Published five fresh market news items successfully.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"NEWS BOT ERROR: {exc}", file=sys.stderr)
        raise
