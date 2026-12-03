
import os
import re
import requests
import jdatetime

from bs4 import BeautifulSoup
from decimal import Decimal
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed


BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = os.getenv("CHANNEL_ID", "@dollariran5")

ASSETS = {
    "💵 دلار آزاد": {
        "url": "https://arznab.com/currency/usd",
        "unit": "تومان",
        "marker": "قیمت",
    },
    "🟡 طلای ۱۸ عیار": {
        "url": "https://arznab.com/gold/ir-gold-18k",
        "unit": "تومان",
        "marker": "قیمت",
    },
    "🪙 سکه امامی": {
        "url": "https://arznab.com/gold/ir-coin-emami",
        "unit": "تومان",
        "marker": "قیمت",
    },
    "💶 یورو": {
        "url": "https://arznab.com/currency/eur",
        "unit": "تومان",
        "marker": "قیمت",
    },
    "🌍 انس طلا": {
        "url": "https://arznab.com/gold/xauusd",
        "unit": "دلار",
        "marker": "قیمت به دلار",
    },
    "₿ بیت‌کوین": {
        "url": "https://arznab.com/crypto/btc",
        "unit": "دلار",
        "marker": "قیمت به دلار",
    },
    "₮ تتر": {
        "url": "https://arznab.com/currency/usdt-irt",
        "unit": "تومان",
        "marker": "قیمت",
    },
    "🇦🇪 درهم امارات": {
        "url": "https://arznab.com/currency/aed",
        "unit": "تومان",
        "marker": "قیمت",
    },
    "🇹🇷 لیر ترکیه": {
        "url": "https://arznab.com/currency/try",
        "unit": "تومان",
        "marker": "قیمت",
    },
    "🇨🇳 یوآن چین": {
        "url": "https://arznab.com/currency/cny",
        "unit": "تومان",
        "marker": "قیمت",
    },
}

session = requests.Session()
session.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    )
})


def normalize_digits(value):
    persian = "۰۱۲۳۴۵۶۷۸۹"
    arabic = "٠١٢٣٤٥٦٧٨٩"

    for i, digit in enumerate(persian):
        value = value.replace(digit, str(i))

    for i, digit in enumerate(arabic):
        value = value.replace(digit, str(i))

    return value


def extract_number(line):
    pattern = (
        r"([0-9۰-۹٠-٩][0-9۰-۹٠-٩٬,٫.]*)"
        r"\s*(تومان|دلار)"
    )

    match = re.search(pattern, line)

    if not match:
        return None

    number = normalize_digits(match.group(1))
    number = number.replace("٬", "").replace(",", "")
    number = number.replace("٫", ".")

    try:
        return Decimal(number)
    except Exception:
        return None


def extract_change(lines, start_index):
    for line in lines[start_index:start_index + 4]:
        line = normalize_digits(line)

        match = re.search(
            r"([+\-−]?\s*\d+(?:[.,٫]\d+)?)\s*[%٪]",
            line
        )

        if match:
            return match.group(1).replace("−", "-").strip()

    return None


def get_asset_price(name, config):
    response = session.get(config["url"], timeout=25)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    lines = [
        line.strip()
        for line in soup.get_text("\n", strip=True).splitlines()
        if line.strip()
    ]

    marker = config["marker"]

    for index, line in enumerate(lines):
        normalized_line = line.replace("·", "").strip()
        normalized_marker = marker.replace("·", "").strip()

        if normalized_line != normalized_marker:
            continue

        for next_index in range(index + 1, min(index + 5, len(lines))):
            price = extract_number(lines[next_index])

            if price is not None:
                change = extract_change(lines, next_index + 1)

                return {
                    "price": price,
                    "change": change,
                    "unit": config["unit"],
                }

    raise ValueError(f"قیمت {name} در صفحه پیدا نشد")


def format_price(value):
    if value == value.to_integral_value():
        return f"{int(value):,}"

    return f"{value:,.2f}".rstrip("0").rstrip(".")


def get_all_prices():
    results = {}

    with ThreadPoolExecutor(max_workers=5) as executor:
        tasks = {
            executor.submit(get_asset_price, name, config): name
            for name, config in ASSETS.items()
        }

        for future in as_completed(tasks):
            name = tasks[future]

            try:
                results[name] = future.result()
                print(f"OK: {name}")
            except Exception as error:
                results[name] = None
                print(f"ERROR: {name} - {error}")

    return results


def build_message(prices):
    now = jdatetime.datetime.now().strftime("%Y/%m/%d - %H:%M")

    lines = [
        "📊 نبض دلار",
        "━━━━━━━━━━━━━━━━",
    ]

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

    lines.extend([
        "━━━━━━━━━━━━━━━━",
        f"🕒 {now}",
        "📡 منبع قیمت: ArzNab",
        "📢 @dollariran5",
    ])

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
        timeout=25,
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(result)


def main():
    prices = get_all_prices()

    if not any(value is not None for value in prices.values()):
        raise RuntimeError("هیچ قیمتی دریافت نشد؛ پیام ارسال نشد.")

    message = build_message(prices)
    send_message(message)

    print("پیام با موفقیت ارسال شد.")


if __name__ == "__main__":
    main()
