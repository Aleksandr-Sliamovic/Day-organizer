---
name: groceries
description: Today's grocery deals at the main Rotterdam supermarkets (Albert Heijn, Jumbo, Lidl, Aldi). Use whenever the user asks about food or grocery deals, supermarket discounts, offers, sales, bonus, "aanbiedingen", what's cheap or on sale, or where to buy a product cheaply — e.g. "What food deals are available?", "Grocery deals", "Supermarket discounts", "Is chicken on sale anywhere?", "Welke aanbiedingen zijn er?". Also repairs a store's scraper when its website layout changes.
---

# Groceries: today's supermarket deals

Script: `.claude/skills/groceries/fetch_deals.py` (run from the project root, `C:\Users\PC\Desktop\Day-organizer`).

## Answering a deals question

1. Pick the command:
   - General question ("what deals are there?"):
     `python .claude/skills/groceries/fetch_deals.py --json`
   - Specific product ("is chicken on sale?"): search in **Dutch**, since product names are Dutch —
     chicken → `kip`, beef → `rund`, minced meat → `gehakt`, cheese → `kaas`, apples → `appel`,
     milk → `melk`, coffee → `koffie`, bread → `brood`, eggs → `eieren`, fish → `vis`, beer → `bier`.
     `python .claude/skills/groceries/fetch_deals.py --search kip`
   - Only some stores: add `--store ah,jumbo,lidl,aldi` (any subset).
2. Results are cached per day; the first run of the day takes a few seconds.
3. Reply with a **short, useful summary**, not the raw list (there are ~600 deals):
   - For a general question: group the best food deals by type (fruit & veg, meat & fish, dairy,
     bread, pantry, drinks, snacks), naming store + price/deal. Prefer real staples and big
     discounts (1+1 gratis, 2e halve prijs, 25–50% off, clear "was €X" drops). Skip non-food
     (plants, drugstore, household) unless asked.
   - For a product: list every match, cheapest/best first, with store, deal, size and end date.
   - Mark Lidl Plus / app-only prices as such. Mention when deals end ("t/m" date).
   - Offer to search for something specific.

## If a store fails

The script never crashes because of one store; it reports the problem at the end of the output
(and in `"errors"` with `--json`).

- **`site unreachable` (kind `network`)**: the website is down or the connection failed. Don't
  change code. Answer with the other stores and say that store couldn't be reached.
- **`!! REPAIR NEEDED` (kind `layout`, exit code 2)**: the store changed its website and the
  scraper must be updated. Repair it right away, before answering:

### Repair procedure

1. Tell the user in one line that e.g. Jumbo's site changed and you're fixing the scraper.
2. Read the error block: it gives the `scraper` file (e.g. `.claude/skills/groceries/stores/jumbo.py`),
   the page `url`, and a `snapshot` (saved HTML in `.claude/skills/groceries/cache/debug/`).
3. Investigate the snapshot with Python (it's large — never print it whole): look for embedded
   JSON (`__NEXT_DATA__`, `__NUXT_DATA__`, `self.__next_f.push`, `application/ld+json`,
   `data-*` attributes) and search for a product name or price you can see in the page.
   If the snapshot has no deals at all (JavaScript-only page, or the URL now redirects), find the
   chain's current public offers page and update `URL`.
4. Edit **only that store's scraper**. Keep `fetch() -> list[Deal]` and the `Deal` fields the same,
   and keep the final `return require_deals(deals, "<Store>")` check.
5. Re-test: `python .claude/skills/groceries/fetch_deals.py --store <key> --refresh`. It must exit 0 and
   the deals must look right (sensible titles, prices, dates). Iterate until they do.
6. Then answer the user's original question, and say briefly what changed and that it's fixed.

Rules for repairs:
- Use only the store's **public website pages**. Do not use private/mobile-app APIs, log in,
  spoof app clients, or get around bot protection or CAPTCHAs. If deals can't be read from public
  pages anymore, stop and tell the user instead.
- Don't touch other stores' scrapers or `common.py` unless the fix truly needs it.
- If you can't fix it after a reasonable attempt, answer with the working stores and explain
  what's broken.

## Files

- `fetch_deals.py`: CLI + `get_deals(stores, search, day, refresh) -> (deals_by_store, errors)`
- `stores/common.py`: `Deal`, `LayoutChanged`, `require_deals()`, HTML download helper
- `stores/albert_heijn.py`, `jumbo.py`, `lidl.py`, `aldi.py`: one scraper per chain
  (registered in `stores/__init__.py`; keys `ah`, `jumbo`, `lidl`, `aldi`)
- `cache/`: today's deals + `debug/` snapshots of pages that failed (git-ignored)
