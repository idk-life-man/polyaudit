"""Turn a wallet into a track record you can trust.

Headline numbers come from Polymarket's own all-time accounting (/user-stats), which splits
profit into trading (before fees), fees paid, and rebates/rewards. Concentration and longshot
stats come from the wallet's biggest closed wins. Nothing is estimated except the optional
Kelly sizing check.

Identity used throughout: total = trading before fees + fees (negative) + rebates & rewards.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

LONGSHOT = 0.10  # average entry price below this = lottery ticket
TOP_N = 10


def _f(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def is_open(p: dict) -> bool:
    """Still live. Settled-but-unredeemed rows come back under OPEN with row status REDEEMABLE."""
    return p.get("status", "OPEN") == "OPEN" and not p.get("redeemable")


def pnl_of(p: dict) -> float:
    if p.get("total_pnl") is not None:
        return _f(p["total_pnl"])
    return _f(p.get("realized_pnl")) + _f(p.get("unrealized_pnl"))


def bet_row(p: dict) -> dict:
    return {"title": p.get("title") or p.get("event_title") or "?", "outcome": p.get("outcome"),
            "avg_price": round(_f(p.get("avg_price")), 4), "pnl": round(pnl_of(p), 2),
            "slug": p.get("event_slug") or p.get("slug")}


@dataclass
class Record:
    has_history: bool = False
    total_pnl: float = 0.0
    trading_before_fees: float = 0.0
    fees: float = 0.0               # negative
    income: float = 0.0             # rebates, rewards, referrals, yield
    trading_net: float = 0.0        # trading_before_fees + fees
    unrealized: float = 0.0         # included in trading: paper P&L on bets still open
    income_share: float | None = None
    volume: float = 0.0
    trades: int = 0
    per_100: float | None = None    # total P&L per $100 traded
    joined: int | None = None
    top_n_profit: float = 0.0
    top_n_share: float | None = None        # of trading_net
    trading_ex_top_n: float | None = None
    wins_sampled: int = 0
    longshot_share: float | None = None     # of profit across the sampled biggest wins
    best: list = field(default_factory=list)
    open_value: float = 0.0
    open_count: int = 0
    open_events: list = field(default_factory=list)
    open_partial: bool = False
    curve: list = field(default_factory=list)
    curve_change: float | None = None
    max_drawdown: float | None = None
    flags: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def track_record(stats: dict, wins: list[dict], open_rows: list[dict], curve_points: list[dict] | None = None,
                 open_partial: bool = False) -> Record:
    r = Record(open_partial=open_partial)
    a = (stats or {}).get("all_time_pnl") or {}
    r.has_history = bool(a) and (_f(a.get("volume_usdc")) > 0 or _f(a.get("trade_count")) > 0)
    r.total_pnl = _f(a.get("economic_pnl"))
    r.fees = -abs(_f(a.get("fees_paid", a.get("fees"))))
    r.income = _f(a.get("wallet_income"))
    r.trading_before_fees = _f(a.get("trade_pnl")) if a.get("trade_pnl") is not None \
        else r.total_pnl - r.fees - r.income
    r.trading_net = r.trading_before_fees + r.fees
    r.unrealized = _f(a.get("unrealized_pnl"))
    r.volume = _f(a.get("volume_usdc"))
    r.trades = int(_f(a.get("trade_count")))
    r.joined = stats.get("join_date") if stats else None
    if r.volume > 0:
        r.per_100 = r.total_pnl / r.volume * 100
    if r.total_pnl > 0 and r.income > 0:
        r.income_share = r.income / r.total_pnl

    # biggest wins: closed wins plus settled-but-unredeemed winners still sitting under OPEN
    pool = [p for p in wins if pnl_of(p) > 0] + [p for p in open_rows if not is_open(p) and pnl_of(p) > 0]
    pool.sort(key=lambda p: -pnl_of(p))
    r.wins_sampled = len(pool)
    top = pool[:TOP_N]
    r.top_n_profit = sum(pnl_of(p) for p in top)
    if r.has_history:
        r.trading_ex_top_n = r.trading_net - r.top_n_profit
        if r.trading_net > 0:
            r.top_n_share = r.top_n_profit / r.trading_net
    won = sum(pnl_of(p) for p in pool)
    if won > 0:
        r.longshot_share = sum(pnl_of(p) for p in pool if 0 < _f(p.get("avg_price")) < LONGSHOT) / won
    r.best = [bet_row(p) for p in pool[:5]]

    by_event = defaultdict(float)
    for p in open_rows:
        v = _f(p.get("current_value"))
        if is_open(p) and v > 0:
            r.open_value += v
            r.open_count += 1
            by_event[p.get("event_title") or p.get("title") or "?"] += v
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
        r.max_drawdown = round(dd, 2)

    for k in ("total_pnl", "trading_before_fees", "fees", "income", "trading_net", "unrealized", "volume",
              "top_n_profit", "open_value"):
        setattr(r, k, round(getattr(r, k), 2))
    if r.trading_ex_top_n is not None:
        r.trading_ex_top_n = round(r.trading_ex_top_n, 2)
    r.flags = flags(r)
    return r


def money(x: float) -> str:
    s = f"${abs(x):,.0f}"
    return f"-{s}" if x < 0 else s


def flags(r: Record) -> list[dict]:
    """Plain-English read of the record. level: good / warn / info."""
    if not r.has_history:
        return [{"level": "info", "text": "No trading history found for this wallet."}]
    out = []
    if r.total_pnl > 0 and r.trading_net < 0:
        out.append({"level": "warn", "text": f"The bets lost {money(-r.trading_net)} after fees. "
                                             "All of the profit is rebates and rewards."})
    elif r.income_share is not None and r.income_share >= 0.4:
        out.append({"level": "warn", "text": f"{r.income_share:.0%} of the profit is rebates and rewards, not winning bets. "
                                             f"Trading alone made {money(r.trading_net)}."})
    if r.trading_net > 0 and r.top_n_share is not None and r.top_n_share >= 0.5:
        out.append({"level": "warn", "text": f"Its {TOP_N} best bets made {money(r.top_n_profit)}, "
                                             f"{r.top_n_share:.0%} of what its trading made overall."})
    if r.trading_net > 0 and r.trading_ex_top_n is not None and r.trading_ex_top_n < 0:
        out.append({"level": "warn", "text": f"Without those {TOP_N} bets, the trading is down {money(-r.trading_ex_top_n)}. "
                                             "A few hits, not a repeatable edge."})
    if r.longshot_share is not None and r.longshot_share >= 0.4 and r.wins_sampled >= 5:
        out.append({"level": "warn", "text": f"{r.longshot_share:.0%} of its biggest winnings came from lottery tickets "
                                             f"bought under {LONGSHOT * 100:.0f}¢. Hard to repeat on purpose."})
    if r.total_pnl > 0 and r.unrealized > 0.5 * r.total_pnl:
        out.append({"level": "warn", "text": f"{r.unrealized / r.total_pnl:.0%} of the profit is on bets that haven't "
                                             "resolved. It's paper until they settle."})
    if r.open_events and r.open_events[0]["share"] >= 0.5 and r.open_value >= 1000:
        e = r.open_events[0]
        out.append({"level": "warn", "text": f"{e['share']:.0%} of the open money sits on one event: {e['event'][:60]}."})
    if r.per_100 is not None and r.volume >= 100_000 and r.total_pnl > 0 and r.per_100 < 2:
        out.append({"level": "info", "text": f"Makes {money(r.per_100 * 100)} per $10,000 traded. Thin margins: "
                                             "small changes in fees or rebates can flip it."})
    if r.max_drawdown is not None and r.max_drawdown < 0 and r.curve_change is not None and r.curve_change > 0 \
            and -r.max_drawdown > r.curve_change:
        out.append({"level": "info", "text": f"Up {money(r.curve_change)} over the last month, but it fell "
                                             f"{money(-r.max_drawdown)} from a peak along the way."})
    if r.total_pnl < 0:
        out.append({"level": "info", "text": f"Down {money(-r.total_pnl)} all-time, fees and rebates included."})
    if r.trading_net > 0 and (r.top_n_share or 1) < 0.35 and (r.trading_ex_top_n or 0) > 0 \
            and (r.income_share or 0) < 0.4:
        out.append({"level": "good", "text": f"The trading itself is profitable and spread out: still up "
                                             f"{money(r.trading_ex_top_n)} without its {TOP_N} best bets."})
    if not out:
        out.append({"level": "info", "text": "Nothing unusual in how this wallet makes or loses money."})
    return out
