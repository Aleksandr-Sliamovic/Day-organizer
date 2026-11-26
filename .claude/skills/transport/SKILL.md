---
name: transport
description: Today's public transport disruptions and changes in Rotterdam — RET metro, tram and bus, waterbus, regional buses, and NS trains touching Rotterdam. Use whenever the user asks about public transport, OV, RET, NS, trains, metro, tram, bus, "storingen", "werkzaamheden", delays, diversions, cancelled stops, or whether a line is running — e.g. "Any transport problems today?", "Is the metro running?", "Is tram 23 diverted?", "Can I get to campus by train?", "Zijn er storingen?".
---

# Transport: Rotterdam public transport changes today

Script: `.claude/skills/transport/fetch_transport.py` (run from the project root, `C:\Users\PC\Desktop\Day-organizer`).

Sources (free, public, no keys):
- **OVapi GTFS-realtime alerts** — official passenger messages from RET (metro/tram/bus), waterbus,
  Qbuzz, EBS, HTM etc., kept only if they concern RET/waterbus lines or stops in greater Rotterdam.
  Texts are mostly **Dutch**.
- **RijdenDeTreinen** — NS train disruptions and engineering works (English), kept only if they mention
  a Rotterdam-area station or a main route from Rotterdam (Den Haag, Delft, Dordrecht, Breda, Gouda,
  Schiphol…).

## Answering

1. Pick the command:
   - General ("any transport problems today?"): `python .claude/skills/transport/fetch_transport.py --json`
   - A specific line or stop ("is tram 23 running?", "Kralingse Zoom"):
     `python .claude/skills/transport/fetch_transport.py --search 23` (number = whole-word match)
   - Another day: `--date YYYY-MM-DD`. Trains elsewhere in NL: `--all-trains`.
   - Feeds are cached 10 minutes; `--refresh` forces new data.
2. Reply with a **short summary in English**, translating the Dutch messages. Don't dump the list.
   - **Lead with what hurts today**: active train disruptions (no trains / fewer trains), metro
     problems, then tram/bus diversions in central Rotterdam. Mark anything `new_today`.
   - Then briefly list long-running diversions (weeks/months) as one-liners, grouped by mode.
   - Mention resolved train disruptions only in passing ("Rotterdam–Breda was disrupted this
     morning, now resolved").
   - The `start`/`end` period is when the message is published, not always when the change
     applies — **use the dates written in the message text** (e.g. "op 29 nov van 12:30 tot 18:30",
     "van 30 nov t/m 18 dec"). Say if something only happens later this week.
   - The user studies at **EUR Campus Woudestein**: call out anything affecting the trams ending at
     Woudestein, metro A/B/C at Kralingse Zoom, or Rotterdam Centraal (trains + metro).
   - Lines in RET messages are usually only in the text (`lines` may be empty; `stops` lists the
     affected stops).
3. If nothing relevant: say there are no reported disruptions for Rotterdam today.

## If a source fails

The script never crashes because of one source; failures are listed in `"errors"` (and as
`!! source failed` lines). Answer with the working source and say which one was unavailable.
If the failure looks like a format change (parse error, not a network error), inspect the cached
feed in `.claude/skills/transport/cache/` and fix the parser in `fetch_transport.py`. Use only these public
feeds; don't use private app APIs or bypass bot protection.

## Files

- `fetch_transport.py`: CLI + `get_transport(day, search, refresh, all_trains) -> (alerts, errors)`
- `cache/` (git-ignored): `alerts.pb`, `trains.xml` (10-min cache), `gtfs-index.json` (line/stop
  names for the Rotterdam area, rebuilt weekly from the national GTFS zip via HTTP range requests)
