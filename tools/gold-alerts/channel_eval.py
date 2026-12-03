"""Score other Telegram signal channels on their real gold calls (user, 2026-11-24: "track their last 50 calls and
evaluate"). Reads the public web view t.me/s/<channel> (no login, nothing posted), parses each gold call, and
simulates it on spot XAUUSD bars with one rule set for everyone:

  entry   the posted price (zone = its middle); filled if price touches it within 24 h of the post
  stop    the posted SL. SignalProvider posts no SL: its "fair" stop = the same distance as its target (1:1)
  targets TP1..TP3 as posted (Anabel: "Goal" = TP1). After TP1 the stop moves to entry (what they tell
          followers too). Same bar touching stop and target = stop. 48 h max, then closed at the market.
  R       a third booked at each target reached, the rest at the exit (same as our java_recomm scoring)

  python3 channel_eval.py collect        # cache/channels/<name>.json (last 50 gold calls each)
  python3 channel_eval.py score BARS.json  # BARS = spot XAUUSD bars [{ts,o,h,l,c}], prints the table
"""
import html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "cache", "channels")
CHANNELS = ["mmsignalsfx", "signalsproviderfx", "anabelsignals", "fxgoldsignals", "XAUUSD_Signals", "StarTrading_Academy48"]
NUM = r"(\d{1,2},?\d{3}(?:\.\d+)?)"


def page(name, before=None):
    url = f"https://t.me/s/{name}" + (f"?before={before}" if before else "")
    t = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=25).read().decode("utf-8", "ignore")
    out = []
    for block in t.split('class="tgme_widget_message_wrap')[1:]:
        p = re.search(r'data-post="[^/]+/(\d+)"', block)
        m = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', block, re.S)
        d = re.search(r'datetime="([^"]+)"', block)
        if p and m and d:
            x = html.unescape(re.sub(r"<br/?>", "\n", m.group(1)))
            out.append({"id": int(p.group(1)), "ts": datetime.fromisoformat(d.group(1)).timestamp(),
                        "text": re.sub(r"<[^>]+>", "", x)})
    return out


def num(s):
    return float(s.replace(",", ""))


def parse(name, text):
    """A gold call {side, entry, stop, t1, t2, t3} or None."""
    s = text.replace("​", "")
    ar = name == "MahmoudGoldFX" and re.search("(بيع|شراء)", s) and not re.search(r"\b(buy|sell)\b", s, re.I)
    if not ar and not re.search(r"\b(gold|xau)", s, re.I):
        return None
    side = "buy" if re.search(r"\bbuy\b", s, re.I) else "sell" if re.search(r"\bsell\b", s, re.I) else None
    # a card posted again WITH a result comment is a brag, not a new call (2026-12-01: his SELL NOW 3666, closed at 12:39,
    # was reposted at 12:45 "أتفضل" and 12:49 "50 بيب" and our relay posted it late as a new call)
    if name == "MahmoudGoldFX" and re.search(r"بيب|\bpips?\b|bo{3,}m|(^|\s)تم(\s|$)|ت?فضل|الحمد|مبروك|خروج|✅", s, re.I):
        return None
    if ar:
        if re.search("احتمال|ممكن|لو ", s):  # "احتمال نبيع الدهب من 3680" = a maybe, not a call (2026-12-01)
            return None
        if "بيع" in s and "شراء" in s:
            return None  # both sides named: not a single call
        side = "sell" if "بيع" in s else "buy"
    if not side or (re.search(r"\bbuy\b", s, re.I) and re.search(r"\bsell\b", s, re.I) and name != "mmsignalsfx"):
        return None
    c = {"side": side}
    if name == "mmsignalsfx":
        m = re.search(r"GOLD (BUY|SELL)\s*@\s*" + NUM + r"(?:\s*-\s*" + NUM + ")?", s, re.I)
        sl = re.search(r"SL:?\s*" + NUM, s, re.I)
        if not m or not sl:
            return None
        c["side"] = m.group(1).lower()
        c["entry"] = (num(m.group(2)) + num(m.group(3))) / 2 if m.group(3) else num(m.group(2))
        c["stop"] = num(sl.group(1))
        for i in (1, 2, 3):
            tp = re.search(rf"TP{i}:?\s*" + NUM, s, re.I)
            if tp:
                c[f"t{i}"] = num(tp.group(1))
    elif name == "anabelsignals":
        e = re.search(r"(?:key level|pivot level|level)\s*-?\s*" + NUM, s, re.I) or re.search(r"trading on\s*" + NUM, s, re.I)
        g = re.search(r"Goal\s*-\s*" + NUM, s, re.I)
        sl = re.search(r"Stop Loss\s*-\s*" + NUM, s, re.I)
        if not e or not g:
            return None
        c.update(entry=num(e.group(1)), t1=num(g.group(1)))
        c["stop"] = num(sl.group(1)) if sl else c["entry"] - (c["t1"] - c["entry"])
        c["no_sl"] = not sl
    elif name == "XAUUSD_Signals":  # "ENTER: #XAUUSD long trade / CURRENT PRICE: x / STOP LOSS: y / TAKE PROFIT: z"
        m = re.search(r"ENTER:\s*#(?:XAUUSD|GOLD)\s+(long|short)", s, re.I)
        e, sl, tp = (re.search(k + r":\s*" + NUM, s, re.I) for k in ("CURRENT PRICE", "STOP LOSS", "TAKE PROFIT"))
        if not (m and e and sl and tp):
            return None
        c.update(side="buy" if m.group(1).lower() == "long" else "sell", entry=num(e.group(1)), stop=num(sl.group(1)), t1=num(tp.group(1)))
    elif name == "fxgoldsignals":  # "Gold Sell 4038 / SL. 4050 / TP. 4030 / TP. 4025 / TP. 4015"
        m = re.search(r"(?:gold|xauusd)\W*(buy|sell)\W*(?:now\W*)?@?\s*" + NUM, s, re.I)
        sl = re.search(r"\bSL\W*" + NUM, s, re.I)
        tps = [num(x) for x in re.findall(r"\bTP\s*\d?\W*" + NUM, s, re.I)]
        if not (m and sl and tps) or re.search(r"\b(booked|running|update|hit)\b", s, re.I):
            return None
        c.update(side=m.group(1).lower(), entry=num(m.group(2)), stop=num(sl.group(1)), **{f"t{i + 1}": v for i, v in enumerate(tps[:3])})
    elif ar:
        # Arabic call (user, 2026-11-30, missed: "بيع الدهب الان / بيع 3653 / هدف 3544"): side + price, targets "هدف",
        # stop "ستوب/وقف" if given. No stop -> his usual $10 (flagged auto_sl). A target ~$100 off is his typo
        # (3544 for 3644 at 3653) and is moved by 100.
        side = "sell" if "بيع" in s else "buy"
        d = 1 if side == "buy" else -1
        e = re.search(r"(?:بيع|شراء)\D{0,20}" + NUM, s)
        if not e:
            return None
        entry = num(e.group(1))
        sl = re.search(r"(?:ستوب|وقف|الوقف|sl)\D{0,10}" + NUM, s, re.I)
        stop = num(sl.group(1)) if sl else entry - d * 10.0
        tps = []
        for x in re.findall(r"(?:هدف|الهدف|tp)\D{0,10}" + NUM, s, re.I):
            v = num(x)
            if abs(v - entry) > 40:  # one digit off (3544 for 3644): take the +-100 that lands on the profit side
                v = next((w for w in (v + 100, v - 100) if 0 < d * (w - entry) < 40), None)
            if v is None:
                continue
            tps.append(v)
        if not tps:
            tps = [entry + d * 10.0]
        pick = tps if len(tps) <= 3 else [tps[0], tps[len(tps) // 2], tps[-1]]
        c.update(side=side, entry=entry, stop=stop, order="now", tps=tps, auto_sl=not sl,
                 **{f"t{i + 1}": v for i, v in enumerate(pick)})
    elif name == "MahmoudGoldFX":  # "GOLD BUY LIMIT / Buy 3563 / Tp 3568 (x5) / Sl 3550" (also on one line, also "NOW")
        m = re.search(r"GOLD\s+(BUY|SELL)(?:\s+(LIMIT|STOP|NOW))?[^0-9]{0,30}" + NUM, s, re.I)
        # "🛑 Stop Loss: 3638" (his format since 2026-12-01) as well as "Sl 3550"
        sl = re.search(r"(?:\bSL|\bStop\s*Loss)\W*" + NUM, s, re.I)
        tps = [num(x) for x in re.findall(r"\bTP\s*\d?\W*" + NUM, s, re.I)]
        if not (m and sl and tps):
            return None
        # he posts 5 targets: the first, the middle one and the last cover his whole plan in our 3-target scoring
        pick = tps if len(tps) <= 3 else [tps[0], tps[len(tps) // 2], tps[-1]]
        c.update(side=m.group(1).lower(), entry=num(m.group(3)), stop=num(sl.group(1)), order=(m.group(2) or "now").lower(),
                 tps=tps, **{f"t{i + 1}": v for i, v in enumerate(pick)})
    elif name == "Gold_Vip_Signanlas":  # "#GOLD BUY 3637.3634.00 TP...3641.00 (x5) SL...3625.00": zone 3634-3637, now
        # a repost with progress ("TP 1 hit", "RUNNING ON", "Congratulations", "Market moved") is not a new call
        if re.search(r"\bhit\b|running|active trade|check (analysis|trade)|congrat|market moved", s, re.I):
            return None
        m = re.search(r"#?GOLD\W*(BUY|SELL)\s+(\d{4})(?:\.(\d{4}))?(?:\.\d+)?(.*?)SL\.*\s*(\d{4}(?:\.\d+)?)", s, re.S | re.I)
        if not m:
            return None
        a_, b_ = float(m.group(2)), float(m.group(3) or m.group(2))
        tps = [float(x) for x in re.findall(r"TP\.*\s*(\d{4}(?:\.\d+)?)", m.group(4), re.I)]
        if not tps:
            return None
        pick = tps if len(tps) <= 3 else [tps[0], tps[len(tps) // 2], tps[-1]]
        c.update(side=m.group(1).lower(), entry=(a_ + b_) / 2, stop=float(m.group(5)), order="now", tps=tps,
                 **{f"t{i + 1}": v for i, v in enumerate(pick)})
        # one-digit stop typo (2026-12-01 01:30: "BUY 3593.3590 ... SL...3678", meant 3578; missed, it hit all TPs):
        # a stop on the wrong side that is right after +-100 and within $40 of the entry is fixed and flagged
        d_ = 1 if c["side"] == "buy" else -1
        if (c["entry"] - c["stop"]) * d_ <= 0:
            fixed = c["stop"] - 100 * d_
            if 0 < (c["entry"] - fixed) * d_ <= 40:
                c["stop"], c["sl_typo"] = fixed, True
    elif name == "StarTrading_Academy48":  # "Gold BUY---3623 / TP1---3626 ... TP5---3638 / SI. ---3612" (2026-12-02)
        m = re.search(r"gold\W*(buy|sell)\W*" + NUM, s, re.I)
        sl = re.search(r"\bS[IL1l]\W*" + NUM, s)  # they write "SI." for SL
        tps = [num(x) for x in re.findall(r"\bTP\s*\d?\W*" + NUM, s, re.I)]
        if not (m and sl and tps):
            return None
        pick = tps if len(tps) <= 3 else [tps[0], tps[len(tps) // 2], tps[-1]]
        c.update(side=m.group(1).lower(), entry=num(m.group(2)), stop=num(sl.group(1)), tps=tps,  # limit at their price: their "entry" is ~$2.4 past the real price half the time
                 **{f"t{i + 1}": v for i, v in enumerate(pick)})
        d_ = 1 if c["side"] == "buy" else -1  # one-digit stop typo ("SI. 3512" at BUY 3623 meant 3612)
        if not 0 < (c["entry"] - c["stop"]) * d_ <= 40:
            fixed = next((w for w in (c["stop"] + 100, c["stop"] - 100) if 0 < (c["entry"] - w) * d_ <= 40), None)
            if fixed:
                c["stop"], c["sl_typo"] = fixed, True
    elif name == "jamesgoldmaster":  # "Gold sell now: 3639  sl: 3649  tp 1: 3629 tp 2: 3619" (user, 2026-12-03: priority, 4/7)
        # performance brags ("DAILY PERFORMANCE", "REASON WHY JAMES ENTRY SELL AT 3871", "gold buy now !") have no sl/tp: skipped
        m = re.search(r"gold\s+(buy|sell)\s+now\W*" + NUM, s, re.I)
        sl = re.search(r"\bsl\W*" + NUM, s, re.I)
        tps = [num(x) for x in re.findall(r"\btp\s*\d?\W*" + NUM, s, re.I)]
        if not (m and sl and tps):
            return None
        c.update(side=m.group(1).lower(), entry=num(m.group(2)), stop=num(sl.group(1)), order="now", tps=tps,
                 **{f"t{i + 1}": v for i, v in enumerate(tps[:3])})
    elif name == "signalsproviderfx":
        if re.search(r"VIP|SALE|win rate", s) and not re.search(r"#freesignal|#gold|#xauusd", s, re.I):
            return None
        ns = [num(x) for x in re.findall(NUM, s) if 1000 < num(x) < 10000]  # 1st = the level, 2nd = the target
        if len(ns) < 2:
            return None
        c.update(entry=ns[0], t1=ns[1])
        c["stop"] = c["entry"] - (c["t1"] - c["entry"])  # no SL posted: a 1:1 stop
        c["no_sl"] = True
    d = 1 if c["side"] == "buy" else -1
    if not (c["entry"] - c["stop"]) * d > 0 or not (c["t1"] - c["entry"]) * d > 0 or not 1000 < c["entry"] < 10000:
        return None
    # a typo'd level (Market Makers' TP2 "35451" on 2026-11-26 booked -2832R) is dropped; relay() rebuilds it from the risk
    risk = abs(c["entry"] - c["stop"])
    if (c["t1"] - c["entry"]) * d > 15 * risk:
        return None
    for k in ("t2", "t3"):
        if k in c and not 0 < (c[k] - c["entry"]) * d <= 15 * risk:
            del c[k]
    return c


def collect(n=50, max_pages=80):
    os.makedirs(OUT, exist_ok=True)
    for name in CHANNELS:
        calls, before, pages = [], None, 0
        while len(calls) < n and pages < max_pages:
            try:
                msgs = page(name, before)
            except Exception as e:
                print(name, "page failed", e)
                time.sleep(3)
                pages += 1
                continue
            pages += 1
            if not msgs:
                break
            for m in sorted(msgs, key=lambda m: -m["id"]):
                c = parse(name, m["text"])
                if c and not any(x["id"] == m["id"] for x in calls):
                    calls.append(dict(c, id=m["id"], ts=m["ts"], text=m["text"][:200]))
            before = min(m["id"] for m in msgs)
            time.sleep(0.8)
        calls = sorted(calls, key=lambda c: -c["ts"])[:n]
        json.dump(calls, open(os.path.join(OUT, name + ".json"), "w"), indent=1)
        first = datetime.fromtimestamp(calls[-1]["ts"]).strftime("%d %b") if calls else "-"
        print(f"{name}: {len(calls)} gold calls since {first} ({pages} pages)")


def simulate(c, bars):
    d = 1 if c["side"] == "buy" else -1
    tps = [c[k] for k in ("t1", "t2", "t3") if c.get(k)]
    risk = abs(c["entry"] - c["stop"])
    r_of = lambda px: (px - c["entry"]) * d / risk
    after = [b for b in bars if b["ts"] >= c["ts"]]
    if not after or after[0]["ts"] - c["ts"] > 3 * 3600:
        return {"status": "no data"}
    fill = after[0]["ts"] if c.get("order") == "now" else None  # "buy/sell NOW" fills at once (his broker price
    for b in after if fill is None else []:                       # can sit a few dollars off spot), 2026-11-30
        if b["ts"] - c["ts"] > 24 * 3600:
            break
        if b["l"] <= c["entry"] <= b["h"]:
            fill = b["ts"]
            break
    if fill is None:  # "not filled" only once 24 h of bars have passed; before that it is still waiting
        return {"status": "not filled" if after[-1]["ts"] - c["ts"] > 24 * 3600 else "pending"}
    passed, stop = 0, c["stop"]
    for b in after:
        if b["ts"] < fill:
            continue
        if (b["h"] >= stop) if d < 0 else (b["l"] <= stop):
            exit_px, status = stop, ("loss" if passed == 0 else "be")
            break
        best = b["l"] if d < 0 else b["h"]
        for i, t in enumerate(tps, 1):
            if (best - t) * d >= 0:
                passed = max(passed, i)
        if passed:
            stop = c["entry"]
        if passed == len(tps):
            exit_px, status = tps[-1], "win"
            break
        if b["ts"] - fill > 48 * 3600:
            exit_px, status = b["c"], "timeout"
            break
    else:
        return {"status": "open"}
    n = len(tps)
    booked = sum(r_of(tps[i]) for i in range(passed))
    r = (booked + (n - passed) * r_of(exit_px)) / n
    return {"status": status, "passed": passed, "r": round(r, 2), "pips": round((exit_px - c["entry"]) * d / 0.1)}


def score(bars_file):
    bars = sorted(json.load(open(bars_file)), key=lambda b: b["ts"])
    table = {}
    for name in CHANNELS:
        p = os.path.join(OUT, name + ".json")
        if not os.path.exists(p):
            continue
        rows = []
        for c in json.load(open(p)):
            res = simulate(c, bars)
            rows.append(dict(c, **res))
        done = [r for r in rows if r["status"] in ("win", "loss", "be", "timeout")]
        wins = [r for r in done if r["r"] > 0]
        tp1 = [r for r in done if r.get("passed", 0) >= 1]
        table[name] = {"calls": len(rows), "scored": len(done), "not_filled": sum(r["status"] == "not filled" for r in rows),
                       "no_data": sum(r["status"] == "no data" for r in rows), "open": sum(r["status"] == "open" for r in rows),
                       "win_rate": round(100 * len(wins) / len(done)) if done else None,
                       "tp1_rate": round(100 * len(tp1) / len(done)) if done else None,
                       "avg_r": round(sum(r["r"] for r in done) / len(done), 3) if done else None,
                       "total_r": round(sum(r["r"] for r in done), 2), "no_sl": any(r.get("no_sl") for r in rows),
                       "from": datetime.fromtimestamp(min(r["ts"] for r in rows)).strftime("%Y-%m-%d") if rows else None}
        json.dump(rows, open(os.path.join(OUT, name + "_scored.json"), "w"), indent=1)
    json.dump(table, open(os.path.join(OUT, "table.json"), "w"), indent=1)
    return table


if __name__ == "__main__":
    if sys.argv[1] == "collect":
        collect()
    else:
        print(json.dumps(score(sys.argv[2]), indent=1))
