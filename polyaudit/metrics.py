"""Turn a wallet's positions into a track record you can trust.

Every number comes from Polymarket's own per-position accounting (total_pnl =
realized + unrealized, fees included). Nothing is estimated except the optional
Kelly sizing check, which uses polykelly.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

def is_open(p: dict) -> bool:
    """Still live. Settled-but-unredeemed rows come back under OPEN with row status REDEEMABLE."""
    return p.get("status", "OPEN") == "OPEN" and not p.get("redeemable")
LONGSHOT = 0.10  # average entry price below this = lottery ticket
TOP_N = 10


def _f(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def pnl_of(p: dict) -> float:
    if p.get("total_pnl") is not None:
        return _f(p["total_pnl"])
    return _f(p.get("realized_pnl")) + _f(p.get("unrealized_pnl"))


def bet_row(p: dict) -> dict:
    return {"title": p.get("title") or p.get("event_title") or "?", "outcome": p.get("outcome"),
            "avg_price": round(_f(p.get("avg_price")), 4), "pnl": round(pnl_of(p), 2),
            "status": p.get("status"), "slug": p.get("event_slug") or p.get("slug")}


@dataclass
class Record:
    positions: int = 0
    net_pnl: float = 0.0
    settled_pnl: float = 0.0   # on bets that are closed or resolved
    open_pnl: float = 0.0      # on bets still open (paper, marked at current price)
    resolved: int = 0
    wins: int = 0
    win_rate: float | None = None
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    top_n_profit: float = 0.0
    top_n_share: float | None = None      # of gross profit
    net_ex_top_n: float = 0.0
    longshot_wins: int = 0
    longshot_profit: float = 0.0
    longshot_share: float | None = None   # of gross profit
    best: list = field(default_factory=list)
    worst: list = field(default_factory=list)
    open_value: float = 0.0
    open_count: int = 0
    open_events: list = field(default_factory=list)  # [{event, value, share}]
    curve: list = field(default_factory=list)        # [{t, pnl}] last ~30 days
    curve_change: float | None = None
    max_drawdown: float | None = None                # dollars, peak to trough, last ~30 days
    partial: bool = False
    flags: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def track_record(positions: list[dict], curve_points: list[dict] | None = None, partial: bool = False) -> Record:
    r = Record(positions=len(positions), partial=partial)
    pnls = []
    by_event = defaultdict(float)
    for p in positions:
        x = pnl_of(p)
        r.net_pnl += x
        pnls.append((x, p))
        if is_open(p):
            r.open_pnl += x
            v = _f(p.get("current_value"))
            if v > 0:
                r.open_value += v
                r.open_count += 1
                by_event[p.get("event_title") or p.get("title") or "?"] += v
        else:
            r.settled_pnl += x
            r.resolved += 1
            r.wins += x > 0
        if x > 0:
            r.gross_profit += x
            if 0 < _f(p.get("avg_price")) < LONGSHOT:
                r.longshot_wins += 1
                r.longshot_profit += x
        else:
            r.gross_loss += x

    if r.resolved:
        r.win_rate = r.wins / r.resolved
    pnls.sort(key=lambda t: -t[0])
    top = [x for x, _ in pnls[:TOP_N] if x > 0]
    r.top_n_profit = sum(top)
    r.net_ex_top_n = r.net_pnl - r.top_n_profit
    if r.gross_profit > 0:
        r.top_n_share = r.top_n_profit / r.gross_profit
        r.longshot_share = r.longshot_profit / r.gross_profit
    r.best = [bet_row(p) for x, p in pnls[:5] if x > 0]
    r.worst = [bet_row(p) for x, p in reversed(pnls[-5:]) if x < 0]
    if r.open_value > 0:
        r.open_events = [{"event": e, "value": round(v, 2), "share": round(v / r.open_value, 4)}
                         for e, v in sorted(by_event.items(), key=lambda kv: -kv[1])[:5]]

    pts = [p for p in (curve_points or []) if p.get("economic_pnl") is not None]
    if len(pts) >= 2:
        base = _f(pts[0]["economic_pnl"])
        r.curve = [{"t": int(p["timestamp"]), "pnl": round(_f(p["economic_pnl"]) - base, 2)} for p in pts]
        r.curve_change = r.curve[-1]["pnl"]
        peak, dd = r.curve[0]["pnl"], 0.0
        for c in r.curve:
            peak = max(peak, c["pnl"])
            dd = min(dd, c["pnl"] - peak)
        r.max_drawdown = dd

    for k in ("net_pnl", "settled_pnl", "open_pnl", "gross_profit", "gross_loss", "top_n_profit",
              "net_ex_top_n", "longshot_profit", "open_value"):
        setattr(r, k, round(getattr(r, k), 2))
    r.flags = flags(r)
    return r


def money(x: float) -> str:
    s = f"${abs(x):,.0f}"
    return f"-{s}" if x < 0 else s


def flags(r: Record) -> list[dict]:
    """Plain-English read of the record. level: good / warn / info."""
    out = []
    if r.positions == 0:
        return [{"level": "info", "text": "No positions found for this wallet."}]
    if r.partial:
        out.append({"level": "info", "text": "Very active wallet: only the first 20,000 positions per status were read, so totals are partial."})
    if r.top_n_share is not None and r.top_n_share >= 0.5 and r.gross_profit > 0:
        out.append({"level": "warn", "text": f"{r.top_n_share:.0%} of all profit came from its {TOP_N} best bets."})
    if r.net_pnl > 0 and r.net_ex_top_n < 0:
        out.append({"level": "warn", "text": f"Without those {TOP_N} bets it's down {money(-r.net_ex_top_n)}. The edge is a few hits, not a repeatable process."})
    if r.longshot_share is not None and r.longshot_share >= 0.4:
        out.append({"level": "warn", "text": f"{r.longshot_share:.0%} of profit came from lottery tickets bought under {LONGSHOT * 100:.0f}¢. Hard to repeat on purpose."})
    if r.net_pnl > 0 and r.open_pnl > 0.5 * r.net_pnl:
        out.append({"level": "warn", "text": f"{r.open_pnl / r.net_pnl:.0%} of the profit is on bets that haven't resolved yet. It's paper until they settle."})
    if r.net_pnl < 0 < r.settled_pnl:
        out.append({"level": "warn", "text": "Settled bets are up, but open bets are under water."})
    if r.open_events and r.open_events[0]["share"] >= 0.5 and r.open_value >= 1000:
        e = r.open_events[0]
        out.append({"level": "warn", "text": f"{e['share']:.0%} of the open money sits on one event: {e['event'][:60]}."})
    if r.max_drawdown is not None and r.max_drawdown < 0 and r.curve_change is not None and r.curve_change > 0 \
            and -r.max_drawdown > r.curve_change:
        out.append({"level": "info", "text": f"Up {money(r.curve_change)} over the last month, but it fell {money(-r.max_drawdown)} from a peak along the way."})
    if r.resolved >= 50 and r.net_pnl > 0 and (r.top_n_share or 1) < 0.35 and r.net_ex_top_n > 0:
        out.append({"level": "good", "text": f"Profit is spread out: still up {money(r.net_ex_top_n)} without its {TOP_N} best bets."})
    if not out:
        out.append({"level": "info", "text": "Nothing unusual in how this wallet makes or loses money."})
    return out
