#!/usr/bin/env python3
"""BTC funnel: three trend readers vote, 2 of 3 must agree, then a strong 15-minute candle triggers the entry.

  python3 funnel_live.py --c15 <15m file> --c1h <1h file> --c4h <4h file> [--risk 2.21] [--margin 5] [--now "YYYY-MM-DD HH:MM"] [--json]

Files are the Shark Exchange connector's get_candles answers: 15m limit 1000, 1h limit 1000, 4h limit 600.
Only closed candles count. --now (IST) replays a past moment. Places no orders.
"""
import argparse, datetime as dt, json, math, statistics as st

FEE, MIN_ORDER = 0.0012, 115.0
STEP = {"15m": 15, "1h": 60, "4h": 240}
T = lambda s: dt.datetime.strptime(s[:16], "%Y-%m-%d %H:%M")


def load(path, tf, now):
    c = json.load(open(path)); c = c["candles"] if isinstance(c, dict) else c
    return [x for x in c if T(x["open_time"]) + dt.timedelta(minutes=STEP[tf]) <= now]


def ema(v, n):
    k, e, out = 2 / (n + 1), None, []
    for x in v:
        e = x if e is None else e + k * (x - e); out.append(e)
    return out


def atr(c, n=14):
    tr = [c[0]["high"] - c[0]["low"]] + [max(b["high"] - b["low"], abs(b["high"] - a["close"]), abs(b["low"] - a["close"])) for a, b in zip(c, c[1:])]
    return ema(tr, n)


def slope(closes, n):
    """% change implied by a straight line through the last n closes"""
    y = closes[-n:]
    if len(y) < n: return None
    m, den = (n - 1) / 2, n * (n * n - 1) / 12
    return sum((i - m) * v for i, v in enumerate(y)) / den / y[-1] * n * 100


side = lambda v, th=1.0: 0 if v is None else 1 if v > th else -1 if v < -th else 0


def halfhour(c15):
    """closed 30-minute closes, aligned to the clock"""
    g = {}
    for x in c15:
        t = T(x["open_time"]); g.setdefault(t.replace(minute=t.minute // 30 * 30), []).append((t.minute % 30, x["close"]))
    return [v[-1][1] for k, v in sorted(g.items()) if v[-1][0] == 15]


def trend4h(c):
    cl = [x["close"] for x in c]; a, b = ema(cl, 20)[-1], ema(cl, 50)[-1]
    return 1 if cl[-1] > a > b else -1 if cl[-1] < a < b else 0


def shock1h(c, k=3):
    """a 1h candle 2x the normal size on 3x volume sets the side for 12 hours, unless price breaks the last swing the other way"""
    a, v, d, left, out, state, sh, sl = atr(c), [x["volume"] for x in c], 0, 0, 0, 0, None, None
    for j, x in enumerate(c):
        p = j - k
        if p >= k:
            w = c[p - k:p + k + 1]
            if c[p]["high"] == max(q["high"] for q in w): sh = c[p]["high"]
            if c[p]["low"] == min(q["low"] for q in w): sl = c[p]["low"]
        if sh and x["close"] > sh: state = 1
        elif sl and x["close"] < sl: state = -1
        out = 0
        if j >= 48:
            if x["high"] - x["low"] >= 2 * a[j - 1] and v[j] >= 3 * st.median(v[j - 48:j]): d, left = (1 if x["close"] > x["open"] else -1), 12
            if left > 0: out = 0 if state == -d else d; left -= 1
    return out


def trigger(c):
    """strong candle: 1.5x normal size, 60% body, 2x volume. Returns side, stop distance, and what is missing"""
    A = atr(c); b, rng = c[-1], c[-1]["high"] - c[-1]["low"]; med = st.median(x["volume"] for x in c[-49:-1])
    size, body, vol = rng / A[-2], (abs(b["close"] - b["open"]) / rng if rng else 0), (b["volume"] / med if med else 0)
    s = 1 if b["close"] > b["open"] else -1; ok = size >= 1.5 and body >= 0.6 and vol >= 2
    stop = b["low"] - 0.25 * A[-1] if s > 0 else b["high"] + 0.25 * A[-1]
    w = c[-24:]; noise = sum(max(p["high"], q["high"]) - min(p["low"], q["low"]) for p, q in zip(w[::2], w[1::2])) / 12
    return dict(side=s, ok=ok, dist=max(abs(b["close"] - stop), 0.5 * noise), size_x=round(size, 2), body=round(body, 2), vol_x=round(vol, 2))


def mm(L): return 5 if L <= 5 else 15 if L <= 25 else 20 if L <= 75 else 25 if L <= 100 else 30


def plan(e, s, dist, risk, margin):
    size = int(risk / (dist + FEE * e) * 1000) / 1000; L = min(150, max(1, math.ceil(size * e / margin))); liq = lambda x: e / x * (1 - mm(x) / 100)
    if size * e < MIN_ORDER: return dict(ok=False, why=f"the stop is ${dist:,.0f} away, so ${risk} risk buys only {size:.3f} BTC, less than Shark's ${MIN_ORDER:.0f} minimum order")
    while L > 1 and liq(L) < 1.2 * dist: L -= 1
    if size * e / L > margin: size = int(margin * L / e * 1000) / 1000
    if size * e < MIN_ORDER: return dict(ok=False, why="after keeping liquidation 20% beyond the stop, the order is under Shark's minimum")
    return dict(ok=True, entry=round(e, 1), stop=round(e - s * dist, 1), size=size, leverage=L, liquidation=round(e - s * liq(L), 1),
                loss_at_stop=round(size * (dist + FEE * e), 2), breakeven_at=round(e + s * dist, 1), trail_from=round(e + s * 2 * dist, 1), target_5r=round(e + s * 5 * dist, 1))


def read(c15, c1h, c4h, risk=2.21, margin=5.0):
    cl = [x["close"] for x in c15]; a, b, c = slope(halfhour(c15), 30), slope(cl, 40), slope(cl, 100); t4, sh = trend4h(c4h), shock1h(c1h)
    s30, s40, s100 = side(a), side(b), side(c); old = sh or (t4 if t4 == s100 else 0); v = s30 + s40 + old; way = 1 if v >= 2 else -1 if v <= -2 else 0
    tr = trigger(c15); go = bool(way and tr["ok"] and tr["side"] == way)
    r = dict(time=c15[-1]["open_time"][:16], price=cl[-1], votes={"30m x 30": s30, "15m x 40": s40, "15m x 100 + 4h, or shock": old},
             slopes={"30m x 30": a and round(a, 2), "15m x 40": b and round(b, 2), "15m x 100": c and round(c, 2)}, trend_4h=t4, shock=sh, side=way, trigger=tr, status="ENTER" if go else "READY" if way else "WAIT")
    if go: r["plan"] = plan(cl[-1], way, tr["dist"], risk, margin)
    return r


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k in ("c15", "c1h", "c4h"): ap.add_argument("--" + k, required=True)
    ap.add_argument("--risk", type=float, default=2.21); ap.add_argument("--margin", type=float, default=5.0); ap.add_argument("--now"); ap.add_argument("--json", action="store_true")
    o = ap.parse_args(); now = T(o.now) if o.now else dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).replace(tzinfo=None)
    r = read(load(o.c15, "15m", now), load(o.c1h, "1h", now), load(o.c4h, "4h", now), o.risk, o.margin)
    if o.json: print(json.dumps(r, indent=1)); raise SystemExit
    W = {1: "UP", -1: "DOWN", 0: "NO SIDE"}
    print(f"{r['status']}" + (f" {'LONG' if r['side'] > 0 else 'SHORT'}" if r["side"] else "") + f"   last closed 15m candle {r['time']} IST, price {r['price']:,.1f}")
    for k, v in r["votes"].items(): print(f"  vote  {k:<26}{W[v]}" + (f"  ({r['slopes'][k]:+.2f}%)" if k in r["slopes"] and r["slopes"][k] is not None else f"  (100 candles {r['slopes']['15m x 100']}%, 4h {W[r['trend_4h']]}, shock {W[r['shock']]})"))
    t = r["trigger"]; print(f"  trigger candle: {'YES' if t['ok'] else 'no'}  size {t['size_x']}x (needs 1.5), body {t['body']:.0%} (60%), volume {t['vol_x']}x (2)")
    if "plan" in r:
        p = r["plan"]
        print("  no order: " + p["why"] if not p["ok"] else f"  entry {p['entry']:,.1f} | stop {p['stop']:,.1f} | size {p['size']} BTC at {p['leverage']}x | liquidation about {p['liquidation']:,.1f} | loss at stop ${p['loss_at_stop']}\n  stop to entry once a candle closes past {p['breakeven_at']:,.1f}; trail behind the 15m 20-average after {p['trail_from']:,.1f}; " + (f"close half at {p['target_5r']:,.1f}" if p['size'] / 2 * p['entry'] >= MIN_ORDER else "too small to split, so let the whole trade trail"))
    print("Not financial advice. Recheck price and liquidation on Shark.")
