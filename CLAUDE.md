# Day-organizer

Personal assistant for my day-to-day life as a university student at Erasmus University Rotterdam.

## Skills

Each capability lives in its own folder under `Skills/<name>/`, with its scripts and a `SKILL.md`
that says when to use it and how. `.claude/skills` is a directory junction pointing at `Skills/`,
so Claude Code loads these skills automatically. When a request matches a skill, read its
`SKILL.md` and follow it.

| Skill | Use for |
|---|---|
| `Skills/groceries/` | Grocery / food / supermarket deals and discounts today (AH, Jumbo, Lidl, Aldi) |
| `Skills/uni_calendar/` | My EUR lectures and timetable (`fetch_calendar.py`) |

## Conventions

- Run scripts from the project root with `python`.
- Secrets and personal links go in `.env` (never commit it); `.env.example` lists the keys.
- Per-skill caches live in `Skills/<name>/cache/` (git-ignored).
- New skills: create `Skills/<name>/` with the scripts plus a `SKILL.md`, and add a row above.
