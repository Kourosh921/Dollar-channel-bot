
import os
import re
import requests
import jdatetime
from bs4 import BeautifulSoup
from datetime import datetime

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = os.getenv("CHANNEL_ID", "@dollariran5")
BASE_URL = "https://arznab.com"

ASSETS = {
    "دلار آزاد": ["usd", "dollar"],
    "یورو": ["eur", "euro"],
    "درهم امارات": ["aed", "dirham"],
    "تتر": ["usdt", "tether"],
    "طلای ۱۸ عیار": ["gold-18", "18k"],
    "سکه امامی": ["emami", "imam"],
    "نیم سکه": ["half", "nim"],
    "ربع سکه": ["quarter", "rob"],
}

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0"
})

def get_page_text():
    response = session.get(BASE_URL, timeout=25)
    response.raise_for_status()
    return BeautifulSoup(response.text, "html.parser").get_text(" ", strip=True)

def find_price(text, keywords):
    for keyword in keywords:
        match = re.search(
            rf"{re.escape(keyword)}.{{0,100}}?([\d,٬٫]+)\s*(?:تومان|ریال)?",
            text,
            re.IGNORECASE
        )
        if match:
            number = re.sub(r"[^\d]", "", match.group(1))
            if number:
                return int(number)
    return None

def get_prices():
    text = get_page_text()
    prices = {}

    for name, keywords in ASSETS.items():
        prices[name] = find_price(text, keywords)

    return prices

def format_number(value):
    return f"{value:,}" if value is not None else "ناموجود"

def build_message(prices):
    now = jdatetime.datetime.now().strftime("%Y/%m/%d - %H:%M")

    lines = [
        "📊 نبض دلار",
        "━━━━━━━━━━━━━━",
        f"💵 دلار آزاد: {format_number(prices['دلار آزاد'])}",
        f"💶 یورو: {format_number(prices['یورو'])}",
        f"🇦🇪 درهم: {format_number(prices['درهم امارات'])}",
        f"₮ تتر: {format_number(prices['تتر'])}",
        f"🟡 طلای ۱۸ عیار: {format_number(prices['طلای ۱۸ عیار'])}",
        f"🪙 سکه امامی: {format_number(prices['سکه امامی'])}",
        f"🪙 نیم سکه: {format_number(prices['نیم سکه'])}",
        f"🪙 ربع سکه: {format_number(prices['ربع سکه'])}",
        "━━━━━━━━━━━━━━",
        f"🕒 {now}",
        "📢 @dollariran5",
    ]

    return "\n".join(lines)

def send_message(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    response = requests.post(
        url,
        data={"chat_id": CHANNEL_ID, "text": message},
        timeout=25
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError(result)

def main():
    prices = get_prices()
    if not any(prices.values()):
        raise RuntimeError("هیچ قیمتی از سایت دریافت نشد؛ پیام ارسال نشد.")

    send_message(build_message(prices))

if __name__ == "__main__":
    main()
