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
MAX_AGE_HOURS = 72
MAX_HISTORY = 500

TOPICS = 'دلار OR ارز OR طلا OR سکه OR بیت کوین OR رمزارز OR اقتصاد ایران OR بازار جهانی'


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
    response = requests.get(
        RSS_URL,
        params={
            "q": f"({TOPICS}) when:3d",
            "hl": "fa",
            "gl": "IR",
            "ceid": "IR:fa",
        },
        headers={"User-Agent": "NabzDollarNewsBot/1.0"},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    root = ET.fromstring(response.content)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=MAX_AGE_HOURS)
    articles = []
    seen = set()

    for item in root.findall("./channel/item"):
        title = clean_text(item.findtext("title"))
        link = (item.findtext("link") or "").strip()
        guid = (item.findtext("guid") or link).strip()
        source_node = item.find("source")
        source = clean_text(source_node.text if source_node is not None else "")
        date_text = item.findtext("pubDate")

        if not title or not link or not guid or guid in seen:
            continue
        seen.add(guid)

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
        articles.append({
            "title": title,
            "link": link,
            "source": source or host or "Google News",
            "published": published,
            "id": guid,
        })

    articles.sort(key=lambda article: article["published"], reverse=True)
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
        source = article["source"]
        lines.extend([
            f"{index}. {title}",
            f"منبع: {source}",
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
            "text": "\n".join(lines),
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
    fresh = [
        article for article in get_news()
        if article["id"] not in sent_ids
    ][:5]

    if len(fresh) < 5:
        raise RuntimeError(
            f"Only {len(fresh)} new recent articles found; "
            "nothing was posted to avoid sending fewer than five or repeating news."
        )

    send_news(fresh)
    state["sent"] = (state.get("sent", []) + [a["id"] for a in fresh])[-MAX_HISTORY:]
    with open(STATE_FILE, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print("Published five fresh market news items successfully.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"NEWS BOT ERROR: {exc}", file=sys.stderr)
        raise
