"""Shared bits for the supermarket scrapers."""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import asdict, dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Amsterdam")

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "nl-NL,nl;q=0.9,en;q=0.8",
}


@dataclass
class Deal:
    store: str
    title: str
    deal: str                    # human-readable deal, e.g. "1+1 gratis" or "€2.49 (was €2.75)"
    price: float | None = None   # deal price if known
    old_price: float | None = None
    unit: str = ""               # e.g. "500 g", "per stuk"
    category: str = ""
    valid_from: str = ""         # YYYY-MM-DD
    valid_until: str = ""        # YYYY-MM-DD
    url: str = ""
    loyalty_only: bool = False   # needs Lidl Plus / app etc.

    def to_dict(self) -> dict:
        return asdict(self)

    def is_active(self, day: date) -> bool:
        if self.valid_from and date.fromisoformat(self.valid_from) > day:
            return False
        if self.valid_until and date.fromisoformat(self.valid_until) < day:
            return False
        return True


class LayoutChanged(RuntimeError):
    """The page downloaded fine, but the deals are no longer where we look for them."""


# Last downloaded HTML per URL, so a failing page can be saved for repair.
last_pages: dict[str, str] = {}


def get_html(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers=BROWSER_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    last_pages[url] = html
    return html


def require_deals(deals: list, store: str, minimum: int = 5) -> list:
    """A deals page with (almost) nothing on it means our parser is broken."""
    if len(deals) < minimum:
        raise LayoutChanged(f"{store}: only {len(deals)} deals parsed (expected at least {minimum})")
    missing_text = sum(1 for d in deals if not d.title or not d.deal)
    if missing_text > len(deals) / 2:
        raise LayoutChanged(f"{store}: {missing_text}/{len(deals)} deals have no title or deal text")
    return deals


def to_day(value) -> str:
    """Epoch seconds / ISO string -> 'YYYY-MM-DD' in Dutch time."""
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        return datetime.fromtimestamp(int(value), TZ).date().isoformat()
    text = str(value).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return text[:10]
    if dt.tzinfo:
        dt = dt.astimezone(TZ)
    return dt.date().isoformat()


def euro(value: float | None) -> str:
    return "" if value is None else f"€{value:.2f}"


def extract_after_key(text: str, key: str, occurrence: int = -1):
    """Decode the JSON value that follows `"key":` in a big blob of text."""
    matches = list(re.finditer(rf'"{re.escape(key)}":', text))
    candidates = matches if occurrence == -1 else [matches[occurrence]]
    decoder = json.JSONDecoder()
    for m in candidates:
        try:
            value, _ = decoder.raw_decode(text, m.end())
        except json.JSONDecodeError:
            continue
        if isinstance(value, list):
            return value
    return None
