"""Find grocery deals available today at the main Rotterdam supermarkets.

Supported: Albert Heijn, Jumbo, Lidl, Aldi. Deals come from each chain's public
offers page. Results are cached per day, so repeat runs are instant.

Usage:
    python .claude/skills/groceries/fetch_deals.py                   # all stores, today
    python .claude/skills/groceries/fetch_deals.py --search kip      # only deals matching "kip"
    python .claude/skills/groceries/fetch_deals.py --store ah,lidl   # only some stores
    python .claude/skills/groceries/fetch_deals.py --json            # machine-readable
    python .claude/skills/groceries/fetch_deals.py --refresh         # ignore today's cache

Other scripts can import it:
    sys.path.insert(0, ".claude/skills/groceries")  # .claude isn't an importable package
    from fetch_deals import get_deals
    deals, errors = get_deals(search="kip")

If a store's page layout changes, the run prints a "!! REPAIR NEEDED" block
(scraper file, page URL, saved page snapshot) and exits with code 2. See
SKILL.md for how Claude repairs the scraper.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
if str(SKILL_DIR) not in sys.path:
    sys.path.insert(0, str(SKILL_DIR))

from stores import NAMES, STORES  # noqa: E402
from stores.common import TZ, Deal, LayoutChanged, last_pages  # noqa: E402

CACHE_DIR = SKILL_DIR / "cache"
DEBUG_DIR = CACHE_DIR / "debug"  # snapshots of pages that failed to parse

EXIT_REPAIR_NEEDED = 2


def _cache_file(day: date) -> Path:
    return CACHE_DIR / f"deals-{day.isoformat()}.json"


def _load_cache(day: date) -> dict[str, list[Deal]]:
    path = _cache_file(day)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {store: [Deal(**d) for d in deals] for store, deals in raw.items()}


def _save_cache(day: date, data: dict[str, list[Deal]]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for old in CACHE_DIR.glob("deals-*.json"):  # keep only today's file
        if old != _cache_file(day):
            old.unlink()
    payload = {store: [d.to_dict() for d in deals] for store, deals in data.items()}
    _cache_file(day).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def _matches(deal: Deal, term: str) -> bool:
    """Anywhere in the product name (Dutch compounds: 'kip' finds 'kipfilet' and
    'scharrelkip'), but only at a word start in the category, so 'appels'
    doesn't match the 'Aardappels, groente en fruit' category."""
    if term in deal.title.lower():
        return True
    return any(word.startswith(term) for word in re.split(r"[\s,&/-]+", deal.category.lower()))


@dataclass
class StoreError:
    store: str           # key in STORES
    kind: str            # "network" (site unreachable, retry later) or "layout" (scraper needs fixing)
    message: str
    scraper: str = ""    # file to fix
    url: str = ""
    snapshot: str = ""   # saved copy of the page that failed to parse

    def to_dict(self) -> dict:
        return asdict(self)


def _classify(key: str, exc: Exception) -> StoreError:
    module = STORES[key]
    url = getattr(module, "URL", "")
    if isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError)) and not isinstance(
        exc, urllib.error.HTTPError
    ):
        return StoreError(key, "network", f"{type(exc).__name__}: {exc}", url=url)
    if isinstance(exc, urllib.error.HTTPError) and exc.code >= 500:
        return StoreError(key, "network", f"HTTP {exc.code} from the site", url=url)

    # Anything else (404, blocked, parse errors, LayoutChanged, KeyError...) means the code needs updating.
    snapshot = ""
    html = last_pages.get(url)
    if html:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        path = DEBUG_DIR / f"{key}.html"
        path.write_text(html, encoding="utf-8")
        snapshot = str(path)
    detail = f"{type(exc).__name__}: {exc}"
    if not isinstance(exc, LayoutChanged):
        tb = traceback.extract_tb(exc.__traceback__)
        if tb:
            detail += f" (at {Path(tb[-1].filename).name}:{tb[-1].lineno})"
    return StoreError(key, "layout", detail, scraper=str(Path(module.__file__).resolve()), url=url, snapshot=snapshot)


def get_deals(
    stores: list[str] | None = None,
    search: str | None = None,
    day: date | None = None,
    refresh: bool = False,
) -> tuple[dict[str, list[Deal]], list[StoreError]]:
    """Deals active on `day` (default today), grouped by store key, plus any store errors."""
    day = day or datetime.now(TZ).date()
    wanted = stores or list(STORES)
    cached = {} if refresh else _load_cache(day)
    missing = [s for s in wanted if s not in cached]
    errors: list[StoreError] = []

    if missing:
        def run(key):
            try:
                return key, STORES[key].fetch(), None
            except Exception as exc:  # one broken store shouldn't break the rest
                return key, None, exc

        with ThreadPoolExecutor(max_workers=len(missing)) as pool:
            for key, deals, err in pool.map(run, missing):
                if err is not None:
                    errors.append(_classify(key, err))
                    continue
                cached[key] = deals
                (DEBUG_DIR / f"{key}.html").unlink(missing_ok=True)  # store works again
        if refresh:
            # merge so a partial refresh doesn't wipe other stores from the cache
            cached = {**_load_cache(day), **cached}
        _save_cache(day, cached)

    terms = search.lower().split() if search else []
    result = {}
    for key in wanted:
        if key not in cached:
            continue  # failed store: reported in `errors` instead
        deals = [d for d in cached[key] if d.is_active(day)]
        if terms:
            deals = [d for d in deals if all(_matches(d, t) for t in terms)]
        result[key] = deals
    return result, errors


def format_errors(errors: list[StoreError]) -> str:
    lines = []
    for e in errors:
        if e.kind == "network":
            lines.append(f"[groceries] {e.store}: site unreachable, try again later ({e.message})")
        else:
            lines += [
                f"!! REPAIR NEEDED: {e.store}",
                f"   error:    {e.message}",
                f"   scraper:  {e.scraper}",
                f"   page:     {e.url}",
                f"   snapshot: {e.snapshot or '(no page downloaded)'}",
            ]
    return "\n".join(lines)


def format_deals(result: dict[str, list[Deal]]) -> str:
    lines = []
    for key, deals in result.items():
        name = NAMES.get(key, key)
        lines.append(f"=== {name} ({len(deals)} deals)")
        for d in sorted(deals, key=lambda d: (d.category, d.title.lower())):
            unit = f" [{d.unit}]" if d.unit else ""
            until = f"  t/m {d.valid_until[8:10]}-{d.valid_until[5:7]}" if d.valid_until else ""
            app = "  (app only)" if d.loyalty_only else ""
            lines.append(f"  {d.title}{unit}: {d.deal}{until}{app}")
        lines.append("")
    return "\n".join(lines).rstrip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Grocery deals available today in Rotterdam.")
    parser.add_argument("--store", help=f"comma-separated: {','.join(STORES)}")
    parser.add_argument("--search", help="only deals whose name/category contains these words")
    parser.add_argument("--date", help="check a specific day (YYYY-MM-DD), default today")
    parser.add_argument("--json", action="store_true", help="output JSON")
    parser.add_argument("--refresh", action="store_true", help="re-download instead of using today's cache")
    args = parser.parse_args()

    stores = None
    if args.store:
        stores = [s.strip().lower() for s in args.store.split(",") if s.strip()]
        unknown = [s for s in stores if s not in STORES]
        if unknown:
            parser.error(f"unknown store(s): {', '.join(unknown)}. Choose from: {', '.join(STORES)}")

    day = date.fromisoformat(args.date) if args.date else None
    result, errors = get_deals(stores, args.search, day, args.refresh)

    if args.json:
        print(json.dumps(
            {"deals": {k: [d.to_dict() for d in v] for k, v in result.items()},
             "errors": [e.to_dict() for e in errors]},
            indent=2, ensure_ascii=False,
        ))
    else:
        print(format_deals(result))
        if errors:
            print("\n" + format_errors(errors))

    if any(e.kind == "layout" for e in errors):
        sys.exit(EXIT_REPAIR_NEEDED)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
