"""
Shark Exchange market-data connector (remote MCP server).

Read-only. Uses only Shark Exchange's public market endpoints, so it needs
no API key and can never touch your account or place an order.

Run locally:   python server.py            -> http://localhost:8000/mcp
Environment:
  PORT               port to listen on (default 8000; most hosts set this)
  CONNECTOR_SECRET   optional; if set, the URL becomes /mcp/<secret>
  PUBLIC_HOST        optional; your public hostname, e.g. shark-mcp.onrender.com
  SHARK_BASE_URL     optional; default https://api.sharkexchange.in
  SHARK_SOCKET_URL   optional; default https://fawss.sharkexchange.in (public live stream)
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import requests
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

BASE_URL = os.environ.get("SHARK_BASE_URL", "https://api.sharkexchange.in").rstrip("/")
IST = timezone(timedelta(hours=5, minutes=30))
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)

Interval = Literal[
    "1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h",
    "6h", "8h", "12h", "1d", "3d", "1w", "1M",
]

mcp = MCPServer(
    name="Shark Exchange",
    instructions=(
        "Read-only public market data from Shark Exchange (Indian crypto futures). "
        "Pairs look like BTCUSDT or BTCINR. Times are shown in IST. "
        "Use get_contracts to find valid pairs, leverage limits, fees and precisions. "
        "This connector cannot see accounts or place orders."
    ),
)

# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #

_session = requests.Session()
_session.headers.update({"Accept": "application/json", "User-Agent": "shark-mcp/1.0"})
_cache: dict[str, tuple[float, Any]] = {}


class SharkError(ToolError):
    """Shown to Claude as a readable tool error."""


ERRORS = {
    2402: "unknown pair — check the symbol with get_contracts",
    2404: "Shark couldn't fetch trades right now",
    2405: "Shark couldn't fetch the ticker right now",
    2300: "Shark couldn't fetch exchange info right now",
}


def _call(method: str, path: str, *, params=None, body=None, ttl: float = 0) -> Any:
    """Call a public Shark endpoint, with a short cache to respect the 60 req/min limit."""
    key = f"{method} {path} {params} {body}"
    hit = _cache.get(key)
    if ttl and hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    try:
        r = _session.request(method, BASE_URL + path, params=params, json=body, timeout=15)
    except requests.RequestException as e:
        raise SharkError(f"Couldn't reach Shark Exchange: {e}") from e
    if r.status_code == 429:
        raise SharkError("Shark Exchange rate limit hit (60 requests/minute). Try again shortly.")
    try:
        data = r.json()
    except ValueError:
        raise SharkError(f"Shark Exchange returned HTTP {r.status_code} with no JSON.")
    if isinstance(data, dict):
        code = data.get("code") or data.get("errorCode")
        if r.status_code >= 400 or (isinstance(code, int) and code in ERRORS):
            msg = ERRORS.get(code) or data.get("message") or data.get("msg") or str(data)[:200]
            raise SharkError(f"Shark Exchange error {code or r.status_code}: {msg}")
    elif r.status_code >= 400:
        raise SharkError(f"Shark Exchange returned HTTP {r.status_code}.")
    if ttl:
        _cache[key] = (time.monotonic(), data)
    return data


def _unwrap(data: Any) -> Any:
    return data.get("data", data) if isinstance(data, dict) else data


def _pair_path(pair: str) -> str:
    p = pair.replace("/", "").replace("-", "").replace("_", "").strip().lower()
    if not p.isalnum():
        raise SharkError(f"'{pair}' doesn't look like a pair. Use something like BTCUSDT.")
    return p


def _num(x: Any) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _ist(ms: Any) -> str | None:
    v = _num(ms)
    if v is None:
        return None
    return datetime.fromtimestamp(v / 1000, IST).strftime("%Y-%m-%d %H:%M:%S IST")


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #

@mcp.tool(annotations=READ_ONLY)
def get_ticker(pair: str) -> dict:
    """24-hour ticker for a Shark Exchange futures pair (e.g. BTCUSDT): last price,
    24h change, high, low, volume and number of trades."""
    t = _unwrap(_call("GET", f"/v1/market/ticker24Hr/{_pair_path(pair)}", ttl=3))
    return {
        "pair": t.get("s", pair.upper()),
        "last_price": _num(t.get("c")),
        "last_qty": _num(t.get("Q")),
        "open_24h": _num(t.get("o")),
        "high_24h": _num(t.get("h")),
        "low_24h": _num(t.get("l")),
        "change_24h": _num(t.get("p")),
        "change_24h_pct": _num(t.get("P")),
        "weighted_avg_price": _num(t.get("w")),
        "volume_base": _num(t.get("v")),
        "volume_quote": _num(t.get("q")),
        "trades": t.get("n"),
        "window": f"{_ist(t.get('O'))} → {_ist(t.get('C'))}",
        "as_of": _ist(t.get("E")),
    }


@mcp.tool(annotations=READ_ONLY)
def get_order_book(pair: str, levels: int = 20) -> dict:
    """Order book for a pair: best bids and asks, spread, and total size on each side
    within the levels returned. levels = how many price levels per side (1-100)."""
    levels = max(1, min(int(levels), 100))
    d = _unwrap(_call("GET", f"/v1/market/depth/{_pair_path(pair)}", ttl=2))
    bids = [[_num(p), _num(q)] for p, q in (d.get("b") or [])][:levels]
    asks = [[_num(p), _num(q)] for p, q in (d.get("a") or [])][:levels]
    bids.sort(key=lambda x: -(x[0] or 0))
    asks.sort(key=lambda x: (x[0] or 0))
    best_bid = bids[0][0] if bids else None
    best_ask = asks[0][0] if asks else None
    spread = (best_ask - best_bid) if best_bid and best_ask else None
    mid = (best_ask + best_bid) / 2 if spread is not None else None
    return {
        "pair": d.get("s", pair.upper()),
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread": spread,
        "spread_pct": round(spread / mid * 100, 5) if mid else None,
        "bid_size_total": sum(q or 0 for _, q in bids),
        "ask_size_total": sum(q or 0 for _, q in asks),
        "bids": bids,
        "asks": asks,
        "as_of": _ist(d.get("E") or d.get("T")),
        "note": "Each level is [price, quantity].",
    }


@mcp.tool(annotations=READ_ONLY)
def get_recent_trades(pair: str, limit: int = 50) -> dict:
    """Most recent trades on a pair, newest first, with who was the aggressor
    (taker buy or taker sell) and a buy/sell volume summary. limit 1-500."""
    limit = max(1, min(int(limit), 500))
    rows = _unwrap(_call("GET", f"/v1/market/aggTrade/{_pair_path(pair)}", ttl=2)) or []
    trades = []
    for t in rows:
        trades.append({
            "time": _ist(t.get("T")),
            "price": _num(t.get("p")),
            "qty": _num(t.get("q")),
            # m = buyer is the maker, so the aggressor sold.
            "side": "taker_sell" if t.get("m") else "taker_buy",
            "_t": _num(t.get("T")) or 0,
        })
    trades.sort(key=lambda x: -x["_t"])
    trades = trades[:limit]
    for t in trades:
        t.pop("_t")
    buy = sum(t["qty"] or 0 for t in trades if t["side"] == "taker_buy")
    sell = sum(t["qty"] or 0 for t in trades if t["side"] == "taker_sell")
    return {
        "pair": pair.upper(),
        "count": len(trades),
        "taker_buy_qty": buy,
        "taker_sell_qty": sell,
        "trades": trades,
    }


@mcp.tool(annotations=READ_ONLY)
def get_candles(
    pair: str,
    interval: Interval = "5m",
    limit: int = 200,
    start_time: str | None = None,
    end_time: str | None = None,
    price_type: Literal["LAST_PRICE", "MARK_PRICE"] = "LAST_PRICE",
) -> dict:
    """OHLCV candles for a pair. interval: 1m 3m 5m 15m 30m 1h 2h 4h 6h 8h 12h 1d 3d 1w 1M.
    limit 1-1000. start_time / end_time are optional, as ISO dates or datetimes
    (IST if no zone is given, e.g. '2026-12-20 09:15'). price_type MARK_PRICE gives
    mark-price candles (what liquidations use)."""
    body: dict[str, Any] = {
        "pair": _pair_path(pair).upper(),
        "interval": interval,
        "limit": max(1, min(int(limit), 1000)),
    }
    for name, val in (("startTime", start_time), ("endTime", end_time)):
        if val:
            try:
                dt = datetime.fromisoformat(val.strip().replace("Z", "+00:00"))
            except ValueError:
                raise SharkError(f"Couldn't read {name} '{val}'. Use e.g. 2026-12-20 09:15.")
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=IST)
            body[name] = int(dt.timestamp() * 1000)
    rows = _unwrap(_call(
        "POST", "/v1/market/klines", params={"priceType": price_type}, body=body, ttl=5,
    )) or []
    candles = [{
        "open_time": _ist(c.get("startTime")),
        "open": _num(c.get("open")),
        "high": _num(c.get("high")),
        "low": _num(c.get("low")),
        "close": _num(c.get("close")),
        "volume": _num(c.get("volume")),
        "_t": _num(c.get("startTime")) or 0,
    } for c in rows]
    candles.sort(key=lambda c: c["_t"])
    for c in candles:
        c.pop("_t")
    return {
        "pair": body["pair"],
        "interval": interval,
        "price_type": price_type,
        "count": len(candles),
        "note": "Oldest first. The last candle may still be forming.",
        "candles": candles,
    }


@mcp.tool(annotations=READ_ONLY)
def get_mark_price(pair: str) -> dict:
    """Current mark price for a pair (the price Shark uses for liquidations and
    unrealised P&L), next to the last traded price."""
    p = _pair_path(pair).upper()
    mark = _unwrap(_call("POST", "/v1/market/klines", params={"priceType": "MARK_PRICE"},
                         body={"pair": p, "interval": "1m", "limit": 2}, ttl=3)) or []
    last = _unwrap(_call("POST", "/v1/market/klines", params={"priceType": "LAST_PRICE"},
                         body={"pair": p, "interval": "1m", "limit": 2}, ttl=3)) or []
    def newest(rows):
        return max(rows, key=lambda c: _num(c.get("startTime")) or 0) if rows else {}
    m, l = newest(mark), newest(last)
    mp, lp = _num(m.get("close")), _num(l.get("close"))
    return {
        "pair": p,
        "mark_price": mp,
        "last_price": lp,
        "basis": (lp - mp) if mp is not None and lp is not None else None,
        "as_of": _ist(m.get("endTime") or m.get("startTime")),
        "note": "Taken from the latest 1-minute mark-price and last-price candles.",
    }


@mcp.tool(annotations=READ_ONLY)
def get_contracts(market: str | None = None, search: str | None = None) -> dict:
    """List Shark Exchange futures contracts with max leverage, maker/taker fees,
    price and quantity precision, min/max order filters and funding interval.
    market: optional quote market such as USDT or INR. search: optional text to
    filter by, e.g. 'BTC'."""
    params = {"market": market} if market else None
    info = _unwrap(_call("GET", "/v1/exchange/exchangeInfo", params=params, ttl=300)) or {}
    contracts = info.get("contracts", []) if isinstance(info, dict) else info
    out = []
    for c in contracts or []:
        name = c.get("name") or c.get("contractName") or ""
        if search and search.lower() not in f"{name} {c.get('baseAsset','')}".lower():
            continue
        out.append({
            "pair": name,
            "contract_name": c.get("contractName"),
            "base": c.get("baseAsset"),
            "quote": c.get("quoteAsset"),
            "type": c.get("contractType"),
            "max_leverage": c.get("maxLeverage"),
            "maker_fee": c.get("makerFee"),
            "taker_fee": c.get("takerFee"),
            "price_precision": c.get("pricePrecision"),
            "quantity_precision": c.get("quantityPrecision"),
            "funding_interval_hours": c.get("fundingFeeInterval"),
            "margin_assets": c.get("marginAssetsSupported"),
            "filters": c.get("filters"),
        })
    return {"market": market or "all", "count": len(out), "contracts": out}


SOCKET_URL = os.environ.get("SHARK_SOCKET_URL", "https://fawss.sharkexchange.in").rstrip("/")


def _num_any(d: dict, *keys: str) -> float | None:
    for k in keys:
        if isinstance(d, dict) and d.get(k) is not None:
            v = _num(d.get(k))
            if v is not None:
                return v
    return None


@mcp.tool(annotations=READ_ONLY)
def get_funding_and_open_interest(pair: str, seconds: int = 8) -> dict:
    """Funding rate (current and upcoming), next funding time and, if Shark publishes it,
    open interest for a futures pair (e.g. BTCUSDT), read from Shark Exchange's public
    live stream. Listens to the markPrice, marketInfo and ticker topics plus the
    all-market streams for up to `seconds` (3-15), records the first message of every
    event, and searches all of them for an open-interest field. The raw messages are
    returned too."""
    import socketio  # python-socketio client; only loaded for this tool

    p = _pair_path(pair)
    seconds = max(3, min(int(seconds or 8), 15))
    got: dict[str, Any] = {}
    sio = socketio.Client(reconnection=False, logger=False, engineio_logger=False)

    @sio.on("*")
    def _any(event, *args):  # noqa: ANN001
        if event not in got:
            got[event] = args[0] if len(args) == 1 else list(args)

    try:
        sio.connect(SOCKET_URL, transports=["websocket"], wait_timeout=10)
        sio.emit("subscribe", {"params": [f"{p}@markPrice", f"{p}@marketInfo", f"{p}@ticker", "tickerArr", "markPriceArr", "allContractDetails"]})
        end = time.time() + seconds
        want = {"markPriceUpdate", "marketInfo", "24hrTicker", "tickerArr", "allContractDetails"}
        while time.time() < end and not want.issubset(got.keys()):
            sio.sleep(0.25)
    except Exception as e:  # noqa: BLE001
        raise SharkError(f"Couldn't read Shark's live stream: {e}") from e
    finally:
        try:
            sio.disconnect()
        except Exception:  # noqa: BLE001
            pass

    def mine(v: Any) -> Any:
        """Pick this pair's item out of an all-market list."""
        if isinstance(v, list):
            for m in v:
                if isinstance(m, dict) and str(m.get("s", m.get("symbol", m.get("contractName", "")))).lower() == p:
                    return m
            return None
        if isinstance(v, dict) and isinstance(v.get("data"), list):
            return mine(v["data"])
        return v

    picked = {k: mine(v) for k, v in got.items()}
    mark = picked.get("markPriceUpdate") or {}
    info = picked.get("marketInfo") or {}

    oi, oi_from = None, None
    def hunt(obj: Any, where: str) -> None:
        nonlocal oi, oi_from
        if oi is not None:
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = str(k).lower().replace("_", "")
                if kl in ("openinterest", "oi", "openinterestqty", "sumopeninterest", "openinterestvalue"):
                    n = _num(v)
                    if n is not None:
                        oi, oi_from = n, f"{where}.{k}"
                        return
                hunt(v, f"{where}.{k}")
    for ev, v in picked.items():
        hunt(v, ev)

    rate = _num_any(mark, "r", "fundingRate") or _num_any(info, "fundingRate")
    upcoming = _num_any(info, "upcomingFundingRate") or _num_any(mark, "lr")
    nxt = mark.get("T") if isinstance(mark, dict) else None
    return {
        "pair": p.upper(),
        "funding_rate": rate,
        "funding_rate_pct": round(rate * 100, 4) if rate is not None else None,
        "upcoming_funding_rate_pct": round(upcoming * 100, 4) if upcoming is not None else None,
        "next_funding": _ist(nxt) if nxt else None,
        "open_interest": oi,
        "open_interest_field": oi_from,
        "open_interest_note": None if oi is not None else "Shark's public live stream did not include open interest in any message it sent.",
        "mark_price": _num_any(mark, "p", "markPrice"),
        "events_seen": sorted(got.keys()),
        "raw": {k: picked[k] for k in picked if k in ("markPriceUpdate", "marketInfo", "24hrTicker")},
        "note": "Funding is paid every 8 hours: positive means longs pay shorts.",
    }

@mcp.tool(annotations=READ_ONLY)
def get_trade_stream(pair: str, seconds: int = 20) -> dict:
    """Every trade for a futures pair (e.g. BTCUSDT) during a short live window, from
    Shark Exchange's public live stream, plus order-book snapshots taken during the same
    window. Unlike get_recent_trades (last 50 only), this catches all trades while it
    listens. Listens for `seconds` (5-40). Each trade: time (IST), ts (ms), price, qty,
    side (BUY = buyer was the aggressor, SELL = seller was), id. Book snapshots: ts and
    the 20 best bids and asks as [price, qty]."""
    import socketio  # python-socketio client; only loaded for this tool

    p = _pair_path(pair)
    seconds = max(5, min(int(seconds or 20), 40))
    trades: dict[str, dict] = {}
    books: list[dict] = []
    seen: dict[str, Any] = {}
    sio = socketio.Client(reconnection=False, logger=False, engineio_logger=False)

    def add_trade(m: dict) -> None:
        price = _num_any(m, "p", "price")
        qty = _num_any(m, "q", "qty", "quantity")
        if price is None or qty is None:
            return
        ts = m.get("T") or m.get("E") or m.get("t")
        mk = m.get("m")
        if isinstance(mk, bool):
            side = "SELL" if mk else "BUY"
        else:
            sd = str(m.get("S", m.get("side", ""))).upper()
            side = "BUY" if sd.startswith("B") else "SELL" if sd.startswith("S") else None
        tid = str(m.get("a", m.get("id", f"{ts}-{price}-{qty}")))
        trades[tid] = {"ts": int(ts) if ts else None, "time": _ist(ts) if ts else None,
                       "price": price, "qty": qty, "side": side, "id": tid}

    def add_book(m: dict) -> None:
        b, a = m.get("b", m.get("bids")), m.get("a", m.get("asks"))
        if not isinstance(b, list) or not isinstance(a, list):
            return
        conv = lambda rows: [[_num(r[0]), _num(r[1])] for r in rows[:20] if isinstance(r, (list, tuple)) and len(r) >= 2]
        books.append({"ts": m.get("E") or m.get("T") or int(time.time() * 1000), "bids": conv(b), "asks": conv(a)})

    @sio.on("*")
    def _any(event, *args):  # noqa: ANN001
        data = args[0] if len(args) == 1 else list(args)
        seen.setdefault(event, data)
        items = data if isinstance(data, list) else [data]
        for m in items:
            if not isinstance(m, dict):
                continue
            ev = str(m.get("e", event)).lower()
            if "trade" in ev:
                add_trade(m)
            elif "depth" in ev or ("b" in m and "a" in m and isinstance(m.get("b"), list)):
                add_book(m)

    try:
        sio.connect(SOCKET_URL, transports=["websocket"], wait_timeout=10)
        sio.emit("subscribe", {"params": [f"{p}@aggTrade", f"{p}@depth_0.1", f"{p}@depth_20"]})
        end = time.time() + seconds
        while time.time() < end:
            sio.sleep(0.25)
    except Exception as e:  # noqa: BLE001
        raise SharkError(f"Couldn't read Shark's live stream: {e}") from e
    finally:
        try:
            sio.disconnect()
        except Exception:  # noqa: BLE001
            pass

    rows = sorted(trades.values(), key=lambda r: (r["ts"] or 0))
    step = max(1, len(books) // 12)
    return {
        "pair": p.upper(),
        "seconds": seconds,
        "trade_count": len(rows),
        "trades": rows,
        "book_snapshots": books[::step][-12:],
        "events_seen": sorted(seen.keys()),
        "sample": {k: (v[:2] if isinstance(v, list) else v) for k, v in list(seen.items())[:4]},
        "note": "side BUY means the buyer crossed the spread (aggressive buy).",
    }

# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #

def _security() -> TransportSecuritySettings:
    host = os.environ.get("PUBLIC_HOST")
    if host:
        return TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[host, f"{host}:*", "localhost:*", "127.0.0.1:*"],
            allowed_origins=["https://claude.ai", f"https://{host}"],
        )
    # Public, read-only data: Host checks only matter for servers on a private network.
    return TransportSecuritySettings(enable_dns_rebinding_protection=False)


if __name__ == "__main__":
    secret = os.environ.get("CONNECTOR_SECRET", "").strip("/")
    path = f"/mcp/{secret}" if secret else "/mcp"
    port = int(os.environ.get("PORT", "8000"))
    try:                       # voice alerts are optional: a fault there must never stop the connector
        import alerts
        alerts.start(mcp, get_candles)
    except Exception as e:  # noqa: BLE001
        print(f"[voice] could not start: {type(e).__name__}")
    print(f"Shark Exchange connector listening on 0.0.0.0:{port}{path}")
    mcp.run(
        "streamable-http",
        host="0.0.0.0",
        port=port,
        streamable_http_path=path,
        stateless_http=True,
        transport_security=_security(),
    )
