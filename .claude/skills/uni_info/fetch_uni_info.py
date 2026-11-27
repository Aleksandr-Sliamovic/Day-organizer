"""Search Erasmus University Rotterdam's public student-information pages.

Source: www.eur.nl (public, no login). The "practical matters" section
(/en/education/practical-matters: tuition fees, registration, examinations,
graduation, study results / TERs, BSA, immigration, counselling...) is crawled
into a local full-text index (cached 7 days), then searched by keyword.
Extra sections can be added with --prefix or EUR_INFO_PREFIXES in .env.

my.eur.nl (faculty/programme pages: resit registration, exam schedules,
Osiris deadlines) is behind SURFconext login, so this script can't read it;
SKILL.md explains using the browser pane for that.

Usage:
    python .claude/skills/uni_info/fetch_uni_info.py --search "tuition fee payment"
    python .claude/skills/uni_info/fetch_uni_info.py --search resit --json
    python .claude/skills/uni_info/fetch_uni_info.py --page /en/education/practical-matters/examinations
    python .claude/skills/uni_info/fetch_uni_info.py --list            # all indexed pages
    python .claude/skills/uni_info/fetch_uni_info.py --refresh         # rebuild the index now

Other scripts can import it:
    sys.path.insert(0, ".claude/skills/uni_info")
    from fetch_uni_info import search, get_page
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

SKILL_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SKILL_DIR.parents[2]
CACHE_DIR = SKILL_DIR / "cache"
INDEX_FILE = CACHE_DIR / "index.json"
INDEX_MAX_AGE = 7 * 24 * 3600
PAGE_MAX_AGE = 24 * 3600
BASE = "https://www.eur.nl"
DEFAULT_PREFIXES = ["/en/education/practical-matters"]
MAX_PAGES = 600
WORKERS = 2          # eur.nl answers 429 quickly; stay gentle
REQUEST_GAP = 0.4    # seconds each worker waits between requests
UA = {"User-Agent": "Mozilla/5.0 (Day-organizer personal script)"}

# Query word -> extra words that mean the same on the site.
SYNONYMS = {
    "resit": ["resit", "re-sit", "resits", "retake", "second sitting", "herkansing"],
    "retake": ["resit", "re-sit", "retake"],
    "exam": ["exam", "exams", "examination", "examinations", "test", "assessment"],
    "tuition": ["tuition", "tuition fee", "tuition fees", "collegegeld"],
    "fee": ["fee", "fees", "tuition", "costs"],
    "pay": ["pay", "payment", "instalment", "instalments", "direct debit"],
    "bsa": ["bsa", "binding study advice", "binding recommendation"],
    "ter": ["ter", "ters", "teaching and examination regulations"],
    "deregister": ["deregister", "deregistration", "terminating enrolment", "terminate"],
    "enrol": ["enrol", "enrolment", "re-enrolment", "registration", "studielink"],
    "register": ["register", "registration", "enrolment"],
    "grade": ["grade", "grades", "results", "study results", "ects"],
    "graduate": ["graduate", "graduation", "diploma", "degree certificate"],
    "fraud": ["fraud", "plagiarism", "examination board"],
    "appeal": ["appeal", "objection", "board of appeal", "cbe"],
    "disability": ["disability", "provisions", "extra time", "functional impairment"],
    "visa": ["visa", "residence permit", "ind", "immigration"],
}
STOPWORDS = {"the", "a", "an", "of", "for", "to", "in", "on", "and", "or", "is", "are", "how",
             "what", "when", "do", "i", "my", "can", "about", "at", "eur", "erasmus", "with"}


# ------------------------------------------------------------------ fetching

def _fetch(url: str, tries: int = 5) -> str:
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                final = r.geturl()
                if "surfconext" in final or "/saml_login" in final:
                    raise PermissionError(f"{url} needs a login (redirected to SURFconext)")
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code not in (429, 502, 503) or attempt == tries - 1:
                raise
            wait = e.headers.get("Retry-After", "")
            time.sleep(int(wait) if wait.isdigit() else 5 * 2 ** attempt)
    raise RuntimeError("unreachable")


def _norm_path(href: str, base_url: str) -> str | None:
    url = urljoin(base_url, href)
    p = urlparse(url)
    if p.netloc not in ("www.eur.nl", "eur.nl") or p.scheme not in ("http", "https"):
        return None
    path = p.path.rstrip("/") or "/"
    if re.search(r"\.(pdf|docx?|xlsx?|jpe?g|png|zip)$", path, re.I) or re.search(r"[@{}%]", path):
        return None
    return path


class _MainText(HTMLParser):
    """Extracts title, readable text and links from the page's <main> element."""

    SKIP = {"script", "style", "noscript", "svg", "nav", "form"}
    BLOCK = {"p", "div", "li", "button", "td", "th", "ul", "ol", "tr", "table", "section", "article", "br",
             "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd", "summary", "details", "blockquote"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_main = 0
        self.skip = 0
        self.parts: list[str] = []
        self.title = ""
        self._in_title = False
        self._in_h1 = False
        self.h1 = ""
        self.links: list[tuple[str, str]] = []
        self._a_href: str | None = None
        self._a_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        if tag == "main":
            self.in_main += 1
        if not self.in_main:
            return
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")
            if tag in ("h2", "h3", "h4"):
                self.parts.append("## ")
            elif tag == "li":
                self.parts.append("- ")
        if tag == "h1":
            self._in_h1 = True
        if tag == "a" and a.get("href"):
            self._a_href, self._a_text = a["href"], []

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if not self.in_main:
            return
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")
        if tag == "h1":
            self._in_h1 = False
        if tag == "a" and self._a_href is not None:
            self.links.append((" ".join("".join(self._a_text).split()), self._a_href))
            self._a_href = None
        if tag == "main":
            self.in_main -= 1

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if not self.in_main or self.skip:
            return
        if self._in_h1:
            self.h1 += data
        if self._a_href is not None:
            self._a_text.append(data)
        self.parts.append(data)


def parse_page(raw: str, url: str) -> dict:
    p = _MainText()
    p.feed(raw)
    text = html.unescape("".join(p.parts)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and ln not in ("-", "##", "Listen")]
    title = " ".join(p.h1.split()) or p.title.split("|")[0].strip()
    links, seen = [], set()
    for txt, href in p.links:
        full = urljoin(url, href)
        if full.startswith(("http://", "https://")) and full not in seen and txt:
            seen.add(full)
            links.append({"text": txt, "url": full})
    # Child pages anywhere on the page (sidebars live outside <main>).
    hrefs = re.findall(r'href="([^"#?]+)', raw)
    return {"url": url, "title": title, "text": "\n".join(lines), "links": links,
            "hrefs": hrefs}


# ------------------------------------------------------------------ index

def _prefixes(extra: list[str] | None) -> list[str]:
    env = os.environ.get("EUR_INFO_PREFIXES") or _read_env().get("EUR_INFO_PREFIXES", "")
    out = DEFAULT_PREFIXES + [p.strip() for p in env.split(",") if p.strip()] + (extra or [])
    return sorted({"/" + p.strip("/") for p in out})


def _read_env() -> dict:
    env = {}
    f = PROJECT_DIR / ".env"
    if f.exists():
        for ln in f.read_text(encoding="utf-8").splitlines():
            if "=" in ln and not ln.lstrip().startswith("#"):
                k, v = ln.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def build_index(prefixes: list[str], verbose: bool = True) -> dict:
    """Breadth-first crawl of all pages under the given path prefixes."""
    pages: dict[str, dict] = {}
    errors: list[str] = []
    seen = set(prefixes)
    texts: set[str] = set()
    frontier = list(prefixes)

    def inside(path: str) -> bool:
        return any(path == p or path.startswith(p + "/") for p in prefixes)

    def get(path: str):
        time.sleep(REQUEST_GAP)
        try:
            return path, parse_page(_fetch(BASE + path), BASE + path), None
        except Exception as e:  # noqa: BLE001 - report and continue
            return path, None, f"{path}: {e}"

    with ThreadPoolExecutor(WORKERS) as pool:
        while frontier and len(pages) < MAX_PAGES:
            batch, frontier = frontier, []
            for path, page, err in pool.map(get, batch):
                if err:
                    if "404" not in err:
                        errors.append(err)
                    continue
                if page["text"] in texts:            # same page under an alias path
                    continue
                texts.add(page["text"])
                pages[path] = {k: page[k] for k in ("url", "title", "text", "links")}
                for h in page["hrefs"]:
                    np = _norm_path(h, page["url"])
                    if np and np not in seen and inside(np):
                        seen.add(np)
                        frontier.append(np)
            if verbose:
                print(f"  indexed {len(pages)} pages...", file=sys.stderr)
    index = {"built": time.time(), "prefixes": prefixes, "pages": pages, "errors": errors}
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_FILE.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    return index


def load_index(extra_prefixes: list[str] | None = None, refresh: bool = False) -> dict:
    prefixes = _prefixes(extra_prefixes)
    if INDEX_FILE.exists() and not refresh:
        idx = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        fresh = time.time() - idx.get("built", 0) < INDEX_MAX_AGE
        if fresh and set(prefixes) <= set(idx.get("prefixes", [])):
            return idx
    print(f"Building index of {', '.join(prefixes)} (once a week, takes ~5 min)...", file=sys.stderr)
    return build_index(prefixes)


# ------------------------------------------------------------------ search

def _terms(query: str) -> list[list[str]]:
    """Each query word becomes a group of alternatives (synonyms)."""
    groups = []
    for w in re.findall(r"[\w-]+", query.lower()):
        if w in STOPWORDS:
            continue
        stem = w.rstrip("s") if len(w) > 4 else w
        alts = SYNONYMS.get(w) or SYNONYMS.get(stem) or [w]
        groups.append(sorted(set(alts) | {w}))
    return groups


def _count(alt: str, text: str) -> int:
    return len(re.findall(r"(?<![\w-])" + re.escape(alt) + r"(?:s|es)?(?![\w-])", text))


def _snippets(text: str, alts: list[str], n: int = 3, width: int = 220) -> list[str]:
    out, used = [], set()
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if i in used or not any(_count(a, ln.lower()) for a in alts):
            continue
        used.add(i)
        s = ln.lstrip("#- ")
        if len(s) < 60 and i + 1 < len(lines):       # short heading: add the line after it
            s += " — " + lines[i + 1].lstrip("#- ")
            used.add(i + 1)
        out.append(s[:width] + ("…" if len(s) > width else ""))
        if len(out) >= n:
            break
    return out


def search(query: str, limit: int = 6, extra_prefixes: list[str] | None = None,
           refresh: bool = False) -> tuple[list[dict], list[str]]:
    idx = load_index(extra_prefixes, refresh)
    groups = _terms(query)
    if not groups:
        return [], idx.get("errors", [])
    results = []
    for path, pg in idx["pages"].items():
        title, body, url = pg["title"].lower(), pg["text"].lower(), path.lower().replace("-", " ")
        score, matched = 0.0, 0
        for alts in groups:
            g = sum(8 * _count(a, title) + 4 * _count(a, url) + min(_count(a, body), 15)
                    for a in alts)
            if g:
                matched += 1
            score += g
        if not score:
            continue
        score *= (matched / len(groups)) ** 2        # prefer pages matching every word
        score /= 1 + path.count("/") * 0.05           # slight preference for overview pages
        all_alts = [a for alts in groups for a in alts]
        results.append({"title": pg["title"], "url": pg["url"], "score": round(score, 1),
                        "snippets": _snippets(pg["text"], all_alts)})
    results.sort(key=lambda r: -r["score"])
    return results[:limit], idx.get("errors", [])


# ------------------------------------------------------------------ single page

def get_page(url_or_path: str, refresh: bool = False) -> dict:
    if not url_or_path.startswith("http"):
        # Git Bash turns "/en/..." into "C:/Program Files/Git/en/..."; keep the site path.
        m = re.search(r"/(?:en|nl)(?:/|$).*", url_or_path.replace("\\", "/"))
        url_or_path = BASE + (m.group(0) if m else "/" + url_or_path.lstrip("/"))
    url = url_or_path
    host = urlparse(url).netloc
    if host == "my.eur.nl" or host.endswith(".my.eur.nl"):
        raise PermissionError("my.eur.nl needs a SURFconext login - open it in the browser pane")
    cache = CACHE_DIR / "pages" / (re.sub(r"[^\w-]+", "_", urlparse(url).path).strip("_")[:150]
                                   + ".json")
    if cache.exists() and not refresh and time.time() - cache.stat().st_mtime < PAGE_MAX_AGE:
        return json.loads(cache.read_text(encoding="utf-8"))
    page = parse_page(_fetch(url), url)
    page.pop("hrefs")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")
    return page


# ------------------------------------------------------------------ CLI

def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--search", metavar="QUERY", help="keyword search over indexed pages")
    g.add_argument("--page", metavar="URL", help="full text of one eur.nl page (URL or /en/... path)")
    g.add_argument("--list", action="store_true", help="list every indexed page")
    g.add_argument("--refresh-only", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--limit", type=int, default=6)
    ap.add_argument("--prefix", action="append", help="also index this eur.nl path prefix")
    ap.add_argument("--refresh", action="store_true", help="rebuild index / refetch page")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.page:
        try:
            page = get_page(a.page, a.refresh)
        except Exception as e:  # noqa: BLE001 - one clear line instead of a traceback
            print(f"!! {e}")
            return 1
        if a.json:
            print(json.dumps(page, ensure_ascii=False, indent=1))
        else:
            print(f"# {page['title']}\n{page['url']}\n\n{page['text']}\n\nLinks:")
            for ln in page["links"]:
                print(f"- {ln['text']}: {ln['url']}")
        return 0

    if a.list or a.refresh_only:
        idx = load_index(a.prefix, a.refresh or a.refresh_only)
        rows = sorted((p, v["title"]) for p, v in idx["pages"].items())
        if a.json:
            print(json.dumps([{"path": p, "title": t} for p, t in rows], ensure_ascii=False))
        else:
            for p, t in rows:
                print(f"{t}  —  {p}")
            age = (time.time() - idx["built"]) / 3600
            print(f"\n{len(rows)} pages, index built {age:.0f} h ago")
        return 0

    results, errors = search(a.search, a.limit, a.prefix, a.refresh)
    if a.json:
        print(json.dumps({"query": a.search, "results": results, "errors": errors},
                         ensure_ascii=False, indent=1))
    else:
        if not results:
            print(f"No pages found for {a.search!r}.")
        for r in results:
            print(f"\n[{r['score']}] {r['title']}\n    {r['url']}")
            for s in r["snippets"]:
                print(f"    > {s}")
        if errors:
            print(f"\n!! {len(errors)} page(s) failed to index, e.g. {errors[0]} "
                  "(--refresh to retry)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
