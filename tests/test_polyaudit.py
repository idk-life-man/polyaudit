import pytest

from polyaudit import data
from polyaudit.metrics import track_record


def pos(title, pnl, avg=0.5, value=0.0, event=None, outcome="Yes", status="CLOSED", **kw):
    d = dict(title=title, event_title=event or title, status=status, total_pnl=pnl, avg_price=avg,
             current_value=value, outcome=outcome, outcome_index=0, token_id=f"t-{title}",
             condition_id=f"c-{title}", event_slug=title.lower().replace(" ", "-"))
    d.update(kw)
    return d


def stats(trade_pnl, fees, income, unrealized=0.0, volume=1_000_000, trades=5000):
    econ = trade_pnl - abs(fees) + income
    return {"join_date": 1790000000, "all_time_pnl": {
        "economic_pnl": econ, "trade_pnl": trade_pnl, "fees_paid": -abs(fees), "wallet_income": income,
        "unrealized_pnl": unrealized, "volume_usdc": volume, "trade_count": trades}}


def test_rebate_farmer():
    # roughly the shape of the viral 5-minute BTC bot: half the profit is rebates
    s = stats(78_559, 34_063, 39_510, unrealized=-71, volume=6_808_530)
    wins = [pos(f"BTC 5m {i}", 6000 - 500 * i, avg=0.04 if i == 0 else 0.45) for i in range(12)]
    r = track_record(s, wins, [])
    assert r.total_pnl == pytest.approx(84_006)
    assert r.trading_net == pytest.approx(44_496)
    assert r.income_share == pytest.approx(39_510 / 84_006)
    assert r.per_100 == pytest.approx(84_006 / 6_808_530 * 100)
    assert r.top_n_profit == pytest.approx(sum(6000 - 500 * i for i in range(10)))
    assert r.trading_ex_top_n == pytest.approx(44_496 - r.top_n_profit)
    text = " ".join(f["text"] for f in r.flags)
    assert "rebates and rewards, not winning bets" in text and "per $10,000 traded" in text


def test_lottery_ticket_wallet():
    s = stats(12_000, 500, 0, volume=200_000)
    wins = [pos("Long shot A", 9000, avg=0.03), pos("Long shot B", 4000, avg=0.05)] + \
           [pos(f"Small {i}", 50, avg=0.6) for i in range(5)]
    r = track_record(s, wins, [])
    assert r.top_n_share > 1 and r.trading_ex_top_n < 0
    assert r.longshot_share == pytest.approx(13000 / 13250)
    text = " ".join(f["text"] for f in r.flags)
    assert "down $1,750" in text and "lottery tickets" in text


def test_bets_lost_but_rebates_saved_it():
    r = track_record(stats(5_000, 8_000, 6_000), [pos("x", 100)], [])
    assert r.trading_net == -3000 and r.total_pnl == 3000
    assert any("bets lost $3,000" in f["text"] for f in r.flags)


def test_spread_out_profit_reads_good():
    wins = [pos(f"Bet {i}", 300, avg=0.5) for i in range(200)]
    r = track_record(stats(40_000, 2_000, 500), wins, [])
    assert r.top_n_share < 0.35 and r.trading_ex_top_n > 0
    assert any(f["level"] == "good" for f in r.flags)


def test_open_book_and_unredeemed_winners():
    open_rows = [pos("A", 0, value=9000, event="Fed decision", status="OPEN"),
                 pos("B", 0, value=1000, event="Other", status="OPEN"),
                 pos("Settled win", 700, value=700, status="REDEEMABLE", redeemable=True)]
    r = track_record(stats(10_000, 100, 0), [], open_rows)
    assert r.open_count == 2 and r.open_value == 10000
    assert r.open_events[0]["event"] == "Fed decision" and r.open_events[0]["share"] == pytest.approx(.9)
    assert r.best[0]["title"] == "Settled win"  # unredeemed winner counts as a win, not as open
    assert any("one event" in f["text"] for f in r.flags)


def test_curve_and_drawdown():
    pts = [{"timestamp": t, "economic_pnl": v} for t, v in [(1, 1000), (2, 1500), (3, 700), (4, 1600)]]
    r = track_record(stats(1000, 0, 0), [], [], pts)
    assert [c["pnl"] for c in r.curve] == [0, 500, -300, 600]
    assert r.max_drawdown == pytest.approx(-800) and r.curve_change == 600


def test_empty_wallet():
    r = track_record({}, [], [])
    assert not r.has_history and r.flags[0]["text"].startswith("No trading history")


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


def test_fetch_wallet_params():
    seen = []

    def positions(p):
        seen.append(dict(p))
        if p["status"] == "CLOSED":
            assert p["include_archived"] is None if "include_archived" in p else True
            assert p["sort_by"] == "REALIZED_PNL" and p["sort_direction"] == "DESC"
            return {"data": [pos("w", 10)], "pagination": {"has_more": True, "next_cursor": "x"}}
        assert p["include_archived"] == "true" and p["sort_by"] == "CURRENT_VALUE"
        if p["cursor"] is None:
            return {"data": [pos("o1", 0, value=50, status="OPEN")], "pagination": {"has_more": True, "next_cursor": "n1"}}
        return {"data": [pos("o2", 0, value=0, status="OPEN")], "pagination": {"has_more": True, "next_cursor": "n2"}}

    out = data.fetch_wallet("0xabc", fake_get({
        "/positions": positions,
        "/user-stats": lambda p: {"data": stats(1, 0, 0)},
        "/user-pnl": lambda p: {"data": {"points": []}}}))
    assert [p["title"] for p in out["wins"]] == ["w"]          # one page of wins only
    assert [p["title"] for p in out["open"]] == ["o1", "o2"]   # stops once values hit zero
    assert not out["open_partial"] and out["stats"]["all_time_pnl"]["trade_pnl"] == 1


def test_sizing_check_runs():
    from polyaudit.sizing import sizing_check
    ps = [dict(pos("BTC above 120k?", 0, avg=.3, value=600, status="OPEN"), current_price=.35,
               opposite_outcome="No", negative_risk=False, redeemable=False),
          dict(pos("Fed cuts?", 0, avg=.5, value=400, status="OPEN"), current_price=.6, outcome="No", outcome_index=1,
               opposite_outcome="Yes", negative_risk=False, redeemable=False)]
    s = sizing_check(ps, {}, cash=1000)
    assert s["ok"] and s["bankroll"] == pytest.approx(2000)
    assert {r["contract"] for r in s["rows"]} == {"BTC above 120k Yes", "Fed cuts No"}
    assert all(r["implied_p"] > r["market_p"] for r in s["rows"])


def test_api_end_to_end(monkeypatch):
    from fastapi.testclient import TestClient
    from polyaudit import app as appmod

    addr = "0x" + "cd" * 20
    monkeypatch.setattr(appmod.data, "fetch_wallet", lambda w: {
        "stats": stats(78_559, 34_063, 39_510), "wins": [pos("a", 5000)], "open": [], "open_partial": False, "curve": []})
    appmod._cache.clear()
    c = TestClient(appmod.app)
    r = c.get("/api/audit", params={"q": addr})
    assert r.status_code == 200
    body = r.json()
    assert body["wallet"] == addr and body["record"]["total_pnl"] == pytest.approx(84_006) and "sizing" not in body
    assert c.get("/api/audit", params={"q": "bad input!!"}).status_code == 400
    assert c.get("/healthz").json() == {"ok": True}
