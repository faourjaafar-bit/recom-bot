"""Level map + MEASURED odds for gold / oil (user, 2026-11-29: "save similar tactics in reading charts and candles,
elaborate the abilities and foresight probabilities", after Carl92's 3614 / 3690 / 3757 gold-open reel).

What a chart reader does by eye, done on numbers and graded on ~10 months of real hourly bars (TradingView spot):
  levels   swing highs/lows of the last 5 days (3 bars each side) + the last 10 daily highs/lows, merged when closer
           than 0.15 daily ATR; strength = how many hourly candles touched it in the last 5 days (Raja Banks: count
           the rejections)
  touch    a candle reaches the level (within 0.05 daily ATR) coming from one side
  HOLD     price then moves 0.5 daily ATR back away before any candle CLOSES 0.25 daily ATR beyond the level
  BREAK    a candle closes 0.25 daily ATR beyond first (a close, not a wick: Raja Banks / Day Trading Addict)
  race     from price, which level is hit first in 24 h, by where price sits between them
  follow   after a BREAK close, is the next level reached before price closes back on the old side?
Each touch is also tagged with its candle (rejection wick / strong close into it / plain), how price arrives (hourly
close vs EMA50: a trend PUSH into the level, or a PULLBACK against the trend) and how many times the level was touched before, so the odds can be read
for the exact picture on the chart. Every number is a base rate from the past, NOT a promise; small buckets
(n < 30) are flagged. Owner-only reading tool: it never posts to java_recomm and never opens a call (hunter_only).

  .venv/bin/python level_odds.py            # gold: map now + odds
  .venv/bin/python level_odds.py oil
"""
import sys
import time
from collections import defaultdict

import tvbars

TV = {"gold": ("OANDA:XAUUSD", 2), "oil": ("FX:USOIL", 2)}
LOOK, K, HORIZON = 120, 3, 24  # 5 days of hourly bars, pivot width, 24 h to resolve
MERGE, NEAR, HOLD, BRK, SPACE = 0.15, 0.05, 0.5, 0.25, 0.3  # in daily ATR


def ema(xs, n):
    k, e, out = 2 / (n + 1), xs[0], []
    for x in xs:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def daily_atr(b):
    """Daily ATR(14) known at each hourly bar (from completed UTC days)."""
    days, cur = [], None
    for x in b:
        d = x["ts"] // 86400
        if d != cur:
            days.append([d, x["h"], x["l"], x["c"]])
            cur = d
        else:
            days[-1][1], days[-1][2], days[-1][3] = max(days[-1][1], x["h"]), min(days[-1][2], x["l"]), x["c"]
    rng, out, idx = {}, [], 0
    trs = []
    for j, (d, h, l, c) in enumerate(days):
        pc = days[j - 1][3] if j else c
        trs.append(max(h, pc) - min(l, pc))
        rng[d] = sum(trs[-15:-1]) / max(1, len(trs[-15:-1])) if j else h - l  # completed days only
    for x in b:
        out.append(rng[x["ts"] // 86400])
    return out, days


def level_map(b, i, datr, days):
    """[(price, strength)] known at the close of bar i."""
    w = b[max(0, i - LOOK):i + 1]
    raw = []
    for j in range(K, len(w) - K):
        if w[j]["h"] == max(x["h"] for x in w[j - K:j + K + 1]):
            raw.append(w[j]["h"])
        if w[j]["l"] == min(x["l"] for x in w[j - K:j + K + 1]):
            raw.append(w[j]["l"])
    today = b[i]["ts"] // 86400
    raw += [p for d, h, l, c in days if today - 11 <= d < today for p in (h, l)]
    raw.sort()
    lv = []
    for p in raw:
        if lv and p - lv[-1][0] < MERGE * datr:  # zone width capped at 0.15 ATR (thin zones: Raja Banks)
            lv[-1].append(p)
        else:
            lv.append([p])
    out = []
    for g in lv:
        p = sum(g) / len(g)
        touches = sum(1 for x in w if x["l"] - NEAR * datr <= p <= x["h"] + NEAR * datr)
        out.append((round(p, 2), touches))
    keep = []  # key levels only: the most-touched first, none closer than SPACE daily ATR to a stronger one
    for p, t in sorted(out, key=lambda q: -q[1]):
        if all(abs(p - q) >= SPACE * datr for q, _ in keep):
            keep.append((p, t))
    return sorted(keep)


def candle(x, side):
    """Candle at the touch, from the side price came from (+1 = from below, i.e. testing resistance)."""
    rng = max(x["h"] - x["l"], 1e-9)
    body = abs(x["c"] - x["o"])
    if side > 0 and x["h"] - max(x["o"], x["c"]) >= 0.5 * rng and x["c"] <= x["l"] + rng / 3:
        return "rejection wick"
    if side < 0 and min(x["o"], x["c"]) - x["l"] >= 0.5 * rng and x["c"] >= x["h"] - rng / 3:
        return "rejection wick"
    if body >= 0.6 * rng and (x["c"] - x["o"]) * side > 0:
        return "strong close into it"
    return "plain"


def history(b):
    datr, days = daily_atr(b)
    e50 = ema([x["c"] for x in b], 50)
    touches, races, follows = [], [], []
    seen = {}
    for i in range(LOOK + 24, len(b) - HORIZON - 1, 1):
        lv = level_map(b, i - 1, datr[i], days)
        x, a = b[i], datr[i]
        px = b[i - 1]["c"]
        # touches: a level the previous close was clearly on one side of, reached by this bar
        for p, s in lv:
            side = 1 if px < p - NEAR * a else -1 if px > p + NEAR * a else 0
            if not side or not (x["l"] - NEAR * a <= p <= x["h"] + NEAR * a):
                continue
            key = (round(p / (MERGE * a)), side)
            if i - seen.get(key, -99) < 6:  # same test continuing
                continue
            seen[key] = i
            res = None
            for z in b[i:i + HORIZON]:
                if (z["c"] - p) * side >= BRK * a:
                    res = "break"
                    break
                if (p - (z["l"] if side > 0 else z["h"])) * side >= HOLD * a:
                    res = "hold"
                    break
            if not res:
                continue
            # "push" = price arrives in the hourly trend's direction (uptrend into resistance), "pullback" = against it
            trend = "push" if (e50[i] - px) * side < 0 else "pullback"
            touches.append({"res": res, "candle": candle(x, side), "trend": trend,
                            "str": "1-2" if s <= 2 else "3-5" if s <= 5 else "6+", "side": side})
            if res == "break":
                nxt = [q for q, _ in lv if (q - p) * side > MERGE * a]
                if nxt:
                    q = min(nxt, key=lambda q: abs(q - p))
                    j0 = next(k for k in range(i, i + HORIZON) if (b[k]["c"] - p) * side >= BRK * a)
                    out = None
                    for z in b[j0 + 1:j0 + 1 + HORIZON]:
                        if (z["h"] - q if side > 0 else q - z["l"]) >= 0:
                            out = "reached next"
                            break
                        if (z["c"] - p) * side < 0:
                            out = "failed back"
                            break
                    if out:  # reward = break close to the next level, risk = break close back to the level
                        follows.append((out, abs(q - b[j0]["c"]) / max(abs(b[j0]["c"] - p), 1e-9)))
        if i % 3 == 0:  # race: nearest level above vs below
            up = [p for p, _ in lv if p > px + NEAR * a]
            dn = [p for p, _ in lv if p < px - NEAR * a]
            if up and dn:
                u, d = min(up), max(dn)
                pos = (px - d) / (u - d)
                first = None
                for z in b[i:i + HORIZON]:
                    hu, hd = z["h"] >= u, z["l"] <= d
                    if hu and hd:
                        break
                    if hu or hd:
                        first = "up" if hu else "down"
                        break
                races.append({"pos": pos, "first": first, "trend": 1 if px > e50[i] else -1})
    return touches, races, follows


def pct(rows, f, val):
    n = len(rows)
    k = sum(1 for r in rows if f(r) == val)
    return (100 * k / n if n else 0), n


def odds_table(touches):
    out = {}
    for name, f in (("all", lambda r: "all"), ("candle", lambda r: r["candle"]), ("trend", lambda r: r["trend"]),
                    ("strength", lambda r: r["str"])):
        g = defaultdict(list)
        for r in touches:
            g[f(r)].append(r)
        out[name] = {k: pct(v, lambda r: r["res"], "hold") for k, v in g.items()}
    return out


def main():
    sym = sys.argv[1] if len(sys.argv) > 1 else "gold"
    tv, dp = TV[sym]
    b = tvbars.bars(tv, "60", n=5000, timeout=60)
    if time.time() - b[-1]["ts"] < 3600:  # drop the bar still forming (keep Friday's last bar over the weekend)
        b = b[:-1]
    touches, races, follows = history(b)
    T = odds_table(touches)
    flag = lambda n: " (small sample)" if n < 30 else ""
    span = f"{time.strftime('%Y-%m-%d', time.gmtime(b[0]['ts']))}..{time.strftime('%Y-%m-%d', time.gmtime(b[-1]['ts']))}"
    print(f"== {sym.upper()} level odds, measured on {len(b)} hourly bars {span} ({len(touches)} level tests)")
    print("HOLD % at a level (price turns back 0.5 day-ATR before a close 0.25 day-ATR through it):")
    for name, rows in T.items():
        print("  " + name + ": " + " | ".join(f"{k} {v:.0f}% (n={n}){flag(n)}" for k, (v, n) in sorted(rows.items())))
    combo = defaultdict(list)
    for r in touches:
        combo[(r["candle"], r["trend"])].append(r)
    print("  candle x trend: " + " | ".join(f"{c}/{t} {pct(v, lambda r: r['res'], 'hold')[0]:.0f}% (n={len(v)})"
                                            for (c, t), v in sorted(combo.items())))
    fr, fn = pct([{"x": f} for f, _ in follows], lambda r: r["x"], "reached next")
    rr = sorted(x for _, x in follows)
    print(f"After a BREAK close: next level reached before a close back on the old side {fr:.0f}% (n={fn}); "
          f"but the room left is small: median distance to the next level = {rr[len(rr) // 2]:.2f}x the distance "
          f"back to the broken level")
    print("Race to the nearest level above vs below within 24 h (by where price sits between them):")
    for lo, hi in ((0, .25), (.25, .5), (.5, .75), (.75, 1.01)):
        rs = [r for r in races if lo <= r["pos"] < hi and r["first"]]
        up = 100 * sum(r["first"] == "up" for r in rs) / len(rs) if rs else 0
        print(f"  price {int(lo * 100)}-{int(min(hi, 1) * 100)}% of the way up: up first {up:.0f}% (n={len(rs)})")
    # the map now
    datr, days = daily_atr(b)
    i = len(b) - 1
    lv = level_map(b, i, datr[i], days)
    px, a = b[i]["c"], datr[i]
    e50 = ema([x["c"] for x in b], 50)[i]
    print(f"\nNOW {px:.{dp}f} (last closed hour {time.strftime('%a %m-%d %H:%M UTC', time.gmtime(b[i]['ts']))}), "
          f"daily ATR {a:.{dp}f}, hourly trend {'UP' if px > e50 else 'DOWN'} (EMA50 {e50:.{dp}f})")
    near = sorted(lv, key=lambda t: abs(t[0] - px))[:8]
    for p, s in sorted(near, reverse=True):
        side = 1 if p > px else -1
        trend = "push" if (e50 - px) * side < 0 else "pullback"
        st = "1-2" if s <= 2 else "3-5" if s <= 5 else "6+"
        h1 = T["strength"].get(st, (0, 0))
        h2 = T["trend"].get(trend, (0, 0))
        print(f"  {'R' if side > 0 else 'S'} {p:>9.{dp}f}  {abs(p - px) / a:4.2f} ATR away, {s} touches  "
              f"-> holds {h1[0]:.0f}% at this strength, {h2[0]:.0f}% as a trend {trend}")
    up = [p for p, _ in lv if p > px + NEAR * a]
    dn = [p for p, _ in lv if p < px - NEAR * a]
    if up and dn:
        u, d = min(up), max(dn)
        pos = (px - d) / (u - d)
        rs = [r for r in races if abs(r["pos"] - pos) < 0.125 and r["first"]]
        if rs:
            upf = 100 * sum(r["first"] == "up" for r in rs) / len(rs)
            print(f"  RACE {d:.{dp}f} vs {u:.{dp}f}: price {100 * pos:.0f}% of the way up -> {u:.{dp}f} first "
                  f"{upf:.0f}%, {d:.{dp}f} first {100 - upf:.0f}% (n={len(rs)}, 24 h)")


if __name__ == "__main__":
    main()
