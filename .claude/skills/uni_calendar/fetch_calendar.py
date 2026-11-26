"""Fetch lectures from my university calendar (iCal feed).

The feed URL is read from UNI_CALENDAR_URL in the project's .env file
(or from the environment). Most timetable systems (e.g. MyTimetable,
rooster.hr.nl) offer an iCal / "subscribe" link that works here.

Usage:
    python .claude/skills/uni_calendar/fetch_calendar.py               # tomorrow
    python .claude/skills/uni_calendar/fetch_calendar.py --today
    python .claude/skills/uni_calendar/fetch_calendar.py --date 2026-12-01
    python .claude/skills/uni_calendar/fetch_calendar.py --days 7      # next 7 days from today
    python .claude/skills/uni_calendar/fetch_calendar.py --json

Other scripts can import it:
    sys.path.insert(0, ".claude/skills/uni_calendar")  # .claude isn't an importable package
    from fetch_calendar import get_events
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

TZ = ZoneInfo("Europe/Amsterdam")
SKILL_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SKILL_DIR.parents[2]  # .claude/skills/<name>/ -> project root
CACHE_FILE = SKILL_DIR / "cache" / "calendar.ics"


@dataclass
class Lecture:
    title: str
    start: datetime
    end: datetime
    location: str
    description: str
    kind: str = ""  # e.g. Lecture, Tutorial, Exam (from the "Type:" line in EUR descriptions)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["start"] = self.start.isoformat()
        d["end"] = self.end.isoformat()
        return d


def _load_env() -> None:
    """Minimal .env loader so we don't need python-dotenv."""
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _calendar_url() -> str:
    _load_env()
    url = os.environ.get("UNI_CALENDAR_URL", "").strip()
    if not url:
        sys.exit("UNI_CALENDAR_URL is not set. Add it to the .env file in the project root.")
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    return url


def fetch_ics() -> bytes:
    """Download the feed; fall back to the last cached copy if offline."""
    url = _calendar_url()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Day-organizer/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_bytes(data)
        return data
    except Exception as exc:  # network error, bad status, etc.
        if CACHE_FILE.exists():
            print(f"[uni_calendar] Fetch failed ({exc}); using cached copy.", file=sys.stderr)
            return CACHE_FILE.read_bytes()
        raise


def _to_local(value) -> datetime:
    if isinstance(value, datetime):
        return value.astimezone(TZ) if value.tzinfo else value.replace(tzinfo=TZ)
    return datetime.combine(value, time.min, tzinfo=TZ)  # all-day event


def _field(description: str, name: str) -> str:
    """Read a 'Name: value' line from an event description."""
    prefix = f"{name}:"
    for line in description.splitlines():
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return ""


def parse_events(ics_data: bytes, start: datetime, end: datetime) -> list[Lecture]:
    cal = icalendar.Calendar.from_ical(ics_data)
    lectures = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        ev_start = _to_local(ev.get("DTSTART").dt)
        dtend = ev.get("DTEND")
        ev_end = _to_local(dtend.dt) if dtend else ev_start
        description = str(ev.get("DESCRIPTION", "")).strip()
        lectures.append(
            Lecture(
                title=str(ev.get("SUMMARY", "")).strip(),
                start=ev_start,
                end=ev_end,
                location=str(ev.get("LOCATION", "")).strip(),
                description=description,
                kind=_field(description, "Type"),
            )
        )
    lectures.sort(key=lambda lec: lec.start)
    return lectures


def get_events(start_day: date, days: int = 1) -> list[Lecture]:
    """Lectures from start_day (inclusive) for `days` days."""
    start = datetime.combine(start_day, time.min, tzinfo=TZ)
    end = start + timedelta(days=days)
    return parse_events(fetch_ics(), start, end)


def format_lectures(lectures: list[Lecture]) -> str:
    if not lectures:
        return "No lectures scheduled."
    lines = []
    current_day = None
    for lec in lectures:
        day = lec.start.date()
        if day != current_day:
            if current_day is not None:
                lines.append("")
            lines.append(lec.start.strftime("%A %d %B %Y"))
            current_day = day
        when = f"{lec.start:%H:%M}-{lec.end:%H:%M}"
        loc = f"  @ {lec.location}" if lec.location else ""
        kind = f" [{lec.kind}]" if lec.kind else ""
        lines.append(f"  {when}  {lec.title}{kind}{loc}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch lectures from my university calendar.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--today", action="store_true", help="show today")
    group.add_argument("--date", help="show a specific day (YYYY-MM-DD)")
    parser.add_argument("--days", type=int, help="number of days to show (starts today unless --date)")
    parser.add_argument("--json", action="store_true", help="output JSON")
    args = parser.parse_args()

    today = datetime.now(TZ).date()
    if args.date:
        start_day = date.fromisoformat(args.date)
    elif args.today or args.days:
        start_day = today
    else:
        start_day = today + timedelta(days=1)  # default: tomorrow

    lectures = get_events(start_day, args.days or 1)

    if args.json:
        print(json.dumps([lec.to_dict() for lec in lectures], indent=2, ensure_ascii=False))
    else:
        print(format_lectures(lectures))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
