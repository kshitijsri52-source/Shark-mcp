# Shark Exchange connector for Claude

A read-only MCP server that gives Claude live Shark Exchange market data.
It uses only Shark's public market endpoints, so it needs **no API key**
and **cannot see your account or place orders**.

## Tools

| Tool | What it returns |
|---|---|
| `get_ticker` | Last price, 24h change, high/low, volume, trade count |
| `get_order_book` | Best bid/ask, spread, top N levels each side |
| `get_recent_trades` | Latest trades with taker buy/sell side and totals |
| `get_candles` | OHLCV candles, 1m to 1M, last price or mark price |
| `get_mark_price` | Mark price vs last price (the basis) |
| `get_contracts` | Pairs, max leverage, fees, precisions, funding interval |

All times are shown in IST. Pairs can be written `BTCUSDT`, `btcusdt` or `BTC/USDT`.

## 1. Put it online (Render, free)

Claude connects to connectors over the internet, so the server needs a public HTTPS URL.

1. Make a new GitHub repo and upload these files.
2. On render.com: **New → Blueprint**, pick the repo. `render.yaml` sets everything up,
   including a random `CONNECTOR_SECRET`.
3. When it's live, open the service's **Environment** tab and copy `CONNECTOR_SECRET`.

Your connector URL is:

```
https://<your-service>.onrender.com/mcp/<CONNECTOR_SECRET>
```

Any host that runs Python or Docker works too (Railway, Fly.io, a VPS) — just run
`python server.py` and set `PORT` and `CONNECTOR_SECRET`.

The free Render plan sleeps after inactivity, so the first call after a break can take ~30 s.

## 2. Add it to Claude

In Claude on the web: **Settings → Connectors → Add custom connector**, name it
"Shark Exchange", paste the URL above, and leave the OAuth fields empty.
Then turn it on from the tools menu in a chat.

## Run locally

```
pip install -r requirements.txt
python server.py          # http://localhost:8000/mcp
```

## Environment variables

| Variable | Purpose |
|---|---|
| `PORT` | Port to listen on (default 8000) |
| `CONNECTOR_SECRET` | Hides the endpoint at `/mcp/<secret>` so strangers can't use up your rate limit |
| `PUBLIC_HOST` | Optional: your hostname, to turn on Host-header checks |
| `SHARK_BASE_URL` | Optional: defaults to `https://api.sharkexchange.in` |

## Notes

- Shark allows 60 public requests per minute per IP; the server caches replies for a
  few seconds to stay well under that.
- Shark has no public REST endpoint for funding rate or open interest (only the
  funding interval), so those aren't included.
- Built from Shark's API docs at docs.sharkexchange.in. If Shark changes a response
  format, the field mapping is in `server.py`.

## Phone voice alerts (optional)

`alerts.py` watches BTCUSDT 15-minute candles in the background and writes short messages into a private feed at `/voice`:
"Get ready, long. BTC price ..." up to 4 minutes before the candle closes, then "Enter" or "Cancelled".
The BTC Voice Android app (branch `android-app`) reads the feed and says them aloud.

It is off until `ALERT_KEY` (made by the app, 32+ characters) is set in Railway → Variables. Requests and answers are signed with
that key, and the key itself is never sent. Never commit it. Optional: `ALERT_RISK` (2.21) and `ALERT_MARGIN` (5), in USDT.
It reads public prices only and places no orders.
