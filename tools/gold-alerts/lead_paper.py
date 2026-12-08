"""JAVA's own candle-read LEADER, on a live paper test first (user, 2026-12-02: "read live candles to lead recoms ... lead
and read well and foresight"; chose "read on every card" + this 2-week owner-only test, 12-02 .. 12-16).

Setup (best of 143 tested on TradingView gold, 15m, 2026-12-02; it passed the GATE but the idea did NOT hold on 30m/1h
and earned ~0 in the first half, so it may be luck; that is why it is tested live before it leads):
  bias    15m trend (EMA20 vs EMA50) since 2026-12-04; the 4H line is shown on the card as a read only, never a block
  where   ALL hours since 2026-12-04 (council); max 5 calls a day; paused around US data
  when    a closed 15-min candle wicks through EMA20 against the bias and CLOSES back on the bias side
  stop    0.1 ATR beyond that candle;  target 3R;  max 12 h (48 candles), then closed at the price
Backtest: 127 trades, 32% wins, +0.21R, PF 1.30, halves +0.04 / +0.38R.
LIVE in java_recomm since 2026-12-02 (user: "Yes, post JAVA calls", skipping the 2-week test): each signal is also
posted as a JAVA call card (TP1 1R, TP2 2R, TP3 3R, claim rule) and followed by recom_track like every other call,
when no other gold call is open. The paper record below keeps scoring every signal (owner only).

  .venv/bin/python lead_paper.py run      # check the last closed candle + follow open trades (cloud, every 5 min)
  .venv/bin/python lead_paper.py status   # the record so far
"""
import json
import os
import sys
import time

import tvbars
import zone4h

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "cache", "lead_paper.json")
END = 1797368400  # 2026-12-16 00:00 Istanbul
RR, STOPK, MAXBARS, COST = 3.0, 0.1, 48, 0.25
MAXDAY = 5  # council 2026-12-04: at most 5 JAVA calls a day


def ema(xs, n):
    k, e, out = 2 / (n + 1), xs[0], []
    for x in xs:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def notify(text):
    import gold_alerts as ga
    import urllib.parse
    import urllib.request
    e = ga.load_env(ga.ENV_PATH)
    data = urllib.parse.urlencode({"chat_id": e["TELEGRAM_CHAT_ID"], "text": text}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{e['TELEGRAM_BOT_TOKEN']}/sendMessage", data, timeout=20)
    except Exception as ex:
        print("notify failed:", ex)


def post_call(t, p, atr):
    """Post the signal to java_recomm as a JAVA call and hand it to recom_track (live follow-up TP1 -> TP3)."""
    from datetime import datetime, timezone
    import gold_alerts as ga
    import live
    import recom
    import recom_now
    import recom_track
    import zone_plan as zp
    sym, d, r = "GC=F", (1 if t["side"] == "buy" else -1), t["risk"]
    op = recom_track.load(recom_track.OPEN, {})
    if any(o["sym"] == sym and o.get("kind") != "plan" for o in op.values()):
        notify("🧪 JAVA call NOT posted: another gold call is open in java_recomm")
        return False
    spot = (live.quote("OANDA:XAUUSD") or {}).get("close") or t["entry"]
    if (spot - t["stop"]) * d <= 0 or (spot - (t["entry"] + d * r)) * d >= 0:
        notify(f"🧪 JAVA call NOT posted: price {spot:.1f} already past the stop or TP1")
        return False
    now = time.time()
    plan = {"side": t["side"], "entry": round(t["entry"], 1), "stop": round(t["stop"], 1),
            "t1": round(t["entry"] + d * r, 1), "t2": round(t["entry"] + 2 * d * r, 1), "t3": round(t["tgt"], 1),
            "win_at": 3, "close_by": min(now + 12 * 3600, recom_track.market_close(sym, now))}
    h1 = []
    for x in zp.yahoo_bars(sym, "1mo", "60m"):
        x["lab"] = datetime.fromtimestamp(x["ts"], timezone.utc).strftime("%d %H:%M")
        h1.append(x)
    path = os.path.join(recom.OUT, "GOLDJAVA.png")
    recom.chart(h1, plan, "GOLD (XAUUSD) · 1-hour", path, 40)
    text = (recom_track.card_text(plan, "XAUUSD", True, "🥇")
            + f"\n🧠 المصدر: قراءة JAVA للشموع (اتجاه 15د {'صاعد' if d > 0 else 'هابط'} + ارتداد 15د عن EMA20)"
            + f"\n🧠 Source: JAVA candle read (15m trend {'up' if d > 0 else 'down'} + 15m pullback to EMA20 closed back)")
    h4 = p.get("h4")
    if h4:
        same = h4["bias"] == d
        text += (f"\n📐 قراءة الساعة (للمعلومة فقط): {'صاعد' if h4['bias'] > 0 else 'هابط'} عند {h4['line']:.1f} · "
                 f"{'مع الصفقة' if same else 'عكس الصفقة'}"
                 f"\n📐 1H read (info only): {'bullish' if h4['bias'] > 0 else 'bearish'} at {h4['line']:.1f} · "
                 f"{'with this call' if same else 'against this call'}")
    text += recom_track.one_minute(plan)
    chan = ga.load_env(ga.ENV_PATH).get("TELEGRAM_RECOM_ID")
    ok = recom_now.send_card(chan, path, text)
    if ok:
        key = f"GOLDJAVA|{plan['entry']}|{datetime.now(timezone.utc):%m%d%H%M}"
        recom_track.add({"key": key, "plan": plan, "market": True, "hold": 12 * 3600, "kind": "java", "msg": ok,
                         "win_at": 3, "ysym": sym, "valid_ts": plan["close_by"], "manage": "claim"})
        ga.log(f"JAVA lead call posted {key} ok={ok}")
    return bool(ok)


def record(st):
    rs = [t["r"] for t in st["closed"]]
    if not rs:
        return "no closed trades yet"
    w = sum(r > 0 for r in rs)
    return f"{len(rs)} closed, {w} wins ({w / len(rs):.0%}), {sum(rs):+.2f}R, avg {sum(rs) / len(rs):+.2f}R"


def run():
    st = json.load(open(FILE)) if os.path.exists(FILE) else {"seen": 0, "open": [], "closed": []}
    now = time.time()
    m = tvbars.bars("OANDA:XAUUSD", "15", 300)
    m = [x for x in m if x["ts"] + 900 <= now]  # closed candles only
    if len(m) < 80:
        return
    # 1) follow open paper trades on the candles since their entry
    for t in list(st["open"]):
        d = 1 if t["side"] == "buy" else -1
        after = [x for x in m if x["ts"] > t["ts"]]
        r = None
        for k, x in enumerate(after):
            if (x["l"] <= t["stop"]) if d > 0 else (x["h"] >= t["stop"]):
                r, why = -1.0, "stop"
                break
            if (x["h"] >= t["tgt"]) if d > 0 else (x["l"] <= t["tgt"]):
                r, why = RR, "target 3R"
                break
            if k + 1 >= MAXBARS:
                r, why = (x["c"] - t["entry"]) * d / t["risk"], "12h time exit"
                break
        if r is not None:
            r -= COST / t["risk"]
            t.update(r=round(r, 2), why=why)
            st["open"].remove(t)
            st["closed"].append(t)
            icon = "🟢▲" if r > 0 else "🔴▼"
            notify(f"🧪 JAVA lead test: {t['side'].upper()} @{t['entry']:.1f} closed, {why} {icon} {r:+.2f}R\n"
                   f"Record: {record(st)} (paper, owner only)")
    # 2) a new signal on the last closed 15-min candle (each candle once)
    i = len(m) - 1
    x = m[i]
    if x["ts"] <= st["seen"]:
        json.dump(st, open(FILE, "w"))
        return
    st["seen"] = x["ts"]
    hr = (x["ts"] // 3600) % 24
    # COUNCIL 2026-12-04 (user: "Yes, apply it"): ALL hours, stop chain, max 5 calls a day,
    # no new call from 30 min before to 60 min after a market-moving US release. 65-day test: 5.1/day, 54% wins,
    # +0.17R, halves +0.12 / +0.21 (15m-only direction: +0.10R, 2nd half +0.05).
    # 2026-12-04 later (user: "4h 1h let it do analysis but doesnt lead to stop trades ... not pause our searching
    # and scouting"): the 4H line is a READ only, shown on the card; it never blocks a call. The direction is the
    # 15m trend (EMA20 vs EMA50). 65-day test: 15m-only + chain = +0.10R (2nd half +0.05) vs 4H-led +0.17R.
    c = [y["c"] for y in m]
    e20, e50 = ema(c, 20)[i], ema(c, 50)[i]
    p = {"bias": 1 if e20 > e50 else -1, "line": e50, "h4": None}
    try:
        h4b = tvbars.bars("OANDA:XAUUSD", "60", 200)  # 1H now (user 2026-12-09: "i dont want 4h any more")
        j = len(h4b) - 2 if h4b[-1]["ts"] + 3600 > now else len(h4b) - 1
        p["h4"] = zone4h.plan(h4b, j)
    except Exception as ex:
        print("4H read failed:", ex)
    tr = [0] + [max(y["h"], q["c"]) - min(y["l"], q["c"]) for q, y in zip(m, m[1:])]
    atr = ema(tr, 14)[i]
    day = time.strftime("%Y-%m-%d", time.gmtime(x["ts"]))
    today = sum(1 for t in st["open"] + st["closed"] if time.strftime("%Y-%m-%d", time.gmtime(t["ts"])) == day)
    try:
        import news_agent
        news = news_agent.release_near(now, before=30 * 60, after=60 * 60)
    except Exception as ex:
        print("release check failed:", ex)
        news = None
    if news:
        print("JAVA paused for", news)
    if p and today < MAXDAY and not news and not st["open"]:
        d = p["bias"]
        near = abs((x["l"] if d > 0 else x["h"]) - e20) <= 0.5 * atr
        back = (x["l"] < e20 < x["c"]) if d > 0 else (x["h"] > e20 > x["c"])
        if near and back:
            stop = x["l"] - STOPK * atr if d > 0 else x["h"] + STOPK * atr
            risk = abs(x["c"] - stop)
            t = {"side": "buy" if d > 0 else "sell", "entry": x["c"], "stop": stop, "risk": risk,
                 "tgt": x["c"] + d * RR * risk, "ts": x["ts"]}
            st["open"].append(t)
            try:
                t["posted"] = post_call(t, p, atr)
            except Exception as ex:
                print("post_call failed:", ex)
            notify(f"🧪 JAVA lead test (paper, owner only): {t['side'].upper()} gold @{t['entry']:.1f}\n"
                   f"SL {stop:.1f} · TP 3R {t['tgt']:.1f} · 15m trend {'up' if d > 0 else 'down'} · 1H read {('bullish' if p['h4']['bias'] > 0 else 'bearish') if p.get('h4') else 'n/a'} (info only)\n"
                   f"15m candle wicked through EMA20 and closed back. Record: {record(st)}")
    json.dump(st, open(FILE, "w"))


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "status"
    if arg == "run":
        run()
    else:
        st = json.load(open(FILE)) if os.path.exists(FILE) else {"open": [], "closed": []}
        print(record(st), "| open:", st["open"])
