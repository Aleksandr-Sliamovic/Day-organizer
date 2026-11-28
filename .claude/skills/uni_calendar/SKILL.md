---
name: uni_calendar
description: Provides user's university timetable and allows to ask questions about the schedule.
---

# Rules

Never add anything to the calendar.
Never delete anything from the calendar.

# Uni calendar: my EUR timetable

Script: `.claude/skills/uni_calendar/fetch_calendar.py` (run from the project root).
Source: the iCal feed in `UNI_CALENDAR_URL` (`.env`). All times are Europe/Amsterdam.

## Answering

1. Answer when asked for "What's my schedule" or similar. Default date: Tomorrow.
2. Reply briefly, in time order: time, course, type (lecture, tutorial, exam), room. For several
   days, group by day. JSON events have `title`, `start`, `end`, `location`, `description`, `kind`;
   `kind` is empty when the feed gives no type.
   - "Am I free?": work it out from the gaps between events.
   - Point out overlapping events. Mention staff or group only if asked.
   - `No lectures scheduled.` means the feed has nothing for those days. Say so; don't guess. The
     feed may not cover dates that aren't published yet, and an exam missing here may still exist
     (check my.eur.nl / Osiris, see `uni_info`).

## Setup

1. Install the packages: `python -m pip install -r requirements.txt`
2. In the EUR timetable (MyTimetable), copy the iCal / "subscribe" link.
3. Put it in `.env` as `UNI_CALENDAR_URL=<link>` (`webcal://` links work too).

## If something breaks

- **`UNI_CALENDAR_URL is not set`**: ask the user to do the setup above.
- **`Fetch failed (...); using cached copy.`** (stderr): the answer comes from the last download.
  Tell the user it may be out of date.
- **Traceback while downloading**: the feed failed and there is no cached copy. Check the
  connection; if it persists, the link may have expired, so ask the user for a new one.
- **`ModuleNotFoundError`**: run the install command above.
- **`kind` is always empty**: the feed changed its `Type:` line; fix `_field` / `parse_events`.

## Privacy

The link gives access to the user's whole timetable. Never print it (error output can contain it)
or commit it, and keep real courses, groups, rooms and staff names out of tracked files.

## Files

- `fetch_calendar.py`: CLI + `get_events(start_day, days=1) -> list[Lecture]`
- `cache/` (git-ignored): `calendar.ics`, the last downloaded feed
