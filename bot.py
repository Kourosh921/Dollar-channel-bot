
import os
import re
import requests
import jdatetime

from bs4 import BeautifulSoup
from decimal import Decimal
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, as_completed


# Telegram settings
BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = os.getenv("CHANNEL_ID", "@dollariran5")


# ArzNab sources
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


def normalize_digits(value):
    persian = "۰۱۲۳۴۵۶۷۸۹"
    arabic = "٠١٢٣٤٥٦٧٨٩"

    for i, digit in enumerate(persian):
        value = value.replace(digit, str(i))

    for i, digit in enumerate(arabic):
        value = value.replace(digit, str(i))

    return value


def clean_text(value):
    value = normalize_digits(value)

    # Remove invisible direction characters
    for char in ("\u200e", "\u200f", "\u2066",
                 "\u2067", "\u2068", "\u2069"):
        value = value.replace(char, "")

    return value.strip()


def parse_price(line, expected_unit):
    line = clean_text(line)

    match = re.search(
        r"([0-9][0-9٬,٫.]*)\s*(تومان|دلار)",
        line
    )

    if not match:
        return None

    found_unit = match.group(2)

    if found_unit != expected_unit:
        return None

    number = match.group(1)

    # Persian/Arabic thousands and decimal separators
    number = number.replace("٬", "").replace(",", "")
    number = number.replace("٫", ".")

    try:
        return Decimal(number)
    except Exception:
        return None


def find_price(lines, expected_unit):
    for index, line in enumerate(lines):
        label = clean_text(line)

        # Only accept the main price headings
        valid_label = (
            label == "قیمت"
            or label.startswith("قیمت ·")
            or label == "قیمت به دلار"
            or label == "قیمت به تومان"
        )

        if not valid_label:
            continue

        # The price is normally on the next line
        for next_index in range(index + 1, min(index + 5, len(lines))):
            price = parse_price(lines[next_index], expected_unit)

            if price is not None:
                return price, next_index

    return None, None


def find_change(lines, start_index):
    for line in lines[start_index:start_index + 4]:
        line = clean_text(line)

        match = re.search(
            r"([+\-−]?\s*\d+(?:[.,٫]\d+)?)\s*[%٪]",
            line
        )

        if match:
            return match.group(1).replace("−", "-").strip()

    return None


def get_asset_price(name, config):
    response = requests.get(
        config["url"],
        headers=HEADERS,
        timeout=30
    )

    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    lines = [
        clean_text(line)
        for line in soup.get_text("\n", strip=True).splitlines()
        if clean_text(line)
    ]

    page_text = " ".join(lines)

    stale = (
        "ارتباط با منبع قیمت برقرار نیست" in page_text
    )

    price, price_index = find_price(
        lines,
        config["unit"]
    )

    if price is None:
        raise ValueError(
            f"قیمت اصلی پیدا نشد. "
            f"عنوان صفحه: {soup.title.get_text(strip=True) if soup.title else 'نامشخص'}"
        )

    change = find_change(lines, price_index + 1)

    return {
        "price": price,
        "change": change,
        "unit": config["unit"],
        "stale": stale,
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
    now = datetime.now(
        ZoneInfo("Asia/Tehran")
    )

    jalali_now = jdatetime.datetime.fromgregorian(
        datetime=now
    )

    date_text = jalali_now.strftime("%Y/%m/%d")
    time_text = jalali_now.strftime("%H:%M")

    lines = [
        "📊 نبض دلار",
        "━━━━━━━━━━━━━━━━",
    ]

    has_stale_price = False

    for name in ASSETS:
        item = prices.get(name)

        if item is None:
            lines.append(f"{name}: دریافت نشد")
            continue

        price = format_price(item["price"])
        unit = item["unit"]

        line = f"{name}: {price} {unit}"

        if item["change"]:
            line += f" ({item['change']}٪)"

        lines.append(line)

        if item["stale"]:
            has_stale_price = True

    lines.extend([
        "━━━━━━━━━━━━━━━━",
        f"📅 {date_text}",
        f"🕒 ساعت {time_text}",
        "📡 منبع قیمت: ArzNab",
    ])

    if has_stale_price:
        lines.append(
            "⚠️ توجه: ArzNab اعلام کرده ارتباط با منبع قیمت قطع است؛ "
            "ممکن است بعضی نرخ‌ها آخرین قیمت ثبت‌شده باشند."
        )

    lines.append("📢 @dollariran5")

    return "\n".join(lines)


def send_message(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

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

    print(f"Received {successful} of {len(ASSETS)} prices.")

    if successful == 0:
        raise RuntimeError(
            "هیچ قیمتی دریافت نشد؛ پیام ارسال نشد."
        )

    message = build_message(prices)

    send_message(message)

    print("Message sent successfully!")


if __name__ == "__main__":
    main()
