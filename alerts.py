"""BTC Voice alerts: the funnel (3 trend votes, then a strong 15-minute candle), watched all day.

A background thread reads public Shark candles and writes short spoken messages into a small private feed.
The BTC Voice phone app reads that feed and says them aloud. No orders, no account, no Shark API key.

Security:
  * Off until ALERT_KEY (32+ characters, made by the app) is set in Railway -> Variables.
  * The key itself never travels. Every request is signed with it (HMAC-SHA256) together with the time and a
    one-time number, so a copied request stops working at once.
  * Every answer is signed too, so nobody else can make the phone say "Enter".

Railway variables: ALERT_KEY, and optionally ALERT_RISK (loss at the stop, 2.21) and ALERT_MARGIN (5), both USDT.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Callable

import funnel_live as F

IST = timezone(timedelta(hours=5, minutes=30))
Q = 900            # one 15-minute candle, in seconds
WARN_FROM, WARN_TO = 245, 40   # warn between about 4 minutes and 40 seconds before the close


class Feed:
    """The last messages, newest last. One message = id, time, kind, side, text."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self.items: deque = deque(maxlen=40)
        self.clock, self.last_id, self.ok_at, self.price = clock, 0, 0, 0.0

    def add(self, kind: str, side: str, text: str) -> None:
        now = self.clock()
        self.last_id = max(int(now * 1000), self.last_id + 1)   # keeps growing across restarts
        self.items.append((self.last_id, int(now), kind, side, text))

    def alive(self, price: float) -> None:
        self.ok_at, self.price = int(self.clock()), price

    def body(self, after: int) -> str:
        """First line: server time, last good look at Shark, price. Then one line per message."""
        rows = [x for x in list(self.items) if x[0] > after]
        return "\n".join([f"S\t{int(self.clock())}\t{self.ok_at}\t{self.price:.1f}"] + ["\t".join(map(str, x)) for x in rows])


class Watcher:
    """step() looks once and returns how many seconds to wait. Everything it needs is passed in, so it can be replayed."""

    def __init__(self, candles: Callable[[str, int], list], feed: Feed, clock: Callable[[], float] = time.time):
        self.candles, self.feed, self.clock = candles, feed, clock
        self.c15: dict = {}
        self.h1: list = []
        self.h4: list = []
        self.slow_at = 0
        self.head = self.done = 0        # candle warned about, last candle handled
        self.view: tuple | None = None   # (bucket, reading of the closed candles)
        self.risk, self.margin = float(os.environ.get("ALERT_RISK", "2.21")), float(os.environ.get("ALERT_MARGIN", "5"))

    @staticmethod
    def ts(x) -> int:
        return int(datetime.strptime(x["open_time"][:16], "%Y-%m-%d %H:%M").replace(tzinfo=IST).timestamp())

    def pull(self, n):
        for x in self.candles("15m", n):
            t = self.ts(x); old = self.c15.get(t)
            if not old or x["volume"] >= old["volume"]:
                self.c15[t] = x
        self.feed.alive(self.c15[max(self.c15)]["close"])
        for t in sorted(self.c15)[:-1000]:
            del self.c15[t]

    def slow(self, bucket):
        """1h and 4h candles, once per closed hour"""
        hour = bucket // 3600
        if self.slow_at != hour:
            self.h1, self.h4 = self.candles("1h", 1000), self.candles("4h", 600)
            self.slow_at = hour

    def closed(self, rows, step, now):
        return [x for x in rows if self.ts(x) + step <= now]

    def step(self) -> float:
        now = self.clock(); b = int(now // Q * Q); left = b + Q - now
        # 1) the candle that just closed
        if self.done != b:
            self.pull(1000 if len(self.c15) < 900 else 4)
            if b not in self.c15 and now - b < 90:      # the new candle is not there yet, so the old one may be unfinished
                return 4
            self.slow(b)
            self.done = b
            self.finish(b)
        # 2) warn early while the next one is forming
        if left > WARN_FROM:
            wait = left - WARN_FROM
        elif left > WARN_TO:
            if self.head != b:
                self.pull(2); self.warn(b, left)
            wait = 15 if self.head != b else left + 3
        else:
            wait = left + 3
        return max(1, wait)

    def finish(self, b):
        c15 = [self.c15[t] for t in sorted(self.c15) if t + Q <= b]
        warned, self.head = self.head == b - Q, 0
        if not c15 or self.ts(c15[-1]) != b - Q or len(c15) < 150:
            if warned:
                self.feed.add("CANCEL", "", "Cancelled. The last candle did not load. Do not enter.")
            return
        r = F.read(c15, self.closed(self.h1, 3600, b), self.closed(self.h4, 14400, b), self.risk, self.margin)
        self.view = (b, r)
        price = f"BTC price {r['price']:.0f}."
        if r["status"] == "ENTER" and self.clock() - b < 300:
            p, side = r["plan"], "long" if r["side"] > 0 else "short"
            if p["ok"]:
                self.feed.add("ENTER", side, f"Enter {side} now. {price} Stop loss {p['stop']:.0f}. Size {p['size']} bitcoin, leverage {p['leverage']}. "
                              f"Liquidation about {p['liquidation']:.0f}. Set the stop loss first, and check liquidation on Shark.")
            elif warned:
                self.feed.add("CANCEL", side, f"Cancelled. The stop is too wide for your risk. Do not enter. {price}")
        elif warned:
            self.feed.add("CANCEL", "", f"Cancelled. The candle closed weak. Do not enter. {price}")

    def warn(self, b, left):
        c = [self.c15[t] for t in sorted(self.c15) if t < b]; f = self.c15.get(b)
        if not f or not self.view or self.view[0] != b:
            return
        way = self.view[1]["side"]; t = F.trigger(c + [f])
        if way and t["ok"] and t["side"] == way:
            self.head = b; side = "long" if way > 0 else "short"; m = max(1, round(left / 60))
            p = F.plan(f["close"], way, t["dist"], self.risk, self.margin)
            self.feed.add("READY", side, f"Get ready, {side}. BTC price {f['close']:.0f}. The entry may come in {m} minute{'s' if m > 1 else ''}. Do not enter yet."
                          + ("" if p["ok"] else " The stop may be too wide for your risk."))


class Guard:
    """Checks that a request was signed with the key, just now, and only once."""

    def __init__(self, key: str, clock: Callable[[], float] = time.time):
        self.key, self.clock, self.seen = key.encode(), clock, {}

    def sign(self, *parts: str) -> str:
        return hmac.new(self.key, "\n".join(parts).encode(), hashlib.sha256).hexdigest()

    def ok(self, when: str, nonce: str, after: str, sig: str) -> bool:
        now = self.clock()
        if not (re.fullmatch(r"\d{10}", when) and re.fullmatch(r"[0-9a-f]{32}", nonce) and re.fullmatch(r"\d{1,16}", after)):
            return False
        if not hmac.compare_digest(self.sign("ask", when, nonce, after).encode(), sig.encode("utf-8", "replace")):
            return False
        if abs(now - int(when)) > 120 or nonce in self.seen:
            return False
        self.seen = {n: t for n, t in self.seen.items() if now - t < 300}
        self.seen[nonce] = now
        return True


HOLD, MAX_WAITING = 40, 4      # a request waits up to 40 seconds for news; at most 4 phones wait at once


def add_route(mcp, feed: Feed, guard: Guard) -> None:
    from starlette.requests import Request
    from starlette.responses import Response
    waiting = [0]

    @mcp.custom_route("/voice", methods=["GET"], include_in_schema=False)
    async def voice(request: Request) -> Response:
        h = request.headers
        nonce, after = h.get("x-nonce", ""), h.get("x-after", "")
        if not guard.ok(h.get("x-time", ""), nonce, after, h.get("x-sign", "")):
            return Response("no", status_code=401, headers={"Cache-Control": "no-store"})
        hold = h.get("x-hold", "") == "1" and waiting[0] < MAX_WAITING
        if hold:
            waiting[0] += 1
            try:
                end = time.monotonic() + HOLD
                while time.monotonic() < end and feed.last_id <= int(after):
                    await asyncio.sleep(0.5)
            finally:
                waiting[0] -= 1
        body = feed.body(int(after))
        return Response(body, media_type="text/plain; charset=utf-8",
                        headers={"X-Sign": guard.sign("say", nonce, body), "Cache-Control": "no-store"})


def start(mcp, get_candles: Callable) -> bool:
    key = os.environ.get("ALERT_KEY", "").strip()
    if len(key) < 32:
        print("[voice] off: ALERT_KEY is " + ("too short, use the key the app made" if key else "not set")); return False
    feed = Feed(); w = Watcher(lambda tf, n: get_candles("BTCUSDT", tf, n)["candles"], feed)
    add_route(mcp, feed, Guard(key))

    def loop():
        while True:
            try:
                wait = w.step()
            except Exception as e:  # noqa: BLE001 - Shark can be slow or busy: try again
                print(f"[voice] {type(e).__name__}: {str(e)[:120]}"); wait = 20
            time.sleep(wait)

    threading.Thread(target=loop, daemon=True, name="btc-voice").start()
    print("[voice] on"); return True
