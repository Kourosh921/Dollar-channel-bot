
import os
import re
import requests
import jdatetime

from bs4 import BeautifulSoup
from decimal import Decimal
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, as_completed


BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = os.getenv("CHANNEL_ID", "@dollariran5")

ASSETS = {
    "💵 دلار آزاد": {
        "url": "https://arznab.com/currency/usd",
        "unit": "تومان",
    },
    "🟡 طلای ۱۸ عیار": {
        "url": "https://arznab.com/gold/ir-gold-18k",
        "unit": "تومان",
    },
    "🪙 سکه امامی": {
        "url": "https://arznab.com/gold/ir-coin-emami",
        "unit": "تومان",
    },
    "💶 یورو": {
        "url": "https://arznab.com/currency/eur",
        "unit": "تومان",
    },
    "🌍 انس طلا": {
        "url": "https://arznab.com/gold/xauusd",
        "unit": "دلار",
    },
    "₿ بیت‌کوین": {
        "url": "https://arznab.com/crypto/btc",
        "unit": "دلار",
    },
    "₮ تتر": {
        "url": "https://arznab.com/currency/usdt-irt",
        "unit": "تومان",
    },
    "🇦🇪 درهم امارات": {
        "url": "https://arznab.com/currency/aed",
        "unit": "تومان",
    },
    "🇹🇷 لیر ترکیه": {
        "url": "https://arznab.com/currency/try",
        "unit": "تومان",
    },
    "🇨🇳 یوآن چین": {
        "url": "https://arznab.com/currency/cny",
        "unit": "تومان",
    },
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.8",
}


def normalize_digits(text):
    persian = "۰۱۲۳۴۵۶۷۸۹"
    arabic = "٠١٢٣٤٥٦٧٨٩"

    for i, digit in enumerate(persian):
        text = text.replace(digit, str(i))

    for i, digit in enumerate(arabic):
        text = text.replace(digit, str(i))

    return text


def clean_text(text):
    text = normalize_digits(text)

    for char in (
        "\u200e", "\u200f", "\u2066",
        "\u2067", "\u2068", "\u2069"
    ):
        text = text.replace(char, "")

    return text.strip()


def parse_number(number):
    number = number.replace("٬", "")
    number = number.replace(",", "")
    number = number.replace("٫", ".")

    try:
        return Decimal(number)
    except Exception:
        return None


def extract_price(text, expected_unit):
    text = clean_text(text)

    pattern = (
        r"([0-9][0-9٬,٫.]*)"
        r"\s*(تومان|دلار)"
    )

    matches = re.findall(pattern, text)

    # آخرین قیمت با واحد مورد انتظار را انتخاب می‌کنیم
    for number, unit in reversed(matches):
        if unit == expected_unit:
            price = parse_number(number)

            if price is not None and price > 0:
                return price

    return None


def get_asset_price(name, config):
    response = requests.get(
        config["url"],
        headers=HEADERS,
        timeout=30
    )

    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    title = ""

    if soup.title:
        title = clean_text(soup.title.get_text(" ", strip=True))

    page_text = clean_text(
        soup.get_text(" ", strip=True)
    )

    # ArzNab may keep showing a cached quote while its upstream source is disconnected.
    # Never publish that cached value as a live market price.
    stale_markers = (
        "ارتباط با منبع قیمت برقرار نیست",
        "آخرین قیمت دریافت شده",
    )
    if any(marker in page_text for marker in stale_markers):
        raise ValueError("منبع قیمت ArzNab قطع یا نرخ صفحه احتمالاً ذخیره‌شده است؛ این قیمت منتشر نمی‌شود.")

    # ابتدا عنوان صفحه را بررسی می‌کنیم
    price = extract_price(title, config["unit"])

    # اگر در عنوان نبود، متن صفحه را بررسی می‌کنیم
    if price is None:
        price = extract_price(page_text, config["unit"])

    if price is None:
        raise ValueError(
            f"قیمت پیدا نشد | عنوان صفحه: {title}"
        )

    return {
        "price": price,
        "unit": config["unit"],
        "stale": False,
    }


def format_price(value):
    if value == value.to_integral_value():
        return f"{int(value):,}"

    return f"{value:,.2f}".rstrip("0").rstrip(".")


def get_all_prices():
    results = {}

    with ThreadPoolExecutor(max_workers=5) as executor:
        tasks = {
            executor.submit(
                get_asset_price,
                name,
                config
            ): name
            for name, config in ASSETS.items()
        }

        for future in as_completed(tasks):
            name = tasks[future]

            try:
                results[name] = future.result()
                print(f"SUCCESS: {name}")

            except Exception as error:
                results[name] = None
                print(f"ERROR: {name}: {error}")

    return results


def build_message(prices):
    now = datetime.now(ZoneInfo("Asia/Tehran"))

    jalali_now = jdatetime.datetime.fromgregorian(
        datetime=now
    )

    date_text = jalali_now.strftime("%Y/%m/%d")
    time_text = jalali_now.strftime("%H:%M")

    lines = [
        "📊 نبض دلار",
        "━━━━━━━━━━━━━━━━",
    ]

    stale_found = False

    for name in ASSETS:
        item = prices.get(name)

        if item is None:
            lines.append(f"{name}: دریافت نشد")
            continue

        price = format_price(item["price"])
        unit = item["unit"]

        lines.append(f"{name}: {price} {unit}")

        if item["stale"]:
            stale_found = True

    lines.extend([
        "━━━━━━━━━━━━━━━━",
        f"📅 {date_text}",
        f"🕒 ساعت {time_text}",
        "📡 منبع قیمت: ArzNab",
    ])

    if stale_found:
        lines.append(
            "⚠️ توجه: ممکن است بعضی قیمت‌ها آخرین نرخ ثبت‌شده باشند."
        )

    lines.append("📢 @dollariran5")

    return "\n".join(lines)


def send_message(message):
    url = (
        f"https://api.telegram.org/bot"
        f"{BOT_TOKEN}/sendMessage"
    )

    response = requests.post(
        url,
        data={
            "chat_id": CHANNEL_ID,
            "text": message,
            "disable_web_page_preview": True,
        },
        timeout=30
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(
            f"Telegram API error: {result}"
        )


def main():
    print("Starting Nabz Dollar Bot...")

    prices = get_all_prices()

    successful = sum(
        1 for value in prices.values()
        if value is not None
    )

    print(
        f"Received {successful} of {len(ASSETS)} prices."
    )

    if successful == 0:
        raise RuntimeError(
            "هیچ قیمتی دریافت نشد؛ پیام ارسال نشد."
        )

    message = build_message(prices)

    send_message(message)

    print("Message sent successfully!")


if __name__ == "__main__":
    main()
