import os
import time
import requests
import jdatetime

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo


BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = os.getenv("CHANNEL_ID", "@dollariran5")
TGJU_API_BASE = os.getenv("TGJU_API_BASE", "http://127.0.0.1:8080").rstrip("/")
TIMEOUT = 20

# TGJU quotes domestic prices in rial; the channel displays toman.
ASSETS = [
    {"name": "💵 دلار آزاد", "market": "currency", "key": "price_dollar_rl", "unit": "تومان"},
    {"name": "💶 یورو", "market": "currency", "key": "price_eur", "unit": "تومان"},
    {"name": "🇦🇪 درهم امارات", "market": "currency", "key": "price_aed", "unit": "تومان"},
    {"name": "🇹🇷 لیر ترکیه", "market": "currency", "key": "price_try", "unit": "تومان"},
    {"name": "🇨🇳 یوآن چین", "market": "currency", "key": "price_cny", "unit": "تومان"},
    {"name": "🟡 طلای ۱۸ عیار", "market": "gold", "key": "geram18", "unit": "تومان"},
    {"name": "🪙 سکه امامی", "market": "coin", "key": "sekee", "unit": "تومان"},
]

UNSUPPORTED_BY_TGJU = [
    "₿ بیت‌کوین",
    "₮ تتر",
    "🌍 انس طلا (قیمت دلاری مستقل)",
]


def api_get(path):
    response = requests.get(f"{TGJU_API_BASE}{path}", timeout=TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict) and payload.get("code"):
        raise RuntimeError(payload.get("message", payload["code"]))
    return payload


def get_all_prices():
    # Fetch each supported board once; the TGJU service maintains a short cache.
    boards = {}
    for market in ("currency", "gold", "coin"):
        payload = api_get(f"/v1/markets/{market}/items")
        items = payload.get("items", [])
        if not isinstance(items, list):
            raise ValueError(f"پاسخ نامعتبر از بازار {market}")
        boards[market] = {item.get("key"): item for item in items if item.get("key")}

    results = {}
    for asset in ASSETS:
        item = boards.get(asset["market"], {}).get(asset["key"])
        if not item:
            results[asset["name"]] = None
            print(f"MISSING: {asset['key']} ({asset['market']})")
            continue

        raw_value = item.get("price", {}).get("value")
        if raw_value is None:
            results[asset["name"]] = None
            print(f"NO PRICE: {asset['key']}")
            continue

        # TGJU values are rial. Convert to toman for domestic assets.
        price = Decimal(str(raw_value)) / Decimal("10")
        results[asset["name"]] = {
            "price": price,
            "unit": asset["unit"],
            "time": item.get("time", ""),
            "change": item.get("change", {}),
        }
        print(f"SUCCESS: {asset['key']}")

    return results


def format_price(value):
    if value == value.to_integral_value():
        return f"{int(value):,}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def build_message(prices):
    now = datetime.now(ZoneInfo("Asia/Tehran"))
    jalali_now = jdatetime.datetime.fromgregorian(datetime=now)

    lines = [
        "📊 نبض دلار",
        "━━━━━━━━━━━━━━━━",
    ]

    successful = 0
    for asset in ASSETS:
        name = asset["name"]
        item = prices.get(name)
        if item is None:
            lines.append(f"{name}: دریافت نشد")
            continue

        successful += 1
        lines.append(f"{name}: {format_price(item['price'])} {item['unit']}")

    lines.extend([
        "━━━━━━━━━━━━━━━━",
        "ℹ️ بیت‌کوین و تتر در API فعلی TGJU ارائه نمی‌شوند.",
        f"📅 {jalali_now.strftime('%Y/%m/%d')}",
        f"🕒 ساعت {jalali_now.strftime('%H:%M')}",
        "📡 منبع قیمت: TGJU",
        "🔗 https://www.tgju.org",
        "📢 @dollariran5",
    ])

    if successful == 0:
        raise RuntimeError("هیچ قیمتی از TGJU دریافت نشد؛ پیام ارسال نشد.")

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
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API error: {result}")


def main():
    print("Starting Nabz Dollar Bot with TGJU source...")
    health = api_get("/healthz")
    if health.get("status") != "ok":
        raise RuntimeError("TGJU API is not healthy")

    prices = get_all_prices()
    message = build_message(prices)
    send_message(message)
    print("Message sent successfully!")


if __name__ == "__main__":
    main()
