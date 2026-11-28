# Day-organizer

Personal assistant for my day-to-day life as a university student at Erasmus University Rotterdam.

## Skills

Each capability lives in its own folder under `.claude/skills/<name>/`, with its scripts, helper
files and a `SKILL.md` that says when to use it and how. Claude Code loads these skills
automatically. When a request matches a skill, read its
`SKILL.md` and follow it.

| Skill | Use for |
|---|---|
| `.claude/skills/groceries/` | Grocery / food / supermarket deals and discounts today (AH, Jumbo, Lidl, Aldi) |
| `.claude/skills/uni_calendar/` | My EUR lectures and timetable (`fetch_calendar.py`) |
| `.claude/skills/uni_info/` | EUR rules and info: tuition fees, registration, exams, resits, BSA, TERs, graduation (eur.nl; my.eur.nl via browser) |
| `.claude/skills/transport/` | Public transport disruptions / changes in Rotterdam today (RET, NS) |
| `.claude/skills/travel/` | Trips between cities: flights (Kiwi.com, Google Flights, Skyscanner), buses/carpool (FlixBus, BlaBlaCar), trains (Eurostar, NS) |

## Conventions

- Run scripts from the project root with `python`.
- Secrets and personal links go in `.env` (never commit it); `.env.example` lists the keys.
- Per-skill caches live in `.claude/skills/<name>/cache/` (git-ignored).
- New skills: create `.claude/skills/<name>/` with the scripts plus a `SKILL.md`, and add a row above.
