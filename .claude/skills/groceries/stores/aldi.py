"""Aldi deals, read from the public https://www.aldi.nl/aanbiedingen.html page."""

from __future__ import annotations

import json
import re

from .common import Deal, require_deals, LayoutChanged, euro, get_html, to_day

URL = "https://www.aldi.nl/aanbiedingen.html"
BASE = "https://www.aldi.nl/product/"


def _api_payloads(obj):
    """Yield every 'apiData' JSON string inside the Next.js page tree."""
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "apiData" and isinstance(v, str):
                    yield v
                else:
                    stack.append(v)
        elif isinstance(o, list):
            stack.extend(o)


def fetch() -> list[Deal]:
    html = get_html(URL)
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise LayoutChanged("Aldi page layout changed: __NEXT_DATA__ not found")

    products: dict[str, dict] = {}
    for payload in _api_payloads(json.loads(m.group(1))):
        try:
            entries = json.loads(payload)
        except json.JSONDecodeError:
            continue
        for entry in entries:
            if isinstance(entry, list) and len(entry) == 2 and entry[0] == "OFFER_GET":
                products.update((entry[1].get("res") or {}).get("algoliaDataMap") or {})

    deals = []
    for p in products.values():
        cp = p.get("currentPrice") or {}
        price = cp.get("priceValue")
        old_price = (cp.get("strikePrice") or {}).get("strikePriceValue")
        label = " ".join(v for v in (cp.get("priceTagLabels") or {}).values() if v)

        text = euro(price)
        if old_price:
            text += f" (was {euro(old_price)})"
        if label:
            text += f" · {label}"

        cats = (p.get("hierarchicalCategories") or {}).get("lvl0") or []
        deals.append(
            Deal(
                store="Aldi",
                title=(p.get("name") or "").strip(),
                deal=text.strip(" ·") or "aanbieding",
                price=price,
                old_price=old_price,
                unit=p.get("salesUnit") or "",
                category=cats[0] if cats else (p.get("mainCategoryID") or ""),
                valid_from=to_day(cp.get("validFrom")),
                valid_until=to_day(cp.get("validUntil")),
                url=BASE + p["productSlug"] if p.get("productSlug") else URL,
            )
        )
    return require_deals(deals, "Aldi")
