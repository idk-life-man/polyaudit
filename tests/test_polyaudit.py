import pytest

from polyaudit import data
from polyaudit.metrics import track_record


def pos(title, status, pnl, avg=0.5, value=0.0, event=None, outcome="Yes", **kw):
    d = dict(title=title, event_title=event or title, status=status, total_pnl=pnl, avg_price=avg,
             current_value=value, outcome=outcome, outcome_index=0, token_id=f"t-{title}-{status}",
             condition_id=f"c-{title}", event_slug=title.lower().replace(" ", "-"))
    d.update(kw)
    return d


def lottery_wallet():
    # two huge longshot hits, a long tail of small losers
    ps = [pos("Long shot A", "REDEEMABLE", 9000, avg=0.03, redeemable=True), pos("Long shot B", "CLOSED", 4000, avg=0.05)]
    ps += [pos(f"Grind {i}", "REDEEMABLE", -150, avg=0.6, redeemable=True) for i in range(60)]
    ps += [pos("Open bet", "OPEN", 500, avg=0.4, value=2500, event="Election")]
    return ps


def test_lottery_profile_is_flagged():
    r = track_record(lottery_wallet())
    assert r.net_pnl == pytest.approx(9000 + 4000 - 60 * 150 + 500)
    assert r.settled_pnl == pytest.approx(13000 - 9000)
    assert r.open_pnl == 500 and r.open_value == 2500 and r.open_count == 1
    assert r.resolved == 62 and r.wins == 2
    assert r.top_n_share == pytest.approx(1.0)
    assert r.net_ex_top_n == pytest.approx(r.net_pnl - 13500)
    assert r.longshot_share == pytest.approx(13000 / 13500)
    text = " ".join(f["text"] for f in r.flags)
    assert "best bets" in text and "lottery tickets" in text and "down" in text
    assert r.best[0]["title"] == "Long shot A" and r.worst[0]["pnl"] == -150


def test_spread_out_profit_reads_good():
    ps = [pos(f"Bet {i}", "CLOSED", 100 if i % 3 else -60, avg=0.5) for i in range(90)]
    r = track_record(ps)
    assert r.net_pnl == pytest.approx(60 * 100 - 30 * 60)
    assert r.top_n_share < 0.35 and r.net_ex_top_n > 0
    assert any(f["level"] == "good" for f in r.flags)


def test_curve_and_drawdown():
    pts = [{"timestamp": t, "economic_pnl": v} for t, v in [(1, 1000), (2, 1500), (3, 700), (4, 1600)]]
    r = track_record([pos("x", "CLOSED", 1)], pts)
    assert [c["pnl"] for c in r.curve] == [0, 500, -300, 600]
    assert r.max_drawdown == pytest.approx(-800) and r.curve_change == 600


def test_empty_wallet():
    r = track_record([])
    assert r.flags[0]["text"].startswith("No positions")


def test_concentrated_open_book_flag():
    ps = [pos("A", "OPEN", 0, value=9000, event="Fed decision"), pos("B", "OPEN", 0, value=1000, event="Other")]
    r = track_record(ps)
    assert r.open_events[0]["event"] == "Fed decision" and r.open_events[0]["share"] == pytest.approx(.9)
    assert any("one event" in f["text"] for f in r.flags)


def fake_get(routes):
    def get(url, params):
        for key, fn in routes.items():
            if url.endswith(key):
                return fn(params)
        raise AssertionError(url)
    return get


def test_resolve_wallet_forms():
    addr = "0x" + "ab" * 20
    get = fake_get({"/public-search": lambda p: {"profiles": [
        {"name": "someone-else", "proxyWallet": "0x" + "11" * 20},
        {"name": p["q"], "proxyWallet": addr.upper().replace("0X", "0x")}]}})
    assert data.resolve_wallet(addr)[0] == addr
    assert data.resolve_wallet(f"https://polymarket.com/profile/{addr}")[0] == addr
    assert data.resolve_wallet("https://polymarket.com/@ply-pm0?via=x", get) == (addr, "ply-pm0")
    assert data.resolve_wallet("@ply-pm0", get)[0] == addr
    with pytest.raises(ValueError):
        data.resolve_wallet("not a wallet!!", get)
    with pytest.raises(ValueError):
        data.resolve_wallet("ghost", fake_get({"/public-search": lambda p: {"profiles": []}}))


def test_fetch_all_paginates_and_dedupes():
    calls = []

    def positions(p):
        calls.append((p["status"], p["cursor"]))
        assert (p["include_archived"] is None) == (p["status"] == "CLOSED")
        if p["status"] != "CLOSED":
            return {"data": [], "pagination": {"has_more": False}}
        if p["cursor"] is None:
            return {"data": [pos("a", "CLOSED", 1), pos("b", "CLOSED", 2)], "pagination": {"has_more": True, "next_cursor": "n1"}}
        return {"data": [pos("b", "CLOSED", 2), pos("c", "CLOSED", 3)], "pagination": {"has_more": False}}

    out, partial = data.fetch_all_positions("0xabc", fake_get({"/positions": positions}))
    assert [p["title"] for p in out] == ["a", "b", "c"] and not partial
    assert ("CLOSED", "n1") in calls and len({c[0] for c in calls}) == len(data.STATUSES)


def test_sizing_check_runs():
    from polyaudit.sizing import sizing_check
    ps = [dict(pos("BTC above 120k?", "OPEN", 0, avg=.3, value=600), current_price=.35, outcome="Yes",
               opposite_outcome="No", negative_risk=False, redeemable=False),
          dict(pos("Fed cuts?", "OPEN", 0, avg=.5, value=400), current_price=.6, outcome="No", outcome_index=1,
               opposite_outcome="Yes", negative_risk=False, redeemable=False)]
    s = sizing_check(ps, {}, cash=1000)
    assert s["ok"] and s["bankroll"] == pytest.approx(2000)
    assert {r["contract"] for r in s["rows"]} == {"BTC above 120k Yes", "Fed cuts No"}
    assert all(r["implied_p"] > r["market_p"] for r in s["rows"])  # any long stake implies p above market


def test_api_end_to_end(monkeypatch):
    from fastapi.testclient import TestClient
    from polyaudit import app as appmod

    addr = "0x" + "cd" * 20
    monkeypatch.setattr(appmod.data, "fetch_all_positions", lambda w: (lottery_wallet(), False))
    monkeypatch.setattr(appmod.data, "fetch_pnl_curve", lambda w: [])
    appmod._cache.clear()
    c = TestClient(appmod.app)
    r = c.get("/api/audit", params={"q": addr})
    assert r.status_code == 200
    body = r.json()
    assert body["wallet"] == addr and body["record"]["resolved"] == 62 and "sizing" not in body
    assert c.get("/api/audit", params={"q": "bad input!!"}).status_code == 400
    assert c.get("/healthz").json() == {"ok": True}
