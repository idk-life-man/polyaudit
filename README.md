# polyaudit

**Paste any Polymarket wallet, get the real track record.** What's settled vs still paper, how much came from its 10 best bets, how much from lottery tickets, and whether the open book is sized for more conviction than the market gives it.

**Live: LIVE_URL** (no sign-in, public data only)

Built for the "my AI bot made $25k on Polymarket" era: check the wallet yourself instead of trusting the screenshot.

## What it shows

| | |
|---|---|
| **Net P&L** | Polymarket's own per-position accounting (realized + unrealized, fees included), split into settled bets and bets still open |
| **Best 10 bets** | Share of all profit from the 10 biggest winners, and the net P&L without them. If it's negative, the "edge" is a few hits |
| **Longshots** | Share of profit from positions bought under 10¢ |
| **Last 30 days** | P&L curve and the biggest drop from a peak |
| **Open book** | Where the open money sits, by event |
| **Sizing check** | Enter the wallet's idle cash and [polykelly](https://github.com/idk-life-man/polykelly) works out the win probability each open bet needs for its size to be Kelly-optimal, plus worst case and the chance of losing 25%+ |

Plain-English notes and a verdict stamp sum it up (MOSTLY LUCK, LOTTO TICKETS, PAPER GAINS, LEGIT, ...). Every audit has a shareable link: `/?q=<username or wallet>`.

## How it works

- Username or profile link to wallet: Gamma `public-search`.
- Every position the wallet has ever held: Data API v2 `/positions`, all five statuses (`OPEN`, `REDEEMABLE`, `REDEEMABLE_LOST`, `MERGEABLE`, `CLOSED`), archived included, 500 per page, fetched in parallel. Wallets with more than 20,000 positions in one status are read partially and flagged.
- Recent P&L curve: Data API v2 `/user-pnl` (1 month, daily).
- Sizing: polykelly's implied conviction on the 25 largest open bets, with multi-outcome events handled as one event (one winner).
- Results are cached for 10 minutes per wallet.

## Run it yourself

```bash
git clone https://github.com/idk-life-man/polyaudit && cd polyaudit
pip install -r requirements.txt
uvicorn polyaudit.app:app --port 8000
# open http://localhost:8000
```

API: `GET /api/audit?q=<wallet | username | profile url>&cash=<optional idle cash>`

## Limits

- P&L is only as good as Polymarket's per-position numbers. Open positions are marked at the current price.
- The 30-day curve comes from Polymarket's P&L endpoint, which only goes back about a month.
- Idle cash isn't in the public data, so the sizing check needs you to enter it.

MIT. Not financial advice.
