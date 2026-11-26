"""Public transport disruptions and changes in Rotterdam today.

Two free public sources, no API keys:
  * OVapi GTFS-realtime alerts (gtfs.ovapi.nl/nl/alerts.pb): the official
    passenger messages (KV15) of RET metro/tram/bus, waterbus and the other
    bus operators. Filtered to RET/waterbus lines and stops in the Rotterdam area.
  * RijdenDeTreinen Atom feed (rijdendetreinen.nl/en/rss): NS train disruptions
    and engineering works. Filtered to lines touching Rotterdam-area stations.

Usage:
    python .claude/skills/transport/fetch_transport.py                # today, Rotterdam
    python .claude/skills/transport/fetch_transport.py --search 23    # only alerts about line 23 / matching text
    python .claude/skills/transport/fetch_transport.py --date 2026-12-01
    python .claude/skills/transport/fetch_transport.py --all-trains   # nationwide train disruptions
    python .claude/skills/transport/fetch_transport.py --json
    python .claude/skills/transport/fetch_transport.py --refresh      # ignore the 10-minute cache

Other scripts can import it:
    sys.path.insert(0, ".claude/skills/transport")  # .claude isn't an importable package
    from fetch_transport import get_transport
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Amsterdam")
SKILL_DIR = Path(__file__).resolve().parent
CACHE_DIR = SKILL_DIR / "cache"
INDEX_FILE = CACHE_DIR / "gtfs-index.json"   # route/stop names, refreshed weekly
INDEX_MAX_AGE = 7 * 24 * 3600
FEED_MAX_AGE = 10 * 60                      # disruptions change; cache feeds 10 min

ALERTS_URL = "http://gtfs.ovapi.nl/nl/alerts.pb"
GTFS_URL = "http://gtfs.ovapi.nl/nl/gtfs-nl.zip"
TRAINS_URL = "https://www.rijdendetreinen.nl/en/rss"
UA = {"User-Agent": "Mozilla/5.0 (Day-organizer personal script)"}

# Greater Rotterdam: Schiedam/Vlaardingen to Capelle/Krimpen, Rodenrijs to Barendrecht/Spijkenisse.
LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = 51.82, 52.01, 4.20, 4.65
LOCAL_AGENCIES = {"RET", "WATERBUS"}
# A train disruption is local if its title/text names one of these.
TRAIN_KEYWORDS = [
    "rotterdam", "schiedam", "delft", "dordrecht", "gouda", "capelle", "nieuwerkerk",
    "barendrecht", "lansingerland", "zoetermeer", "hoek van holland", "maassluis",
    "vlaardingen", "breda", "den haag", "the hague", "schiphol",
]

ROUTE_TYPES = {0: "tram", 1: "metro", 2: "train", 3: "bus", 4: "ferry", 7: "funicular"}
CAUSES = {1: "unknown", 2: "other", 3: "technical problem", 4: "strike", 5: "demonstration",
          6: "accident", 7: "holiday", 8: "weather", 9: "maintenance", 10: "construction",
          11: "police activity", 12: "medical emergency"}
EFFECTS = {1: "no service", 2: "reduced service", 3: "significant delays", 4: "detour",
           5: "additional service", 6: "modified service", 7: "other", 8: "unknown",
           9: "stop moved", 10: "no effect", 11: "accessibility issue"}


# ---------------------------------------------------------------- data classes

@dataclass
class Alert:
    source: str              # "ov" (RET/bus/tram/metro/ferry) or "train"
    title: str
    details: str
    lines: list[str] = field(default_factory=list)   # e.g. ["RET metro D", "RET tram 23"]
    stops: list[str] = field(default_factory=list)   # stop names in Rotterdam area
    cause: str = ""
    effect: str = ""
    start: str = ""          # ISO datetime or ""
    end: str = ""
    status: str = "active"   # active | upcoming | resolved | planned works
    new_today: bool = False  # started today (vs. long-running)
    url: str = ""


# ---------------------------------------------------------------- tiny protobuf reader

def _varint(b: bytes, i: int) -> tuple[int, int]:
    r = s = 0
    while True:
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        s += 7
        if c < 0x80:
            return r, i


def _fields(b: bytes):
    """Yield (field_number, value) for a protobuf message (no schema needed)."""
    i, n = 0, len(b)
    while i < n:
        key, i = _varint(b, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _varint(b, i)
        elif wt == 2:
            ln, i = _varint(b, i)
            v = b[i:i + ln]
            i += ln
        elif wt == 1:
            v, i = b[i:i + 8], i + 8
        elif wt == 5:
            v, i = b[i:i + 4], i + 4
        else:
            raise ValueError(f"unsupported wire type {wt}")
        yield num, v


def _translated(b: bytes) -> str:
    texts = {}
    for num, v in _fields(b):
        if num == 1:
            t = dict(_fields(v))
            texts[t.get(2, b"").decode()] = t.get(1, b"").decode()
    return texts.get("en") or texts.get("nl") or next(iter(texts.values()), "")


# ---------------------------------------------------------------- HTTP helpers

def _get(url: str, timeout: int = 30) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def _cached(name: str, url: str, refresh: bool) -> bytes:
    path = CACHE_DIR / name
    if not refresh and path.exists() and time.time() - path.stat().st_mtime < FEED_MAX_AGE:
        return path.read_bytes()
    data = _get(url)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


class _HttpRangeFile(io.RawIOBase):
    """Seekable file over HTTP range requests, so zipfile can pull single
    small members (routes.txt, stops.txt) out of the 300 MB national GTFS zip."""

    def __init__(self, url: str):
        self.url, self.pos = url, 0
        req = urllib.request.Request(url, method="HEAD", headers=UA)
        with urllib.request.urlopen(req, timeout=30) as r:
            self.size = int(r.headers["Content-Length"])

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos

    def seek(self, offset, whence=0):
        self.pos = {0: offset, 1: self.pos + offset, 2: self.size + offset}[whence]
        return self.pos

    def readinto(self, buf):
        if self.pos >= self.size:
            return 0
        end = min(self.size, self.pos + len(buf)) - 1
        req = urllib.request.Request(self.url, headers={**UA, "Range": f"bytes={self.pos}-{end}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        buf[:len(data)] = data
        self.pos += len(data)
        return len(data)


# ---------------------------------------------------------------- GTFS index (names)

def _route_kind(rt: str) -> str:
    t = int(rt or 3)
    if t >= 100:  # extended GTFS types: 1xx rail, 4xx metro, 7xx bus, 9xx tram, 1000/1200 ferry
        t = {1: 2, 4: 1, 7: 3, 9: 0, 10: 4, 12: 4}.get(t // 100, 3)
    return ROUTE_TYPES.get(t, "line")


def _load_index(refresh: bool = False) -> dict:
    if not refresh and INDEX_FILE.exists() and time.time() - INDEX_FILE.stat().st_mtime < INDEX_MAX_AGE:
        return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    z = zipfile.ZipFile(io.BufferedReader(_HttpRangeFile(GTFS_URL), buffer_size=1 << 20))
    agencies = {r["agency_id"]: r["agency_name"]
                for r in csv.DictReader(io.TextIOWrapper(z.open("agency.txt"), "utf-8-sig"))}
    routes = {}
    for r in csv.DictReader(io.TextIOWrapper(z.open("routes.txt"), "utf-8-sig")):
        routes[r["route_id"]] = {
            "agency": r["agency_id"],
            "name": f'{agencies.get(r["agency_id"], r["agency_id"])} {_route_kind(r["route_type"])} '
                    f'{r["route_short_name"] or r["route_long_name"]}'.strip(),
        }
    stops = {}
    for r in csv.DictReader(io.TextIOWrapper(z.open("stops.txt"), "utf-8-sig")):
        try:
            lat, lon = float(r["stop_lat"]), float(r["stop_lon"])
        except ValueError:
            continue
        if LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX:
            stops[r["stop_id"]] = r["stop_name"]
    index = {"routes": routes, "stops": stops}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_FILE.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    return index


# ---------------------------------------------------------------- sources

def _fmt(ts: int) -> str:
    return datetime.fromtimestamp(ts, TZ).isoformat(timespec="minutes") if ts else ""


def _ov_alerts(day: date, refresh: bool) -> list[Alert]:
    index = _load_index(refresh=False)
    routes, stops = index["routes"], index["stops"]
    data = _cached("alerts.pb", ALERTS_URL, refresh)
    day_start = datetime.combine(day, datetime.min.time(), TZ)
    day_end = day_start + timedelta(days=1)
    out: dict[str, Alert] = {}

    for num, entity in _fields(data):
        if num != 2:
            continue
        for num2, raw in _fields(entity):
            if num2 != 5:
                continue
            periods, route_ids, stop_ids = [], set(), set()
            title = details = url = ""
            cause = effect = 0
            for f, v in _fields(raw):
                if f == 1:
                    p = dict(_fields(v))
                    periods.append((p.get(1, 0), p.get(2, 0)))
                elif f == 5:
                    sel = dict(_fields(v))
                    if 2 in sel:
                        route_ids.add(sel[2].decode())
                    if 5 in sel:
                        stop_ids.add(sel[5].decode())
                elif f == 6:
                    cause = v
                elif f == 7:
                    effect = v
                elif f == 8:
                    url = _translated(v)
                elif f == 10:
                    title = _translated(v)
                elif f == 11:
                    details = _translated(v)

            local_stops = sorted({stops[s] for s in stop_ids if s in stops})
            local_lines = {routes[r]["name"] for r in route_ids
                           if r in routes and routes[r]["agency"] in LOCAL_AGENCIES}
            if not local_stops and not local_lines:
                continue
            # lines of other operators are interesting only when they stop in Rotterdam
            lines = sorted(local_lines | {routes[r]["name"] for r in route_ids if r in routes})

            # active on `day`? (no period = always active)
            hit = None
            for s, e in periods or [(0, 0)]:
                ps = datetime.fromtimestamp(s, TZ) if s else day_start - timedelta(days=3650)
                pe = datetime.fromtimestamp(e, TZ) if e else day_end + timedelta(days=3650)
                if ps < day_end and pe > day_start:
                    hit = (s, e)
                    break
            if not hit:
                continue
            s, e = hit
            now = datetime.now(TZ)
            status = "upcoming" if s and datetime.fromtimestamp(s, TZ) > now else "active"
            if e and datetime.fromtimestamp(e, TZ) < now:
                status = "resolved"

            key = title.strip().lower()
            if key in out:  # same message published per stop/line: merge
                a = out[key]
                a.lines = sorted(set(a.lines) | set(lines))
                a.stops = sorted(set(a.stops) | set(local_stops))
                continue
            out[key] = Alert(
                source="ov", title=title.strip(), details=details.strip(), lines=lines,
                stops=local_stops, cause=CAUSES.get(cause, ""), effect=EFFECTS.get(effect, ""),
                start=_fmt(s), end=_fmt(e), status=status,
                new_today=bool(s) and datetime.fromtimestamp(s, TZ).date() == day, url=url,
            )
    return list(out.values())


def _train_alerts(day: date, refresh: bool, all_trains: bool) -> list[Alert]:
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(_cached("trains.xml", TRAINS_URL, refresh))
    out = []
    for e in root.findall("a:entry", ns):
        title = (e.findtext("a:title", "", ns) or "").strip()
        content = (e.findtext("a:content", "", ns) or "").strip()
        summary = (e.findtext("a:summary", "", ns) or "").strip()
        link = e.find("a:link", ns)
        href = link.get("href", "") if link is not None else ""
        eid = e.findtext("a:id", "", ns) or ""
        updated = e.findtext("a:updated", "", ns) or ""
        text = f"{title} {content}".lower()
        if not all_trains and not any(k in text for k in TRAIN_KEYWORDS):
            continue
        if title.lower().startswith("resolved:"):
            status, title = "resolved", title.split(":", 1)[1].strip()
        elif eid.startswith("ew-"):
            status = "planned works"
        else:
            status = "active"
        upd = datetime.fromisoformat(updated) if updated else None
        # the feed lists current items; only keep resolved ones if resolved on `day`
        if status == "resolved" and upd and upd.date() != day:
            continue
        out.append(Alert(
            source="train", title=title, details=content or summary,
            start="", end="", status=status, url=href,
            # links look like .../70048-november-26-2026-damaged-railway-bridge-...
            new_today=f"{day.strftime('%B').lower()}-{day.day}-{day.year}" in href,
        ))
    return out


# ---------------------------------------------------------------- public API

def get_transport(day: date | None = None, search: str = "", refresh: bool = False,
                  all_trains: bool = False) -> tuple[list[Alert], list[str]]:
    """Return (alerts, errors). One failing source never breaks the other."""
    day = day or datetime.now(TZ).date()
    alerts, errors = [], []
    for name, fn in (("trains (rijdendetreinen.nl)", lambda: _train_alerts(day, refresh, all_trains)),
                     ("RET/bus/tram/metro (gtfs.ovapi.nl)", lambda: _ov_alerts(day, refresh))):
        try:
            alerts += fn()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
    if search:
        term = search.lower()
        pat = re.compile(rf"(?<![\w]){re.escape(term)}(?![\w])") if term.isalnum() else None

        def match(a: Alert) -> bool:
            blob = " ".join([a.title, a.details, *a.lines, *a.stops]).lower()
            return bool(pat.search(blob)) if pat else term in blob
        alerts = [a for a in alerts if match(a)]

    order = {"active": 0, "upcoming": 1, "planned works": 2, "resolved": 3}
    alerts.sort(key=lambda a: (a.source != "train", order.get(a.status, 9), not a.new_today, a.title))
    return alerts, errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", type=date.fromisoformat, help="YYYY-MM-DD (default today)")
    ap.add_argument("--search", default="", help="line number, stop or word to filter on")
    ap.add_argument("--all-trains", action="store_true", help="nationwide train disruptions")
    ap.add_argument("--refresh", action="store_true", help="ignore cached feeds")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    alerts, errors = get_transport(args.date, args.search, args.refresh, args.all_trains)
    if args.json:
        print(json.dumps({"date": (args.date or datetime.now(TZ).date()).isoformat(),
                          "alerts": [asdict(a) for a in alerts], "errors": errors},
                         ensure_ascii=False, indent=1))
    else:
        for src, label in (("train", "TRAINS (NS)"), ("ov", "RET / BUS / TRAM / METRO / FERRY")):
            items = [a for a in alerts if a.source == src]
            print(f"\n== {label}: {len(items)} ==")
            for a in items:
                flags = a.status + (", NEW TODAY" if a.new_today else "")
                print(f"- [{flags}] {a.title}")
                if a.lines:
                    print(f"    lines: {', '.join(a.lines[:8])}")
                if a.stops:
                    print(f"    stops: {', '.join(a.stops[:6])}{' …' if len(a.stops) > 6 else ''}")
                if a.start or a.end:
                    print(f"    period: {a.start or '?'} → {a.end or 'open-ended'}")
                if a.source == "train" and a.details:
                    print("    " + a.details.replace("\n", " "))
        for err in errors:
            print(f"\n!! source failed: {err}")
    return 1 if errors and not alerts else 0


if __name__ == "__main__":
    raise SystemExit(main())
