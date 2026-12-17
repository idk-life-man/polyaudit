# polyaudit

**Paste any Polymarket wallet, get the real track record.** What the bets made, what went to fees, how much of the "profit" is rebates, how much came from its 10 best bets, and whether the open book is sized for more conviction than the market gives it.

**Live: LIVE_URL** (no sign-in, public data only)

Built for the "my AI bot made $25k on Polymarket" era: check the wallet yourself instead of trusting the screenshot.

## What it shows

| | |
|---|---|
| **All-time P&L** | Polymarket's own all-time accounting for the wallet, split into bets (before fees), fees paid, and rebates and rewards |
| **Per $10,000 traded** | How much it actually keeps per dollar of volume |
| **Best 10 bets** | What its 10 biggest wins made, and what the bets made without them. Negative means the "edge" is a few hits |
| **Longshots** | Share of its biggest winnings that came from positions bought under 10¢ |
| **Last 30 days** | P&L curve and the biggest drop from a peak |
| **Open book** | Where the open money sits, by event |
| **Sizing check** | Enter the wallet's idle cash and [polykelly](https://github.com/idk-life-man/polykelly) works out the win probability each open bet needs for its size to be Kelly-optimal, plus worst case and the chance of losing 25%+ |

Plain-English notes and a verdict stamp sum it up (HALF REBATES, MOSTLY LUCK, LOTTO TICKETS, PAPER GAINS, LEGIT, ...). Every audit has a shareable link: `/?q=<username or wallet>`.

## How it works

- Username or profile link to wallet: Gamma `public-search`.
- All-time P&L: Data API v2 `/user-stats` (trade P&L, fees, rebates, unrealized, volume). This is the source of truth.
- Biggest wins: `/positions?status=CLOSED` sorted by realized P&L (top 500), plus settled-but-unredeemed winners.
- Open book: `/positions?status=OPEN` sorted by value, archived markets included.
- Recent curve: `/user-pnl` (1 month, daily).
- Sizing: polykelly's implied conviction on the 25 largest open bets, with multi-outcome events handled as one event.
- Everything is fetched in parallel and cached for 10 minutes per wallet.

**Why not just add up `/positions`?** Losing positions on markets that have gone inactive drop out of it, so a sum over positions shows the winners and misses most of the losers. On one viral 5-minute BTC bot that sum says +$1.6M; its real all-time P&L is about +$84k, and roughly half of that is maker and taker rebates.

## Run it yourself

```bash
git clone https://github.com/idk-life-man/polyaudit && cd polyaudit
pip install -r requirements.txt
uvicorn polyaudit.app:app --port 8000
# open http://localhost:8000
```

API: `GET /api/audit?q=<wallet | username | profile url>&cash=<optional idle cash>`

## Limits

- Totals are Polymarket's own numbers. Open positions are marked at the current price.
- Concentration and longshot stats use the wallet's 500 biggest closed wins.
- The 30-day curve comes from Polymarket's P&L endpoint, which only goes back about a month.
- Idle cash isn't in the public data, so the sizing check needs you to enter it.

MIT. Not financial advice.
