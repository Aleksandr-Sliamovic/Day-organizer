"""Shared helpers: HTTP, caching, city-name matching, the Trip record."""

from __future__ import annotations

import re
import time
import unicodedata
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parents[1] / "cache"
UA = "Mozilla/5.0 (Day-organizer personal script)"

# Different spellings of the same city. First entry = English name, used in URLs.
CITY_ALIASES = [
    ["Antwerp", "Antwerpen", "Anvers"], ["Berlin", "Berlijn"],
    ["Brussels", "Brussel", "Bruxelles"], ["Cologne", "Köln", "Keulen", "Koeln"],
    ["Copenhagen", "København", "Kopenhagen"], ["Düsseldorf", "Duesseldorf"],
    ["Florence", "Firenze"], ["Geneva", "Genève"], ["Ghent", "Gent"],
    ["Krakow", "Kraków", "Cracow"], ["Liège", "Luik"], ["Lille", "Rijsel"],
    ["Lisbon", "Lisboa", "Lissabon"], ["London", "Londen", "St Pancras"],
    ["Luxembourg", "Luxemburg"], ["Milan", "Milano", "Milaan"], ["Munich", "München"],
    ["Paris", "Parijs"], ["Prague", "Praha", "Praag"], ["Rome", "Roma"],
    ["The Hague", "Den Haag", "'s-Gravenhage"], ["Venice", "Venezia", "Venetië"],
    ["Vienna", "Wien", "Wenen"], ["Warsaw", "Warszawa", "Warschau"], ["Zurich", "Zürich"],
]


def fold(s: str) -> str:
    """Lower-case, accents stripped, punctuation -> single spaces."""
    s = s.lower().replace("ß", "ss").replace("ø", "o").replace("ł", "l")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def city_names(city: str) -> list[str]:
    """All known spellings of a city, English first."""
    f = fold(city)
    for names in CITY_ALIASES:
        if any(fold(n) == f for n in names):
            return names
    return [city]


def stop_matches(stop_name: str, city: str) -> bool:
    """True if the stop name starts with the city name (whole words)."""
    f = fold(stop_name) + " "
    return any(f.startswith(fold(n) + " ") for n in city_names(city))


def http_get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def is_fresh(path: Path, max_age: float) -> bool:
    return path.exists() and time.time() - path.stat().st_mtime < max_age


@dataclass
class Trip:
    mode: str                       # flight | bus | train
    provider: str                   # Kiwi.com, FlixBus, ...
    origin: str
    destination: str
    depart: str                     # local ISO time, no offset
    arrive: str
    duration_min: int
    direction: str = "outbound"     # or "return"; flights keep the way back in `inbound`
    price: float | None = None      # None = timetable only, see links for live price
    currency: str = "EUR"
    stops: int = 0
    carriers: list[str] = field(default_factory=list)
    via: list[str] = field(default_factory=list)
    baggage: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    inbound: dict | None = None
    url: str = ""
