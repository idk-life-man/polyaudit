"""Polymarket public data, no keys.

Data API v2:
  /user-stats   all-time P&L breakdown (trading, fees, rebates, unrealized) - the source of truth
  /positions    CLOSED sorted by realized P&L (biggest wins), OPEN sorted by value (current book)
  /user-pnl     daily P&L for the last month
Gamma: profile search (username -> wallet), events (multi-outcome markets for the sizing check).

Why not just sum /positions? Losing positions on markets that have gone inactive drop out of
/positions entirely, so a sum over positions shows the winners and misses most of the losers.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

DATA_API = "https://data-api.polymarket.com/v2"
GAMMA_API = "https://gamma-api.polymarket.com"
UA = {"User-Agent": "polyaudit (+https://github.com/idk-life-man/polyaudit)"}
PAGE = 500
MAX_OPEN_PAGES = 4

ADDR = re.compile(r"0x[0-9a-fA-F]{40}")


def http_get(url: str, params: dict) -> object:
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(f"{url}?{q}", headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def resolve_wallet(query: str, get=http_get) -> tuple[str, str | None]:
    """Accept a 0x address, a polymarket.com profile URL, or a username. Returns (wallet, name)."""
    q = query.strip()
    m = ADDR.search(q)
    if m:
        return m.group(0).lower(), None
    q = re.sub(r"^https?://(www\.)?polymarket\.com/", "", q)
    q = q.split("?")[0].strip("/").removeprefix("profile/").lstrip("@")
    if not q or not re.fullmatch(r"[\w.\-]{1,64}", q):
        raise ValueError("Paste a wallet address (0x...), a Polymarket profile link, or a username.")
    res = get(f"{GAMMA_API}/public-search", {"q": q, "search_profiles": "true", "limit_per_type": 10})
    profiles = (res or {}).get("profiles") or []
    exact = [p for p in profiles if (p.get("name") or "").lower() == q.lower()]
    pick = (exact or profiles or [None])[0]
    if not pick or not pick.get("proxyWallet"):
        raise ValueError(f"No Polymarket profile found for '{q}'.")
    return pick["proxyWallet"].lower(), pick.get("name")


def fetch_stats(wallet: str, get=http_get) -> dict:
    return (get(f"{DATA_API}/user-stats", {"user": wallet}) or {}).get("data") or {}


def fetch_top_wins(wallet: str, get=http_get) -> list[dict]:
    page = get(f"{DATA_API}/positions", {"user": wallet, "status": "CLOSED", "limit": PAGE,
                                         "sort_by": "REALIZED_PNL", "sort_direction": "DESC"})
    return page.get("data") or []


def fetch_open(wallet: str, get=http_get) -> tuple[list[dict], bool]:
    """OPEN is a superset: it also holds settled-but-unredeemed rows (row status REDEEMABLE)."""
    out, cursor = [], None
    for _ in range(MAX_OPEN_PAGES):
        page = get(f"{DATA_API}/positions", {"user": wallet, "status": "OPEN", "limit": PAGE, "cursor": cursor,
                                             "sort_by": "CURRENT_VALUE", "sort_direction": "DESC",
                                             "include_archived": "true"})
        rows = page.get("data") or []
        out.extend(rows)
        pag = page.get("pagination") or {}
        cursor = pag.get("next_cursor")
        if not pag.get("has_more") or not cursor:
            return out, False
        if rows and float(rows[-1].get("current_value") or 0) <= 0:
            return out, False  # sorted by value: the rest is worthless dust
    return out, True


def fetch_pnl_curve(wallet: str, get=http_get) -> list[dict]:
    try:
        res = get(f"{DATA_API}/user-pnl", {"user": wallet, "interval": "1m", "fidelity": "1d"})
        return ((res or {}).get("data") or {}).get("points") or []
    except Exception:
        return []


def fetch_wallet(wallet: str, get=http_get) -> dict:
    with ThreadPoolExecutor(4) as ex:
        f_stats = ex.submit(fetch_stats, wallet, get)
        f_wins = ex.submit(fetch_top_wins, wallet, get)
        f_open = ex.submit(fetch_open, wallet, get)
        f_curve = ex.submit(fetch_pnl_curve, wallet, get)
        open_rows, open_partial = f_open.result()
        return {"stats": f_stats.result(), "wins": f_wins.result(), "open": open_rows,
                "open_partial": open_partial, "curve": f_curve.result()}


def fetch_events(slugs: set[str], get=http_get) -> dict[str, dict]:
    def one(s):
        try:
            evs = get(f"{GAMMA_API}/events", {"slug": s})
            return s, (evs[0] if evs else None)
        except Exception:
            return s, None
    with ThreadPoolExecutor(8) as ex:
        return {s: e for s, e in ex.map(one, sorted(slugs)) if e}
