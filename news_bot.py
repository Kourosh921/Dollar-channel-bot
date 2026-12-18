import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import requests

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = os.getenv("CHANNEL_ID", "@dollariran5")
STATE_FILE = "news_state.json"
RSS_URL = "https://news.google.com/rss/search"
TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
TIMEOUT = 25
MAX_AGE_HOURS = 72
MAX_HISTORY = 700
TEHRAN = timezone(timedelta(hours=3, minutes=30))

# Each category is searched in Persian and English. International sources are welcome.
CATEGORIES = {
    "اقتصاد و بازار": [
        "قیمت دلار طلا بیت کوین بازارهای جهانی",
        "global markets currency gold bitcoin prices",
        "world economy inflation central bank markets",
    ],
    "فناوری و هوش مصنوعی": [
        "فناوری هوش مصنوعی شرکت های تکنولوژی",
        "artificial intelligence technology companies latest",
        "science technology innovation cybersecurity",
    ],
    "علم و فضا": [
        "علم فضا ناسا کشفیات علمی",
        "space NASA astronomy scientific discovery",
        "science research breakthrough space exploration",
    ],
    "جهان و جامعه": [
        "مهمترین اخبار جهان جامعه بین الملل",
        "world news international society latest developments",
        "global politics diplomacy environment society",
    ],
    "ورزش و فرهنگ": [
        "ورزش فوتبال سینما فرهنگ جهان",
        "world sports football major events",
        "film culture entertainment international news",
    ],
}

BLOCKED_SOURCES = {"newscord"}
PERSIAN_RE = re.compile(r"[آ-ی]")
LATIN_RE = re.compile(r"[A-Za-z]")


def clean_text(value):
    value = re.sub(r"<[^>]+>", "", value or "")
    return re.sub(r"\s+", " ", value).strip()


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            if isinstance(data, dict) and isinstance(data.get("sent", []), list):
                return data
    except FileNotFoundError:
        pass
    return {"sent": []}


def translate_to_persian(title):
    """Translate non-Persian headlines; never silently publish an English title."""
    if not LATIN_RE.search(title) or len(PERSIAN_RE.findall(title)) >= 8:
        return title

    for attempt in range(2):
        try:
            response = requests.get(
                TRANSLATE_URL,
                params={
                    "client": "gtx",
                    "sl": "auto",
                    "tl": "fa",
                    "dt": "t",
                    "q": title,
                },
                headers={"User-Agent": "Mozilla/5.0 NabzDollarNewsBot/3.0"},
                timeout=TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()
            translated = "".join(
                part[0] for part in payload[0] if part and part[0]
            ).strip()
            if translated and PERSIAN_RE.search(translated):
                return translated
        except (requests.RequestException, ValueError, TypeError, IndexError) as exc:
            print(f"Translation attempt {attempt + 1} failed: {exc}")
            time.sleep(1)
    return None


def get_news():
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=MAX_AGE_HOURS)
    articles_by_id = {}

    for category, queries in CATEGORIES.items():
        for query in queries:
            try:
                response = requests.get(
                    RSS_URL,
                    params={
                        "q": f"{query} when:3d",
                        "hl": "fa",
                        "gl": "IR",
                        "ceid": "IR:fa",
                    },
                    headers={"User-Agent": "Mozilla/5.0 NabzDollarNewsBot/3.0"},
                    timeout=TIMEOUT,
                )
                response.raise_for_status()
                root = ET.fromstring(response.content)
            except (requests.RequestException, ET.ParseError) as exc:
                print(f"RSS search failed for {query!r}: {exc}")
                continue

            for item in root.findall("./channel/item"):
                original_title = clean_text(item.findtext("title"))
                link = (item.findtext("link") or "").strip()
                guid = (item.findtext("guid") or link).strip()
                source_node = item.find("source")
                source = clean_text(
                    source_node.text if source_node is not None else ""
                )
                date_text = item.findtext("pubDate")

                if not original_title or not link or not guid:
                    continue
                if source.casefold() in BLOCKED_SOURCES:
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
                if guid in articles_by_id:
                    continue

                title = original_title
                if source and title.endswith(" - " + source):
                    title = title[: -(len(source) + 3)].strip()

                title_fa = translate_to_persian(title)
                if not title_fa:
                    print(f"Skipped untranslated headline: {title}")
                    continue

                host = urlparse(link).netloc.removeprefix("www.")
                article = {
                    "title": title_fa,
                    "source": source or host or "Google News",
                    "link": link,
                    "published": published,
                    "id": guid,
                    "category": category,
                }
                previous = articles_by_id.get(guid)
                if previous is None or published > previous["published"]:
                    articles_by_id[guid] = article

    articles = list(articles_by_id.values())
    articles.sort(key=lambda item: item["published"], reverse=True)
    print(f"Collected {len(articles)} recent Persian headlines.")
    return articles


def choose_five(articles, sent_ids):
    available = [item for item in articles if item["id"] not in sent_ids]
    selected = []
    used_ids = set()

    # First try to represent all five editorial categories.
    for category in CATEGORIES:
        match = next(
            (item for item in available
             if item["category"] == category and item["id"] not in used_ids),
            None,
        )
        if match:
            selected.append(match)
            used_ids.add(match["id"])

    # If a category has no fresh item, fill remaining places with the newest
    # eligible stories from any category.
    for item in available:
        if len(selected) == 5:
            break
        if item["id"] not in used_ids:
            selected.append(item)
            used_ids.add(item["id"])

    return selected[:5]


def send_news(articles):
    now = datetime.now(TEHRAN)
    lines = [
        "🌍 ۵ خبر مهم روز | نبض دلار",
        "━━━━━━━━━━━━━━━━",
    ]

    for index, article in enumerate(articles, 1):
        title = article["title"]
        if len(title) > 260:
            title = title[:257].rstrip() + "..."
        lines.extend([
            f"{index}. {title}",
            f"🏷 دسته: {article['category']}",
            f"📰 منبع: {article['source']}",
            article["link"],
            "",
        ])

    lines.extend([
        "━━━━━━━━━━━━━━━━",
        f"🕒 {now.strftime('%Y/%m/%d - %H:%M')} به وقت تهران",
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
    articles = get_news()
    selected = choose_five(articles, sent_ids)

    if len(selected) < 5:
        raise RuntimeError(
            f"Only {len(selected)} fresh Persian stories found in the last "
            f"{MAX_AGE_HOURS} hours. Nothing was posted to avoid repeats "
            "or incomplete news roundups."
        )

    send_news(selected)
    state["sent"] = (
        state.get("sent", []) + [item["id"] for item in selected]
    )[-MAX_HISTORY:]
    with open(STATE_FILE, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False, indent=2)
        file.write(chr(10))
    print("Published five Persian news items successfully.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"NEWS BOT ERROR: {exc}", file=sys.stderr)
        raise
