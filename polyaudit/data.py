"""Polymarket public data, no keys.

Data API v2: positions (every status), user-pnl (recent PnL curve).
Gamma: profile search (username -> wallet), events (for multi-outcome markets).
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

# OPEN is a superset (it includes settled-but-unredeemed rows, which keep row status
# REDEEMABLE); CLOSED is positions the wallet exited or redeemed. Together: everything.
STATUSES = ("OPEN", "CLOSED")
PAGE = 500
MAX_PER_STATUS = 20_000  # 40 pages; anything past this is flagged as partial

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


def fetch_status(wallet: str, status: str, get=http_get) -> tuple[list[dict], bool]:
    out, cursor = [], None
    while True:
        page = get(f"{DATA_API}/positions", {"user": wallet, "status": status, "limit": PAGE, "cursor": cursor,
                                             # the API rejects include_archived together with CLOSED
                                             "include_archived": "true" if status != "CLOSED" else None})
        out.extend(page.get("data") or [])
        pag = page.get("pagination") or {}
        cursor = pag.get("next_cursor")
        if not pag.get("has_more") or not cursor:
            return out, False
        if len(out) >= MAX_PER_STATUS:
            return out, True


def fetch_all_positions(wallet: str, get=http_get) -> tuple[list[dict], bool]:
    with ThreadPoolExecutor(len(STATUSES)) as ex:
        parts = list(ex.map(lambda s: fetch_status(wallet, s, get), STATUSES))
    seen, out, partial = set(), [], False
    for status, (rows, cut) in zip(STATUSES, parts):
        partial |= cut
        for p in rows:
            key = (p.get("token_id") or p.get("condition_id"), p.get("outcome_index"), p.get("status"), status)
            if key not in seen:
                seen.add(key)
                out.append(p)
    return out, partial


def fetch_pnl_curve(wallet: str, get=http_get) -> list[dict]:
    try:
        res = get(f"{DATA_API}/user-pnl", {"user": wallet, "interval": "1m", "fidelity": "1d"})
        return ((res or {}).get("data") or {}).get("points") or []
    except Exception:
        return []


def fetch_events(slugs: set[str], get=http_get) -> dict[str, dict]:
    def one(s):
        try:
            evs = get(f"{GAMMA_API}/events", {"slug": s})
            return s, (evs[0] if evs else None)
        except Exception:
            return s, None
    with ThreadPoolExecutor(8) as ex:
        return {s: e for s, e in ex.map(one, sorted(slugs)) if e}
