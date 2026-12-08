"""JAVA's own live candle read, added to every gold card in java_recomm (user, 2026-12-02: "i want you to read live
candles to lead recoms ... read well and foresight", then chose "JAVA's read on every card": calls keep posting, JAVA
says on each one whether its own read agrees or warns).

Three reads on real-time TradingView spot gold (OANDA:XAUUSD), each one agrees (+1), disagrees (-1) or is flat (0):
  4H plan     zone4h.plan(): bias from the last 4H CLOSE through a swing level, with its line (measured over 3 years:
              bullish plans went the right way 62%, bearish 56%)
  15m trend   EMA20 vs EMA50 on closed 15-minute candles
  15m candle  the last closed 15-minute candle: engulfing, pin bar (60% tail) or a strong body (>= 60% of its range)
It never blocks or changes a call: a read, not a filter (the candle filter blocked Mahmoud's +1.29R BUY 3626 on 12-02).

  .venv/bin/python javaread.py buy      # print the read for a BUY now
"""
import sys

import tvbars
import zone4h


def ema(xs, n):
    k, e, out = 2 / (n + 1), xs[0], []
    for x in xs:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def candle(p, x):
    """(direction, name) of the closed candle x after p."""
    body, rng = x["c"] - x["o"], (x["h"] - x["l"]) or 1e-9
    pb = p["c"] - p["o"]
    if body * pb < 0 and abs(body) >= abs(pb) and (x["c"] - p["o"]) * body >= 0:
        return (1 if body > 0 else -1), ("ابتلاعية صاعدة", "bullish engulfing") if body > 0 else ("ابتلاعية هابطة", "bearish engulfing")
    lo_tail, hi_tail = min(x["o"], x["c"]) - x["l"], x["h"] - max(x["o"], x["c"])
    if lo_tail >= 0.6 * rng:
        return 1, ("مطرقة (رفض للأسفل)", "pin bar rejecting lower prices")
    if hi_tail >= 0.6 * rng:
        return -1, ("نجمة (رفض للأعلى)", "pin bar rejecting higher prices")
    if abs(body) >= 0.6 * rng:
        return (1 if body > 0 else -1), ("جسم صاعد قوي", "strong bullish body") if body > 0 else ("جسم هابط قوي", "strong bearish body")
    return 0, ("شمعة محايدة", "indecisive candle")


def read(side):
    """Two lines (Arabic, then English) for a card, or "" when the data is missing."""
    d = 1 if side == "buy" else -1
    h1 = tvbars.bars("OANDA:XAUUSD", "60", 200)  # 1H line (user 2026-12-09: "i dont want 4h any more", use the 1-hour read)
    m15 = tvbars.bars("OANDA:XAUUSD", "15", 200)
    if len(h1) < 80 or len(m15) < 60:
        return ""
    import time
    i1 = len(h1) - 2 if h1[-1]["ts"] + 3600 > time.time() else len(h1) - 1  # last CLOSED 1H candle
    m15 = m15[:-1] if m15[-1]["ts"] + 900 > time.time() else m15  # closed candles only
    p = zone4h.plan(h1, i1)  # same swing-bias calc, now on 1H bars
    v4 = (p["bias"] * d) if p else 0
    c = [x["c"] for x in m15]
    e20, e50 = ema(c, 20)[-1], ema(c, 50)[-1]
    vt = (1 if e20 > e50 else -1) * d
    cd, (c_ar, c_en) = candle(m15[-2], m15[-1])
    vc = cd * d
    score = v4 + vt + vc
    f = lambda x: f"{x:,.1f}"
    if p:
        b4_ar = f"ساعة {'صاعد' if p['bias'] > 0 else 'هابط'} ({'فوق' if p['bias'] > 0 else 'تحت'} {f(p['line'])})"
        b4_en = f"1H {'bullish above' if p['bias'] > 0 else 'bearish below'} {f(p['line'])}"
    else:
        b4_ar, b4_en = "ساعة بلا خط واضح", "1H no clear line"
    tr_ar = "اتجاه 15د " + ("صاعد" if e20 > e50 else "هابط")
    tr_en = "15m trend " + ("up" if e20 > e50 else "down")
    if score >= 2:
        v_ar, v_en = f"✅ JAVA تؤيد ({score}/3)", f"✅ JAVA agrees ({score}/3)"
    elif score <= -1:
        v_ar, v_en = f"⚠️ JAVA تحذّر ({score}/3): القراءة عكس الصفقة", f"⚠️ JAVA warns ({score}/3): the read is against this call"
    else:
        v_ar, v_en = f"➖ JAVA محايدة ({score}/3)", f"➖ JAVA neutral ({score}/3)"
    return (f"🧠 قراءة JAVA: {v_ar} · {b4_ar} · {tr_ar} · {c_ar}\n"
            f"🧠 JAVA read: {v_en} · {b4_en} · {tr_en} · last 15m: {c_en}")


if __name__ == "__main__":
    print(read(sys.argv[1] if len(sys.argv) > 1 else "buy"))
