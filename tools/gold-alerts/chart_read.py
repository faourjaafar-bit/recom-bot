"""Chart read every 30 minutes for t.me/java_recomm (user, 2026-11-29: "@@ must also be based on your analysis every
30 min for candles and charts and what you learned in reading candles and graphs, regardless of agents or recoms, ...
transfer it to java_recomm in simple details").
MOVED 2026-11-30 (user: "i didnt like reading charts on java recom change chanel to java trading only"): posts to
t.me/java_trading only.

For gold and oil, on each closed 30-minute candle (TradingView spot, real time):
  candle  what the last 30-min candle did: strong close up/down, hesitant (small body), rejection wick
  trend   hourly close vs its EMA50 (up / down)
  levels  the nearest KEY resistance and support from level_odds.level_map (thin zones, strongest first)
  odds    measured on ~10 months of hourly bars by level_odds.history: which level is hit first in 24 h from here,
          and, when price is AT a level, what a strong close vs a hesitant one usually leads to
Lessons built in (memory chart-reading-for-scalping): a level alone is a coin flip; a strong candle closing INTO a
level breaks it ~6 in 10; a hesitant arrival holds it ~56%; touch count does not make a level stronger; gold wicks
are run more often than oil's; wait for the candle CLOSE, never a wick.
It is a READING, not a call: it never opens a trade (only the tested bots do, hunter_only) and says so.

  python3 chart_read.py test    # print it, send nothing
  python3 chart_read.py send    # post to java_trading once per 30-min candle while the market is open (cloud_run, every minute)
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import gold_alerts as ga
import level_odds as lo
import recom_track
import tvbars

HERE = os.path.dirname(os.path.abspath(__file__))
SENT = os.path.join(HERE, "cache", "chart_read.json")
ODDS = os.path.join(HERE, "cache", "level_odds_table.json")
# GOLD ONLY (user, 2026-12-02: "no more oil no nvda, i didnt like the loss rate of it, only gold from now on"; oil 13 calls -1.72R, NVDA 3 calls -1.51R)
MKTS = (("gold", "🥇 الذهب GOLD", "OANDA:XAUUSD", 1),)
IST = timezone(timedelta(hours=3))
TRADING = "@java_trading"  # public channel username: works in the cloud without another secret


def odds(sym, hb):
    """Measured tables, recomputed once a day (cache)."""
    cache = recom_track.load(ODDS, {})
    day = time.strftime("%Y-%m-%d", time.gmtime())
    if cache.get(sym, {}).get("day") != day:
        touches, races, follows = lo.history(hb)
        T = lo.odds_table(touches)
        rs = [(r["pos"], r["first"]) for r in races if r["first"]]
        fr = lo.pct([{"x": f} for f, _ in follows], lambda r: r["x"], "reached next")
        cache[sym] = {"day": day, "candle": {k: v[0] for k, v in T["candle"].items()}, "races": rs,
                      "follow": fr[0], "n": len(touches)}
        os.makedirs(os.path.dirname(ODDS), exist_ok=True)
        json.dump(cache, open(ODDS, "w"))
    return cache[sym]


def candle_words(x, a30):
    rng = max(x["h"] - x["l"], 1e-9)
    body, up = abs(x["c"] - x["o"]), x["c"] >= x["o"]
    if x["h"] - max(x["o"], x["c"]) >= 0.5 * rng and rng > 0.5 * a30:
        return "🕯 ذيل رفض علوي (البائعون ردّوا السعر) · upper rejection wick (sellers pushed back)"
    if min(x["o"], x["c"]) - x["l"] >= 0.5 * rng and rng > 0.5 * a30:
        return "🕯 ذيل رفض سفلي (المشترون ردّوا السعر) · lower rejection wick (buyers pushed back)"
    if body >= 0.6 * rng and rng > 0.8 * a30:
        return ("🕯 إغلاق صاعد قوي 🟢▲ · strong close up 🟢▲" if up else "🕯 إغلاق هابط قوي 🔴▼ · strong close down 🔴▼")
    return "🕯 شمعة مترددة (لا قرار بعد) · hesitant candle (no decision yet)"


def block(sym, name, tv, dp):
    b30 = tvbars.bars(tv, "30", n=300, timeout=40)
    if time.time() - b30[-1]["ts"] > 45 * 60:
        return None, None  # market closed: no fresh candle
    x = b30[-2]  # the last CLOSED 30-min candle
    hb = tvbars.bars(tv, "60", n=5000, timeout=60)
    if time.time() - hb[-1]["ts"] < 3600:
        hb = hb[:-1]
    O = odds(sym, hb)
    datr, days = lo.daily_atr(hb)
    a = datr[-1]
    lv = lo.level_map(hb, len(hb) - 1, a, days)
    px = b30[-1]["c"]
    e50 = lo.ema([z["c"] for z in hb], 50)[-1]
    tr = [max(z["h"], p["c"]) - min(z["l"], p["c"]) for p, z in zip(b30[-15:], b30[-14:])]
    a30 = sum(tr) / len(tr)
    f = lambda v: f"{v:,.{dp}f}"
    d = x["c"] - x["o"]
    lines = [f"{name} {f(px)} {'🟢▲' if d >= 0 else '🔴▼'} {d:+.{dp}f} (30m)",
             candle_words(x, a30),
             f"📈 الاتجاه (ساعة) صاعد فوق {f(e50)} · trend (1h) UP above {f(e50)}" if px > e50 else
             f"📉 الاتجاه (ساعة) هابط تحت {f(e50)} · trend (1h) DOWN below {f(e50)}"]
    up = [p for p, _ in lv if p > px + lo.NEAR * a]
    dn = [p for p, _ in lv if p < px - lo.NEAR * a]
    at = [p for p, _ in lv if abs(p - px) <= 0.15 * a]
    if up and dn:
        u, s = min(up), max(dn)
        lines.append(f"🔴 مقاومة R {f(u)} ({u - px:+.{dp}f}) · 🟢 دعم S {f(s)} ({s - px:+.{dp}f})")
        pos = (px - s) / (u - s)
        near = [w for p, w in O["races"] if abs(p - pos) < 0.125]
        if len(near) >= 30:
            pu = round(100 * sum(w == "up" for w in near) / len(near))
            first, p1 = (u, pu) if pu >= 50 else (s, 100 - pu)
            lines.append(f"🎯 الأرجح أولاً {f(first)} بنسبة {p1}% · {f(first)} likelier first: {p1}% "
                         f"(تاريخياً · history, 24h)")
    C = O["candle"]
    if at:
        p = at[0]
        lines.append(f"👀 السعر عند مستوى {f(p)}: إغلاق قوي عبره ← يُكسر ~{100 - C.get('strong close into it', 38):.0f}%، "
                     f"وصول متردد ← يصمد ~{C.get('plain', 56):.0f}% · at {f(p)}: a strong close through breaks it "
                     f"~{100 - C.get('strong close into it', 38):.0f}%, a hesitant touch holds ~{C.get('plain', 56):.0f}%")
    return "\n".join(lines), x["ts"]


def message():
    parts, slot = [], None
    for sym, name, tv, dp in MKTS:
        try:
            txt, ts = block(sym, name, tv, dp)
        except Exception as e:  # noqa: BLE001
            ga.log(f"chart_read {sym} failed: {e}")
            continue
        if txt:
            parts.append(txt)
            slot = max(slot or 0, ts)
    if not parts:
        return None, None
    t = datetime.fromtimestamp(slot + 1800, IST).strftime("%H:%M")
    head = f"📊 قراءة الشارت كل 30 دقيقة · 30-min chart read · {t} إسطنبول"
    foot = ("⚠️ قراءة للشموع والمستويات وليست صفقة؛ الصفقات المختبرة تُنشر منفصلة · "
            "a candle & level reading, not a trade; tested calls post separately")
    return "\n\n".join([head] + parts + [foot]), slot


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "test"
    sent = recom_track.load(SENT, {})
    if mode == "send":
        now_slot = int(time.time() // 1800 * 1800) - 1800  # the 30-min candle that just closed
        if str(now_slot) in sent:
            return
    text, slot = message()
    if not text:
        if mode == "send":  # remember the closed slot so the weekend is not re-fetched every 5 min
            sent[str(now_slot)] = 0
            json.dump(sent, open(SENT, "w"))
        print("market closed: nothing to read")
        return
    if mode != "send":
        print(text)
        return
    if str(slot) in sent or time.time() - (slot + 1800) > 20 * 60:  # already posted, or too late to be useful
        return
    recom_track.post(TRADING, text)  # t.me/java_trading ONLY, never java_recomm (user, 2026-11-30)
    sent[str(slot)] = int(time.time())
    sent = {k: v for k, v in sent.items() if time.time() - int(k) < 3 * 86400}
    json.dump(sent, open(SENT, "w"))
    print("chart read posted", slot)


if __name__ == "__main__":
    main()
