"""Direct bus/train departures from the operators' own open GTFS timetables.

Each feed is converted to a small SQLite file in cache/. Timetables have no
prices; only direct trips are found (the operators' sites also sell transfers).
"""

from __future__ import annotations

import csv
import io
import os
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .common import CACHE_DIR, Trip, http_get, is_fresh, stop_matches

DAY = 24 * 3600
FEEDS = {
    "FlixBus": {"mode": "bus", "max_age": 3 * DAY, "feed": "flixbus",
                "url": "https://gtfs.gis.flix.tech/gtfs_generic_eu.zip"},
    "BlaBlaCar Bus": {"mode": "bus", "max_age": DAY, "feed": "blablacar_bus",
                      "url": "https://www.data.gouv.fr/api/1/datasets/r/fd54f81f-4389-4e73-be75-491133d011c3"},
    "Eurostar": {"mode": "train", "max_age": DAY, "feed": "eurostar",
                 "url": "https://integration-storage.dm.eurostar.com/gtfs-prod/gtfs_static_commercial_v2.zip"},
}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _secs(s: str) -> int | None:
    if not s or not s.strip():
        return None
    h, m, sec = s.split(":")
    return int(h) * 3600 + int(m) * 60 + int(sec)


def _build(zip_path: Path, db_path: Path) -> None:
    """GTFS zip -> SQLite, via a temp file so a failure keeps the old one."""
    fd, tmp = tempfile.mkstemp(suffix=".db", dir=CACHE_DIR)
    os.close(fd)
    try:
        with zipfile.ZipFile(zip_path) as z, closing(sqlite3.connect(tmp)) as db:
            names = set(z.namelist())

            def rows(name):
                if name in names:
                    with z.open(name) as f:
                        yield from csv.DictReader(io.TextIOWrapper(f, "utf-8-sig"))

            db.executescript("""
                CREATE TABLE stop(id PRIMARY KEY, name, tz, code);
                CREATE TABLE trip(id PRIMARY KEY, service, route, number);
                CREATE TABLE route(id PRIMARY KEY, name, type);
                CREATE TABLE cal(service, days, start, end);
                CREATE TABLE calx(service, day, type);
                CREATE TABLE st(trip, seq INT, stop, arr INT, dep INT, pickup INT, dropoff INT);
                CREATE TABLE meta(tz);""")
            tz = next(rows("agency.txt"))["agency_timezone"]
            db.execute("INSERT INTO meta VALUES(?)", (tz,))
            db.executemany("INSERT INTO stop VALUES(?,?,?,?)", (
                (r["stop_id"], r["stop_name"], r.get("stop_timezone") or tz, r.get("stop_code"))
                for r in rows("stops.txt")))
            db.executemany("INSERT INTO trip VALUES(?,?,?,?)", (
                (r["trip_id"], r["service_id"], r["route_id"], r.get("trip_short_name") or "")
                for r in rows("trips.txt")))
            db.executemany("INSERT INTO route VALUES(?,?,?)", (
                (r["route_id"], r.get("route_short_name") or "", int(r["route_type"] or 3))
                for r in rows("routes.txt")))
            db.executemany("INSERT INTO cal VALUES(?,?,?,?)", (
                (r["service_id"], "".join(r[d] for d in WEEKDAYS), r["start_date"], r["end_date"])
                for r in rows("calendar.txt")))
            db.executemany("INSERT INTO calx VALUES(?,?,?)", (
                (r["service_id"], r["date"], int(r["exception_type"]))
                for r in rows("calendar_dates.txt")))
            db.executemany("INSERT INTO st VALUES(?,?,?,?,?,?,?)", (
                (r["trip_id"], int(r["stop_sequence"]), r["stop_id"], _secs(r["arrival_time"]),
                 _secs(r["departure_time"]), int(r.get("pickup_type") or 0),
                 int(r.get("drop_off_type") or 0)) for r in rows("stop_times.txt")))
            db.executescript("""CREATE INDEX i1 ON st(stop); CREATE INDEX i2 ON st(trip);
                                CREATE INDEX i3 ON calx(day);""")
            db.commit()
        os.replace(tmp, db_path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def ensure(provider: str, refresh: bool = False) -> tuple[Path, str | None]:
    """(database path, warning). Falls back to an older copy if the download fails."""
    conf = FEEDS[provider]
    CACHE_DIR.mkdir(exist_ok=True)
    db_path = CACHE_DIR / f"{conf['feed']}.db"
    if not refresh and is_fresh(db_path, conf["max_age"]):
        return db_path, None
    zip_path = CACHE_DIR / f"{conf['feed']}.zip"
    try:
        zip_path.write_bytes(http_get(conf["url"], timeout=180))
        _build(zip_path, db_path)
    except Exception as e:
        if not db_path.exists():
            raise
        return db_path, f"{provider}: timetable update failed ({e}), using the older copy"
    finally:
        zip_path.unlink(missing_ok=True)
    return db_path, None


def _active(db, day: date) -> set[str]:
    """Services running on this service day."""
    d = day.strftime("%Y%m%d")
    on = {s for s, days in db.execute("SELECT service, days FROM cal WHERE start<=? AND end>=?", (d, d))
          if days[day.weekday()] == "1"}
    for service, kind in db.execute("SELECT service, type FROM calx WHERE day=?", (d,)):
        (on.add if kind == 1 else on.discard)(service)
    return on


def stop_code(provider: str, city: str) -> str | None:
    """Station code of a city in an already downloaded feed (Eurostar: UIC code)."""
    path = CACHE_DIR / f"{FEEDS[provider]['feed']}.db"
    if not path.exists():
        return None
    with closing(sqlite3.connect(path)) as db:
        for name, code in db.execute("SELECT name, code FROM stop ORDER BY length(id), id"):
            if code and stop_matches(name, city):
                return code
    return None


def _airports(stop: str, city: str) -> int:
    """1 if the stop is an airport the user didn't ask for."""
    return int(any(w in stop.lower() for w in ("airport", "roissy")) and "airport" not in city.lower())


def search(provider: str, origin: str, dest: str, day: date, direction: str = "outbound",
           refresh: bool = False) -> tuple[list[Trip], list[str]]:
    path, warning = ensure(provider, refresh)
    warnings = [warning] if warning else []
    trips: dict[tuple, Trip] = {}
    ranks: dict[tuple, tuple] = {}
    with closing(sqlite3.connect(path)) as db:
        feed_tz = ZoneInfo(db.execute("SELECT tz FROM meta").fetchone()[0])
        stops = {i: (n, tz) for i, n, tz in db.execute("SELECT id, name, tz FROM stop")}
        a = [(i,) for i, (n, _) in stops.items() if stop_matches(n, origin)]
        b = [(i,) for i, (n, _) in stops.items() if stop_matches(n, dest)]
        if not a or not b:
            return [], warnings
        db.execute("CREATE TEMP TABLE a(id PRIMARY KEY)")
        db.execute("CREATE TEMP TABLE b(id PRIMARY KEY)")
        db.executemany("INSERT INTO a VALUES(?)", a)
        db.executemany("INSERT INTO b VALUES(?)", b)
        pairs = db.execute("""
            SELECT o.trip, t.service, r.name, r.type, t.number, o.stop, d.stop, o.dep, d.arr
            FROM st o JOIN st d ON d.trip=o.trip AND d.seq>o.seq
            JOIN trip t ON t.id=o.trip JOIN route r ON r.id=t.route
            WHERE o.stop IN (SELECT id FROM a) AND d.stop IN (SELECT id FROM b)
              AND o.pickup<>1 AND d.dropoff<>1 AND o.dep IS NOT NULL AND d.arr IS NOT NULL
            """).fetchall()
        # Times count from the service day in the feed's own timezone (FlixBus: UTC) and
        # can exceed 24h, so neighbouring service days can also depart on `day` locally.
        for offset in (-2, -1, 0, 1):
            sday = day + timedelta(days=offset)
            active = _active(db, sday)
            base = (datetime.combine(sday, time(12), feed_tz).astimezone(timezone.utc)
                    - timedelta(hours=12))
            for trip, service, rname, rtype, number, so, sd, dep, arr in pairs:
                if service not in active:
                    continue
                t0, t1 = base + timedelta(seconds=dep), base + timedelta(seconds=arr)
                l0 = t0.astimezone(ZoneInfo(stops[so][1]))
                l1 = t1.astimezone(ZoneInfo(stops[sd][1]))
                if l0.date() != day:
                    continue
                mins = int((t1 - t0).total_seconds() // 60)
                # One row per vehicle: prefer stops in the city over airports, then quickest.
                key = (trip, sday)
                rank = (_airports(stops[so][0], origin) + _airports(stops[sd][0], dest), mins)
                if key in ranks and ranks[key] <= rank:
                    continue
                ranks[key] = rank
                is_rail = rtype == 2 or 100 <= rtype < 200
                label = "FlixTrain" if provider == "FlixBus" and is_rail else provider
                # Eurostar's route names are internal codes; its train number is useful.
                line = number if provider != "FlixBus" else rname
                trips[key] = Trip(
                    mode="train" if is_rail else "bus", provider=label, direction=direction,
                    origin=stops[so][0], destination=stops[sd][0], duration_min=mins,
                    depart=l0.replace(tzinfo=None).isoformat(),
                    arrive=l1.replace(tzinfo=None).isoformat(),
                    carriers=[line or label])
    # The same vehicle can appear under several trip ids.
    unique = {(t.provider, t.depart, t.arrive, t.origin, t.destination): t for t in trips.values()}
    return sorted(unique.values(), key=lambda t: t.depart), warnings
