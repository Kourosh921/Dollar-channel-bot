# -*- coding: utf-8 -*-
"""Nabz Post Builder - ArzNab price reader and Persian Telegram post generator."""
from __future__ import annotations

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE_DIR = Path(__file__).resolve().parent
SETTINGS_FILE = BASE_DIR / "settings.json"
OUTPUT_FILE = BASE_DIR / "post.txt"

DEFAULT_ASSETS = [
    {"key": "usd", "name": "دلار آزاد", "url": "https://arznab.com/currency/usd", "unit": "تومان", "enabled": True},
    {"key": "eur", "name": "یورو", "url": "https://arznab.com/currency/eur", "unit": "تومان", "enabled": True},
    {"key": "aed", "name": "درهم امارات", "url": "https://arznab.com/currency/aed", "unit": "تومان", "enabled": True},
    {"key": "gold18", "name": "طلای ۱۸ عیار (هر گرم)", "url": "https://arznab.com/gold/ir-gold-18k", "unit": "تومان", "enabled": True},
    {"key": "emami", "name": "سکه امامی", "url": "https://arznab.com/gold/ir-coin-emami", "unit": "تومان", "enabled": True},
    {"key": "usdt", "name": "تتر", "url": "https://arznab.com/currency/usdt-irt", "unit": "تومان", "enabled": True},
    {"key": "btc", "name": "بیت‌کوین", "url": "https://arznab.com/crypto/btc", "unit": "دلار", "enabled": True},
    {"key": "xau", "name": "انس جهانی طلا", "url": "https://arznab.com/gold/xauusd", "unit": "دلار", "enabled": True},
    {"key": "try", "name": "لیر ترکیه", "url": "https://arznab.com/currency/try", "unit": "تومان", "enabled": False},
    {"key": "cny", "name": "یوآن چین", "url": "https://arznab.com/currency/cny", "unit": "تومان", "enabled": False},
    {"key": "afn", "name": "افغانی", "url": "https://arznab.com/currency/afn", "unit": "تومان", "enabled": False},
]

PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
TO_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


class VisibleTextParser(HTMLParser):
    """Extract readable page text while ignoring scripts and styles."""

    BLOCK_TAGS = {
        "address", "article", "aside", "blockquote", "br", "dd", "div", "dl",
        "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2",
        "h3", "h4", "header", "hr", "li", "main", "nav", "ol", "p", "section",
        "table", "td", "th", "tr", "ul",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "svg"}:
            self.hidden_depth += 1
        elif self.hidden_depth == 0 and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "svg"} and self.hidden_depth:
            self.hidden_depth -= 1
        elif self.hidden_depth == 0 and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.hidden_depth == 0 and data.strip():
            self.parts.append(data.strip())
            self.parts.append(" ")


def load_settings() -> list[dict[str, Any]]:
    if not SETTINGS_FILE.exists():
        save_settings(DEFAULT_ASSETS)
    try:
        raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("settings.json باید شامل یک فهرست باشد")
        assets = [item for item in raw if isinstance(item, dict) and item.get("url") and item.get("name")]
        if not assets:
            raise ValueError("فهرست دارایی‌ها خالی است")
        return assets
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"تنظیمات خوانده نشد: {exc}")
        print("از تنظیمات پیش‌فرض استفاده می‌شود.")
        return DEFAULT_ASSETS.copy()


def save_settings(assets: list[dict[str, Any]]) -> None:
    SETTINGS_FILE.write_text(json.dumps(assets, ensure_ascii=False, indent=2), encoding="utf-8")


def normalize_digits(value: str) -> str:
    return value.translate(PERSIAN_DIGITS).replace("٫", ".").replace("٬", ",").replace("،", ",")


def extract_price(html: str) -> tuple[int, str, str | None]:
    """Return (integer price, currency unit, percent-change text) from the first main price."""
    parser = VisibleTextParser()
    parser.feed(html)
    visible_text = " ".join(parser.parts)
    # ArzNab can show its last cached value while its upstream source is disconnected.
    # Never publish that cached value as a live quote.
    if "ارتباط با منبع قیمت برقرار نیست" in visible_text:
        raise ValueError("ارزناب اعلام کرده ارتباط با منبع قیمت قطع است؛ نرخ ذخیره‌شده به‌عنوان قیمت زنده استفاده نشد.")
    text = normalize_digits(visible_text)
    text = re.sub(r"\s+", " ", text)

    # The main price is the first amount followed by a monetary unit on ArzNab's detail pages.
    pattern = re.compile(r"(?P<number>\d[\d, ]*(?:\.\d+)?)\s*(?P<unit>تومان|دلار|USDT)")
    match = pattern.search(text)
    if not match:
        raise ValueError("قیمت اصلی در صفحه پیدا نشد؛ شاید ساختار سایت تغییر کرده باشد.")

    raw_number = match.group("number").replace(",", "").replace(" ", "")
    try:
        price = int(float(raw_number))
    except ValueError as exc:
        raise ValueError("عدد قیمت قابل خواندن نبود.") from exc
    if price <= 0:
        raise ValueError("قیمت دریافت‌شده معتبر نیست.")

    # Read the first nearby percentage after the price, without accidentally using a related asset's change.
    nearby = text[match.end():match.end() + 100]
    percent_match = re.search(r"([+\-−]?\s*\d+(?:[.,]\d+)?\s*٪|[+\-−]?\s*\d+(?:[.,]\d+)?\s*%)", nearby)
    percent = percent_match.group(1).strip() if percent_match else None
    return price, match.group("unit"), percent


def fetch_one(asset: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None, str | None]:
    url = str(asset["url"])
    request = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.7",
        },
    )
    try:
        with urlopen(request, timeout=18) as response:
            if response.status != 200:
                raise ValueError(f"وضعیت HTTP برابر {response.status} بود")
            raw = response.read(2_500_000)
            charset = response.headers.get_content_charset() or "utf-8"
        html = raw.decode(charset, errors="replace")
        price, unit, percent = extract_price(html)
        expected = str(asset.get("unit", ""))
        if expected and unit != expected:
            raise ValueError(f"واحد صفحه «{unit}» است، اما در تنظیمات «{expected}» ثبت شده است")
        return asset, {"price": price, "unit": unit, "percent": percent}, None
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        return asset, None, str(exc)


def persian_number(value: int) -> str:
    return f"{value:,}".translate(TO_PERSIAN_DIGITS)


def build_post(results: list[tuple[dict[str, Any], dict[str, Any]]], note: str = "") -> str:
    now = datetime.now().astimezone().strftime("%Y/%m/%d  %H:%M")
    lines = ["📊 نبض دلار | گزارش بازار", "━━━━━━━━━━━━━━━━━━"]
    for asset, data in results:
        price = persian_number(int(data["price"]))
        unit = str(data["unit"])
        # Keep BTC in USD as displayed by ArzNab; do not label it as an exact BTC/USDT quote.
        line = f"• {asset['name']}: {price} {unit}"
        if data.get("percent"):
            line += f" ({data['percent'].translate(TO_PERSIAN_DIGITS)})"
        lines.append(line)
    lines.extend(["", f"🕒 زمان تهیه پست: {now}", "🔎 منبع قیمت: ArzNab"])
    if note:
        lines.append(f"⚠️ {note}")
    lines.extend(["", "@dollariran5"])
    return "\n".join(lines)


def save_and_show(post: str) -> None:
    OUTPUT_FILE.write_text(post + "\n", encoding="utf-8")
    print("\n" + "=" * 54)
    print(post)
    print("=" * 54)
    print(f"\n✅ متن پست در این فایل ذخیره شد:\n{OUTPUT_FILE}")


def automatic_mode(assets: list[dict[str, Any]]) -> None:
    selected = [asset for asset in assets if asset.get("enabled", False)]
    if not selected:
        print("هیچ دارایی‌ای فعال نیست. فایل settings.json را بررسی کن.")
        return

    print("\nدر حال دریافت اطلاعات از ArzNab...")
    for asset in selected:
        print(f"  • {asset['name']}")

    successes: list[tuple[dict[str, Any], dict[str, Any]]] = []
    failures: list[str] = []
    # A small worker pool keeps the number of simultaneous requests modest.
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(fetch_one, asset) for asset in selected]
        for future in as_completed(futures):
            asset, data, error = future.result()
            if data:
                successes.append((asset, data))
            else:
                failures.append(f"{asset['name']}: {error}")

    order = {str(asset.get("key")): index for index, asset in enumerate(selected)}
    successes.sort(key=lambda item: order.get(str(item[0].get("key")), 999))

    if not successes:
        print("\n❌ هیچ قیمتی دریافت نشد؛ پست جدید ساخته نشد.")
        print("اتصال اینترنت و باز بودن صفحات ArzNab را بررسی کن و دوباره امتحان کن.")
        for failure in failures:
            print("  - " + failure)
        return

    note = "" if not failures else "برخی قیمت‌ها دریافت نشدند و از پست حذف شدند."
    save_and_show(build_post(successes, note))
    if failures:
        print("\nموارد دریافت‌نشده:")
        for failure in failures:
            print("  - " + failure)
    print("\nنکته: قیمت بیت‌کوین در صفحه منبع به دلار نمایش داده می‌شود؛ این برنامه آن را به‌اشتباه نرخ مستقیم BTC/USDT نمی‌نامد.")


def manual_mode(assets: list[dict[str, Any]]) -> None:
    print("\nقیمت‌ها را از منبع دلخواه معتبر خودت وارد کن. برای رد هر مورد Enter بزن.")
    results: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for asset in assets:
        if not asset.get("enabled", False):
            continue
        raw = input(f"{asset['name']} ({asset.get('unit', 'واحد')}): ").strip()
        if not raw:
            continue
        clean = normalize_digits(raw).replace(",", "").replace(" ", "")
        if not clean.isdigit() or int(clean) <= 0:
            print("  عدد معتبر نبود؛ این مورد رد شد.")
            continue
        percent = input("  درصد تغییر (اختیاری؛ مثلاً +0.5٪): ").strip() or None
        results.append((asset, {"price": int(clean), "unit": str(asset.get("unit", "تومان")), "percent": percent}))
    if not results:
        print("هیچ عدد معتبری وارد نشد؛ پستی ساخته نشد.")
        return
    save_and_show(build_post(results, "قیمت‌ها به‌صورت دستی وارد شده‌اند."))


def main() -> None:
    assets = load_settings()
    while True:
        print("\n" + "═" * 48)
        print("       NABZ POST BUILDER | سازنده پست نبض")
        print("═" * 48)
        print("1) دریافت قیمت از ArzNab و ساخت پست")
        print("2) وارد کردن دستی قیمت‌ها")
        print("3) نمایش آخرین پست ذخیره‌شده")
        print("0) خروج")
        choice = input("\nانتخاب تو: ").strip()
        if choice == "1":
            automatic_mode(assets)
        elif choice == "2":
            manual_mode(assets)
        elif choice == "3":
            if OUTPUT_FILE.exists():
                print("\n" + OUTPUT_FILE.read_text(encoding="utf-8"))
            else:
                print("هنوز پستی ساخته نشده است.")
        elif choice == "0":
            print("موفق باشی! نبض دلار")
            break
        else:
            print("گزینه نامعتبر است؛ دوباره انتخاب کن.")
        input("\nبرای برگشت به منو Enter بزن...")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nبرنامه متوقف شد.")
        sys.exit(0)