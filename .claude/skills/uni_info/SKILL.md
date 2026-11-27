---
name: uni_info
description: Official Erasmus University Rotterdam (EUR) student information — tuition fees and payment, registration / re-enrolment / deregistration, exams and exam rules, resits, binding study advice (BSA), Teaching and Examination Regulations (TER), grades and study results, graduation, Osiris, Studielink, ESSC, student counsellors, disability provisions, immigration / residence permits, scholarships. Use whenever the user asks how something works at EUR or what the rules, fees or deadlines are — e.g. "How much is my tuition?", "How do I pay tuition in instalments?", "How do resits work?", "When do I register for exams?", "What do I need to bring to an exam?", "What's the BSA?", "How do I deregister?", "Can I get extra exam time?". Not for the personal lecture timetable (use uni_calendar).
---

# Uni info: EUR rules, fees, exams, resits

Script: `.claude/skills/uni_info/fetch_uni_info.py` (run from the project root,
`C:\Users\PC\Desktop\Day-organizer`). Stdlib only, no keys.

## Two sources

1. **www.eur.nl (public)** — the script crawls `/en/education/practical-matters` (≈160 pages:
   tuition fee, registration, examinations, graduation, study results / TERs, BSA, immigration,
   advice & counselling, scholarships) into a local index, refreshed weekly (first build ~5 min;
   searches after that are instant). More sections can be added via `EUR_INFO_PREFIXES` in `.env`
   (comma-separated eur.nl paths, e.g. a faculty's `/en/ese/education`) or `--prefix`.
2. **my.eur.nl (login required)** — faculty- and programme-specific info: concrete exam and
   **resit dates**, resit/exam registration periods, course pages, faculty announcements. It is
   behind SURFconext SSO, so the script cannot read it (it says so if asked). Use the
   **built-in browser pane** (load the `built-in-browser` skill first): open `https://my.eur.nl/`;
   if it lands on a SURFconext / EUR sign-in page, ask the user to sign in in the pane themselves
   (never type their credentials), then continue and read pages with `get_page_text`.
   Sign-ins persist in the pane, so later visits usually skip this.

## Answering

1. Search the public site first:
   `python .claude/skills/uni_info/fetch_uni_info.py --search "<keywords>" --json`
   - Use the topic words, not the whole question ("tuition instalments", "exam registration",
     "deregister", "extra time exam"). Synonyms are expanded (resit/re-sit/retake, BSA/binding
     study advice, TER/teaching and examination regulations…).
   - Results have `title`, `url`, `score` and matching `snippets`.
2. Read the best 1–2 pages in full before answering:
   `python .claude/skills/uni_info/fetch_uni_info.py --page <url> ` (use the full URL; `--json`
   also gives the page's links, e.g. to Osiris, Studielink, PDFs of the rules).
3. Answer **concisely in English** with the concrete facts (amounts, deadlines, steps, who to
   contact) and **link the source page(s)**. Fees are for a specific academic year — say which.
   If the page says details differ per faculty/programme, say so.
4. Go to **my.eur.nl** (source 2) when the question needs programme-specific details the public
   pages don't have — typically actual resit/exam dates and registration windows for the user's
   courses — or when the public page itself points to MyEUR/Osiris. Tell the user that's where it
   lives. For the user's own grades/registrations, point them to Osiris Student rather than
   trying to log in there.
5. Nothing relevant found: say so, and suggest the ESSC (Erasmus Student Service Centre) or the
   study advisor, linking `https://www.eur.nl/en/education/practical-matters/contact`.

## Other commands

- `--list` — every indexed page (title — path); handy to browse a topic.
- `--refresh` — rebuild the index / refetch a page now (otherwise index 7 days, pages 1 day).
- `--limit N` — number of search results (default 6).

## If something breaks

- eur.nl rate-limits fast crawlers (HTTP 429). The script uses 2 workers with pauses and retries
  with backoff; if the index still ends with failed pages it prints `!! N page(s) failed to
  index` — run `--refresh` later. Don't raise the crawl speed.
- Empty or garbled text usually means the page layout changed: the parser reads the `<main>`
  element (`_MainText` in `fetch_uni_info.py`); inspect a page's HTML and fix it there.
- Respect robots.txt: don't use the site's `/search` endpoint (disallowed); the index replaces it.

## Files

- `fetch_uni_info.py`: CLI + `search(query, limit, extra_prefixes, refresh) -> (results, errors)`,
  `get_page(url, refresh) -> dict`
- `cache/` (git-ignored): `index.json` (crawled pages' title + text), `pages/` (1-day page cache)
