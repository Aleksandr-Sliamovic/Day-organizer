"""Pre-filled search pages, opened in the browser for live prices."""

from __future__ import annotations

import json
import re
from datetime import date
from urllib.parse import quote, urlencode

from . import gtfs
from .common import CACHE_DIR, city_names, fold, http_get

CITIES_FILE = CACHE_DIR / "flixbus-cities.json"
# NS needs exact station names; a bare city name is only right for smaller places.
NS_STATIONS = {c: f"{c} Centraal" for c in
               ("Rotterdam", "Amsterdam", "Utrecht", "Den Haag", "Eindhoven", "Leiden", "Arnhem",
                "Amersfoort")}
NS_STATIONS |= {"Almere": "Almere Centrum", "The Hague": "Den Haag Centraal",
                "Schiphol": "Schiphol Airport"}
NS_INTERNATIONAL = "https://www.nsinternational.com/en/traintickets-v3/#/search"
DB = "https://int.bahn.de/en"


def is_iata(code: str) -> bool:
    return bool(re.fullmatch(r"[A-Z]{3}", code))


def google_flights(o: str, d: str, day: date, ret: date | None) -> str:
    q = (f"Flights from {o} to {d} on {day} through {ret}" if ret
         else f"One way flights from {o} to {d} on {day}")
    return "https://www.google.com/travel/flights?" + urlencode({"q": q, "curr": "EUR", "hl": "en"})


def skyscanner(o: str, d: str, day: date, ret: date | None, adults: int) -> str:
    parts = [o.lower(), d.lower(), day.strftime("%y%m%d")] + ([ret.strftime("%y%m%d")] if ret else [])
    return f"https://www.skyscanner.net/transport/flights/{'/'.join(parts)}/?adultsv2={adults}"


def flixbus_city(city: str) -> str | None:
    """FlixBus city id, read once from the public 'coach to <city>' page."""
    known = json.loads(CITIES_FILE.read_text("utf-8")) if CITIES_FILE.exists() else {}
    slug = fold(city_names(city)[0]).replace(" ", "-")
    if slug in known:
        return known[slug]
    try:
        html = http_get(f"https://www.flixbus.co.uk/coach/{slug}", 30).decode("utf-8", "replace")
    except Exception:
        return None
    ids = set(re.findall(r"departureCity=([0-9a-f]{8}-[0-9a-f-]{27})", html))
    if len(ids) != 1:
        return None
    known[slug] = ids.pop()
    CACHE_DIR.mkdir(exist_ok=True)
    CITIES_FILE.write_text(json.dumps(known, indent=1, sort_keys=True), "utf-8")
    return known[slug]


def flixbus(o: str, d: str, day: date, ret: date | None, adults: int) -> str | None:
    a, b = flixbus_city(o), flixbus_city(d)
    if not (a and b):
        return None
    q = {"departureCity": a, "arrivalCity": b, "rideDate": day.strftime("%d.%m.%Y"), "adult": adults}
    if ret:
        q |= {"backRide": 1, "backRideDate": ret.strftime("%d.%m.%Y")}
    return "https://shop.flixbus.nl/search?" + urlencode(q)


def blablacar(o: str, d: str, day: date, adults: int) -> str:
    return "https://www.blablacar.nl/search?" + urlencode(
        {"fn": city_names(o)[0], "tn": city_names(d)[0], "db": day.isoformat(), "seats": adults})


def eurostar(o: str, d: str, day: date, ret: date | None, adults: int) -> str | None:
    a, b = gtfs.stop_code("Eurostar", o), gtfs.stop_code("Eurostar", d)
    if not (a and b):
        return None
    q = {"adult": adults, "origin": a, "destination": b, "outbound": day.isoformat()}
    if ret:
        q["inbound"] = ret.isoformat()
    return "https://www.eurostar.com/search/nl-nl?" + urlencode(q)


def ns(o: str, d: str, day: date, at: str) -> str:
    q = {"vertrek": NS_STATIONS.get(o, o), "vertrektype": "treinstation",
         "aankomst": NS_STATIONS.get(d, d), "aankomsttype": "treinstation",
         "tijd": f"{day}T{at}", "type": "vertrek"}
    return "https://www.ns.nl/en/journeyplanner/#/?" + urlencode(q, quote_via=quote)
