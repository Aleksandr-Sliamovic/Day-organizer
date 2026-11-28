"""Flights from Kiwi.com's public MCP server (https://mcp.kiwi.com, no key)."""

from __future__ import annotations

import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from .common import UA, Trip

URL = "https://mcp.kiwi.com"


def _call(args: dict) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search-flight", "arguments": args}}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {
        "Content-Type": "application/json", "User-Agent": UA,
        "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(req, timeout=90) as r:
        raw = r.read().decode("utf-8")
    # The answer is a server-sent-event stream; the result is in a `data:` line.
    lines = [line[5:] for line in raw.splitlines() if line.startswith("data:")] or [raw]
    msg = json.loads(lines[-1])
    if "error" in msg:
        raise RuntimeError(msg["error"].get("message", msg["error"]))
    result = msg["result"]
    text = result["content"][0]["text"] if result.get("content") else ""
    if result.get("isError"):
        raise RuntimeError(text[:300] or "unknown Kiwi error")
    data = json.loads(text)
    if "itineraries" not in data:
        raise RuntimeError(f"unexpected Kiwi answer: {text[:200]}")
    return data


def _leg(leg: dict) -> dict:
    segs = leg["segments"]
    notes = [f"airport change: lands {a['to']}, departs {b['from']}"
             for a, b in zip(segs, segs[1:]) if a["to"] != b["from"]]
    return {"origin": leg["from"], "destination": leg["to"], "depart": leg["departureTime"],
            "arrive": leg["arrivalTime"], "duration_min": leg["durationSeconds"] // 60,
            "stops": leg["stops"], "via": leg["route"][1:-1],
            "carriers": list(dict.fromkeys(s["carrierName"] for s in segs)), "notes": notes}


def _trip(it: dict, currency: str) -> Trip:
    return Trip(mode="flight", provider="Kiwi.com", price=it["price"], currency=currency,
                baggage=it.get("baggage") or {}, url=it.get("bookingUrl", ""),
                inbound=_leg(it["inbound"]) if it.get("inbound") else None,
                **_leg(it["outbound"]))


def search(origins: list[str], destinations: list[str], day: date, ret: date | None = None,
           flex: int = 0, adults: int = 1, max_stops: int | None = None,
           cabin_bag: bool = False, hold_bag: bool = False) -> tuple[list[Trip], list[str]]:
    """Every origin/destination pair; (trips sorted by price, errors).

    Prices are totals for all passengers.
    """
    jobs = []
    for o in origins:
        for d in destinations:
            a = {"flyFrom": o, "flyTo": d, "departureDate": day.strftime("%d/%m/%Y"),
                 "departureDateFlexDays": flex, "adults": adults, "currency": "EUR",
                 "sort": "price"}
            if ret:
                a |= {"returnDate": ret.strftime("%d/%m/%Y"), "returnDateFlexDays": flex}
            if cabin_bag:
                a["adults_hand_bags"] = [1] * adults
            if hold_bag:
                a["adults_hold_bags"] = [1] * adults
            # Kiwi returns at most 15 results, so nonstops can be crowded out by
            # cheap self-transfers: always ask for nonstops separately too.
            jobs.append(a | {"max_sector_stopovers": 0})
            if max_stops != 0:
                jobs.append(a | ({} if max_stops is None else {"max_sector_stopovers": max_stops}))

    def run(args):
        try:
            data = _call(args)
            cur = data.get("currency", "EUR")
            return [_trip(it, cur) for it in data["itineraries"]], None
        except Exception as e:
            return [], f"Kiwi {args['flyFrom']}-{args['flyTo']}: {type(e).__name__}: {e}"

    trips: dict[tuple, Trip] = {}
    errors = []
    with ThreadPoolExecutor(3) as pool:
        for found, err in pool.map(run, jobs):
            if err:
                errors.append(err)
            for t in found:
                i = t.inbound or {}
                key = (t.origin, t.destination, t.depart, t.arrive, tuple(t.via), tuple(t.carriers),
                       i.get("depart"), i.get("arrive"), tuple(i.get("via", [])))
                if key not in trips or t.price < trips[key].price:
                    trips[key] = t
    return sorted(trips.values(), key=lambda t: t.price), list(dict.fromkeys(errors))
