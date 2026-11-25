"""Lidl deals, read from the public Lidl.nl offers page."""

from __future__ import annotations

import html as htmllib
import json
import re

from .common import Deal, require_deals, euro, get_html, to_day

URL = "https://www.lidl.nl/c/aanbiedingen/a10008785"
BASE = "https://www.lidl.nl"


def fetch() -> list[Deal]:
    page = get_html(URL)
    items = [json.loads(htmllib.unescape(g)) for g in re.findall(r'data-grid-data="([^"]*)"', page)]

    deals = []
    seen = set()
    for it in items:
        title = (it.get("title") or (it.get("keyfacts") or {}).get("title") or "").strip()
        if not title or title in seen:
            continue
        seen.add(title)

        price_info = it.get("price") or {}
        price = price_info.get("price")
        discount = price_info.get("discount") or {}
        old_price = discount.get("deletedPrice") or price_info.get("oldPrice")
        unit = (price_info.get("packaging") or {}).get("text", "")

        parts = []
        if price is not None:
            parts.append(euro(price) + (f" (was {euro(old_price)})" if old_price else ""))
        if discount.get("discountText"):
            parts.append(discount["discountText"])

        # Extra discount with the Lidl Plus app
        loyalty_only = False
        for lp in it.get("lidlPlus") or []:
            lp_price = (lp.get("price") or {}).get("price")
            if lp_price is None:
                continue
            text = f"{euro(lp_price)} {lp.get('lidlPlusText') or 'met Lidl Plus'}"
            if lp.get("highlightText"):
                text += f" ({lp['highlightText']})"
            parts.append(text)
            if price is None:
                loyalty_only = True

        deals.append(
            Deal(
                store="Lidl",
                title=title,
                deal=" · ".join(parts) or "aanbieding",
                price=price,
                old_price=old_price,
                unit=unit,
                category=it.get("category") or "",
                valid_from=to_day(it.get("storeStartDate")),
                valid_until=to_day(it.get("storeEndDate")),
                url=BASE + it["canonicalUrl"] if it.get("canonicalUrl") else URL,
                loyalty_only=loyalty_only,
            )
        )
    return require_deals(deals, "Lidl")
