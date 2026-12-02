"""My own Carl Akl-style 4-hour gold read, made from TradingView spot bars (user, 2026-12-02: "keep and study more
analysis similar to him made by you only, trading view help", after Akl's 12-02 plan: "3630 supply, no 4H close above
= negative day, target 3555").

The rule, written as numbers:
  pivots   4H swing highs / lows (P bars each side) of the last LOOK bars
  bias     the direction of the last 4H CLOSE through a pivot (a close above a swing high = bullish, a close below a
           swing low = bearish; a wick never counts)
  plan     bearish: the nearest swing high above price is SUPPLY (the line), target = the nearest swing low below;
           bullish: the nearest swing low below price is DEMAND (the line), target = the nearest swing high above.
           With no pivot on the target side: a fib 127.2% extension of the last swing.
  cancel   a 4H close back beyond the line (his "no 4H candle close above 3630")

  .venv/bin/python zone4h.py              # today's plan (print)
  .venv/bin/python zone4h.py send         # post it to t.me/java_trading + owner, once per closed 4H candle
  .venv/bin/python zone4h.py backtest     # grade the rule on ~3 years of TradingView 4H bars

Analysis for java_trading only: never a java_recomm call unless the backtest passes the GATE and the user says so.
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import tvbars

P, LOOK, HOLD, MINR = 3, 60, 6, 0.5  # pivot width, bars searched (10 days), bars a plan lives (24 h)
IST = timezone(timedelta(hours=3))
# measured 2026-12-02 by `backtest` (4,279 plans, 2023-09..2026-12, same in both halves): right ~60% but -0.03R a plan
# as a trade (PF 0.90); bullish 62% / +0.02R, bearish 56% / -0.09R. A read, not an edge: below the +0.08R / PF 1.2 GATE.
ODDS = {1: "62%", -1: "56%"}
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "cache", "zone4h.json")
f = lambda x: f"{x:,.1f}"


def pivots(b, i):
    """Swing highs / lows confirmed by bar i (each needs P bars on both sides, all before or at i)."""
    hi, lo = [], []
    for j in range(max(P, i - LOOK), i - P + 1):
        w = b[j - P:j + P + 1]
        if b[j]["h"] == max(x["h"] for x in w):
            hi.append((j, b[j]["h"]))
        if b[j]["l"] == min(x["l"] for x in w):
            lo.append((j, b[j]["l"]))
    return hi, lo


def plan(b, i):
    """The plan made at the close of bar i, or None when there is no clean line."""
    hi, lo = pivots(b, i)
    if not hi or not lo:
        return None
    c = b[i]["c"]
    bias = 0  # last close through a pivot, walking back in time
    for k in range(i, max(P, i - LOOK), -1):
        prev = b[k - 1]["c"]
        if any(j < k and prev <= h < b[k]["c"] for j, h in hi):
            bias = 1
            break
        if any(j < k and prev >= l > b[k]["c"] for j, l in lo):
            bias = -1
            break
    if not bias:
        return None
    above = sorted(h for _, h in hi if h > c)
    below = sorted((l for _, l in lo if l < c), reverse=True)
    swing = max(h for _, h in hi) - min(l for _, l in lo)
    atr = sum(max(x["h"], q["c"]) - min(x["l"], q["c"]) for q, x in zip(b[i - 14:i], b[i - 13:i + 1])) / 14
    if bias < 0:
        if not above:
            return None
        line = above[0]
        target = below[0] if below else c - 0.272 * swing
    else:
        if not below:
            return None
        line = below[0]
        target = above[0] if above else c + 0.272 * swing
    if abs(c - line) < MINR * atr:  # sitting on the line: the 4H-close stop is noise-size, no plan (backtest 2026-12-02)
        return None
    return {"bias": bias, "line": line, "target": target, "close": c, "ts": b[i]["ts"], "atr": atr}


def grade(b, i, p):
    """Trade the plan at bar i's close: stop = a 4H CLOSE beyond the line (exit at that close), target touch, or the close
    after HOLD bars. Returns R (risk = distance to the line)."""
    d, risk = (1 if p["bias"] > 0 else -1), abs(p["close"] - p["line"])
    if risk <= 0:
        return None
    for x in b[i + 1:i + 1 + HOLD]:
        if (p["target"] - x["l"] if d < 0 else x["h"] - p["target"]) >= 0:
            return abs(p["target"] - p["close"]) / risk - 0.05
        if (x["c"] - p["line"]) * d < 0:
            return (x["c"] - p["close"]) * d / risk - 0.05
    if i + HOLD >= len(b):
        return None
    return (b[i + HOLD]["c"] - p["close"]) * d / risk - 0.05


def backtest():
    b = tvbars.bars("OANDA:XAUUSD", "240", 5000)
    rows = []
    for i in range(LOOK + P, len(b) - 1):
        p = plan(b, i)
        if p:
            r = grade(b, i, p)
            if r is not None:
                rows.append((i, p, r))

    def show(lab, rs):
        if not rs:
            return
        wins = sum(r > 0 for r in rs)
        gw, gl = sum(r for r in rs if r > 0), -sum(r for r in rs if r < 0)
        print(f"{lab:34} n={len(rs):5}  win {wins / len(rs):5.1%}  avg {sum(rs) / len(rs):+.3f}R  PF {gw / gl if gl else 99:.2f}")

    print(f"TradingView 4H gold, {datetime.fromtimestamp(b[0]['ts'], IST):%Y-%m-%d} .. {datetime.fromtimestamp(b[-1]['ts'], IST):%Y-%m-%d}, cost 0.05R")
    rs = [r for _, _, r in rows]
    show("all plans", rs)
    h = len(rs) // 2
    show("  first half", rs[:h])
    show("  second half", rs[h:])
    show("bearish (sell under supply)", [r for _, p, r in rows if p["bias"] < 0])
    show("bullish (buy over demand)", [r for _, p, r in rows if p["bias"] > 0])
    for lo_, hi_ in ((0, 0.5), (0.5, 1.5), (1.5, 99)):
        show(f"reward/risk {lo_}-{hi_}", [r for _, p, r in rows
                                         if lo_ <= abs(p["target"] - p["close"]) / abs(p["close"] - p["line"]) < hi_])
    return rows


def text(b):
    i = len(b) - 2 if b[-1]["ts"] + 4 * 3600 > time.time() else len(b) - 1  # last CLOSED 4H candle
    p = plan(b, i)
    end = datetime.fromtimestamp(b[i]["ts"] + 4 * 3600, IST).strftime("%H:%M")
    if not p:
        return None, f"No clean 4H line at the {end} close: no plan."
    if p["bias"] < 0:
        ar = (f"🔴▼ الذهب سلبي طالما لا إغلاق شمعة 4 ساعات فوق {f(p['line'])} (عرض)\n"
              f"الهدف {f(p['target'])} · إغلاق 4 ساعات فوق {f(p['line'])} يلغي الخطة")
        en = (f"🔴▼ Gold is bearish while no 4H candle closes above {f(p['line'])} (supply).\n"
              f"Target {f(p['target'])} · a 4H close above {f(p['line'])} cancels it")
    else:
        ar = (f"🟢▲ الذهب إيجابي طالما لا إغلاق شمعة 4 ساعات تحت {f(p['line'])} (طلب)\n"
              f"الهدف {f(p['target'])} · إغلاق 4 ساعات تحت {f(p['line'])} يلغي الخطة")
        en = (f"🟢▲ Gold is bullish while no 4H candle closes below {f(p['line'])} (demand).\n"
              f"Target {f(p['target'])} · a 4H close below {f(p['line'])} cancels it")
    odds = ODDS[p["bias"]]
    en += f"\nPast 3 years: this kind of plan went the right way {odds} of the time (TradingView 4H, 2023-2026)"
    return p, f"{ar}\n\n{en}\n4H close {f(p['close'])} at {end} Istanbul · TradingView spot\nAnalysis only, not a trade call · تحليل فقط وليس توصية"


def send():
    import gold_alerts as ga
    import recom_track
    b = tvbars.bars("OANDA:XAUUSD", "240", 200)
    p, msg = text(b)
    st = json.load(open(STATE)) if os.path.exists(STATE) else {}
    key = (p["bias"], round(p["line"], 1), round(p["target"], 1)) if p else None
    if not p or st.get("last") == list(key):
        print("no new plan:", msg.splitlines()[0])
        return
    for chan in (recom_track.TRADING, ga.load_env(ga.ENV_PATH).get("TELEGRAM_CHAT_ID")):
        try:
            recom_track.post(chan, "📊 JAVA 4H plan · خطة 4 ساعات\n" + msg)
        except Exception as e:
            print("send failed:", e)
    st["last"] = list(key)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(st, open(STATE, "w"))
    print("posted:", msg.splitlines()[0])


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "backtest":
        backtest()
    elif arg == "send":
        send()
    else:
        print(text(tvbars.bars("OANDA:XAUUSD", "240", 200))[1])
