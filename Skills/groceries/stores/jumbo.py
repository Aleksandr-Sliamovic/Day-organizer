"""Jumbo deals, read from the public https://www.jumbo.com/aanbiedingen/nu page."""

from __future__ import annotations

import json
import re

from .common import Deal, require_deals, LayoutChanged, get_html, to_day

URL = "https://www.jumbo.com/aanbiedingen/nu"
BASE = "https://www.jumbo.com"

_WRAPPERS = {"ShallowReactive", "Reactive", "Ref", "ShallowRef", "EmptyRef", "EmptyShallowRef"}


def _decode_nuxt(raw: list):
    """Decode Nuxt's flattened __NUXT_DATA__ payload (devalue format)."""
    memo: dict[int, object] = {}

    def h(i):
        if not isinstance(i, int) or i < 0 or i >= len(raw):
            return None
        if i in memo:
            return memo[i]
        v = raw[i]
        if isinstance(v, list):
            if v and isinstance(v[0], str) and v[0] in _WRAPPERS:
                r = h(v[1]) if len(v) > 1 else None
            elif v and v[0] == "Set":
                r = [h(x) for x in v[1:]]
            elif v and v[0] == "Date":
                r = v[1]
            elif v and v[0] == "Map":
                r = {str(h(v[k])): h(v[k + 1]) for k in range(1, len(v) - 1, 2)}
            else:
                r = []
                memo[i] = r
                r.extend(h(x) for x in v)
                return r
        elif isinstance(v, dict):
            r = {}
            memo[i] = r
            for k, x in v.items():
                r[k] = h(x)
            return r
        else:
            r = v
        memo[i] = r
        return r

    return h(0)


def _walk_promotions(obj, found: dict):
    stack = [obj]
    visited = set()
    while stack:
        o = stack.pop()
        if id(o) in visited:
            continue
        visited.add(id(o))
        if isinstance(o, dict):
            if o.get("__typename") == "Promotion" and o.get("id"):
                found[o["id"]] = o
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)


def fetch() -> list[Deal]:
    html = get_html(URL)
    m = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise LayoutChanged("Jumbo page layout changed: __NUXT_DATA__ not found")
    data = _decode_nuxt(json.loads(m.group(1)))

    promos: dict[str, dict] = {}
    _walk_promotions(data, promos)

    deals = []
    for p in promos.values():
        if p.get("hidden") or p.get("active") is False:
            continue
        tags = [t.get("text", "") for t in p.get("tags") or [] if not t.get("inverse")]
        deal_text = ", ".join(t for t in tags if t) or (p.get("subtitle") or "")
        # "2 voor 3,49" -> "2 voor €3.49" to match the other stores
        deal_text = re.sub(r"(?<![\d€])(\d+),(\d{2})\b", r"€\1.\2", deal_text)
        deals.append(
            Deal(
                store="Jumbo",
                title=(p.get("title") or "").strip(),
                deal=deal_text.strip(),
                category=p.get("group") or "",  # "Week" or "Seizoen"
                valid_from=to_day((p.get("start") or {}).get("iso")),
                valid_until=to_day((p.get("end") or {}).get("iso")),
                url=BASE + p["url"] if p.get("url") else URL,
            )
        )
    return require_deals(deals, "Jumbo")
