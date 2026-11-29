"""READER: trade setups found by the chart reading (level_odds + candles), judged by a 7-check verdict
(user, 2026-11-29: "these readings need to help you find trading recoms separately ... an agent to give a verdict,
5/7 is least accepted"; then "Yes, build and test").

Setups, on each CLOSED candle (30-min live; the backtest also runs 1-hour candles over 10 months):
  BREAK  a candle closes through a key level  -> trade that way, stop back inside the level (0.15 day-ATR past it),
         target the next key level
  HOLD   a candle touches a key level and closes back on its side -> trade away from the level, stop past the
         candle's extreme (and at least 0.15 day-ATR past the level), target the next key level on our side
Verdict, 1 point each (7 checks):
  1 trend     the hourly close vs EMA50 agrees with the trade
  2 level     a real level: touched 3+ times in 5 days
  3 candle    the candle confirms: BREAK = strong close (body >= 60%, range >= 0.8 x 30-min ATR); HOLD = rejection wick
  4 odds      the measured odds for this picture (level_odds history, set kind x candle x arrival) are >= 60%
  5 room      the target is >= 1.5 x the risk away
  6 news      outside the US data / Fed windows (breed.NEWS_WINDOWS: 12:25-14:00 and 17:55-19:30 UTC weekdays)
  7 session   London or New York hours (07-20 UTC), when gold and oil have volume
Out at stop, target, or 24 h.

BACKTEST 2026-11-29 (TradingView spot, costs gold $0.30 / oil $0.03; check 4's odds measured on the first half only):
  gold 30-min (Jul-Nov): >= 5/7 +0.10R/trade PF 1.17, halves +8.8/+12.2R (215 trades); >= 6/7 +0.18R PF 1.30 (78)
  gold 1-hour (Jan-Nov): >= 5/7 0.00R (251); >= 6/7 +0.02R (46)                         -> fails on 10 months
  oil 30-min:            >= 5/7 -0.02R (184); >= 6/7 +0.49R PF 1.99 (34, small)
  oil 1-hour:            >= 5/7 -0.04R;        >= 6/7 +0.09R, first half -13R           -> fails
  Single checks add ~nothing on their own; the measured-odds check is the one that lifts results (+0.20R on gold 30m).
Verdict: promising on 30-min candles, not proven -> owner-only PAPER test 2026-11-30..12-25 with NEED below (gold 5/7,
oil 6/7). Never posted to java_recomm until the paper weeks also pass the rebreed GATE and the user says yes.

  python3 reader.py backtest     # all thresholds, gold + oil, 30-min (~5 months) and 1-hour (~10 months) candles
  python3 reader.py run          # paper test: new setups + exits, owner chat only (cloud_run, every 5 min)
  python3 reader.py test         # print what run would do, send nothing
"""
import json
import os
import sys
import time
from collections import defaultdict

import level_odds as lo
import tvbars

TV = {"gold": "OANDA:XAUUSD", "oil": "FX:USOIL"}
COST = {"gold": 0.30, "oil": 0.03}
NEWS = ((12 * 60 + 25, 14 * 60), (17 * 60 + 55, 19 * 60 + 30))
NEED = {"gold": 5, "oil": 6}  # chosen by the backtest above
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "cache", "reader_paper.json")
END = 1798149600  # 2026-12-25 12:00 UTC: end of the paper test


def in_news(ts):
    t = time.gmtime(ts)
    m = t.tm_hour * 60 + t.tm_min
    return t.tm_wday < 5 and any(a <= m <= b for a, b in NEWS)


def context(hb):
    """Per closed hourly bar: (levels, day ATR, EMA50), as known at its close."""
    datr, days = lo.daily_atr(hb)
    e50 = lo.ema([x["c"] for x in hb], 50)
    ctx = {}
    for i in range(lo.LOOK + 24, len(hb)):
        ctx[hb[i]["ts"]] = (lo.level_map(hb, i, datr[i], days), datr[i], e50[i])
    return ctx


def candle_kind(x, a30, side):
    """side = trade direction. 'strong' close that way, 'wick' rejection against the level, else 'plain'."""
    rng = max(x["h"] - x["l"], 1e-9)
    body = abs(x["c"] - x["o"])
    if body >= 0.6 * rng and rng >= 0.8 * a30 and (x["c"] - x["o"]) * side > 0:
        return "strong"
    wick = (min(x["o"], x["c"]) - x["l"]) if side > 0 else (x["h"] - max(x["o"], x["c"]))
    if wick >= 0.5 * rng:
        return "wick"
    return "plain"


def setups(b, hb, ctx, tf):
    """All setups on closed candles of b (tf seconds), with their 7 checks (check 4 filled in later)."""
    hts = sorted(ctx)
    out, k = [], 0
    tr = [0.0]
    for i in range(1, len(b)):
        tr.append(max(b[i]["h"], b[i - 1]["c"]) - min(b[i]["l"], b[i - 1]["c"]))
    for i in range(20, len(b) - 1):
        close_t = b[i]["ts"] + tf
        while k + 1 < len(hts) and hts[k + 1] + 3600 <= close_t:
            k += 1
        if not hts or hts[k] + 3600 > close_t:
            continue
        lv, a, e50 = ctx[hts[k]]
        x, p0 = b[i], b[i - 1]["c"]
        a30 = sum(tr[i - 13:i + 1]) / 14
        for p, touches in lv:
            kind = side = None
            if (p0 - p) * (x["c"] - p) < 0 and abs(x["c"] - p) >= 0.05 * a:  # closed through the level
                kind, side = "BREAK", 1 if x["c"] > p else -1
                stop = p - side * 0.15 * a
                nxt = [q for q, _ in lv if (q - p) * side >= 0.3 * a]
            elif x["l"] - lo.NEAR * a <= p <= x["h"] + lo.NEAR * a and (p0 - p) * (x["c"] - p) > 0 \
                    and abs(p0 - p) > lo.NEAR * a:  # touched and closed back on its side
                kind, side = "HOLD", 1 if x["c"] > p else -1
                stop = min(x["l"], p - 0.15 * a) if side > 0 else max(x["h"], p + 0.15 * a)
                nxt = [q for q, _ in lv if (q - x["c"]) * side > 0.1 * a and abs(q - p) >= 0.3 * a]
            if not kind or not nxt:
                continue
            tgt = min(nxt, key=lambda q: abs(q - p))
            e = x["c"]
            risk = abs(e - stop)
            if risk <= 0:
                continue
            ck = candle_kind(x, a30, side)
            arrival = "push" if (e50 - p0) * (p - p0) < 0 else "pullback"
            h = time.gmtime(close_t).tm_hour
            out.append({"i": i, "ts": close_t, "kind": kind, "side": side, "entry": e, "stop": stop, "tgt": tgt,
                        "candle": ck, "arrival": arrival,
                        "c": {"trend": (e - e50) * side > 0, "level": touches >= 3,
                              "candle": ck == ("strong" if kind == "BREAK" else "wick"),
                              "room": abs(tgt - e) >= 1.5 * risk, "news": not in_news(close_t),
                              "session": 7 <= h < 20}})
            break  # one setup per candle (the nearest level first in the map order is fine: levels are spaced)
    return out


def outcome(s, b, sym, tf):
    side, e, st, tg = s["side"], s["entry"], s["stop"], s["tgt"]
    risk = abs(e - st)
    for z in b[s["i"] + 1:s["i"] + 1 + int(24 * 3600 / tf)]:
        if (z["l"] <= st) if side > 0 else (z["h"] >= st):
            return (-risk - COST[sym]) / risk, z["ts"]
        if (z["h"] >= tg) if side > 0 else (z["l"] <= tg):
            return (abs(tg - e) - COST[sym]) / risk, z["ts"]
    z = b[min(s["i"] + int(24 * 3600 / tf), len(b) - 1)]
    return ((z["c"] - e) * side - COST[sym]) / risk, z["ts"]


def stats(rs):
    if not rs:
        return "n=0"
    w, l = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    pf = sum(w) / -sum(l) if l and sum(l) < 0 else 99
    h = len(rs) // 2
    return (f"n={len(rs):4} win={100 * len(w) / len(rs):3.0f}% avg={sum(rs) / len(rs):+.3f}R tot={sum(rs):+7.1f}R "
            f"PF={pf:4.2f} halves {sum(rs[:h]):+.1f}/{sum(rs[h:]):+.1f}")


def backtest():
    for sym, tv in TV.items():
        hb = tvbars.bars(tv, "60", n=5000, timeout=60)[:-1]
        ctx = context(hb)
        for tfname, tf, b in (("1h", 3600, hb), ("30m", 1800, tvbars.bars(tv, "30", n=5000, timeout=60)[:-1])):
            S = setups(b, hb, ctx, tf)
            for s in S:
                s["r"], s["exit"] = outcome(s, b, sym, tf)
            S.sort(key=lambda s: s["ts"])
            # check 4: odds per picture, measured on the FIRST half only (the second half is unseen for it)
            half = S[:len(S) // 2]
            g = defaultdict(list)
            for s in half:
                g[(s["kind"], s["candle"], s["arrival"])].append(s["r"] > 0)
            od = {k: (100 * sum(v) / len(v), len(v)) for k, v in g.items()}
            for s in S:
                pr, n = od.get((s["kind"], s["candle"], s["arrival"]), (0, 0))
                s["c"]["odds"] = n >= 20 and pr >= 60
                s["score"] = sum(s["c"].values())
            span = f"{time.strftime('%Y-%m-%d', time.gmtime(b[0]['ts']))}..{time.strftime('%Y-%m-%d', time.gmtime(b[-1]['ts']))}"
            print(f"\n######## {sym} {tfname} candles {span}: {len(S)} setups")
            print("  odds table (first half, win% to target before stop):",
                  ", ".join(f"{k[0]}/{k[1]}/{k[2]} {v[0]:.0f}% n={v[1]}" for k, v in sorted(od.items())))
            for need in (3, 4, 5, 6, 7):
                taken, busy = [], 0
                for s in S:
                    if s["score"] >= need and s["ts"] >= busy:
                        taken.append(s["r"])
                        busy = s["exit"]
                print(f"  score >= {need}/7: {stats(taken)}")
            for kind in ("BREAK", "HOLD"):
                taken, busy = [], 0
                for s in S:
                    if s["kind"] == kind and s["score"] >= 5 and s["ts"] >= busy:
                        taken.append(s["r"])
                        busy = s["exit"]
                print(f"    {kind} only, >= 5/7: {stats(taken)}")
            hit = defaultdict(lambda: [0, 0.0])
            for s in S:
                for c, ok in s["c"].items():
                    if ok:
                        hit[c][0] += 1
                        hit[c][1] += s["r"]
            print("  avg R when each check passes: " + ", ".join(
                f"{c} {v[1] / v[0]:+.2f} (n={v[0]})" for c, v in hit.items()) +
                f" | all setups {sum(s['r'] for s in S) / len(S):+.2f}")


def scored(sym, b, hb):
    """Every 30-min setup on b with outcome and full 7-check score (odds from all resolved history)."""
    S = setups(b, hb, context(hb), 1800)
    for s in S:
        s["r"], s["exit"] = outcome(s, b, sym, 1800)
    g = defaultdict(list)
    for s in S:
        if s["exit"] < b[-1]["ts"] - 86400:
            g[(s["kind"], s["candle"], s["arrival"])].append(s["r"] > 0)
    for s in S:
        v = g.get((s["kind"], s["candle"], s["arrival"]), [])
        s["c"]["odds"] = len(v) >= 20 and 100 * sum(v) / len(v) >= 60
        s["score"] = sum(s["c"].values())
    return S


NAMES = {"trend": "trend agrees", "level": "real level (3+ touches)", "candle": "candle confirms",
         "odds": "measured odds >= 60%", "room": "room >= 1.5x risk", "news": "no US news window", "session": "London/NY hours"}


def run(send):
    import gold_alerts as ga
    import recom_track
    st = recom_track.load(STATE, {"slots": [], "open": {}, "closed": []})
    slot = int(time.time() // 1800 * 1800) - 1800
    if send and (slot in st["slots"] or time.time() > END):
        return
    env = ga.load_env(ga.ENV_PATH)
    say = (lambda t: recom_track.post(env.get("TELEGRAM_CHAT_ID"), t)) if send else print
    f = lambda v, sym: f"{v:,.{1 if sym == 'gold' else 2}f}"
    for sym, tv in TV.items():
        b = tvbars.bars(tv, "30", n=5000, timeout=60)
        if time.time() - b[-1]["ts"] > 45 * 60:
            continue  # market closed
        t = st["open"].get(sym)
        if t:  # manage the open paper trade on closed candles since entry
            for z in b[:-1]:
                if z["ts"] < t["ts"]:
                    continue
                hit = ("stop", t["stop"]) if ((z["l"] <= t["stop"]) if t["side"] > 0 else (z["h"] >= t["stop"])) else \
                    ("target", t["tgt"]) if ((z["h"] >= t["tgt"]) if t["side"] > 0 else (z["l"] <= t["tgt"])) else \
                    ("24 h", z["c"]) if z["ts"] + 1800 - t["ts"] >= 86400 else None
                if hit:
                    r = ((hit[1] - t["entry"]) * t["side"] - COST[sym]) / abs(t["entry"] - t["stop"])
                    st["closed"].append({"sym": sym, "r": round(r, 2), "ts": t["ts"], "score": t["score"]})
                    rs = [c["r"] for c in st["closed"]]
                    say(f"📝 READER paper closed ({hit[0]}): {sym.upper()} {'BUY' if t['side'] > 0 else 'SELL'} "
                        f"{f(t['entry'], sym)} -> {f(hit[1], sym)} = {'🟢▲' if r > 0 else '🔴▼'} {r:+.2f}R\n"
                        f"Paper total {sum(rs):+.2f}R on {len(rs)} trades ({sum(x > 0 for x in rs)} wins)")
                    del st["open"][sym]
                    t = None
                    break
        if t:
            continue
        hb = tvbars.bars(tv, "60", n=5000, timeout=60)
        if time.time() - hb[-1]["ts"] < 3600:
            hb = hb[:-1]
        S = scored(sym, b, hb)
        last = [s for s in S if s["i"] == len(b) - 2]
        if not last or last[0]["score"] < NEED[sym]:
            continue
        s = last[0]
        st["open"][sym] = {"ts": s["ts"], "side": s["side"], "entry": s["entry"], "stop": s["stop"], "tgt": s["tgt"],
                           "score": s["score"]}
        risk = abs(s["entry"] - s["stop"])
        say(f"📝 READER paper test (owner only, NOT posted) · verdict {s['score']}/7 (needs {NEED[sym]})\n"
            f"{sym.upper()} {'BUY 🟢▲' if s['side'] > 0 else 'SELL 🔴▼'} {s['kind']} at {f(s['entry'], sym)}\n"
            f"SL {f(s['stop'], sym)} · TP {f(s['tgt'], sym)} ({abs(s['tgt'] - s['entry']) / risk:.1f}R) · out in 24 h\n" +
            "\n".join(f"{'✅' if ok else '❌'} {NAMES[c]}" for c, ok in s["c"].items()))
    if send:
        st["slots"] = (st["slots"] + [slot])[-200:]
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        json.dump(st, open(STATE, "w"))


if __name__ == "__main__":
    mode = (sys.argv[1:] or ["backtest"])[0]
    if mode == "backtest":
        backtest()
    else:
        run(mode == "run")
