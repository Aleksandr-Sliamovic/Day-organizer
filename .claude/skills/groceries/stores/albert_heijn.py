"""Albert Heijn bonus deals, read from the public https://www.ah.nl/bonus page."""

from __future__ import annotations

import json
import re

from .common import Deal, require_deals, extract_after_key, get_html, to_day

URL = "https://www.ah.nl/bonus"
BASE = "https://www.ah.nl"

# Categories on the bonus page that aren't groceries at an AH store.
SKIP_CATEGORIES = ("Gall & Gall", "Etos", "AH Voordeelshop", "Online aanbiedingen")


def _label_text(promo: dict) -> str:
    parts = []
    for label in promo.get("promotionLabels") or []:
        for key in ("topText", "centerText", "bottomText"):
            if label.get(key):
                parts.append(str(label[key]).strip())
    text = " ".join(parts)
    # "voor 3.49" / "per 500 gram 0.89" -> add euro sign to the bare price
    return re.sub(r"(?<![\d€])(\d+\.\d{2})\b", r"€\1", text)


def _price(promo: dict) -> float | None:
    for label in promo.get("promotionLabels") or []:
        m = re.fullmatch(r"\s*(\d+\.\d{2})\s*", str(label.get("bottomText") or ""))
        if m:
            return float(m.group(1))
    return None


def fetch() -> list[Deal]:
    html = get_html(URL)
    # Next.js streams its data in self.__next_f.push([1,"..."]) chunks.
    chunks = re.findall(r'self\.__next_f\.push\(\[1,(".*?")\]\)</script>', html, re.S)
    blob = "".join(json.loads(c) for c in chunks)
    categories = extract_after_key(blob, "bonusCategories") or []

    deals: list[Deal] = []
    seen = set()
    for cat in categories:
        cat_title = cat.get("title", "")
        if any(skip in cat_title for skip in SKIP_CATEGORIES):
            continue
        for promo in cat.get("promotions") or []:
            if promo.get("promotionType") == "INCENTIVE" or promo.get("id") in seen:
                continue  # INCENTIVE = online-only perks like free delivery
            seen.add(promo.get("id"))
            unit = promo.get("salesUnitSize") or ""
            deals.append(
                Deal(
                    store="Albert Heijn",
                    title=promo.get("title", "").strip(),
                    deal=_label_text(promo),
                    price=_price(promo),
                    unit=unit,
                    category=cat_title,
                    valid_from=to_day(promo.get("periodStart")),
                    valid_until=to_day(promo.get("periodEnd")),
                    url=BASE + promo["webPath"] if promo.get("webPath") else URL,
                )
            )
    return require_deals(deals, "Albert Heijn")
