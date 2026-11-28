"""Search flights, buses and trains between two cities.

Read by the script itself (public, no keys):
  * Kiwi.com public MCP server: flights with prices and booking links.
  * Open GTFS timetables of FlixBus/FlixTrain, BlaBlaCar Bus and Eurostar: direct
    departures, no prices.
Everything else (Google Flights, Skyscanner, FlixBus / BlaBlaCar / Eurostar prices,
NS, NS International) is returned as a pre-filled link for the browser.

Usage (from the project root):
    python .claude/skills/travel/search_trips.py Barcelona --date 2026-12-18
    python .claude/skills/travel/search_trips.py Barcelona --date 2026-12-18 --return 2026-12-22
    python .claude/skills/travel/search_trips.py Paris --date 2026-12-18 --mode bus,train
    python .claude/skills/travel/search_trips.py BCN --from AMS --date 2026-12-18 --mode flight --max-stops 0 --flex 2 --json

Other scripts can import it:
    sys.path.insert(0, ".claude/skills/travel")  # .claude isn't an importable package
    from search_trips import search
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from providers import gtfs, kiwi, links  # noqa: E402
from providers.common import fold  # noqa: E402

HOME = "Rotterdam"
HOME_AIRPORTS = ["RTM", "AMS", "EIN"]     # practical airports from Rotterdam
MODES = ["flight", "bus", "train"]
PLURALS = {"flights": "flight", "buses": "bus", "trains": "train"}


def airports(place: str, override: str | None) -> list[str]:
    if override:
        return [a.strip().upper() for a in override.split(",") if a.strip()]
    return HOME_AIRPORTS if fold(place) == fold(HOME) else [place]


def search(origin, dest, day, ret=None, modes=MODES, flex=0, adults=1, max_stops=None,
           cabin_bag=False, hold_bag=False, from_airports=None, to_airports=None,
           depart_at="08:00", refresh=False) -> dict:
    """Returns {"trips": [Trip], "links": [dict], "errors": [str]}."""
    trips, errors, out_links = [], [], []
    fly_from, fly_to = airports(origin, from_airports), airports(dest, to_airports)

    def add(mode, site, url, note=""):
        if url:
            out_links.append({"mode": mode, "site": site, "url": url, "note": note})

    def timetable(name):
        found, errs = gtfs.search(name, origin, dest, day, "outbound", refresh)
        if ret:
            found2, errs2 = gtfs.search(name, dest, origin, ret, "return")
            found, errs = found + found2, errs + errs2
        return [t for t in found if t.mode in modes], errs

    with ThreadPoolExecutor(4) as pool:
        jobs = []
        if "flight" in modes:
            jobs.append(("Kiwi.com", pool.submit(kiwi.search, fly_from, fly_to, day, ret, flex,
                                                 adults, max_stops, cabin_bag, hold_bag)))
        for name, conf in gtfs.FEEDS.items():
            # FlixBus's feed also holds FlixTrain, so it serves both modes.
            if conf["mode"] in modes or (name == "FlixBus" and "train" in modes):
                jobs.append((name, pool.submit(timetable, name)))
        for name, job in jobs:
            try:
                found, errs = job.result()
                trips += found
                errors += errs
            except Exception as e:      # one broken source must not hide the others
                errors.append(f"{name}: {type(e).__name__}: {e}")

    if "flight" in modes:
        # Nonstops first: odd connections often use a remote airport.
        flights = sorted((t for t in trips if t.mode == "flight"), key=lambda t: t.stops)
        for o in fly_from:
            for d in fly_to:
                add("flight", f"Google Flights {o}-{d}", links.google_flights(o, d, day, ret),
                    "exact dates; its date grid shows other days")
                # Skyscanner needs airport codes: take the ones Kiwi resolved city names to.
                so = o if links.is_iata(o) else next((t.origin for t in flights), "")
                sd = d if links.is_iata(d) else next((t.destination for t in flights), "")
                if so and sd:
                    add("flight", f"Skyscanner {so}-{sd}", links.skyscanner(so, sd, day, ret, adults),
                        "for the user to open: shows a CAPTCHA to automated browsers")
    if "bus" in modes:
        url = links.flixbus(origin, dest, day, ret, adults)
        add("bus", "FlixBus", url or "https://www.flixbus.nl/",
            "live prices, includes transfers" if url else "city not found: use the search form")
        add("bus", "BlaBlaCar", links.blablacar(origin, dest, day, adults),
            "carpool + BlaBlaCar Bus, live prices")
        if ret:
            add("bus", "BlaBlaCar (return)", links.blablacar(dest, origin, ret, adults))
    if "train" in modes:
        add("train", "Eurostar", links.eurostar(origin, dest, day, ret, adults),
            "live prices, includes transfers")
        add("train", "NS International", links.NS_INTERNATIONAL,
            "international trains: fill in the form")
        add("train", "NS", links.ns(origin, dest, day, depart_at), "only inside the Netherlands")
        if ret:
            add("train", "NS (return)", links.ns(dest, origin, ret, depart_at),
                "only inside the Netherlands")
        add("train", "Deutsche Bahn", links.DB, "for the user to open: blocks automated access")
    return {"trips": trips, "links": out_links, "errors": errors}


def _leg(x: dict) -> str:
    d, a = datetime.fromisoformat(x["depart"]), datetime.fromisoformat(x["arrive"])
    plus = (a.date() - d.date()).days
    stops = "direct" if not x["stops"] else f"{x['stops']} stop ({', '.join(x['via'])})"
    return (f"{x['origin']} {d:%a %d %b %H:%M} -> {x['destination']} {a:%H:%M}"
            f"{f' (+{plus})' if plus > 0 else ''}, {x['duration_min'] // 60}h{x['duration_min'] % 60:02d}, "
            f"{stops}, {'/'.join(x['carriers'])}" + "".join(f" [{n}]" for n in x["notes"]))


def _row(t) -> str:
    price = f"{t.price:.0f} {t.currency}" if t.price is not None else "price: see link"
    s = f"  {price:>15}  {_leg(asdict(t))}"
    if t.inbound:
        s += f"\n{'':17}  back: {_leg(t.inbound)}"
    return s + (f"\n{'':17}  {t.url}" if t.url else "")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("to", help="destination city (or IATA code for flights)")
    p.add_argument("--from", dest="origin", default=HOME)
    p.add_argument("--date", required=True, type=date.fromisoformat, help="YYYY-MM-DD")
    p.add_argument("--return", dest="ret", type=date.fromisoformat, help="YYYY-MM-DD")
    p.add_argument("--mode", default=",".join(MODES), help="comma list: flight,bus,train")
    p.add_argument("--flex", type=int, default=0, choices=range(0, 11), metavar="0-10",
                   help="flights: +/- days around the dates")
    p.add_argument("--adults", type=int, default=1, choices=range(1, 10), metavar="1-9")
    p.add_argument("--max-stops", type=int, help="flights: 0 = nonstop only")
    p.add_argument("--cabin-bag", action="store_true", help="flights: price incl. a cabin bag")
    p.add_argument("--hold-bag", action="store_true", help="flights: price incl. a checked bag")
    p.add_argument("--from-airports", help="e.g. RTM,AMS,EIN,BRU,CRL")
    p.add_argument("--to-airports", help="e.g. CDG,ORY,BVA")
    p.add_argument("--time", default="08:00", help="NS planner departure time")
    p.add_argument("--limit", type=int, default=10, help="results per source and direction")
    p.add_argument("--refresh", action="store_true", help="download the timetables again")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()

    modes = [PLURALS.get(m.strip(), m.strip()) for m in a.mode.lower().split(",")]
    if bad := [m for m in modes if m not in MODES]:
        p.error(f"unknown mode {bad}; use {MODES}")
    if a.date < datetime.now(ZoneInfo("Europe/Amsterdam")).date():
        p.error("--date is in the past")
    if a.ret and a.ret < a.date:
        p.error("--return is before --date")
    if fold(a.origin) == fold(a.to):
        p.error("origin and destination are the same")

    r = search(a.origin, a.to, a.date, a.ret, modes, a.flex, a.adults, a.max_stops, a.cabin_bag,
               a.hold_bag, a.from_airports, a.to_airports, a.time, a.refresh)
    groups: dict[tuple, list] = {}
    for t in r["trips"]:
        groups.setdefault((t.mode, t.provider, t.direction), []).append(t)
    shown = {}
    for k, v in groups.items():
        shown[k] = v[:a.limit]
        # Flights are cheapest-first, timetables earliest-first: never hide the quickest.
        fastest = min(v, key=lambda t: t.duration_min + (t.inbound or {}).get("duration_min", 0))
        if fastest not in shown[k]:
            shown[k].append(fastest)

    if a.json:
        print(json.dumps({"trips": [asdict(t) for v in shown.values() for t in v],
                          "total_found": {"/".join(k): len(v) for k, v in groups.items()},
                          "links": r["links"], "errors": r["errors"]}, ensure_ascii=False, indent=1))
        return 0
    for k, v in shown.items():
        print(f"\n== {k[0]}: {k[1]} ({k[2]}) - {len(v)} of {len(groups[k])}")
        for t in v:
            print(_row(t))
    if not shown:
        print("No trips found by the script; check the links.")
    print("\n== links")
    for link in r["links"]:
        print(f"  {link['site']}: {link['url']}" + (f"  ({link['note']})" if link["note"] else ""))
    for e in r["errors"]:
        print(f"!! {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
