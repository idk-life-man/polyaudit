"""Optional Kelly check on the open book, via polykelly.

With market prices as beliefs, the Kelly-optimal book is empty, so the useful
output is *implied conviction*: the probability at which each current stake
would be exactly Kelly-optimal given everything else held. Needs the wallet's
idle cash to be meaningful, so it only runs when the user gives it.
"""
from __future__ import annotations

from polykelly.audit import Book, implied_conviction, risk
from polykelly.polymarket import build_book

MAX_CONTRACTS = 25


def sizing_check(open_positions: list[dict], events_by_slug: dict, cash: float) -> dict:
    live = sorted((p for p in open_positions if float(p.get("current_value") or 0) > 0),
                  key=lambda p: -float(p.get("current_value") or 0))
    top, rest = live[:MAX_CONTRACTS], live[MAX_CONTRACTS:]
    rest_value = sum(float(p.get("current_value") or 0) for p in rest)
    # positions left out are treated as cash-like so the bankroll stays right
    d = build_book(top, events_by_slug, cash=cash + rest_value)
    if not d["events"]:
        return {"ok": False, "reason": "No open positions that can be sized (all near-certain or resolved)."}
    book = Book.from_dict(d)
    rk = risk(book, n=40_000)
    conv = implied_conviction(book)
    rows = [{"contract": c.contract, "stake": round(c.stake, 2), "market_p": round(c.market_p, 4),
             "implied_p": round(c.implied_p, 4)} for c in sorted(conv, key=lambda c: -c.stake)]
    return {
        "ok": True,
        "bankroll": round(rk.bankroll, 2),
        "invested_share": round(rk.invested / rk.bankroll, 4) if rk.bankroll else None,
        "worst_case_loss": round(1 - rk.worst_case, 4),
        "p_lose_25": round(rk.p_lose_25, 4),
        "p_lose_50": round(rk.p_lose_50, 4),
        "rows": rows,
        "left_out": len(rest),
        "skipped": d.get("skipped", []),
    }
